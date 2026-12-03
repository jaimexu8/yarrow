"""DEVELOPMENT-ONLY sample accounts (NFR-23).

These two accounts and their passwords are published in the README so that
anyone running the project locally can sign in. That also makes them public
knowledge, so they are confined to development:

* ``app.db.seed`` creates them only when ENVIRONMENT=development and
  refuses to run otherwise.
* The seed marks each row it creates (``users.is_sample_account``). The
  marker is permanent, so a sample account stays recognizable after its
  email and password are changed in account settings.
* Login and token use reject them outside development even if such rows
  exist, for example in a database that was first set up in development:
  by the marker, by the sample emails, and by the documented passwords on
  any account.
* A documented password is refused wherever a password is checked outside
  development, including the password confirmation for profile changes and
  account deletion. An account that still has one can do nothing until its
  password is reset by email.

Real deployments get their accounts from ``python -m app.db.create_account``
(see docs/deployment.md).
"""

from dataclasses import dataclass

from yarrow_db.deployment import DEVELOPMENT

from app.core.config import settings


@dataclass(frozen=True)
class SampleAccount:
    email: str
    password: str
    is_admin: bool


# Development only. Never reuse these passwords for a real account.
DEVELOPMENT_SAMPLE_ACCOUNTS = (
    SampleAccount("admin@yarrow.local", "admin123", is_admin=True),
    SampleAccount("user@yarrow.local", "user123", is_admin=False),
)

SAMPLE_ACCOUNT_EMAILS = frozenset(a.email for a in DEVELOPMENT_SAMPLE_ACCOUNTS)
SAMPLE_ACCOUNT_PASSWORDS = frozenset(a.password for a in DEVELOPMENT_SAMPLE_ACCOUNTS)


def sample_accounts_allowed() -> bool:
    """Sample accounts exist only where ENVIRONMENT is development."""
    return settings.ENVIRONMENT == DEVELOPMENT


def is_sample_credential(email: str, password: str) -> bool:
    """True for a sample account's email or any documented default password.

    Either one alone is enough: the email identifies a seeded row whatever
    its password is now, and a documented password is unsafe on any account.
    ``email`` must already be normalized.
    """
    return email in SAMPLE_ACCOUNT_EMAILS or password in SAMPLE_ACCOUNT_PASSWORDS


def is_blocked_sample_password(password: str) -> bool:
    """Whether a NEW password must be refused in this environment.

    Sign-up, password reset and password change use this, so that nobody can
    choose a password that login would then reject.
    """
    return not sample_accounts_allowed() and password in SAMPLE_ACCOUNT_PASSWORDS


def is_blocked_sample_login(email: str, password: str) -> bool:
    """Whether login must refuse these credentials in this environment."""
    return not sample_accounts_allowed() and is_sample_credential(email, password)


def is_blocked_sample_account(user) -> bool:
    """Whether this stored account must be refused in this environment.

    True outside development for a row the seed marked, whatever its email
    and password are now, and for a row that still has a sample email.
    """
    return not sample_accounts_allowed() and (
        bool(user.is_sample_account) or user.email in SAMPLE_ACCOUNT_EMAILS
    )
