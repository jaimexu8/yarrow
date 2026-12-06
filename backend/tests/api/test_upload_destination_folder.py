"""US-113: choose a destination folder when uploading.

both upload paths take an optional folder: the single-request upload as a
form field, the resumable upload on its finalize body.
"""

import hashlib
import os
import uuid

from yarrow_db.models import Document

from app.api.v1.endpoints.uploads import MIN_CHUNK_BYTES
from tests.conftest import FIXTURES_DIR

FOLDERS = "/api/v1/folders/"
DOCUMENTS = "/api/v1/documents/"
UPLOAD = "/api/v1/documents/upload"
UPLOADS = "/api/v1/uploads"
CHUNK = MIN_CHUNK_BYTES


async def _other_headers(register, verify, login) -> dict[str, str]:
    payload, _ = await register()
    await verify(payload["email"])
    token = (await login(payload["email"], payload["password"])).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


async def _create_folder(client, headers, name: str = "Receipts") -> str:
    response = await client.post(FOLDERS, headers=headers, json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _upload(client, headers, folder_id: str | None = None, name="a.pdf"):
    pdf = (FIXTURES_DIR / "sample.pdf").read_bytes()
    data = {"allow_duplicate": "true"}
    if folder_id is not None:
        data["folder_id"] = folder_id
    return await client.post(
        UPLOAD,
        headers=headers,
        data=data,
        files=[("files", (name, pdf, "application/pdf"))],
    )


async def _folder_of(db_session, document_id: str) -> uuid.UUID | None:
    document = await db_session.get(Document, uuid.UUID(document_id))
    await db_session.refresh(document)
    return document.folder_id


def _large_pdf() -> bytes:
    head = (FIXTURES_DIR / "sample.pdf").read_bytes()
    return head + os.urandom(CHUNK * 2 + 321 - len(head))


async def _resumable(client, headers, content: bytes, finalize_body: dict):
    created = await client.post(
        UPLOADS,
        headers=headers,
        json={
            "filename": "big.pdf",
            "total_size_bytes": len(content),
            "chunk_size_bytes": CHUNK,
        },
    )
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]
    for index in range(0, len(content), CHUNK):
        chunk = content[index : index + CHUNK]
        sent = await client.put(
            f"{UPLOADS}/{session_id}/chunks/{index // CHUNK}",
            headers={
                **headers,
                "Content-Type": "application/octet-stream",
                "X-Chunk-SHA256": hashlib.sha256(chunk).hexdigest(),
            },
            content=chunk,
        )
        assert sent.status_code == 200, sent.text
    finalized = await client.post(
        f"{UPLOADS}/{session_id}/finalize", headers=headers, json=finalize_body
    )
    return session_id, finalized


class TestSingleRequestUpload:
    async def test_upload_lands_in_the_chosen_folder(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        folder_id = await _create_folder(client, auth_headers)

        response = await _upload(client, auth_headers, folder_id)

        assert response.status_code == 200, response.text
        document_id = response.json()["accepted"][0]["document_id"]
        assert str(await _folder_of(db_session, document_id)) == folder_id
        listed = await client.get(
            DOCUMENTS, headers=auth_headers, params={"folder_id": folder_id}
        )
        assert [doc["id"] for doc in listed.json()] == [document_id]

    async def test_upload_without_a_folder_is_unfiled(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        await _create_folder(client, auth_headers)

        response = await _upload(client, auth_headers)

        assert response.status_code == 200, response.text
        document_id = response.json()["accepted"][0]["document_id"]
        assert await _folder_of(db_session, document_id) is None

    async def test_every_file_in_the_request_goes_to_the_folder(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        folder_id = await _create_folder(client, auth_headers)
        pdf = (FIXTURES_DIR / "sample.pdf").read_bytes()

        response = await client.post(
            UPLOAD,
            headers=auth_headers,
            data={"allow_duplicate": "true", "folder_id": folder_id},
            files=[
                ("files", ("one.pdf", pdf, "application/pdf")),
                ("files", ("two.pdf", pdf, "application/pdf")),
            ],
        )

        assert response.status_code == 200, response.text
        accepted = response.json()["accepted"]
        assert len(accepted) == 2
        for item in accepted:
            assert str(await _folder_of(db_session, item["document_id"])) == folder_id

    async def test_someone_elses_folder_is_rejected_and_nothing_is_stored(
        self,
        client,
        auth_headers,
        fake_storage,
        fake_queue,
        register,
        verify,
        login,
    ):
        other = await _other_headers(register, verify, login)
        their_folder = await _create_folder(client, other, "Theirs")

        response = await _upload(client, auth_headers, their_folder)

        assert response.status_code == 404
        assert response.json()["detail"] == "Folder not found"
        assert fake_storage.objects == {}
        assert list(fake_queue) == []

    async def test_missing_folder_is_rejected(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        response = await _upload(client, auth_headers, str(uuid.uuid4()))

        assert response.status_code == 404
        assert response.json()["detail"] == "Folder not found"


class TestResumableUpload:
    async def test_finalized_upload_lands_in_the_chosen_folder(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        folder_id = await _create_folder(client, auth_headers)

        _, finalized = await _resumable(
            client, auth_headers, _large_pdf(), {"folder_id": folder_id}
        )

        assert finalized.status_code == 200, finalized.text
        document_id = finalized.json()["document_id"]
        assert str(await _folder_of(db_session, document_id)) == folder_id

    async def test_finalized_upload_without_a_folder_is_unfiled(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        _, finalized = await _resumable(client, auth_headers, _large_pdf(), {})

        assert finalized.status_code == 200, finalized.text
        document_id = finalized.json()["document_id"]
        assert await _folder_of(db_session, document_id) is None

    async def test_someone_elses_folder_is_rejected_and_the_session_stays_open(
        self,
        client,
        auth_headers,
        fake_storage,
        fake_queue,
        register,
        verify,
        login,
    ):
        other = await _other_headers(register, verify, login)
        their_folder = await _create_folder(client, other, "Theirs")
        content = _large_pdf()

        session_id, finalized = await _resumable(
            client, auth_headers, content, {"folder_id": their_folder}
        )

        assert finalized.status_code == 404
        assert finalized.json()["detail"] == "Folder not found"
        assert list(fake_queue) == []
        # nothing was assembled, so finalizing again without it still works.
        retried = await client.post(
            f"{UPLOADS}/{session_id}/finalize", headers=auth_headers, json={}
        )
        assert retried.status_code == 200, retried.text
