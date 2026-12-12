"""
Main thermal controller class
"""
import time
import logging
import json
import math
import datetime

from . import config
from .sensors import SHT31Sensor, SHT40Sensor, BME280Sensor, CPUSensor
from .controllers import PWMController, GPIOController, PIDController, find_pwmchip, pwm_output

logger = logging.getLogger(__name__)


def parse_hhmm(value):
    """'HH:MM' -> datetime.time; None, '' or 'none' -> None"""
    if value is None or str(value).strip().lower() in ('', 'none', 'off'):
        return None
    hours, minutes = str(value).strip().split(':')
    return datetime.time(int(hours), int(minutes))


def in_time_window(now, start, end):
    """True if time 'now' is within [start, end), the window may cross midnight"""
    if start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end


def system_uptime():
    """Seconds since boot"""
    try:
        with open('/proc/uptime') as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return time.monotonic()


def calculate_dew_point(temperature_c, humidity_percent):
    """Calculate dew point in °C.

    Uses the Magnus formula. Returns None if inputs are missing or invalid.
    """
    if temperature_c is None or humidity_percent is None:
        return None
    if humidity_percent <= 0.0 or humidity_percent > 100.0:
        return None

    a = 17.62
    b = 243.12  # °C
    gamma = (a * temperature_c / (b + temperature_c)) + math.log(humidity_percent / 100.0)
    return (b * gamma) / (a - gamma)


class ThermalController:
    """Main thermal control system"""

    def __init__(self, cpu_fan_gpio=None,
                 cpu_fan_threshold=config.CPU_FAN_THRESHOLD,
                 body_fan_threshold=config.BODY_FAN_THRESHOLD,
                 cpu_fan_pwm_gpio=config.CPU_FAN_PWM_GPIO,
                 cpu_fan_full_temp=config.CPU_FAN_FULL_TEMP,
                 led_output=None,
                 led_brightness=config.LED_BRIGHTNESS,
                 led_night_brightness=config.LED_NIGHT_BRIGHTNESS,
                 led_night_start=config.LED_NIGHT_START,
                 led_night_end=config.LED_NIGHT_END,
                 led_night_delay=config.LED_NIGHT_DELAY):
        """cpu_fan_pwm_gpio: GPIO of the pwm-gpio overlay driving the CPU fan (preferred).
        cpu_fan_gpio: sysfs GPIO number for on/off control, used when the pwm-gpio
        chip is not present (overlay not loaded yet, e.g. before the reboot).
        led_output: PWM output driving LED dimming ('pwmN' / 'gpioN'), None = no dimming.
        Heater and body fan outputs come from config.PWM_HEATER / config.PWM_FAN.
        led_brightness / led_night_brightness: LED brightness by day / at night; night
        is the local time window led_night_start-led_night_end ('HH:MM', None = never),
        applied once the system has been up for led_night_delay seconds.
        """
        self.running = False
        
        # Initialize sensors based on configured types
        if config.DOME_TYPE == 'SHT40':
            self.dome = SHT40Sensor(config.DOME_BUS, config.DOME_ADDR)
        else:
            self.dome = SHT31Sensor(config.DOME_BUS, config.DOME_ADDR)
            
        self.body = BME280Sensor(config.BODY_BUS, config.BODY_ADDR)
        
        if config.ENVI_TYPE == 'SHT40':
            self.envi = SHT40Sensor(config.ENVI_BUS, config.ENVI_ADDR)
        else:
            self.envi = SHT31Sensor(config.ENVI_BUS, config.ENVI_ADDR)
            
        # Initialize actuators with inverted option
        self.heater = pwm_output(config.PWM_HEATER, inverted=config.PWM_HEATER_INVERTED)
        self.fan = pwm_output(config.PWM_FAN, inverted=config.PWM_FAN_INVERTED)
        self.heater_present = False
        # CPU fan and LED dimming are resolved in setup() (needs sysfs)
        self.cpu_fan_gpio = cpu_fan_gpio
        self.cpu_fan_pwm_gpio = cpu_fan_pwm_gpio
        self.cpu_fan = None
        self.cpu_fan_mode = None  # 'pwm', 'gpio' or None
        self.cpu_fan_full_temp = cpu_fan_full_temp
        self._cpu_fan_kick_until = 0.0
        self.last_cpu_fan_pwm = 0.0
        self.led_output = led_output
        self.led = None
        self.led_day_brightness = max(0.0, min(100.0, float(led_brightness)))
        self.led_night_brightness = max(0.0, min(100.0, float(led_night_brightness)))
        self.led_night_start = parse_hhmm(led_night_start)
        self.led_night_end = parse_hhmm(led_night_end)
        if self.led_night_start is None or self.led_night_end is None:
            self.led_night_start = self.led_night_end = None
        self.led_night_delay = float(led_night_delay)
        self.led_night = False      # night brightness in effect
        self.led_override = None    # manual brightness (%), None = schedule
        self.led_brightness = self.led_day_brightness  # brightness currently applied
        self.last_led_pwm = None
        self.cpu_fan_threshold = cpu_fan_threshold
        self.body_fan_threshold = body_fan_threshold
        
        # CPU fan hysteresis - 10% deadband
        self.cpu_fan_on_threshold = cpu_fan_threshold + (cpu_fan_threshold * 0.1)  # Turn ON at threshold + 10%
        self.cpu_fan_off_threshold = cpu_fan_threshold - (cpu_fan_threshold * 0.1)  # Turn OFF at threshold - 10%
        self.cpu_fan_state = False  # Track fan state for hysteresis
        self.pid = PIDController(config.KP, config.KI, config.KD, config.TARGET_TEMP)
        self.error_count = 0
        self.cpu_sensor = CPUSensor()
        self.fan_override = None  # Manual fan control override
        self.heater_override = None  # Manual heater control override
        self.cpu_fan_override = None  # Manual CPU fan control override (0-100 %, on/off mode: 0 or 100)
        self.board_variant = None  # BOARD_VARIANT from /amasc01.env
        
        # Failsafe state tracking
        self.failsafe_mode = False
        self.dome_available = False
        self.body_available = False
        self.envi_available = False

    def enter_failsafe_mode(self):
        """Enter failsafe mode - set all outputs to safe values"""
        if not self.failsafe_mode:
            logger.warning("Entering FAILSAFE mode - sensors unavailable")
            self.failsafe_mode = True
        
        # Set outputs to failsafe values
        self.heater.set_duty_cycle(config.FAILSAFE_HEATER_PWM)
        self.fan.set_duty_cycle(config.FAILSAFE_FAN_PWM)
        self.set_cpu_fan(self.failsafe_cpu_fan_pwm())

        self.last_heater_pwm = config.FAILSAFE_HEATER_PWM
        self.last_fan_pwm = config.FAILSAFE_FAN_PWM

        logger.info(f"Failsafe: Heater={config.FAILSAFE_HEATER_PWM}%, "
                   f"Fan={config.FAILSAFE_FAN_PWM}%, "
                   f"CPU_Fan={'ON' if config.FAILSAFE_CPU_FAN_STATE else 'OFF'}")

    def exit_failsafe_mode(self):
        """Exit failsafe mode - return to normal operation"""
        if self.failsafe_mode:
            logger.info("Exiting FAILSAFE mode - sensors recovered")
            self.failsafe_mode = False
            self.pid.reset()  # Reset PID to avoid integral windup

    def get_status(self):
        """Get current system status"""
        dome_temp = self.dome.last_valid_temp
        body_temp = self.body.last_valid_temp
        envi_temp = self.envi.last_valid_temp

        dome_humidity = getattr(self.dome, "last_valid_humidity", None)
        body_humidity = getattr(self.body, "last_valid_humidity", None)
        envi_humidity = getattr(self.envi, "last_valid_humidity", None)

        body_pressure = getattr(self.body, "last_valid_pressure", None)

        return {
            "dome_temp": dome_temp,
            "body_temp": body_temp,
            "envi_temp": envi_temp,
            "dome_humidity": dome_humidity,
            "body_humidity": body_humidity,
            "envi_humidity": envi_humidity,
            "body_pressure": body_pressure,
            "dome_dew_point": calculate_dew_point(dome_temp, dome_humidity),
            "body_dew_point": calculate_dew_point(body_temp, body_humidity),
            "envi_dew_point": calculate_dew_point(envi_temp, envi_humidity),
            "heater_pwm": getattr(self, 'last_heater_pwm', 0),
            "fan_pwm": getattr(self, 'last_fan_pwm', 0),
            "cpu_fan_state": getattr(self, 'last_cpu_fan_state', False),
            "target_temp": config.TARGET_TEMP,
            "cooling_min": config.COOLING_TEMP_MIN,
            "cooling_max": config.COOLING_TEMP_MAX,
            "fan_override": self.fan_override,
            "heater_override": self.heater_override,
            "cpu_fan_override": self.cpu_fan_override,
            "cpu_fan_present": self.cpu_fan is not None,
            "cpu_fan_pwm": self.last_cpu_fan_pwm,
            "cpu_fan_mode": self.cpu_fan_mode,
            "cpu_fan_full_temp": self.cpu_fan_full_temp,
            "led_dim_present": self.led is not None,
            "led_brightness": self.led_brightness if self.led is not None else None,
            "led_pwm": self.last_led_pwm,
            "led_override": self.led_override,
            "led_night": self.led_night,
            "led_day_brightness": self.led_day_brightness,
            "led_night_brightness": self.led_night_brightness,
            "led_night_start": self.led_night_start.strftime('%H:%M') if self.led_night_start else None,
            "led_night_end": self.led_night_end.strftime('%H:%M') if self.led_night_end else None,
            "led_night_delay": self.led_night_delay,
            "board_variant": self.board_variant,
            "pwm_heater": self.heater.label,
            "pwm_fan": self.fan.label,
            "pwm_led": self.led.label if self.led is not None else None,
            "heater_present": self.heater_present,
            "error_count": self.error_count,
            "cpu_temp": getattr(self, 'last_cpu_temp', None),
            "cpu_fan_threshold": self.cpu_fan_threshold,
            "body_fan_threshold": self.body_fan_threshold,
            "failsafe_mode": self.failsafe_mode,
            "dome_available": self.dome_available,
            "body_available": self.body_available,
            "envi_available": self.envi_available,
            "dome_healthy": self.dome.is_healthy(),
            "body_healthy": self.body.is_healthy(),
            "envi_healthy": self.envi.is_healthy(),
            "cpu_healthy": self.cpu_sensor.is_healthy(),
        }

    def set_target_temperature(self, temp):
        """Set target temperature"""

        config.TARGET_TEMP = float(temp)
        self.pid.target = config.TARGET_TEMP
        logger.info(f"Target temperature changed to {config.TARGET_TEMP}°C")

    def set_cooling_min(self, temp):
        """Set cooling minimum temperature"""

        config.COOLING_TEMP_MIN = float(temp)
        logger.info(f"Cooling min temperature changed to {config.COOLING_TEMP_MIN}°C")

    def set_cooling_max(self, temp):
        """Set cooling maximum temperature"""

        config.COOLING_TEMP_MAX = float(temp)
        logger.info(f"Cooling max temperature changed to {config.COOLING_TEMP_MAX}°C")

    def failsafe_cpu_fan_pwm(self):
        if self.cpu_fan_mode == 'pwm':
            return config.FAILSAFE_CPU_FAN_PWM
        return 100.0 if config.FAILSAFE_CPU_FAN_STATE else 0.0

    def cpu_fan_auto_pwm(self, cpu_temp):
        """Automatic CPU fan speed (%) from CPU temperature.

        The fan starts at threshold + 10 % and stops below threshold - 10 %
        (hysteresis). While running in PWM mode the speed rises linearly from
        CPU_FAN_MIN_PWM at the stop temperature to 100 % at cpu_fan_full_temp;
        in on/off mode it runs at 100 %.
        """
        if self.cpu_fan_state:
            if cpu_temp is None or cpu_temp < self.cpu_fan_off_threshold:
                self.cpu_fan_state = False
        elif cpu_temp is not None and cpu_temp >= self.cpu_fan_on_threshold:
            self.cpu_fan_state = True

        if not self.cpu_fan_state:
            return 0.0
        if self.cpu_fan_mode != 'pwm':
            return 100.0
        span = self.cpu_fan_full_temp - self.cpu_fan_off_threshold
        if span <= 0:
            return 100.0
        ratio = max(0.0, min(1.0, (cpu_temp - self.cpu_fan_off_threshold) / span))
        return config.CPU_FAN_MIN_PWM + ratio * (100.0 - config.CPU_FAN_MIN_PWM)

    def set_cpu_fan(self, percent):
        """Drive the CPU fan (0-100 %). On/off mode switches on for any value > 0.

        A fan starting from standstill at a low duty cycle may not spin up, so in
        PWM mode it gets 100 % for CPU_FAN_KICK_TIME first.
        """
        percent = max(0.0, min(100.0, float(percent)))
        if self.cpu_fan_mode == 'pwm':
            now = time.monotonic()
            if 0.0 < percent < 100.0 and self.last_cpu_fan_pwm == 0.0:
                self._cpu_fan_kick_until = now + config.CPU_FAN_KICK_TIME
            output = 100.0 if (percent > 0.0 and now < self._cpu_fan_kick_until) else percent
            self.cpu_fan.set_duty_cycle(output)
        elif self.cpu_fan_mode == 'gpio':
            self.cpu_fan.set_state(percent > 0.0)
            percent = 100.0 if percent > 0.0 else 0.0
        else:
            return
        self.last_cpu_fan_pwm = percent
        self.last_cpu_fan_state = percent > 0.0

    def set_led_brightness(self, percent):
        """Set LED brightness (0-100 %, perceived), applied immediately"""
        self.led_brightness = max(0.0, min(100.0, float(percent)))
        if self.led is None:
            return False
        duty = 100.0 * (self.led_brightness / 100.0) ** config.LED_GAMMA
        if not self.led.set_duty_cycle(duty):
            return False
        self.last_led_pwm = duty
        logger.info(f"LED brightness {self.led_brightness:g}% (duty {duty:.2f}%)")
        return True

    def led_scheduled_brightness(self, now=None, uptime=None):
        """Brightness by the day/night schedule; updates self.led_night"""
        if self.led_night_start is None:
            self.led_night = False
        else:
            now = now or datetime.datetime.now().time()
            uptime = system_uptime() if uptime is None else uptime
            self.led_night = (uptime >= self.led_night_delay and
                              in_time_window(now, self.led_night_start, self.led_night_end))
        return self.led_night_brightness if self.led_night else self.led_day_brightness

    def update_led(self):
        """Apply manual or scheduled LED brightness (called every loop)"""
        if self.led is None:
            return
        scheduled = self.led_scheduled_brightness()
        target = self.led_override if self.led_override is not None else scheduled
        if target != self.led_brightness or self.last_led_pwm is None:
            self.set_led_brightness(target)

    def _setup_cpu_fan(self):
        """Pick the CPU fan driver: pwm-gpio chip if present, else sysfs GPIO on/off"""
        if self.cpu_fan_pwm_gpio is not None:
            chip = find_pwmchip(self.cpu_fan_pwm_gpio)
            if chip is not None:
                self.cpu_fan = PWMController(0, chip=chip)
                self.cpu_fan_mode = 'pwm'
                logger.info(f"CPU fan: software PWM on GPIO{self.cpu_fan_pwm_gpio} ({chip.name})")
                return self.cpu_fan.setup()
            logger.warning(f"CPU fan: no pwm-gpio chip for GPIO{self.cpu_fan_pwm_gpio} "
                           f"(dtoverlay=pwm-gpio,gpio={self.cpu_fan_pwm_gpio} not loaded - reboot needed?)")
        if self.cpu_fan_gpio:
            self.cpu_fan = GPIOController(self.cpu_fan_gpio)
            self.cpu_fan_mode = 'gpio'
            logger.info(f"CPU fan: on/off on sysfs GPIO{self.cpu_fan_gpio}")
            return self.cpu_fan.setup()
        logger.info("CPU fan: not configured")
        return True

    def _setup_led(self):
        """LED dimming; failures are not fatal"""
        if self.led_output is None:
            return
        led = pwm_output(self.led_output, period_ns=config.LED_PWM_PERIOD_NS)
        if not led.setup():
            logger.warning("LED dimming: PWM setup failed, LED brightness not controlled")
            return
        self.led = led
        schedule = (f"night {self.led_night_brightness:g}% "
                    f"{self.led_night_start:%H:%M}-{self.led_night_end:%H:%M} "
                    f"after {self.led_night_delay:g} s uptime" if self.led_night_start else "no night dimming")
        logger.info(f"LED dimming: {led.label} ({led.base_path.name}), "
                    f"day {self.led_day_brightness:g}%, {schedule}")
        self.update_led()

    def setup(self):
        """Initialize all components"""
        logger.info("Initializing thermal control system...")

        # Try to connect to all sensors, but don't fail if some are unavailable
        self.dome_available = self.dome.connect()
        if not self.dome_available:
            logger.warning("DOME sensor not available - will run in failsafe mode")
            
        self.body_available = self.body.connect()
        if not self.body_available:
            logger.warning("BODY sensor not available - will run in failsafe mode")
            
        self.envi_available = self.envi.connect()
        if not self.envi_available:
            logger.warning("ENVI sensor not available - monitoring only")

        # Fans must work. A heater that cannot be driven (e.g. software PWM before
        # the reboot that loads its overlay) stays off, which is safe - keep cooling.
        self.heater_present = self.heater.setup()
        if not self.heater_present:
            logger.error(f"Heater output {self.heater.label} not available - heater stays OFF")
        fan_ok = self.fan.setup()

        cpu_fan_ok = self._setup_cpu_fan()
        self._setup_led()

        if not (fan_ok and cpu_fan_ok):
            logger.error("Failed to initialize actuators - cannot continue")
            return False

        # If no sensors available, enter failsafe immediately
        if not (self.dome_available or self.body_available):
            logger.warning("No critical sensors available - starting in failsafe mode")
            self.enter_failsafe_mode()

        logger.info("Initialization complete")
        return True

    def safe_shutdown(self):
        """Safely shutdown all outputs"""
        logger.info("Performing safe shutdown...")
        self.heater.disable()
        self.fan.disable()
        if self.cpu_fan:
            self.cpu_fan.disable()
        # LED dimming is left as it is: the LEDs keep their brightness until the
        # service sets it again (a disabled pwm-gpio output would switch them off).
        self.dome.close()
        self.body.close()
        self.envi.close()
        logger.info("Safe shutdown complete")

    def calculate_fan_speed(self, temperature):
        """Calculate fan speed based on temperature (linear mapping)"""
        if temperature <= config.COOLING_TEMP_MIN:
            return 0.0
        elif temperature >= config.COOLING_TEMP_MAX:
            return 100.0
        else:
            # Linear interpolation between min and max
            ratio = (temperature - config.COOLING_TEMP_MIN) / (config.COOLING_TEMP_MAX - config.COOLING_TEMP_MIN)
            return ratio * 100.0

    def run(self):
        """Main control loop"""
        self.running = True
        logger.info("Starting thermal control loop...")

        try:
            while self.running:
                # Read sensors
                dome_temp = None
                body_temp = None
                
                if self.dome_available:
                    dome_temp = self.dome.read_temperature()
                    if dome_temp is None:
                        self.error_count += 1
                        logger.warning(f"DOME read failed (errors: {self.error_count}/{config.MAX_CONSECUTIVE_ERRORS})")
                        if self.error_count >= config.MAX_CONSECUTIVE_ERRORS:
                            logger.error("DOME sensor failed - marking as unavailable")
                            self.dome_available = False
                            self.error_count = 0
                    else:
                        self.error_count = 0

                if self.body_available:
                    body_temp = self.body.read_temperature()
                    if body_temp is None:
                        logger.warning("BODY sensor read failed - marking as unavailable")
                        self.body_available = False

                # Read ENVI sensor (environment monitoring only)
                if self.envi_available:
                    envi_temp = self.envi.read_temperature()
                    if envi_temp is None:
                        logger.warning("ENVI sensor read failed")
                        # Don't mark as unavailable since it's monitoring only

                # Read CPU temperature
                cpu_temp = self.cpu_sensor.read_temperature()
                self.last_cpu_temp = cpu_temp

                # Check if we should be in failsafe mode
                if not self.dome_available and not self.body_available:
                    self.enter_failsafe_mode()
                else:
                    # Try to exit failsafe if sensors recovered
                    if self.failsafe_mode and (self.dome_available or self.body_available):
                        self.exit_failsafe_mode()

                # Control heating based on DOME
                if self.failsafe_mode:
                    # In failsafe, outputs already set
                    pass
                elif dome_temp is not None:
                    if self.heater_override is not None:
                        heater_pwm = self.heater_override
                    else:
                        heater_pwm = self.pid.update(dome_temp)
                    self.heater.set_duty_cycle(heater_pwm)
                    self.last_heater_pwm = heater_pwm
                    logger.info(f"DOME: {dome_temp:.2f}°C | Heater: {heater_pwm:.1f}%")
                else:
                    # If DOME sensor unavailable, use override or failsafe heater value
                    if self.heater_override is not None:
                        heater_pwm = self.heater_override
                    else:
                        heater_pwm = config.FAILSAFE_HEATER_PWM
                    self.heater.set_duty_cycle(heater_pwm)
                    self.last_heater_pwm = heater_pwm
                    logger.warning(f"Heater set to {heater_pwm:.1f}% (DOME unavailable)")

                # Control cooling based on BODY
                if self.failsafe_mode:
                    # In failsafe, outputs already set
                    pass
                elif body_temp is not None:
                    if self.fan_override is not None:
                        fan_pwm = self.fan_override
                    else:
                        fan_pwm = self.calculate_fan_speed(body_temp)
                    self.fan.set_duty_cycle(fan_pwm)
                    self.last_fan_pwm = fan_pwm

                    # CPU fan - based on CPU temperature only
                    cpu_temp_str = f"{cpu_temp:.2f}°C" if cpu_temp is not None else "N/A"
                    if self.cpu_fan:
                        cpu_fan_pwm = self.cpu_fan_auto_pwm(cpu_temp)
                        if self.cpu_fan_override is not None:
                            cpu_fan_pwm = self.cpu_fan_override
                        self.set_cpu_fan(cpu_fan_pwm)
                        logger.info(
                            f"BODY: {body_temp:.2f}°C | CPU: {cpu_temp_str} | "
                            f"Fan: {fan_pwm:.1f}% | CPU Fan: {self.last_cpu_fan_pwm:.0f}%"
                        )
                    else:
                        logger.info(f"BODY: {body_temp:.2f}°C | CPU: {cpu_temp_str} | Fan: {fan_pwm:.1f}%")
                else:
                    # If BODY sensor unavailable, use failsafe fan value
                    self.fan.set_duty_cycle(config.FAILSAFE_FAN_PWM)
                    self.last_fan_pwm = config.FAILSAFE_FAN_PWM
                    self.set_cpu_fan(self.failsafe_cpu_fan_pwm())
                    logger.warning(f"Fan set to failsafe {config.FAILSAFE_FAN_PWM}% (BODY unavailable)")

                # LED brightness (day/night schedule or manual), independent of sensors
                self.update_led()

                # Save status to file
                try:
                    with open(config.STATUS_PATH, "w") as f:
                        json.dump(self.get_status(), f, indent=2)
                except Exception:
                    # Avoid crashing the control loop on status write issues
                    pass

                # Sleep before next iteration
                time.sleep(1.0)

        except KeyboardInterrupt:
            logger.info("Received interrupt signal")
            return True
        except Exception as e:
            logger.error(f"Unexpected error in control loop: {e}")
            return False
        finally:
            self.safe_shutdown()
