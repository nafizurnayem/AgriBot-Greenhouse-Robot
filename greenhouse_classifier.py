from __future__ import annotations

import hashlib
import json
import time
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image


PACKAGE_ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = PACKAGE_ROOT / "config.json"


def _load_interpreter_class():
    try:
        from ai_edge_litert.interpreter import Interpreter

        return Interpreter, "ai-edge-litert", None
    except ImportError:
        try:
            from tflite_runtime.interpreter import Interpreter

            return Interpreter, "tflite-runtime", None
        except ImportError:
            try:
                import tensorflow as tf

                resolver = tf.lite.experimental.OpResolverType.BUILTIN_WITHOUT_DEFAULT_DELEGATES
                return tf.lite.Interpreter, "tensorflow", resolver
            except ImportError as exc:
                raise RuntimeError(
                    "No LiteRT/TFLite interpreter was found. Run ./install.sh on the Raspberry Pi."
                ) from exc


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def display_name(class_name: str) -> str:
    crop, condition = class_name.split("___", maxsplit=1)
    crop = crop.replace("Pepper,_bell", "Bell pepper").replace("_", " ")
    condition = condition.replace("Tomato_Yellow_Leaf_Curl_Virus", "Yellow leaf curl virus")
    condition = condition.replace("_", " ")
    return f"{crop} — {condition}"


def center_crop_rgb(image_rgb: np.ndarray) -> np.ndarray:
    image_rgb = np.asarray(image_rgb)
    if image_rgb.ndim != 3 or image_rgb.shape[2] != 3:
        raise ValueError(f"Expected an HxWx3 RGB image, received {image_rgb.shape}")
    height, width = image_rgb.shape[:2]
    side = min(height, width)
    top = (height - side) // 2
    left = (width - side) // 2
    return np.ascontiguousarray(image_rgb[top : top + side, left : left + side])


@dataclass(frozen=True)
class QualityAssessment:
    accepted: bool
    reasons: tuple[str, ...]
    brightness: float
    contrast: float
    colorfulness: float
    edge_strength: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "reasons": list(self.reasons),
            "brightness": self.brightness,
            "contrast": self.contrast,
            "colorfulness": self.colorfulness,
            "edge_strength": self.edge_strength,
        }


@dataclass(frozen=True)
class Prediction:
    class_index: int
    class_name: str
    display_name: str
    confidence: float
    accepted: bool
    probabilities: np.ndarray
    top_k: tuple[tuple[str, float], ...]
    inference_ms: float
    quality: QualityAssessment

    def as_dict(self) -> dict[str, Any]:
        return {
            "class_index": self.class_index,
            "class_name": self.class_name,
            "display_name": self.display_name,
            "confidence": self.confidence,
            "accepted": self.accepted,
            "top_k": [{"class": name, "confidence": score} for name, score in self.top_k],
            "inference_ms": self.inference_ms,
            "quality": self.quality.as_dict(),
        }


class GreenhouseClassifier:
    def __init__(
        self,
        config_path: Path | str = DEFAULT_CONFIG_PATH,
        *,
        num_threads: int = 4,
        strict_hash: bool = True,
        model_path_override: Path | str | None = None,
    ) -> None:
        self.config_path = Path(config_path).resolve()
        self.root = self.config_path.parent
        self.config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.model_path = (
            Path(model_path_override).resolve()
            if model_path_override is not None
            else (self.root / self.config["model_file"]).resolve()
        )
        self.classes_path = (self.root / self.config["classes_file"]).resolve()
        self.classes = [line.strip() for line in self.classes_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.temperature = float(self.config["temperature"])
        self.default_threshold = float(self.config["confidence_threshold"])
        self.image_size = int(self.config["image_size"])

        if len(self.classes) != 10:
            raise ValueError(f"Expected 10 classes, found {len(self.classes)}")
        if not self.model_path.is_file():
            raise FileNotFoundError(f"Model not found: {self.model_path}")

        self.model_sha256 = sha256_file(self.model_path)
        expected_hash = self.config["model_sha256"].lower()
        if strict_hash and self.model_sha256 != expected_hash:
            raise RuntimeError(
                f"Model SHA-256 mismatch. Expected {expected_hash}, received {self.model_sha256}."
            )

        Interpreter, self.runtime_name, resolver = _load_interpreter_class()
        interpreter_kwargs = {
            "model_path": str(self.model_path),
            "num_threads": max(1, int(num_threads)),
        }
        if resolver is not None:
            interpreter_kwargs["experimental_op_resolver_type"] = resolver
        self._inference_lock = threading.Lock()
        self.interpreter = Interpreter(**interpreter_kwargs)
        self.interpreter.allocate_tensors()
        self.input_detail = self.interpreter.get_input_details()[0]
        self.output_detail = self.interpreter.get_output_details()[0]
        self._validate_contract()

    def _validate_contract(self) -> None:
        input_shape = tuple(int(value) for value in self.input_detail["shape"])
        output_shape = tuple(int(value) for value in self.output_detail["shape"])
        expected_input = (1, self.image_size, self.image_size, 3)
        if input_shape != expected_input:
            raise RuntimeError(f"Unexpected model input shape {input_shape}; expected {expected_input}")
        if output_shape != (1, len(self.classes)):
            raise RuntimeError(f"Unexpected model output shape {output_shape}; expected {(1, len(self.classes))}")
        if self.input_detail["dtype"] not in (np.float32, np.int8, np.uint8):
            raise RuntimeError(f"Unsupported model input dtype: {self.input_detail['dtype']}")
        if self.output_detail["dtype"] not in (np.float32, np.int8, np.uint8):
            raise RuntimeError(f"Unsupported model output dtype: {self.output_detail['dtype']}")

    @staticmethod
    def _quantize(values: np.ndarray, detail: dict[str, Any]) -> np.ndarray:
        dtype = detail["dtype"]
        if dtype == np.float32:
            return values.astype(np.float32)
        scale, zero_point = detail["quantization"]
        if scale <= 0:
            raise RuntimeError("Quantized tensor has an invalid scale")
        limits = np.iinfo(dtype)
        quantized = np.rint(values / scale + zero_point)
        return np.clip(quantized, limits.min, limits.max).astype(dtype)

    @staticmethod
    def _dequantize(values: np.ndarray, detail: dict[str, Any]) -> np.ndarray:
        if detail["dtype"] == np.float32:
            return values.astype(np.float32)
        scale, zero_point = detail["quantization"]
        if scale <= 0:
            raise RuntimeError("Quantized tensor has an invalid scale")
        return (values.astype(np.float32) - zero_point) * scale

    def preprocess(self, image_rgb: np.ndarray | Image.Image) -> np.ndarray:
        if isinstance(image_rgb, Image.Image):
            image_rgb = np.asarray(image_rgb.convert("RGB"), dtype=np.uint8)
        cropped = center_crop_rgb(np.asarray(image_rgb, dtype=np.uint8))
        resized = Image.fromarray(cropped, mode="RGB").resize(
            (self.image_size, self.image_size), Image.Resampling.BILINEAR
        )
        values = np.asarray(resized, dtype=np.float32)[None, ...]
        return self._quantize(values, self.input_detail)

    def infer_probabilities(self, image_rgb: np.ndarray | Image.Image) -> tuple[np.ndarray, float]:
        tensor = self.preprocess(image_rgb)
        started = time.perf_counter()
        with self._inference_lock:
            self.interpreter.set_tensor(self.input_detail["index"], tensor)
            self.interpreter.invoke()
            inference_ms = (time.perf_counter() - started) * 1000.0
            output = self.interpreter.get_tensor(self.output_detail["index"])[0]
        probabilities = self._dequantize(output, self.output_detail)
        probabilities = np.clip(probabilities, 1e-8, None)
        probabilities /= probabilities.sum()
        logits = np.log(probabilities) / self.temperature
        logits -= logits.max()
        probabilities = np.exp(logits)
        probabilities /= probabilities.sum()
        return probabilities.astype(np.float32), inference_ms

    def assess_quality(self, image_rgb: np.ndarray | Image.Image) -> QualityAssessment:
        if isinstance(image_rgb, Image.Image):
            image_rgb = np.asarray(image_rgb.convert("RGB"), dtype=np.uint8)
        cropped = center_crop_rgb(np.asarray(image_rgb, dtype=np.uint8)).astype(np.float32)
        grayscale = 0.299 * cropped[..., 0] + 0.587 * cropped[..., 1] + 0.114 * cropped[..., 2]
        brightness = float(grayscale.mean())
        contrast = float(grayscale.std())
        colorfulness = float((cropped.max(axis=2) - cropped.min(axis=2)).mean())
        vertical_edges = float(np.abs(np.diff(grayscale, axis=0)).mean())
        horizontal_edges = float(np.abs(np.diff(grayscale, axis=1)).mean())
        edge_strength = vertical_edges + horizontal_edges

        reasons = []
        if brightness < 12.0:
            reasons.append("image is too dark")
        elif brightness > 245.0:
            reasons.append("image is overexposed")
        if contrast < 8.0:
            reasons.append("image has too little contrast")
        if colorfulness < 5.0:
            reasons.append("image has too little colour information")
        if edge_strength < 2.5:
            reasons.append("image is blank or too blurred")
        return QualityAssessment(
            accepted=not reasons,
            reasons=tuple(reasons),
            brightness=brightness,
            contrast=contrast,
            colorfulness=colorfulness,
            edge_strength=edge_strength,
        )

    def summarize_probabilities(
        self,
        probabilities: np.ndarray,
        *,
        inference_ms: float = 0.0,
        threshold: float | None = None,
        top_k: int = 3,
        quality: QualityAssessment | None = None,
    ) -> Prediction:
        probabilities = np.asarray(probabilities, dtype=np.float32)
        probabilities /= probabilities.sum()
        index = int(np.argmax(probabilities))
        confidence = float(probabilities[index])
        threshold = self.default_threshold if threshold is None else float(threshold)
        if quality is None:
            quality = QualityAssessment(True, (), 0.0, 0.0, 0.0, 0.0)
        indices = np.argsort(probabilities)[::-1][: max(1, min(int(top_k), len(self.classes)))]
        ranked = tuple((display_name(self.classes[i]), float(probabilities[i])) for i in indices)
        return Prediction(
            class_index=index,
            class_name=self.classes[index],
            display_name=display_name(self.classes[index]),
            confidence=confidence,
            accepted=confidence >= threshold and quality.accepted,
            probabilities=probabilities,
            top_k=ranked,
            inference_ms=float(inference_ms),
            quality=quality,
        )

    def predict(
        self,
        image_rgb: np.ndarray | Image.Image,
        *,
        threshold: float | None = None,
        top_k: int = 3,
    ) -> Prediction:
        quality = self.assess_quality(image_rgb)
        probabilities, inference_ms = self.infer_probabilities(image_rgb)
        return self.summarize_probabilities(
            probabilities,
            inference_ms=inference_ms,
            threshold=threshold,
            top_k=top_k,
            quality=quality,
        )

    def model_info(self) -> dict[str, Any]:
        return {
            "runtime": self.runtime_name,
            "model": str(self.model_path),
            "sha256": self.model_sha256,
            "input_shape": self.input_detail["shape"].tolist(),
            "input_dtype": str(self.input_detail["dtype"]),
            "input_quantization": list(self.input_detail["quantization"]),
            "output_shape": self.output_detail["shape"].tolist(),
            "output_dtype": str(self.output_detail["dtype"]),
            "output_quantization": list(self.output_detail["quantization"]),
            "classes": self.classes,
            "temperature": self.temperature,
            "default_threshold": self.default_threshold,
        }
