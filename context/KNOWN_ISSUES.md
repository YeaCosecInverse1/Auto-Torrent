## Compact progress-output boundaries — 2026-12-25

- PR #5 replaces the Standard Batch fetch loop's per-title permanent prints
  with the shared bounded progress renderer. TTYs show one updating line;
  redirected output emits at most three progress checkpoints for the batch.
- The batch completion summary retains processed/resumed/searched/issue
  totals. Per-title warnings and errors remain visible because they are
  actionable diagnostics, not routine progress.
- Long absolute paths and verbose status summaries were shortened in
  Discovery submit, tag sync, catalogue refresh, submitter, and queue
  supervisor output. Full report files and state locations remain unchanged.
- PR #5 is merged as `000f67a`. Final main-head CI run #51745678193 for
  `d023920d78eecea790fdd5055881293b30d52d51` passed all four Python jobs:
  238 offline tests per version, `bash -n start.sh`, and compileall.
  Run: https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51745678193.
- No local Kubuntu appearance check has been performed. This is the only
  remaining validation item and requires the updated checkout on the ProBook;
  it is not a repository CI or implementation blocker.
- This is not a global log line-length filter. Distinct audit/error events can
  still be long where needed; future concrete examples should be fixed at
  their source rather than silently truncated.

## Terminal QoL rollout boundaries — 2026-12-25

- Progress output is capped at three checkpoint lines **per ProgressDisplay
  instance** when captured or redirected. The tag inventory and catalogue
  shared-cache progress loops use it. Detailed per-title, provider, and
  submission event logs remain available; this change does not suppress
  meaningful audit events.
- On an interactive TTY, those progress reporters redraw one line with
  carriage returns. ANSI colours apply only to interactive terminals; pipes,
  redirected output, `TERM=dumb`, and `NO_COLOR` remain plain.
- Unicode glyphs use ASCII fallbacks when the stream encoding does not
  advertise UTF-8. The actual appearance still needs a quick visual check in
  the user's Kubuntu terminal and chosen font.
- Advanced Settings is visible as main-menu option 4. The command map lists
  direct CLI workflows; it does not convert every CLI flag into an individual
  dashboard form.
- Cache maintenance only offers removal of the Standard Batch file-tree
  cache, requiring an exact `CLEAR <count>` confirmation. The Discovery
  hash-attested cache is explicitly retained.
- The PR #2 baseline passed 223 tests. Main workflow run #164 then passed
  229 tests across Python 3.10–3.13, shell syntax, and compileall. PR #5 adds
  the separate Standard Batch progress fix and has its own green 238-test
  matrix; local terminal appearance remains unverified.

## Terminal UX and submission-review boundaries (2026-12-24)

- Lazy Mode bulk approval is intentionally two-step: pressing `a` asks for
  exact `APPROVE <remaining-count>` confirmation. A cancelled bulk approval
  returns to individual review of the same title/release row.
- The submission journal's processed set includes `submitted`,
  `already_in_account`, `evicted_slow`, `evicted_stalled`, and
  `slow_recovered`. A row counted as already processed is excluded from
  automatic retry, but may no longer be present in the active TorBox account.
- `stalled_history` in the dashboard is a count of stored historical queue
  recovery records. It is not a live count of currently stalled downloads.
- Discovery resume output is intentionally rate-limited to progress updates;
  the per-title checkpoint data remains resumable.

## Terminal presentation scope and verification boundary (2026-12-24)

- The dashboard is still a line-oriented terminal interface, not a full-screen
  curses application. It has no mouse interaction, animated panels, or
  persistent live dashboard refresh.
- Progress bars report per-record progress for Manga fetch, Discovery scans,
  and Lazy Mode identity review. TorBox submission remains event/log driven
  with wave summaries; queue supervision reports its live state through its
  existing polling output.
- ANSI styling is used only on interactive terminals and is disabled by
  `NO_COLOR` or dumb terminals. Unicode progress glyphs fall back to ASCII
  when the output encoding does not support UTF-8.
- GitHub CI verifies behavior and formatting logic offline. The actual
  appearance has not been inspected on the user's HP/Kubuntu terminal yet.
  Terminal width, font, and encoding may affect wrapping and glyph appearance.

## Queue supervisor operational boundaries (2026-12-24, updated)

- The screenshot showed three Checking entries at 0 B/s and -1 B total size,
  but their hashes were not matched to the active manifest. The watchdog only
  applies if they are in managed scope and the API reports a recognized
  Checking state.
- Managed unknown/non-positive-size Checking at 0 B/s and below 99.9% progress
  gets a 15-minute default grace from first supervisor observation. The
  magnet/state are written to stalled.md before deletion is attempted.
  Known-size Checking and other protected states remain protected.
- Positive-speed Long-ETA downloads are retained even when they exceed the
  preferred Long-ETA count or ETA warning threshold. This preserves progress
  but can occupy an active slot for hours or longer.
- A normal 0 B/s stall is not deleted on timeout alone. A successful TorBox
  reannounce and a follow-up full poll with no progress are required. A failed
  reannounce leaves the torrent in place.
- Protected active downloads in managed scope count toward the all-drained
  check. Phase 3 cannot start while an in-scope active download remains.
- Phase 3 only checks whether slow-evicted items have become cached. Uncached
  items remain deferred in slow.md; they are not automatically re-added.
- TorBox deletion removes the account torrent. slow.md/stalled.md preserve
  magnets and metadata, not partial download bytes.
- GitHub Actions run #94 passed on final dashboard/documentation head
  `f79b0c9b9f323f4e2b3e19c6af75c950f41e7f32`: Python 3.10, 3.11, 3.12,
  and 3.13 each passed `compileall` and all 202 offline tests (808 test
  executions total). Run URL:
  https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51528151680.
  This validates offline code/tests, not the user's live TorBox account or
  local runtime.
  No live TorBox behavior has been tested.

# Known Issues and Risks

## Release limitations retained for supervised use (2026-12-23)

These are explicit operating boundaries, not a reason to keep extending the
v1 engineering roadmap:

- `lists/manga/list.md` has 782 records: 372 with explicit media hints,
  410 without a recognized hint, and 46 with multiple hint categories.
  Hints are textual clues, not verified classifications.
- `IdentityEntry` has no authoritative media-kind field. Discovery's
  run-level `anime`/`manga` selection and provider category filters cannot
  prove each source row's intended medium. A title with an anime-only hint can
  still enter manga-mode lookup if it is in the manga list.
- Therefore unknown and mixed-media rows require human title/release review.
  Do not infer or rewrite source media kinds automatically. A media-kind
  sidecar is deferred, not a v1 release requirement for approval-gated use.
- Six cross-record alias collision groups remain quarantined from automated
  matching. This is intentionally conservative; do not restore colliding
  aliases without checking the source identities.
- Hash-bound file-tree evidence establishes the inspected torrent metadata and
  paths, not the correctness/readability of the bytes inside each archive.
  Archives are not extracted by the application.
- GitHub CI is offline. Current live provider availability and the user's
  local runtime/TorBox state are outside that validation.

## Stage 15 AniList Unicode similarity follow-up (2026-12-23)

- Fixed the empty-string similarity problem for non-Latin AniList title
  searches. Exact Japanese titles are compared in their native script, and
  empty normalized query/candidate strings are ignored.
- This improves title similarity but does not make AniList a canonical
  identity authority. Similar titles, adaptations, sequels, and editions still
  require source/ID/relation evidence; the current source list has no typed
  alias provenance or media-kind field.
- `title_filter_version=5` invalidates saved Discovery metadata decisions
  made under the previous normalizer.
- No live AniList request was made; the new behavior is covered by offline
  fixtures only.


## Stage 14 title matcher follow-up (2026-12-23)

- Fixed the trailing-symbol false-positive where `Jujutsu Kaisen ≡ c01`
  could match the base title `Jujutsu Kaisen` after tokenization discarded
  the distinguishing symbol. The matcher now requires trailing Unicode
  symbols to agree before accepting a release marker.
- `Gintama°` is checked in both directions; ordinary `Jujutsu Kaisen c01`
  and symbol-qualified `Jujutsu Kaisen ≡ c01` remain valid for their
  corresponding references.
- `title_filter_version=4` invalidates saved Discovery plans created under
  the previous matcher.
- The six source-list alias collisions remain quarantined and unresolved.
  This fix does not adjudicate aliases or change any source row.


## Stage 13 catalogue audit follow-up (2026-12-23)

- The full source-list inventory is documented in
  `context/CATALOGUE_IDENTITY_AUDIT.md`. Six cross-record collision groups
  remain quarantined; none has been adjudicated or edited in the source list.
- The *Wake up, Sleeping Beauty* cluster at lines 739–743 contains duplicate
  canonical/alias records plus a metadata-bearing row at line 740. Consolidate
  only after reviewing the full cluster.
- Line 10 assigns *21st Century Boys* as an alias of *20th Century Boys*;
  likely erroneous, but source edits require approval.
- *Fullmetal Alchemist: Brotherhood* and *Jujutsu Kaisen Modulo* collide with
  base-work keys after normalization; adaptations/sequels must remain distinct.
- The generic *Wind Breaker* alias is shared by two different media records.
- 27 rows contain same-row aliases that normalize identically;
  36 rows contain edition/release markers. Neither group
  should be bulk-cleaned without preserving useful search spellings and
  edition distinctions.
- The audit is text-only and does not externally verify bibliographic identity
  or torrent contents.


## Stage 12 remaining identity-review items (2026-12-23)

- The six normalized alias collisions in the source catalogue are now blocked
  from automated lookup/matching, not resolved. Their source rows and aliases
  still require human adjudication before the blocked labels can be restored.
- The normalized English label 21st Century Boys is withheld from automated
  search because it collides with an alias on the 20th Century Boys record.
  Other unambiguous aliases on the 21st Century Boys record remain usable.
  20th Century Boys remains searchable by its unambiguous canonical label.
  Do not merge these works.
- Cross-record duplicate info-hashes are quarantined from Discovery's
  automatic selected plans. A human must inspect title, hash-bound file tree,
  and series identity before one torrent can be attributed to multiple rows.
- When one info-hash has conflicting release-title variants, conflicting
  title-only coverage claims are suppressed. A verified file tree is still
  needed to establish actual contents.
- Release-title numbers without explicit chapter/volume markers remain
  ambiguous. For example, Chainsaw Man v01-20 + 187-230 does not establish
  that 187–230 are chapters. Explicit markers or verified file-tree paths are
  required before those chapter units can be claimed.
- Stage 12 is covered by offline tests only. No production scan has validated
  the behavior against live indexer results.

## Stage 12 remaining identity-review items (2026-12-23)

- The six normalized alias collisions in the source catalogue are now blocked
  from automated lookup/matching, not resolved. Their source rows and aliases
  still require human adjudication before the blocked labels can be restored.
- In particular, 21st Century Boys is withheld from automated search because
  its normalized key collides with an alias on the 20th Century Boys record.
  20th Century Boys remains searchable through its unambiguous canonical
  label. Do not merge these works.
- Cross-record duplicate info-hashes are quarantined from Discovery's
  automatic selected plans. A human must inspect title, hash-bound file tree,
  and series identity before one torrent can be attributed to multiple rows.
- Release-title numbers without explicit chapter/volume markers remain
  ambiguous. For example, Chainsaw Man v01-20 + 187-230 does not establish
  that 187–230 are chapters. Explicit markers or verified file-tree paths are
  required before those chapter units can be claimed.
- Stage 12 CI validation is pending run #49. No production scan has validated
  the behavior against live indexer results.

## Stage 11 planner duplicate identity safeguard (2026-12-23)

- Multiple indexer rows can refer to the same downloadable object. The planner
  now deduplicates eligible candidates by normalized info-hash and chooses
  one record by evidence strength. Conflicting coverage units are not merged.
- A hash-verified file tree outranks an unverified provider list or title-only
  coverage claim for the same hash. Duplicate collapse count is reported.
- Old saved plans are invalidated by ranking_version=4.
- Validation is offline only. Provider metadata can still be inaccurate;
  exact content verification is only as strong as the recorded hash-bound
  file-tree evidence. Do not treat title-only units as proof of completeness.


## Stage 10 verified versus unverified coverage evidence (2026-12-23)

- A provider detail file list without an explicit candidate-matching info-hash
  is now labeled unverified_file_list. It can inform candidate review but
  cannot count toward strong coverage or verified-complete status. The
  coverage report exposes a separate count and warning.
- Cached file trees preserve their original hash-attestation flag. Manga
  cache reads continue to require verified entries; anime can reuse either
  verified or unverified trees without changing their trust level.
- coverage_evidence_version=2 invalidates old scan checkpoints whose
  provider file-list coverage may have been treated as strong. The prior
  state is preserved as a timestamped backup.
- Offline mocks verified this behavior. Live nekoBT response shape and
  provider-specific hash guarantees remain unverified; do not assume that a
  missing hash can be inferred from a provider record ID.


## Stage 9 hash-bound manga file-tree follow-up (2026-12-23)

- nekoBT detail file trees are not considered manga archive attestation unless
  the detail response supplies `info_hash` or `infoHash` exactly matching the
  candidate. If the provider omits this field, the candidate is excluded from
  manga selected plans even though the file list remains visible as unverified
  inspection metadata.
- Manga checkpoint option `manga_archive_filter_version=2` invalidates
  previously completed manga scan entries from before this hash-binding rule.
  The old state is preserved as a timestamped backup; the next resumed scan
  starts fresh. Do not trigger that scan against the production list without
  first following the bounded-test authorization rules.
- The existing submitter still independently requires a verified cached tree.
  Stage 9 adds an earlier Discovery/planning gate; it does not replace the
  final submitter check.
- Validation used offline mocks only. Live nekoBT response shape and current
  provider availability remain unverified.


- nekoBT detail file trees are not considered manga archive attestation unless
  the detail response supplies `info_hash` or `infoHash` exactly matching the
  candidate. If the provider omits this field, the candidate is excluded from
  manga selected plans even though the file list remains visible as unverified
  inspection metadata.
- This is intentionally fail-closed. Confirming the provider's field contract
  and adding a safe exact-hash binding is preferable to trusting a torrent ID
  or a title match. Anime may still use the file list as unverified coverage
  metadata; the manga archive gate is stricter.
- The existing submitter still independently requires a verified cached tree.
  Stage 9 adds an earlier Discovery/planning gate; it does not replace the
  final submitter check.
- Validation used offline mocks only. Live nekoBT response shape and current
  provider availability remain unverified.


## Stage 8 file-composition reporting follow-up (2026-12-23)

- File-composition fields are evidence for human review, not verified manga
  identity or proof of readable archive contents. A file tree can be inspected
  without extracting or validating the bytes inside each archive.
- `mixed_content` currently means at least one comic/archive file and at least
  one known non-manga media file coexist. Sidecars alone do not trigger it.
- The mixed-content warning adds
  `mixed_torrent_content_manual_review` to selected manifest rows, but does
  not change score, selection, approval state, or submission eligibility.
  Selected rows still have `approved=review`.
- Metrics are absent when no usable file summary was produced. A blank metric
  is not evidence of zero files or a clean package.
- `unsupported_manga_format_count` counts PDF, ZIP, RAR, and 7z. The older
  `unsupported_archive_count` name remains as a compatibility alias and is
  semantically broader than "archive" because it includes PDF.
- Stage 8 was validated only with offline fixtures. No new production scan or
  live provider/TorBox operation was performed.


## Stage 5 release parser follow-up (2026-12-23)

- Release parsing is conservative and fixture-tested, not a complete catalogue
  of tracker, fansub, scanlation, or private-tracker conventions. Unmarked
  episode/volume/chapter-like numbers remain ambiguous.
- Parsed title prefixes and leading group labels are not canonical identity
  matches or trust signals. The parser does not inspect torrent file trees or
  archive contents, and uploader claims such as `complete` remain unverified.
- Only explicit coverage units feed the existing coverage API; other parsed
  edition, source, quality, language, and revision metadata is not yet used by
  ranking or identity resolution.

## Stage 4 progress/adaptation follow-up (2026-12-23)

- Stage 4 supplies typed, reviewable claim storage and read APIs, but no
  provider adapter currently emits publication/translation/airing progress or
  chapter-to-episode mapping claims. Existing AniList queries remain confined
  to per-title Discovery and are not persisted into a bulk catalogue.
- The new API reports missing claims as `UNKNOWN`; this is lack of recorded
  evidence, not proof that publication, airing, or adaptation coverage does
  not exist. Source-reported claims remain unverified unless reviewed and
  corroborated by evidence.
- No real catalogue was enriched or migrated in this stage. Provider terms,
  freshness, and the availability of reliable adaptation maps remain
  unverified.

## Stage 1 canonical identity follow-up (2026-12-23)

- Stage 1 preserves all 782 source rows, but an edited raw row receives a new
  deterministic ID; the previous database row is retained as inactive rather
  than automatically reconciled. Review any source-list edits before treating
  old and new records as the same work.
- Source aliases still have only limited local typing: the first field is
  `canonical`, and remaining fields are `unclassified`. The text source does
  not encode language/script, medium, edition, or alias provenance beyond its
  row and column order.
- The six shared normalized-label collisions remain review candidates, not
  resolved identities. Stage 2 stores Wikidata claims but does not resolve
  these identities. Stage 3 adds a review-oriented provider graph, but no
  canonical work merge or full human identity adjudication workflow exists.
- Existing Discovery matching and acquisition decisions are not yet integrated
  with this identity catalogue. Stage 1 changes record/state keys only; they
  do not make current release matching reliable or authorize TorBox actions.

## Stage 2 provider evidence follow-up (2026-12-23)

- Only Wikidata currently implements the shared provider adapter. AniList
  remains in its existing per-title Discovery path and is not copied into the
  evidence store; other providers need separate terms, licensing, rate-limit,
  cache, and retention review before implementation.
- No complete Wikidata reference has been fetched. The last recorded direct
  endpoint probe failed DNS, and this Stage 2 validation used mocked responses.
  Keep provider availability and live data completeness unknown.
- Wikidata title matches and structured facts are stored as `UNVERIFIED`.
  Stage 2 added no human identity adjudication, canonical work merge, or
  automatic Discovery integration. Stage 3 now projects selected Wikidata
  properties into a separate review graph.
- SQLite migration tests use temporary databases; no ignored runtime database
  was migrated or inspected for this work.

## Stage 3 relationship graph follow-up (2026-12-23)

- The graph stores provider QIDs and candidate record matches, not canonical
  work identities. Duplicate or ambiguous candidate matches remain separate;
  no automatic record merge or Discovery integration is performed.
- Only seven selected Wikidata properties are mapped to local relation types.
  Source property IDs remain attached, and the `P361` part-of mapping may be
  broad; treat normalized types as review candidates, not verified semantics.
- New relationships inherit `UNVERIFIED` and start `pending`. The review API is
  present, but there is no user-facing review queue/UI or cross-provider
  corroboration yet. Rejected edges are excluded from traversal.
- The additive schema-5 claim projection is covered with a temporary database;
  the user's ignored runtime database was not migrated. Live Wikidata
  availability and real-catalogue graph coverage remain unknown.

## Stage 0 knowledge-intelligence audit (2026-12-23)

- `lists/manga/list.md` has 782 non-comment records. Independent NFKC,
  casefold, punctuation/whitespace normalization found 781 distinct canonical
  strings, while existing handoff notes report 780 parsed entries. Reconcile
  the actual production parser result before assigning permanent IDs.
- Audit review found one duplicate normalized canonical title and six
  cross-record normalized label collisions; 10 records also repeat normalized
  aliases internally, and 165 one-token titles are flagged as broad ambiguity
  review candidates. These are preserved in `CATALOGUE_AUDIT.csv`; none should
  be auto-merged or rejected solely by heuristic.
- Alias type, language/script, source, medium, edition, and external-ID fields
  are absent from the source-list structure. Missing original-language titles
  and wrong aliases cannot be reliably counted from the text alone.
- Provider policies and numeric limits can change. Recheck primary terms/docs
  before implementation; do not bulk-harvest AniList, use Reddit without
  current API approval, or use licensed providers without the appropriate
  access.

## 2026-12-23 audit remediation follow-up

- The root archives were removed from the current branch without inspection,
  but prior Git commits may still contain them. No history rewrite was
  performed. Rotate any credentials that may have been stored there and
  request provider-side/history purge separately if required.
- The exact result of the user's earlier live TorBox run remains unknown because
  its original progress journal and account state are unavailable here. Check
  TorBox by info-hash before retrying or cleaning up that run.
- A new `submission_outcome_unknown` journal record intentionally blocks
  subsequent submissions until an operator verifies whether TorBox accepted
  the request and repairs/reconciles the journal.

## 2026-12-22 title knowledge collection blocked by network

- The new `title-knowledge` command is implemented and its parsing, checkpoint,
  alias matching, source provenance, and resume behavior are covered by mocked
  tests. Its live Wikidata endpoint probe could not resolve
  `query.wikidata.org` in this environment, so no title facts were fetched and
  no complete knowledge file exists yet.
- Run `./start.sh title-knowledge` on a network-enabled host to populate the
  configured list. Output remains explicitly unverified until QID matches are
  reviewed. The command does not query AniList in bulk, torrent indexes, or
  TorBox.

## 2026-12-22 Discovery knowledge limits

- Lifecycle data currently comes only from AniList. A confident match does not
  verify translation/release availability, and status/counts can be stale or
  differ from other catalogues.
- Manga filename parsing uses conservative explicit chapter/volume markers.
  Special `x`/`y`/`z` chapter suffixes and fractional chapters are deliberately
  not counted as ordinary sequential chapters; unnumbered chapters and other
  naming dialects may remain unclassified.
- Discovery still has no feedback-trained ranker or independently validated
  scanlation-group reputation dataset. Group names, uploader labels, and
  cross-index sightings must not be treated as proof of authenticity or quality.
- The applied source interpretations and their limits are documented in
  `INTELLIGENCE_KNOWLEDGE.md`. No live data scan was run for this update.

## 2026-12-22 review disposition

- Fixed discovery torrent-URL SSRF exposure with HTTP(S), public-address, and
  redirect validation; legacy Nyaa downloads now reject off-origin redirects
  before following. Residual DNS-rebinding risk remains because standard
  library resolution is not pinned to the connection; see `SECURITY-REVIEW.md`.
- Fixed archive evidence binding for newly inspected torrents. Older cache
  entries without `info_hash_verified=true` fail closed and need reinspection.
- Fixed TorBox check-cached response association: returned file-list metadata
  must match the requested hash, including in the fallback request path.
- Fixed managed queue scope so unapproved manifest rows are excluded.
- Added an explicit English-likely submit override while keeping it labeled
  unverified. It remains excluded from automatic tagging in the regular submit
  and tag-sync workflows; explicitly confirmed Lazy Mode can include and tag
  selected English-likely and unknown-language rows. No independent manga
  language-verification provider has been added.
- Fixed stale test fingerprint expectation. The prior full offline suite passed
  107 tests; Lazy Mode coverage is recorded in `TEST_RESULTS.md`.
- Historical operational issues below (Prowlarr HTTP 400s, AnimeTosho DNS, and
  full-list scan caveats) remain uninvestigated by this review.

## 1. AnimeTosho DNS failure

The anime smoke test recorded repeated:

```text
URLError: [Errno -2] Name or service not known
```

for `feed.animetosho.org`.

This appears to be external DNS/network availability, not an application
crash. Discovery correctly continues and records the error. A future agent
should verify DNS and consider adding AnimeTosho to the doctor health checks.

## 2. Mixed-title search noise — mitigated and bounded-live-validated

Text search endpoints can return unrelated titles for ambiguous queries. Commit
`7c458ef` adds a title/alias gate before torrent inspection and planning, and
records per-source unique rejection counts. Unit/workflow tests pass. A fresh
five-title anime scan rejected 248 unrelated candidates before inspection and
planning while retaining a five-entry review-only plan.

The full 780-title scan later exposed a false positive: an unrelated adult
release containing the word “real” was selected for the one-word work *Real*.
Commit `e234f67` now requires single-word matches near the release-title prefix;
`3deec44` bumps the title-filter version to 3 so previous checkpoints cannot be
silently reused. Regression tests pass. A corrected full-list revalidation was
interrupted at operator request after 30/780 titles; its checkpoint is isolated
at `/tmp/opencode/discovery-manga-production-full-titlefilter-v3-20261205`.
No completed v3 report exists. The version-2 plan remains audit-only, not a
current production plan. Matching still needs false-negative review on
unambiguous one-word manga titles.

## 3. Small smoke scans overwrite media discovery outputs

Discovery writes outputs to the fixed media directory:

```text
database/discovery/manga/
database/discovery/anime/
```

A small smoke scan can replace the current `REPORT.md`, `selected_plan.csv`,
and other final files for that media. It preserves old scan state backups, but
not necessarily every prior report file.

Use `discover --output-dir` for isolated scans; it stores checkpoints/reports
separately and skips shared catalogue sync. The default remains the
dashboard-compatible shared directory, so back it up before any scan intended
to replace the current production outputs. Never assume a smoke plan is the
production plan.

## 4. Empty manga plan

The latest manga smoke plan is empty. Tag Sync correctly refuses to operate on
it. Do not run live manga Tag Sync or discovery-plan submission until a
reviewed, non-empty manga plan exists.

## 5. Runtime state is ignored

`database/`, `cache/`, and `auth/` are ignored by Git. Git commits do not
capture runtime progress, catalogue state, queue state, credentials, or
discovery outputs. Always inspect the live filesystem.

## 6. Discovery takes a long time

A 377-title scan exceeded the 120-second harness timeout and was later stopped
at 23 completed titles. The checkpoint is resumable. A long scan should run in
the background with a log and should not be duplicated.

The production manga list has 782 non-comment rows / 780 unique parsed titles.
The operator-directed full scan completed 780/780 in 11,290.51 seconds and
produced 13,204 candidate rows and seven selected review rows. Output:
`/tmp/opencode/discovery-manga-production-full-archive-anilist-20261205`; log
is the same path with `.log` appended. This used title-filter version 2 and is
stale relative to the version-3 false-positive fix; do not promote its plan.
Detailed results and next steps are in `AI_HANDOFF.md`. A deterministic
50-title subset is committed at `lists/manga/test-list.md` for future bounded
tests. The latest 50-title scan after the archive rule selected two review-only
`One Piece` rows with cache-verified direct `.cbz` trees. Its original six
AniList HTTP 404 rows are historical; the post-fix rerun recorded six normal
`no_match` outcomes and zero AniList errors (see issue 9).

A version-3 run was stopped after 30/780 titles at the operator's request; do
not resume it. The operator requested any future scan work be done in 25–50
title batches. See `AI_HANDOFF.md` for exact checkpoint and log paths.

The first 50-title run exposed unrelated results for the one-word title
`Stalker`. Commit `9e7003b` tightened handling when a compound alias
disambiguates a one-word title. The rerun rejected 31 `Stalker` candidates and
produced none for that entry. Continue checking for false negatives on other
ambiguous titles.

## 7. Manga archive packaging validation

Commit `43835db` permits manga plans only when an inspected torrent file list
has direct `.cbr` or `.cbz` files. Commit `c7ac19a` additionally requires the
CSV evidence to match the local inspected file-tree cache at submission and
Tag Sync boundaries, and validates a submission magnet against the same hash.
Generic `.zip`, `.rar`, `.7z`, PDF, and uninspected/unknown packaging are
rejected without extracting archives. This applies to Discovery and legacy
manga export.

The fresh 50-title validation is bounded and does not establish full-list
recall. It selected two English-likely, review-only One Piece releases; neither
is eligible for automatic Tag Sync. The default Discovery inspection cap is
five candidates per title, so some results may remain unverified and be
excluded; increase `--max-inspect` (up to 25) when needed. Keep using the
committed test list and isolated output.

The 762-row legacy manifest has been re-attested at the operator's direction;
original columns, approvals, and review reasons were preserved and a backup
created. Of 609 approved rows, 520 rows across 516 hashes have compliant
cached trees; 40 have unsupported packaging and 49 lack valid cached trees.
No magnet/hash mismatches were found. A cached-only submission dry-run reports
zero eligible rows because all 516 compliant hashes are already in the
completion journal. The separate shared Discovery plan is empty and Tag Sync
remains fail-closed.

## 8. Live safety boundary

Live authorization was granted during the original session, but it must not be
assumed in a future session. Confirm before submissions, tag changes, queue
control, deletions, or stale-tag cleanup.

## 9. AniList no-match status — corrected

The 50-title report recorded six HTTP 404s from AniList. A later targeted probe
returned the GraphQL `Not Found` response with `data.Media=null`, which
represents a normal no-match. The original bodies were not saved, so the six
historical rows cannot be classified retrospectively. Commit `e4fcca9` handles
only that exact response as no-match and keeps unexpected 404 payloads as
errors; `d2ba2c6` fixes query-attempt counts. A follow-up 50-title scan
confirmed six `no_match` AniList entries, 63 query attempts, and zero AniList
errors. The old report remains historical; latest output:
`/tmp/opencode/discovery-manga-test-list-anilist-no-match-20261205`.

## 10. One transient Prowlarr timeout in bounded manga scan

In the latest 50-title revalidation, `Prowlarr:Nyaa.si` had one
`partial_error` row for A Town Where You Live with two timed-out alias queries.
Its other 49 title rows succeeded, as did native Nyaa, Tokyo Toshokan, Sukebei,
and Prowlarr:Sukebei. The affected title took 266.2 seconds; its planned result
was unchanged because the other sources still returned candidates. This is one
observed timeout, not yet evidence of a persistent Prowlarr outage.

## 11. Full manga scan: Prowlarr errors and stale false-positive plan

The full 780-title scan had 68 `error` rows for `Prowlarr:Nyaa.si` (146 HTTP
400 query failures) and one Nyaa `partial_error` TLS timeout for The Shadow
Over Innsmouth. AniList returned 693 `ok`, 87 `no_match`, and no errors;
Prowlarr:Sukebei, native Sukebei, and Tokyo Toshokan each completed 780/780.
One `KeyError: cache_hits` was also recorded for Devilman Crybaby when the
Prowlarr error path was followed by a successful query. Commit `e234f67` fixes
that telemetry/aggregation bug and adds a regression test. The underlying
HTTP 400s remain unexplained.

The seven selected rows in that scan were all `approved=review` and
`english_likely`; all had direct `.cbz`/`.cbr` evidence verified against
`cache/intelligence-torrent-files`, but Tag Sync eligibility was zero. One row
for *Real* was an unrelated adult release matched by the common word “real”.
The title-prefix fix is covered by tests. A v3 full-list revalidation was
stopped at 30/780 and produced no completed report; no scan output was copied
to the shared plan and no TorBox action occurred. Full test suite after the
code fixes: 97 passed.

## 12. User-reported wrong-title selections and unknown live-run outcome

The user supplied output from a later 780-title run showing multiple clearly
unrelated or merely related-work selections, followed by a confirmed live
Lazy Mode batch and a TorBox request timeout. The pasted output does not
establish which final submissions or tag operations succeeded. The discovery
reports, submit progress journal, and TorBox state for that run are not present
in this checkout; inspect the original runtime and account before attempting
resume, retry, or cleanup. Do not assume the previous commit's historical
"no live TorBox action" statement applies to this separately reported run.

This checkout's source previously changed every selected-plan row to
`approved=yes` before showing one batch-level confirmation. Lazy Mode now asks
for an individual requested-title/release-title decision (default no), writes
only accepted rows to a separate fingerprinted plan, and keeps the original
Discovery output unchanged. This mitigates unattended false positives but does
not fix the heuristic title matcher; candidate selection still requires
individual review and production acquisition is not safe to run unattended.

## 2026-12-23 Stage 6 follow-up

- The parser now rejects oversized and malformed torrent file trees rather
  than returning a potentially incomplete subset. This closes the known
  silent-truncation ambiguity at the parser boundary.
- Still unresolved: torrent metadata paths and file names are untrusted
  descriptive evidence, not proof that archive contents are readable, safe,
  complete, or correctly titled. No archive extraction or content inspection
  is performed. Existing cached file trees remain subject to their historical
  verification marker and hash checks.
- Still unresolved: the earlier live TorBox batch must be reconciled from its
  original runtime journal and account state before any retry. This code change
  does not resolve that operational uncertainty.

