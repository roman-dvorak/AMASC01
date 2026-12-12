#!/usr/bin/env python3
"""
AllSky Camera Thermal Control System
Main entry point
"""

import sys
import signal
import logging
import argparse
import os

from thermal import (
    ThermalController, SocketServer,
    TARGET_TEMP, COOLING_TEMP_MIN, COOLING_TEMP_MAX, CPU_FAN_THRESHOLD, BODY_FAN_THRESHOLD,
    CPU_FAN_FULL_TEMP, CPU_FAN_PWM_GPIO, LED_BRIGHTNESS, LED_DIM_GPIO,
    LED_NIGHT_BRIGHTNESS, LED_NIGHT_START, LED_NIGHT_END, LED_NIGHT_DELAY,
    PWM_SWAPPED_VARIANTS, LED_DIM_VARIANTS,
)


def optional_gpio(value):
    """GPIO number, or None for '', 'none', 'off'"""
    if value is None or str(value).strip().lower() in ('', 'none', 'off'):
        return None
    return int(value)


def hhmm(value):
    """'HH:MM' or none/off/'' (no night dimming) -> normalized string or None"""
    if value is None or str(value).strip().lower() in ('', 'none', 'off'):
        return None
    try:
        hours, minutes = str(value).strip().split(':')
        if not (0 <= int(hours) <= 23 and 0 <= int(minutes) <= 59):
            raise ValueError
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{value}' is not HH:MM")
    return f"{int(hours):02d}:{int(minutes):02d}"


def percent(value):
    fvalue = float(value)
    if not 0.0 <= fvalue <= 100.0:
        raise argparse.ArgumentTypeError(f"{fvalue} is not within 0-100")
    return fvalue

# Logging setup
logger = logging.getLogger(__name__)


def signal_handler(signum, frame):
    """Handle termination signals"""
    logger.info(f"Received signal {signum}")
    sys.exit(0)


def parse_arguments():
    """Parse command line arguments"""
    parser = argparse.ArgumentParser(
        description='AllSky Camera Thermal Control System',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    
    def validate_target_temp(value):
        fvalue = float(value)
        if fvalue > 60.0:
            raise argparse.ArgumentTypeError(f"Target temperature {fvalue}°C exceeds maximum allowed (60°C)")
        if fvalue < 0.0:
            raise argparse.ArgumentTypeError(f"Target temperature {fvalue}°C must be positive")
        return fvalue
    
    parser.add_argument(
        '--target-temp',
        type=validate_target_temp,
        default=float(os.getenv('TARGET_TEMP', TARGET_TEMP)),
        metavar='TEMP',
        help=f'Target temperature for DOME sensor (default: {TARGET_TEMP}°C, max: 60°C)'
    )
    
    parser.add_argument(
        '--cooling-min',
        type=float,
        default=float(os.getenv('COOLING_MIN', COOLING_TEMP_MIN)),
        metavar='TEMP',
        help=f'Temperature for 0%% fan speed (default: {COOLING_TEMP_MIN}°C)'
    )
    
    parser.add_argument(
        '--cooling-max',
        type=float,
        default=float(os.getenv('COOLING_MAX', COOLING_TEMP_MAX)),
        metavar='TEMP',
        help=f'Temperature for 100%% fan speed (default: {COOLING_TEMP_MAX}°C)'
    )
    
    parser.add_argument(
        '--cpu-fan-gpio',
        type=int,
        default=int(os.getenv('CPU_FAN_GPIO', '0')) if os.getenv('CPU_FAN_GPIO') else None,
        metavar='PIN',
        help='sysfs GPIO number for on/off CPU fan control (e.g., 518); '
             'used only when the pwm-gpio chip of --cpu-fan-pwm-gpio is not present'
    )

    parser.add_argument(
        '--cpu-fan-pwm-gpio',
        type=optional_gpio,
        default=optional_gpio(os.getenv('CPU_FAN_PWM_GPIO', CPU_FAN_PWM_GPIO)),
        metavar='GPIO',
        help=f'GPIO of the pwm-gpio overlay driving the CPU fan, "none" to disable '
             f'(default: {CPU_FAN_PWM_GPIO})'
    )

    parser.add_argument(
        '--cpu-fan-full-temp',
        type=float,
        default=float(os.getenv('CPU_FAN_FULL_TEMP', CPU_FAN_FULL_TEMP)),
        metavar='TEMP',
        help=f'CPU temperature for 100%% CPU fan speed, PWM mode (default: {CPU_FAN_FULL_TEMP}°C)'
    )

    parser.add_argument(
        '--led-brightness',
        type=percent,
        default=percent(os.getenv('LED_BRIGHTNESS', LED_BRIGHTNESS)),
        metavar='PCT',
        help=f'LED brightness 0-100%% by day on boards with LED dimming (default: {LED_BRIGHTNESS:g}%%)'
    )

    parser.add_argument(
        '--led-night-brightness',
        type=percent,
        default=percent(os.getenv('LED_NIGHT_BRIGHTNESS', LED_NIGHT_BRIGHTNESS)),
        metavar='PCT',
        help=f'LED brightness 0-100%% at night (default: {LED_NIGHT_BRIGHTNESS:g}%%)'
    )

    parser.add_argument(
        '--led-night-start',
        type=hhmm,
        default=hhmm(os.getenv('LED_NIGHT_START', LED_NIGHT_START)),
        metavar='HH:MM',
        help=f'Start of the night (local time), "none" = no night dimming (default: {LED_NIGHT_START})'
    )

    parser.add_argument(
        '--led-night-end',
        type=hhmm,
        default=hhmm(os.getenv('LED_NIGHT_END', LED_NIGHT_END)),
        metavar='HH:MM',
        help=f'End of the night (local time) (default: {LED_NIGHT_END})'
    )

    parser.add_argument(
        '--led-night-delay',
        type=float,
        default=float(os.getenv('LED_NIGHT_DELAY', LED_NIGHT_DELAY)),
        metavar='S',
        help=f'Full LED brightness for this long after boot, also at night (default: {LED_NIGHT_DELAY:g} s)'
    )
    
    parser.add_argument(
        '--cpu-fan-threshold',
        type=float,
        default=float(os.getenv('CPU_FAN_THRESHOLD', CPU_FAN_THRESHOLD)),
        metavar='TEMP',
        help=f'Temperature threshold to turn on CPU fan (default: {CPU_FAN_THRESHOLD}°C)'
    )

    parser.add_argument(
        '--body-fan-threshold',
        type=float,
        default=float(os.getenv('BODY_FAN_THRESHOLD', BODY_FAN_THRESHOLD)),
        metavar='TEMP',
        help=f'Body temperature threshold to turn on CPU fan (default: {BODY_FAN_THRESHOLD}°C)'
    )
    
    parser.add_argument(
        '--log-level',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'],
        default='INFO',
        help='Set logging level (default: INFO)'
    )
    
    parser.add_argument(
        '--log-file',
        type=str,
        default='/var/log/thermal_control.log',
        metavar='PATH',
        help='Log file path (default: /var/log/thermal_control.log)'
    )
    
    parser.add_argument(
        '--test',
        action='store_true',
        help='Run in test mode (single iteration, then exit)'
    )
    
    parser.add_argument(
        '--version',
        action='version',
        version='%(prog)s 2.0.0'
    )
    
    return parser.parse_args()


def setup_logging(level, log_file):
    """Setup logging configuration.

    - Console (stdout/journald): full log level (INFO by default)
    - File (/var/log/thermal_control.log): only WARNINGS and ERRORS
    """
    numeric_level = getattr(logging, level.upper(), logging.INFO)

    # Root logger
    root = logging.getLogger()
    root.setLevel(numeric_level)

    # Remove any existing handlers (in case of re-init)
    for h in list(root.handlers):
        root.removeHandler(h)

    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')

    # Console / journald handler
    ch = logging.StreamHandler()
    ch.setLevel(numeric_level)
    ch.setFormatter(formatter)
    root.addHandler(ch)

    # File handler: only WARNINGS and ERRORS to spare the SD card
    try:
        fh = logging.FileHandler(log_file)
        fh.setLevel(logging.WARNING)
        fh.setFormatter(formatter)
        root.addHandler(fh)
    except Exception as e:
        print(f"Warning: Cannot write to log file {log_file}: {e}")


def main():
    """Main entry point"""
    args = parse_arguments()
    
    # Setup logging
    setup_logging(args.log_level, args.log_file)
    
    # Register signal handlers
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    
    # Update global configuration from arguments
    import thermal.config as config
    config.TARGET_TEMP = args.target_temp
    config.COOLING_TEMP_MIN = args.cooling_min
    config.COOLING_TEMP_MAX = args.cooling_max

    # Apply hardware-specific overrides based on board variant
    board_variant = os.getenv("BOARD_VARIANT", "").upper()
    if board_variant:
        logger.info(f"Board variant: {board_variant}")
    if board_variant in PWM_SWAPPED_VARIANTS:
        config.PWM_HEATER, config.PWM_FAN = config.PWM_FAN, config.PWM_HEATER
        logger.info(f"{board_variant}: PWM channels swapped (heater={config.PWM_HEATER}, fan={config.PWM_FAN})")
    led_dim_gpio = LED_DIM_GPIO if board_variant in LED_DIM_VARIANTS else None
    
    logger.info("=== AllSky Camera Thermal Control System ===")
    logger.info(f"Target temperature: {config.TARGET_TEMP}°C")
    logger.info(f"Cooling range: {config.COOLING_TEMP_MIN}-{config.COOLING_TEMP_MAX}°C")
    logger.info(f"CPU fan: threshold {args.cpu_fan_threshold}°C, full speed {args.cpu_fan_full_temp}°C")

    logger.warning(f"START: variant={board_variant or 'unset'} target={config.TARGET_TEMP}°C "
                   f"cooling={config.COOLING_TEMP_MIN}-{config.COOLING_TEMP_MAX}°C "
                   f"cpu_fan_pwm_gpio={args.cpu_fan_pwm_gpio} cpu_fan_gpio={args.cpu_fan_gpio} "
                   f"cpu_threshold={args.cpu_fan_threshold}°C cpu_full={args.cpu_fan_full_temp}°C "
                   f"body_threshold={args.body_fan_threshold}°C "
                   f"led_dim_gpio={led_dim_gpio} led_brightness={args.led_brightness:g}% "
                   f"led_night={args.led_night_brightness:g}% {args.led_night_start}-{args.led_night_end} "
                   f"delay={args.led_night_delay:g}s")

    controller = ThermalController(
        cpu_fan_gpio=args.cpu_fan_gpio,
        cpu_fan_threshold=args.cpu_fan_threshold,
        body_fan_threshold=args.body_fan_threshold,
        cpu_fan_pwm_gpio=args.cpu_fan_pwm_gpio,
        cpu_fan_full_temp=args.cpu_fan_full_temp,
        led_dim_gpio=led_dim_gpio,
        led_brightness=args.led_brightness,
        led_night_brightness=args.led_night_brightness,
        led_night_start=args.led_night_start,
        led_night_end=args.led_night_end,
        led_night_delay=args.led_night_delay,
    )
    
    controller.board_variant = board_variant or None

    # Update controller's runtime config to match global config
    controller.target_temp = config.TARGET_TEMP
    controller.cooling_min = config.COOLING_TEMP_MIN
    controller.cooling_max = config.COOLING_TEMP_MAX
    
    if not controller.setup():
        logger.error("Failed to setup controller - exiting")
        sys.exit(1)
    
    if args.test:
        logger.info("Running in test mode...")
        dome_temp = controller.dome.read_temperature()
        body_temp = controller.body.read_temperature()
        
        logger.info(f"DOME: {dome_temp}°C" if dome_temp else "DOME: FAILED")
        logger.info(f"BODY: {body_temp}°C" if body_temp else "BODY: FAILED")
        
        controller.safe_shutdown()
        sys.exit(0)
    
    # Start socket server
    socket_server = SocketServer(controller)
    socket_server.start()
    
    try:
        success = controller.run()
        sys.exit(0 if success else 1)
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        controller.safe_shutdown()
        sys.exit(1)
    finally:
        socket_server.stop()


if __name__ == "__main__":
    main()
