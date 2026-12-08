"""Search within a single document (US-94).

Returns matching regions and table cells in reading order so the viewer can
jump to each hit and advance with Enter. Page artifacts (US-88) are excluded.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import nulls_last, select
from sqlalchemy.ext.asyncio import AsyncSession
from yarrow_db.models import Page, Region, RegionTable, RegionText, TableCell

from app.core.database import get_db
from app.deps import DocumentAccess, require_read_access
from app.schemas.search import DocumentSearchMatch, DocumentSearchResponse
from app.services.search_query import Term, parse_query, terms_match

router = APIRouter()

_MAX_QUERY_LENGTH = 500


def _position_key(page: Page, region: Region, row: int = 0, col: int = 0) -> tuple:
    reading_order = region.reading_order
    return (
        page.page_number,
        reading_order is None,
        reading_order if reading_order is not None else 0,
        row,
        col,
        region.id,
    )


async def _matching_text_regions(
    db: AsyncSession,
    document_id: UUID,
    terms: list[Term],
) -> list[tuple[tuple, DocumentSearchMatch]]:
    result = await db.execute(
        select(Page, Region, RegionText)
        .join(Region, Region.page_id == Page.id)
        .join(RegionText, RegionText.region_id == Region.id)
        .where(
            Page.document_id == document_id,
            Region.is_artifact.is_(False),
        )
        .order_by(Page.page_number, nulls_last(Region.reading_order))
    )
    hits: list[tuple[tuple, DocumentSearchMatch]] = []
    for page, region, region_text in result.all():
        if not terms_match(region_text.text_content or "", terms):
            continue
        hits.append(
            (
                _position_key(page, region),
                DocumentSearchMatch(region_id=region.id, page_number=page.page_number),
            )
        )
    return hits


async def _matching_table_cells(
    db: AsyncSession,
    document_id: UUID,
    terms: list[Term],
) -> list[tuple[tuple, DocumentSearchMatch]]:
    result = await db.execute(
        select(Page, Region, RegionTable, TableCell)
        .join(Region, Region.page_id == Page.id)
        .join(RegionTable, RegionTable.region_id == Region.id)
        .join(TableCell, TableCell.region_table_id == RegionTable.id)
        .where(
            Page.document_id == document_id,
            Region.is_artifact.is_(False),
            TableCell.text_content.is_not(None),
        )
        .order_by(
            Page.page_number,
            nulls_last(Region.reading_order),
            RegionTable.row_start + TableCell.row_idx,
            RegionTable.col_start + TableCell.col_idx,
        )
    )
    hits: list[tuple[tuple, DocumentSearchMatch]] = []
    for page, region, region_table, cell in result.all():
        if not terms_match(cell.text_content or "", terms):
            continue
        row = (region_table.row_start or 0) + (cell.row_idx or 0)
        col = (region_table.col_start or 0) + (cell.col_idx or 0)
        hits.append(
            (
                _position_key(page, region, row, col),
                DocumentSearchMatch(
                    region_id=region.id,
                    page_number=page.page_number,
                    cell_id=cell.id,
                ),
            )
        )
    return hits


@router.get(
    "/{document_id}/search",
    response_model=DocumentSearchResponse,
)
async def search_within_document(
    q: str = Query(default=""),
    access: DocumentAccess = Depends(require_read_access),
    db: AsyncSession = Depends(get_db),
):
    term = q.strip()
    if not term:
        return DocumentSearchResponse()
    if len(term) > _MAX_QUERY_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Search query is too long ({len(term)} characters). "
                f"Keep it under {_MAX_QUERY_LENGTH}."
            ),
        )

    terms = parse_query(term)
    if not terms:
        return DocumentSearchResponse()

    document_id = access.document.id
    candidates = await _matching_text_regions(db, document_id, terms)
    candidates.extend(await _matching_table_cells(db, document_id, terms))
    ordered = [match for _key, match in sorted(candidates, key=lambda item: item[0])]

    pages: list[int] = []
    for match in ordered:
        if not pages or pages[-1] != match.page_number:
            pages.append(match.page_number)

    return DocumentSearchResponse(matches=ordered, pages=pages)
