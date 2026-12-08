"""Unit and property tests for accurate table cell bounding boxes (US-91)."""

from __future__ import annotations

import base64
import io
import itertools
import json
from pathlib import Path
from unittest import mock
from uuid import uuid4

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from PIL import Image, ImageDraw
from yarrow_db.models import Document, Region, RegionTable, Table, TableCell

from app.pipeline.document_parser import DocumentParser
from app.pipeline.table_cell_boxes import resolve_table_geometry, sanitize_box

GOLDEN_GATEWAY_DIR = (
    Path(__file__).resolve().parents[3] / "backend" / "tests" / "golden" / "gateway"
)


def _page_b64(width: int = 80, height: int = 80) -> str:
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    for y in range(6, height - 4, 8):
        draw.line([(4, y), (width - 4, y)], fill=(30, 30, 30), width=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _cell(row: int, col: int, row_span: int = 1, col_span: int = 1, text: str = ""):
    return {
        "row_idx": row,
        "col_idx": col,
        "row_span": row_span,
        "col_span": col_span,
        "text": text or f"r{row}c{col}",
        "is_header": row == 0,
    }


def _parse_pruned_page(pruned: dict) -> list[object]:
    parser = DocumentParser()
    parser.pages = [_page_b64()]
    parser.orientation_corrector.correct_page = lambda b64: (b64, 0.0, 0.0)
    body = {"result": {"layoutParsingResults": [{"prunedResult": pruned}]}}

    def post(url, **kwargs):
        resp = mock.Mock()
        resp.status_code = 200
        resp.headers = {
            "X-Yarrow-Model-Name": "M1",
            "X-Yarrow-Model-Version": "1.0",
        }
        resp.json.return_value = body
        resp.raise_for_status.return_value = None
        return resp

    with mock.patch("app.pipeline.document_parser.requests.post", post):
        doc = Document(id=uuid4())
        return parser.parse_single_page(doc, 0)


class TestSanitizeBox:
    @pytest.mark.parametrize(
        "raw",
        [
            None,
            [],
            [1, 2, 3],
            [1, 2, 3, 4, 5],
            [1, None, 3, 4],
            [True, 0, 10, 10],
            [10, 10, 10, 20],
            [10, 10, 5, 20],
            [0, 0, 0, 0],
            [0, 0, float("nan"), 10],
            [0, 0, float("inf"), 10],
        ],
    )
    def test_rejects_invalid_or_degenerate_boxes(self, raw):
        assert sanitize_box(raw) is None

    def test_accepts_positive_numeric_box(self):
        assert sanitize_box([1, 2.5, 10, 20.5]) == (1.0, 2.5, 10.0, 20.5)


class TestResolveTableGeometry:
    def test_pairs_score_sorted_boxes_to_correct_spatial_cells(self):
        """RT-DETR emits boxes in detection-score order, not row-major HTML order."""
        cells = [_cell(0, 0, text="Region"), _cell(0, 1, text="Value"), _cell(1, 0, text="East"), _cell(1, 1, text="1200")]
        # Scrambled column-major / score-sorted order with non-uniform column widths
        scrambled_boxes = [
            [10.0, 10.0, 110.0, 50.0],   # (0, 0)
            [10.0, 50.0, 110.0, 130.0],  # (1, 0) - taller row
            [110.0, 10.0, 410.0, 50.0],  # (0, 1) - wider col
            [110.0, 50.0, 410.0, 130.0], # (1, 1)
        ]

        _, pairs = resolve_table_geometry(
            cells=cells,
            cell_boxes=scrambled_boxes,
            table_box=(10.0, 10.0, 410.0, 130.0),
            row_count=2,
            col_count=2,
        )
        by_pos = {(c["row_idx"], c["col_idx"]): box for c, box in pairs}
        assert by_pos[(0, 0)] == (10.0, 10.0, 110.0, 50.0)
        assert by_pos[(0, 1)] == (110.0, 10.0, 410.0, 50.0)
        assert by_pos[(1, 0)] == (10.0, 50.0, 110.0, 130.0)
        assert by_pos[(1, 1)] == (110.0, 50.0, 410.0, 130.0)

    def test_fills_missing_cells_using_detected_non_uniform_edges(self):
        """Missing a cell keeps exact detected geometry for others and derives accurate box for the gap."""
        cells = [_cell(r, c) for r in range(3) for c in range(3)]
        # Non-uniform cols: [0, 50, 250, 350], non-uniform rows: [0, 30, 110, 150]
        x_edges = [0.0, 50.0, 250.0, 350.0]
        y_edges = [0.0, 30.0, 110.0, 150.0]
        all_boxes = [
            (x_edges[c], y_edges[r], x_edges[c + 1], y_edges[r + 1])
            for r in range(3)
            for c in range(3)
        ]
        # Drop cell (1, 1) and (2, 0) and shuffle order
        partial_boxes = [all_boxes[8], all_boxes[0], all_boxes[5], all_boxes[2], all_boxes[3], all_boxes[1], all_boxes[7]]

        _, pairs = resolve_table_geometry(
            cells=cells,
            cell_boxes=partial_boxes,
            table_box=(0.0, 0.0, 350.0, 150.0),
            row_count=3,
            col_count=3,
        )
        by_pos = {(c["row_idx"], c["col_idx"]): box for c, box in pairs}
        assert by_pos[(1, 1)] == pytest.approx((50.0, 30.0, 250.0, 110.0))
        assert by_pos[(2, 0)] == pytest.approx((0.0, 110.0, 50.0, 150.0))
        assert by_pos[(0, 0)] == (0.0, 0.0, 50.0, 30.0)
        assert by_pos[(2, 2)] == (250.0, 110.0, 350.0, 150.0)

    def test_handles_spanned_cells_correctly(self):
        cells = [
            _cell(0, 0, row_span=1, col_span=2, text="Title"),
            _cell(1, 0, row_span=2, col_span=1, text="Group"),
            _cell(1, 1, row_span=1, col_span=1, text="A"),
            _cell(2, 1, row_span=1, col_span=1, text="B"),
        ]
        detected = [
            [120.0, 100.0, 300.0, 160.0], # (2, 1)
            [0.0, 0.0, 300.0, 40.0],      # (0, 0) colspan=2
            [120.0, 40.0, 300.0, 100.0],  # (1, 1)
            [0.0, 40.0, 120.0, 160.0],    # (1, 0) rowspan=2
        ]

        _, pairs = resolve_table_geometry(
            cells=cells,
            cell_boxes=detected,
            table_box=(0.0, 0.0, 300.0, 160.0),
            row_count=3,
            col_count=2,
        )
        by_text = {c["text"]: box for c, box in pairs}
        assert by_text["Title"] == (0.0, 0.0, 300.0, 40.0)
        assert by_text["Group"] == (0.0, 40.0, 120.0, 160.0)
        assert by_text["A"] == (120.0, 40.0, 300.0, 100.0)
        assert by_text["B"] == (120.0, 100.0, 300.0, 160.0)

    def test_recovers_missing_bottom_row_with_table_bbox(self):
        cells = [_cell(0, 0), _cell(0, 1), _cell(1, 0), _cell(1, 1)]
        # Only top row detected, non-uniform columns [10, 60, 160], row 0 ends at 50
        detected = [
            [10.0, 10.0, 60.0, 50.0],
            [60.0, 10.0, 160.0, 50.0],
        ]
        _, pairs = resolve_table_geometry(
            cells=cells,
            cell_boxes=detected,
            table_box=(10.0, 10.0, 160.0, 110.0),
            row_count=2,
            col_count=2,
        )
        by_pos = {(c["row_idx"], c["col_idx"]): box for c, box in pairs}
        assert by_pos[(0, 0)] == (10.0, 10.0, 60.0, 50.0)
        assert by_pos[(0, 1)] == (60.0, 10.0, 160.0, 50.0)
        assert by_pos[(1, 0)] == pytest.approx((10.0, 50.0, 60.0, 110.0))
        assert by_pos[(1, 1)] == pytest.approx((60.0, 50.0, 160.0, 110.0))

    def test_prunes_spurious_extra_edge(self):
        cells = [_cell(r, c) for r in range(2) for c in range(2)]
        detected = [
            [0.0, 0.0, 100.0, 50.0],
            [100.0, 0.0, 300.0, 50.0],
            [0.0, 50.0, 100.0, 120.0],
            [100.0, 50.0, 300.0, 120.0],
            # Extra narrow sliver box creating a spurious x-edge at 112
            [100.0, 50.0, 112.0, 120.0],
        ]
        _, pairs = resolve_table_geometry(
            cells=cells,
            cell_boxes=detected,
            table_box=(0.0, 0.0, 300.0, 120.0),
            row_count=2,
            col_count=2,
        )
        by_pos = {(c["row_idx"], c["col_idx"]): box for c, box in pairs}
        assert by_pos[(0, 0)] == (0.0, 0.0, 100.0, 50.0)
        assert by_pos[(0, 1)] == (100.0, 0.0, 300.0, 50.0)
        assert by_pos[(1, 0)] == (0.0, 50.0, 100.0, 120.0)
        assert by_pos[(1, 1)] == (100.0, 50.0, 300.0, 120.0)

    def test_uses_ocr_text_bands_when_cell_boxes_absent(self):
        cells = [_cell(0, 0), _cell(0, 1), _cell(1, 0), _cell(1, 1)]
        # Two narrow left-col words and two wide right-col words; row 1 much taller than row 0
        ocr_boxes = [
            (20.0, 15.0, 70.0, 35.0),
            (150.0, 15.0, 360.0, 35.0),
            (20.0, 90.0, 75.0, 115.0),
            (155.0, 90.0, 380.0, 115.0),
        ]
        _, pairs = resolve_table_geometry(
            cells=cells,
            cell_boxes=[],
            table_box=(0.0, 0.0, 400.0, 140.0),
            row_count=2,
            col_count=2,
            page_ocr_boxes=ocr_boxes,
        )
        by_pos = {(c["row_idx"], c["col_idx"]): box for c, box in pairs}
        # Column split midpoint between 75 and 150 = 112.5 (not uniform 200)
        assert by_pos[(0, 0)][2] == pytest.approx(112.5)
        assert by_pos[(0, 1)][0] == pytest.approx(112.5)
        # Row split midpoint between 35 and 90 = 62.5 (not uniform 70)
        assert by_pos[(0, 0)][3] == pytest.approx(62.5)
        assert by_pos[(1, 0)][1] == pytest.approx(62.5)

    def test_missing_table_bbox_never_emits_zero_placeholder(self):
        cells = [_cell(0, 0), _cell(0, 1), _cell(1, 0), _cell(1, 1)]

        # 1. Derive from cell_boxes when table_box is None
        derived, pairs = resolve_table_geometry(
            cells=cells,
            cell_boxes=[[10.0, 20.0, 60.0, 50.0], [60.0, 20.0, 150.0, 50.0]],
            table_box=None,
            row_count=2,
            col_count=2,
        )
        assert derived == (10.0, 20.0, 150.0, 50.0)
        for _c, box in pairs:
            assert box[2] > box[0] and box[3] > box[1]

        # 2. Derive from table_ocr_boxes when both table_box and cell_boxes are absent
        derived_ocr, pairs_ocr = resolve_table_geometry(
            cells=cells,
            cell_boxes=[],
            table_box=None,
            row_count=2,
            col_count=2,
            table_ocr_boxes=[(20.0, 30.0, 80.0, 50.0), (140.0, 90.0, 220.0, 110.0)],
        )
        assert derived_ocr == (20.0, 30.0, 220.0, 110.0)
        for _c, box in pairs_ocr:
            assert box[2] > box[0] and box[3] > box[1]

        # 3. Fall back to page_size when all table geometry is absent
        _, pairs_page = resolve_table_geometry(
            cells=cells,
            cell_boxes=[],
            table_box=None,
            row_count=2,
            col_count=2,
            page_size=(800.0, 1000.0),
        )
        by_pos = {(c["row_idx"], c["col_idx"]): box for c, box in pairs_page}
        assert by_pos[(0, 0)] == (0.0, 0.0, 400.0, 500.0)
        assert by_pos[(1, 1)] == (400.0, 500.0, 800.0, 1000.0)

        # 4. Even without page_size, still positive non-zero boxes
        _, pairs_unit = resolve_table_geometry(
            cells=cells,
            cell_boxes=[],
            table_box=None,
            row_count=2,
            col_count=2,
        )
        for _c, box in pairs_unit:
            assert box[2] > box[0] and box[3] > box[1]


class TestGoldenGatewayTables:
    @pytest.mark.parametrize(
        "fixture_name",
        [
            "one_page.pdf-p1.json",
            "digit_page.png.json",
            "sample_multipage_table.pdf-p1.json",
            "single_page.jpg.json",
        ],
    )
    def test_real_gateway_tables_have_ordered_non_empty_cell_boxes(self, fixture_name):
        golden = json.loads((GOLDEN_GATEWAY_DIR / fixture_name).read_text())
        expected = golden["expected"]
        pruned = {
            "width": expected["width"],
            "height": expected["height"],
            "parsing_res_list": expected["blocks"],
            "table_res_list": expected["table_res_list"],
            "overall_ocr_res": golden.get("recorded_structure", {}).get(
                "overall_ocr_res", {}
            ),
        }

        objects = _parse_pruned_page(pruned)
        cells = [obj for obj in objects if isinstance(obj, TableCell)]
        assert len(cells) > 0

        # Every cell must have a strictly positive bounding box inside the page
        for cell in cells:
            assert cell.x1 > cell.x0
            assert cell.y1 > cell.y0
            assert 0 <= cell.x0 < expected["width"]
            assert 0 <= cell.y0 < expected["height"]

        # Cells in the same row increase left-to-right; cells in the same col increase top-to-bottom
        by_row: dict[int, list[TableCell]] = {}
        by_col: dict[int, list[TableCell]] = {}
        for cell in cells:
            by_row.setdefault(cell.row_idx, []).append(cell)
            by_col.setdefault(cell.col_idx, []).append(cell)

        for row_cells in by_row.values():
            ordered = sorted(row_cells, key=lambda c: c.col_idx)
            for prev_c, next_c in itertools.pairwise(ordered):
                assert prev_c.x0 < next_c.x0

        for col_cells in by_col.values():
            ordered = sorted(col_cells, key=lambda c: c.row_idx)
            for prev_c, next_c in itertools.pairwise(ordered):
                assert prev_c.y0 < next_c.y0


class TestDocumentParserIntegration:
    def test_missing_table_block_bbox_populates_region_and_cells(self):
        html = (
            "<table><tr><th>Item</th><th>Qty</th></tr>"
            "<tr><td>Pen</td><td>4</td></tr></table>"
        )
        pruned = {
            "width": 400,
            "height": 600,
            "parsing_res_list": [
                {
                    "block_label": "table",
                    "block_bbox": None,
                    "block_content": html,
                    "block_order": 0,
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [
                        [200.0, 140.0, 350.0, 200.0],
                        [50.0, 100.0, 200.0, 140.0],
                        [200.0, 100.0, 350.0, 140.0],
                        [50.0, 140.0, 200.0, 200.0],
                    ]
                }
            ],
        }

        objects = _parse_pruned_page(pruned)
        region = next(obj for obj in objects if isinstance(obj, Region))
        cells = [obj for obj in objects if isinstance(obj, TableCell)]

        assert (region.x0, region.y0, region.x1, region.y1) == (50.0, 100.0, 350.0, 200.0)
        by_text = {c.text_content: (c.x0, c.y0, c.x1, c.y1) for c in cells}
        assert by_text["Item"] == (50.0, 100.0, 200.0, 140.0)
        assert by_text["Qty"] == (200.0, 100.0, 350.0, 140.0)
        assert by_text["Pen"] == (50.0, 140.0, 200.0, 200.0)
        assert by_text["4"] == (200.0, 140.0, 350.0, 200.0)

    def test_multipage_stitched_table_keeps_per_page_cell_geometry(
        self, sessions, seed
    ):
        from yarrow_db.utils.table_utils import merge_consecutive_tables

        doc, _job = seed(page_count=2, status="processing")

        page1_html = "<table><tr><th>ColA</th><th>ColB</th></tr><tr><td>P1R1</td><td>10</td></tr></table>"
        page2_html = "<table><tr><td>P2R0</td><td>20</td></tr><tr><td>P2R1</td><td>30</td></tr></table>"
        pruned_pages = [
            {
                "width": 500,
                "height": 700,
                "parsing_res_list": [
                    {
                        "block_label": "table",
                        "block_bbox": [20, 400, 480, 660],
                        "block_content": page1_html,
                        "block_order": 0,
                    }
                ],
                "table_res_list": [
                    {
                        "cell_box_list": [
                            [200, 520, 480, 660],
                            [20, 400, 200, 520],
                            [20, 520, 200, 660],
                            [200, 400, 480, 520],
                        ]
                    }
                ],
            },
            {
                "width": 500,
                "height": 700,
                "parsing_res_list": [
                    {
                        "block_label": "table",
                        "block_bbox": [20, 40, 480, 260],
                        "block_content": page2_html,
                        "block_order": 0,
                    }
                ],
                "table_res_list": [
                    {
                        "cell_box_list": [
                            [200, 150, 480, 260],
                            [20, 40, 200, 150],
                            [200, 40, 480, 150],
                            [20, 150, 200, 260],
                        ]
                    }
                ],
            },
        ]

        parser = DocumentParser()
        parser.pages = [_page_b64(), _page_b64()]
        parser.orientation_corrector.correct_page = lambda b64: (b64, 0.0, 0.0)
        with sessions() as session:
            for page_idx, pruned in enumerate(pruned_pages):
                body = {"result": {"layoutParsingResults": [{"prunedResult": pruned}]}}

                def post(url, _body=body, **kwargs):
                    resp = mock.Mock()
                    resp.status_code = 200
                    resp.headers = {
                        "X-Yarrow-Model-Name": "M1",
                        "X-Yarrow-Model-Version": "1.0",
                    }
                    resp.json.return_value = _body
                    resp.raise_for_status.return_value = None
                    return resp

                with mock.patch("app.pipeline.document_parser.requests.post", post):
                    objs = parser.parse_single_page(doc, page_idx)
                session.add_all(objs)
                session.flush()

            merge_consecutive_tables(session, doc.id)
            session.flush()

            tables = session.query(Table).filter(Table.document_id == doc.id).all()
            region_tables = (
                session.query(RegionTable)
                .filter(RegionTable.table_id == tables[0].id)
                .order_by(RegionTable.reading_order)
                .all()
            )
            cells = session.query(TableCell).all()

            assert len(tables) == 1
            assert tables[0].is_stitched is True
            assert len(region_tables) == 2
            by_text = {c.text_content: c for c in cells}
            assert (
                by_text["ColA"].x0,
                by_text["ColA"].y0,
                by_text["ColA"].x1,
                by_text["ColA"].y1,
            ) == (20.0, 400.0, 200.0, 520.0)
            assert (
                by_text["P2R1"].x0,
                by_text["P2R1"].y0,
                by_text["P2R1"].x1,
                by_text["P2R1"].y1,
            ) == (20.0, 150.0, 200.0, 260.0)
            assert (
                by_text["30"].x0,
                by_text["30"].y0,
                by_text["30"].x1,
                by_text["30"].y1,
            ) == (200.0, 150.0, 480.0, 260.0)


class TestTableCellGeometryProperties:
    @given(
        rows=st.integers(min_value=1, max_value=6),
        cols=st.integers(min_value=1, max_value=6),
        has_table_box=st.booleans(),
        drop_count=st.integers(min_value=0, max_value=4),
    )
    @settings(
        max_examples=40,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow],
    )
    def test_every_cell_gets_positive_ordered_box(
        self, rows: int, cols: int, has_table_box: bool, drop_count: int
    ):
        cells = [_cell(r, c) for r in range(rows) for c in range(cols)]
        x_edges = [10.0 + sum(30 + (i % 3) * 20 for i in range(c)) for c in range(cols + 1)]
        y_edges = [20.0 + sum(20 + (i % 2) * 15 for i in range(r)) for r in range(rows + 1)]
        boxes = [
            (x_edges[c], y_edges[r], x_edges[c + 1], y_edges[r + 1])
            for r in range(rows)
            for c in range(cols)
        ]
        # Reverse order to ensure score-sorting invariance and optionally drop some boxes
        kept = list(reversed(boxes))[drop_count:]
        table_box = (x_edges[0], y_edges[0], x_edges[-1], y_edges[-1]) if has_table_box else None

        _, pairs = resolve_table_geometry(
            cells=cells,
            cell_boxes=kept,
            table_box=table_box,
            row_count=rows,
            col_count=cols,
            page_size=(1000.0, 1000.0),
        )
        assert len(pairs) == rows * cols
        for _cell_dict, box in pairs:
            assert box[2] > box[0]
            assert box[3] > box[1]
