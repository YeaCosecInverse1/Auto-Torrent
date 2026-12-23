# Manga catalogue identity audit

**Audit date:** 2026-12-23  
**Source:** `lists/manga/list.md`  
**Source blob at audit time:** `12bb793754ad0effc7a2d165a37bbdc563b07d86`  
**Audited branch head:** `9adcedadb08d8e9672f4f4e7b55346f1856ea8a3`  
**Scope:** offline source-list inspection only. No source row was edited; no provider, indexer, archive, runtime database, or TorBox operation was used.

## Executive result

| Check | Result |
|---|---:|
| Non-comment source records | 782 |
| Distinct normalized canonical-title keys | 781 |
| Exact duplicate raw rows | 0 |
| Duplicate canonical-title groups | 1 |
| Cross-record normalized alias collision groups | 6 |
| Rows with redundant aliases inside the same row | 27 |
| Rows containing edition/release-style markers | 36 |
| Empty aliases in parsed records | 0 |

The catalogue parser correctly preserves all 782 source records independently. The 781 canonical-key count is not a reason to merge records: the single duplicate canonical group needs review.

## 1. Cross-record alias collisions

These six groups are already blocked from automated matching by Stage 12. The block is a safety measure, not a resolution.

### `21st century boys`
- Line 10: **20th Century Boys** contains alias `21st Century Boys`
- Line 11: **21st Century Boys** contains alias `21st Century Boys`

### `fullmetal alchemist`
- Line 217: **Fullmetal Alchemist** contains alias `Fullmetal Alchemist`
- Line 218: **Fullmetal Alchemist: Brotherhood** contains alias `鋼の錬金術師 FULLMETAL ALCHEMIST`

### `jujutsu kaisen`
- Line 315: **Jujutsu Kaisen** contains alias `Jujutsu Kaisen`
- Line 316: **Jujutsu Kaisen Modulo** contains alias `Jujutsu Kaisen ≡`

### `wake up sleeping beauty`
- Line 739: **Wake up, Sleeping Beauty** contains alias `Wake up, Sleeping Beauty`
- Line 743: **Wake up, Sleeping Beauty** contains alias `Wake up, Sleeping Beauty`

### `ohayou ibarahime`
- Line 739: **Wake up, Sleeping Beauty** contains alias `Ohayou, Ibarahime`
- Line 742: **Ohayou, Ibarahime** contains alias `Ohayou, Ibarahime`

### `wind breaker`
- Line 764: **Wind Breaker** contains alias `Wind Breaker`
- Line 765: **Wind Breaker (Korean manhwa)** contains alias `Wind Breaker`

**Interpretation and review notes**

- **21st Century Boys (lines 10–11):** line 10 includes the sequel title as an alias of *20th Century Boys*. Do not merge the works. This is a strong candidate for removing the sequel alias from line 10 after operator approval.
- **Fullmetal Alchemist (lines 217–218):** the anime title *Fullmetal Alchemist: Brotherhood* contains a mixed-script alias whose Latin segment normalizes to the manga title. Treat as an adaptation/title collision, not identity equivalence.
- **Jujutsu Kaisen (lines 315–316):** the symbol in `Jujutsu Kaisen ≡` is discarded by the current ASCII-oriented normalizer, collapsing the alias onto *Jujutsu Kaisen*. Keep *Jujutsu Kaisen Modulo* distinct; resolve by changing the alias or by a future identity-aware normalization rule, not by merging.
- **Wake up, Sleeping Beauty / Ohayou, Ibarahime (lines 739, 742, 743):** there are duplicate canonical/alias records for the same apparent work. Line 740 is a separate metadata-bearing variant row and should be reviewed alongside them before consolidation.
- **Wind Breaker (lines 764–765):** the generic English alias is shared by a Japanese manga and a Korean manhwa. Keep both records distinct and use their unambiguous titles/aliases.

## 2. Duplicate canonical identity

- **Lines 739 and 743:** both have canonical title `Wake up, Sleeping Beauty`.
- **Line 742:** `Ohayou, Ibarahime` is also a standalone canonical record, while line 739 already uses it as an alias.
- **Line 740:** `Wake up, Sleeping Beauty - Ohayou, Ibarahime` appears in two release-metadata forms (year and volume range). It is not safe to delete or merge based only on the text.

This is the only duplicate canonical normalized-key group in the 782 rows. The source list remains untouched.

## 3. Redundant aliases within individual rows

27 rows contain two or more aliases that collapse to the same normalized key. This is generally harmless for identity because they belong to one row, but it creates redundant search terms and makes manual review noisier.

Affected source lines: 9, 65, 104, 121, 131, 176, 177, 183, 196, 227, 237, 244, 325, 394, 423, 429, 449, 451, 464, 493, 592, 599, 624, 648, 666, 673, 706.

Examples include punctuation-only variants (`2001: A Space Odyssey` / `2001 A Space Odyssey`), edition-name punctuation variants, and repeated colored/digital-comics aliases. Do not bulk-delete aliases: some may reflect real indexer naming conventions even when the normalized key is identical.

## 4. Edition and release metadata mixed into identity aliases

36 rows contain one or more markers such as colored edition, omnibus, deluxe/perfect edition, volume range, season, digital, Kindle, or upscaled. Source lines:

- Line 12: 5 Centimeters per Second
- Line 19: A Couple of Cuckoos
- Line 30: A Silent Voice
- Line 38: Akira
- Line 104: Bleach
- Line 131: Chainsaw Man
- Line 145: Cross Game
- Line 176: Doraemon
- Line 177: Doraemon Long Tales
- Line 183: Dragon Ball Super
- Line 237: Golden Kamuy
- Line 313: JoJo's Bizarre Adventure
- Line 316: Jujutsu Kaisen Modulo
- Line 353: Levius
- Line 394: Monster
- Line 416: My Name Is Shingo
- Line 424: Nausicaä of the Valley of the Wind - Deluxe Edition
- Line 433: No Longer Human
- Line 444: Old Boy
- Line 455: Orochi
- Line 480: Planetes
- Line 516: Red Colored Elegy
- Line 531: Rurouni Kenshin - Digital Colored Comics
- Line 551: Shadows House (Colored Edition)
- Line 568: Slam Dunk
- Line 620: The Black Museum - The Ghost and the Lady
- Line 629: The Colour Out of Space
- Line 633: The Drifting Classroom
- Line 639: The Fantasie of a Stepmother Season 1
- Line 644: The Gamer - Season 1-4
- Line 654: The Kurosagi Corpse Delivery Service
- Line 666: The Promised Neverland
- Line 669: The Remarried Empress - Season 1
- Line 721: Tsurezure Children
- Line 740: Wake up, Sleeping Beauty - Ohayou, Ibarahime 2017-2018
- Line 777: Yokohama Kaidashi Kikou

These are not all errors. Some describe a distinct edition, some are packaging/release metadata, and some are useful search phrases. The current identity parser strips only clearly trailing year and volume metadata; it intentionally does not globally strip edition markers. Keep edition/format claims separate from work identity in any future model. In particular, do not turn a colored/omnibus/deluxe edition into a separate work or silently collapse it into a canonical work without a reviewed policy.

## 5. Recommended correction order

1. Keep all six collision groups quarantined.
2. Review the *Wake up, Sleeping Beauty* cluster (739–743) as one likely duplicate-record cleanup, including line 740's release-metadata row.
3. Remove or replace the misleading *21st Century Boys* alias on line 10 only after confirmation.
4. Resolve the *Fullmetal Alchemist: Brotherhood* and *Jujutsu Kaisen Modulo* normalization collisions without conflating adaptations/sequels with the base work.
5. Disambiguate the two *Wind Breaker* records with media-specific aliases.
6. Deduplicate same-row punctuation variants only after preserving any useful provider-search spelling.
7. Add explicit edition metadata fields or reviewed edition relations before changing edition-style aliases.

## Audit limits

This is a deterministic inventory of the source list using the repository's normalization rules, not external bibliographic verification. It does not establish whether every alternate title is official, whether an edition is complete, or whether two releases contain the same files. Those require sourced identity evidence and, for torrent coverage, hash-bound file-tree evidence. No production scan was run.
