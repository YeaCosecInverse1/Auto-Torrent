from __future__ import annotations

import unittest

from modules.identity import IdentityEntry
from modules.metadata import verify_manga_entry, verify_manga_entries, verify_with_anilist


class MetadataVerificationTests(unittest.TestCase):
    def test_manga_match_is_verified_and_keeps_source_evidence(self):
        entry = IdentityEntry("Wake up, Sleeping Beauty", ["Wake up, Sleeping Beauty", "Ohayou, Ibarahime"])

        def search(alias):
            return (
                {"id": 123, "format": "MANGA", "title": {
                    "english": "Wake up, Sleeping Beauty",
                    "romaji": "Ohayou, Ibarahime",
                    "native": "おはよう、いばら姫",
                }},
                0.98 if alias.startswith("Wake") else 0.90,
                False,
            )

        result = verify_manga_entry(entry, search)
        self.assertEqual(result.status, "verified_manga")
        self.assertEqual(result.source_id, "123")
        self.assertIn("media type constrained to MANGA", result.evidence[0])

    def test_low_confidence_match_requires_manual_review(self):
        entry = IdentityEntry("Ambiguous", ["Ambiguous"])
        result = verify_manga_entry(entry, lambda _alias: ({"id": 1}, 0.60, False))
        self.assertEqual(result.status, "needs_manual_verification")

    def test_no_result_is_not_confirmed_non_manga(self):
        entry = IdentityEntry("Rare Work", ["Rare Work"])
        result = verify_manga_entry(entry, lambda _alias: (None, 0.0, False))
        self.assertEqual(result.status, "not_found_in_catalogues")
        self.assertNotEqual(result.status, "confirmed_not_a_comic_publication")

    def test_source_failure_is_unknown(self):
        entry = IdentityEntry("Unavailable", ["Unavailable"])

        def search(_alias):
            raise OSError("metadata unavailable")

        result = verify_manga_entry(entry, search)
        self.assertEqual(result.status, "unknown")
        self.assertEqual(len(result.errors), 1)

    def test_batch_preserves_order_and_isolated_results(self):
        entries = [IdentityEntry("A", ["A"]), IdentityEntry("B", ["B"])]
        result = verify_manga_entries(entries, lambda alias: ({"id": alias}, 0.95, True))
        self.assertEqual([item.canonical for item in result], ["A", "B"])

    def test_anilist_adapter_forces_manga_media_type(self):
        calls = []

        class Client:
            def search(self, alias, media):
                calls.append((alias, media))
                return {"id": 7, "title": {}}, 0.95, True

        result = verify_with_anilist([IdentityEntry("A", ["A"])], Client())
        self.assertEqual(result[0].status, "verified_manga")
        self.assertEqual(calls, [("A", "manga")])


if __name__ == "__main__":
    unittest.main()
