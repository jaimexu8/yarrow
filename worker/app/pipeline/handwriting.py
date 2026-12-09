"""Detect handwritten text on a page image (US-86).

Each OCR text line is scaled to a common height and judged on two signals:

- Printed glyphs are built from straight vertical and horizontal strokes, so
  their edge directions cluster around one axis. Handwriting is slanted and
  curved, so its edge directions spread out.
- Printed text repeats the same glyph shapes across the page (every "e" looks
  alike). Handwritten letters differ each time they are written, and cursive
  joins them into word-sized shapes that never repeat.

A line is handwritten only when both signals agree, which keeps blurry,
dark, or re-rotated printed scans from being flagged. A page is flagged when
enough of its lines are handwritten.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

LINE_HEIGHT = 48                # px; every line is scaled to this height
MIN_LINE_HEIGHT = 12            # px in the page image
MIN_LINE_ASPECT = 2.0           # width / height; shorter boxes are too small to judge
MIN_INK_RATIO = 0.02
MAX_INK_RATIO = 0.6

AXIS_WINDOW = 6                 # degrees either side of the dominant edge direction
MAX_AXIS_ENERGY = 0.30          # share of edge energy near that direction

GLYPH_SIZE = 16                 # px; glyph shapes are compared at this size
GLYPH_MIN_AREA = 0.01           # of LINE_HEIGHT², drops specks and dots
GLYPH_MIN_HEIGHT = 0.2          # of LINE_HEIGHT, drops dashes and underscores
GLYPH_MAX_WIDTH = 1.5           # of LINE_HEIGHT; wider shapes are words, not glyphs
GLYPH_SIZE_TOLERANCE = 0.15     # relative width/height difference allowed in a match
GLYPH_MATCH_DISTANCE = 0.18     # RMS pixel difference of two matching glyph shapes
MAX_REPEATED_GLYPHS = 0.3       # share of a line's glyphs that repeat elsewhere

MIN_HANDWRITTEN_LINES = 3
MIN_HANDWRITTEN_SHARE = 0.4


@dataclass
class _Glyphs:
    sizes: np.ndarray    # (n, 2) width, height at LINE_HEIGHT
    centers: np.ndarray  # (n, 2) x, y in page pixels
    shapes: np.ndarray   # (n, GLYPH_SIZE²) smoothed ink masks

    @classmethod
    def concat(cls, parts: list[_Glyphs]) -> _Glyphs:
        return cls(
            np.concatenate([part.sizes for part in parts]),
            np.concatenate([part.centers for part in parts]),
            np.concatenate([part.shapes for part in parts]),
        )


@dataclass
class _Line:
    axis_energy: float
    glyphs: _Glyphs


def _normalized_ink(
    gray: np.ndarray, polygon
) -> tuple[np.ndarray, float, int, int] | None:
    """The line's ink mask scaled to LINE_HEIGHT, with its scale and page offset."""
    points = np.asarray(polygon, dtype=float)
    if points.ndim != 2 or points.shape[0] < 3 or points.shape[1] < 2:
        return None

    x0, y0 = np.maximum(np.floor(points[:, :2].min(axis=0)).astype(int), 0)
    x1, y1 = np.ceil(points[:, :2].max(axis=0)).astype(int)
    crop = gray[y0:y1, x0:x1]
    if crop.size == 0:
        return None

    height, width = crop.shape
    if height < MIN_LINE_HEIGHT or width < MIN_LINE_ASPECT * height:
        return None

    scale = LINE_HEIGHT / height
    size = (max(round(width * scale), 1), LINE_HEIGHT)
    crop = cv2.resize(crop, size, interpolation=cv2.INTER_AREA)
    _, ink = cv2.threshold(crop, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if not MIN_INK_RATIO < ink.mean() < MAX_INK_RATIO:
        return None
    return ink, scale, x0, y0


def axis_energy(ink: np.ndarray) -> float:
    """Share of the strongest edges that run along the line's dominant direction.

    Directions are folded onto 0-90°, so the measure ignores skew: a tilted
    printed line still has its vertical and horizontal strokes 90° apart.
    """
    smooth = cv2.GaussianBlur(ink.astype(np.float32), (3, 3), 0)
    gx = cv2.Sobel(smooth, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(smooth, cv2.CV_32F, 0, 1, ksize=3)
    magnitude = np.hypot(gx, gy)
    strong = magnitude > np.percentile(magnitude, 80)
    if not strong.any():
        return 1.0

    angles = np.degrees(np.arctan2(gy[strong], gx[strong])) % 90
    histogram, _ = np.histogram(
        angles, bins=90, range=(0, 90), weights=magnitude[strong]
    )
    total = histogram.sum()
    if total <= 0:
        return 1.0

    wrapped = np.concatenate(
        [histogram[-AXIS_WINDOW:], histogram, histogram[:AXIS_WINDOW]]
    )
    window = np.ones(2 * AXIS_WINDOW + 1)
    return float(np.convolve(wrapped, window, "valid").max() / total)


def _glyphs(ink: np.ndarray, scale: float, x0: int, y0: int) -> _Glyphs:
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(
        ink, connectivity=8
    )
    sizes, centers, shapes = [], [], []
    for label in range(1, count):
        x, y, width, height, area = stats[label]
        if (
            area < GLYPH_MIN_AREA * LINE_HEIGHT**2
            or height < GLYPH_MIN_HEIGHT * LINE_HEIGHT
            or width > GLYPH_MAX_WIDTH * LINE_HEIGHT
        ):
            continue
        mask = (labels[y : y + height, x : x + width] == label).astype(np.float32)
        shape = cv2.resize(mask, (GLYPH_SIZE, GLYPH_SIZE), interpolation=cv2.INTER_AREA)
        shapes.append(cv2.GaussianBlur(shape, (3, 3), 0).ravel())
        sizes.append((width, height))
        cx, cy = centroids[label]
        centers.append((x0 + cx / scale, y0 + cy / scale))

    return _Glyphs(
        np.asarray(sizes, dtype=np.float32).reshape(-1, 2),
        np.asarray(centers, dtype=np.float32).reshape(-1, 2),
        np.asarray(shapes, dtype=np.float32).reshape(-1, GLYPH_SIZE**2),
    )


def _line(gray: np.ndarray, polygon) -> _Line | None:
    normalized = _normalized_ink(gray, polygon)
    if normalized is None:
        return None
    ink, scale, x0, y0 = normalized
    return _Line(axis_energy(ink), _glyphs(ink, scale, x0, y0))


def _repeated_share(line: _Glyphs, page: _Glyphs) -> float:
    """Share of the line's glyphs that have a look-alike elsewhere on the page."""
    if len(line.shapes) == 0:
        return 0.0

    distances = (
        (line.shapes**2).sum(axis=1)[:, None]
        + (page.shapes**2).sum(axis=1)[None, :]
        - 2 * line.shapes @ page.shapes.T
    )
    alike = distances <= GLYPH_MATCH_DISTANCE**2 * GLYPH_SIZE**2
    similar_size = np.all(
        np.abs(line.sizes[:, None] - page.sizes[None])
        <= GLYPH_SIZE_TOLERANCE * line.sizes[:, None] + 1,
        axis=2,
    )
    # Overlapping line boxes can cut the same stroke twice; that is not a repeat.
    elsewhere = np.any(np.abs(line.centers[:, None] - page.centers[None]) > 2, axis=2)
    return float(np.any(alike & similar_size & elsewhere, axis=1).mean())


def handwritten_lines(gray: np.ndarray, polygons: Sequence) -> tuple[int, int]:
    """How many of the page's judgeable text lines look handwritten, out of how many."""
    lines = [line for line in (_line(gray, polygon) for polygon in polygons) if line]
    if not lines:
        return 0, 0

    page = _Glyphs.concat([line.glyphs for line in lines])
    handwritten = sum(
        1
        for line in lines
        if line.axis_energy < MAX_AXIS_ENERGY
        and _repeated_share(line.glyphs, page) < MAX_REPEATED_GLYPHS
    )
    return handwritten, len(lines)


def has_handwriting(gray: np.ndarray, polygons: Sequence) -> bool:
    handwritten, total = handwritten_lines(gray, polygons)
    return (
        handwritten >= MIN_HANDWRITTEN_LINES
        and handwritten >= MIN_HANDWRITTEN_SHARE * total
    )
