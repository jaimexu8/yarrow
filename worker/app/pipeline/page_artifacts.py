"""Detect repeated page headers, footers, and page numbers (US-88).

Runs after all pages are parsed. Text that repeats in the top or bottom
margin across multiple pages is marked as a page artifact so search, export,
and the viewer can exclude it by default. Text that appears near the top of
only one page (a document title) is left alone.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session
from yarrow_db.models import Page, Region, RegionTable, Table, TableCell
from yarrow_db.models.region import RegionText

TOP_MARGIN_RATIO = 0.15
BOTTOM_MARGIN_RATIO = 0.15
MIN_PAGES_FOR_REPEAT = 2

_WHITESPACE = re.compile(r"\s+")
_PAGE_NUMBER = re.compile(
    r"^(?:"
    r"page\s*\d{1,4}"
    r"|\d{1,4}\s*(?:of|/)\s*\d{1,4}"
    r"|[-–—•·]?\s*\d{1,4}\s*[-–—•·]?"
    r")$",
    re.IGNORECASE,
)

PAGE_NUMBER_SIGNATURE = "__page_number__"


@dataclass(frozen=True)
class _Candidate:
    region: Region
    text: RegionText
    page: Page
    band: str  # "top" | "bottom"
    key: str


def normalize_text(text: str | None) -> str:
    if not text:
        return ""
    return _WHITESPACE.sub(" ", text).strip().lower()


def page_number_key(text: str) -> str | None:
    """A shared key for page-number-like strings that differ only by digits."""
    cleaned = normalize_text(text)
    if not cleaned:
        return None
    if _PAGE_NUMBER.match(cleaned):
        return PAGE_NUMBER_SIGNATURE
    return None


def _artifact_key(text: str) -> str | None:
    page_key = page_number_key(text)
    if page_key is not None:
        return page_key
    normalized = normalize_text(text)
    return normalized or None


def _band_for(region: Region, page: Page) -> str | None:
    height = float(page.height or 0)
    if height <= 0:
        return None
    y0 = float(region.y0 or 0)
    y1 = float(region.y1 or 0)
    if y1 <= height * TOP_MARGIN_RATIO:
        return "top"
    if y0 >= height * (1.0 - BOTTOM_MARGIN_RATIO):
        return "bottom"
    return None


def _preferred_type(band: str, key: str, current: str | None) -> str:
    if key == PAGE_NUMBER_SIGNATURE:
        return "page_number"
    if band == "bottom":
        return "footer"
    if current in {"header", "footer", "page_number"}:
        return current
    return "header"


def _collect_candidates(
    session: Session, document_id: UUID
) -> tuple[list[Page], list[_Candidate]]:
    pages = (
        session.execute(
            select(Page)
            .where(Page.document_id == document_id)
            .order_by(Page.page_number)
        )
        .scalars()
        .all()
    )
    if len(pages) < MIN_PAGES_FOR_REPEAT:
        return pages, []

    page_ids = [page.id for page in pages]
    rows = session.execute(
        select(Region, RegionText, Page)
        .join(RegionText, RegionText.region_id == Region.id)
        .join(Page, Page.id == Region.page_id)
        .where(Region.page_id.in_(page_ids))
    ).all()

    candidates: list[_Candidate] = []
    for region, text, page in rows:
        if region.region_type in {"table", "figure"}:
            continue
        band = _band_for(region, page)
        if band is None:
            continue
        key = _artifact_key(text.text_content or "")
        if key is None:
            continue
        candidates.append(
            _Candidate(region=region, text=text, page=page, band=band, key=key)
        )
    return pages, candidates


def _repeated_keys(candidates: list[_Candidate]) -> set[tuple[str, str]]:
    """Keys that appear on at least two distinct pages within the same band."""
    pages_by_key: dict[tuple[str, str], set[int]] = defaultdict(set)
    for candidate in candidates:
        page_number = candidate.page.page_number
        if page_number is None:
            continue
        pages_by_key[(candidate.band, candidate.key)].add(int(page_number))
    return {
        key
        for key, page_numbers in pages_by_key.items()
        if len(page_numbers) >= MIN_PAGES_FOR_REPEAT
    }


def mark_page_artifacts(session: Session, document_id: UUID) -> set[str]:
    """Mark repeated margin regions as artifacts.

    Returns the normalized texts of footer/page-number artifacts so table
    reconstruction can drop matching cells.
    """
    _pages, candidates = _collect_candidates(session, document_id)
    repeated = _repeated_keys(candidates)
    footer_texts: set[str] = set()

    for candidate in candidates:
        group = (candidate.band, candidate.key)
        if group not in repeated:
            continue
        region = candidate.region
        region.is_artifact = True
        region.region_type = _preferred_type(
            candidate.band, candidate.key, region.region_type
        )
        if candidate.band == "bottom":
            if candidate.key == PAGE_NUMBER_SIGNATURE:
                footer_texts.add(PAGE_NUMBER_SIGNATURE)
            else:
                footer_texts.add(candidate.key)

    return footer_texts


def _row_texts(cells: list[TableCell]) -> dict[int, list[str]]:
    by_row: dict[int, list[str]] = defaultdict(list)
    for cell in cells:
        by_row[int(cell.row_idx or 0)].append(normalize_text(cell.text_content))
    return by_row


def _row_matches_footer(texts: list[str], footer_texts: set[str]) -> bool:
    nonempty = [text for text in texts if text]
    if not nonempty:
        return False
    for text in nonempty:
        key = page_number_key(text) or text
        if key not in footer_texts:
            return False
    return True


def strip_artifact_rows_from_tables(
    session: Session, document_id: UUID, footer_texts: set[str]
) -> None:
    """Remove repeated footer / page-number rows from reconstructed tables."""
    if not footer_texts:
        return

    tables = (
        session.execute(select(Table).where(Table.document_id == document_id))
        .scalars()
        .all()
    )
    for table in tables:
        parts = (
            session.execute(
                select(RegionTable)
                .where(RegionTable.table_id == table.id)
                .order_by(RegionTable.reading_order)
            )
            .scalars()
            .all()
        )
        for part in parts:
            cells = (
                session.execute(
                    select(TableCell).where(TableCell.region_table_id == part.id)
                )
                .scalars()
                .all()
            )
            if not cells:
                continue
            by_row = _row_texts(cells)
            drop_rows = {
                row
                for row, texts in by_row.items()
                if _row_matches_footer(texts, footer_texts)
            }
            if not drop_rows:
                continue

            # Prefer trailing rows on a page part: a header-like first row that
            # happens to match is left alone unless every cell matches and the
            # row sits at the bottom of the part.
            max_row = max(by_row)
            trailing = {
                row for row in drop_rows if row == max_row or row >= max_row - 1
            }
            if not trailing:
                continue

            for cell in cells:
                if int(cell.row_idx or 0) in trailing:
                    session.delete(cell)

            remaining = [
                cell for cell in cells if int(cell.row_idx or 0) not in trailing
            ]
            if not remaining:
                part.row_end = part.row_start
                continue

            old_to_new: dict[int, int] = {}
            next_row = 0
            for row in sorted({int(cell.row_idx or 0) for cell in remaining}):
                old_to_new[row] = next_row
                next_row += 1
            for cell in remaining:
                cell.row_idx = old_to_new[int(cell.row_idx or 0)]
            local_rows = next_row
            part.row_end = part.row_start + max(local_rows - 1, 0)

        # Refresh the logical table's row count from its parts.
        parts = (
            session.execute(
                select(RegionTable)
                .where(RegionTable.table_id == table.id)
                .order_by(RegionTable.reading_order)
            )
            .scalars()
            .all()
        )
        if parts:
            table.row_count = max((part.row_end for part in parts), default=-1) + 1


def apply_page_artifacts(session: Session, document_id: UUID) -> None:
    """Detect page artifacts and strip matching footer rows from tables."""
    footer_texts = mark_page_artifacts(session, document_id)
    strip_artifact_rows_from_tables(session, document_id, footer_texts)
