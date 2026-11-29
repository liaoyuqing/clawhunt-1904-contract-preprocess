"""Shared image helpers: grayscale conversion, Otsu ink mask, adaptive binarisation."""
from __future__ import annotations

import cv2
import numpy as np


def to_gray(image: np.ndarray) -> np.ndarray:
    """Return an 8-bit single channel view of ``image`` (H x W)."""
    if image.ndim == 2:
        return image.astype(np.uint8, copy=False)
    if image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY)
    return cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)


def ink_mask(gray: np.ndarray) -> np.ndarray:
    """Otsu foreground mask: ink is 255, paper is 0."""
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    _thr, mask = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return mask


def adaptive_binarize(gray: np.ndarray, block_size: int = 31, c: int = 15) -> np.ndarray:
    """Adaptive (Gaussian) binarisation copy handed to the OCR stage.

    Returns a white-background / black-text 8-bit image so OCR engines that
    expect dark text on light paper do not need to invert it again.
    """
    if block_size % 2 == 0:
        block_size += 1
    binary = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        block_size,
        c,
    )
    return binary
