from __future__ import annotations

import argparse
import json

import numpy as np

from greenhouse_classifier import GreenhouseClassifier


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate the packaged LiteRT model and run smoke inference.")
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()

    classifier = GreenhouseClassifier(num_threads=args.threads)
    print(json.dumps(classifier.model_info(), indent=2))

    synthetic_images = {
        "black": np.zeros((480, 640, 3), dtype=np.uint8),
        "gray": np.full((480, 640, 3), 127, dtype=np.uint8),
        "green": np.dstack(
            [
                np.full((480, 640), 40, dtype=np.uint8),
                np.full((480, 640), 150, dtype=np.uint8),
                np.full((480, 640), 40, dtype=np.uint8),
            ]
        ),
    }
    for name, image in synthetic_images.items():
        prediction = classifier.predict(image, threshold=0.0)
        probability_sum = float(prediction.probabilities.sum())
        if not np.isfinite(prediction.probabilities).all() or not np.isclose(probability_sum, 1.0, atol=1e-4):
            raise RuntimeError(f"Invalid probability output for {name}: sum={probability_sum}")
        print(
            f"{name:>5}: {prediction.display_name} | "
            f"confidence={prediction.confidence:.4f} | quality_accepted={prediction.quality.accepted} | "
            f"{prediction.inference_ms:.1f} ms"
        )
        if prediction.quality.accepted:
            raise RuntimeError(f"The image-quality gate should reject the synthetic {name} frame")

    print("PASS: model hash, tensor contract, inference output, and blank-frame rejection are valid.")


if __name__ == "__main__":
    main()
