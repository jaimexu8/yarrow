import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID

from .base import Base


class AdminAction(Base):
    """one row per admin account change (nfr-22).

    emails and names are copied at write time so a later delete still leaves
    a readable log. ids are set to null if that user is later removed.
    """

    __tablename__ = "admin_actions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    admin_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
    )
    admin_email = Column(String, nullable=False)
    admin_name = Column(String)
    # disable, enable, promote, demote, or delete
    action = Column(String(16), nullable=False)
    target_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
    )
    target_email = Column(String, nullable=False)
    target_name = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
