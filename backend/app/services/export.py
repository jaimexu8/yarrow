"""Download headers and export serialization for the file-serving endpoints."""

import json
import re
from collections.abc import Iterator
from urllib.parse import quote

from app.schemas.export import ExportFormat
from app.schemas.parsed import DocumentTree
from app.services.markdown import (
    RenderOptions,
    render_csv,
    render_markdown,
    render_plain_text,
)

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_CONTROL = re.compile(r'[\x00-\x1f\x7f"\\;/]+')

MAX_STEM_LENGTH = 80


def _strip_path_and_extension(filename: str | None) -> str:
    stem = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    return stem.rsplit(".", 1)[0] if "." in stem else stem


def safe_stem(filename: str | None, fallback: str) -> str:
    """The filename without its extension, reduced to header-safe characters."""
    stem = _UNSAFE.sub("-", _strip_path_and_extension(filename)).strip("-._")
    return stem[:MAX_STEM_LENGTH] or fallback


def display_stem(filename: str | None, fallback: str) -> str:
    """Like safe_stem but keeping non-ASCII characters.

    For the filename form, which is percent-encoded and so can carry them.
    Quotes, semicolons, control characters and path separators are still removed,
    since those are what would break out of the header.
    """
    stem = _CONTROL.sub("", _strip_path_and_extension(filename)).strip()
    return stem[:MAX_STEM_LENGTH] or fallback


def content_disposition(filename: str, disposition: str = "attachment", unicode_filename: str | None = None) -> str:
    """An RFC 6266 header carrying both the ASCII and the UTF-8 form"""
    header = f'{disposition}; filename="{filename}"'
    if unicode_filename and unicode_filename != filename:
        header += f"; filename*=UTF-8''{quote(unicode_filename, safe='')}"
    return header


def serialize_export(
    tree: DocumentTree, export_format: ExportFormat, include_artifacts: bool
) -> tuple[str, str, str]:
    """Return (extension, media type, body) for one export format.

    Shared by the single-document export and the bulk ZIP export, so a file in
    the archive is exactly what the single download would have been.
    """
    options = RenderOptions(include_artifacts=include_artifacts)
    if export_format is ExportFormat.JSON:
        return (
            "json",
            "application/json",
            json.dumps(tree.model_dump(mode="json"), indent=2, ensure_ascii=False),
        )
    if export_format is ExportFormat.MARKDOWN:
        return "md", "text/markdown; charset=utf-8", render_markdown(tree, options)
    if export_format is ExportFormat.CSV:
        return "csv", "text/csv; charset=utf-8", render_csv(tree)
    return "txt", "text/plain; charset=utf-8", render_plain_text(tree, options)


def export_chunks(
    tree: DocumentTree, export_format: ExportFormat, include_artifacts: bool
) -> tuple[str, Iterator[str]]:
    """Return (extension, body in pieces) for one export format.

    The pieces joined together are exactly the body serialize_export returns.
    JSON is encoded piece by piece instead of as one string, so a caller with
    a size budget can stop partway. This does the rendering, so call it off
    the event loop.
    """
    if export_format is ExportFormat.JSON:
        # The same encoder settings json.dumps uses in serialize_export.
        encoder = json.JSONEncoder(indent=2, ensure_ascii=False)
        return "json", encoder.iterencode(tree.model_dump(mode="json"))
    extension, _, body = serialize_export(tree, export_format, include_artifacts)
    return extension, iter((body,))
