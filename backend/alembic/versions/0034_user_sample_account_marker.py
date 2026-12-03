"""users.is_sample_account, a permanent marker on the development sample accounts

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-01

NFR-23. The sample accounts (admin@yarrow.local, user@yarrow.local) have
published passwords and must never work outside development. Recognizing
them by email alone is not enough: account settings can change both the
email and the password, after which the row looks like a real account while
keeping its admin flag. The seed script now sets this marker, and login and
token use refuse a marked account outside development.

Rows that were seeded before the marker existed are marked here, by the one
thing that confirms a seed identity: a documented sample email. Nothing
else is marked. In particular an account is NOT marked for having a
documented password under another email: that can be a real person's
account, the marker is permanent, and it would lock them out of production
for good. Such an account is already refused at login outside development
until its password is reset, which is recoverable.

A sample account seeded before this migration and then given a new email
cannot be told apart from a real account by anything in the database. That
is why docs/deployment.md says a deployed database must be created fresh
and never promoted from development.
"""

import sqlalchemy as sa

from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

# Literals on purpose: a migration must keep meaning what it meant when it
# was written, so it does not import the application's current list.
SAMPLE_EMAILS = ("admin@yarrow.local", "user@yarrow.local")

# Fixed literals, so the statement has no parameters and is also valid when
# the migration is rendered as SQL in offline (--sql) mode.
MARK_BY_EMAIL = sa.text(
    "UPDATE users SET is_sample_account = true WHERE lower(email) IN ("
    + ", ".join(f"'{email}'" for email in SAMPLE_EMAILS)
    + ")"
)


def mark_existing_sample_accounts(connection) -> None:
    """Set the marker on rows that were seeded before it existed."""
    connection.execute(MARK_BY_EMAIL)


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "is_sample_account",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.execute(MARK_BY_EMAIL)


def downgrade() -> None:
    op.drop_column("users", "is_sample_account")
