"""Shared test helpers: fixture loading and an independent skew estimator.

``reference_skew_deg`` deliberately does NOT use ``cv2.minAreaRect``. It brute
forces candidate rotations and keeps the angle whose row projection of the ink
mask is the most "bursty", i.e. the angle at which text lines are horizontal.
That gives the skew assertions a second, independent opinion, so a bug in the
minAreaRect path cannot silently agree with itself.
"""
from __future__ import annotations

import itertools
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

FIXTURES = Path(__file__).parent / "fixtures"


def load_gray(name: str) -> np.ndarray:
    with Image.open(FIXTURES / name) as handle:
        return np.array(handle.convert("L"))


def load_rgb(name: str) -> np.ndarray:
    with Image.open(FIXTURES / name) as handle:
        return np.array(handle.convert("RGB"))


def ink(gray: np.ndarray) -> np.ndarray:
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    return cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]


def rotate(image: np.ndarray, degrees: float) -> np.ndarray:
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), degrees, 1.0)
    return cv2.warpAffine(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=255,
    )


def _projection_peak(gray: np.ndarray, degrees: float) -> float:
    rotated = rotate(gray, degrees)
    rows = ink(rotated).sum(axis=1).astype(np.float64)
    return float(rows.var())


def reference_skew_deg(gray: np.ndarray, span: float = 6.0, step: float = 0.25) -> float:
    """Return the skew angle by brute-force projection search (independent cue)."""
    grid = np.arange(-span, span + step / 2, step)
    best = max(grid, key=lambda candidate: _projection_peak(gray, float(candidate)))
    coarse = float(best)
    fine = np.arange(coarse - step, coarse + step + step / 20, step / 10)
    best_fine = max(fine, key=lambda candidate: _projection_peak(gray, float(candidate)))
    return float(best_fine)


def pixel_difference(left: np.ndarray, right: np.ndarray) -> float:
    """Mean absolute difference on a common shape, 0..255."""
    a = left if left.ndim == 2 else cv2.cvtColor(left, cv2.COLOR_RGB2GRAY)
    b = right if right.ndim == 2 else cv2.cvtColor(right, cv2.COLOR_RGB2GRAY)
    if a.shape != b.shape:
        b = cv2.resize(b, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_AREA)
    return float(np.mean(np.abs(a.astype(np.float32) - b.astype(np.float32))))

