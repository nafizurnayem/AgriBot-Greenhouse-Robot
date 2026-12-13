from __future__ import annotations

import argparse
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from libcamera import controls
from picamera2 import Picamera2

from greenhouse_classifier import GreenhouseClassifier, PACKAGE_ROOT
from leaf_detector import LeafDetector


def center_square(width: int, height: int) -> tuple[int, int, int, int]:
    side = min(width, height)
    left = (width - side) // 2
    top = (height - side) // 2
    return left, top, left + side, top + side


def save_snapshot(frame_bgr: np.ndarray, output_dir: Path, prefix: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    path = output_dir / f"{prefix}_{timestamp}.jpg"
    if not cv2.imwrite(str(path), frame_bgr):
        raise RuntimeError(f"Could not save snapshot: {path}")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="Live greenhouse leaf classification with Camera Module 3.")
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--threshold", type=float, default=None)
    parser.add_argument("--interval", type=float, default=0.20, help="Seconds between model inferences.")
    parser.add_argument("--smoothing", type=int, default=5, help="Number of predictions to average.")
    parser.add_argument("--settle", type=float, default=2.0)
    parser.add_argument("--headless", action="store_true", help="Print results without opening a display window.")
    parser.add_argument("--duration", type=float, default=0.0, help="Stop after N seconds; 0 runs until q/Ctrl+C.")
    parser.add_argument("--save-uncertain", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=PACKAGE_ROOT / "outputs")
    args = parser.parse_args()

    classifier = GreenhouseClassifier(num_threads=args.threads)
    leaf_detector = LeafDetector(working_size=240)
    threshold = classifier.default_threshold if args.threshold is None else args.threshold
    history: deque[np.ndarray] = deque(maxlen=max(1, args.smoothing))

    camera = Picamera2(args.camera)
    configuration = camera.create_preview_configuration(
        main={"format": "RGB888", "size": (args.width, args.height)}, buffer_count=4
    )
    camera.configure(configuration)
    try:
        camera.set_controls({"AfMode": controls.AfModeEnum.Continuous})
    except RuntimeError as exc:
        print(f"Autofocus control warning: {exc}")

    camera.start()
    time.sleep(args.settle)
    started = time.monotonic()
    last_inference = 0.0
    last_console = 0.0
    last_uncertain_save = 0.0
    prediction = None
    leaf_detection = None

    print("Camera started. Put ONE leaf inside the square. Press q to quit and s to save a frame.")
    if args.headless:
        print("Headless mode: stop with Ctrl+C.")

    try:
        while True:
            now = time.monotonic()
            if args.duration > 0 and now - started >= args.duration:
                break

            frame_bgr = camera.capture_array("main")
            if now - last_inference >= args.interval:
                frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                leaf_detection = leaf_detector.detect(frame_rgb)
                if leaf_detection.detected:
                    leaf_rgb = leaf_detector.crop(frame_rgb, leaf_detection)
                    quality = classifier.assess_quality(leaf_rgb)
                    probabilities, inference_ms = classifier.infer_probabilities(leaf_rgb)
                    history.append(probabilities)
                    smoothed = np.mean(np.stack(history), axis=0)
                    prediction = classifier.summarize_probabilities(
                        smoothed, inference_ms=inference_ms, threshold=threshold, quality=quality
                    )
                else:
                    history.clear()
                    prediction = None
                last_inference = now

            left, top, right, bottom = center_square(frame_bgr.shape[1], frame_bgr.shape[0])
            colour = (0, 200, 0) if prediction and prediction.accepted else (0, 165, 255)
            cv2.rectangle(frame_bgr, (left, top), (right - 1, bottom - 1), colour, 2)
            if leaf_detection and leaf_detection.bbox:
                leaf_left, leaf_top, leaf_right, leaf_bottom = leaf_detection.bbox
                cv2.rectangle(frame_bgr, (leaf_left, leaf_top), (leaf_right, leaf_bottom), (255, 160, 0), 2)

            if leaf_detection is not None and not leaf_detection.detected:
                headline = "NO LEAF DETECTED"
                detail = "Place one leaf near the centre and use even light"
            elif prediction is None:
                headline = "Warming up..."
                detail = "OpenCV leaf gate uses a 240x240 working frame"
            elif not prediction.quality.accepted:
                headline = "BAD IMAGE - retake frame"
                detail = "; ".join(prediction.quality.reasons[:2])
            elif prediction.accepted:
                headline = prediction.display_name
                detail = f"Confidence {prediction.confidence:.1%} | {prediction.inference_ms:.1f} ms"
            else:
                headline = "UNCERTAIN - do not use as diagnosis"
                detail = f"Best: {prediction.display_name} ({prediction.confidence:.1%})"

            cv2.rectangle(frame_bgr, (0, 0), (frame_bgr.shape[1], 70), (0, 0, 0), -1)
            cv2.putText(frame_bgr, headline, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.62, colour, 2, cv2.LINE_AA)
            cv2.putText(frame_bgr, detail, (12, 56), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (255, 255, 255), 1, cv2.LINE_AA)

            if prediction and now - last_console >= 1.0:
                status = "ACCEPT" if prediction.accepted else "UNCERTAIN"
                print(
                    f"{status} | {prediction.display_name} | {prediction.confidence:.1%} | "
                    f"{prediction.inference_ms:.1f} ms"
                )
                last_console = now

            if (
                args.save_uncertain
                and prediction is not None
                and not prediction.accepted
                and now - last_uncertain_save >= 5.0
            ):
                path = save_snapshot(frame_bgr, args.output_dir / "uncertain", "uncertain")
                print(f"Saved uncertain frame: {path}")
                last_uncertain_save = now

            if not args.headless:
                cv2.imshow("Greenhouse Disease Classifier", frame_bgr)
                key = cv2.waitKey(1) & 0xFF
                if key == ord("q"):
                    break
                if key == ord("s"):
                    path = save_snapshot(frame_bgr, args.output_dir, "snapshot")
                    print(f"Saved snapshot: {path}")
    except KeyboardInterrupt:
        print("Stopping...")
    finally:
        camera.stop()
        camera.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
