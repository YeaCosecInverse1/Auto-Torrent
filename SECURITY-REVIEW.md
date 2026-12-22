# Security and Logic Review

Review date: 2026-12-22

## Scope and method

Reviewed discovery URL handling, torrent parsing and archive evidence, queue
scope, discovery-plan submission, score/report output, and the previously
failing fingerprint test. Validation was offline; no credentials were read and
no live TorBox action or discovery scan was performed.

## Findings and disposition

| Severity | Finding | Status and disposition |
| --- | --- | --- |
| Medium | Discovery accepted tracker-provided torrent URLs without validating the host or redirect destination, creating an SSRF risk; legacy Nyaa checked redirect origin only after fetching the redirected response. | Fixed: Discovery inspection accepts HTTP(S) only, rejects embedded credentials and non-public DNS results, and validates every redirect target. Legacy Nyaa now rejects off-origin redirects before following them. DNS validation and the subsequent connection are separate operations; strict protection against DNS rebinding would require pinning the resolved address during connection. |
| Medium | Torrent file paths were cached under the candidate's claimed info-hash without hashing the raw bencoded `info` dictionary; a TorBox batch fallback could also associate a response with the wrong requested hash. | Fixed: downloaded `.torrent` payloads are parsed only when their SHA-1 info-hash matches the candidate. TorBox file-list metadata is accepted only when its key or returned hash matches the requested info-hash, including single-item fallback. Archive attestations require cache records explicitly marked hash-verified. Existing cache entries without that marker are not trusted and must be reinspected. |
| Medium | Managed queue scope included every manifest hash, including `review` and rejected rows. | Fixed: only explicitly approved manifest rows, submitted hashes, and supervisor-evicted hashes enter managed scope. |
| Medium | Discovery-plan manga submission required `english_verified`, but the normal manga discovery path only produces `english_likely`, making the feature ineligible for normal results. | Fixed with a guarded opt-in: default submission still requires `english_verified`; `--allow-english-likely` explicitly includes likely rows and preserves that status in the generated manifest. It warns before preview, does not certify the language, and does not make the rows eligible for automatic manga tagging. |
| Low | A test expected a hard-coded manifest fingerprint that no longer matched its plan fixture. | Fixed: the test derives the expected fingerprint from the actual plan bytes. |

## Discovery enrichment

Candidate and selected-plan CSVs now include `score_evidence`, exposing the
language, swarm, cache, source-corroboration, quality, coverage, and packaging
factors used in ranking. Verified direct CBZ/CBR packaging adds a ranking
signal, and the ranking-version change invalidates checkpoints with older
selection decisions.

## Remaining limitations

- DNS is checked before a URL request and on redirects, but hostname resolution
  is not pinned to the socket connection; DNS rebinding is a residual risk.
- English-likely is not independent proof of language. The explicit override
  leaves rows labeled likely and does not enable automatic tagging.
- Previously observed operational issues in the handoff documents (including
  Prowlarr HTTP 400s and AnimeTosho DNS failures) were not investigated by this
  code review.
- This was a targeted source review plus offline tests, not a formal proof or a
  live-environment audit.

## Verification

- `python3 -m unittest discover -s tests -q` — 107 tests passed.
- `python3 -m py_compile auto_torrent.py modules/*.py tests/*.py` — passed.
- `git diff --check` — passed.
- No live TorBox mutation or external discovery scan was run.
