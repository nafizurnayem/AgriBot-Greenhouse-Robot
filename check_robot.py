"""Simulated motor, buzzer and patrol tests. Uses gpiozero mock pins; never drives real hardware."""
import copy
import json
import tempfile
import time
from pathlib import Path
import numpy as np
from PIL import Image
from inspection_store import InspectionStore
from line_follower import detect_black_line
from robot_controller import RobotController
from robot_hardware import (HardwareUnavailable, DisabledHardware, DualL298NHardware, build_hardware,
                            speed_to_duty, used_pins, wheel_channel, WHEELS)

ROOT = Path(__file__).resolve().parent


class FakeHardware:
    ready = camera_ready = True
    physical_estop = False
    reason = 'Simulation only'
    position = 0
    def __init__(self): self.moves = []; self.stops = 0; self.pressed = False
    def drive(self, l, r): self.moves.append((l, r))
    def stop(self): self.stops += 1
    def step(self, d): self.position += d
    def center(self): self.position = 0
    def emergency_pressed(self): return self.pressed
    def close(self): self.stop()


class RecordingBuzzer:
    enabled = True
    def __init__(self): self.played = []; self.loop = None
    def play(self, name, *, urgent=False): self.played.append(name)
    def start_loop(self, name): self.loop = name
    def stop_loop(self): self.loop = None
    def status(self): return {'enabled': True, 'type': 'test', 'pin': None, 'last': self.played[-1] if self.played else None}
    def close(self): pass


class Camera:
    def __init__(self, frame): self.frame = frame; self.fail = False
    def latest_image(self):
        if self.fail: raise RuntimeError('Stale camera frame')
        return Image.fromarray(self.frame)


def mock_pins():
    from gpiozero import Device
    from gpiozero.pins.mock import MockFactory, MockPWMPin
    if Device.pin_factory is not None:
        Device.pin_factory.close()
    Device.pin_factory = MockFactory(pin_class=MockPWMPin)
    return Device.pin_factory


def check_l298n(base):
    factory = mock_pins()
    config = copy.deepcopy(base)
    assert used_pins(config)  # shipped pin map is unique and in range
    # Unverified wheels must not start the GPIO adapter in the service.
    hardware = build_hardware({**config, 'hardware_verified': False})
    assert isinstance(hardware, DisabledHardware) and 'motor_test.py' in hardware.reason
    duplicate = copy.deepcopy(config); duplicate['buzzer']['pin'] = duplicate['drive']['left_driver']['front']['enable']
    try: used_pins(duplicate)
    except HardwareUnavailable as exc: assert 'used twice' in str(exc)
    else: raise AssertionError('Duplicate GPIO accepted')
    assert speed_to_duty(0, min_duty=.35, trim=1) == 0
    assert abs(speed_to_duty(.5, min_duty=.35, trim=1) - .675) < 1e-9
    assert abs(speed_to_duty(-1, min_duty=.35, trim=1) + 1) < 1e-9

    config['hardware_verified'] = True
    for side in ('left_driver', 'right_driver'):  # test from a known wiring, whatever the robot's own invert flags are
        for channel in ('front', 'rear'): config['drive'][side][channel]['invert'] = False
    config['drive']['right_driver']['rear']['invert'] = True
    hw = DualL298NHardware(config)
    pin = lambda n: factory.pin(n).state
    def state(wheel):
        c = wheel_channel(config, wheel)
        return pin(c['enable']), pin(c['forward']), pin(c['backward'])
    hw.drive(.5, .5)
    for wheel in WHEELS:
        duty, a, b = state(wheel)
        assert abs(duty - .675) < 1e-6, (wheel, duty)
        expected = (0, 1) if wheel == 'rear_right' else (1, 0)  # inverted motor reverses its IN pins
        assert (a, b) == expected, (wheel, a, b)
    hw.drive(-.5, .5)  # spin left: left side backward, right side forward
    assert state('front_left')[1:] == (0, 1) and state('rear_left')[1:] == (0, 1)
    assert state('front_right')[1:] == (1, 0) and state('rear_right')[1:] == (0, 1)
    hw.stop()
    assert all(state(w) == (0, 0, 0) for w in WHEELS)
    hw.wheel('rear_left', .3)
    assert state('rear_left')[0] > 0 and all(state(w)[0] == 0 for w in WHEELS if w != 'rear_left')
    hw.stop()
    try: hw.drive(float('nan'), 0)
    except ValueError: pass
    else: raise AssertionError('NaN speed accepted')
    hw.close()

    # Optional normally-closed emergency switch: open circuit (pin high) means stop.
    factory = mock_pins()
    config['emergency_stop_pin'] = 27
    hw = DualL298NHardware(config)
    factory.pin(27).drive_low(); assert not hw.emergency_pressed()
    hw.drive(.4, .4)
    factory.pin(27).drive_high(); assert hw.emergency_pressed()
    try: hw.drive(.4, .4)
    except HardwareUnavailable: pass
    else: raise AssertionError('Open emergency switch allowed driving')
    assert all(state(w)[0] == 0 for w in WHEELS)
    hw.close()


def check_buzzer(base):
    from buzzer import Buzzer, build_buzzer, NullBuzzer
    factory = mock_pins()
    buzzer = Buzzer(base['buzzer'])
    pin = factory.pin(base['buzzer']['pin'])
    seen = []
    buzzer.play('right')
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        seen.append(pin.state); time.sleep(.005)
    rises = sum(1 for a, b in zip(seen, seen[1:]) if not a and b) + (1 if seen and seen[0] else 0)
    assert rises == 3, f'right should beep 3 times, got {rises}'
    buzzer.start_loop('backward'); time.sleep(.7); buzzer.stop_loop(); time.sleep(.3)
    assert pin.state == 0 and buzzer.last == 'backward'
    buzzer.close()
    assert isinstance(build_buzzer({**base, 'buzzer': {**base['buzzer'], 'enabled': False}}), NullBuzzer)


def main():
    base = json.loads((ROOT / 'robot_config.json').read_text())
    check_l298n(base)
    check_buzzer(base)
    config = copy.deepcopy(base)
    config['navigation']['mode'] = 'line_follow'
    frame = np.full((480, 640, 3), 255, dtype=np.uint8); frame[:, 310:330] = 0
    left = frame.copy(); left[:] = 255; left[:, 140:160] = 0
    assert detect_black_line(frame, config['autopilot'])['found']
    assert abs(detect_black_line(frame, config['autopilot'])['error']) < .05
    assert detect_black_line(left, config['autopilot'])['error'] < -.4
    assert not detect_black_line(np.zeros_like(frame), config['autopilot'])['found']
    assert not detect_black_line(np.full_like(frame, 255), config['autopilot'])['found']
    forks = np.full_like(frame, 255); forks[:, 100:125] = 0; forks[:, 500:525] = 0
    assert not detect_black_line(forks, config['autopilot'])['found']
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / 'config.json'; path.write_text(json.dumps(config))
        store = InspectionStore(Path(temp) / 'data.sqlite3')
        camera = Camera(frame)
        disabled = RobotController(path, camera, lambda *_: None, store, hardware=DisabledHardware(), buzzer=RecordingBuzzer(), start_watchdog=False)
        try: disabled.manual('forward', 'test-client')
        except HardwareUnavailable: pass
        else: raise AssertionError('Unconfigured motors were allowed')
        config['camera_pan'].update(min_steps=-40, max_steps=40, navigation_steps=0, inspection_steps=5)
        config['autopilot'].update(calibrated=True, travel_seconds=.5, settle_seconds=.3, max_stations=2)
        path.write_text(json.dumps(config))
        hw = FakeHardware(); now = [10.0]; beeps = RecordingBuzzer()
        controller = RobotController(path, camera, lambda *_: None, store, hardware=hw, buzzer=beeps, clock=lambda: now[0], start_watchdog=False)
        assert beeps.played == ['startup']
        controller.manual('forward', 'test-client', 1); assert controller.moving
        assert hw.moves[-1] == (config['max_speed'], config['max_speed']) and beeps.played[-1] == 'forward'
        now[0] += 1; controller.watchdog_tick(); assert not controller.moving and beeps.played[-1] == 'stop'
        controller.manual('forward', 'test-client', 2)
        controller.manual('stop', 'test-client', 3)
        try: controller.manual('forward', 'test-client', 2)
        except HardwareUnavailable: pass
        else: raise AssertionError('Out-of-order command restarted motion')
        controller.manual('forward', 'test-client', 4)
        now[0] += 4; controller.watchdog_tick(); assert not controller.moving and controller.cancel.is_set()
        controller.stop(emergency=True); assert beeps.played[-1] == 'emergency'
        try: controller.manual('forward', 'test-client', 5)
        except HardwareUnavailable: pass
        else: raise AssertionError('Emergency latch bypassed')
        controller.reset('test-client'); hw.pressed = True; controller.watchdog_tick(); assert controller.estopped
        hw.pressed = False; controller.reset('test-client')
        # Skid-steer turns use turn_speed with opposite sides; reverse loops the buzzer.
        controller.manual('left', 'test-client', 6)
        assert hw.moves[-1] == (-config['turn_speed'], config['turn_speed']) and beeps.played[-1] == 'left'
        controller.manual('backward', 'test-client', 7)
        assert hw.moves[-1][0] < 0 and beeps.loop == 'backward'
        controller.manual('stop', 'test-client', 8); assert beeps.loop is None and beeps.played[-1] == 'stop'
        controller.reset('test-client')
        controller.manual('buzzer_test', 'test-client', 9); assert beeps.played[-1] == 'startup'
        camera.fail = True
        try: controller.manual('forward', 'test-client', 10)
        except RuntimeError: pass
        else: raise AssertionError('Stale video allowed driving')
        camera.fail = False
        with controller.manual_capture():
            assert beeps.played[-1] == 'capture'
            try: controller.manual('left', 'test-client', 11)
            except HardwareUnavailable: pass
            else: raise AssertionError('Movement allowed during capture')
        controller.announce_result({'route': 'healthy_monitor'}); assert beeps.played[-1] == 'healthy'
        controller.announce_result({'route': 'accepted_disease_rag_required', 'disease_detected': True}); assert beeps.played[-1] == 'disease'
        controller.announce_result({'route': 'expert_review'}); assert beeps.played[-1] == 'uncertain'
        controller.close()

        def capture(mission_id, station):
            assert not tour.moving, 'Robot must stop before inspection'
            result = {'route': 'accepted_disease_rag_required', 'prediction': {'class_name': 'Tomato___Early_blight', 'display_name': 'Tomato Early Blight', 'confidence': .95, 'quality': {'accepted': True}}, 'disease_detected': True}
            return store.record(source='simulation', sample_id=f'Stop {station}', image_sha256='test', workflow=result, expert_label=None, model_sha256='test', runtime='simulation', mission_id=mission_id, station_index=station)

        def run_tour(tour, client='test-client', heartbeat=True):
            mid = tour.start_tour(client)['mission_id']
            deadline = time.monotonic() + 10
            while tour.thread.is_alive() and time.monotonic() < deadline:
                if heartbeat: tour.heartbeat(client)
                time.sleep(.1)
            assert not tour.thread.is_alive()
            return mid

        # Line-follow patrol with camera pan.
        line_beeps = RecordingBuzzer()
        tour = RobotController(path, camera, capture, store, hardware=FakeHardware(), buzzer=line_beeps)
        mission = store.mission(run_tour(tour))
        assert mission['status'] == 'completed_limit', mission
        assert mission['counts'] == {'total': 2, 'disease': 2, 'healthy': 0, 'review': 0}
        assert store.summary()['accepted'] == 2 and not tour.moving
        assert line_beeps.played[1] == 'tour_start' and line_beeps.played[-1] == 'tour_end'
        assert line_beeps.played.count('capture') == 2 and 'forward' in line_beeps.played
        # A missing line interrupts, without fabricating an inspection.
        camera.frame = np.full_like(frame, 255)
        mid = tour.start_tour('test-client')['mission_id']; tour.thread.join(3)
        assert store.mission(mid)['status'] == 'interrupted' and line_beeps.played[-1] == 'error'
        assert not store.mission(mid)['inspections']
        abandoned = store.create_mission(); store.recover_missions(); assert store.mission(abandoned)['status'] == 'interrupted'
        tour.close()

        # Timed-stop patrol (default): no camera pan or floor line needed.
        timed = copy.deepcopy(config)
        timed['navigation']['mode'] = 'timed_stops'
        timed['camera_pan'] = base['camera_pan']
        path.write_text(json.dumps(timed))
        hw_timed = FakeHardware(); hw_timed.camera_ready = False; hw_timed.position = None
        tour = RobotController(path, camera, capture, store, hardware=hw_timed, buzzer=RecordingBuzzer())
        assert tour.status()['autopilot_ready'] and tour.status()['navigation_mode'] == 'timed_stops'
        mission = store.mission(run_tour(tour))
        assert mission['status'] == 'completed_limit' and mission['counts']['total'] == 2, mission
        speed = timed['autopilot']['speed']
        assert hw_timed.moves and all(m == (speed, speed) for m in hw_timed.moves)
        camera.fail = True
        try: tour.start_tour('test-client')
        except RuntimeError: pass
        else: raise AssertionError('Tour started without live video')
        camera.fail = False
        tour.close()

        # Uncalibrated timed tours are refused.
        timed['autopilot']['calibrated'] = False; path.write_text(json.dumps(timed))
        tour = RobotController(path, camera, capture, store, hardware=FakeHardware(), buzzer=RecordingBuzzer(), start_watchdog=False)
        try: tour.start_tour('test-client')
        except HardwareUnavailable as exc: assert 'travel_seconds' in str(exc)
        else: raise AssertionError('Uncalibrated tour started')
        tour.close()

        # Supervised tours stop when the page disappears; unattended tours keep going.
        timed['autopilot'].update(calibrated=True, travel_seconds=4.5, max_stations=1); path.write_text(json.dumps(timed))
        for unattended in (False, True):
            timed['autopilot']['require_operator'] = not unattended; path.write_text(json.dumps(timed))
            tour = RobotController(path, camera, capture, store, hardware=FakeHardware(), buzzer=RecordingBuzzer())
            mid = run_tour(tour, heartbeat=False)
            status = store.mission(mid)['status']
            assert status == ('completed_limit' if unattended else 'stopped'), (unattended, status)
            tour.close()
    print('PASS: dual-L298N pin map and PWM/direction states (mock GPIO), motor invert, NC emergency switch, '
          'buzzer patterns and loops, movement/result beeps, command expiry, operator loss, stale commands, emergency latch, '
          'capture interlock, line-follow and timed-stop patrols, unattended option, persistence and interruption')


if __name__ == '__main__':
    main()
