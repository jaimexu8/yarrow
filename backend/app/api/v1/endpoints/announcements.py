"""site-wide dashboard announcement (us-108)."""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from yarrow_db.models import Announcement, User

from app.core.database import get_db
from app.core.security import get_current_active_admin, get_current_user
from app.schemas.announcement import AnnouncementOut, AnnouncementWrite

router = APIRouter()


async def _current(db: AsyncSession) -> Announcement | None:
    result = await db.execute(
        select(Announcement).order_by(Announcement.created_at.desc()).limit(1)
    )
    return result.scalars().first()


@router.get("/current", response_model=AnnouncementOut | None)
async def get_current_announcement(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """any signed-in user. null when there is no banner."""
    return await _current(db)


@router.put("/current", response_model=AnnouncementOut)
async def put_current_announcement(
    body: AnnouncementWrite,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_active_admin),
):
    """create or replace the banner. admin only."""
    now = datetime.now(UTC).replace(tzinfo=None)
    row = await _current(db)
    if row is None:
        row = Announcement(
            id=uuid4(),
            message=body.message,
            author_id=admin.id,
            author_name=admin.name,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
    else:
        row.message = body.message
        row.author_id = admin.id
        row.author_name = admin.name
        row.updated_at = now
    await db.commit()
    await db.refresh(row)
    return row


@router.delete("/current", status_code=status.HTTP_204_NO_CONTENT)
async def delete_current_announcement(
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(get_current_active_admin),
):
    """remove the banner. admin only."""
    await db.execute(delete(Announcement))
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
