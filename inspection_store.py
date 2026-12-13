from __future__ import annotations

import csv
import io
import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA = """
CREATE TABLE IF NOT EXISTS missions (id TEXT PRIMARY KEY, created_at_utc TEXT NOT NULL, finished_at_utc TEXT, status TEXT NOT NULL, note TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS inspections (
    id TEXT PRIMARY KEY,
    created_at_utc TEXT NOT NULL,
    source TEXT NOT NULL,
    sample_id TEXT,
    image_sha256 TEXT NOT NULL,
    predicted_class TEXT NOT NULL,
    display_name TEXT NOT NULL,
    confidence REAL NOT NULL,
    route TEXT NOT NULL,
    inference_ms REAL NOT NULL,
    quality_accepted INTEGER NOT NULL,
    quality_reasons TEXT NOT NULL,
    brightness REAL,
    contrast REAL,
    colorfulness REAL,
    edge_strength REAL,
    top_k_json TEXT NOT NULL,
    expert_label TEXT,
    label_status TEXT NOT NULL,
    model_sha256 TEXT NOT NULL,
    runtime TEXT NOT NULL,
    sensor_status TEXT NOT NULL,
    temperature_c REAL,
    humidity_percent REAL,
    leaf_detected INTEGER NOT NULL DEFAULT 0,
    leaf_confidence REAL,
    leaf_bbox_json TEXT,
    disease_detected INTEGER NOT NULL DEFAULT 0,
    treatment_source TEXT,
    treatment_json TEXT,
    soil_moisture_percent REAL,
    ph_value REAL,
    device_temperature_c REAL,
    workflow_json TEXT
);

CREATE TABLE IF NOT EXISTS sensor_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at_utc TEXT NOT NULL,
    status TEXT NOT NULL,
    temperature_c REAL,
    humidity_percent REAL,
    soil_moisture_percent REAL,
    ph_value REAL,
    device_temperature_c REAL,
    error TEXT
);

CREATE TABLE IF NOT EXISTS agribot_events (
    id TEXT PRIMARY KEY,
    created_at_utc TEXT NOT NULL,
    inspection_id TEXT,
    action TEXT NOT NULL,
    status TEXT NOT NULL,
    message TEXT NOT NULL
);
"""


MIGRATION_COLUMNS = {
    "leaf_detected": "INTEGER NOT NULL DEFAULT 0",
    "leaf_confidence": "REAL",
    "leaf_bbox_json": "TEXT",
    "disease_detected": "INTEGER NOT NULL DEFAULT 0",
    "treatment_source": "TEXT",
    "treatment_json": "TEXT",
    "soil_moisture_percent": "REAL",
    "ph_value": "REAL",
    "device_temperature_c": "REAL",
    "workflow_json": "TEXT",
    "mission_id": "TEXT",
    "station_index": "INTEGER",
    "image_path": "TEXT",
}


class InspectionStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(SCHEMA)
            existing = {row[1] for row in connection.execute("PRAGMA table_info(inspections)")}
            for name, definition in MIGRATION_COLUMNS.items():
                if name not in existing:
                    connection.execute(f"ALTER TABLE inspections ADD COLUMN {name} {definition}")

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def record(
        self,
        *,
        source: str,
        sample_id: str | None,
        image_sha256: str,
        workflow: dict[str, Any],
        expert_label: str | None,
        model_sha256: str,
        runtime: str,
        mission_id: str | None = None,
        station_index: int | None = None,
    ) -> str:
        inspection_id = str(uuid.uuid4())
        prediction = workflow.get("prediction") or {}
        quality = prediction.get("quality") or {}
        leaf = workflow.get("leaf") or {}
        treatment = workflow.get("treatment") or {}
        sensors = workflow.get("sensors") or {}
        label = (expert_label or "").strip() or None
        columns = (
            "id", "created_at_utc", "source", "sample_id", "image_sha256",
            "predicted_class", "display_name", "confidence", "route", "inference_ms",
            "quality_accepted", "quality_reasons", "brightness", "contrast", "colorfulness",
            "edge_strength", "top_k_json", "expert_label", "label_status", "model_sha256",
            "runtime", "sensor_status", "temperature_c", "humidity_percent", "leaf_detected",
            "leaf_confidence", "leaf_bbox_json", "disease_detected", "treatment_source",
            "treatment_json", "soil_moisture_percent", "ph_value", "device_temperature_c", "workflow_json", "mission_id", "station_index",
        )
        values = (
            inspection_id,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            source,
            (sample_id or "").strip() or None,
            image_sha256,
            prediction.get("class_name", "none"),
            prediction.get("display_name", "No accepted classification"),
            float(prediction.get("confidence", 0.0)),
            workflow.get("route", "unknown"),
            float(prediction.get("inference_ms", 0.0)),
            int(bool(quality.get("accepted", False))),
            json.dumps(quality.get("reasons", []), ensure_ascii=True),
            quality.get("brightness"), quality.get("contrast"), quality.get("colorfulness"), quality.get("edge_strength"),
            json.dumps(prediction.get("top_k", []), ensure_ascii=True),
            label,
            "pending_expert_verification" if label else "unlabelled",
            model_sha256,
            runtime,
            sensors.get("status", "not_configured"),
            sensors.get("temperature_c"), sensors.get("humidity_percent"),
            int(bool(leaf.get("detected", False))), leaf.get("confidence"),
            json.dumps(leaf.get("bbox"), ensure_ascii=True),
            int(bool(workflow.get("disease_detected", False))),
            treatment.get("source"), json.dumps(treatment, ensure_ascii=True),
            sensors.get("soil_moisture_percent"), sensors.get("ph_value"), sensors.get("device_temperature_c"),
            json.dumps(workflow, ensure_ascii=True), mission_id, station_index,
        )
        placeholders = ",".join("?" for _ in values)
        names = ",".join(columns)
        with self._lock, self._connect() as connection:
            connection.execute(f"INSERT INTO inspections ({names}) VALUES ({placeholders})", values)
        return inspection_id

    def attach_image(self, inspection_id: str, image_path: str) -> None:
        """Store the relative path of the saved leaf photo for one inspection."""
        with self._lock, self._connect() as connection:
            connection.execute("UPDATE inspections SET image_path=? WHERE id=?", (image_path, inspection_id))

    def record_sensor(self, reading: dict[str, Any]) -> None:
        columns = (
            "recorded_at_utc", "status", "temperature_c", "humidity_percent",
            "soil_moisture_percent", "ph_value", "device_temperature_c", "error",
        )
        values = tuple(reading.get(name) for name in columns)
        with self._lock, self._connect() as connection:
            connection.execute(
                f"INSERT INTO sensor_readings ({','.join(columns)}) VALUES ({','.join('?' for _ in values)})",
                values,
            )
            # At a 15-second interval this retains approximately 30 days of readings.
            connection.execute(
                "DELETE FROM sensor_readings WHERE id < (SELECT COALESCE(MAX(id), 0) - 172800 FROM sensor_readings)"
            )

    def record_agribot_event(
        self,
        *,
        created_at_utc: str,
        inspection_id: str | None,
        action: str,
        status: str,
        message: str,
    ) -> str:
        event_id = str(uuid.uuid4())
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO agribot_events VALUES (?, ?, ?, ?, ?, ?)",
                (event_id, created_at_utc, inspection_id, action, status, message),
            )
        return event_id

    def get(self, inspection_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM inspections WHERE id=?", (inspection_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        try:
            item["workflow"] = json.loads(item.get("workflow_json") or "{}")
        except json.JSONDecodeError:
            item["workflow"] = {}
        return item

    def recent(self, limit: int = 100) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM inspections ORDER BY created_at_utc DESC, rowid DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def delete(self, inspection_id: str) -> dict[str, Any] | None:
        """Remove one inspection row; returns its id and image_path so the caller can remove the photo."""
        with self._lock, self._connect() as connection:
            row = connection.execute("SELECT id, image_path FROM inspections WHERE id=?", (inspection_id,)).fetchone()
            if row is None:
                return None
            connection.execute("DELETE FROM inspections WHERE id=?", (inspection_id,))
        return dict(row)

    def count_older_than(self, cutoff_utc: str) -> int:
        with self._connect() as connection:
            return int(connection.execute("SELECT COUNT(*) FROM inspections WHERE created_at_utc < ?", (cutoff_utc,)).fetchone()[0])

    def delete_older_than(self, cutoff_utc: str) -> list[dict[str, Any]]:
        """Remove every inspection created before cutoff_utc (ISO UTC); returns the removed ids and image paths."""
        with self._lock, self._connect() as connection:
            rows = [dict(row) for row in connection.execute(
                "SELECT id, image_path FROM inspections WHERE created_at_utc < ?", (cutoff_utc,))]
            connection.execute("DELETE FROM inspections WHERE created_at_utc < ?", (cutoff_utc,))
        return rows

    def recent_sensors(self, limit: int = 120) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 2000))
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM sensor_readings ORDER BY recorded_at_utc DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def summary(self) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT COUNT(*) AS total,
                          SUM(route IN ('local_guidance_expert_review','local_accepted','accepted_disease_rag_required','healthy_monitor')) AS accepted,
                          SUM(route NOT IN ('local_guidance_expert_review','local_accepted','accepted_disease_rag_required','healthy_monitor')) AS review,
                          SUM(label_status='pending_expert_verification') AS labelled,
                          SUM(disease_detected=1) AS disease
                   FROM inspections"""
            ).fetchone()
        return {key: int(row[key] or 0) for key in row.keys()}

    def csv_text(self) -> str:
        rows = self.recent(limit=1000)
        output = io.StringIO(newline="")
        if not rows:
            output.write("id,created_at_utc\r\n")
            return output.getvalue()
        for row in rows:
            row.pop("workflow_json", None)
            row.pop("treatment_json", None)
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value for key, value in row.items()})
        return output.getvalue()

    def create_mission(self):
        mission_id = str(uuid.uuid4())
        with self._lock, self._connect() as connection:
            connection.execute("INSERT INTO missions VALUES (?, ?, NULL, 'running', '')", (mission_id, datetime.now(timezone.utc).isoformat(timespec='seconds')))
        return mission_id

    def finish_mission(self, mission_id, status, note):
        with self._lock, self._connect() as connection:
            connection.execute('UPDATE missions SET status=?, note=?, finished_at_utc=? WHERE id=?',
                               (status, note, datetime.now(timezone.utc).isoformat(timespec='seconds'), mission_id))

    def recover_missions(self):
        with self._lock, self._connect() as connection:
            connection.execute("UPDATE missions SET status='interrupted', note='Service restarted during tour', finished_at_utc=? WHERE status='running'", (datetime.now(timezone.utc).isoformat(timespec='seconds'),))

    def missions(self):
        with self._connect() as connection:
            return [dict(row) for row in connection.execute("SELECT m.*, COUNT(i.id) AS inspections, COALESCE(SUM(i.disease_detected),0) AS disease FROM missions m LEFT JOIN inspections i ON i.mission_id=m.id GROUP BY m.id ORDER BY m.created_at_utc DESC, m.rowid DESC LIMIT 100")]

    def mission(self, mission_id):
        with self._connect() as connection:
            mission = connection.execute('SELECT * FROM missions WHERE id=?', (mission_id,)).fetchone()
            if mission is None: return None
            rows = [dict(row) for row in connection.execute('SELECT * FROM inspections WHERE mission_id=? ORDER BY station_index, rowid', (mission_id,))]
        return {**dict(mission), 'inspections': rows, 'counts': {
            'total': len(rows), 'disease': sum(bool(r['disease_detected']) for r in rows),
            'healthy': sum(r['route'] in ('healthy_monitor','local_accepted') for r in rows),
            'review': sum(r['route'] not in ('healthy_monitor','local_accepted','accepted_disease_rag_required','local_guidance_expert_review') for r in rows)}}
