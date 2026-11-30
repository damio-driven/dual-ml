# Sync core (pure functions over block dumps) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the part of the world sync that the exploration has already proven on the real game, as pure functions (blocks in, blocks out), tested without the game.

**Architecture:** A new package `dualml/sync/`. Every function takes whole Master League blocks as `bytes` and returns either values or a new whole block (`bytearray` of `blockmap.SIZE`). Nothing in this plan opens a process, sends a key or touches a save file: the existing whole-block writer (`dualml/blockwrite.py`) will write the returned block in a later plan. Correctness is pinned two ways: small synthetic blocks for rules, and "golden" tests that must reproduce, byte for byte, the blocks the spike tools wrote and the real game accepted.

**Tech Stack:** Python 3.13, standard library only, `unittest`.

**Spec:** `docs/superpowers/specs/2026-11-30-sincronizzazione-mondi-design.md` (what and why) and `docs/sync-reference.md` (formats, offsets, write sets: the binding source for every number). Executors read both. Where this plan says "§R x" it means section x of `docs/sync-reference.md`.

## Global Constraints

- Python 3.13, standard library only. Run tests from the `DualML` folder: `python -m unittest discover -s tests`. All pass (909 before this plan), output clean.
- **Never start the game, DualML, or any file in `tools\`.** No process access, no keys, no save files. Tests use in-memory blocks, temp folders, and the read-only golden dumps of Task 1.
- Do not modify existing product modules except `dualml/blockmap.py` where a task says so. Do not modify `tools\`, `docs\superpowers\specs\`, `docs\sync-reference.md`, `dumps\`, `save_backup\`, the spike folder.
- Every offset, size and formula comes from `docs/sync-reference.md` and lives in `dualml/sync/layout.py` under a name. No other module contains a numeric offset.
- Only values marked `proven` in the reference may drive a write. A `seen once` or `inferred` value may be read, never written from, unless the task names it.
- The live pointer `0x1877070`–`0x1877077` of the receiving block is never changed by any function: output bytes there = the receiving (live) block's bytes.
- Functions never mutate their inputs. A function that cannot do its job safely raises `sync.SyncError(message)` (English message; the window translates later). No partial result.
- Comments and docstrings in English. No user-facing text in this plan.
- Branch `sync-nucleo`, created from `esplorazione-sync`. One commit per task, message given in the task. No push.

## Review Focus

1. **A block the function was not built for** (main-menu template, user club not B, clubs A and B equal, different block sizes): must raise `SyncError`, never return a block. Test in Task 4 (`overlay` preconditions) and each recipe task.
2. **Master date earlier than slave date** in a transplant: `SyncError` (backward jump refused, §R 4.e). Test in Task 7.
3. **A club B match already played in the master with a different result** (the master's AI simulated it): the return must report it, not silently overwrite and not silently skip. Test in Task 8.
4. **Player slot whose id differs between the two worlds** (should never happen: §R 1.1 says ids keep their slots): copying a player record must check `id` equality and raise. Test in Task 4.
5. **Squad count above 40 or a squad entry pointing past the last player slot** after a copy (stage-3 "phantom slot" fault, §R 1.1): must raise. Test in Task 3.

---

## File structure

| File | Responsibility |
|---|---|
| `dualml/sync/__init__.py` | `SyncError`; nothing else |
| `dualml/sync/layout.py` | every constant, range and offset formula (§R 0, 1) |
| `dualml/sync/matches.py` | read matchday array and detail records; league of a club; next unplayed match |
| `dualml/sync/clubs.py` | squad list, squad parts, user markers, stat slots, table recomputation |
| `dualml/sync/overlay.py` | the shared transplant steps: user overlay, club B's players, per-day calendar, agenda fix, date |
| `dualml/sync/order.py` | membership list lookup; same-league `reorder` |
| `dualml/sync/transplant.py` | the recipes master → slave: births, loop (same date and jump) |
| `dualml/sync/returnb.py` | the recipe slave → master: club B's matches, table, players, cup placement |
| `dualml/sync/turns.py` | next-stop predictor; whose turn |
| `dualml/sync/standings.py` | outside region: locate table blocks; copy all blocks master → slave |
| `dualml/sync/verify.py` | expected vs unexpected differences after save + reload |
| `tests/golden.py` | loader of golden dumps, `skipUnless` helper |
| `tests/golden_data/MANIFEST.json` | list of golden cases (committed); the dumps themselves are git-ignored |
| `tests/test_sync_*.py` | one test module per source module |

---

### Task 1: Golden dumps

The spike left, for every proven write, the block before the write, the block after it, and the dump of the other world used as input (folders `dumps7`, `dumps8`, `dumps9`, `dumps6b`, `dumps4` under `.superpowers\spike\2026-11-29-esplorazione-sync\`, named in `stage-7-report.md`, `stage-8-report.md`, `stage-9-report.md`; format: zlib-compressed whole block, as read by `tools\lpsync.py`). This task turns them into test cases.

**Files:**
- Create: `tests/golden.py`, `tests/golden_data/MANIFEST.json`, `tests/test_golden.py`
- Modify: `.gitignore` (add `tests/golden_data/*.bin.z`)

**Interfaces:**
- Produces:
  - `golden.load(name: str) -> bytes` — decompressed block of `tests/golden_data/<name>.bin.z`, length `blockmap.SIZE`.
  - `golden.case(case_id: str) -> dict` — the manifest entry.
  - `golden.available(case_id: str) -> bool`; decorator `golden.needs(case_id)` = `unittest.skipUnless(available(case_id), ...)`.
  - Manifest entry: `{"id", "recipe", "source" (report section), "tool" (tool and sub-command that made the write), "master" (file name or null), "slave" (file name or null), "live_before", "written", "reloaded" (or null), "a" (club A token), "b" (club B token), "same_league" (bool), "sha256": {file: hash}}`.

- [ ] **Step 1:** Read the three reports and the tools' `--pre` / output conventions; list every write for which input dumps, pre-write dump and written dump all exist. Required cases (find the files; if one is missing, record the case in the manifest with `"missing": [..]` and say so in the report):
  - `birth_slave_diff` (stage 7 §1, pair B), `birth_master_diff` (stage 7 §1), `birth_slave_brentford` (stage 7 §3);
  - `birth_slave_same` and `birth_master_same` (stage 9 §1);
  - `loop_same_date_diff_r3` (stage 7 §2 round 3), `loop_same_date_same` (stage 9 §2, one round);
  - `loop_jump_keep_b` (stage 9 §4, 3 days), `loop_jump_clash` (stage 9 §3, 12 days);
  - `return_league_diff_r3` (stage 7 §2 round 3 into the master), `return_league_same` (stage 9 §2), `return_cup_with_cupfix` (stage 9 §2);
  - `stops_6a` and `stops_6b`: not dumps of a write but the ordered list of dump files of one career with their dates (for Task 9); store the list in the manifest, copy no file for these two (they are read in place from the spike folder: record the folder path).
- [ ] **Step 2:** Copy the needed dumps into `tests/golden_data/` (do not move or change the originals). Write `MANIFEST.json` with sha256 of each.
- [ ] **Step 3:** Write `tests/golden.py` and `tests/test_golden.py`: every available case's files load, have length `SIZE`, match their sha256, and `blockmap.is_consistent` is true; `blockmap.user_club_token` of `live_before` is `a` for a master-side case and `b` for a slave-side case.
- [ ] **Step 4:** Run `python -m unittest tests.test_golden -v`. Expected: PASS, no skips for the 12 dump cases unless listed as missing.
- [ ] **Step 5:** Commit: `test: golden dumps of the proven sync writes`.

---

### Task 2: Layout and match readers

**Files:**
- Create: `dualml/sync/__init__.py`, `dualml/sync/layout.py`, `dualml/sync/matches.py`, `tests/test_sync_matches.py`, `tests/syncfake.py`

**Interfaces:**
- Produces in `dualml/sync/__init__.py`: `class SyncError(Exception)`.
- Produces in `layout.py` (values from §R 0, 1.1, 1.3, 1.5, 1.6, 1.9.1, 1.9.2, 2.3): `PLAYERS_OFF, PLAYER_STRIDE, PLAYER_COUNT`, `CLUBS_OFF, CLUB_STRIDE, CLUB_COUNT`, `DETAIL_OFF, DETAIL_STRIDE, DETAIL_SCAN_COUNT`, `MATCHDAY_OFF, MATCHDAY_STRIDE, MATCHDAY_END`, `SHEET_OFF, SHEET_STRIDE`, `TAIL = (start, end)`, `FORMATION = (start, end)`, `POINTER = (start, end)`, `DATE_UNIT = (start, end)`, `DAYCAL_OFF, DAYCAL_ENTRY, DAYCAL_COUNT, DAYCAL_EMPTY: bytes`, `player_off(slot: int) -> int`, `club_off(token: int) -> int`, `detail_off(number: int) -> int`, `sheet_off(token: int) -> int`.
- Produces in `matches.py`:
  - `@dataclass(frozen=True) Fixture(comp: int, matchday_off: int, position: int, number: int, home: int, away: int)`
  - `@dataclass(frozen=True) Matchday(off: int, comp: int, round: int, fixtures: tuple[Fixture, ...])`
  - `@dataclass(frozen=True) Detail(number: int, comp: int, round: int, date: datetime.date | None, home: int, away: int, played: bool, flags: int, home_goals: int, away_goals: int, off: int)`
  - `matchdays(block: bytes) -> list[Matchday]` — walks to `MATCHDAY_END`, skips free slots (§R 1.5: must not stop at the first free slot).
  - `league_matchdays(block: bytes, comp: int) -> list[Matchday]`
  - `detail(block: bytes, number: int) -> Detail | None` — `None` unless `u32 +0 == number`.
  - `details(block: bytes) -> Iterator[Detail]` — all valid numbers below `DETAIL_SCAN_COUNT`.
  - `club_details(block: bytes, club: int) -> list[Detail]` sorted by `(date, number)`.
  - `next_unplayed(block: bytes, club: int) -> Detail | None` (§R 5).
  - `league_of(block: bytes, club: int) -> int | None` — competition with ≥ 30 array records of the club (§R 5).
- Produces in `tests/syncfake.py` (test helper, used by later tasks): `blank_block() -> bytearray` (zeroed `SIZE`, valid head, date 01/08/2026), `put_club(block, token, name)`, `put_player(block, slot, player_id, club)`, `put_matchday(block, off, comp, round, pairs: list[tuple[int, int, int]])` (number, home, away), `put_detail(block, number, comp, round, date, home, away, played=False, goals=(0, 0))`, `set_user(block, token)`, `set_date(block, date)`.

- [ ] **Step 1: failing tests** (`tests/test_sync_matches.py`), on `syncfake` blocks:
  - `test_matchdays_skip_free_slots`: two matchdays of comp `0x12` with one free slot (header `0xFFFF`) between → both returned.
  - `test_detail_requires_own_number`: a detail whose `+0` is not its number → `None`.
  - `test_next_unplayed_takes_earliest_by_date_then_number`: three details of club X (played 22/08; unplayed 29/08 #391; unplayed 29/08 #385) → #385.
  - `test_next_unplayed_looks_at_every_competition`: league match 19/09, cup match 12/09 numbered 5473 → the cup match.
  - `test_league_of_needs_30_records`: club with 38 records in `0x12` and 2 in `0x59` → `0x12`; club with 5 records only → `None`.
  - Golden (`@golden.needs("birth_slave_diff")`): on the master dump, `league_of(A) == 0x12`, `league_of(B) == 0x52`, `len(league_matchdays(0x12)) == 38`, each with 10 fixtures; `next_unplayed(A).date == date(2026, 8, 22)`.
- [ ] **Step 2:** run, expect failures (module missing).
- [ ] **Step 3:** implement `layout.py`, `matches.py`, `syncfake.py` from §R 1.5, 1.6, 2.3.
- [ ] **Step 4:** run `python -m unittest tests.test_sync_matches -v`: PASS.
- [ ] **Step 5:** Commit: `feat: sync layout and match readers`.

---

### Task 3: Club readers and table recomputation

**Files:**
- Create: `dualml/sync/clubs.py`, `tests/test_sync_clubs.py`
- Modify: `dualml/sync/layout.py` (club sub-ranges of §R 1.3, stat slot of §R 2.2), `tests/syncfake.py` (`put_squad(block, token, entries: list[tuple[int, int]])`)

**Interfaces:**
- Produces in `layout.py`: `SQUAD_LIST_REL, SQUAD_MAX = 40, SQUAD_COUNT_REL`, `SQUAD_PARTS_REL: tuple[tuple[int, int], ...]` (the three relative ranges of the "copy unit"), `USER_MARKERS_REL: tuple[tuple[int, int], ...]`, `STAT_SLOTS_REL = (0x2EC, 0x300, 0x314)`, `STAT_SLOT_SIZE`.
- Produces in `clubs.py`:
  - `squad(block: bytes, club: int) -> list[tuple[int, int]]` — `(slot, id)` for the first `count` entries.
  - `check_squad(block: bytes, club: int) -> None` — raises `SyncError` if count > 40, an entry within count is free, a slot ≥ `PLAYER_COUNT`, or the player record at that slot has another id.
  - `club_player_slots(block_a: bytes, block_b: bytes, club: int) -> list[int]` — slots whose club field (`+0xFC`) is `club` in either block (§R 4.a step 6).
  - `@dataclass(frozen=True) Stat(comp: int, points: int, played: int, won: int, drawn: int, lost: int, away_wins: int, goals_for: int, goals_against: int, away_goals_for: int)`
  - `stat_slot_off(block: bytes, club: int, comp: int) -> int | None`
  - `read_stat(block: bytes, club: int, comp: int) -> Stat | None`
  - `computed_table(block: bytes, comp: int) -> dict[int, Stat]` — from played detail records (§R 2.2 rule).
  - `apply_table(block: bytearray, comp: int) -> None` — writes `computed_table` into every member's slot for `comp`; this is the one function in this task that mutates, and only the `bytearray` it is given.

- [ ] **Step 1: failing tests:**
  - `test_squad_reads_only_count_entries`.
  - `test_check_squad_rejects_count_41`, `test_check_squad_rejects_slot_past_last_player`, `test_check_squad_rejects_wrong_id` (Review Focus 5).
  - `test_computed_table_win_draw_away`: home win 2-1, a draw 0-0, an away win 0-3 → points, away wins and away goals as §R 2.2.
  - `test_apply_table_writes_only_matching_slot`: a club with league slot `0x12` and cup slot `0x59` → after `apply_table(block, 0x12)` the cup slot bytes are unchanged.
  - Golden (`@golden.needs("return_league_diff_r3")`): on the `written` master block, for every member of `0x52` and of `0x12`, `read_stat == computed_table[...]` (the reference says stored = computed in every dump).
- [ ] **Step 2–4:** run (fail), implement from §R 1.3, 2.2, run (pass).
- [ ] **Step 5:** Commit: `feat: sync club readers and table recomputation`.

---

### Task 4: Shared transplant steps

**Files:**
- Create: `dualml/sync/overlay.py`, `tests/test_sync_overlay.py`
- Modify: `dualml/sync/layout.py` (agenda constants of §R 1.9.4 if not present)

**Interfaces:**
- Consumes: `layout`, `matches.club_details`, `clubs.club_player_slots`, `clubs.check_squad`.
- Produces:
  - `check_pair(master: bytes, slave: bytes, a: int, b: int) -> None` — raises `SyncError` unless: both length `SIZE` and `blockmap.is_consistent`; `user_club_token(master) == a`; `user_club_token(slave) == b`; `a != b`; both tokens are clubs in both blocks.
  - `start_from_master(master: bytes, slave: bytes, a: int, b: int) -> bytearray` — §R 4.a steps 1–3: master's block; from the slave: `TAIL`, `FORMATION`, `POINTER`, user markers of A and B. Calls `check_pair`.
  - `keep_club_players(out: bytearray, source: bytes, other: bytes, club: int) -> list[int]` — for each slot of `club_player_slots(source, other, club)`: require equal player id in `out` and `source` (else `SyncError`), copy the whole record from `source`; copy the squad parts of `club` from `source`; `check_squad(out, club)`. Returns the slots.
  - `copy_date(out: bytearray, master: bytes) -> None` — `DATE_UNIT` from the master.
  - `rebuild_daycal(out: bytearray, club: int) -> int` — §R 4.e loop rule, exactly as written there (three numbered steps); returns the number of entries changed.
  - `fix_agenda(out: bytearray, club: int) -> int` — §R 4.c step 6; returns entries changed.

- [ ] **Step 1: failing tests** (synthetic unless marked):
  - `test_check_pair_rejects_template_block`, `..._swapped_roles`, `..._same_club`, `..._short_block` (Review Focus 1).
  - `test_start_from_master_keeps_tail_formation_pointer_markers`: master filled with `0x11`, slave with `0x22` in those ranges → output has `0x22` exactly in `TAIL`, `FORMATION`, markers of A and B; `0x11` in a player record and in `DATE_UNIT`'s first 4 bytes (`0x1642A2C`–`0x1642A2F`, which lie before the tail: §R 1.9.1).
  - `test_pointer_is_the_slaves`.
  - `test_keep_club_players_rejects_id_mismatch` (Review Focus 4).
  - `test_keep_club_players_copies_players_of_either_world`: a player at B in the source only, another at B in the other block only → both slots copied from the source.
  - `test_rebuild_daycal_keeps_undrawn_placeholders`, `test_rebuild_daycal_later_date_wins_same_index`, `test_rebuild_daycal_empty_entry_bytes`.
  - Golden (`@golden.needs("birth_slave_diff")`): `rebuild_daycal` on the `written` slave block changes 0 entries (already rebuilt), and on a copy whose day-calendar is replaced by the `live_before` one it changes exactly 1 entry (stage 7 §1) and the result equals `written` in the day-calendar range.
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: shared transplant steps`.

---

### Task 5: Births, different leagues

**Files:**
- Create: `dualml/sync/order.py`, `dualml/sync/transplant.py`, `tests/test_sync_birth.py`

**Interfaces:**
- Consumes: Task 2–4.
- Produces in `order.py`:
  - `members(block: bytes, comp: int) -> set[int]` — clubs in the league's matchday records.
  - `list_off(block: bytes, comp: int) -> int` — §R 1.4 "how to locate"; `SyncError` unless exactly one hit.
  - `league_ranges(block: bytes, comp: int) -> tuple[tuple[int, int], tuple[int, int]]` — (matchday array range, detail record range) per §R 4.a step 4.
- Produces in `transplant.py`:
  - `birth_slave(master: bytes, slave: bytes, a: int, b: int) -> bytearray` — dispatches on `league_of(master, a) == league_of(slave, b)`; different leagues: §R 4.a steps 1–7. (Same league: Task 6; until then raises `SyncError("same league")`.)
  - `birth_master(master: bytes, slave: bytes, a: int, b: int) -> bytearray` — §R 4.b: master block with, from the slave, L's array + detail ranges, L's list, B's players and squad parts. Requires the ranges and the list at the same offsets in both blocks, else `SyncError`. Pointer = master's.
  - Both require equal dates in the two blocks, else `SyncError`.

- [ ] **Step 1: failing tests:**
  - `test_birth_requires_same_date`.
  - `test_birth_master_rejects_moved_league_ranges` (synthetic: league array at another offset in the slave).
  - Golden `birth_slave_diff`: `birth_slave(master, live_before, a, b) == written` over the whole block.
  - Golden `birth_slave_brentford`: same.
  - Golden `birth_master_diff`: `birth_master(live_before, slave, a, b) == written`.
  - Golden: `diff(birth_slave(...), birth_master(...))` lies only inside `TAIL`, `FORMATION`, the user markers of A and B (the "user overlay only" claim of stage 7 §1). Write a small test helper `diff_ranges(x, y) -> list[tuple[int, int]]` in `tests/syncfake.py`.
  - If a golden comparison differs, do not adjust the expectation: report the differing ranges with their region names (BLOCKED or DONE_WITH_CONCERNS), since either the reference or the manifest is wrong.
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: birth of a pair in different leagues`.

---

### Task 6: Same league

**Files:**
- Modify: `dualml/sync/order.py`, `dualml/sync/transplant.py`
- Create: `tests/test_sync_same_league.py`

**Interfaces:**
- Produces in `order.py`: `reorder(block: bytes, comp: int, club: int) -> bytearray` — §R 4.c (`slsync.py:reorder` numbering: array bytes `+0x00`–`+0x07`, detail bytes `+0x07`–`+0x253`).
- Changes: `transplant.birth_slave` same-league branch = §R 4.c slave steps 1–6; `transplant.birth_master` same-league branch = B's players and squad parts only.

- [ ] **Step 1: failing tests:**
  - `test_reorder_puts_club_first_in_every_matchday` (synthetic, 3 matchdays, 4 fixtures each).
  - `test_reorder_twice_is_identity`.
  - `test_reorder_keeps_numbers_at_positions`: after reorder, the fixture at position 0 has the number that position 0 had; the detail record with that number now holds the club's pairing and its date.
  - `test_reorder_leaves_clash_day_alone`: a matchday where the club's fixture is already at position 0 → bytes unchanged.
  - Golden `birth_slave_same`: equals `written`. Golden `birth_master_same`: equals `written`.
  - Golden: `reorder(reorder(M, L, b), L, a)`'s league ranges equal M's (master order restored: §R 4.f step 1).
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: same-league calendar order and births`.

---

### Task 7: Loop transplant (same date and date jump)

**Files:**
- Modify: `dualml/sync/transplant.py`
- Create: `tests/test_sync_loop.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) LoopResult(block: bytearray, days_jumped: int, kept_b_matches: tuple[int, ...], daycal_changed: int, agenda_changed: int, recomputed: tuple[int, ...])`
  - `loop_slave(master: bytes, slave: bytes, a: int, b: int, keep_b_players: bool = False) -> LoopResult` — §R 4.d steps 1–8 (step 5 `TIMESTATE` and step 9 outside region are not in this function); with `master date > slave date` it is §R 4.e; `keep_b_players=True` adds the `--keep-b` step. `master date < slave date` → `SyncError` (Review Focus 2).
  - Step 6 detail (`b_match_copy`): result part = flag bit `0x40` of `+0x07` and bytes `+0x1C`–`+0x253`; B's match is matched by number in different leagues and by (matchday, home, away) through `reorder` in the same league.

- [ ] **Step 1: failing tests:**
  - `test_loop_refuses_backward_jump`.
  - `test_loop_same_date_takes_master_world_keeps_user_overlay` (synthetic).
  - `test_loop_keeps_b_match_played_only_in_slave` (synthetic: B's match played in the slave, unplayed in the master → result part from the slave, stat slots of that competition recomputed, `kept_b_matches == (number,)`).
  - `test_loop_keep_b_players_only_when_asked`.
  - Golden `loop_same_date_diff_r3`, `loop_same_date_same`: `.block == written`.
  - Golden `loop_jump_keep_b` (with `keep_b_players=True`), `loop_jump_clash` (False): `.block == written`; `days_jumped == 3` and `12`.
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: loop transplant master to slave`.

---

### Task 8: Return of club B into the master

**Files:**
- Create: `dualml/sync/returnb.py`, `tests/test_sync_returnb.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) Overwritten(number: int, master_score: tuple[int, int], slave_score: tuple[int, int])`
  - `@dataclass(frozen=True) ReturnResult(block: bytearray, matches: tuple[int, ...], overwritten: tuple[Overwritten, ...], recomputed: tuple[int, ...], players_copied: bool, cup_placements: int)`
  - `return_b(master: bytes, slave: bytes, a: int, b: int) -> ReturnResult` — §R 4.f steps 1–4 and 6. Players and squad parts (step 4) are copied only when the two dates are equal; otherwise `players_copied=False`. A B match that the master already holds as played with a different result part is overwritten with the slave's and listed in `overwritten` (Review Focus 3); with an identical result part it is left and not listed in `matches`. Same league: step 1's abort condition raises `SyncError`. Step 6 (`cupfix`) is marked `seen once` in the reference: it is in scope here by this task's decision, exactly as §R 4.f step 6 states it, and only fills sides that are `0xFFFFFFFF` in the master.
  - Pointer = master's.

- [ ] **Step 1: failing tests:**
  - `test_return_writes_result_part_and_played_flag`, `test_return_recomputes_league_slots`.
  - `test_return_reports_master_ai_result` (Review Focus 3): master has the match played 1-0, slave 0-2 → block holds 0-2, `overwritten == (Overwritten(n, (1, 0), (0, 2)),)`.
  - `test_return_skips_identical_match`.
  - `test_return_players_only_at_same_date`.
  - `test_cup_placement_only_fills_empty_sides`.
  - `test_return_same_league_aborts_on_pairing_mismatch`.
  - Golden `return_league_diff_r3`, `return_league_same`, `return_cup_with_cupfix`: `.block == written` (for the cup case: written = the block after `clubb` and `cupfix`).
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: return of club B into the master`.

---

### Task 9: Turns

Independent of Tasks 3–8 (needs Task 2 only).

**Files:**
- Create: `dualml/sync/turns.py`, `tests/test_sync_turns.py`
- Modify: `dualml/sync/layout.py` (agenda list of §R 1.9.4)

**Interfaces:**
- Produces:
  - `next_stop(block: bytes) -> datetime.date` — §R 5 "Next stop of Avanti (predictor)": sources (m), (a), (f); never the per-day calendar.
  - `@dataclass(frozen=True) Turn(world: str, reason: str, b_match: datetime.date | None, master_stop: datetime.date)` — `world` is `"master"` or `"slave"`; `reason` one of `"b_match_first"`, `"master_catches_up"`, `"clash"`.
  - `whose_turn(master: bytes, slave: bytes, a: int, b: int) -> Turn` — design §5.3: slave when B's next unplayed match (read in the slave) is on or before the master's `next_stop`; master otherwise; when B's next unplayed match is against A → master, reason `"clash"`.
  - `master_may_advance(master: bytes, slave: bytes, a: int, b: int) -> bool` — False when `next_stop(master)` is later than the date of B's next unplayed match not yet played in the master's block (design §5.4, first bullet). The predictor errs early, so a True is safe.

- [ ] **Step 1: failing tests:**
  - `test_next_stop_earliest_of_match_agenda_fixed_dates` (synthetic).
  - `test_next_stop_ignores_day_calendar_placeholders`.
  - `test_turn_slave_when_b_plays_first`, `test_turn_slave_on_same_day`, `test_turn_master_otherwise`, `test_turn_clash_goes_to_master`.
  - `test_master_may_not_pass_unreturned_b_match`.
  - Golden `stops_6a` and `stops_6b` (read in place; skip if the folder is absent): over every consecutive pair of dumps with different dates, `next_stop(earlier) <= date(later)`; count exact hits; assert **0 late** and at least 74 exact of 87 (6a) and 43 of 44 (6b), the offline analysis's scores.
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: next-stop predictor and turn rule`.

---

### Task 10: Outside-region tables (pure part)

Independent of Tasks 3–9.

**Files:**
- Create: `dualml/sync/standings.py`, `tests/test_sync_standings.py`

**Interfaces:**
- Produces (layout constants of §R 3 live in `layout.py`: `REGION_SIZE, REGION_MAGIC_OFF, REGION_MAGIC, TABLE_BLOCK_OFF, TABLE_BLOCK_STRIDE, TABLE_ROWS_REL, PREV_ROWS_REL, SCORERS_REL, ASSISTS_REL`):
  - `is_region(region: bytes) -> bool` — size and magic of §R 3.
  - `@dataclass(frozen=True) TableBlock(index: int, off: int, comp: int, year: int)`
  - `table_blocks(region: bytes) -> list[TableBlock]` — blocks with a non-empty header.
  - `block_for(region: bytes, comp: int, date: datetime.date) -> TableBlock | None` — §R 3 rule (season year; if two, the higher index).
  - `copy_tables(master_region: bytes, slave_region: bytes) -> bytearray` — slave's region with every table block that exists in the master's region (same index, same `(comp, year)` header in both, or empty in the slave) replaced byte for byte by the master's. A block whose header differs between the two regions (different competition or year at that index) is left untouched and reported: return type is `tuple[bytearray, list[TableBlock]]` (region, skipped blocks). Everything outside the table blocks is the slave's.
- This function's write has **not** been run on the real game (reference: "inferred, not run"): it is built and tested here, and its first real-game run belongs to the integration plan. Say so in the module docstring.

- [ ] **Step 1: failing tests** on synthetic regions (`bytearray(REGION_SIZE)` with magic and a few hand-built blocks): `test_is_region`, `test_table_blocks_lists_headers`, `test_block_for_uses_season_year` (date 15/03/2027 → year 2026), `test_block_for_prefers_higher_index`, `test_copy_tables_replaces_matching_blocks_only`, `test_copy_tables_reports_header_mismatch`, `test_copy_tables_keeps_directory_and_rest`.
  - Golden, only if the full region snapshot named in `offline-1-report.md` (`stage5\rs_open.pkz`) can be read with the loader in `tools\of*.py` (read the tool to learn the format; do not import from `tools\`): `block_for(region, 0x12, date(2026, 8, 31)).off == 0x4660 + 1 * 0x187C` and the known offsets of §R 3 "Known offsets" fall at `TABLE_ROWS_REL`, `SCORERS_REL`, `ASSISTS_REL` of their blocks.
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: outside-region table blocks (pure part)`.

---

### Task 11: Verification after reload

Needs Task 2 (layout) only.

**Files:**
- Create: `dualml/sync/verify.py`, `tests/test_sync_verify.py`

**Interfaces:**
- Produces:
  - `unexpected_after_reload(written: bytes, reloaded: bytes) -> list[tuple[int, int]]` — differing ranges that are not expected per §R 6: the live pointer; byte `+0x113` of any player record; at most one team-sheet entry's squad-index list area (`sheet_off(t) + 0x220` … entry end) per reload. Anything else is returned.
  - `outside_overlay(master: bytes, slave: bytes, a: int, b: int, same_league_comp: int | None = None) -> list[tuple[int, int]]` — differing ranges between the two worlds that are not user overlay: not in `TAIL`, `FORMATION`, user markers of A and B, the pointer; with `same_league_comp`, the comparison is made on `order.reorder(slave, comp, a)` and that league's membership list is also allowed to differ.

- [ ] **Step 1: failing tests:** `test_pointer_and_0x113_are_expected`, `test_one_team_sheet_list_is_expected_two_are_not`, `test_any_other_byte_is_unexpected`, `test_outside_overlay_empty_for_overlay_only_diff`, `test_outside_overlay_reports_player_record`.
  - Golden, for every case with a `reloaded` file: `unexpected_after_reload(written, reloaded) == []`.
  - Golden `loop_same_date_diff_r3` and `loop_same_date_same`: `outside_overlay(master, written, ...) == []` (for the same-league case with `same_league_comp`).
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: verification of a written and reloaded world`.

---

## Order and parallel work

- Task 1, then Task 2.
- After Task 2: Tasks 3 → 4 → 5 → 6 → 7 → 8 in sequence (they share `layout.py`, `overlay.py`, `transplant.py`).
- Tasks 9, 10, 11 touch only their own module plus appended constants in `layout.py`; each may run in its own git worktree in parallel with the 3–8 chain and be merged after it (resolve `layout.py` by keeping both sides' constants).

## Not in this plan (later plans, after the open real-game probes of the spec's §8)

Writing to the game and the outside region; integration in the automatic switch and the window; pair registration; season change; deals between the two clubs; training re-credit; club B's friendlies; undo of AI moves on club B; matches really played, penalties, European tables; versions of the pair and restore.
