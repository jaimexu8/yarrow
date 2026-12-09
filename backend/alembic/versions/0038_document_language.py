"""add documents.language for OCR language detection

Revision ID: 0038_document_language
Revises: 0037_page_artifacts
Create Date: 2026-12-09

US-87: record the detected document language next to model metadata.
"""

import sqlalchemy as sa

from alembic import op

revision = "0038_document_language"
down_revision = "0037_page_artifacts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("language", sa.String(length=16), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("documents", "language")
