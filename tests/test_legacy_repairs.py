from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from modules.manga import _entry_fingerprint, _scan_fingerprint
from modules.review import filter_review_rows, interactive_review_session, parse_review_reason_filter


class LegacyRepairTests(unittest.TestCase):
    def test_all_star_and_blank_filters_mean_all(self):
        self.assertIsNone(parse_review_reason_filter(""))
        self.assertIsNone(parse_review_reason_filter("all"))
        self.assertIsNone(parse_review_reason_filter("ALL"))
        self.assertIsNone(parse_review_reason_filter("*"))
        self.assertEqual(parse_review_reason_filter("low_seeders_uncached"), {"low_seeders_uncached"})

    def test_review_decisions_persist_before_keyboard_interrupt(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "manifest.csv"
            fields = ["approved", "review_reason", "manga", "bucket", "role", "size", "seeders", "cached", "coverage_summary", "title", "nyaa_url"]
            rows = [
                {"approved": "review", "review_reason": "x", "manga": "A", "bucket": "", "role": "", "size": "", "seeders": "1", "cached": "False", "coverage_summary": "", "title": "", "nyaa_url": "a"},
                {"approved": "review", "review_reason": "x", "manga": "B", "bucket": "", "role": "", "size": "", "seeders": "1", "cached": "False", "coverage_summary": "", "title": "", "nyaa_url": "b"},
            ]
            with path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            answers = iter(["y", KeyboardInterrupt()])

            def input_fn(_prompt):
                answer = next(answers)
                if isinstance(answer, KeyboardInterrupt):
                    raise answer
                return answer

            self.assertEqual(interactive_review_session(path, input_fn=input_fn), 1)
            persisted = filter_review_rows(path)
            self.assertEqual(len(persisted), 1)
            self.assertEqual(persisted[0]["manga"], "B")
            self.assertEqual(persisted[0]["approved"], "review")

    def test_resume_fingerprint_changes_with_aliases_or_options(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "list.md"
            path.write_text("Main | Alt\n", encoding="utf-8")
            first = _scan_fingerprint(path, {"source": "nyaa"})
            same = _scan_fingerprint(path, {"source": "nyaa"})
            changed_option = _scan_fingerprint(path, {"source": "prowlarr"})
            changed_input = _scan_fingerprint(path, {"source": "nyaa", "aliases": ["different"]})
            self.assertEqual(first, same)
            self.assertNotEqual(first, changed_option)
            self.assertNotEqual(first, changed_input)
            self.assertNotEqual(
                _entry_fingerprint("Main", ["Main", "Alt"], first),
                _entry_fingerprint("Main", ["Main", "Other"], first),
            )


if __name__ == "__main__":
    unittest.main()
