#!/usr/bin/env python3
"""Bench test for the two L298N boards, the four wheels and the buzzer.

Stop the web service first, because only one program can own the GPIO pins:

    sudo systemctl stop greenhouse-upload.service

Then, with the robot LIFTED so the wheels spin freely:

    python motor_test.py pins                 # print the wiring table
    python motor_test.py buzzer               # play every beep pattern
    python motor_test.py wheels               # each wheel forward, then backward
    python motor_test.py wheel front_left     # one wheel only
    python motor_test.py drive forward        # whole robot: forward/backward/left/right
    python motor_test.py speed                # find the lowest duty that turns the wheels

Add --mock to any command to simulate the pins on a laptop.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from buzzer import PATTERNS, Buzzer  # noqa: E402
from robot_hardware import WHEELS, DualL298NHardware, HardwareUnavailable, used_pins, wheel_channel  # noqa: E402

# BCM GPIO -> physical header pin on the Raspberry Pi 5 40-pin header.
PHYSICAL = {2: 3, 3: 5, 4: 7, 5: 29, 6: 31, 7: 26, 8: 24, 9: 21, 10: 19, 11: 23, 12: 32, 13: 33, 14: 8, 15: 10,
            16: 36, 17: 11, 18: 12, 19: 35, 20: 38, 21: 40, 22: 15, 23: 16, 24: 18, 25: 22, 26: 37, 27: 13}
BOARD = {'front_left': ('Left L298N', 'ENA', 'IN1', 'IN2', 'OUT1/OUT2'),
         'rear_left': ('Left L298N', 'ENB', 'IN3', 'IN4', 'OUT3/OUT4'),
         'front_right': ('Right L298N', 'ENA', 'IN1', 'IN2', 'OUT1/OUT2'),
         'rear_right': ('Right L298N', 'ENB', 'IN3', 'IN4', 'OUT3/OUT4')}


def load_config(path):
    return json.loads(Path(path).read_text())


def print_pins(config):
    used_pins({**config, 'enabled': True})
    print(f"{'Signal':<34}{'BCM':>6}{'Header pin':>12}")
    print('-' * 52)
    for wheel in WHEELS:
        board, en, in_a, in_b, out = BOARD[wheel]
        c = wheel_channel(config, wheel)
        for label, key in ((en + ' (speed PWM)', 'enable'), (in_a + ' (direction)', 'forward'), (in_b + ' (direction)', 'backward')):
            pin = c[key]
            print(f"{board + ' ' + label:<34}{'GPIO' + str(pin):>6}{PHYSICAL[pin]:>12}")
        print(f"{'  -> ' + wheel.replace('_', '-') + ' motor on ' + out:<52}")
    buzzer = config.get('buzzer', {})
    if buzzer.get('enabled'):
        print(f"{'Buzzer + (signal)':<34}{'GPIO' + str(buzzer['pin']):>6}{PHYSICAL[buzzer['pin']]:>12}")
    if config.get('emergency_stop_pin') is not None:
        pin = config['emergency_stop_pin']
        print(f"{'Emergency stop (NC switch to GND)':<34}{'GPIO' + str(pin):>6}{PHYSICAL[pin]:>12}")
    print(f"{'Ground (both L298N GND + battery -)':<34}{'GND':>6}{'any of 6, 9, 14, 20, 25, 30, 34, 39':>40}")


def confirm_lifted(args):
    if args.yes or args.mock:
        return
    answer = input('Are the wheels OFF the ground and is the battery switch within reach? [y/N] ')
    if answer.strip().lower() not in ('y', 'yes'):
        sys.exit('Cancelled.')


def make_hardware(config):
    try:
        return DualL298NHardware({**config, 'enabled': True}, allow_unverified=True)
    except Exception as exc:
        hint = ''
        if 'busy' in str(exc).lower():
            hint = '\nThe pins are in use. Stop the service: sudo systemctl stop greenhouse-upload.service'
        sys.exit(f'Could not open the motor drivers: {type(exc).__name__}: {exc}{hint}')


def make_buzzer(config):
    settings = config.get('buzzer') or {}
    if not settings.get('enabled'):
        return None
    try:
        return Buzzer({**settings, 'movement_beeps': True, 'result_beeps': True})
    except Exception as exc:
        print(f'Buzzer unavailable: {exc}')
        return None


REPORT = {'mock': False}


def run_for(hardware, seconds, action, *values):
    deadline = time.monotonic() + seconds
    first = True
    try:
        while time.monotonic() < deadline:
            action(*values)
            if first and REPORT['mock']:
                print('   simulated duty per wheel (sign = direction):', hardware.duties())
            first = False
            time.sleep(0.05)
    finally:
        hardware.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=['pins', 'buzzer', 'wheels', 'wheel', 'drive', 'speed'])
    parser.add_argument('target', nargs='?', help='wheel name or drive direction')
    parser.add_argument('--config', default=str(ROOT / 'robot_config.json'))
    parser.add_argument('--speed', type=float, default=0.5, help='normalised speed 0.05-1.0 (default 0.5)')
    parser.add_argument('--seconds', type=float, default=1.5)
    parser.add_argument('--yes', action='store_true', help='skip the wheels-lifted question')
    parser.add_argument('--mock', action='store_true', help='simulate GPIO (no Raspberry Pi needed)')
    args = parser.parse_args()
    if not 0.05 <= args.speed <= 1.0:
        sys.exit('--speed must be between 0.05 and 1.0')
    if not 0.2 <= args.seconds <= 10:
        sys.exit('--seconds must be between 0.2 and 10')
    if args.mock:
        from gpiozero import Device
        from gpiozero.pins.mock import MockFactory, MockPWMPin
        Device.pin_factory = MockFactory(pin_class=MockPWMPin)
        args.seconds = min(args.seconds, 0.3)
        REPORT['mock'] = True

    config = load_config(args.config)
    try:
        used_pins({**config, 'enabled': True})
    except HardwareUnavailable as exc:
        sys.exit(f'Pin configuration error: {exc}')
    if args.command == 'pins':
        print_pins(config)
        return

    buzzer = make_buzzer(config)
    if args.command == 'buzzer':
        if buzzer is None:
            sys.exit('Buzzer is disabled in robot_config.json.')
        for name in PATTERNS:
            print(f'  {name}')
            buzzer.play(name)
            time.sleep(sum(on + off for _, on, off in PATTERNS[name]) / 1000 + 0.6)
        buzzer.close()
        return

    confirm_lifted(args)
    hardware = make_hardware(config)
    beep = (lambda name: buzzer.play(name)) if buzzer else (lambda name: None)
    try:
        if args.command in ('wheels', 'wheel'):
            names = WHEELS if args.command == 'wheels' else [args.target]
            if args.command == 'wheel' and args.target not in WHEELS:
                sys.exit(f'Choose a wheel: {", ".join(WHEELS)}')
            for name in names:
                for label, sign in (('FORWARD', 1), ('BACKWARD', -1)):
                    print(f'{name.replace("_", "-")}: {label} for {args.seconds:.1f} s')
                    beep('forward' if sign > 0 else 'stop')
                    run_for(hardware, args.seconds, hardware.wheel, name, sign * args.speed)
                    time.sleep(0.6)
            print('\nIf a wheel turned the wrong way, set "invert": true for that wheel in robot_config.json.')
            print('If the wrong wheel moved, swap its motor wires or fix the pin numbers.')
            print('When all four are right, set "hardware_verified": true and restart the service.')
        elif args.command == 'drive':
            direction = args.target or 'forward'
            sides = {'forward': (1, 1), 'backward': (-1, -1), 'left': (-1, 1), 'right': (1, -1)}
            if direction not in sides:
                sys.exit('Choose forward, backward, left or right.')
            left, right = (v * args.speed for v in sides[direction])
            print(f'Robot {direction} at speed {args.speed} for {args.seconds:.1f} s')
            beep(direction)
            run_for(hardware, args.seconds, hardware.drive, left, right)
            beep('stop')
        elif args.command == 'speed':
            print('Ramping all wheels forward. Note the first step where EVERY wheel turns;')
            print('set "min_duty" in robot_config.json a little above that value.')
            original = hardware.min_duty
            hardware.min_duty = 0.0
            try:
                for step in range(10, 85, 5):
                    duty = step / 100
                    print(f'  duty {duty:.2f}')
                    run_for(hardware, min(args.seconds, 0.8), hardware.drive, duty, duty)
                    time.sleep(0.3)
            finally:
                hardware.min_duty = original
    except KeyboardInterrupt:
        print('\nStopped.')
    finally:
        hardware.stop()
        hardware.close()
        if buzzer:
            time.sleep(0.4)
            buzzer.close()
    print('Done. All motors stopped.')


if __name__ == '__main__':
    main()
