"""Writing a bulk-export ZIP within its size budget (US-115)."""

import gc
import io
import json
import sys
import zipfile

import pytest

from app.services import bulk_export
from app.services.bulk_export import ArchiveTooLargeError, ZipSpool


def _read(spool: ZipSpool) -> zipfile.ZipFile:
    spool.finish()
    return zipfile.ZipFile(io.BytesIO(b"".join(spool.chunks())))


class TestWriting:
    def test_pieces_of_any_size_are_written_in_order(self):
        spool = ZipSpool()
        big = "b" * (bulk_export.ENTRY_BLOCK * 2 + 17)

        name = spool.add("notes", "txt", iter(["a", "", "ñ😀", big, "z"]))

        assert name == "notes.txt"
        expected = ("a" + "ñ😀" + big + "z").encode("utf-8")
        assert spool.content_bytes == len(expected)
        assert _read(spool).read("notes.txt") == expected

    def test_an_empty_export_is_still_a_file(self):
        spool = ZipSpool()

        spool.add("empty", "csv", iter([]))

        archive = _read(spool)
        assert archive.namelist() == ["empty.csv"]
        assert archive.read("empty.csv") == b""

    def test_size_is_what_chunks_yields(self):
        spool = ZipSpool()
        spool.add("a", "txt", ["hello"])
        spool.finish()

        assert spool.size == len(b"".join(spool.chunks()))


class TestBudget:
    def test_bytes_are_counted_not_characters(self, monkeypatch):
        monkeypatch.setattr(bulk_export, "MAX_TOTAL_BYTES", 100)
        fits = ZipSpool()
        fits.add("fits", "txt", ["é" * 50])
        assert fits.content_bytes == 100
        fits.close()

        over = ZipSpool()
        with pytest.raises(ArchiveTooLargeError):
            over.add("over", "txt", ["é" * 51])
        over.close()

    def test_the_budget_covers_every_entry_together(self, monkeypatch):
        monkeypatch.setattr(bulk_export, "MAX_TOTAL_BYTES", 100)
        spool = ZipSpool()
        spool.add("one", "txt", ["x" * 60])

        with pytest.raises(ArchiveTooLargeError):
            spool.add("two", "txt", ["x" * 41])
        spool.close()

    def test_a_source_is_not_read_past_the_budget(self, monkeypatch):
        """An oversized document stops being rendered once it is over, instead
        of being produced in full and measured afterwards."""
        monkeypatch.setattr(bulk_export, "MAX_TOTAL_BYTES", 100_000)
        pulled = 0

        def pieces():
            nonlocal pulled
            for _ in range(10_000):
                pulled += 1
                yield "x" * 1000

        spool = ZipSpool()
        with pytest.raises(ArchiveTooLargeError):
            spool.add("huge", "json", pieces())
        spool.close()

        # 10 MB was on offer; about two blocks of it were taken.
        assert pulled <= 2 * bulk_export.ENTRY_BLOCK // 1000 + 2

    def test_one_oversized_piece_is_refused_before_it_is_encoded(self, monkeypatch):
        monkeypatch.setattr(bulk_export, "MAX_TOTAL_BYTES", 1000)

        class Unencodable(str):
            def encode(self, *args, **kwargs):
                raise AssertionError("encoded text that could never fit")

            def __getitem__(self, key):
                raise AssertionError("sliced text that could never fit")

        spool = ZipSpool()
        with pytest.raises(ArchiveTooLargeError):
            spool.add("huge", "md", [Unencodable("x" * 1001)])
        spool.close()


class TestCleanup:
    def test_closing_a_rejected_archive_leaves_nothing_to_fail_later(self, monkeypatch):
        """Closing the file under a ZipFile that is still open made the
        ZipFile fail when collected: "I/O operation on closed file"."""
        monkeypatch.setattr(bulk_export, "MAX_TOTAL_BYTES", 10)
        unraisable = []
        monkeypatch.setattr(sys, "unraisablehook", unraisable.append)
        spool = ZipSpool()
        with pytest.raises(ArchiveTooLargeError):
            spool.add("big", "txt", ["x" * 100])

        spool.close()
        backing, archive = spool._file, spool._archive
        del spool
        del archive
        gc.collect()

        assert backing.closed
        assert unraisable == []

    def test_close_is_safe_to_repeat_and_after_finish(self):
        spool = ZipSpool()
        spool.add("a", "txt", ["hello"])
        spool.finish()

        spool.close()
        spool.close()

        assert spool._file.closed


class TestExportChunks:
    def test_json_pieces_join_to_what_json_dumps_writes(self):
        """The bulk JSON file must be byte for byte the single export."""
        encoder_input = {
            "document": {"filename": 'añual "q".pdf', "pages": 2},
            "pages": [{"regions": [], "n": 1.5, "ok": True, "none": None}],
            "empty": {},
            "text": "línea\n😀",
        }
        pieces = json.JSONEncoder(indent=2, ensure_ascii=False).iterencode(
            encoder_input
        )

        assert "".join(pieces) == json.dumps(
            encoder_input, indent=2, ensure_ascii=False
        )
