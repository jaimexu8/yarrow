"""owner notes on a document (us-110)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from yarrow_db.models import DocumentNote, User

from app.core.database import get_db
from app.core.security import get_current_user
from app.deps import DocumentAccess, get_document_access
from app.schemas.note import NoteOut, NoteWrite

router = APIRouter()

_NO_NOTE = HTTPException(
    status_code=status.HTTP_404_NOT_FOUND, detail="Note not found"
)


def _require_owner(access: DocumentAccess, current_user: User) -> None:
    if access.document.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can change notes on this document",
        )


@router.get("/{document_id}/notes", response_model=list[NoteOut])
async def list_notes(
    access: DocumentAccess = Depends(get_document_access),
    db: AsyncSession = Depends(get_db),
):
    """notes on a document the caller can read, oldest first."""
    result = await db.execute(
        select(DocumentNote)
        .where(DocumentNote.document_id == access.document.id)
        .order_by(DocumentNote.created_at.asc(), DocumentNote.id.asc())
    )
    return list(result.scalars().all())


@router.post(
    "/{document_id}/notes",
    response_model=NoteOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_note(
    body: NoteWrite,
    access: DocumentAccess = Depends(get_document_access),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_owner(access, current_user)
    now = datetime.now(UTC).replace(tzinfo=None)
    note = DocumentNote(
        id=uuid4(),
        document_id=access.document.id,
        author_id=current_user.id,
        author_name=current_user.name,
        text=body.text,
        created_at=now,
        updated_at=now,
    )
    db.add(note)
    await db.commit()
    await db.refresh(note)
    return note


@router.patch("/{document_id}/notes/{note_id}", response_model=NoteOut)
async def edit_note(
    note_id: UUID,
    body: NoteWrite,
    access: DocumentAccess = Depends(get_document_access),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_owner(access, current_user)
    note = await db.get(DocumentNote, note_id)
    if note is None or note.document_id != access.document.id:
        raise _NO_NOTE
    note.text = body.text
    note.updated_at = datetime.now(UTC).replace(tzinfo=None)
    await db.commit()
    await db.refresh(note)
    return note


@router.delete(
    "/{document_id}/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_note(
    note_id: UUID,
    access: DocumentAccess = Depends(get_document_access),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_owner(access, current_user)
    note = await db.get(DocumentNote, note_id)
    if note is None or note.document_id != access.document.id:
        raise _NO_NOTE
    await db.delete(note)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
