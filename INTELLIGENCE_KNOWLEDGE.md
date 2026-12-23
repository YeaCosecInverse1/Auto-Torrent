# Discovery intelligence: evidence and limits

This is a maintained evidence register for Discovery and the separate
checkpointed `title-knowledge` command. It is not an exhaustive catalog of
manga groups, torrent trackers, or release lore. Discovery stays deterministic
and uses public metadata plus verifiable local evidence; no local language
model or torrent-network scraping is required for title enrichment.

## What the evidence can say

- **Series lifecycle is not acquisition coverage.** AniList defines
  `FINISHED`, `RELEASING`, `NOT_YET_RELEASED`, `CANCELLED`, and `HIATUS`.
  `CANCELLED` means ended before completion; `HIATUS` is paused and may resume.
  AniList's `chapters` and `volumes` are catalogue counts, not a guarantee that
  translated chapters or torrent files exist. The report therefore displays
  lifecycle separately from observed coverage, and only uses status from a
  confident title match.
- **Coverage has different strengths.** A title such as “complete” or a
  chapter range is a release claim. A checked torrent file list is stronger
  evidence for included files, but still does not establish language quality,
  accurate translation, or a complete narrative. Hash identity and supported
  manga archive checks remain independent gates.
- **Tracker swarm counts are snapshots.** BitTorrent BEP 48 defines scrape
  results such as `complete` and `incomplete` as counts reported by a tracker.
  They are not a global, permanent availability measure. Seeders help estimate
  current availability but do not prove a torrent is healthy or authentic.
- **Filename conventions are useful but not universal.** The community
  [Manga Filename Scheme](https://github.com/Daiz/manga-naming-scheme) uses
  explicit volume and chapter ranges, and `x`/`y`/`z` suffixes for special or
  subchapter numbering. Discovery counts explicit ordinary chapter ranges,
  including the scheme's `d` prefix for four-digit chapters, but excludes
  special-suffixed chapter numbers from regular sequential coverage. Other
  naming dialects and unnumbered chapters may remain unclassified.
- **Uploader/group names are not quality proofs.** Group reputation lists are
  incomplete, change over time, and can be copied into unrelated releases.
  Discovery does not infer a manga group's trustworthiness from its name.
  Cross-index sightings, trusted/uploader labels, and release quality tags stay
  secondary signals; they do not override file inspection, language review,
  or exact-hash checks.
- **Bulk title reference uses Wikidata, not AniList.** The `title-knowledge`
  command queries exact case-insensitive labels/aliases in small,
  checkpointed batches and stores only selected CC0 structured fields:
  instance/type, author/creator, series, adaptation/sequence links, genre,
  publication date, language, country, and publisher. Each QID is a candidate,
  not an automatic identity assertion; unmatched titles remain explicit.
  Facts are limited to what Wikidata contributors have entered and may be
  missing, stale, or contradictory.
  The provider adapter stores selected claims and query outcomes in the
  existing SQLite catalogue with QID/source URL, retrieval time, schema
  version, and `UNVERIFIED` evidence state; it does not persist full SPARQL
  payloads. A timeout is recorded separately and never removes older claims.
- **Relationship paths remain evidence, not canonical links.** Selected
  Wikidata relation properties are projected into a directed graph while the
  original property ID, source claim, QIDs, and evidence state remain attached.
  Traversal is depth/node/edge bounded and cycle-safe; ambiguous catalogue
  matches are returned as separate review candidates. New edges start pending
  and unverified, and rejected edges are not traversed.
- **Progress and adaptation claims stay source-scoped.** Typed claims distinguish
  original publication, official/fan translation, airing, torrent observation,
  and local verification; counts and dates are not combined across these scopes.
  Mapping claims preserve source/episode ranges, canon status, provenance, and
  review state. A missing mapping is `UNKNOWN`, not an invented chapter range.
  The current provider adapters do not yet supply these claims; this is a
  storage/validation contract, not an enriched catalogue.
- **Release-name parsing is explicit and conservative.** The offline
  `modules.release_parser` module uses one Unicode-aware tokenizer for its
  separate anime and manga parsers. Anime season/cour/episode, manga
  volume/chapter, special, edition, source, quality, language, batch, revision,
  release-label, and basic archive-format markers are exposed as text-derived
  signals. `coverage_from_text()` now uses these parsers while preserving its
  existing output contract. Bare numbers are reported as ambiguous rather than
  counted as episodes, volumes, or chapters; special/fractional manga chapter
  labels remain separate from ordinary sequential coverage.
- **Parsed release labels do not establish identity or contents.** A title
  candidate is only a best-effort lexical prefix, and a release-group label is
  not a trust or quality judgment. The parser does not inspect torrent file
  trees or archives, resolve titles against canonical catalogue identities, or
  treat an uploader's batch/complete label as proof of coverage. Its fixtures
  are offline examples, not evidence that every tracker or group's convention
  is covered.
- **AniList is not bulk-harvested.** AniList's terms prohibit data hoarding and
  mass collection. Its status and counts remain queried per title within the
  normal Discovery flow; this project does not build a persistent 780-title
  AniList dump.

## Sources

- [AniList Media API reference](https://docs.anilist.co/reference/object/media)
  — media status and catalogue fields.
- [AniList MediaStatus enum](https://github.com/AniList/docs/blob/master/docs/reference/enum/mediastatus.md)
  — lifecycle meanings.
- [Manga Filename Scheme](https://github.com/Daiz/manga-naming-scheme)
  — a community parsing convention, not a universal standard.
- [BitTorrent BEP 48](https://www.bittorrent.org/beps/bep_0048.html)
  — tracker scrape response semantics.
- [Wikidata Query Service](https://query.wikidata.org/)
  — CC0 structured-data lookup endpoint, used with throttled batches and
  source QIDs preserved in output.
- [Wikidata licensing](https://www.wikidata.org/wiki/Wikidata:Licensing)
  — structured data is released under CC0.
- [AniList API terms](https://github.com/AniList/docs/blob/master/docs/guide/terms-of-use.md)
  — prohibits hoarding and mass collection.
- [Nyaa source repository](https://github.com/nyaadevs/nyaa)
  — implementation reference; indexer/site fields remain source-reported data.

These references support cautious interpretation, not a claim that every
candidate has been independently verified. AniList remains the Discovery
lifecycle catalogue, while Wikidata supplies a separately sourced,
human-reviewable title/relationship reference. Neither proves translated
release availability, scanlation-group trustworthiness, or content-level
quality.
