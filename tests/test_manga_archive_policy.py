from __future__ import annotations

import unittest

from modules.bencode import summarize_file_list
from modules.manga import Candidate, validate_candidate


class MangaArchivePolicyTests(unittest.TestCase):
    def _candidate(self, files: list[str] | None) -> Candidate:
        return Candidate(
            title="[Group] Example Series Vol. 01-02 Complete",
            info_hash="a" * 40,
            size_str="1 MB",
            size_bytes=1_000_000,
            seeders=10,
            leechers=0,
            trusted=False,
            remake=False,
            page_url="https://example.invalid/release",
            file_coverage=summarize_file_list(files, aliases=["Example Series"])
            if files else None,
        )

    def test_legacy_manga_export_requires_inspected_cbr_or_cbz_files(self):
        for extension in (".cbz", ".cbr"):
            with self.subTest(extension=extension):
                candidate = self._candidate([
                    f"Example Series Vol. 01{extension}",
                    f"Example Series Vol. 02{extension}",
                ])
                result = validate_candidate(
                    candidate,
                    ["Example Series"],
                    max_size_bytes=0,
                    require_manga_archives=True,
                )
                self.assertTrue(result.valid, result.reason)

        for path in (
            "Example Series Volumes 01-10.zip",
            "Example Series Volumes 01-10.rar",
            "Example Series Volumes 01-10.7z",
            "Example Series Vol. 01.pdf",
        ):
            with self.subTest(path=path):
                candidate = self._candidate([path])
                result = validate_candidate(
                    candidate,
                    ["Example Series"],
                    max_size_bytes=0,
                    require_manga_archives=True,
                )
                self.assertFalse(result.valid)
                self.assertTrue(result.reason.startswith("manga_archive_format:"))

        uninspected = self._candidate(None)
        result = validate_candidate(
            uninspected,
            ["Example Series"],
            max_size_bytes=0,
            require_manga_archives=True,
        )
        self.assertFalse(result.valid)
        self.assertIn("unverified", result.reason)


if __name__ == "__main__":
    unittest.main(verbosity=2)
