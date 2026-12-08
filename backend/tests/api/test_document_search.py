"""us-94: search within a single document, returning match pages."""

import uuid

from sqlalchemy import select
from yarrow_db.models import (
    Document,
    Page,
    Region,
    RegionTable,
    RegionText,
    Table,
    TableCell,
)

from tests.conftest import FIXTURES_DIR

UPLOAD = "/api/v1/documents/upload"


def _search_url(document_id) -> str:
    return f"/api/v1/documents/{document_id}/search"


async def _upload(client, headers, name="sample.pdf"):
    pdf = (FIXTURES_DIR / "sample.pdf").read_bytes()
    response = await client.post(
        UPLOAD,
        headers=headers,
        data={"allow_duplicate": "true"},
        files=[("files", (name, pdf, "application/pdf"))],
    )
    return uuid.UUID(response.json()["accepted"][0]["document_id"])


async def _page(db_session, document_id, page_number):
    result = await db_session.execute(
        select(Page).where(
            Page.document_id == document_id, Page.page_number == page_number
        )
    )
    page = result.scalar_one_or_none()
    if page is None:
        page = Page(id=uuid.uuid4(), document_id=document_id, page_number=page_number)
        db_session.add(page)
        await db_session.flush()
    return page


async def _add_text(db_session, document_id, text, page_number=1, reading_order=0):
    page = await _page(db_session, document_id, page_number)
    region = Region(
        id=uuid.uuid4(),
        page_id=page.id,
        page_number=page_number,
        reading_order=reading_order,
        region_type="paragraph",
        is_artifact=False,
    )
    db_session.add_all([region, RegionText(region_id=region.id, text_content=text)])
    document = await db_session.get(Document, document_id)
    document.status = "completed"
    document.page_count = max(document.page_count or 0, page_number)
    await db_session.flush()
    return region.id


async def _add_artifact(db_session, document_id, text, page_number=1, reading_order=0):
    page = await _page(db_session, document_id, page_number)
    region = Region(
        id=uuid.uuid4(),
        page_id=page.id,
        page_number=page_number,
        reading_order=reading_order,
        region_type="header",
        is_artifact=True,
    )
    db_session.add_all([region, RegionText(region_id=region.id, text_content=text)])
    document = await db_session.get(Document, document_id)
    document.status = "completed"
    document.page_count = max(document.page_count or 0, page_number)
    await db_session.flush()
    return region.id


async def _add_table_cell(
    db_session, document_id, text, page_number=1, reading_order=0
):
    page = await _page(db_session, document_id, page_number)
    table = Table(id=uuid.uuid4(), document_id=document_id)
    region = Region(
        id=uuid.uuid4(),
        page_id=page.id,
        page_number=page_number,
        reading_order=reading_order,
        region_type="table",
        is_artifact=False,
    )
    region_table = RegionTable(
        id=uuid.uuid4(),
        region_id=region.id,
        table_id=table.id,
        reading_order=0,
        row_start=0,
        row_end=0,
        col_start=0,
        col_end=0,
    )
    cell = TableCell(
        id=uuid.uuid4(),
        region_table_id=region_table.id,
        row_idx=0,
        col_idx=0,
        text_content=text,
    )
    db_session.add_all([table, region, region_table, cell])
    document = await db_session.get(Document, document_id)
    document.status = "completed"
    document.page_count = max(document.page_count or 0, page_number)
    await db_session.flush()
    return region.id


async def _other_headers(register, verify, login):
    payload, _ = await register()
    await verify(payload["email"])
    token = (await login(payload["email"], payload["password"])).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


class TestDocumentSearch:
    async def test_requires_auth(self, client, auth_headers, fake_storage, fake_queue):
        document_id = await _upload(client, auth_headers)
        assert (
            await client.get(_search_url(document_id), params={"q": "hello"})
        ).status_code == 401

    async def test_blank_query_is_empty(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        document_id = await _upload(client, auth_headers)
        await _add_text(db_session, document_id, "the quarterly summary")

        response = await client.get(
            _search_url(document_id), params={"q": "  "}, headers=auth_headers
        )
        assert response.status_code == 200
        assert response.json() == {"matches": [], "pages": []}

    async def test_match_returns_region_and_pages(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        document_id = await _upload(client, auth_headers)
        first = await _add_text(
            db_session, document_id, "quarterly plan", page_number=1, reading_order=0
        )
        second = await _add_text(
            db_session,
            document_id,
            "later quarterly review",
            page_number=2,
            reading_order=0,
        )
        await _add_text(
            db_session, document_id, "unrelated text", page_number=3, reading_order=0
        )

        response = await client.get(
            _search_url(document_id), params={"q": "quarterly"}, headers=auth_headers
        )
        assert response.status_code == 200
        body = response.json()
        assert body["pages"] == [1, 2]
        assert [row["region_id"] for row in body["matches"]] == [
            str(first),
            str(second),
        ]
        assert [row["page_number"] for row in body["matches"]] == [1, 2]

    async def test_no_match_is_empty(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        document_id = await _upload(client, auth_headers)
        await _add_text(db_session, document_id, "the quarterly summary")

        response = await client.get(
            _search_url(document_id), params={"q": "zebra"}, headers=auth_headers
        )
        assert response.status_code == 200
        assert response.json() == {"matches": [], "pages": []}

    async def test_repeated_query_keeps_match_order(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        """Enter-to-next relies on a stable ordered list of matches."""
        document_id = await _upload(client, auth_headers)
        first = await _add_text(
            db_session, document_id, "alpha match", page_number=1, reading_order=0
        )
        second = await _add_text(
            db_session, document_id, "beta match", page_number=2, reading_order=0
        )
        third = await _add_text(
            db_session, document_id, "gamma match", page_number=3, reading_order=0
        )

        first_response = await client.get(
            _search_url(document_id), params={"q": "match"}, headers=auth_headers
        )
        second_response = await client.get(
            _search_url(document_id), params={"q": "match"}, headers=auth_headers
        )
        assert first_response.status_code == 200
        assert second_response.json() == first_response.json()
        assert [row["region_id"] for row in first_response.json()["matches"]] == [
            str(first),
            str(second),
            str(third),
        ]
        assert first_response.json()["pages"] == [1, 2, 3]

    async def test_other_users_document_is_hidden(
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
        other = await _other_headers(register, verify, login)
        theirs = await _upload(client, other, "secret.pdf")
        await _add_text(db_session, theirs, "the quarterly summary")

        response = await client.get(
            _search_url(theirs), params={"q": "quarterly"}, headers=auth_headers
        )
        assert response.status_code == 404

    async def test_page_artifacts_are_excluded(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        document_id = await _upload(client, auth_headers)
        await _add_artifact(
            db_session, document_id, "Acme confidential", reading_order=0
        )
        body = await _add_text(
            db_session, document_id, "Acme body copy", reading_order=1
        )

        response = await client.get(
            _search_url(document_id), params={"q": "Acme"}, headers=auth_headers
        )
        assert response.status_code == 200
        assert response.json()["matches"] == [
            {"region_id": str(body), "page_number": 1, "cell_id": None}
        ]
        assert response.json()["pages"] == [1]

    async def test_table_cell_match(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        document_id = await _upload(client, auth_headers)
        region_id = await _add_table_cell(
            db_session, document_id, "quarterly cost", page_number=2
        )
        cell_id = (
            (
                await db_session.execute(
                    select(TableCell).join(
                        RegionTable, TableCell.region_table_id == RegionTable.id
                    )
                )
            )
            .scalar_one()
            .id
        )

        response = await client.get(
            _search_url(document_id), params={"q": "quarterly"}, headers=auth_headers
        )
        assert response.status_code == 200
        assert response.json()["matches"] == [
            {
                "region_id": str(region_id),
                "page_number": 2,
                "cell_id": str(cell_id),
            }
        ]
        assert response.json()["pages"] == [2]

    async def test_each_matching_table_cell_is_its_own_hit(
        self, client, auth_headers, fake_storage, fake_queue, db_session
    ):
        document_id = await _upload(client, auth_headers)
        page = await _page(db_session, document_id, 1)
        table = Table(id=uuid.uuid4(), document_id=document_id)
        region = Region(
            id=uuid.uuid4(),
            page_id=page.id,
            page_number=1,
            reading_order=0,
            region_type="table",
            is_artifact=False,
        )
        region_table = RegionTable(
            id=uuid.uuid4(),
            region_id=region.id,
            table_id=table.id,
            reading_order=0,
            row_start=0,
            row_end=1,
            col_start=0,
            col_end=0,
        )
        first = TableCell(
            id=uuid.uuid4(),
            region_table_id=region_table.id,
            row_idx=0,
            col_idx=0,
            text_content="as a user first",
        )
        second = TableCell(
            id=uuid.uuid4(),
            region_table_id=region_table.id,
            row_idx=1,
            col_idx=0,
            text_content="as a user second",
        )
        db_session.add_all([table, region, region_table, first, second])
        document = await db_session.get(Document, document_id)
        document.status = "completed"
        document.page_count = 1
        await db_session.flush()

        response = await client.get(
            _search_url(document_id), params={"q": "as a user"}, headers=auth_headers
        )
        assert response.status_code == 200
        assert response.json()["matches"] == [
            {
                "region_id": str(region.id),
                "page_number": 1,
                "cell_id": str(first.id),
            },
            {
                "region_id": str(region.id),
                "page_number": 1,
                "cell_id": str(second.id),
            },
        ]

    async def test_query_longer_than_cap_is_422(
        self, client, auth_headers, fake_storage, fake_queue
    ):
        document_id = await _upload(client, auth_headers)
        response = await client.get(
            _search_url(document_id),
            params={"q": "a" * 501},
            headers=auth_headers,
        )
        assert response.status_code == 422
