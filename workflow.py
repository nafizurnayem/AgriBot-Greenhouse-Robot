from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image

from gemini_advisor import GeminiAdvisor
from greenhouse_classifier import GreenhouseClassifier
from leaf_detector import LeafDetector
from treatment_advisor import expert_review_advice, healthy_monitor_advice, rag_required_advice


class GreenhouseWorkflow:
    def __init__(
        self,
        classifier: GreenhouseClassifier,
        *,
        leaf_detector: LeafDetector | None = None,
        gemini_advisor: GeminiAdvisor | None = None,
    ) -> None:
        self.classifier = classifier
        self.leaf_detector = leaf_detector or LeafDetector(working_size=240)
        self.gemini = gemini_advisor or GeminiAdvisor()

    def process(
        self,
        image: Image.Image | np.ndarray,
        *,
        sensor_snapshot: dict[str, Any] | None = None,
        allow_gemini: bool = True,
    ) -> dict[str, Any]:
        image_rgb = np.asarray(image.convert("RGB") if isinstance(image, Image.Image) else image, dtype=np.uint8)
        detection = self.leaf_detector.detect(image_rgb)
        sensors = sensor_snapshot or {}
        base: dict[str, Any] = {
            "leaf": detection.as_dict(),
            "prediction": None,
            "disease_candidate": False,
            "disease_detected": False,
            "route": "recapture_no_leaf",
            "treatment": None,
            "sensors": sensors,
            "pipeline_trace": {
                "input_frame_shape": list(image_rgb.shape),
                "opencv_working_size": [self.leaf_detector.working_size, self.leaf_detector.working_size],
                "leaf_detection": "accepted" if detection.detected else "rejected",
                "crop_mode": "padded_bounding_box" if detection.detected else "not_run",
                "background_removed": False,
                "background_note": "The deployed path crops a bounding box; it does not replace the background to imitate PlantVillage.",
                "model_batch_size": 1,
                "batch_note": "The deployed TFLite model has fixed input shape [1, 224, 224, 3]; camera frames are inferred sequentially.",
            },
        }
        if not detection.detected:
            base["treatment"] = expert_review_advice("No leaf was detected in the frame.").as_dict()
            return base

        crop_rgb = self.leaf_detector.crop(image_rgb, detection)
        base["pipeline_trace"]["crop_shape"] = list(crop_rgb.shape)
        base["pipeline_trace"]["model_input_shape"] = [
            1,
            self.classifier.image_size,
            self.classifier.image_size,
            3,
        ]
        prediction = self.classifier.predict(crop_rgb)
        prediction_dict = prediction.as_dict()
        disease_candidate = not prediction.class_name.endswith("___healthy")
        disease_detected = bool(prediction.accepted and disease_candidate)
        base.update(
            prediction=prediction_dict,
            disease_candidate=disease_candidate,
            disease_detected=disease_detected,
        )

        if not prediction.quality.accepted:
            base["route"] = "recapture_bad_image"
            advice = expert_review_advice("The cropped leaf failed brightness, contrast, colour, or sharpness checks.")
        elif not prediction.accepted:
            base["route"] = "gemini_draft_review" if allow_gemini and self.gemini.enabled else "expert_review"
            context = {
                "predicted_class": prediction.class_name,
                "confidence": prediction.confidence,
                "acceptance_threshold": self.classifier.default_threshold,
                "top_k": prediction_dict["top_k"],
                "sensor_snapshot": sensors,
            }
            advice = self.gemini.suggest(context) if allow_gemini else expert_review_advice("Live preview is below the local confidence threshold.")
        elif disease_candidate:
            base["route"] = "accepted_disease_rag_required"
            advice = rag_required_advice()
        else:
            base["route"] = "healthy_monitor"
            advice = healthy_monitor_advice()
        base["treatment"] = advice.as_dict()
        return base
