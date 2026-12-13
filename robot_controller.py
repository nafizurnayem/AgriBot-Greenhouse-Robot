"""Supervised robot motion and stop-inspect-continue greenhouse patrols.

Navigation modes (robot_config.json -> navigation.mode):

* ``timed_stops`` (default, no extra hardware): the camera faces the plant row.
  The robot drives straight for ``travel_seconds``, stops, waits
  ``settle_seconds``, captures and classifies one leaf photo, then repeats.
* ``line_follow``: needs the camera pan stepper. The camera turns to the floor,
  follows a black tape line for ``travel_seconds``, stops, turns to the leaves
  and captures.

Every motion command expires after ``command_timeout_seconds`` unless it is
refreshed, so a crashed browser, network loss or a stuck thread stops the
wheels. The buzzer announces each movement change, each capture and each result.
"""
from __future__ import annotations
import json
import math
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from buzzer import NullBuzzer, build_buzzer
from robot_hardware import GPIO_INFO, DisabledHardware, build_hardware, HardwareUnavailable

BUSY_MODES = ('following', 'driving', 'positioning', 'inspecting', 'manual_capture')
NAVIGATION_MODES = ('timed_stops', 'line_follow')


class RobotController:
    def __init__(self, config_path, camera, capture, store, *, hardware=None, buzzer=None, clock=time.monotonic, start_watchdog=True):
        self.config = json.loads(Path(config_path).read_text())
        self.config.setdefault('navigation', {}).setdefault('mode', 'line_follow')
        self.config.setdefault('turn_speed', self.config.get('max_speed'))
        self.config['autopilot'].setdefault('require_operator', True)
        self.camera, self.capture, self.store = camera, capture, store
        self.clock = clock
        self.lock = threading.RLock()
        self._validate_limits()
        gpio_off = os.environ.get('AGRIBOT_DISABLE_GPIO') == '1'
        if hardware is None:
            hardware = DisabledHardware() if gpio_off else build_hardware(self.config)
            if gpio_off: hardware.reason = 'GPIO disabled by AGRIBOT_DISABLE_GPIO=1.'
        if buzzer is None:
            buzzer = NullBuzzer('GPIO disabled by AGRIBOT_DISABLE_GPIO=1.') if gpio_off else build_buzzer(self.config)
        self.hardware, self.buzzer = hardware, buzzer
        self.mode = 'idle'
        self.error = ''
        self.estopped = False
        self.owner = None
        self.sequences = {}
        self.last_operator = 0.0
        self.drive_deadline = 0.0
        self.moving = False
        self.motion = None
        self.cancel = threading.Event()
        self.closed = threading.Event()
        self.thread = None
        self.mission_id = None
        self.mission_deadline = 0
        self.station = 0
        self.line = {}
        self.latest_inspection_id = None
        self._beep('startup')
        if start_watchdog:
            threading.Thread(target=self._watchdog, name='motion-watchdog', daemon=True).start()

    # ----------------------------------------------------------------- config
    def _validate_limits(self):
        bounds = {'max_speed': (0.05, 1), 'turn_speed': (0.05, 1), 'command_timeout_seconds': (0.1, 1),
                  'operator_timeout_seconds': (1, 5)}
        for key, (low, high) in bounds.items():
            value = self.config.get(key)
            if not isinstance(value, (float, int)) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f'Invalid robot configuration: {key}')
        auto = self.config['autopilot']
        for key, low, high in [('speed', .05, 1), ('steering_gain', .01, 1), ('travel_seconds', .5, 60),
                               ('settle_seconds', .3, 10), ('max_stations', 1, 200), ('max_duration_seconds', 5, 3600),
                               ('roi_top', .2, .9), ('black_threshold', 1, 200), ('min_area', 10, 1000)]:
            value = auto.get(key)
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f'Invalid autopilot configuration: {key}')
        if type(auto['max_stations']) is not int:
            raise ValueError('max_stations must be an integer')
        if auto['speed'] > self.config['max_speed']:
            raise ValueError('autopilot.speed must not exceed max_speed')
        if self.config['navigation']['mode'] not in NAVIGATION_MODES:
            raise ValueError(f'navigation.mode must be one of {NAVIGATION_MODES}')

    @property
    def navigation_mode(self):
        return self.config['navigation']['mode']

    # ----------------------------------------------------------------- buzzer
    def _beep(self, name, *, urgent=False):
        try: self.buzzer.play(name, urgent=urgent)
        except Exception: pass

    def _set_motion(self, name):
        """Announce wheel-state changes: a new direction, or stopping."""
        if name == self.motion: return
        previous, self.motion = self.motion, name
        try:
            self.buzzer.stop_loop()
            if name is None:
                if previous is not None: self.buzzer.play('stop')
            elif name == 'backward':
                self.buzzer.play('backward'); self.buzzer.start_loop('backward')
            else:
                self.buzzer.play(name)
        except Exception:
            pass

    def announce_result(self, workflow):
        """Beep the classification outcome of one inspection."""
        workflow = workflow or {}
        if workflow.get('route') == 'healthy_monitor': self._beep('healthy')
        elif workflow.get('disease_detected'): self._beep('disease')
        else: self._beep('uncertain')

    # ---------------------------------------------------------------- control
    def _claim(self, client):
        if not isinstance(client, str) or not 8 <= len(client) <= 100:
            raise ValueError('A valid control session is required.')
        now = self.clock()
        if self.owner not in (None, client) and now - self.last_operator <= self.config['operator_timeout_seconds']:
            raise HardwareUnavailable('Another browser is controlling the robot.')
        self.owner, self.last_operator = client, now

    def _ready(self):
        if self.estopped:
            raise HardwareUnavailable('Emergency stop is latched. Inspect the robot before resetting it.')
        if not self.hardware.ready:
            raise HardwareUnavailable(self.hardware.reason)
        if self.hardware.emergency_pressed():
            self.stop('Physical emergency stop', emergency=True)
            raise HardwareUnavailable('Physical emergency stop is open.')

    def _autopilot_ready(self):
        if not (self.hardware.ready and self.config['autopilot']['calibrated']):
            return False
        if self.navigation_mode == 'timed_stops':
            return True
        pan = self.config['camera_pan']
        return bool(self.hardware.camera_ready and self.hardware.position is not None
                    and all(type(pan.get(k)) is int for k in ('navigation_steps', 'inspection_steps')))

    def _unattended(self):
        return bool(self.mission_id and self.thread and self.thread.is_alive()
                    and not self.config['autopilot']['require_operator'])

    def status(self):
        with self.lock:
            return {'mode': self.mode, 'hardware_ready': self.hardware.ready, 'camera_pan_ready': self.hardware.camera_ready,
                    'autopilot_ready': self._autopilot_ready(), 'configuration_message': self.hardware.reason,
                    'navigation_mode': self.navigation_mode, 'emergency_stopped': self.estopped, 'error': self.error,
                    'moving': self.moving, 'motion': self.motion,
                    'physical_estop': bool(getattr(self.hardware, 'physical_estop', False)),
                    'camera_position_steps': self.hardware.position, 'mission_id': self.mission_id,
                    'station': self.station, 'line': self.line, 'latest_inspection_id': self.latest_inspection_id,
                    'unattended': not self.config['autopilot']['require_operator'],
                    'buzzer': self.buzzer.status(), 'automatic_treatment': False, 'gpio': dict(GPIO_INFO),
                    'patrol': {key: self.config['autopilot'].get(key) for key in
                               ('calibrated', 'speed', 'travel_seconds', 'settle_seconds', 'max_stations',
                                'max_duration_seconds', 'require_operator')}}

    def _drive(self, left, right):
        self._ready()
        cap = max(self.config['max_speed'], self.config['turn_speed'])
        self.hardware.drive(max(-cap, min(cap, left)), max(-cap, min(cap, right)))
        self.moving = bool(left or right)
        self.drive_deadline = self.clock() + self.config['command_timeout_seconds']

    def _stop_outputs(self):
        stopped = True
        try:
            self.hardware.stop()
        except Exception as exc:
            stopped = False
            self.error = str(exc)
            self.estopped = True
        finally:
            self.moving = False
            self.drive_deadline = 0
            self._set_motion(None)
        return stopped

    def stop(self, reason='Stopped by operator', *, emergency=False):
        with self.lock:
            self.cancel.set()
            stopped = self._stop_outputs()
            newly = emergency and not self.estopped
            self.estopped = self.estopped or emergency
            if stopped: self.error = reason
            self.mode = 'emergency_stop' if self.estopped else 'stopped'
            self.owner = None
            if newly: self._beep('emergency', urgent=True)
        return self.status()

    def reset(self, client):
        with self.lock:
            self._claim(client)
            if self.thread and self.thread.is_alive():
                raise HardwareUnavailable('Wait for the current inspection to finish.')
            if self.hardware.emergency_pressed():
                raise HardwareUnavailable('Release the physical emergency stop first.')
            if not self._stop_outputs():
                raise HardwareUnavailable(self.error)
            self.estopped = False
            self.mode, self.error = 'idle', ''
            self._beep('ready')
        return self.status()

    def heartbeat(self, client):
        with self.lock:
            if self.owner != client:
                raise HardwareUnavailable('This browser does not hold the control session.')
            self.last_operator = self.clock()
        return self.status()

    def manual(self, action, client, sequence=None):
        if sequence is not None:
            if type(sequence) is not int or sequence < 1 or not isinstance(client, str) or not 8 <= len(client) <= 100:
                raise ValueError('Invalid command sequence or session.')
            with self.lock:
                if sequence <= self.sequences.get(client, 0):
                    raise HardwareUnavailable('Expired control command ignored.')
                if len(self.sequences) >= 128 and client not in self.sequences:
                    raise HardwareUnavailable('Too many controller sessions; restart the service while stopped.')
                self.sequences[client] = sequence
        if action == 'stop': return self.stop()
        if action == 'emergency_stop': return self.stop('Emergency stop pressed', emergency=True)
        if action == 'reset': return self.reset(client)
        if action == 'buzzer_test':
            self._beep('startup')
            return self.status()
        with self.lock:
            if sequence is not None and sequence < self.sequences.get(client, 0):
                raise HardwareUnavailable("Expired control command ignored.")
            self._ready()
            self._claim(client)
            if self.mode in BUSY_MODES or (self.thread and self.thread.is_alive()):
                raise HardwareUnavailable('Stop the current tour or wait for capture before manual movement.')
            if action == 'camera_center':
                self._stop_outputs()
                self.hardware.center()
                return self.status()
            if action in ('camera_left', 'camera_right'):
                self._stop_outputs()
                if not self.hardware.camera_ready or self.hardware.position is None:
                    raise HardwareUnavailable('Configure the stepper and set the calibrated camera center first.')
                count = self.config['camera_pan'].get('jog_steps', 20)
                if type(count) is not int or not 1 <= count <= 200: raise ValueError('Invalid jog_steps')
                target = self.hardware.position + (-count if action == 'camera_left' else count)
                self._validate_pan_target(target)
                self.cancel.clear()
                self.thread = threading.Thread(target=self._manual_pan, args=(target,), daemon=True)
                self.mode = 'positioning'
                self.thread.start()
            else:
                # Skid steer: both wheels on a side get the same command.
                drive, turn = self.config['max_speed'], self.config['turn_speed']
                speeds = {'forward': (drive, drive), 'backward': (-drive, -drive),
                          'left': (-turn, turn), 'right': (turn, -turn)}
                if action not in speeds: raise ValueError('Unknown manual control.')
                # Fresh live video is required for supervised movement.
                try:
                    self.camera.latest_image()
                except RuntimeError:
                    self._stop_outputs()
                    raise
                self.mode, self.error = 'manual', ''
                self._drive(*speeds[action])
                self._set_motion(action)
        return self.status()

    # ------------------------------------------------------------ camera pan
    def _validate_pan_target(self, target):
        pan = self.config['camera_pan']
        if type(target) is not int or not pan['min_steps'] <= target <= pan['max_steps']:
            raise HardwareUnavailable('Camera target exceeds calibrated travel limits.')

    def _pan_to(self, target):
        self._validate_pan_target(target)
        while not self.cancel.is_set():
            with self.lock:
                self._ready()
                if self.hardware.position == target: return
                self.hardware.step(1 if target > self.hardware.position else -1)
            if self.cancel.wait(.003): break
        raise HardwareUnavailable('Camera move stopped.')

    def _pan_if_available(self, key):
        """Timed-stop tours use the stepper only when it is configured and centred."""
        target = self.config['camera_pan'].get(key)
        if self.hardware.camera_ready and self.hardware.position is not None and type(target) is int:
            self._pan_to(target)
            return True
        return False

    def _manual_pan(self, target):
        try: self._pan_to(target)
        except Exception as exc: self.stop(str(exc))
        finally:
            with self.lock:
                self._stop_outputs()
                if not self.cancel.is_set(): self.mode = 'idle'

    @contextmanager
    def manual_capture(self):
        with self.lock:
            if (self.thread and self.thread.is_alive()) or self.mode == 'manual_capture':
                raise HardwareUnavailable('A tour or capture is already running.')
            self._stop_outputs()
            self.mode = 'manual_capture'
        self._beep('capture')
        try: yield
        finally:
            with self.lock:
                if self.mode == 'manual_capture': self.mode = 'emergency_stop' if self.estopped else 'idle'

    # ------------------------------------------------------------------ tours
    def start_tour(self, client):
        with self.lock:
            self._ready()
            self._claim(client)
            if self.mode == 'manual_capture' or (self.thread and self.thread.is_alive()):
                raise HardwareUnavailable('A capture or tour is already running.')
            if not self._autopilot_ready():
                if self.navigation_mode == 'timed_stops':
                    raise HardwareUnavailable('Measure travel_seconds for your plant spacing, then set autopilot.calibrated to true.')
                raise HardwareUnavailable('Calibrate floor view, leaf view and line detection before starting a tour.')
            if self.navigation_mode == 'line_follow':
                for key in ('navigation_steps', 'inspection_steps'):
                    self._validate_pan_target(self.config['camera_pan'][key])
            self.camera.latest_image()
            self._stop_outputs()
            self.cancel.clear()
            self.mission_id = self.store.create_mission()
            self.station, self.error = 0, ''
            self.mode = 'positioning'
            self.mission_deadline = self.clock() + self.config['autopilot']['max_duration_seconds']
            self.thread = threading.Thread(target=self._tour, args=(self.mission_id,), name='greenhouse-tour', daemon=True)
            self.thread.start()
            self._beep('tour_start')
        return self.status()

    def _travel_timed(self, config, began):
        """Drive straight for travel_seconds while the camera stays fresh."""
        moving_since = self.clock()
        while self.clock() - moving_since < config['travel_seconds'] and not self.cancel.is_set():
            if self.clock() - began >= config['max_duration_seconds']:
                raise HardwareUnavailable('Maximum tour duration reached.')
            self.camera.latest_image()  # raises if video is stale: no blind driving
            with self.lock:
                if self.cancel.is_set(): break
                self.mode = 'driving'
                self._drive(config['speed'], config['speed'])
                self._set_motion('forward')
            self.cancel.wait(.1)

    def _travel_line(self, config, began):
        from line_follower import detect_black_line
        moving_since = self.clock()
        while self.clock() - moving_since < config['travel_seconds'] and not self.cancel.is_set():
            if self.clock() - began >= config['max_duration_seconds']:
                raise HardwareUnavailable('Maximum tour duration reached.')
            frame = self.camera.latest_image()
            line = detect_black_line(frame, config)
            with self.lock:
                self.line = line
                if self.cancel.is_set(): break
                if not line['found']: raise HardwareUnavailable(line['reason'])
                self.mode = 'following'
                correction = line['error'] * config['steering_gain']
                # Slow one side; no unobserved reverse/search turns.
                self._drive(max(0, config['speed'] + correction), max(0, config['speed'] - correction))
                self._set_motion('forward')
            self.cancel.wait(.05)

    def _tour(self, mission_id):
        config = self.config['autopilot']
        pan = self.config['camera_pan']
        line_mode = self.navigation_mode == 'line_follow'
        began = self.clock()
        outcome, note = 'stopped', 'Tour stopped by operator'
        try:
            while not self.cancel.is_set():
                self.mode = 'positioning'
                if line_mode:
                    self._pan_to(pan['navigation_steps'])
                    if self.cancel.wait(config['settle_seconds']): break
                    self._travel_line(config, began)
                else:
                    if self._pan_if_available('navigation_steps') and self.cancel.wait(config['settle_seconds']): break
                    self._travel_timed(config, began)
                with self.lock: self._stop_outputs()
                if self.cancel.is_set(): break
                self.mode = 'positioning'
                if line_mode: self._pan_to(pan['inspection_steps'])
                else: self._pan_if_available('inspection_steps')
                if self.cancel.wait(config['settle_seconds']): break
                self.mode = 'inspecting'
                with self.lock: self.station += 1
                self._beep('capture')
                inspection_id = self.capture(mission_id, self.station)
                with self.lock: self.latest_inspection_id = inspection_id
                if self.cancel.is_set(): break
                if self.station >= config['max_stations']:
                    outcome, note = 'completed_limit', 'Configured station limit reached; coverage is not independently verified.'
                    break
        except Exception as exc:
            outcome, note = 'interrupted', str(exc)
            with self.lock: self.error = note
        finally:
            with self.lock:
                self._stop_outputs()
                if self.estopped: outcome, note = 'emergency_stopped', self.error
                elif self.cancel.is_set(): outcome, note = 'stopped', self.error or note
                self.mode = 'emergency_stop' if self.estopped else 'idle'
                self.owner = None
                self.mission_deadline = 0
            if outcome == 'interrupted': self._beep('error')
            elif outcome != 'emergency_stopped': self._beep('tour_end')
            self.store.finish_mission(mission_id, outcome, note)

    # --------------------------------------------------------------- watchdog
    def watchdog_tick(self):
        with self.lock:
            if self.hardware.ready and self.hardware.emergency_pressed():
                if not self.estopped: self.stop('Physical emergency stop opened', emergency=True)
            elif self.mission_deadline and self.clock() > self.mission_deadline:
                self.stop('Maximum tour duration reached')
            elif (self.owner and self.clock() - self.last_operator > self.config['operator_timeout_seconds']
                  and not self._unattended()):
                self.stop('Controller connection lost')
            elif self.moving and self.clock() > self.drive_deadline:
                self._stop_outputs()
                if self.mode == 'manual': self.mode = 'idle'

    def _watchdog(self):
        while not self.closed.wait(.05):
            try: self.watchdog_tick()
            except Exception as exc: self.stop(str(exc), emergency=True)

    def close(self):
        if self.closed.is_set(): return
        self.stop('Service stopping')
        self.closed.set()
        if self.thread: self.thread.join(timeout=2)
        self.hardware.close()
        self.buzzer.close()
