# DualML sync reference

Consolidated from the exploration of 29/11-01/12/2026 (stages 1-9, stage 10 = Session A of 30/11-01/12, offline analysis 1). Purpose: code the world sync from this file alone. The design (what to build) is `docs/superpowers/specs/2026-11-30-sincronizzazione-mondi-design.md`; this file gives the formats and the write sets.

## 0. Conventions

- All offsets are relative to the Master League block base unless marked "outside". Block size `0x1880000` [blockmap].
- Integers little-endian. `u16`/`u32` unsigned, `i32` signed.
- `M` = master block (club A = user), `S` = slave block (club B = user). `A`, `B` = club tokens. `L` = a league (competition code).
- Formulas used everywhere:
  - `P(s) = 0x40 + s × 0x17C` (player record of slot `s`)
  - `C(t) = 0xADF4CC + (t & 0x3FFF) × 0x690` (club record of token `t`)
  - `D(n) = 0xE9FF18 + n × 0x254` (detail record of match number `n`)
  - `T(t) = 0x0C4CA1C + (t & 0x3FFF) × 0x258` (team-sheet entry of token `t`)
- Date (`date4`): `u16 year, u8 month, u8 day`. "No date" = bytes `FF FF 00 00` (written `0x0000FFFF` as u32 in the sources).
- Money: stored value × 12,500 = yen on screen (`stage-5 §0`, `dealwrite.py:WAGE_YEN`).
- Sources: `stage-N §x` = `.superpowers\spike\2026-11-29-esplorazione-sync\stage-N-report.md`; `offline-1 item N` = `offline-1-report.md`; `re-notes §…` = `docs\re-notes.md` section; `tool.py:name` = `tools\tool.py`, function or constant.
- Confidence (column "Conf"):
  - `proven` = written and verified on the real game more than once; for a read-only fact: consistent in more than one session and relied on by verified writes.
  - `seen once` = one run or one dump set.
  - `inferred` = reading of numbers, not checked on screen or not exercised.
- `[blockmap]` = already named in `dualml/blockmap.py`; everything else extends it. `dualml/worldstate.py` holds save-file hashes only (no block fields): nothing here touches it.

## 1. Block layout

### 1.1 Overview

| Region | Offset | Size / stride × count | Holds | Conf | Source |
|---|---|---|---|---|---|
| Block head | `0x0` | `0x400` checked | head check: records 0 and 1 have `u32 id` twice + printable name | proven | [blockmap] |
| Player records | `0x40` | `0x17C` × 26,475 (end `0x998314`) | one record per player; same id in same slot for 13 months, no new or removed records | proven | [blockmap]; `stage-6a §2`; `offline-1 item 1` |
| Phantom slot 26,475 | `0x998314` (club field `0x998410`) | – | written by the game at load when a squad count is too high (stage-3 fault) | seen once | `stage-3 B2` |
| Club records | `0xADF4CC` | `0x690` × 731 (end `0xC0B1FC`) | one per club; index = `token & 0x3FFF` | proven | [blockmap]; `stage-2 §2` |
| Competition membership / order lists | `0x0C1301C` | slots of `0x314`; tokens until `0xFFFFFFFF` | members of each league / group / cup; user league: user first | proven | `stage-6a §2`; `seaseason.py:LIST_BASE`; `ofext.py:comp_lists` |
| Team sheets | `0x0C4CA1C` | `0x258` × 732 (index 0-730 clubs, 731 = user formation) | AI line-ups, manager, squad-index list | proven | `stage-8 §1`; `dlwrite.py` doc |
| (diff category "team sheets") | `0x0C36000`-`0x0CB7000` | – | label used by diff tools; `0x0C36000`-`0x0C4CA1C` content unknown | inferred | `stage-2 §1`; `lpsync.py:region` |
| User formation area | `0x0CB7000`-`0x0CB8000` | `0x1000` | user formation and tactics (overlay range) | proven | `stage-3 A2` |
| Matchday array | `0x0D65F74` | `0x208` per matchday | fixtures of every competition | proven | `stage-1 §3`; `calmap.py` |
| End of day-zero array / draw pool | `0x0DBC2A8`-`0x0E63DF4` | `0x208` slots, 1,321 empty at day zero | slots for later draws | proven (pool use seen in 6a) | `stage-1 §3`; `seacal.py:SLOT_HI` |
| Unknown | `0x0E63DF4`-`0x0E9FF18` | – | – | – | `caldump.py:AREAS` |
| Detail records | `0xE9FF18` | `0x254` per match number | date, clubs, score, played flag, player entries | proven | `stage-1 §3`; `stage-2 §2`; `calmap.py:detail` |
| Date / user club | `0x1642A2C`-`0x1642A40` | 20 bytes | date fields, user token | proven | [blockmap]; `stage-4 §1` |
| Tail (user/session) | `0x1642A30`-`0x1880000` | – | everything user-side; overlay range | proven | `stage-3 A2`; `stage-7 §1` |
| Live pointer | `0x1877070` | 8 | heap pointer, rewritten at every load | proven | [blockmap] `LIVE_POINTER_OFF`; `re-notes §Il campo a 0x1877070` |

### 1.2 Player records (`P(s)`)

Field table in §2.1. Locating a player by id: scan slots, `u32 P(s)+0 == id` (`trworld.py:id_index`). Validity of a record: `u32 +0 == u32 +4 != 0` [blockmap].

> **Record boundary (stage 11, seen on screen):** the bytes `P(s)+0x14F…+0x17B` belong to player **s+1**, not s: his 25 ability values and his current age. Player s owns `P(s)−0x2D … P(s)+0x14E`. A copy of "player s" between worlds must take `P(s−1)+0x14F…+0x17B` and `P(s)+0x000…+0x14E`, and must not take `P(s)+0x14F…+0x17B` unless s+1 is copied too. Whole-area copies (transplants) are unaffected. Confidence: seen (check 1: 150/150 values, 6 players; §5: club-B return). Source: `stage-11 §1`, `§5`; `pggrow.py:own_abilities`, `cmd_bfix`.

### 1.3 Club records (`C(t)`)

| Sub-range | Offset | Size | Holds | Conf | Source |
|---|---|---|---|---|---|
| Token | `+0x000` | u32 | token; valid if `token & 0x3FFF == index` | proven | [blockmap] |
| Name | `+0x004` | ≤ 46 bytes, NUL-ended | club name | proven | [blockmap] |
| Squad list | `+0x14C` | 40 × 8: `u32 slot, u32 id` | squad; free entry `(0xFFFF, 0)`; leaver removed and list closed up, newcomer appended at index = count. Entry = (u32, u32 id); **the slot is the low u16 of the first u32**; the high u16 is often non-zero (638 entries in one master at 01/02/2027, e.g. Ciocci `0xE6FC56AF` = slot 22191 in Cagliari's list after an AI buy). Tools must mask it (`pqsale.py`, `pqundo.py`); `ogrow.squad` / `pxsale.py` / `dlwrite.py squad` read the whole u32 | proven; high word seen (stage 13) | `stage-3 B1`; `stage-5 §2.2`; `dealwrite.py:club_remove/club_add`; `stage-13 §5` |
| User markers | `+0x28C`-`+0x293` | 8 | user club: `+0x28C` u32 = `0x2DB` (731), `+0x290` = −11; AI club: `+0x28C` = club index, `+0x290` = manager id (= `T(t)+4`) | proven (overlay) / inferred (meaning) | `stage-3 A2`; `stage-8 §1` |
| (unknown) | `+0x294` | u16 | Roma 6, Cagliari 29 | seen once | `stage-5 §2.2` |
| (unknown) | `+0x296` | u32 | `0xFFFFFFFF` | seen once | `stage-5 §2.2` |
| Shirt numbers | `+0x29A` | 40 × u16 | parallel to the squad list; leaver's number removed (closed up), 0 appended | proven | `stage-5 §2.2`; `dealwrite.py:SHIRT` |
| (unknown) | `+0x2EA` | 2 | – | – | `dealmap.py:CLUB_FIELDS` |
| League table slot | `+0x2EC` | `0x14` | stat slot (§2.2) for the league | proven | `stage-2 §2` |
| National cup slot | `+0x300` | `0x14` | stat slot for the national cup | seen once (written: never) | `stage-2 §2` |
| Continental slot | `+0x314` | `0x14` | stat slot, e.g. `0x1402`, `0x403`; reset to `0x59` (Supercoppa) on 02/07 | seen once | `stage-2 §2`; `stage-6a §2` |
| (unknown) | `+0x328`-`+0x33D` | – | differ between worlds after sync | seen once | `stage-2 §3` |
| User marker | `+0x41C`-`+0x41F` | 4 | `+0x41D` = `0x00` user club, `0xFF` other 730 clubs | proven (overlay) | `stage-3 A2` |
| Squad count | `+0x426` | u8 | number of valid squad-list entries; the load reads only this many | proven | `stage-3 B2`; `stage-5 §2.2` |
| "Squad parts" (copy unit) | `+0x14C`-`+0x28B`, `+0x294`-`+0x2EB`, `+0x426` | – | what every club-B copy moves (never the markers, never the stat slots) | proven | `lpsync.py:CLUB_SQUAD`; `tmclubb.py:CLUB_RANGES` |

Stat slot lookup: the slot whose `u16 +0` equals the competition code among `+0x2EC`, `+0x300`, `+0x314`; `0xFFFF` = none (`resmap.py:slot_of`). The position does not follow the kind of competition: in the EL league phase the `0x405` slot was at `+0x314` for 20 clubs, at `+0x300` for 2, at `+0x2EC` for 2, and 12 of the 36 clubs had none (seen once, `stage-10 §7`; `pmext.py`); always look up by code.

### 1.4 Competition membership / order lists

| Item | Value | Conf | Source |
|---|---|---|---|
| Base, slot size | `0x0C1301C`, `0x314` (196 tokens max), ends `0x0C36000` | proven | `seaseason.py`; `ofext.py` |
| Slot content | u32 tokens until `0xFFFFFFFF` | proven | `stage-6a §2` |
| Known slots (season 1) | Premier League `0x0C1550C` (slot 12), Serie A `0x0C15820` (slot 13), Serie BKT `0x0C1D968` (slot 55), promotion play-off lists `0x0C1DC7C`… | proven (Serie A, BKT, PL) | `stage-7 §1`; `stage-6a §2`; slot numbers computed |
| How to locate a league's list | members = every club in `L`'s matchday records; scan `0x0C13000`-`0x0C36000` in 4-byte steps for `n` consecutive u32 whose set equals the members; require exactly 1 hit | proven | `lpsync.py:order_off` |
| Use by the game | menu table order before the first match of the user league (day zero: random, user first) | proven | `stage-1 §2`; `stage-7 §1` |
| Non-user league table at 0 pts on screen | alphabetical, not list order | seen once | `stage-7 §1` |
| Not changed by matchdays | 0 bytes over a matchday | seen once | `stage-2 §1` |
| Rewritten 02/07 | promotions/relegations; user league random with user first; AI leagues ordered by final table (Eredivisie 1→18; PL 17th→1st then promoted; Serie B relegated first) | seen once | `stage-6a §2` |

Hard-coded `0x0C15820` (20 tokens) in `ssntransplant.py:ORDER` and `ssnext.py:write` works only for Serie A season 1.

### 1.5 Matchday array

| Item | Value | Conf | Source |
|---|---|---|---|
| Base | `0x0D65F74`, `0x208` per matchday, all competitions back to back | proven | `stage-1 §3` |
| Matchday `+0x000` | u32 competition code (header code; CL qualifiers `0x0402`…`0x2002`) | proven | `stage-1 §3` |
| Matchday `+0x004` | 16 match records × `0x20` | proven | `calmap.py` |
| Matchday `+0x204` | u32 trailer: low byte = matches in this matchday; top byte >> 2 = round index (league matchday 0-37; cups 46, 47, 48, 51…) | proven | `stage-1 §3` |
| Free slot | header `0` or `0xFFFF` | proven | `seacal.py:slots` |
| Empty record | home and away `0xFFFFFFFF` | proven | `calmap.py:matchdays` |
| Locate a competition | walk slots from `0x0D65F74`, group by header code (`calmap.py:by_comp`); a league's matchdays are consecutive | proven | `calmap.py` |
| Serie A day zero | `0x0D6ACA4`-`0x0D6F9D4` (38 matchdays) | proven | `stage-1 §4` |
| Serie BKT day zero | from `0x0D95314` | seen once | `stage-7 §1` |
| Season change (02/07) | array rebuilt in another competition order (PL, Championship, Serie A, Serie B, LaLiga, LaLiga 2, Ligue 1, Ligue 2, Eredivisie, …): offsets of every league move | seen once | `stage-6a §2` |
| Finished European comps | slots freed (`0xFFFF`) at the season change; new league phases take other pool slots on 27/08 | seen once | `stage-6a §2` |

`calmap.py:matchdays` stops at the first free slot; after the 02/07 rebuild a scan to `0x0E63DF4` skipping free slots (as `seacal.py:slots`) is needed to see every competition (inferred).

Match record (`0x20`) in §2.3.

### 1.6 Detail records (`D(n)`)

| Item | Value | Conf | Source |
|---|---|---|---|
| Index | match number `n`; valid if `u32 D(n)+0 == n` | proven | `lpsync.py:detail_valid` |
| Numbers season 1 | PL #0-379, Serie A #380-759, Serie BKT #3684-4063, cups/supercups/qualifiers #5428-5759, CL league phase #5760-5903, EL league phase #5904-6047; friendly #10277 seen | proven (league, cups) / seen once (others) | `stage-1 §3`; `stage-6a §1`; `stage-6a §2` |
| Numbers season 2 | Serie A #932-1311, Championship #380-931; cups keep 5428-5759 | seen once | `stage-6a §2` |
| Number in a league | Serie A: `380 + 10 × matchday + position` (same in both worlds of a same-league pair) | proven | `stage-9 §1` |
| Scan bound used by tools | `n < (0x1600000 − 0xE9FF18) // 0x254` = 12,975 | – | `tmtime.py:NMATCH` |
| Layout | §2.3 | | |
| Results live here | the matchday array never holds the score | proven | `stage-1 §3` |
| Cup winner placement | the game fills the next-round record's empty side (array home/away + detail `+0x14`/`+0x18`) on the first written date after the round day (seen: 17/10 → 20/10 in a master with EL stops, 17/10 → 24/10 in two Cagliari worlds); it does NOT do it for a match that was already played when the round day comes (written from outside: played match, extra-time and shoot-out ties alike); a tool-written placement survives save + reload and the world's own later advances. **An empty side left on a tie's day crashes the game** (APPCRASH `c0000005`, `FL_2027.exe+0x1333485`) while it processes that day. Pair B: Coppa Italia #5497 (10/01/2027) `(empty) - Bologna`, empty since club B's **lost** tie #5483 (17/10, Atalanta 5-2 Benevento) was written into the master from outside; the transplants carried it into the slave; 4 crashes out of 4 (slave transplanted, reloaded, with the calendar repaired, and the slave's own state); writing Atalanta into the array side and detail `+0x14` removed it. Bracket: ties 2k, 2k+1 feed record k of the next round. | seen (3 worlds, 5 tool-written placements; the crash: seen) | `stage-9 §2`; `stage-10 §3`, `§4`; `slsync.py:cmd_cupfix`; `pmcup.py place`; `stage-12 §3.1`; `pxcup.py` |
| Cup links | array record `+0x10`-`+0x1F`: (u16 comp, u16 slot/round) links to other rounds | inferred | `stage-1 §3`; `stage-6a §1` |
| Two-legged cup tie | both legs sit in the same detail round (#10385 / #10386 round 52, #6068 / #6069 round 47); the second leg has a detail record and no array record | seen (dumps) | dumps of stages 12–13, found while porting (02/12) |
| Seeded cup or play-off round | a single feeder per record (BKT play-off `0x55` #10385-#10388), not the two ties 2k, 2k+1 of the bracket rule above | seen (dumps) | dumps of stages 12–13, found while porting (02/12) |

### 1.7 Team sheets (`T(t)`)

| Field | Offset | Holds | Conf | Source |
|---|---|---|---|---|
| Index | `+0x000` u32 | = `t & 0x3FFF` (check before writing) | proven | `stage-8 §1`; `dlwrite.py:sheet_list` |
| Manager id | `+0x004` u32 | = AI club `C(t)+0x290` | proven | `stage-8 §1` |
| Manager name | `+0x008` | – | seen once | `stage-8 §1` |
| Formation presets | after the name | not decoded | – | `stage-8 §1` |
| Sheet header | `+0x20C` | not decoded | – | `stage-8 §1` |
| Squad-index list | `+0x220` | 40 × u8 index into the club's squad list; first 11 = XI, then bench/reserves; indices ≥ count = placeholders; `0xFF` = empty | proven | `stage-5 §2.3`; `stage-8 §1` |
| Role bytes | `+0x248`-`+0x24D`, `+0x251` | squad indices (captain, set-piece takers: inferred) | inferred | `stage-5 §2.3`; `dealwrite.py:formation_remove` |

- Entry 731 = user formation: entry start `0x0CB7B64` (computed), list `0x0CB7D84`, roles `0x0CB7DAC`-`0x0CB7DB1` and `0x0CB7DB5` (proven, `stage-8 §1`).
- The user club's own entry holds the same list as entry 731 (proven, `stage-8 §1`).
- The AI `Database → Informazioni squadra → Rosa squadra` screen and the AI line-up read the entry list (proven, `stage-5 §3`).
- Known entries: Cagliari (22) header `0x0C4FFB8`, list `0x0C4FFCC` (`stage-5 §2.2`).

### 1.8 User formation (`0x0CB7000`-`0x0CB8000`)

| Item | Value | Conf | Source |
|---|---|---|---|
| Squad-index list | `0x0CB7D84`, 40 × u8 (rules of §1.7) | proven | `stage-5 §2.3` |
| Role bytes | `0x0CB7DAC`-`0x0CB7DB1`, `0x0CB7DB5` | inferred | `stage-5 §2.3` |
| Tactics edits seen | `0x0CB7BA7`-`0x0CB7D90` (75 bytes) when leaving `Schema di gioco` | seen once | `re-notes §Ripristino alla stessa data` |
| Not used by the master for an AI club B | the master AI uses `T(B)` | inferred | `stage-4 §3` |

### 1.9 Tail from `0x1642A30` (user/session data)

Row offsets below are row 0 of AS Roma's career; the sources assume the layout is fixed for every career (`stage-5 §2.4`, inferred). Per-player tables are keyed by `(u32 slot, u32 id)` at row `+0`.

#### 1.9.1 Date and user club

| Field | Offset | Size | Conf | Source |
|---|---|---|---|---|
| Day of year, 0-based | `0x1642A2C` | u16 | proven | `stage-4 §1` |
| Year | `0x1642A2E` | u16 | proven | `stage-4 §1` |
| Days in the year (365) | `0x1642A30` | u32 | proven | `stage-4 §1` |
| Current date | `0x1642A34` | date4 | proven | [blockmap] |
| (unknown) | `0x1642A38` | 4 | – | – |
| User club token (`0xFFFFFFFF` = main-menu template) | `0x1642A3C` | u32 | proven | [blockmap] |
| Date copy unit used by transplants | `0x1642A2C`-`0x1642A37` (12 bytes) | – | proven | `tmtransplant.py:DATE` |

`0x1642A2C`-`0x1642A2F` lie before the tail overlay start `0x1642A30`: every transplant takes them from the master even without a date copy (computed from the ranges).

#### 1.9.2 Per-day calendar of the user club

| Item | Value | Conf | Source |
|---|---|---|---|
| Base | `0x1642A40`, 365 entries × `0x10`, index = day of year 0-based | proven | `stage-4 §1`; `tmtransplant.py:DAYCAL_N` |
| Entry | `u16 match number, u16 competition, u32 round (= detail +0x06), u32 leg, u32 user token` | proven | `stage-4 §1` |
| Entry `+0x08` (leg) | the leg of the match, equal to bits 4-5 of the detail record's flags (`+0x07`): `(flags >> 4) & 3`; single match 2, first leg 0, second leg 1. Seen: 538 blocks of stages 12, 13, 14 and 17, 23,541 entries (22,269 single, 636 first legs, 636 second legs), no exception (e.g. Roma's CL qualifier #5738 / #5739: 0 at index 230, 1 at index 237). `rebuild_daycal` wrote 2 for every entry before this finding | seen | `dumps` of stages 12–17, found while fixing `rebuild_daycal` (03/12) |
| Empty entry | `u32 0xFFFFFFFF, u32 0x37, u32 3, u32 0xFFFFFFFF` | proven | `tmtransplant.py:EMPTY` |
| Placeholder | number `0xFFFF`: cup round not drawn yet (kept by rebuilds) | proven | `tmtransplant.py:rebuild_daycal` |
| Read by | menu strip "Prossima" / last result | proven | `stage-3 A3`; `stage-4 §2` |
| Must be rebuilt | after any transplant (holds match numbers of the old world) | proven | `stage-4 §2` |
| Rebuild rule | §4.5 | | |
| Index rule across 01/01 | the calendar is per **season**: entries for every match of the club dated 01/07 Y … 30/06 Y+1; after 01/01 the August-December entries stay. **Index = the day of year of the match's date counted in a non-leap year**: in a leap year the real day of year in January and February, one less from 1 March (28/02/2028 at index 58, 07/03/2028 at 65); no entry for 29 February seen (no club plays that day in 2027-28). Seen in the game's own calendars of seasons 2026-27 and 2027-28 (8 dumps: every match at the stored index, 0 differences with this rule; the three 2026-27 slaves cannot tell it from the real day of year). A season that starts in a leap year (2028-29) is not seen (the same rule inferred). The leg field: see "Entry `+0x08`" above. The years-Y/Y+1 rule (`tmtransplant.py:rebuild_daycal`, `dualml.sync.overlay.rebuild_daycal`) wiped 18 entries at a 03/01 transplant; no effect seen in five months (inferred harmless). Stage 13: every same-date transplant after 01/01 (5 times, same-league pair) wiped 20-21 entries; `pxcal.py restore` from the slave's own pre-transplant state put them back each time (season rule 0 differences after). The next season's pre-season friendly (#10277, comp `0x67`, dated 29/06) appears in the calendar between February and March and points to a record the transplant replaces with the master's friendly | seen (dump: 0 differences on the slave at 26/12 and 03/01); non-leap index seen in 8 dumps of 2026-27 and 2027-28, 2028-29 not seen | `stage-12 §3.2`; `pxcal.py rule`; `stage-13 §1.1`; `dumps` of stages 12–17, found while fixing `rebuild_daycal` (03/12) |
| Not a stop source | placeholders give unsafe predictions | proven | `offline-1 item 5` |

Older names for this table: "events/objectives series" (`re-notes §Club utente`), "user match list" (`stage-3 A3`): superseded by `stage-4 §1`.

#### 1.9.3 Per-player user tables

| Table (row 0) | Stride × rows | Content | Rule on leave | Conf | Source |
|---|---|---|---|---|---|
| `0x1674DA8` | `0x18` × 40 (to `0x1675168`) | short row (u32 `0x1E`/`0x22`…); **corrected 03/12/2026 (offline-5, dump, every dump): the table starts at `0x1674DA8`, not at `0x1674E38`** (that address is its row 6; row 39 ends exactly where the statistics table starts). The initial squad fills it from row 39 downwards (reverse order); the game puts a newcomer in the highest free row (dump, three cases) and, with no free row, overwrites a market row (De Schutter, dump, once). Market rows (free agents and the like, not at the club) fill free rows on 01/01 and 02/07: Roma and Benevento are at 40/40 from 01/01. A newcomer's `+0x08` = `0x1E` (Mannini; the game's own newcomers got `0x1E`, `0x28`, `0x28`). The "full table" of stage 11 (Arena) and stage 18 (Pierozzi) was the tools' wrong origin: rows 0-5 were free. See §9 | fill | proven (written) for rows inside the table; rows the tools wrote at their old row 35 and beyond lie in the statistics table (damage: §9) | `stage-5 §2.4`; `dealwrite.py:TABLES`; `stage-18 §3.1` |
| `0x1675168` | `0x2C` × 69 | **club statistics table** (starts where the short table ends; rows 0-3 are what the spike tools' rows 34-39 hit, §9); player's statistics at the user club: u16 `+0x08` club matches, `+0x0A` appearances, `+0x0C` goals, `+0x0E` assists, `+0x10` rated appearances, `+0x12` rating sum × 10; `+0x14` previous season; `+0x20` total at the club | fill | measured (offline-2), appearances confirmed (stage 11: França +1 per match played) | `offline-2 §3.5`; `stage-11 §5.4` |
| `0x16BF720` | `0x170` × **82** | user development row: `+0x08…+0x15` 14 tactical style values (screen pages 5/9 `Tattica offensiva` 8, 6/9 `Tattica difensiva` 6; `0x32` = 50, `0x14` = 20, `0x43` = 67); `+0x30…+0x69` 29 u16 **training-progress counters**, one per ability (map in §2.1), wrap 9999→0 = +1, 0→99xx = −1, small daily step + 400-2,100 per match played; `+0x164` cached overall (1st of the month; source of the history entries, not shown as the overall); position mastery (screen 9/9) and training style (`Impost. allenamento`) also follow the row (bytes not isolated); rows 33-64 youth. A player's own row copied from the slave into the master (B → A loan, `pwrows.py`): pages 2/9, 5/9, 8/9, 9/9 equal the slave's; the one difference: the training-progress bars beside the values on page 2/9 show in the slave, not in the master (cause inferred: something not copied, e.g. a training assignment; not followed) | fill | seen (tactics, positions, training style on screen; counters 99/99 in dumps); B → A copy: seen once | `stage-11 §4`, `§5`; `stage-18 §3.1` (steps 2-3) |
| `0x16E8E58` | `0xC0` × **82** | history graph (screen 8/9 `Progressi giocatore`): `+0x08` age, entry i at `+0x09+i` = overall at age `10 + i/2`; one entry appended on 01/01 and 02/07 | fill | seen (check 3) | `stage-11 §3`; `offline-2 §3.3` |
| `0x16EE864` | `0x34` × 40 | u16 at row `+0x08` = season training points (per-player quantum, reset 01/07); `0x16EE868` = row 0's id; no screen found | fill | measured; meaning inferred | `offline-2 §3.4` |
| `0x1719B94` | `0x15FC` × 40 | career spells `(date, club, kind)`; empty row uses `0xFFFF`/`0xFFFFFFFF` markers | fill (copy of the table's empty last row) | proven (written) | `stage-5 §2.4`; `dealwrite.py:tables_remove` |
| `0x17B5AB4` | `0x10` × 40 | status byte at `+0xC` (codes below) | status (row kept) | proven | `stage-5 §2.4` |
| `0x181C1C0` | `0x18` × 40 | contracts row: `slot, id, 8 opaque bytes, date4 joined, 4 × 0`; NOT the contract end. In the game's own buy (Barry) the 8 "opaque" bytes are a copy of record `+0x120…+0x127`, unchanged by the deal (seen once; see §7 item 6) | fill | proven | `stage-5 §2.4`; `dealwrite.py:CONTRACTS`; `stage-18 §2.1` |
| `0x1872FB0` | `0x6C` × 40 | squad-list copy, rebuilt at day change | compact | proven | `stage-5 §2.4` |
| `0x187458C` | `0x6C` × 40 | squad-list copy | compact | proven | same |
| `0x1875B68` | `0x6C` × 40 | squad-list copy | compact | proven | same |

Status codes (`0x17B5AB4 +0xC`): `C0` original, `C1` bought, `C2` loaned in (also left at the end of the list for a loaned-out player), `C3` left (sold / exchanged), `C4` released, `C7` empty row (proven, `stage-5 §2.4`; `stage-8 §2.1`).

Rules: "fill" = first free row (key `(0xFFFF,0)` or `(0,0)`) on entry, reset in place on leave; "compact" = appended on entry, closed up in squad order on leave (`dealwrite.py:TABLES`). A newcomer in an exchange takes the leaver's freed row because the leaver is removed first (proven, `stage-5 §2.4`; `stage-8 §2.5`).

#### 1.9.4 Other tail tables

| Table | Offset | Layout | Conf | Source |
|---|---|---|---|---|
| Transfer budget | `0x16ECC04` | i32 × 12,500 yen | proven | `stage-5 §2.4`; `stage-8 §2.1` |
| Wage budget | `0x16ECC20` | u32 × 12,500 yen | seen once | `stage-6b §1` |
| Wage budget on screen | computed from wages (no field changed by a deal) | inferred | `stage-5 §2.4` |
| Club ledger | around `0x16EF2E4`, rows `0x34`: key, signed amount ÷ 12,500, kind (1 buy, 2 loan, 5 sale, 8 exchange; release = − settlement) | seen once | `stage-5 §2.4` |
| Transfer-list area | `0x1819000`-`0x181C000`; transfer-list table from `0x18195C8`, `0x38`-byte entries; transfer events from `0x1819900`, `0x38` bytes, kinds `0x6E`, `0x41`, `0x1C`, `0x36`, `0x1F` release, `0x6F` loan out (`0x1819980`) | seen once | `re-notes §Ripristino alla stessa data`; `stage-5 §2`, `§2.4` |
| Contracts area | `0x181C000`-`0x181E000` (row table above) | proven | `ssncheck.py:CONTRACTS` |
| Lists `(slot, id, n)` | `0x181EC58`, `0x1836AF4`, rows `0xC` | seen once | `stage-5 §2.4` |
| Messages | `0x181ED00`-`0x1821000`; reply records `0x50` bytes around `0x181EF60` (date `+0x00`, type `+0x04`, club `+0x14`, slot/id `+0x20`/`+0x24`, two amounts ÷ 100 `+0x38`/`+0x3C`, code `+0x48`, msg type `+0x4C`); counter-offer messages around `0x181F1xx` | seen once | `re-notes §Trattative`; `stage-5 §2.4` |
| Agenda | `0x182157C`, 12 month blocks × 16 entries × `0x20`, August first (Aug `0x182157C`, Sep `0x182177C`, …), end `0x1822D7C` | proven | `stage-4 §1`; `stage-6a §1`; `seacal.py:AGENDA` |
| Signing history | `0x1837754`, rows `0x14`: slot, id, date4, fee ÷ 12,500, kind (1 buy, 3 loan); newest first | seen once | `stage-5 §2.4` |
| The game's own buy of a player (what `Accetta termini` → `Sì` writes) | 7 ranges / 47 bytes: budget `0x16ECC04`; ledger row `0x16EF2E4` (slot, id, −43,939 = the fee ÷ 12,500, type 1); row at `0x16F0774` (slot, id, u32 3,681 = the new wage; inferred: pending wages); transfer event `0x1819558` (type `0x6E`, slot, id) + its date `0x181958C`; `0x1675D44` cleared. A reply message sits at `0x181EF5C` (slot, id; no term in it). At the move (06/08): record fields (§4.i) and contracts row 34 `0x181C1C0`. The offer itself (`OK` → `Sì`) wrote nothing to the block | seen once (Barry) | `stage-18 §2.1` |
| Manager area | `0x17B59F4`: two dates (01/08/2026, 30/06/2027) + user token at `0x17B59FC` (the token is part of the season record below, not a contract) | seen once | `stage-6b §2`; `re-notes §Club utente`; `offline-3 §1` |
| Coach's season record | `0x17B59F4`: date4 season start (`ea070801` = 01/08/2026), date4 season end (`eb07061e` = 30/06/2027), `0x17B59FC` u32 user club token; same values in 5 of 5 worlds. Only read in dumps: nothing here was ever written on the game | proven in dumps (5 worlds, 2 leagues) | `offline-3 §1`, `§2`; `stage-15 §1` |
| Season result entries | `0x17B5A00`, up to 15 × `0xC` bytes, appended as competitions end (empty = `ffffffff ffff0000 00000000`): u32 outside-region directory id (Coppa Italia `0x10`, EL `0x03`, Serie A `0x0A`, Serie BKT `0x45`; the ids of §2.6), u16 competition code (`0x18`, `0x06`, `0x12`, `0x52`), u8 flag (`0x01` seen once, for a champion; else `0`), u8 result, u32 `0`. League result = `0x0C` + rank (1st `0x0D`, 3rd `0x0F`, 4th `0x10`, 20th `0x20`); cup results use other codes (Cagliari 'Eliminazione al secondo turno' = `0x29`). Written once per competition: the cup entry on 17/05, the EL entry on 23/05, the league entry on 24/05, the first day after matchday 38 (both worlds); not changed on 28/06, 30/06 or at the master's season change. The slot of the league entry depends on the world (Serie A at `0x17B5A18` in the master, `0x17B5A0C` in the slave). Written on the game once: one byte `+0x17B5A13` `0x20` → `0x16` in the live slave of 23/06 changed `Risultati e rosa` from "Serie A TIM 20°" to "Serie A TIM 10°" at once, and the screen still said 10° after save + reload; the sacking does not change the byte (only the sacked bit of the club-spell record). The 28/06 decision does **not** read it: sacked with the byte at 10th (`stage-16 §1`). The game itself wrote rank 11 (`0x17`) on 24/05 into the league entry of a slave made 10th before md38 that then lost it (`Risultati e rosa` "Serie A TIM 11°"; `stage-17 §1.3`). Before the season ends `Risultati e rosa` shows no league line (`stage-17 §1.1`). No new season record was started by 31/08 after the season change, in either world (`stage-17 §2.3`) | format and timeline: proven in dumps (5 of 5 worlds, 2 leagues, 4 ranks); flag meaning seen once; that the screen reads it: seen (one byte write, kept after reload); that the 28/06 decision reads it: seen not to (byte at 10th written after the season end; sacked in both attempts of stage 16) | `offline-3 §1`, `§2`, `§4`, `§6`; `stage-15 §1`, `§5`; `stage-16 §1`, `§5`; `stage-17 §1` |
| Season result entries, when written (20c, dump) | EFL Championship (Wrexham, `0x4F`, directory `0x42`, result `0x24` = `0x0C` + rank 24): written on **12/06/2027**, the day after the last matchday 11/06 (absent in `0683_20270611_t`, present in `0685_20270612_t`); = the computed rank = the screen. FA Cup entry (`0x17`, result `0x29`): written between 02/05 and 23/05. Roma (master): Serie A (`0x12`, result `0x0F` = rank 3) written on **24/05/2027** (absent in `0664_20270523_s`, present in `0665_20270524_t`; Serie A's last match 23/05 = last matchday + 1, as stage 17); Coppa Italia (`0x18`, flag `0x01`, result `0x00`) won 16/05, present by 26/05; Champions League (`0x04`, result `0x08`) written **31/05**. So the record day is the day after each league's last matchday, not a fixed 24/05 | dump | `stage-20c`, fact 3, §3, §4; see §9.8 |
| Club-spell record | `0x17B5794`: u32 streak counters, u16 + u16 counters (bit 15 of the second u16 = sacked), token at `0x17B579C`, date4 start, date4 end (`ffff0000` = open), u32 matches at `0x17B57A8`, u16 wins at `0x17B57AC`, u16 losses at `0x17B57AE` (Cagliari 37 / 2 / 29, Roma 53 / 26 / 18, Benevento 38 / 1 / 33). A sacking writes bit 7 of `0x17B579B` (`00` → `80`), the same in 4 sackings (pair 12, pair 13, stage 14) and in the two of stage 16; no field changed that looks like an evaluation score. The two u16 counters at `0x17B5798` / `0x17B579A` are a losing / winless streak (meaning inferred from a timeline over `dumps12`, `dumps13`, `dumps17`: +1 per defeat, 0 after a draw or a win; Benevento was sacked with 4/4; a slave that lost md38 went 4/4 → 5/5). Layout decoded in dumps; written on the game once: wins 2 → 13 and losses 29 → 12 (the values of a 10th-place row) in the slave of 23/06, kept after save + reload, and the coach was still sacked on 28/06: the board does not read the win / loss counters (`stage-16 §1`) | sacked bit: seen (6 sackings); counters: proven in dumps; board use of wins / losses: seen not to (one write attempt); streak meaning: inferred | `offline-3 §2`, `§4`; `stage-15 §1`; `stage-16 §1`; `stage-17 §1.4` |
| Status table | `0x17B5AB4` (above) | proven | `stage-5 §2.4` |
| Live pointer | `0x1877070`, u64 heap pointer (object whose first qword = module + `0x2A85960`) | proven | `re-notes §Il campo a 0x1877070` |

Agenda entry (`0x20`):

| Offset | Field | Conf | Source |
|---|---|---|---|
| `+0x00` | u32 kind (`1`, `4`, `7` matches; `0x0E` non-match stop; `0` + year `0xFFFF` = empty) | seen in 3 runs; kind meanings not settled | `stage-4 §1`; `seacal.py:agenda` |
| `+0x04` | date4 | proven | same |
| `+0x08` | u32 match number | proven | `slsync.py:fix_agenda` |
| `+0x0C` | u32 competition | proven | same |
| `+0x10` | u32 round | seen once | `seacal.py:agenda` |
| `+0x14` | u32 2 or 3 | seen once | `stage-4 §1` |
| `+0x18` | u32 opponent token | proven | `slsync.py:fix_agenda` |
| `+0x1C` | u32 extra (for kind `0x0E`: which stop) | proven | `stage-6a §1` |

Kind `0x0E` extras: `0x16` national-team call-ups (21/08, 22/09, 30/10, 16/03, 26/05, 23/06), `0x1C` league-phase draw day 27/08, `0x05`/`0x08` deadline days 31/08 / 31/01, `0x06` window opens 01/01, `0x1B` unknown 02/12, `0x1E`/`0x1D` awards / club ranking 29/12, 30/12, `0x03` new season 01/07 (seen once, `stage-6a §1`). A month's entries are written during that month (August at creation); not reset at the season change (proven, `offline-1 item 5`; `stage-6a §1`). Away league matches were missing in one run (`stage-4 §1`).

#### 1.9.5 Time state (stage 4, `tmtransplant.py:TIMESTATE`)

| Range | Meaning (inferred) | Summer values (slave 30/06, 03/07; master 30/06, 03/07, 05/07) | Source |
|---|---|---|---|
| `0x1674DA4`-`0x1674DA6` | date copy (year, month) | 2027-06, 2027-07; 2027-06, 2028-07 (mid-advance dump), 2027-07 | `stage-4 §2`; `stage-6b §5` |
| `0x178948A`-`0x178948B` | date copy (month, day) = previous day | 30/06, 02/07; 30/06, 02/07, 04/07 | same |
| `0x17894A8` | window flag | 0 | same |
| `0x17894C2`-`0x17894C3` | date range | 0 | same |
| `0x1789518` | window flag | 1 | same |
| `0x1795D50` | window flag | 1 | same |
| `0x1795DCC` | hours left to window close (0x0A seen on deadline day); deadline day 31/01/2027: `0x0C` at the morning row, −1 at each `Salta 1 ora` (screen 'si chiuderà tra N ora/e' = the value); `0x1789518` 1 → 0 at the first hour. A same-date transplant (`loop-slave`, no `--timestate`) keeps the slave's value (slave 11, master 9 → slave 11, next hour 10; stage 14 §3) | 0 | same; `stage-14 §3` |
| `0x182447D`-`0x182447E` | date range; differs between worlds at the same date (`080a`/`090b` slave vs `0b0a`/`0c0b` master) | – | `stage-6b §5` |
| `0x1872AB7`-`0x1872ABF` | season-end period record (01/05-23/05/2027), cleared `ff…` at the season change | – | `stage-6b §5` |

Need for a copy: required on a jump out of deadline day (hang without: seen once, `stage-4 §2`); not needed in July (`stage-6b §5`, seen once), October and August with window open (`stage-9 §3`, §4, two cases). Equal in both worlds at the same date on 03/10 (`stage-9 §3`). Derived from one comparison (31/08 → 19/09).

Other tail bytes that changed at 01/07 (dates / time state, inferred): `0x1789487`, `0x17894C8`, `0x1872AB7`, `0x1787B6C` (`stage-6a §2`). Season-counter candidates, none confirmed: `0x16C6D1C`…, `0x1837xxx`, `0x1872ABA`, `0x1874096` (`stage-6b §3`).

## 2. Record formats

### 2.1 Player record (`0x17C`)

Change class (`offline-1 item 1`): `a` never changes; `b` world/time-driven (matches, dates); `c` deals and contracts; `d` user world only (differs between worlds only for user-club players). "Cross" = share differing between master and slave at the same date for B / A / AI that played / AI idle.

| Offset | Size | Meaning | Class | Cross B/A/AIp/AIi | Conf | Source |
|---|---|---|---|---|---|---|
| `+0x00` | u32 | player id | a | 0 | proven | [blockmap] |
| `+0x04` | u32 | player id again | a | 0 | proven | [blockmap] |
| `+0x08` | ≤ 40 | name, NUL-ended UTF-8 | a | 0 | proven | [blockmap] |
| `+0x30`-`+0xBF` | – | once read as abilities; never changes in 13 months | a | 0 | proven | `offline-1 item 1` |
| `+0xC0`-`+0xFB` | 15 × (u16, u16) | **competition entries** (offline-6, 03/12/2026; dump, rule inferred): one entry (u16 competition, u16 value) per competition; the first entries are the player's own and never change at a move, the following ones are the competitions of his current club (league, national cup, the continental stage the club is in, one-off cups); at every move the game removes the old club's entries and writes the new club's, AI or user (9 user-club moves, about 450 AI moves); a release clears the club part; on 01/07 the game rebuilds the club part of every player. Low bits (0-5) count cards (one yellow +1, seen once, stage 10 §3); the constant part per competition (league `0x0340`, cup `0x0280`, continental `0x02C0`) has an unknown meaning. *Old names "purchase mark" / "history pair" are wrong: `03:02C0` is AS Roma's Champions League league-phase entry, not a mark of the buying club.* The deal recipes' "history pair" (earlier read as club history); empty pair `ff ff 00 00`; the stage-5 recipe appended bytes `03 00 c0 02` (pair `0003:02C0`) at a user-club buy: right only while Roma is in the CL league phase and the player already holds `12` and `18`; `+0xE8`-`+0xFB` never changed. A yellow card in a Coppa Italia match added 1 to the `0x18` entry (`0x0280 → 0x0281`; player's entries `(0x22, 0x0280) (0x68, 0x0280) (0x26, 0x02C0) (0x12, 0x0340) (0x18, 0x0281)`); no other of the 26,475 records changed a byte here over that match. Inferred: disciplinary counters, low bits = yellow cards | c + yearly | 0 / 0.4 % / ≤0.5 % / 0 | proven (written) / seen once (card +1) / inferred (meaning) | `stage-5 §2.1`; `dealwrite.py:history_append`; `stage-10 §3` (meaning: stage 10 superseded "club history") |
| `+0xFC` | u32 | club token; `0xFFFFFFFF` = free agent | c | 0 | proven | [blockmap]; `stage-3 B1` |
| `+0x100`-`+0x103` | 4 | national-team state (changes on call-up dates) | b dated | 0 | inferred | `offline-1 item 1`; `dealmap.py` ("nation") |
| `+0x104`-`+0x107` | 4 | rewritten by the first load of a new career | b rare | 0 | seen once | `stage-1 §2` |
| `+0x108` | date4 | contract end; differs at day zero for 12,050 of 26,475 players (±1-3 years). After a buy option the end held by the outside contract node is not this field (Zé Pedro: record 31/08/2027, node 31/08/2028); a buy of the game's own (Barry, 01/08/2026, 1 year) left it at 31/08/2027, his old end | c | 0 | proven / one case (option node) | [blockmap]; `stage-1 §2`; `stage-18 §2.1`, `§3` (O-3) |
| `+0x10C` | u16 | bits 0-5 flags (`\|= 0x30` on transfer/loan, `\|= 0x04` on 01/07 release); bits 6+ appearances (+64 per match, 209,693 of 209,729 events); national-team appearances at call-up windows | b + c | 17.5 / 50.6 / 42.4 / 0.8 % | proven | `stage-2 §4`; `offline-1 item 1` |
| `+0x10E` | u8 | form: +4/+8 played, −4 not; +4/+12 on the 1st of each month | b | 57.9 / 76.2 / 47.2 / 0.9 % | proven (measured) | `offline-1 item 1` |
| `+0x10F` | u8 | bit 0 "selected" marker (set by playing or month start, cleared when the club plays without him); bit 2 set 31/12 and 30/06, cleared 182 days later (01/07 release marker); bit 5 set 02/07 for 40 | b | 2.8 / 1.9 / 0.4 / 0 | inferred (meaning) | `offline-1 item 2` |
| `+0x110` | u32 | bit `0x08000000` = "has club", rewritten at load | a | 0 | seen once | `stage-3 B2` |
| `+0x113` | u8 | bits 6-7 toggle; rewritten at every load for ~100-200 players; at the reload after a date jump bits 3-5 change instead (175 players, bits 6-7 equal: golden `loop_jump_keep_b`, sync-nucleo Task 11) | volatile | 0.4-1.5 % | proven | `offline-1 item 1` |
| `+0x114`-`+0x115` | 2 | – | a | 0 | – | `offline-1 item 1` |
| `+0x116` | u8 | condition: 100 max; user club −16…−34 per match, +5/+6 per written day; AI only around call-ups | d (daily) | 19.0 / 37.4 / 0.1 / 0.0 % | inferred (meaning), measured (dynamics) | `offline-1 item 1` |
| `+0x117` | u8 | daily random walk ±1…±4; day zero `0x12`/`0x52` for 4,277 players; game sale `0x12 → 0x52`; tool writes `\|= 0x40` (sale) / `\|= 0x41` (loan out) | b | 54.8 / 52.5 / 52.7 / 2.5 % | measured; meaning unknown | `offline-1 item 1`; `stage-5 §2.1`; `dlwrite.py:do_sell` |
| `+0x118` | u8 | user only, 12 changes in 13 months | d | 0 | seen once | `offline-1 item 1` |
| `+0x119` | u8 | +1/+2 (sometimes +12) 2-3 days after call-up windows; growth (stage 4) | b dated | 0 | inferred | `offline-1 item 1`; `stage-4 §2` |
| `+0x11A` | u8 | `1` = on loan; `\|= 0x02` transfer list; `\|= 0x04` loan list (`6` = both); cleared by loan return; contracts screen hides a player with `1`. The game's own buy of a player listed for loan and transfer (`6`) wrote `0` (Barry, seen once) | c + AI | 3.2 / 2.3 / 0.6 / 0.2 % | proven | `stage-5 §2.1`; `stage-8 §3`, `§4`; `stage-18 §2.1` |
| `+0x11B`-`+0x11F` | 5 | – | a | 0 | – | `offline-1 item 1` |
| `+0x120` | u8 | values 0-22, rare changes | b | 0.3-0.5 % | seen once | `offline-1 item 1` |
| `+0x121`-`+0x124` | 4 | AI: one yearly event; user club: daily changes | d | 24.6 / 33.6 / 0 / 0 % | inferred | `offline-1 item 1` |
| `+0x125` | u8 | +1 per match (user players); +3 in the AI yearly event | b | 11.9 / 35.8 / 7.9 / 8.6 % | inferred | `offline-1 item 1` |
| `+0x126`-`+0x12B` | 6 | – | a | 0 | – | `offline-1 item 1` |
| `+0x12C` | u32 | annual wage ÷ 12,500 yen | c | 0 | proven | `stage-5 §2.1` |
| `+0x130` | u32 | previous club; owner club during a loan; `0xFFFFFFFF` = none | c | 0 | proven | `stage-3 B1`; `stage-5 §2.1` |
| `+0x134` | u32 | never changes (not even at the season change) | a | 0 | proven (measured) | `offline-1 item 1` |
| `+0x138` | date4 | date joined (permanent move, free signing); unchanged by a loan | c | 0 | proven | [blockmap] `joined`; `stage-5 §2.1` |
| `+0x13C` | date4 | loan end; `FF FF 00 00` = no loan | c | 0 | proven | `stage-3 B1`; `stage-5 §2.1` |
| `+0x140`-`+0x147` | 8 | – | a | 0 | – | `offline-1 item 1` |
| `+0x148` | u8 | age at career start (own) | a | 0 | measured | `offline-2 §3.1` |
| `+0x149` | u8 | overall at career start (own; not the screen overall) | a | 0 | measured / seen | `offline-2`; `stage-11 §2` |
| `+0x14A`-`+0x14E` | 5 | – | a | 0 | – | `offline-1 item 1` |
| `+0x14F` (bits 0-6) … `+0x167` | 25 × 7 bit | **the 25 abilities of player s+1** (screen values exactly): value 0 = bits 24-30 of u32 `+0x14C`, values 1-24 = bits 0-6/7-13/14-20/21-27 of u32 `+0x150`…`+0x164`. Index → screen: 0 Comportamento offensivo, 1 Comportamento difensivo, 2 Comportamento PT, 3 Dribbling, 4 Controllo palla, 5 Possesso stretto, 6 Finalizzazione, 7 Passaggio rasoterra, 8 Passaggio alto, 9 Colpo di testa, 10 Recupero palla, 11 Aggressività, 12 Calci piazzati, 13 Tiro a giro, 14-17 Presa / Respinta / Riflessi / Estensione PT, 18 Velocità, 19 Contatto fisico, 20 Controllo corpo, 21 Potenza di tiro, 22 Accelerazione, 23 Elevazione, 24 Resistenza. User players: ±1 when a `0x16BF720` counter wraps (counter → index: 1→0, 2→1, 3→2, 4→3, 5→4, 6→5, 7→6, 8→7, 9→8, 10→9, 11→10, 12→11, 13→12, 14→13, 15→14, 16→15, 17→16 (inferred), 18→17, 20→18, 21→19, 22→20, 23→21, 24→22, 25→23, 26→24); AI players: steps on 01/01 and 02/07 | b, d | – | seen (150/150 values), counters measured (99/99) | `stage-11 §1`, `§4` |
| `+0x168` | u8 | **current age of player s+1** (screen "Età"); +1 at 01/01 | b yearly | 0 | seen (6/6) | `stage-11 §1`; `offline-1 item 1` |
| `+0x169`-`+0x16D`, `+0x16F`-`+0x17B` | – | never; `+0x17A` differs between careers created on different days (7,083 players) | a | 0 | seen once | `offline-1 item 1`; `stage-7 §3` |
| `+0x16E` | u8 | 4 changes | rare | 0 | – | `offline-1 item 1` |

Note: counter 3 → index 2 and 17 → 16 follow from the order (both 0 for outfield players), not from a seen wrap.

Not in the player record: shirt number (`C(t)+0x29A`), role and formation (`0x0CB7D84`, `T(t)+0x220`) (`offline-1 item 1`).

### 2.2 Club stat slot (`0x14`, at `C(t)+0x2EC` / `+0x300` / `+0x314`)

| Offset | Field | Source |
|---|---|---|
| `+0x00` | u16 competition (`0xFFFF` = none) | `stage-2 §2` |
| `+0x02` | u8 points | `resmap.py:read_slot` |
| `+0x03` | u8 played | same |
| `+0x04` | u8 won | same |
| `+0x05` | u8 drawn | same |
| `+0x06` | u8 lost | same |
| `+0x07` | u8 away wins | same |
| `+0x08` | u32 goals for | same |
| `+0x0C` | u32 goals against | same |
| `+0x10` | u32 away goals for | same |

- Updated by the game incrementally per match; played detail records are not re-read (proven, `stage-2 §2`).
- Equal to the table computed from detail records in every unwritten dump (proven).
- Computed rule (`resmap.py:computed_table`): win 3, draw 1; `away wins` and `away goals for` count only the away side.
- Reset on 02/07 keeping only the competition code (seen once, `stage-6a §2`).
- An extra-time win counts as a win (3 pts) in the cup slot: Roma, 0-2 after extra time, had 3 pts, 1 played, 1 won, 2-0 (seen once, `stage-10 §4`).
- Matches written from outside are not counted in the slot: cup `+0x300` (Roma's tie in another world: `0x18` slot all zeros) and EL `0x405` (seen, `stage-10 §4`, `§7`).
- At most 3 slots per club (`+0x2EC`, `+0x300`, `+0x314`). Roma (Serie A, Coppa Italia, `0x1402` = the CL qualifier tie lost in August) and AZ Alkmaar (`0x15`, `0x1B`, `0x5A`) had no `0x405` slot in the EL league phase; 24 of 36 EL clubs had one (seen once, `stage-10 §7`). That a club with three taken slots gets none for a later competition is inferred.
- The board's end-of-season evaluation (28/06) does not read it: with Cagliari's slot rewritten to 10th-place values (and the displayed table and the match records too) the coach was still sacked (seen twice, `stage-14 §1.3`).

### 2.3 Match records

Matchday-array record (`0x20`):

| Offset | Field | Conf | Source |
|---|---|---|---|
| `+0x00` | u32 home token (`0xFFFFFFFF` = not decided) | proven | `calmap.py:record` |
| `+0x04` | u32 away token | proven | same |
| `+0x08` | u16 match number | proven | same |
| `+0x0A` | u16 `0xFFFF` | proven | same |
| `+0x0C` | u16 competition (CL qualifier records: `0x02`) | proven | `stage-1 §3` |
| `+0x0E` | u16 `(position << 6) \| round` | proven | same |
| `+0x10` | 4 × u32: leagues `0x07F7FFFF` (unchanged after the match); cups: links (u16 comp, u16 slot/round) | proven (league) / inferred (cup) | same |

Detail record (`0x254`):

| Offset | Field | Conf | Source |
|---|---|---|---|
| `+0x00` | u32 match number | proven | `calmap.py:detail` |
| `+0x04` | u16 competition | proven | same |
| `+0x06` | u8 round index | proven | same |
| `+0x07` | u8 flags: `0x20` unplayed, `0x60` played (`0x40` = played); qualifier ties #5732-#5747 (comp `0x0402`…`0x2002`) carry `0x00` (first leg) / `0x10` (second leg) when unplayed and `0x40` / `0x50` when played, so `0x50` = played second leg, not penalties; "unplayed" is only "bit `0x40` clear" | proven (`0x40`) / seen in 2 dumps (`0x00`, `0x10`, `0x50`: day-zero master and 22/09 master of stage 7, sync-nucleo Task 2) | `stage-1 §3`; `stage-7 §2` |
| `+0x08` | date4 (same for a whole league matchday; equal in both worlds) | proven | `stage-1 §3` |
| `+0x0C` | u32 0/1, random per creation, meaning unknown | proven (random) | `stage-1 §3` |
| `+0x10` | u32 kick-off hour, random per creation | proven | `stage-1 §3` |
| `+0x14` | u32 home token | proven | same |
| `+0x18` | u32 away token | proven | same |
| `+0x1C` / `+0x1D` / `+0x1E` | u8 home goals in regular time / in extra time / penalty shoot-out goals | proven (`+0x1C` goals) / seen on screen (4 ties) and in dumps (8 ties) (split) | `stage-1 §3`; `stage-10 §4` (supersedes "`+0x1D`-`+0x1E` unknown"); `pmcup.py` |
| `+0x1F` / `+0x20` / `+0x21` | the same for the away side | same | same |
| `+0x22`-`+0x23` | – | – | `stage-2 §2` (entries start at `+0x24`, not `+0x20`) |
| `+0x24` | home entries: 17 × `0x10` | proven | `stage-2 §4` |
| `+0x134` | away entries: 17 × `0x10` | proven | same |
| `+0x244`-`+0x253` | – | – | – |
| Result part (copy unit) | flag bit `0x40` of `+0x07` + bytes `+0x1C`-`+0x253` | proven | `lpsync.py:b_match_copy`; `reswrite.py:do_copy --events` |

Score on screen = regular + extra time; "TS" above the score when extra time was played, "Rig h-a" under the score for a shoot-out. Flags stay `0x60` (no extra-time or penalty flag). Player-entry goals include extra-time goals. Tools reading only `+0x1C`/`+0x1F` (`calmap`, `resmap`, `slsync` print) print the regular-time score (e.g. "Avellino 0-0 Roma" for 0-2 after extra time); the copy unit is unaffected. Examples: `02 01 07 | 02 01 06` = 3-3, penalties 7-6; `00 02 00 | 00 01 00` = 0-0, 2-1 after extra time (seen, `stage-10 §4`).

A played match's record is written after the post-match screens: at the full-time screen it was still unplayed (flags `0x20`, 0-0) (seen once, `stage-10 §3`).

Player entry (`0x10`):

| Offset | Field | Conf | Source |
|---|---|---|---|
| `+0x00` | u16 player slot (`0xFFFF` = empty entry) | proven | `resmap.py:entries` |
| `+0x02` | u16 0 | proven | same |
| `+0x04` | u32 player id | proven | same |
| `+0x08` | u8 goals | proven (sums = rankings) | `stage-2 §4` |
| `+0x09` | u8 assists | proven | same |
| `+0x0A`-`+0x0B` | always 0 (in 3,118 matches); also 0 for a player booked in a played match: cards are not in the entry | proven | `stage-8 §5`; `stage-10 §3` |
| `+0x0C` | u32 bits: minutes 0-6 (90 in simulated matches; real time on the pitch in played ones), rating × 10 bits 7-13 (= the "Pagelle" × 10), line-up slot 14-20; top bits 3 | medium/seen | `stage-2 §4`; `stage-8 §5`; `stage-10 §3` (superseded "always 90") |

Simulated (skipped) matches: exactly 11 entries per side, all 90 minutes; no bench, no substitutes, no cards (measured on 16,926 sides, `offline-1 item 2`).

Played (not skipped) matches store the bench and substitutes (up to 17 entries per side; seen 14 and 12) and real minutes in bits 0-6 of `+0x0C` (45/45 for a half-time substitution, both in line-up slot 0; 0 minutes and rating 0 for an unused bench player); cards are not in the entry (`+0x0A`/`+0x0B` stay 0); goals and assists = the screen (seen once, `stage-10 §3`; `resmap.py match`).

### 2.4 Outside-block standings row and ranking row

Standings row (`0x14`, `resmap.py:unpack_row`): `+0x00` u32 token; `+0x04` u32 rank; `+0x08` u8 points; `+0x09` 24 bits: won 0-5, lost 6-11, drawn 12-17, away wins 18-23; `+0x0C` 24 bits: goals for 0-11, against 12-23; `+0x0F` u8 played; `+0x10` u32 away goals for (proven, `stage-2 §2`).

Ranking row (`0x14`, scorers and assists): `u32 player slot, u32 id, u32 club token, u32 rank, u32 count`; 40 rows max (proven, `stage-8 §5`; `dlrank.py`).

### 2.5 Club token

| Item | Rule | Conf | Source |
|---|---|---|---|
| Index | `token & 0x3FFF` (club record and team-sheet index) | proven | [blockmap]; `stage-8 §1` |
| Team id | `token >> 14` | proven | [blockmap] |
| Examples | AS Roma `0x001F4023` (id 125, index 35); Cagliari `0x00500016` (22); Benevento `0x0422013B` (315); Brentford `0x04150003` (3); Frosinone `0x04228019` (25); Al Ahli SFC `0x015141CB` | proven | `stage-1 §1`; `stage-7 §3`; `re-notes §ID utili` |
| None | `0xFFFFFFFF` | proven | – |
| English clubs (stage 20a, dump) | AS Roma `0x001F4023` (as above); Wrexham AFC `0x05ED410F` (EFL Championship) | proven (dump) | `stage-20a-report`; `s20.py date` |
| Index 731 | "no club" marker in `+0x28C` of the user club; team-sheet entry 731 = user formation | proven | `stage-3 A2`; `stage-8 §1` |

### 2.6 Competition codes seen

| Code | Competition | Conf | Source |
|---|---|---|---|
| `0x11` | Premier League (#0-379 s1) | proven | `stage-1 §3` |
| `0x12` | Serie A (#380-759 s1, #932-1311 s2) | proven | `stage-1 §3`; `stage-6a §2` |
| `0x13`, `0x14`, `0x15`, `0x16` | LaLiga, Ligue 1, Eredivisie, Liga Portugal | proven | `seacal.py:NAMES` |
| `0x32`, `0x4F`, `0x50`, `0x51` | Bundesliga, EFL Championship, LaLiga 2, Ligue 2 | proven | same |
| `0x52` | Serie BKT (#3684-4063 s1) | proven | `stage-1 §3` |
| `0x4F` (detail) | EFL Championship: off `0x0d85b44`, 46 matchdays x 12 matches (552 matches, numbers 2364-2915), 24 clubs; first matchday 22/08/2026, last 11/06/2027 | dump | `stage-20a §3`; see §9.5 |
| `0x17` (English) | **FA Cup** (seen: the draw on screen = the `0x17` records); the English Community Shield is `0x56` (inferred); no League Cup exists on screen (20a, seen) | seen | `stage-20a`, fact 2; see §9.5 |
| `0x53` | **English Promotion Play-off** (EFL Championship, `seacal comps`: `comp 0x53, leagues: EFL Championship x4`): records created on 12/06/2027 (absent in the 11/06 dump), two-legged semi-finals 3rd v 6th and 4th v 5th on 15/06 and 18/06, final 24/06 (#10391-#10395). Not `0x4F`: `psrank`'s rank does not count it. Wrexham (24th) not in it. Gone at 01/07: no `0x53` slot in the slave's dump after its own season change (20d, dump, seen once, forced title; §9.9). `0x54` (LaLiga 2) and `0x55` (Serie B) also appeared in the same dump: the other play-offs (code-to-name read from the dump, not confirmed on screen) | dump (20c) | `stage-20c`, facts 4, 5; see §9.8 |
| `0x73`-`0x76`, `0x86`, `0x93` | Belgium, Russia, Greece, Turkey, Scotland, Denmark leagues (`0x85`, `0x8D` also seen in tables) | seen | `seacal.py:NAMES`; `offline-1 item 4` |
| `0x17`-`0x1C`, `0x35`, `0x7A`-`0x7D`, `0x89`, `0x8E` | national cups (`0x18` Coppa Italia, `0x17` English FA Cup; the earlier name "English League Cup" was wrong: no League Cup exists in the game, 20a, seen) | proven (codes); `0x17` name corrected, seen | `stage-1 §3`; `stage-7 §3`; `stage-20a` fact 2 |
| `0x56`-`0x82` | national supercups (`0x59` Supercoppa) | seen | `stage-1 §3`; `stage-6a §2` |
| `0x07` | UEFA Super Cup | seen | `stage-1 §3` |
| `0x0402`…`0x2002` header / `0x02` record | CL qualifier ties (tie = code >> 10) | seen | `stage-1 §3`; `seacal.py:cname` |
| `0x403`, `0x405`, `0x404` | CL / EL league phase; Conference (inferred) | seen | `stage-6a §1` |
| `0x04`, `0x06` | CL / EL knockout | seen | `stage-6a §1` |
| `0x01` | Club World Cup | seen | `stage-6a §1` |
| `0x69`, `0x6B` | pre-season cup groups | seen | `stage-1 §3` |
| `0x6A` | winter South-American cup | seen | `stage-6a §1` |
| `0x67` | friendly (#10277) | seen once | `stage-6a §2` |
| `0x1D`, `0x1E`, `0xA6`, `0xA7` | calendar-year leagues (Brazil, Argentina, MLS) | seen | `stage-6a §1` |
| `0x42C`…`0x1829`, `0x2E` | national-team tournaments (groups, KO) | seen | `stage-6a §1` |

Outside-region directory ids are not competition codes (`0x11 → 0x09`, `0x12 → 0x0A`, `0x32 → 0x27`, `0x52 → 0x45`, `0x73 → 0x6F`, `0x86 → 0x89`; `offline-1 item 3`).

## 3. Outside-block region (displayed tables, scorers, assists)

| Item | Value | Conf | Source |
|---|---|---|---|
| Find | private writable region of exactly `0x3B0000` bytes with u32 `0x003AFFE0` at `+0x08` (tools: the one region of that size) | proven (size) / seen once (`+0x08` check) | `offline-1 item 3`; `dlrank.py:region_base` |
| Base | changes between sessions and between loads (`0x7ff4e5240000` → `0x7ff4e4de0000` in one session); re-find after every load | proven | `stage-7 §2` |
| Saved in the save file | rows persist across save + reload | proven | `stage-2 §2` |
| Read by | menu table, `Database → Info Competizione → Classifica`, rank in `Programma`, `Classifica gol/assist` | proven | `stage-2 §2`; `re-notes §Cosa resta fuori dal blocco` |
| Header `+0x00` | u32 0, u32 0, u32 `0x003AFFE0`, u32 0 | seen once | `offline-1 item 3` |
| Directory `+0x10` | 100 entries of `0xB4`, all used: u32 directory id; 2 season slots of `0x58`: u32 id, u32 season year, 20 × u32 block index (`FFFFFFFF`-ended); free slot = id `0xFFFF`, year `FFFFFFFF`. At the season change the free slot gets the new season's block; the old season's slot stays | seen (5 master snapshots; master and slave of pair B identical at 30/06 and 01/07) | `stage-12 §2`, `§3.4` |
| Table block `k` | `+0x4660 + k × 0x187C` | proven (34 addresses, 5 sessions) | `offline-1 item 3` |
| Block `+0x000`-`+0x013` | u16 code, u16 season year; u32 code (`0xFFFF` for `0x0403`, `0x0409`…); **u32 kind** (1 = table: leagues, league phases, groups; 3 = knock-out cup, supercup, qualifier tie; 2 = `0x02`/`0x03`/`0x05`/`0x08`/`0x09`/`0x0F`; 4 = new `0x67`/`0x87`/`0x88`; 5 = `0x33`/`0x77`; 6 = `0x85`/`0x8D`; 0 = `0x0403`/2027 when created); u32 1 (0 for `0x0403`…); date4 of the last rebuild (`FF FF 00 00` = never) | seen | `stage-12 §2` |
| Block `+0x014` | 40 club slots × 16 bytes: token, `ffffffff`, 0, `0x2B`; user club first in its league at the season start; **in rank order** at the season end (Serie A 2026, 23/06/2027, both worlds) | seen | `stage-12 §2`; `stage-14 §1.1` |
| Block `+0x318` | current table, one row per club | proven | same |
| Block `+0x6DC` | previous table (arrows), preceded by its row count; exists from matchday 2 | seen | `offline-1 item 3`; `stage-2 §2` |
| Block `+0xAD8` | scorers, 40 rows | proven | `stage-8 §5`; `stage-9 §2` |
| Block `+0xE04` | assists, 40 rows | proven | same |
| Written on the game | whole table blocks (`tools\prtab.py`): 1 block in a master (12 bytes: two clubs' identities exchanged), 111 blocks master → slave by the copy rule (120,241 bytes); shown at once by `Database → Info Competizione` and the menu panel, byte-identical after save + reload in both worlds | seen | `stage-14 §1.1`, `§1.2`, `§5` |
| Region tail k ≥ 600 | `+0x39A970`…`+0x3A2EDD` hold other records (dates, player ids, the user club's token; news / events, inferred); 676 bytes differ between the two worlds of a pair after every table block was copied; not table blocks, never written | seen once (dump) | `stage-14 §1.4` |
| Blocks at 31/08/2026 | 0 PL, 1 Serie A, 2 LaLiga, 3 Ligue 1, 4 Eredivisie, 5 Portugal, 6 Bundesliga, 7 Championship, 8 LaLiga 2, 9 Ligue 2, 10 Serie BKT, 11 Belgium, 12 Russia, 13 Greece, 14 Turkey, 15-18 Scotland, 19-23 Denmark, 24-47 allocated empty, 60-61 pre-season groups | seen once | same |
| Known offsets | Serie A table `+0x61F4`, previous `+0x65B8`, scorers `+0x69B4`, assists `+0x6CE0`; PL table `+0x4978`; Serie BKT `+0x13E50`, scorers `+0x14610`, assists `+0x1493C`; season-2 Serie A in a slave after its own change `+0xC8778` (block 128) | proven | `stage-2 §2`; `stage-7 §2`, `§4`; `stage-8 §5`; `stage-9 §2` |
| Rule to find a league's block | season year Y = year if month ≥ 7 else year − 1; the block whose header = (competition code, Y); if two, the higher k | inferred (never seen on a season-2 master block) | `offline-1 item 3` |
| Non-user league run | exists (master holds Serie BKT, slave holds Serie A); Serie BKT run absent in the master at 01/08, present from md1 | seen / inferred | `stage-7 §2` |
| Tie order | not the tools' order: national rules (England, France, Netherlands, Portugal, Belgium, Scotland, Denmark: points, GD, GF, equal clubs share the rank; Spain, Greece, Turkey, Italy at season end: points, recursive head-to-head mini-league, GD, GF; Italy in season: rank by points only, internal order unexplained) | inferred | `offline-1 item 4` |
| Rows written by tools | computed from detail records, sorted points, GD, GF, then a hint order; rank = 1 + clubs with more points | proven | `resmap.py:ext_rows_for` |
| Rebuild by the game | at each matchday from the club stat slots (current table) and from all detail entries (rankings) | proven | `stage-2 §2`; `stage-8 §5` |
| Continental blocks | k 50 code `0x04`, 52 `0x403` (CL league phase, 36 rows), 62 `0x05`, 63 `0x06`, 64 `0x405` (EL league phase, 36 rows; region `+0x66560`, year 2026), 51/53-59 CL qualifier ties `0x402`…`0x2002` (empty), at 15-24/10/2026; block `+0x014` = the 36 participants, rows at `+0x318` in the usual format | seen | `stage-10 §7`; `pmext.py blocks` |
| EL league-phase rows | rebuilt by the game at each EL matchday from per-club stats (the `0x405` stat slot where the club has one; unknown store for clubs without one, e.g. Roma, AZ Alkmaar); matches written from outside are not counted (after EL matchday 6: 33 of 36 rows = the table computed from detail records; Roma, AZ, Crvena Zvezda each missed exactly the written matches; Crvena Zvezda's row = its `0x405` slot); `Database → Info Competizione → Competizioni int. (Club) → UEFA Europa League → Fase a gironi` shows these rows | seen once | `stage-10 §7`; `pmext.py calc` |
| Slave-born world | the EL block of a slave-born world kept its own club list (participants of its own pre-birth qualifiers, never corrected by a transplant) and zero rows (rank only) until written; a whole block written from another world (743 bytes differing) is shown at once and kept across save + reload; the club list then stays the written one at the next rebuild | seen once | `stage-10 §7`; `pmext.py write` |
| Season change (`Stagione successiva`, 30/06 → 01/07), master and slave alike | old-season blocks kept unchanged (only `+0x10` = 01/07); one new block per competition appended after the last used position, new members, rank `FFFFFFFF`, 0 points (k 126-185; Serie A 2027 = k 128, Serie BKT k 129 in three careers: stage-6 master, pair-B master, pair-B slave); first stop: nothing; first matchday: the new blocks filled; new European league phases at the 27/08 draw; T1 seen (stage 17): both worlds' own changes relegate the same clubs (Parma, Venezia, Genoa; up Cremonese, Palermo, Arezzo) and allocate the same positions / directory (`pqtab`: COPY 23, SAME 163, no SKIP, no COPY+DIR; Serie A 2027 k 128 in both); the two games draw **different** calendars for the new season (380 pairings differ), the T1 transplant gives the slave the master's | seen; T1 seen once | `stage-12 §2`, `§3.4`; `stage-17 §2.3`, `§5` |
| Positions in a pair | pair B master and slave: same header at every position (127 at 30/06, 187 at 01/07 after each world's own change), identical directory; contents differ (each world's own tables) | seen once | `stage-12 §3.4` |
| Screens after the change | from 01/07 `Database → Info Competizione` shows the new season block (all 0, rank "-"); `Classifica gol` / `assist` / `Titoli individuali` / `Migliore squadra` greyed until the first matchday; `Partita di precampionato` leaves the country list | seen | `stage-12 §2` |
| Rule to copy a block master → slave | position k when the master's header is in use, the slave's k has the same (code, year) or is free, and the year is a season in the slave's directory; never by the kind field | proposed; holds for T1 positions (stage 12) and was **written once on the game** (same-date pair at 23/06: COPY 111 written and kept, SAME 13, 0 COPY+DIR, 0 SKIP; stage 14 §5); fails by position after T2/T3 (stage 13 §2.6); same-date pair in January (stage 16): COPY 87, SAME 33 written and kept; **after a matchday on top of the copy the slave went on from it (rows = stat slots for every club, no crash)** (stage 16: md25; stage 17: md2 on top of the T1 copy); after T1 (stage 17): COPY 23 written (Serie A 2027 in the master's club order), and again after md1 (COPY 80); also before the last matchday (COPY 107) and at 30/06 (COPY 47) | seen (matchday on top of a copy: seen in 2 slaves; T1 copy: seen once) | `stage-12 §3.5`; `stage-13 §2.6`; `stage-14 §5`; `stage-16 §3`, `§6`; `stage-17 §1.2`, `§2`, `§6` |
| Stat slots after a same-date transplant | equal to the master's (they are in the block); the region rows stay the slave's own until the table copy; after the next matchday rows = slots. For what the slave **shows** (table, scorers, assists) the copy is needed; for what the game computes at the next matchday the stat slots are enough (inferred from rows = slots after md25 and stage 10 §7) | seen (dump + screens); the last point inferred | `stage-16 §3`, `§6` |

Known (slave), after the rows above:
- T1 (slave did its own season change, then transplant): the displayed Serie A is a new block 128 (year 2027) with the slave's own members; after the transplant the game only re-ranks it with all values 0; writing computed rows at block `+0x318` fixed it and the game kept it (seen once, `stage-7 §4`). Seen again as T1 on the game (stage 17 §2.4): after the transplant the rule's copy (COPY 23, SAME 163) showed Serie A 2027-28 all 0, rank "-", in the master's club order (Roma first, the user icon on Cagliari), kept by the game through md1 and md2.
- T2/T3 (slave skipped the change): the displayed table stays the 2026 block (`+0x61F4`) with old members; writing computed rows with the new members fixed it (seen once, `stage-6b §3`).
- T3 seen again (stage 13, different leagues after B's relegation): after the transplant the slave keeps its own 2026 league blocks and has no 2027 directory slot for them; it shows its own 2026-27 tables (menu panel empty); at its first matchday the game re-ranks the **old** 2026-27 block (old members, old points). Its own summer allocates other 2027 blocks (4-club pre-season groups `0x042C`…`0x102C`) at k 126-129, i.e. where the master holds Serie A / Serie BKT 2027: a copy by position is impossible after a skipped change (`pqtab.py`: SKIP 24, COPY+DIR 62). Seen; `stage-13 §2.3`, `§2.6`.
- Unknown: whether rewriting the club list at block `+0x014` lets the game fill a run by itself (`offline-1 item 3`). (Whether the master gets a new year-2027 block at its own change: answered, yes, see the rows above.)

## 4. Write sets

General rules for every write (proven, all stages):
1. Whole block saved before the write; only differing ranges written; read back.
2. The live pointer `0x1877070`-`0x1877077` is never written.
3. The menu does not re-read the block: save + reload after a write to see a coherent menu (`stage-4 §2`).
4. Verify after reload: block = written block except §6 bytes.
5. Loop order (proven: `stage-7 §2`, `stage-9 §2`): the slave plays B's match(es) and stops; B's matches go into the master before the master reaches their date; the master catches up to the slave's date; B's player records and squad parts go into the master only at the same date; then the transplant.

Notation in recipes: "M" = taken from the master dump, "S" = kept from the live slave, "C" = computed.

### 4.a Birth of the slave, different leagues (`lpsync.py:cmd_birth_slave`)

Preconditions: both careers at the same date (day zero); different user clubs; each file loaded once and saved before its dump (first-load change, §6).

1. Start from M (whole block).
2. S: tail `0x1642A30`-`0x1880000`; user formation `0x0CB7000`-`0x0CB8000`; pointer `0x1877070`-`0x1877077`.
3. S: user markers of both user clubs: `C(A)`, `C(B)` `+0x28C`-`+0x293` and `+0x41C`-`+0x41F`.
4. S: B's league `L` = the competition where B has ≥ 30 records in S's array: matchday array `[first matchday off, last matchday off + 0x208)` and detail records `[D(min n), D(max n + 1))`.
5. S: `L`'s membership list (located per §1.4), `4 × members` bytes.
6. S: B's whole player records for every slot whose `+0xFC` is B in M or in S (requires same id in that slot); B's squad parts (`C(B)+0x14C`-`+0x28B`, `+0x294`-`+0x2EB`, `+0x426`).
7. C: rebuild the per-day calendar for B (§4.e rule).

Verified (pair B and Brentford, proven): 18,659 ranges / 82,985 bytes (B), 26,034 / 91,985 (Brentford); read-back equal; reload = written except pointer; born-world diff 18,513 / 19,471 bytes, user overlay only (no player record, calendar, detail record, order list or team sheet differs); slave strip shows the master's cup draw; master `Database` shows B's squad (`stage-7 §1`, `§3`). Day calendar changed 1 entry each time (cup R1 draw).

### 4.b Birth of the master side (`lpsync.py:cmd_birth_master`)

Live = master, same date. From the reloaded slave dump:
1. S: `L` matchday array + detail records (same range rule; the matchday offsets must be equal in both worlds).
2. S: `L`'s membership list (must be at the same offset in both worlds).
3. S: B's player records (slots of 4.a step 6) + B's squad parts.

Verified (proven): 793 ranges / 7,599 bytes (5,364 differing: 2,864 detail headers, 2,394 array, 63 order list, 43 player bytes); reload = written except pointer (`stage-7 §1`; Brentford 791 / 7,016).

The cup draws of both worlds come from the master (via 4.a step 1); B's per-day calendar follows them (`design §5.2`; `stage-7 §1`).

### 4.c Same-league birth (`slsync.py:cmd_birth_slave`, `cmd_birth_master`)

`reorder(blk, L, T)` (`slsync.py:reorder`), for every matchday of `L` where `T`'s record index `k ≠ 0`:
- array: swap bytes `+0x00`-`+0x07` (home, away) of record 0 and record `k`; match number, `0xFFFF`, competition and `(position << 6 | round)` stay;
- detail: swap bytes `+0x07`-`+0x253` between `D(n0)` and `D(nk)`; `+0x00`-`+0x06` (number, competition, round) stay.
- Self-inverse per world: `reorder(M, L, B)` = slave order; `reorder(S, L, A)` = master order. B's match is identified by (matchday, home, away); its number differs between worlds except on A-B clash days.

Slave (live), same date:
1. C: `reorder(M, L, B)`.
2. S: tail, formation, pointer, user markers of A and B (as 4.a).
3. S: `L`'s membership list (B first).
4. S: B's player records + squad parts (4.a step 6).
5. C: per-day calendar for B (§4.e rule).
6. C: agenda fix (`slsync.py:fix_agenda`): for each of the 192 entries with kind ∉ {0, `0xFFFFFFFF`}, comp ≠ `0xFFFF`, match number below the detail scan bound (12,975; entries at or past it are skipped, as the tool does): if `D(num)` involves B on the entry date, keep; else take B's single match on that date (same comp, else any comp) and write its number at `+0x08`, opponent at `+0x18`; leave it if 0 or ≥ 2 matches.

Master (live): B's player records + squad parts only (`L` is the master's own).

Verified (seen once for the birth; loop of 4.d proven): 19,018 ranges / 83,821 bytes; reload = written except pointer; after reorder array 0 / detail 0 bytes differ; rest 19,585 bytes user overlay; `Programma` OCR 41/41 (master), 39/39 (slave) against the other world's block; day calendar 1 entry changed, agenda 0 (`stage-9 §1`).

Other numbering (W, `--whole`): swap the two `0x20` array records whole, detail records untouched; needs the per-day calendar (37 entries) and agenda renumbered; one matchday played correctly (seen once, `stage-9 §1`).

### 4.d Loop transplant master → slave, same date (`lpsync.py:cmd_loop_slave`, `slsync.py:cmd_loop_slave`, `dlwrite.py:cmd_slave`)

Precondition: B's matches and B's player records + squad parts already written into the master at this date (4.f), so M holds B's records = S's.

1. M: whole block (same league: `reorder(M, L, B)` first).
2. S: tail, formation, pointer, user markers of A and B.
3. S (same league only): `L`'s membership list.
4. M: date `0x1642A2C`-`0x1642A37`.
5. Optional M: `TIMESTATE` ranges (§1.9.5).
6. S where needed (`b_match_copy`): for each B match played in S whose record in M has the same clubs and is unplayed or has another result body: flags `+0x07` = M's with bit `0x40` from S; `+0x1C`-`+0x253` from S.
7. C: if step 6 touched B's league: recompute every club's stat slot for that competition from detail records (`reswrite.py:apply_table`).
8. C: per-day calendar for B (§4.e rule); same league: agenda fix (4.c step 6).
9. Outside region (S): for both users' leagues write the current table rows (proven: computed rows, `reswrite.py ext COMP`); scorers and assists rows copied from M's region (`dlrank.py write`, proven `stage-8 §5`, `stage-9 §2`). Offline proposal: copy each whole block `+0x000`-`+0x187B` from M byte for byte (inferred; run once for one block, the EL league phase k 64 from another world: shown at once, kept across save + reload, then rebuilt by the game from its own stats at the next EL matchday, `stage-10 §7`).

Verified (proven): pair B 4 rounds, Brentford 1, same-league 5 transplants, stage-8 rounds; worlds diff after reload = user overlay (~20,000-21,700 bytes) + load bytes (§6); B's matches never replayed; tables equal on screen; scorer list right after `dlrank write` and after the next matchday (`stage-7 §2`; `stage-9 §2`; `stage-8 §3`, `§5`). Mismatches left: tie order, arrows (previous run not written), strip venue of cup matches. Stage 13: same-league pair Roma / Cagliari 24/10/2026 → 23/06/2027, 9 cycles (7 same-date transplants, one 3-day jump after the head-to-head), product return unit at every return (`keep_club_players`, 9 of 9; `= clubb + bfix` 3 of 3 via `pqcross.py`); worlds after reload: player records 0 bytes, detail records 0 after reorder (`stage-13 §1`). Stage 14: same date, different hours on deadline day (slave 11 hours left, master 9): transplant loads, the slave keeps its own hour and its hourly stops.

### 4.e Loop transplant with date jump

Same as 4.d with M's date > S's date (backward jump refused by all tools). Additions:
- `--keep-b` (`slsync.py:cmd_loop_slave`): after step 6, B's player records (slots where B is the club in M or S) and B's squad parts from S. Use when M's copies of B lack the slave's latest matches (M not yet at the slave's date when players were last copied). Seen once (3-day jump, `stage-9 §4`). Not used in the clash jump (M's B records already held the slave's records + the clash).
- `--timestate`: required when S is on deadline day (§1.9.5).
- Per-day calendar rebuild (`tmtransplant.py:rebuild_daycal`, used by lpsync / slsync / dlwrite):
  1. `Y` = u16 at `0x1642A2E` of the new block.
  2. For every detail record (valid numbers up to the scan bound) with B as home or away, played or not, dated in year `Y` or `Y + 1`: index = (date − 1 January of the date's year) in days; entry = `u16 num, u16 comp, u32 round (detail +0x06), u32 2, u32 B`. Later dates overwrite earlier ones at the same index (sort by date, number).
  3. For indices 0-364 with no built entry: keep the current entry if it is non-empty with number `0xFFFF`; else write the empty entry.
- Season-change variant of the rebuild (`ssntransplant.py:rebuild_daycal`): index = day of year in the non-leap year 2027 (29/02 → 28/02); per index the earliest match dated today or later, else the latest past match of the current season (01/07/Y … today); placeholders kept as above.

Verified:
- 19 days out of deadline day, no B match inside, `--timestate`: loads, advances, strip right (seen once, `stage-4 §2`). Without `--timestate`: hang after the first match (seen once).
- 3 days with `--keep-b` (seen once, `stage-9 §4`); 12 days after the clash (seen once, `stage-9 §3`).
- 3-day jump after the head-to-head (01/02 → 04/02, stage 13): the not-reloaded written slave crashed on the next match day (`c0000409`, `ucrtbase.dll +0xa527e`); the reloaded file passed. Not reproduced. Safer rule: save and reload before advancing (`stage-13 §6`).
- Losses: user-side tail of the jumped days (~1,800 bytes for 3 days, ~3,000 for 12, ~2,600 for 19 in `0x16BF000`-`0x16C4FFF`); training points `0x16EE868`; condition recovery of B's kept records; a pending renewal cancelled (seen once, `stage-4`: a deadline-day jump with a hang). Superseded by `stage-10 §5` for a normal jump: a pending renewal, transfer offer to an AI club and incoming offer all survived an 11-day jump (03/01 → 14/01), save + reload, and were answered normally afterwards (seen once per case; §5).

Proposed field merge for B's records in a jump (base = S's record; from M only dated events inside the jump as deltas; loan returns and expiries by the game's rule) — `offline-1 item 1`, inferred, not run. Simpler rule there: no jumps across 31/12-01/01, 30/06-02/07, 31/08-01/09.

A B match inside the jump (M's AI already played it): repair `tmunplay.py` (flag + `+0x1C`.. from the pre-jump slave, slots recomputed, date + `TIMESTATE` back) worked once, but player data counts twice (`stage-4 §2` case Y). Avoid.

### 4.f Return of club B into the master (`lpsync.py:cmd_clubb`, `slsync.py:cmd_clubb`, `cmd_cupfix`)

Live = master.
1. Same league: C = `reorder(S, L, A)` (S's `L` back in master order); abort if any (matchday, position) pairing then differs from M.
2. Matches (any date, any competition): for each B match played in S, at the same number in M with the same clubs, unless M already has it played with an identical body: flags `+0x07` = M's with bit `0x40` from S; `+0x1C`-`+0x253` from S. Report M's own AI result if it had one.
3. C: if B's league was touched, recompute all stat slots of that competition from detail records (`reswrite.py:apply_table`). Cup slots `+0x300` are not recomputed by the tools.
4. Only at the same date (`--no-players` otherwise): B's player records (slots where B is the club in M or S), copy unit **`P(s−1)+0x14F…+0x17B` and `P(s)…P(s)+0x14E` from the slave; `P(s)+0x14F…+0x17B` stays the master's unless s+1 is also a club-B player** (`pggrow.py bfix` applies the difference after `lpsync clubb`; §1.2) + B's squad parts. Conf: seen on screen, 2 switches (`stage-11 §5.3`, `§5.4`). Without it, B's growth since the last transplant never reaches the master, the master's player after each B player is rolled back to the slave's copy, and the next transplant wipes B's growth in the slave (8 points of França's in 28 days).
5. Outside region (M): computed current rows for B's league (`reswrite.py ext COMP`).
6. Cup match, after M passed the round day (`cupfix`): for each B cup match played in S, for each later-round record of that competition in S holding one of its two clubs: if M's record is at the same array position and number and both M's array side (`+0x00` home / `+0x04` away) and M's detail side (`+0x14` / `+0x18`) are `0xFFFFFFFF`, write that club token to both; also for B's **lost** ties (the winner is the AI opponent) and before the round's day: without it the next round has an empty side and the game crashes on that day (`stage-12 §3.1`).
7. B's continental league-phase matches: recompute the `0x405` stat slot of every club that has one from the detail records (as step 3 for the league; inferred to be enough for slot clubs, not run); B's own row when B has no slot: open (`stage-10 §7`, §7 item 50).
8. B's deal with an AI club K in the slave: after step 4, K drops B's newcomer from its squad list (close up, shirt dropped, count − 1) and `T(K)` is remapped (§4.i remap rule; `pmdeal.py aiside`). Seen once (Beveren, `stage-10 §6`): K's list, shirts and count then byte-equal to the slave's own move; `T(K)` differs (AI choice, as stage 8); reload = written except 48 `+0x113` bytes and pointer; K played its next match without him, no re-add. Without this step the player is in two squad lists. A sale to K: K appends him (not run).

Verified: steps 2-5 proven (stage 7: 4 rounds + Brentford; stage 9: 6 rounds; stage 8): written 1-23 days before M's date; M never replayed the match (flag `0x60`); M stored table = computed 20/20 and outside rows = computed 20/20; B's squad on the AI screen; AI played B's written squad (`stage-4 §3`). Step 2 for a match really played in S (bench, substitutes, real minutes) and for an extra-time tie: written unchanged, M did not replay it; with step 4 the appearances of a half-time substitute came over (seen once each, `stage-10 §3`, `§4`; records only, M's screens not checked). Step 6 seen once (8 bytes; record then equal to S's except the home club, `stage-9 §2`), then twice more (`stage-10 §3`, `§4`: kept across save + reload and the world's own later advances).
Date rule (seen, undone once): B's records copied from a later-dated slave bring S's world events (loan return, AI renewal) into M (`stage-8 §4`).
The game moves a player bought on a normal day at the next day change: at the accept only budget, accounts and event entries change (29 bytes: `0x16ECC04`, `0x16EF2xx`, `0x1819Axx`, `0x16F07xx`); record and lists at the next date (seen once for the user club's buy, `stage-10 §6`; stage 5 saw the same for a loan).
B's team sheet `T(B)` is never written by `clubb`.

### 4.g Season-change transplant (`ssntransplant.py`)

Recommended path (T1, `stage-6b` "Recommended procedure"): slave plays to 30/06, presses `Stagione successiva` itself, then at the master's first stop after its own change receives:
1. M: whole block.
2. S: tail, formation, pointer, user markers of A and B.
3. C: B's new league from M, user-first for B: array home/away (8 bytes) of record 0 and B's record swapped; detail `+0x0C`-`+0x1B` swapped (`ssntransplant.py:user_first`; valid only while the league has no played match).
4. C: membership list `0x0C15820` (20 tokens) = M's with A and B swapped (Serie A only).
5. M: date; optional `TIMESTATE`.
6. C: per-day calendar (season-change variant, §4.e).
7. Outside region: write computed rows to the displayed run (T1: the new block of the season; T2/T3: the old `+0x61F4` block) with the new members (`ssnext.py write`).

Verified: T1, T2, T2 without `--timestate`, T3 all load and advance through matchdays 1-2 with no hang (proven as a family; each variant seen once). Faults: outside rows (repaired once in T1, once in T2); B's squad = M's AI version, 7 newcomers without user-table rows (T1); T2: no season screens, no objective, wage budget missing until July; T3: end-of-season income lost (`stage-6b §2`-`§4`). Only a same-league pair (Roma/Cagliari) was tested. T3 run again (stage 13) with club B relegated (different leagues): `pqssn.py` = `ssntransplant.build` + B first in the order list of B's new league (`ssntransplant` only handles Serie A's list). B was already record 0 of every Serie BKT matchday in the master's draw. Loads, advances 10/07 → 27/08, B's md1 played. Faults: outside tables (§3), the slave's own pending agreements executed on the first day (four B players left to clubs agreed in the slave's world), stale user rows of a loan that ended on the skipped 30/06 (`stage-13 §2.3`-`§2.6`, `§4`).

T1 run on the game (stage 17, same-league pair, both worlds at their first stop 10/07): loads, md1 and md2 played; the calendar is the master's (0 pairings differ). Order that worked: both worlds synced at 30/06 (same-date transplant + table copy, saved and reloaded) → master `Stagione successiva` → master first stop (10/07) → slave `Stagione successiva` → slave first stop (10/07, same date) → `ssntransplant.py` (master's first stop into the slave; 39,015 ranges / 631,431 bytes, 0 failures) → save + reload → table copy by the rule → normal cycles. Proven once (T1, same league): the whole-block season-change transplant with its rules, the table copy after it, and the master's own change plus the slave's own change at the same first-stop date. Needed: none for the loan ends at 30/06 (both games do both sides, §4.i). Not solved: the slave's pending agreements (§7 item 61) and B's squad after a summer in which both worlds moved players (§7 item 67). `pxcal.py rule` reports 18 indices differing in every world of 2027-28 (master 20, the slave's own 18, after T1 18): the dates of 2028 sit one index later in the game's stored calendar (2028 is a leap year); a limit of the tool's rule, not a transplant fault (§7 item 71) (`stage-17 §2`, `§5`).

Order of the season (design §5.5, from `stage-6a §2`, `stage-6b`): B's results and squad in M before 30/06 (an unsynced slave was sacked on 28/06, seen once); M presses `Stagione successiva`; all new draws happen at the first advance after 01/07 (02/07); no 02/07 menu stop (first stop 03/07 slave, 05/07 master).

### 4.h Undo of an AI move on club B (`dlwrite.py:cmd_undo`)

Live = master. Inputs: S at the same date; M_before = master dump before the AI move.
1. For each entry of M's B squad not in S's B squad (AI arrival): restore from M_before the record ranges `+0xC0`-`+0xFB`, `+0xFC`-`+0xFF`, `+0x108`-`+0x10B`, `+0x11A`, `+0x12C`-`+0x13F`; if the old club ≠ none, append him to the old club (squad list at index = count, lowest free shirt number from 1, count + 1).
2. For each entry of S's B squad not in M's B squad (AI departure): remove him from his current club (list closed up, shirt array closed up with 0 appended, count − 1).
3. S: whole records of every player in S's B squad; B's squad parts.
4. C: remap the team-sheet list of every touched club, old → new squad list (§4.i remap rule).

Verified once (Perchel, `stage-8 §3`): 39 ranges / 193 bytes; reload = written except 198 `+0x113` bytes and pointer; player back at Jagiellonia, B 33 players, transfer-list flags back to 0. Departure branch run once (stage 12 §4: Giugliano sold by the master's AI to Heart of Midlothian at the 17/01 stop, undone at 24/01 at the slave's date with `dlwrite.py undo`: 74 ranges / 605 bytes; then the club-B unit 6 bytes; reload = written except `+0x113` and pointer; B's and Hearts' lists and counts back to the 14/01 state; Hearts played three matches without him and did not re-buy him). Flags and renewals on B's players are undone by 4.f step 4 alone. Stage 13: arrival branch run for an AI buy and an AI loan in, departure branch for an AI sale, together, at the slave's date (`pqundo.py`: slot = low u16, entries found by id, B's records left to the product's return unit instead of the whole-record copy of `dlwrite.py undo`); 24 ranges / 150 bytes; then the product unit (156 bytes) (`stage-13 §5`).

Stage 17 (squads, summer): the slave's pending agreements are executed at its own `Stagione successiva` (01/07); a release-clause offer paid in full cannot be refused (`Indietro` reopens it at every `Avanti`); after the summer `keep_club_players` refuses a player moved in the master ("a move between clubs is not copied") and `pqundo` reads a slave departure (Fazzini) as a master arrival (dry run only, not written) (`stage-17 §2.3`, `§2.5`). Team sheet after the undo (dumps of stages 12–13, found while porting, 02/12): the undo of the master AI's moves of January 2027 (stage 13) left club B's own team sheet in the master partly remapped (the returning player in another's bench place, one squad member in no place; bytes `0xC4FFE2`..`0xC4FFEB` of that dump); the game carried it from 01/02 to 23/06/2027 with no visible effect; never looked at on screen (seen once, dump).

### 4.i Deals between the two clubs (`stage-8 §6`; `dlwrite.py`, `dealwrite.py`)

Order: write into the master first (A user, B AI), then the slave receives the loop transplant (4.d) plus its own user side (`dlwrite.py:cmd_slave`), at the same date. Deal date = master date.

Building blocks:
- `club_remove(t, s, id)`: drop the entry from `C(t)+0x14C` (close up, append `(0xFFFF,0)`); drop the parallel u16 from `C(t)+0x29A` (append 0); `C(t)+0x426` −1.
- `club_add(t, s, id)`: entry at index `count` (must be free); shirt = lowest number 1-99 not used by entries `0..count−1` (game: lowest free, inferred); count +1.
- Remap a squad-index list from old to new squad list (`dlwrite.py:remap`): for each leaver index `k`, highest first: if `k` is in the XI and entry 11 ≠ `0xFF`, the XI place gets entry 11 and the bench shifts; else remove `k` and append `0xFF`; then every index > `k` −1; role bytes (list `+0x28`-`+0x2D`, `+0x31`): `= k` → list[0] (guess), `> k` → −1. Newcomers: if the index is absent, put it in the first `0xFF`. Applied to `T(A)`, `T(B)` and, for the user club, entry 731 (`0x0CB7D84`).
- User tables, newcomer (`dealwrite.py:tables_add`; stage 11 correction): first free row (82-row bound for `0x16BF720` / `0x16E8E58`); bodies of `0x16BF720`, `0x16E8E58`, `0x16EE864` from **his own rows in the world he leaves, read before the deal**; `0x1675168` zeros; short-table newcomer row `+0x08 = 0x1E` (table `0x1674DA8`; `pggrow.py rows`, which counted from the wrong `0x1674E38`, see §9; seen once, `stage-11 §5.2`); the same for the master column of "Permanent B → A" (the slave's rows of the player). Earlier: first free row in each of the 11 tables, body copied from a template player's row; contracts row = `slot, id, 8 × 0, current date, 4 × 0`; status row: key + status `C1` (buy) / `C2` (loan in).
- User tables, permanent leaver (`tables_remove`): fill rows reset; compact tables closed up; status `C3`.
- User tables, loan out (`dlwrite.py:tables_loan_out`): fill rows KEPT; compact tables closed up; status row moved after the last used row (non-`C7`), status `C2`.
- Budget: `i32 0x16ECC04 += yen // 12,500`.

| Deal | Master (A user, B AI) | Slave (B user), after 4.d |
|---|---|---|
| Permanent A → B | P: `+0xFC` B, `+0x130` A, `+0x138` date, `+0x108` end, `+0x12C` wage, `+0x10C \|= 0x30`, `+0x117 \|= 0x40`, history pair `03 00 c0 02` cleared to `ff ff 00 00`; `club_remove(A)`, `club_add(B)`; remap `0x0CB7D84`, `T(A)`, `T(B)`; A's tables: permanent leaver; budget += fee | newcomer rows (bodies from his own rows, see below), status `C1`; remap `0x0CB7D84`; budget −= fee |
| Permanent B → A | P: `+0xFC` A, `+0x130` B, `+0x138`, `+0x108`, `+0x12C`, `+0x10C \|= 0x30`, history pair appended in the first `0xFFFF` slot of `+0xC0`-`+0xFB`; `club_remove(B)`, `club_add(A)`; remap; A's tables: newcomer `C1` (rows: the slave's rows of the player; the loan-in case was seen once, `stage-18 §3.3`; the permanent case with own rows was not run, the same copy is inferred); budget −= fee | permanent leaver (`C3`); remap; budget += fee |
| Exchange + cash | sale of A's player then buy of B's (newcomer takes the freed rows); budget −= cash paid by A | same mirrored; budget += cash |
| Loan A → B | P: `+0xFC` B, `+0x130` A, `+0x13C` end, `+0x11A = 1`, `+0x10C \|= 0x30`, `+0x117 \|= 0x41`; contract, wage, joined unchanged; lists, shirts, counts; remap; A's tables: loan out; budget += loan fee; option price/wage kept by DualML only | newcomer with loan end: rows, status `C2`; remap; budget −= fee |
| Loan B → A | as a buy, plus `+0x13C` end, `+0x11A = 1`, owner B at `+0x130`; joined, contract, wage unchanged; A's rows status `C2`; budget −= fee; **the player's own rows from the slave** (`pwrows.py rows`, from a dump of the slave taken before the deal: Mannini 66 / 66 / 34, Pierozzi 67 / 67 / 35; `0x1675168` bodies zero). Seen once (two players, 6-month loans, 27/08/2026): the master's screens (pages 2/9, 5/9, 8/9, 9/9) equal the slave's, bar the training-progress bars of 2/9 (`stage-18 §3.1`, `§3.3`) | leaver with owner B: loan-out rule; remap; budget += fee (seen once, `stage-18 §3.1` step 4) |
| Option exercised (before loan end) | P: `+0x13C` = `FF FF 00 00`, `+0x11A = 0`, `+0x138` date, `+0x108` end, `+0x12C` wage; `+0x130` stays the previous club; owner A: rows reset, status `C3`, budget += price | B borrower: status `C2 → C1`, budget −= price; record comes with 4.d |
| Option exercised, owner B (before loan end; `dlwrite.py exercise --end`) | borrower side: status `C2 → C1`, budget −= price, `+0x13C` cleared, `+0x11A = 0`, `+0x138` date, `+0x108` end (`--end`, the years are asked: O-3), `+0x12C` wage (Pierozzi, 18/11/2026: ¥300M, wage ¥30M, end 31/08/2029) | owner side: rows reset, status `C3`, budget += price, written on the slave's own state **before** the record comes with 4.d (after it `exercise` finds no loan and refuses "not on loan", and `dlwrite.py slave` has no rule for a loan owned by B that became permanent). Seen once: held through 01/01 in both worlds, Pierozzi stays at Roma, seen in Roma's `La mia squadra` ("Termine contratto 31/8/2029", release fee "No"); `stage-18 §3.1` steps 7-8, `§3.2` |
| Loan end | nothing: the game returns the player in both worlds (`+0xFC` ↔ `+0x130` swapped, `+0x13C` cleared, `+0x11A` 1 → 0). Slave side: rows removed, status kept `C2` at the end; master side: rows kept, `0x6C` copies re-added, status `C2`. Stage 13: 30/06 end, master side (Pisilli Roma → Cagliari): at 30/06 → 01/07 the game returned him to the owner; owner's status row stays C2 at the end, rows kept, the season step ran on his rows. Slave side seen in stage 17 (next row); after a T3 transplant the slave keeps his borrower rows (stale) (`stage-13 §4`). Stage 18, **31/12 with the roles exchanged** (B → A loans, Mannini, day change 31/12 → 01/01, both worlds by themselves): the borrower's world (master) removed his rows in `0x16BF720`, `0x16E8E58`, `0x16EE864`, `0x1675168` (the row the tool wrote at its old `0x1674E38` origin stays keyed: it lies in the statistics table, offline-5, §9) and the three `0x6C` copies and moved his status row to the end with `C2`; the owner's world (slave) kept the rows, re-added the `0x6C` copies, status `C2`; both: `+0xFC` owner, `+0x130` borrower, `+0x13C` cleared, `+0x11A` 1 → 0, contract unchanged. Seen on screen: Roma's `La mia squadra` 33/33 without him, Benevento's 31/31 with him (seen once, dump + screens; `stage-18 §3.2`). Rule: the borrower's world removes, the owner's world keeps, whichever is master or slave | nothing |
| Loan between two clubs of a same-league pair, slave side | `pqloan.py` (slsync transplant + `dlwrite cmd_slave` user side) + `pggrow.py rows` | seen once (`stage-13 §4`) |
| Loan end at 30/06 when each world does its own change (T1) | both games end both loans by themselves (A → B Pisilli, B → A Fadera): record back to the owner (`+0xFC` / `+0x130` swapped, loan end cleared, `+0x11A` 0), lists, and in the slave the borrower's user rows removed (Pisilli; Fadera's slave rows kept, season row restarted). Only divergence: Pisilli's contract (slave 2030 renewed by its AI, master 2027), which the T1 transplant overwrites with the master's record. The B → A loan was written in the master with `dlwrite.py buy --loan-end` and in the slave with `pqloan.py slave`; `pggrow.py rows` into the master refused ("row missing"): `dlwrite buy` gives the newcomer no row in `0x16BF720` (§7 item 69; answered in stage 18: `pwrows.py rows`, and there `dlwrite buy` had given both players rows) | seen once (dump; not checked on screen) | `stage-17 §3` |
| January window, loan ends (offer screens `Richiesta prestito 6 mesi` / `1 anno`, 03/01/2027) | 6 months → 30/06 of the same year; 1 year → 31/12 of the same year (summer: 6 months → 31/12, 1 year → 30/06 of the next year, seen 31/08/2026 in stage 5) | seen once; `stage-18 §1` |
| Contract end of a transfer (`Avvia trattative per trasferimento`, `Anni di contratto`) | 31/08 of (year of the date + years), in both windows (01/08/2026 + 1 → 31/08/2027; 03/01/2027 + 1 → 31/08/2028, + 2 → 31/08/2029); a January contract of N years runs N years and 8 months | seen (summer: stage 5 and stage 18; January: stage 18); `stage-18 §1` |
| Transfer terms (release fee, three bonuses, solidarity) | **not in the block nor in the outside table region**: heap nodes keyed (slot, id), 9 u32 words, label `0x23` — the contract node (slot, id, end, wage, **release fee ÷ 12,500**), a solidarity node (percent, buyer token, seller token), one node per bonus (value ÷ 12,500: presenze, vittoria, zero gol subiti); carried by the save outside the block (nodes back at other addresses after save + reload, `La mia squadra` shows "Costo di rescissione ¥384.462.500 … Solidarietà 10%" after the reload). Barry's offer: release fee ¥384,462,500 (30,757), solidarity 10 % (5 % per step), bonuses ¥50,000 / ¥100,000 / ¥162,500 (4 / 8 / 13); which bonus node is which is matched by the three distinct values (inferred); `0x1E3` in three nodes unknown. The write from outside was **not run** (the plan allows it only for a term found in the block). No write recipe exists: every term stays off. A player written from outside has no contract node: `La mia squadra` shows "-" / "No" for his release fee. Also seen: an offer's transfer fee stops at the player's current release clause, and paying it in full skips the club's negotiation | dump + seen once (one buy); `stage-18 §2` |
| Contract end after a buy option | not the player's `+0x108` (Zé Pedro: record 31/08/2027, node 31/08/2028 after a loan ending 30/06/2027 with option); `exercise --end` takes the years; DualML's value is given, the game's rule is unknown | dump, one case; `stage-18 §3` (O-3) |
| AI move on B (master) | 4.f step 4 at the same date; arrival/departure: 4.h | – |
| After every transplant | – | outside rows for both leagues; scorer/assist rows if the screen must be right before the next matchday |

With a template body the moved player shows the template's history graph, tactical style values, position mastery and training style, and his training progress restarts at the template's counters (seen, `stage-11 §5.2`).

How `dlwrite.py:cmd_slave` derives B's user side: compare B's squad list in S (old) with M (new): leaver with loan end set and owner B → loan-out rule; other leaver → permanent leaver; newcomer → `C2` if loan end set and owner ≠ B, else `C1`; existing player whose loan end was cleared → `C2 → C1`; remap `0x0CB7D84`; budget += `--budget`.

Verified (`stage-8 §2.4`, `§2.5`, `§4`): all five deal types written at 01/08 in both worlds; reload = written except `+0x113` of the 6 moved players and pointer; worlds diff after deals 18,730 bytes overlay + 6 bytes of `T(B)` (slave's XI choice); every dealt player played 90 minutes for the new club (proven: master and slave). Option exercise and 31/12 loan end: seen once (two players, 6-month loans). `+0x11A = 0` on exercise: without it the contracts screen hides the player (seen once, fixed by hand).
Stage 18: loans B → A (Mannini, Pierozzi) written with the players' own rows from the slave (`pwrows.py`): master screens equal the slave's (pages 2, 5, 8, 9); both worlds ended the 31/12 loan by themselves on 01/01 (borrower = master: rows and `0x6C` copies removed, status C2 at the end; owner = slave: rows kept, copies re-added, C2); buy option with owner B exercised from outside on 18/11 (master borrower side, slave owner side before the transplant) held through 01/01 (`stage-18 §3`; seen once).
Not written and not missed on any screen: signing history, ledger, `0x181EC58`/`0x1836AF4`, transfer events, messages, outside news, outside contract nodes (built from the record when missing, `stage-5 §2.5`); the five transfer terms live in such nodes (table above) and cannot be written (`stage-18 §2`).

## 5. Reading rules

| Question | Rule | Conf | Source |
|---|---|---|---|
| Ability values of a player | decode `P(s−1)+0x14C…+0x167` (§2.1), not `P(s)+…` | seen | `stage-11 §1` |
| Overall shown | computed by the game from the abilities (and position): not `0x16BF720 +0x164`, not `+0x149` | seen (4 players with a template's cached 75) | `stage-11 §2` |
| Does a user player grow? | only through counter wraps; counters move mainly on matches he plays (no appearance in 28 days = no growth) | measured (dumps), seen (screen) | `stage-11 §4`, `§5.3-5.4` |
| Current date | date4 at `0x1642A34`; day of year u16 `0x1642A2C`, year u16 `0x1642A2E` | proven | [blockmap]; `stage-4 §1` |
| User club | u32 `0x1642A3C`; `0xFFFFFFFF` = main-menu template | proven | [blockmap] |
| Loaded block | consistent head + date + user token present in the club table | proven | [blockmap] `is_consistent` |
| Next unplayed match of club `t` | over every valid detail record (`n` up to the scan bound, not only < 5,760): `t` at `+0x14` or `+0x18`, bit `0x40` of `+0x07` clear; minimum by (date, number) | proven (5/5 stops, `stage-4 §1`; used by every loop) | `tmtime.py:user_matches` |
| B's match in the other world (same league) | identify by (matchday, home, away), not by number | proven | `stage-9 §1` |
| League of a club | competition where the club has ≥ 30 records in the matchday array | proven | `lpsync.py:user_league` |
| Next stop of "Avanti" (predictor) | earliest date > today among: (m) user club's unplayed matches in all detail records; (a) agenda entries kind `0x0E` with year ≠ `0xFFFF`; (f) 30/06, 01/07, 27/08, 31/08, 31/12 of the current calendar year and 01/01 of the next. Do not use the per-day calendar | measured | `ofstop.py:predict`; `offline-1 item 5` |
| Predictor score | stage 6a master 87 transitions: 74 exact, 13 safe, 0 unsafe; stage 6b slave 44: 43 exact, 1 safe, 0 unsafe. With the per-day calendar: 3 unsafe | measured | `offline-1 item 5` |
| Stop facts | stops = user matches of every competition + agenda `0x0E` events + deadline-day hour mode; no one-day step; `Salta l'incontro` plays and advances to the next stop; a match played in coach mode (`Procedi alla partita in Modalità allenatore`) also goes on by itself to the next stop after the post-match screens (seen once); messages needing an answer block the start, not the run; summer/January stops depend on transfer progress and differ between worlds (always earlier than predicted) | proven | `stage-4 §1`; `offline-1 item 5`; `stage-10 §3` |
| End-of-season stops (20c, seen / dump) | 02/05 -> 28/06/2027, both worlds, spike tools. Slave (Wrexham) stops: 02/05, 09/05, 19/05, 23/05, 26/05, 29/05, 01/06, 11/06 (last matchday "Partita finale"), 13/06, 23/06, 26/06 (film), 28/06 (box). Master (Roma): 02/05, 09/05, 16/05 (Coppa Italia final, Roma 1-0 Genoa), 23/05, 26/05, then 13/06, 23/06, 26/06, 28/06. Unpredicted by `s20.py next`: 23/06 in both worlds (no match of either club), 13/06 in the master; no real stop later than predicted. 12/06: no stop. **29/06: no stop in either world** (28/06 -> 30/06 in one advance; Roma's friendly #10277 v The Old Boys played 2-0 without a stop; the slave has no friendly, index 179 empty). 26/05 was a stop day through agenda `0x0E` extra `0x16` (predicted) and a Wrexham match day, so the pair point P0 is 26/05, not 23/05 (a cycle to 23/05 predicted 26/05; after it exit 10, next 29/06). The 30/06 row after the sacking: seen, drive exit 0 | seen + dump | `stage-20c`, facts 6, 7, §1-§3; see §9.8 |
| 30/06 submenu (20c, seen once) | On the 30/06 row of a sacked, unsaved master, Enter opens the Avanzamento submenu with **one item, "Stagione successiva"**; opened once by hand, closed with one Esc, never pressed. `drive.ps1`'s exit 12 never fired; "Stagione successiva" was pressed in neither world | seen once | `stage-20c`, §3, §5; see §9.8 |
| Date writing | in season: only days where something happens; 01/07-31/08: every day | proven | `stage-4 §1`; `stage-6a §1` |
| Transfer window | no flag established. By date: summer 01/07-31/08 (open at day zero 01/08), winter 01/01 (agenda extra `0x06`) - 31/01 (extra `0x08`); deadline day has hour mode (`0x1795DCC` hours left) | inferred | `stage-6a §1`, `§2`; `stage-4 §2` |
| Season year | year if month ≥ 7 else year − 1 | inferred | `offline-1 item 3`; `ssntransplant.py:season_window` |
| Loan | `+0x13C` ≠ `FF FF 00 00`; owner at `+0x130`; `+0x11A == 1` | proven | `stage-5 §2.1`; `stage-8 §4` |
| Release formality (01/07) | club → none on 01/07 with `+0x10F` bit 2 since 31/12, back at the same club (`+0xFC` = old `+0x130`) on 02/07: not a transfer (207 of 295) | measured | `offline-1 item 6` |
| Real free agent | club none from 02/07 on, or expiry at 31/08 → 01/09 (contract end = 31/08 of that year) | measured | `offline-1 item 6` |
| Day zero of a new career | no rule established in the sources. Facts: every career was created at date 01/08/2026; saving changes 0 bytes; the first load of a fresh file changes 165,107 bytes, later loads only the pointer | seen | `stage-1 §1`, `§2`; `stage-7 §0` |
| Can the game be driven now? | only in an active console session: `query user` = `Attivo`/`Active` and a test screenshot shows the desktop (a disconnected session `Disc` made the game exit with "Accesso in remoto non disponibile") | seen | `stage-10 §0`, `§1` |
| Menu ready signal across the season | (130, 57) + one selector held on the tab row at every date tried (day zero, pre-season, open windows, every deadline-day hour 15-23, autumn, January, end of season, 30/06, season change, 01/07, July; master and slave; 66 readings with a shot); never on another screen (submenus, dialogs, hour screens, cut-scenes, played-match screens, results, tables, `Database`, `Carica` list, main menu). Tolerate short `n` on the row: 132/58 or 116/55-56 for 0.3-0.6 s after a load or an advance, and one isolated `n` at (130, 57) | seen | `stage-10 §2`, `§3`; `tools\pmmenu.py`; `dualml.menustate.MenuReader` |
| Winner of a tie | goals (regular + extra time, `+0x1C`+`+0x1D` vs `+0x1F`+`+0x20`), then shoot-out goals (`+0x1E` vs `+0x21`); equal to the game's own placement in 8 of 8 ties | seen | `stage-10 §4`; `pmcup.py` |
| Pending user negotiations | not in the block (renewal offer: 0 bytes; transfer offer: 1 byte at tail `0x1795D3D`, 0 → 1, kept from the slave by every transplant; stage 18 P-1 saw the same byte go 00 → 01 by only opening `Ricerca avanzata` and the offer screens with nothing sent, and reads it as a "help already shown" flag (inferred): the two readings differ, not settled, `stage-18 §1`); a renewal, a transfer offer to an AI club and an incoming offer survive save + reload + transplant, at the same date and across an 11-day jump, and are answered normally afterwards | seen once per case | `stage-10 §5` |
| Which outside block a screen shows | the directory slot whose season year = the season of today (`year if month ≥ 7 else year − 1`); the new season's block from 01/07 | seen (master) | `stage-12 §2` |
| When AI transfers are written | in one batch at a stop, a few seconds after the date is written (record and both squad lists together); a block read right at the date change can predate it | seen once | `stage-12 §4` |
| Dialogs about user players | Free-transfer warning ("Uno dei tuoi giocatori sta per partire a titolo gratuito"): `Indietro` blocks the advance, the player's screen offers only `Accetta termini` (forced); offers awaiting reply: `Fine trattative` → `Sì` refuses them; renewal requests pending at the deadline: refusing one ("Non rinnovare") makes the player leave at season end, `Sì` on the advance dialog accepts the proposed terms | seen | `stage-13 §6` |
| Sacking | a user club last in its league is sacked on 28/06 also in a same-league pair (Cagliari 15 pts); rewriting the displayed table, the stat slot and the league's match records to 10th-11th place did **not** prevent it (twice); `Ufficio allenatore → Carriera di allenatore → Risultati e rosa` reads the league result byte of the coach's season record (`0x17B5A00` entries, `0x0C` + rank; seen: 20° → 10° after a one-byte write, kept after reload; §1.9.4), but **the 28/06 decision does not**: with that byte, the displayed table, the stat slot and the match records all at 10th, and the club-spell wins / losses set to 13 / 12, the coach was still sacked (stage 16 §1). **Made not last before its last matchday** (stage 17: table rows, stat slots and played records exchanged with the 10th club in both worlds at 23/05), the game wrote rank 11 on 24/05 and the coach was **not sacked** (28/06, 30/06). The board reviews the season in a film on 26/06; the objective of the next season is a league place, set in the season-change film; no stored verdict or objective field found. The pair can be kept alive only before the season end: every rewrite after 24/05 failed. For the product: read the user club's league result byte after 24/05 (never rewrite it: it changes only the screen), and before the last matchday warn when the club's rank in the slave's own table is last or in the relegation zone | seen (2 pairs; 4 write attempts after the season end, all sacked); not sacked when made not last before md38: seen once | `stage-12 §3.4`, `stage-13 §2.1`, `stage-14 §1.3`, `stage-16 §1`, `§5`; `stage-17 §1`, `§4` |
| Sacking in the natural end, two clubs (20c) | **Wrexham** (EFL Championship, last all season, 24th of 24, 33 pts, 41-87; objective lowered on 01/01 to "at least a play-off place"): board film on **26/06/2027** (board: "Avevamo l'occasione di raggiungere i nostri obiettivi, ma devo constatare che non sei stato all'altezza. Spero che tu abbia aggiornato il curriculum. Ne avrai bisogno." then coach: "L'intera stagione è stata un disastro. Non riesco proprio a capire dove abbiamo sbagliato..."), then on **28/06** a modal box "Informazioni / Hai lasciato la tua posizione di allenatore. Vai a "Ufficio allenatore" → "Carriera di allenatore" → "Offerte allenatore" per iniziare a valutare il tuo prossimo ruolo." [Conferma]; news "Wrexham AFC ha sollevato Luis Figo dal ruolo di allenatore"; `Gestione squadra` and `Info sulla mia squadra` greyed; four coach offers (Bolton, Millwall, Charlton, América Mineiro; none accepted). Sacked bit `0x17B579B` bit 7 = 0 through `0699_20270626_s`, = 1 in `0700_20270628_t` (dump). **Seen twice** (natural run + replay from the 13/06 save). **Roma** (3rd in Serie A with 67 pts, Coppa Italia won, objective lowered on 01/01 to "win the Champions League" as the 20c report words it, not met): **sacked on 28/06 too** (seen once + dump; bit 1 in `0725_20270628_t`), the same film word for word on 26/06, the same box and news ("AS Roma"). No board question or dialog and no sacking warning before 26/06 in either world. That the decision judges the lowered objective: inferred (20c); the warning of the plan ("last 8 league matches, relegation zone") would not have caught Roma. Offsets: `SACKING_DAY = (6, 28)` confirmed for a Championship and a Serie A club (seen). Wording of Roma's objective: the 20b entry in §9.6 reads the cutscene as "concentrate on the UEFA Champions League"; not settled (see §9.8) | seen + dump | `stage-20c`, facts 1, 2, §4 |
| Saving a sacked world (20c, seen) | `sv.ps1` on the sacked row exits 3 and saves nothing (fails closed): two tabs are greyed, the key path opened `Messaggi` instead of `Sistema > Salva`, and the club / badge read was empty. No save by hand through the menu. The sacked states exist as dumps only (`c_S_0628_sacked_live`, `c_S_0630_sacked_replay`, `c_M_0628_sacked_live`, `c_M_0630_sacked_live`, sealog day dumps) | seen | `stage-20c`, §2, §5 |
| End-of-season tie rule (20c, dump) | EFL Championship: points, then goal difference; clubs level on points, GD and GF share a rank (Southampton / Wolves 4th at P0); checked again at P0 and in the final table. **Serie A is not points-then-GD**: Juventus 67 pts (GD +16) is 2nd, Roma 67 (GD +20) 3rd; `psrank` computes Roma 2nd ("stored rank 3 differs from the computed rank 2"). Head-to-head as the Serie A rule: inferred | dump + seen | `stage-20c`, fact 8 |
| Sacking follows the objective, not the place (20d, **all `[forced]`**) | Four forced cases, each seen once, each with the same signs (film 26/06, box 28/06, sacked bit `0x17B579B` bit 7 from sealog 26/06 → 28/06): **Roma Serie A rank 1 + Coppa Italia** (forced title; 01/01 objective "win the Champions League", lost 17/02 per the report) → sacked, the 20c "curriculum" film word for word; **Wrexham Championship rank 1** (forced title; objective "at least a play-off place") → **kept**, different film ("Ben fatto"), no box on 28/06, bit 0; **Wrexham made 12th, ended 13th** (64 pts, rank 13 written 12/06; forced place) → sacked; **made 6th, ended 8th** (72 pts, rank 8; forced place) → sacked. The place alone does not predict it (a 1st-placed club sacked, a mid-table club sacked). That the board judges the objective in force at the end: **inferred** (4 of 4 here, and both 20c cases). The "met at 6th" case was not obtained (the club fell out of the play-off places on the last two matchdays). A sacked coach at «Stagione successiva» (F3): not tried. No natural result: every table was rewritten by `prtab.py swap` + `pvdet.py swap` | seen once each + dump; inference | `stage-20d`, gate, facts 1-4, Q4 |
| Slave's own season change, promoted (20d, `[forced]` title, seen once) | Wrexham kept as Championship champion, slave alone, slot 18: on the 30/06 row the Avanzamento submenu has one item, «Stagione successiva»; one `drive.ps1 -AllowNextSeason` press (the exit-12 run before it passed); dialog "Rifiuterai il trasferimento e continuerai ad allenare questa squadra. Confermi?" → Sì; **one** Promozioni/Retrocessioni screen (Premier League ↔ EFL Championship): up Wrexham AFC, West Ham United, Sheffield United (the play-off winner of that world); down Everton FC, Brentford FC, Sunderland AFC; "È ora in corso la stagione 2027 - 2028. Il club è stato promosso in Premier League per questa stagione."; objective film (below); 01/07 row; **first stop 06/07/2027** (news "Alexandre Dujeux si dimette"). At 01/07 `psrank` league comp `0x11`, the 2026-27 season record kept (FA Cup + `0x4F` rank 1), sacked bit 0, spell streak 0, no `0x53` slot. Not the master's change: **T1 (a kept master's change) not done**, `pqssn` not run | seen once + dump | `stage-20d`, fact 5, 9, §2 F1, §4 |
| New objective of a promoted club (20d, seen once, `[forced]` title) | Board: "Un obiettivo realistico per noi è evitare la retrocessione…"; question "Che ne dici di tentare di restare in prima divisione?" with three answers (first "Sono d'accordo.", then "Possiamo finire il campionato nella metà alta della classifica.", then "Dovremmo anche provare a entrare in UEFA Champions League."); the driver took the first; coach "Sono d'accordo. La priorità è rimanere nella massima divisione. Sarà questo il nostro obiettivo." No other answer tried | seen once | `stage-20d`, fact 8 |
| Promotion / relegation (20d, `[forced]` place, dump, seen once) | **No relegation from the Championship**: at 01/07 the 2027-28 Championship (`prdet` on `d_S1_0701`) holds Burnley (made 24th), Millwall (23rd), Charlton (22nd) and the three clubs down from the Premier League (24 clubs); no League One exists, so the 22nd-24th zone relegates no one. A relegated Wrexham would stay in the Championship (**inferred** from Burnley). Promotion: 1st, 2nd and the play-off winner (screen) | dump + seen once; inference | `stage-20d`, fact 6, §3 |
| Slave's agreements at its own change (20d, dump, seen once) | Squad 29 → 26 on 01/07: Max Cleworth (New England Revolution), Jacques Ekomié (Sheffield United; news "Sheffield United ingaggia Jacques Ekomié") and **Aaron James** (Bolton Wanderers; TD, 67, contract 31/08/2027) left: James is the third free-transfer player of the 20c 26/05 warning (seen on `La mia squadra` at 01/06: "Accetta termini : Trasferimento", cost 0, "Il trasferimento avverrà il 7/1."); destinations from the agreement rows (seen), only Ekomié's confirmed by a news item. Ben Whiteman's pending **offer** (FC Köln, "In attesa di risposta") was not answered and **did not execute**. Same as stage 17 §2.3 (four players left, seen) | dump + seen once | `stage-20d`, fact 7 |
| `sv.ps1 -Sacked`, `drive.ps1` exit 12 / `-AllowNextSeason` (20d, seen) | Both worked on the game: `sv -Sacked` (F2, F4) saved the sacked worlds (Sistema highlighted, greyed tabs skipped, list "Salva", club row and badge read, save dialog; dump = the box dump); exit 12 run on purpose on the 30/06 row (stopped with the submenu on screen, one Esc back to the row); the first `-AllowNextSeason` press was one key with the selected-row check; `sealog` followed the block across the change (no exit 13). This closes the 20c "saving a sacked world" gap (the earlier fail-closed exit 3 is the old script) | seen | `stage-20d`, fact 10, §4 |
| Clash day, master (stage 22, seen 3 of 3, dump) | After a clash played in the master on 01/02 (Roma – Cagliari #620) the game **does not stop on a menu row dated 01/02**: the post-match screens (way 2 "Procedi alla partita in Modalità allenatore" 3-0: Momenti salienti ×6, "Tempi regolamentari" with Pagelle, "Giornata 25", "Classifica"; way 1 "Salta l'incontro" 1-0 and 4-0: "Giornata 25", "Classifica") are dated 01/02 with only their own footer key (Avanti / Conferma), no Sistema, no Salva; after the Classifica's Conferma an automatic "Avanzamento / Febbraio 2027" calendar runs (sealog writes 03/02 and 04/02 within 0.1 s) and the **first stop is the menu row of 04/02** (Parma – Roma #630; `ready=Y adv=Y`; #620 played). Esc on "Giornata 25" and on "Classifica" (way 1, run B): no effect. **Nothing can be saved between the match and the 04/02 stop.** Coach mode needs one extra dialog (Indietro / Procedi, default Indietro) and the pre-match "Calcio d'inizio" default; the match took about 18 real minutes | seen 3 of 3 (one pair, one match per run) + dump | `stage-22`, Q1, Q2, screen tables |
| Appearances after a clash (stage 22, dump) | Club B (Cagliari, `+0x10C` >> 6, `chk89` against the 01/02 pre-clash save): each differing player +1, contract and shirt unchanged. Coach mode: 12 players (the 11 starters + the AI substitute Nzola); "Salta" run A: 11, a different set (Obert and Grandu instead of Nzola, Sugawara and Zé Pedro: the skipped match picks its own players); run B: 11 (count only) | dump | `stage-22`, Q3 |
| Master's own season change, sacking undone (20e, **`[forced title]` `[forced: sacking undone]`**, gate seen twice) | Roma sacked on 28/06 (film seen the 3rd time on this line), sacked bit `0x17B579B` bit 7 cleared live by `unsack.ps1` (spike means, never the product's), «Stagione successiva» pressed once by a written line: stay dialog "Rifiuterai il trasferimento e continuerai ad allenare questa squadra. Confermi?" → **one** Promozioni/Retrocessioni screen (Serie A / Serie BKT only) → "È ora in corso la stagione 2027 - 2028." → objective film (question "Che ne dici di tentare la vittoria in UEFA Champions League?") → 01/07 row, still AS Roma (`token=0x001f4023`). Second master change from the same 30/06 data (B6): same screens. Not proven: a world whose bit is cleared later in 2027-28 (no world went past 16/07) | seen twice (G1, B6) | `stage-20e`, gate (plan U), §4 |
| Master's change: promotion screens and the third Serie A club (20e, `[forced title]`, seen once each) | The master shows **one** screen, Serie A / Serie BKT (G1: up Vicenza, Padova, Sampdoria; B6: up Padova, Vicenza, **Modena**); **no English screen** in the master. The slave (Wrexham) shows the Premier League screen. The third club promoted to Serie A differs between two master changes made from the same data: the Serie B play-off is decided at the change (**inferred**) | seen once each | `stage-20e`, G1, B6, N4 |
| Promotions carried (20e, `[forced title]`) | The Premier League 2027-28 holds the **same 20 clubs in both worlds** (read in the dumps): up Wrexham AFC, Sheffield United, Middlesbrough FC; down Everton, Brentford, Sunderland (screen of the slave seen once; master: dump). Differs from 20d's slave alone (West Ham up instead of Middlesbrough): each branch draws its own play-off | dump + slave screen seen once | `stage-20e`, N4, B6′ |
| 30/06 sync with different leagues (20e, `[forced title]` `[forced: sacking undone]`, seen once) | Transplant of the master's 30/06 save into the 30/06 slave: 15159 ranges / 240506 bytes, failures 0; the season-window rule gives 21 indices but the restore gives back only **3** (`calcheck` 3 TRUE MISS: FA Cup Wrexham–Norwich 12/09, Burnley–Wrexham 19/09, FA Cup Man City–Wrexham 17/10); at 30/06 the slave's own calendar no longer holds the other 18 (**inferred**). Table copy: directories identical (2026: 66, 2027: 60 blocks), COPY 33 / SAME 93; save + reload clean (pointer only) | seen once + dump | `stage-20e`, N1, B5 |
| R of `pqssn`, dry run only (20e, `[forced title]` `[forced: sacking undone]`, dump, once) | Live = Wrexham at 30/06 (slot 20), SRC = master at its first stop 02/07: "user league 0x11 from SRC, 38 matchdays, **36 reordered user-first**"; warning "user tokens not both in SRC's list (live False, src True)"; day calendar 34 entries before, 43 after; Wrexham moved 18 → 0 in the order list; "to write: 74453 ranges, 3214310 bytes"; **dry run: nothing written**. **R = 36 > 0: the plan's Task 17 as written refuses this case.** The write and md1: NOT run on the game | dump (dry run) once | `stage-20e`, B6R, N2 |
| First stops of 2027-28 (20e, `[forced title]` `[forced: sacking undone]`, seen once each) | **Master 02/07/2027, slave 10/07/2027** (20d's slave alone: 06/07, another branch). The slave went 01/07 → 10/07 in one advance (over the master's 02/07); the master then went 02/07 → 16/07 in one advance (over 10/07): **no common first stop** with one-stop advances (`season_dates_differ`) | seen once each | `stage-20e`, N3, B6′ |
| `pxsnap` at a kept master's 30/06 (20e, dump, 9 snaps) | **One region** every time: live after the un-sack (G1), after a save (B4′), and at 26/05, 01/07, 02/07 (master) and 26/05, 30/06, 01/07, 10/07 (slave). No "2 regions" refusal in 20e. The world is `[forced title]` `[forced: sacking undone]` | dump | `stage-20e`, N5 |
| Sacked master at «Stagione successiva» (F3, 20e, `[forced title]`, seen once) | Roma sacked at 30/06 (tabs greyed, news "Nuovi inizi, nuove opportunità", bit 1), exit 12 passed on purpose, press line → box «Devi ancora decidere la squadra da allenare nella prossima stagione. Vai a Ufficio allenatore → Carriera di allenatore → Offerte allenatore, quindi scegli un'offerta come allenatore dall'elenco.» [OK]; **two Esc do not close it**; no further key; game closed by WM_CLOSE, nothing saved, slot 17 hash unchanged; no club accepted | seen once | `stage-20e`, F3 |
| Championship champion kept again (20e, `[forced title]`, seen twice) | Wrexham made champion (Burnley forced 24th): no box on 28/06, film "Abbiamo raggiunto il nuovo obiettivo…" (as 20d); sacked bit 0. Roma champion with a failed CL objective sacked: seen 3 times on this line (all forced) | seen | `stage-20e`, B3, §4 |

## 6. Expected differences after a write + save + reload

| Bytes | When | Size seen | Conf | Source |
|---|---|---|---|---|
| Live pointer `0x1877070`-`0x1877077` | every load (low 3-4 bytes change; high 4 bytes 0 below 4 GB) | 3-4 bytes | proven | `re-notes §Il campo a 0x1877070`; all stages |
| Player `+0x113` (whole byte: bits 6-7; bits 3-5 after a date jump, 175 players in stage 9) | every load: some players (192 in stage 2; 198/109 in stage 7; 175/96/0 in stage 9); players whose club changed (2 in stage 3, 1 in stage 5, 6 in stage 8); 48 at the reload after a pair-B master write (club B's deal with an AI club, stage 10) | ~0-200 bytes | proven | `stage-2 §2`; `stage-7 §2`; `stage-9 §2`; `stage-8 §2.4`; `stage-10 §6` |
| One team-sheet list (slave load) | rewritten by the game at the slave's load: `0x0C7D404` 17 bytes, `0x0C7AC2D` 21 bytes (stage 7), entry 325 28 bytes, entry 316 29 bytes (stage 8), `0x0C527A5` 20 bytes (entry 39, stage 9) | 17-29 bytes | proven (happens), meaning inferred | `stage-7 §2`; `stage-8 §4`; `stage-9 §2` |
| First load of a freshly created career | all players `+0x104`, `+0x110`-`+0x113`, club records, zone `0x0AD…`-`0x0C3…` | 165,107 bytes | seen (size in stage 1; same block from two first loads of one file: seen once) | `stage-1 §2`; `stage-7 §0` |
| `0x181F6EC` (or `0x181F69C`) | opening `Messaggi` with unread messages (1 → 0) | 1 byte | seen | `re-notes §Rumore` |
| Second transfer-list entry `0x1819600`… | closing `Politica trasferimenti` of a listed player | `0x38` | seen once | `re-notes §Ripristino alla stessa data` |
| Saving | 0 bytes | 0 | proven | `stage-1 §1` |
| `0x17894AA` after a jump transplant | stage 19 (03/12/2026): slave 01/02 → 04/02 jump transplant; the transplant leaves the time state `0x1789488` at the slave's date and writes `0x17894AA` = `0x06` (the slave's own); the reload changes it to `0x1D` (master `0x14`): not in the expected noise, the product stops `reload_differs`; cause open (analysis running) | 1 byte | seen twice | `stage-19 §2`, D3 |
| Two saves of an unchanged world | the two files differ in almost every byte (19,837,205 of 19,914,791); the loaded block is the same | file only | seen once | `stage-19 §2` |
| Still menu, 30 s | 0 bytes | 0 | proven | `re-notes §Rumore` |

Anything else after reload is unexpected. After a transplant the expected master/slave diff is the user overlay only (tail, formation, user markers; same league: also `L`'s order list and the in-matchday order removed by `reorder`).

## 7. Open, unverified, contradictions

Contradictions between sources (resolution or the latest tool's choice):
1. Shirt numbers: `+0x294` (`stage-3`, `stage-4`, `trtransfer.py`) vs `+0x29A` (`stage-5 §2.2`, `dealwrite.py`, `dlwrite.py`). Latest: `+0x29A`. Copies of `+0x294`-`+0x2EB` are right either way.
2. Newcomer shirt number "60, 61, 62" (`re-notes §Trasferimenti`, wrong array) vs lowest free (`stage-5`, inferred).
3. Same-league reorder bytes: detail `+0x07`-`+0x253` (`slsync.py:reorder`) vs `+0x0C`-`+0x1B` (`calwrite.py --user-first`, `ssntransplant.py:user_first`). Latest: `slsync.py`. Equal only while the league is unplayed and dates are per matchday.
4. Per-day calendar rebuild: `tmtransplant.py` (real day of year, years Y/Y+1) vs `ssntransplant.py` (non-leap 2027 index, season window, earliest future). Table length 365 (`tmtransplant.py`, "entry 365 is other data") vs 366 (`ofcommon.py`, `lpsync.py:TAIL_AREAS`). The index rule: answered for 2026-27 and 2027-28 (§1.9.2): the non-leap day of year, as `ssntransplant.py` has it (dumps of stages 12–17, found while fixing `rebuild_daycal`, 03/12).
5. AI `Rosa squadra` screen source: club-record line-up (`stage-4 §3`, inferred) vs team-sheet list (`stage-5 §3`, proven). Why stage 4 was right without the team sheet: open.
6. `+0x120`-`+0x127` duplicated in the contracts table (`re-notes §Scheda giocatore`) vs 0 of 30 equal (`stage-4 §2`). Stage 18 (one buy, Barry): the 8 bytes of the new contracts row are a copy of record `+0x120…+0x127`, unchanged by the deal (`stage-18 §2.1`).
7. `+0x134`: "club and date of arrival" (old note) vs "club at season start" (`stage-3 B1`) vs never changes (`offline-1 item 1`).
8. `+0x117`: bit flags in deals (`0x12 → 0x52`, `|= 0x40/0x41`) vs daily random walk (`offline-1`). Meaning unknown.
9. `+0x10F` bit 0: card candidate (`stage-8 §5`) vs selection marker (`offline-1 item 2`, later).
10. Contracts screen end date: outside node (`stage-5 §2.5`) vs the record after T1 (`stage-6b §2`) and stage 8. Rule open. Stage 18 adds one case: after a buy option the node's end is not the record's `+0x108` (item 74).
11. `TIMESTATE` "equal in both worlds at the same date" (`stage-9 §3`, 03/10) vs `0x182447D` differs at the same date (`stage-6b §5`, summer).
12. Club `+0x254`-`+0x260` "recent signings" (`stage-3 A4`) lies inside the squad list (entries 33-34): probably plain squad entries (inferred).
13. Detail entries start `+0x24` (`stage-2`) vs `+0x20` (`stage-1`). Latest: `+0x24`.
14. Stage 7 gives Serie BKT details from `0x10B7FF4`; the formula gives `D(3684)` = `0x10B7FE8` (stage-1 notes agree with the formula).
15. Retirements: none seen (`stage-6a §2`) vs `+0x168` reset to 16 for 1,043 players on 02/07 read as regenerated players (`offline-1 item 1`).
16. Team-sheet entries rewritten at load: stage 7 reads them as club B's line-up, but the addresses compute to entries 331 and 314 (B = 315): whose lists they are is open.

Open or unverified:
17. Day-zero test for a new career: no rule in the sources.
18. Transfer-window open/closed flag: not identified (date rule only).
19. `TIMESTATE` from one comparison (31/08 → 19/09); January window and season end not measured.
20. Formation overlay `0x0CB7000`-`0x0CB8000` also covers team-sheet entries 727-730 (computed from `T(t)`): those clubs' sheets stay the slave's; never discussed.
21. Outside region at the season change: **answered for the master and for the slave's own change** (`stage-12 §2`, `§3.4`); open: the slave after a transplant from a master past the change (a same-league slave past a T3 transplant: no 2027 blocks, old tables shown and re-ranked, stage 13 §2.3-§2.4). The T1 case (the slave's own change, then the transplant at the first stop 10/07): answered, same blocks / positions / directory, copy COPY 23 (`stage-17 §2.3`-`§2.5`).
22. Tie order: national rules inferred; Italy in season weak; Germany/Russia weak; scorer ties not analysed.
23. Cards, suspensions, injuries: partly answered. A yellow card is counted in the player record `+0xC0`-`+0xFB` (§2.1, seen once, `stage-10 §3`), so it travels with B's records; not in the match record. Suspensions and injuries not seen; simulated matches produce none (inferred).
24. Played (not skipped) matches, extra time, penalties: **closed** for the return to the master (`stage-10 §3`-`§4`: a played match with bench, substitutes, real minutes; ties after extra time and on penalties; flags stay `0x60`). Left: a user-club tie decided on penalties (item 52); the master's screens for a returned played match (records checked only). Flag `0x50` = played second leg (§2.3).
25. Cup winner placement: timing (first written date after the round day) and survival of a tool-written placement seen (§1.6, `stage-10 §3`, `§4`); the cup slot `+0x300` is not updated for matches written from outside (§2.2); links not checked; pair-B master of stage 7 probably has an empty side (unchecked). An unplaced tie on its day crashes the game (`stage-12 §3.1`).
26. Competitions with a table other than the league (European league phase): partly answered (§3 rows "Continental blocks", "EL league-phase rows", "Slave-born world"; `stage-10 §7`): B's matches written from outside are not counted in the EL table; slot clubs need their `0x405` slot recomputed (inferred, not run); slot-less clubs open (item 50); the knockout draw of 10/12 and 12/12 not reached.
27. Season-change transplant: only a same-league pair; `0x0C15820` hard-coded; different-league and reordered-calendar new season untested (design §8.1).
28. Season counter, board objective (T2/T3), wage-budget date in a T2 slave: not found. The next season's objective is a league place, set in the season-change film (slave Cagliari "almeno 6°", master Roma "vincere il campionato"); where it is stored: not found (a search of the tail for 6 / 5 / `0x12` against 1 / 0 / `0x0D` at the same offset in both worlds hit player rows only) (`stage-17 §1.4`).
29. Loan end 30/06 → 01/07 between the two clubs: **answered** (`stage-17 §3`, P-4): with each world doing its own change (T1) both games end both loans by themselves, A → B and B → A, in both worlds (dump, not on screen; seen once); with T1 no write is needed. Whether the leftover `C2` status matters: not answered. The 31/12 end of a B → A loan: **answered** (`stage-18 §3.2`): both games end it by themselves on 01/01, roles exchanged with stage 8's rule (§4.i, "Loan end"); seen once (dump + `La mia squadra` of both worlds).
30. Buy option: not stored by the game; how the user exercises it in-game unknown (no question at 30/06). The option with owner B exercised from outside (`dlwrite.py exercise`) on 18/11 and held through the loan's end date in both worlds: **answered**, seen once (`stage-18 §3`). The in-game exercise: still unknown.
31. AI sale of a B player: seen again and undone once (`stage-12 §4`). Earlier: Morucci to RCD Espanyol (`stage-10 §6`): record first, lists at a day change; not undone with the slave rule beyond removing him from the AI club's list (`pmdeal.py aiside`). The half-written state is item 51. AI loan of a B player: never happened.
32. B's deal with an AI club, slave → master (counterpart club fix): **closed** for a buy, done once (`stage-10 §6`, `pmdeal.py aiside`, §4.f step 8). A sale of a B player to an AI club (append branch) not run.
33. Pending negotiations across a switch: **closed** for three kinds (renewal, transfer offer to an AI club, incoming offer): they survive same-date and jump switches (11 days) and are answered afterwards (`stage-10 §5`, §5). The old cancelled renewal was a deadline-day jump with a hang (`stage-4`), not reproduced. Untested: a negotiation whose deadline falls inside the jumped days, a loan request, a pre-contract. (Stage 18 P-1 saw the offer and loan-request screens of the January window and sent nothing; a request or offer sent in January: not run.)
34. Growth that travels with a player (design §8.17): **answered** (stage 11): abilities are `P(s−1)+0x14F…` (record boundary §1.2); user rows carry graph, tactics, positions, training style and training progress; write set in `stage-11 §10`; the club-B return copy unit must change (§4.f).
35. All-time career statistics: partly answered (stage 11 §6b): the game shows current-season statistics only (per competition + total); the user club's season block is `0x1675168`, which also stores the previous season and the total at the club (no screen found for those); no career (all clubs) store found.
36. B's friendlies lost in a summer transplant (record #10277 seen once); keeping them untested.
37. Calendar-year leagues and nations with other season dates as a user league: untested.
38. History pair `03 00 c0 02`: **answered by offline-6 (03/12/2026): AS Roma's CL league-phase competition entry; the range holds competition entries, §2.1 and §9** (was: meaning and per-club value unknown, seen for Roma only). Stage 10 reads the range as (u16 competition, u16 value) entries (§2.1, `stage-10 §3`).
39. Agenda kinds (1, 4, 7) and missing away league matches; kind-1 entry with wrong home/away after same-league birth (no effect seen).
40. Slave-only stops (23/08) and stop differences between worlds in summer.
41. Strip venue wrong for B's cup match ("Stadio Olimpico", "Allianz Stadium").
42. Match simulation deterministic for an identical state: was inferred from 3 runs; **closed, contradicted** by stage 10: **not deterministic**, the same file gave different results (`stage-10 §4`). Consequences: item 53.
43. `+0x17A` day-zero difference between careers created on different days.
44. 01/07 releases: what selects the 295 players (hidden one-year contract, inferred).
45. Matchday-array scan after 02/07: free slots inside the array (tools stop at the first one).
46. "Menu ready" signal across the season (design §8.11): **closed** for the dates of `stage-10 §2` (§5 row "Menu ready signal across the season"); before: verified only 23/09-03/10.
47. Numbering (W) for same-league births: one matchday only.
48. Region `0x0C36000`-`0x0C4CA1C` and `0x0E63DF4`-`0x0E9FF18`: content unknown.
49. `GameProcess.find_block()` returns None when two regions pass the head check (seen, `stage-10 §1`; `tools\pmmenu.py` now takes the first region with a valid date); tools should take the region with a valid date / consistent block.
50. Where clubs without a continental stat slot (Roma, AZ Alkmaar in the EL league phase) keep their league-phase stats, from which the game rebuilds their EL rows: not found (`stage-10 §7`). Needed to count B's matches written from outside when B has no slot (§4.f step 7); then check the next rebuild and the knockout draw (10/12, 12/12).
51. The 17/01 sale (stage 12) was written as one batch at the stop, not half-written; undone with 4.h (`stage-12 §4`); a half-written state was not reproduced. Earlier (stage 10): The master's AI selling a club-B player: the move is half-written at a stop (Morucci: record says the AI club, B's list still holds him; lists follow at a day change). A jump transplant took that record into the slave; a master restored from a dump of that moment listed him twice at the AI club after its own advance (inferred: the day change re-applied the move). How to copy B's records across that moment, and the undo of such a sale: open (`stage-10 §6`).
52. A user-club cup tie decided on penalties: never returned to the master (penalties seen only for AI ties written from outside; the user ties went to extra time at most, `stage-10 §4`).
53. Non-deterministic match simulation: the same file gave Venezia 4-0 / 0-1 Cagliari and Avellino 0-0 (2-1 aet) / 0-1 / 0-1 / 0-2 aet Roma (`stage-10 §4`). A restored file re-advanced does not reproduce the results seen before; where the randomness comes from is unknown.
54. Byte offsets of the position mastery and of the training style inside the `0x16BF720` row: not isolated.
55. The record boundary also affects every earlier field reading made on `+0x14F…+0x17B` (`+0x16E`, `+0x17A` belong to player s+1).
56. Product code (read only, not run, not changed; `stage-11 §12`): `dualml\sync\clubs.py:82` builds club-B player ranges as `player_off(s) … player_off(s) + PLAYER_STRIDE`, and `dualml\sync\overlay.py:127` uses the same per-slot unit `P(s)…P(s)+0x17B`: both inherit the wrong boundary and need the §1.2 rule (and a test with a B player whose neighbour s−1 / s+1 is not a B player). **Fixed** on branch `sync-integrazione` in commit `2851dc3` (1636 tests; reviewed) and run on the game in stage 12 §1 (`overlay.keep_club_players` from the worktree: B players got the slave's values, the next master player kept his own, seen on screen; block equal to `clubb` + `bfix`, 0 differing bytes in 8 returns); not merged yet.
57. `standings._valid` (u32 `+0x08` == 1) tests the block kind, not validity: it rejects displayed tables of kind 2, 5, 6 and the new CL league phase (kind 0) (`stage-12 §2`).
58. Cup holes: `pxcup.py holes` lists every unplayed record with an empty side; most are future draws; only a hole whose feeder ties are played (or whose day has come) is a fault. The feeder test must allow a seeded round with a single feeder per record and second legs that have a detail record and no array record (§1.6); a rule that treated missing feeders as a hole gave a false stop on the stage-12 master of 11–13/06/2027 (BKT play-off `0x55` #10385-#10388), which the game passed (dumps of stages 12–13, found while porting, 02/12).
59. The product's `overlay.rebuild_daycal` uses the years-Y/Y+1 rule; the game's calendar is per season (`stage-12 §3.2`).
60. A user club last in its league is sacked on 28/06 (pair B, 7 points): the pair then cannot do its season change (`stage-12 §3.4`). Seen again in a same-league pair (stage 13). Stage 14: not avoidable by table, stat-slot or match-record writes. Stage 16: nor by the season result byte or the club-spell wins / losses (sacked twice). Stage 17: made not last before md38 (rows, stat slots and played records exchanged with the 10th club, both worlds, 23/05) the game wrote rank 11 and the coach was not sacked (seen once); every rewrite after the season end failed (stages 14, 16). The pair can be kept alive only before the season end: B's results must keep B out of last place (play B's matches) or the season change takes the T3 path (`stage-16 §5`; `stage-17 §1`, `§4`).
61. Slave's pending agreements (accepted free moves, sales) survive a season-change transplant in the tail and are executed against the master's world on the first day (stage 13 §2.5): cancel or mirror them. Stage 17 (T1): they are executed at the slave's own `Stagione successiva` (01/07): Kofler (to Cremonese), Trepy (Andorra), Sulev (Empoli), Akarakiri (Sociedad B) left in the slave while the master's AI had renewed all four at Cagliari; the T1 transplant brings the master's records back (the players return to B's list) while the slave's user rows for them were reset. Not solved (`stage-17 §2.3`, `§5`).
62. Crash `c0000409` `ucrtbase.dll +0xa527e` on the first match day after a jump transplant without reload; not reproduced (stage 13 §6).
63. Squad-list slot = low u16 (stage 13 §5); every tool that reads squad lists must mask it.
64. The user club's season result (`Risultati e rosa`) was found offline: the coach's season record, league result byte `0x0C` + rank (§1.9.4, offline 3). On the game: **answered** that the screen reads that byte (seen: 20° → 10° after a one-byte write, kept after reload; `stage-16 §1`). Where the board's 28/06 objective / verdict is stored: not the season record nor the club-spell counters (`stage-16 §1`); still not found: no verdict field changes on the day the record is written (24/05), the board's review is a film on 26/06, and the decision follows the season-end state (stage 17: not last before md38 → not sacked; `stage-17 §1.4`). No trust gauge found.
65. Table copy: after a matchday played on top of it, and at the season change: **answered** (`stage-16 §3`, `§6`; `stage-17 §2.4`, `§2.5`, `§6`): the slave goes on from the copy, rows = stat slots for every club after the next matchday, no crash (seen, 2 slaves: md25 in stage 16, md2 in stage 17); at the season change (T1) the copy by the rule wrote COPY 23, shown at once, and COPY 80 after md1 (seen once). The T3 / skipped-change case is unchanged (item 21).
66. The slave's own season change then the transplant (T1): **seen** (`stage-17 §2`, `§5`): same relegations, same block positions and directory, different calendars (the transplant gives the slave the master's), table copy by the rule, md1 and md2 played without a crash; a same-league pair (Roma / Cagliari) only, seen once. Open items it leaves: 61, 67, 68.
67. B's squad return after a summer in which both worlds moved players: `keep_club_players` refuses a player moved between clubs ("slot 727 (player 181217) is at club 0x2E8015 in the source and 0x500016 in the output block: a move between clubs is not copied"); the master's AI sold Aurelio and bought Franceschelli and Renzetti while the slave lost Fazzini to a release-clause offer that cannot be refused. The cycle went on without the return in stage 17. A return that handles moves between clubs is needed (`stage-17 §2.5`, `§5`, `§8`).
68. `pqundo` reads a departure of a player in the slave as an arrival in the master's AI moves (Fazzini, "back to Cagliari Calcio"; the stage-13 fault again): not written, dry run only; it must tell a slave departure from a master arrival (`stage-17 §2.5`, `§8`).
69. The B → A loan's own rows in the master (P-3): `pggrow.py rows` cannot place them after `dlwrite.py buy` ("table 0x16bf720: row missing (src 23, live None)"); nothing written (`stage-17 §3`, `§8`). **Answered** (`stage-18 §3.1` step 2, §3.3): the player's own rows were copied from the slave into the master with the new `pwrows.py` (it creates a row when `dlwrite buy` gave none, not needed this time: `dlwrite buy` had given both players rows, the first free rows being below 72, where stage 17's Fadera had none); the master's screens equal the slave's (seen once, two players, 6-month loans). The permanent `sale_ba` with own rows: not run (item 75). The two sources differ on whether `dlwrite buy` gives a row (stage 17: none; stage 18: given); the cause is not isolated.
70. P-1, P-2 (and P-3, item 69) of the stage-17 brief: not run, branch C did not apply (no sacking occurred). P-1 was also a fallback only in stage 16 (no memory write was refused) (`stage-16 §7`; `stage-17 §8`). **Run in stage 18** (03/12/2026): P-1 (the January offer screens) done, `stage-18 §1`; P-2 part 1 (the game's own buy with all five terms) done, part 2 (the write from outside) not run, its condition not met (§4.i "Transfer terms"; item 73), `stage-18 §2`; P-3 done (loans B → A with own rows, 31/12 end, option with owner B), `stage-18 §3`.
71. `pxcal.py rule` limit: in 2027-28 it reports 18 indices differing in every world (master 20, the slave's own 18, after T1 18); the dates of 2028 sit one index later in the game's stored calendar (2028 is a leap year); not a transplant fault; the rule's tool should be taught the leap year (`stage-17 §2.4`). **Answered for 2027-28** (§1.9.2; dumps of stages 12–17, found while fixing `rebuild_daycal`, 03/12): the game stores the non-leap day of year (from 1 March of 2028 one index below the real day of year, so the tool's real-day rule was off by one for those dates); a season that starts in a leap year (2028-29) not seen.
72. A cup record with an empty side that comes from a tie of club B returned into the master before the master passed the round day (a master stopped by `cup_hole` after a returned B cup tie whose next round falls inside the same master leg): no remedy until a probe shows that a winner placed before the round day survives (found while porting, 02/12).
73. The five transfer terms (release fee, three bonuses, solidarity): kept in heap nodes outside the block and outside the table region, keyed (slot, id), carried by the save file (§4.i "Transfer terms"; `stage-18 §2`). Open: how the save keeps those nodes (layout of the save beyond the block, or a load-time source); no write recipe exists, so every term stays off (`layout.TERM_PLACES` no entry, `proven.PROBED_TERMS` empty, `term_not_proven`); P-2 part 2 (the write from outside) not run. Which bonus node is which is inferred from three distinct values; a second buy with two equal bonuses would settle it; `0x1E3` in three nodes unknown. Seen once (one buy).
74. The contract end after a buy option: not the player's `+0x108` (Zé Pedro: record 31/08/2027, node 31/08/2028; loan end 30/06/2027); the game's rule unknown, one case; the form must ask the years, as `dlwrite.py exercise --end` does (Task 10's `option_end_for`, the player's `+0x108`, is contradicted); `--end 31/08/2029` for Pierozzi was DualML's choice (`stage-18 §3`, O-3).
75. A permanent B → A move (`sale_ba`) with the player's own rows: not run (the loan-in case was, §4.i); the training-progress bars of page 2/9 after a B → A copy (shown in the slave, not in the master; cause inferred, not followed); the Allenamento screen not shot (`stage-18 §3.3`, §7).

## 8. Addendum: player development (offline analysis 2, 30/11/2026)

Source: `offline-2-report.md` in the spike folder, tool `tools\ogrow.py`. Measured on the dump series `dumps6` (349 dumps, one career through the season change) and `dumps8` (stage-8 deals). **Nothing here was checked on screen** when written; stage 11 (01/12/2026) checked it: status below. Until each item is confirmed these values may be read, never written from.

Stage 11 status of the corrections of `offline-2-report.md` §9: training points `+0x08` consistent, not re-checked on screen; `0x1675168` = club statistics **confirmed** (appearances counted per match played); more than 72 rows **confirmed, 82**; `0x16E8E58` = overall history **confirmed on screen** (graph); §2.1 `+0x148`/`+0x149` confirmed; "`+0x14C-+0x167`: 25 × 7-bit abilities" **corrected**: they are player s+1's (§1.2); `offline-1` merge rule (drop the 02/07 delta for B's abilities) consistent with stage 11 (club-B players grow by play in the slave), not exercised at 02/07.

| Item | Location | Content | Status |
|---|---|---|---|
| Current abilities | player record `P(s)+0x14C` bits 24-30, then `+0x150`-`+0x167` (6 x u32, four 7-bit fields each): 25 values | user-club players change daily (about 0.045 changes per player per day); AI players change almost only in two bulk steps on 01/01 and 02/07; user players are left out of the 01/01 step | measured (74 players x 348 dump pairs; all 26,475 records on 9 dumps); that the screen shows these numbers is inferred (one mismatch: overall 80, highest stored value 71) |
| Career-start values | `+0x148` age at career start, `+0x149` overall at career start | static | measured |
| User development row | `0x16BF720 + row x 0x170`, key (slot, id) at row `+0`; 29 x u16 counters at `+0x30`-`+0x69`; cached overall u8 at `+0x164` (recomputed on the 1st of each month); settings `+0x08`-`+0x15` | per-player daily rates; what the counters drive is unknown | dynamics measured; meaning unknown |
| Overall history | `0x16E8E58 + row x 0xC0`, same rows; `+0x08` age, then one u8 per half-season, appended on 01/01 and 02/07 | probably the growth graph | dynamics measured; graph inferred |
| Training points | table `0x16EE864`, stride `0x34`, u16 at row `+0x08`; reset on 01/07 | `0x16EE868` is row 0's player id, not the value (sec 1.9.3 was off by 4) | measured; meaning inferred |
| Club statistics | `0x1675168 + row x 0x2C` | per-player club statistics (season, previous, total), not training settings | measured |
| Row bound | `0x16BF720`, `0x16E8E58` | more than 72 rows: 74 used, 82 inferred | measured (74) / inferred (82) |

Facts for the deal recipes (sec 4.g/4.h):
- A user-club player who goes to an AI club keeps his abilities as they are at the move (8 players); his user rows are wiped except the status row; the AI half-year step then applies to him. Whether that step is a delta or a re-draw is open.
- The stage-8 deal recipe gives a moved player the template player's user rows: he shows the template's cached overall until the next 1st of the month, and the template's history. Proposed fix (not run): copy his own rows `0x16BF720 +0x08`-`+0x16F`, `0x16E8E58 +0x08`-`+0xBF`, `0x16EE864 +0x08`-`+0x33` from the world he leaves, taken before the deal; `0x1675168` zeros and the short-table newcomer row `+0x08 = 0x1E` (table `0x1674DA8`) as the game does for a newcomer.
- Supersedes the `offline-1` merge rule "add the master's 02/07 yearly step to club B's abilities": club-B players are user players in the slave and the game leaves user players out of the 01/01 step (2 worlds). B's records come from the slave.

## 9. Addendum: stage 19 and offline analyses 4-6 (03/12/2026)

Labels as the reports: dump = measured in dumps; seen = on screen; inferred; open.

**9.1 The short table and the statistics table (offline-5, dump).**
- Short table: `0x1674DA8` - `0x1675168`, 40 rows of `0x18`. `0x1674E38` (the address the spike tools used up to stage 18) is its row 6; the tools' rows 34-39 lie inside the statistics table `0x1675168` (rows of `0x2C`, 69 rows).
- A newcomer written by the tools at their old row 35 (`0x1675180`) overwrote statistics row 0 `+0x18…+0x2B` and the slot of statistics row 1: Vásquez had no statistics row in the stage-18 master from 27/08/2026 to 01/01/2027. The game does not treat those fake rows as rows; they disappear when the statistics table is rewritten at the season change. Whether a lost statistics row shows on a screen: unknown.
- Who has a short row: every squad player (owned or loaned in), the user club's players loaned out (row kept), market rows; not youth (they have development rows), not players in a negotiation (dump, once).
- Frees a row: sale (at once), release (once), end of a loan in (the day after). Does not: loan out, a season change (departures free rows on 02/07 but the game refills them with market rows the same day).
- Unknown: what the market rows are (probe Q-A); whether overwriting a market row from outside is accepted (Q-B); the 41st row (Q-C).
- **Test saves with rows written into the statistics table (do not start from them):** `save_prove13\s18_0103_synced_loan` (Cagliari slave of pair J, Sherri 146401), `save_prove12\s18_0103_synced` (Benevento slave of pair H, Sylla 185002), `save_prove18\m17_1118_option`. The same wrong-origin writes were made earlier in the stage-8/10 slave (Morucci), the stage-11/12 slave (França), the stage-13 slave (Pisilli) and the stage-17 master (Fadera, `P4_m_buy`); for those, the offline-5 report says the damage disappears at the season change and affects test careers only; the report does not list their save files as damaged. Tools carrying the wrong origin: `dealwrite.py`, `ogrow.py` (constant corrected 03/12/2026, offline-5), `dlwrite.py`, `pggrow.py`, `pwrows.py`, `offline-4-bars.py` (not corrected: they must not be used for writes before they are checked).

**9.2 Competition entries `+0xC0…+0xFB` (offline-6, dump; rule inferred).** See §2.1. Consequences seen in the dumps: the five DualML A → B arrivals (Rensch, Lulli, Pisilli, França, Arena) kept Roma's entries at Benevento for the whole season and the game rewrote them on 01/07; nothing wrong was seen on screen; what a stale or missing entry does to cards and suspensions in a match the user plays live is unknown (probe P-10). Wrexham AFC `0x05ED410F` plays the EFL Championship `0x4F` and the English FA Cup `0x17` (corrected in 20c: the earlier "English League Cup" was wrong, no League Cup exists in the game, 20a, seen; the dump values below are unchanged): every Wrexham player holds `4F:0340 17:0280` (dump, four dumps, three worlds). The undo of AI moves restoring `(0xC0, 0xFC)` stays right.

**9.3 Training-progress counters (offline-4; dump + seen; "display only" inferred).** Growth counters: the development row `0x16BF720 +0x30…+0x69`, 29 u16 counters, one per ability. A bar on screen pages 2/9 and 3/9 is `counter mod 10000` (x = 658.7 + 1.167 × percent on a track from x 653 to 777; 50 filled bars of 3 players within 0.7 px). Page 3/9 adds k19 = Precisione piede debole, k27 = Forma fisica, k28 = Resistenza infortuni (seen once, one player). In the master after a B → A loan the counters equal the slave's (dump) and grow the loanee (Mannini, Pierozzi, Pisilli, Zé Pedro); page 3/9 also lacks the bars in the master (correction to stage 18 §3.1 step 3). The missing bars are **inferred display only**; whether the game hides them for a loanee is unknown (probe P-7, look first). Five rows or bodies the slave holds and the master lacks were ruled out for A → B (França, Arena: bars shown without them); the selection-list row `0x1836EA0` is refilled by the game.

**9.4 Stage 19 (acceptance of Phase 1 with the product, `a339ff5`; seeded pairs, R33/R34).**
- Two saves of an unchanged world are different files (re-encoded); the loaded block is the same.
- The 31/01 deadline-day renewal dialog ("Ci sono delle trattative per la proroga del contratto in attesa di risposta…") appears in both worlds (seen).
- After a jump transplant (slave 01/02 → 04/02) the reload changes byte `0x17894AA` and the product stops `reload_differs` (seen twice); the transplant leaves `0x1789488` at the slave's date. **Cause open.**
- The master's game can pass the slave's date without a stop (24/01 → 25/01 → 31/01 against the slave's 28/01): the product's `ai_moves_waiting` became `ai_move_jump` (defect D2, open).
- The undo of three AI moves on club B at the slave's date worked (verified clean); R8: Cagliari in the master had 31 players and one `--- ---` row after it (inferred: the hole left in the sheet).
- Timings: `syncstep esegui` 5-15 s, save 45-55 s, reload about 70 s, `verifica` about 1 s; `misura`: poll median 76 ms, per check 97 ms.
- Defects D1-D6 and what was not run: design §8 (stage 19) and `probes-pending.md`.

**9.5 Stage 20a: Roma + Wrexham, English case (04/12/2026; spike tools only, not the product; labels as the report).**
- Club tokens: AS Roma `0x001F4023`, Wrexham AFC `0x05ED410F` (dump, `s20.py date`). Slots 17 (Roma) and 18 (Wrexham) used.
- English competitions on screen (`Database → Info Competizione → INGHILTERRA`, seen): Premier League, EFL Championship, **English Promotion Play-off**, FA Cup, FA Community Shield; no League Cup. `0x17` = FA Cup: 6 rounds, R1 12/09/2026 (12 ties among 24 Championship clubs), R2 17/10/2026 (16 ties, the 20 Premier League clubs enter); FA Cup rules text: "all 44 teams" (seen). Community Shield `0x56`, Arsenal - Man City (inferred from the dump's supercup).
- English Promotion Play-off (seen, rules text): the 4 clubs ranked 3rd-6th; semi-finals home and away, single final, extra time, penalties. At day zero it has **no records in the calendar**; its competition code is **unknown** (Serie BKT play-off is `0x55`). Earlier "no play-off competition" (from `dumps5`) holds for the day-zero calendar only (20a, dump, 04/12/2026). The Play-off is on screen (seen, 20a) but still has no records at 02/05/2027 (20b, dump: `seacal comps` on every slave dump; only `0x4F` and `0x17` hold Championship clubs). When its records appear: open (20c).
- The game names the Championship as its own "Campionato inferiore" (seen at creation; Promozioni/Retrocessioni: Si; upper league Premier League). Relegation from the Championship: open (inferred possibly none).
- Championship calendar (dump): `0x4F` first matchday 22/08/2026, md 44 on 01/06/2027, last (md 45, #2904) **11/06/2027**, three weeks after Serie A (23/05). Wrexham's season record window in the slave block 01/08/2026 - 30/06/2027 (dump).
- Table tie rule (**seen once**, 31/08): points, goal difference, goals scored; clubs equal on all three share the same rank number (6=, 9=, 14=); no head-to-head step visible. `psrank.py` (pts, GD, GF) agrees on this sample.
- Table copy (dump): `pqtab predict` after a transplant at 31/08: COPY 53, SAME 12, SKIP 0, COPY+DIR 0; (`0x4F`, 2026) at k = 7 (+0x00F1C4), valid; (`0x11`,2026) k 0, (`0x12`,2026) k 1, (`0x17`,2026) k 24; region base identical in both worlds; after copy + save + reload only free positions k 601 / 604 differ.
- Cup hole confirmed for an English cup: after Wrexham's R1 tie (#5428) was returned, R2 #5440 had an empty side (Wrexham's); filled by `pxcup.py fill 5440 away`. The two worlds draw different FA Cup ties (born slave takes the master's).
- Stops (seen): Wrexham and Roma both stop on 31/08 (last window day, then the window-closing dialog; no renewal dialog). Unpredicted stops by `s20.py next` on 04/08, 16/08 and 30/08 (the tool predicted later dates; no real stop came later than the prediction). Offers for Wrexham players arrive in the slave, also outside the window (19/09).
- Master-AI move on club B (dump): one, Janyszka (Lech Poznan → Wrexham, 29-30/08), undone at the common date 31/08; live block = written block after the undo.
- Objective (seen): first option at the objective question sets "win the Championship" for Wrexham (above the board's "promotion"); the board message "Obiettivo di questa stagione" is the same text for both clubs and names no place.
- Not reached: record day, play-off records, promotion screens, January window, season change; `-Resume`, `-Jump`, `slotput.ps1` never used live. (January window, `-Resume`: see §9.6.)

**9.6 Stage 20b: Roma (master) + Wrexham (slave), 19/09/2026 -> 02/05/2027 (night of 05/12/2026; spike tools only, NOT the product; labels as `stage-20b-report.md`).** These facts come from the probe tools. Nothing of Phase 3 and nothing of the fixes F-1 ... F-6 was seen on the game in 20b: the product was not run. Slots: 17 = `b_M_0502` (Roma 02/05/2027), 18 = `b_S_0502_synced` (Wrexham 02/05/2027); both worlds at 02/05/2027 on the row.
- Board cutscene 01/01/2027 in both worlds, lowering the objective (seen; plays by itself, no question). Wrexham ("Riepilogo meta stagione"): the title hoped for, promotion now out of reach, "at least a place in English Promotion Play-off"; coach answers the objective is still promotion. Roma: league win chances nil, "concentrate on the UEFA Champions League". Wrexham 24th (last) from September to the end; no sacking, sacked-bit 0 at 21/03 and 02/05 (dump). Nothing about the objective in `Carriera di allenatore` (Palmares empty; "Risultati e rosa" 2026-2027, no objective; "Offerte allenatore": none) (seen).
- January window for Wrexham (seen): 1/1 first day, 31/1 last day ("Il programma principale di Gennaio", Assistente, 1/1/2027); Roma's strip showed "Primo giorno finestra mercato" on 01/01. Both worlds stopped on 31/01: hour-stop submenu, then the renewal dialog ("Ci sono delle trattative per la proroga del contratto in attesa di risposta ... accettate automaticamente"), driver exit 5 in both worlds, "Si" by hand; renewals then accepted automatically (seen). No "transfer period will end" dialog on 31/01. Summer window (20a): 31/08.
- On 31/12 both worlds showed "Rifiuterai il trasferimento e continuerai ad allenare questa squadra. Confermi?" (driver: Si); meaning unknown (seen; Wrexham's `Offerte allenatore` on 03/01: none).
- Master-AI moves on club B (dump): two, both in January, master only, between the master stops 24/01 and 31/01: Enock Agyei (Burnley -> Wrexham), Joshua Ajala (West Ham -> Wrexham). Undone at the common date 31/01 with `pqundo` (dry run 18 ranges / 83 bytes, then write, failures 0); `-AfterUndo` exact. AI moves on Wrexham in the master: only in January (report).
- `-Resume` (6 uses) and `-AfterUndo` (1 use) on the game, first live uses of `-Resume` (dump): every time "equal except the heap pointer (0 ranges)" and `lpsync diff` 0 bytes, after 1-2 minutes idle on the row.
- Offers for Wrexham players (seen): 24/10 two, 05/12 one, 03/01 twenty, 31/01 nineteen (the window), 11/04 eight, 02/05 three; all refused by hand (from 31/01 with a scratch script that checks each screen). Outside the window: 2 + 1 in autumn, 8 at 11/04, 3 at 02/05. Unanswered offers expire with no transfer (seen 3 times: 13/10 offers gone by 24/10). Blue dots on `La mia squadra` are renewal requests, not offers. Roma's own offers were not touched. The player menu has three layouts; twice the usual "down 3" landed on "Accetta termini" / "Rinegozia" (seen on the shot, never confirmed).
- Free-transfer agreements: slave 11/04: Max Cleworth -> New England Revolution and Jacques Ekomie -> Sheffield United (fee 0, contracts to 31/8/2027; seen). They sit in the slave until its own season change (stage-13 / 17 behaviour: executed on 01/07; for these two not yet seen, 20d). Master 07/03: Gioele Giammattei -> Ascoli (Roma's own). The warning was accepted by `drive.ps1` with `ACCEPT_FREE=1` after the names were read.
- FA Cup (seen + dump): R2 #5440 Manchester City 2-0 Wrexham (17/10); returned. After the master passed 17/10 the R3 hole `#5456 comp 0x17 10/01/2027 (empty) - Leeds United` appeared; `pxcup fill 5456 home 002B400E` (Man City token): dry run, write, save, reload, holes 0. FA Cup R3 date 10/01/2027 (dump). Later master holes (66 at 03/01, 8 at 07/03) are other competitions' future knockout rounds only.
- Day calendar after 01/01 (dump): from the first transplant after 01/01 (03/01) `pxcal rule` differs at 21 indices (Wrexham's match days 22/08 ... 30/12: stored empty, rule = the played match; none two-legged, none 2028): the stage-13 wipe; `-Resume -CalRestore yes` at 03/01, 31/01, 07/03, 21/03, 02/05; rule 0 after each. At 07/03 a 22nd index, 179 (29/06), held the next season's friendly #10277 (comp `0x67`, "Wrexham AFC - The Old Boys") in the slave; the transplant replaced it with the master's #10277 ("AS Roma - The Old Boys"); restored with the others (not a true miss; the tool cannot pick indices). Appeared in the slave between 31/01 and 07/03 (dump). What the slave does on 29/06 with it: not seen.
- Play-off (dump): no records at 02/05/2027 (`seacal comps` on every slave dump: only `0x4F` and `0x17` hold Championship clubs); code unknown. The Play-off exists on screen (20a, seen) but never had records in the calendar at day zero (20a) or at 02/05/2027 (20b).
- Stops (seen): unpredicted by `s20.py next` in BOTH worlds: 30/10, 29/12, 16/03; slave 28/01, master 20/01 (rule unknown). No real stop later than predicted; the window rule never had to stop the master. Every transplant same-date (0 days); `-Jump` not used. Squads 29/29 at every return (31 in the master before the January undo).
- Both worlds' stops (seen): 8 cycles; common dates 24/10, 05/12, 30/12, 03/01, 31/01, 07/03, 21/03, 02/05. Slave stops in 20b: 19/09, 22/09, 23/09, 26/09, 03/10, 17/10, 24/10, 28/10, 30/10, 31/10, 07/11, 18/11, 21/11, 28/11, 02/12, 05/12, 12/12, 23/12, 26/12, 29/12, 30/12, 31/12, 01/01, 03/01, 14/01, 17/01, 21/01, 24/01, 28/01, 29/01, 31/01, 01/02, 04/02, 07/02, 21/02, 28/02, 04/03, 07/03, 14/03, 16/03, 21/03, 11/04, 18/04, 22/04, 25/04, 02/05. Master stops: 22/09, 23/09, 26/09, 29/09, 03/10, 13/10, 17/10, 21/10, 24/10, 28/10, 30/10, 31/10, 04/11, 07/11, 18/11, 21/11, 25/11, 28/11, 02/12, 05/12, 09/12, 12/12, 23/12, 26/12, 29/12, 30/12, 31/12, 01/01, 03/01, 10/01, 14/01, 17/01, 20/01, 21/01, 24/01, 31/01, 01/02, 04/02, 07/02, 10/02, 14/02, 17/02, 21/02, 28/02, 07/03, 14/03, 16/03, 21/03, 28/03, 11/04, 18/04, 25/04, 02/05.
- Table copy at 21/03 after the transplant (dump + seen): directories identical, 2026: 66 blocks, 2027: 55 blocks (next-season blocks already exist in March); `pqtab predict` COPY 88, SAME 33, no SKIP, no COPY+DIR; (`0x4F`, 2026) still at k = 7 (+0x00F1C4), valid; (`0x11`) k 0, (`0x12`) k 1, (`0x17`) k 24, (`0x67`, 2027) k 120. `prtab copy`: 668 ranges / 104,386 bytes, read-back 0 differ; after save + reload equal except pointer; region vs master: only free positions k 601 / 602 / 604 differ. The product's own region locate was NOT run. Screen = the master's block. Tie rule checked again (seen, 21/03): every tie ordered by goal difference (Sheffield Utd 53 (+10) over WBA 53 (+8), Blackburn over Bristol City, QPR / Swansea / 17th at 44); no pair also level on GD; `psrank` rank 24 = screen.
- Wrexham results (all skipped): 24th from 24/10 to 02/05 (24 pts, 38 played, 33-76 goals; 2 pts at 24/10 and 05/12). Roma 9th at 07/03.
- Resume pairs (dump): Wrexham 8 league matches left at 02/05/2027 exactly (remaining dates 02/05, 09/05, 19/05, 23/05, 26/05, 29/05, 01/06, 11/06). Roma's 8 left fell on 14/03; nearest synced cycle before = 07/03 (Roma 9 left). Roma's remaining: 02/05, 09/05, 23/05.
- Tool notes (spike, not product): `cyc_slave -NoTransplant` without `-Synced` reuses the default `_load` name (inferred from code, not hit: `-Synced` always passed); `rl.ps1` refused once ("list cursor not on row 2") while a music-track banner overlaid the list: failed closed, nothing loaded (seen). A PowerShell append to the notes file was refused by the harness; the notes were written with the edit tool.
- NOT tried in 20b: `-Jump`, `slotput.ps1`, `snap.ps1`, `crem.ps1`, `tabs.ps1`; Roma's offers; the master's January programme message; a played match; any sacking means; table rewrite; Wrexham's `Info sulla mia squadra`; record day, play-offs, film, `SACKING_DAY`, first stops of 2027-28, `pqssn` R.

**9.7 Stage 21 = session A-1: Phase 1 acceptance re-run with the product at `1dba0ca` (05/12/2026 04:00-05:33; pair J Roma + Cagliari from 03/01/2027, slots 8 / 9; labels as `stage-21-report.md` and `stage-21-analysis.md`: seen = on the game, dump = measured in dumps, read = from code or notes, inferred, hypothesis).** Nothing of Phase 3 was seen on the game in this session, and the fixes ruled after it (F-7, F-8, F-3) are not built and not seen on the game. Game facts only; the product's defects are in design §8.42.
- **The game rebuilds the AI team sheet of club B's opponent of the day at every load of a day on which B plays (HYPOTHESIS, 3 cases of 3: stages 13, 19, 21).** Extends §6 row "One team-sheet list". Stage 21 (dump): after the verified same-date transplant at 03/01 the reload put back the slave's own list (entry 32 + `0x220` = AC Monza's squad-index list, B's opponent that day, bytes `0x0C5173C`-`0x0C5175A`, 5 ranges / 21 bytes) in place of the master's that the transplant had written; at the 04/02 reload after the jump the changed list was entry 39 = Venezia FC (B's opponent that day), equal to neither world's. Read from the earlier reports (analysis §1.1): stage 13 saw the same at 03/01 (21 team-sheet bytes) and Venezia's list (entry 39) at the 04/02 reload; stage 19's pair J2 wrote the same 21 bytes at 03/01 and its reload put them back. The proof still missing (analysis §1.2): a same-date slave reload on a day B does NOT play, compared with its written block (no sheet list should change), and one more match day (one list changes, the opponent's).
- **The bytes F-1 concerns, as seen (seen, 3 of 3 with stage 19):** after a jump transplant 01/02 -> 04/02 the written block holds `0x1789488` = 01/02 (the slave's time state; block date 04/02) and `0x17894AA` = `0x06`; after save + reload `0x17894AA` = `0x1D` and `0x1789488` = 01/02. The slave then played its 04/02 match with no hang; saved and reloaded at 07/02 it held `0x17894AA` = `0x1D` and `0x1789488` = 07/02 (the game sets it itself), reload = save except the pointer. The byte was `0x06` before the jump in stages 13, 19 and 21 (inferred pattern, not a rule). Other starting values (`0x2D`, `0x14`...): not seen.
- **Squad entry high word dropped by the undo (seen; meaning unknown):** Giuseppe Ciocci 133191, Bologna entry 34 `0xE6FC56AF` (base, slave, and at Cagliari after the AI move); after the product's undo `0x000056AF` at Bologna entry 33 (high word `0xE6FC` gone). Stage 13 (dump): the game kept `0x000056AF` through 13/06/2027 in both worlds with no fault seen (never looked at on a screen) and wrote `0xE6FC56AF` itself at his next move (22/08/2027, to Udinese). So the game does not rebuild the word at a load or a day (dump), but takes it from somewhere at a move (inferred). 638 entries of one world hold a non-zero high word (`stage-13-report.md`).
- **AI moves on club B in the master, January (dump):** Giuseppe Ciocci 133191 Bologna (entry 34) -> Cagliari (entry 31, u32 `0xE6FC56AF`: the high-word case of R34, met; no crash, no stop); Thomas Campaniello 173962 Fiorentina (entry 25) -> Cagliari (entry 32, `0x00000332`); Ivan Sulev 178092 Cagliari (entry 20, `0x000002EC`) -> Pisa (24/01-28/01). None of the three in Cagliari's next match #620.
- **Stops (seen):** the master's game stopped on the slave's date 28/01 by itself while the tool predicted 31/01 (`s21 next`); Thursday's session had gone 25/01 -> 31/01 (rule unknown). Master stops with no AI move at 17/01 (Thursday had two).
- **Deadline day 31/01 (seen):** the renewal dialog «Ci sono delle trattative per la proroga del contratto in attesa di risposta...» at 31/01 in both worlds; "Si" accepts them (contract ends then moved to 2032 for some Cagliari players; Liteta 2030; dump). After 31/01 the master (clash day 01/02, clash unplayed) cannot send the slave out of 31/01 by a jump: the product refuses (design §8.42, D9); the slave must live 31/01 alone.
- **Clash played in the master (dump):** Roma 1-0 Cagliari #620 at 01/02 in the master; 11 Cagliari players +1 appearance (`+0x10C` >> 6); the clash changed club B's player records at `+0x10C`, `+0x10D`, `+0x10E`, `+0x116/+0x117` and, for one player (Riccardo Ciervo), `+0x121..+0x125` (meaning unknown). Match numbers of 04/02 and 07/02 differ between the two worlds (630/631, 640/642): already so in the start files. Whether the master's game stops on the clash day after the match, and whether it can be saved there: not known in stage 21; **answered by stage 22 (§9.10): no, 3 of 3 runs.**
- **Squads, R8 (seen):** Cagliari in the master at 28/01 after the undo: 30 named players + one empty row ("--- ---"; Pisilli missing); at 04/02 after the clash: 31 named, no hole, Pisilli listed. No AI loan into B seen.
- **Expected reload noise at a write (dump):** reload = written except player `+0x113` bytes (16 to 34 in different passages) + the pointer, + the team-sheet lists above; p1 and p2 each 21 bytes; jump reload = written except the F-1 byte and the pointer. The product's own check passed in every passage. Of 6 reloads compared only these; the other 5 write reloads' blocks were deleted by the product before copy, so not compared.
- **Game dialogs (seen):** a pending renewal on 31/01 asks before the game continues; to read the screens `drive.ps1` stalled twice on the one-item «Avanti» submenu (OCR missed it; failed closed). One player's pages are reachable with `crem.ps1`, not a squad page with contracts.
- **Slave damage in the start save (read; not a game fact):** `save_prove13\s18_0103_synced_loan` carried rows that the old spike tools wrote into the statistics table `0x1675168` (offline-5); no statistics line was looked at.
- **Timings (seen/measured):** window passage with no write about 1 min 35 s; with a write (save, exit, load, write, save, reload, check) about 3 min 30 s; a write in the loaded world about 1 min 45 s; `misura` master 04/02: poll median 79.9 ms (max 106.6), block 19.2 ms, tables 34.8 ms, advice 1361.3 ms.

**9.8 Stage 20c: Roma (master) + Wrexham (slave), 02/05/2027 -> 28/06/2027, the natural end of the season (05/12/2026 06:10-07:25; spike tools only, NOT the product; labels as `stage-20c-report.md`: seen = on screen, dump = measured in a dump, seen once, inferred, unknown).** These facts come from the probe tools, not from the product. Nothing of Phase 3 and nothing of the fixes F-6, F-7 or Part 14-4 was seen on the game in 20c: the product was not run. One game start, no crash; every memory write read back 0; protected slots identical. Slots at the end: 17 = `c_M_P0` (Roma 26/05/2027), 18 = `c_S_P0` (Wrexham 26/05/2027, table copied). The game facts are in the sections they belong to; this is the index with the open points.
- **Where the facts are:** play-off competition `0x53` and record days: §2.6 and §1.9.4; stops, 29/06, 30/06 submenu: §5 (rows "End-of-season stops", "30/06 submenu"); sacking of both clubs, saving a sacked world, tie rule: §5; the 20b "no play-off records" and "sacking reads the objective?" questions of §9.6 are answered here.
- **Two worlds draw different play-offs (dump; the risk of the brief, now seen):** slave: Sheffield Utd - Wolves, Southampton - Norwich, final Sheffield Utd - Southampton (#10395, 24/06); master: Middlesbrough - Sheffield Utd, Southampton - West Ham, final Middlesbrough - West Ham. `calmap cmp`: `0x4F` pairings identical, `0x53` 0 of 2 identical. Cause (inferred from the stops): no common stop existed after P0 (26/05; Roma had no match after 23/05; the master's next stops were 13/06 and 23/06), so each world simulated the other Championship matches of 26/05-11/06 itself. Wrexham was not in the play-offs.
- **Dates seen in the slave:** last matchday 11/06; season record 12/06; play-off records 12/06, semi-finals 15/06 and 18/06, final 24/06; film 26/06; sacking 28/06.
- **P0 and the table at P0 (dump + seen):** P0 = 26/05/2027 (agenda `0x0E` extra `0x16`, a Wrexham match day); `c_S_P0s` = 01/06. Table copy at P0 by the spike tool: `pqtab predict` COPY 78, SAME 43, no SKIP / COPY+DIR, (`0x4F`, 2026) at k 7; `prtab copy` 906 ranges / 97043 bytes, read-back 0 differ; after save + reload equal except the pointer; region vs master: only free positions k 601 / 602 / 604 differ. The product's region locate was not run. The page on screen at P0 is the same in both worlds. Final slave table (13/06): 1 Burnley 89, 2 West Ham 81, 3 Wolves 78, ..., 24th Wrexham 33 (W7 D12 L27, 41-87).
- **Free-transfer warning of 26/05 in the slave (seen):** the third in this pair; accepted (forced path); **the player is unknown** (see "Not tried"). The DS row of Max Cleworth on 23/05 read "Le trattative hanno avuto successo. Il trasferimento avverrà il 7/1." (seen; date written "7/1").
- **`refuse.ps1` first live use (seen):** 23/05, one offer (Josh Windass, AS Saint-Étienne, 460.150.000) refused, 36 keys, exit 0, read line by line against the shots. No multi-offer run.
- **Not tried in 20c:** «Stagione successiva» (never pressed, either world); the 30/06 sync (T1 step 1; both clubs were sacked); a save of a sacked world; `puret` in the master after P0; `refuse.ps1` on several offers or any refusal after 23/05; the identity of the 26/05 free-transfer player (a key command chaining a key after an unread shot was refused by the permission system; the step was stopped, not done another way); the repeat same-date transplant, `-AfterUndo`, `-Jump`, `pqundo`; the Serie A table on screen, Wrexham's `Risultati e rosa` after the sacking, the play-off scores (records only), the promotion / relegation screens.
- **Unclear or in contradiction (kept, not settled):** (1) Roma's lowered objective: the 20c report says "win the Champions League" (facts 2, 4, "not won: CL entry written 31/05"), the 20b entry (§9.6, cutscene of 01/01 seen) reads "concentrate on the UEFA Champions League" (design §8.41). Whether Roma "won" or missed the Champions League is not stated beyond the entry `0x04` result `0x08` written on 31/05. (2) 20c's own note: Roma's Serie A entry was found at 26/05 and first thought to be written by 24/05 not pinned; the later offline read pins it to 24/05 (dump). (3) That the sacking judges the lowered objective is inferred (report §4), not seen.

**9.9 Stage 20d: Roma + Wrexham, fourth session (05/12/2026 09:24-10:50; spike tools only, NOT the product; labels as `stage-20d-report.md`: seen = on screen, dump = measured in a dump, seen once, inferred, unknown).** Nothing of Phase 3 and nothing of F-6, F-7, F-8 or Part 14-4 was seen on the game. Three game starts, no crash, no command refused; protected slots identical. «Stagione successiva» pressed once, by `drive.ps1 -AllowNextSeason` (slave of F1). **Every result of 20d is `[forced]`**: table rows were swapped by `prtab.py swap` + `pvdet.py swap` (the stage-17 means; the product never does it). Side-effect forced places: Napoli 3rd in Serie A (A1), Burnley 24th (F1), Lincoln City 24th (F2), Middlesbrough 24th (F4). Game facts are in §2.6 (play-off gone at 01/07) and §5 (rows "Sacking follows the objective", "Slave's own season change", "New objective", "Promotion / relegation", "Slave's agreements", "`sv.ps1 -Sacked`"); this is the index with the open points.
- **Gate, outcome B (`[forced]` title, seen once):** Roma made 1st at 23/05 (swap with Napoli), `psrank` rank 1 / 71 pts at the first try, record with Coppa Italia, Serie A rank 1 (flag `0x01`), CL entry (`0x08`); film 26/06 = the 20c film word for word, box 28/06, sacked bit 1. A title with the cup did not save the coach whose 01/01 objective (CL) had failed. **T1 (a kept master's season change) NOT done**: no kept master exists on the 20b/20c line after 17/02 (R92 (8)); `pqssn` not run.
- **Cases (all `[forced]`, seen once each):** champion kept; 12th made, 13th ended, sacked; 6th made, 8th ended, sacked. Record day 12/06, sacking 28/06, film 26/06, unpredicted stop 23/06, no stop 29/06, in every Championship line. Each branch drew its own play-offs (F1 final Sheffield Utd - Norwich, F4 Wolves - Sheffield Utd; F2 not read).
- **At 01/07 (dump, slave after its own change):** `psrank` comp `0x11`; 2027-28 Premier League draw (`seacal`): md1 Wrexham - Ipswich 22/08 (record 0, #0-9), md2 Arsenal - Wrexham 29/08, md3 Wrexham - West Ham 19/09, FA Cup Cardiff - Wrexham 12/09; Wrexham first club listed in its table and home side of md1 / md3 record 0 (inferred: "the draw puts the first listed club first"; relevant to `pqssn`'s R, not measured). First stop 06/07/2027 (stage 17: 10/07 for a Serie A pair).
- **Resolved from 20c:** the unnamed third free-transfer player of the 26/05 warning is Aaron James (seen at 01/06, left on 01/07). The 30/06 submenu with one item re-seen (exit 12, seen). "Saving a sacked world": `sv.ps1 -Sacked` works (§5).
- **Not tried in 20d:** T1, `pqssn`, T3, "the two steps never run"; F3; the "met at 6th" half of F4; a Wrexham play-off run; a relegation (none exists); `refuse.ps1` (Whiteman's offer left unanswered), `-Resume`, `-AfterUndo`, `calcheck`, `-Jump`, `pxsnap` at a kept master's 30/06, the A2 replay path; `La mia squadra` rows 19-29 at 01/06.
- **Unclear (kept, not settled):** Roma's 01/01 objective is worded "concentrate on the UEFA Champions League" (20b, seen cutscene) and "win the Champions League" (20c and 20d reports); 20d adds that it was lost on 17/02 with no round named. The play-off winner of the F1 world (Sheffield Utd, final against Norwich) differs from the natural 20c slave's final (Sheffield Utd - Southampton): each branch draws its own (consistent with the 20c divergence).

**9.10 Stage 22: can the master stand and save on the clash day after the match? (05/12/2026 07:30-08:13; slot 8, same-league pair Roma + Cagliari at 31/01/2027; spike tools only; R90 (3); labels as `stage-22-report.md`).** One game start, no crash, nothing refused (one harness block of a `Start-Sleep` wait, not a game step); slot 8 put back to `790b23b6…`, slot 9 rewritten with `83827c26…` (the stage-10 pair; the stage 21 report calls it "the A-3 pair": same files), `endcheck -Final` exit 0, 18 protected slots identical to `save_fine_stage20c.txt`. The facts are in §5 (rows "Clash day, master", "Appearances after a clash").
- **Answer (seen, 3 of 3 runs: way 2 coach mode 3-0, way 1 «Salta» 1-0, way 1 «Salta» 4-0 with Esc tries):** no menu row dated 01/02 after the match; the first stop is the row of 04/02; nothing can be saved between. The "yes" save and reload were therefore not tried. Not tried: an Esc in way 2 or in run A; an Esc on the advance screen. One pair, one match each: whether it holds for another league, day or kind of match is unknown.
- **Appearances (dump):** +1 per player who played, in both ways; coach mode added a substitute (12 against 11).
- **Pre-clash state used:** the master at 31/01 (renewal dialog answered by hand: Sì), row 01/02, `next stop predicted 2027-02-01 (match #620 comp 0x12)`; `sv.ps1 -Label q22_m_0201_before` copy `a6d519d0…`.
- **Tool fault at first live use (not a game fact):** `g.ps1` does not create `shots22\`; the empty folder was made by hand, no driver changed.

**9.11 Stage 20e: Roma + Wrexham, fifth session (Saturday 05/12/2026 12:52-14:15; plan U: the un-sack gate, T1 on the 20d Phase B lines, F3; spike tools only, NOT the product; labels as `stage-20e-report.md`: seen = on screen, dump = measured in a dump, inferred).** Nothing of Phase 3 and nothing of F-6, F-7, F-8 or Part 14-4 was seen on the game. One game start, no crash, no command refused; protected slots identical (`endcheck` exit 0). **Every result of 20e is `[forced title]` (Roma made Serie A champion in 20d A1; Wrexham made Championship champion, Burnley forced 24th); everything grown from an `unsack.ps1 -Write` is also `[forced: sacking undone]`**: T1 was walked on a master world the game would never produce; it supports Phase 4's mechanics, not "what a Roma kept by the game does". No `[forced place (1st at 30/12)]` result: E1 was not run. Cleared bits and rewritten tables: spike means, never the product's. Game facts are in §5 (rows from "Master's own season change, sacking undone" to "Championship champion kept again"); this is the index with the open points.
- **Gate (plan U), U-A (seen twice, G1 and B6):** the un-sacked master changes season; screens in §5. **T1 ran for the first time, only up to R's dry run:** 30/06 sync with different leagues held (seen once); R of `pqssn` = 36 (dump, dry run once); first stops master 02/07 and slave 10/07, the master's next stop 16/07, no common first stop (seen once each); **the `pqssn` write and md1 (B7) NOT run** (their condition cannot hold). No world went past 16/07/2027; no 2028 entry anywhere.
- **Promotions (N4):** same 20 Premier League clubs in both worlds (dump); the slave shows the English promotion screen, the master does not. **`pxsnap` (N5):** one region, 9 snaps (dump). **F3:** the sacked master's "no club" box, two Esc without effect, closed without a save (seen once).
- **Phase 4 notes (from the report; the plan is NOT changed):** a "common first stop" rule cannot assume both worlds stop on the same day (Task 17/18's assumption needs an amendment); R > 0 on this pair, Task 17 as written refuses it; at 30/06 only 3 of 21 season-window indices are true misses; the master's Wrexham squad at 01/07 keeps the three players the slave loses on 01/07 (inferred; the return step across the change must carry them).
- **Tool facts (seen):** `sv.ps1 -Sacked` on Roma rows (7 saves), `rl.ps1` from a sacked Roma row, `unsack.ps1` (two dry runs, two writes, guards read back), the exit-12 stop on an un-sacked and on a sacked 30/06 row, `-StopAfterNextSeason` (4 press lines, each two keys, exit 14), `-ContinueAfterChange` (3 continuations), `cyc_master`'s normal leg after the un-sack: all held. Brief defect: the unquoted `-EndLabel e_S_{date}` was read by PowerShell as a script block (label `e_S_`, world right); quote it before reuse. The harness moved three long foreground commands to the background after 180 s: no effect on the game.
- **Still owed (not tried on the game):** the `pqssn` write with R > 0 and md1; a common first stop (needs a design decision); T3; the return of B's players across the change and the undo of the master AI's moves (S-4 / S-5); E1; **a season change of the master with a coach kept by the game itself (ruling R97: owed before `SEASON_CHANGE` can be proposed to the owner)**. Offline reads still open: T1 step-4 comparisons (`pqtab predict` on the first-stop regions; members and calendars of the 01/07 and first-stop saves), the `0x4F` record day and `0x53` pairings from the `sealog` dumps, the "after repair" index count of B5.
- **Differences between reports (not settled):** the slave's first stop is 06/07 in 20d (slave alone, Premier League with West Ham up) and 10/07 in 20e (a different branch; 20e's report notes the 20d value); the third club promoted from the Premier League's Championship side differs too (West Ham in 20d, Middlesbrough in 20e): each branch draws its own play-off.
