"""Document, job and upload models."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from yarrow_db.models import JobErrorStage

from app.schemas.common import StrictModel
from app.schemas.tag import TagOut
from app.services.failure_messages import (
    DOCUMENT_FAILED_MESSAGE,
    page_error_message,
    public_error_message,
)


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: str | None = None
    current_stage: str | None = None
    pages_processed: int | None = None
    total_pages: int | None = None
    error_message: str | None = None
    error_stage: JobErrorStage | None = None
    model_name: str | None = None
    model_version: str | None = None
    pipeline_version: str | None = None

    @model_validator(mode="after")
    def _only_user_facing_errors(self):
        # The worker may store raw exception text here (US-11, NFR-6).
        self.error_message = public_error_message(
            self.error_message, self.status, DOCUMENT_FAILED_MESSAGE
        )
        return self


class PageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    page_number: int
    status: str | None = None
    width: float | None = None
    height: float | None = None
    error_code: str | None = None
    error_message: str | None = None
    has_thumbnail: bool = False
    model_name: str | None = None
    model_version: str | None = None

    @model_validator(mode="after")
    def _only_user_facing_errors(self):
        self.error_message = page_error_message(self.error_code, self.status)
        return self


class ReprocessRequest(BaseModel):
    """Options for a single-document reprocess request."""

    skip_text_layer: bool = False


class ReprocessInfo(BaseModel):
    # some pages to be processed (incomplete) or all of them (all)
    scope: Literal["incomplete", "all"]

    # Its job was lost mid-run (e.g. a worker crashed)
    interrupted: bool = False

    # Pages that would be processed, or None for all of them
    pages: int | None = None

    # The first few unfinished page numbers, for display ("incomplete" only).
    page_numbers: list[int] = Field(default_factory=list)


class ModelUsage(BaseModel):
    model_name: str | None
    model_version: str | None
    page_count: int


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    owner_id: UUID | None = None
    filename: str
    file_size_bytes: int
    file_type: str
    page_count: int | None = None
    status: str | None = None
    error_message: str | None = None
    error_stage: JobErrorStage | None = None
    created_at: datetime | None = None
    # Set while the document is in trash; null in the normal library.
    deleted_at: datetime | None = None
    # null means unfiled (US-103).
    folder_id: UUID | None = None
    # the owner marked this as important (us-109).
    starred: bool = False
    # Filled in by the endpoint (see app.services.reprocess); not a column.
    reprocess: ReprocessInfo | None = None
    # filled in by documents_out from document_tags; not a column.
    tags: list[TagOut] = Field(default_factory=list)
    model_name: str | None = None
    model_version: str | None = None
    language: str | None = None
    pipeline_version: str | None = None
    processed_at: datetime | None = None

    @model_validator(mode="after")
    def _only_user_facing_errors(self):
        # The worker may store raw exception text here (US-11, NFR-6).
        self.error_message = public_error_message(
            self.error_message, self.status, DOCUMENT_FAILED_MESSAGE
        )
        return self


class DocumentStarUpdate(BaseModel):
    """star or unstar a document the caller owns (us-109)."""

    starred: bool


class DocumentRename(BaseModel):
    """A new display name (US-39). Storage is keyed by id, so only the name
    shown to the user changes."""

    filename: str = Field(max_length=255)

    @field_validator("filename")
    @classmethod
    def _sensible_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be empty")
        if any(char in value for char in "/\\") or any(
            ord(char) < 32 or ord(char) == 127 for char in value
        ):
            raise ValueError("Name cannot contain slashes or control characters")
        return value


class SetDocumentPasswordRequest(BaseModel):
    password: str = Field(min_length=1, max_length=1024)
    validate: bool = True


class DocumentDetail(DocumentOut):
    jobs: list[JobOut] = []
    pages: list[PageOut] = []
    models: list[ModelUsage] = []


class UploadAccepted(BaseModel):
    """One accepted file. Bulk upload returns a list of these (backlog #8)."""

    document_id: UUID
    job_id: UUID
    task_id: str
    filename: str
    file_size_bytes: int
    # The document's processing status after the upload: normally "queued";
    # "failed" when the file was stored but processing could not be started,
    # with the reason in ``message``.
    status: str = "queued"
    message: str | None = None


class DuplicateOf(BaseModel):
    """The caller's own document that an upload was identical to (US-79).

    Only ever describes a document the caller owns, so naming it discloses
    nothing new. ``status`` lets the client suggest reprocessing a copy that
    failed instead of storing the file again.
    """

    document_id: UUID
    filename: str
    status: str | None = None


class UploadRejected(BaseModel):
    """One file that was not accepted, so a bulk upload can report per file."""

    filename: str
    reason: str
    # True when the problem was on our side and may clear up (e.g. storage
    # briefly unavailable), so the client can offer "Retry". False for
    # problems with the file itself, which retrying cannot fix.
    retryable: bool = False
    # Set when the file was refused only because the caller already has an
    # identical one (US-79). Sending it again with ``allow_duplicate`` stores
    # a second copy.
    duplicate_of: DuplicateOf | None = None


class UploadResponse(BaseModel):
    accepted: list[UploadAccepted] = []
    rejected: list[UploadRejected] = []


class BulkDocumentRequest(BaseModel):
    """The ids of the documents a bulk operation applies to."""

    document_ids: list[UUID] = Field(min_length=1, max_length=100)


class BulkItemResult(BaseModel):
    """The outcome of one document in a bulk operation.

    ``ok`` is False with a reason in ``message`` when this document could not
    be acted on (e.g. processing was saving its results, or a job is still
    running), so one busy document does not block the rest of the batch.
    """

    document_id: UUID
    ok: bool
    message: str | None = None


class BatchProgress(BaseModel):
    """How far the files uploaded together in one run have got (US-31).

    Counted from the documents' current statuses every time, never cached, so
    the numbers are right even after the page was closed and reopened. Each
    file keeps its own job: a failed one is just counted under ``failed``.
    """

    batch_id: UUID
    total: int
    queued: int
    processing: int
    completed: int
    failed: int
    canceled: int
    created_at: datetime | None = None
    # When every file was last seen in a final state (US-60); None while any
    # file is still queued or processing.
    completed_at: datetime | None = None


class BatchSummary(BatchProgress):
    """A batch's counts plus whether it has finished receiving files (US-114).

    ``sealed`` is false while files of the same upload run can still join,
    so a batch whose files so far are all final may still be running.
    """

    sealed: bool = False


class BatchList(BaseModel):
    """One page of the caller's upload batches, newest first (US-114).

    ``total`` is how many batches the caller has in all. ``next_cursor`` is
    set when there are older batches; send it back as ``before`` to get them.
    """

    batches: list[BatchSummary]
    total: int
    limit: int
    next_cursor: str | None = None


class BatchDocument(BaseModel):
    """One file of an upload batch: enough to show its status and link to it."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    status: str | None = None
    error_message: str | None = None
    created_at: datetime | None = None

    @model_validator(mode="after")
    def _only_user_facing_errors(self):
        # The worker may store raw exception text here (US-11, NFR-6).
        self.error_message = public_error_message(
            self.error_message, self.status, DOCUMENT_FAILED_MESSAGE
        )
        return self


class BatchDocuments(BaseModel):
    """One page of a batch's files, in the order they were uploaded (US-114).

    ``summary`` counts every file of the batch, whichever page this is.
    """

    batch_id: UUID
    created_at: datetime | None = None
    documents: list[BatchDocument]
    summary: BatchSummary
    limit: int
    offset: int


class BatchSealed(BaseModel):
    """The run has finished sending its files (US-60)."""

    batch_id: UUID
    sealed_at: datetime


class BatchAcknowledge(StrictModel):
    """Notifications the browser has shown, so they are never offered again."""

    batch_ids: list[UUID] = Field(min_length=1, max_length=50)


class BatchAcknowledged(BaseModel):
    """The batches this request marked as announced."""

    acknowledged: list[UUID]


class BatchNotification(BaseModel):
    """One finished batch, announced once (US-60): how its files ended up."""

    batch_id: UUID
    total: int
    completed: int
    failed: int
    canceled: int
    created_at: datetime | None = None
    completed_at: datetime | None = None


class BatchNotifications(BaseModel):
    """Newly finished batches, plus how many unannounced ones are left.

    Every batch in ``notifications`` is leased to this request: other tabs
    are not offered it unless the lease expires without an acknowledgement.
    ``pending`` (unannounced batches still running, unsealed, or leased but
    unacknowledged) lets the browser stop checking once it reaches 0.
    """

    notifications: list[BatchNotification]
    pending: int
