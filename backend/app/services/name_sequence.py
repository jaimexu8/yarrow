"""Keep numbered file names in order when a rename lands inside a sequence."""

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from yarrow_db.models import Document

_EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,10}$")
_LAST_NUMBER = re.compile(r"^(?P<prefix>.*?)(?P<number>\d+)(?P<rest>\D*)$")


@dataclass(frozen=True)
class NumberedName:
    prefix: str
    digits: str
    suffix: str

    @property
    def number(self) -> int:
        return int(self.digits)

    @property
    def sequence(self) -> tuple[str, str]:
        return self.prefix.casefold(), self.suffix.casefold()

    def with_number(self, number: int) -> str:
        return f"{self.prefix}{str(number).zfill(len(self.digits))}{self.suffix}"


def parse_numbered_name(name: str) -> NumberedName | None:
    """Split a name around the last number before its extension, if any."""
    extension = _EXTENSION.search(name)
    stem, ext = (
        (name[: extension.start()], extension.group())
        if extension and extension.start() > 0
        else (name, "")
    )
    match = _LAST_NUMBER.match(stem)
    if match is None:
        return None
    return NumberedName(
        prefix=match["prefix"],
        digits=match["number"],
        suffix=match["rest"] + ext,
    )


def shifted_names(new_name: str, sibling_names: dict[str, str]) -> dict[str, str]:
    """New names for siblings that must move up so ``new_name`` is free.

    ``sibling_names`` maps an id to its current name. Nothing moves unless a
    sibling already holds ``new_name``'s number in the same sequence; then
    every sibling at that number or above moves up by one.
    """
    target = parse_numbered_name(new_name)
    if target is None:
        return {}
    in_sequence = {
        key: parsed
        for key, name in sibling_names.items()
        if (parsed := parse_numbered_name(name)) is not None
        and parsed.sequence == target.sequence
    }
    if not any(parsed.number == target.number for parsed in in_sequence.values()):
        return {}
    return {
        key: parsed.with_number(parsed.number + 1)
        for key, parsed in in_sequence.items()
        if parsed.number >= target.number
    }


async def make_room_in_sequence(
    db: AsyncSession, document: Document, new_name: str
) -> None:
    """Shift the owner's numbered documents in the same folder past ``new_name``."""
    siblings = (
        await db.execute(
            select(Document).where(
                Document.owner_id == document.owner_id,
                Document.folder_id.is_(None)
                if document.folder_id is None
                else Document.folder_id == document.folder_id,
                Document.deleted_at.is_(None),
                Document.id != document.id,
            )
        )
    ).scalars()
    by_id = {sibling.id: sibling for sibling in siblings}
    moves = shifted_names(
        new_name, {key: sibling.filename for key, sibling in by_id.items()}
    )
    for key, name in moves.items():
        by_id[key].filename = name
