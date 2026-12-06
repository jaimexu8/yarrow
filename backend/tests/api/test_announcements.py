"""us-108: a dashboard announcement every user can see."""

import uuid

from yarrow_db.models import User

CURRENT = "/api/v1/announcements/current"


async def _promote(client, auth_headers, db_session):
    me = (await client.get("/api/v1/auth/me", headers=auth_headers)).json()
    user = await db_session.get(User, uuid.UUID(me["id"]))
    user.is_admin = True
    await db_session.flush()
    return me


async def _other_headers(register, verify, login):
    payload, _ = await register()
    await verify(payload["email"])
    token = (await login(payload["email"], payload["password"])).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


class TestAnnouncements:
    async def test_get_requires_auth(self, client):
        assert (await client.get(CURRENT)).status_code == 401

    async def test_put_is_admin_only(self, client, auth_headers):
        response = await client.put(
            CURRENT, headers=auth_headers, json={"message": "Hi"}
        )
        assert response.status_code == 403

    async def test_admin_posts_and_users_see_it(
        self, client, auth_headers, register, verify, login, db_session
    ):
        await _promote(client, auth_headers, db_session)
        other = await _other_headers(register, verify, login)

        assert (await client.get(CURRENT, headers=other)).json() is None

        created = await client.put(
            CURRENT, headers=auth_headers, json={"message": "  Maintenance tonight  "}
        )
        assert created.status_code == 200, created.text
        assert created.json()["message"] == "Maintenance tonight"

        seen = (await client.get(CURRENT, headers=other)).json()
        assert seen["message"] == "Maintenance tonight"

        edited = await client.put(
            CURRENT, headers=auth_headers, json={"message": "All clear"}
        )
        assert edited.json()["message"] == "All clear"
        assert (await client.get(CURRENT, headers=other)).json()["message"] == "All clear"

        deleted = await client.delete(CURRENT, headers=auth_headers)
        assert deleted.status_code == 204
        assert (await client.get(CURRENT, headers=other)).json() is None
