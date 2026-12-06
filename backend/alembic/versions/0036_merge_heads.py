"""merge announcement and document-view alembic heads

Revision ID: 0036_merge_heads
Revises: 0035_announcements, 0035_document_views
Create Date: 2026-12-06

us-108 and us-112 both merged the earlier 0035 revisions, so main had two
heads. this empty revision joins them.
"""

revision = "0036_merge_heads"
down_revision = ("0035_announcements", "0035_document_views")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
