from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


PACKAGE_ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class SensorSnapshot:
    recorded_at_utc: str
    status: str
    temperature_c: float | None
    humidity_percent: float | None
    soil_moisture_percent: float | None
    ph_value: float | None
    device_temperature_c: float | None
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "recorded_at_utc": self.recorded_at_utc,
            "status": self.status,
            "temperature_c": self.temperature_c,
            "humidity_percent": self.humidity_percent,
            "soil_moisture_percent": self.soil_moisture_percent,
            "ph_value": self.ph_value,
            "device_temperature_c": self.device_temperature_c,
            "error": self.error,
        }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _device_temperature() -> float | None:
    path = Path("/sys/class/thermal/thermal_zone0/temp")
    try:
        return round(float(path.read_text(encoding="ascii").strip()) / 1000.0, 2)
    except (OSError, ValueError):
        return None


class SensorProvider:
    def read(self) -> SensorSnapshot:
        raise NotImplementedError


class NotConfiguredProvider(SensorProvider):
    def read(self) -> SensorSnapshot:
        return SensorSnapshot(_now(), "not_configured", None, None, None, None, _device_temperature())


class DHT22ADS1115Provider(SensorProvider):
    def __init__(self, config: dict[str, Any]) -> None:
        try:
            import adafruit_dht
            import board
            import busio
            from adafruit_ads1x15 import ads1115
            from adafruit_ads1x15.analog_in import AnalogIn
        except ImportError as exc:
            raise RuntimeError("Install requirements-sensors.txt before enabling dht22_ads1115") from exc

        pin_name = f"D{int(config['dht22_gpio'])}"
        if not hasattr(board, pin_name):
            raise RuntimeError(f"Board pin {pin_name} is unavailable")
        self.dht = adafruit_dht.DHT22(getattr(board, pin_name), use_pulseio=False)
        address = int(str(config.get("ads1115_address", "0x48")), 0)
        self.ads = ads1115.ADS1115(busio.I2C(board.SCL, board.SDA), address=address)
        channels = [ads1115.P0, ads1115.P1, ads1115.P2, ads1115.P3]
        self.soil = AnalogIn(self.ads, channels[int(config["soil_channel"])])
        self.ph = AnalogIn(self.ads, channels[int(config["ph_channel"])])
        self.soil_dry = config.get("soil_dry_voltage")
        self.soil_wet = config.get("soil_wet_voltage")
        self.ph_slope = config.get("ph_slope")
        self.ph_intercept = config.get("ph_intercept")

    def read(self) -> SensorSnapshot:
        try:
            temperature = self.dht.temperature
            humidity = self.dht.humidity
            soil_percent = None
            ph_value = None
            status = "ok"
            if self.soil_dry is not None and self.soil_wet is not None and self.soil_dry != self.soil_wet:
                soil_percent = 100.0 * (float(self.soil_dry) - self.soil.voltage) / (float(self.soil_dry) - float(self.soil_wet))
                soil_percent = round(max(0.0, min(100.0, soil_percent)), 2)
            else:
                status = "calibration_required"
            if self.ph_slope is not None and self.ph_intercept is not None:
                ph_value = round(float(self.ph_slope) * self.ph.voltage + float(self.ph_intercept), 2)
            else:
                status = "calibration_required"
            return SensorSnapshot(
                _now(), status,
                round(float(temperature), 2) if temperature is not None else None,
                round(float(humidity), 2) if humidity is not None else None,
                soil_percent, ph_value, _device_temperature(),
            )
        except RuntimeError as exc:
            return SensorSnapshot(_now(), "read_error", None, None, None, None, _device_temperature(), str(exc))


class SensorMonitor:
    def __init__(
        self,
        config_path: Path | str = PACKAGE_ROOT / "sensor_config.json",
        *,
        on_reading: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.config_path = Path(config_path)
        self.config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.interval = max(5.0, float(self.config.get("poll_interval_seconds", 15)))
        self.on_reading = on_reading
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._latest = NotConfiguredProvider().read()
        provider_name = str(self.config.get("provider", "not_configured"))
        try:
            self.provider: SensorProvider = (
                DHT22ADS1115Provider(self.config)
                if provider_name == "dht22_ads1115"
                else NotConfiguredProvider()
            )
        except RuntimeError as exc:
            self.provider = NotConfiguredProvider()
            self._latest = SensorSnapshot(_now(), "configuration_error", None, None, None, None, _device_temperature(), str(exc))

    def read_once(self) -> SensorSnapshot:
        snapshot = self.provider.read()
        with self._lock:
            self._latest = snapshot
        if self.on_reading is not None:
            self.on_reading(snapshot.as_dict())
        return snapshot

    def latest(self) -> SensorSnapshot:
        with self._lock:
            return self._latest

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="sensor-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.read_once()
            self._stop.wait(self.interval)

