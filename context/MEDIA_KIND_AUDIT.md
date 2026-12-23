# Manga source-list media-kind audit

**Audit date:** 2026-12-23  
**Source:** `lists/manga/list.md`  
**Source blob:** `12bb793754ad0effc7a2d165a37bbdc563b07d86`  
**Audited branch head:** `491fee11d555e313a3248eaa0fcf848b26efd66d`  
**Scope:** static inspection of explicit media words in source aliases and the existing matching pipeline. No classifications or source rows were changed.

## Executive result

| Measure | Rows |
|---|---:|
| Total source records | 782 |
| At least one explicit media hint | 372 |
| No explicit media hint | 410 |
| More than one fine-grained media-hint category | 46 |
| Anime marker, with no manga or film marker | 103 |

The media-hint counts below overlap. They are textual clues, not verified classifications. The video-game marker is restricted to the explicit phrase `video game`; generic title words such as “Mind Game” are not treated as media metadata.

| Explicit hint found in aliases | Rows |
| manga | 212 |
| manhwa | 5 |
| manhua | 0 |
| webtoon | 1 |
| anime | 139 |
| film | 43 |
| TV series | 5 |
| OVA | 6 |
| video game | 1 |
| comic/graphic novel | 2 |
| novel/light novel | 2 |
| guide/artbook | 2 |

## Why this matters in the current code

- `IdentityEntry` stores a canonical title, aliases, source-line provenance,
  year metadata, and ambiguous-alias keys. It has no authoritative
  `media_kind`, alias type, alias source, or edition relation.
- Discovery receives one run-level media argument (`anime` or `manga`).
  AniList search then queries that requested type for every source record.
- `_media_filter_reason` can reject a result using tracker/Prowlarr category
  IDs and release-title signals. That protects the candidate's apparent
  media category; it does not establish the intended media kind of the source
  identity record.
- A title row with an anime-only hint can therefore still be sent through a
  manga-mode lookup if it is present in the manga source file. A same-name
  manga adaptation may be relevant, unrelated, or unintended; the text alone
  cannot decide.

## Review queues

### Anime hint without manga or film hint

- Line 15: **86: Eighty-Six**
- Line 16: **91 Days**
- Line 26: **A Lull in the Sea**
- Line 27: **A Place Further Than the Universe**
- Line 37: **Akiba Maid War**
- Line 49: **Anohana: The Flower We Saw That Day**
- Line 52: **Aoi Bungaku**
- Line 60: **Asobi Asobase**
- Line 71: **Baccano!**
- Line 113: **Bobobo-bo Bo-bobo**
- Line 119: **Boogiepop Phantom**
- Line 126: **Casshern Sins**
- Line 138: **Clannad**
- Line 139: **Clannad: After Story**
- Line 141: **Code Geass**
- Line 143: **Cowboy Bebop**
- Line 149: **Cyberpunk: Edgerunners**
- Line 168: **Detroit Metal City**
- Line 170: **Devilman Crybaby**
- Line 186: **Durarara!!**
- Line 188: **ef: A Tale of Memories**
- Line 192: **Ergo Proxy**
- Line 194: **Eureka Seven**
- Line 198: **Fate/Zero**
- Line 204: **FLCL**
- Line 206: **Food Wars!: Shokugeki no Soma**
- Line 225: **Gankutsuou: The Count of Monte Cristo**
- Line 230: **Ghost Stories**
- Line 236: **Golden Boy**
- Line 247: **Haibane Renmei**
- Line 254: **Harem in the Labyrinth of Another World**
- Line 267: **High School DxD**
- Line 268: **Highschool of the Dead**
- Line 284: **Humanity Has Declined**
- Line 286: **Hyouka**
- Line 299: **Immoral Guild**
- Line 307: **Interspecies Reviewers**
- Line 321: **Kaiba**
- Line 326: **Katanagatari**
- Line 327: **Keep Your Hands Off Eizouken!**
- Line 328: **Keijo!!!!!!!!**
- Line 329: **Kemonozume**
- Line 332: **Kill la Kill**
- Line 341: **KonoSuba: God's Blessing on This Wonderful World!**
- Line 344: **Kubikiri Cycle: The Blue Savant and the Nonsense User**
- Line 347: **Kuuchuu Buranko**
- Line 348: **Kyousougiga**
- Line 349: **Laid-Back Camp**
- Line 366: **Lupin the Third: The Woman Called Fujiko Mine**
- Line 377: **Mawaru Penguindrum**
- Line 391: **Mobile Suit Gundam**
- Line 392: **Mobile Suit Gundam: War in the Pocket**
- Line 393: **Mononoke**
- Line 401: **Moribito: Guardian of the Spirit**
- Line 402: **Mouryou no Hako**
- Line 407: **Mushoku Tensei: Jobless Reincarnation**
- Line 440: **Now and Then, Here and There**
- Line 442: **Odd Taxi**
- Line 450: **Oniisama e...**
- Line 463: **Panty & Stocking with Garterbelt**
- Line 468: **Paranoia Agent**
- Line 475: **Peter Grill and the Philosopher's Time**
- Line 481: **Plastic Memories**
- Line 484: **Pop Team Epic**
- Line 489: **Princess Tutu**
- Line 493: **Psycho-Pass**
- Line 508: **Queen's Blade**
- Line 512: **Re:CREATORS**
- Line 513: **Re:Zero − Starting Life in Another World**
- Line 522: **Revolutionary Girl Utena**
- Line 524: **Robot Carnival**
- Line 529: **Run with the Wind**
- Line 532: **Rurouni Kenshin: Trust & Betrayal**
- Line 535: **Samurai Champloo**
- Line 536: **Samurai Flamenco**
- Line 538: **Sayonara, Zetsubou-Sensei**
- Line 548: **Serial Experiments Lain**
- Line 559: **Shirobako**
- Line 576: **Sonny Boy**
- Line 579: **Sound! Euphonium**
- Line 581: **Space Dandy**
- Line 587: **Steins;Gate**
- Line 594: **Super Cub**
- Line 607: **Tengen Toppa Gurren Lagann**
- Line 609: **Terror in Resonance**
- Line 610: **Texhnolyze**
- Line 618: **The Beast Player Erin**
- Line 632: **The Disastrous Life of Saiki K.**
- Line 634: **The Eminence in Shadow**
- Line 649: **The Great Passage**
- Line 665: **The Perfect Insider**
- Line 683: **The Tatami Galaxy**
- Line 684: **The Testament of Sister New Devil**
- Line 685: **The Twelve Kingdoms**
- Line 720: **Tsuki ga Kirei**
- Line 722: **Turn A Gundam**
- Line 730: **Valkyrie Drive: Mermaid**
- Line 736: **Violet Evergarden**
- Line 738: **Vivy: Fluorite Eye's Song**
- Line 745: **Wasteful Days of High School Girls**
- Line 761: **White Album 2**
- Line 770: **Wolf's Rain**
- Line 773: **WorldEnd: What Do You Do at the End of the World? Are You Busy? Will You Save Us?**

This is a review queue only. It does not prove that these rows are anime-only works; it only records that an alias contains an anime marker and none of the other two tested markers.

### Multiple media hints

- Line 46: **Angel's Egg** (anime, film)
- Line 88: **Belladonna of Sadness** (anime, film)
- Line 128: **Cat Soup** (anime, film)
- Line 157: **Dead Leaves** (anime, film)
- Line 199: **Feynman** (comic/graphic novel, novel/light novel)
- Line 204: **FLCL** (anime, OVA)
- Line 228: **Ghost in the Shell** (anime, film)
- Line 236: **Golden Boy** (anime, OVA)
- Line 242: **Grave of the Fireflies** (anime, film)
- Line 280: **Hotarubi no Mori e** (anime, film)
- Line 283: **Howl's Moving Castle** (anime, film)
- Line 294: **I Want to Eat Your Pancreas** (anime, film)
- Line 311: **Jin-Roh: The Wolf Brigade** (anime, film)
- Line 336: **Kizumonogatari** (anime, film)
- Line 344: **Kubikiri Cycle: The Blue Savant and the Nonsense User** (anime, OVA)
- Line 367: **Macross: Do You Remember Love?** (anime, film)
- Line 380: **Memories** (anime, film)
- Line 384: **Metropolis** (anime, film)
- Line 387: **Millennium Actress** (anime, film)
- Line 389: **Mind Game** (anime, film)
- Line 392: **Mobile Suit Gundam: War in the Pocket** (anime, OVA)
- Line 425: **Neo Tokyo** (anime, film)
- Line 430: **Night on the Galactic Railroad** (anime, film)
- Line 465: **Paprika** (anime, film)
- Line 472: **Patlabor 2: The Movie** (anime, film)
- Line 473: **Perfect Blue** (anime, film)
- Line 485: **Porco Rosso** (anime, film)
- Line 488: **Princess Mononoke** (anime, film)
- Line 517: **Redline** (anime, film)
- Line 524: **Robot Carnival** (anime, OVA)
- Line 527: **Royal Space Force: The Wings of Honnêamise** (anime, film)
- Line 532: **Rurouni Kenshin: Trust & Betrayal** (anime, OVA)
- Line 584: **Spirited Away** (anime, film)
- Line 598: **Sword of the Stranger** (anime, film)
- Line 603: **Tamako Love Story** (anime, film)
- Line 635: **The End of Evangelion** (anime, film)
- Line 645: **The Garden of Words** (anime, film)
- Line 658: **The Manga Guide to Physics** (manga, guide/artbook)
- Line 659: **The Manga Guide to Statistics** (manga, guide/artbook)
- Line 663: **The Night Is Short, Walk on Girl** (anime, film)
- Line 681: **The Tale of the Princess Kaguya** (anime, film)
- Line 731: **Vampire Hunter D: Bloodlust** (anime, film)
- Line 746: **Watchmen** (comic/graphic novel, novel/light novel)
- Line 760: **Whisper of the Heart** (anime, film)
- Line 763: **Wicked City** (anime, film)
- Line 783: **Your Name** (anime, film)

Many are anime films, where `anime` and `film` are complementary rather than contradictory. Other combinations need more context.

### No explicit media hint

410 rows have no recognized media marker in any alias. Do not infer their type from title shape, language, or popularity.

## Safe next design

1. Keep `lists/manga/list.md` unchanged as the user's source list.
2. Design an additive, reviewable media-identity sidecar keyed by stable
   source `record_id`, with a controlled `media_kind`, decision status,
   evidence/source, and reviewer note.
3. Keep work identity separate from adaptations, editions, and release
   packaging. A title shared by a manga and anime is not proof that they are
   the same media object.
4. Only use a media-kind decision to gate Discovery after the user has
   reviewed/approved that decision. Unknown remains unknown and must not be
   silently treated as manga or anime.
5. Add offline tests proving that unknown media kinds remain review-only and
   that an anime identity cannot be silently promoted to a manga identity.

## Audit limits

The marker scan uses explicit English terms in pipe-separated aliases. It does
not verify bibliographic facts, infer original media, query AniList, or inspect
runtime databases. The list may include legitimate adaptations, mixed-media
works, or intentionally broad library entries. No source edit, provider
request, production scan, archive extraction, runtime DB action, or TorBox
operation was performed.
