"""Buzzer signals so people near the robot can tell what it is doing.

Beep code (also printed by ``python motor_test.py buzzer``):

    startup      rising three beeps       service started, GPIO ready
    forward      1 short beep             wheels start moving forward
    left         2 short beeps            spinning left
    right        3 short beeps            spinning right
    backward     slow repeating beep      for as long as it reverses
    stop         1 long beep              wheels stopped
    capture      2 very short chirps      camera is taking a leaf photo
    healthy      1 high beep              leaf classified healthy
    disease      3 long low beeps         disease candidate found
    uncertain    2 falling beeps          retake / expert review needed
    tour_start   long + 2 short           patrol started
    tour_end     2 short + long           patrol finished
    error        5 fast beeps             tour interrupted (line lost, camera, ...)
    emergency    6 fast low beeps         emergency stop

An *active* buzzer module (built-in oscillator) only turns on and off, so every
pattern has the same pitch. A *passive* buzzer is driven with PWM and plays the
listed frequencies. The buzzer never raises into motion code: if the GPIO is
unavailable it silently becomes a no-op and reports the reason in status().
"""
from __future__ import annotations

import queue
import threading

# (frequency_hz, on_ms, off_ms)
PATTERNS = {
    'startup': [(2000, 80, 60), (2500, 80, 60), (3000, 140, 0)],
    'ready': [(3000, 60, 0)],
    'forward': [(2500, 90, 0)],
    'left': [(2500, 70, 80), (2500, 70, 0)],
    'right': [(2500, 70, 80), (2500, 70, 80), (2500, 70, 0)],
    'backward': [(1800, 250, 350)],
    'stop': [(1500, 250, 0)],
    'capture': [(3200, 35, 45), (3200, 35, 0)],
    'healthy': [(3000, 160, 0)],
    'disease': [(1200, 300, 150), (1200, 300, 150), (1200, 300, 0)],
    'uncertain': [(2000, 120, 100), (1500, 160, 0)],
    'tour_start': [(2000, 300, 100), (2500, 90, 70), (3000, 90, 0)],
    'tour_end': [(3000, 90, 70), (2500, 90, 70), (2000, 300, 0)],
    'error': [(1000, 60, 60)] * 4 + [(1000, 60, 0)],
    'emergency': [(900, 110, 70)] * 5 + [(900, 110, 0)],
}
LOOPING = {'backward'}
MOVEMENT = {'forward', 'left', 'right', 'backward', 'stop'}
RESULTS = {'healthy', 'disease', 'uncertain'}


class NullBuzzer:
    enabled = False

    def __init__(self, reason='Buzzer disabled in robot_config.json.'):
        self.reason = reason

    def play(self, name, *, urgent=False):
        pass

    def start_loop(self, name):
        pass

    def stop_loop(self):
        pass

    def status(self):
        return {'enabled': False, 'message': self.reason}

    def close(self):
        pass


class Buzzer:
    enabled = True

    def __init__(self, config):
        from gpiozero import DigitalOutputDevice, PWMOutputDevice
        from robot_hardware import GPIO_INFO, ensure_pin_factory
        ensure_pin_factory()
        if GPIO_INFO['error']:
            raise RuntimeError(GPIO_INFO['error'])
        self.config = config
        self.kind = config.get('type', 'active')
        if self.kind not in ('active', 'passive'):
            raise ValueError('buzzer.type must be "active" or "passive".')
        self.movement_beeps = bool(config.get('movement_beeps', True))
        self.result_beeps = bool(config.get('result_beeps', True))
        self.duty = min(0.5, max(0.05, float(config.get('passive_duty', 0.5))))
        active_high = bool(config.get('active_high', True))
        if self.kind == 'passive':
            self.device = PWMOutputDevice(config['pin'], active_high=active_high, initial_value=0, frequency=2000)
        else:
            self.device = DigitalOutputDevice(config['pin'], active_high=active_high, initial_value=False)
        self.reason = ''
        self.last = None
        self._queue = queue.Queue(maxsize=8)
        self._loop = None
        self._interrupt = threading.Event()
        self._closed = threading.Event()
        self._thread = threading.Thread(target=self._run, name='buzzer', daemon=True)
        self._thread.start()

    def _allowed(self, name):
        if name not in PATTERNS:
            return False
        if name in MOVEMENT and not self.movement_beeps:
            return False
        if name in RESULTS and not self.result_beeps:
            return False
        return True

    def play(self, name, *, urgent=False):
        if not self._allowed(name) and not urgent:
            return
        if urgent:
            self._loop = None
            while True:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break
            self._interrupt.set()
        try:
            self._queue.put_nowait(name)
        except queue.Full:
            pass

    def start_loop(self, name):
        if not self._allowed(name):
            return
        self._loop = name

    def stop_loop(self):
        if self._loop is not None:
            self._loop = None
            self._interrupt.set()

    def status(self):
        return {'enabled': True, 'type': self.kind, 'pin': self.config.get('pin'), 'last': self.last,
                'movement_beeps': self.movement_beeps, 'message': self.reason}

    def _on(self, frequency):
        if self.kind == 'passive':
            self.device.frequency = frequency
            self.device.value = self.duty
        else:
            self.device.on()

    def _off(self):
        try:
            if self.kind == 'passive':
                self.device.value = 0
            else:
                self.device.off()
        except Exception:
            pass

    def _run(self):
        while not self._closed.is_set():
            try:
                name = self._queue.get(timeout=0.05)
            except queue.Empty:
                name = self._loop
                if name is None:
                    continue
            self._interrupt.clear()
            self.last = name
            try:
                for frequency, on_ms, off_ms in PATTERNS[name]:
                    if self._interrupt.is_set() or self._closed.is_set():
                        break
                    self._on(frequency)
                    self._interrupt.wait(on_ms / 1000)
                    self._off()
                    if off_ms:
                        self._interrupt.wait(off_ms / 1000)
            except Exception as exc:
                self.reason = f'Buzzer error: {exc}'
            finally:
                self._off()

    def close(self):
        self._closed.set()
        self._interrupt.set()
        self._thread.join(timeout=1)
        self._off()
        try:
            self.device.close()
        except Exception:
            pass


def build_buzzer(config):
    """Create the buzzer from robot_config.json; never raises."""
    settings = config.get('buzzer') or {}
    if not settings.get('enabled'):
        return NullBuzzer()
    try:
        from robot_hardware import used_pins
        used_pins(config)
        return Buzzer(settings)
    except Exception as exc:
        return NullBuzzer(f'Buzzer unavailable: {type(exc).__name__}: {exc}')
