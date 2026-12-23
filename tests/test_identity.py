from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from modules.identity import (
    find_alias_collisions, identity_fingerprint, parse_identity_list,
    safe_search_aliases,
)
from modules.manga import load_manga_list, sanitize_alias
from modules.core import make_entry_key

class IdentityTests(unittest.TestCase):
    def test_alias_collisions_do_not_merge_source_records(self):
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
                "Wake up, Sleeping Beauty", "Ohayou, Ibarahime",
                "20th Century Boys", "21st Century Boys",
            ])
            self.assertEqual(entries[0].aliases, ["Wake up, Sleeping Beauty", "Ohayou, Ibarahime"])
            self.assertEqual(entries[0].source_lines, [1])
            self.assertEqual(entries[0].years, ["2017-2018"])
            self.assertEqual(len({entry.record_id for entry in entries}), 4)
            self.assertIn("ohayou ibarahime", entries[0].ambiguous_alias_keys)
            self.assertEqual(
                len(find_alias_collisions(entries)["ohayou ibarahime"]),
                2,
            )

    def test_years_are_metadata_not_title(self):
        self.assertEqual(sanitize_alias("Wake up, Sleeping Beauty v1-6 2017-2018"), "Wake up, Sleeping Beauty")
        self.assertEqual(sanitize_alias("20th Century Boys"), "20th Century Boys")
        self.assertEqual(sanitize_alias("1984"), "1984")

    def test_legacy_tuple_api_preserves_each_source_record(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "list.md"
            path.write_text("Main | Alt\nAlt\n", encoding="utf-8")
            self.assertEqual(load_manga_list(path), [
                ("Main", ["Main", "Alt"]),
                ("Alt", ["Alt"]),
            ])

    def test_record_ids_survive_reordering_and_flag_alias_collisions(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "list.md"
            path.write_text("First | Shared\nSecond | Shared\n", encoding="utf-8")
            first = parse_identity_list(path)
            ids = {entry.canonical: entry.record_id for entry in first}
            self.assertEqual(first[0].ambiguous_alias_keys, ["shared"])
            path.write_text("Second | Shared\nFirst | Shared\n", encoding="utf-8")
            second = parse_identity_list(path)
            self.assertEqual({entry.canonical: entry.record_id for entry in second}, ids)
            self.assertEqual([entry.source_lines for entry in second], [[1], [2]])

    def test_master_catalogue_keeps_every_record_distinct(self):
        path = Path(__file__).resolve().parents[1] / "lists" / "manga" / "list.md"
        entries = parse_identity_list(path)
        self.assertEqual(len(entries), 782)
        self.assertEqual(len({entry.record_id for entry in entries}), 782)
        self.assertEqual(sum(len(entry.source_lines) for entry in entries), 782)
        self.assertEqual(len(find_alias_collisions(entries)), 6)
        self.assertEqual(
            [entry.source_lines[0] for entry in entries if entry.canonical == "21st Century Boys"],
            [11],
        )
        self.assertTrue(any(
            entry.canonical == "20th Century Boys"
            and "21st century boys" in entry.ambiguous_alias_keys
            for entry in entries
        ))

    def test_ambiguous_aliases_are_blocked_from_automated_search(self):
        path = Path(__file__).resolve().parents[1] / "lists" / "manga" / "list.md"
        entries = parse_identity_list(path)
        collisions = find_alias_collisions(entries)
        self.assertEqual(len(collisions), 6)
        for key, affected in collisions.items():
            for entry in affected:
                self.assertFalse(
                    any(make_entry_key(alias) == key for alias in safe_search_aliases(entry)),
                    msg=f"ambiguous key {key!r} leaked from {entry.canonical!r}",
                )

        twentieth = next(e for e in entries if e.canonical == "20th Century Boys")
        twenty_first = next(e for e in entries if e.canonical == "21st Century Boys")
        self.assertIn("20th Century Boys", safe_search_aliases(twentieth))
        self.assertNotIn("21st Century Boys", safe_search_aliases(twentieth))
        safe_twenty_first = safe_search_aliases(twenty_first)
        self.assertNotIn("21st Century Boys", safe_twenty_first)
        self.assertEqual(safe_twenty_first, ["21 Seiki Shounen", "21世紀少年"])

    def test_fingerprint_is_stable(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "list.md"
            path.write_text("Main | 日本語\n", encoding="utf-8")
            entries = parse_identity_list(path)
            self.assertEqual(identity_fingerprint(entries), identity_fingerprint(entries))
            self.assertEqual(len(identity_fingerprint(entries)), 64)


if __name__ == "__main__":
    unittest.main()
