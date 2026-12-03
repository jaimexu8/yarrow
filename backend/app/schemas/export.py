"""Request and error models for exporting several documents at once (US-115)."""

from enum import Enum
from uuid import UUID

from pydantic import BaseModel, Field


class ExportFormat(str, Enum):
    """The formats an export can be downloaded in, single or bulk."""

    JSON = "json"
    MARKDOWN = "markdown"
    TEXT = "text"
    CSV = "csv"


class BulkExportRequest(BaseModel):
    """The documents to put in one ZIP, and the format to write each one in.

    The list is only bounded loosely here so that a selection over the real
    limit gets the endpoint's readable error instead of a validation dump.
    """

    document_ids: list[UUID] = Field(min_length=1, max_length=1000)
    format: ExportFormat


class BulkExportBlockedDocument(BaseModel):
    """One selected document that cannot be exported yet, and why.

    Only ever describes a document the caller can already see, so naming it
    discloses nothing new.
    """

    document_id: UUID
    filename: str
    status: str | None
    reason: str


class BulkExportError(BaseModel):
    """The body of a rejected bulk export, nested under ``detail``.

    ``documents`` is filled for ``DOCUMENTS_NOT_PROCESSED`` so the interface
    can say which of the selected documents are holding the export back.
    """

    detail: str
    code: str
    documents: list[BulkExportBlockedDocument] = Field(default_factory=list)


class BulkExportErrorResponse(BaseModel):
    """How a rejected bulk export appears on the wire."""

    detail: BulkExportError
