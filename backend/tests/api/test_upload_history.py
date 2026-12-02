"""US-114: a user can list their previous upload batches and open one to see
its files, and never sees anything of another user's batch.

Acceptance criteria covered here (the rest are frontend tests):

1. several batches are listed with upload dates and processing summaries
   -> ``TestListBatches``
2. a batch's detail lists its files, their status and ids to link to
   -> ``TestBatchDocuments``
3. a status change is visible on the next read, with no new upload
   -> ``TestBatchDocuments.test_status_change_shows_on_the_next_read``
4. a user with no uploads gets an empty history
   -> ``TestEmptyHistory``
5. another user's batch is denied
   -> ``TestAccess``
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from yarrow_db.models import Batch, Document, Job

from tests.conftest import FIXTURES_DIR

DOCUMENTS = "/api/v1/documents/"
UPLOAD = "/api/v1/documents/upload"
BATCHES = "/api/v1/documents/batches"
STATUSES = ("queued", "processing", "completed", "failed", "canceled")


def _documents_url(batch_id) -> str:
    return f"{BATCHES}/{batch_id}/documents"


async def _upload_batch(
    client, headers, count: int, prefix: str = "file"
) -> tuple[uuid.UUID, list[str]]:
    """One batch of ``count`` files, one file per request like the Upload page."""
    pdf = (FIXTURES_DIR / "sample.pdf").read_bytes()
    batch_id = uuid.uuid4()
    document_ids = []
    for index in range(count):
        response = await client.post(
            UPLOAD,
            headers=headers,
            # Every file is the same fixture; these tests are not about
            # duplicate detection.
            data={"allow_duplicate": "true", "batch_id": str(batch_id)},
            files=[("files", (f"{prefix}-{index}.pdf", pdf, "application/pdf"))],
        )
        assert response.status_code == 200, response.text
        document_ids.append(response.json()["accepted"][0]["document_id"])
    return batch_id, document_ids


async def _set_status(
    db_session, document_id: str, status: str, error_message: str | None = None
) -> None:
    """What the worker writes as it picks up, finishes or fails a job."""
    document = await db_session.get(Document, uuid.UUID(document_id))
    document.status = status
    document.error_message = error_message
    job = (
        await db_session.execute(select(Job).where(Job.document_id == document.id))
    ).scalar_one()
    job.status = status
    await db_session.commit()


async def _set_created_at(db_session, batch_id: uuid.UUID, when: datetime) -> None:
    batch = await db_session.get(Batch, batch_id)
    batch.created_at = when
    await db_session.commit()


async def _other_user(register, verify, login) -> dict[str, str]:
    payload, _ = await register()
    await verify(payload["email"])
    token = (await login(payload["email"], payload["password"])).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


async def _trash(client, headers, document_id: str) -> None:
    response = await client.delete(f"{DOCUMENTS}{document_id}", headers=headers)
    assert response.status_code == 204, response.text


class TestListBatches:
    """Criterion 1: the history lists each batch with its date and summary."""

    async def test_lists_batches_with_dates_and_summaries(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        first, first_ids = await _upload_batch(client, auth_headers, 3)
        second, _ = await _upload_batch(client, auth_headers, 1)
        await _set_status(db_session, first_ids[0], "completed")
        await _set_status(db_session, first_ids[1], "failed", "boom")

        response = await client.get(BATCHES, headers=auth_headers)

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == 2
        by_id = {batch["batch_id"]: batch for batch in body["batches"]}
        assert set(by_id) == {str(first), str(second)}
        for batch in by_id.values():
            # The upload date, as a timestamp the page can format.
            assert datetime.fromisoformat(batch["created_at"])
        summary = by_id[str(first)]
        assert summary["total"] == 3
        assert {state: summary[state] for state in STATUSES} == {
            "queued": 1,
            "processing": 0,
            "completed": 1,
            "failed": 1,
            "canceled": 0,
        }
        assert by_id[str(second)]["total"] == 1
        assert by_id[str(second)]["queued"] == 1

    async def test_newest_batch_comes_first(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        now = datetime(2026, 11, 20, 12, 0, 0)
        oldest, _ = await _upload_batch(client, auth_headers, 1)
        newest, _ = await _upload_batch(client, auth_headers, 1)
        middle, _ = await _upload_batch(client, auth_headers, 1)
        await _set_created_at(db_session, oldest, now - timedelta(days=2))
        await _set_created_at(db_session, middle, now - timedelta(days=1))
        await _set_created_at(db_session, newest, now)

        body = (await client.get(BATCHES, headers=auth_headers)).json()

        assert [batch["batch_id"] for batch in body["batches"]] == [
            str(newest),
            str(middle),
            str(oldest),
        ]

    async def test_pages_through_the_history(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        now = datetime(2026, 11, 20, 12, 0, 0)
        batch_ids = []
        for age in range(3):
            batch_id, _ = await _upload_batch(client, auth_headers, 1)
            await _set_created_at(db_session, batch_id, now - timedelta(days=age))
            batch_ids.append(str(batch_id))

        first = (
            await client.get(BATCHES, headers=auth_headers, params={"limit": 2})
        ).json()
        rest = (
            await client.get(
                BATCHES,
                headers=auth_headers,
                params={"limit": 2, "before": first["next_cursor"]},
            )
        ).json()

        assert first["total"] == rest["total"] == 3
        assert first["limit"] == 2
        assert [batch["batch_id"] for batch in first["batches"]] == batch_ids[:2]
        assert [batch["batch_id"] for batch in rest["batches"]] == batch_ids[2:]
        # Nothing older is left, so there is nothing to continue from.
        assert rest["next_cursor"] is None

    async def test_next_page_survives_a_batch_disappearing(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        """An offset would skip the third batch once the first is gone."""
        now = datetime(2026, 11, 20, 12, 0, 0)
        batches = []
        for age in range(3):
            batch_id, ids = await _upload_batch(client, auth_headers, 1)
            await _set_created_at(db_session, batch_id, now - timedelta(days=age))
            batches.append((str(batch_id), ids))
        first = (
            await client.get(BATCHES, headers=auth_headers, params={"limit": 2})
        ).json()

        await _trash(client, auth_headers, batches[0][1][0])
        rest = (
            await client.get(
                BATCHES,
                headers=auth_headers,
                params={"limit": 2, "before": first["next_cursor"]},
            )
        ).json()

        assert [batch["batch_id"] for batch in rest["batches"]] == [batches[2][0]]
        assert rest["total"] == 2

    async def test_next_page_survives_a_new_batch(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        """An offset would repeat the second batch once a newer one exists."""
        now = datetime(2026, 11, 20, 12, 0, 0)
        batch_ids = []
        for age in range(3):
            batch_id, _ = await _upload_batch(client, auth_headers, 1)
            await _set_created_at(db_session, batch_id, now - timedelta(days=age + 1))
            batch_ids.append(str(batch_id))
        first = (
            await client.get(BATCHES, headers=auth_headers, params={"limit": 2})
        ).json()

        newer, _ = await _upload_batch(client, auth_headers, 1)
        await _set_created_at(db_session, newer, now)
        rest = (
            await client.get(
                BATCHES,
                headers=auth_headers,
                params={"limit": 2, "before": first["next_cursor"]},
            )
        ).json()

        assert [batch["batch_id"] for batch in rest["batches"]] == batch_ids[2:]

    async def test_batches_with_the_same_time_are_each_listed_once(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        now = datetime(2026, 11, 20, 12, 0, 0)
        batch_ids = set()
        for _ in range(3):
            batch_id, _ids = await _upload_batch(client, auth_headers, 1)
            await _set_created_at(db_session, batch_id, now)
            batch_ids.add(str(batch_id))

        seen, cursor = [], None
        for _ in range(3):
            params = {"limit": 1} | ({"before": cursor} if cursor else {})
            page = (
                await client.get(BATCHES, headers=auth_headers, params=params)
            ).json()
            seen += [batch["batch_id"] for batch in page["batches"]]
            cursor = page["next_cursor"]

        assert len(seen) == 3 and set(seen) == batch_ids
        assert cursor is None

    async def test_page_size_is_capped(self, client, auth_headers):
        too_many = await client.get(
            BATCHES, headers=auth_headers, params={"limit": 101}
        )
        assert too_many.status_code == 422

    async def test_a_bad_cursor_is_refused_without_details(self, client, auth_headers):
        response = await client.get(
            BATCHES, headers=auth_headers, params={"before": "not-a-cursor"}
        )
        assert response.status_code == 400
        assert response.json() == {
            "detail": "That page of upload history is no longer available."
        }

    async def test_a_cursor_with_a_time_zone_is_refused(self, client, auth_headers):
        import base64

        raw = f"2026-11-20T12:00:00+00:00|{uuid.uuid4()}".encode()
        response = await client.get(
            BATCHES,
            headers=auth_headers,
            params={"before": base64.urlsafe_b64encode(raw).decode()},
        )
        assert response.status_code == 400

    async def test_summary_says_whether_the_run_is_still_open(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        """Every file so far is final, but more can still join until sealed."""
        batch_id, ids = await _upload_batch(client, auth_headers, 1)
        await _set_status(db_session, ids[0], "completed")

        before = (await client.get(BATCHES, headers=auth_headers)).json()
        sealed = await client.post(f"{BATCHES}/{batch_id}/seal", headers=auth_headers)
        after = (await client.get(BATCHES, headers=auth_headers)).json()

        assert sealed.status_code == 200, sealed.text
        assert before["batches"][0]["sealed"] is False
        assert after["batches"][0]["sealed"] is True

    async def test_another_owners_document_in_my_batch_is_not_counted(
        self,
        client,
        auth_headers,
        register,
        verify,
        login,
        fake_storage,
        fake_queue,
        db_session,
    ):
        """Stored data should never look like this; the list must not leak it."""
        mine, _ = await _upload_batch(client, auth_headers, 1)
        other = await _other_user(register, verify, login)
        _theirs, their_ids = await _upload_batch(client, other, 1)
        stray = await db_session.get(Document, uuid.UUID(their_ids[0]))
        stray.batch_id = mine
        await db_session.commit()

        history = (await client.get(BATCHES, headers=auth_headers)).json()
        detail = (await client.get(_documents_url(mine), headers=auth_headers)).json()

        assert history["batches"][0]["total"] == 1
        assert detail["summary"]["total"] == 1
        assert len(detail["documents"]) == 1

    async def test_trashed_documents_are_left_out_of_the_summary(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        batch_id, document_ids = await _upload_batch(client, auth_headers, 3)
        await _trash(client, auth_headers, document_ids[0])

        body = (await client.get(BATCHES, headers=auth_headers)).json()

        assert [batch["batch_id"] for batch in body["batches"]] == [str(batch_id)]
        assert body["batches"][0]["total"] == 2

    async def test_batch_with_every_file_trashed_is_hidden_until_restored(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        kept, _ = await _upload_batch(client, auth_headers, 1)
        trashed, trashed_ids = await _upload_batch(client, auth_headers, 1)
        await _trash(client, auth_headers, trashed_ids[0])

        body = (await client.get(BATCHES, headers=auth_headers)).json()
        assert body["total"] == 1
        assert [batch["batch_id"] for batch in body["batches"]] == [str(kept)]

        restored = await client.post(
            f"{DOCUMENTS}{trashed_ids[0]}/restore", headers=auth_headers
        )
        assert restored.status_code == 200, restored.text

        body = (await client.get(BATCHES, headers=auth_headers)).json()
        assert body["total"] == 2
        assert str(trashed) in {batch["batch_id"] for batch in body["batches"]}

    async def test_upload_without_a_batch_is_not_in_the_history(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        pdf = (FIXTURES_DIR / "sample.pdf").read_bytes()
        response = await client.post(
            UPLOAD,
            headers=auth_headers,
            files=[("files", ("loose.pdf", pdf, "application/pdf"))],
        )
        assert response.status_code == 200, response.text

        body = (await client.get(BATCHES, headers=auth_headers)).json()
        assert body["batches"] == []
        assert body["total"] == 0


class TestBatchDocuments:
    """Criteria 2 and 3: a batch's files, each with its current status."""

    async def test_lists_the_files_with_status_and_ids(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        batch_id, document_ids = await _upload_batch(
            client, auth_headers, 3, prefix="scan"
        )
        await _set_status(db_session, document_ids[0], "completed")
        await _set_status(db_session, document_ids[1], "processing")

        response = await client.get(_documents_url(batch_id), headers=auth_headers)

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["batch_id"] == str(batch_id)
        assert datetime.fromisoformat(body["created_at"])
        by_id = {document["id"]: document for document in body["documents"]}
        # The ids are what /documents/{id} links are built from.
        assert set(by_id) == set(document_ids)
        assert {document["filename"] for document in body["documents"]} == {
            "scan-0.pdf",
            "scan-1.pdf",
            "scan-2.pdf",
        }
        assert by_id[document_ids[0]]["status"] == "completed"
        assert by_id[document_ids[1]]["status"] == "processing"
        assert by_id[document_ids[2]]["status"] == "queued"
        for document in body["documents"]:
            assert set(document) == {
                "id",
                "filename",
                "status",
                "error_message",
                "created_at",
            }
            assert datetime.fromisoformat(document["created_at"])
            opened = await client.get(
                f"{DOCUMENTS}{document['id']}", headers=auth_headers
            )
            assert opened.status_code == 200

    async def test_files_are_in_upload_order(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        batch_id, document_ids = await _upload_batch(client, auth_headers, 3)
        start = datetime(2026, 11, 20, 12, 0, 0)
        for index, document_id in enumerate(document_ids):
            document = await db_session.get(Document, uuid.UUID(document_id))
            document.created_at = start + timedelta(seconds=index)
        await db_session.commit()

        body = (await client.get(_documents_url(batch_id), headers=auth_headers)).json()

        assert [document["id"] for document in body["documents"]] == document_ids

    async def test_status_change_shows_on_the_next_read(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        """Criterion 3: nothing is cached, so polling sees the worker's
        progress without another upload."""
        batch_id, document_ids = await _upload_batch(client, auth_headers, 2)
        url = _documents_url(batch_id)

        before = (await client.get(url, headers=auth_headers)).json()
        assert {doc["status"] for doc in before["documents"]} == {"queued"}

        await _set_status(db_session, document_ids[0], "processing")
        during = (await client.get(url, headers=auth_headers)).json()
        await _set_status(db_session, document_ids[0], "completed")
        after = (await client.get(url, headers=auth_headers)).json()

        def status_of(body, document_id):
            return next(
                doc["status"] for doc in body["documents"] if doc["id"] == document_id
            )

        assert status_of(during, document_ids[0]) == "processing"
        assert status_of(after, document_ids[0]) == "completed"
        assert status_of(after, document_ids[1]) == "queued"
        listed = (await client.get(BATCHES, headers=auth_headers)).json()
        assert listed["batches"][0]["completed"] == 1
        assert listed["batches"][0]["queued"] == 1

    async def test_failed_file_shows_a_user_facing_error_only(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        batch_id, document_ids = await _upload_batch(client, auth_headers, 2)
        raw = "Traceback (most recent call last): KeyError: 'secret-internal'"
        await _set_status(db_session, document_ids[0], "failed", raw)

        body = (await client.get(_documents_url(batch_id), headers=auth_headers)).json()

        by_id = {document["id"]: document for document in body["documents"]}
        failed = by_id[document_ids[0]]
        assert failed["status"] == "failed"
        assert failed["error_message"]
        assert "secret-internal" not in failed["error_message"]
        assert "Traceback" not in failed["error_message"]
        assert by_id[document_ids[1]]["error_message"] is None

    async def test_trashed_documents_are_left_out(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        batch_id, document_ids = await _upload_batch(client, auth_headers, 2)
        await _trash(client, auth_headers, document_ids[0])

        body = (await client.get(_documents_url(batch_id), headers=auth_headers)).json()
        assert [document["id"] for document in body["documents"]] == [document_ids[1]]

        await _trash(client, auth_headers, document_ids[1])
        emptied = await client.get(_documents_url(batch_id), headers=auth_headers)
        assert emptied.status_code == 200
        assert emptied.json()["documents"] == []

    async def test_only_this_batchs_documents_are_listed(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        first, first_ids = await _upload_batch(client, auth_headers, 2)
        await _upload_batch(client, auth_headers, 1)

        body = (await client.get(_documents_url(first), headers=auth_headers)).json()

        assert {document["id"] for document in body["documents"]} == set(first_ids)


class TestBatchDocumentPages:
    """A large batch is read a page at a time; the summary covers all of it."""

    async def test_files_come_in_pages_with_a_batch_wide_summary(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        batch_id, ids = await _upload_batch(client, auth_headers, 3)
        await _set_status(db_session, ids[0], "completed")
        await _set_status(db_session, ids[1], "completed")
        # The only file still running is not on the first page.
        await _set_status(db_session, ids[2], "processing")

        first = (
            await client.get(
                _documents_url(batch_id), headers=auth_headers, params={"limit": 2}
            )
        ).json()
        second = (
            await client.get(
                _documents_url(batch_id),
                headers=auth_headers,
                params={"limit": 2, "offset": 2},
            )
        ).json()

        assert [doc["id"] for doc in first["documents"]] == ids[:2]
        assert [doc["id"] for doc in second["documents"]] == ids[2:]
        for page in (first, second):
            assert page["summary"]["total"] == 3
            assert page["summary"]["completed"] == 2
            assert page["summary"]["processing"] == 1
        assert (first["limit"], first["offset"]) == (2, 0)

    async def test_summary_reports_the_seal(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        batch_id, ids = await _upload_batch(client, auth_headers, 1)
        await _set_status(db_session, ids[0], "completed")

        before = (
            await client.get(_documents_url(batch_id), headers=auth_headers)
        ).json()
        await client.post(f"{BATCHES}/{batch_id}/seal", headers=auth_headers)
        after = (
            await client.get(_documents_url(batch_id), headers=auth_headers)
        ).json()

        assert before["summary"]["sealed"] is False
        assert after["summary"]["sealed"] is True

    async def test_page_size_is_capped(self, client, auth_headers):
        batch_id = uuid.uuid4()
        too_many = await client.get(
            _documents_url(batch_id), headers=auth_headers, params={"limit": 201}
        )
        negative = await client.get(
            _documents_url(batch_id), headers=auth_headers, params={"offset": -1}
        )
        huge = await client.get(
            _documents_url(batch_id),
            headers=auth_headers,
            params={"offset": 10**30},
        )
        assert too_many.status_code == 422
        assert negative.status_code == 422
        assert huge.status_code == 422


class TestEmptyHistory:
    """Criterion 4: no uploads is an empty list, not an error."""

    async def test_user_with_no_uploads_gets_an_empty_list(self, client, auth_headers):
        response = await client.get(BATCHES, headers=auth_headers)

        assert response.status_code == 200, response.text
        assert response.json() == {
            "batches": [],
            "total": 0,
            "limit": 20,
            "next_cursor": None,
        }


class TestAccess:
    """Criterion 5: another user's batch is denied and nothing leaks."""

    async def test_listing_requires_auth(self, client):
        assert (await client.get(BATCHES)).status_code == 401

    async def test_batch_documents_require_auth(self, client):
        response = await client.get(_documents_url(uuid.uuid4()))
        assert response.status_code == 401

    async def test_unknown_batch_is_404(self, client, auth_headers):
        response = await client.get(_documents_url(uuid.uuid4()), headers=auth_headers)
        assert response.status_code == 404
        assert response.json() == {"detail": "Batch not found"}

    async def test_someone_elses_batch_is_404_and_exposes_nothing(
        self,
        client,
        auth_headers,
        register,
        verify,
        login,
        fake_storage,
        fake_queue,
    ):
        batch_id, document_ids = await _upload_batch(
            client, auth_headers, 2, prefix="private"
        )
        other = await _other_user(register, verify, login)

        response = await client.get(_documents_url(batch_id), headers=other)

        assert response.status_code == 404
        # Exactly what an unknown id answers: no filenames, ids or counts.
        assert response.json() == {"detail": "Batch not found"}
        assert "private" not in response.text
        for document_id in document_ids:
            assert document_id not in response.text

    async def test_history_lists_only_the_callers_batches(
        self,
        client,
        auth_headers,
        register,
        verify,
        login,
        fake_storage,
        fake_queue,
    ):
        mine, _ = await _upload_batch(client, auth_headers, 1)
        other = await _other_user(register, verify, login)
        theirs, _ = await _upload_batch(client, other, 2)

        my_history = (await client.get(BATCHES, headers=auth_headers)).json()
        their_history = (await client.get(BATCHES, headers=other)).json()

        assert [batch["batch_id"] for batch in my_history["batches"]] == [str(mine)]
        assert my_history["total"] == 1
        assert [batch["batch_id"] for batch in their_history["batches"]] == [
            str(theirs)
        ]
        assert their_history["total"] == 1
