## 2026-12-25 Compact workflow progress fix — merged

- PR #5 merged: https://github.com/YeaCosecInverse1/Auto-Torrent/pull/5
- Main merge commit: `000f67aec9d117c767bd80d6ac84d259b09ed30f`.
- Source branch head tested by the green PR workflow:
  `95672019b945667534b8dd01c4dff98676122eb0`.
- Standard Batch fetch now routes resumed/fetched title status through
  `ProgressDisplay`: in-place single-line TTY updates, no more than three
  checkpoints in redirected output. End-of-run summary reports resumed,
  searched, and issue totals.
- Added compact path rendering and shortened long workflow, Discovery,
  tag-sync, catalogue, submitter, and queue-supervisor status text.
- PR validation run #51745333999 passed 238 offline tests per version on
  Python 3.10–3.13, plus `bash -n start.sh` and compileall.
- Final merged-main verification: run #51745678193 on
  `d023920d78eecea790fdd5055881293b30d52d51` passed all four Python jobs,
  with 238 tests per version, shell syntax, and compileall:
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51745678193.
- Repository delivery is complete. The remaining rollout step is local:
  update the ProBook checkout by running `./start.sh` and accepting the
  normal pull prompt, then inspect the TTY rendering. No production scan is
  required for this UI-only check. No live TorBox/runtime operation was run.

## 2026-12-25 Terminal UX / Advanced Settings update — merged

- PR #2 merged: `ec29cecd37a624e03d1f302134ef2034dfd21bec`.
- Main now contains the bounded progress renderer, semantic interactive log
  colours, terminal-width-aware progress bars, the branded dashboard refresh,
  and a visible **4. Advanced Settings** menu.
- Advanced Settings exposes health diagnostics, runtime status, offline
  regression tests, syntax validation, archive audit, cache inspection,
  runtime settings, and the CLI command map. Library & Catalogue now has an
  explicit Discovery sync action.
- Progress output is in-place on TTYs and at most three checkpoint lines per
  progress reporter when redirected. Log colours are disabled for redirected
  output, dumb terminals, or `NO_COLOR`.
- Standard Batch cache cleanup requires an exact typed confirmation; the
  Discovery hash-attested cache remains protected.
- PR CI run #146 passed 223 offline tests on Python 3.10–3.13. Follow-up
  main verification run #164 for `b0ccfc8ec23b63dacf9abbfc63c14db0dc0c0e3b`
  passed 229 offline tests per version, shell syntax, and compileall.
- Local terminal appearance has not been visually checked on the HP ProBook.
  No runtime data or TorBox state was changed by the implementation.

## 2026-12-24 Terminal safety/diagnostics follow-up — CI PASS

- Latest code: `a79135f25b7a8bd9c8a0334478dffb92ad4f8c51`.
- Fixed dashboard prompt line breaks; bulk approval now requires exact
  `APPROVE <count>` confirmation and otherwise returns to individual review.
- Dashboard distinguishes Manga Fetch State from Acquisition Catalogue and
  labels stalled queue records as history.
- Discovery checkpoint reuse now emits compact interval progress rather than
  one line per title; checkpoint updates are batched.
- Launcher now expands the real shell PID in log filename/header and records
  session exit through the Bash EXIT trap.
- CI run #110 passed: `bash -n start.sh`, Python compileall, and 214 offline
  tests on Python 3.10–3.13 (856 test executions):
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51545610408.
- In the user's prior local run, a bulk-approved reviewed plan of 454 rows was
  generated, but its preview found 454 processed journal rows and 0 pending;
  no new submission began. Do not manually reuse that approval artifact.
- Journal processed statuses include submitted/already-in-account and
  evicted/recovered states; they do not all mean currently active on TorBox.
- User's Discovery run reused 782/782 matching checkpoints, not a fresh
  per-title search. No local/live operations were performed for this update.

## 2026-12-24 Terminal UI/UX evolution — CI PASS

- Main: `789e2a2167d0ea53066403471fe64d4fb3188c4c`.
- Dashboard now has six main navigation sections with nested action menus.
  All previous workflows remain reachable; menu numbers are no longer a
  flat global list.
- Title Knowledge Builder is reachable from Discovery & Intelligence.
- Terminal styling now uses consistent prompts, accent rules, aligned status
  values, adaptive width, Unicode/ASCII fallback, ANSI/NO_COLOR handling,
  and progress bars for fetch, Discovery, and identity review.
- Settings are grouped by operational area without changing setting keys or
  persisted values. README and in-app guide now describe the new navigation.
- CI run #107 passed Python 3.10–3.13, compileall, and 212 offline tests per
  version (848 total): https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51543131899.
- No local runtime or live TorBox operations were performed. Database,
  cache, auth, remotes, and media lists were not changed.

## 2026-12-24 Queue preservation safeguards — CI PASS

- Screenshot: three active TorBox entries displayed Checking, 0 B/s, and
  -1 B total size; five queued at that screenshot moment. The screenshot was
  not reconciled to a fresh API inventory or local manifest. The displayed
  827 downloads ready count is not the queue backlog.
- Submit log: wave completion with 1 cached addition, 14 uncached queued
  submissions, and 439 hashes already present in the account. Submission
  completion is separate from download completion.
- Positive-speed long-ETA downloads are retained. Long-ETA slot/timeout
  settings classify and warn; they do not delete progressing downloads.
- Normal 0 B/s stalled items require a successful tracker reannounce and a
  full follow-up poll without progress before deletion is attempted.
- Managed unknown-size Checking at 0 B/s has a separate configurable
  15-minute watchdog. Known-size Checking remains protected. All-drained and
  Phase 3 logic count protected active downloads in scope.
- Phase 3 remains cache-only for previously slow-evicted torrents. Uncached
  items are deferred in slow.md.
- GitHub Actions run #94 passed on final dashboard/documentation head
  `f79b0c9b9f323f4e2b3e19c6af75c950f41e7f32`: Python 3.10, 3.11, 3.12,
  and 3.13 each passed `compileall` and all 202 offline tests (808 test
  executions total). Run URL:
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51528151680.
  This validates offline code/tests, not the user's live TorBox account or
  local runtime.
- No live TorBox operation or local runtime change was performed.

# Current State

## 2026-12-23 Final release gate — PASS

- The engineering scope is frozen. No additional feature stage or media-kind
  sidecar is required for v1 supervised use.
- Latest code-validation commit: `7abe4db9d05edeac769884ed5daa544c51c2cbb3`. GitHub Actions run #64 passed
  all four Python versions (3.10–3.13), with 190 offline tests and successful
  compileall on each version.
- The 782-record source list has 372 records with explicit media hints,
  410 without a recognized hint, and 46 with multiple hint categories.
  Multiple-hint rows overlap the 372; hints are not verified classifications.
- Release status: production-ready for supervised, approval-gated operation.
  It is not an unattended auto-approval or autonomous-submission release.
- Unknown/mixed media records and the six ambiguous alias collision groups
  remain review-only/quarantined. Resolve them only through deliberate human
  review, not automatic inference.
- GitHub validation does not test the user's local runtime, live indexers,
  archive bytes, or live TorBox account state.

## 2026-12-23 Stage 15 Unicode-aware AniList title similarity (verified)

- AniList title similarity now uses Unicode-aware NFKC/casefold normalization
  and preserves non-Latin letters/digits. Empty normalized strings cannot
  produce a similarity score.
- The existing ASCII normalizer remains unchanged for other matching logic.
- Added offline tests for exact Japanese title matching and rejection of an
  unrelated Japanese title.
- `title_filter_version=5` invalidates old Discovery checkpoints.
- CI run #60 passed 190 tests on Python 3.10–3.13 and compileall on all four.
- No live AniList request, provider scan, source-list edit, runtime DB action,
  or TorBox operation occurred.


## 2026-12-23 Stage 14 title identity-symbol matching (verified)

- Candidate title matching now preserves trailing Unicode symbols that
  distinguish otherwise identical token sequences. A base title cannot match
  a symbol-qualified candidate merely because the next token looks like a
  chapter/volume marker.
- Added regressions for `Jujutsu Kaisen ≡ c01`, `Gintama°`, and ordinary
  chapter markers. `title_filter_version=4` invalidates older saved plans.
- GitHub Actions run #57 passed 188 offline tests on Python 3.10–3.13 and
  compileall on all four versions.
- No source list or runtime state was modified; no live provider, production
  scan, archive extraction, or TorBox action was performed.


## 2026-12-23 Stage 13 offline manga catalogue audit (completed)

- Audited all 782 non-comment records in `lists/manga/list.md`; report:
  `context/CATALOGUE_IDENTITY_AUDIT.md`.
- Inventory: 781 normalized canonical keys; one duplicate canonical group;
  six cross-record alias collision groups; 27 rows with
  redundant same-row aliases; 36 rows with edition/release
  markers; zero exact duplicate raw rows.
- Stage 12 already blocks all six collision groups from automated matching.
  The audit identifies the required human decisions but does not edit the
  source list.
- No application code, runtime state, provider, indexer, archive, or TorBox
  action was changed or run.
- Next: offline review of candidate-to-series matching with adaptation,
  sequel, media-type, and edition-name fixtures.


## Stage 12 identity and duplicate-hash safeguards (2026-12-23; verified)

- GitHub Actions run #52 passed: 188 offline tests on Python 3.10, 3.11, 3.12,
  and 3.13; compileall passed on all four versions.
- Automated matching excludes every normalized alias key shared by multiple
  source records. The filter is applied to Discovery, AniList metadata lookup,
  Wikidata title queries, and the legacy MangaPlugin.
- Original catalogue rows and aliases are retained. Blocked aliases are
  visible in Discovery/Wikidata state; a record with no safe alias is marked
  for manual identity review and receives no automated provider/indexer query.
- Discovery identity parser version is 2; Wikidata checkpoint identity
  parser version is 2; MangaPlugin scan parser version is 4. Old checkpoints
  are not reused under the changed identity rules.
- Discovery quarantines info-hashes that match multiple source identity
  records: candidates remain visible but are excluded from all affected
  automatic coverage plans pending manual review.
- Same-hash release-title variants are retained as observations. Conflicting
  title-only coverage claims are suppressed; they are not unioned. Stronger
  structured/file-list evidence remains eligible under its existing rules.
- No source-list edits or live operations were performed.

## Stage 12 identity and duplicate-hash safeguards (2026-12-23; CI pending)

- Automated matching excludes every normalized alias key shared by multiple
  source records. The filter is applied to Discovery, AniList metadata lookup,
  Wikidata title queries, and the legacy MangaPlugin.
- Original catalogue rows and aliases are retained. Blocked aliases are
  visible in Discovery/Wikidata state; a record with no safe alias is marked
  for manual identity review and receives no automated provider/indexer query.
- Discovery identity parser version is 2; Wikidata checkpoint identity
  parser version is 2; MangaPlugin scan parser version is 4. Old checkpoints
  are not reused under the changed identity rules.
- Discovery quarantines info-hashes that match multiple source identity
  records: candidates remain visible but are excluded from all affected
  automatic coverage plans pending manual review.
- CI run #49 is pending/in progress. Earlier runs #46–48 failed at test
  compilation because of malformed test fixture line continuations; those
  fixtures were corrected. Do not claim Stage 12 validation until run #49
  finishes successfully.
- No source-list edits or live operations were performed.

## 2026-12-23 Stage 11 duplicate torrent identity in coverage planner

- The planner now collapses eligible provider rows that share the same
  normalized info-hash. It keeps one record, prioritizing hash-verified
  file-list/structured evidence over unverified provider file lists, and those
  over title-only claims. It does not union conflicting coverage claims.
- Added duplicate_hash_records_collapsed to the coverage result and
  coverage.csv, plus a warning when duplicates were collapsed.
- Bumped ranking_version to 4 so resumed scans cannot reuse plans generated
  before hash-level deduplication.
- Offline title-matcher and release-parser behavior was reviewed. Existing
  conservative alias-prefix and explicit-unit parsing rules were retained;
  no safe evidence justified broadening them.
- CI run #44 passed 183 tests on Python 3.10–3.13 and compileall on all four.
  No live provider, production scan, runtime DB migration, archive extraction,
  or TorBox operation was performed.
- Next exact action: audit source-list to identity-catalogue to Discovery
  alias reconciliation offline.


Last updated: 2026-12-23

## 2026-12-23 Stage 10 verified versus unverified coverage evidence

- Added a cache-record loader that returns both the cached file list and its
  hash-attestation state. Anime cache reuse now preserves verified versus
  unverified state instead of silently downgrading every cached tree to
  unverified; manga cache reuse still requires a verified marker.
- _inspect_release_files now assigns file_list only when the tree is
  verified against the candidate info-hash. Provider file lists without a
  matching hash are retained as unverified_file_list coverage metadata.
- The planner counts unverified file-list units separately, excludes them
  from strong coverage, and cannot report them as verified completion. A
  dedicated completion status and warning explain the required hash check.
- Added unverified_file_list_count to coverage CSV and human-readable
  reports. Bumped coverage_evidence_version to 2 to invalidate older scan
  checkpoints whose provider file lists may have been treated as strong.
- GitHub Actions run #39 passed: 181 tests across Python 3.10–3.13; compilation
  passed on all versions. No live provider, production scan, runtime DB
  migration, archive extraction, or TorBox action was performed.
- Next exact action: audit title identity matching and volume/episode coverage
  parsing with offline regression cases.

- Manga file-tree evidence is accepted only when bound to the candidate's
  exact info-hash: direct torrent metadata is checked by its bencoded info
  dictionary; cached manga trees must carry the verified cache marker; nekoBT
  detail responses must include a matching `info_hash` or `infoHash`.
- Missing/mismatched nekoBT hashes leave file lists available for inspection
  but force `manga_archive_policy.accepted=false`; such candidates cannot
  enter manga selected plans.
- Added `file_tree_hash_verified` to candidate, selected-plan, and manifest
  exports. Legacy rows with no attestation value export blank/unknown.
- Bumped `manga_archive_filter_version` to 2, invalidating old manga scan
  checkpoints that could contain unbound file-tree attestations. Old state is
  backed up rather than overwritten.
- GitHub Actions run #30 passed: 178 tests across Python 3.10–3.13; compilation
  passed on all versions. No live provider, production scan, runtime DB
  migration, archive extraction, or TorBox action was performed.
- Next exact action: audit title identity matching and coverage selection with
  offline regression cases; no ranking changes or production scan yet.

- Manga file-tree evidence is now accepted only when it is bound to the
  candidate's exact info-hash: direct torrent metadata is checked by the
  bencoded info dictionary; cached manga trees must carry the verified cache
  marker; nekoBT detail responses must include a matching `info_hash` or
  `infoHash`.
- Missing/mismatched nekoBT hashes leave the file list available for
  inspection/reporting but force `manga_archive_policy.accepted=false`.
  Such candidates cannot enter the manga selected plan.
- Added `file_tree_hash_verified` to candidate, selected-plan, and manifest
  exports so inspection and hash attestation are not conflated.
- GitHub Actions run #27 passed: 177 tests across Python 3.10–3.13; compilation
  passed on all versions. No live provider, production scan, runtime DB
  migration, archive extraction, or TorBox action was performed.
- Next exact action: audit title identity matching and coverage selection with
  offline regression cases; no ranking changes or production scan yet.


## 2026-12-23 Stage 8 file-composition reporting and review flags

- Exported torrent file-tree composition evidence into `candidates.csv`,
  `selected_plan.csv`, and `manifest.csv`: inspection state, total files,
  direct CBZ/CBR count, unsupported manga formats, non-manga files, sidecars,
  other files, mixed-content state, and archive-policy reason.
- Selected mixed-content packages receive the explicit
  `mixed_torrent_content_manual_review` reason. The package remains
  `approved=review`; no automatic acceptance, rejection, score change, or
  submission behavior was introduced.
- Added the accurately named `unsupported_manga_format_count`; retained
  `unsupported_archive_count` as a compatibility alias for existing saved
  scan state.
- CI run #18 passed: 175 tests across Python 3.10–3.13; compile step passed.
  No live provider, Discovery scan, runtime DB migration, archive extraction,
  or TorBox action was performed.
- Next exact action: inspect title matching and coverage selection for
  false-positive/false-negative cases, then add offline regression tests.

## 2026-12-23 Stage 7 file-composition metrics

- Added total-file, supported CBZ/CBR, unsupported manga-format, non-manga,
  sidecar, other-file, and mixed-content evidence to file-list summaries.
- Preserved existing archive acceptance policy and ranking behavior. Added
  offline tests for mixed package classification. Verified as part of CI run
  #18 after Stage 8 integration.

## 2026-12-23 Stage 6 torrent file-tree parser hardening

- Rejects over-limit file trees instead of silently truncating them; rejects
  malformed entries, unsafe path segments, and invalid inspection limits.
- Added regression tests for truncation and unsafe paths. Verified as part of
  CI run #18 after subsequent integration.


## 2026-12-23 Stage 5 offline release parsers

- Added one Unicode-aware release-name tokenizer and separate conservative
  anime/manga parsers in `modules/release_parser.py`.
- Routed existing `coverage_from_text()` through the parser while preserving
  its result shape and existing season/episode, volume, and chapter behavior.
  Bare unmarked numbers are not counted as coverage.
- Parser output includes a best-effort title candidate, leading release group,
  explicit units, special/edition/source/quality/language/revision markers,
  and ambiguous numbers. It does not claim canonical identity, group trust, or
  content verification. The extra metadata does not yet affect ranking.
- Targeted `test_intelligence.py`: 64 passed; full offline suite: 171 passed.
  Compilation, `git diff --check`, and a local secret-pattern scan of 10
  changed/new files passed. No live provider, Discovery, runtime DB, or TorBox
  action was performed.
- Historical next action before Stage 6: torrent file-tree intelligence. Stages
  6–8 are complete; see the latest entries above.

## 2026-12-23 Stage 4 progress and adaptation claims

- Extended the existing `knowledge_claims` evidence model with review state
  and timestamps in additive schema version 7; v6 claims migrate as pending.
- Added validated source-specific progress claim shapes for status, quantity,
  and dates. Original publication, official/fan translation, airing,
  torrent-observed, and locally verified scopes remain distinct; zero differs
  from explicit unknown.
- Added adaptation mapping claims with source/adaptation identifiers,
  chapter/volume-to-episode ranges, explicit `UNKNOWN` mapping state, and a
  separate canon state. `get_knowledge_progress()` returns claims and provider
  fetch outcomes without combining them; `review_knowledge_claim()` does not
  rewrite source evidence.
- No current provider adapter emits these claims. AniList remains per-title
  within Discovery and was not copied into a mass or permanent catalogue. No
  live data was fetched. Full offline suite: 160 passed; compilation and
  `git diff --check` passed.
- Next exact action: Stage 5, build offline anime and manga release parsers.

## 2026-12-23 Stage 3 sourced relationship graph

- Added schema-version-6 `knowledge_relationships` with source-claim linkage,
  original Wikidata property IDs, normalized relation types, explicit edge
  direction, provider QIDs, provenance, source/retrieval timestamps, evidence
  state, confidence, and pending/approved/rejected review state.
- The additive upgrade projects eligible relation claims already stored under
  schema 5 once; newly stored claims project in the same transaction. The
  initial property mapping covers `P144`, `P155`, `P156`, `P179`, `P361`,
  `P527`, and `P941`.
- `traverse_knowledge_relationships()` walks provider-entity edges in either
  direction with depth, node, and edge caps plus visited-node cycle protection.
  It reports catalogue matches as separate candidates and excludes rejected
  edges. No canonical record merge or Discovery integration occurs.
- Added review API and offline migration/cycle/ambiguity/limit tests. Full
  suite: 152 passed after final changes; compilation, `git diff --check`, and
  a changed-file common-secret-pattern scan passed. Depth truncation is
  reported when unvisited edges remain at the configured boundary. No live
  provider request or runtime database migration was performed.
- Next exact action: Stage 4 progress and adaptation intelligence, keeping
  publication, translation, airing, torrent presence, and local verification
  as separate source-specific claims.

## 2026-12-23 Stage 2 provider evidence

- Added shared provider policy, entity, claim, observation, page, error, and
  adapter contracts in `modules/providers.py`; implemented Wikidata search
  pagination and QID lookup with bounded requests, retry behavior, response
  validation, and source provenance.
- Added schema-version-5 `knowledge_sources`, `provider_fetches`, and
  `knowledge_claims` tables to the existing SQLite catalogue. The
  `title-knowledge` workflow now syncs record identities before storing
  `UNVERIFIED` candidate/fact claims and `ok`, `no_match`, or sanitized `error`
  observations. Repeated claims are idempotent and failures do not remove old
  evidence.
- The CLI writes provider evidence to `database/manga/manga_catalogue.sqlite3`;
  full responses are not retained. AniList remains per-title only and is not
  bulk-harvested. This is the first adapter, not all external provider work.
- Full offline suite: 148 passed. Compilation and `git diff --check` passed.
  Tests use mocked provider responses and temporary SQLite databases. No live
  provider request, runtime DB migration, Discovery scan, or TorBox action ran.
- Next exact action: Stage 3, add sourced directed work relationships and
  bounded cycle-safe traversal without merging ambiguous catalogue records.

## 2026-12-23 Stage 1 canonical identity and aliases

- Reconciled the old parser discrepancy: it returned 779 entries after
  alias-based merging; the production source contains 782 non-comment rows.
  The new parser preserves all 782 records. The independent count of 781
  normalized canonical-title strings is not a record count.
- Added deterministic per-record UUID5 identifiers derived from source path,
  exact raw row, and duplicate occurrence. Reordering rows preserves IDs;
  editing a row creates a new ID and leaves the previous database identity
  inactive on the next sync.
- Shared alias keys are marked ambiguous rather than used to merge records.
  Added additive `identity_records` / `identity_aliases` tables to the existing
  SQLite catalogue and sync logic; schema version is now 4. Empty input fails
  closed. Isolated scans do not write to the shared identity catalogue.
- Manga and Discovery scan state now keys each source row by its record ID.
  Wikidata title-knowledge state is versioned to preserve duplicate-title
  records and collision keys.
- `CATALOGUE_AUDIT.csv` now has all 782 source-order rows with record IDs and
  LF line endings. `lists/manga/list.md` is unchanged.
- Full offline suite: 138 tests passed. Python compilation and
  `git diff --check` passed. Tests use temporary SQLite files and mocked
  provider data; no live provider call, Discovery scan, runtime DB write, or
  TorBox operation was performed.
- Stage 1 code and handoff updates were committed and pushed to `origin/main`.
- Next exact action: begin Stage 2 by designing the sourced evidence schema and
  one independently managed provider adapter; recheck current provider terms
  first, preserve the current identity model, and do not bulk-harvest AniList.

## 2026-12-23 Stage 0 knowledge-intelligence audit

- Documented the existing architecture, integration points, provider-policy
  constraints, proposed additive migration model, and staged implementation
  sequence in `KNOWLEDGE_INTELLIGENCE_AUDIT.md`.
- Generated `CATALOGUE_AUDIT.csv` with all 782 non-comment records in source
  order, original line provenance, source SHA-256, and duplicate/collision/
  edition-style review flags. `lists/manga/list.md` was not changed.
- Independent normalization found 781 distinct canonical-title values; older
  handoff notes say 780 unique parsed entries. This must be reconciled with
  the application parser before stable IDs are assigned.
- Working tree was clean before these audit documents. No application code,
  runtime database/cache/journal, credentials, Discovery scan, provider API,
  or TorBox state was changed or inspected.
- No tests were rerun: changes are documentation and generated audit data.
- Next exact action: after Stage 0 review, inspect the current SQLite schema and
  production list parser, reconcile the record count, then begin Stage 1 only.

## 2026-12-23 audit remediation

- Tightened candidate title matching to require a contiguous title prefix and
  an explicit release boundary; regressions cover reported unrelated-series
  examples while preserving recognized volume/episode/quality markers.
- TorBox network failures during create-torrent calls are journaled as
  `submission_outcome_unknown`; later runs refuse retries until the operator
  checks the account by info-hash. Invalid or unreadable progress journals now
  fail closed.
- Prowlarr tracker magnet URLs are reduced to info-hash-only magnets before
  caching or serialization, and existing response-cache entries are scrubbed.
  Malformed cache rows are discarded during migration.
- Removed `Archive.7z` and `Archive.rar` from the current branch without
  extracting or inspecting them. This does not purge Git history. Rotate any
  credentials that may have been included; do not retry the separately
  reported live batch until its original journal and TorBox account state are
  reconciled.
- Full offline suite: 130 tests passed. Compilation and `git diff --check`
  passed. Submission tests use fake clients; no live TorBox call or scan ran.

## 2026-12-23 Lazy Mode identity review gate

- The user supplied a log excerpt from a full Discovery/Lazy Mode run showing
  wrong-title selections and a TorBox timeout after live changes had begun.
  The run's runtime files and account journal are not present in this checkout,
  so the exact successful submissions/tag changes remain unknown. Do not retry
  or resume the old batch without inspecting the original runtime and TorBox.
- Source review found Lazy Mode automatically materialized every selected-plan
  row as approved before a single batch-level live confirmation. It now asks
  the operator to approve each requested-title/release-title pair individually,
  defaults each decision to no, and submits from a separate fingerprinted
  reviewed plan without modifying the Discovery plan.
- The title matcher itself remains heuristic and can still include related
  works. Per-release review is a safety gate, not proof the matcher is fixed.
- Full offline suite: 126 tests passed. Python compilation and `git diff
  --check` passed. Tests used fake TorBox clients; no live TorBox request or
  external Discovery scan was run in this checkout.

## 2026-12-22 title knowledge collection workflow

- Added `./start.sh title-knowledge` to process configured-list aliases through
  throttled, checkpointed exact matches against Wikidata's CC0 structured data.
  Its no-argument default is specifically `lists/manga/list.md`, not a setting
  that could silently point at a different list.
  The output includes unverified QID candidates and related entity facts
  (series, parts, adaptation/sequence links, authors, genres, publication
  dates, language, country, and publisher).
- The current manga list has 780 unique title entries. The reference has **not**
  been populated in this environment: a one-title endpoint probe failed DNS
  resolution for `query.wikidata.org`; do not present this as completed data.
- AniList is not bulk-harvested because its terms prohibit hoarding/mass
  collection. Wikidata candidates are not fed into automatic ranking or title
  matching until a human confirms identity.
- Full offline suite: 124 tests passed. Python compilation, CLI help,
  `git diff --check`, and a local common-secret-pattern scan passed.
- No production Discovery scan or TorBox action was run.

## 2026-12-22 evidence-bound Discovery update

- Discovery reports now explain AniList lifecycle states separately from torrent
  coverage. Suggested, non-confident metadata matches no longer populate
  confirmed lifecycle status in `coverage.csv` or `REPORT.md`.
- Manga coverage parsing recognizes `d`-prefixed four-digit chapter ranges and
  avoids counting special `x`/`y`/`z` or fractional chapter notation as regular
  sequential chapters. `ranking_version=3` invalidates prior saved result state.
- `INTELLIGENCE_KNOWLEDGE.md` records source-backed interpretation and limits
  for AniList status, community filename conventions, tracker snapshots, and
  uploader/group indicators.
- Full offline suite: 119 tests passed. Python compilation, launcher help,
  `git diff --check`, and a manual common-secret-pattern scan passed.
- No live TorBox operation or external Discovery scan was run.

## 2026-12-22 audit follow-up

- Targeted security/logic review findings were fixed: dynamic torrent URLs are
  constrained to HTTP(S) hosts resolving publicly and redirects are checked;
  downloaded torrent info dictionaries and TorBox file-list responses must
  match the advertised info-hash;
  archive attestations require hash-verified cache entries; queue managed scope
  excludes unapproved manifest rows.
- Existing cache entries without `info_hash_verified=true` are intentionally
  rejected for manga archive attestation and require reinspection.
- Discovery submission remains English-verified-only by default. The explicit
  `--allow-english-likely` override can include likely rows, preserves the
  likely label, and warns. Regular submit/tag-sync still do not tag likely rows;
  explicitly confirmed Lazy Mode is the exception.
- Discovery candidate and selected-plan CSVs now explain score contributions
  in `score_evidence`; manga verified CBZ/CBR evidence contributes to ranking.
  `ranking_version=2` invalidates old selection checkpoints.
- Lazy Mode at menu option 1 runs Discovery itself, ranks candidates, approves
  eligible selected-plan manga rows (including unknown-language suggestions),
  previews, and requires explicit live confirmation. It queries optional
  sources by default, submits cached first, and caps uncached submissions at
  the configured X per Y cooldown; tagging runs concurrently and queue settings
  apply. Incomplete waves return a nonzero result and can resume. See `README.md`.
- No live TorBox actions or external discovery scans were run for Lazy Mode.
- Full findings and the DNS-rebinding residual limitation are documented in
  `SECURITY-REVIEW.md`.

## Current worktree

- Lazy Mode is implemented and documented. Its fake-client regression test
  verifies cached-first ordering, sequential uncached API calls, concurrent
  tagging, and persisted tag status.
- Full offline suite: 115 tests passed. Python compilation, launcher help, and
  `git diff --check` passed.
- No live TorBox submission, tag change, queue control, or external scan was run.

## Source state

- Branch: `main`
- Latest code commit: `78f3fbb` (end-to-end Lazy Mode).
- Latest full automated test result for current worktree: 115 passed
  (2026-12-22).
- Submission and Tag Sync require archive evidence matching the local inspected
  file-tree cache for the same info-hash; submission magnets must resolve to
  that hash.
- Title-relevance filtering is committed. The version-3 one-word-prefix
  tightening is unit-tested; the full production scan output predates it and
  has not been regenerated.
- `discover --output-dir` now supports isolated reports/checkpoints without
  syncing the shared manga catalogue.

## Runtime state

Runtime state is under ignored `database/` and is not represented by the
latest Git commit.

### Manga

- The production default setting is now `lists/manga/list.md`.
- A bounded smoke scan used `manga-clean.txt`.
- Current manga discovery output was generated from the 5-title smoke list.
- Current manga `selected_plan.csv` is empty.
- Empty-plan Tag Sync refused all changes.
- The previous 377-title manga scan was interrupted around 23/377 and its state
  backups remain in `database/discovery/manga/`.
- `lists/manga/list.md` has 782 non-comment rows, which parse to 780 unique
  titles.
- Isolated test output:
  `/tmp/opencode/discovery-manga-production-prefix25-2190370f`
- That test completed 25/25 in 275.7 seconds, generated 311 candidates across
  20 entries, and selected one review-only row (`7 Seeds`, English-likely,
  healthy swarm, file-list evidence for 35/35 volumes). No shared catalogue or
  canonical manga output was changed.
- `lists/manga/test-list.md` is a deterministic 50-title random sample
  (seed `20261205`) and is the required input for upcoming manga tests.
- The earlier sample scan completed 50/50 in 863.0 seconds using title-filter
  version 2 and produced four review-only rows, but predates the archive policy
  and is stale for packaging review:
  `/tmp/opencode/discovery-manga-test-list-20261205`
- The previous sample-run output is preserved at
  `/tmp/opencode/discovery-manga-test-list-before-alias-fix-20261205-095712-ae1895`.
- Initial post-policy scan completed 50/50 in 726.2 seconds with 925 candidates
  and two selected `One Piece` rows. Both rows are `english_likely`,
  `approved=review`, and have direct `.cbz` files confirmed by cache-backed
  file-tree validation. Automatic Tag Sync eligibility was zero. Output:
  `/tmp/opencode/discovery-manga-test-list-archive-20261205-rerun`
- Follow-up scan after commits `d2ba2c6` and `e4fcca9` completed 50/50 in
  1025.3 seconds with 909 candidate rows and the same two selected One Piece
  hashes. Both remain review-only, English-likely, and cache-verified `.cbz`.
- The follow-up source health shows AniList 44 `ok`, 6 `no_match`, 63 attempted
  queries, and zero errors. Prowlarr:Nyaa.si had 49 `ok` rows and one
  `partial_error` with two timeouts for A Town Where You Live. Nyaa, Tokyo
  Toshokan, Sukebei, and Prowlarr:Sukebei completed their title checks.
- `Stalker` again had no candidates after 31 ambiguous results were rejected.
  Output: `/tmp/opencode/discovery-manga-test-list-anilist-no-match-20261205`.
- The follow-up run used isolated output and skipped shared catalogue sync.
  Nothing was submitted to TorBox.
- An initial scan attempt hit the 120-second harness limit at 5/50 and left
  partial isolated output at
  `/tmp/opencode/discovery-manga-test-list-archive-20261205-105621`.
- Bounded manga scans skipped shared catalogue sync and did not change shared
  Discovery reports or catalogue.
- The shared Discovery plan is empty. The legacy
  `database/manga/manifest.csv` has 762 rows (609 approved) and has now been
  re-attested from cached inspected file trees at the operator's direction.
  Backup: `database/manga/manifest.csv.pre-archive-attestation.bak`; all
  pre-existing values, approvals, and review reasons were verified preserved.
- New read-only-by-default command: `python3 auto_torrent.py manga archive-audit`.
  The current audit finds 520 approved rows across 516 unique hashes with
  cache-backed direct comic archives; 40 approved rows have unsupported trees
  and 49 lack a valid cached tree. No magnet/hash mismatches.
- Cached-only submit dry-run still reports zero eligible rows because all 516
  compliant approved hashes are already in the completion journal. Tag Sync
  eligibility remains zero.
- The operator-directed full production scan completed 780/780 in 11,290.51
  seconds; output:
  `/tmp/opencode/discovery-manga-production-full-archive-anilist-20261205`
  (log at the same path with `.log` appended). It produced 13,204 candidate
  rows and seven review-only selections. It skipped shared catalogue sync and
  made no TorBox calls.
- The scan was generated with title-filter version 2, before commits `e234f67`
  and `3deec44`. Its `Real` selection is a false positive; the single-word
  matcher is now stricter and scan option version 3 invalidates old checkpoints.
  Do not promote the old plan. The v3 revalidation was stopped at 30/780 below.
- All seven old selected rows were `english_likely` and `approved=review`.
  Their `.cbz`/`.cbr` evidence was validated against
  `cache/intelligence-torrent-files`; Tag Sync eligibility was zero.
- Full scan source health: AniList 693 `ok`, 87 `no_match`, zero errors;
  Nyaa 779 `ok`, one TLS-timeout `partial_error`; Prowlarr:Nyaa.si 712 `ok`,
  68 `error` rows (146 HTTP 400 query failures and one `KeyError: cache_hits`
  telemetry error); Prowlarr:Sukebei, Sukebei, and Tokyo Toshokan each 780 `ok`.
- The `KeyError` path and partial-error accounting were fixed and covered by
  tests in `e234f67`; the title filter was tightened and versioned in
  `3deec44`. The underlying Prowlarr HTTP 400s remain unexplained.
- A corrected title-filter-v3 revalidation was interrupted at operator request
  after 30/780 titles; isolated output:
  `/tmp/opencode/discovery-manga-production-full-titlefilter-v3-20261205`
  (log at the same path with `.log` appended). Checkpoint says
  `status=interrupted`, current title `Akira`, 30 completed; no process is
  running. The output has no completed report. Do not resume this full-list run.
  The operator requested future checks in 25–50-title batches.

### Anime

- A bounded 5-title smoke scan completed successfully.
- Current anime discovery output was regenerated using title-filter version 1.
- The scan completed 5/5 titles, rejected 248 unrelated candidates, retained
  375, and produced 5 selected review-only candidates.
- The full pre-test anime output is preserved at
  `/tmp/opencode/anime-discovery-before-relevance-test-20261205-085847-dee9b4`.
- AnimeTosho had DNS failures.
- Its DNS failure did not stop Discovery; other sources completed.
- No TorBox submission was performed from the anime plan.

### TorBox

- Read-only doctor passed Nyaa RSS, Prowlarr connectivity/indexer discovery,
  and TorBox authentication (plan `1`).
- `python3 auto_torrent.py manga submit --dry-run --mode cached-only --no-manage-queue`
  found zero eligible rows in the current legacy manifest; no requests were sent.
- Live queue test found no active managed downloads.
- No TorBox submission, tag change, queue control, or deletion occurred during
  this audit.

## Current recommended stopping point

**Production readiness: NO-GO for autonomous manga acquisition.** Do not
perform live TorBox mutation or promote the isolated production plan.
The completed full scan contains a title-relevance false positive and was
generated before the current title-filter fix; Prowlarr also had 68 HTTP-400
error rows. The shared plan remains empty and Tag Sync eligibility is zero.
The re-attested legacy manifest has a verified backup and all compliant hashes
are already complete. The version-3 full-list revalidation was stopped at
30/780 and is not a production result. Do not resume it. If more validation is
requested, use isolated 25–50-title batches and review each before continuing.
The 97-test suite passes, but that does not resolve the live relevance and
Prowlarr validation gaps. Review `AI_HANDOFF.md` and `KNOWN_ISSUES.md` before
further work.

## 2026-12-23 Stage 6 first slice: fail-closed torrent file trees

- `parse_bencode_torrent_files()` now rejects file lists larger than the
  configured inspection cap instead of silently truncating them.
- Multi-file entries must have valid path-segment lists. Empty, dot, dot-dot,
  slash-containing, backslash-containing, NUL-containing, and non-bytes
  segments are rejected. Invalid entries fail the entire inspection rather
  than being skipped.
- The file-count limit must be a positive integer; single-file torrent names
  are validated as one path segment too.
- Added regression tests for a valid bounded tree, over-limit tree, unsafe
  segments, and invalid limits.
- Validation: GitHub Actions result not yet checked after these commits. No
  local suite result is claimed. No runtime or live provider operations ran.

