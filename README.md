# Auto-Torrent

Auto-Torrent is a terminal application for finding, reviewing, organising, and
submitting manga torrent candidates through TorBox.

It is designed to be safe for everyday use:

- the friendly dashboard is the normal starting point;
- discovery and submission previews do not change TorBox;
- live TorBox actions require a separate confirmation;
- local databases, caches, credentials, and reports stay on your machine;
- interrupted work can usually resume from saved progress.

> **New here?** Start with [`./start.sh`](#first-launch). You do not need to
> type Python commands.

---

## 1. What the application does

Auto-Torrent has four main jobs:

1. **Find candidates** from Nyaa, Tokyo Toshokan, optional Sukebei, and optional
   Prowlarr indexers.
2. **Inspect and rank candidates** using title aliases, language signals,
   chapter/volume coverage, quality hints, seeders, and torrent file lists.
3. **Let you review the plan** before anything is submitted.
4. **Manage TorBox work** in cache-first waves, with optional queue supervision
   for slow or stalled items.

The project also includes a separate **Discovery Intelligence** workflow. It
can compare sources, estimate manga volume/chapter coverage, produce a
reviewable `selected_plan.csv`, and update the local acquisition catalogue.
Discovery does not download media and does not submit torrents.

Release-name parsing shares Unicode tokenization across separate anime and
manga parsers. It counts only explicit episode, volume, and chapter markers;
bare numbers remain ambiguous, while group names and release labels remain
unverified text evidence.

### Important terms

| Term | Meaning |
| --- | --- |
| Candidate | A possible torrent returned by a source |
| Manifest | The older manga workflow's CSV of approved/review items |
| Selected plan | The newer discovery workflow's ranked, reviewable plan |
| Cached | TorBox can provide the torrent without using an uncached submission slot |
| Uncached | The torrent must be submitted to TorBox and may wait in a wave |
| Info-hash | The stable torrent identity used for exact matching |
| Manga tag | A per-account TorBox label; it is not a global cache label |

---

## 2. Requirements

- Linux or another Unix-like system with Bash
- Python 3.10 or newer installed on the machine
- Network access for the sources you choose
- A TorBox API key for live TorBox actions
- Prowlarr only if you choose to use Prowlarr

No Python packages are required. The application uses the Python standard
library.

---

## 3. First launch

From the project directory:

```bash
chmod +x start.sh
./start.sh
```

The launcher:

- checks that Python is available and new enough;
- creates missing runtime directories;
- protects local credential permissions;
- opens the organised dashboard.

To see launcher commands:

```bash
./start.sh help
```

### The dashboard

The dashboard uses a two-level navigation model:

| Main section | Submenu contents |
| --- | --- |
| **1. Batch Operations** | One guided Run / Resume Batch workflow, review queue, export and audit |
| **2. Discovery & Intelligence** | Discovery Intelligence and the sourced Title Knowledge Builder |
| **3. Library & Catalogue** | Acquisition Catalogue and non-destructive legacy import |
| **4. TorBox Operations** | Smart submitter/queue supervisor, selected-plan submission, tag reconciliation |
| **5. System & Configuration** | Doctor/cache tools, grouped settings, workflow guide |
| **6. Documentation & Help** | Operating guide and safety rules |

Choose a main section, then choose an action inside it. Every submenu has a
**0. Back** entry. Prompts use a consistent arrow cue, and long identity-review
lists show a compact progress bar. ANSI colour is disabled automatically for
non-interactive output and when `NO_COLOR` is set.

The banner shows useful status before every menu:

- credential readiness;
- fetched and submitted counts;
- catalogue counts;
- items waiting for review;
- queue capacity and recovery records;
- warnings and problems that need attention.

---

## 4. Recommended manga workflow

This is the normal beginner-friendly sequence.

### Step 1 — Choose your manga list

Open **1. Batch Operations → 1. Run / Resume Batch** in the dashboard.
It shows every list under `lists/manga/` and marks the configured default.

Your complete list can be `lists/manga/list.md`; a smaller curated list can be
used instead. Auto-Torrent does not silently replace your list.

### Step 2 — Fetch candidates

The wizard searches the configured source and can inspect TorBox cache state and
torrent file trees. It saves progress while it works.

If you press `Ctrl+C`, the current progress is saved. Run the same Batch Runner
again and select the same list. It automatically skips entries whose saved
checkpoint still matches the list and scan settings, then continues unfinished
or changed entries. You do not need a separate Lazy Mode or a separate resume
command.

### Step 3 — Export and rank

Export creates:

- `magnets.md`;
- `manifest.csv`;
- an audit report;
- cached and uncached batch files.

### Step 4 — Review

Open **1. Acquisition & Workflow → 4. Review & Triage Queue**. Check the
title, language, edition, coverage, seeders, and review reason. Approve only
releases you really want.

### Step 5 — Preview submission

Choose the TorBox submitter's dry-run option. Dry-run sends no submission
requests.

### Step 6 — Submit only after checking

Choose live submission only after reviewing the preview. The dashboard asks for
confirmation again before changing TorBox.

---

## 5. Discovery Intelligence

Discovery is useful when you want a more detailed cross-source plan.

From the dashboard choose **2. Discovery & Intelligence → 1. Discovery
Intelligence**. It asks:

1. `manga` or `anime`;
2. which list file to scan;
3. whether to include optional Sukebei results;
4. whether to use configured Prowlarr indexers;
5. whether to start the read-only scan.

The selected media type is enforced at source and candidate level. Nyaa and
Tokyo Toshokan use their manga/anime categories, Prowlarr receives the
corresponding Books/TV category restriction, and candidates with conflicting
source categories or clear audio/music/print/video signals are excluded before
torrent inspection. Discovery also requires a meaningful match between each
candidate title and the input title/aliases (plus confident AniList titles)
before file-tree inspection or coverage planning. When a compound input alias
disambiguates a one-word title, that broad one-word alias cannot alone admit a
candidate. Exact-ID SeaDex references are retained. Per-source title-filter
counts are recorded in `source_health.csv` and the report; these count unique
merged candidates rejected for that source.
Pipe-separated catalogue rows remain separate records even when their aliases
normalize to the same text. Auto-Torrent assigns a deterministic record ID,
stores source-line and alias provenance in the existing SQLite catalogue during
shared scans, and flags shared normalized aliases for review rather than
merging the records. IDs survive row reordering; editing a raw row creates a
new record while retaining the prior one as inactive. Isolated scans do not
update that shared identity store.
For manga acquisition plans (Discovery and legacy manga export), the inspected
torrent file list must contain direct `.cbr` or `.cbz` comic files. Generic
`.zip`, `.rar`, and `.7z` bundles, PDFs, and uninspected/unknown packaging are
excluded from the plan; archives are never opened or extracted.
TorBox submission and Tag Sync also require the verified-format fields to match
the locally cached inspected file tree for the same info-hash; the submitted
magnet must resolve to that exact hash. Older outputs or manually supplied rows
without matching evidence fail closed. For an older legacy manifest, use the
archive audit below to check whether its local cached file trees can safely
attest the packaging without losing review decisions.
Discovery torrent inspection only follows HTTP(S) links that resolve to public
IP addresses and rechecks redirect targets. Legacy Nyaa inspection requires
same-origin torrent URLs and redirects. Both paths verify the bencoded
info-dictionary hash against the candidate info-hash before caching file-list
evidence. Archive attestation also requires a cache record marked as
hash-verified; older cache records are intentionally not trusted and must be
reinspected or refreshed.
Candidate and selected-plan CSVs include `score_evidence`, showing which
language, swarm, cache, source-corroboration, quality, coverage, and packaging
signals contributed to each ranking.
`coverage.csv` and `REPORT.md` also distinguish AniList lifecycle status from
torrent coverage; only confident AniList matches contribute status claims.
See [`INTELLIGENCE_KNOWLEDGE.md`](INTELLIGENCE_KNOWLEDGE.md) for the sources,
filename interpretation, and evidence limits behind Discovery ranking.
Discovery does not classify arbitrary list entries perfectly, so mixed lists
should still be reviewed; the dashboard now makes the list choice explicit
instead of silently using a different built-in list.

### Build a title knowledge reference

To gather openly licensed structured facts and related-work links for each
record in `lists/manga/list.md`, run:

```bash
./start.sh title-knowledge
```

This uses exact case-insensitive label/alias matches from Wikidata's CC0
structured data. Candidates remain **unverified** because titles can be
ambiguous; review the QID and description before treating a match as the same
work. The checkpointed JSON is written to
`database/discovery/knowledge/title_knowledge.json`, with source QIDs, related
entities, queried fields, and a progress file. It does not search torrent
indexes, download media, or contact TorBox.

The run also writes minimal, provenance-bearing claims and fetch outcomes to
`database/manga/manga_catalogue.sqlite3`, after syncing the source records into
the identity catalogue. Candidate QIDs and related facts are stored as
`UNVERIFIED`; a no-match is an observation, not proof the work does not exist.
Provider errors are recorded without deleting earlier claims. Full provider
response payloads are not retained.

Other modules can traverse the persisted review graph with
`modules.catalogue.traverse_knowledge_relationships(db_path, record_id)`.
Traversal limits are configurable; returned provider IDs and catalogue-record
matches remain evidence candidates, not merged identities or verified works.

Source-specific progress and adaptation claims use the existing evidence store.
`modules.catalogue.get_knowledge_progress(db_path, record_id)` returns each
provider claim separately; absent progress or chapter-to-episode mappings are
reported as `UNKNOWN`, never inferred from title similarity or torrent labels.
These claims can be reviewed with `review_knowledge_claim`; review does not
change the source evidence or mark it verified.

Use `--max-titles 25` to build a resumable partial reference, then rerun the
same command to continue. The default request batch is 10 titles, with a
six-second minimum between Wikidata requests, including paginated/retried
requests. Existing checkpoints are matched to the input-list hash; `--refresh`
preserves the old output as a timestamped backup before rebuilding. AniList
data is not bulk-copied: AniList's API terms prohibit hoarding or mass
collection, so its status lookups remain limited to ordinary Discovery
queries.

The strict native-source choice is:

```text
Nyaa + Tokyo Toshokan
```

The direct launcher also works:

```bash
./start.sh discover
```

For an explicit manga scan without optional sources:

```bash
./start.sh discover manga --no-sukebei --no-prowlarr
```

For a direct anime scan:

```bash
./start.sh discover anime
```

For a bounded/test scan that must not replace the shared production reports:

```bash
./start.sh discover manga lists/manga/test-list.md \
  --output-dir /tmp/opencode/discovery-manga-smoke
```

`lists/manga/test-list.md` is the reusable 50-title random sample for upcoming
manga tests. Reuse it unless a different test set is explicitly requested.
An isolated output directory stores its own checkpoint and reports and does not
sync the shared manga catalogue. Without `--output-dir`, Discovery preserves the
standard `database/discovery/<media>/` output used by the dashboard and existing
review/submission workflows.

### Lazy Mode: complete Discovery-to-TorBox workflow

Choose **1. Acquisition & Workflow → 1. Lazy Mode**. It asks for the manga
list, then runs Discovery
and ranking across the native sources and (enabled by default) supplementary
Sukebei/Prowlarr sources; you can turn the optional sources off at their
prompts. Unknown-language candidates are included in ranking for review.
Lazy Mode then asks you to verify each requested-title/release-title pair
with Enter defaulting to **yes**, `n` keeping the row unapproved, `a` approving all remaining eligible rows, `<` undoing the most recent approval, and `q` stopping review. Only approved pairs are written
to a separate reviewed plan, leaving the original Discovery output unchanged.
You do not need to run Discovery separately first. A failed or cancelled
Discovery run never falls through to a previously saved plan.

Only ranked `selected_plan.csv` rows that pass hash-verified direct CBZ/CBR
evidence checks are eligible; the per-release identity review is required
because title matching can still include related works or false positives.
Lazy Mode does not approve every raw search result or bypass archive validation.
English-likely and language-unknown rows can be included in this explicitly
confirmed flow, remain labeled unverified, and are not independently
language-verified. Known non-English candidates remain excluded by Discovery's
planner.

After the reviewed-plan dry-run preview, a separate explicit confirmation
starts live TorBox actions. Cached items are handled first. Uncached submissions
are sent sequentially up to the configured **X uncached submissions per Y minutes**
(`max_uncached` and `cooldown_minutes` in Settings); further waves wait for
that cooldown. The configured queue supervisor/drain settings apply, and manga
tagging runs concurrently with submissions with progress saved. If a run stops
early, run Lazy Mode again to resume unfinished rows. A successful submission
pass means TorBox accepted the requests; queued downloads may still be running.

The **Fresh Batch Wizard** remains available at **1. Acquisition & Workflow
→ 5. Fresh Batch Wizard**.

### Discovery output

Results are written under:

```text
database/discovery/manga/
database/discovery/anime/
```

Important files:

| File | Purpose |
| --- | --- |
| `REPORT.md` | Human-readable results, warnings, and decisions |
| `selected_plan.csv` | Ranked reviewable acquisition plan |
| `candidates.csv` | Merged candidates and source evidence |
| `coverage.csv` | Coverage and denominator information |
| `missing_units.csv` | Missing chapters, volumes, or episodes |
| `source_health.csv` | Source success, errors, result counts, and cache hits |
| `manifest.csv` | Review-only candidate export |
| `scan_state.json` | Full resumable scan state |
| `scan_progress.json` | Small live progress/status file |

Discovery resumes completed titles only when the list and options still match.
`--refresh` refreshes HTTP metadata while keeping parsed torrent file trees.
`--no-resume` starts a fresh scan and preserves the previous state as a backup.

### How to read coverage

- **Strong evidence** means structured metadata or a torrent file list supports
  the coverage claim.
- **Title-only evidence** means the release name claims coverage but the files
  were not confirmed.
- **Unknown / observed-only** means no trustworthy denominator was available.

Coverage is helpful evidence, not a guarantee that every file is perfect or
that every special, bonus, regional edition, or extra is included.

---

## 6. TorBox submission

The normal submit command is a dry-run:

```bash
./start.sh manga submit
```

Live submission requires `--execute`:

```bash
./start.sh manga submit --execute
```

To repeat waves automatically:

```bash
./start.sh manga submit --execute --repeat
```

Default wave settings are usually:

- up to 55 uncached torrents per wave;
- 65 minutes between waves;
- cached items handled first;
- progress stored in a resume journal.

For the newer discovery plan, preview first:

```bash
./start.sh manga submit --from-discovery-plan
```

Then submit the reviewed English-verified plan:

```bash
./start.sh manga submit --from-discovery-plan --execute
```

Manga Discovery currently marks language from release evidence as
`english_likely`; it does not have an independent manga-language verification
provider. The default submission path therefore fails closed for those rows.
After personally checking a dry-run, an operator may explicitly include them
with `--allow-english-likely`. This does not mark them as verified and does not
make them eligible for automatic manga tagging:

```bash
./start.sh manga submit --from-discovery-plan --allow-english-likely
./start.sh manga submit --from-discovery-plan --allow-english-likely --execute
```

The discovery plan and the older approved manifest are different selection
files. Do not assume that one is a replacement for the other.

### Recheck an older legacy manifest

Manifests created before archive attestation can be checked against the local
inspected torrent file-tree cache:

```bash
./start.sh manga archive-audit
```

This command is read-only by default and makes no TorBox calls. After reviewing
the counts, `--apply` explicitly writes the cache-backed archive fields to the
manifest, preserves all approval/review decisions, and creates a separate
backup. Rows with missing trees or unsupported packaging remain unverified and
blocked by the submission and Tag Sync gates:

```bash
./start.sh manga archive-audit --apply
```

For long-running work, use a persistent terminal session such as `tmux`.

---

## 7. Queue supervisor

The queue supervisor helps manage active TorBox downloads. It can:

- maintain the configured number of active slots;
- separate short and long ETA items;
- identify stalled or unusually slow items;
- record recovery information;
- promote replacements where policy allows.

Preview actions:

```bash
./start.sh queue run --dry-run
```

Run live queue actions:

```bash
./start.sh queue run
```

The default scope is managed torrents. Be careful with `--all-account`, which
expands management to the entire TorBox account.

Queue operations can force-start or remove torrents according to the configured
policy. Always read the preview before enabling live queue management.

---

## 8. Manga tag reconciliation

The `manga` tag is an account-level label. It does not tag TorBox's global
cache, and no torrent is deleted by tag-sync.

Preview the current discovery selection:

```bash
./start.sh manga tag-sync database/discovery/manga/selected_plan.csv
```

Preview stale-label cleanup:

```bash
./start.sh manga tag-sync \
  database/discovery/manga/selected_plan.csv \
  --remove-stale-manga-tag
```

Apply only after reviewing the generated reports:

```bash
./start.sh manga tag-sync \
  database/discovery/manga/selected_plan.csv \
  --remove-stale-manga-tag \
  --execute
```

Matching uses exact normalized info-hashes, not fuzzy title or size matching.
Other TorBox tags are preserved. An empty or invalid selection is refused.

---

## 9. Credentials

Create the private credential directory and key file:

```bash
mkdir -p auth
chmod 700 auth
```

Put only the TorBox key in:

```text
auth/torbox.key
```

The launcher protects key-file permissions. Credentials are ignored by Git and
must never be pasted into tickets, logs, or chat.

Prowlarr is optional. If enabled, provide its key in:

```text
auth/prowlarr.key
```

The application can also use `TORBOX_API_KEY` and `PROWLARR_API_KEY`
environment variables.

If a credential may have been committed at any point, revoke or rotate it
immediately. Deleting a file in a later commit does not remove it from Git
history. Discovery stores only hash-only magnets so tracker passkeys are not
carried into its response cache or generated plans.

---

## 10. Settings

Open **5. System & Configuration → 2. Settings** in the dashboard.
Important settings include:

- default manga list;
- Nyaa or Prowlarr source;
- ranking and edition-bucketing mode;
- wave size and cooldown;
- add-on and backup inclusion;
- queue slot limits;
- long-ETA and stalled/slow thresholds;
- TorBox seed mode;
- credential paths.

The settings file is local runtime state:

```text
database/settings.json
```

It is intentionally not committed to the project repository.

Useful shell commands:

```bash
./start.sh settings
./start.sh settings --set source=nyaa
./start.sh settings --reset
```

---

## 11. Project data and privacy

The following directories are local-only and ignored by Git:

| Directory | Contents |
| --- | --- |
| `auth/` | API keys and private credentials |
| `database/` | Settings, manifests, progress, reports, catalogue, and scan state |
| `cache/` | Torrent metadata, HTTP cache, locks, and logs |
| `Context/` | Local operator/reference documents |

These directories are important application state. They are not disposable
source-code clutter and should be backed up separately.

The repository contains the application code, launcher, lists, and tests. It
does not require your personal database or credentials to be committed.
Malformed submission journals fail closed rather than being treated as empty.
If TorBox may have accepted a request whose response timed out, the journal
marks the outcome unknown and blocks retries until you check TorBox by
info-hash and reconcile the journal.

### Important local files

Under `database/manga/` you may see:

- `state/candidates.json` — fetched candidate state;
- `manifest.csv` — review/submission manifest;
- `progress.json` — submission progress;
- `manga_catalogue.sqlite3` — authoritative acquisition catalogue;
- `manga_catalogue.json` and `.md` — readable catalogue exports;
- `queue_state.json` — queue supervisor state;
- `slow.md`, `stalled.md`, and `completed.md` — queue reports;
- `tag_sync/` — tag reconciliation reports.

---

## 12. Health checks and troubleshooting

Run the doctor:

```bash
./start.sh doctor
```

It checks configured source connectivity, TorBox authentication, and local
cache information.

### “TorBox key is missing”

Create `auth/torbox.key`, put only the key inside it, and run the doctor again.

### “No current discovery plan”

Run Discovery Intelligence first, allow it to finish, and inspect:

```text
database/discovery/manga/selected_plan.csv
```

Live selected-plan submission intentionally refuses to continue without this
file.

### A scan stopped or was interrupted

Run the same workflow again and accept resume. Progress is saved per title.
Do not delete `database/discovery/` or `database/manga/state/`.

### Results include unrelated tracker entries

Public trackers are mixed-content services. Keep the selected media mode
correct, use the source controls, inspect file-tree evidence, and trust only
the candidates that survive the planner and manual review.

### A source is unavailable

The scan records source health and continues where possible. A source failure
does not prove that no release exists. Retry later or run the doctor.

### TorBox submission finished, but the supervisor keeps running

A completed submission wave means TorBox accepted the requests. It does not
mean the queued downloads have finished. After the last wave, the Queue
Supervisor may continue draining the account's active and queued downloads.

The supervisor uses managed scope by default. It only changes torrents whose
info-hashes are in the approved manifest, submission journal, or its own
eviction records. Other active TorBox downloads can consume account slots
without being eligible for the supervisor to modify.

Current strict queue safeguards:

- A managed torrent in a Checking state with an unknown/non-positive size and
  zero download speed receives a 15-minute no-progress grace period. After
  that, its magnet and state are saved to stalled.md before the supervisor
  attempts removal. Known-size checking and other protected states remain
  protected.
- When all active slots are occupied only by out-of-scope downloads while
  managed work is still queued, the supervisor waits five minutes by default,
  then exits with a blocker message. It does not pause or delete those
  out-of-scope downloads.
- Phase 3 checks previously slow items for a TorBox cache hit only. An
  uncached item remains recorded in slow.md; it is not re-added for another
  potentially multi-day download. Cached-only checks that return other errors
  are bounded to three attempts before being deferred for review.

The two timeout values are editable in Settings:
checking_unknown_size_timeout_minutes (default 15) and
unmanaged_blocker_timeout_minutes (default 5). Setting either value to
0 disables that watchdog. The older recover_slow_after_drain option now
means cache-only recovery, not uncached re-submission.

A controlled exit with queued items means the supervisor stopped waiting; the
items remain on TorBox. It does not mean those downloads completed. Inspect
queue_state.json, slow.md, and stalled.md before deciding what to retry
manually.

---

## 13. Importing older Manga Finder data

The current project preserves existing local state. Legacy imports should be
performed through **3. Library & Catalogue → 2. Import Legacy Data** in the
dashboard. The import workflow is designed to copy recognised data without
deleting the source directory.
The import workflow is designed to copy recognised data without deleting the
source directory.

Back up `database/` before a large import or migration.

---

## 14. Developer information

### Main files

| Path | Responsibility |
| --- | --- |
| `start.sh` | User-facing launcher and runtime checks |
| `auto_torrent.py` | Command routing |
| `modules/dashboard.py` | Interactive dashboard |
| `modules/manga.py` | Manga fetching, validation, review, and export |
| `modules/intelligence.py` | Cross-source discovery and planning |
| `modules/torbox.py` | TorBox API and submission workflow |
| `modules/queue_supervisor.py` | ETA-aware queue management |
| `modules/catalogue.py` | Persistent acquisition catalogue |
| `modules/review.py` | Review and approval helpers |
| `modules/registry.py` | Media plugin discovery |
| `modules/core.py` | Shared HTTP, hashing, logging, and atomic I/O |
| `tests/` | Offline regression tests |
| `lists/` | User input lists |

The media registry can discover future plugins under `modules/`. A plugin
implements the `MediaPlugin` contract and exposes a module-level `PLUGIN`
object.

### Testing

The project includes an offline `unittest` suite. It uses temporary data and
mocked clients; it does not require live TorBox changes. Developers can run the
suite from the project directory with the standard Python test runner.

---

## 15. Safety rules

1. Start with `./start.sh`.
2. Keep credentials private.
3. Treat `database/` and `cache/` as valuable local state.
4. Use dry-run before every unfamiliar live action.
5. Review manifests, plans, reports, and exact hashes.
6. Do not use `--all-account` casually.
7. Never assume a tracker category proves language or content.
8. Stop and investigate warnings instead of bypassing them.

Auto-Torrent is deliberately review-first: finding a torrent is not the same as
approving it, and approving it is not the same as submitting it.


## 16. Queue draining and download-preservation rules

A successful submission pass means TorBox accepted the requests. It does not
mean the torrent data has finished downloading.

Read the live counts this way:

- `active` is the number currently using TorBox download slots.
- `queued` is the work waiting for an active slot.
- A large `downloads ready` library count is not the remaining queue length.
- `in_account` in the submit summary means the hash was already present in the
  account; it is not a newly completed download.

The Queue Supervisor deliberately favors preserving partial downloads over
making the queue look faster:

- A torrent with **positive download speed is not deleted solely because its
  ETA is long** or because it exceeds the preferred Long-ETA count. The Long-ETA
  slot count is advisory. Such a torrent can occupy a slot for hours.
- A torrent at **0 B/s** is considered stalled only after its no-progress
  timeout. Before deletion, TorBox must confirm a tracker reannounce and the
  supervisor must observe another full polling interval without progress. If
  reannounce fails, the torrent is retained.
- Managed torrents in a recognized **Checking** state with non-positive size,
  0 B/s, and progress below 99.9% use a separate 15-minute default watchdog.
  The timer starts when this supervisor first observes the state. The magnet
  and reason are recorded before a delete is attempted. This watchdog does not
  apply to out-of-scope torrents; known-size Checking and other protected
  states remain protected.
- In managed scope, downloads outside the current manifest still consume
  TorBox slots but are not modified. If they block all slots, the supervisor
  reports the blocker and exits after its configured grace period. Queued work
  remains on TorBox.
- Phase 3 checks previously slow-evicted magnets for **cache hits only**.
  Uncached items are deferred to `slow.md`; they are not automatically
  re-added for another uncontrolled crawl.
- TorBox's delete operation removes a torrent from the account. A saved magnet
  in `slow.md` or `stalled.md` is a recovery reference, not a backup of the
  partially downloaded bytes or a promise that progress can resume.

The trade-off is intentional: positive-speed slow downloads may take a long
time, but the supervisor will not discard their progress just to promote another
item. Review `queue_state.json`, `slow.md`, and `stalled.md` before manually
retrying anything.
