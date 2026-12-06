"""admin_actions table, a log of who changed which account (nfr-22)

Revision ID: 0035_admin_actions
Revises: 0034
Create Date: 2026-12-06

one row per disable, enable, promote, demote, or delete. emails and names
are copied onto the row so a later account delete still leaves a readable
log. user ids are cleared if that user is later removed.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0035_admin_actions"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_actions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("admin_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("admin_email", sa.String(), nullable=False),
        sa.Column("admin_name", sa.String(), nullable=True),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("target_account_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("target_email", sa.String(), nullable=False),
        sa.Column("target_name", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["admin_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["target_account_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_admin_actions_admin_id", "admin_actions", ["admin_id"])
    op.create_index(
        "ix_admin_actions_target_account_id",
        "admin_actions",
        ["target_account_id"],
    )
    op.create_index(
        "ix_admin_actions_created_at", "admin_actions", ["created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_admin_actions_created_at", table_name="admin_actions")
    op.drop_index(
        "ix_admin_actions_target_account_id", table_name="admin_actions"
    )
    op.drop_index("ix_admin_actions_admin_id", table_name="admin_actions")
    op.drop_table("admin_actions")
