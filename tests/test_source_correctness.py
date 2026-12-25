from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from modules.intelligence import NyaaFamilySource, ResponseCache, language_from_title


class SourceCorrectnessTests(unittest.TestCase):
    def test_standard_batch_uses_shared_bounded_progress_not_per_title_prints(self):
        source = (Path(__file__).parents[1] / "modules" / "manga.py").read_text(encoding="utf-8")
        self.assertIn('progress = ProgressDisplay("Standard Batch", total)', source)
        self.assertIn('progress.update(idx, f"RESUMED · {display_name}")', source)
        self.assertNotIn("_terminal_progress(idx, total)", source)

    def test_manga_title_marker_is_likely_not_verified(self):
        status, note = language_from_title("[English] Example Manga", "manga", "nyaa")
        self.assertEqual(status, "english_likely")
        self.assertIn("not independently verified", note)

    def test_nyaa_manga_category_does_not_verify_language(self):
        with tempfile.TemporaryDirectory() as td:
            source = NyaaFamilySource(
                "nyaa", ["https://example.invalid"], {"manga": "3_1"},
                ResponseCache(Path(td) / "cache.sqlite3"),
            )
            source.cached_json = lambda _key, _fetcher: (
                {"xml": "<rss><channel/></rss>"}, True
            )
            releases, status, hit = source.search("Example", "manga")
            self.assertEqual((releases, status, hit), ([], "ok", True))

    def test_nyaa_manga_release_language_claim_is_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            source = NyaaFamilySource(
                "nyaa", ["https://example.invalid"], {"manga": "3_1"},
                ResponseCache(Path(td) / "cache.sqlite3"),
            )
            xml = """<rss><channel><item>
                <title>[English] Example Manga v01</title>
                <infoHash>0123456789012345678901234567890123456789</infoHash>
                <guid>https://example.invalid/t/1</guid>
                <link>https://example.invalid/t/1.torrent</link>
                <seeders>4</seeders>
            </item></channel></rss>"""
            source.cached_json = lambda _key, _fetcher: ({"xml": xml}, True)
            releases, _status, _hit = source.search("Example", "manga")
            self.assertEqual(len(releases), 1)
            self.assertEqual(releases[0].language, "unknown")
            self.assertIn("category claim", releases[0].language_note)
            self.assertEqual(releases[0].raw["language_evidence"], "category_claim_only")


if __name__ == "__main__":
    unittest.main()
