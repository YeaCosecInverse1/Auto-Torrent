from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from modules.identity import identity_fingerprint, parse_identity_list
from modules.manga import load_manga_list, sanitize_alias


class IdentityTests(unittest.TestCase):
    def test_alias_rows_merge_and_preserve_provenance(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "list.md"
            path.write_text(
                "Wake up, Sleeping Beauty | Ohayou, Ibarahime 2017-2018\n"
                "Ohayou, Ibarahime\n"
                "20th Century Boys\n"
                "21st Century Boys\n",
                encoding="utf-8",
            )
            entries = parse_identity_list(path)
            self.assertEqual([e.canonical for e in entries], [
                "Wake up, Sleeping Beauty", "20th Century Boys", "21st Century Boys"
            ])
            self.assertEqual(entries[0].aliases, ["Wake up, Sleeping Beauty", "Ohayou, Ibarahime"])
            self.assertEqual(entries[0].source_lines, [1, 2])
            self.assertEqual(entries[0].years, ["2017-2018"])

    def test_years_are_metadata_not_title(self):
        self.assertEqual(sanitize_alias("Wake up, Sleeping Beauty v1-6 2017-2018"), "Wake up, Sleeping Beauty")
        self.assertEqual(sanitize_alias("20th Century Boys"), "20th Century Boys")
        self.assertEqual(sanitize_alias("1984"), "1984")

    def test_legacy_tuple_api_uses_merged_entries(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "list.md"
            path.write_text("Main | Alt\nAlt\n", encoding="utf-8")
            self.assertEqual(load_manga_list(path), [("Main", ["Main", "Alt"])])

    def test_fingerprint_is_stable(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "list.md"
            path.write_text("Main | 日本語\n", encoding="utf-8")
            entries = parse_identity_list(path)
            self.assertEqual(identity_fingerprint(entries), identity_fingerprint(entries))
            self.assertEqual(len(identity_fingerprint(entries)), 64)


if __name__ == "__main__":
    unittest.main()
