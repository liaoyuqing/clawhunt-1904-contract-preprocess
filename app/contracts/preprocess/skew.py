"""Skew measurement and correction with OpenCV ``minAreaRect``.

The measured angle is the residual rotation of the ink bounding box after
quarter-turn normalisation. A page is only rotated when the absolute angle
exceeds ``MIN_SKEW_DEG`` (0.5 degrees), which is exactly the acceptance
threshold, so a clean page is never resampled.
"""
from __future__ import annotations

import cv2
import numpy as np

from .imaging import ink_mask, to_gray

MIN_SKEW_DEG = 0.5
MAX_SKEW_DEG = 10.0


def _quarter(angle: float) -> float:
    """Fold an OpenCV rect angle into (-45, 45]."""
    folded = float(angle)
    while folded > 45.0:
        folded -= 90.0
    while folded <= -45.0:
        folded += 90.0
    return folded


def measure_skew(image: np.ndarray) -> float:
    """Return the skew angle in degrees, positive when the page leans clockwise.

    Implementation: Otsu ink mask -> all foreground pixels -> ``cv2.minAreaRect``
    -> angle folded into (-45, 45]. The returned value is the rotation that
    would bring the ink back to horizontal, so applying it leaves ~0 residual.
    """
    gray = to_gray(image)
    mask = ink_mask(gray)
    ys, xs = np.nonzero(mask)
    if xs.size < 64:
        return 0.0
    points = np.column_stack((xs, ys)).astype(np.float32)
    rect = cv2.minAreaRect(points)
    return _quarter(rect[-1])


def rotate(image: np.ndarray, angle_deg: float, border: int = 255) -> np.ndarray:
    """Rotate around the centre keeping the canvas size, filling with paper white."""
    if abs(angle_deg) < 1e-9:
        return image
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), angle_deg, 1.0)
    border_value = (border, border, border) if image.ndim == 3 else border
    return cv2.warpAffine(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=border_value,
    )


def correct_skew(image: np.ndarray, min_deg: float = MIN_SKEW_DEG) -> tuple[np.ndarray, float, float]:
    """Detect and correct skew.

    Returns ``(corrected_image, detected_deg, applied_deg)``. Both angles keep
    the same sign convention as :func:`measure_skew`; ``applied_deg`` is 0.0
    when the page is already within ``min_deg`` of horizontal.
    """
    detected = measure_skew(image)
    if abs(detected) <= min_deg or abs(detected) >= MAX_SKEW_DEG:
        return image, detected, 0.0
    corrected = rotate(image, detected)
    return corrected, detected, detected
