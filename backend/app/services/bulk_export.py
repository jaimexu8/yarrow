"""Packaging several documents' exports into one ZIP archive (US-115).

Everything here is independent of the export formats: the endpoint renders
each document with the single-document export code and hands the text over.
"""

import re
import tempfile
import unicodedata
import uuid
import zipfile
from collections.abc import Iterable, Iterator
from typing import IO

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from yarrow_db.models import (
    Document,
    Page,
    Region,
    RegionTable,
    RegionText,
    TableCell,
)

from app.deps import DocumentAccess
from app.services.export import display_stem

# How many documents one archive may hold. Matches the other bulk actions.
MAX_DOCUMENTS = 100
# Cap on the exported content before compression, across the whole archive.
MAX_TOTAL_BYTES = 200 * 1024 * 1024
# The archive is kept in memory up to this size and on disk beyond it.
SPOOL_BYTES = 8 * 1024 * 1024
STREAM_CHUNK = 64 * 1024
# How much text is encoded and handed to the compressor at a time, in
# characters. The size budget is checked once per block of this size.
ENTRY_BLOCK = 64 * 1024
# The longest file name most filesystems accept, in UTF-8 bytes (ext4, APFS).
MAX_NAME_BYTES = 255

# Characters a filesystem somewhere refuses in a file name. Path separators,
# quotes and control characters are already removed by display_stem.
_UNPORTABLE = re.compile(r'[<>:|?*"\\/\x00-\x1f\x7f]+')
# Windows device names. They stay reserved whatever follows the first dot, so
# "CON.report.json" cannot be extracted there any more than "CON.json" can.
_RESERVED = re.compile(
    r"^(con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])$", re.IGNORECASE
)

_BLOCKED_REASONS = {
    "queued": "Waiting to be processed",
    "processing": "Still being processed",
    "failed": "Processing failed",
    "canceled": "Processing was canceled",
}


class ArchiveTooLargeError(Exception):
    """The exported content went over MAX_TOTAL_BYTES."""


def blocked_reason(status: str | None) -> str:
    """Why a document in this status cannot be exported, as a short phrase."""
    return _BLOCKED_REASONS.get(status or "", "Has not been processed yet")


def entry_stem(filename: str | None, fallback: str) -> str:
    """The document's name as a safe file name inside the archive.

    No directory part, no extension, and nothing that could make an unzip tool
    write outside the folder it extracts into.
    """
    stem = _UNPORTABLE.sub("-", display_stem(filename, fallback)).strip(" .-")
    # Windows ignores spaces before the dot when it looks for a device name.
    device = stem.split(".", 1)[0].rstrip(" ")
    if not stem or _RESERVED.match(device):
        return fallback
    return stem


def _collision_key(name: str) -> str:
    """The name as a filesystem that ignores case and accent encoding sees it.

    "é" can be stored as one character or as "e" plus a combining accent.
    macOS treats both spellings as the same file, so they must not both be
    handed out.
    """
    folded = unicodedata.normalize("NFC", name).casefold()
    return unicodedata.normalize("NFC", folded)


def _fit(stem: str, max_bytes: int) -> str:
    """The stem cut to at most max_bytes of UTF-8, never inside a character."""
    encoded = stem.encode("utf-8")
    if len(encoded) <= max_bytes:
        return stem
    return encoded[:max_bytes].decode("utf-8", "ignore").rstrip(" .")


class EntryNames:
    """Hands out archive file names, never the same one twice.

    The second document called ``report`` becomes ``report (2)``, the third
    ``report (3)``. Names are compared without case and without regard to how
    an accented letter is encoded, since the archive is usually extracted onto
    a filesystem that ignores both. A long stem is shortened so the whole
    name, number and extension included, stays within MAX_NAME_BYTES.
    """

    def __init__(self) -> None:
        self._taken: set[str] = set()

    def claim(self, stem: str, extension: str) -> str:
        counter = 1
        while True:
            suffix = "" if counter == 1 else f" ({counter})"
            tail = f"{suffix}.{extension}"
            room = MAX_NAME_BYTES - len(tail.encode("utf-8"))
            name = f"{_fit(stem, room)}{tail}"
            key = _collision_key(name)
            if key not in self._taken:
                self._taken.add(key)
                return name
            counter += 1


async def resolve_documents(
    db: AsyncSession, user_id: uuid.UUID, document_ids: list[uuid.UUID]
) -> list[DocumentAccess] | None:
    """The requested documents in order, or None if any is not the caller's.

    Stricter than the single-document export: only the caller's own documents
    count. One that has merely been shared with them is refused like an id
    that does not exist. Returning None for the whole list, rather than
    saying which id failed, keeps a guessed id from confirming that a
    document exists.
    """
    # populate_existing: the endpoint asks twice, and the second answer has to
    # be what the database says now, not the rows the session already holds.
    rows = (
        (
            await db.execute(
                select(Document)
                .where(
                    Document.id.in_(document_ids),
                    Document.owner_id == user_id,
                    Document.deleted_at.is_(None),
                )
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    by_id = {row.id: row for row in rows}
    if any(document_id not in by_id for document_id in document_ids):
        return None
    return [
        DocumentAccess(document=by_id[document_id], permission="owner")
        for document_id in document_ids
    ]


async def stored_text_bytes(
    db: AsyncSession, document_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """How many bytes of text each document has stored, at the least.

    A JSON export carries every region's text and every table cell, so it can
    never be smaller than this. That lets an archive that cannot fit be
    refused from two cheap sums, before any document is loaded into memory.
    Not a bound for the other formats, which leave some regions out.
    """
    # One text per region is exported; take the smallest if there are several.
    per_region = (
        select(
            Page.document_id.label("document_id"),
            func.min(func.octet_length(RegionText.text_content)).label("size"),
        )
        .join(Region, Region.page_id == Page.id)
        .join(RegionText, RegionText.region_id == Region.id)
        .where(Page.document_id.in_(document_ids))
        .group_by(Page.document_id, Region.id)
        .subquery()
    )
    regions = select(
        per_region.c.document_id, func.coalesce(func.sum(per_region.c.size), 0)
    ).group_by(per_region.c.document_id)
    cells = (
        select(
            Page.document_id,
            func.coalesce(func.sum(func.octet_length(TableCell.text_content)), 0),
        )
        .select_from(TableCell)
        .join(RegionTable, TableCell.region_table_id == RegionTable.id)
        .join(Region, RegionTable.region_id == Region.id)
        .join(Page, Region.page_id == Page.id)
        .where(Page.document_id.in_(document_ids))
        .group_by(Page.document_id)
    )

    totals: dict[uuid.UUID, int] = {}
    for query in (regions, cells):
        for document_id, size in (await db.execute(query)).all():
            totals[document_id] = totals.get(document_id, 0) + int(size)
    return totals


def _blocks(pieces: Iterable[str]) -> Iterator[str]:
    """Regroup text pieces of any size into blocks of about ENTRY_BLOCK."""
    pending: list[str] = []
    held = 0
    for piece in pieces:
        if len(piece) >= ENTRY_BLOCK:
            if pending:
                yield "".join(pending)
                pending, held = [], 0
            for start in range(0, len(piece), ENTRY_BLOCK):
                yield piece[start : start + ENTRY_BLOCK]
            continue
        pending.append(piece)
        held += len(piece)
        if held >= ENTRY_BLOCK:
            yield "".join(pending)
            pending, held = [], 0
    if pending:
        yield "".join(pending)


class ZipSpool:
    """A ZIP written one entry at a time into a spooled temporary file.

    An entry is encoded and compressed a block at a time and the size budget
    is checked for every block, so content that does not fit is refused as
    soon as it goes over rather than after it has all been encoded. The
    archive itself moves to disk once it passes SPOOL_BYTES.
    """

    def __init__(self) -> None:
        # Outlives this call on purpose: chunks() or close() releases it.
        self._file: IO[bytes] = tempfile.SpooledTemporaryFile(  # noqa: SIM115
            max_size=SPOOL_BYTES
        )
        self._archive = zipfile.ZipFile(self._file, "w", zipfile.ZIP_DEFLATED)
        self._names = EntryNames()
        self._content_bytes = 0
        self.size = 0

    @property
    def content_bytes(self) -> int:
        """Exported content written so far, before compression."""
        return self._content_bytes

    def _spend(self, size: int) -> None:
        self._content_bytes += size
        if self._content_bytes > MAX_TOTAL_BYTES:
            raise ArchiveTooLargeError

    def add(self, stem: str, extension: str, pieces: Iterable[str]) -> str:
        """Write one exported document and return the name it was given.

        The text arrives in pieces and is pulled only as it is written, so a
        lazy source stops being read the moment the budget runs out.
        """
        name = self._names.claim(stem, extension)
        with self._archive.open(name, "w") as entry:
            for block in _blocks(self._within_budget(pieces)):
                # A character is at least one byte: refuse before encoding.
                self._spend(len(block))
                data = block.encode("utf-8")
                self._spend(len(data) - len(block))
                entry.write(data)
        return name

    def _within_budget(self, pieces: Iterable[str]) -> Iterator[str]:
        """Refuse a piece that alone is over what is left, before slicing it."""
        for piece in pieces:
            if len(piece) > MAX_TOTAL_BYTES - self._content_bytes:
                raise ArchiveTooLargeError
            yield piece

    def finish(self) -> None:
        """Write the central directory and rewind for reading."""
        self._archive.close()
        self.size = self._file.tell()
        self._file.seek(0)

    def close(self) -> None:
        """Release the temporary file, finished or not.

        The archive is closed first: a ZipFile left open over a closed file
        fails when it is collected and tries to write its directory.
        """
        try:
            self._archive.close()
        except ValueError:
            # The file is already closed; there is nothing left to write to.
            pass
        finally:
            self._file.close()

    def chunks(self) -> Iterator[bytes]:
        """Yield the finished archive, always releasing the temporary file."""
        try:
            while chunk := self._file.read(STREAM_CHUNK):
                yield chunk
        finally:
            self.close()
