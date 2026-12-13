from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np


@dataclass(frozen=True)
class LeafDetection:
    detected: bool
    bbox: tuple[int, int, int, int] | None
    confidence: float
    area_ratio: float
    vegetation_ratio: float
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "detected": self.detected,
            "bbox": list(self.bbox) if self.bbox else None,
            "confidence": self.confidence,
            "area_ratio": self.area_ratio,
            "vegetation_ratio": self.vegetation_ratio,
            "reason": self.reason,
        }


class LeafDetector:
    """Lightweight OpenCV leaf-region gate for one-leaf greenhouse frames.

    This is deliberately a heuristic region proposal, not a trained object detector.
    It rejects frames without a sufficiently large, coloured, leaf-like component and
    returns a padded crop for the separately validated 224x224 classifier.
    """

    def __init__(
        self,
        *,
        working_size: int = 240,
        minimum_area_ratio: float = 0.045,
        maximum_area_ratio: float = 0.94,
        minimum_confidence: float = 0.30,
        padding_ratio: float = 0.08,
    ) -> None:
        self.working_size = int(working_size)
        self.minimum_area_ratio = float(minimum_area_ratio)
        self.maximum_area_ratio = float(maximum_area_ratio)
        self.minimum_confidence = float(minimum_confidence)
        self.padding_ratio = float(padding_ratio)

    @staticmethod
    def _plant_mask(frame_rgb: np.ndarray) -> np.ndarray:
        hsv = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2HSV)
        hue, saturation, value = cv2.split(hsv)

        # Leaves in the target classes can be green, yellow, brown, or partly necrotic.
        coloured_plant = (
            (hue <= 105)
            & (saturation >= 32)
            & (value >= 18)
            & (value <= 250)
        )
        green_support = (
            (hue >= 22)
            & (hue <= 100)
            & (saturation >= 24)
            & (value >= 15)
        )
        mask = np.where(coloured_plant | green_support, 255, 0).astype(np.uint8)
        kernel_small = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        kernel_large = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel_small)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel_large)
        return mask

    def detect(self, image_rgb: np.ndarray) -> LeafDetection:
        image_rgb = np.asarray(image_rgb, dtype=np.uint8)
        if image_rgb.ndim != 3 or image_rgb.shape[2] != 3:
            raise ValueError(f"Expected HxWx3 RGB image, received {image_rgb.shape}")

        original_h, original_w = image_rgb.shape[:2]
        working = cv2.resize(
            image_rgb,
            (self.working_size, self.working_size),
            interpolation=cv2.INTER_AREA,
        )
        mask = self._plant_mask(working)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return LeafDetection(False, None, 0.0, 0.0, 0.0, "no coloured leaf-like region")

        frame_area = float(self.working_size * self.working_size)
        centre = np.array([self.working_size / 2.0, self.working_size / 2.0])
        best: tuple[float, np.ndarray, float, float, float] | None = None

        for contour in contours:
            area = float(cv2.contourArea(contour))
            area_ratio = area / frame_area
            if area_ratio < self.minimum_area_ratio or area_ratio > self.maximum_area_ratio:
                continue
            hull_area = float(cv2.contourArea(cv2.convexHull(contour)))
            solidity = area / hull_area if hull_area > 0 else 0.0
            moments = cv2.moments(contour)
            if moments["m00"] <= 0:
                continue
            centroid = np.array(
                [moments["m10"] / moments["m00"], moments["m01"] / moments["m00"]]
            )
            distance = float(np.linalg.norm(centroid - centre)) / (self.working_size * 0.7072)
            centrality = max(0.0, 1.0 - distance)
            x, y, width, height = cv2.boundingRect(contour)
            box_area = max(1.0, float(width * height))
            fill_ratio = min(1.0, area / box_area)
            score = (
                0.35 * min(1.0, area_ratio / 0.35)
                + 0.25 * min(1.0, solidity)
                + 0.20 * centrality
                + 0.20 * fill_ratio
            )
            candidate = (score, contour, area_ratio, solidity, fill_ratio)
            if best is None or candidate[0] > best[0]:
                best = candidate

        if best is None:
            return LeafDetection(False, None, 0.0, 0.0, float(mask.mean() / 255.0), "region too small or fills the frame")

        score, contour, area_ratio, _solidity, _fill_ratio = best
        x, y, width, height = cv2.boundingRect(contour)
        scale_x = original_w / self.working_size
        scale_y = original_h / self.working_size
        left = int(round(x * scale_x))
        top = int(round(y * scale_y))
        right = int(round((x + width) * scale_x))
        bottom = int(round((y + height) * scale_y))
        pad_x = int(round((right - left) * self.padding_ratio))
        pad_y = int(round((bottom - top) * self.padding_ratio))
        bbox = (
            max(0, left - pad_x),
            max(0, top - pad_y),
            min(original_w, right + pad_x),
            min(original_h, bottom + pad_y),
        )
        detected = score >= self.minimum_confidence and bbox[2] > bbox[0] and bbox[3] > bbox[1]
        return LeafDetection(
            detected=detected,
            bbox=bbox if detected else None,
            confidence=float(score),
            area_ratio=float(area_ratio),
            vegetation_ratio=float(mask.mean() / 255.0),
            reason="leaf-like region detected" if detected else "leaf-like region was too uncertain",
        )

    @staticmethod
    def crop(image_rgb: np.ndarray, detection: LeafDetection) -> np.ndarray:
        if not detection.detected or detection.bbox is None:
            raise ValueError("Cannot crop an image without an accepted leaf detection")
        left, top, right, bottom = detection.bbox
        return np.ascontiguousarray(image_rgb[top:bottom, left:right])

