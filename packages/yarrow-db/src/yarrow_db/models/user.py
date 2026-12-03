import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, Column, DateTime, Integer, String, false
from sqlalchemy.dialects.postgresql import UUID

from .base import Base


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String, unique=True, index=True, nullable=False)
    name = Column(String)
    hashed_password = Column(String, nullable=False)
    is_admin = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)
    is_verified = Column(Boolean, default=False)
    # NFR-23. True only for the development sample accounts created by
    # backend/app/db/seed.py. It is permanent: no endpoint clears it, so the
    # row stays recognizable after its email and password are changed. Login
    # and token use refuse a marked account outside development.
    is_sample_account = Column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    # Email verification (US-1): a short code sent by email, stored hashed,
    # valid until verification_expires_at.
    verification_token = Column(String)
    verification_expires_at = Column(DateTime)
    # Abuse limits on verification (US-1): wrong guesses against the current
    # code, and how many codes were sent in the current one-hour window.
    verification_attempts = Column(Integer, default=0, nullable=False)
    verification_sent_at = Column(DateTime)
    verification_send_count = Column(Integer, default=0, nullable=False)
    verification_window_started_at = Column(DateTime)
    # Password reset (US-67): single-use token, stored hashed, with an expiry.
    reset_token = Column(String)
    reset_token_expires_at = Column(DateTime)
    # Recorded in every access token at sign-in. A password reset increments
    # it, so every existing session, including an attacker's, stops working.
    session_version = Column(Integer, default=0, nullable=False)
    storage_used_bytes = Column(BigInteger, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
