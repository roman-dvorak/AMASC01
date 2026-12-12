#!/usr/bin/env python3
"""
CLI tool for controlling thermal control system via Unix socket
"""

import socket
import json
import sys
import argparse
import time

SOCKET_PATH = "/var/run/thermal-control.sock"
STATUS_PATH = "/var/run/thermal-control-status.json"


def send_command(command):
    """Send command to thermal control daemon"""
    try:
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.connect(SOCKET_PATH)
        client.send(json.dumps(command).encode('utf-8'))
        response = client.recv(4096).decode('utf-8')
        client.close()
        return json.loads(response)
    except FileNotFoundError:
        print(f"Error: Socket {SOCKET_PATH} not found. Is the service running?")
        sys.exit(1)
    except Exception as e:
        print(f"Error communicating with daemon: {e}")
        sys.exit(1)


def read_status_file():
    """Read status from JSON file"""
    try:
        with open(STATUS_PATH, 'r') as f:
            return json.load(f)
    except FileNotFoundError:
        print(f"Error: Status file {STATUS_PATH} not found. Is the service running?")
        sys.exit(1)
    except Exception as e:
        print(f"Error reading status file: {e}")
        sys.exit(1)


def format_board(status):
    """Board variant with PWM channel mapping"""
    variant = status.get('board_variant') or "not set (BOARD_VARIANT in /amasc01.env)"
    if status.get('pwm_heater') is None:
        return variant
    label = lambda v: f"PWM{v}" if isinstance(v, int) else str(v)  # older daemons report channel numbers
    text = f"heater {label(status['pwm_heater'])}, fan {label(status['pwm_fan'])}"
    if status.get('pwm_led'):
        text += f", LED {status['pwm_led']}"
    if status.get('heater_present') is False:
        text += ", HEATER OUTPUT MISSING"
    return f"{variant} ({text})"


def format_cpu_fan(status):
    """CPU fan output: speed in PWM mode, ON/OFF otherwise"""
    mode = status.get('cpu_fan_mode')
    if mode is None and 'cpu_fan_mode' in status:
        return "not configured"
    if mode == 'pwm':
        return f"{status.get('cpu_fan_pwm', 0):.0f}%"
    return 'ON' if status.get('cpu_fan_state') else 'OFF'


def cmd_status(args):
    """Get system status"""
    if args.from_file:
        status = read_status_file()
    else:
        status = send_command({"command": "status"})

    if "error" in status:
        print(f"Error: {status['error']}")
        return

    def fmt(value):
        """Format numeric values nicely for CLI output."""
        if isinstance(value, (int, float)):
            return f"{value:.2f}"
        if value is None:
            return "N/A"
        return str(value)

    print("=" * 60)
    print("  Thermal Control System Status")
    print("=" * 60)
    print(f"Board variant:    {format_board(status)}")
    
    # DOME Section
    print("\n[DOME - Camera Dome with Heater]")
    print(f"  Temperature:    {fmt(status.get('dome_temp'))}°C")
    print(f"  Humidity:       {fmt(status.get('dome_humidity'))}%")
    print(f"  Dew Point:      {fmt(status.get('dome_dew_point'))}°C")
    print(f"  Heater PWM:     {status.get('heater_pwm', 0):.1f}%", end="")
    if status.get('heater_override') is not None:
        print(f" (MANUAL: {fmt(status['heater_override'])}%)")
    else:
        print(" (AUTO)")
    
    # BODY Section
    print("\n[BODY - Camera Body with Fan]")
    print(f"  Temperature:    {fmt(status.get('body_temp'))}°C")
    print(f"  Humidity:       {fmt(status.get('body_humidity'))}%")
    print(f"  Dew Point:      {fmt(status.get('body_dew_point'))}°C")
    print(f"  Pressure:       {fmt(status.get('body_pressure'))} hPa")
    print(f"  Cooling Fan:    {status.get('fan_pwm', 0):.1f}%", end="")
    if status.get('fan_override') is not None:
        print(f" (MANUAL: {fmt(status['fan_override'])}%)")
    else:
        print(" (AUTO)")
    
    # CPU Section
    print("\n[CPU - Compute Module]")
    print(f"  Temperature:    {fmt(status.get('cpu_temp'))}°C")
    print(f"  CPU Fan:        {format_cpu_fan(status)}", end="")
    if status.get('cpu_fan_override') is not None:
        print(f" (MANUAL: {fmt(status['cpu_fan_override'])}%)")
    else:
        print(" (AUTO)")

    # LED Section
    if status.get('led_dim_present'):
        print("\n[LED - AMHATLED01]")
        print(f"  Brightness:     {status.get('led_brightness', 0):.0f}% (PWM {status.get('led_pwm') or 0:.1f}%)", end="")
        if status.get('led_override') is not None:
            print(" (MANUAL)")
        else:
            print(f" (AUTO, {'night' if status.get('led_night') else 'day'})")
        if status.get('led_night_start'):
            print(f"  Schedule:       day {status.get('led_day_brightness') or 0:g}%, night "
                  f"{status.get('led_night_brightness') or 0:g}% {status['led_night_start']}-{status.get('led_night_end')}"
                  f" (after {status.get('led_night_delay', 0):.0f} s uptime)")
        else:
            print(f"  Schedule:       {status.get('led_day_brightness') or 0:g}%, no night dimming")
    
    # ENVI Section
    print("\n[ENVI - Environment Sensor]")
    print(f"  Temperature:    {fmt(status.get('envi_temp'))}°C")
    print(f"  Humidity:       {fmt(status.get('envi_humidity'))}%")
    print(f"  Dew Point:      {fmt(status.get('envi_dew_point'))}°C")
    
    # Control Parameters
    print("\n[Control Parameters]")
    print(f"  Target Temp:    {fmt(status.get('target_temp'))}°C (DOME)")
    print(f"  Cooling Range:  {fmt(status.get('cooling_min'))}°C - {fmt(status.get('cooling_max'))}°C (BODY)")
    print(f"  CPU Fan Thresh: {fmt(status.get('cpu_fan_threshold'))}°C", end="")
    if status.get('cpu_fan_mode') == 'pwm':
        print(f" (100% at {fmt(status.get('cpu_fan_full_temp'))}°C)")
    else:
        print()
    print(f"  Body Fan Thresh:{fmt(status.get('body_fan_threshold'))}°C")
    print(f"  Error Count:    {status.get('error_count', 0)}")
    
    print("=" * 60)



def cmd_set_target(args):
    """Set target temperature"""
    response = send_command({"command": "set-target", "temperature": args.temperature})
    if "error" in response:
        print(f"Error: {response['error']}")
    else:
        print(f"Target temperature set to {response['target_temp']}°C")


def cmd_set_cooling(args):
    """Set cooling temperature range"""
    command = {"command": "set-cooling"}
    if args.min is not None:
        command["min"] = args.min
    if args.max is not None:
        command["max"] = args.max

    response = send_command(command)
    if "error" in response:
        print(f"Error: {response['error']}")
    else:
        print(f"Cooling range set to {response['cooling_min']}°C - {response['cooling_max']}°C")


def cmd_heater_override(args):
    """Override heater power"""
    response = send_command({"command": "heater-override", "percent": args.percent})
    if "error" in response:
        print(f"Error: {response['error']}")
    else:
        print(f"Heater manually set to {response['heater_override']}%")


def cmd_heater_auto(args):
    """Return heater to automatic control"""
    response = send_command({"command": "heater-auto"})
    if "error" in response:
        print(f"Error: {response['error']}")
    else:
        print("Heater returned to automatic control")


def cmd_fan_override(args):
    """Override fan speed"""
    response = send_command({"command": "fan-override", "percent": args.percent})
    if "error" in response:
        print(f"Error: {response['error']}")
    else:
        print(f"Fan manually set to {response['fan_override']}%")


def cmd_fan_auto(args):
    """Return fan to automatic control"""
    response = send_command({"command": "fan-auto"})
    if "error" in response:
        print(f"Error: {response['error']}")
    else:
        print("Fan returned to automatic control")


def parse_cpu_fan_value(value):
    """'on' / 'off' / percentage -> percent"""
    value = value.strip().lower()
    if value == "on":
        return 100.0
    if value == "off":
        return 0.0
    try:
        percent = float(value.rstrip("%"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{value}' is not on, off or 0-100")
    if not 0.0 <= percent <= 100.0:
        raise argparse.ArgumentTypeError(f"{percent:g} is not within 0-100")
    return percent


def cmd_cpu_fan_override(args):
    """Override CPU fan speed"""
    response = send_command({"command": "cpu-fan-override", "percent": args.value})
    if "error" in response:
        print(f"Error: {response['error']}")
    elif response.get('cpu_fan_mode') == 'gpio':
        print(f"CPU fan manually set to {'ON' if response['cpu_fan_override'] else 'OFF'} (on/off only)")
    else:
        print(f"CPU fan manually set to {response['cpu_fan_override']:g}%")


def cmd_led_brightness(args):
    """Set LED brightness manually"""
    response = send_command({"command": "led-brightness", "percent": args.percent})
    if "error" in response:
        print(f"Error: {response['error']}")
    else:
        print(f"LED brightness manually set to {response['led_brightness']:g}% (led-auto returns to the schedule)")


def cmd_led_auto(args):
    """Return LEDs to the day/night schedule"""
    response = send_command({"command": "led-auto"})
    if "error" in response:
        print(f"Error: {response['error']}")
    else:
        print(f"LEDs follow the day/night schedule ({'night' if response['led_night'] else 'day'}, "
              f"{response['led_brightness']:g}%)")


def cmd_cpu_fan_auto(args):
    """Return CPU fan to automatic control"""
    response = send_command({"command": "cpu-fan-auto"})
    if "error" in response:
        print(f"Error: {response['error']}")
    else:
        print("CPU fan returned to automatic control")


def cmd_set_pid(args):
    """Set PID parameters"""
    command = {"command": "set-pid"}
    if args.kp is not None:
        command["kp"] = args.kp
    if args.ki is not None:
        command["ki"] = args.ki
    if args.kd is not None:
        command["kd"] = args.kd

    response = send_command(command)
    if "error" in response:
        print(f"Error: {response['error']}")
    else:
        print(f"PID parameters: Kp={response['kp']}, Ki={response['ki']}, Kd={response['kd']}")


# Plausible ranges for sensor values (min, max)
SENSOR_CHECKS = [
    # (label, status key, unit, min, max)
    ("DOME temperature", "dome_temp", "°C", -40.0, 85.0),
    ("DOME humidity", "dome_humidity", "%", 0.0, 100.0),
    ("BODY temperature", "body_temp", "°C", -40.0, 85.0),
    ("BODY humidity", "body_humidity", "%", 0.0, 100.0),
    ("BODY pressure", "body_pressure", "hPa", 500.0, 1100.0),
    ("ENVI temperature", "envi_temp", "°C", -40.0, 85.0),
    ("ENVI humidity", "envi_humidity", "%", 0.0, 100.0),
    ("CPU temperature", "cpu_temp", "°C", 0.0, 100.0),
]


class HardwareTest:
    """Interactive hardware test: fans, sensors, heater"""

    def __init__(self, args):
        self.args = args
        self.results = []  # (name, "PASS"/"FAIL"/"SKIP", detail)
        self.led_restore = None  # after the LED test: "auto" or manual brightness

    def result(self, name, state, detail=""):
        self.results.append((name, state, detail))
        print(f"  -> {state}: {name}" + (f" ({detail})" if detail else ""))

    @staticmethod
    def ask(question):
        """Ask yes/no question, return True for yes"""
        while True:
            try:
                answer = input(f"  ? {question} [y/n]: ").strip().lower()
            except EOFError:
                print()
                return False
            if answer in ("y", "yes", "a", "ano"):
                return True
            if answer in ("n", "no", "ne"):
                return False

    @staticmethod
    def command(command):
        response = send_command(command)
        if "error" in response:
            raise RuntimeError(response["error"])
        return response

    @staticmethod
    def status():
        return send_command({"command": "status"})

    def wait_applied(self, key, value, timeout=5.0):
        """Wait until the daemon control loop applies the requested output value"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            current = self.status().get(key)
            if isinstance(value, bool):
                if bool(current) == value:
                    return True
            elif current is not None and abs(current - value) < 0.5:
                return True
            time.sleep(0.5)
        return False

    def restore(self):
        """Return all outputs to automatic control"""
        for command in ("heater-auto", "fan-auto", "cpu-fan-auto"):
            try:
                send_command({"command": command})
            except SystemExit:
                pass
        if self.led_restore is not None:
            try:
                if self.led_restore == "auto":
                    send_command({"command": "led-auto"})
                else:
                    send_command({"command": "led-brightness", "percent": self.led_restore})
            except SystemExit:
                pass

    # ------------------------------------------------------------------
    def test_leds(self):
        print("\n[2/4] LED dimming")
        status = self.status()
        if not status.get("led_dim_present"):
            self.result("LED dimming", "SKIP", "not available on this board (AMRPI4HAT01E only)")
            return
        override = status.get("led_override")
        self.led_restore = "auto" if override is None else override
        for percent in (100, 30, 5, 0):
            self.command({"command": "led-brightness", "percent": percent})
            print(f"    LEDs {percent:3d}%")
            time.sleep(self.args.fan_step_time)
        if self.ask("Did the POWER LED dim step by step and then go off?"):
            self.result("LED dimming", "PASS")
        else:
            self.result("LED dimming", "FAIL", "LEDs did not dim")

    # ------------------------------------------------------------------
    def test_fans(self):
        print("\n[1/4] Fans")
        status = self.status()
        if status.get("failsafe_mode") or not status.get("body_available"):
            # The daemon ignores manual fan control without BODY sensor
            self.result("Fans", "FAIL", "BODY sensor unavailable / failsafe mode, manual fan control not possible")
            return
        cpu_fan = status.get("cpu_fan_present", False)

        print("  Stopping all fans...")
        self.command({"command": "fan-override", "percent": 0})
        if cpu_fan:
            self.command({"command": "cpu-fan-override", "percent": 0})
        time.sleep(self.args.fan_step_time)
        if self.ask("Are all fans stopped?"):
            self.result("Fans off", "PASS")
        else:
            self.result("Fans off", "FAIL", "fan running at 0%")

        if cpu_fan and status.get("cpu_fan_mode") == "pwm":
            print("  Ramping CPU fan up...")
            applied = True
            for percent in (30, 50, 75, 100):
                self.command({"command": "cpu-fan-override", "percent": percent})
                applied &= self.wait_applied("cpu_fan_pwm", percent)
                print(f"    CPU fan {percent:3d}%")
                time.sleep(self.args.fan_step_time)
            if not applied:
                self.result("CPU fan", "FAIL", "daemon did not apply CPU fan PWM")
            elif self.ask("Did the CPU fan start at 30 % and gradually speed up?"):
                self.result("CPU fan", "PASS")
            else:
                self.result("CPU fan", "FAIL", "did not start or did not speed up")
            self.command({"command": "cpu-fan-override", "percent": 0})
        elif cpu_fan:
            print("  Turning CPU fan ON...")
            self.command({"command": "cpu-fan-override", "percent": 100})
            if not self.wait_applied("cpu_fan_state", True):
                self.result("CPU fan", "FAIL", "daemon did not apply CPU fan state")
            elif self.ask("Is the CPU fan spinning?"):
                self.result("CPU fan", "PASS")
            else:
                self.result("CPU fan", "FAIL", "not spinning")
            self.command({"command": "cpu-fan-override", "percent": 0})
        else:
            self.result("CPU fan", "SKIP", "CPU fan not configured")

        print("  Ramping BODY fan up...")
        applied = True
        for percent in (20, 40, 60, 80, 100):
            self.command({"command": "fan-override", "percent": percent})
            applied &= self.wait_applied("fan_pwm", percent)
            print(f"    BODY fan {percent:3d}%")
            time.sleep(self.args.fan_step_time)
        if not applied:
            self.result("BODY fan", "FAIL", "daemon did not apply fan PWM")
        elif self.ask("Did the BODY fan gradually speed up?"):
            self.result("BODY fan", "PASS")
        else:
            self.result("BODY fan", "FAIL", "did not speed up")
        self.command({"command": "fan-override", "percent": 0})

        if cpu_fan:
            self.command({"command": "cpu-fan-auto"})
        self.command({"command": "fan-auto"})

    # ------------------------------------------------------------------
    def test_sensors(self):
        print("\n[3/4] Sensors")
        status = self.status()

        for name in ("dome", "body", "envi", "cpu"):
            available = status.get(f"{name}_available", True)
            healthy = status.get(f"{name}_healthy")
            if not available:
                self.result(f"{name.upper()} sensor", "FAIL", "not available")
            elif healthy is False:
                self.result(f"{name.upper()} sensor", "FAIL", "no fresh reading")
            else:
                self.result(f"{name.upper()} sensor", "PASS")

        for label, key, unit, vmin, vmax in SENSOR_CHECKS:
            value = status.get(key)
            if value is None:
                self.result(label, "FAIL", "no value")
            elif not vmin <= value <= vmax:
                self.result(label, "FAIL", f"{value:.1f} {unit} out of range {vmin:g}..{vmax:g} {unit}")
            else:
                self.result(label, "PASS", f"{value:.1f} {unit}")

        if status.get("failsafe_mode"):
            self.result("Failsafe mode", "FAIL", "daemon is in failsafe mode")
        if status.get("error_count", 0):
            self.result("Read errors", "FAIL", f"error count {status['error_count']}")

    # ------------------------------------------------------------------
    def test_heater(self):
        args = self.args
        print("\n[4/4] Heater")
        status = self.status()
        start_temp = status.get("dome_temp")
        if not status.get("dome_available") or start_temp is None or status.get("failsafe_mode"):
            self.result("Heater", "FAIL", "DOME sensor unavailable, cannot measure heating")
            return
        if start_temp > args.max_start_temp:
            self.result("Heater", "SKIP",
                        f"DOME {start_temp:.1f}°C is above {args.max_start_temp:.1f}°C, heating test not started")
            return
        target = start_temp + args.heat_delta
        if target > args.max_temp:
            self.result("Heater", "FAIL", f"target {target:.1f}°C exceeds max {args.max_temp:.1f}°C")
            return

        print(f"  Heater {args.heat_power:g}%, waiting for DOME {start_temp:.1f}°C -> {target:.1f}°C "
              f"(timeout {args.heat_timeout:.0f} s, Ctrl+C to abort)")
        self.command({"command": "heater-override", "percent": args.heat_power})
        if not self.wait_applied("heater_pwm", args.heat_power):
            self.result("Heater", "FAIL", "daemon did not apply heater PWM")
            return

        start = time.time()
        response_time = None
        while True:
            time.sleep(args.heat_interval)
            elapsed = time.time() - start
            status = self.status()
            temp = status.get("dome_temp")
            if not status.get("dome_available") or temp is None:
                self.result("Heater", "FAIL", f"DOME sensor lost after {elapsed:.0f} s")
                return
            rise = temp - start_temp
            rate = rise / elapsed * 60.0
            if response_time is None and rise >= 1.0:
                response_time = elapsed
            print(f"    [{int(elapsed) // 60:02d}:{int(elapsed) % 60:02d}] DOME {temp:5.1f}°C "
                  f"({rise:+.1f}°C, {rate:.2f}°C/min)")

            if temp >= args.max_temp:
                self.result("Heater", "FAIL", f"DOME reached max {args.max_temp:.1f}°C")
                return
            if rise >= args.heat_delta:
                self.result("Heater", "PASS",
                            f"+{rise:.1f}°C in {elapsed:.0f} s ({rate:.2f}°C/min)"
                            + (f", +1°C after {response_time:.0f} s" if response_time is not None else ""))
                return
            if elapsed >= args.heat_timeout:
                self.result("Heater", "FAIL",
                            f"only +{rise:.1f}°C in {elapsed:.0f} s ({rate:.2f}°C/min)")
                return

    # ------------------------------------------------------------------
    def run(self):
        print("=" * 60)
        print("  Thermal Control Hardware Test")
        print("=" * 60)
        print("Outputs are controlled manually during the test and returned")
        print("to automatic control at the end.")
        self.board = format_board(self.status())
        print(f"\nBoard variant: {self.board}")

        try:
            if not self.args.skip_fans:
                self.test_fans()
            if not self.args.skip_leds:
                self.test_leds()
            if not self.args.skip_sensors:
                self.test_sensors()
            if not self.args.skip_heater:
                self.test_heater()
        except KeyboardInterrupt:
            print()
            self.result("Test", "FAIL", "aborted by user")
        except RuntimeError as e:
            self.result("Test", "FAIL", str(e))
        finally:
            self.restore()

        print("\n" + "=" * 60)
        print("  Summary")
        print("=" * 60)
        print(f"  Board variant: {self.board}")
        for name, state, detail in self.results:
            print(f"  {state:4s}  {name}" + (f" - {detail}" if detail else ""))
        failed = sum(1 for _, state, _ in self.results if state == "FAIL")
        print("=" * 60)
        print("  RESULT: " + ("PASS" if failed == 0 else f"FAIL ({failed} failed)"))
        return failed == 0


def cmd_test(args):
    """Run interactive hardware test"""
    sys.exit(0 if HardwareTest(args).run() else 1)


def main():
    parser = argparse.ArgumentParser(
        description='Thermal Control System CLI',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    subparsers = parser.add_subparsers(dest='command', help='Commands')

    # Status command
    status_parser = subparsers.add_parser('status', help='Get system status')
    status_parser.add_argument('--from-file', action='store_true',
                               help='Read from status file instead of socket')
    status_parser.set_defaults(func=cmd_status)

    # Set target temperature
    target_parser = subparsers.add_parser('set-target', help='Set target temperature')
    target_parser.add_argument('temperature', type=float, help='Target temperature (0-60°C)')
    target_parser.set_defaults(func=cmd_set_target)

    # Set cooling range
    cooling_parser = subparsers.add_parser('set-cooling', help='Set cooling temperature range')
    cooling_parser.add_argument('--min', type=float, help='Minimum temperature for 0%% fan')
    cooling_parser.add_argument('--max', type=float, help='Maximum temperature for 100%% fan')
    cooling_parser.set_defaults(func=cmd_set_cooling)

    # Heater override
    heater_override_parser = subparsers.add_parser('heater-override', help='Manually set heater power')
    heater_override_parser.add_argument('percent', type=float, help='Heater power percentage (0-100)')
    heater_override_parser.set_defaults(func=cmd_heater_override)

    # Heater auto
    heater_auto_parser = subparsers.add_parser('heater-auto', help='Return heater to automatic control')
    heater_auto_parser.set_defaults(func=cmd_heater_auto)

    # Fan override
    fan_override_parser = subparsers.add_parser('fan-override', help='Manually set fan speed')
    fan_override_parser.add_argument('percent', type=float, help='Fan speed percentage (0-100)')
    fan_override_parser.set_defaults(func=cmd_fan_override)

    # Fan auto
    fan_auto_parser = subparsers.add_parser('fan-auto', help='Return fan to automatic control')
    fan_auto_parser.set_defaults(func=cmd_fan_auto)

    # CPU fan override
    cpu_fan_override_parser = subparsers.add_parser(
        'cpu-fan-override', help='Manually set CPU fan speed (on, off or 0-100)')
    cpu_fan_override_parser.add_argument(
        'value', type=parse_cpu_fan_value,
        help='on, off or speed in %% (on/off-only fan: any value > 0 = on)')
    cpu_fan_override_parser.set_defaults(func=cmd_cpu_fan_override)

    # CPU fan auto
    cpu_fan_auto_parser = subparsers.add_parser('cpu-fan-auto', help='Return CPU fan to automatic control')
    cpu_fan_auto_parser.set_defaults(func=cmd_cpu_fan_auto)

    # LED brightness
    led_parser = subparsers.add_parser('led-brightness',
                                       help='Manually set LED brightness on AMHATLED01 (AMRPI4HAT01E)')
    led_parser.add_argument('percent', type=float, help='Brightness percentage (0-100), 0 = off')
    led_parser.set_defaults(func=cmd_led_brightness)

    led_auto_parser = subparsers.add_parser('led-auto', help='Return LEDs to the day/night schedule')
    led_auto_parser.set_defaults(func=cmd_led_auto)

    # Hardware test
    test_parser = subparsers.add_parser(
        'test', help='Interactive hardware test (fans, LEDs, sensors, heater)',
        description='Interactive hardware test: spins up fans and asks for confirmation, '
                    'dims the LEDs (AMRPI4HAT01E), '
                    'checks all sensor values, then heats the DOME and measures the time '
                    'needed for the temperature rise. All outputs are returned to automatic '
                    'control at the end. Exit code is 0 when all checks pass.')
    test_parser.add_argument('--skip-fans', action='store_true', help='Skip fan test')
    test_parser.add_argument('--skip-leds', action='store_true', help='Skip LED dimming test')
    test_parser.add_argument('--skip-sensors', action='store_true', help='Skip sensor check')
    test_parser.add_argument('--skip-heater', action='store_true', help='Skip heater test')
    test_parser.add_argument('--fan-step-time', type=float, default=3.0, metavar='S',
                             help='Seconds per fan step (default: 3)')
    test_parser.add_argument('--heat-delta', type=float, default=5.0, metavar='C',
                             help='Required DOME temperature rise (default: 5°C)')
    test_parser.add_argument('--heat-power', type=float, default=100.0, metavar='PCT',
                             help='Heater power during test (default: 100%%)')
    test_parser.add_argument('--heat-timeout', type=float, default=1200.0, metavar='S',
                             help='Max heating time (default: 1200 s)')
    test_parser.add_argument('--heat-interval', type=float, default=10.0, metavar='S',
                             help='Temperature print interval (default: 10 s)')
    test_parser.add_argument('--max-start-temp', type=float, default=50.0, metavar='C',
                             help='Skip heating test when DOME is already above this temperature (default: 50°C)')
    test_parser.add_argument('--max-temp', type=float, default=60.0, metavar='C',
                             help='Abort heating above this DOME temperature (default: 60°C)')
    test_parser.set_defaults(func=cmd_test)

    # Set PID
    pid_parser = subparsers.add_parser('set-pid', help='Set PID parameters')
    pid_parser.add_argument('--kp', type=float, help='Proportional gain')
    pid_parser.add_argument('--ki', type=float, help='Integral gain')
    pid_parser.add_argument('--kd', type=float, help='Derivative gain')
    pid_parser.set_defaults(func=cmd_set_pid)

    args = parser.parse_args()

    if not hasattr(args, 'func'):
        parser.print_help()
        sys.exit(1)

    args.func(args)


if __name__ == '__main__':
    main()
