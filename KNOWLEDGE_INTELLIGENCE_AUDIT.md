# Anime & Manga Knowledge Intelligence — Stage 0 Audit

- Audit date: 2026-12-23
- Repository: `YeaCosecInverse1/Auto-Torrent`
- Branch and revision: `main`, `26f5b1aa14fa5b68a9b9a042a6774429bb1d46fc`
Remote `origin/main` matched this revision during the audit. The checkout is
shallow, so earlier commits were not available for review.

This is the Stage 0 repository/catalogue audit and integration plan. It changes
documentation and adds a generated audit inventory only. It does not change
application code, catalogue source rows, runtime databases, caches, journals,
credentials, scan outputs, or TorBox state. The audit inventory is a report,
not a second source of truth.

## Audit scope and evidence boundary

Read the README, repository instructions, handoff/current-state/known-issues/
test/history files, security review, and Discovery evidence register. The
architecture search located the existing CLI, identity, acquisition catalogue,
Discovery, metadata, tracker, torrent, migration, review, and TorBox modules
and their tests. The catalogue was independently counted and fingerprinted.
Provider documentation and terms were researched from the linked official
documentation where available.

No ignored runtime database/cache/journal or credentials were read. No provider
API, Discovery scan, or TorBox operation was run. Existing test results cited
below are repository records, not tests rerun for this documentation-only
audit. API policies and limits change; every adapter must recheck the linked
primary documentation before implementation and at relevant upgrades.

## Existing architecture map

| Concern | Existing integration point | Reusable behavior and boundary |
|---|---|---|
| CLI/dashboard and workflow selection | `auto_torrent.py`, `modules/dashboard.py`, `modules/registry.py` | Existing commands and prompts provide the integration surface; knowledge work should not add a competing discovery entry point. |
| Name normalization and title identity | `modules/identity.py` | Existing identity matching is heuristic and supports title/alias relevance checks. It is not a permanent work-identity registry and does not encode typed, sourced aliases. Keep its safety gate; do not silently make fuzzy matches authoritative. |
| Acquisition catalogue | `modules/catalogue.py`, `modules/migrate.py` | SQLite-backed acquisition state, migration support, and readable exports already exist. Acquisition rows/hashes are not interchangeable with catalogue records, works, editions, or external provider entities. Additive knowledge schema must preserve existing DB behavior and migration guarantees. |
| Discovery, matching, metadata, ranking, release parsing | `modules/intelligence.py`, `modules/metadata.py`, `modules/manga.py`, `modules/release_parser.py` | Existing pipeline merges source results, filters title relevance before inspection, tracks source health, estimates coverage, and writes reviewable plans with `score_evidence`. The shared-tokenizer anime/manga parsers now back `coverage_from_text()`; other parsed release metadata is not yet a ranking or identity authority. AniList lifecycle metadata remains distinct from torrent coverage. Extend this pipeline at explicit integration points rather than creating a parallel search/rank pipeline. |
| Provider/source search | `modules/trackers.py` and Discovery source orchestration | Native Nyaa/Tokyo Toshokan and optional Prowlarr/Sukebei sources are already integrated. Provider outages are recorded and should remain non-destructive; a source result is evidence, not proof of identity or completeness. |
| Torrent identity and observed files | `modules/bencode.py`, `modules/archive_manifest.py`, torrent-file cache paths | Raw bencoded info hashes are verified before accepting file-tree evidence; TorBox file-list data is bound to the requested hash. Current manga policy requires verified direct CBZ/CBR evidence and does not open/extract archives. |
| TorBox submission, review, and recovery | `modules/torbox.py`, `modules/review.py`, `modules/queue_supervisor.py`, `modules/tagging.py` | Reviewed plans, explicit live confirmation, hash checks, queue scope controls, and unknown-outcome journal protection are safety boundaries. Knowledge enrichment must not weaken or bypass them. |
| Wikidata title reference | `title-knowledge` CLI path, `modules/intelligence.py`, `INTELLIGENCE_KNOWLEDGE.md` | Checkpointed exact label/alias queries preserve QID provenance and keep candidates unverified. It is not a canonical identity merge and has not produced a complete local reference: the last recorded endpoint probe failed DNS. |
| Tests | `tests/test_identity.py`, `test_catalogue.py`, `test_intelligence.py`, `test_metadata.py`, `test_source_correctness.py`, `test_torbox_security.py`, `test_archive_manifest.py`, `test_lineage.py`, and workflow tests | The recorded full suite is 130 passing tests. Existing tests use mocked provider/TorBox behavior; no live service guarantee follows from them. New work should extend these suites with fixtures and mocked sources. |

### Gaps and architectural conflicts

- `lists/manga/list.md` is the authoritative text input in the handoff, but its
  header explicitly says it also contains anime, films, TV, games, graphic
  novels, and other media. It is used as the production manga default. It has
  no media-kind field, external IDs, alias type, alias source, or edition
  structure.
- The list uses pipe-separated strings as interchangeable search aliases.
  That is not enough to distinguish a true alternate title from a sequel,
  edition name, torrent-style batch label, translation title, or ambiguous
  spelling.
- Current title filtering is intentionally conservative and remains
  heuristic. Known wrong-title selections and ambiguous one-word matches are
  documented; reviewed identity decisions are still required.
- AniList is a limited per-title Discovery source, not a bulk catalogue
  provider. The existing Wikidata process is a candidate reference only, is
  blocked by the recorded DNS failure, and must not be promoted to verified
  identity automatically.
- The repository has an acquisition catalogue and a torrent coverage
  pipeline, not a demonstrated canonical identity/evidence graph covering
  every work, adaptation, edition, progress claim, and release.
- Existing manga archive evidence checks inspect torrent file lists, not
  archive contents. Full archive parsing is not present and would conflict
  with the current no-extraction policy unless separately designed and
  reviewed.
- Provider integrations are feature-specific; a shared adapter contract,
  provider-specific retention policy, and a normalized claim/evidence store
  are not established in the current documented architecture.

## Catalogue audit

Source: `lists/manga/list.md`

SHA-256: `b49527b96bd4474b73021c3a8768f18d36071b9046c00ea154613e05eb2bfbe0`

The generated `CATALOGUE_AUDIT.csv` has one row per non-comment source record,
in source order, with the original line number and text, the source fingerprint,
and computed collision/review flags. It is strictly an audit artifact; keep
`lists/manga/list.md` as the sole authoritative input.

| Measure | Audit result |
|---|---:|
| Non-comment records inventoried | 782 |
| Source lines | 789 |
| Entries returned by the pre-Stage-1 parser in this checkout | 779 |
| Canonical-title values after NFKC, casefold, and punctuation/whitespace normalization | 781 |
| Total canonical-plus-alias occurrences | 1,835 |
| Distinct normalized labels across all records | 1,803 |
| Records with no aliases beyond the canonical title | 75 |
| One-token canonical titles flagged for ambiguity review | 165 |
| Records with repeated normalized aliases within that same record | 10 |
| Alias occurrences matching conservative edition/release-label heuristics | 48 across 28 records |
| Normalized labels occurring on more than one record | 6 keys |
| Distinct normalized canonical-title duplicate groups | 1 |
| Exact duplicate full source records | 0 |
| External identifiers encoded in this text source | 0 |

The handoff describes 780 unique parsed entries, the pre-Stage-1 parser in
this checkout returns 779 merged entries, and independent row-level
normalization finds 781 distinct canonical-title values. The discrepancy is
explained by alias-based merges in the old parser: source lines 10 and 11
become one `20th Century Boys` entry, and lines 739, 742, and 743 become one
`Wake up, Sleeping Beauty` entry. One of those merges collapses the distinct
`21st Century Boys` sequel into its predecessor. Stage 1 removes automatic
alias merging and retains all 782 records; ambiguity is now recorded instead.

### Collision and review findings

- The repeated canonical title `Wake up, Sleeping Beauty` appears at source
  lines 739 and 743. Keep both records until a human confirms whether they are
  duplicate inputs, separate editions, or a source-list artifact. They are not
  byte-identical full records.
- Cross-record normalized collisions also include `21st Century Boys`
  (alias of `20th Century Boys` and a separate canonical entry), `Jujutsu
  Kaisen` (a punctuation-stripping collision with `Jujutsu Kaisen ≡`),
  `Ohayou, Ibarahime` (present as an alias and a separate canonical entry),
  and `Wind Breaker` (English-language and Korean manhwa records). These are
  ambiguity/relation candidates, not instructions to merge records.
- `21st Century Boys` is an example of a related-but-distinct work. Model its
  relation explicitly if verified; do not encode it as an identity alias.
- Edition/release-style aliases include labels such as `Omnibus`, `Colored`,
  `Master Edition`, `Perfect Edition`, `Digital`, volume ranges, and year/
  volume batch strings. They need review as typed edition or release evidence;
  they should not all be used as unconditional work-name aliases.
- Ten records contain aliases that collapse to the same normalized label
  within that record. One-token canonical titles are a broad ambiguity-review
  heuristic, not evidence that every such title is actually ambiguous.
- The source schema does not distinguish an absent original-language title
  from a work whose supplied title is already original. Missing-original-title
  counts cannot be defensibly inferred from text alone. Likewise, “possible
  wrong alias” is a review queue, not an automatic deletion rule.
- Since the source contains no external IDs, all 782 records lack IDs in this
  file. That does not establish that no IDs exist in local runtime state or
  provider sources; those were not inspected.

No catalogue row was rewritten, merged, deleted, reordered, or assigned a
permanent ID in Stage 0.

## Provider capability and policy matrix

This is an implementation gate, not permission to bulk-copy provider data.
“Unknown” means the current official terms or a stable numeric limit were not
established by this audit; do not guess. Cache only the minimum fields needed
for attribution, provenance, and local decisions, and apply each provider's
retention rules independently.

| Provider | Useful evidence / IDs | Access, limits, and reliability | Stage 2 handling |
|---|---|---|---|
| AniList GraphQL | Anime/manga titles, formats, dates/status, relations, AniList media IDs | GraphQL pagination; documented standard limit is 90 requests/minute but can be reduced (recent degraded mode: 30/minute). Terms prohibit backup use and hoarding/mass collection. Source status/counts are catalog metadata, not proof of translation or torrent coverage. | Keep per-title lookups only; honor rate headers/Retry-After and do not build a persistent 782-title dump. Store only permitted, minimal provenance. |
| MyAnimeList official API v2 | Anime/manga IDs, titles, media metadata, user-facing list data where authorized | Official API requires registered client credentials; endpoint pagination limits are documented. A general stable rate limit and broad bulk-retention permission were not confirmed here. | Candidate for ID lookup/search only after checking current terms, app registration, user-data scope, rate limits, and storage rights. |
| AniDB HTTP/UDP interfaces | Anime IDs, episodes, tags, titles, relation/group metadata depending on interface | Requires client identification and strict flood control/cache. Public guidance indicates about one request per two seconds; verify the current official interface rules. HTTP interface may not provide transport security. Community-contributed data can be incomplete or disputed. | Use a throttled adapter with aggressive, terms-compliant caching only after verifying official docs and transport/security constraints. |
| MangaDex API | Manga UUIDs, titles, alternate titles, authors, publication status, chapter/group metadata | API docs expose paginated endpoints. Its public-use conditions require attribution; additional restrictions apply to displaying chapter content, monetization, and scanlation-group credit/removal requests. Limits may change; honor server throttling. | Use metadata only; do not download/display chapters. Attribute source and groups where relevant; do not add a dependency on chapter-content availability. |
| Wikidata SPARQL | QIDs, labels/aliases, types, authors, series and related-work statements | Structured data is CC0. WDQS is shared and throttled; queries need an identifying User-Agent, low complexity, timeouts, and backoff. Absence of a statement is not negative evidence. | Reuse the current checkpointed exact-match workflow; record query/retrieval version and QID candidates as unverified. Keep batches small and resumable. |
| TMDB | Movie/TV IDs, cast/crew, release and series/episode metadata | API key required; free use is subject to attribution and non-commercial conditions; commercial use requires licensing. Attribution/logo notice is required. Rate limiting is dynamic; respect 429. Cached content may need deletion if access terminates. | Optional for film/TV crosswalks only; add only after use-case/retention check and preserve TMDB IDs/provenance separately. |
| TheTVDB | Series/season/episode IDs, aired/absolute ordering, metadata | API access is licensed: current project documentation describes negotiated commercial licensing or an end-user-subscription model. Terms/fees can change. General request limits were not confirmed here. | Do not make it a required provider. Implement only with appropriate subscription/license and retention/attribution behavior. |
| Open Library | Work/edition/author IDs, ISBN/LCCN/OCLC/OLID, publication metadata for relevant books/novels | Public API is explicitly not intended as a third-party data backend. It asks frequent users to identify themselves with a contact User-Agent and may rate-limit/block. Data completeness and edition merges are community-maintained. | Use sparse lookup for book/light-novel disambiguation only; do not mirror the catalogue or bulk-harvest. |
| Official publishers, studios, and production sites | Official title spellings, edition/volume/episode announcements, publication dates, production credits | No uniform API or retention license. Site terms, robots, copyright, and access controls are site-specific. Official pages can still be stale or promotional. | Prefer curated page URLs and factual claims; do not scrape indiscriminately or persist full page text. |
| Nyaa | Listing ID/page URL, displayed name/category/uploader, upload date, size, swarm snapshot, remake/trusted labels where exposed, magnet/hash when available | Public RSS/search is a listing source, not a work-identity authority or stable API contract. Data and swarm counts are snapshots; “trusted”, “remake”, and “complete” are uploader/indexer claims. | Reuse existing source integration; capture source timestamp and exact info-hash. Do not equate name/flags/seeders with correct identity, quality, or complete contents. |
| Prowlarr/indexers | Search results and indexer attribution, sometimes categories and torrent references | Existing aggregator integration is configured by the operator. Result shape and availability depend on each indexer; observed HTTP 400s/timeouts remain in handoff. | Keep per-indexer provenance and failures; no result should overwrite canonical knowledge. Avoid retaining tracker passkeys. |
| Community wikis, release-group docs, blogs, forums | Naming conventions, edition clues, group-specific labels, reported adaptation mappings | No uniform API, reliability, license, or retention policy. Community claims can be anecdotal, editable, outdated, or copied. Reddit access requires current policy/API approval; do not scrape. Video transcripts/content have separate platform and copyright rules. | Use selectively as cited, low-confidence supporting evidence. No broad crawler, bulk transcript ingestion, or model-training corpus. Require corroboration for consequential claims. |

Primary references reviewed:

- [AniList API docs](https://docs.anilist.co/) and [terms](https://github.com/AniList/docs/blob/master/docs/guide/terms-of-use.md)
- [MyAnimeList API v2](https://myanimelist.net/apiconfig/references/api/v2)
- [AniDB API wiki](https://wiki.anidb.net/API)
- [MangaDex API docs](https://api.mangadex.org/docs/)
- [Wikidata Query Service user manual](https://www.mediawiki.org/wiki/Wikidata_Query_Service/User_Manual), [technical interactions](https://wikitech.wikimedia.org/wiki/Wikidata_Query_Service/Technical_interactions), and [licensing](https://www.wikidata.org/wiki/Wikidata:Licensing)
- [TMDB developer docs](https://developer.themoviedb.org/docs/getting-started), [FAQ](https://developer.themoviedb.org/docs/faq), and [API terms](https://www.themoviedb.org/api-terms-of-use)
- [TheTVDB v4 API and licensing notes](https://github.com/thetvdb/v4-api)
- [Open Library API policy](https://openlibrary.org/developers/api)
- [Nyaa source implementation](https://github.com/nyaadevs/nyaa) and public [RSS search](https://nyaa.si/?page=rss)
- [Reddit Data API terms](https://redditinc.com/policies/data-api-terms) and [YouTube API Services terms](https://developers.google.com/youtube/terms/api-services-terms-of-service)

## Proposed canonical model and migration plan

Keep the source list and acquisition catalogue intact. Treat a catalogue record
as an input assertion, not automatically a canonical work. A separate work
identity may be linked to one or more records only after explicit evidence or
human review. Franchise, work, media adaptation, publication edition, release,
torrent, and torrent file remain distinct entity types.

Proposed logical entities:

- **Catalogue record:** permanent internal record ID, source path/line,
  original raw line, source fingerprint, import/reconciliation status.
- **Work and franchise:** distinct internal IDs; a record-to-work link can be
  unresolved or review-required. No silent record merging.
- **Alias:** exact text, normalized search form, alias type, language/script,
  provider/source, source ID/URL, retrieval time, verification state, and
  review state. Search normalization must retain the original string and must
  not erase meaningful symbols such as `≡` without a collision warning.
- **External entity and evidence claim:** provider namespace + external ID,
  claim type/value, source timestamps, retrieval method, confidence/evidence
  state, conflicts, and human-review history. Raw evidence remains separate
  from canonical interpretation.
- **Relationship:** directed edge with source relation type kept distinct from
  local inference, source/provenance, confidence, verification state, and
  discovery date. Traversal must have visited-node and depth limits; cycles
  must not cause recursion failure.
- **Progress/adaptation claim:** source-specific publication/airing status,
  chapter/volume/episode quantities and dates, plus explicitly unknown
  mappings. Do not combine source publication, translation, scanlation,
  torrent presence, and locally verified files into one number.
- **Release/torrent/file evidence:** release parser result and version, torrent
  info-hash, source listing metadata timestamp, verified file tree, and
  edition/content claims. A title claim never replaces info-hash validation.

Migration proposal:

1. Reuse SQLite and the existing migration/backup discipline; do not introduce
   a second independently authoritative title catalogue or new service.
2. Before implementation, inspect the exact current database schema and
   migration transaction behavior. Back up the ignored runtime DB before any
   migration; never reset or rewrite acquisition rows.
3. Add knowledge tables and indexes additively, with a schema version and
   foreign keys. Migration must be idempotent, transactional, rollback-safe,
   and preserve all current acquisition data. No destructive rename/drop or
   automatic data merge.
4. Import all 782 source records into a staging/reconciliation view with stable
   assigned record IDs and original source-line provenance. If a source row's
   contents change, preserve its prior record as inactive and create a new ID;
   never reuse an ID or infer a merge from a title/alias collision.
5. Keep provider responses term-scoped and minimal. Store provider identifiers,
   normalized claims, timestamps, and source references; avoid retaining
   large duplicate payloads. Provider-specific expiration/deletion must be
   enforceable.
6. Add offline fixture tests for migration rollback/backups, duplicate record
   reconciliation, alias collisions, Unicode, ambiguous identities, graph
   cycles, conflicting evidence, and cache policy before any production import.

No migration or schema decision has been executed in Stage 0.

## Staged implementation sequence

| Stage | Scope and integration point | Exit condition |
|---|---|---|
| 0 — Audit (this deliverable) | Map existing architecture, fingerprint and inventory source records, record collisions, provider policy, and migration/integration design. | 782/782 source rows in `CATALOGUE_AUDIT.csv`; discrepancy and unresolved review candidates documented; no application/runtime mutation. |
| 1 — Canonical records and aliases | Add stable record IDs and typed/sourced aliases; link source rows to works without altering the list or auto-merging. Extend `modules/identity.py` and additive SQLite schema/migrations. | Re-import is idempotent; all 782 rows reconcile; ambiguous aliases yield candidates; duplicate and edition cases remain distinct pending review. |
| 2 — Provider adapters and claims | Add a shared adapter contract around permitted source-specific query/lookup/pagination/rate-limit/retry/cache/error/provenance behavior. Integrate AniList only for permitted per-title use and reuse Wikidata candidate collection. | Mocked contract tests for each implemented adapter; each implemented provider policy explicit; failures preserve prior claims; no mass AniList collection or live TorBox dependency. |
| 3 — Relationship graph | Add sourced directed relation records and bounded traversal, integrating provider IDs and user review. | Cycles terminate; relation types and evidence remain distinct; ambiguous same-title works do not merge. |
| 4 — Progress and adaptation | Store independent source snapshots for publication, translation, airing, episodes, and chapter/episode mappings. | Unknown remains explicit; no fabricated mappings; source-specific values and conflicts are inspectable. |
| 5 — Release parsers | Build shared tokenizer plus separate anime/manga parsers with versioned rules and real, redistributable fixtures. | Required fields parse with uncertainty; edition/special/range examples pass offline tests; no parser result alone approves a candidate. |
| 6 — File-tree intelligence | Extend verified torrent-tree analysis and edition/content evidence. Design any archive metadata inspection separately from extraction. | Claims are compared with hash-verified files; path/size/count limits pass; existing no-extraction and CBZ/CBR gates remain unchanged unless separately approved. |
| 7 — Coverage and Discovery integration | Feed only verified/appropriately supported identities and evidence into the existing Discovery pipeline and `score_evidence`. | Candidate explanation includes identity, observed/expected content, uncertainty, source evidence, and ambiguity; approval/journal/TorBox gates remain unchanged. |
| 8 — Enrichment reports | Produce per-record dossiers, unresolved/collision queues, and incremental update summaries from the one canonical store. | Every record has a report or explicit unresolved status; output is reproducible and does not imply missing provider data is negative evidence. |

### Stage 1 implementation status

Implemented after this audit: source rows are parsed independently, deterministic
record IDs survive row reordering, normalized alias collisions remain explicit,
and additive `identity_records` / `identity_aliases` tables persist the records
in the existing SQLite catalogue. Normal production scans import the identities;
isolated scans do not modify the shared catalogue DB. Changed source rows retain
their old inactive record and receive a new ID. See the latest test results and
handoff notes for validation and limitations.

### Stage 2 implementation status

The first Stage 2 provider slice is implemented in the existing title-knowledge
workflow. `modules/providers.py` defines provider policy, normalized entity and
claim, observation, page, error, and adapter contracts. The Wikidata adapter
supports bounded SPARQL search pagination and QID lookup, applies the existing
bounded HTTP retry behavior plus an inter-request delay, validates response
shape, and records only selected CC0 claims. Its policy documents source terms,
license, retention, request interval, cache behavior, and schema version.

Stage 2 added schema-version-5 `knowledge_sources`, `provider_fetches`, and
`knowledge_claims` tables to the existing SQLite catalogue; Stage 3 adds the
relationship projection and advances it to version 6.
`title-knowledge` synchronizes input record identities before storing
candidate-QID and fact claims as `UNVERIFIED`, and distinguishes `ok`,
`no_match`, and sanitized `error` observations. Claims are idempotent and prior
claims survive later errors; conflicting values remain separate records.
AniList remains limited to its existing per-title Discovery behavior and is not
bulk-harvested or copied into this claim store. This is the first adapter, not
the completion of all external-provider integrations.

Mocked tests cover paging, QID lookup, malformed responses, provenance,
SQLite idempotence, no-match/error outcomes, and preservation of old claims.
The CLI targets `database/manga/manga_catalogue.sqlite3`. No live Wikidata
request, AniList bulk query, runtime database migration, Discovery scan, or
TorBox action was performed for this implementation. The last known live
Wikidata probe failed DNS, so endpoint availability remains unverified.

### Stage 3 implementation status

Schema version 6 adds `knowledge_relationships`. On upgrade, the migration
projects eligible relation claims already stored by Stage 2 exactly once;
future Wikidata claims are projected in the same transaction as their source
claims. The source property and source-claim ID remain intact alongside the
normalized local relation type, edge direction, QIDs, URL, retrieval/update
times, evidence state, confidence, and review status.

The initial explicit mapping covers Wikidata `P144` (based on), `P155`
(follows), `P156` (followed by), `P179` and `P361` (part of), `P527` (has
part), and `P941` (inspired by). `P179`/`P361` are oriented from parent to
member; `P527` is already oriented parent to part. Source property IDs are
never replaced by the normalized type. New edges remain pending and inherit
the claim's evidence state; current Wikidata claims remain `UNVERIFIED`.

`traverse_knowledge_relationships()` starts from a catalogue record's candidate
provider IDs and returns bounded paths in both directions. It tracks visited
provider/entity pairs, caps depth/nodes/edges, excludes rejected edges, and
returns any matching catalogue records as separate candidates. It does not
merge records or claim a verified work identity. The review API can mark an
edge pending, approved, or rejected without changing its source claim.

Offline tests cover a relationship cycle, source-versus-normalized direction,
ambiguous record matches, review decisions, traversal caps, and Stage 2 claim
projection during schema upgrade. No live provider request, runtime database
migration, Discovery scan, or TorBox action was performed. The next bounded
stage is Stage 4 progress and adaptation claims; preserve explicit unknowns and
keep source-specific publication/airing facts separate.

### Stage 4 implementation status

Schema version 7 adds review status and review timestamps to the existing
`knowledge_claims` table with an additive migration; it does not introduce a
second progress database. Typed `progress:status`, `progress:quantity`, and
`progress:date` claims require an explicit scope and preserve provider values
separately for original publication, official/fan translation, airing,
torrent-observed, and locally verified data. Unknown values require an explicit
reason; numeric zero remains distinct from unknown.

`adaptation_mapping` claims preserve source and adaptation entity IDs,
chapter/volume and episode ranges when reported, a separate canon state, and
evidence/review metadata. Invalid or reversed ranges fail validation. A missing
claim, or an explicit provider-unknown mapping, remains `UNKNOWN`;
`get_knowledge_progress()` never invents chapter-to-episode coverage or combines
provider counts. `review_knowledge_claim()` changes review state without
rewriting source claims.

No current provider adapter emits these progress or mapping claims. AniList
remains per-title in Discovery and is not copied into a mass or permanent
catalogue; no live source data was fetched for this stage. Offline tests cover
source separation, conflicts, explicit unknowns, mapping validation/review,
and schema-6 migration.

### Stage 5 release parsing

`modules.release_parser` adds a shared Unicode-aware tokenizer and separate
offline anime and manga parsers. `coverage_from_text()` delegates explicit
episode, volume, and chapter extraction to them without changing its public
return shape. Parsers expose best-effort title candidates, leading group labels,
special/edition/source/quality/language/revision markers, and unclassified
numbers. Bare numbers are not coverage. Manga fractional and `x`/`y`/`z`
chapter labels are kept out of regular sequential units, except that historical
range behavior for a suffix on the final chapter is preserved for compatibility.

Tests use local fixtures for season-qualified and unqualified episodes,
episodes and volume/chapter ranges, specials, batches, editions, technical and
language markers, ambiguous numerals, and Unicode tokenization. This stage does
not resolve candidates to canonical works, infer trust from group names, prove
completeness from labels, or inspect torrent files/archives. Metadata beyond
explicit coverage is not yet wired into candidate scoring. The next bounded
stage is Stage 6 torrent file-tree intelligence.
