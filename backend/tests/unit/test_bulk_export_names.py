"""File names inside a bulk-export ZIP (US-115): safe and never repeated."""

import pytest

from app.services.bulk_export import (
    MAX_NAME_BYTES,
    EntryNames,
    blocked_reason,
    entry_stem,
)


class TestEntryStem:
    def test_drops_the_extension(self):
        assert entry_stem("Quarterly report.pdf", "document-1") == "Quarterly report"

    def test_keeps_non_ascii_names(self):
        assert entry_stem("Informe añual.pdf", "document-1") == "Informe añual"

    @pytest.mark.parametrize(
        "filename",
        [
            "../../etc/passwd.pdf",
            "..\\..\\windows\\system32.pdf",
            "/absolute/path/report.pdf",
            "C:\\Users\\me\\report.pdf",
            "folder/inner/report.pdf",
        ],
    )
    def test_never_keeps_a_directory_part(self, filename):
        stem = entry_stem(filename, "document-1")

        assert "/" not in stem
        assert "\\" not in stem
        assert ".." not in stem
        assert stem

    @pytest.mark.parametrize("filename", ["..", ".", "...pdf", "", None, "   .pdf"])
    def test_a_name_with_nothing_usable_falls_back(self, filename):
        assert entry_stem(filename, "document-1") == "document-1"

    def test_replaces_characters_some_filesystems_refuse(self):
        stem = entry_stem('what: a "report"? <final>|*.pdf', "document-1")

        assert not set(stem) & set('<>:"|?*')
        assert stem.startswith("what")

    @pytest.mark.parametrize("filename", ["CON.pdf", "nul.txt", "LPT1.pdf"])
    def test_reserved_device_names_fall_back(self, filename):
        assert entry_stem(filename, "document-1") == "document-1"

    @pytest.mark.parametrize(
        "filename",
        [
            "CON.report.pdf",
            "nul.tar.gz",
            "LPT1.backup.2024.pdf",
            "aux .notes.pdf",
            "COM0.log.txt",
            "conin$.pdf",
        ],
    )
    def test_a_device_name_before_the_first_dot_falls_back(self, filename):
        """Windows reserves the name whatever comes after its first dot."""
        assert entry_stem(filename, "document-1") == "document-1"

    @pytest.mark.parametrize(
        ("filename", "stem"),
        [
            ("console.pdf", "console"),
            ("contact.con.pdf", "contact.con"),
            ("report.nul.pdf", "report.nul"),
            ("COM10.pdf", "COM10"),
        ],
    )
    def test_names_that_only_resemble_a_device_are_kept(self, filename, stem):
        assert entry_stem(filename, "document-1") == stem


class TestEntryNames:
    def test_the_first_use_of_a_name_is_unchanged(self):
        assert EntryNames().claim("report", "md") == "report.md"

    def test_repeats_are_numbered(self):
        names = EntryNames()

        claimed = [names.claim("report", "md") for _ in range(3)]

        assert claimed == ["report.md", "report (2).md", "report (3).md"]

    def test_names_differing_only_by_case_are_kept_apart(self):
        names = EntryNames()

        assert names.claim("Report", "md") == "Report.md"
        assert names.claim("report", "md") == "report (2).md"

    def test_a_numbered_name_does_not_take_a_real_documents_name(self):
        names = EntryNames()
        names.claim("report", "md")
        names.claim("report (2)", "md")

        assert names.claim("report", "md") == "report (3).md"

    def test_names_differing_only_by_accent_encoding_are_kept_apart(self):
        """One "é" character or "e" plus a combining accent: macOS extracts
        both to the same file, so the second has to be numbered."""
        composed, combining = "caf\u00e9", "cafe\u0301"
        assert composed != combining
        names = EntryNames()

        assert names.claim(composed, "md") == f"{composed}.md"
        assert names.claim(combining, "md") == f"{combining} (2).md"

    def test_a_numbered_name_stays_within_the_filename_limit(self):
        """62 emoji and .pdf is a valid 252-byte upload name; as JSON with a
        number it would be 257 bytes, more than ext4 or APFS accept."""
        stem = "\U0001f600" * 62
        names = EntryNames()

        first = names.claim(stem, "json")
        second = names.claim(stem, "json")

        assert first == f"{stem}.json"
        assert len(first.encode("utf-8")) == 253
        assert second.endswith(" (2).json")
        assert len(second.encode("utf-8")) <= MAX_NAME_BYTES
        # Cut between characters: what is left is whole emoji and nothing else.
        kept = second.removesuffix(" (2).json")
        assert kept == "\U0001f600" * 61

    def test_many_long_same_named_documents_stay_distinct_and_short(self):
        stem = "\u00e9" * 80
        names = EntryNames()

        claimed = [
            names.claim(stem, "markdown-with-a-long-extension") for _ in range(12)
        ]

        assert len(set(claimed)) == 12
        assert all(len(name.encode("utf-8")) <= MAX_NAME_BYTES for name in claimed)

    def test_a_long_name_without_a_number_is_cut_too(self):
        name = EntryNames().claim("\U0001f600" * 80, "json")

        assert len(name.encode("utf-8")) <= MAX_NAME_BYTES
        assert name == "\U0001f600" * 62 + ".json"


class TestBlockedReason:
    @pytest.mark.parametrize(
        ("status", "reason"),
        [
            ("queued", "Waiting to be processed"),
            ("processing", "Still being processed"),
            ("failed", "Processing failed"),
            ("canceled", "Processing was canceled"),
            (None, "Has not been processed yet"),
        ],
    )
    def test_every_unfinished_status_has_a_reason(self, status, reason):
        assert blocked_reason(status) == reason
