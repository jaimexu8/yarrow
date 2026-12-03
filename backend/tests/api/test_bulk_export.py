"""POST /documents/bulk-export: several documents' exports in one ZIP (US-115).

The classes follow the story's acceptance criteria. The fifth one, that the
single-document export keeps working, is covered by tests/api/test_export.py,
which this story leaves unchanged.
"""

import io
import json
import threading
import uuid
import zipfile
from datetime import UTC, datetime

import pytest
from yarrow_db.models import Document, DocumentShare, Page, Region, RegionText

from app.api.v1.endpoints import bulk_export as endpoint
from app.services import bulk_export
from app.services.bulk_export import ZipSpool, stored_text_bytes
from tests.api.test_export import (
    _add_figure,
    _add_table,
    _complete,
    _direct_document,
    _owner_id,
)

DOCUMENTS = "/api/v1/documents/"
BULK_EXPORT = "/api/v1/documents/bulk-export"


async def _completed(db_session, owner_id: uuid.UUID, filename: str) -> uuid.UUID:
    """A finished document with the two parsed pages _complete writes."""
    document_id = await _direct_document(db_session, owner_id, filename, "queued")
    await _complete(db_session, document_id)
    return document_id


async def _add_paragraph(db_session, document_id: uuid.UUID, text: str) -> None:
    """One more page holding a paragraph only this document has."""
    page = Page(id=uuid.uuid4(), document_id=document_id, page_number=9)
    region = Region(
        id=uuid.uuid4(), page_id=page.id, reading_order=0, region_type="paragraph"
    )
    db_session.add_all(
        [page, region, RegionText(region_id=region.id, text_content=text)]
    )
    await db_session.flush()


async def _share(
    db_session, document_id: uuid.UUID, user_id: uuid.UUID, permission: str = "view"
) -> None:
    db_session.add(
        DocumentShare(
            document_id=document_id,
            shared_with_user_id=user_id,
            permission=permission,
        )
    )
    await db_session.flush()


NOT_FOUND = {
    "detail": {
        "detail": "One or more of the selected documents could not be found.",
        "code": "DOCUMENTS_NOT_FOUND",
        "documents": [],
    }
}


async def _export(client, headers, document_ids, export_format="markdown"):
    return await client.post(
        BULK_EXPORT,
        headers=headers,
        json={
            "document_ids": [str(document_id) for document_id in document_ids],
            "format": export_format,
        },
    )


def _archive(response) -> zipfile.ZipFile:
    assert response.status_code == 200, response.text
    return zipfile.ZipFile(io.BytesIO(response.content))


@pytest.fixture
async def other_user(register, verify, login, client):
    """A second verified account: (headers, user id)."""
    payload, _ = await register()
    await verify(payload["email"])
    token = (await login(payload["email"], payload["password"])).json()
    headers = {"Authorization": f"Bearer {token['access_token']}"}
    return headers, await _owner_id(client, headers)


class TestZipOfCompletedDocuments:
    """AC1: several completed documents come back as one ZIP of their content."""

    async def test_zip_holds_the_extracted_content_of_every_document(
        self, client, auth_headers, db_session
    ):
        owner_id = await _owner_id(client, auth_headers)
        first = await _completed(db_session, owner_id, "alpha.pdf")
        second = await _completed(db_session, owner_id, "beta.pdf")
        third = await _completed(db_session, owner_id, "gamma.pdf")
        # What _complete writes is the same in every document, so each one
        # also gets a paragraph of its own: a file holding another document's
        # content would otherwise look right.
        markers = {
            "alpha.md": "Only in alpha: 7f3a.",
            "beta.md": "Only in beta: c91e.",
            "gamma.md": "Only in gamma: 04bd.",
        }
        for document_id, marker in zip(
            (first, second, third), markers.values(), strict=True
        ):
            await _add_paragraph(db_session, document_id, marker)

        response = await _export(client, auth_headers, [first, second, third])

        archive = _archive(response)
        assert archive.namelist() == ["alpha.md", "beta.md", "gamma.md"]
        assert archive.testzip() is None
        for name in archive.namelist():
            body = archive.read(name).decode("utf-8")
            assert "# Quarterly Report" in body
            assert "Second page body." in body
            found = {marker for marker in markers.values() if marker in body}
            assert found == {markers[name]}, name

    @pytest.mark.parametrize("export_format", ["markdown", "json", "text"])
    async def test_figure_images_are_left_out_and_their_keys_are_not_written(
        self, client, auth_headers, db_session, export_format
    ):
        owner_id = await _owner_id(client, auth_headers)
        document_id = await _completed(db_session, owner_id, "figures.pdf")
        key = f"users/{owner_id}/figures/secret-key-91c2.png"
        await _add_figure(db_session, document_id, 1, key)
        await db_session.commit()

        response = await _export(client, auth_headers, [document_id], export_format)

        archive = _archive(response)
        # One text entry, no images folder.
        assert len(archive.namelist()) == 1
        body = archive.read(archive.namelist()[0]).decode("utf-8")
        assert "secret-key-91c2" not in body
        assert "Quarterly Report" in body

    async def test_response_is_a_zip_download(self, client, auth_headers, db_session):
        owner_id = await _owner_id(client, auth_headers)
        document_id = await _completed(db_session, owner_id, "alpha.pdf")

        response = await _export(client, auth_headers, [document_id], "text")

        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "application/zip"
        assert int(response.headers["content-length"]) == len(response.content)
        disposition = response.headers["content-disposition"]
        assert disposition.startswith('attachment; filename="yarrow-export-text-')
        assert disposition.endswith('.zip"')

    @pytest.mark.parametrize(
        ("export_format", "extension"),
        [("markdown", "md"), ("text", "txt"), ("csv", "csv"), ("json", "json")],
    )
    async def test_each_file_is_the_single_document_export(
        self, client, auth_headers, db_session, export_format, extension
    ):
        owner_id = await _owner_id(client, auth_headers)
        document_id = await _completed(db_session, owner_id, "costs.pdf")
        await _add_table(
            db_session,
            document_id,
            [["Name", "Amount"], ["Rent", "1200"]],
            title="Costs",
            page_number=3,
        )
        other_id = await _completed(db_session, owner_id, "notes.pdf")

        response = await _export(
            client, auth_headers, [document_id, other_id], export_format
        )
        single = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=auth_headers,
            params={"format": export_format},
        )

        archive = _archive(response)
        assert archive.namelist() == [f"costs.{extension}", f"notes.{extension}"]
        bundled = archive.read(f"costs.{extension}").decode("utf-8")
        if export_format == "json":
            # Each export stamps the moment it was generated.
            ours, theirs = json.loads(bundled), json.loads(single.text)
            ours.pop("generated_at")
            theirs.pop("generated_at")
            assert ours == theirs
        else:
            assert bundled == single.text

    async def test_csv_of_a_document_without_tables_is_the_same_empty_file(
        self, client, auth_headers, db_session
    ):
        """A document with no tables still gets its file, so every selected
        document is accounted for in the archive. The file holds only the
        byte-order mark, exactly as the single csv export does; the dialog
        tells the user to expect that."""
        owner_id = await _owner_id(client, auth_headers)
        with_table = await _completed(db_session, owner_id, "costs.pdf")
        await _add_table(
            db_session,
            with_table,
            [["Name", "Amount"], ["Rent", "1200"]],
            page_number=3,
        )
        without = await _completed(db_session, owner_id, "prose.pdf")

        response = await _export(client, auth_headers, [with_table, without], "csv")
        single = await client.get(
            f"{DOCUMENTS}{without}/export",
            headers=auth_headers,
            params={"format": "csv"},
        )

        archive = _archive(response)
        assert archive.namelist() == ["costs.csv", "prose.csv"]
        assert "Rent,1200" in archive.read("costs.csv").decode("utf-8")
        assert archive.read("prose.csv") == "\ufeff".encode()
        assert archive.read("prose.csv") == single.content

    async def test_csv_formulas_are_written_as_text_like_the_single_export(
        self, client, auth_headers, db_session
    ):
        owner_id = await _owner_id(client, auth_headers)
        document_id = await _completed(db_session, owner_id, "ledger.pdf")
        await _add_table(
            db_session,
            document_id,
            [["Item", "Amount"], ['=HYPERLINK("http://evil","x")', "-12.50"]],
            title="@SUM(A1:A9)",
            page_number=3,
        )

        response = await _export(client, auth_headers, [document_id], "csv")
        single = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=auth_headers,
            params={"format": "csv"},
        )

        body = _archive(response).read("ledger.csv").decode("utf-8")
        assert body == single.text
        assert body.splitlines() == [
            "\ufeff'@SUM(A1:A9)",
            "Item,Amount",
            '"\'=HYPERLINK(""http://evil"",""x"")",-12.50',
        ]

    async def test_files_follow_the_order_of_the_request(
        self, client, auth_headers, db_session
    ):
        owner_id = await _owner_id(client, auth_headers)
        first = await _completed(db_session, owner_id, "alpha.pdf")
        second = await _completed(db_session, owner_id, "beta.pdf")

        response = await _export(client, auth_headers, [second, first])

        assert _archive(response).namelist() == ["beta.md", "alpha.md"]

    async def test_a_repeated_id_is_exported_once(
        self, client, auth_headers, db_session
    ):
        owner_id = await _owner_id(client, auth_headers)
        document_id = await _completed(db_session, owner_id, "alpha.pdf")

        response = await _export(client, auth_headers, [document_id, document_id])

        assert _archive(response).namelist() == ["alpha.md"]

    async def test_requires_a_login(self, client, db_session):
        response = await client.post(
            BULK_EXPORT,
            json={"document_ids": [str(uuid.uuid4())], "format": "markdown"},
        )

        assert response.status_code == 401

    @pytest.mark.parametrize(
        "body",
        [
            {"document_ids": [], "format": "markdown"},
            {"document_ids": [str(uuid.uuid4())]},
            {"document_ids": [str(uuid.uuid4())], "format": "xlsx"},
            {"document_ids": ["not-a-uuid"], "format": "markdown"},
            {"format": "markdown"},
        ],
    )
    async def test_a_malformed_request_is_rejected(self, client, auth_headers, body):
        response = await client.post(BULK_EXPORT, headers=auth_headers, json=body)

        assert response.status_code == 422


class TestDistinctNames:
    """AC2: documents with the same name get distinct files in the ZIP."""

    async def test_same_named_documents_get_numbered_names(
        self, client, auth_headers, db_session
    ):
        owner_id = await _owner_id(client, auth_headers)
        ids = [await _completed(db_session, owner_id, "report.pdf") for _ in range(3)]

        response = await _export(client, auth_headers, ids)

        archive = _archive(response)
        assert archive.namelist() == ["report.md", "report (2).md", "report (3).md"]
        assert len(set(archive.namelist())) == 3
        for name in archive.namelist():
            assert "# Quarterly Report" in archive.read(name).decode("utf-8")

    async def test_names_that_only_differ_by_case_or_extension_stay_apart(
        self, client, auth_headers, db_session
    ):
        owner_id = await _owner_id(client, auth_headers)
        ids = [
            await _completed(db_session, owner_id, "Report.pdf"),
            await _completed(db_session, owner_id, "report.PNG"),
        ]

        response = await _export(client, auth_headers, ids)

        names = _archive(response).namelist()
        assert names == ["Report.md", "report (2).md"]
        assert len({name.casefold() for name in names}) == 2

    async def test_names_cannot_escape_the_archive(
        self, client, auth_headers, db_session
    ):
        owner_id = await _owner_id(client, auth_headers)
        ids = [
            await _completed(db_session, owner_id, "../../etc/passwd.pdf"),
            await _completed(db_session, owner_id, "..\\..\\secrets\\keys.pdf"),
            await _completed(db_session, owner_id, "/abs/olute.pdf"),
            await _completed(db_session, owner_id, "...pdf"),
        ]

        response = await _export(client, auth_headers, ids)

        names = _archive(response).namelist()
        assert names == ["passwd.md", "keys.md", "olute.md", f"document-{ids[3]}.md"]
        for name in names:
            assert "/" not in name
            assert "\\" not in name
            assert ".." not in name


class TestOtherUsersDocuments:
    """AC3: someone else's document rejects the request and exposes nothing."""

    async def test_another_users_document_rejects_the_whole_request(
        self, client, auth_headers, db_session, other_user
    ):
        _, other_id = other_user
        owner_id = await _owner_id(client, auth_headers)
        mine = await _completed(db_session, owner_id, "mine.pdf")
        theirs = await _completed(db_session, other_id, "their-secret-plan.pdf")

        response = await _export(client, auth_headers, [mine, theirs])

        assert response.status_code == 404
        assert response.headers["content-type"] == "application/json"
        assert response.json() == {
            "detail": {
                "detail": "One or more of the selected documents could not be found.",
                "code": "DOCUMENTS_NOT_FOUND",
                "documents": [],
            }
        }
        # Nothing of the other user's document, nor which id it was.
        assert "their-secret-plan" not in response.text
        assert "Quarterly Report" not in response.text
        assert str(theirs) not in response.text

    @pytest.mark.parametrize("permission", ["view", "review"])
    async def test_a_document_only_shared_with_the_caller_is_rejected(
        self, client, auth_headers, db_session, other_user, permission
    ):
        """Bulk export is for the caller's own documents. One shared with
        them belongs to another user, so it is refused exactly like an id
        that does not exist, even alongside a document of their own."""
        recipient_headers, recipient_id = other_user
        owner_id = await _owner_id(client, auth_headers)
        shared = await _completed(db_session, owner_id, "their-shared-plan.pdf")
        await _share(db_session, shared, recipient_id, permission)
        mine = await _completed(db_session, recipient_id, "mine.pdf")

        alone = await _export(client, recipient_headers, [shared])
        mixed = await _export(client, recipient_headers, [mine, shared])
        unknown = await _export(client, recipient_headers, [mine, uuid.uuid4()])

        for response in (alone, mixed):
            assert response.status_code == 404
            assert response.headers["content-type"] == "application/json"
            assert response.json() == NOT_FOUND == unknown.json()
            assert "their-shared-plan" not in response.text
            assert "Quarterly Report" not in response.text
            assert str(shared) not in response.text

    async def test_the_single_export_still_serves_a_shared_document(
        self, client, auth_headers, db_session, other_user
    ):
        """Only the bulk export became owner-only."""
        recipient_headers, recipient_id = other_user
        owner_id = await _owner_id(client, auth_headers)
        shared = await _completed(db_session, owner_id, "shared.pdf")
        await _share(db_session, shared, recipient_id)

        single = await client.get(
            f"{DOCUMENTS}{shared}/export",
            headers=recipient_headers,
            params={"format": "markdown"},
        )
        owner_bulk = await _export(client, auth_headers, [shared])

        assert single.status_code == 200, single.text
        assert "# Quarterly Report" in single.text
        assert _archive(owner_bulk).namelist() == ["shared.md"]

    async def test_an_unknown_id_looks_exactly_like_someone_elses(
        self, client, auth_headers, db_session, other_user
    ):
        _, other_id = other_user
        owner_id = await _owner_id(client, auth_headers)
        mine = await _completed(db_session, owner_id, "mine.pdf")
        theirs = await _completed(db_session, other_id, "theirs.pdf")

        foreign = await _export(client, auth_headers, [mine, theirs])
        unknown = await _export(client, auth_headers, [mine, uuid.uuid4()])

        assert unknown.status_code == foreign.status_code == 404
        assert unknown.json() == foreign.json()

    async def test_another_users_unfinished_document_is_not_named(
        self, client, auth_headers, db_session, other_user
    ):
        """Not found wins over not finished, so the status does not leak."""
        _, other_id = other_user
        theirs = await _direct_document(
            db_session, other_id, "their-draft.pdf", "processing"
        )

        response = await _export(client, auth_headers, [theirs])

        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "DOCUMENTS_NOT_FOUND"
        assert "their-draft" not in response.text
        assert "processing" not in response.text

    async def test_a_document_in_the_trash_is_not_found(
        self, client, auth_headers, db_session
    ):
        owner_id = await _owner_id(client, auth_headers)
        document_id = await _completed(db_session, owner_id, "gone.pdf")
        document = await db_session.get(Document, document_id)
        # The column is a naive UTC timestamp.
        document.deleted_at = datetime.now(UTC).replace(tzinfo=None)
        await db_session.flush()

        response = await _export(client, auth_headers, [document_id])

        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "DOCUMENTS_NOT_FOUND"


class TestChangesWhileBuilding:
    """Building takes time; the selection is checked again before it is sent."""

    async def test_a_document_given_away_while_building_is_not_exported(
        self, client, auth_headers, db_session, other_user, monkeypatch
    ):
        """A later document stops being the caller's, and is then edited,
        while the archive is still on its first document. The edit was never
        the caller's to read."""
        _, other_id = other_user
        owner_id = await _owner_id(client, auth_headers)
        first = await _completed(db_session, owner_id, "first.pdf")
        later = await _completed(db_session, owner_id, "later.pdf")
        load = endpoint.load_document_tree
        loaded: list[uuid.UUID] = []

        async def give_away_then_load(db, access, **kwargs):
            if not loaded:
                document = await db_session.get(Document, later)
                document.owner_id = other_id
                await _add_paragraph(db_session, later, "Written by the new owner.")
            loaded.append(access.document.id)
            return await load(db, access, **kwargs)

        monkeypatch.setattr(endpoint, "load_document_tree", give_away_then_load)

        response = await _export(client, auth_headers, [first, later])

        assert loaded == [first, later]
        assert response.status_code == 404
        assert response.headers["content-type"] == "application/json"
        assert response.json() == NOT_FOUND

    async def test_a_document_trashed_while_building_is_not_exported(
        self, client, auth_headers, db_session, monkeypatch
    ):
        owner_id = await _owner_id(client, auth_headers)
        first = await _completed(db_session, owner_id, "first.pdf")
        later = await _completed(db_session, owner_id, "later.pdf")
        load = endpoint.load_document_tree

        async def trash_then_load(db, access, **kwargs):
            document = await db_session.get(Document, later)
            document.deleted_at = datetime.now(UTC).replace(tzinfo=None)
            await db_session.flush()
            return await load(db, access, **kwargs)

        monkeypatch.setattr(endpoint, "load_document_tree", trash_then_load)

        response = await _export(client, auth_headers, [first, later])

        assert response.status_code == 404
        assert response.json() == NOT_FOUND

    async def test_a_document_reprocessed_while_building_is_named(
        self, client, auth_headers, db_session, monkeypatch
    ):
        """Its content is being replaced, so what was read may be half of it."""
        owner_id = await _owner_id(client, auth_headers)
        first = await _completed(db_session, owner_id, "first.pdf")
        later = await _completed(db_session, owner_id, "later.pdf")
        load = endpoint.load_document_tree

        async def reprocess_then_load(db, access, **kwargs):
            document = await db_session.get(Document, later)
            document.status = "processing"
            await db_session.flush()
            return await load(db, access, **kwargs)

        monkeypatch.setattr(endpoint, "load_document_tree", reprocess_then_load)

        response = await _export(client, auth_headers, [first, later])

        assert response.status_code == 409
        detail = response.json()["detail"]
        assert detail["code"] == "DOCUMENTS_NOT_PROCESSED"
        assert [item["filename"] for item in detail["documents"]] == ["later.pdf"]


class TestServerResources:
    """A large or slow export must not hold up the rest of the server."""

    async def test_the_database_is_released_before_the_download_streams(
        self, client, auth_headers, db_session, monkeypatch
    ):
        owner_id = await _owner_id(client, auth_headers)
        document_id = await _completed(db_session, owner_id, "alpha.pdf")
        chunks = ZipSpool.chunks
        in_transaction: list[bool] = []

        def watched(self):
            # Runs when the first chunk is asked for, i.e. while streaming.
            in_transaction.append(db_session.in_transaction())
            yield from chunks(self)

        monkeypatch.setattr(ZipSpool, "chunks", watched)

        response = await _export(client, auth_headers, [document_id])

        assert _archive(response).namelist() == ["alpha.md"]
        assert in_transaction == [False]

    @pytest.mark.parametrize("export_format", ["markdown", "text", "csv", "json"])
    async def test_rendering_runs_off_the_event_loop(
        self, client, auth_headers, db_session, monkeypatch, export_format
    ):
        owner_id = await _owner_id(client, auth_headers)
        document_id = await _completed(db_session, owner_id, "alpha.pdf")
        loop_thread = threading.get_ident()
        render = endpoint.export_chunks
        rendered_on: list[int] = []

        def watched(*args, **kwargs):
            rendered_on.append(threading.get_ident())
            return render(*args, **kwargs)

        monkeypatch.setattr(endpoint, "export_chunks", watched)

        response = await _export(client, auth_headers, [document_id], export_format)

        assert response.status_code == 200, response.text
        assert len(rendered_on) == 1
        assert rendered_on[0] != loop_thread


class TestUnfinishedDocuments:
    """AC4: an unfinished document is rejected with a reason the UI can show."""

    @pytest.mark.parametrize(
        ("status", "reason"),
        [
            ("queued", "Waiting to be processed"),
            ("processing", "Still being processed"),
            ("failed", "Processing failed"),
            ("canceled", "Processing was canceled"),
        ],
    )
    async def test_an_unfinished_document_is_named_with_its_reason(
        self, client, auth_headers, db_session, status, reason
    ):
        owner_id = await _owner_id(client, auth_headers)
        done = await _completed(db_session, owner_id, "done.pdf")
        pending = await _direct_document(db_session, owner_id, "pending.pdf", status)

        response = await _export(client, auth_headers, [done, pending])

        assert response.status_code == 409
        detail = response.json()["detail"]
        assert detail["code"] == "DOCUMENTS_NOT_PROCESSED"
        assert detail["detail"] == (
            "1 selected document has not finished processing, so it cannot be "
            "exported yet."
        )
        # Only the unfinished document is listed, not the finished one.
        assert detail["documents"] == [
            {
                "document_id": str(pending),
                "filename": "pending.pdf",
                "status": status,
                "reason": reason,
            }
        ]

    async def test_every_unfinished_document_is_listed(
        self, client, auth_headers, db_session
    ):
        owner_id = await _owner_id(client, auth_headers)
        queued = await _direct_document(db_session, owner_id, "one.pdf", "queued")
        failed = await _direct_document(db_session, owner_id, "two.pdf", "failed")

        response = await _export(client, auth_headers, [queued, failed])

        assert response.status_code == 409
        detail = response.json()["detail"]
        assert detail["detail"].startswith("2 selected documents have not finished")
        assert [item["filename"] for item in detail["documents"]] == [
            "one.pdf",
            "two.pdf",
        ]


class TestLimits:
    """The archive is bounded in document count and in size."""

    async def test_too_many_documents_is_rejected_with_the_limit(
        self, client, auth_headers, db_session, monkeypatch
    ):
        monkeypatch.setattr(bulk_export, "MAX_DOCUMENTS", 2)
        owner_id = await _owner_id(client, auth_headers)
        ids = [
            await _completed(db_session, owner_id, f"doc-{index}.pdf")
            for index in range(3)
        ]

        response = await _export(client, auth_headers, ids)

        assert response.status_code == 413
        detail = response.json()["detail"]
        assert detail["code"] == "BULK_EXPORT_TOO_MANY_DOCUMENTS"
        assert "up to 2 documents" in detail["detail"]
        assert "3 are selected" in detail["detail"]

    async def test_the_count_limit_allows_exactly_the_maximum(
        self, client, auth_headers, db_session, monkeypatch
    ):
        monkeypatch.setattr(bulk_export, "MAX_DOCUMENTS", 2)
        owner_id = await _owner_id(client, auth_headers)
        ids = [
            await _completed(db_session, owner_id, f"doc-{index}.pdf")
            for index in range(2)
        ]

        response = await _export(client, auth_headers, ids)

        assert _archive(response).namelist() == ["doc-0.md", "doc-1.md"]

    async def test_an_archive_over_the_size_limit_is_rejected(
        self, client, auth_headers, db_session, monkeypatch
    ):
        owner_id = await _owner_id(client, auth_headers)
        ids = [
            await _completed(db_session, owner_id, "alpha.pdf"),
            await _completed(db_session, owner_id, "beta.pdf"),
        ]
        one = _archive(await _export(client, auth_headers, ids[:1]))
        one_size = one.getinfo("alpha.md").file_size
        # Room for one document's export, not for two.
        monkeypatch.setattr(bulk_export, "MAX_TOTAL_BYTES", one_size + 1)

        response = await _export(client, auth_headers, ids)

        assert response.status_code == 413
        assert response.headers["content-type"] == "application/json"
        detail = response.json()["detail"]
        assert detail["code"] == "BULK_EXPORT_TOO_LARGE"
        assert "too large to export together" in detail["detail"]

    @pytest.mark.parametrize("unreadable", ["someone-elses", "unknown"])
    async def test_an_unreadable_id_in_an_over_limit_selection_is_not_found(
        self, client, auth_headers, db_session, other_user, monkeypatch, unreadable
    ):
        """Not found wins over too many: the count must not be a way to tell
        that every id in a long list exists."""
        monkeypatch.setattr(bulk_export, "MAX_DOCUMENTS", 2)
        _, other_id = other_user
        owner_id = await _owner_id(client, auth_headers)
        ids = [
            await _completed(db_session, owner_id, f"doc-{index}.pdf")
            for index in range(2)
        ]
        if unreadable == "unknown":
            ids.append(uuid.uuid4())
        else:
            ids.append(await _completed(db_session, other_id, "theirs.pdf"))

        response = await _export(client, auth_headers, ids)

        assert response.status_code == 404
        assert response.json() == NOT_FOUND

    async def test_an_unfinished_document_in_an_over_limit_selection_is_too_many(
        self, client, auth_headers, db_session, monkeypatch
    ):
        monkeypatch.setattr(bulk_export, "MAX_DOCUMENTS", 2)
        owner_id = await _owner_id(client, auth_headers)
        ids = [
            await _completed(db_session, owner_id, "one.pdf"),
            await _completed(db_session, owner_id, "two.pdf"),
            await _direct_document(db_session, owner_id, "three.pdf", "queued"),
        ]

        response = await _export(client, auth_headers, ids)

        assert response.status_code == 413
        assert response.json()["detail"]["code"] == "BULK_EXPORT_TOO_MANY_DOCUMENTS"

    async def test_json_that_cannot_fit_is_refused_before_anything_is_loaded(
        self, client, auth_headers, db_session, monkeypatch
    ):
        owner_id = await _owner_id(client, auth_headers)
        ids = [
            await _completed(db_session, owner_id, "alpha.pdf"),
            await _completed(db_session, owner_id, "beta.pdf"),
        ]
        stored = await stored_text_bytes(db_session, ids)
        # Less than the text the two documents hold between them.
        monkeypatch.setattr(bulk_export, "MAX_TOTAL_BYTES", sum(stored.values()) - 1)
        load = endpoint.load_document_tree
        loaded: list[uuid.UUID] = []

        async def counted(db, access, **kwargs):
            loaded.append(access.document.id)
            return await load(db, access, **kwargs)

        monkeypatch.setattr(endpoint, "load_document_tree", counted)

        response = await _export(client, auth_headers, ids, "json")

        assert response.status_code == 413
        assert response.json()["detail"]["code"] == "BULK_EXPORT_TOO_LARGE"
        assert loaded == []

    async def test_a_later_json_document_that_cannot_fit_is_not_loaded(
        self, client, auth_headers, db_session, monkeypatch
    ):
        """The first document's real export is larger than its stored text, so
        what is left is known to be too little before the second is read."""
        owner_id = await _owner_id(client, auth_headers)
        first = await _completed(db_session, owner_id, "alpha.pdf")
        second = await _completed(db_session, owner_id, "beta.pdf")
        stored = await stored_text_bytes(db_session, [first, second])
        one = _archive(await _export(client, auth_headers, [first], "json"))
        first_size = one.getinfo("alpha.json").file_size
        # Passes the check on stored text alone, fails once the first is in.
        monkeypatch.setattr(
            bulk_export, "MAX_TOTAL_BYTES", first_size + stored[second] - 1
        )
        load = endpoint.load_document_tree
        loaded: list[uuid.UUID] = []

        async def counted(db, access, **kwargs):
            loaded.append(access.document.id)
            return await load(db, access, **kwargs)

        monkeypatch.setattr(endpoint, "load_document_tree", counted)

        response = await _export(client, auth_headers, [first, second], "json")

        assert response.status_code == 413
        assert response.json()["detail"]["code"] == "BULK_EXPORT_TOO_LARGE"
        assert loaded == [first]

    async def test_stored_text_is_never_more_than_the_json_export(
        self, client, auth_headers, db_session
    ):
        """The early refusal is only safe if it never overestimates."""
        owner_id = await _owner_id(client, auth_headers)
        document_id = await _completed(db_session, owner_id, "costs.pdf")
        await _add_paragraph(db_session, document_id, "Año fiscal: ¥ 1 200 → 😀")
        await _add_table(
            db_session,
            document_id,
            [["Name", "Amount"], ["Rent", "1200"]],
            page_number=3,
        )
        empty = await _direct_document(db_session, owner_id, "empty.pdf", "completed")

        stored = await stored_text_bytes(db_session, [document_id, empty])

        cells = len("NameAmountRent1200")
        paragraphs = sum(
            len(text.encode("utf-8"))
            for text in (
                "Quarterly Report",
                "• first item\n• second item\n2024 was a strong year.",
                "Second page body.",
                "Año fiscal: ¥ 1 200 → 😀",
            )
        )
        assert stored == {document_id: cells + paragraphs}
        archive = _archive(await _export(client, auth_headers, [document_id], "json"))
        assert stored[document_id] < archive.getinfo("costs.json").file_size
