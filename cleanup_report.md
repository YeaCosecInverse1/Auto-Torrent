# Master List Cleanup Report (`manga-01.md`)

## Accounting Summary

- Original non-empty lines in `manga-01.md`: **461**
- Cleaned manga & graphic novels (`manga-clean.txt`): **369** (includes `21st Century Boys` split from `20th Century Boys`)
- Duplicates & redundant color lines merged: **4**
- Non-manga / tail entries preserved in `non_manga_tail.txt`: **89**
- Accounting check: `(369 - 1 split) + 4 merged + 89 tail = 461` (zero titles lost)
- Full combined list (`manga-all-458.txt`): **458** unique cleaned titles

## Query Efficiency Improvement (Nyaa `c=3_1`)

- Original `manga-01.md`: **1137** total aliases (816 Latin + 321 pure non-Latin)
- `manga-clean.txt` with `run.py v2.2` default (`--include-non-latin` off): **621** active Latin queries (275 non-Latin aliases preserved in file, skipped automatically on `c=3_1`)
- Estimated fetch time at ~1.67s/query: **17.3 min** (down from **31.7 min**)

## Detailed Change Log

- **L001 (Rewritten):** `20th Century Boys | Nijusseiki Shounen | 20 Seiki Shounen | 20世紀少年 | 20th Century Boys 21st Century Boys | 21st Century Boys` -> `20th Century Boys | Nijusseiki Shounen | 20 Seiki Shounen | 20世紀少年` (Split 21st Century Boys into its own entry so both series get full B&W + Color + Perfect buckets)
- **Added (Split from L001):** `21st Century Boys | 21 Seiki Shounen | 21世紀少年`
- **L003 (Moved to tail):** `5 Centimeters per Second - One More Side | Byousoku 5 Centimeter - One More Side | 秒速5センチメートル one more side` -> Light Novel (5 Centimeters per Second - One More Side)
- **L004 (Rewritten):** `5 Centimeters per Second Omnibus | Byousoku 5 Centimeter | 秒速5センチメートル` -> `5 Centimeters per Second | Byousoku 5 Centimeter | 5 Centimeters per Second Omnibus | 秒速5センチメートル` (Expanded from Omnibus-only to base title + Omnibus alias to grab all editions)
- **L007 (Rewritten):** `A Couple of Cuckoos | Kakkou no Iinazuke | カッコウの許嫁 | A Couple of Cuckoos v01-28` -> `A Couple of Cuckoos | Kakkou no Iinazuke | カッコウの許嫁` (Trimmed redundant volume-locked alias (v01-28))
- **L012 (Rewritten):** `A Silent Voice | Koe no Katachi | 聲の形 | The Shape of Voice | A Silent Voice v01-07` -> `A Silent Voice | Koe no Katachi | The Shape of Voice | 聲の形` (Trimmed redundant volume-locked alias (v01-07))
- **L014 (Rewritten):** `Akira | アキラ | AKIRA CLUB | Akira Colored | Akira Full Color | Akira (Colored Edition) | AKIRA Colored - Epic Comics | AKIRA 全06巻+AKIRA CLUB 全01巻 | AKIRA 6 Volumes | Akira (2017)` -> `Akira | アキラ` (Trimmed 8 redundant edition/volume/artbook-stuffed aliases (v2.2 grabs Standard, Anniversary, and Color automatically))
- **L018 (Rewritten):** `All You Need Is Kill | All You Need Is Kill manga | オール・ユー・ニード・イズ・キル` -> `All You Need Is Kill | オール・ユー・ニード・イズ・キル` (Trimmed redundant 'manga'-suffixed alias)
- **L027 (Rewritten):** `Blame! | Blame! Academy and So On | Blame! Master Edition | ブラム!` -> `Blame! | ブラム!` (Trimmed redundant 'Master Edition' & separate spinoff alias (Blame! Academy))
- **L041 (Rewritten):** `Bleach | ブリーチ | Bleach Digital Colored Comics | Bleach Colored Edition | Bleach - Digital Colored Comics | Bleach VIZ Digital` -> `Bleach | ブリーチ` (Trimmed 4 redundant color/VIZ edition aliases (v2.2 grabs B&W + Digital Colored automatically))
- **L051 (Merged):** `Chainsaw Man - Digital Colored Comics` -> Merged into Chainsaw Man (v2.2 grabs B&W + Color automatically)
- **L052 (Rewritten):** `Chainsaw Man | チェンソーマン | Chainsaw Man Digital Colored Comics` -> `Chainsaw Man | チェンソーマン` (Merged standalone Color line & trimmed redundant color alias (v2.2 grabs B&W + Digital Colored automatically))
- **L056 (Rewritten):** `Cross Game Omnibus` -> `Cross Game | Cross Game Omnibus` (Expanded from Omnibus-only to base title + Omnibus alias to grab all editions)
- **L064 (Rewritten):** `Death Note Full Color` -> `Death Note | デスノート` (Expanded from 'Death Note Full Color' to base title so BOTH B&W, Black/All-in-One, and Full Color are grabbed)
- **L069 (Rewritten):** `Doraemon | ドラえもん | Doraemon Chronological Edition | Doraemon Kindle Edition | Doraemon - [Chronological Edition] | Doraemon [Kindle Edition]` -> `Doraemon | ドラえもん` (Trimmed 4 redundant edition-stuffed aliases (Chronological/Kindle))
- **L070 (Rewritten):** `Doraemon Long Tales | Doraemon's Long Tales | Doraemon's [Long Tales] | Doraemon Long Tales v01-17` -> `Doraemon Long Tales | Doraemon's Long Tales` (Trimmed bracket/volume-stuffed duplicate aliases)
- **L072 (Rewritten):** `Dragon Ball | ドラゴンボール | Dragon Ball Full Color` -> `Dragon Ball | ドラゴンボール` (Trimmed redundant 'Dragon Ball Full Color' alias (v2.2 grabs B&W + Full Color automatically))
- **L073 (Rewritten):** `Dragon Ball Super | ドラゴンボール超 | Dragon Ball Super Digital Colored Comics | Dragon Ball Super - Digital Colored Comics` -> `Dragon Ball Super | ドラゴンボール超` (Trimmed redundant Digital Colored aliases (v2.2 grabs B&W + Color automatically))
- **L089 (Rewritten):** `GTO: Great Teacher Onizuka | Great Teacher Onizuka | GTO | グレート・ティーチャー・オニヅカ | GTO - Great Teacher Onizuka` -> `GTO: Great Teacher Onizuka | Great Teacher Onizuka | GTO | グレート・ティーチャー・オニヅカ` (Trimmed redundant hyphen duplicate)
- **L094 (Rewritten):** `Golden Kamuy | ゴールデンカムイ | Golden Kamuy Colored Edition | Golden Kamuy (Colored Edition)` -> `Golden Kamuy | ゴールデンカムイ` (Trimmed redundant Colored Edition aliases (v2.2 grabs B&W + Color automatically))
- **L135 (Rewritten):** `JoJo's Bizarre Adventure | JoJo no Kimyou na Bouken | ジョジョの奇妙な冒険 | JoJo's Bizarre Adventure Colored | Jojo's Bizarre Adventure Colored Part 1-8 Complete Batch` -> `JoJo's Bizarre Adventure | JoJo no Kimyou na Bouken | ジョジョの奇妙な冒険` (Trimmed redundant Colored/Part 1-8 aliases (v2.2 grabs B&W + Color automatically))
- **L136 (Rewritten):** `Jujutsu Kaisen Modulo | 呪術廻戦≡ | Jujutsu Kaisen ≡ | Jujutsu Kaisen Modulo Vol.1-3` -> `Jujutsu Kaisen Modulo | 呪術廻戦≡` (Trimmed redundant volume-locked alias (Vol.1-3))
- **L149 (Rewritten):** `Levius Omnibus` -> `Levius | Levius Omnibus` (Expanded from Omnibus-only to base title + Omnibus alias to grab all editions)
- **L159 (Rewritten):** `Maison Ikkoku Collector's Edition` -> `Maison Ikkoku | Maison Ikkoku Collector's Edition` (Expanded from Collector's-only to base title + Collector's alias to grab all editions)
- **L162 (Rewritten):** `Monster | モンスター | Monster Perfect Edition | Monster Colored Edition | Monster-Colored Island | Monster (Colored Edition) | Monster (Perfect Edition)` -> `Monster | モンスター` (Removed wrong-series alias 'Monster-Colored Island' and 4 redundant edition aliases (v2.2 grabs Standard, Perfect, and Colored automatically))
- **L175 (Rewritten):** `My Name Is Shingo - The Perfect Edition` -> `My Name Is Shingo | Watashi wa Shingo | My Name Is Shingo - The Perfect Edition` (Expanded from Perfect-only to base title + romaji + Perfect alias to grab all editions)
- **L180 (Rewritten):** `Nausicaä of the Valley of the Wind - Deluxe Edition` -> `Nausicaä of the Valley of the Wind | Nausicaa of the Valley of the Wind | Kaze no Tani no Nausicaa` (Expanded from Deluxe-only to base title + ASCII/romaji aliases to grab Standard + Deluxe editions)
- **L184 (Rewritten):** `No Longer Human Omnibus` -> `No Longer Human | Ningen Shikkaku | No Longer Human Omnibus` (Expanded from Omnibus-only to base title + romaji + Omnibus alias to grab all editions)
- **L189 (Rewritten):** `Old Boy | Oldboy | 올드보이 | Old Boy v01-08` -> `Old Boy | Oldboy | 올드보이` (Trimmed redundant volume-locked alias (v01-08))
- **L194 (Merged):** `Orb - On the Movements of the Earth` -> Merged into Orb: On the Movements of the Earth
- **L195 (Rewritten):** `Orochi - The Perfect Edition` -> `Orochi | Orochi - The Perfect Edition` (Expanded from Perfect-only to base title + Perfect alias to grab all editions)
- **L196 (Merged):** `PIGPEN` -> Merged into Pigpen
- **L198 (Rewritten):** `Parasyte Full Color Collection` -> `Parasyte | Kiseijuu | 寄生獣` (Expanded from 'Parasyte Full Color Collection' to base title + romaji so BOTH B&W and Full Color are grabbed)
- **L200 (Rewritten):** `Planetes Omnibus` -> `Planetes | Planetes Omnibus` (Expanded from Omnibus-only to base title + Omnibus alias to grab all editions)
- **L223 (Rewritten):** `Rurouni Kenshin - Digital Colored Comics` -> `Rurouni Kenshin | るろうに剣心` (Expanded from 'Rurouni Kenshin - Digital Colored Comics' to base title so BOTH B&W, VIZBIG, and Digital Colored are grabbed)
- **L231 (Merged):** `Shadows House (Colored Edition)` -> Merged into Shadows House (v2.2 grabs B&W + Color automatically)
- **L238 (Rewritten):** `Shotgun Boy | 산탄소년 | Shotgun Boy webtoon` -> `Shotgun Boy | 산탄소년` (Trimmed redundant 'webtoon'-suffixed alias)
- **L243 (Rewritten):** `Slam Dunk | スラムダンク | Slam Dunk Star Edition | Slam Dunk Star Editions` -> `Slam Dunk | スラムダンク` (Trimmed redundant Star Edition aliases (v2.2 grabs Standard + Star/Perfect automatically))
- **L261 (Rewritten):** `The Black Museum - The Ghost and the Lady | The Black Museum - The Ghost and the Lady Vol. 01-02` -> `The Black Museum - The Ghost and the Lady` (Trimmed redundant volume-locked alias (Vol. 01-02))
- **L269 (Rewritten):** `The Drifting Classroom | Hyouryuu Kyoushitsu | 漂流教室 | The Drifting Classroom Vol. 01-11` -> `The Drifting Classroom | Hyouryuu Kyoushitsu | 漂流教室` (Trimmed redundant volume-locked alias (Vol. 01-11))
- **L271 (Rewritten):** `The Fantasie of a Stepmother Season 1` -> `The Fantasie of a Stepmother | A Stepmother's Marchen` (Removed 'Season 1' lock & added alternate title to grab all seasons)
- **L275 (Rewritten):** `The Gamer - Season 1-4` -> `The Gamer` (Removed 'Season 1-4' lock to grab complete series)
- **L276 (Rewritten):** `The Girl From the Other Side - Siúil, a Rún` -> `The Girl From the Other Side | The Girl From the Other Side - Siúil, a Rún | Totsukuni no Shoujo` (Added base English & romaji aliases so both short and subtitled Nyaa uploads match)
- **L280 (Rewritten):** `The Kurosagi Corpse Delivery Service | Kurosagi Shitai Takuhaibin | 黒鷺死体宅配便 | The Kurosagi Corpse Delivery Service v15` -> `The Kurosagi Corpse Delivery Service | Kurosagi Shitai Takuhaibin | 黒鷺死体宅配便` (Trimmed redundant single-volume alias (v15))
- **L284 (Rewritten):** `The Promised Neverland | Yakusoku no Neverland | 約束のネバーランド | The Promised Neverland Colored Edition | The Promised Neverland (Colored Edition)` -> `The Promised Neverland | Yakusoku no Neverland | 約束のネバーランド` (Trimmed redundant Colored Edition aliases (v2.2 grabs B&W + Color automatically))
- **L286 (Rewritten):** `The Remarried Empress - Season 1` -> `The Remarried Empress` (Removed 'Season 1' lock to grab all seasons)
- **L304 (Rewritten):** `Tsurezure Children | Tsuredure Children | 徒然チルドレン | Tsurezure Children v01-12` -> `Tsurezure Children | Tsuredure Children | 徒然チルドレン` (Trimmed redundant volume-locked alias (v01-12))
- **L313 (Rewritten):** `Wind Breaker | WIND BREAKER manga | 윈드 브레이커 | ウィンドブレイカー | Wind Breaker - Chapter 000-342` -> `Wind Breaker | 윈드 브레이커 | ウィンドブレイカー` (Trimmed redundant 'manga' & chapter-locked aliases)
- **L314 (Rewritten):** `Wake up, Sleeping Beauty - Ohayou, Ibarahime 2017-2018 | Wake up, Sleeping Beauty - Ohayou, Ibarahime v1-6 2017-2018` -> `Wake up, Sleeping Beauty | Ohayou, Ibarahime` (Removed year/volume-locked strings and separated English + romaji cleanly)
- **L315 (Rewritten):** `Wandering Island | Hyouryuu Net Cafe? | 漂流島` -> `Wandering Island | Bouken Erekitou | 冒険エレキテ島 | 漂流島` (Replaced wrong-series alias 'Hyouryuu Net Cafe?' with correct romaji 'Bouken Erekitou')
- **L325 (Rewritten):** `Yokohama Kaidashi Kikou | YKK | ヨコハマ買い出し紀行 | Yokohama Kaidashi Kikou Upscaled` -> `Yokohama Kaidashi Kikou | YKK | ヨコハマ買い出し紀行` (Trimmed redundant 'Upscaled' alias)
- **L332 (Moved to tail):** `足下の歩き方 ハクメイとミコチワールドガイド` -> Japanese world guidebook (Hakumei and Mikochi World Guide)
- **L334 (Rewritten):** `Orb: On the Movements of the Earth | Chi: Chikyuu no Undou ni Tsuite | チ。―地球の運動について― | Orb` -> `Orb: On the Movements of the Earth | Chi: Chikyuu no Undou ni Tsuite | チ。―地球の運動について―` (Merged duplicate & dropped overly generic 3-letter alias 'Orb')
- **L350 (Moved to tail):** `The Orbital Children | Chikyuu-gai Shounen Shoujo | 地球外少年少女` -> Original anime (no manga)
- **L358 (Rewritten):** `Pigpen | 돼지우리 | Dwaeji Uri` -> `Pigpen | Dwaeji Uri | 돼지우리` (Merged duplicate ('PIGPEN'))
