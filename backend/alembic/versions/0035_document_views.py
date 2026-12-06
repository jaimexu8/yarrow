"""document_views, when each user last opened a document (US-112)

Revision ID: 0035_document_views
Revises: 0035_admin_actions, 0035_document_notes, 0035_starred, 0035_saved_searches
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0035_document_views"
down_revision = (
    "0035_admin_actions",
    "0035_document_notes",
    "0035_starred",
    "0035_saved_searches",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_views",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("viewed_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", "document_id"),
    )
    op.create_index(
        "ix_document_views_document_id", "document_views", ["document_id"]
    )
    op.create_index(
        "ix_document_views_viewed_at", "document_views", ["viewed_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_document_views_viewed_at", table_name="document_views")
    op.drop_index("ix_document_views_document_id", table_name="document_views")
    op.drop_table("document_views")
