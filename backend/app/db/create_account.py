"""Create one real account: the safe way to seed staging or production.

    python -m app.db.create_account admin@example.edu --admin

The password is never a command-line argument (those end up in shell history
and process listings). It is read from the YARROW_ACCOUNT_PASSWORD
environment variable, or asked for at the terminal when that is unset.

Unlike ``app.db.seed`` this works in every environment, because nothing
about the account is published: the caller chooses the email and password.
The sample accounts' emails and documented passwords are refused.
"""

import argparse
import asyncio
import getpass
import os
import sys

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from yarrow_db.models import User
from yarrow_db.session import get_async_session_maker

from app.core.sample_accounts import is_sample_credential
from app.core.security import get_password_hash
from app.schemas import UserCreate

PASSWORD_ENV_VAR = "YARROW_ACCOUNT_PASSWORD"


class AccountNotCreatedError(RuntimeError):
    """The account was refused; the message says why."""


async def create_account(
    session: AsyncSession, email: str, password: str, *, is_admin: bool = False
) -> User:
    """Insert a verified, active account in ``session``; the caller commits.

    Applies the same email and password rules as sign-up. The row is flushed
    here, so a duplicate email is reported by this function however it comes
    about, and never as a database error.
    """
    try:
        valid = UserCreate(email=email, password=password)
    except ValidationError as error:
        # Only the rule that failed: the default message echoes the input,
        # which here would be the password.
        reasons = "; ".join(
            f"{item['loc'][0]}: {item['msg']}" for item in error.errors()
        )
        raise AccountNotCreatedError(f"Invalid account details ({reasons}).") from None
    if is_sample_credential(valid.email, valid.password):
        raise AccountNotCreatedError(
            "Refusing to create an account with a development sample "
            "account's email or documented default password."
        )
    duplicate = AccountNotCreatedError(f"An account for {valid.email} already exists.")
    existing = await session.execute(select(User).where(User.email == valid.email))
    if existing.scalars().first() is not None:
        raise duplicate

    user = User(
        email=valid.email,
        hashed_password=get_password_hash(valid.password),
        is_admin=is_admin,
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:
        # Another process created the same email between the query above and
        # this insert. The database error is dropped (``from None``): its
        # text includes the statement's parameters, which are the email and
        # the password hash.
        await session.rollback()
        raise duplicate from None
    return user


async def _run(email: str, password: str, is_admin: bool) -> None:
    async with get_async_session_maker()() as session:
        user = await create_account(session, email, password, is_admin=is_admin)
        await session.commit()
        role = "admin" if user.is_admin else "user"
        print(f"Created {role} account {user.email}.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create one Yarrow account.")
    parser.add_argument("email")
    parser.add_argument("--admin", action="store_true", help="grant admin rights")
    args = parser.parse_args(argv)

    password = os.environ.get(PASSWORD_ENV_VAR) or getpass.getpass("Password: ")
    try:
        asyncio.run(_run(args.email, password, args.admin))
    except AccountNotCreatedError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
