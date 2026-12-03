"""NFR-23: sample accounts are development-only.

Acceptance criterion 2: in production, demo users and documented default
passwords are not created or accepted.
Acceptance criterion 4: in development, the explicitly marked sample
accounts can still be created and used.
"""

import asyncio
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool
from yarrow_db.config import db_settings
from yarrow_db.models import User

from app.core import sample_accounts
from app.core.config import settings
from app.core.sample_accounts import (
    DEVELOPMENT_SAMPLE_ACCOUNTS,
    SAMPLE_ACCOUNT_EMAILS,
    is_blocked_sample_login,
)
from app.core.security import create_access_token, get_password_hash
from app.db import seed as seed_module
from app.db.create_account import AccountNotCreatedError, create_account
from app.db.seed import SeedRefusedError, create_sample_accounts
from tests.conftest import DEFAULT_PASSWORD, unique_email

DEPLOYED = ["staging", "production"]
NEW_PASSWORD = "a-brand-new-passphrase"
MIGRATION_0034 = (
    Path(__file__).resolve().parents[2]
    / "alembic"
    / "versions"
    / "0034_user_sample_account_marker.py"
)


def bearer(user: User) -> dict[str, str]:
    """A token for ``user`` issued in the environment that is set right now,
    which is what a successful login there would hand out."""
    token = create_access_token({"sub": str(user.id), "sv": user.session_version})
    return {"Authorization": f"Bearer {token}"}


async def add_user(db_session, password: str, **fields) -> User:
    user = User(
        email=fields.pop("email", None) or unique_email(),
        hashed_password=get_password_hash(password),
        is_active=True,
        is_verified=True,
        **fields,
    )
    db_session.add(user)
    await db_session.commit()
    return user


@pytest.fixture
def environment(monkeypatch):
    """Switch the running app's ENVIRONMENT for one test."""

    def _set(name: str) -> None:
        monkeypatch.setattr(settings, "ENVIRONMENT", name)

    return _set


async def sample_account_count(db_session) -> int:
    result = await db_session.execute(
        select(func.count())
        .select_from(User)
        .where(User.email.in_(SAMPLE_ACCOUNT_EMAILS))
    )
    return result.scalar_one()


async def insert_sample_rows(db_session) -> None:
    """Rows as a development seed would have left them, written directly so
    the test does not depend on the seed's own guard."""
    for account in DEVELOPMENT_SAMPLE_ACCOUNTS:
        db_session.add(
            User(
                email=account.email,
                hashed_password=get_password_hash(account.password),
                is_admin=account.is_admin,
                is_active=True,
                is_verified=True,
            )
        )
    await db_session.commit()


class TestProductionHasNoDemoUsers:
    @pytest.mark.parametrize("name", DEPLOYED)
    async def test_seeding_creates_no_demo_users(self, db_session, environment, name):
        environment(name)

        with pytest.raises(SeedRefusedError, match="development only"):
            await create_sample_accounts(db_session)
        await db_session.commit()

        assert await sample_account_count(db_session) == 0

    async def test_seed_refuses_before_opening_the_database(
        self, environment, monkeypatch
    ):
        environment("production")

        def no_database():
            raise AssertionError("the seed must refuse before it connects")

        monkeypatch.setattr(seed_module, "get_async_session_maker", no_database)

        with pytest.raises(SeedRefusedError, match="ENVIRONMENT=production"):
            await seed_module.seed()

    @pytest.mark.parametrize("name", DEPLOYED)
    async def test_existing_demo_rows_cannot_log_in(
        self, db_session, login, environment, name
    ):
        await insert_sample_rows(db_session)
        environment(name)

        for account in DEVELOPMENT_SAMPLE_ACCOUNTS:
            response = await login(account.email, account.password)
            # Indistinguishable from a wrong password.
            assert response.status_code == 401
            assert response.json()["detail"] == "Incorrect email or password"

    async def test_documented_default_password_is_refused_on_any_account(
        self, db_session, login, environment
    ):
        email = unique_email()
        db_session.add(
            User(
                email=email,
                hashed_password=get_password_hash("admin123"),
                is_active=True,
                is_verified=True,
            )
        )
        await db_session.commit()
        environment("production")

        assert (await login(email, "admin123")).status_code == 401

    async def test_real_accounts_still_log_in(
        self, register, verify, login, environment
    ):
        payload, _ = await register()
        await verify(payload["email"])
        environment("production")

        response = await login(payload["email"], payload["password"])

        assert response.status_code == 200
        assert response.json()["access_token"]


class TestOldSampleTokensStopWorking:
    """A token issued while the deployment was in development mode."""

    async def test_sample_account_token_is_refused_outside_development(
        self, client, db_session, login, environment
    ):
        environment("development")
        await insert_sample_rows(db_session)
        account = DEVELOPMENT_SAMPLE_ACCOUNTS[0]
        token = (await login(account.email, account.password)).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200

        environment("production")

        response = await client.get("/api/v1/auth/me", headers=headers)
        assert response.status_code == 401
        assert response.json()["detail"] == "Could not validate credentials"

    async def test_real_account_token_keeps_working(
        self, client, register, verify, login, environment
    ):
        payload, _ = await register()
        await verify(payload["email"])
        environment("production")
        token = (await login(payload["email"], payload["password"])).json()[
            "access_token"
        ]

        response = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
        )

        assert response.status_code == 200

    @pytest.mark.parametrize("name", DEPLOYED)
    async def test_development_token_of_a_real_account_is_refused_after_promotion(
        self, client, auth_headers, environment, name
    ):
        """Finding 4: no session crosses from development into a deployment,
        whoever it belongs to. The user signs in again under deployed rules."""
        assert (
            await client.get("/api/v1/auth/me", headers=auth_headers)
        ).status_code == 200

        environment(name)

        response = await client.get("/api/v1/auth/me", headers=auth_headers)
        assert response.status_code == 401
        assert response.json()["detail"] == "Could not validate credentials"

    async def test_staging_token_is_not_a_production_token(
        self, client, db_session, environment
    ):
        user = await add_user(db_session, DEFAULT_PASSWORD)
        environment("staging")
        headers = bearer(user)
        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200

        environment("production")

        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401

    async def test_development_accepts_tokens_as_before(
        self, client, db_session, environment
    ):
        """Development is unchanged: it does not look at where a token was
        issued, so existing local sessions keep working."""
        user = await add_user(db_session, DEFAULT_PASSWORD)
        environment("staging")
        headers = bearer(user)

        environment("development")

        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200


class TestRenamedSampleAdminSurvivesNothing:
    """Finding 3: the seed's marker outlives a change of email and password."""

    async def renamed_admin(self, client, db_session, login) -> tuple[User, str]:
        """Seed in development, then rename the admin and change its
        password through the real account settings endpoint."""
        users = await create_sample_accounts(db_session)
        await db_session.commit()
        admin = next(user for user in users if user.is_admin)
        sample = DEVELOPMENT_SAMPLE_ACCOUNTS[0]
        token = (await login(sample.email, sample.password)).json()["access_token"]
        new_email = unique_email("totally-real-admin")

        response = await client.put(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "name": "Real Admin",
                "email": new_email,
                "current_password": sample.password,
                "password": NEW_PASSWORD,
            },
        )

        assert response.status_code == 204, response.text
        assert (await login(new_email, NEW_PASSWORD)).status_code == 200
        return admin, new_email

    async def test_seed_marks_the_rows_it_creates(self, db_session, environment):
        environment("development")

        users = await create_sample_accounts(db_session)
        await db_session.commit()

        assert [user.is_sample_account for user in users] == [True, True]

    async def test_real_accounts_are_not_marked(self, db_session, register):
        payload, _ = await register()
        created = await create_account(db_session, unique_email(), DEFAULT_PASSWORD)
        await db_session.commit()
        registered = (
            await db_session.execute(select(User).where(User.email == payload["email"]))
        ).scalar_one()

        assert registered.is_sample_account is False
        assert created.is_sample_account is False

    async def test_renaming_does_not_remove_the_marker(
        self, client, db_session, login, environment
    ):
        environment("development")

        admin, new_email = await self.renamed_admin(client, db_session, login)

        await db_session.refresh(admin)
        assert admin.email == new_email
        assert admin.email not in SAMPLE_ACCOUNT_EMAILS
        assert admin.is_admin and admin.is_sample_account

    @pytest.mark.parametrize("name", DEPLOYED)
    async def test_renamed_admin_cannot_log_in_after_promotion(
        self, client, db_session, login, environment, name
    ):
        environment("development")
        _, new_email = await self.renamed_admin(client, db_session, login)

        environment(name)

        response = await login(new_email, NEW_PASSWORD)
        assert response.status_code == 401
        assert response.json()["detail"] == "Incorrect email or password"

    @pytest.mark.parametrize("name", DEPLOYED)
    async def test_renamed_admin_token_is_refused_after_promotion(
        self, client, db_session, login, environment, name
    ):
        """Even a token that is otherwise valid for this deployment (right
        key, right environment claim, right session version)."""
        environment("development")
        admin, _ = await self.renamed_admin(client, db_session, login)

        environment(name)
        headers = bearer(admin)

        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401
        admin_only = await client.get("/api/v1/admin/stats", headers=headers)
        assert admin_only.status_code == 401

    async def test_renamed_admin_still_works_in_development(
        self, client, db_session, login, environment
    ):
        environment("development")
        _, new_email = await self.renamed_admin(client, db_session, login)

        token = (await login(new_email, NEW_PASSWORD)).json()["access_token"]
        response = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
        )

        assert response.status_code == 200
        assert response.json()["is_admin"] is True


class TestRowsSeededBeforeTheMarkerExisted:
    """Finding 3: migration 0034 marks the older rows it can recognize."""

    @staticmethod
    def migration():
        spec = importlib.util.spec_from_file_location("migration_0034", MIGRATION_0034)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    async def backfill(self, db_session) -> None:
        module = self.migration()
        await db_session.run_sync(
            lambda session: module.mark_existing_sample_accounts(session.connection())
        )
        await db_session.commit()

    async def test_migration_knows_the_same_accounts_as_the_application(self):
        module = self.migration()

        assert set(module.SAMPLE_EMAILS) == SAMPLE_ACCOUNT_EMAILS
        assert (module.revision, module.down_revision) == ("0034", "0033")

    async def test_rows_with_a_sample_email_are_marked(
        self, db_session, login, environment
    ):
        # As seeded before the marker existed: unmarked.
        kept_email = await add_user(
            db_session, NEW_PASSWORD, email="admin@yarrow.local", is_admin=True
        )
        kept_user_email = await add_user(
            db_session, "user123", email="user@yarrow.local"
        )
        real_admin = await add_user(db_session, DEFAULT_PASSWORD, is_admin=True)
        real_user = await add_user(db_session, DEFAULT_PASSWORD)
        for user in (kept_email, kept_user_email, real_admin, real_user):
            assert user.is_sample_account is False

        await self.backfill(db_session)

        for user in (kept_email, kept_user_email, real_admin, real_user):
            await db_session.refresh(user)
        assert kept_email.is_sample_account is True
        assert kept_user_email.is_sample_account is True
        assert real_admin.is_sample_account is False
        assert real_user.is_sample_account is False

        # The marker stays with the row when it is renamed afterwards.
        kept_email.email = unique_email("renamed-later")
        await db_session.commit()
        environment("production")
        assert (await login(kept_email.email, NEW_PASSWORD)).status_code == 401
        assert (await login(real_admin.email, DEFAULT_PASSWORD)).status_code == 200

    async def test_real_admin_with_a_documented_password_is_not_marked(
        self, client, db_session, login, outbox, environment
    ):
        """Second review, item 4. A real admin who happens to use a
        documented password must not get the permanent marker: that would
        lock them out of production for good. The password rule holds them
        back instead, and that ends with a password reset."""
        real_admin = await add_user(db_session, "admin123", is_admin=True)
        real_user = await add_user(db_session, "user123")

        await self.backfill(db_session)

        for user in (real_admin, real_user):
            await db_session.refresh(user)
            assert user.is_sample_account is False

        environment("production")
        # Refused for the password, not for being a sample account ...
        assert (await login(real_admin.email, "admin123")).status_code == 401
        # ... so resetting the password restores the account, admin rights
        # included. A marked account would still be refused here.
        await client.post(
            "/api/v1/auth/password-reset/request", json={"email": real_admin.email}
        )
        confirmed = await client.post(
            "/api/v1/auth/password-reset/confirm",
            json={
                "token": outbox.latest_reset_token(real_admin.email),
                "new_password": NEW_PASSWORD,
            },
        )
        assert confirmed.status_code == 200, confirmed.text
        signed_in = await login(real_admin.email, NEW_PASSWORD)
        assert signed_in.status_code == 200
        headers = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
        me = await client.get("/api/v1/auth/me", headers=headers)
        assert me.status_code == 200 and me.json()["is_admin"] is True

    async def test_migration_reads_no_password_hashes(self):
        source = MIGRATION_0034.read_text()

        assert "import bcrypt" not in source
        assert "checkpw" not in source
        assert "hashed_password" not in source

    async def test_backfill_can_run_twice(self, db_session):
        admin = await add_user(db_session, NEW_PASSWORD, email="admin@yarrow.local")

        await self.backfill(db_session)
        await self.backfill(db_session)

        await db_session.refresh(admin)
        assert admin.is_sample_account is True


class TestDocumentedPasswordAccountIsUnusableUntilReset:
    """Finding 4: an ordinary account whose password is a documented
    default. Not a sample account, so nothing marks the row."""

    @pytest.fixture
    async def account(self, db_session) -> User:
        return await add_user(db_session, "admin123")

    @pytest.mark.parametrize("name", DEPLOYED)
    async def test_pre_promotion_token_stops_working(
        self, client, login, environment, account, name
    ):
        environment("development")
        token = (await login(account.email, "admin123")).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200

        environment(name)

        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401
        assert (await login(account.email, "admin123")).status_code == 401

    @pytest.mark.parametrize("name", DEPLOYED)
    async def test_documented_password_does_not_confirm_a_profile_change(
        self, client, db_session, environment, account, name
    ):
        """The reauthentication itself refuses the password, so this holds
        even for a session that is valid in the deployment."""
        environment(name)
        old_email, old_hash = account.email, account.hashed_password

        response = await client.put(
            "/api/v1/auth/me",
            headers=bearer(account),
            json={
                "name": "Changed",
                "email": unique_email("changed"),
                "current_password": "admin123",
                "password": NEW_PASSWORD,
            },
        )

        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "INVALID_PASSWORD"
        await db_session.refresh(account)
        assert (account.email, account.hashed_password) == (old_email, old_hash)

    @pytest.mark.parametrize("name", DEPLOYED)
    async def test_documented_password_does_not_confirm_account_deletion(
        self, client, db_session, environment, account, name
    ):
        environment(name)

        response = await client.request(
            "DELETE",
            "/api/v1/auth/me",
            headers=bearer(account),
            json={"password": "admin123"},
        )

        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "INVALID_PASSWORD"
        remaining = await db_session.execute(select(User).where(User.id == account.id))
        assert remaining.scalars().first() is not None

    async def test_password_reset_makes_the_account_usable_again(
        self, client, login, outbox, environment, account
    ):
        environment("production")
        assert (await login(account.email, "admin123")).status_code == 401

        await client.post(
            "/api/v1/auth/password-reset/request", json={"email": account.email}
        )
        confirmed = await client.post(
            "/api/v1/auth/password-reset/confirm",
            json={
                "token": outbox.latest_reset_token(account.email),
                "new_password": NEW_PASSWORD,
            },
        )

        assert confirmed.status_code == 200, confirmed.text
        signed_in = await login(account.email, NEW_PASSWORD)
        assert signed_in.status_code == 200
        headers = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200
        # And the new password confirms a sensitive action.
        deleted = await client.request(
            "DELETE",
            "/api/v1/auth/me",
            headers=headers,
            json={"password": NEW_PASSWORD},
        )
        assert deleted.status_code == 204

    async def test_development_reauthentication_is_unchanged(
        self, client, login, environment, account
    ):
        environment("development")
        token = (await login(account.email, "admin123")).json()["access_token"]

        response = await client.request(
            "DELETE",
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
            json={"password": "admin123"},
        )

        assert response.status_code == 204


class TestDocumentedPasswordsCannotBeChosen:
    """Otherwise a user could pick a password that login then rejects."""

    @pytest.mark.parametrize("name", DEPLOYED)
    async def test_sign_up_refuses_a_documented_password(
        self, register, db_session, environment, name
    ):
        environment(name)
        email = unique_email()

        _, response = await register(email=email, password="admin123")

        assert response.status_code == 422
        assert "published development default" in response.text
        assert "admin123" not in response.text
        created = await db_session.execute(select(User).where(User.email == email))
        assert created.scalars().first() is None

    async def test_password_reset_refuses_a_documented_password(
        self, client, register, verify, login, outbox, environment
    ):
        payload, _ = await register()
        await verify(payload["email"])
        environment("production")
        await client.post(
            "/api/v1/auth/password-reset/request", json={"email": payload["email"]}
        )
        token = outbox.latest_reset_token(payload["email"])

        response = await client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": token, "new_password": "admin123"},
        )

        assert response.status_code == 422
        assert "published development default" in response.text
        # Nothing changed: the old password still signs in, and the link is
        # still good for a proper password.
        assert (await login(payload["email"], payload["password"])).status_code == 200
        retry = await client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": token, "new_password": "a-brand-new-passphrase"},
        )
        assert retry.status_code == 200, retry.text

    async def test_development_sign_up_is_unchanged(self, register, environment):
        environment("development")

        _, response = await register(password="admin123")

        assert response.status_code == 201, response.text


class TestDevelopmentAllowsMarkedSampleAccounts:
    async def test_seeding_creates_the_sample_accounts(self, db_session, environment):
        environment("development")

        users = await create_sample_accounts(db_session)
        await db_session.commit()

        assert {user.email for user in users} == SAMPLE_ACCOUNT_EMAILS
        assert await sample_account_count(db_session) == 2
        assert [user.is_admin for user in users] == [True, False]
        assert all(user.is_verified and user.is_active for user in users)

    async def test_sample_accounts_can_log_in(self, db_session, login, environment):
        environment("development")
        await create_sample_accounts(db_session)
        await db_session.commit()

        for account in DEVELOPMENT_SAMPLE_ACCOUNTS:
            response = await login(account.email, account.password)
            assert response.status_code == 200, response.text

    def test_sample_accounts_are_marked_development_only(self):
        """Marked three ways: the reserved .local domain (not deliverable,
        not registrable through sign-up), the constant's name, and the
        module documentation."""
        assert all(
            account.email.endswith("@yarrow.local")
            for account in DEVELOPMENT_SAMPLE_ACCOUNTS
        )
        assert sample_accounts.__doc__.startswith("DEVELOPMENT-ONLY")
        assert seed_module.__doc__.startswith("Create the DEVELOPMENT-ONLY")

    def test_login_guard_is_off_in_development(self, environment):
        environment("development")

        assert not is_blocked_sample_login("admin@yarrow.local", "admin123")


class TestLoginGuard:
    @pytest.mark.parametrize("name", DEPLOYED)
    def test_blocks_sample_email_and_documented_passwords(self, environment, name):
        environment(name)

        assert is_blocked_sample_login("admin@yarrow.local", "a-new-password")
        assert is_blocked_sample_login("someone@example.com", "user123")
        assert not is_blocked_sample_login("someone@example.com", DEFAULT_PASSWORD)


class TestSafeProductionSeeding:
    """The documented replacement for the seed script outside development."""

    async def test_created_account_can_log_in_in_production(
        self, db_session, login, environment
    ):
        environment("production")
        email = unique_email("operator")

        user = await create_account(db_session, email, DEFAULT_PASSWORD, is_admin=True)
        await db_session.commit()

        assert user.is_admin and user.is_verified
        assert (await login(email, DEFAULT_PASSWORD)).status_code == 200

    @pytest.mark.parametrize(
        ("email", "password"),
        [
            ("admin@yarrow.local", DEFAULT_PASSWORD),
            ("operator@example.com", "admin123"),
        ],
    )
    async def test_sample_credentials_are_refused(self, db_session, email, password):
        with pytest.raises(AccountNotCreatedError):
            await create_account(db_session, email, password)

    async def test_weak_password_error_does_not_echo_the_password(self, db_session):
        with pytest.raises(AccountNotCreatedError) as raised:
            await create_account(db_session, unique_email(), "short1!")

        assert "password" in str(raised.value)
        assert "short1!" not in str(raised.value)

    async def test_existing_email_is_refused(self, db_session):
        email = unique_email()
        await create_account(db_session, email, DEFAULT_PASSWORD)
        await db_session.commit()

        with pytest.raises(AccountNotCreatedError, match="already exists"):
            await create_account(db_session, email, DEFAULT_PASSWORD)


class TestConcurrentAccountCreation:
    """Finding 14: two runs of create_account for the same new email."""

    async def test_loser_gets_the_duplicate_error_without_the_hash(self):
        """Two real connections, as two processes would have. Both pass the
        "does it exist" query; the second insert then waits on the unique
        index until the first commits, and loses."""
        email = unique_email("race")
        engine = create_async_engine(db_settings.async_url, poolclass=NullPool)
        first = AsyncSession(engine, expire_on_commit=False)
        second = AsyncSession(engine, expire_on_commit=False)
        try:
            # Both sessions look before either inserts.
            for session in (first, second):
                found = await session.execute(select(User).where(User.email == email))
                assert found.scalars().first() is None

            await create_account(first, email, DEFAULT_PASSWORD)
            loser = asyncio.create_task(create_account(second, email, NEW_PASSWORD))
            # The loser is now blocked on the winner's uncommitted row.
            await asyncio.sleep(0.3)
            assert not loser.done()
            await first.commit()

            with pytest.raises(AccountNotCreatedError) as raised:
                await loser

            message = str(raised.value)
            assert message == f"An account for {email} already exists."
            assert "$2b$" not in message
            # No database error is chained to it either: that is where the
            # statement parameters (email and password hash) would be.
            assert raised.value.__cause__ is None
            assert raised.value.__suppress_context__ is True
            # The losing session was rolled back and is usable.
            rows = await second.execute(
                select(func.count()).select_from(User).where(User.email == email)
            )
            assert rows.scalar_one() == 1
        finally:
            await first.close()
            await second.close()
            async with AsyncSession(engine) as cleanup:
                await cleanup.execute(delete(User).where(User.email == email))
                await cleanup.commit()
            await engine.dispose()
