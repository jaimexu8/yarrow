import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, Integer, String, false
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from .base import Base


class Document(Base):
    __tablename__ = "documents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    filename = Column(String, nullable=False)
    file_size_bytes = Column(BigInteger, nullable=False)
    file_type = Column(String, nullable=False)
    storage_key = Column(String, nullable=False)
    pdf_password = Column(String, nullable=True)
    page_count = Column(Integer)
    status = Column(
        String, default="queued"
    )  # queued, processing, completed, failed, canceled
    error_message = Column(String)
    # Chosen by the client for each file and resent on retries (US-7/US-8).
    # If an upload's response is lost, retrying with the same id returns the
    # document already stored instead of creating a duplicate. Unique per
    # owner (index in migration 0006).
    client_upload_id = Column(String)
    # null means unfiled. deleting the folder leaves the document in place.
    folder_id = Column(
        UUID(as_uuid=True),
        ForeignKey("folders.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The upload run this file was part of (US-31); NULL for documents
    # uploaded before batches existed or sent without a batch id.
    batch_id = Column(UUID(as_uuid=True), ForeignKey("batches.id"), index=True)
    # sha256 of the stored bytes, hex (US-79). Lets an upload be compared with
    # the owner's existing documents to warn about an identical file. NULL for
    # documents uploaded before the column existed. Indexed with owner_id in
    # migration 0017; not unique, because "Upload anyway" keeps a second copy.
    content_sha256 = Column(String(64))
    model_name = Column(String(128))
    model_version = Column(String(64))
    # ISO 639-1 code from US-87 language detection; null until processing
    # records one.
    language = Column(String(16))
    pipeline_version = Column(String(64))
    processed_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    # When set, the document is in trash. Cleared on restore. Rows and
    # files stay until permanent purge after 7 days.
    deleted_at = Column(DateTime)
    # the owner marked this as important (us-109). false until they star it.
    starred = Column(
        Boolean, default=False, server_default=false(), nullable=False
    )

    owner = relationship("User")
    folder = relationship("Folder", back_populates="documents")
