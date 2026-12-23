from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from modules.catalogue import (
    init_db,
    review_knowledge_relationship,
    store_provider_observations,
    sync_identity_catalogue,
    traverse_knowledge_relationships,
)
from modules.providers import (
    ProviderClaim,
    ProviderObservation,
    ProviderPolicy,
)


class KnowledgeGraphTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        root = Path(self.temp_dir.name)
        self.source = root / "titles.md"
        self.source.write_text(
            "Root Work\nRelated Work\nOther Related Work\nSeries Collection\n",
            encoding="utf-8",
        )
        self.db_path = root / "catalogue.sqlite3"
        sync_identity_catalogue(self.db_path, self.source)
        with sqlite3.connect(self.db_path) as con:
            self.record_ids = {
                row[1]: row[0]
                for row in con.execute(
                    "SELECT record_id,canonical_title FROM identity_records "
                    "WHERE is_current=1"
                )
            }
        self.policy = ProviderPolicy(
            provider_id="wikidata",
            display_name="Wikidata Query Service",
            terms_url="https://wikitech.wikimedia.org/wiki/Wikidata_Query_Service/Technical_interactions",
            license_name="CC0-1.0",
            retention_policy="Store selected claims only.",
            request_interval_seconds=6.0,
            cache_ttl_seconds=None,
        )
        self._store_record(
            "Root Work",
            "Q100",
            [
                self._relation("Q100", "P155", "Q200", "Related Work"),
                self._relation("Q100", "P179", "Q300", "Series Collection"),
            ],
        )
        self._store_record(
            "Related Work",
            "Q200",
            [self._relation("Q200", "P155", "Q100", "Root Work")],
        )
        self._store_record("Other Related Work", "Q200", [])
        self._store_record("Series Collection", "Q300", [])

    def _claim(self, entity_id: str, claim_type: str, value: dict) -> ProviderClaim:
        return ProviderClaim(
            provider_entity_id=entity_id,
            claim_type=claim_type,
            value=value,
            source_url=f"https://www.wikidata.org/wiki/{entity_id}",
            retrieved_at=1_700_000_000,
            verification_method="wikidata_direct_statement",
            evidence_state="UNVERIFIED",
        )

    def _relation(
        self,
        subject: str,
        property_id: str,
        related: str,
        label: str,
    ) -> ProviderClaim:
        return self._claim(
            subject,
            f"property:{property_id}",
            {"entity_id": related, "label": label, "value": related},
        )

    def _store_record(self, title: str, qid: str, relations: list[ProviderClaim]):
        claims = [
            self._claim(
                qid,
                "external_id_candidate",
                {"label": title, "description": "", "matched_aliases": [title]},
            ),
            *relations,
        ]
        store_provider_observations(
            self.db_path,
            self.policy,
            [
                ProviderObservation(
                    record_id=self.record_ids[title],
                    query_fingerprint=f"query-{title}",
                    outcome="ok",
                    retrieved_at=1_700_000_000,
                    claims=tuple(claims),
                )
            ],
        )

    def test_graph_traversal_is_bounded_cycle_safe_and_keeps_ambiguity(self):
        conflicted_candidate = ProviderClaim(
            provider_entity_id="Q200",
            claim_type="external_id_candidate",
            value={"label": "Contradictory candidate"},
            source_url="https://www.wikidata.org/wiki/Q200",
            retrieved_at=1_700_000_001,
            verification_method="fixture_conflict",
            evidence_state="CONFLICTED",
        )
        store_provider_observations(
            self.db_path,
            self.policy,
            [
                ProviderObservation(
                    record_id=self.record_ids["Related Work"],
                    query_fingerprint="conflicting-candidate",
                    outcome="ok",
                    retrieved_at=1_700_000_001,
                    claims=(conflicted_candidate,),
                )
            ],
        )
        result = traverse_knowledge_relationships(
            self.db_path, self.record_ids["Root Work"], max_depth=4
        )
        nodes = {
            (node["provider_id"], node["external_id"]): node
            for node in result["nodes"]
        }
        self.assertEqual(
            {external_id for _, external_id in nodes},
            {"Q100", "Q200", "Q300"},
        )
        self.assertEqual(len(result["edges"]), 3)
        self.assertFalse(result["truncated"])
        q200_candidates = nodes[("wikidata", "Q200")]["catalogue_candidates"]
        self.assertEqual(len(q200_candidates), 2)
        self.assertEqual(
            {candidate["resolution"] for candidate in q200_candidates},
            {"ambiguous"},
        )
        related_candidate = next(
            candidate for candidate in q200_candidates
            if candidate["record_id"] == self.record_ids["Related Work"]
        )
        self.assertEqual(related_candidate["evidence_state"], "CONFLICTED")
        self.assertEqual(
            related_candidate["evidence_states"],
            ["CONFLICTED", "UNVERIFIED"],
        )
        self.assertTrue(all(edge["evidence_state"] == "UNVERIFIED" for edge in result["edges"]))
        self.assertTrue(all(edge["review_status"] == "pending" for edge in result["edges"]))
        parent_edge = next(edge for edge in result["edges"] if edge["source_relation_type"] == "P179")
        self.assertEqual(parent_edge["relation_type"], "PARENT")
        self.assertEqual(parent_edge["edge_source_external_id"], "Q300")
        self.assertEqual(parent_edge["edge_target_external_id"], "Q100")
        with sqlite3.connect(self.db_path) as con:
            self.assertEqual(
                con.execute(
                    "SELECT COUNT(*) FROM identity_records WHERE is_current=1"
                ).fetchone()[0],
                4,
            )

    def test_review_decisions_control_traversal_without_rewriting_source_claims(self):
        before = traverse_knowledge_relationships(
            self.db_path, self.record_ids["Root Work"]
        )
        edge = next(
            edge for edge in before["edges"]
            if edge["source_relation_type"] == "P155"
            and edge["subject_external_id"] == "Q100"
        )
        review_knowledge_relationship(
            self.db_path, edge["relationship_id"], "rejected"
        )
        after = traverse_knowledge_relationships(
            self.db_path, self.record_ids["Root Work"]
        )
        self.assertNotIn(
            edge["relationship_id"],
            {item["relationship_id"] for item in after["edges"]},
        )
        with sqlite3.connect(self.db_path) as con:
            claim_state = con.execute(
                "SELECT evidence_state FROM knowledge_claims WHERE claim_id=("
                "SELECT source_claim_id FROM knowledge_relationships "
                "WHERE relationship_id=?)",
                (edge["relationship_id"],),
            ).fetchone()[0]
        self.assertEqual(claim_state, "UNVERIFIED")

    def test_traversal_limits_and_review_status_are_validated(self):
        shallow = traverse_knowledge_relationships(
            self.db_path, self.record_ids["Root Work"], max_depth=0
        )
        self.assertEqual(len(shallow["nodes"]), 1)
        self.assertEqual(shallow["edges"], [])
        self.assertTrue(shallow["truncated"])
        limited = traverse_knowledge_relationships(
            self.db_path, self.record_ids["Root Work"], max_nodes=1
        )
        self.assertEqual(len(limited["nodes"]), 1)
        self.assertTrue(limited["truncated"])
        edge_limited = traverse_knowledge_relationships(
            self.db_path, self.record_ids["Root Work"], max_edges=1
        )
        self.assertEqual(len(edge_limited["edges"]), 1)
        self.assertTrue(edge_limited["truncated"])
        with self.assertRaisesRegex(ValueError, "depth"):
            traverse_knowledge_relationships(
                self.db_path, self.record_ids["Root Work"], max_depth=11
            )
        with self.assertRaisesRegex(ValueError, "review status"):
            review_knowledge_relationship(self.db_path, "id", "maybe")
        with self.assertRaises(KeyError):
            traverse_knowledge_relationships(self.db_path, "not-a-record")

    def test_schema_upgrade_projects_existing_provider_claims(self):
        with sqlite3.connect(self.db_path) as con:
            con.execute("DROP TABLE knowledge_relationships")
            con.execute(
                "UPDATE meta SET value='5' WHERE key='schema_version'"
            )
            con.execute(
                "DELETE FROM meta WHERE key='knowledge_relationships_backfilled'"
            )
        init_db(self.db_path)
        init_db(self.db_path)
        with sqlite3.connect(self.db_path) as con:
            relationships = con.execute(
                "SELECT source_relation_type,review_status "
                "FROM knowledge_relationships ORDER BY source_relation_type"
            ).fetchall()
            schema_version = con.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()[0]
        self.assertEqual(len(relationships), 3)
        self.assertEqual({row[1] for row in relationships}, {"pending"})
        self.assertEqual(schema_version, "7")


if __name__ == "__main__":
    unittest.main()
