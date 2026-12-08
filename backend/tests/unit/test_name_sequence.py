"""Renaming into a numbered sequence pushes the rest of the sequence up."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.services.name_sequence import parse_numbered_name, shifted_names


@pytest.mark.parametrize(
    ("existing", "new_name", "expected"),
    [
        (
            ["file1.txt", "file2.txt", "file3.txt"],
            "file2.txt",
            ["file1.txt", "file3.txt", "file4.txt"],
        ),
        (
            ["file (1).txt", "file (2).txt", "file (3).txt"],
            "file (2).txt",
            ["file (1).txt", "file (3).txt", "file (4).txt"],
        ),
        (
            ["file 1.txt", "file 2.txt", "file 3.txt"],
            "file 1.txt",
            ["file 2.txt", "file 3.txt", "file 4.txt"],
        ),
        (
            ["scan_01.pdf", "scan_02.pdf", "scan_10.pdf"],
            "scan_02.pdf",
            ["scan_01.pdf", "scan_03.pdf", "scan_11.pdf"],
        ),
        (
            ["page-9.png", "page-10.png"],
            "page-9.png",
            ["page-10.png", "page-11.png"],
        ),
        (
            ["Chapter 3 - draft.docx", "Chapter 4 - draft.docx"],
            "chapter 3 - DRAFT.docx",
            ["Chapter 4 - draft.docx", "Chapter 5 - draft.docx"],
        ),
        (["notes 2"], "notes 2", ["notes 3"]),
        (["track1.mp3", "track2.mp3"], "track2.mp3", ["track1.mp3", "track3.mp3"]),
    ],
)
def test_sequence_from_the_new_number_moves_up(existing, new_name, expected):
    names = dict(enumerate(existing))

    moves = shifted_names(new_name, names)

    assert [moves.get(key, name) for key, name in names.items()] == expected


@pytest.mark.parametrize(
    ("existing", "new_name"),
    [
        (["file1.txt", "file3.txt"], "file2.txt"),
        (["file1.txt", "file2.txt"], "file2.pdf"),
        (["file1.txt", "file2.txt"], "other2.txt"),
        (["file 1.txt", "file 2.txt"], "file_2.txt"),
        (["report.pdf", "report.pdf"], "report.pdf"),
        ([], "file1.txt"),
    ],
)
def test_nothing_moves_without_a_clash_in_the_same_sequence(existing, new_name):
    assert shifted_names(new_name, dict(enumerate(existing))) == {}


def test_extension_digits_are_not_the_sequence_number():
    parsed = parse_numbered_name("clip 4.mp4")

    assert parsed is not None
    assert (parsed.prefix, parsed.number, parsed.suffix) == ("clip ", 4, ".mp4")


_PREFIX = st.sampled_from(["file", "file ", "file_", "file-", "file (", "Scan "])
_SUFFIX = st.sampled_from(["", ")", " final"])
_EXT = st.sampled_from([".txt", ".pdf", ""])


@given(
    prefix=_PREFIX,
    suffix=_SUFFIX,
    ext=_EXT,
    numbers=st.sets(st.integers(0, 50), min_size=1, max_size=10),
    data=st.data(),
)
def test_shifting_frees_the_number_and_keeps_names_unique(
    prefix, suffix, ext, numbers, data
):
    target = data.draw(st.sampled_from(sorted(numbers)))
    names = {n: f"{prefix}{n}{suffix}{ext}" for n in numbers}
    new_name = f"{prefix}{target}{suffix}{ext}"

    moves = shifted_names(new_name, names)
    after = [moves.get(key, name) for key, name in names.items()]

    assert new_name not in after
    assert len(set(after)) == len(after)
    assert set(moves) == {n for n in numbers if n >= target}
