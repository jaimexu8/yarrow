"""us-110: notes on a document the caller owns."""

import uuid

from tests.conftest import FIXTURES_DIR

DOCUMENTS = "/api/v1/documents/"
UPLOAD = "/api/v1/documents/upload"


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


class TestDocumentNotes:
    async def test_requires_auth(self, client):
        response = await client.get(f"{DOCUMENTS}{uuid.uuid4()}/notes")
        assert response.status_code == 401

    async def test_owner_can_add_edit_and_delete(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        document_id = await _upload(client, auth_headers)
        created = await client.post(
            f"{DOCUMENTS}{document_id}/notes",
            headers=auth_headers,
            json={"text": "  vendor is Costco  "},
        )
        assert created.status_code == 201, created.text
        assert created.json()["text"] == "vendor is Costco"
        note_id = created.json()["id"]

        listed = (
            await client.get(f"{DOCUMENTS}{document_id}/notes", headers=auth_headers)
        ).json()
        assert [row["text"] for row in listed] == ["vendor is Costco"]

        edited = await client.patch(
            f"{DOCUMENTS}{document_id}/notes/{note_id}",
            headers=auth_headers,
            json={"text": "vendor is Target"},
        )
        assert edited.status_code == 200
        assert edited.json()["text"] == "vendor is Target"

        deleted = await client.delete(
            f"{DOCUMENTS}{document_id}/notes/{note_id}", headers=auth_headers
        )
        assert deleted.status_code == 204
        empty = (
            await client.get(f"{DOCUMENTS}{document_id}/notes", headers=auth_headers)
        ).json()
        assert empty == []

    async def test_other_user_cannot_read_or_write(
        self, client, auth_headers, register, verify, login, fake_storage, fake_queue
    ):
        document_id = await _upload(client, auth_headers)
        other = await _other_headers(register, verify, login)
        listed = await client.get(
            f"{DOCUMENTS}{document_id}/notes", headers=other
        )
        assert listed.status_code == 404
        created = await client.post(
            f"{DOCUMENTS}{document_id}/notes",
            headers=other,
            json={"text": "nope"},
        )
        assert created.status_code == 404
