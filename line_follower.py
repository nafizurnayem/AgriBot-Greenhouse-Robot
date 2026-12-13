"""Camera-only black-line detector; returns steering evidence, never drives motors."""
from __future__ import annotations
import cv2
import numpy as np


def detect_black_line(image, config):
    rgb = np.asarray(image)
    if rgb.ndim != 3 or rgb.shape[2] != 3 or min(rgb.shape[:2]) < 20:
        return {'found': False, 'reason': 'Invalid camera frame'}
    fraction = float(config.get('roi_top', 0.60))
    roi = rgb[int(rgb.shape[0] * fraction):, :, :]
    gray = cv2.cvtColor(cv2.resize(roi, (240, 80)), cv2.COLOR_RGB2GRAY)
    mask = (gray < int(config.get('black_threshold', 65))).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    dark = float(np.mean(mask > 0))
    if dark > 0.65:
        return {'found': False, 'reason': 'Floor view is too dark or blocked', 'dark_fraction': dark}
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        area = cv2.contourArea(contour)
        if area >= config.get('min_area', 100) and h >= 32 and y + h >= 60:
            candidates.append((contour, x, y, w, h))
    if len(candidates) != 1:
        return {'found': False, 'reason': 'Line lost or more than one path visible', 'dark_fraction': dark}
    contour, x, y, w, h = candidates[0]
    if w > 100:
        return {'found': False, 'reason': 'Wide marker or intersection; operator review required', 'dark_fraction': dark}
    moment = cv2.moments(contour)
    center = moment['m10'] / max(moment['m00'], 1)
    return {'found': True, 'error': (center - 119.5) / 119.5, 'dark_fraction': dark,
            'bbox_roi': [x, y, w, h], 'reason': 'Black line visible'}
