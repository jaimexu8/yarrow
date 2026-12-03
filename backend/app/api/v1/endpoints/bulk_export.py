"""POST /documents/bulk-export: several documents' exports in one ZIP (US-115)."""

import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from yarrow_db.models import User

from app.core.database import get_db
from app.core.security import get_current_user
from app.deps import DocumentAccess
from app.schemas.export import (
    BulkExportBlockedDocument,
    BulkExportError,
    BulkExportErrorResponse,
    BulkExportRequest,
    ExportFormat,
)
from app.schemas.parsed import DocumentTree
from app.services import bulk_export
from app.services.bulk_export import (
    ArchiveTooLargeError,
    ZipSpool,
    blocked_reason,
    entry_stem,
    resolve_documents,
    stored_text_bytes,
)
from app.services.document_tree import load_document_tree
from app.services.export import content_disposition, export_chunks

router = APIRouter()
logger = logging.getLogger(__name__)


def _rejection(status_code: int, error: BulkExportError) -> HTTPException:
    return HTTPException(status_code=status_code, detail=error.model_dump(mode="json"))


def _megabytes(size: int) -> str:
    return f"{size / (1024 * 1024):g} MB"


async def _exportable(
    db: AsyncSession, user_id: uuid.UUID, document_ids: list[uuid.UUID]
) -> list[DocumentAccess]:
    """The selection, if all of it can be exported right now; else the refusal.

    Ownership comes first, so an id that is unknown, someone else's or only
    shared with the caller answers the same 404 whatever else is wrong with
    the request. Then the count,
    then whether every document has finished processing.
    """
    accesses = await resolve_documents(db, user_id, document_ids)
    if accesses is None:
        # Deliberately silent about which id and why: a missing document and
        # someone else's look the same from outside.
        raise _rejection(
            status.HTTP_404_NOT_FOUND,
            BulkExportError(
                detail="One or more of the selected documents could not be found.",
                code="DOCUMENTS_NOT_FOUND",
            ),
        )

    if len(document_ids) > bulk_export.MAX_DOCUMENTS:
        raise _rejection(
            status.HTTP_413_CONTENT_TOO_LARGE,
            BulkExportError(
                detail=(
                    f"You can export up to {bulk_export.MAX_DOCUMENTS} documents "
                    f"at once, and {len(document_ids)} are selected. Select fewer "
                    "documents and try again."
                ),
                code="BULK_EXPORT_TOO_MANY_DOCUMENTS",
            ),
        )

    blocked = [
        BulkExportBlockedDocument(
            document_id=access.document.id,
            filename=access.document.filename,
            status=access.document.status,
            reason=blocked_reason(access.document.status),
        )
        for access in accesses
        if access.document.status != "completed"
    ]
    if blocked:
        count = len(blocked)
        raise _rejection(
            status.HTTP_409_CONFLICT,
            BulkExportError(
                detail=(
                    "1 selected document has not finished processing, so it "
                    "cannot be exported yet."
                    if count == 1
                    else f"{count} selected documents have not finished "
                    "processing, so they cannot be exported yet."
                ),
                code="DOCUMENTS_NOT_PROCESSED",
                documents=blocked,
            ),
        )
    return accesses


def _write_entry(
    spool: ZipSpool, tree: DocumentTree, export_format: ExportFormat, stem: str
) -> None:
    """Render one document and write it into the archive.

    Runs in the thread pool: rendering a large document is CPU work that
    would otherwise hold up every other request on this worker.
    """
    # Same serializer and options as GET /documents/{id}/export.
    extension, pieces = export_chunks(tree, export_format, False)
    spool.add(stem, extension, pieces)


@router.post(
    "/bulk-export",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"application/zip": {}}},
        404: {"model": BulkExportErrorResponse},
        409: {"model": BulkExportErrorResponse},
        413: {"model": BulkExportErrorResponse},
    },
)
async def bulk_export_documents(
    body: BulkExportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Download the extracted content of several documents as one ZIP.

    All or nothing: the archive is only built when every selected document is
    the caller's own and has finished processing. A document shared with the
    caller is refused here, though they can still export it on its own. Each
    file inside is exactly what the single-document export returns for that
    format.

    Known limits. The documents are read one after another without a
    repeatable-read snapshot, so the archive is not one instant of the
    database; the selection is checked again after building instead. And each
    document is loaded whole before it is written, so one document with very
    large tables is held in memory at once, whatever the archive budget.
    """
    # A repeated id would only produce the same file twice.
    document_ids = list(dict.fromkeys(body.document_ids))
    accesses = await _exportable(db, current_user.id, document_ids)

    export_format = body.format
    spool = ZipSpool()
    try:
        # For JSON the stored text is a floor on the export's size, so a
        # selection that cannot fit is refused before any of it is loaded.
        floors = (
            await stored_text_bytes(db, document_ids)
            if export_format is ExportFormat.JSON
            else {}
        )
        if sum(floors.values()) > bulk_export.MAX_TOTAL_BYTES:
            raise ArchiveTooLargeError
        for access in accesses:
            document = access.document
            floor = floors.get(document.id, 0)
            if spool.content_bytes + floor > bulk_export.MAX_TOTAL_BYTES:
                raise ArchiveTooLargeError
            tree = await load_document_tree(
                db, access, include_warnings=export_format is ExportFormat.JSON
            )
            # A bulk export carries each document's text and tables, not its
            # figure images. Without the image there is nothing for a figure
            # to point at, and its storage key must not be written out.
            for page in tree.pages:
                for region in page.regions:
                    region.image_key = None
            stem = entry_stem(document.filename, f"document-{document.id}")
            await run_in_threadpool(_write_entry, spool, tree, export_format, stem)
            del tree
        await run_in_threadpool(spool.finish)

        # Building took time, and the selection was only checked before it. A
        # document trashed, given to someone else or reprocessed since must
        # not leave in this archive, so the whole selection is checked again
        # against what the database says now. Nothing has been sent yet.
        await _exportable(db, current_user.id, document_ids)
        # The archive is complete. End the read transaction so the connection
        # goes back to the pool now, not when a slow download finishes.
        await db.commit()
    except ArchiveTooLargeError:
        spool.close()
        raise _rejection(
            status.HTTP_413_CONTENT_TOO_LARGE,
            BulkExportError(
                detail=(
                    "The selected documents are too large to export together "
                    f"(the limit is {_megabytes(bulk_export.MAX_TOTAL_BYTES)} of "
                    "exported content). Select fewer documents and try again."
                ),
                code="BULK_EXPORT_TOO_LARGE",
            ),
        ) from None
    except BaseException:
        spool.close()
        raise

    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return StreamingResponse(
        spool.chunks(),
        media_type="application/zip",
        headers={
            "Content-Disposition": content_disposition(
                f"yarrow-export-{export_format.value}-{stamp}.zip"
            ),
            "Content-Length": str(spool.size),
        },
    )
