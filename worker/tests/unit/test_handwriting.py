import base64
import json
import os

import cv2
import numpy as np
import pytest

from app.pipeline.document_parser import DocumentParser
from app.pipeline.handwriting import axis_energy, handwritten_lines
from app.pipeline.quality_checker import QualityChecker

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_DOCS_DIR = os.path.join(HERE, "..", "integration", "test_docs")
HANDWRITING = "Page contains handwriting"

# Text-line polygons the OCR cluster detected on each page, keyed "file#page".
with open(os.path.join(TEST_DOCS_DIR, "handwriting_text_lines.json")) as handle:
    TEXT_LINES: dict[str, list] = json.load(handle)


def _page_images(filename: str) -> list[bytes]:
    """The page rasters the pipeline would OCR for a test document."""
    with open(os.path.join(TEST_DOCS_DIR, filename), "rb") as handle:
        data = handle.read()
    parser = DocumentParser()
    parser.load_file(data)
    return [base64.b64decode(page) for page in parser.pages]


def _warnings(filename: str, page_number: int) -> list[str]:
    image = _page_images(filename)[page_number - 1]
    polygons = TEXT_LINES[f"{filename}#{page_number}"]
    return QualityChecker().check_quality(
        image, {"overall_ocr_res": {"rec_polys": polygons}}
    )


@pytest.mark.parametrize(
    "filename", ["handwriting_letter.jpg", "handwriting_mixed.jpg"]
)
def test_handwritten_page_is_flagged(filename):
    assert HANDWRITING in _warnings(filename, 1)


@pytest.mark.parametrize(
    "filename", ["scan_normal.png", "scan_blurry.png", "scan_dark.png"]
)
def test_printed_scan_is_not_flagged(filename):
    assert HANDWRITING not in _warnings(filename, 1)


def test_only_handwritten_pages_of_a_document_are_flagged():
    flagged = [
        page_number
        for page_number in range(1, 5)
        if HANDWRITING in _warnings("handwriting_multipage.pdf", page_number)
    ]
    assert flagged == [2, 4]


def test_printed_letterhead_lines_are_not_counted_as_handwriting():
    image = _page_images("handwriting_mixed.jpg")[0]
    gray = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_GRAYSCALE)
    handwritten, total = handwritten_lines(
        gray, TEXT_LINES["handwriting_mixed.jpg#1"]
    )
    assert 0 < handwritten < total


def test_page_without_text_lines_is_not_flagged():
    blank = cv2.imencode(".png", np.full((800, 600, 3), 255, np.uint8))[1].tobytes()
    warnings = QualityChecker().check_quality(blank, {"overall_ocr_res": {}})
    assert HANDWRITING not in warnings


def test_axis_energy_is_high_for_upright_strokes_and_low_for_curves():
    upright = np.zeros((48, 400), np.uint8)
    for x in range(10, 390, 20):
        upright[8:40, x : x + 4] = 1

    curved = np.zeros((48, 400), np.uint8)
    for x in range(20, 380, 30):
        cv2.ellipse(curved, (x, 24), (12, 16), 35, 0, 300, 1, 3)

    assert axis_energy(upright) > 0.5
    assert axis_energy(curved) < 0.3
