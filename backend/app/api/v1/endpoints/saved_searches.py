"""named searches the caller can run again (us-111)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from yarrow_db.models import SavedSearch, User

from app.core.database import get_db
from app.core.security import get_current_user
from app.schemas.saved_search import SavedSearchOut, SavedSearchRename, SavedSearchWrite

router = APIRouter()

_NO_SEARCH = HTTPException(
    status_code=status.HTTP_404_NOT_FOUND, detail="Saved search not found"
)
_NAME_TAKEN = HTTPException(
    status_code=status.HTTP_409_CONFLICT,
    detail="A saved search with that name already exists",
)


async def _owned(db: AsyncSession, search_id: UUID, owner_id: UUID) -> SavedSearch:
    row = await db.get(SavedSearch, search_id)
    if row is None or row.owner_id != owner_id:
        raise _NO_SEARCH
    return row


@router.get("/", response_model=list[SavedSearchOut])
async def list_saved_searches(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(SavedSearch)
        .where(SavedSearch.owner_id == current_user.id)
        .order_by(func.lower(SavedSearch.name))
    )
    return list(result.scalars().all())


@router.post("/", response_model=SavedSearchOut, status_code=status.HTTP_201_CREATED)
async def create_saved_search(
    body: SavedSearchWrite,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = SavedSearch(
        id=uuid4(),
        owner_id=current_user.id,
        name=body.name,
        query=body.query,
        filters=body.filters,
        created_at=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _NAME_TAKEN from None
    await db.refresh(row)
    return row


@router.patch("/{search_id}", response_model=SavedSearchOut)
async def rename_saved_search(
    search_id: UUID,
    body: SavedSearchRename,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = await _owned(db, search_id, current_user.id)
    row.name = body.name
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _NAME_TAKEN from None
    await db.refresh(row)
    return row


@router.delete("/{search_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved_search(
    search_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = await _owned(db, search_id, current_user.id)
    await db.delete(row)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
