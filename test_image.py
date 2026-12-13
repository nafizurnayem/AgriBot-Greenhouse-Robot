from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image

from greenhouse_classifier import GreenhouseClassifier


def main() -> None:
    parser = argparse.ArgumentParser(description="Classify one leaf image with the greenhouse model.")
    parser.add_argument("image", type=Path)
    parser.add_argument("--threshold", type=float, default=None)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()

    if not args.image.is_file():
        raise FileNotFoundError(args.image)
    classifier = GreenhouseClassifier(num_threads=args.threads)
    with Image.open(args.image) as image:
        prediction = classifier.predict(image, threshold=args.threshold)

    print(json.dumps(prediction.as_dict(), indent=2))
    if not prediction.accepted:
        print("UNCERTAIN: retake the image with one centered, sharp, well-lit leaf.")


if __name__ == "__main__":
    main()
