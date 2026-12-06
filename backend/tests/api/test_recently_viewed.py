"""us-112: recently viewed documents, newest first."""

import uuid

from tests.conftest import FIXTURES_DIR

DOCUMENTS = "/api/v1/documents/"
UPLOAD = "/api/v1/documents/upload"
RECENT = "/api/v1/documents/recent"


async def _upload(client, headers, name: str = "sample.pdf") -> str:
    pdf = (FIXTURES_DIR / "sample.pdf").read_bytes()
    response = await client.post(
        UPLOAD,
        headers=headers,
        data={"allow_duplicate": "true"},
        files=[("files", (name, pdf, "application/pdf"))],
    )
    assert response.status_code == 200, response.text
    return response.json()["accepted"][0]["document_id"]


async def _other_headers(register, verify, login):
    payload, _ = await register()
    await verify(payload["email"])
    token = (await login(payload["email"], payload["password"])).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


class TestRecentlyViewed:
    async def test_requires_auth(self, client):
        assert (await client.get(RECENT)).status_code == 401
        assert (await client.post(f"{DOCUMENTS}{uuid.uuid4()}/view")).status_code == 401

    async def test_open_then_list_newest_first(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        older = await _upload(client, auth_headers, "old.pdf")
        newer = await _upload(client, auth_headers, "new.pdf")
        assert (await client.get(RECENT, headers=auth_headers)).json() == []

        first = await client.post(f"{DOCUMENTS}{older}/view", headers=auth_headers)
        assert first.status_code == 204
        second = await client.post(f"{DOCUMENTS}{newer}/view", headers=auth_headers)
        assert second.status_code == 204

        listed = (await client.get(RECENT, headers=auth_headers)).json()
        assert [row["id"] for row in listed] == [newer, older]

    async def test_trashed_document_is_hidden(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        document_id = await _upload(client, auth_headers)
        await client.post(f"{DOCUMENTS}{document_id}/view", headers=auth_headers)
        await client.delete(f"{DOCUMENTS}{document_id}", headers=auth_headers)
        listed = (await client.get(RECENT, headers=auth_headers)).json()
        assert listed == []

    async def test_someone_elses_document_is_not_found(
        self, client, auth_headers, register, verify, login, fake_storage, fake_queue
    ):
        other = await _other_headers(register, verify, login)
        document_id = await _upload(client, other)
        response = await client.post(
            f"{DOCUMENTS}{document_id}/view", headers=auth_headers
        )
        assert response.status_code == 404
