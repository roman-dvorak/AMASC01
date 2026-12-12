# AMRPI4HAT01 carrier board

AMRPI4HAT01 is the board that sits on top of the Raspberry Pi 4 inside the AMASC01 camera. It takes power from the
network cable (PoE), switches the dome heater and the fans, measures the conditions inside the camera and keeps the
time when the camera has no internet connection. A small second board, AMHATLED01, carries the status LEDs, the
outside air sensor and the fan.

This page describes revisions **AMRPI4HAT01D** and **AMRPI4HAT01E**. Schematic, PCB and manufacturing data are in the
AMRPI4HAT01 repository ([D](https://github.com/roman-dvorak/AMRPI4HAT01/tree/AMRPI4HAT01D),
[E](https://github.com/roman-dvorak/AMRPI4HAT01/tree/AMRPI4HAT01E-release)).

| Revision | Difference |
|---|---|
| AMRPI4HAT01D | – |
| AMRPI4HAT01E | LED dimming on GPIO13 (PWM1, J8 pin 7); the heater moved to GPIO26 (software PWM) |

## What the board does

| Function | What it means for you |
|---|---|
| **PoE power** | one network cable powers the whole camera, no separate power supply is needed |
| **Dome heater and fans** | the thermal control software switches the heater, the body fan and the CPU fan, see [thermal control](thermal-control.md) |
| **BODY sensor** | temperature, humidity and pressure inside the camera body |
| **Real-time clock** | the camera keeps the correct time after a power cut, even without network |
| **Status LEDs** | POWER, NETWORK and STORAGE on the [AMHATLED01](#amhatled01-led-and-sensor-board) board, dimmable on AMRPI4HAT01E |
| **ENVI sensor** | temperature and humidity of the air entering the camera |
| **Extra sensor connector** | a place for an additional I²C sensor |

## Board revision in software

The software has to know the board revision, otherwise the heater and the body fan may be swapped and LED dimming
stays off. The revision is printed on the board (e.g. `AMRPI4HAT01E`) and is set in `/amasc01.env`:

```ini
BOARD_VARIANT=AMRPI4HAT01E
```

| `BOARD_VARIANT` | Heater | Body fan | LED dimming |
|---|---|---|---|
| `AMRPI4HAT01A`, `B`, `C` | PWM0 (GPIO12) | PWM1 (GPIO13) | no |
| `AMRPI4HAT01D` | PWM1 (GPIO13) | PWM0 (GPIO12) | no |
| `AMRPI4HAT01E` | GPIO26, software PWM | PWM0 (GPIO12) | PWM1 (GPIO13) |

The device tree overlays in `config.txt` are the same for all revisions; only `BOARD_VARIANT` selects which output
drives what. A wrong variant on AMRPI4HAT01E drives the LEDs with the heater power (LEDs off or flickering) and
leaves the heater off.

After changing it restart the service:

```bash
sudo systemctl restart thermal-control
```

`thermal-control-cli status` shows the variant in use on its first line. The installer creates `/amasc01.env` on the
first installation and never overwrites it. See also [thermal control – configuration](thermal-control.md#configuration).

## Thermal outputs

The heater and the fans are plugged into three 2-pin headers. Pin 1 (marked `+`) is +12 V.

| Header | Connect | Controlled by the software |
|---|---|---|
| J5 | **dome heater** | power 0–100 %, keeps the dome at the target temperature |
| J6 | **CPU fan** | speed 30–100 % by CPU temperature |
| J7 | **body fan** | speed 0–100 % by the temperature inside the camera |

The fan on AMHATLED01 always runs together with the body fan. All outputs stay off while the camera boots, until the
thermal control service starts.

To check that everything is connected correctly, run the hardware test:

```bash
thermal-control-cli test
```

## AMHATLED01 LED and sensor board

AMHATLED01 is a small half-round board around the fan opening of the camera, connected to AMRPI4HAT01 with a flat
cable. It carries the parts that have to be visible from outside or exposed to the airflow.

### Status LEDs

| LED | Colour | Meaning |
|---|---|---|
| POWER | red | the camera is powered |
| NETWORK | orange | blinks on network traffic |
| STORAGE | green | blinks when the camera reads or writes the SD card |

The LEDs are set up by the installer and need no configuration. To check the NETWORK LED by hand:

```bash
echo none | sudo tee /sys/class/leds/netact/trigger
echo 1 | sudo tee /sys/class/leds/netact/brightness    # on
echo 0 | sudo tee /sys/class/leds/netact/brightness    # off
sudo systemctl restart netact-led                      # back to network activity
```

The STORAGE LED is `/sys/class/leds/sdact`.

#### Dimming

On **AMRPI4HAT01E** the brightness of all three LEDs can be reduced or the LEDs switched off. The thermal control
service drives the dimming input with a 500 Hz hardware PWM signal (GPIO13) and by default **dims the LEDs to 10 % at night**
(18:00–07:00 local time), 5 minutes after the camera starts. The schedule is set in `/amasc01.env`, see
[thermal control – configuration](thermal-control.md#configuration):

```ini
LED_BRIGHTNESS=100        # day
LED_NIGHT_BRIGHTNESS=10   # night, 0 = off
LED_NIGHT_START=18:00
LED_NIGHT_END=07:00
```

```bash
thermal-control-cli led-brightness 20   # manual brightness, 0 = off, 100 = full
thermal-control-cli led-auto            # back to the day/night schedule
```

The value is perceived brightness, the duty cycle is gamma-corrected (2.2). The NETWORK and STORAGE LEDs keep blinking
at the reduced brightness. On AMRPI4HAT01D and older the dimming input is not connected and the LEDs always run at
full brightness.

### ENVI sensor

The ENVI sensor (Sensirion SHT41) sits on a thin tongue reaching into the fan opening and measures the temperature
and humidity of the air drawn into the camera. The thermal control shows it as **ENVI** together with the dew point;
it is used for monitoring only and does not control the heater or the fans.

> [!NOTE]
> The ENVI sensor does not replace a weather station. It measures the temperature and humidity of the air at the
> camera's air intake, and the reading is influenced by the camera casing (sunlight, heat from the camera body).

### Fan

The 12 V fan is mounted on AMHATLED01. It runs together with the body fan, its speed follows the temperature inside
the camera.

## Real-time clock

The board has a clock with a backup coin cell (12 mm, e.g. CR1220). It keeps the time when the camera is switched off
or has no network, so images get correct timestamps right after start-up. The clock is set up by the installer.

```bash
sudo hwclock -r   # show the time stored in the clock
sudo hwclock -w   # store the current system time in the clock
```

## Connectors

| Connector | Use |
|---|---|
| J1 | Raspberry Pi GPIO header (the board sits on it) |
| J2 | PoE from the Raspberry Pi network connector |
| J3 | additional I²C sensor |
| J4 | +12 V from the PoE supply |
| J5, J6, J7 | heater and fans, see [Thermal outputs](#thermal-outputs) |
| J8 | flat cable to AMHATLED01 |

### J3 – additional I²C sensor

JST GH 4-pin connector.

| Pin | Signal |
|---|---|
| 1 | +5 V |
| 2 | SCL |
| 3 | SDA |
| 4 | GND |

The sensor is powered from 5 V, but its I²C lines must work with 3.3 V logic.

### J4 – 12 V

2×4 pin header with the +12 V from the PoE supply.

| Pins | Signal |
|---|---|
| 1, 2 | GND |
| 3, 4, 5, 6 | +12 V |
| 7, 8 | GND |

### J8 – flat cable to AMHATLED01

8-pin 0.5 mm FFC connector, the same pinout on both boards.

| Pin | Signal |
|---|---|
| 1 | +3.3 V |
| 2 | STORAGE LED |
| 3 | NETWORK LED |
| 4 | I²C SDA |
| 5 | I²C SCL |
| 6 | GND |
| 7 | LED dimming – GPIO13 (PWM1) through 33 Ω on AMRPI4HAT01E, not connected on AMRPI4HAT01D |
| 8 | 12 V for the fan |

## Technical reference

### Raspberry Pi GPIO usage

| GPIO | Header pin | Function |
|---|---|---|
| GPIO2 / GPIO3 | 3 / 5 | I²C bus 1 (SDA / SCL) |
| GPIO6 | 31 | CPU fan – software PWM (`dtoverlay=pwm-gpio,gpio=6`); on/off fallback sysfs GPIO `518` |
| GPIO12 | 32 | PWM0 – body fan |
| GPIO13 | 33 | PWM1 – heater (AMRPI4HAT01D); LED dimming (AMRPI4HAT01E) |
| GPIO26 | 37 | heater – software PWM (`dtoverlay=pwm-gpio,gpio=26`), AMRPI4HAT01E only |
| GPIO22 | 15 | STORAGE LED |
| GPIO27 | 13 | NETWORK LED |
| ID_SD / ID_SC | 27 / 28 | HAT ID EEPROM (not populated) |

### I²C devices

| Bus | Address | Device |
|---|---|---|
| 1 | `0x44` | SHT41 – ENVI sensor (AMHATLED01) |
| 1 | `0x51` | PCF8563 real-time clock |
| 1 | `0x76` | BME280 – BODY sensor |
| 10 | `0x44` | SHT40 – DOME sensor (camera I²C, not on this board) |

### Electrical notes

- Power: PoE module (SDaPo DP1435) → +12 V → step-down converter (TPS563257) → 5 V for the Raspberry Pi.
- Heater and fans are switched on the low side by N-MOSFETs; pull-downs keep them off until the software takes over.
  PWM runs at 50 Hz (body fan: SoC hardware PWM; heater: hardware PWM, on AMRPI4HAT01E kernel `pwm-gpio` software
  PWM on GPIO26; CPU fan: `pwm-gpio` software PWM).
- LED dimming (AMHATLED01): an N-MOSFET switches the common cathode of the LEDs; a 10 kΩ pull-up to 3.3 V keeps the
  LEDs on when the input is not driven (AMRPI4HAT01D and older). On AMRPI4HAT01E the input is driven by PWM1, which
  is low until the thermal control service starts, so the LEDs stay dark during boot. Jumper JP1 on AMHATLED01
  bypasses the MOSFET (LEDs always at full brightness).
- The 12 V fan supply for AMHATLED01 is switched on the high side and follows J7.
- I²C bus 1 has 3.9 kΩ pull-ups to 3.3 V.
- The HAT ID EEPROM (CAT24C256) is **not populated up to and including revision D**, so the Raspberry Pi does not
  detect the board as a HAT. Its write-protect jumper JP1 has no function without it.
