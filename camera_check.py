from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import cv2
from libcamera import controls
from picamera2 import Picamera2


PACKAGE_ROOT = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture a Camera Module 3 autofocus test image.")
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--settle", type=float, default=3.0)
    parser.add_argument("--output", type=Path, default=PACKAGE_ROOT / "outputs" / "camera_test.jpg")
    args = parser.parse_args()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    camera = Picamera2(args.camera)
    configuration = camera.create_preview_configuration(
        main={"format": "RGB888", "size": (1280, 720)}, buffer_count=4
    )
    camera.configure(configuration)
    try:
        camera.set_controls({"AfMode": controls.AfModeEnum.Continuous})
    except RuntimeError as exc:
        print(f"Autofocus control warning: {exc}")

    try:
        camera.start()
        time.sleep(args.settle)
        frame_bgr = camera.capture_array("main")
        metadata = camera.capture_metadata()
    finally:
        camera.stop()
        camera.close()

    if frame_bgr.ndim != 3 or frame_bgr.shape[2] != 3:
        raise RuntimeError(f"Unexpected camera array shape: {frame_bgr.shape}")
    if not cv2.imwrite(str(args.output), frame_bgr):
        raise RuntimeError(f"Could not save {args.output}")

    useful_metadata = {
        key: metadata.get(key)
        for key in ("ExposureTime", "AnalogueGain", "DigitalGain", "ColourTemperature", "LensPosition", "AfState")
        if key in metadata
    }
    print(f"Saved camera test image: {args.output}")
    print(f"Frame shape: {frame_bgr.shape}")
    print(json.dumps(useful_metadata, indent=2, default=str))
    print("PASS: Camera Module 3 capture completed. Inspect the saved image for sharp focus and correct colour.")


if __name__ == "__main__":
    main()
