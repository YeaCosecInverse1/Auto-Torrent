## 2026-12-25 — Compact verbose workflow progress and status output

- PR #5 (`95672019b945667534b8dd01c4dff98676122eb0`) replaces the Standard
  Batch per-title progress prints with the shared bounded progress reporter.
- TTY progress updates in place; redirected output emits at most three
  checkpoints. Added a concise resumed/searched/issues completion summary.
- Added workspace-relative and shortened path formatting, and compacted
  Discovery-submit, tag-sync, catalogue, command-echo, and queue-supervisor
  status messages without changing operational or safety behavior.
- Added regression tests for the Standard Batch progress path and compact
  path formatting.
- CI run #51745333999 passed shell syntax, compileall, and 238 offline tests
  on each Python version 3.10–3.13. No local/live TorBox actions performed.
- PR #5 was squash-merged to main as `000f67a`.
- Final main head `d023920d78eecea790fdd5055881293b30d52d51` passed GitHub
  Actions run #51745678193: all four Python versions, 238 offline tests each,
  `bash -n start.sh`, and compileall. Run: https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51745678193.
- Repository delivery is complete; the local checkout receives the change
  on its next `./start.sh` update. Device-specific terminal appearance still
  needs visual confirmation on the ProBook.

## 2026-12-25 — Improve terminal UX and expose Advanced Settings

- Merged PR #2 (`ec29cecd37a624e03d1f302134ef2034dfd21bec`) with a shared
  progress renderer, a polished terminal dashboard, and a reachable
  Advanced Settings section.
- Long-running TorBox tag inventory and catalogue cache progress now redraw
  one line on TTYs and emit no more than three checkpoints per reporter in
  copied/redirected output.
- Added terminal-only semantic colours for operational log labels while
  preserving plain redirected output and `NO_COLOR` behaviour.
- Redesigned the main menu with a small brand mark, restrained accents,
  clearer hierarchy, and a catalogue coverage progress indicator.
- Exposed health checks, runtime status, offline tests, syntax checks,
  archive audit, cache inspection, settings, and a command map under main
  menu option 4. Added a visible Discovery-to-catalogue sync action.
- Kept cache maintenance fail-safe: exact confirmation is required to clear
  only the Standard Batch cache; Discovery's hash-attested cache is retained.
- PR baseline CI passed 223 tests on Python 3.10–3.13. Main workflow run
  #164 passed the post-merge refinements with 229 tests per Python version.

## 2026-12-24 — Harden terminal UX and approval prompts

- Fixed prompt arrow placement and clarified the dashboard's fetch-state,
  acquisition catalogue, and stalled-history labels.
- Added exact-count confirmation before Lazy Mode bulk approval.
- Compressed Discovery resume output to interval progress bars and reduced
  redundant checkpoint writes.
- Corrected launcher PID expansion and restored session-end logging by
  retaining Bash while Python runs as a child.
- Added `bash -n start.sh` to CI. Run #110 passed all four Python versions,
  compileall, and 214 tests per version.
- No live TorBox or local-server operation occurred.

## 2026-12-24 — Terminal UI/UX redesign

- Replaced the flat dashboard menu with six main sections and nested submenus.
- Added a consistent adaptive terminal visual layer, Unicode/ASCII fallback,
  terminal-aware ANSI colour, shared arrow prompts, and aligned status values.
- Grouped settings into four operational areas without changing setting keys.
- Added progress bars to Manga fetch, Discovery, and Lazy Mode identity review.
- Updated the in-app workflow guide and README navigation references.
- Added regression tests for submenu routing, Title Knowledge Builder access,
  and grouped Settings.
- GitHub Actions run #107 passed 212 offline tests on Python 3.10–3.13 and
  compileall on all four versions. No live TorBox or local runtime actions.

# Chronological History

## 2026-12-23 — Audit source-list media-kind gaps (Stage 16)

- Audited explicit media hints across 782 source records. 372 rows
  contain a hint, 410 have no recognized hint, and 46 contain
  multiple hint categories (a subset of the 372).
- Documented the current gap between mixed-media source aliases and
  run-level Discovery media filters in `context/MEDIA_KIND_AUDIT.md`.
- No media classification or source-list edit was made. The media-kind
  sidecar is deferred; v1 uses explicit human review for unknown/mixed rows.


## 2026-12-23 — Preserve non-Latin titles in AniList similarity (Stage 15)

- Added a Unicode-aware NFKC/casefold normalizer for AniList title similarity.
  Empty normalized strings are ignored rather than receiving a false perfect
  match. The existing ASCII normalizer remains unchanged elsewhere.
- Added Japanese exact-match and unrelated-title regression tests.
- Bumped `title_filter_version` to 5 to invalidate old Discovery checkpoints.
- CI run #60 passed 190 offline tests on Python 3.10–3.13 and compileall on all
  four versions. No live AniList or TorBox operation was performed.


## 2026-12-23 — Preserve identity symbols in candidate title matching (Stage 14)

- Fixed a false-positive where a symbol-qualified candidate title could match
  a base work after punctuation-insensitive tokenization discarded a trailing
  Unicode symbol before a volume/chapter marker.
- The matcher now requires trailing Unicode symbols to agree. Added
  Jujutsu Kaisen ≡ and Gintama° regressions while retaining normal chapter
  marker matching.
- Bumped `title_filter_version` to 4 to invalidate old Discovery checkpoints.
- CI run #57 passed 188 offline tests on Python 3.10–3.13 and compileall on all
  four versions. No live provider, production scan, runtime DB, archive, or
  TorBox action was performed.


## 2026-12-23 — Offline manga catalogue identity audit (Stage 13)

- Audited all 782 non-comment source records without modifying the list.
- Found 781 normalized canonical keys, one duplicate canonical group, six
  cross-record alias collision groups, 27 rows with redundant
  same-row aliases, and 36 rows with edition/release markers.
- Documented exact lines, risks, and a conservative correction order in
  `context/CATALOGUE_IDENTITY_AUDIT.md`.
- No application code, provider/indexer request, production scan, runtime
  database, archive, or TorBox state was changed.

## 2026-12-23 — Quarantine ambiguous aliases and duplicate torrent claims (Stage 12)

- Added a shared normalized-key filter that blocks ambiguous aliases from
  Discovery, AniList, Wikidata title knowledge, and the legacy MangaPlugin
  without deleting or merging source records.
- Records with no unambiguous alias are retained for manual review and do not
  trigger automated search. Alternate aliases that do not collide remain
  usable.
- Bumped Discovery and Wikidata identity parser versions to 2 and the
  MangaPlugin scan parser version to 4 to invalidate old matching checkpoints.
- Discovery quarantines info-hashes associated with multiple source records
  from all affected automatic coverage plans, while retaining candidates and
  report evidence for manual review.
- Same-hash release-title variants are preserved. Conflicting title-only
  coverage claims are suppressed rather than merged; stronger file-list or
  structured metadata evidence is retained according to evidence priority.
- Added collision, no-safe-alias, cross-record hash, duplicate-title coverage,
  and unmarked chapter-range regression tests. CI run #52 passed 188 tests on
  Python 3.10–3.13 and compileall on all four. No live provider or TorBox
  operation was performed.

## 2026-12-23 — Quarantine ambiguous aliases and cross-title torrent hashes (Stage 12)

- Added a shared normalized-key filter that blocks ambiguous aliases from
  Discovery, AniList, Wikidata title knowledge, and the legacy MangaPlugin
  without deleting or merging source records.
- Records with no unambiguous alias are retained for manual review and do not
  trigger automated search.
- Bumped Discovery and Wikidata identity parser versions to 2 and the
  MangaPlugin scan parser version to 4 to invalidate old matching checkpoints.
- Discovery quarantines info-hashes associated with multiple source records
  from all affected automatic coverage plans, while retaining candidates and
  report evidence for manual review.
- Added collision, no-safe-alias, cross-record hash, and unmarked chapter-range
  regression tests. CI run #49 is pending; runs #46–48 caught malformed test
  fixture syntax before the suite ran. No live provider or TorBox operation
  was performed.

## 2026-12-23 — Deduplicate planner records by torrent hash (Stage 11)

- Collapsed eligible provider records sharing a normalized info-hash to one
  planner candidate, preferring stronger evidence rather than unioning
  potentially conflicting coverage claims.
- Added duplicate collapse count and warning to coverage reporting and CSV.
- Bumped ranking_version to 4 to invalidate stale saved plans.
- Added regression tests for duplicate selection and evidence precedence.
  CI run #44 passed 183 tests on Python 3.10–3.13; compilation passed on all.
- No live provider, production scan, runtime DB migration, archive extraction,
  or TorBox operation was performed.


## 2026-12-23 — Separate unverified file-list coverage (Stage 10)

- Preserved cache hash-attestation state for anime and manga. Manga continues
  to reject unverified cache entries.
- Provider file trees without a candidate-matching hash now contribute only
  unverified_file_list coverage; they cannot inflate strong coverage or
  verified completion. Coverage reports and CSV show their count separately.
- Added checkpoint invalidation with coverage_evidence_version=2.
- Added regression tests for mismatched provider hashes, cached trust-state
  preservation, and stale checkpoint invalidation. CI run #39 passed 181 tests
  on Python 3.10–3.13 and compilation on all four. No live provider, production
  scan, runtime DB migration, archive extraction, or TorBox action ran.


## 2026-12-23 — Require hash-bound manga file-tree attestation (Stage 9)

- Direct torrent metadata and verified cache records remain bound to the
  candidate info-hash. nekoBT detail file trees now require an explicit
  matching `info_hash` or `infoHash`; absent/mismatched values cannot satisfy
  manga archive policy.
- Added `file_tree_hash_verified` to candidate, selected-plan, and manifest
  reports. Unbound provider file lists remain visible but cannot enter manga
  selected plans.
- Bumped `manga_archive_filter_version` to 2 so old manga checkpoints cannot
  reuse potentially unbound file-tree attestations; old state is backed up.
- Added regression tests for matching/mismatched provider hashes and stale
  checkpoint invalidation. CI run #30 passed 178 tests on Python 3.10–3.13
  and compilation on all four. No live provider, production scan, runtime DB
  migration, archive extraction, or TorBox action ran.


- Direct torrent metadata and verified cache records remain bound to the
  candidate info-hash. nekoBT detail file trees now require an explicit
  matching `info_hash` or `infoHash`; absent/mismatched values cannot satisfy
  manga archive policy.
- Added `file_tree_hash_verified` to candidate, selected-plan, and manifest
  reports. Unbound provider file lists remain visible but cannot enter manga
  selected plans.
- Added regression tests for mismatched and matching provider hashes. CI run
  #27 passed 177 tests on Python 3.10–3.13 and compilation on all four.
  No live provider, production scan, runtime DB migration, archive extraction,
  or TorBox action ran.


## 2026-12-23 — Export file-composition evidence into review reports (Stage 8)

- Added file-tree inspection and composition fields to candidate, selected-plan,
  and manifest CSV reports, including supported/unsupported manga formats,
  non-manga files, sidecars, unknown files, and mixed-content status.
- Selected mixed-content packages now carry an explicit manual-review reason.
  This is a warning only; selected rows remain review-only and ranking/approval
  semantics are unchanged.
- Correctly named the unsupported-format metric while retaining the old key
  as a compatibility alias for saved scan state.
- GitHub Actions run #18 passed: 175 tests on Python 3.10–3.13 and compilation
  on all four versions. No live provider, production scan, runtime DB migration,
  archive extraction, or TorBox action ran.

## 2026-12-23 — Add torrent file-composition metrics (Stage 7)

- Added total-file, direct CBZ/CBR, unsupported-format, non-manga, sidecar,
  other-file, and mixed-content summary evidence.
- Added offline regression coverage. No ranking or archive acceptance policy
  change was made in this stage.

## 2026-12-23 — Harden torrent file-tree parsing (Stage 6)

- Rejects oversized file trees rather than silently truncating them.
- Rejects malformed file entries, missing/invalid paths, unsafe path segments,
  and non-positive inspection limits.
- Added offline regression tests. No archive extraction or execution occurs.


## 2026-12-23 — Add conservative anime and manga release parsers

- Added a shared Unicode-aware tokenizer and separate offline anime/manga
  parsers for explicit episode, volume, and chapter markers plus release
  metadata. Bare numbers remain ambiguous; group/title output is not treated
  as canonical identity or trust evidence.
- Routed the existing `coverage_from_text()` API through the new parser,
  retaining its legacy coverage units and semantics. Added offline fixtures
  for ranges, seasons, specials, batches, editions, technical/language tags,
  and ambiguous numerals.
- Targeted intelligence tests: 64 passed; full offline suite: 171 passed.
  Compilation, diff checks, and a local changed-file secret-pattern scan
  passed. No live provider, Discovery, or TorBox action ran.
- Next: Stage 6 torrent file-tree intelligence.

## 2026-12-23 — Add source-scoped progress and adaptation claims

- Added typed progress claims for publication/translation/airing status,
  quantities, and dates; explicit scopes keep original-language, official and
  fan translation, torrent-observed, and locally verified values separate.
- Added structured adaptation mapping claims with source/target work IDs,
  chapter/volume/episode ranges, explicit unknown mapping state, and canon
  status. No mapping is generated from title similarity.
- Schema version 7 adds review fields to existing knowledge claims, preserving
  all v6 data as pending. The query API reports provider fetch outcomes and
  claims without aggregation; review does not change evidence.
- Current providers do not yet populate these claim types. AniList was not
  bulk-queried or copied; no live provider or runtime database operation ran.
- Full offline suite: 160 passed; compilation and `git diff --check` passed.
- Next: Stage 5 offline anime and manga release parsers.

## 2026-12-23 — Add sourced relationship graph

- Added schema-version-6 `knowledge_relationships`, retaining provider source
  claim/property IDs, normalized relation, directed QID endpoints, provenance,
  evidence state, confidence, and review state.
- The additive migration projects eligible Stage 2 Wikidata claims once;
  later claims project transactionally. Seven explicit properties are mapped,
  and source relation IDs are preserved alongside local types.
- Added bounded, cycle-safe traversal from a catalogue record's provider-ID
  candidates. It exposes ambiguous catalogue matches without merging them,
  returns evidence/review state, and excludes rejected edges.
- Added a review API and offline tests for cycles, ambiguity, direction,
  schema upgrade, rejection, and traversal limits. Candidate evidence states
  are retained, and traversal reports omitted edges at the depth boundary.
  Final full suite: 152 passed; compilation, diff checks, and changed-file
  common-secret-pattern scan passed. No live provider request or runtime DB
  migration occurred.
- Next: Stage 4 source-specific progress and adaptation intelligence.

## 2026-12-23 — Add first provider evidence path

- Added shared provider contracts and a Wikidata adapter for bounded paginated
  title search and QID lookup. Search facts and candidate IDs remain
  `UNVERIFIED`; malformed provider responses are classified explicitly.
- Bumped the additive SQLite catalogue schema to version 5 and added source
  policies, fetch outcomes, and sourced claims. `title-knowledge` now syncs
  identity records and persists `ok`, `no_match`, and sanitized `error`
  observations without deleting earlier claims.
- Wired the existing CLI to the catalogue database; AniList remains
  per-title-only and is not bulk-harvested. Updated README, evidence register,
  and Stage 0 audit with scope and limitations.
- Full offline suite: 148 passed; compilation and diff checks passed. No live
  provider request, runtime DB migration, Discovery scan, or TorBox action.
- Stage 2 implementation and handoff updates were committed and pushed on
  `main`.
- Next: Stage 3 sourced relationship records and bounded cycle-safe traversal.

## 2026-12-23 — Preserve catalogue identities and flag alias collisions

- Reconciled the old parser: alias-based merging returned 779 entries from the
  782-row source; the 781 normalized canonical-title count was not a record
  count.
- Stage 1 now parses each source row independently, assigns deterministic
  UUID5 record IDs, and marks shared normalized aliases for review rather than
  merging distinct records. The 21st Century Boys sequel and the repeated
  Wake up, Sleeping Beauty rows remain separate.
- Added schema-version-4 identity tables and an idempotent additive catalogue
  sync. Changed source rows retain their prior identity as inactive; empty
  sources cannot deactivate existing records. Isolated scans do not update the
  shared identity database.
- Updated legacy manga and Discovery state to use record IDs; Wikidata
  title-knowledge checkpoints preserve duplicate records and ambiguity keys.
- The regenerated CSV inventories all 782 records in source order. The
  authoritative list itself and runtime state were not changed.
- Full offline suite: 138 passed; compilation and diff checks passed. No live
  provider request, Discovery scan, or TorBox operation occurred.
- Stage 1 code and handoff updates were committed and pushed to `origin/main`.

## 2026-12-23 — Stage 0 knowledge-intelligence audit

- Audited the current shallow `main` checkout and documented architecture,
  integration points, provider policy constraints, catalogue findings,
  additive migration proposal, and the staged implementation sequence in
  `KNOWLEDGE_INTELLIGENCE_AUDIT.md`.
- Generated `CATALOGUE_AUDIT.csv`, accounting for all 782 non-comment source
  records in source order without changing `lists/manga/list.md`.
- Found a 780-versus-781 parser/normalization count discrepancy, one duplicate
  canonical-title group, six shared normalized-label collisions, 10 records
  with repeated normalized aliases, and 165 one-token ambiguity candidates.
  All are review items; no records or aliases were merged or removed.
- Documentation and generated audit data only; no application tests rerun,
  no runtime state read, no external scan/API call, and no TorBox operation.
- Next: reconcile the production parser count and inspect the SQLite schema
  before Stage 1; do not begin provider harvesting.

## 2026-12-23 — Harden audit findings and remove root archives

- Tightened title-prefix matching and added regressions for the reported
  unrelated-title cases, while retaining explicit volume, chapter, episode,
  and quality release boundaries.
- Submission transport failures now persist an unknown outcome and stop later
  retries; invalid progress journals fail closed.
- Discovery response-cache magnets are reduced to info-hash-only links,
  including a migration that scrubs existing cache rows and discards malformed
  rows.
- Removed the two root archive files from the current branch without opening
  them. Git history was not rewritten; possible credentials still need
  provider-side rotation, and the earlier live batch still needs account/journal
  reconciliation before retry.
- 130 offline tests passed; compilation and diff checks passed. No live TorBox
  action or Discovery scan was performed.

## 2026-12-23 — Require per-release identity review in Lazy Mode

- The user-provided full-run excerpt showed wrong-title selections and a
  partially completed live TorBox run ending in a request timeout; exact
  account effects could not be established from the excerpt.
- Fixed the Lazy Mode approval boundary: every selected requested-title/release
  pair now requires a separate affirmative decision, defaulting to no. Only
  approved rows are written to a fingerprinted reviewed plan; the Discovery
  selected plan is preserved and the existing dry-run/final-confirmation steps
  remain.
- Added support for materializing submissions from that reviewed plan and
  regression coverage for accepted/rejected identities and the no-approval
  stop path. Updated README and continuity notes.
- Full offline suite: 126 passed; Python compilation and diff checks passed.
  Test TorBox calls used fake clients. No live TorBox action or Discovery scan
  was performed in this checkout.
- The pasted run's runtime files are unavailable here. Do not retry/resume or
  claim reconciliation until its progress journal and TorBox account state are
  inspected.

## 2026-12-22 — Add resumable CC0 title knowledge builder

- Added `title-knowledge` to create a sourced title/alias and related-work
  reference from Wikidata's CC0 structured data, with exact match candidates
  kept explicitly unverified.
- Its no-argument input defaults directly to `lists/manga/list.md`, confirmed
  to contain 780 unique title entries.
- Uses 10-title requests by default, a six-second pause, atomic checkpoints,
  list-hash validation, and resumable partial batches. AniList mass collection
  is intentionally avoided due to its API terms.
- 124 offline tests passed; compilation, CLI help, diff checks, and common
  secret-pattern scan passed.
- The runtime could not resolve `query.wikidata.org` in this environment. No
  external title facts were fetched, no 780-title reference was generated, and
  no Discovery or TorBox workflow was run.
- Code and handoff commit: `6ae71de`
  (`feat(intelligence): build sourced title knowledge reference`).
- Follow-up defaults the no-argument build explicitly to production `list.md`;
  commit: `95bb51e` (`fix(intelligence): target production title list by default`).

## 2026-12-22 — Bound Discovery status and manga coverage evidence

- Added AniList lifecycle explanations for confident metadata matches and
  separated series status from torrent coverage in reports.
- Prevented suggested-only AniList matches from being written as confirmed
  status in `coverage.csv` or `REPORT.md`.
- Updated manga chapter parsing to recognize `d`-prefixed four-digit chapters
  and avoid treating fractional or special `x`/`y`/`z` notation as regular
  sequential chapter coverage.
- Bumped `ranking_version` to 3 so saved scan results are not silently reused
  after parser semantics change.
- Added `INTELLIGENCE_KNOWLEDGE.md` with authoritative/community source links,
  applied evidence boundaries, and known gaps. This is a bounded evidence
  register, not exhaustive internet scraping or a learned model.
- Full offline suite: 119 tests passed; compilation, launcher help, and
  `git diff --check` passed. No live TorBox operation or external scan ran.
- Code and handoff commit: `3177b0f`
  (`feat(intelligence): interpret manga release evidence`).

## 2026-12-22 — Add Discovery Lazy Mode

- Made dashboard menu option 1 preview and then submit the eligible selected
  manga Discovery plan after explicit confirmation; moved Fresh Batch Wizard to
  option 14.
- Lazy Mode approves only eligible selected-plan rows with hash-verified direct
  CBZ/CBR evidence, includes English-likely rows only with an explicit warning,
  submits cached first and queues uncached items sequentially, and tags in a
  concurrent worker.
- Added regression coverage for preview/cancel behavior, cached-first ordering,
  sequential uncached API calls, concurrent tagging, and persisted tag status.
- No live TorBox action was performed.
- Follow-up change makes menu 1 run Discovery and ranking itself, then uses the
  configured uncached-per-cooldown limit and queue settings for all selected
  rows. Optional supplementary sources are enabled by default; unknown-language
  suggestions are included in ranking and remain labeled unverified. Incomplete
  rate-limited waves are reported for resume. No need to run menu 10 first.

## 2026-12-22 — Security, queue, and Discovery audit

- Constrained downloaded torrent URLs to HTTP(S) hosts resolving to public
  addresses and revalidated redirect destinations; legacy Nyaa redirects are
  rejected before following when they leave the source origin.
- Verified bencoded torrent info-dictionary hashes against candidate hashes.
  Added a cache verification marker; unmarked historic cache entries now fail
  closed for manga archive attestation.
- Bound TorBox check-cached file lists to their exact requested/returned
  hashes, including the single-item fallback path.
- Restricted managed queue scope to approved manifest rows, known submitted
  hashes, and supervisor-evicted hashes.
- Added the explicit `--allow-english-likely` discovery-submission override;
  records remain labeled likely and cannot trigger automatic manga tagging.
- Added transparent `score_evidence` factors to candidate and selected-plan
  CSVs, including verified direct CBZ/CBR packaging.
- Fixed the stale hard-coded plan fingerprint in a regression test.
- Added `SECURITY-REVIEW.md`; documented residual DNS rebinding and historical
  source availability issues.
- Offline suite: 107 tests passed; compilation and diff checks passed. No live
  TorBox actions or external scan were run.
- Code and findings commit: `ea2790e`
  (`fix(security): validate torrent identities and queue scope`).

## 2026-12-05 — Dashboard discovery visibility

- Identified confusing warning about missing:
  `database/discovery/manga/selected_plan.csv`.
- Added discovery-plan readiness to the dashboard.
- Added Discovery Intelligence directly inside the TorBox Submitter menu.
- Live submission now offers to run Discovery when the manga plan is missing.
- Commit: `895d619`
  `feat(dashboard): expose discovery workflow from submitter`

## 2026-12-05 — Dashboard presentation

- Added responsive terminal-width detection and wrapping.
- Added structured Workflow, System, and Discovery & Catalogue sections.
- Added restrained ANSI colors, disabled for redirected output or `NO_COLOR`.
- Kept output ASCII-safe.
- Commit: `3294c1f`
  `feat(dashboard): add responsive terminal presentation`

## 2026-12-05 — Media filtering and explicit lists

- Added media-category enforcement for Nyaa and Tokyo Toshokan.
- Added Prowlarr manga/anime category restrictions.
- Added candidate filtering for audio/music, audiovisual, print, and conflicting
  categories.
- Added explicit discovery-list selection in the dashboard.
- Added filtered counts to source health data.
- Invalidated older discovery checkpoints using a media-filter version.
- Added regression tests and documentation.
- Commit: `b81828f`
  `fix(discovery): enforce media categories and explicit scan lists`

## 2026-12-05 — Production default list

- Changed normal manga defaults from `manga-clean.txt` to `list.md`.
- The runtime settings file is ignored but was updated locally.
- Smoke tests continue to use explicit temporary/cleaned lists.
- Commit: `ee7e714`
  `fix(config): make list.md the production manga default`

## 2026-12-05 — Tokyo and interruption fixes

- Corrected Tokyo Toshokan web-search parameter from `cat` to `type`.
- Preserved actual Tokyo category IDs.
- Fixed parsing of generic `category_0` rows whose real category is in
  `/?cat=<id>` links.
- Added graceful interruption status: `interrupted`, not stale `running`.
- Added regression coverage.
- Commit: `d546bac`
  `fix(discovery): correct Tokyo filtering and interruption state`

## 2026-12-05 — Tokyo category-link parser

- Confirmed with a bounded 5-title manga smoke test that Tokyo returns
  generic row classes with category links.
- Updated parser to use the link category.
- Five-title forced-refresh smoke test completed successfully.
- Commit: `7d82ebb`
  `fix(discovery): read Tokyo category from result links`

## Live validation sequence

- Doctor: Nyaa, Prowlarr, and TorBox passed.
- Live submitter: completed with zero eligible submissions.
- Live Queue Supervisor: completed with an empty queue and no mutations.
- Empty-plan live Tag Sync guard: refused to tag or untag anything.
- Manga smoke: 5/5 completed; no TorBox changes.
- Anime smoke: 5/5 completed; no TorBox changes.

## 2026-12-05 — Early title/alias relevance filtering

- Investigated unrelated anime candidates in the saved smoke-test pool.
- Added a conservative title/alias gate before nekoBT enrichment, file-tree
  inspection, and coverage planning. Confident AniList titles/synonyms are
  included, while exact-AniList-ID SeaDex references remain eligible.
- Added unique per-source rejection counts and preserved merged source
  attribution so those counts remain accurate.
- Bumped the scan option fingerprint so old checkpoints are not reused.
- Added regression coverage for alias/native-script matching, unrelated-title
  rejection, SeaDex preservation, inspection ordering, reports, and source
  attribution.
- Automated suite: 66 tests passed; no new network scan or TorBox action run.
- Commit: `7c458ef`
  `fix(discovery): reject unrelated title candidates early`

## 2026-12-05 — Bounded live relevance validation

- Backed up all 10 existing anime discovery files to:
  `/tmp/opencode/anime-discovery-before-relevance-test-20261205-085847-dee9b4`.
- Confirmed no Discovery process was running before starting.
- Ran:
  `./start.sh discover anime /tmp/opencode/anime-smoke-list.txt --refresh --no-sukebei`
- Result: 5/5 titles completed in 159.4 seconds; the title gate rejected 248
  unique unrelated candidates before inspection/planning, leaving 375 candidates.
- The plan still contains 5 entries, one per requested title; all manifest rows
  remain `approved=review`.
- AnimeTosho continued to fail DNS lookup; other sources completed.
- The command confirmed nothing was submitted to TorBox. No TorBox state was
  changed.

## 2026-12-05 — Isolated output and production-list prefix test

- Added `discover --output-dir` for isolated reports and resumable checkpoints.
  The standard `database/discovery/<media>/` path remains the default; isolated
  manga runs do not sync the shared catalogue.
- Added CLI and workflow tests for custom output paths and catalogue isolation.
- Full automated suite: 68 tests passed.
- `lists/manga/list.md` has 782 non-comment rows and parses to 780 unique
  entries. To respect the previous 20–25-title run limit, generated a temporary
  list from the first 25 entries
  and ran:
  `./start.sh discover manga /tmp/opencode/manga-production-prefix25-2190370f.txt --refresh --output-dir /tmp/opencode/discovery-manga-production-prefix25-2190370f`
- Result: 25/25 completed in 275.7 seconds; 311 candidates across 20 titles;
  one review-only selected row (`7 Seeds`); five titles had no candidates.
  Three AniList metadata requests returned HTTP 404; other source searches
  continued.
- No TorBox action or shared catalogue update occurred.
- Remaining production-list entries were not scanned pending confirmation to
  exceed the earlier run limit.

## 2026-12-05 — Reusable 50-title manga test list and validation

- Sampled 50 unique title/alias groups from the production list using Python
  seed `20261205`; committed as `lists/manga/test-list.md`.
- Commit: `2b880ac`
  `test(discovery): add reproducible 50-title manga sample`
- First isolated scan completed 50/50 in 936.7 seconds with 1,053 candidates
  and four review-only plan rows. It exposed false relevance matches for the
  ambiguous one-word title `Stalker` via an AniList synonym.
- Tightened matching so a single-word alias cannot alone admit a candidate
  when a more specific compound input alias exists. Bumped title-filter
  checkpoint version; regression tests cover the ambiguity.
- Commit: `9e7003b`
  `fix(discovery): disambiguate broad single-word aliases`
- Full automated suite: 68 tests passed.
- Preserved the first run at:
  `/tmp/opencode/discovery-manga-test-list-before-alias-fix-20261205-095712-ae1895`.
- Reran the same 50-title list with `--refresh` and isolated output. Result:
  50/50 in 863.0 seconds, 925 candidates, four selected rows, all
  `approved=review`. `Stalker` had zero candidates; 31 ambiguous candidates
  were rejected before inspection.
- Six AniList source-health rows reported HTTP 404 errors; other discovery
  sources continued. Nothing was submitted to TorBox or written to the shared
  manga catalogue.
- Final isolated reports:
  `/tmp/opencode/discovery-manga-test-list-20261205`

## 2026-12-05 — Require standard manga comic archives

- Applied the user's preference for standard `.cbr` / `.cbz` comic files
  (interpreted `.cdz` as `.cbz`).
- Discovery and legacy manga export now require an inspected torrent file list
  with direct `.cbr` or `.cbz` files. Generic `.zip`, `.rar`, `.7z`, PDFs,
  mixed unsupported formats, and uninspected/unknown packaging are excluded;
  archives are never extracted.
- Added an archive-policy reason to reports/candidates and bumped the manga
  checkpoint option version so stale pre-policy plans cannot be resumed.
- Added unit, Discovery workflow, and legacy export regression tests.
- Full automated suite: 74 tests passed; py_compile and `git diff --check`
  passed. No new live scan or TorBox action was run.
- The earlier 50-title scan output is stale for this policy. Use
  `lists/manga/test-list.md` and isolated `--refresh --output-dir` output for
  the next packaging validation.
- Commit: `43835db`
  `feat(manga): require direct CBR and CBZ archives`

## 2026-12-05 — Verify comic packaging at TorBox boundaries

- Hardened Discovery submission, pending-submit eligibility, and Tag Sync:
  archive attestations must match the local inspected torrent file tree for
  the same info-hash; submission magnets must resolve to that exact hash.
- Added regression tests for forged CSV evidence, legacy export evidence, and
  cache-backed plan selection.
- Full suite: 86 tests passed. `py_compile` and `git diff --check` passed.
- Commit `c7ac19a` (`fix(safety): verify comic archives before TorBox actions`)
  was pushed to `origin/main`.
- Fresh bounded isolated scan of `lists/manga/test-list.md`: 50/50 in 726.2
  seconds, 925 candidates, two review-only One Piece rows. Both were
  `english_likely` and their local cached file trees contained only direct
  `.cbz` files. Tag Sync eligibility was zero.
- `Stalker` had no selected candidates; 31 ambiguous results were filtered.
  Six AniList requests returned HTTP 404. Other applicable sources completed.
- Read-only doctor and cached-only submit dry-run passed their safety checks.
  The dry-run found zero eligible rows in the existing legacy manifest.
- No production-list scan, TorBox submission, tag/queue mutation, or deletion
  occurred. Isolated scan output:
  `/tmp/opencode/discovery-manga-test-list-archive-20261205-rerun`

## 2026-12-05 — Add safe legacy manifest archive audit

- Read-only audit of the ignored production manifest found 520 of 609 approved
  rows (516 unique hashes) with cached direct `.cbr`/`.cbz` trees; 40 approved
  rows had unsupported packaging and 49 lacked valid cached trees.
- Added `manga archive-audit`, read-only by default. Explicit `--apply` writes
  only the archive evidence columns, preserves existing decisions, creates a
  non-overwriting backup, checks for concurrent edits, and performs no TorBox
  calls.
- Tested dry-run immutability, evidence classification, approval preservation,
  backup refusal, idempotency, and CLI behavior.
- Full suite: 90 tests passed; `py_compile` and `git diff --check` passed.
- The production archive-audit remained read-only; no local runtime manifest
  update or TorBox action was performed.
- Commit `b8264cf` (`feat(manga): audit legacy archive attestations`) pushed
  to `origin/main`.

## 2026-12-05 — Correct AniList query-attempt telemetry

- Reviewed the six AniList HTTP 404 errors from the bounded manga scan.
- Found `source_health.csv` reported `queries=0` for entries where every
  request failed because attempts were counted only after successful responses.
- Updated metadata resolution to count each attempted alias before the request,
  while keeping all-failed requests as `error` and mixed outcomes as
  `partial_error`.
- Added regression tests for all-failed and partial-error cases.
- Full suite: 92 tests passed; `py_compile` and `git diff --check` passed.
- No follow-up live scan was run; the HTTP 404s remain an external availability
  issue. No TorBox or runtime manifest mutation occurred.
- Commit `d2ba2c6` (`fix(discovery): count failed AniList attempts`) pushed to
  `origin/main`.

## 2026-12-05 — Treat AniList GraphQL no-match as no-match

- A targeted read-only probe for `Aoi Bungaku` returned HTTP 404 with AniList's
  GraphQL `Not Found.` error and `data.Media=null`, indicating a normal
  no-match rather than an endpoint outage.
- AniList requests now permit reading a bounded 404 response body and treat
  only that exact GraphQL shape as no-match. Other/malformed 404 responses
  remain errors; other sources retain normal HTTP 404 error handling.
- Added tests for the expected no-match body, unexpected AniList 404 payloads,
  and unchanged 404 handling for other sources.
- Full suite: 95 tests passed; `py_compile` and `git diff --check` passed.
- The old 50-title scan's error bodies were not retained, so it was not
  possible to classify all six recorded AniList 404s retrospectively. No full
  scan was repeated; no TorBox or runtime manifest mutation occurred.
- Commit `e4fcca9` (`fix(discovery): handle AniList no-match responses`) pushed
  to `origin/main`.
- Follow-up isolated 50-title run completed 50/50 in 1025.3 seconds with 909
  candidate rows and the same two review-only One Piece hashes, each backed by
  cached direct `.cbz` trees. AniList reported six `no_match` results (63
  queries, zero errors). Prowlarr:Nyaa.si had one partial-error row with two
  timeouts; the other sources completed. Output:
  `/tmp/opencode/discovery-manga-test-list-anilist-no-match-20261205`.
- No shared catalogue sync, production-list scan, or TorBox action occurred.

## 2026-12-05 — Re-attest legacy manifest and start production scan

- At the operator's direction, ran
  `python3 auto_torrent.py manga archive-audit --apply`.
- Archive evidence was written from local inspected file trees. All 762 rows'
  original column values, approvals, and review reasons were compared with the
  created backup and verified unchanged:
  `database/manga/manifest.csv.pre-archive-attestation.bak`.
- 520 approved rows across 516 unique hashes pass archive policy; 40 approved
  rows have unsupported trees and 49 lack valid cached trees. The cached-only
  submission dry-run reports zero eligible rows because all compliant hashes
  are already completed. No TorBox calls or mutations occurred.
- Started the full manga production list with `--refresh` and isolated output:
  `/tmp/opencode/discovery-manga-production-full-archive-anilist-20261205`.
  At launch the scan was in progress; it later completed as recorded in the
  subsequent entry. It did not sync the shared catalogue or submit to TorBox.
- Expanded the zero-context continuation instructions in `AI_HANDOFF.md` with
  the exact process check, log-follow command, output files, archive validation
  requirements, and no-duplicate/no-live-mutation boundaries. No scan or
  runtime state was changed by this documentation update.
- Added root `AGENTS.md` as an automatic fresh-session entry point requiring
  those handoff reads, runtime-state checks, scan de-duplication, safety
  boundaries, and regular committed handoff updates.

## 2026-12-05 — Full production scan completed; follow-up fixes pushed

- Full isolated scan of `lists/manga/list.md` completed 780/780 in 11,290.51
  seconds, with 13,204 candidate rows, seven selected review rows, and
  43/15,357 reported known coverage units. Output:
  `/tmp/opencode/discovery-manga-production-full-archive-anilist-20261205`.
- AniList: 693 `ok`, 87 `no_match`, zero errors. Nyaa: 779 `ok`, one TLS
  timeout. Prowlarr:Nyaa.si: 712 `ok`, 68 error rows with 146 HTTP 400 query
  errors and one `KeyError: cache_hits`; other configured search sources
  completed all 780 checks.
- All seven selected rows were review-only and `english_likely`; their direct
  `.cbz`/`.cbr` evidence was cache-verified in
  `cache/intelligence-torrent-files`. Tag Sync eligibility was zero.
- The old title-filter-v2 plan selected an unrelated adult release for *Real*
  due to an incidental common-word match. Commit `e234f67` adds a single-word
  prefix-match rule and fixes Prowlarr error telemetry/status handling, with
  regressions. Commit `3deec44` advances the filter version to 3 so prior
  checkpoints cannot be silently reused.
- Full test suite after fixes: 97 passed; compilation and diff checks passed.
  The full production scan has not been rerun under version 3; its old plan
  remains audit-only and must not be promoted.
- No shared catalogue sync, TorBox submission, tag mutation, queue control, or
  deletion occurred.
- Because the full audit was requested before these safety fixes, started one
  corrected full-list revalidation under title-filter v3 in a new isolated
  output: `/tmp/opencode/discovery-manga-production-full-titlefilter-v3-20261205`.
  At the operator's request, stopped it after 30/780 titles. The saved
  checkpoint says interrupted/current title `Akira`; no process remains active
  and no completed report was generated. No shared catalogue sync or TorBox
  contact occurred. The operator directed that any future scan work use
  25–50-title batches; do not resume this full-list run.

## 2026-12-23 — Fail closed on incomplete torrent file trees

- Hardened the bencode file-tree parser so it rejects trees exceeding the
  configured file-count limit instead of silently truncating them.
- Rejects malformed multi-file entries and unsafe path segments, including
  empty, dot, dot-dot, separator-containing, NUL-containing, and non-bytes
  segments. Validates the file-count limit and single-file names.
- Added regression tests for bounded valid trees and all new refusal cases.
- GitHub Actions validation is pending; no local test result is claimed.
- No archive contents were extracted and no live provider/runtime operations
  were performed.

## 2026-12-24 — Bound Queue Supervisor drain and Phase 3 recovery

- Diagnosed the supplied log: all submit waves completed; the process remained
  in the parallel Queue Supervisor draining active/queued torrents and then
  Phase 3 recovery. Very slow releases were evicted into slow.md, then the
  old Phase 3 implementation could re-add them uncached.
- Phase 3 now checks TorBox cache only. Uncached and repeated-error cases are
  deferred in slow.md instead of being re-submitted without speed controls.
- Added a 15-minute default watchdog for managed unknown-size Checking items
  at 0 B/s with no progress. The magnet/state are saved to stalled.md before
  deletion is attempted. Known-size Checking remains protected.
- Added a five-minute default exit when all TorBox active slots are occupied
  only by out-of-scope downloads while managed work remains queued. Out-of-
  scope torrents are never changed in managed scope.
- Added dashboard/CLI/settings wiring and offline regression cases using a
  fake clock and mocked TorBox client.
- GitHub Actions run #87 passed on commit
  5c91663e321956d77182211607b1422e6a7f9874: Python 3.10–3.13 compileall
  passed and 198 offline tests passed per version. No local test execution,
  live TorBox calls, queue control, deletion, reannounce, submission, or tag
  mutation was performed.


## 2026-12-24 — Preserve progressing downloads and tighten stall eviction

- Fixed the Checking watchdog counter initialization ordering and included its
  diagnostics/eviction count in the queue summary.
- Normalized TorBox download-state labels before matching Checking/protected
  states.
- Positive-speed Long-ETA downloads are no longer deleted to enforce the
  preferred Long-ETA slot count or ETA warning threshold. The Long-ETA timeout
  now logs a retention warning; the download keeps its slot and progress.
- Normal zero-speed stall deletion now requires a successful TorBox tracker
  reannounce followed by another full poll without progress. Failed
  reannounce attempts retain the torrent and are retried.
- The queue's Phase 3 and all-drained decisions now count all in-scope active
  slots, including protected Checking items.
- Added regression cases for slow-but-progressing retention, protected active
  downloads, failed reannounce retention, and successful reannounce followed
  by a no-progress poll.
- CI run #88 failed because one new test expected a summary key that had not
  yet been exposed. The queue now returns in_scope_active_slots and the test
  checks it. The latest full four-version matrix remains pending.
- No live TorBox submission, delete, reannounce, queue control, tag mutation,
  or local runtime operation occurred.


## 2026-12-24 — Queue preservation matrix passed

- GitHub Actions run #94 passed on final dashboard/documentation head
  `f79b0c9b9f323f4e2b3e19c6af75c950f41e7f32`: Python 3.10, 3.11, 3.12,
  and 3.13 each passed `compileall` and all 202 offline tests (808 test
  executions total). Run URL:
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51528151680.
  This validates offline code/tests, not the user's live TorBox account or
  local runtime.
- Verified dashboard/settings wording and README safety guidance on the same
  tested revision.
- No live TorBox API calls or local runtime operations were performed.
