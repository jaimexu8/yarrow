"""GET /documents/{id}/export and /markdown: downloading the extracted content (US-16)."""

import io
import json
import uuid
import zipfile

import pytest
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
from yarrow_db.models.region import RegionImage

from tests.conftest import FIXTURES_DIR

DOCUMENTS = "/api/v1/documents/"
UPLOAD = "/api/v1/documents/upload"


def _pdf():
    return (
        "files",
        ("sample.pdf", (FIXTURES_DIR / "sample.pdf").read_bytes(), "application/pdf"),
    )


async def _upload(client, headers) -> uuid.UUID:
    response = await client.post(UPLOAD, headers=headers, files=[_pdf()])
    assert response.status_code == 200, response.text
    return uuid.UUID(response.json()["accepted"][0]["document_id"])


async def _owner_id(client, headers) -> uuid.UUID:
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    return uuid.UUID(me["id"])


async def _complete(db_session, document_id: uuid.UUID) -> None:
    """Mark the document finished and give it two pages with regions.

    The worker is not running in the tests, so the parsed rows are written
    directly. Page 1 has a heading and a list; page 2 a plain paragraph.
    """
    document = await db_session.get(Document, document_id)
    document.status = "completed"
    document.page_count = 2

    page1 = Page(id=uuid.uuid4(), document_id=document_id, page_number=1)
    page2 = Page(id=uuid.uuid4(), document_id=document_id, page_number=2)
    heading = Region(
        id=uuid.uuid4(), page_id=page1.id, reading_order=0, region_type="header"
    )
    paragraph = Region(
        id=uuid.uuid4(), page_id=page1.id, reading_order=1, region_type="paragraph"
    )
    body = Region(
        id=uuid.uuid4(), page_id=page2.id, reading_order=0, region_type="paragraph"
    )
    db_session.add_all(
        [
            page1,
            page2,
            heading,
            paragraph,
            body,
            RegionText(region_id=heading.id, text_content="Quarterly Report"),
            RegionText(
                region_id=paragraph.id,
                text_content="• first item\n• second item\n2024 was a strong year.",
            ),
            RegionText(region_id=body.id, text_content="Second page body."),
        ]
    )
    await db_session.flush()


async def _add_table(
    db_session,
    document_id,
    rows: list[list[str]],
    *,
    title: str | None = None,
    page_number: int = 1,
    reading_order: int = 0,
) -> None:
    """Attach one logical table so csv export has real cells to write."""
    page = Page(id=uuid.uuid4(), document_id=document_id, page_number=page_number)
    region = Region(
        id=uuid.uuid4(),
        page_id=page.id,
        page_number=page_number,
        reading_order=reading_order,
        region_type="table",
    )
    table = Table(
        id=uuid.uuid4(),
        document_id=document_id,
        row_count=len(rows),
        col_count=max((len(row) for row in rows), default=0),
        title=title,
    )
    region_table = RegionTable(
        id=uuid.uuid4(),
        region_id=region.id,
        table_id=table.id,
        reading_order=reading_order,
        row_start=0,
        row_end=max(len(rows) - 1, 0),
        col_start=0,
        col_end=max(len(rows[0]) - 1, 0) if rows else 0,
    )
    cells = [
        TableCell(
            region_table_id=region_table.id,
            row_idx=row_index,
            col_idx=col_index,
            text_content=value,
            is_header=row_index == 0,
            x0=0,
            y0=0,
            x1=1,
            y1=1,
        )
        for row_index, row in enumerate(rows)
        for col_index, value in enumerate(row)
    ]
    db_session.add_all([page, region, table, region_table, *cells])
    await db_session.flush()


async def _direct_document(
    db_session, owner_id: uuid.UUID, filename: str, status: str
) -> uuid.UUID:
    document = Document(
        id=uuid.uuid4(),
        owner_id=owner_id,
        filename=filename,
        file_size_bytes=10,
        file_type="application/pdf",
        storage_key=f"documents/{uuid.uuid4()}/original",
        status=status,
    )
    db_session.add(document)
    await db_session.flush()
    return document.id


@pytest.mark.usefixtures("fake_storage", "fake_queue")
class TestExport:
    async def test_markdown_download(self, client, auth_headers, db_session):
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=auth_headers,
            params={"format": "markdown"},
        )

        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "text/markdown; charset=utf-8"
        body = response.text
        assert "# Quarterly Report" in body
        assert "- first item" in body
        assert "- second item" in body
        assert "2024 was a strong year." in body
        assert "Second page body." in body
        assert "attachment" in response.headers["content-disposition"]
        assert 'filename="sample.md"' in response.headers["content-disposition"]

    async def test_plain_text_download(self, client, auth_headers, db_session):
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=auth_headers,
            params={"format": "text"},
        )

        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "text/plain; charset=utf-8"
        body = response.text
        assert "Quarterly Report\n" in body
        assert "=====" in body
        assert "#" not in body
        assert "|" not in body
        assert 'filename="sample.txt"' in response.headers["content-disposition"]

    async def test_json_download(self, client, auth_headers, db_session):
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=auth_headers,
            params={"format": "json"},
        )

        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "application/json"
        payload = json.loads(response.text)
        assert payload["schema_version"] == 1
        assert payload["pages_included"] == [1, 2]
        assert payload["stats"]["region_count"] == 3
        assert payload["pages"][0]["regions"][0]["text"] == "Quarterly Report"
        assert 'filename="sample.json"' in response.headers["content-disposition"]

    async def test_unprocessed_document_is_a_conflict(
        self, client, auth_headers, db_session
    ):
        document_id = await _upload(client, auth_headers)

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=auth_headers,
            params={"format": "markdown"},
        )

        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "DOCUMENT_NOT_PROCESSED"

    async def test_csv_download(self, client, auth_headers, db_session):
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)
        await _add_table(
            db_session,
            document_id,
            [["Name", "Amount"], ["Rent", "1200"]],
            title="Costs",
            page_number=3,
        )

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=auth_headers,
            params={"format": "csv"},
        )

        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "text/csv; charset=utf-8"
        body = response.text
        assert "Costs" in body
        assert "Name,Amount" in body
        assert "Rent,1200" in body
        assert 'filename="sample.csv"' in response.headers["content-disposition"]

    async def test_csv_writes_formulas_as_text(self, client, auth_headers, db_session):
        """A cell or title a spreadsheet would run is prefixed with an
        apostrophe; a plain negative number is left as a number."""
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)
        await _add_table(
            db_session,
            document_id,
            [["Item", "Amount"], ["=1+1", "-12.50"], ["+cmd|' /C calc'!A0", "@x"]],
            title="=Costs",
            page_number=3,
        )

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=auth_headers,
            params={"format": "csv"},
        )

        assert response.status_code == 200, response.text
        assert response.text.splitlines() == [
            "\ufeff'=Costs",
            "Item,Amount",
            "'=1+1,-12.50",
            "'+cmd|' /C calc'!A0,'@x",
        ]

    async def test_csv_includes_every_table(self, client, auth_headers, db_session):
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)
        await _add_table(
            db_session,
            document_id,
            [["A", "B"], ["1", "2"]],
            title="First",
            page_number=3,
            reading_order=0,
        )
        await _add_table(
            db_session,
            document_id,
            [["C", "D"], ["3", "4"]],
            title="Second",
            page_number=4,
            reading_order=0,
        )

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=auth_headers,
            params={"format": "csv"},
        )

        assert response.status_code == 200, response.text
        body = response.text
        assert "First" in body
        assert "A,B" in body
        assert "Second" in body
        assert "C,D" in body

    async def test_csv_is_blocked_while_processing(
        self, client, auth_headers, db_session
    ):
        document_id = await _upload(client, auth_headers)

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=auth_headers,
            params={"format": "csv"},
        )

        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "DOCUMENT_NOT_PROCESSED"

    @pytest.mark.parametrize("params", [{}, {"format": "xlsx"}])
    async def test_missing_or_unknown_format_is_rejected(
        self, client, auth_headers, db_session, params
    ):
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export", headers=auth_headers, params=params
        )

        assert response.status_code == 422

    async def test_other_users_cannot_export(
        self,
        client,
        auth_headers,
        db_session,
        register,
        verify,
        login,
    ):
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)

        payload, _ = await register()
        await verify(payload["email"])
        token = (await login(payload["email"], payload["password"])).json()
        other = {"Authorization": f"Bearer {token['access_token']}"}

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=other,
            params={"format": "markdown"},
        )

        assert response.status_code == 404

    async def test_page_filter_limits_the_download(
        self, client, auth_headers, db_session
    ):
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=auth_headers,
            params={"format": "json", "page": 1},
        )

        assert response.status_code == 200, response.text
        payload = json.loads(response.text)
        assert payload["pages_included"] == [1]
        assert "Second page body." not in response.text

    async def test_export_requires_authentication(self, client):
        document_id = uuid.uuid4()

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export", params={"format": "markdown"}
        )

        assert response.status_code == 401

    async def test_markdown_endpoint_serves_markdown(
        self, client, auth_headers, db_session
    ):
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)

        response = await client.get(
            f"{DOCUMENTS}{document_id}/markdown", headers=auth_headers
        )

        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "text/markdown; charset=utf-8"
        assert "# Quarterly Report" in response.text
        assert "Second page body." in response.text

    async def test_unicode_filename_keeps_its_characters(
        self, client, auth_headers, db_session
    ):
        owner_id = await _owner_id(client, auth_headers)
        document_id = await _direct_document(
            db_session, owner_id, "Berík report.pdf", "completed"
        )
        await _complete(db_session, document_id)

        response = await client.get(
            f"{DOCUMENTS}{document_id}/export",
            headers=auth_headers,
            params={"format": "markdown"},
        )

        assert response.status_code == 200, response.text
        disposition = response.headers["content-disposition"]
        assert 'filename="Ber-k-report.md"' in disposition
        assert "filename*=UTF-8''Ber%C3%ADk%20report.md" in disposition


async def _add_figure(
    db_session, document_id, page_number: int, image_key: str
) -> None:
    page = (
        await db_session.execute(
            select(Page).where(
                Page.document_id == document_id, Page.page_number == page_number
            )
        )
    ).scalar_one()
    figure = Region(
        id=uuid.uuid4(),
        page_id=page.id,
        page_number=page_number,
        reading_order=5,
        region_type="figure",
    )
    db_session.add_all([figure, RegionImage(region_id=figure.id, image_key=image_key)])
    await db_session.flush()


async def _export(client, headers, document_id, **params):
    return await client.get(
        f"{DOCUMENTS}{document_id}/export", headers=headers, params=params
    )


@pytest.mark.usefixtures("fake_queue")
class TestExportImages:
    async def test_markdown_with_figures_is_a_zip(
        self, client, auth_headers, db_session, fake_storage
    ):
        # Constructs document with a figure
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)
        key = f"documents/{document_id}/figures/a.png"
        fake_storage.objects[key] = b"png-bytes"
        await _add_figure(db_session, document_id, 1, key)

        # Export as markdown
        response = await _export(client, auth_headers, document_id, format="markdown")

        # Check if the response status and headers are correct
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "application/zip"
        assert 'filename="sample.zip"' in response.headers["content-disposition"]

        # Check if the zip file contain the markdown and the image
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert sorted(archive.namelist()) == ["images/figure-1.png", "sample.md"]
            assert archive.read("images/figure-1.png") == b"png-bytes"
            markdown = archive.read("sample.md").decode()

        # Check if the markdown references the image correctly
        assert "(images/figure-1.png)" in markdown
        assert key not in markdown

    async def test_json_references_point_into_the_zip(
        self, client, auth_headers, db_session, fake_storage
    ):
        # Constructs document with a figure
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)
        key = f"documents/{document_id}/figures/a.png"
        fake_storage.objects[key] = b"png-bytes"
        await _add_figure(db_session, document_id, 1, key)

        # Export as JSON
        response = await _export(client, auth_headers, document_id, format="json")

        # Check if the JSON references the image correctly
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            tree = json.loads(archive.read("sample.json"))

        image_keys = [
            region["image_key"]
            for page in tree["pages"]
            for region in page["regions"]
            if region["image_key"]
        ]
        assert image_keys == ["images/figure-1.png"]

    async def test_page_filter_only_includes_that_pages_images(
        self, client, auth_headers, db_session, fake_storage
    ):
        # Constructs document with multiple figures on different pages
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)
        for number in (1, 2):
            key = f"documents/{document_id}/figures/{number}.png"
            fake_storage.objects[key] = f"page-{number}".encode()
            await _add_figure(db_session, document_id, number, key)

        # Export only page 2 as markdown
        response = await _export(
            client, auth_headers, document_id, format="markdown", page=2
        )

        # Check if the zip file contains only the image for page 2 and the markdown
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert sorted(archive.namelist()) == ["images/figure-1.png", "sample.md"]
            assert archive.read("images/figure-1.png") == b"page-2"

    async def test_missing_image_falls_back_to_a_single_file(
        self, client, auth_headers, db_session, fake_storage
    ):
        # Constructs document with a missing image
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)
        await _add_figure(db_session, document_id, 1, "documents/x/gone.png")

        # Export as markdown
        response = await _export(client, auth_headers, document_id, format="markdown")

        # Check if the response falls back to a single file without the missing image
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "text/markdown; charset=utf-8"
        assert "gone.png" not in response.text
        assert "Figure on page 1" in response.text

    async def test_text_export_with_figures_is_zipped_without_rewriting_content(
        self, client, auth_headers, db_session, fake_storage
    ):
        # Constructs document with a figure
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)
        key = f"documents/{document_id}/figures/a.png"
        fake_storage.objects[key] = b"png-bytes"
        await _add_figure(db_session, document_id, 1, key)

        # Export as text
        response = await _export(client, auth_headers, document_id, format="text")

        assert response.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert sorted(archive.namelist()) == ["images/figure-1.png", "sample.txt"]
            assert archive.read("images/figure-1.png") == b"png-bytes"
            text = archive.read("sample.txt").decode()
        assert "[figure on page 1]" in text
        assert key not in text

    async def test_csv_export_with_figures_is_zipped_without_rewriting_content(
        self, client, auth_headers, db_session, fake_storage
    ):
        document_id = await _upload(client, auth_headers)
        await _complete(db_session, document_id)
        await _add_table(
            db_session,
            document_id,
            [["Name", "Amount"], ["Rent", "1200"]],
            title="Costs",
            page_number=3,
        )
        key = f"documents/{document_id}/figures/a.png"
        fake_storage.objects[key] = b"png-bytes"
        await _add_figure(db_session, document_id, 1, key)

        response = await _export(client, auth_headers, document_id, format="csv")

        assert response.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert sorted(archive.namelist()) == ["images/figure-1.png", "sample.csv"]
            assert archive.read("images/figure-1.png") == b"png-bytes"
            csv_body = archive.read("sample.csv").decode("utf-8-sig")
        assert csv_body == "Costs\nName,Amount\nRent,1200\n"

    async def test_unicode_zip_filename_keeps_its_characters(
        self, client, auth_headers, db_session, fake_storage
    ):
        # Constructs document with a unicode filename
        owner_id = await _owner_id(client, auth_headers)
        document_id = await _direct_document(
            db_session, owner_id, "Berík report.pdf", "completed"
        )
        await _complete(db_session, document_id)
        key = f"documents/{document_id}/figures/a.png"
        fake_storage.objects[key] = b"png-bytes"
        await _add_figure(db_session, document_id, 1, key)

        # Export as markdown
        response = await _export(client, auth_headers, document_id, format="markdown")

        # Check if the content-disposition header preserves the unicode filename
        disposition = response.headers["content-disposition"]
        assert 'filename="Ber-k-report.zip"' in disposition
        assert "filename*=UTF-8''Ber%C3%ADk%20report.zip" in disposition
