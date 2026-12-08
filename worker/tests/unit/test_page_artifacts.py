"""US-88: repeated headers, footers, and page numbers become page artifacts."""

import uuid

from yarrow_db.models import Page, Region, Table
from yarrow_db.models.region import RegionText
from yarrow_db.models.table import RegionTable, TableCell

from app.pipeline.page_artifacts import (
    PAGE_NUMBER_SIGNATURE,
    apply_page_artifacts,
    mark_page_artifacts,
    normalize_text,
    page_number_key,
)


def _page(session, document_id, number, *, width=100.0, height=200.0):
    page = Page(
        id=uuid.uuid4(),
        document_id=document_id,
        page_number=number,
        status="completed",
        width=width,
        height=height,
    )
    session.add(page)
    return page


def _text_region(
    session,
    page,
    *,
    reading_order,
    text,
    y0,
    y1,
    region_type="paragraph",
    x0=10.0,
    x1=90.0,
):
    region = Region(
        id=uuid.uuid4(),
        page_id=page.id,
        page_number=page.page_number,
        reading_order=reading_order,
        region_type=region_type,
        is_artifact=False,
        x0=x0,
        y0=y0,
        x1=x1,
        y1=y1,
    )
    region_text = RegionText(
        id=uuid.uuid4(),
        region_id=region.id,
        text_content=text,
    )
    session.add_all([region, region_text])
    return region


class TestPageNumberKey:
    def test_plain_digits(self):
        assert page_number_key("12") == PAGE_NUMBER_SIGNATURE

    def test_page_prefix(self):
        assert page_number_key("Page 3") == PAGE_NUMBER_SIGNATURE

    def test_of_form(self):
        assert page_number_key("2 of 10") == PAGE_NUMBER_SIGNATURE

    def test_title_is_not_a_page_number(self):
        assert page_number_key("Annual Report") is None


class TestMarkPageArtifacts:
    def test_repeated_header_and_footer_are_marked(self, sessions, seed):
        document, _job = seed(page_count=3, status="processing")
        with sessions() as session:
            pages = [_page(session, document.id, n) for n in range(1, 4)]
            headers = []
            footers = []
            for index, page in enumerate(pages):
                headers.append(
                    _text_region(
                        session,
                        page,
                        reading_order=0,
                        text="Acme Corp Confidential",
                        y0=2.0,
                        y1=12.0,
                        region_type="header",
                    )
                )
                _text_region(
                    session,
                    page,
                    reading_order=1,
                    text=f"Body on page {index + 1}",
                    y0=40.0,
                    y1=80.0,
                )
                footers.append(
                    _text_region(
                        session,
                        page,
                        reading_order=2,
                        text="www.acme.example",
                        y0=180.0,
                        y1=195.0,
                    )
                )
            session.flush()
            document_id = document.id

        with sessions() as session:
            mark_page_artifacts(session, document_id)
            marked = (
                session.query(Region)
                .filter(Region.is_artifact.is_(True))
                .order_by(Region.page_number, Region.reading_order)
                .all()
            )
            assert len(marked) == 6
            assert {region.region_type for region in marked} == {"header", "footer"}
            bodies = (
                session.query(RegionText)
                .join(Region, Region.id == RegionText.region_id)
                .filter(Region.is_artifact.is_(False))
                .all()
            )
            assert sorted(text.text_content for text in bodies) == [
                "Body on page 1",
                "Body on page 2",
                "Body on page 3",
            ]

    def test_page_numbers_with_different_digits_are_marked(self, sessions, seed):
        document, _job = seed(page_count=2, status="processing")
        with sessions() as session:
            page1 = _page(session, document.id, 1)
            page2 = _page(session, document.id, 2)
            first = _text_region(
                session, page1, reading_order=0, text="1", y0=185.0, y1=195.0
            )
            second = _text_region(
                session, page2, reading_order=0, text="2", y0=185.0, y1=195.0
            )
            session.flush()
            document_id = document.id
            first_id, second_id = first.id, second.id

        with sessions() as session:
            mark_page_artifacts(session, document_id)
            assert session.get(Region, first_id).is_artifact is True
            assert session.get(Region, second_id).is_artifact is True
            assert session.get(Region, first_id).region_type == "page_number"
            assert session.get(Region, second_id).region_type == "page_number"

    def test_single_page_title_is_not_an_artifact(self, sessions, seed):
        document, _job = seed(page_count=2, status="processing")
        with sessions() as session:
            page1 = _page(session, document.id, 1)
            page2 = _page(session, document.id, 2)
            title = _text_region(
                session,
                page1,
                reading_order=0,
                text="Unique Document Title",
                y0=2.0,
                y1=18.0,
                region_type="header",
            )
            _text_region(
                session,
                page2,
                reading_order=0,
                text="Different running content",
                y0=40.0,
                y1=60.0,
            )
            session.flush()
            document_id = document.id
            title_id = title.id

        with sessions() as session:
            mark_page_artifacts(session, document_id)
            assert session.get(Region, title_id).is_artifact is False

    def test_single_page_document_is_untouched(self, sessions, seed):
        document, _job = seed(page_count=1, status="processing")
        with sessions() as session:
            page = _page(session, document.id, 1)
            region = _text_region(
                session,
                page,
                reading_order=0,
                text="Only page header",
                y0=2.0,
                y1=12.0,
            )
            session.flush()
            document_id = document.id
            region_id = region.id

        with sessions() as session:
            assert mark_page_artifacts(session, document_id) == set()
            assert session.get(Region, region_id).is_artifact is False


class TestStripArtifactTableRows:
    def test_repeated_footer_row_is_removed_from_merged_table(self, sessions, seed):
        document, _job = seed(page_count=2, status="processing")
        with sessions() as session:
            page1 = _page(session, document.id, 1)
            page2 = _page(session, document.id, 2)
            for page, number in ((page1, "1"), (page2, "2")):
                _text_region(
                    session,
                    page,
                    reading_order=0,
                    text=number,
                    y0=185.0,
                    y1=195.0,
                )

            table = Table(
                id=uuid.uuid4(),
                document_id=document.id,
                row_count=3,
                col_count=2,
                is_stitched=True,
            )
            region = Region(
                id=uuid.uuid4(),
                page_id=page1.id,
                page_number=1,
                reading_order=1,
                region_type="table",
                x0=10,
                y0=40,
                x1=90,
                y1=170,
            )
            part = RegionTable(
                id=uuid.uuid4(),
                region_id=region.id,
                table_id=table.id,
                reading_order=0,
                row_start=0,
                row_end=2,
                col_start=0,
                col_end=1,
            )
            cells = [
                TableCell(
                    id=uuid.uuid4(),
                    region_table_id=part.id,
                    row_idx=0,
                    col_idx=0,
                    row_span=1,
                    col_span=1,
                    is_header=True,
                    text_content="Name",
                ),
                TableCell(
                    id=uuid.uuid4(),
                    region_table_id=part.id,
                    row_idx=0,
                    col_idx=1,
                    row_span=1,
                    col_span=1,
                    is_header=True,
                    text_content="Value",
                ),
                TableCell(
                    id=uuid.uuid4(),
                    region_table_id=part.id,
                    row_idx=1,
                    col_idx=0,
                    row_span=1,
                    col_span=1,
                    is_header=False,
                    text_content="Alpha",
                ),
                TableCell(
                    id=uuid.uuid4(),
                    region_table_id=part.id,
                    row_idx=1,
                    col_idx=1,
                    row_span=1,
                    col_span=1,
                    is_header=False,
                    text_content="1",
                ),
                TableCell(
                    id=uuid.uuid4(),
                    region_table_id=part.id,
                    row_idx=2,
                    col_idx=0,
                    row_span=1,
                    col_span=1,
                    is_header=False,
                    text_content="3",
                ),
                TableCell(
                    id=uuid.uuid4(),
                    region_table_id=part.id,
                    row_idx=2,
                    col_idx=1,
                    row_span=1,
                    col_span=1,
                    is_header=False,
                    text_content="4",
                ),
            ]
            session.add_all([table, region, part, *cells])
            session.flush()
            document_id = document.id
            part_id = part.id

        with sessions() as session:
            apply_page_artifacts(session, document_id)
            remaining = (
                session.query(TableCell)
                .filter(TableCell.region_table_id == part_id)
                .order_by(TableCell.row_idx, TableCell.col_idx)
                .all()
            )
            texts = [
                (cell.row_idx, cell.col_idx, normalize_text(cell.text_content))
                for cell in remaining
            ]
            assert texts == [
                (0, 0, "name"),
                (0, 1, "value"),
                (1, 0, "alpha"),
                (1, 1, "1"),
            ]
