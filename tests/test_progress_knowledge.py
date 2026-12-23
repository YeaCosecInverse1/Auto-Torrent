from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from modules.catalogue import (
    get_knowledge_progress,
    init_db,
    review_knowledge_claim,
    store_provider_observations,
    sync_identity_catalogue,
)
from modules.providers import ProviderClaim, ProviderObservation, ProviderPolicy


class ProgressKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        root = Path(self.temp_dir.name)
        self.source = root / "titles.md"
        self.source.write_text("Progress Example\n", encoding="utf-8")
        self.db_path = root / "catalogue.sqlite3"
        sync_identity_catalogue(self.db_path, self.source)
        with sqlite3.connect(self.db_path) as con:
            self.record_id = con.execute(
                "SELECT record_id FROM identity_records WHERE is_current=1"
            ).fetchone()[0]

    @staticmethod
    def _policy(provider_id: str) -> ProviderPolicy:
        return ProviderPolicy(
            provider_id=provider_id,
            display_name=provider_id,
            terms_url=f"https://example.test/{provider_id}/terms",
            license_name="fixture",
            retention_policy="Test fixture only.",
            request_interval_seconds=0,
            cache_ttl_seconds=None,
        )

    def _claim(
        self,
        provider_id: str,
        claim_type: str,
        value: dict,
        *,
        evidence_state: str = "UNVERIFIED",
    ) -> ProviderClaim:
        return ProviderClaim(
            provider_entity_id=f"{provider_id}:entity",
            claim_type=claim_type,
            value=value,
            source_url=f"https://example.test/{provider_id}/record",
            retrieved_at=1_700_000_000,
            verification_method="fixture",
            evidence_state=evidence_state,
        )

    def _store(self, provider_id: str, *claims: ProviderClaim) -> None:
        store_provider_observations(
            self.db_path,
            self._policy(provider_id),
            [
                ProviderObservation(
                    record_id=self.record_id,
                    query_fingerprint=f"query-{provider_id}",
                    outcome="ok",
                    retrieved_at=1_700_000_000,
                    claims=claims,
                )
            ],
        )

    def test_no_claims_and_provider_failures_remain_unknown(self):
        store_provider_observations(
            self.db_path,
            self._policy("provider_a"),
            [
                ProviderObservation(
                    record_id=self.record_id,
                    query_fingerprint="failed-progress-query",
                    outcome="error",
                    retrieved_at=1_700_000_000,
                    error_kind="timeout",
                )
            ],
        )

        result = get_knowledge_progress(self.db_path, self.record_id)

        self.assertEqual(result["progress_state"], "UNKNOWN")
        self.assertEqual(
            result["progress_unknown_reason"], "no_progress_claim_recorded"
        )
        self.assertEqual(result["adaptation_mapping_state"], "UNKNOWN")
        self.assertEqual(result["adaptation_mappings"], [])
        self.assertEqual(result["provider_fetches"][0]["outcome"], "error")

    def test_progress_values_remain_separate_by_provider_and_scope(self):
        original_count = self._claim(
            "provider_a",
            "progress:quantity",
            {
                "scope": "original_publication",
                "language": "ja",
                "unit": "chapters",
                "quantity": 120,
            },
        )
        contradicted_count = self._claim(
            "provider_a",
            "progress:quantity",
            {
                "scope": "original_publication",
                "language": "ja",
                "unit": "chapters",
                "quantity": 118,
            },
            evidence_state="CONFLICTED",
        )
        translated_count = self._claim(
            "provider_b",
            "progress:quantity",
            {
                "scope": "official_translation",
                "language": "en",
                "unit": "chapters",
                "quantity": 96,
            },
        )
        local_count = self._claim(
            "provider_c",
            "progress:quantity",
            {
                "scope": "local_verified",
                "unit": "chapters",
                "quantity": 0,
            },
        )
        self._store("provider_a", original_count, contradicted_count)
        self._store("provider_b", translated_count)
        self._store("provider_c", local_count)

        result = get_knowledge_progress(self.db_path, self.record_id)

        claims = result["progress_claims"]
        self.assertEqual(len(claims), 4)
        self.assertEqual(
            {
                (
                    claim["provider_id"],
                    claim["value"]["scope"],
                    claim["value"]["quantity"],
                )
                for claim in claims
            },
            {
                ("provider_a", "original_publication", 120),
                ("provider_a", "original_publication", 118),
                ("provider_b", "official_translation", 96),
                ("provider_c", "local_verified", 0),
            },
        )
        self.assertEqual(
            {claim["evidence_state"] for claim in claims},
            {"UNVERIFIED", "CONFLICTED"},
        )
        self.assertEqual(result["progress_state"], "SOURCE_REPORTED")
        self.assertNotIn("combined_total", result)

    def test_explicit_unknowns_and_unmapped_adaptations_are_not_zero_or_guessed(self):
        unknown_episode_count = self._claim(
            "provider_a",
            "progress:quantity",
            {
                "scope": "airing",
                "unit": "episodes",
                "quantity": None,
                "unknown_reason": "episode total not stated",
            },
        )
        unknown_mapping = self._claim(
            "provider_a",
            "adaptation_mapping",
            {
                "source_work_id": "work:source",
                "adaptation_work_id": "work:adaptation",
                "mapping_state": "UNKNOWN",
                "unknown_reason": "no reliable chapter mapping published",
                "mapping": None,
            },
        )
        self._store("provider_a", unknown_episode_count, unknown_mapping)

        result = get_knowledge_progress(self.db_path, self.record_id)

        self.assertEqual(result["progress_state"], "UNKNOWN")
        self.assertIsNone(result["progress_claims"][0]["value"]["quantity"])
        self.assertEqual(
            result["progress_unknown_reason"],
            "provider_claims_explicitly_unknown",
        )
        self.assertEqual(result["adaptation_mapping_state"], "UNKNOWN")
        self.assertEqual(
            result["adaptation_mapping_unknown_reason"],
            "providers_reported_unknown",
        )
        self.assertIsNone(result["adaptation_mappings"][0]["value"]["mapping"])

    def test_publication_dates_keep_source_scope_and_date_kind(self):
        publication_date = self._claim(
            "provider_a",
            "progress:date",
            {
                "scope": "original_publication",
                "language": "ja",
                "date_kind": "first_publication",
                "date": "1999-02",
            },
        )
        self._store("provider_a", publication_date)

        result = get_knowledge_progress(self.db_path, self.record_id)

        claim = result["progress_claims"][0]
        self.assertEqual(claim["value"]["date_kind"], "first_publication")
        self.assertEqual(claim["value"]["date"], "1999-02")
        self.assertEqual(claim["value"]["scope"], "original_publication")

    def test_reported_adaptation_mapping_preserves_ranges_and_review(self):
        mapping_claim = self._claim(
            "provider_a",
            "adaptation_mapping",
            {
                "source_work_id": "work:manga",
                "adaptation_work_id": "work:anime",
                "mapping_state": "REPORTED",
                "canon_status": "UNKNOWN",
                "mapping": {
                    "kind": "chapter_to_episode",
                    "season": 1,
                    "episode_range": {"start": 1, "end": 3},
                    "source_range": {
                        "unit": "chapters",
                        "start": "1",
                        "end": "24",
                    },
                },
            },
        )
        self._store("provider_a", mapping_claim)
        before = get_knowledge_progress(self.db_path, self.record_id)
        claim_id = before["adaptation_mappings"][0]["claim_id"]

        review_knowledge_claim(self.db_path, claim_id, "approved")
        self._store("provider_a", mapping_claim)
        after = get_knowledge_progress(self.db_path, self.record_id)
        mapping = after["adaptation_mappings"][0]

        self.assertEqual(after["adaptation_mapping_state"], "SOURCE_REPORTED")
        self.assertEqual(mapping["review_status"], "approved")
        self.assertEqual(mapping["evidence_state"], "UNVERIFIED")
        self.assertEqual(
            mapping["value"]["mapping"]["source_range"]["end"], "24"
        )

    def test_invalid_progress_and_reversed_mapping_ranges_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "airing"):
            self._claim(
                "provider_a",
                "progress:quantity",
                {
                    "scope": "airing",
                    "unit": "chapters",
                    "quantity": 12,
                },
            )
        with self.assertRaisesRegex(ValueError, "language"):
            self._claim(
                "provider_a",
                "progress:quantity",
                {
                    "scope": "official_translation",
                    "unit": "chapters",
                    "quantity": 12,
                },
            )
        with self.assertRaisesRegex(ValueError, "ordered numeric endpoints"):
            self._claim(
                "provider_a",
                "adaptation_mapping",
                {
                    "source_work_id": "work:manga",
                    "adaptation_work_id": "work:anime",
                    "mapping_state": "REPORTED",
                    "canon_status": "UNKNOWN",
                    "mapping": {
                        "kind": "chapter_to_episode",
                        "episode_range": {"start": 1, "end": 3},
                        "source_range": {
                            "unit": "chapters",
                            "start": "24",
                            "end": "1",
                        },
                    },
                },
            )

    def test_malformed_persisted_progress_is_reported(self):
        claim = self._claim(
            "provider_a",
            "progress:quantity",
            {
                "scope": "original_publication",
                "language": "ja",
                "unit": "chapters",
                "quantity": 12,
            },
        )
        self._store("provider_a", claim)
        with sqlite3.connect(self.db_path) as con:
            con.execute(
                "UPDATE knowledge_claims SET value_json=? WHERE claim_type='progress:quantity'",
                ('{"scope":"airing","unit":"chapters","quantity":12}',),
            )

        with self.assertRaisesRegex(ValueError, "stored knowledge claim .* is invalid"):
            get_knowledge_progress(self.db_path, self.record_id)

    def test_schema_six_upgrade_adds_claim_review_without_losing_evidence(self):
        claim = self._claim(
            "provider_a",
            "progress:quantity",
            {
                "scope": "original_publication",
                "language": "ko",
                "unit": "volumes",
                "quantity": 12,
            },
        )
        self._store("provider_a", claim)
        with sqlite3.connect(self.db_path) as con:
            con.execute("ALTER TABLE knowledge_claims DROP COLUMN reviewed_at")
            con.execute("ALTER TABLE knowledge_claims DROP COLUMN review_status")
            con.execute(
                "UPDATE meta SET value='6' WHERE key='schema_version'"
            )

        init_db(self.db_path)
        result = get_knowledge_progress(self.db_path, self.record_id)

        with sqlite3.connect(self.db_path) as con:
            columns = {
                row[1] for row in con.execute("PRAGMA table_info(knowledge_claims)")
            }
            schema_version = con.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()[0]
        self.assertIn("review_status", columns)
        self.assertIn("reviewed_at", columns)
        self.assertEqual(schema_version, "7")
        self.assertEqual(result["progress_claims"][0]["review_status"], "pending")
        self.assertEqual(result["progress_claims"][0]["value"]["quantity"], 12)


if __name__ == "__main__":
    unittest.main()
