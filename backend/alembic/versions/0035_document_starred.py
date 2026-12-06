"""documents.starred, so a user can mark important files (US-109)

Revision ID: 0035_starred
Revises: 0034
Create Date: 2026-12-06

false for every existing row. starring is per document, not per viewer.
"""

import sqlalchemy as sa

from alembic import op

revision = "0035_starred"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column(
            "starred",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("documents", "starred")
