# Production Handoff — Auto-Torrent v1

Last reviewed: 2026-12-23  
Branch: `main`  
Latest code-validation commit: `7abe4db9d05edeac769884ed5daa544c51c2cbb3`  
CI run: [#64 — Offline test suite](https://github.com/YeaCosecInverse1/Auto-Torrent/actions/runs/51274529712)

## Release decision

**PASS for supervised, approval-gated production use.**

GitHub Actions passed all four Python versions (3.10–3.13). Each version ran
190 offline tests and passed `compileall`. The engineering scope is frozen.
Do not create another feature stage or build the media-kind sidecar just to
delay the release.

This is not a claim that unattended bulk approval or autonomous TorBox
submission is safe. The application is designed around review and explicit
operator control.

## Safe operating path

1. Start with `./start.sh` and use the dashboard.
2. For a fresh manga acquisition, prefer **Lazy Mode** when its per-release
   confirmation flow is appropriate. It asks you to approve each
   requested-title/release-title pair; prompts default to **No**.
3. Review the exact work, edition, language confidence, coverage evidence,
   seeders, and file list. Do not approve a candidate merely because its title
   looks similar.
4. Manga acquisition candidates must have direct `.cbz` or `.cbr` files
   with hash-bound file-tree evidence. Unsupported, unknown, or unverified
   packaging remains excluded.
5. Run the dry-run preview and inspect the exact eligible hashes before any
   live action. Live TorBox submissions, tagging, queue control, and deletion
   remain separate operator decisions.

## Known boundaries

- The source list has 782 records: 372 contain explicit media hints, 410 have
  no recognized hint, and 46 contain multiple hint categories. These are text
  hints, not verified media classifications. Unknown/mixed rows need human
  review.
- Six cross-record alias collision groups remain quarantined from automated
  matching. Do not unquarantine them by guesswork.
- The offline suite does not verify current indexer availability, the local
  server's runtime data, archive byte integrity/readability, or live TorBox
  account state.
- A successful TorBox submission means the request was accepted; it does not
  mean the download has completed or that every archive is readable.
- Runtime `database/`, `cache/`, and `auth/` remain local/ignored state.
  Never overwrite or delete them as part of a code update.

## Engineering stop rule

No further engineering stage is planned. Fix only a reproducible defect found
during real supervised use, add a regression test, and rerun CI. Do not launch
another catalogue audit, full-list scan, sidecar project, or feature expansion
without a concrete operational reason.

No live TorBox mutation or local-server operation is authorized by this
handoff.