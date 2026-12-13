"""GPIO adapters for the greenhouse robot on a Raspberry Pi 5 (BCM numbering).

Drive train: four DC gear motors on two L298N dual H-bridge boards (skid steer).

    Left L298N  channel A (ENA, IN1, IN2) -> front-left motor
                channel B (ENB, IN3, IN4) -> rear-left motor
    Right L298N channel A (ENA, IN1, IN2) -> front-right motor
                channel B (ENB, IN3, IN4) -> rear-right motor

Each channel is driven the standard L298N way: two digital direction inputs and
a PWM signal on the enable pin for speed. Both wheels on one side always receive
the same command. Per-motor ``invert`` flags fix motors that were wired with
swapped OUT terminals, so no rewiring is needed after the bench check.

GPIO libraries are imported only when the hardware is enabled, so the web app,
the tests and a laptop without GPIO never touch pins.
"""
from __future__ import annotations

import glob
import math
import os
import re
import time

WHEELS = ('front_left', 'rear_left', 'front_right', 'rear_right')
_WHEEL_KEYS = {
    'front_left': ('left_driver', 'front'),
    'rear_left': ('left_driver', 'rear'),
    'front_right': ('right_driver', 'front'),
    'rear_right': ('right_driver', 'rear'),
}
# Pi 5 header GPIOs that are safe for general use. 0/1 are the HAT ID EEPROM.
USABLE_BCM = range(2, 28)


HEADER_CHIP_LABELS = ('pinctrl-rp1', 'pinctrl-bcm2711', 'pinctrl-bcm2835')
GPIO_INFO = {'factory': None, 'chip': None, 'label': None, 'error': ''}


def find_header_chip():
    """Return (number, label) of the gpiochip wired to the 40-pin header, or (None, None).

    Kernel 6.12 on the Pi 5 numbers the chips from 11 upward (the header is often
    gpiochip15), while gpiozero 2.0.1 only tries gpiochip4 or gpiochip0, so search by label.
    """
    import lgpio
    for path in sorted(glob.glob('/dev/gpiochip*'), key=lambda p: int(re.sub(r'\D', '', p) or 0)):
        number = int(re.sub(r'\D', '', path) or 0)
        try:
            handle = lgpio.gpiochip_open(number)
        except Exception:
            continue
        try:
            label = lgpio.gpio_get_chip_info(handle)[3]
        finally:
            lgpio.gpiochip_close(handle)
        if label in HEADER_CHIP_LABELS:
            return number, label
    return None, None


def _header_factory(chip):
    """LGPIOFactory on a given chip. gpiozero 2.0.1 ignores its chip argument, so set it here."""
    import lgpio
    from gpiozero.pins.lgpio import LGPIOFactory, LGPIOPin

    class HeaderLGPIOFactory(LGPIOFactory):
        def __init__(self):
            super(LGPIOFactory, self).__init__()  # skip LGPIOFactory's hard-coded chip 4/0
            self._handle = lgpio.gpiochip_open(chip)
            self._chip = chip
            self.pin_class = LGPIOPin

    return HeaderLGPIOFactory()


def ensure_pin_factory():
    """Point gpiozero at the header gpiochip before the first device is created. Never raises."""
    from gpiozero import Device
    if Device.pin_factory is not None:  # tests set a MockFactory; keep whatever is already chosen
        GPIO_INFO['factory'] = type(Device.pin_factory).__name__
        return GPIO_INFO
    if os.environ.get('GPIOZERO_PIN_FACTORY'):
        return GPIO_INFO
    try:
        chip = os.environ.get('AGRIBOT_GPIO_CHIP')
        label = 'set by AGRIBOT_GPIO_CHIP'
        if chip is None:
            chip, label = find_header_chip()
        if chip is None:
            GPIO_INFO['error'] = 'No 40-pin header gpiochip found (is this a Raspberry Pi, and is the user in the gpio group?).'
            return GPIO_INFO
        Device.pin_factory = _header_factory(int(chip))
        GPIO_INFO.update(factory='LGPIOFactory', chip=int(chip), label=label, error='')
    except Exception as exc:
        GPIO_INFO['error'] = f'GPIO unavailable: {type(exc).__name__}: {exc}'
    return GPIO_INFO


class HardwareUnavailable(RuntimeError):
    pass


def wheel_channel(config, wheel):
    side, position = _WHEEL_KEYS[wheel]
    return config['drive'][side][position]


def used_pins(config):
    """Return {pin: purpose} for every GPIO the configuration claims.

    Raises HardwareUnavailable if a pin is missing, out of range or used twice.
    """
    claims = []
    if config.get('enabled'):
        for wheel in WHEELS:
            channel = wheel_channel(config, wheel)
            for key in ('enable', 'forward', 'backward'):
                claims.append((channel.get(key), f'{wheel}.{key}'))
        if config.get('emergency_stop_pin') is not None:
            claims.append((config.get('emergency_stop_pin'), 'emergency_stop'))
        pan = config.get('camera_pan', {})
        if pan.get('enabled'):
            for key in ('step_pin', 'direction_pin', 'enable_pin'):
                claims.append((pan.get(key), f'camera_pan.{key}'))
    buzzer = config.get('buzzer', {})
    if buzzer.get('enabled'):
        claims.append((buzzer.get('pin'), 'buzzer'))
    pins = {}
    for pin, purpose in claims:
        if type(pin) is not int or pin not in USABLE_BCM:
            raise HardwareUnavailable(f'{purpose}: BCM pin must be an integer from 2 to 27 (got {pin!r}).')
        if pin in pins:
            raise HardwareUnavailable(f'GPIO{pin} is used twice ({pins[pin]} and {purpose}).')
        pins[pin] = purpose
    return pins


def speed_to_duty(value, *, min_duty, trim):
    """Map a normalised command (-1..1) to a signed PWM duty for a DC gear motor.

    Small gear motors do not turn below roughly 30-40 % duty, and the L298N
    drops about 2 V, so any non-zero command starts at ``min_duty``.
    """
    if abs(value) < 1e-3:
        return 0.0
    duty = (min_duty + (1.0 - min_duty) * min(1.0, abs(value))) * trim
    return math.copysign(min(1.0, duty), value)


class DisabledHardware:
    ready = False
    camera_ready = False
    physical_estop = False
    position = None
    reason = 'Motor drivers and GPIO pins have not been configured.'

    def drive(self, left, right):
        raise HardwareUnavailable(self.reason)

    def wheel(self, name, value):
        raise HardwareUnavailable(self.reason)

    def stop(self):
        pass

    def step(self, direction):
        raise HardwareUnavailable(self.reason)

    def center(self):
        raise HardwareUnavailable(self.reason)

    def emergency_pressed(self):
        return False

    def close(self):
        self.stop()


class L298NChannel:
    """One L298N channel: ENx gets PWM speed, INa/INb set direction."""

    def __init__(self, name, enable, forward, backward, *, invert=False, frequency=1000):
        from gpiozero import DigitalOutputDevice, PWMOutputDevice
        self.name = name
        self.invert = bool(invert)
        self.direction = 0
        self.devices = []
        try:
            self.en = PWMOutputDevice(enable, frequency=frequency, initial_value=0)
            self.devices.append(self.en)
            self.in_a = DigitalOutputDevice(forward, initial_value=False)
            self.devices.append(self.in_a)
            self.in_b = DigitalOutputDevice(backward, initial_value=False)
            self.devices.append(self.in_b)
        except Exception:
            self.close()
            raise

    @property
    def duty(self):
        return float(self.en.value)

    def set(self, duty):
        """Signed duty -1..1. Changing direction always passes through 0 % first."""
        direction = 0 if duty == 0 else (1 if duty > 0 else -1)
        if self.invert:
            direction = -direction
        if direction != self.direction:
            self.en.value = 0
            self.in_a.value = direction > 0
            self.in_b.value = direction < 0
            self.direction = direction
        self.en.value = abs(duty)

    def stop(self, brake=False):
        self.en.value = 0
        if brake:
            # IN1 = IN2 = HIGH with EN on shorts the motor through the bridge.
            self.in_a.on()
            self.in_b.on()
            self.en.value = 1
        else:
            self.in_a.off()
            self.in_b.off()
        self.direction = 0

    def close(self):
        for device in reversed(self.devices):
            try:
                device.close()
            except Exception:
                pass
        self.devices = []


class DualL298NHardware:
    """Four-wheel skid-steer base on two L298N boards, plus optional camera stepper.

    Interface used by RobotController: ready, camera_ready, position, reason,
    physical_estop, drive(left, right), stop(), step(direction), center(),
    emergency_pressed(), close(). ``wheel()`` is for the bench test only.
    """
    ready = True
    reason = ''

    def __init__(self, config, *, allow_unverified=False):
        if config.get('driver') != 'dual_l298n':
            raise HardwareUnavailable('Set "driver": "dual_l298n" in robot_config.json.')
        if not config.get('hardware_verified') and not allow_unverified:
            raise HardwareUnavailable(
                'Wheels not verified yet. Lift the robot, run "python motor_test.py wheels", '
                'fix any "invert" flags, then set "hardware_verified": true and restart.')
        used_pins(config)
        ensure_pin_factory()
        if GPIO_INFO['error']:
            raise HardwareUnavailable(GPIO_INFO['error'])
        drive = config['drive']
        self.frequency = int(drive.get('pwm_frequency_hz', 1000))
        self.min_duty = float(drive.get('min_duty', 0.35))
        self.left_trim = float(drive.get('left_trim', 1.0))
        self.right_trim = float(drive.get('right_trim', 1.0))
        self.brake = drive.get('stop_mode', 'coast') == 'brake'
        if not 50 <= self.frequency <= 20000:
            raise HardwareUnavailable('pwm_frequency_hz must be between 50 and 20000.')
        if not 0 <= self.min_duty <= 0.8:
            raise HardwareUnavailable('min_duty must be between 0 and 0.8.')
        if not (0.5 <= self.left_trim <= 1 and 0.5 <= self.right_trim <= 1):
            raise HardwareUnavailable('left_trim/right_trim must be between 0.5 and 1.0.')
        self.devices = []
        self.channels = {}
        self.position = None
        self.camera_ready = False
        self.emergency = None
        self.physical_estop = False
        self.pan = config.get('camera_pan', {})
        try:
            for wheel in WHEELS:
                c = wheel_channel(config, wheel)
                channel = L298NChannel(wheel, c['enable'], c['forward'], c['backward'],
                                       invert=c.get('invert', False), frequency=self.frequency)
                self.channels[wheel] = channel
                self.devices.append(channel)
            if config.get('emergency_stop_pin') is not None:
                from gpiozero import Button
                # Normally-closed switch to GND: an open switch or broken wire means STOP.
                self.emergency = Button(config['emergency_stop_pin'], pull_up=True)
                self.devices.append(self.emergency)
                self.physical_estop = True
            if self.pan.get('enabled'):
                self._setup_pan()
            self.stop()
        except Exception:
            self._close_devices()
            raise

    def _setup_pan(self):
        from gpiozero import DigitalOutputDevice
        low, high = self.pan.get('min_steps'), self.pan.get('max_steps')
        if type(low) is not int or type(high) is not int or not -10000 <= low < 0 < high <= 10000:
            raise HardwareUnavailable('Set calibrated camera travel limits around zero.')
        self.direction = DigitalOutputDevice(self.pan['direction_pin']); self.devices.append(self.direction)
        self.pulse = DigitalOutputDevice(self.pan['step_pin']); self.devices.append(self.pulse)
        self.enable = DigitalOutputDevice(self.pan['enable_pin'], active_high=not self.pan.get('enable_active_low', True),
                                          initial_value=False)
        self.devices.append(self.enable)
        self.camera_ready = True

    def emergency_pressed(self):
        return bool(self.emergency is not None and not self.emergency.is_pressed)

    def _check(self, *values):
        if not all(isinstance(v, (int, float)) and math.isfinite(v) and -1 <= v <= 1 for v in values):
            raise ValueError('Wheel speeds must be finite and between -1 and 1.')
        if self.emergency_pressed():
            self.stop()
            raise HardwareUnavailable('Physical emergency stop is open.')

    def drive(self, left, right):
        """left/right: -1 (full reverse) .. 1 (full forward) for each side."""
        self._check(left, right)
        left_duty = speed_to_duty(left, min_duty=self.min_duty, trim=self.left_trim)
        right_duty = speed_to_duty(right, min_duty=self.min_duty, trim=self.right_trim)
        self.channels['front_left'].set(left_duty)
        self.channels['rear_left'].set(left_duty)
        self.channels['front_right'].set(right_duty)
        self.channels['rear_right'].set(right_duty)

    def wheel(self, name, value):
        """Bench test: run exactly one motor, all others stopped."""
        if name not in self.channels:
            raise ValueError(f'Unknown wheel {name!r}; use one of {", ".join(WHEELS)}.')
        self._check(value)
        trim = self.left_trim if name.endswith('left') else self.right_trim
        for other, channel in self.channels.items():
            if other != name:
                channel.stop()
        self.channels[name].set(speed_to_duty(value, min_duty=self.min_duty, trim=trim))

    def duties(self):
        return {name: round(channel.duty * (channel.direction or 1), 3) for name, channel in self.channels.items()}

    def stop(self):
        # Best effort on every output, even when one channel raises an error.
        errors = []
        for channel in self.channels.values():
            try:
                channel.stop(brake=self.brake)
            except Exception as exc:
                errors.append(exc)
        if getattr(self, 'enable', None):
            try:
                self.enable.off()
            except Exception as exc:
                errors.append(exc)
        if errors:
            raise HardwareUnavailable('Failed to stop an output; use the physical power switch.') from errors[0]

    def center(self):
        if not self.camera_ready:
            raise HardwareUnavailable('Camera stepper is not configured.')
        self.position = 0

    def step(self, direction):
        if not self.camera_ready or self.position is None:
            raise HardwareUnavailable('Align the camera to its calibrated center and set center first.')
        if self.emergency_pressed():
            self.stop()
            raise HardwareUnavailable('Physical emergency stop is open.')
        target = self.position + direction
        if not self.pan['min_steps'] <= target <= self.pan['max_steps']:
            raise HardwareUnavailable('Camera travel limit reached.')
        self.direction.value = (direction > 0) != bool(self.pan.get('invert_direction'))
        self.enable.on()
        try:
            time.sleep(0.001)
            self.pulse.on(); time.sleep(0.001); self.pulse.off()
            self.position = target
        finally:
            self.enable.off()

    def _close_devices(self):
        for device in reversed(self.devices):
            try:
                device.close()
            except Exception:
                pass
        self.devices = []

    def close(self):
        try:
            for channel in self.channels.values():
                try:
                    channel.stop(brake=False)
                except Exception:
                    pass
        finally:
            self._close_devices()


def build_hardware(config):
    if config.get('enabled') and config.get('driver') == 'dual_l298n':
        ensure_pin_factory()  # also reports GPIO health while the wheels are still locked
    if not config.get('enabled'):
        return DisabledHardware()
    try:
        return DualL298NHardware(config)
    except Exception as exc:
        hardware = DisabledHardware()
        message = str(exc)
        if 'busy' in message.lower():
            message += ' (another program, such as motor_test.py or a second web_app, is using the GPIO pins)'
        hardware.reason = message if isinstance(exc, HardwareUnavailable) else f'Hardware unavailable: {type(exc).__name__}: {message}'
        return hardware
