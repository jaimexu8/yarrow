"""us-109: star documents and filter the library to starred ones."""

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


async def _other_headers(register, verify, login) -> dict[str, str]:
    payload, _ = await register()
    await verify(payload["email"])
    token = (await login(payload["email"], payload["password"])).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


async def _star(client, headers, document_id: str, starred: bool):
    return await client.patch(
        f"{DOCUMENTS}{document_id}/star",
        headers=headers,
        json={"starred": starred},
    )


class TestStarDocument:
    async def test_requires_auth(self, client):
        response = await client.patch(
            f"{DOCUMENTS}{uuid.uuid4()}/star", json={"starred": True}
        )
        assert response.status_code == 401

    async def test_new_upload_is_not_starred(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        document_id = await _upload(client, auth_headers)
        listed = (await client.get(DOCUMENTS, headers=auth_headers)).json()
        row = next(item for item in listed if item["id"] == document_id)
        assert row["starred"] is False

    async def test_owner_can_star_and_unstar(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        document_id = await _upload(client, auth_headers)

        starred = await _star(client, auth_headers, document_id, True)
        assert starred.status_code == 200, starred.text
        assert starred.json()["starred"] is True

        listed = (await client.get(DOCUMENTS, headers=auth_headers)).json()
        row = next(item for item in listed if item["id"] == document_id)
        assert row["starred"] is True

        unstarred = await _star(client, auth_headers, document_id, False)
        assert unstarred.status_code == 200, unstarred.text
        assert unstarred.json()["starred"] is False

    async def test_starred_filter_only_returns_starred_files(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        kept = await _upload(client, auth_headers, "keep.pdf")
        skipped = await _upload(client, auth_headers, "skip.pdf")
        await _star(client, auth_headers, kept, True)

        starred = (
            await client.get(DOCUMENTS, headers=auth_headers, params={"starred": True})
        ).json()
        assert [item["id"] for item in starred] == [kept]
        assert skipped not in [item["id"] for item in starred]

        everyone = (await client.get(DOCUMENTS, headers=auth_headers)).json()
        ids = {item["id"] for item in everyone}
        assert kept in ids
        assert skipped in ids

    async def test_someone_elses_document_is_not_found(
        self, client, auth_headers, register, verify, login, fake_storage, fake_queue
    ):
        other = await _other_headers(register, verify, login)
        document_id = await _upload(client, other)
        response = await _star(client, auth_headers, document_id, True)
        assert response.status_code == 404
