"""Resolve accurate bounding boxes for extracted table cells (US-91).

The layout/cell detector emits cell boxes in confidence-score order (not HTML
reading order) and can occasionally miss or duplicate cells. This module maps
detected cell geometry onto HTML table cells by grid alignment, fills missing
cells from detected column/row boundaries or OCR text bands, and guarantees
every cell gets a positive bounding box instead of an empty (0, 0, 0, 0)
placeholder.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from typing import Any

Box = tuple[float, float, float, float]
JsonDict = dict[str, Any]

MATCH_IOU_THRESHOLD = 0.45
MAX_EDGE_TOLERANCE_PX = 8.0
EDGE_TOLERANCE_FRACTION = 0.25


def sanitize_box(raw: object) -> Box | None:
    """Return a positive-area (x0, y0, x1, y1) box, or None if invalid."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    if any(
        isinstance(component, bool) or not isinstance(component, (int, float))
        for component in raw
    ):
        return None
    x0, y0, x1, y1 = (float(component) for component in raw)
    if not all(math.isfinite(component) for component in (x0, y0, x1, y1)):
        return None
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


def box_iou(a: Box, b: Box) -> float:
    inter_w = min(a[2], b[2]) - max(a[0], b[0])
    inter_h = min(a[3], b[3]) - max(a[1], b[1])
    if inter_w <= 0 or inter_h <= 0:
        return 0.0
    inter = inter_w * inter_h
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def union_box(boxes: Sequence[Box]) -> Box | None:
    if not boxes:
        return None
    return (
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    )


def uniform_edges(lo: float, hi: float, count: int) -> list[float]:
    if count <= 0:
        return [lo, hi]
    step = (hi - lo) / count
    return [lo + index * step for index in range(count + 1)]


def _cluster_weighted_edges(
    values: Sequence[float], tolerance: float
) -> list[tuple[float, int]]:
    if not values:
        return []
    groups: list[list[float]] = []
    for value in sorted(values):
        if not groups or value - groups[-1][-1] > tolerance:
            groups.append([value])
        else:
            groups[-1].append(value)
    return [(sum(group) / len(group), len(group)) for group in groups]


def _adaptive_tolerance(spans: Sequence[float]) -> float:
    if not spans:
        return MAX_EDGE_TOLERANCE_PX
    typical = statistics.median(spans)
    return min(MAX_EDGE_TOLERANCE_PX, max(1e-6, typical * EDGE_TOLERANCE_FRACTION))


def _boxes_inside(boxes: Sequence[Box], container: Box) -> list[Box]:
    cx0, cy0, cx1, cy1 = container
    inside: list[Box] = []
    for box in boxes:
        cx = (box[0] + box[2]) / 2.0
        cy = (box[1] + box[3]) / 2.0
        if cx0 <= cx <= cx1 and cy0 <= cy <= cy1:
            inside.append(box)
    return inside


def _text_band_edges(
    ocr_boxes: Sequence[Box], axis: int, lo: float, hi: float, count: int
) -> list[float] | None:
    """Derive non-uniform cell boundaries from separated OCR text bands."""
    if count <= 1 or not ocr_boxes:
        return None
    intervals = sorted((box[axis], box[axis + 2]) for box in ocr_boxes)
    merged: list[tuple[float, float]] = [intervals[0]]
    for start, end in intervals[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    if len(merged) != count:
        return None
    edges = [lo]
    for index in range(len(merged) - 1):
        midpoint = (merged[index][1] + merged[index + 1][0]) / 2.0
        edges.append(max(lo, min(hi, midpoint)))
    edges.append(hi)
    if any(edges[index + 1] <= edges[index] for index in range(len(edges) - 1)):
        return None
    return edges


def _subdivide_intervals(edges: list[float], target_edges: int) -> list[float]:
    """Insert missing grid lines into the widest intervals (D'Hondt method)."""
    needed = target_edges - len(edges)
    if needed <= 0 or len(edges) < 2:
        return edges
    interval_count = len(edges) - 1
    lengths = [edges[i + 1] - edges[i] for i in range(interval_count)]
    parts = [1] * interval_count
    for _ in range(needed):
        widest = max(range(interval_count), key=lambda i: lengths[i] / parts[i])
        parts[widest] += 1
    expanded = [edges[0]]
    for index, count in enumerate(parts):
        lo = edges[index]
        hi = edges[index + 1]
        step = (hi - lo) / count
        for step_index in range(1, count):
            expanded.append(lo + step_index * step)
        expanded.append(hi)
    return expanded


def _prune_extra_edges(
    weighted: list[tuple[float, int]], target_edges: int
) -> list[float]:
    """Drop weakly-supported spurious edges from the narrowest gaps."""
    items = list(weighted)
    while len(items) > target_edges and len(items) > 2:
        narrowest = min(
            range(len(items) - 1),
            key=lambda i: items[i + 1][0] - items[i][0],
        )
        left_idx = narrowest
        right_idx = narrowest + 1
        if left_idx == 0:
            drop = right_idx
        elif right_idx == len(items) - 1 or items[left_idx][1] < items[right_idx][1]:
            drop = left_idx
        elif items[right_idx][1] < items[left_idx][1]:
            drop = right_idx
        else:
            merged_pos = (items[left_idx][0] + items[right_idx][0]) / 2.0
            merged_weight = items[left_idx][1] + items[right_idx][1]
            items[left_idx : right_idx + 1] = [(merged_pos, merged_weight)]
            continue
        items.pop(drop)
    return [pos for pos, _ in items]


def _resolve_axis_edges(
    weighted_detected: list[tuple[float, int]],
    lo: float,
    hi: float,
    count: int,
    ocr_boxes: Sequence[Box],
    axis: int,
) -> list[float]:
    target = count + 1
    if len(weighted_detected) == target:
        return [pos for pos, _ in weighted_detected]

    if len(weighted_detected) > target:
        edges = _prune_extra_edges(weighted_detected, target)
        if len(edges) == target and all(
            edges[i + 1] > edges[i] for i in range(len(edges) - 1)
        ):
            return edges

    if 2 <= len(weighted_detected) < target:
        edges = [pos for pos, _ in weighted_detected]
        expected_step = (hi - lo) / max(count, 1)
        margin_threshold = 0.5 * expected_step
        if edges[0] - lo > margin_threshold:
            edges.insert(0, lo)
        if hi - edges[-1] > margin_threshold and len(edges) < target:
            edges.append(hi)
        if len(edges) > 2:
            if len(edges) < target:
                edges = _subdivide_intervals(edges, target)
            elif len(edges) > target:
                edges = _prune_extra_edges([(pos, 1) for pos in edges], target)
            if len(edges) == target and all(
                edges[i + 1] > edges[i] for i in range(len(edges) - 1)
            ):
                return edges

    text_edges = _text_band_edges(ocr_boxes, axis, lo, hi, count)
    if text_edges is not None:
        return text_edges

    return uniform_edges(lo, hi, count)


def _match_detected_boxes(
    grid_boxes: Sequence[Box], detected_boxes: Sequence[Box]
) -> dict[int, Box]:
    """One-to-one greedy IoU matching between grid slots and detected boxes."""
    if not grid_boxes or not detected_boxes:
        return {}
    candidates: list[tuple[float, int, int]] = []
    for cell_idx, grid_box in enumerate(grid_boxes):
        for det_idx, det_box in enumerate(detected_boxes):
            score = box_iou(grid_box, det_box)
            if score >= MATCH_IOU_THRESHOLD:
                candidates.append((score, cell_idx, det_idx))
    candidates.sort(key=lambda item: item[0], reverse=True)

    matched: dict[int, Box] = {}
    used_det: set[int] = set()
    for _score, cell_idx, det_idx in candidates:
        if cell_idx in matched or det_idx in used_det:
            continue
        matched[cell_idx] = detected_boxes[det_idx]
        used_det.add(det_idx)
    return matched


def resolve_table_geometry(
    cells: Sequence[JsonDict],
    cell_boxes: Sequence[object],
    table_box: object,
    row_count: int,
    col_count: int,
    *,
    table_ocr_boxes: Sequence[object] = (),
    page_ocr_boxes: Sequence[object] = (),
    page_size: tuple[float | None, float | None] | None = None,
) -> tuple[Box | None, list[tuple[JsonDict, Box]]]:
    """Compute an accurate positive bounding box for every table cell.

    Returns ``(derived_table_box, [(cell, box), ...])`` where ``derived_table_box``
    is the sanitized table box (or one inferred from detected cell/OCR geometry
    when the region's own bbox was missing).
    """
    if not cells:
        return sanitize_box(table_box), []

    effective_rows = max(
        row_count,
        max(int(c["row_idx"]) + int(c["row_span"]) for c in cells),
        1,
    )
    effective_cols = max(
        col_count,
        max(int(c["col_idx"]) + int(c["col_span"]) for c in cells),
        1,
    )

    valid_cell_boxes = [
        box for raw in cell_boxes if (box := sanitize_box(raw)) is not None
    ]
    valid_table_ocr = [
        box for raw in table_ocr_boxes if (box := sanitize_box(raw)) is not None
    ]
    valid_page_ocr = [
        box for raw in page_ocr_boxes if (box := sanitize_box(raw)) is not None
    ]

    clean_table_box = sanitize_box(table_box)
    derived_table_box = clean_table_box
    if clean_table_box is None:
        clean_table_box = union_box(valid_cell_boxes) or union_box(valid_table_ocr)
        derived_table_box = clean_table_box

    if clean_table_box is None and page_size is not None:
        pw, ph = page_size
        if (
            pw is not None
            and ph is not None
            and not isinstance(pw, bool)
            and not isinstance(ph, bool)
            and math.isfinite(float(pw))
            and math.isfinite(float(ph))
            and float(pw) > 0
            and float(ph) > 0
        ):
            clean_table_box = (0.0, 0.0, float(pw), float(ph))

    if clean_table_box is None:
        clean_table_box = (0.0, 0.0, float(effective_cols), float(effective_rows))

    in_table_ocr = valid_table_ocr or _boxes_inside(valid_page_ocr, clean_table_box)

    x_tol = _adaptive_tolerance([b[2] - b[0] for b in valid_cell_boxes])
    y_tol = _adaptive_tolerance([b[3] - b[1] for b in valid_cell_boxes])
    weighted_x = _cluster_weighted_edges(
        [b[0] for b in valid_cell_boxes] + [b[2] for b in valid_cell_boxes],
        x_tol,
    )
    weighted_y = _cluster_weighted_edges(
        [b[1] for b in valid_cell_boxes] + [b[3] for b in valid_cell_boxes],
        y_tol,
    )

    x_edges = _resolve_axis_edges(
        weighted_x,
        clean_table_box[0],
        clean_table_box[2],
        effective_cols,
        in_table_ocr,
        axis=0,
    )
    y_edges = _resolve_axis_edges(
        weighted_y,
        clean_table_box[1],
        clean_table_box[3],
        effective_rows,
        in_table_ocr,
        axis=1,
    )

    grid_boxes: list[Box] = [
        (
            x_edges[int(cell["col_idx"])],
            y_edges[int(cell["row_idx"])],
            x_edges[int(cell["col_idx"]) + int(cell["col_span"])],
            y_edges[int(cell["row_idx"]) + int(cell["row_span"])],
        )
        for cell in cells
    ]

    matched = _match_detected_boxes(grid_boxes, valid_cell_boxes)

    pairs: list[tuple[JsonDict, Box]] = [
        (cell, matched.get(index, grid_boxes[index]))
        for index, cell in enumerate(cells)
    ]
    return derived_table_box, pairs
