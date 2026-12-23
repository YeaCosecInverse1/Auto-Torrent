from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from modules.catalogue import store_provider_observations, sync_identity_catalogue
from modules.providers import (
    ProviderClaim,
    ProviderObservation,
    ProviderPolicy,
)


class ProviderEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.source = self.root / "titles.md"
        self.source.write_text("Example Work | Example Alias\n", encoding="utf-8")
        self.db_path = self.root / "manga_catalogue.sqlite3"
        sync_identity_catalogue(self.db_path, self.source)
        with sqlite3.connect(self.db_path) as con:
            self.record_id = con.execute(
                "SELECT record_id FROM identity_records WHERE is_current=1"
            ).fetchone()[0]
        self.policy = ProviderPolicy(
            provider_id="wikidata",
            display_name="Wikidata Query Service",
            terms_url="https://wikitech.wikimedia.org/wiki/Wikidata_Query_Service/Technical_interactions",
            license_name="CC0-1.0",
            retention_policy="Store selected claims only.",
            request_interval_seconds=6.0,
            cache_ttl_seconds=None,
        )

    def _claim(self, value: str) -> ProviderClaim:
        return ProviderClaim(
            provider_entity_id="Q123",
            claim_type="property:P179",
            value={"value": value},
            source_url="https://www.wikidata.org/wiki/Q123",
            retrieved_at=1_700_000_000,
            verification_method="wikidata_direct_statement",
            evidence_state="UNVERIFIED",
        )

    def test_claims_are_idempotent_and_fetch_outcomes_preserve_prior_evidence(self):
        claim = self._claim("Q456")
        success = ProviderObservation(
            record_id=self.record_id,
            query_fingerprint="query-fingerprint",
            outcome="ok",
            retrieved_at=1_700_000_000,
            claims=(claim,),
        )
        store_provider_observations(self.db_path, self.policy, [success])
        store_provider_observations(self.db_path, self.policy, [success])

        failure = ProviderObservation(
            record_id=self.record_id,
            query_fingerprint="query-fingerprint",
            outcome="error",
            retrieved_at=1_700_000_001,
            error_kind="timeout",
        )
        no_match = ProviderObservation(
            record_id=self.record_id,
            query_fingerprint="different-query",
            outcome="no_match",
            retrieved_at=1_700_000_002,
        )
        store_provider_observations(
            self.db_path, self.policy, [failure, no_match]
        )

        with sqlite3.connect(self.db_path) as con:
            claims = con.execute(
                "SELECT claim_type,value_json,evidence_state,provider_entity_id "
                "FROM knowledge_claims"
            ).fetchall()
            outcomes = con.execute(
                "SELECT outcome,error_kind FROM provider_fetches ORDER BY retrieved_at"
            ).fetchall()
            source = con.execute(
                "SELECT license_name,cache_ttl_seconds FROM knowledge_sources "
                "WHERE provider_id='wikidata'"
            ).fetchone()

        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0][0], "property:P179")
        self.assertEqual(claims[0][2:], ("UNVERIFIED", "Q123"))
        self.assertEqual(
            outcomes,
            [("ok", ""), ("error", "timeout"), ("no_match", "")],
        )
        self.assertEqual(source, ("CC0-1.0", None))

    def test_conflicting_claim_values_are_retained_separately(self):
        first = ProviderObservation(
            record_id=self.record_id,
            query_fingerprint="same-query",
            outcome="ok",
            retrieved_at=1_700_000_000,
            claims=(self._claim("Q456"),),
        )
        second = ProviderObservation(
            record_id=self.record_id,
            query_fingerprint="same-query",
            outcome="ok",
            retrieved_at=1_700_000_001,
            claims=(self._claim("Q789"),),
        )
        store_provider_observations(self.db_path, self.policy, [first, second])
        with sqlite3.connect(self.db_path) as con:
            values = {
                row[0] for row in con.execute(
                    "SELECT value_json FROM knowledge_claims"
                )
            }
        self.assertEqual(len(values), 2)

    def test_provider_claim_confidence_is_validated(self):
        with self.assertRaisesRegex(ValueError, "between 0 and 1"):
            ProviderClaim(
                provider_entity_id="Q123",
                claim_type="external_id_candidate",
                value={"label": "Example"},
                source_url="https://www.wikidata.org/wiki/Q123",
                retrieved_at=1_700_000_000,
                confidence=1.1,
            )

    def test_provider_request_interval_must_be_finite(self):
        with self.assertRaisesRegex(ValueError, "finite and non-negative"):
            ProviderPolicy(
                provider_id="test",
                display_name="Test Provider",
                terms_url="https://example.test/terms",
                license_name="test",
                retention_policy="test",
                request_interval_seconds=float("nan"),
                cache_ttl_seconds=None,
            )


if __name__ == "__main__":
    unittest.main()
