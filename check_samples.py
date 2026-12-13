from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image

from greenhouse_classifier import GreenhouseClassifier, PACKAGE_ROOT, display_name


def main() -> None:
    parser = argparse.ArgumentParser(description="Check one known locked-test image from every class.")
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()

    classifier = GreenhouseClassifier(num_threads=args.threads)
    samples = json.loads((PACKAGE_ROOT / "sample_manifest.json").read_text(encoding="utf-8"))
    passed = 0
    for sample in samples:
        path = PACKAGE_ROOT / sample["file"]
        with Image.open(path) as image:
            prediction = classifier.predict(image, threshold=0.0)
        correct = prediction.class_name == sample["expected_class"]
        passed += int(correct)
        status = "PASS" if correct else "FAIL"
        print(
            f"{status} | expected={display_name(sample['expected_class'])} | "
            f"predicted={prediction.display_name} | confidence={prediction.confidence:.4f} | "
            f"{prediction.inference_ms:.1f} ms"
        )

    print(f"Known-sample result: {passed}/{len(samples)} correct")
    if passed != len(samples):
        raise SystemExit("FAIL: model/runtime/preprocessing does not reproduce all packaged reference predictions.")
    print("PASS: class order, preprocessing, quantization, and inference agree on all ten reference images.")


if __name__ == "__main__":
    main()
