import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID

from .base import Base


class SavedSearch(Base):
    """a named search the user can run again (us-111)."""

    __tablename__ = "saved_searches"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(80), nullable=False)
    query = Column(Text, nullable=False, default="")
    # date_from, date_to, file_type, sort, scope, confidence_query
    filters = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


Index(
    "uq_saved_searches_owner_lower_name",
    SavedSearch.owner_id,
    func.lower(SavedSearch.name),
    unique=True,
)
