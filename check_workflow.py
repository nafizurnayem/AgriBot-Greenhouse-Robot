from __future__ import annotations

import json
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from agribot_controller import AgribotController
from greenhouse_classifier import GreenhouseClassifier, PACKAGE_ROOT
from inspection_store import InspectionStore
from sensor_manager import SensorMonitor
from workflow import GreenhouseWorkflow


def main() -> None:
    classifier = GreenhouseClassifier(num_threads=4)
    workflow = GreenhouseWorkflow(classifier)
    classes = [line.strip() for line in (PACKAGE_ROOT / "classes.txt").read_text(encoding="utf-8").splitlines() if line.strip()]
    samples = sorted((PACKAGE_ROOT / "test_samples").glob("*.jpg"))
    if len(samples) != len(classes):
        raise RuntimeError(f"Expected {len(classes)} samples, found {len(samples)}")

    passed = 0
    for sample, expected in zip(samples, classes):
        with Image.open(sample) as image:
            result = workflow.process(image, allow_gemini=False)
        predicted = (result.get("prediction") or {}).get("class_name")
        if not result["leaf"]["detected"] or predicted != expected:
            raise RuntimeError(f"Workflow mismatch for {sample.name}: expected {expected}, received {predicted}")
        trace = result.get("pipeline_trace") or {}
        if trace.get("background_removed") is not False:
            raise RuntimeError("The audit trace must not claim unvalidated background removal")
        if trace.get("model_batch_size") != 1 or trace.get("model_input_shape") != [1, 224, 224, 3]:
            raise RuntimeError("The deployed fixed batch-1 model contract was not recorded correctly")
        passed += 1
        print(f"PASS {sample.name}: {predicted} | route={result['route']}")

    blank = np.zeros((480, 640, 3), dtype=np.uint8)
    blank_result = workflow.process(blank, allow_gemini=False)
    if blank_result["leaf"]["detected"] or blank_result["prediction"] is not None:
        raise RuntimeError("Blank-frame leaf rejection failed")

    sensor = SensorMonitor()
    reading = sensor.read_once().as_dict()
    if reading["status"] not in {"not_configured", "configuration_error", "calibration_required", "ok", "read_error"}:
        raise RuntimeError(f"Unexpected sensor state: {reading}")

    with tempfile.TemporaryDirectory() as temporary:
        store = InspectionStore(Path(temporary) / "workflow.sqlite3")
        sample_image = Image.open(samples[0]).convert("RGB")
        result = workflow.process(sample_image, sensor_snapshot=reading, allow_gemini=False)
        inspection_id = store.record(
            source="validation", sample_id="workflow-check", image_sha256="0" * 64,
            workflow=result, expert_label=None, model_sha256=classifier.model_sha256,
            runtime=classifier.runtime_name,
        )
        if store.get(inspection_id) is None:
            raise RuntimeError("Inspection persistence check failed")
        robot = AgribotController(event_logger=store.record_agribot_event)
        rejected = robot.request("spray_chemical", inspection_id=inspection_id)
        if rejected["status"] != "rejected":
            raise RuntimeError("Agribot chemical-action safety gate failed")

    print(json.dumps({
        "known_samples": f"{passed}/{len(samples)}",
        "blank_leaf_gate": "pass",
        "sensor_status": reading["status"],
        "database_migration_and_write": "pass",
        "agribot_chemical_gate": "pass",
        "gemini_enabled": workflow.gemini.enabled,
    }, indent=2))
    print("PASS: complete greenhouse workflow validation succeeded.")


if __name__ == "__main__":
    main()
