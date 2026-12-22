from __future__ import annotations

import unittest
from unittest.mock import patch

from modules.torbox import TorBoxClient


H1 = "1" * 40
H2 = "2" * 40


class TorBoxCacheIdentityTests(unittest.TestCase):
    def test_file_lists_are_bound_to_the_requested_hash(self):
        client = TorBoxClient("unused")
        with patch.object(client, "_post_checkcached", return_value={
            "data": {
                H1: {"hash": H1, "files": [{"name": "Series/Volume 01.cbz"}]},
                "other": {"hash": H2, "files": [{"name": "Wrong/Volume 01.zip"}]},
            }
        }):
            cached, files = client.check_cached_with_files([H1], list_files=True)
        self.assertEqual(cached, {H1: True})
        self.assertEqual(files, {H1: ["Series/Volume 01.cbz"]})

    def test_mismatched_hash_entry_is_not_cached_as_requested_hash(self):
        client = TorBoxClient("unused")
        with patch.object(client, "_post_checkcached", return_value={
            "data": {
                H1: {"hash": H2, "files": [{"name": "Wrong/Volume 01.cbz"}]},
            }
        }):
            cached, files = client.check_cached_with_files([H1], list_files=True)
        self.assertEqual(cached, {H1: False})
        self.assertEqual(files, {})

    def test_single_item_fallback_does_not_use_first_unrelated_response(self):
        client = TorBoxClient("unused")
        unrelated = {
            "data": {
                "other": {"hash": H2, "files": [{"name": "Wrong/Volume 01.cbz"}]},
            }
        }
        with patch.object(client, "_post_checkcached", side_effect=[unrelated, unrelated]):
            cached, files = client.check_cached_with_files([H1], list_files=True)
        self.assertEqual(cached, {H1: False})
        self.assertEqual(files, {})


if __name__ == "__main__":
    unittest.main()
