"""nfr-22: a log of who disabled, enabled, promoted, demoted, or deleted whom."""

import uuid

from yarrow_db.models import User

ACCOUNTS = "/api/v1/admin/accounts"
ACTIONS = "/api/v1/admin/actions"


async def _promote(client, auth_headers, db_session):
    me = (await client.get("/api/v1/auth/me", headers=auth_headers)).json()
    user = await db_session.get(User, uuid.UUID(me["id"]))
    user.is_admin = True
    await db_session.flush()
    return me


async def _other_headers(register, verify, login, name="Pat Lee"):
    payload, _ = await register(name=name)
    await verify(payload["email"])
    token = (await login(payload["email"], payload["password"])).json()
    return payload, {"Authorization": f"Bearer {token['access_token']}"}


async def _account_id(client, auth_headers, email: str) -> str:
    row = next(
        item
        for item in (await client.get(ACCOUNTS, headers=auth_headers)).json()
        if item["email"] == email
    )
    return row["id"]


class TestAdminActionLog:
    async def test_requires_auth(self, client):
        assert (await client.get(ACTIONS)).status_code == 401

    async def test_non_admin_is_forbidden(self, client, auth_headers):
        response = await client.get(ACTIONS, headers=auth_headers)
        assert response.status_code == 403

    async def test_disable_enable_promote_and_delete_are_logged(
        self, client, auth_headers, register, verify, login, db_session
    ):
        admin = await _promote(client, auth_headers, db_session)
        other, _ = await _other_headers(register, verify, login)
        account_id = await _account_id(client, auth_headers, other["email"])

        disable = await client.patch(
            f"{ACCOUNTS}/{account_id}/status",
            headers=auth_headers,
            json={"is_active": False},
        )
        assert disable.status_code == 200

        enable = await client.patch(
            f"{ACCOUNTS}/{account_id}/status",
            headers=auth_headers,
            json={"is_active": True},
        )
        assert enable.status_code == 200

        promote = await client.patch(
            f"{ACCOUNTS}/{account_id}/status",
            headers=auth_headers,
            json={"is_admin": True},
        )
        assert promote.status_code == 200

        delete = await client.delete(
            f"{ACCOUNTS}/{account_id}", headers=auth_headers
        )
        assert delete.status_code == 204

        log = (await client.get(ACTIONS, headers=auth_headers)).json()
        actions = [row["action"] for row in log]
        assert actions[:4] == ["delete", "promote", "enable", "disable"]
        newest = log[0]
        assert newest["admin_email"] == admin["email"]
        assert newest["target_email"] == other["email"]
        assert newest["target_name"] == "Pat Lee"
        assert newest["created_at"]

    async def test_failed_self_disable_is_not_logged(
        self, client, auth_headers, db_session
    ):
        admin = await _promote(client, auth_headers, db_session)
        response = await client.patch(
            f"{ACCOUNTS}/{admin['id']}/status",
            headers=auth_headers,
            json={"is_active": False},
        )
        assert response.status_code == 400
        log = (await client.get(ACTIONS, headers=auth_headers)).json()
        assert log == []
