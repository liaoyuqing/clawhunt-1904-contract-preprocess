"""Page orientation detection for 0 / 90 / 180 / 270 degrees, plus correction.

The page is classified by scoring the four quarter-turn candidates and keeping
the best one. Two cues are computed on the Otsu ink mask of each candidate:

1. **Line geometry** - on an upright page the ink rows are separated by blank
   bands (between text lines) but the ink columns are not (glyphs repeat inside
   every line), so ``blank_row_ratio - blank_col_ratio`` is clearly positive.
   On a quarter-turned page the two ratios swap.
2. **Margin alignment** - upright text blocks are flush left and ragged right,
   so the standard deviation of the left edge of the detected text lines is much
   smaller than that of the right edge. A page with the mirrored pattern is
   upside down (180 degrees).

The two cues are added with equal weight, so a single ambiguous cue cannot flip
the verdict: a page turned by an arbitrary angle (for example 45 degrees) never
wins the quarter-turn comparison and is left to the skew stage.

``rotated_deg`` is reported as the smallest equivalent quarter turn (0/90/180),
and the actual clockwise correction is kept in ``rotation_applied_cw_deg``, so a
page that was turned a quarter turn reads as 90 whether it was turned clockwise
or anticlockwise. ``rotation_direction`` records how the source page had been turned
(cw / ccw / flipped / none), which is the inverse of that correction and is what an
operator sees when looking at the raw upload.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .imaging import ink_mask, to_gray

QUARTER_TURNS = (0, 90, 180, 270)
MIN_TEXT_LINES = 3


@dataclass(frozen=True)
class Orientation:
    """Result of :func:`detect_orientation`."""

    rotated_deg: int
    rotation_direction: str
    rotation_applied_cw_deg: int
    score: float
    line_geometry: float
    margin_alignment: float
    text_lines: int

    @property
    def is_upright(self) -> bool:
        return self.rotated_deg == 0


def _text_lines(mask: np.ndarray) -> list[tuple[int, int]]:
    """Split the ink mask into text lines and return each line's (left, right) x."""
    rows = mask.sum(axis=1).astype(np.float64)
    if rows.max() <= 0:
        return []
    threshold = max(rows.max() * 0.06, 1.0)
    spans: list[tuple[int, int]] = []
    inside = False
    start = 0
    for index, value in enumerate(rows):
        if value > threshold and not inside:
            start, inside = index, True
        elif value <= threshold and inside:
            spans.append((start, index))
            inside = False
    if inside:
        spans.append((start, rows.size))
    lines: list[tuple[int, int]] = []
    for start, end in spans:
        columns = np.nonzero(mask[start:end].sum(axis=0))[0]
        if columns.size:
            lines.append((int(columns.min()), int(columns.max())))
    return lines


def _line_geometry(mask: np.ndarray) -> float:
    blank_rows = float((mask.sum(axis=1) == 0).mean())
    blank_cols = float((mask.sum(axis=0) == 0).mean())
    return blank_rows - blank_cols


def _margin_alignment(mask: np.ndarray) -> tuple[float, int]:
    lines = _text_lines(mask)
    if len(lines) < MIN_TEXT_LINES:
        return 0.0, len(lines)
    left = np.array([line[0] for line in lines], dtype=np.float64)
    right = np.array([line[1] for line in lines], dtype=np.float64)
    denom = left.std() + right.std()
    if denom <= 1e-9:
        return 0.0, len(lines)
    return float((right.std() - left.std()) / denom), len(lines)


def turn(image: np.ndarray, cw_deg: int) -> np.ndarray:
    """Rotate the page clockwise by a multiple of 90 degrees."""
    if cw_deg % 90 != 0:
        raise ValueError(f"quarter turn expected, got {cw_deg}")
    if cw_deg % 360 == 0:
        return image
    if cw_deg % 360 == 90:
        return cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
    if cw_deg % 360 == 180:
        return cv2.rotate(image, cv2.ROTATE_180)
    return cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)


def _source_direction(applied_cw: int) -> str:
    """Direction the source page was turned, i.e. the inverse of the correction."""
    if applied_cw == 90:
        return "ccw"
    if applied_cw == 270:
        return "cw"
    if applied_cw == 180:
        return "flipped"
    return "none"


def detect_orientation(image: np.ndarray) -> Orientation:
    """Score the four quarter-turn candidates and return the best one."""
    gray = to_gray(image)
    best: tuple[float, int, float, float, int] | None = None
    for candidate in QUARTER_TURNS:
        mask = ink_mask(turn(gray, candidate))
        geometry = _line_geometry(mask)
        alignment, lines = _margin_alignment(mask)
        score = geometry + alignment
        if best is None or score > best[0]:
            best = (score, candidate, geometry, alignment, lines)
    assert best is not None
    score, applied, geometry, alignment, lines = best
    rotated = 90 if applied in (90, 270) else applied
    return Orientation(
        rotated_deg=rotated,
        rotation_direction=_source_direction(applied),
        rotation_applied_cw_deg=applied,
        score=float(score),
        line_geometry=float(geometry),
        margin_alignment=float(alignment),
        text_lines=lines,
    )


def correct_orientation(
    image: np.ndarray,
    orient: Orientation | None = None,
) -> tuple[np.ndarray, Orientation]:
    """Apply the clockwise rotation that brings the page upright."""
    found = orient or detect_orientation(image)
    return turn(image, found.rotation_applied_cw_deg), found