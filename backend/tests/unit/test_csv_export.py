"""CSV table export (US-49). No database."""

import csv
import io

import pytest

from app.services.markdown import render_csv
from tests.factories import page, region, simple_table, tree


def test_one_table_is_a_csv_grid():
    table = simple_table(
        [["Name", "Amount"], ["Rent", "1200"], ["Food", "400"]],
        title="Costs",
    )
    document = tree(
        [
            page(
                1,
                region(
                    "table",
                    table_id=table.id,
                    region_table_id=table.parts[0].region_table_id,
                    is_first_table_part=True,
                ),
            )
        ],
        tables=[table],
    )
    body = render_csv(document)
    assert body.startswith("\ufeff")
    assert "Costs" in body
    assert "Name,Amount" in body
    assert "Rent,1200" in body
    assert "Food,400" in body


def test_every_table_is_in_the_same_file():
    first = simple_table([["A", "B"], ["1", "2"]], title="First")
    second = simple_table([["C", "D"], ["3", "4"]], title="Second")
    document = tree(
        [
            page(
                1,
                region(
                    "table",
                    table_id=first.id,
                    region_table_id=first.parts[0].region_table_id,
                    is_first_table_part=True,
                ),
                region(
                    "table",
                    table_id=second.id,
                    region_table_id=second.parts[0].region_table_id,
                    is_first_table_part=True,
                    reading_order=1,
                ),
            )
        ],
        tables=[first, second],
    )
    body = render_csv(document)
    assert "First" in body
    assert "A,B" in body
    assert "1,2" in body
    assert "Second" in body
    assert "C,D" in body
    assert "3,4" in body
    first_at = body.index("First")
    second_at = body.index("Second")
    assert first_at < second_at


def test_commas_and_quotes_are_escaped():
    table = simple_table([["Item", "Note"], ['He said "hi"', "a, b"]])
    document = tree([page(1, region("table"))], tables=[table])
    body = render_csv(document)
    assert '"He said ""hi"""' in body
    assert '"a, b"' in body


def test_document_with_no_tables_is_still_a_csv():
    document = tree([page(1, region("paragraph", text="hello"))])
    body = render_csv(document)
    assert body == "\ufeff"


def _rows(body: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(body.removeprefix("\ufeff"))))


@pytest.mark.parametrize(
    "value",
    [
        "=1+1",
        '=HYPERLINK("http://example.test","click")',
        "+1+cmd|' /C calc'!A0",
        "-1+cmd|' /C calc'!A0",
        "@SUM(A1:A9)",
        "\t=1+1",
        "\r=1+1",
        "-A1",
        "+",
        "-",
    ],
)
def test_a_cell_a_spreadsheet_would_run_is_written_as_text(value):
    """CSV injection: the usual mitigation is a leading apostrophe."""
    table = simple_table([["Item", "Note"], ["Rent", value]])
    document = tree([page(1, region("table"))], tables=[table])

    rows = _rows(render_csv(document))

    assert rows == [["Item", "Note"], ["Rent", "'" + value]]


def test_a_table_title_a_spreadsheet_would_run_is_written_as_text():
    table = simple_table([["A", "B"]], title="=cmd|' /C calc'!A0")
    document = tree([page(1, region("table"))], tables=[table])

    rows = _rows(render_csv(document))

    assert rows[0] == ["'=cmd|' /C calc'!A0"]


@pytest.mark.parametrize(
    "value",
    [
        "-12.50",
        "+3",
        "-1,200.00",
        "-$45",
        "+12%",
        "-1 200,50",
        "1200",
        "Rent = 1200",
        "a+b",
        "user@example.com",
        "",
        " =1+1",
        "'=1+1",
    ],
)
def test_ordinary_values_and_signed_numbers_are_left_alone(value):
    """Only a leading formula character matters, and a plain signed number
    is not a formula: negative amounts must stay numbers."""
    table = simple_table([["Item", "Note"], ["Rent", value]])
    document = tree([page(1, region("table"))], tables=[table])

    rows = _rows(render_csv(document))

    assert rows[1] == ["Rent", value]
