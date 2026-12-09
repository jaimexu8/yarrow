import asyncio
import base64
import binascii
import io
import logging
import uuid
from collections.abc import Callable, Iterator
from html.parser import HTMLParser
from typing import Any, ClassVar, Literal, NamedTuple

import filetype
import requests
from PIL import Image, UnidentifiedImageError
from yarrow_db.models import (
    Base,
    Document,
    Page,
    Region,
    RegionTable,
    RegionText,
    Table,
    TableCell,
    Warning,
)
from yarrow_db.models.region import RegionImage

from app.core.config import settings
from app.pipeline.file_loaders.file_loader import FileLoader
from app.pipeline.file_loaders.gif_loader import GIFLoader
from app.pipeline.file_loaders.jpeg_loader import JPEGLoader
from app.pipeline.file_loaders.jpg_loader import JPGLoader
from app.pipeline.file_loaders.pdf_loader import PDFLoader
from app.pipeline.file_loaders.png_loader import PNGLoader
from app.pipeline.orientation import OrientationCorrector
from app.pipeline.quality_checker import QualityChecker
from app.pipeline.reading_order import order_blocks
from app.pipeline.table_cell_boxes import resolve_table_geometry, sanitize_box
from app.pipeline.text_layer import Word, fill_pruned

logger = logging.getLogger(__name__)

JsonDict = dict[str, Any]
PageEvent = Literal["started", "completed", "failed"]
PageEventCallback = Callable[[int, PageEvent], None]


class PageError(NamedTuple):
    code: str
    message: str
    # The exception that produced this error, kept so the task can classify
    # it as retriable or permanent (the stored code alone cannot tell a
    # gateway 500 from a 4xx). None for errors built without a raw exception.
    raw: BaseException | None = None


UNAVAILABLE_HTTP_STATUSES = {502, 503, 504}


def page_error_code(error: BaseException) -> str:
    if isinstance(error, requests.Timeout):
        return "inference_timeout"
    if isinstance(error, requests.ConnectionError):
        return "inference_unavailable"
    if isinstance(error, requests.HTTPError):
        status = getattr(error.response, "status_code", None)
        return (
            "inference_unavailable"
            if status in UNAVAILABLE_HTTP_STATUSES
            else "inference_error"
        )
    if isinstance(error, (UnidentifiedImageError, binascii.Error)):
        return "invalid_page_image"
    return "unknown"


Box = tuple[float, float, float, float]
BlockWithTable = tuple[JsonDict, JsonDict | None]
CellBBoxPair = tuple[JsonDict, Box | None]


class ModelInfo(NamedTuple):
    name: str
    version: str


LAYOUT_SCORE_IOU_THRESHOLD = 0.5

TABLE_LABELS = {"table"}
TABLE_TITLE_LABELS = {"table_title", "table_caption"}
IMAGE_LABELS = {"image", "figure", "chart", "seal"}
CAPTION_LABELS = {"figure_title"}

REGION_TYPE_MAP = {
    "title": "header",
    "text": "paragraph",
    "figure": "figure",
    "table": "table",
    "header": "header",
}

# OCR often emits empty footer/number boxes; those stay paragraphs. When they
# carry text, store the specific type so US-88 can mark repeated ones.
ARTIFACT_TYPE_ON_TEXT = {
    "footer": "footer",
    "number": "page_number",
    "page_number": "page_number",
}
PRESERVE_TYPE_ON_TEXT = frozenset({"header", *ARTIFACT_TYPE_ON_TEXT})


def iou(a: Box, b: Box) -> float:
    """Compute the Intersection over Union (IoU) of two bounding boxes.

    Each bounding box is represented as a sequence of four floats:
    (x0, y0, x1, y1).

    Returns a float in [0, 1] representing the IoU.
    """
    inter_w = min(a[2], b[2]) - max(a[0], b[0])
    inter_h = min(a[3], b[3]) - max(a[1], b[1])
    if inter_w <= 0 or inter_h <= 0:
        return 0.0
    inter = inter_w * inter_h
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _positive_int(value: str | None) -> int:
    """Cap the value at a minimum of 1"""
    try:
        return max(1, int(str(value)))
    except (TypeError, ValueError):
        return 1


class _TableHtmlParser(HTMLParser):
    """Walks table HTML into TableCellSpecs."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cells: list[JsonDict] = []
        self._occupied: set[tuple[int, int]] = set()
        self._row = -1
        self._col = 0
        self._current_cell_data: JsonDict | None = None
        self._depth = 0

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        if tag == "tr":
            self._row += 1
            self._col = 0
            return

        if tag not in ("td", "th"):
            if self._current_cell_data is not None:
                # There is a nested html object in the current cell, increment depth
                self._depth += 1
            return

        # Extract tag attributes for the cell
        attr: dict[str, str | None] = dict(attrs)
        row_span = _positive_int(attr.get("rowspan"))
        col_span = _positive_int(attr.get("colspan"))

        self._row = max(self._row, 0)

        # Find the next unoccupied position in the current row.
        while (self._row, self._col) in self._occupied:
            self._col += 1

        # Mark all positions covered by this cell as occupied.
        for row in range(self._row, self._row + row_span):
            for col in range(self._col, self._col + col_span):
                self._occupied.add((row, col))

        self._current_cell_data = {
            "row_idx": self._row,
            "col_idx": self._col,
            "row_span": row_span,
            "col_span": col_span,
            "text": "",
            "is_header": tag == "th",
        }

        self._col += col_span

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"}:
            self._close_cell()
        elif self._current_cell_data is not None and self._depth > 0:
            # Nested object closed, decrementing depth
            self._depth -= 1

    def handle_data(self, data: str) -> None:
        if self._current_cell_data is not None:
            self._current_cell_data["text"] += data

    def close(self) -> None:
        # tolerate an unclosed trailing cell
        super().close()
        self._close_cell()

    def _close_cell(self) -> None:
        if self._current_cell_data is None:
            return
        self._current_cell_data["text"] = " ".join(
            self._current_cell_data["text"].split()
        )
        self.cells.append(self._current_cell_data)
        self._current_cell_data = None
        self._depth = 0


class DocumentParser:
    FILE_EXTENSION_TO_LOADER: ClassVar[dict[str, FileLoader]] = {
        "png": PNGLoader(),
        "jpg": JPGLoader(),
        "jpeg": JPEGLoader(),
        "gif": GIFLoader(),
        "pdf": PDFLoader(),
    }

    def __init__(self, on_page_event: PageEventCallback | None = None) -> None:
        self.on_page_event = on_page_event
        self.pages: list[str] = []
        self.parsed_result: list[JsonDict] = []
        self.page_errors: dict[int, PageError] = {}

        # Words extracted from a PDF's own text layer, in raster pixel
        # coordinates. Empty means the gateway recognizes the text itself.
        self.text_layer_words: list[Word] = []
        # Detected document language (ISO 639-1). Sent to the gateway so it
        # can pick the OCR route for that language.
        self.language: str | None = None

        # PNG crops of the figure regions built by to_model_objects, by the
        # storage key their RegionImage points at. The caller uploads them.
        self.figure_images: dict[str, bytes] = {}

        # Corrected page images (upright) by storage key, built by
        # correct_orientations for pages that were rotated, or by
        # parse_single_page for a page it rotated itself. The caller
        # uploads them, mirroring figure_images.
        self.page_images: dict[str, bytes] = {}
        # Content rotation (degrees) applied to correct each page, keyed by
        # 0-based page index. Only present for pages that were actually rotated.
        self.page_orientations: dict[int, float] = {}
        # User-chosen rotation override (degrees CW from the original page)
        # keyed by 0-based page index. Set by apply_manual_rotations; a page
        # with an override is rotated by it and skipped by auto-detection.
        self.manual_rotations: dict[int, int] = {}

        self.quality_checker = QualityChecker()
        self.orientation_corrector = OrientationCorrector()
        self.page_models: dict[int, ModelInfo] = {}

    @property
    def failed_page_numbers(self) -> list[int]:
        """1-based page numbers that produced no result."""
        return sorted(index + 1 for index in self.page_errors)

    def detect_extension(self, file_data: bytes) -> str | None:
        kind = filetype.guess(file_data)
        return None if kind is None else kind.extension

    def _loader_for(self, file_data: bytes) -> FileLoader:
        file_extension = self.detect_extension(file_data)

        loader = (
            self.FILE_EXTENSION_TO_LOADER.get(file_extension)
            if file_extension is not None
            else None
        )
        if loader is None:
            raise ValueError(f"No loader found for file extension: {file_extension}")
        return loader

    def load_file(self, file_data: bytes, password: str | None = None) -> None:
        self.pages = self._loader_for(file_data).process_file(
            file_data, password=password
        )

    def count_pages(self, file_data: bytes, password: str | None = None) -> int:
        return self._loader_for(file_data).count_pages(file_data, password=password)

    def load_pages(
        self,
        file_data: bytes,
        page_numbers: list[int],
        password: str | None = None,
    ) -> None:
        self.pages = self._loader_for(file_data).process_pages(
            file_data, page_numbers, password=password
        )

    def correct_orientations(self, pages_to_process: tuple[int] | None = None) -> None:
        """Detect and fix the rotation of every page, in place.

        Each page is classified and corrected independently, so a document
        with mixed orientations is handled page by page. The corrected base64
        replaces the page, so OCR, the quality check and the figure crops all
        read the upright image. A page left unchanged is not recorded in
        page_orientations, so it is not warned about and not re-stored.

        pages_to_process, when given, limits detection to the pages in this
        run  pages outside it are left untouched. None means the whole document.
        """
        self.page_orientations = {}
        for index, page_b64 in enumerate(self.pages):
            if index in self.manual_rotations:
                # The user set the orientation; auto-detection stays out.
                continue
            if pages_to_process is not None and index + 1 not in pages_to_process:
                # Out of scope for this run: the page's stored upright image (if
                # any) and its rows persist across partial runs, so detection
                # would be wasted work.
                continue
            corrected, angle, confidence = self.orientation_corrector.correct_page(
                page_b64
            )
            if angle != 0.0:
                self.pages[index] = corrected
                self.page_orientations[index] = angle
                logger.info(
                    f"Page {index + 1} auto-rotated by {angle:.1f}° (confidence {confidence:.2f})"
                )

    def apply_manual_rotations(self, rotations: dict[int, int]) -> None:
        """Rotate pages the user has manually turned, by 0-based page index."""
        reencode = OrientationCorrector._reencode
        for index, degrees in rotations.items():
            if not 0 <= index < len(self.pages):
                continue
            degrees = degrees % 360
            if degrees:
                img = Image.open(io.BytesIO(base64.b64decode(self.pages[index])))
                # PIL rotates counter-clockwise, so the override is applied CW.
                self.pages[index] = reencode(
                    img.rotate(-degrees, expand=True, fillcolor=(255, 255, 255))
                )
                logger.info(f"Page {index + 1} manually rotated by {degrees}°")
            self.manual_rotations[index] = degrees

    def process_page(
        self,
        page_data: str,
        page_index: int,
        structure_only: bool = False,
        language: str | None = None,
    ) -> JsonDict:
        headers = {"Content-Type": "application/json"}
        if structure_only:
            headers["X-Yarrow-Structure-Only"] = "true"
        if language:
            headers["X-Yarrow-Language"] = language
        if settings.MODAL_KEY and settings.MODAL_SECRET:
            headers["Modal-Key"] = settings.MODAL_KEY
            headers["Modal-Secret"] = settings.MODAL_SECRET
            headers["Authorization"] = (
                f"Bearer {settings.MODAL_KEY}.{settings.MODAL_SECRET}"
            )
        elif settings.INFERENCE_API_KEY:
            headers["Authorization"] = f"Bearer {settings.INFERENCE_API_KEY}"

        response = requests.post(
            settings.INFERENCE_SERVICE_URL,
            json={"file": page_data, "fileType": 1},
            headers=headers,
            timeout=settings.INFERENCE_TIMEOUT_SECONDS,
        )

        response.raise_for_status()
        body = response.json()
        self.page_models[page_index] = ModelInfo(
            response.headers.get("X-Yarrow-Model-Name")
            or settings.INFERENCE_MODEL_NAME,
            response.headers.get("X-Yarrow-Model-Version")
            or settings.INFERENCE_MODEL_VERSION,
        )
        return body

    def _emit_page_event(self, page_number: int, event: PageEvent) -> None:
        if self.on_page_event is None:
            return
        try:
            self.on_page_event(page_number, event)
        except Exception:
            logger.exception(f"Could not record page {page_number} as {event}")

    def _process_page_isolated(
        self,
        page_index: int,
        page_data: str,
        structure_only: bool = False,
        language: str | None = None,
    ) -> JsonDict:
        page_number = page_index + 1
        self._emit_page_event(page_number, "started")

        try:
            kwargs = {}
            if structure_only:
                kwargs["structure_only"] = True
            if language:
                kwargs["language"] = language
            result = self.process_page(page_data, page_index, **kwargs)
        except Exception as error:
            error_message = f"{type(error).__name__}: {error}"
            logger.error(f"Page {page_number} processing failed: ({error_message})")
            self.page_errors[page_index] = PageError(
                page_error_code(error), error_message, raw=error
            )
            self._emit_page_event(page_number, "failed")
            return {}

        self._emit_page_event(page_number, "completed")
        return result

    async def process_async(self, page_to_process: tuple | None = None) -> None:
        self.page_errors = {}
        self.page_models = {}

        # Creates processing tasks for each page that needs to be processed
        tasks = [
            asyncio.to_thread(self._process_page_isolated, index, page)
            for index, page in enumerate(self.pages)
            if page_to_process is None or index + 1 in page_to_process
        ]
        results = list(await asyncio.gather(*tasks))

        if page_to_process is None:
            # Assumed that all pages are being processed
            self.parsed_result = results
        else:
            if len(self.parsed_result) != len(self.pages):
                # Initialize the parsed_result list with empty dictionaries for all pages
                self.parsed_result = [{} for _ in range(len(self.pages))]

            # Selectively updating the parsed results for the specified pages
            for i, result in zip(page_to_process, results):
                self.parsed_result[i - 1] = result

    def process_sync(self, page_to_process: tuple | None = None) -> None:
        asyncio.run(self.process_async(page_to_process))

    def get_pruned_result(self) -> list[JsonDict]:
        pruned_results = []
        for response in self.parsed_result:
            if not response:
                # Page processing failed, no result to prune.
                pruned_results.append({})
                continue
            pruned_results.append(
                response.get("result", {})
                .get("layoutParsingResults", {})[0]
                .get("prunedResult")
            )
        return pruned_results

    def get_markdown(self) -> list[str]:
        markdown: list[str] = []
        for response in self.parsed_result:
            markdown.extend(
                (item.get("markdown") or {}).get("text", "")
                for item in self._result_items(response)
            )
        return markdown

    def _consecutive_parts(self, part_prev, part_curr):
        """Is part the continuation of previous across a page break?

        Checks if part and previous are in consecutive pages and have
        the same number of columns
        """
        return (
            part_curr["page_index"] == part_prev["page_index"] + 1
            and part_prev["region_reading_order"]
            == part_prev["page_total_reading_order"] - 1
            and part_curr["region_reading_order"] == 0
            and part_curr["col_count"] > 0
            and part_curr["col_count"] == part_prev["col_count"]
        )

    def _group_region_tables(self, region_table_data, merge_consecutive_tables):
        groups: list[list[JsonDict]] = []

        for part in region_table_data:
            if (
                merge_consecutive_tables
                and groups
                and self._consecutive_parts(groups[-1][-1], part)
            ):
                groups[-1].append(part)
            else:
                groups.append([part])

        return groups

    def _get_cell_bbox_pair(
        self,
        cells: list[JsonDict],
        cell_boxes: list[Box | None],
        table_box: Box | None,
        row_count: int,
        col_count: int,
        *,
        table_ocr_boxes: list[Box] = (),
        page_ocr_boxes: list[Box] = (),
        page_size: tuple[float | None, float | None] | None = None,
    ) -> Iterator[CellBBoxPair]:
        """Pair every cell with its resolved bounding box."""
        _, pairs = resolve_table_geometry(
            cells=cells,
            cell_boxes=cell_boxes,
            table_box=table_box,
            row_count=row_count,
            col_count=col_count,
            table_ocr_boxes=table_ocr_boxes,
            page_ocr_boxes=page_ocr_boxes,
            page_size=page_size,
        )
        yield from pairs

    def _build_table(
        self,
        document: Document,
        group: list[JsonDict],
    ) -> tuple[list[Table], list[RegionTable], list[TableCell]]:
        tables: list[Table] = []
        region_tables: list[RegionTable] = []
        table_cells: list[TableCell] = []
        title = None

        for part in group:
            if part["title"]:
                title = part["title"]

        table = Table(
            id=uuid.uuid4(),
            document_id=document.id,
            row_count=sum(part["row_count"] for part in group),
            col_count=group[0]["col_count"],
            is_stitched=len(group) > 1,
            title=title,
        )
        tables.append(table)

        row_offset = 0

        # Constructs the region tables of the corresponding table
        for reading_order, part in enumerate(group):
            region_table = RegionTable(
                id=uuid.uuid4(),
                region_id=part["region"].id,
                table_id=table.id,
                reading_order=reading_order,
                row_start=row_offset,
                row_end=row_offset + max(part["row_count"] - 1, 0),
                col_start=0,
                col_end=max(part["col_count"] - 1, 0),
            )
            region_tables.append(region_table)

            # The words the table's OCR read, as (recognition score, box) pairs
            table_ocr = part.get("table_ocr") or {}
            table_ocr_boxes = [
                clean
                for raw in (table_ocr.get("rec_boxes") or [])
                if (clean := sanitize_box(raw)) is not None
            ]
            ocr_words = [
                (float(score), clean)
                for score, raw_box in zip(
                    table_ocr.get("rec_scores") or [], table_ocr.get("rec_boxes") or []
                )
                if score is not None and (clean := sanitize_box(raw_box)) is not None
            ]

            derived_table_box, cell_pairs = resolve_table_geometry(
                cells=part["cells"],
                cell_boxes=part["cell_boxes"],
                table_box=part.get("bbox"),
                row_count=part["row_count"],
                col_count=part["col_count"],
                table_ocr_boxes=table_ocr_boxes,
                page_ocr_boxes=part.get("page_ocr_boxes") or (),
                page_size=part.get("page_size"),
            )

            region = part["region"]
            if part.get("bbox") is None and derived_table_box is not None:
                region.x0, region.y0, region.x1, region.y1 = derived_table_box

            # Constructs the table cells of the corresponding region table
            for cell, bbox in cell_pairs:
                # Mean recognition score of the words whose centre lies in the cell
                cell_scores = [
                    score
                    for score, box in ocr_words
                    if bbox[0] <= (box[0] + box[2]) / 2 <= bbox[2]
                    and bbox[1] <= (box[1] + box[3]) / 2 <= bbox[3]
                ]

                table_cell = TableCell(
                    id=uuid.uuid4(),
                    region_table_id=region_table.id,
                    row_idx=cell["row_idx"],
                    col_idx=cell["col_idx"],
                    row_span=cell["row_span"],
                    col_span=cell["col_span"],
                    text_content=cell["text"],
                    x0=bbox[0],
                    y0=bbox[1],
                    x1=bbox[2],
                    y1=bbox[3],
                    is_header=cell["is_header"],
                    confidence=sum(cell_scores) / len(cell_scores)
                    if cell_scores
                    else None,
                )
                table_cells.append(table_cell)

            row_offset += part["row_count"]

        return tables, region_tables, table_cells

    def _pair_tables(self, page_data: JsonDict) -> list[BlockWithTable]:
        """Attach each region data entry to the table_res_list item it describes

        Returns a list of tuple that represents the matching. If the region data
        is not a table, then it pairs with None.
        """
        blocks: list[JsonDict] = page_data.get("parsing_res_list") or []
        table_results = iter(page_data.get("table_res_list", []))

        return [
            (
                block,
                next(table_results, None)
                if block.get("block_label") in TABLE_LABELS
                else None,
            )
            for block in blocks
        ]

    def _get_bbox_score(
        self, layout_det_res: JsonDict, label: str | None, bbox: list[float] | None
    ) -> float | None:
        if not bbox:
            return None

        candidates = []

        # region label, bbox, score pairs
        for box_det_res in layout_det_res.get("boxes") or []:
            coordinate_det = box_det_res.get("coordinate")
            label_det, score_det = box_det_res.get("label"), box_det_res.get("score")
            if (
                not coordinate_det
                or len(coordinate_det) != 4
                or label is None
                or score_det is None
            ):
                continue

            box = (
                float(coordinate_det[0]),
                float(coordinate_det[1]),
                float(coordinate_det[2]),
                float(coordinate_det[3]),
            )

            if label_det == label:
                candidates.append((iou(bbox, box), score_det))

        if not candidates:
            return None

        best_iou, score = max(candidates, key=lambda pair: pair[0])
        return score if best_iou >= LAYOUT_SCORE_IOU_THRESHOLD else None

    def _sort_region_data(
        self, pairs: list[BlockWithTable], page_width: float | None
    ) -> list[BlockWithTable]:
        """The page's region data in the order their regions are written in.

        Multi-column pages are regrouped column by column from block geometry.
        Where the geometry is not usable, block_order is the model's reading
        order, usable only when every block on the page has one. block_id
        indexes the layout areas in document order and is the fallback. Array
        order is the last resort.
        """
        if not pairs:
            return []
        ordered_blocks = order_blocks([block for block, _ in pairs], page_width)
        pair_by_block = {id(pair[0]): pair for pair in pairs}
        return [pair_by_block[id(block)] for block in ordered_blocks]

    def _crop_figure(
        self, page_image: Image.Image, page_data: JsonDict, bbox: Box
    ) -> bytes | None:
        """The bbox's area of the page image as PNG bytes, or None if it is empty.

        The bbox is in the coordinates of the page the OCR reported, which is
        scaled onto the page image in case the two sizes differ.
        """
        scale_x = page_image.width / (page_data.get("width") or page_image.width)
        scale_y = page_image.height / (page_data.get("height") or page_image.height)

        left = max(0, round(bbox[0] * scale_x))
        top = max(0, round(bbox[1] * scale_y))
        right = min(page_image.width, round(bbox[2] * scale_x))
        bottom = min(page_image.height, round(bbox[3] * scale_y))
        if right <= left or bottom <= top:
            return None

        buffer = io.BytesIO()
        page_image.crop((left, top, right, bottom)).save(buffer, format="PNG")
        return buffer.getvalue()

    def _construct_regions(self, page_index, page_id, page_data, document_id):
        regions = []  # Any region except table regions
        region_tables_data = []  # Partially initialized regions tables

        previous_title: str | None = None

        # Decoded on the first figure, as most pages have none
        page_image: Image.Image | None = None

        region_data_to_table_results: list[tuple[JsonDict, JsonDict | None]] = (
            self._pair_tables(page_data)
        )
        region_data_to_table_results = self._sort_region_data(
            region_data_to_table_results, page_data.get("width")
        )

        for reading_order, (region_data, table_result) in enumerate(
            region_data_to_table_results
        ):
            label: str | None = region_data.get("block_label")
            content: str | None = region_data.get("block_content")
            bbox: list[float] | None = region_data.get("block_bbox")

            if (
                not isinstance(bbox, (list, tuple))
                or len(bbox) != 4
                or any(component is None for component in bbox)
            ):
                bbox = None
            else:
                bbox = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))

            # Map raw labels to RegionType enum
            mapped_type = (
                REGION_TYPE_MAP.get(str(label).lower(), "paragraph")
                if label
                else "paragraph"
            )

            region = Region(
                id=uuid.uuid4(),
                page_id=page_id,
                page_number=page_index + 1,
                reading_order=reading_order,
                region_type=mapped_type,
                x0=bbox[0] if bbox else 0,
                y0=bbox[1] if bbox else 0,
                x1=bbox[2] if bbox else 0,
                y1=bbox[3] if bbox else 0,
                confidence=self._get_bbox_score(
                    page_data.get("layout_det_res", {}), label, bbox
                ),
            )
            regions.append(region)

            if label in TABLE_LABELS:
                parser = _TableHtmlParser()
                parser.feed(content or "")
                parser.close()

                cell_boxes: list[Box | None] = [
                    clean
                    for box in (table_result or {}).get("cell_box_list", [])
                    if (clean := sanitize_box(box)) is not None
                ]
                overall_ocr = page_data.get("overall_ocr_res") or {}
                page_ocr_boxes: list[Box] = [
                    clean
                    for box in (overall_ocr.get("rec_boxes") or [])
                    if (clean := sanitize_box(box)) is not None
                ]
                if not page_ocr_boxes and self.text_layer_words:
                    page_ocr_boxes = [
                        clean
                        for word in self.text_layer_words
                        if (
                            clean := sanitize_box(
                                (word.x0, word.y0, word.x1, word.y1)
                            )
                        )
                        is not None
                    ]

                region_tables_data.append(
                    {
                        "page_index": page_index,
                        "page_id": page_id,
                        "region_reading_order": reading_order,
                        "page_total_reading_order": len(region_data_to_table_results)
                        - 1,
                        "region": region,
                        "bbox": bbox,
                        "cells": parser.cells,
                        "cell_boxes": cell_boxes,
                        # The OCR's reading of the table's text, to score each cell by
                        "table_ocr": (table_result or {}).get("table_ocr_pred") or {},
                        "page_ocr_boxes": page_ocr_boxes,
                        "page_size": (page_data.get("width"), page_data.get("height")),
                        "row_count": max(
                            (
                                cell["row_idx"] + cell["row_span"]
                                for cell in parser.cells
                            ),
                            default=0,
                        ),
                        "col_count": max(
                            (
                                cell["col_idx"] + cell["col_span"]
                                for cell in parser.cells
                            ),
                            default=0,
                        ),
                        "content": content,
                        "title": previous_title,
                    }
                )
                regions[-1].region_type = "table"

            elif label in IMAGE_LABELS and bbox:
                try:
                    if page_image is None:
                        page_image = Image.open(
                            io.BytesIO(base64.b64decode(self.pages[page_index]))
                        )
                        page_image.load()
                    crop = self._crop_figure(page_image, page_data, bbox)
                except Exception:
                    # A missing crop only costs the figure its picture, so it
                    # must not fail the page.
                    logger.exception(f"Could not crop figure on page {page_index + 1}")
                    crop = None

                if crop is not None:
                    image_key = f"documents/{document_id}/figures/{region.id}.png"
                    self.figure_images[image_key] = crop
                    regions[-1].region_type = "figure"
                    regions.append(
                        RegionImage(
                            id=uuid.uuid4(), region_id=region.id, image_key=image_key
                        )
                    )

            elif label not in IMAGE_LABELS and content:
                label_key = str(label).lower() if label else ""
                if label_key in ARTIFACT_TYPE_ON_TEXT:
                    regions[-1].region_type = ARTIFACT_TYPE_ON_TEXT[label_key]
                elif label_key not in PRESERVE_TYPE_ON_TEXT:
                    regions[-1].region_type = "paragraph"
                regions.append(
                    RegionText(
                        id=uuid.uuid4(),
                        region_id=region.id,
                        text_content=content,
                        confidence=self._get_bbox_score(
                            page_data.get("layout_det_res", {}), label, bbox
                        ),
                    )
                )

                if (
                    label in CAPTION_LABELS
                    and len(regions) >= 3
                    and isinstance(regions[-3], RegionImage)
                ):
                    regions[-3].caption = regions[-1]

            previous_title = content if label in TABLE_TITLE_LABELS else None

        return regions, region_tables_data

    def to_model_objects(
        self,
        document: Document,
        target_pages: tuple | None = None,
        merge_consecutive_tables: bool = False,
    ) -> list[Base]:
        """
        Converts the parsed result into model objects.

        Args:
            document: The Document these pages belong to
            target_pages (Optional[Tuple]): Specific pages to include in the model objects. Defaults to all pages.
            merge_consecutive_tables (bool): Whether to merge consecutive tables across pages that
            have the same number of columns

        Returns: A flat list of all model objects created. The PNG crops the
        figures' RegionImage rows point at are left in figure_images for the
        caller to upload.
        """
        pruned_result = self.get_pruned_result()
        self.figure_images = {}
        self.page_images = {}
        document.page_count = len(pruned_result)

        pages = []
        warnings = []
        regions = []
        tables = []
        all_objects = []

        # Information about region table necessary for future table construction
        region_table_data = []

        # Reconstruct each page sequentially, constructing regions
        for page_index, page_data in enumerate(pruned_result):
            if target_pages is not None and page_index + 1 not in target_pages:
                # Page is not in the target pages, skip it
                continue

            # Construct page object
            page_id = uuid.uuid4()
            page_error = self.page_errors.get(page_index)
            page_number = page_index + 1
            model = None if page_error else self.page_models.get(page_index)
            page = Page(
                id=page_id,
                document_id=document.id,
                page_number=page_number,
                width=page_data.get("width"),
                height=page_data.get("height"),
                status="failed" if page_error else "completed",
                error_code=page_error.code if page_error else None,
                error_message=page_error.message if page_error else None,
                model_name=model.name if model else None,
                model_version=model.version if model else None,
            )

            # A page that was rotated (automatically or manually) is stored
            # with its corrected image so the viewer shows the page the OCR
            # ran on, and is warned about.
            if page_index in self.page_orientations:
                image_key = f"documents/{document.id}/pages/{page_number}.png"
                page.page_image_key = image_key
                self.page_images[image_key] = base64.b64decode(self.pages[page_index])
                warnings.append(
                    Warning(
                        page_id=page_id,
                        warning_type="quality",
                        message=f"Page was auto-rotated by {self.page_orientations[page_index]:.0f}°",
                    )
                )
            elif page_index in self.manual_rotations:
                # A manually rotated page keeps the user's override so the
                # next run (a whole-document reprocess) rotates it the same
                # way, and stores its rotated image for the viewer. A 0
                # override is "original orientation": the raster is unchanged,
                # so there is no image to re-store or warning to add, but the
                # override is kept so auto-detection stays off.
                degrees = self.manual_rotations[page_index]
                page.manual_rotation_deg = degrees
                if degrees:
                    image_key = f"documents/{document.id}/pages/{page_number}.png"
                    page.page_image_key = image_key
                    self.page_images[image_key] = base64.b64decode(
                        self.pages[page_index]
                    )
                    warnings.append(
                        Warning(
                            page_id=page_id,
                            warning_type="quality",
                            message=f"Page was manually rotated by {degrees}°",
                        )
                    )

            pages.append(page)

            # Quality warnings do not stop the page's content from being built
            try:
                page_bytes = base64.b64decode(self.pages[page_index])
                warnings.extend(
                    Warning(page_id=page_id, warning_type="quality", message=message)
                    for message in self.quality_checker.check_quality(
                        page_bytes, page_data
                    )
                )
            except Exception:
                logger.exception(f"Quality check failed for page {page_index + 1}")

            if page_data == {}:
                # Page processing failed, continue
                continue

            # Construct regions for each page
            page_regions, region_tables_data_per_page = self._construct_regions(
                page_index, page_id, page_data, document.id
            )

            regions.extend(page_regions)
            region_table_data.extend(region_tables_data_per_page)

        # Iterate through each table region and merge consecutive tables if needed
        groups = self._group_region_tables(region_table_data, merge_consecutive_tables)

        # Construct tables and their respective objects
        for group in groups:
            tables_per_group, region_tables_per_group, table_cells_per_group = (
                self._build_table(document, group)
            )
            tables.extend(tables_per_group)
            regions.extend(region_tables_per_group)
            regions.extend(table_cells_per_group)

        # Return a flat list of all objects
        all_objects.extend(pages)
        all_objects.extend(warnings)
        all_objects.extend(regions)
        all_objects.extend(tables)

        return all_objects

    def _merge_text_layer_words(self, result: JsonDict) -> None:
        """Put the PDF's embedded words into the layout's pruned result.

        The gateway returns geometry only when asked for structure, so the
        words replace its recognized text before regions are built. A broken
        payload leaves the gateway's own content in place.
        """
        try:
            layouts = (result.get("result") or {}).get("layoutParsingResults")
            if isinstance(layouts, (list, tuple)):
                entry = layouts[0] if layouts else None
            elif isinstance(layouts, dict):
                entry = layouts.get(0) or next(iter(layouts.values()), None)
            else:
                entry = None
            if not isinstance(entry, dict) or not isinstance(
                entry.get("prunedResult"), dict
            ):
                return
            entry["prunedResult"] = fill_pruned(
                entry["prunedResult"], self.text_layer_words
            )
        except Exception:
            logger.exception("Could not merge text layer words into the layout")

    def parse_single_page(self, document: Document, page_index: int) -> list[Base]:
        """Parse one page and return the model objects for it.

        Runs the gateway call for the page at the given 0-based index,
        corrects that page's orientation if needed, and
        builds the Page row, its regions, its standalone Table parts and its
        Warnings for that one page. The page's response is stored at
        parsed_result[page_index] so get_pruned_result keeps working.

        Table parts are built standalone (one Table per region table,
        is_stitched=False); cross-page stitching is left to the finalize
        step. figure_images and page_images are left populated for the
        caller to upload, mirroring to_model_objects.
        """
        page_number = page_index + 1

        # Orientation first: a manual override (any value, including 0)
        # skips auto-detection, matching correct_orientations.
        corrected_b64: str | None = None
        if page_index in self.manual_rotations:
            logger.info(
                f"Page {page_number} kept its manual rotation of "
                f"{self.manual_rotations[page_index]} degrees"
            )
        else:
            corrected, angle, confidence = self.orientation_corrector.correct_page(
                self.pages[page_index]
            )
            if angle != 0.0:
                self.pages[page_index] = corrected
                self.page_orientations[page_index] = angle
                corrected_b64 = corrected
                logger.info(
                    f"Page {page_number} auto-rotated by {angle:.1f}° (confidence {confidence:.2f})"
                )
        page_data = self.pages[page_index]
        if corrected_b64 is not None:
            page_data = corrected_b64

        structure_only = bool(self.text_layer_words)

        # Gateway call for this page only; its ModelInfo lands in
        # page_models on success, page_errors on failure. With embedded
        # words the gateway skips recognition and returns layout only.
        result = self._process_page_isolated(
            page_index,
            page_data,
            structure_only=structure_only,
            language=self.language,
        )
        if structure_only and result:
            self._merge_text_layer_words(result)

        # Fold the response into parsed_result so the whole-document
        # helpers see it. Slots for pages
        # not parsed yet stay empty.
        if page_index >= len(self.parsed_result):
            self.parsed_result.extend(
                [{} for _ in range(page_index + 1 - len(self.parsed_result))]
            )
        self.parsed_result[page_index] = result

        pruned = (
            result.get("result", {})
            .get("layoutParsingResults", {})[0]
            .get("prunedResult")
            if result
            else None
        )
        page_error = self.page_errors.get(page_index)
        model = None if page_error else self.page_models.get(page_index)
        if structure_only and not page_error:
            model = ModelInfo("model-free", "model-free")
            self.page_models[page_index] = model

        page_id = uuid.uuid4()
        page = Page(
            id=page_id,
            document_id=document.id,
            page_number=page_number,
            width=pruned.get("width") if pruned else None,
            height=pruned.get("height") if pruned else None,
            status="failed" if page_error else "completed",
            error_code=page_error.code if page_error else None,
            error_message=page_error.message if page_error else None,
            model_name=model.name if model else None,
            model_version=model.version if model else None,
        )

        warnings: list[Warning] = []

        # A page that was rotated is stored with
        # its corrected image so the viewer shows the page the OCR ran on,
        # and is warned about.
        if page_index in self.page_orientations:
            image_key = f"documents/{document.id}/pages/{page_number}.png"
            page.page_image_key = image_key
            self.page_images[image_key] = base64.b64decode(page_data)
            warnings.append(
                Warning(
                    page_id=page_id,
                    warning_type="quality",
                    message=f"Page was auto-rotated by {self.page_orientations[page_index]:.0f}°",
                )
            )
        elif page_index in self.manual_rotations:
            # A manually rotated page keeps the user's override so the next
            # run rotates it the same way, and stores its rotated image for
            # the viewer. A 0 override is "original orientation": the raster
            # is unchanged, so there is no image to re-store or warning to
            # add, but the override is kept so auto-detection stays off.
            degrees = self.manual_rotations[page_index]
            page.manual_rotation_deg = degrees
            if degrees:
                image_key = f"documents/{document.id}/pages/{page_number}.png"
                page.page_image_key = image_key
                self.page_images[image_key] = base64.b64decode(page_data)
                warnings.append(
                    Warning(
                        page_id=page_id,
                        warning_type="quality",
                        message=f"Page was manually rotated by {degrees}°",
                    )
                )

        # Quality warnings do not stop the page's content from being built
        try:
            warnings.extend(
                Warning(page_id=page_id, warning_type="quality", message=message)
                for message in self.quality_checker.check_quality(
                    base64.b64decode(page_data), pruned
                )
            )
        except Exception:
            logger.exception(f"Quality check failed for page {page_number}")

        all_objects: list[Base] = [page]
        all_objects.extend(warnings)

        if not pruned:
            # Page processing failed, nothing else to build.
            return all_objects

        page_regions, region_tables_data = self._construct_regions(
            page_index, page_id, pruned, document.id
        )

        tables: list[Table] = []
        for part in region_tables_data:
            tables_per_part, region_tables_per_part, table_cells_per_part = (
                self._build_table(document, [part])
            )
            tables.extend(tables_per_part)
            all_objects.extend(region_tables_per_part)
            all_objects.extend(table_cells_per_part)

        all_objects.extend(page_regions)
        all_objects.extend(tables)

        return all_objects
