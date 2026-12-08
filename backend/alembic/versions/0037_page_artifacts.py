"""page artifact region types and is_artifact marker

Revision ID: 0037_page_artifacts
Revises: 0036_merge_heads
Create Date: 2026-12-08

US-88: store repeated headers, footers, and page numbers as page artifacts.
"""

import sqlalchemy as sa

from alembic import op

revision = "0037_page_artifacts"
down_revision = "0036_merge_heads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ADD VALUE cannot run inside a transaction on some PostgreSQL versions.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE region_type_enum ADD VALUE IF NOT EXISTS 'footer'")
        op.execute("ALTER TYPE region_type_enum ADD VALUE IF NOT EXISTS 'page_number'")

    op.add_column(
        "regions",
        sa.Column(
            "is_artifact",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.execute(
        "UPDATE regions SET region_type = 'paragraph' "
        "WHERE region_type IN ('footer', 'page_number')"
    )
    op.execute("UPDATE regions SET is_artifact = false WHERE is_artifact IS TRUE")
    op.drop_column("regions", "is_artifact")
