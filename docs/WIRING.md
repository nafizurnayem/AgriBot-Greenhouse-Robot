# Agribot wiring: Raspberry Pi 5 + 2 × L298N + buzzer

All GPIO numbers are **BCM** numbers (what the code uses). "Pi pin" is the physical pin on the Pi 5 40-pin header: pin 1 is the 3.3 V pin at the end of the header farthest from the USB ports, odd-numbered pins are on the inner row and even-numbered pins on the board edge.

The same table prints on the Pi with `python motor_test.py pins`.

## Left L298N (board #1): front-left and rear-left wheels

| L298N terminal | Connect to | BCM | Pi pin | Purpose |
|---|---|---|---|---|
| ENA | Pi | GPIO12 | 32 | Front-left speed (PWM) |
| IN1 | Pi | GPIO5 | 29 | Front-left direction |
| IN2 | Pi | GPIO6 | 31 | Front-left direction |
| ENB | Pi | GPIO13 | 33 | Rear-left speed (PWM) |
| IN3 | Pi | GPIO20 | 38 | Rear-left direction |
| IN4 | Pi | GPIO21 | 40 | Rear-left direction |
| OUT1 / OUT2 | Front-left motor | | | |
| OUT3 / OUT4 | Rear-left motor | | | |
| GND | Pi GND **and** battery − | | 34 | Common ground |
| +12V (VS) | Battery + (through main switch) | | | Motor power |

## Right L298N (board #2): front-right and rear-right wheels

| L298N terminal | Connect to | BCM | Pi pin | Purpose |
|---|---|---|---|---|
| ENA | Pi | GPIO18 | 12 | Front-right speed (PWM) |
| IN1 | Pi | GPIO23 | 16 | Front-right direction |
| IN2 | Pi | GPIO24 | 18 | Front-right direction |
| ENB | Pi | GPIO19 | 35 | Rear-right speed (PWM) |
| IN3 | Pi | GPIO16 | 36 | Rear-right direction |
| IN4 | Pi | GPIO26 | 37 | Rear-right direction |
| OUT1 / OUT2 | Front-right motor | | | |
| OUT3 / OUT4 | Rear-right motor | | | |
| GND | Pi GND **and** battery − | | 39 | Common ground |
| +12V (VS) | Battery + (through main switch) | | | Motor power |

## Buzzer and optional stop switch

| Part | Connect to | BCM | Pi pin |
|---|---|---|---|
| Buzzer + / S / I/O | Pi | GPIO17 | 11 |
| Buzzer − / GND | Pi GND | | 9 |
| Buzzer VCC (3-pin modules only) | Pi 3.3 V | | 1 |
| Emergency stop (optional) | Normally-closed mushroom switch between GPIO27 and GND | GPIO27 | 13 (GND 14) |

Most 3-pin "active buzzer" modules (KY-012 style) work at 3.3 V. A bare 5 V buzzer that draws more than ~15 mA must be switched through an NPN transistor (2N2222/S8050 with a 1 kΩ base resistor, buzzer between 5 V and the collector), never directly from the GPIO. If your module beeps when it should be silent, it is "low-level triggered": set `"active_high": false`. For a passive buzzer (no built-in oscillator; it only clicks on a DC test) set `"type": "passive"` to get the different tones.

To use the stop switch, set `"emergency_stop_pin": 27` in `robot_config.json`. The switch must be **normally closed** (connected when not pressed), so pressing it *or* a broken wire stops the robot.

## Sharing the Pi with other hardware

The robot uses GPIO 5, 6, 12, 13, 16, 17, 18, 19, 20, 21, 23, 24 and 26, plus 27 for the optional stop switch (see the list below). If the Pi also runs other projects that use any of these pins, unplug that hardware before connecting the L298N boards, and stop the other project's service so only one program drives the pins.

## Pins used and kept free

```
Used : GPIO5 6 12 13 16 17 18 19 20 21 23 24 26 (+27 for the stop switch)
Free : GPIO2/3 (I2C, ADS1115 sensor), GPIO4 (DHT22 sensor), GPIO14/15 (UART),
       GPIO22 25 7 (camera pan stepper STEP/DIR/EN if you add one later)
CSI  : Camera Module 3 uses the camera ribbon connector, not GPIO.
```

GPIO12, 13, 18 and 19 are the Pi 5's PWM-capable pins, so all four ENA/ENB speed signals sit on them.

## Power (read before switching on)

1. **Remove the ENA and ENB jumper caps** on both L298N boards. With the caps on, the enable pins are tied to 5 V, the motors always run at full speed, and the Pi's PWM output fights the board's 5 V.
2. **One common ground.** Battery −, both L298N GND terminals and a Pi GND pin must all be connected. Without it the direction signals float and the wheels twitch or do nothing.
3. **Motor supply:** a 2S/3S Li-ion pack (7.4–11.1 V) or a 12 V pack to each board's +12V terminal through one main on/off switch. The L298N drops about 2 V, so a 7.4 V pack gives the motors roughly 5.4 V.
4. **Do not power the Pi 5 from the L298N 5 V terminal.** That regulator cannot supply the 3–5 A a Pi 5 needs and the Pi will brown out and reboot when the motors start. Use a separate 5 V / 5 A buck converter from the battery (or a USB-C PD power bank) into the Pi's USB-C port.
5. Leave the L298N "5V-EN" regulator jumper **on** if the motor supply is 12 V or less (the board's logic then powers itself), and connect nothing to its 5 V pin.
6. Keep the motor wires and battery leads away from the camera ribbon cable.

```
Battery + ──[main switch]──┬── L298N #1 +12V
                           ├── L298N #2 +12V
                           └── 5 V 5 A buck converter ── Pi 5 USB-C
Battery − ─────────────────┬── L298N #1 GND
                           ├── L298N #2 GND
                           ├── buck converter −
                           └── Pi GND (pin 34 / 39)
```

## First power-up and wheel check

Do this with the robot on a box so the wheels spin in the air.

```bash
cd ~/AgriBot-Greenhouse-Robot
sudo systemctl stop greenhouse-upload.service     # free the GPIO pins
.venv/bin/python motor_test.py pins               # compare with your wiring
.venv/bin/python motor_test.py buzzer             # hear every beep code
.venv/bin/python motor_test.py wheels             # each wheel forward, then backward
```

For each wheel, "FORWARD" must turn it so the robot would roll forward.

* Wrong direction → set `"invert": true` for that wheel under `drive` in `robot_config.json`.
* Wrong wheel moves → the motor or pin wiring is swapped; fix the wire or the pin number.
* Nothing moves → check the ENA/ENB caps are removed, the common ground, and battery voltage.
* Buzzing but no turning → increase `min_duty`. Run `.venv/bin/python motor_test.py speed` to see the lowest duty at which every wheel turns, and set `min_duty` slightly above it.

Then test the whole base:

```bash
.venv/bin/python motor_test.py drive forward
.venv/bin/python motor_test.py drive left
.venv/bin/python motor_test.py drive right
.venv/bin/python motor_test.py drive backward
```

When all four directions are right, edit `robot_config.json`: set `"hardware_verified": true`, then start the service again:

```bash
sudo systemctl start greenhouse-upload.service
```

## Driving straight and patrol timing

* If the robot drifts to one side on the floor, lower the trim of the faster side slightly (for example `"left_trim": 0.93`).
* Default patrol mode is `timed_stops`: mount the camera facing the plant row, then drive along the row, stop every `travel_seconds`, wait `settle_seconds`, photograph and classify the leaf, and continue. Measure how far it travels in `travel_seconds` at `autopilot.speed` on the real greenhouse floor and set the time to match your plant spacing. Then set `"calibrated": true` under `autopilot`.
* `"require_operator": true` (default) stops the patrol when the control page closes or loses Wi-Fi. Set it to `false` only when the patrol route is clear and somebody can reach the main switch: the robot has no obstacle sensor.

## Beep codes

| Sound | Meaning |
|---|---|
| Three rising beeps | Service started |
| 1 short | Moving forward |
| 2 short | Turning left |
| 3 short | Turning right |
| Slow repeating beep | Reversing |
| 1 long | Wheels stopped |
| 2 quick chirps | Taking a leaf photo |
| 1 high beep | Leaf looks healthy |
| 3 long low beeps | Possible disease found |
| 2 falling beeps | Unclear photo; retake or ask an expert |
| Long + 2 short / 2 short + long | Patrol started / finished |
| 5 fast beeps | Patrol interrupted (camera, line lost, time limit) |
| 6 fast low beeps | Emergency stop |

Movement beeps can be turned off with `"movement_beeps": false` and result beeps with `"result_beeps": false`.
