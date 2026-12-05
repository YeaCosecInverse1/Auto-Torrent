# Known Issues and Risks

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

The filter is validated only on this bounded sample. Matching is intentionally
conservative; review for false negatives before applying it to a full list. Do
not interpret `inspected` as `selected` or `submitted`.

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

The production manga list currently has 782 entries. Only its first 25 were
scanned in an isolated run; the remaining entries are pending operator
confirmation because an earlier instruction capped the long scan at 20–25.
That prefix scan also saw three AniList GraphQL HTTP 404 responses; other
sources continued.

## 7. Live safety boundary

Live authorization was granted during the original session, but it must not be
assumed in a future session. Confirm before submissions, tag changes, queue
control, deletions, or stale-tag cleanup.
