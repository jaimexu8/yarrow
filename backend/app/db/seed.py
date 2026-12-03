"""Create the DEVELOPMENT-ONLY sample accounts.

    python -m app.db.seed

Works only with ENVIRONMENT=development (the default). In staging and
production it creates nothing and exits with an error; use
``python -m app.db.create_account`` there instead (docs/deployment.md).
"""

import asyncio
import sys

from sqlalchemy.ext.asyncio import AsyncSession
from yarrow_db.models import User
from yarrow_db.session import get_async_session_maker

from app.core.config import settings
from app.core.sample_accounts import (
    DEVELOPMENT_SAMPLE_ACCOUNTS,
    sample_accounts_allowed,
)
from app.core.security import get_password_hash


class SeedRefusedError(RuntimeError):
    """Sample accounts were requested outside development."""


def ensure_sample_accounts_allowed() -> None:
    if not sample_accounts_allowed():
        raise SeedRefusedError(
            "Refusing to seed: the sample accounts have publicly documented "
            "passwords and are for development only, but ENVIRONMENT="
            f"{settings.ENVIRONMENT}. No accounts were created. Create real "
            "accounts with `python -m app.db.create_account` "
            "(see docs/deployment.md)."
        )


async def create_sample_accounts(session: AsyncSession) -> list[User]:
    """Add the sample accounts to ``session``; the caller commits.

    The environment is checked here, next to the inserts, so no caller can
    create these accounts outside development.
    """
    ensure_sample_accounts_allowed()
    users = [
        User(
            email=account.email,
            hashed_password=get_password_hash(account.password),
            is_admin=account.is_admin,
            is_active=True,
            is_verified=True,
            # Permanent: survives a later change of email and password, so
            # the row can never pass for a real account (NFR-23).
            is_sample_account=True,
        )
        for account in DEVELOPMENT_SAMPLE_ACCOUNTS
    ]
    session.add_all(users)
    return users


async def seed():
    # Checked before connecting, so a refusal does not depend on the database.
    ensure_sample_accounts_allowed()
    async_session = get_async_session_maker()

    async with async_session() as session:
        await create_sample_accounts(session)
        await session.commit()
        print("Database seeded with development-only sample users.")


if __name__ == "__main__":
    try:
        asyncio.run(seed())
    except SeedRefusedError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
