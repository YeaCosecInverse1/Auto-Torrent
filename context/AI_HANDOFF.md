## Latest compact workflow progress fix — 2026-12-25

- PR #5, `fix/compact-workflow-progress`, was squash-merged into `main`
  as `000f67aec9d117c767bd80d6ac84d259b09ed30f`.
- Fixed the missed Standard Batch path in `modules/manga.py`: resumed and
  searched titles now update the shared `ProgressDisplay` instead of writing
  one permanent progress line per title. TTY output stays on one line;
  redirected/captured output emits at most three progress checkpoints for
  this batch. Completion reports total, resumed, searched, and issue counts.
- Added `compact_path()` for workspace-relative/short external paths. Also
  shortened workflow command echoes, Discovery/tag-sync summaries, catalogue
  snapshot messages, submit-plan refusal/status output, and queue-supervisor
  lifecycle messages. Warnings/errors remain visible; report files and
  underlying workflow behavior are unchanged.
- Regression coverage checks Standard Batch uses the bounded reporter and
  compact path formatting.
- PR workflow run #51745333999 passed on all four Python versions
  (3.10–3.13): shell syntax, compileall, and 238 offline tests per version
  (952 test executions total). Run:
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51745333999.
- Final post-merge verification: Actions run #51745678193 on current main
  head `d023920d78eecea790fdd5055881293b30d52d51` passed all four Python jobs.
  Each passed `bash -n start.sh`, compileall, and all 238 offline tests
  (952 test executions total). Run: https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51745678193.
- No local Kubuntu terminal inspection, production scan, TorBox request,
  submission, tag mutation, queue action, or runtime-data cleanup occurred.
- Repository delivery is complete: PR #5 is merged and the exact main head is
  green. Local rollout still requires updating the ProBook checkout via
  `./start.sh` and accepting its normal update prompt. Verify the TTY display
  on that machine; no fresh production scan is needed for this UI check.

## Latest terminal UX / Advanced Settings update — 2026-12-25

- Merged PR #2, "Improve terminal UX and expose Advanced Settings".
- Main implementation includes a shared `ProgressDisplay` in
  `modules/terminal_ui.py`: interactive TTY progress refreshes in place;
  redirected/captured output emits at most three checkpoint lines per
  progress display. The display adapts its width and falls back to ASCII.
- The shared reporter is wired into TorBox account/tag inventory progress and
  the Discovery catalogue shared-cache refresh. This cap applies to those
  progress reporters, not every detailed event emitted by every workflow.
- Interactive CLI sessions use semantic log-tag colours. Redirected output,
  `TERM=dumb`, and `NO_COLOR` remain uncoloured.
- The dashboard has a branded header, restrained cyan accents, separate
  menu labels/descriptions, readable status hierarchy, and a Discovery
  coverage indicator. Main menu option 4 is **Advanced Settings**, exposing
  health checks, runtime status, offline tests, syntax checks, archive audit,
  cache inspection/maintenance, runtime settings, and the CLI command map.
- Library & Catalogue includes an explicit Discovery-to-catalogue sync.
  Standard Batch cache cleanup requires typing an exact `CLEAR <count>`
  phrase. The Discovery hash-attested archive cache is never cleared there.
- README navigation and terminal behaviour documentation were updated.
- PR CI run #146 on the pre-merge head passed `bash -n start.sh`,
  compileall, and 223 offline tests on Python 3.10–3.13. Subsequent post-merge
  refinements added semantic log-colour and narrow-terminal tests. Latest
  main verification is workflow run #164 for commit
  `b0ccfc8ec23b63dacf9abbfc63c14db0dc0c0e3b`; it passed on all four Python
  versions, with 229 offline tests per version, shell syntax, and compileall.
- No local Kubuntu visual inspection, TorBox action, manga submission, tag
  edit, queue action, production scan, or cache deletion was performed.

Post-merge verification is complete. Main workflow run #164 passed the
229-test refinement suite; the later compact-progress merge is verified on
current main by run #51745678193 (238 tests on each Python version). The only
remaining check is local TTY appearance after the ProBook pulls main.

## Latest terminal UX safety and diagnostics correction — 2026-12-24

- Main code commit: `a79135f25b7a8bd9c8a0334478dffb92ad4f8c51`.
- Fixed a line-break defect where a leading newline in a dashboard prompt put
  the arrow on a separate, empty line.
- Bulk approval in Lazy Mode now requires typing the exact phrase
  `APPROVE <remaining-count>`. Cancelling the confirmation returns to
  individual review of the same row. Enter still approves only the current row.
- Renamed the legacy MangaPlugin counters to **Manga Fetch State**, distinct
  from the Acquisition Catalogue.
- The dashboard labels the stalled count as `stalled_history` and calls it
  historical recovery records, not current active downloads.
- Discovery resume now reports compact progress every bounded interval rather
  than printing a separate `[RESUME]` line for every reused title. Resume
  checkpoint writes are also batched at 25-title intervals and at the end.
- Fixed launcher session logging: the log filename and PID now use the actual
  shell PID, and Python is launched without replacing Bash so the EXIT trap
  records the session end.
- CI now runs `bash -n start.sh` before Python compilation/tests.
- GitHub Actions run #110 passed on commit
  `a79135f25b7a8bd9c8a0334478dffb92ad4f8c51`: all four Python versions
  passed shell syntax validation, compileall, and 214 offline tests each
  (856 test executions total). Run:
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51545610408.
- The user's 2026-12-24 local run used the old single-keystroke `a` shortcut
  after the first identity-review row and created a reviewed plan with 454
  approved rows. The preview refused submission because all 454 hashes were
  already marked as processed in that versioned journal. Do not reuse that
  reviewed-plan file as fresh human approval. Preserve the versioned progress
  journal. The `already_completed_in_journal` count includes statuses
  `submitted`, `already_in_account`, `evicted_slow`, `evicted_stalled`,
  and `slow_recovered`; it does not prove every torrent is currently active
  or present in the TorBox account.
- The local run reused 782/782 Discovery checkpoints. It was not a fresh
  per-title source search.
- No local server execution of the new commit, live provider scan, TorBox
  submission, tag mutation, queue action, or runtime data cleanup was done
  during this code update.

Next exact action: the user should exit the old local process, update via
`./start.sh`, and inspect the revised prompt, banner labels, and compact
resume output. Do not rerun Lazy Mode just to test styling.

## Latest UI/UX and terminal presentation redesign — 2026-12-24

- Main branch head: `789e2a2167d0ea53066403471fe64d4fb3188c4c`.
- Replaced the old flat 14-entry dashboard menu with six main sections and
  focused submenus: Acquisition & Workflow; Discovery & Intelligence;
  Library & Catalogue; TorBox Operations; System & Configuration; and
  Documentation & Help. Submenus include explicit Back navigation.
- Added a reachable Title Knowledge Builder entry under Discovery & Intelligence.
- Reworked the terminal presentation layer with a consistent cyan accent,
  adaptive width, Unicode/ASCII fallback, terminal-aware ANSI colour,
  `NO_COLOR` support, aligned status values, and consistent arrow prompts.
- Grouped Settings into Submission & Pacing, Discovery & Ranking,
  Queue Supervision & Safety, and Paths & Credentials. Existing setting
  attributes and persistence format remain unchanged.
- Added compact progress bars to Manga fetch, Discovery scans, and Lazy Mode
  identity review. The identity-review prompt now uses the shared prompt style
  and preserves Enter=Yes.
- Updated the in-app workflow guide and README navigation references.
- Added dashboard tests for nested review/fresh-batch navigation, Title
  Knowledge Builder routing, and grouped settings.
- GitHub Actions run #107 passed on commit
  `789e2a2167d0ea53066403471fe64d4fb3188c4c`: Python 3.10, 3.11, 3.12,
  and 3.13 all passed compilation and the 212-test offline suite (848 test
  executions total). Run:
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51543131899.
- Earlier UI iterations exposed stale flat-menu assertions in tests; these
  were corrected. The final run above is green.
- No local HP/server execution, live provider scan, TorBox submission, tag
  mutation, queue action, or runtime database/cache/auth change was performed.
  Only tracked application, test, and documentation files were changed.

Next exact action: update the local checkout normally, launch `./start.sh`,
and inspect the dashboard at the terminal's normal size. Do not start a
production scan merely to validate presentation. If a visual defect appears,
capture the terminal output and fix that specific issue.

## Latest production blocker fix — Queue Supervisor preservation and drain correctness (2026-12-24)

The user supplied a TorBox dashboard screenshot and a live submit/queue log.
The screenshot showed three active downloads displaying Checking, 0 B/s, and
-1 B total size, plus five queued downloads at that screenshot moment. The
separate log showed the submitter had finished while the Queue Supervisor
was draining uncached work; several slow crawls had previously been deleted
after being written to slow.md. The screenshot entries have not been matched
to the current manifest or a fresh API inventory, so their managed status is
unknown.

Current code changes on main:
- Phase 3 is cache-only. Previously evicted uncached magnets are deferred in
  slow.md, never automatically re-added for another uncached crawl.
- Positive-speed Long-ETA downloads are retained even when ETA exceeds the
  preferred Long-ETA count or configured warning threshold. Long-ETA settings
  are advisory; timeout produces a warning rather than deletion.
- A normal 0 B/s stalled torrent must first pass a successful TorBox tracker
  reannounce and then remain without progress for another polling interval
  before deletion is attempted. Failed reannounce is retried; the torrent is
  retained while confirmation is missing.
- Managed unknown-size Checking states at 0 B/s and below 99.9% progress
  retain their separate configurable 15-minute watchdog. Known-size Checking
  and other protected states are not covered by that watchdog.
- Phase 3 and all-drained checks include every in-scope active slot, not only
  normal unprotected downloads. Protected active downloads cannot make the
  queue appear drained prematurely.
- Fixed counter initialization ordering in step(); Checking diagnostics and
  eviction counts are included in the queue summary. TorBox state strings are
  normalized before comparison.
- Regression tests cover positive-speed Long-ETA retention, protected active
  slot drain behavior, failed reannounce retention, and successful reannounce
  plus follow-up observation.
- GitHub Actions run #94 passed on final dashboard/documentation head
  `f79b0c9b9f323f4e2b3e19c6af75c950f41e7f32`: Python 3.10, 3.11, 3.12,
  and 3.13 each passed `compileall` and all 202 offline tests (808 test
  executions total). Run URL:
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51528151680.
  This validates offline code/tests, not the user's live TorBox account or
  local runtime.
- Relevant code/test commits: 49646f4, e0e086a, 2f3bd87, 7086539, 9896dac,
  943d6cf, 7474812. Dashboard/docs commit: f79b0c9.
- No live TorBox submission, deletion, reannounce, queue control, tag change,
  or local runtime operation was performed. These changes take effect only
  after the local checkout is updated and the running supervisor is restarted.

# AI Handoff Memory — Auto-Torrent

## Final release decision — 2026-12-23

- Engineering scope is frozen for v1. No further feature stage or media-kind
  sidecar is required before supervised use.
- Latest code-validation commit: `7abe4db9d05edeac769884ed5daa544c51c2cbb3`. GitHub Actions run #64 passed
  all four Python versions (3.10–3.13): 190 offline tests passed per version
  and `compileall` passed on every version.
- The source-list inventory contains 782 records: 372 have at least one
  explicit media hint, 410 have none, and 46 have multiple hint categories.
  The 46 are a subset of the 372; these are textual hints, not classifications.
- The manga source list remains mixed/ambiguous. Do not auto-classify unknown
  records or unquarantine colliding aliases. Use the approval-gated workflow
  and inspect each requested-title/release-title pair before approval.
- Release decision: production-ready for supervised, approval-gated operation.
  It is not certified for unattended bulk approval or autonomous submission.
- No current live-provider sweep, local-server test, archive-content validation,
  or TorBox mutation was performed by this GitHub review.
- This release decision supersedes historical “next stage” instructions below.
  Do not start another feature stage unless real production use exposes a
  reproducible blocker.

## Latest verified engineering work — Stage 15 Unicode-aware AniList matching (2026-12-23)

- AniList similarity scoring previously used an ASCII-only normalizer. Pure
  Japanese/Korean/non-Latin titles could normalize to empty strings, allowing
  unrelated empty strings to score as a perfect match.
- Added a Unicode-aware NFKC/casefold alphanumeric normalizer for AniList
  similarity only. Empty normalized query/candidate strings now contribute no
  score. Existing ASCII normalizer behavior remains unchanged elsewhere.
- Added offline tests for an exact Japanese title and a different Japanese
  title that must remain below the metadata acceptance threshold.
- Bumped `title_filter_version` from 4 to 5 so old Discovery checkpoints
  cannot reuse metadata-match decisions from the previous similarity rule.
- GitHub Actions run #60 passed all four Python versions (3.10–3.13):
  190 offline tests passed on each version and compileall passed.
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51273805004
- No live AniList request, provider scan, production scan, source-list edit,
  archive extraction, runtime DB operation, or TorBox action occurred.
- Next exact action: inspect media-type and alias-provenance handling. Keep
  candidate-to-series reconciliation offline; do not infer media type or
  rewrite ambiguous source aliases.

## Latest verified engineering work — Stage 14 title identity-symbol matching (2026-12-23)

- Fixed a false-positive in candidate title matching: punctuation-insensitive
  tokenization previously allowed a title such as `Jujutsu Kaisen ≡ c01` to
  match the base title `Jujutsu Kaisen`, because the distinguishing Unicode
  symbol was discarded before the chapter marker was checked.
- Matching now compares trailing Unicode symbol markers between the reference
  title and candidate phrase before accepting volume/chapter/release markers.
  The existing `Gintama°` distinction is enforced in both directions.
- Added regression cases for the Jujutsu Kaisen ≡ collision, Gintama°, and
  ordinary chapter-marked titles. Bumped `title_filter_version` from 3 to 4
  so saved Discovery checkpoints are not reused under the changed matcher.
- GitHub Actions run #57 passed all four Python versions (3.10–3.13):
  188 offline tests passed on each version and compileall passed.
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51273265825
- No source-list edit, provider request, production scan, archive extraction,
  runtime database operation, or TorBox action occurred.
- Next exact action: inspect candidate-to-series reconciliation across the
  mixed-media source list and add offline fixtures for adaptations, sequels,
  and edition contamination. Do not change source aliases without approval.

## Latest completed work — Stage 13 offline manga catalogue audit (2026-12-23)

- Audited all 782 non-comment records in `lists/manga/list.md` against the
  repository's normalized identity-key behavior. Report:
  `context/CATALOGUE_IDENTITY_AUDIT.md`.
- Found 781 normalized canonical keys, one duplicate canonical group
  (Wake up, Sleeping Beauty, lines 739/743), six cross-record alias collision
  groups, 27 rows with redundant same-row aliases, and
  36 rows with edition/release-style markers.
- Confirmed the Stage 12 collision quarantine is necessary. The six groups
  include 20th/21st Century Boys, Fullmetal Alchemist/Brotherhood, Jujutsu
  Kaisen/Modulo, Wake up, Sleeping Beauty/Ohayou Ibarahime, and Wind Breaker.
- No source list rows or application code were changed. No live provider,
  indexer, archive, runtime database, or TorBox operation was performed.
- Next exact action: inspect candidate-to-series matching paths and design
  offline regression fixtures for adaptation/sequel ambiguity, media-type
  confusion, and edition-name contamination. Do not edit the source list
  without explicit approval.

## Latest verified engineering work — Stage 12 identity and duplicate-hash quarantine (2026-12-23)

- Stage 12 is implemented on main. GitHub Actions run #52 passed all four
  Python versions (3.10–3.13): 188 offline tests passed on each version, and
  compileall passed. Run:
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51271728796
- Added shared alias filtering based on normalized collision keys. Every
  colliding key is excluded from automated search and title matching on every
  affected record. Original source records and raw aliases remain preserved.
- Discovery uses only safe aliases for AniList lookup, indexer search,
  candidate title filtering, and file-summary matching. Records with no safe
  alias are retained with an identity-review status and are not searched.
- Wikidata title knowledge uses the same safe aliases, records blocked aliases,
  skips provider requests for records with no safe alias, and uses identity
  parser version 2 so old query checkpoints are not reused.
- The legacy MangaPlugin fetch/export path also uses safe aliases. Its scan
  fingerprint parser version is 4, invalidating cached match decisions made
  before collision filtering.
- Discovery detects a normalized torrent info-hash appearing under multiple
  source identity records. It preserves the candidate for inspection, but
  excludes that hash from every affected automatic coverage plan pending
  manual identity/file-tree review.
- When one info-hash appears under multiple release-title variants, Discovery
  preserves the observed titles. Conflicting title-only coverage claims are
  suppressed rather than unioned; hash-bound file-tree or structured evidence
  can still provide coverage.
- Regression tests cover all six known catalogue collision keys, the
  20th/21st Century Boys collision, records with zero safe aliases, repeated
  torrent hashes across different source records, and the Chainsaw Man
  unmarked numeric range/title-variant cases.
- No source-list aliases were edited. No live provider requests, production
  scans, archive extraction, runtime DB migrations, TorBox submissions, tag
  mutations, queue actions, or deletions were performed.
- Next exact action: audit malformed, duplicate, and edition-style aliases
  across the 782 source records, then improve candidate-to-series matching
  using offline fixtures. Do not start a production scan.

## Latest engineering work — Stage 12 identity and duplicate-hash quarantine (2026-12-23)

- Stage 12 code is committed on main. CI run #49 is currently validating it;
  do not call it verified until all Python matrix jobs pass.
- Added shared alias filtering based on normalized collision keys. Every
  colliding key is excluded from automated search and title matching on every
  affected record, including a canonical title that collides with another
  record's alias. Original source records and raw aliases remain preserved.
- Discovery uses only safe aliases for AniList lookup, indexer search,
  candidate title filtering, and file-summary matching. Records with no safe
  alias are retained with an identity-review status and are not searched.
- Wikidata title knowledge uses the same safe aliases, records blocked aliases,
  skips provider requests for records with no safe alias, and uses identity
  parser version 2 so old query checkpoints are not reused.
- The legacy MangaPlugin fetch/export path also uses safe aliases. Its scan
  fingerprint parser version is 4, invalidating cached match decisions made
  before collision filtering.
- Discovery detects a normalized torrent info-hash appearing under multiple
  source identity records. It preserves the candidate for inspection, but
  excludes that hash from every affected automatic coverage plan pending
  manual identity/file-tree review.
- Regression tests cover all six known catalogue collision keys, the
  20th/21st Century Boys collision, records with zero safe aliases, repeated
  torrent hashes across different source records, and the Chainsaw Man
  unmarked numeric range example.
- Initial CI attempts exposed malformed multiline test fixture syntax. The
  fixtures were corrected and run #49 is the current validation. Runs #46–48
  failed during test compilation; they did not execute the suite.
- No source-list aliases were edited. No live provider requests, production
  scans, archive extraction, runtime DB migrations, TorBox submissions, tag
  mutations, queue actions, or deletions were performed.
- Next action: inspect run #49 and fix any actual test or runtime regression
  before marking Stage 12 complete. Do not start a production scan.

Last updated: 2026-12-23

## Latest verified engineering state — 2026-12-23

- Stages 6–11 are implemented on main. Stages 6–9 harden torrent file-tree
  parsing, file-composition evidence, report exports, and hash-bound manga
  archive attestation. Stage 10 separates hash-verified file-tree coverage
  from unverified provider file-list claims. Stage 11 deduplicates planner
  candidates by normalized torrent info-hash.
- The coverage planner now emits at most one selected record per valid
  info-hash. When indexers disagree, it prefers hash-verified file-list or
  structured metadata, then unverified file-list, then title-only evidence;
  quality, explicit unit count, language confidence, cache state, and stable
  text fields break ties. It does not union conflicting coverage claims.
- Coverage output and coverage.csv expose duplicate_hash_records_collapsed,
  with a warning when provider rows sharing a hash were collapsed.
- Scan option ranking_version is now 4, invalidating old saved plans made
  before hash deduplication. manga_archive_filter_version=2 and
  coverage_evidence_version=2 remain in force.
- Title matching and release parsing were audited offline. Existing
  conservative prefix/alias, single-token, punctuation, season/episode,
  volume/chapter, and ambiguous-number tests remain in place. No evidence
  justified loosening the matcher or treating ambiguous numbers as coverage.
- Latest CI: run #44 passed on commit
  124e6562eba7c5f48bae64a9ec4ee40a2f954f82; 183 offline tests passed on
  Python 3.10, 3.11, 3.12, and 3.13, and compilation passed.
- No live provider request, production Discovery scan, runtime database
  migration, archive extraction, TorBox submission, tag mutation, queue
  control, or deletion was performed for Stages 6–11.
- Next exact action: inspect candidate identity reconciliation between the
  source title list, SQLite identity catalogue, and Discovery title aliases.
  Keep it offline; do not run a production scan.

## Mission

Maintain Auto-Torrent as a safe, dashboard-first manga/anime acquisition system.
The system searches public torrent indexes, builds reviewable plans, and can
submit approved torrents to TorBox under explicit operator control.

## Repository

- Workspace: `/mnt/Storage/Server/Services/Auto-Torrent`
- Branch: `main`
- Remote: `origin`
- Stage 0 audit commit: `ebb7b06` on top of `26f5b1a` (2026-12-23; the checkout
  is shallow and earlier commit history is unavailable).
- Stage 0 knowledge-intelligence audit: `KNOWLEDGE_INTELLIGENCE_AUDIT.md`;
  per-record source-order inventory: `CATALOGUE_AUDIT.csv`. No application
  code, catalogue source rows, or runtime data were changed during Stage 0.
- Stage 1 implementation now preserves all 782 source records independently,
  assigns deterministic IDs, records alias collisions, and adds an additive
  SQLite identity catalogue. These Stage 1 changes and their handoff update
  are committed and pushed on `main`; see the latest history entry.
- Stage 2's first provider slice is implemented: shared provider contracts, a
  bounded Wikidata adapter, schema-version-5 claim and fetch-outcome tables,
  and persistence from `title-knowledge`. The adapter
  rate-limits each network attempt including retries, keeps candidates
  unverified, and does not bulk-harvest AniList. Full offline suite: 148 passed;
  compilation and diff checks passed. No live provider,
  Discovery, or TorBox calls were made.
- The pre-Stage-1 parser returned 779 merged entries, not 780. The current
  identity parser returns 782 records; the 781 normalized canonical-title
  count is a separate text-normalization measure, not a row count.
- Historical Stage 2 full automated test result: 148 passed (2026-12-23).
- Previous full automated test result: 138 passed (2026-12-23; Stage 1).
- Earlier full automated test result: 126 passed
  (2026-12-23; Lazy Mode identity-review gate).
- A resumable `title-knowledge` command now builds exact title/alias candidate
  matches plus related structured facts from Wikidata CC0. It defaults directly
  to `lists/manga/list.md` (782 source records). It has not populated the list
  in this environment: even a one-title Wikidata endpoint probe failed DNS
  resolution. On a network-enabled host, run
  `./start.sh title-knowledge`; it writes to
  `database/discovery/knowledge/title_knowledge.json`, in 10-title request
  batches with a six-second minimum between Wikidata requests. It also stores
  minimal sourced candidate/fact claims and `ok`/`no_match`/`error` outcomes in
  `database/manga/manga_catalogue.sqlite3`. `--max-titles 25` makes a bounded
  resumable pass. Do not treat QID candidates as verified identities.
- Stage 2 persists prior evidence across later provider errors and keeps
  conflicting claim values separate. Only Wikidata is implemented against the
  shared adapter contract; the live endpoint remains unverified because the
  last recorded endpoint probe failed DNS.
- Stage 3 adds sourced `knowledge_relationships` at schema version 6, projects
  selected Wikidata claims (including existing schema-5 evidence on first
  upgrade), and exposes reviewed, bounded, cycle-safe traversal. Source QIDs
  are not canonical work identities; all imported relations remain pending
  and unverified. The final full offline suite passed 152 tests; compilation,
  diff checks, and a changed-file common-secret-pattern scan passed. No live
  provider request, runtime database migration, Discovery scan, or TorBox
  action ran.
- Stage 4 adds typed source-specific progress and adaptation mapping claims to
  the existing evidence store, schema-version-7 review fields, and a query API
  that keeps provider values separate. Missing values/mappings stay `UNKNOWN`;
  current provider adapters do not yet emit these claims. Full offline suite:
  160 passed; compilation and diff checks passed. No live provider request,
  runtime DB migration, Discovery scan, or TorBox action ran.
- Stage 5 adds a shared Unicode-aware tokenizer with separate anime and manga
  parsers in `modules/release_parser.py`. Existing `coverage_from_text()` now
  delegates explicit episode/volume/chapter extraction to them without
  changing its return shape. Bare numbers remain ambiguous; parsed titles,
  group labels, editions, and technical tags are text signals, not verified
  identity, trust, or file-content evidence. Offline parser fixtures cover
  representative naming forms. Full offline suite: 171 passed; targeted
  `test_intelligence.py`: 64 passed. Compilation, diff checks, and a local
  common-secret-pattern scan passed. No live provider, Discovery, or TorBox
  action ran.
- Latest full automated test result: 171 passed (2026-12-23; Stage 5 parsers).
- Historical next action before Stage 6: torrent file-tree intelligence. Stages
  6–9 are now completed; see the latest verified engineering state above.
- Discovery now separates AniList lifecycle status from torrent coverage,
  excludes suggested-only metadata status claims, and interprets explicit manga
  chapter notation more conservatively. `ranking_version=3` invalidates old
  saved scan results. See `INTELLIGENCE_KNOWLEDGE.md` for sources and limits.
- No live TorBox operation or external Discovery scan was performed for this
  update.
- Lazy Mode is the full Discovery-to-TorBox entry point at menu 1: it prompts
  for a manga list and source options (supplemental sources are on by default),
  runs Discovery/ranking including unknown-language suggestions, then requires
  an individual affirmative identity review for each requested-title/release
  pair (default no). It writes only approved rows to a separate fingerprinted
  plan, previews, then requires a final explicit confirmation before live
  submission. It applies the configured X-per-Y uncached rate and queue
  settings, with concurrent manga tagging and unknown-language review
  suggestions included. The title matcher remains heuristic; do not treat its
  plan as correct without review. The legacy
  Fresh Batch Wizard is menu 14. No live TorBox operation was performed.
- The 2026-12-22 review fixes and residual DNS-rebinding limitation are in
  `SECURITY-REVIEW.md`; no live TorBox action or production scan was run.
- Before acting, check `git status --short --branch` and `git log -5 --oneline`;
  documentation and handoff commits may be newer than the latest code commit.

## Read before acting

Read the root `AGENTS.md` and all files in this folder, especially:

- `CURRENT_STATE.md`
- `HISTORY.md`
- `TEST_RESULTS.md`
- `KNOWN_ISSUES.md`

Do not use or request `sudo` for normal project operations. Never read, print,
copy, or commit credentials. API keys remain under ignored `auth/`.
Never add or commit the repository's `.git/` directory. Normal Git commits and
pushes preserve reachable history on `origin`; if an offline history backup is
requested, use a Git bundle outside the repository rather than nesting `.git`.

## Current intended workflow

### Production

1. Run `./start.sh` for the dashboard.
2. Production manga default list is:
   `lists/manga/list.md`.
3. To run the complete manga flow, choose menu 1 (Lazy Mode), select a list and
   source options, then individually confirm each requested-title/release-title
   pair (default no), review the resulting preview, and make the final explicit
   live confirmation. This runs Discovery/ranking and never auto-approves the
   full selected plan.
4. Otherwise, use Discovery Intelligence (menu 10) for a read-only plan,
   preview Tag Sync, or run standard submission.
5. Perform live TorBox actions only after explicit confirmation.
6. Queue supervision/drain behavior in Lazy Mode follows Settings.

### Testing

For manga tests, reuse committed `lists/manga/test-list.md` (50 random unique
titles, seed `20261205`) unless the operator requests another sample. Use
`--output-dir /tmp/opencode/<unique-run-name>` so smoke scans do not replace
shared reports or sync the manga catalogue. Anime tests still require an
explicit anime list and should use the same isolated-output rule.

Manga plans now require inspected torrent files ending directly in `.cbr` or
`.cbz`. Generic `.zip`, `.rar`, `.7z`, PDFs, and uninspected/unknown packaging
are excluded; archives are not extracted. The user's `.cdz` wording was
interpreted as `.cbz`.

Discovery submission and Tag Sync also require archive evidence to match the
local inspected file-tree cache for the same info-hash. Submission magnets must
resolve to that exact hash; absent or mismatched evidence fails closed.
New direct torrent inspections verify the raw bencoded info dictionary against
the candidate info-hash before caching. Archive attestation requires the cache
record's `info_hash_verified` marker; older unmarked entries need reinspection.
TorBox file-list responses are checked against the exact requested hash before
their file trees are cached.
Discovery torrent URLs and redirects are limited to public HTTP(S), subject to
the documented residual DNS-rebinding caveat. Managed queue scope excludes
unapproved manifest rows. English-likely and unknown-language rows are included
only in explicitly confirmed Lazy Mode, remain labeled unverified, and may be
tagged by that selected-plan workflow.

## Live test authorization

The operator authorized full live mutation scope during this session, but the
actual live submitter found zero eligible rows, the live queue had no tracked
items, and the empty-plan Tag Sync guard refused all changes. Therefore no
TorBox submission, tag mutation, start/stop, or deletion occurred.

Do not assume that authorization remains valid for a future session; confirm
again before any new live mutation.

## Important current runtime facts

Runtime files are ignored by Git and may differ from source history. Inspect
them before continuing:

- `database/settings.json`
- `database/discovery/manga/scan_progress.json`
- `database/discovery/manga/selected_plan.csv`
- `database/discovery/anime/selected_plan.csv`
- `database/manga/queue_state.json`

The latest bounded anime smoke test produced a non-empty anime plan. The shared
manga Discovery plan is empty. A prior isolated 50-title manga scan produced
two review-only `One Piece` rows; both were `english_likely` and therefore
ineligible for selected-plan submission and automatic Tag Sync.

Discovery now rejects candidates that do not match the requested title/aliases
before file inspection and planning. The bounded anime smoke test was rerun
after this change: 5/5 titles completed, 248 unrelated candidates were rejected,
375 remained, and all 5 selected rows remain review-only. The AnimeTosho DNS
error persists. No TorBox action was performed.

Discovery also supports `--output-dir` for isolated reports/checkpoints. The
production manga file has 782 non-comment rows and parses to 780 unique titles.
A follow-up post-policy scan after the AniList fixes completed 50/50 in
1025.3 seconds and recorded 909 candidate rows. Its two selected One Piece rows
are the same hashes as before, remain `approved=review` / `english_likely`, and
have direct `.cbz` files verified against the local cached trees. AniList now
reports six normal `no_match` outcomes, 63 attempted queries, and zero errors.
Prowlarr:Nyaa.si had one `partial_error` entry due to two timeouts for A Town
Where You Live; other applicable sources completed. Output:
`/tmp/opencode/discovery-manga-test-list-anilist-no-match-20261205`. At that
point the full production list had not been scanned; the isolated run did not
sync shared catalogue state or contact TorBox.

At the operator's direction, the shared 762-row legacy manifest was re-attested
from the local inspected-tree cache. Backup:
`database/manga/manifest.csv.pre-archive-attestation.bak`. All original column
values, including approvals and review reasons, were verified unchanged. Of 609
approved rows, 520 rows across 516 unique hashes pass archive policy; the other
approved rows include 40 unsupported trees and 49 missing/invalid cached trees.
All 516 compliant hashes are already in the completion journal, so the
cached-only submit dry-run still found zero eligible submissions. The shared
Discovery plan is empty and Tag Sync remains fail-closed.

## Latest full production-list scan

The operator-requested full scan has completed. It used title-filter version 2;
the false-positive fix committed afterward as `e234f67`/`3deec44` is not
reflected in this output. Treat its plan as an audit snapshot only, not as a
current production plan.

- Input: `lists/manga/list.md` (782 non-comment rows; 780 unique titles)
- Output: `/tmp/opencode/discovery-manga-production-full-archive-anilist-20261205`
- Full log: `/tmp/opencode/discovery-manga-production-full-archive-anilist-20261205.log`
- Result: 780/780 titles, 13,204 candidate rows, 7 selected review rows,
  11,290.51 seconds, 43/15,357 known coverage units.
- Source health: AniList 693 `ok` / 87 `no_match`, 931 queries, zero errors;
  Nyaa 779 `ok` / 1 `partial_error` (TLS timeout for The Shadow Over Innsmouth);
  Prowlarr:Nyaa.si 712 `ok` / 68 `error` (146 HTTP 400 query errors, plus one
  `KeyError: cache_hits` telemetry error); Prowlarr:Sukebei, native Sukebei,
  and Tokyo Toshokan each completed 780/780.
- All seven selected rows were `approved=review`, `english_likely`, and had
  `.cbr`/`.cbz` evidence verified against the correct cache,
  `cache/intelligence-torrent-files`. Tag Sync eligibility was zero.
- One selected row for the list title `Real` was an unrelated adult release
  matching the common word “real”. Commit `e234f67` tightened single-word
  matching to the release-title prefix and fixed Prowlarr error telemetry;
  `3deec44` bumped `title_filter_version` to 3 so old checkpoints are invalidated.
  Tests cover both regressions. The corrected revalidation was interrupted by
  the operator at 30/780; details are below.
- Isolated scan skipped shared catalogue sync and made no TorBox calls. The
  shared plan remains empty. Do not promote this output or perform live TorBox
  actions; get fresh, action-specific operator confirmation before mutation.
- The old completed report and the partial v3 checkpoint/log are preserved; do
  not overwrite them. The partial checkpoint is not a report or production
  plan. See the stopped-run details below.

### User-reported later live run — reconcile before any retry

The user supplied output from another 780-title Discovery/Lazy Mode run with
obvious wrong-title selections. The user confirmed the live batch, which then
began TorBox changes and ended at a request read timeout. The full runtime
artifacts and account journal are not available in this checkout. The exact
number of submissions or tag changes is unknown. Do not rerun or resume that
batch until the original submit progress journal, manifest, and TorBox account
state are inspected and reconciled. The current source now enforces a
per-release identity review before new Lazy Mode actions, but this does not
reconcile earlier account effects or eliminate false positives from Discovery.

No live TorBox operation or Discovery scan was performed in the current
checkout while addressing this report.

The legacy manifest attestation is local ignored runtime state. Preserve it and
`database/manga/manifest.csv.pre-archive-attestation.bak`.

### Corrected full-list revalidation — interrupted; do not resume as a full scan

The corrected title-filter-v3 run was stopped after the operator objected to
another full-list scan and requested 25–50-title batches:

- Output: `/tmp/opencode/discovery-manga-production-full-titlefilter-v3-20261205`
- Log: `/tmp/opencode/discovery-manga-production-full-titlefilter-v3-20261205.log`
- Command:
  `python3 auto_torrent.py discover manga lists/manga/list.md --refresh --output-dir /tmp/opencode/discovery-manga-production-full-titlefilter-v3-20261205`
- Last observed wrapper PID: `136129`; Python child PID: `136136`
- Background shell handle: `sh_2464bfa5f001B5eiGjO5hDFhkH`
- `--refresh` clears cached HTTP responses only; verified torrent file-tree
  cache remains intact.
- Final checkpoint: `scan_progress.json` has `status=interrupted`,
  `completed_titles=30`, `total_titles=780`, `current_title=Akira`, and
  `detail=Stopped by user; resumable checkpoint preserved`. No Discovery
  process is running. Only `scan_progress.json` and `scan_state.json` were
  present in the output directory at inspection; no completed report exists.

**Do not resume this 780-title scan or start another full-list scan.** The
operator explicitly requested future work be limited to 25–50-title batches.
Before any bounded batch, use the committed `lists/manga/test-list.md` or a
clearly scoped subset, a fresh unique `/tmp/opencode/` output directory, and
review the batch before proceeding. Do not create or promote a production plan
from this partial checkpoint.

The earlier v2 scan's Prowlarr HTTP 400s still lack server response details; the
current error message records only status and host. Any diagnosis must use a
small, read-only probe or bounded batch and must not expose API credentials.
No TorBox operation is authorized by Discovery results.

## Handoff update protocol

After each meaningful action:

1. Record the command and result in `TEST_RESULTS.md`.
2. Record unresolved problems in `KNOWN_ISSUES.md`.
3. Update `CURRENT_STATE.md`.
4. Append a dated entry to `HISTORY.md`.
5. Update this file if the next action or safety boundary changed.

## 2026-12-23 Stage 6 file-tree parser hardening

- The first Stage 6 slice hardens metadata-only torrent file-tree parsing:
  inspection now fails closed when a multi-file tree exceeds the configured
  file limit, contains malformed entries/path segments, or uses unsafe path
  segments. It no longer silently returns a truncated subset that could be
  mistaken for a complete package.
- Added offline regression cases for overflow, valid bounded multi-file trees,
  unsafe segments, and invalid limits.
- Changes are committed on `main`; GitHub Actions validation is pending.
- No torrent was downloaded, no archive was extracted, no runtime cache or
  database was touched, and no Discovery or TorBox operation was performed.
- Next: inspect the CI result. If green, continue Stage 6 by adding explicit
  file-tree evidence diagnostics (counts and mixed-content indicators) while
  keeping existing submission policy fail-closed.

