# Nyaa Manga Finder & Safe TorBox Submitter (v3.0)

Python 3.10+, standard library only. Drop-in upgrade for `run.py` — fully backward-compatible with `v2.x` `state/candidates.json` and `progress.json`.

## What's New in v3.0

1. **Coverage-First, Size-Second Ranking (`--rank-mode coverage`, default):**
   - Inside every edition bucket (`bw:standard`, `bw:deluxe`, `bw:omnibus`, `bw:perfect`, `color:*`), Tier 1 picks the **highest volume coverage** first (preferring v1-start, most unique volumes, fewest gaps, furthest chapter reach) and breaks ties by **largest file size**.
   - Pass `--rank-mode size` anytime to revert to `v2.2` pure-size sorting offline.
2. **Inside-the-Torrent File-Tree Inspection:**
   - Queries TorBox `POST /v1/api/torrents/checkcached?format=object&list_files=true` on top valid candidates to count actual internal `.cbz`/`.pdf` volumes & chapters (solves unnumbered packs like `Ajin (2014-2021)` beating partial larger packs).
   - For uncached ambiguous ties, safely fetches up to 3 `.torrent` files (`<= 512 KiB`, same-origin enforced) and extracts file lists via stdlib bencode.
3. **3-Tier Catch-Up Waterfall + Conditional Newest-First Pass (`s=id&o=desc`):**
   - **Tier 1 (`primary`):** Best volume base pack (plus `backup_high_seeders` if uncached & `< 5` seeders).
   - **Tier 2 (`addon_range`):** Trailing multi-volume (`v21-22`) or multi-chapter (`c231-235`) packs extending Tier 1, ranked by reach then largest size.
   - **Tier 3 (`addon_single`):** Trailing individual volume (`v23`) or single-chapter (`c231`, `c232`) torrents per number, picking the largest size for each.
4. **Partial Single-Volume Guard:** Non-v1 or single-volume partials (`Volume 01`, `v15`) are classified `single_unit` and held as `approved=review` (or dropped with `--drop-single-partials`).
5. **Python 3.14 Fix:** Properly closes `HTTPError` responses to eliminate `ResourceWarning`.

## Quick Start

```bash
# 1. Verify all 20 offline unit tests pass
python3 -m unittest -v test_nyaa_manga_finder.py

# 2. Enrich an existing v2.2 ./OutPut folder with Pass 3 + file-tree inspection (no full re-scrape!)
python3 run.py fetch manga-clean.txt -o ./OutPut   --resume --refresh-coverage --torbox-check   --torbox-key-file "./torbox.api.txt"

# Or start a fresh full fetch
python3 run.py fetch manga-clean.txt -o ./Manga-v3-Out   --torbox-check --resume   --torbox-key-file "./torbox.api.txt"

# 3. Export 3-Tier Waterfall (offline, instant)
python3 run.py export ./OutPut   --batches --split-cached-batches --with-notes

# Optional: auto-approve healthy trailing add-ons, or drop standalone single-volume partials
# python3 run.py export ./OutPut --approve-addons --drop-single-partials --with-notes

# 4. Dry-run & Submit to TorBox (add --include-addons to also submit approved trailing add-ons)
python3 run.py submit ./OutPut
python3 run.py submit ./OutPut --execute --mode cached-only --check-mylist --torbox-key-file "./torbox.api.txt"
python3 run.py submit ./OutPut --execute --mode queue-uncached --max-uncached 50 --check-mylist --torbox-key-file "./torbox.api.txt"
```
