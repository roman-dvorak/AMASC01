"""
Configuration constants for thermal control system
"""
from pathlib import Path

# Target temperatures
TARGET_TEMP = 20.0  # Target temperature for DOME sensor (°C)
COOLING_TEMP_MIN = 10.0  # Temperature for 0% fan speed
COOLING_TEMP_MAX = 40.0  # Temperature for 100% fan speed
CPU_FAN_THRESHOLD = 60.0  # CPU temperature to turn on CPU fan (°C)
CPU_FAN_FULL_TEMP = 70.0  # CPU temperature for 100% CPU fan speed (°C), PWM mode only
BODY_FAN_THRESHOLD = 35.0  # BODY temperature to turn on CPU fan (°C)

# I2C Configuration - Sensor locations
# DOME - Camera dome with heater (SHT31)
DOME_BUS = 10
DOME_ADDR = 0x44
DOME_TYPE = 'SHT40'

# BODY - Camera body with fan (BME280)
BODY_BUS = 1
BODY_ADDR = 0x76
BODY_TYPE = 'BME280'

# ENVI - Environment sensor, no actuator (SHT31)
ENVI_BUS = 1
ENVI_ADDR = 0x44
ENVI_TYPE = 'SHT40'

# PWM Configuration
# Output specs: "pwmN" = SoC hardware PWM channel N (GPIO12 = pwm0, GPIO13 = pwm1),
#               "gpioN" = software PWM, kernel pwm-gpio on GPIO N (dtoverlay=pwm-gpio,gpio=N)
PWM_HEATER = "pwm0"  # DOME heating (AMRPI4HAT01A-C)
PWM_FAN = "pwm1"     # BODY fan (AMRPI4HAT01A-C)
LED_DIM = None       # LED dimming, None = not wired (AMRPI4HAT01A-D)
PWM_HEATER_INVERTED = False  # If True, 100% = OFF, 0% = ON
PWM_FAN_INVERTED = False     # If True, 100% = OFF, 0% = ON
PWM_SYSFS = Path("/sys/class/pwm")
PWM_PERIOD_NS = 20_000_000   # 50 Hz for heater and fans

# Software PWM (kernel pwm-gpio driver, 'dtoverlay=pwm-gpio,gpio=N' in config.txt)
CPU_FAN_PWM_GPIO = 6         # CPU fan (J6), all AMRPI4HAT01 revisions
CPU_FAN_MIN_PWM = 30.0       # lowest duty cycle at which the fan still spins reliably (%)
CPU_FAN_KICK_TIME = 1.0      # full power for this long when the fan starts from standstill (s)
LED_PWM_PERIOD_NS = 2_000_000  # 500 Hz, no visible flicker
LED_BRIGHTNESS = 100.0       # default LED brightness (%), daytime
LED_NIGHT_BRIGHTNESS = 10.0  # LED brightness at night (%), 0 = off
LED_NIGHT_START = "18:00"    # night window in local time (may cross midnight), None = no night dimming
LED_NIGHT_END = "07:00"
LED_NIGHT_DELAY = 300.0      # full LED brightness for this long after boot, also at night (s)
LED_GAMMA = 2.2              # perceived brightness -> duty cycle

# Board variants (BOARD_VARIANT in /amasc01.env): outputs that differ from the defaults above
BOARD_OUTPUTS = {
    "AMRPI4HAT01D": {"heater": "pwm1", "fan": "pwm0"},
    # heater on GPIO26 (software PWM), LED dimming (AMHATLED01, J8 pin 7) on GPIO13 = PWM1
    "AMRPI4HAT01E": {"heater": "gpio26", "fan": "pwm0", "led": "pwm1"},
}

# PID Parameters
KP = 10.0  # Proportional gain
KI = 0.5   # Integral gain
KD = 2.0   # Derivative gain

# Safety limits
MAX_TEMP = 70.0  # Maximum safe temperature
MIN_TEMP = -20.0  # Minimum valid temperature
MAX_CONSECUTIVE_ERRORS = 5
SENSOR_TIMEOUT = 10  # seconds

# Failsafe mode - values to use when sensors fail
FAILSAFE_HEATER_PWM = 0.0      # Heater OFF for safety
FAILSAFE_FAN_PWM = 100.0       # Fan FULL for cooling
FAILSAFE_CPU_FAN_STATE = True  # CPU fan ON for safety
FAILSAFE_CPU_FAN_PWM = 100.0   # CPU fan FULL (PWM mode)

# Socket configuration
SOCKET_PATH = "/var/run/thermal-control.sock"
STATUS_PATH = "/var/run/thermal-control-status.json"

# Available sensor types:
#   'SHT31'  - SHT31 temperature and humidity sensor
#   'SHT40'  - SHT40 temperature and humidity sensor (improved version)
#   'BME280' - BME280 temperature, humidity, and pressure sensor
#
# To use SHT40 for DOME and/or ENVI sensors, change DOME_TYPE and/or ENVI_TYPE to 'SHT40'
# The controller will automatically instantiate the correct sensor class based on the type.
