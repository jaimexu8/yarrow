"""NFR-23: the smoke check against the real application.

tests/unit/test_smoke_check.py exercises the script with an imitation of the
API. This file is what keeps that imitation honest: the same checks run
against the real FastAPI app, in-process, so a renamed endpoint or a changed
response shape fails here rather than at release time.

Acceptance criterion 3: against a correctly configured staging deployment
the check verifies the health and authenticated API checks.
"""

import asyncio
import io

from app.core.config import settings
from app.core.sample_accounts import DEVELOPMENT_SAMPLE_ACCOUNTS
from app.db.create_account import create_account
from app.db.seed import create_sample_accounts
from tests.conftest import DEFAULT_PASSWORD, unique_email
from tests.smoke_script import smoke_check


async def run_against_app(client, monkeypatch, email: str, password: str, **options):
    """Run the smoke check with its HTTP requests routed into ``client``.

    The check is synchronous, so it runs in a worker thread and hands each
    request back to this event loop, where the app and its database session
    live.
    """
    loop = asyncio.get_running_loop()

    def request(config, method, path, *, form=None, token=None, extra_headers=None):
        headers = dict(extra_headers or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        response = asyncio.run_coroutine_threadsafe(
            client.request(method, path, data=form, headers=headers), loop
        ).result(timeout=30)
        return smoke_check.Reply(
            response.status_code,
            response.content,
            {name.lower(): value for name, value in response.headers.items()},
        )

    monkeypatch.setattr(smoke_check, "request", request)
    config = smoke_check.SmokeConfig(
        base_url="http://test", email=email, password=password, **options
    )
    out, err = io.StringIO(), io.StringIO()
    status = await asyncio.to_thread(smoke_check.run, config, out, err)
    return status, out.getvalue(), err.getvalue()


async def test_smoke_check_passes_against_a_staging_configured_app(
    client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    email = unique_email("smoke")
    await create_account(db_session, email, DEFAULT_PASSWORD)
    await db_session.commit()

    status, out, err = await run_against_app(
        client, monkeypatch, email, DEFAULT_PASSWORD
    )

    assert status == 0, out + err
    for check in ("startup", "health", "mode", "auth wall", "sign-in", "samples"):
        assert f"[ ok ] {check}:" in out
    assert "deployment runs in staging mode" in out


COMMIT = "0123456789abcdef0123456789abcdef01234567"


async def test_smoke_check_verifies_the_commit_the_app_reports(
    client, db_session, monkeypatch
):
    """Finding 6, against the real health endpoint."""
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "BUILD_COMMIT", COMMIT)
    email = unique_email("smoke")
    await create_account(db_session, email, DEFAULT_PASSWORD)
    await db_session.commit()

    passed, out, _ = await run_against_app(
        client, monkeypatch, email, DEFAULT_PASSWORD, expected_commit=COMMIT
    )
    failed, _, err = await run_against_app(
        client, monkeypatch, email, DEFAULT_PASSWORD, expected_commit="f" * 40
    )

    assert passed == 0, out
    assert f"deployment was built from commit {COMMIT[:12]}" in out
    assert failed == 1
    assert "SMOKE CHECK FAILED at 'commit'" in err


async def test_smoke_check_fails_when_the_app_does_not_know_its_commit(
    client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "BUILD_COMMIT", None)
    email = unique_email("smoke")
    await create_account(db_session, email, DEFAULT_PASSWORD)
    await db_session.commit()

    status, _, err = await run_against_app(
        client, monkeypatch, email, DEFAULT_PASSWORD, expected_commit=COMMIT
    )

    assert status == 1
    assert "SMOKE CHECK FAILED at 'commit'" in err


async def test_smoke_check_fails_on_an_unseeded_development_deployment(
    client, db_session, monkeypatch
):
    """Finding 8. Healthy, the smoke user signs in, and there is no sample
    row for a sample login to succeed against: this used to pass."""
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    email = unique_email("smoke")
    await create_account(db_session, email, DEFAULT_PASSWORD)
    await db_session.commit()
    for account in DEVELOPMENT_SAMPLE_ACCOUNTS:
        refused = await client.post(
            "/api/v1/auth/login",
            data={"username": account.email, "password": account.password},
        )
        assert refused.status_code == 401  # no such rows

    status, out, err = await run_against_app(
        client, monkeypatch, email, DEFAULT_PASSWORD
    )

    assert status == 1
    assert "SMOKE CHECK FAILED at 'mode'" in err
    assert "ENVIRONMENT=development" in err
    assert "SMOKE CHECK PASSED" not in out


def test_script_knows_both_documented_sample_accounts():
    """The script keeps its own copy so that it needs nothing installed."""
    assert set(smoke_check.SAMPLE_ACCOUNTS) == {
        (account.email, account.password) for account in DEVELOPMENT_SAMPLE_ACCOUNTS
    }


async def test_smoke_check_fails_when_the_test_account_is_wrong(
    client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")

    status, _, err = await run_against_app(
        client, monkeypatch, unique_email("nobody"), DEFAULT_PASSWORD
    )

    assert status == 1
    assert "SMOKE CHECK FAILED at 'sign-in'" in err


async def test_smoke_check_catches_a_deployment_left_in_development_mode(
    client, db_session, monkeypatch
):
    """Seeded sample accounts that still work mean the release is unsafe."""
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    await create_sample_accounts(db_session)
    email = unique_email("smoke")
    await create_account(db_session, email, DEFAULT_PASSWORD)
    await db_session.commit()

    status, _, err = await run_against_app(client, monkeypatch, email, DEFAULT_PASSWORD)

    assert status == 1
    # The reported mode is checked first, before any sample login is tried.
    assert "SMOKE CHECK FAILED at 'mode'" in err


async def test_seeded_sample_accounts_are_caught_by_their_own_check(
    client, db_session, monkeypatch
):
    """With the mode check out of the way (the local-development flag is
    off, the deployment claims staging), a sample login that still works
    must fail the check. Simulated by an app whose login guard is off."""
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    await create_sample_accounts(db_session)
    email = unique_email("smoke")
    await create_account(db_session, email, DEFAULT_PASSWORD)
    await db_session.commit()
    claims_staging = {
        "status": "healthy",
        "database": "connected",
        "valkey": "connected",
        "environment": "staging",
    }
    monkeypatch.setattr(smoke_check, "read_health", lambda config: claims_staging)

    status, _, err = await run_against_app(client, monkeypatch, email, DEFAULT_PASSWORD)

    assert status == 1
    assert "SMOKE CHECK FAILED at 'samples'" in err
    assert "admin@yarrow.local can sign in" in err
