# Sync integration (writing into the game, hook into the switch and the window, birth of the pair) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make DualML write the blocks of the sync core into the running game safely, decide at every switch whose turn it is and run the right recipe in the right order, and make two day-zero careers one world.

**Architecture:** Three layers. (1) Pure decisions over whole blocks, in `dualml/sync/`: which recipe a loaded world needs now (`steps`), how every report channel of the core is classified (`gate`), whose turn it is under the product's safety rules (`giro`), whether a pair may be born (`birthcheck`). (2) One gate to the game's memory, `dualml/syncwrite.py`: preconditions, safety copies, write of the differing ranges only, read-back; it is the only new importer of `dualml/blockwrite.py`. (3) The window: a controller without tkinter (`dualml/appsync.py`) builds what the advisor shows and runs a chain of stages per click (`write` → `reload` → `verify` → `switch` → …) on top of the existing automatic switch, which gains a "save and reload the same world" run. A small command line (`dualml/syncstep.py`) runs one step through the same gate: it is the instrument of the real-game acceptance.

**Tech Stack:** Python 3.13, standard library only (tkinter/ttk, ctypes), `unittest`.

**Spec:** `docs/superpowers/specs/2026-11-30-sincronizzazione-mondi-design.md` (what and why; "design §x" below) and `docs/sync-reference.md` (formats, recipes, reading rules, expected differences: the binding source for every number; "§R x" below). Also read: `.worktrees/sync-nucleo/.superpowers/sdd/2026-12-01-sync-nucleo/final-review.md` ("Notes for the integration plan": "note N" below) and `progress.md` there (rulings "R n"); `.superpowers/spike/2026-11-29-esplorazione-sync/stage-10-report.md`; `docs/re-notes.md` sections "Automazione dei tasti", "Segnale del menu".

## Decisions for the user to confirm

Scelte fatte da chi ha scritto il piano dove progetto e riferimento non decidono. Ognuna si può cambiare prima di cominciare.

1. **Giorno zero.** La coppia nasce solo se: stessa data nei due mondi, nessuna partita giocata in nessuno dei due, data precedente alla prima partita in calendario. (Misurato su sei salvataggi al giorno zero: 0 partite giocate, data 01/08, prima partita 02/08.)
2. **Dopo ogni scrittura si salva, si ricarica e si controlla subito**, come chiede il progetto (§5.4). Costa uno-due minuti per scrittura; un giro completo può averne tre (ritorno nella master all'arrivo, rosa del club B prima di ripartire, trapianto nella slave).
3. **Con la coppia nata ogni passaggio salva sempre prima di uscire.** La casella «Salva sempre prima di uscire» resta ma non conta più per la coppia nata.
4. **Turni.** Vale la regola del progetto (§5.3), più tre freni: la master non arriva mai a una fermata nel giorno di una partita del club B non ancora ricevuta; la slave, dopo una partita di coppa, avanza di una fermata prima di passare; lo scontro diretto si gioca solo dopo aver portato la rosa del club B nella master a quella data (può servire una visita in più alla slave, senza giocare). **Conseguenza da sapere:** quando il club B non ha partite vicine la master avanza da sola e la slave riceve il mondo con un salto, in estate anche di settimane, senza giorni di mercato per il club B. L'alternativa ("a parità di data avanza prima la slave", meno salti) è una riga nel Task 6: dimmi se la preferisci.
5. **Salti di data vietati** attraverso 31/12→01/01, 31/01→01/02 e 31/08→01/09: quei giorni la slave li passa da sola. Al 30/06 il giro si ferma: il cambio stagione non è in questo piano.
6. **Salto di data e giocatori del club B.** Dopo un salto valgono i giocatori del club B com'erano nella slave (si perdono recupero e forma dei giorni saltati); solo se la master aveva già ricevuto quella stessa rosa (caso dello scontro diretto) valgono quelli della master, con le presenze della partita.
7. **Trattative aperte (decisione n. 7).** DualML non può contarle: non stanno nel blocco. A ogni salto di data chiede una volta, prima di cominciare: «… una trattativa aperta nella slave che scade in quei giorni può andare persa. Passo lo stesso?». Senza salto nessuna domanda (provato: non si perde niente).
8. **Amichevoli del club B.** In questo piano non si conservano: prima di un trapianto che ne farebbe perdere una, DualML lo chiede.
9. **Passaggio del turno di coppa.** DualML lo scrive nella master solo per le coppe nazionali, dove è stato provato. In Supercoppa e nelle coppe europee a eliminazione il giro si ferma con un messaggio.
10. **Affari del club B con altri club e cessioni/acquisti della IA sul club B**: il giro si ferma (non sono in questo piano). Rinnovi e liste della IA sul club B nella master vengono sovrascritti dalla slave, con una riga nel Registro.
11. **Classifiche a schermo nella slave**: dopo un trapianto possono restare indietro fino alla giornata successiva (la zona fuori dal blocco non si scrive in questo piano).
12. **La finestra ora scrive nel gioco**, attraverso un solo modulo (`syncwrite`). La regola della fase 2c "la finestra non importa `blockwrite`" cambia in "la finestra non nomina `blockwrite`: passa da `syncwrite`".
13. **In caso di fermo nessuna riparazione automatica**: DualML dice cosa è successo e quale copia di sicurezza ripristinare con il pulsante «Ripristina» che c'è già (a gioco chiuso). Le "versioni della coppia" restano per un piano successivo.
14. **Strumento a riga di comando `python -m dualml.syncstep`**: esegue un solo passo con le stesse protezioni; serve alle prove sul gioco vero e a chi costruisce.

## Global Constraints

- Python 3.13, standard library only. Tests from the `DualML` folder: `python -m unittest discover -s tests`. All pass at every commit (1133 before this plan), output clean. Golden data missing = failure (R26), never `DUALML_GOLDEN=optional` in a task report.
- **No task starts the game, DualML's window on the real game, or any file in `tools\`.** Tests use in-memory blocks (`tests/syncfake.py`), golden dumps (`tests/golden.py`), fakes of the game (`tests/test_restoredump.py:FakeGame` style), temp folders. Real-game checks are the last section, run by the controller.
- Branch `sync-integrazione`. One commit per task, message given in the task. No push.
- Comments, docstrings, commit messages in English. User-facing text in Italian, plain, in the style of the existing window; every Italian string of this plan lives in `dualml/synctext.py` (or in the module that already owns its neighbours: `advisor.py`, `app.py`), nowhere in `dualml/sync/`.
- Offsets, sizes, competition codes: only in `dualml/sync/layout.py`, each with the reference's confidence in a comment. Only `proven` values drive a write; a `seen once` / `inferred` value may be read, never written from.
- Pure stays pure: nothing in `dualml/sync/` opens a process, a file or a window. Functions never mutate inputs; what cannot be done safely raises `sync.SyncError`.
- Design §7, verbatim, binding for every write:
  - "Prima di ogni scrittura: copia dell'intero blocco su file e versione della coppia." Here: `predump.PreDumpStore.save` (block) and `backups.BackupStore.create` (the two save files) — the existing mechanisms, no second one.
  - "Ogni scrittura verifica il valore atteso prima di scrivere e rilegge dopo."
  - "Scritture solo con il menu della Master League pronto (segnale del menu della fase 2c)." `MenuState.ready is True`; unknown (`None`) refuses.
  - "Se una verifica fallisce: nessun altro passo, messaggio in chiaro, proposta di ripristino. Mai un tentativo di riparazione automatica."
- §R 4 general rules: whole block saved before the write; only differing ranges written; read back; the live pointer `0x1877070`–`0x1877077` never written; save + reload after a write; after reload block = written block except §R 6 bytes (pointer, player `+0x113`, at most one team-sheet list).
- Fail closed. Any `SyncError`, any channel not classified "normal" in the table of Task 4, any unexpected difference after reload, any menu state that is not ready, a live block that differs from the block the recipe ran on: no write, nothing half-done, an Italian message, the pair left as it was.
- The core's flags `accept_ai_played` and `allow_deadline_jump` are never passed by product code. `standings.copy_tables` is never called (R30). `TIMESTATE` is never written.
- User's decisions, design §9 (binding): 1 "B: la master è il mondo, la slave lo riceve"; 4 "Coppia legata ai due club"; 7 "Trattative aperte al passaggio: avviso, decide l'utente"; 8, 9, 2, 3, 5, 6 belong to later plans (see "Not in this plan"). Design §2: "Ogni scrittura in memoria è preceduta dalla copia dell'intero blocco e dei file di salvataggio"; "Scritture su strutture non provate sul gioco vero": to avoid.
- Do not modify `tools\`, `docs\superpowers\specs\`, `docs\sync-reference.md`, `dumps\`, `save_backup\`, the spike folder, the user's `dualml.json`, `stato.json`, `backups\`, `predump\`, `snapshots\`.

## Review Focus

1. **The game changes between the recipe's dump and the write** (reload, an "avanti", a submenu opened, another world loaded): zero bytes written, message, pair unchanged. Tests in Task 2.
2. **DualML or the game dies between a write and its reload check**: at the next start the pending write is verified, redone or reported, never assumed good. Tests in Task 5 (`pending_state`) and Task 12.
3. **The photograph of the other world is missing or older than its save file** (saved with DualML closed, a restored copy): no turn from dates, no recipe; a plain request to load and save that slot. Tests in Task 11.
4. **The user plays in the wrong world against the advice** (master past a club-B match; the clash played in the slave; A's match on the day of an unreturned B match): detected at the next reading, loop stopped, restore proposed, no write. Tests in Tasks 4 and 6.
5. **A write that fails halfway** (`WriteProcessMemory` fails at range k) or a safety copy that cannot be made (backup drive away, `predump\` not writable): no save key is ever sent after it; the user is told to leave without saving. Tests in Tasks 2 and 9.

---

## File structure

| File | Responsibility |
|---|---|
| `dualml/blockmap.py` | + public `date_at` |
| `dualml/sync/layout.py` | + player byte classes, national cup codes, friendly code, period days |
| `dualml/sync/{matches,order,overlay,bmatches,returnb,verify,turns}.py` | leftovers of the core review (Task 1) |
| `dualml/sync/gate.py` (new) | every report channel → note / ask / stop; pre-checks |
| `dualml/sync/steps.py` (new) | the write a loaded world needs now: `master_step`, `slave_step`; `pending_state` |
| `dualml/sync/giro.py` (new) | product turn rule: `next_move` |
| `dualml/sync/birthcheck.py` (new) | refusals of a birth; born-pair check |
| `dualml/blockwrite.py` | + `write_ranges` |
| `dualml/monitor.py` | + `loaded_base`, `pid` |
| `dualml/syncwrite.py` (new) | the safe write: the only gate from sync to the game's memory |
| `dualml/pair.py` (new) | pair state on disk (`coppia.json`), store of the written block awaiting verification (`sync\`) |
| `dualml/synctext.py` (new) | every Italian string of the sync |
| `dualml/autoswitch.py` | + reload run (save and reload the same world) |
| `dualml/syncchain.py` (new) | pure list of stages for one click and its bookkeeping |
| `dualml/syncstep.py` (new) | command line: one step, verification, photograph |
| `dualml/advisor.py` | + `SyncView`, kinds `SYNC`, `BLOCKED` |
| `dualml/appsync.py` (new) | `SyncController`: view for the advisor, preflight, write / verify / settle stages (no tkinter) |
| `dualml/app.py` | wiring: chain run, questions, button «Fai nascere la coppia», texts |
| `tests/test_sync_{gate,steps,giro,birthcheck}.py`, `tests/test_{syncwrite,pair,synctext,syncchain,syncstep,appsync}.py` (new) | one per new module |
| `.gitignore` | + `coppia.json`, `sync/` |

---

## Before Task 1 (controller, explicit)

- [ ] In the main checkout: `git checkout esplorazione-sync`, `git merge --no-ff sync-nucleo` (no conflict expected: the core touched no file of `docs\`), then `git checkout -b sync-integrazione`.
- [ ] Git-ignored test data must be in the working tree: `dumps\*.bin` (already there) and `tests\golden_data\*.bin.z` (copy from `.worktrees\sync-nucleo\tests\golden_data\`; the manifest comes with the merge). For every parallel worktree of this plan copy both again (R2, R8).
- [ ] `python -m unittest discover -s tests`: OK, 1133 tests or more, 0 skipped, no `DUALML_GOLDEN` set. Record the count in the ledger.
- [ ] Check that the three DOC TODOs of note 14 are in `docs\sync-reference.md` (done at `2c269ba`): §R 2.3 flags `0x00`/`0x10`/`0x50`, §R 6 "`+0x113` … bits 3-5 after a date jump", §R 4.c step 6 "below the detail scan bound". If one is missing, stop and tell the user.
- [ ] Keep `.worktrees\sync-nucleo\.superpowers\sdd\2026-12-01-sync-nucleo\` until Task 1 is complete (its `task-9-report.md` is an input); then it may be deleted (R32).

---

### Task 1: Leftovers of the core review

Everything the final review and the ledger sent to "integration plan" that is a pure change of the core.

**Files:**
- Modify: `dualml/blockmap.py`, `dualml/sync/layout.py`, `matches.py`, `order.py`, `overlay.py`, `bmatches.py`, `returnb.py`, `verify.py`, `turns.py`, `tests/syncfake.py`, `tests/golden.py`, the `tests/test_sync_*.py` of each module
- Test: same files

**Interfaces — Produces:**
- `blockmap.date_at(buf: bytes, off: int) -> datetime.date | None` (public name of `_date_at`, which stays as an alias); `matches.py` and `turns.py` use it (F9).
- `matches.league_of`: raises `SyncError` when two or more competitions reach `LEAGUE_MIN_RECORDS` (ledger Task 2 minor). `order.league_ranges`: also raises when `len(set(numbers)) != len(numbers)` (R31).
- `syncfake.put_detail(..., date: datetime.date | None, ...)`: `None` writes the "no date" bytes `FF FF 00 00`.
- `layout` (values and classes from the field table of §R 2.1):
  - `PLAYER_DAILY = ((0x10E, 0x10F), (0x113, 0x114), (0x116, 0x117))` — form, load byte, condition: the only bytes that differ for club B at the same date (golden `loop_same_date_diff_r3`: 11 records, only these).
  - `PLAYER_TIME = ((0xC0, 0xFC), (0x100, 0x104), (0x10D, 0x110), (0x113, 0x114), (0x116, 0x11A), (0x120, 0x126), (0x14F, 0x169))` and `PLAYER_TIME_MASKS = ((0x10C, 0xC0),)` (offset, bits ignored: appearances) — every class `b` / `d` field of §R 2.1 plus the per-competition counters; what is left is class `a` and `c` (club, contract end, flags bits 0-5, `+0x11A`, wage, previous club, joined, loan end).
  - `NATIONAL_CUPS = frozenset({0x17, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x35, 0x7A, 0x7B, 0x7C, 0x7D, 0x89, 0x8E})` (§R 2.6), `FRIENDLY = 0x67` (seen once: read only), `PERIOD_LAST_DAYS = ((12, 31), (1, 31), (8, 31))`, `SEASON_LAST_DAY = (6, 30)`.
- `overlay.club_record_differences(x: bytes, y: bytes, slots: list[int], ignore: tuple[tuple[int, int], ...], masks: tuple[tuple[int, int], ...] = ()) -> list[int]` — slots whose record differs outside the ignored bytes and bits.
- `overlay.squad_parts_differ(x: bytes, y: bytes, club: int) -> bool`.
- `overlay.club_digest(block: bytes, club: int) -> str` — sha256 hex of the club's squad parts followed by the records of the slots whose club field is `club` (ascending), byte `+0x113` zeroed: "club B as this world has it".
- `verify.diff_ranges(x: bytes, y: bytes) -> list[Range]` (public name of `_diff`); `verify.drop_reload_noise(ranges: list[Range], max_sheet_lists: int = 1) -> list[Range]` — removes the pointer, `+0x113` bytes and the list area of at most `max_sheet_lists` team-sheet entries (the filter `unexpected_after_reload` already applies, now shared); `_sheet_lists` becomes one walk over the sorted ranges (ledger Task 11 minor).
- Cup placement (ledger Task 8 minors; Plan decision 9): `bmatches.CupSide.date` becomes the round gate = the latest date among the slave's records of that competition between the same two clubs (two-legged tie: the second leg); `returnb._place_cup_winners` writes a side only when `side.comp in layout.NATIONAL_CUPS`, any other competition whose side differs goes to `not_placed`. `bmatches.lost_placements` is unchanged (all competitions).
- `tests/golden.py`: environment `DUALML_SLOW=skip` skips the two `stops_*` golden tests (70 s); default runs them.

- [ ] **Step 1: failing tests**
  - `test_league_of_two_leagues_raises`; `test_league_ranges_rejects_repeated_number` (numbers `[1, 1, 3]`).
  - `test_club_details_puts_undated_last`, `test_next_unplayed_returns_undated_only_when_nothing_dated_is_left` (uses `put_detail(date=None)`).
  - `test_rebuild_daycal_never_writes_index_365`: a B match dated 31/12/2028 → the 16 bytes at `DAYCAL_OFF + 365 * DAYCAL_ENTRY` unchanged.
  - `test_club_record_differences_ignores_ranges_and_masks`: records differing only at `+0x116`, at `+0x10C` bit 6, at `+0x108` → `[]`, `[]` (with `PLAYER_TIME`, masks), `[slot]`.
  - `test_club_digest_changes_with_a_contract_and_a_shirt_number_not_with_0x113`.
  - `test_drop_reload_noise_one_sheet_list_yes_two_no`; `test_diff_ranges_public`.
  - `test_two_legged_tie_places_only_after_the_second_leg` (synthetic national cup, legs on 10/02 and 24/02, master on 15/02 → 0 placed, not in `not_placed`; master on 25/02 → placed).
  - `test_placement_outside_national_cups_is_not_written` (comp `0x59`: `placed == ()`, `not_placed == (number,)`, block bytes unchanged).
  - Golden: `club_record_differences(master_world, slave, slots, PLAYER_DAILY) == []` on `loop_same_date_diff_r3` and `loop_same_date_same`; with `PLAYER_TIME` + masks `== []` on `loop_jump_clash` and exactly 5 slots on `loop_jump_keep_b` (measured while planning: they differ at `+0x11A`, one also at `+0x16E`). `master_world` = `bmatches.master_world(master, live_before, a, b)[0]`.
  - Golden `return_cup_with_cupfix` still byte-exact (comp `0x18` is a national cup).
  - `test_next_stop_against_real_stops` (skips without the spike folder): the re-score of `task-9-report.md` section "Re-score against the real stops" (stops from `stage6\drive_log.txt` and `stage6b\drive_log.txt`, last dump of each stop date) → 6a: 74 exact, 13 early, 0 late of 87; 6b: 43, 1, 0 of 44. Read the log format in the report; import nothing from `tools\`.
- [ ] **Step 2:** run the touched test modules, expect the new tests to fail.
- [ ] **Step 3:** implement. No behaviour of a recipe changes except the two cup rules above; all goldens stay byte-exact. If a golden expectation above does not hold, do not adjust it: report the offsets (BLOCKED).
- [ ] **Step 4:** `python -m unittest discover -s tests`: OK.
- [ ] **Step 5:** Commit: `fix: core review leftovers for the integration (cup gate, league checks, record classes)`.

---

### Task 2: The safe write

**Files:**
- Create: `dualml/syncwrite.py`, `tests/test_syncwrite.py`
- Modify: `dualml/blockwrite.py`, `dualml/monitor.py`, `dualml/restoredump.py` (docstring only: no longer "the only writer"), `tests/test_blockwrite.py`, `tests/test_monitor.py`, `tests/test_restoredump.py` (`ImportIsolationTest`)

**Interfaces:**
- Consumes: `verify.diff_ranges`, `layout.POINTER`, `predump.PreDumpStore.save(role, club_token, club_name, block, date) -> DumpInfo`, `backups.BackupStore.create(reason) -> Version | None`, `menustate.MenuState`.
- Produces:
  - `blockwrite.BlockWriter.write_ranges(self, base: int, data: bytes, ranges: Sequence[tuple[int, int]]) -> bool` — writes `data[lo:hi]` at `base + lo` for each range, in order, pieces of at most `CHUNK`; `False` with nothing written when `data` is not one block, the handle is closed, a range is empty, out of the block or overlaps `[LIVE_POINTER_OFF, LIVE_POINTER_OFF + LIVE_POINTER_LEN)`; `False` with no further write at the first failed or short write.
  - `monitor.Monitor.loaded_base(self) -> int | None` (cached base of the loaded block), `monitor.Monitor.pid(self) -> int | None`.
  - `syncwrite.BACKUP_REASON = "prima della sincronizzazione"`.
  - `@dataclass(frozen=True) syncwrite.Outcome(ok: bool, wrote: bool, code: str, detail: str = "", ranges: int = 0, nbytes: int = 0, dump: int | None = None, version: int | None = None, readback: bytes | None = None)`; `code` one of `"ok"`, `"nothing"`, `"bad_block"`, `"no_world"`, `"changed"`, `"menu"`, `"safety"`, `"write_failed"`.
  - Game interface (duck-typed; tests pass a fake): `loaded() -> tuple[int, bytes] | None` (base and bytes of the one consistent block; `None` with zero or several), `menu() -> menustate.MenuState`, `write_ranges(base, data, ranges) -> bool`, `read_block(base) -> bytes | None`.
  - `class syncwrite.MonitorGame(mon: monitor.Monitor)` — the real one: `loaded()` from `mon.loaded_base()` + `mon.read_loaded_block()`, `menu()` = `mon.read_menu()`, `write_ranges` opens `blockwrite.BlockWriter(mon.pid())` for the one call.
  - `syncwrite.write_block(game, expected: bytes, out: bytes, *, role: str, club_name: str, predumps, backups) -> Outcome` — fixed order, zero writes unless every step passed:
    1. `out` is one consistent block with the user club of `expected`, and `out[POINTER] == expected[POINTER]` → else `bad_block`.
    2. `game.loaded()` is not `None` → else `no_world`; its bytes equal `expected` over the whole block → else `changed` (note 13: the recipe ran on another block).
    3. `game.menu().ready is True` and neither `on_advance` nor `clear` is `False` → else `menu`.
    4. `ranges = verify.diff_ranges(expected, out)`; none → `Outcome(True, False, "nothing")`.
    5. `predumps.save(role, token, club_name, expected, date)` then `backups.create(BACKUP_REASON)` (`None` = the files are already in the newest version: fine); any exception → `safety` with its text.
    6. `game.loaded()` again: same base, bytes equal `expected` → else `changed`; menu as in 3 → else `menu` (note 12: checked against the block read at that moment).
    7. `game.write_ranges(base, out, ranges)`; then `game.read_block(base) == out` → `Outcome(True, True, "ok", …, readback=…)`; a false return, an exception or a different read-back → `write_failed` (no second attempt, no write-back).
- The window and `syncstep` reach the game's memory only through `write_block`. Pins change (Plan decision 12): `test_only_restoredump_imports_blockwrite` → the list is `["restoredump.py", "syncwrite.py"]`; `ImportIsolationTest` → after `import dualml.app`, `dualml.restoredump` is not in `sys.modules`, and neither the source of `app.py` nor of `appsync.py` contains the word `blockwrite`; `test_write_access_appears_only_in_blockwrite` unchanged.

- [ ] **Step 1: failing tests** (`tests/test_syncwrite.py`: a `FakeGame` recording every call, `FakeStore`-style predumps and backups recording saves; blocks from `syncfake.blank_block`)
  - `test_write_ranges_writes_only_the_ranges` (fake kernel32 of `tests/test_blockwrite.py`: calls = one per range, addresses `base + lo`), `..._refuses_a_range_touching_the_pointer` (0 calls), `..._stops_at_the_first_failure`.
  - `test_happy_path_order`: calls are `loaded, menu, predump save, backup create, loaded, menu, write_ranges, read_block`; `Outcome.ok and wrote`; `ranges`/`nbytes` = the diff; the written ranges never touch `POINTER`.
  - Review Focus 1: `test_block_changed_before_the_safety_copy`, `test_block_changed_after_the_safety_copy` (second `loaded()` returns a block with another date), `test_base_changed`, `test_two_loaded_worlds`, `test_menu_unknown_refuses`, `test_menu_not_ready_at_the_second_reading`: each → `ok is False`, the expected `code`, `game.writes == []`.
  - `test_out_with_another_pointer_is_refused` (`bad_block`), `test_out_of_another_club_is_refused`.
  - `test_nothing_to_write_makes_no_copy` (`"nothing"`, no predump, no backup).
  - Review Focus 5: `test_predump_failure_refuses`, `test_backup_failure_refuses` (`OSError` → `safety`, 0 writes); `test_failed_write_reports_and_does_not_retry` (`write_ranges` False → `write_failed`, exactly one write call); `test_readback_mismatch_is_write_failed`.
  - `test_monitor_loaded_base_and_pid` (in `tests/test_monitor.py`, with the existing fake process pattern).
- [ ] **Step 2–4:** run (fail), implement, run (pass); full suite.
- [ ] **Step 5:** Commit: `feat: safe write of a sync block into the game`.

---

### Task 3: Pair state on disk

**Files:**
- Create: `dualml/pair.py`, `tests/test_pair.py`
- Modify: `.gitignore` (`coppia.json`, `sync/`)

**Interfaces — Produces:**
- `@dataclass(frozen=True) Pending(role: str, recipe: str, written_sha256: str, dump: int, version: int | None, b_digest: str | None)` — a block written into `role`'s world, saved or not, not yet verified after a reload; `dump` = the predump taken before the write.
- `@dataclass(frozen=True) Pair(a: int | None = None, b: int | None = None, born: bool = False, born_on: datetime.date | None = None, birth_stage: str = "", b_digest: str | None = None, pending: Pending | None = None, blocked: str = "", blocked_detail: str = "")` — `birth_stage` in `("", "slave_done")`; `b_digest` = `overlay.club_digest` of the slave block whose club-B bytes the master holds (set by a verified same-date return and by the birth); `blocked` = a stop that survives a restart (`"reload_differs"`, `"write_failed"`, `"birth_differs"`).
- `pair.load(path: str) -> Pair` (missing → `Pair()`; unreadable or malformed → renamed `<path>.rotto`, `Pair()`: the pattern of `worldstate.load`), `pair.save(p: Pair, path: str) -> None` (atomic, as `worldstate.save`).
- `pair.forget(p: Pair) -> Pair` → `Pair()` (registration changed); `pair.after_restore(p: Pair) -> Pair` → same `a`, `b`, `born`, `born_on`; `pending=None`, `blocked=""`, `blocked_detail=""`, `b_digest=None`.
- `class pair.WrittenStore(root: str)`: `save(block: bytes) -> str` (sha256; file `<root>\scritto.bin.z` through `snapshots.pack` and `snapshots.atomic_write`, one block at a time), `load(sha256: str) -> bytes | None` (`None` unless the stored block has that hash), `clear() -> None`.

- [ ] **Step 1: failing tests:** `test_round_trip_all_fields`; `test_missing_file_gives_empty_pair`; `test_malformed_file_is_renamed_rotto` (a wrong type in each field, one sub-test each); `test_file_of_a_newer_version_with_unknown_keys_loads` (unknown keys ignored); `test_after_restore_keeps_birth_drops_pending_block_and_digest`; `test_written_store_round_trip`, `test_written_store_wrong_hash_is_none`, `test_written_store_no_temp_left_after_a_failed_write`.
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: pair state and pending written block on disk`.

---

### Task 4: Channel gate

**Files:**
- Create: `dualml/sync/gate.py`, `tests/test_sync_gate.py`

**Interfaces:**
- Consumes: `LoopResult`, `ReturnResult` (all fields, see `transplant.py`, `returnb.py`), `overlay.club_record_differences`, `overlay.squad_parts_differ`, `clubs.club_player_slots`, `clubs.player_club`, `matches.club_details`, `layout.*` of Task 1.
- Produces:
  - `NOTE, ASK, STOP = "note", "ask", "stop"`; `GO = "go"`.
  - `@dataclass(frozen=True) Finding(code: str, kind: str, data: tuple = ())`.
  - `@dataclass(frozen=True) Verdict(kind: str, findings: tuple[Finding, ...])` with `kind` = `"stop"` if any finding is a stop, else `"ask"` if any is an ask, else `"go"`; `gate.verdict(findings) -> Verdict`.
  - `gate.moved_players(master: bytes, slave: bytes, b: int) -> list[Finding]` — one `STOP` `"moved_player"` `(slot, player_id, club_in_master, club_in_slave)` per slot of `club_player_slots(slave, master, b)` whose club field differs.
  - `gate.lost_b_fixtures(slave: bytes, out: bytes, b: int) -> tuple[matches.Detail, ...]` — club B's unplayed matches of the slave whose record of the same number in `out` is missing or holds other clubs.
  - `gate.check_return(master: bytes, slave: bytes, a: int, b: int, r: ReturnResult) -> list[Finding]`, `gate.check_place(placed: tuple[int, ...], not_placed: tuple[int, ...]) -> list[Finding]`, `gate.check_loop(master: bytes, slave: bytes, a: int, b: int, r: LoopResult, keep_b: bool) -> list[Finding]`, `gate.sync_error(e: SyncError) -> Finding` (`STOP` `"sync_error"` `(str(e),)`).

**The table (binding; every channel of the core appears once).** "League" = club B's league.

| Channel / check | Recipe | Class | Rule | Behind it |
|---|---|---|---|---|
| `SyncError` from a recipe | any | stop `sync_error` | English detail to the Registro | Global Constraints |
| club field differs for a club-B slot (pre-check, before the recipe) | return, loop | stop `moved_player` | B's deal with an AI club or an AI move on B: out of this plan | F2, R21; §R 4.f step 8, 4.h unproven |
| `matches` | return | note `match_returned` (number), except a match against A → stop `clash_in_slave` | the clash is played in the master only | design §5.1 |
| `overwritten` not empty | return | stop `master_played_b` (numbers) | the master went past a B match; restore, no undo | design §5.4; core Review Focus 3 |
| `recomputed` | return | note `table_recomputed` | proven | §R 4.f step 3 |
| `players_copied` True | return | note `players_returned` | proven | §R 4.f step 4 |
| `cup_placements` > 0, `placed` | return, place | note `cup_placed` | seen 5 times, national cups | §R 1.6; R20 |
| `skipped` (after the second call, see Task 5) | return | competition `FRIENDLY` → note `friendly_stays` (never sent to the master, design §5.9); any other → stop `match_not_returned` | no usable master record | R15; §R 7 item 36 |
| `cup_not_placed` not empty, `not_placed` | return, place | stop `cup_not_placed` | F1 item 3; Plan decision 9 | R20 |
| `ai_played_b_matches` | loop | never returned (flag not passed). `steps.slave_step` asks `turns.master_passed_b_match` before the recipe: not empty → stop `master_played_b` (numbers), recipe not run | design §5.4: say it, propose the restore, no undo | F3, R22 |
| `needs_timestate` | loop | never returned (flag not passed) → stop `sync_error` | hang without `TIMESTATE` | F6, R25; note 5 |
| `days_jumped` > 0 across a day of `PERIOD_LAST_DAYS` or `SEASON_LAST_DAY` (slave date ≤ that day < master date) | loop | stop `jump_across` (the day) | yearly and window events must be lived, not jumped | §R 4.e "simpler rule"; note 5 |
| `days_jumped` > 0 otherwise | loop | ask `jump` (days, from, to) + note `jump_losses` | user's decision 7; note 6 | design §5.11, §9 |
| `kept_b_matches` not empty | loop | stop `result_not_returned` (numbers) | always an order fault; loop steps 6–7 have no golden and are never written by the product | F4, note 7 |
| `replaced_master_results` not empty | loop | stop `master_played_b` | as `overwritten` | F4 |
| `recomputed` not empty | loop | (only with `kept_b_matches`) covered by that stop | – | note 7 |
| `skipped_b_matches` | loop | competition `FRIENDLY` → ask `friendly_lost` (number, date); any other → stop `match_not_returned` | friendlies are kept by a later plan | note 3; user's decision 9 |
| `lost_b_fixtures` (new check) | loop | `FRIENDLY` → ask `friendly_lost`; another competition that is not the league → note `draw_replaced` (the master's draw wins, design §5.2); the league → stop `fixture_lost` | Plan decision | design §5.2 |
| `lost_cup_placements` not empty | loop | stop `cup_placement_lost` (numbers) | place them in the master first | F1, R20; note 2 |
| `b_records_differ`, `b_squad_differs` (replaced by a finer rule) | loop | `keep_b` False and `days_jumped == 0`: any slot in `club_record_differences(master_world, slave, slots, PLAYER_DAILY)` or `squad_parts_differ` → stop `b_not_returned`; else normal. `keep_b` False and a jump: handled in Task 5 (falls back to `keep_b` True). `keep_b` True: note `b_kept` | the counter of the core also counts `+0x116` / `+0x10E` (11 on a normal loop) | ledger "OPEN for integration plan"; F4 |
| `daycal_changed`, `agenda_changed` | loop | normal, no finding | proven | §R 4.d step 8 |

- [ ] **Step 1: failing tests** — one per row, named `test_<code>` (e.g. `test_master_played_b_from_overwritten`, `test_clash_in_slave`, `test_friendly_stays_on_return`, `test_friendly_lost_on_loop_is_an_ask`, `test_other_skipped_match_is_a_stop`, `test_jump_is_an_ask_with_days`, `test_jump_across_31_12_is_a_stop`, `test_jump_ending_on_31_12_is_not_across`, `test_kept_b_matches_is_a_stop`, `test_cup_placement_lost_is_a_stop`, `test_b_not_returned_ignores_daily_bytes`, `test_b_not_returned_on_a_contract_change`, `test_draw_replaced_is_a_note`, `test_league_fixture_lost_is_a_stop`), each building the result dataclass by hand or from a `syncfake` pair and asserting the finding's `code`, `kind` and `data`; `test_verdict_stop_beats_ask_beats_go`.
  - Review Focus 4: `test_moved_player_found_before_any_recipe` (slave bought player 88 from club C: one finding `(slot, 88, C, B)`).
  - Golden: `check_loop` on the four loop goldens (`keep_b` as in the case) → no stop; `loop_jump_keep_b` and `loop_jump_clash` → exactly one ask `jump` with `(3, …)` / `(12, …)`; `check_return` on the three return goldens → no stop, no ask.
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: classification of every sync report channel`.

---

### Task 5: The step a loaded world needs

**Files:**
- Create: `dualml/sync/steps.py`, `tests/test_sync_steps.py`

**Interfaces:**
- Consumes: `returnb.return_b`, `returnb.place_cup_winners`, `transplant.loop_slave`, `gate.*`, `overlay.club_digest`, `overlay.club_record_differences`, `overlay.squad_parts_differ`, `verify.outside_overlay`, `verify.club_player_ranges`, `verify.unexpected_after_reload`, `verify.diff_ranges`, `bmatches.league_case`.
- Produces:
  - `@dataclass(frozen=True) Step(recipe: str, block: bytes | None, verdict: gate.Verdict, b_digest: str | None = None, keep_b: bool = False)` — `recipe` in `("none", "return_b", "place_cup", "loop_slave")`; `block` is `None` when the recipe is `"none"`, the verdict is a stop, or the block equals the live one.
  - `steps.master_step(master: bytes, slave: bytes, a: int, b: int) -> Step` (`master` = the live block):
    - `gate.moved_players` first; any → stop, no recipe.
    - master date ≤ slave date: `return_b`; when `cup_placements > 0 and skipped`, `return_b` once more on its own block (F14) and the two results are merged (matches and placements added, `skipped` of the second). Findings = `gate.check_return`. `b_digest = overlay.club_digest(slave, b)` when the dates are equal and the verdict is not a stop.
    - master date > slave date: `place_cup_winners` (R19: `return_b` refuses there), findings = `gate.check_place`.
  - `steps.slave_step(master: bytes, slave: bytes, a: int, b: int, b_digest: str | None) -> Step` (`slave` = the live block):
    - master date < slave date → `Step("none", None, go)` (the slave is ahead: nothing to receive).
    - `turns.master_passed_b_match(master, slave, a, b)` not empty → stop `master_played_b` (the numbers), recipe not run.
    - `gate.moved_players`; any → stop.
    - `returned = b_digest is not None and b_digest == overlay.club_digest(slave, b)` (the master holds club B as the slave has it).
    - same date: `keep_b = False`; not `returned` → stop `b_not_returned` without running the recipe.
    - jump: `keep_b = not returned`; when `returned` but `club_record_differences(master_world, slave, slots, PLAYER_TIME, PLAYER_TIME_MASKS)` is not empty or the squad parts differ → `keep_b = True` and note `ai_touched_b` (count) (design §5.1: what the master's AI did to club B is overwritten).
    - `loop_slave(master, slave, a, b, keep_b_players=keep_b)`; findings = `gate.check_loop`; then `verify.outside_overlay(master, out, a, b, same_league_comp, also_allowed=verify.club_player_ranges(master, slave, b) if keep_b else ())` must be `[]` (note 9), else stop `outside_overlay` (count).
  - Every `SyncError` → `Step(recipe, None, verdict([gate.sync_error(e)]))`.
  - `steps.pending_state(written: bytes, before: bytes, live: bytes) -> str` — `"not_reloaded"` when `live == written` byte for byte; else `"verified"` when `unexpected_after_reload(written, live) == []`; else `"lost"` when `unexpected_after_reload(before, live) == []` (the write was never saved: the world is the one of before); else `"differs"`. Checked in this order.

- [ ] **Step 1: failing tests** (synthetic pairs from `syncfake`; goldens where named)
  - `test_master_step_returns_results_before_the_slave_date_without_players`, `..._copies_players_at_the_same_date_and_gives_the_digest`, `..._only_places_cups_when_the_master_is_ahead`, `..._runs_return_twice_for_a_next_round_match` (F14: the second-round match skipped by the first call is in `block` after the second), `..._nothing_to_do_gives_no_block`, `..._stops_on_a_moved_player_without_a_block`.
  - `test_slave_step_none_when_the_slave_is_ahead`; `..._stops_when_the_master_passed_a_b_match` (Review Focus 4: stop `master_played_b`, `block is None`, `loop_slave` not called); `..._same_date_needs_the_digest` (digest `None` → stop `b_not_returned`, `block is None`); `..._same_date_with_digest_gives_the_loop_block`; `..._jump_keeps_b_when_the_master_never_got_it` (`keep_b` True; club B's records in `block` = the slave's); `..._jump_takes_the_master_records_when_returned` (`keep_b` False); `..._jump_falls_back_to_keep_b_when_the_ai_renewed_a_contract` (note `ai_touched_b`).
  - `test_sync_error_becomes_a_stop_with_no_block` (backward jump cannot happen here; use a deadline-day jump: slave on 31/08, master on 03/09).
  - Goldens: `slave_step(master, live_before, a, b, digest)` with `digest = club_digest(live_before, b)` → `.block == written` for `loop_same_date_diff_r3`, `loop_same_date_same`, `loop_jump_clash`; with `digest=None` → `.block == written` for `loop_jump_keep_b` (and `keep_b` True). `master_step(live_before, slave, a, b).block == written` for `return_league_same` and `return_cup_with_cupfix`; for `return_league_diff_r3` the expectation of the core test (R18: no players at different dates).
  - Review Focus 2: `test_pending_state_not_reloaded`, `..._verified_with_pointer_and_0x113_noise`, `..._lost_when_the_world_is_the_one_before`, `..._differs`.
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: the sync step a loaded world needs`.

---

### Task 6: Turn rule of the product

**Files:**
- Create: `dualml/sync/giro.py`, `tests/test_sync_giro.py`

**Interfaces:**
- Consumes: `turns.next_stop`, `turns.master_passed_b_match`, `matches.club_details`, `matches.next_unplayed`, `matches.detail`, `bmatches.master_world`, `bmatches.league_case`, `overlay.check_pair`, `overlay.club_digest`, `standings.season_year`, `layout.PERIOD_LAST_DAYS`, `layout.SEASON_LAST_DAY`.
- Produces:
  - `@dataclass(frozen=True) Move(world: str, reason: str, may_advance: bool, b_match: datetime.date | None, master_stop: datetime.date | None, blocked: str = "", data: tuple = ())` — `world` = the world to be in now (`"master"` / `"slave"`); `may_advance` = in that world the user may press "Avanti" or play its match; `blocked` not empty = the loop is stopped (then `may_advance` is False).
  - `giro.next_move(master: bytes, slave: bytes, a: int, b: int, b_digest: str | None) -> Move`. Dates: `dm`, `ds`. `stop = turns.next_stop(master)`. Checks in this order; the first that applies decides:

| # | Condition | Result |
|---|---|---|
| 1 | `turns.master_passed_b_match(...)` not empty | blocked `master_played_b`, data = the numbers (design §5.4) |
| 2 | a match of B against A is played in the slave and unplayed in the master's world | blocked `clash_in_slave` |
| 3 | `end` = 30/06 of `standings.season_year(min(dm, ds)) + 1`; `dm ≥ end` or `ds ≥ end` or `stop ≥ end` | blocked `season_end` (Plan decision 5: the worlds reach the last stop before 30/06, never 30/06) |
| 4 | `eff` = club B's earliest match unplayed in the slave, leaving out a match against A that the master's world already holds played. `eff` exists, is not against A, and the master's world (in the slave's numbering: `bmatches.master_world`) has no record of that number with the same clubs | world `master`, reason `b_fixture_unknown`, `may_advance` = `stop` < `eff.date` and `stop` < the date of B's next unplayed match in the master; when that is False → blocked `b_fixture_conflict` |
| 5 | `eff` is against A (the clash), date `dc` | `dm < dc`: `master`, `clash`, may advance. `dm == dc`: when `ds == dc` and `b_digest == club_digest(slave, b)` → `master`, `clash`, may advance; when `ds < dc` → `slave`, `align_before_clash`, may not advance; when `ds == dc` without the digest → `master`, `return_before_clash`, may not advance |
| 6 | for a day `F` of `PERIOD_LAST_DAYS` (of the year of `ds`): `ds ≤ F < stop` | `slave`, `boundary`, data `(F,)`, may advance (the slave lives that day itself; Plan decision 5) |
| 7 | club B's latest match played in the slave is outside its league and dated `≥ ds` | `slave`, `cup_day`, may advance (note 2: the slave's game places the winner on the first written date after the round day) |
| 8 | `eff` exists and `eff.date ≤ stop` | `slave`, `b_match_first`, may advance (design §5.3; the same day goes to the slave: note 4) |
| 9 | otherwise | `master`, `master_catches_up`; `may_advance` = B has no unplayed match in the master's block, or `stop` is strictly before its date (stricter than `turns.master_may_advance`, which allows the stop day: note 4, F17) |

  - `overlay.check_pair` failing → `SyncError` passes through (the caller shows it as a stop).
  - Plan decision 4 (alternative, not implemented): a row between 8 and 9, "`dm == ds` → `slave`, `slave_leads`, may advance".

- [ ] **Step 1: failing tests** (synthetic unless marked)
  - Review Focus 4: `test_master_past_a_b_match_blocks`, `test_clash_played_in_the_slave_blocks`.
  - `test_same_rule_as_whose_turn_when_nothing_special`: on six hand-built pairs (B first; same day; master first; no B match left) `next_move(...).world == turns.whose_turn(...).world`.
  - `test_clash_already_played_in_the_master_is_not_the_next_match` (golden `loop_jump_clash`: `turns.whose_turn` says `clash`, measured while planning; `next_move` must give `master` / `master_catches_up` or `slave` / `b_match_first`, never `clash`).
  - `test_clash_needs_the_digest_at_the_clash_date`: the three sub-cases of row 5 at `dm == dc`.
  - `test_master_on_b_match_day_with_the_match_unreturned_may_not_play` (master dated 23/09, B's match of 23/09 played in the slave and unplayed in the master → `may_advance` False).
  - `test_master_may_not_reach_a_stop_on_b_match_day`: B unplayed in the master on 23/09, `stop` 23/09 → `may_advance` False; golden `loop_same_date_same` (stop 23/09 = B's match 23/09) → world `slave`.
  - `test_boundary_31_12_goes_to_the_slave_first`, `test_boundary_not_applied_when_the_slave_is_past_it`, `test_deadline_day_31_08_slave_first`.
  - `test_cup_day_keeps_the_slave_until_it_advanced` (B's cup match played, slave still dated that day).
  - `test_b_fixture_unknown_sends_the_master_first`, `test_b_fixture_conflict_blocks`, `test_empty_cup_side_in_the_master_is_fixture_unknown` (the placement not yet written).
  - `test_season_end_blocks`.
  - `test_undated_b_match_does_not_stop_the_master` (`put_detail(date=None)`).
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: product turn rule with cup, clash and period safety`.

---

### Task 7: Italian texts

**Files:**
- Create: `dualml/synctext.py`, `tests/test_synctext.py`

**Interfaces:**
- Consumes: `giro.Move`, `gate.Finding`, `birthcheck.Refusal` (Task 13: only its shape `code: str, data: tuple`), `syncwrite.Outcome.code`.
- The stop findings `master_played_b` and `clash_in_slave` use the blocked texts of the same code.
- Produces: `@dataclass(frozen=True) Names(a: str, b: str, clubs: dict[int, str])` with `club(token) -> str` (name or "club sconosciuto"); `reason(move: giro.Move, n: Names) -> str`; `blocked(code: str, n: Names, data: tuple = (), version: int | None = None) -> str`; `finding(f: gate.Finding, n: Names) -> str`; `question(asks: Sequence[gate.Finding], n: Names) -> str`; `write_refusal(code: str, detail: str = "", slot: int = 0) -> str`; `refusal(r, n: Names) -> str`; and the constants below. Dates as `dd/mm/yyyy`.

**Exact copy (the design leaves the wording to the builder; fixed here).** `{a}`, `{b}` = club names.

| Code | Text |
|---|---|
| reason `b_match_first` | `{b} gioca il {date}: prima la slave.` |
| reason `master_catches_up`, may advance | `Tocca alla master: avanza con {a}.` (with a B match: `… {b} gioca il {date}.`) |
| reason `master_catches_up`, may not | `Non avanzare con {a}: {b} gioca il {date} e quella partita non è ancora nella master.` |
| reason `clash`, before the day | `Scontro diretto il {date}: si gioca nella master. Avanza con {a} fino a quel giorno.` |
| reason `clash`, on the day | `Scontro diretto oggi: giocalo nella master.` |
| reason `align_before_clash` | `Scontro diretto il {date}: prima porto {b} a quella data. Nella slave non giocare: torna subito alla master.` |
| reason `return_before_clash` | `Scontro diretto oggi: prima porto nella master la rosa di {b}.` |
| reason `boundary` | `Il {date} la slave deve passarlo da sola: avanza con {b} fino al giorno dopo.` |
| reason `cup_day` | `{b} ha appena giocato in coppa: avanza ancora di una fermata nella slave prima di passare.` |
| reason `b_fixture_unknown` | `La prossima partita di {b} non è ancora nel calendario della master: avanza con {a}.` |
| blocked `master_played_b` | `ATTENZIONE: la master ha superato una partita di {b} senza il suo risultato e il gioco l'ha simulata. Non salvare: chiudi il gioco e ripristina l'ultima copia di sicurezza.` |
| blocked `clash_in_slave` | `ATTENZIONE: lo scontro diretto è stato giocato nella slave, ma va giocato nella master. Non salvare: chiudi il gioco e ripristina l'ultima copia di sicurezza.` |
| blocked `season_end` | `Fine stagione: il cambio di stagione non è ancora gestito. Non avanzare oltre.` |
| blocked `b_fixture_conflict` | `Il calendario di {b} è diverso nei due mondi e la master non può avanzare senza superare una sua partita. Nessuna scrittura: serve un controllo.` |
| blocked `no_snapshot` | `Non ho la fotografia aggiornata di {club}: carica lo slot {slot} e salvalo nello stesso slot.` |
| blocked `reload_differs` | `ATTENZIONE: dopo il ricaricamento il mondo non è quello scritto ({n} differenze impreviste). Non giocare: chiudi il gioco e ripristina la copia n. {version}.` |
| blocked `write_failed` | `Scrittura NON riuscita. Niente è stato salvato: esci dal gioco senza salvare e ricarica lo slot {slot}.` |
| blocked `unreadable` | `I due mondi non si possono confrontare: nessun consiglio. Dettaglio tecnico: {detail}` |
| write `menu` | `Il menu della Master League non è pronto: non scrivo nulla.` |
| write `changed` | `Il gioco è cambiato mentre preparavo la scrittura: non scrivo nulla.` |
| write `no_world` | `Nessuna Master League caricata, oppure più di una: non scrivo nulla.` |
| write `safety` | `Copia di sicurezza non riuscita ({detail}): non scrivo nulla.` |
| write `bad_block` | `Blocco da scrivere non valido: non scrivo nulla.` |
| stop `moved_player` | `{player} risulta in due club diversi nei due mondi ({club_m} nella master, {club_s} nella slave). Gli affari di {b} con altri club e le cessioni della IA non sono ancora gestiti: nessuna scrittura.` |
| stop `result_not_returned`, `match_not_returned`, `fixture_lost` | `Una partita di {b} (n. {numbers}) non ha un posto nell'altro mondo: nessuna scrittura.` |
| stop `cup_not_placed`, `cup_placement_lost` | `Il passaggio del turno dopo la partita n. {numbers} non si può scrivere nella master (competizione non ancora gestita o dati diversi): nessuna scrittura.` |
| stop `jump_across` | `Il salto di data attraverserebbe il {date}: quel giorno la slave deve passarlo da sola. Nessuna scrittura.` |
| stop `b_not_returned` | `La rosa di {b} non è ancora nella master a questa data: prima il ritorno nella master.` |
| stop `outside_overlay` | `Dopo il trapianto i due mondi differirebbero in {n} punti imprevisti: nessuna scrittura.` |
| stop `sync_error` | `Sincronizzazione non possibile: nessuna scrittura. Dettaglio tecnico: {detail}` |
| ask `jump` | `{b} salterà {days} giorni (dal {from} al {to}): in quei giorni non si allena, e una trattativa aperta nella slave che scade in quei giorni può andare persa.` |
| ask `friendly_lost` | `L'amichevole di {b} del {date} non può essere conservata da questa versione: nella slave andrà persa.` |
| question tail | ` Passo lo stesso?` (after the asks, joined by a space) |
| note `match_returned` | `Portata nella master la partita di {b} del {date}: {home} {hg}-{ag} {away}.` (goals = regular + extra time, §R 2.3) |
| note `players_returned` | `Rosa e contratti di {b} aggiornati nella master.` |
| note `cup_placed` | `Scritto nella master il passaggio del turno di coppa.` |
| note `jump_losses` | `Salto di {days} giorni: {b} non ha vissuto quei giorni (allenamento e recupero non accreditati).` |
| note `ai_touched_b`, `b_kept` | `Per i giocatori di {b} vale la versione della slave.` |
| note `draw_replaced` | `Il sorteggio di coppa della master sostituisce quello della slave.` |
| note `friendly_stays`, `table_recomputed` | (no line) |
| `TRANSPLANT_DONE` | `{b} ha ricevuto il mondo della master al {date}. Le classifiche a schermo si aggiornano alla prossima giornata.` |
| `SAFETY_DONE` | `Prima della scrittura: dump n. %d e copia di sicurezza n. %d.` (`…dump n. %d.` alone when the files were already copied) |
| `WRITING`, `RELOADING`, `VERIFYING` | `Scrivo nel gioco…`, `Salvo e ricarico per controllare…`, `Controllo il mondo ricaricato…` |
| `VERIFIED` | `Sincronizzazione completata e controllata.` |
| `WRITE_LOST` | `La scrittura di prima non era stata salvata: la rifaccio.` |
| `SYNC_NEEDED` | `Sincronizzazione necessaria prima di giocare: premi «Esegui passaggio».` |
| `BIRTH_BUTTON` | `Fai nascere la coppia` |
| `BIRTH_HINT` | `Per far nascere la coppia carica la master (slot {slot}) e premi «Fai nascere la coppia».` |
| `BIRTH_DONE` | `Coppia nata: i due mondi sono uguali, tranne la parte di {b}.` |
| refusal `dates_differ` | `I due mondi non sono alla stessa data ({dm} e {ds}): la coppia nasce solo al giorno zero.` |
| refusal `not_day_zero` | `La coppia può nascere solo al giorno zero: {club} ha già partite giocate o è già avanzato. Crea due Master League nuove e salvale senza avanzare.` |
| refusal `different_setup` | `I due salvataggi non sono stati creati con le stesse impostazioni (club o giocatori diversi).` |
| refusal `no_league` | `Il campionato di {club} non è ancora gestito (campionati in due fasi o su anno solare).` |
| refusal `members_differ` | `Il campionato di {club} ha squadre diverse nei due mondi.` |
| refusal `structure` | `Struttura del salvataggio non riconosciuta: la coppia non può nascere. Dettaglio tecnico: {detail}` |
| blocked `not_settled` | `Il salvataggio di {club} cambia ancora a ogni caricamento: nascita annullata, nessuna scrittura.` |
| blocked `birth_differs` | `ATTENZIONE: dopo la nascita i due mondi differiscono in {n} punti imprevisti. Non giocare: chiudi il gioco e ripristina la copia n. {version}.` |

- [ ] **Step 1: failing tests:** `test_every_gate_code_has_a_text` (the codes of Task 4's table, listed in the test; an unknown code gives the `sync_error` text with the code as detail, never an exception); `test_every_move_reason_and_block_has_a_text`; `test_reason_b_match_first_is_the_design_sentence` (`"Benevento gioca il 19/09/2026: prima la slave."`); `test_question_joins_asks_and_ends_with_passo_lo_stesso`; `test_match_returned_adds_extra_time_goals`; `test_unknown_club_token_gives_a_name_not_a_crash`; `test_no_text_contains_a_token_or_offset` (no `0x` in any produced string except inside "Dettaglio tecnico").
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: Italian texts of the sync`.

---

### Task 8: Reload run of the automatic switch

**Files:**
- Modify: `dualml/autoswitch.py`, `tests/test_autoswitch.py`

**Interfaces — Produces:**
- `Switcher.can_start_reload(self, status) -> bool` — `status.state == monitor.LOADED`, `status.role in config.ROLES`, phase in `(IDLE, DONE, FAILED)`.
- `Switcher.start_reload(self, now: float, status, require_ready: bool = True) -> None` — a run whose source and target are the loaded world: FOCUS → SAVING (`save_keys(slot)`) → WAIT_SAVED → EXITING → WAIT_MENU → LOADING (`load_keys` of the same slot) → WAIT_LOADED → SETTLING → DONE. `ValueError` when it cannot start.
- In a reload run: WAIT_SAVED goes on only once `saved=True` was given to `tick` (the slot event of this world at the start date: the window's `_run_saved`, as in a forced save), whatever the advice; the advice never decides a phase, but an advice in `_BAD_ADVICE` still stops the run; every other guard (world, date, foreground, menu signal, timeouts, `stop`) is the existing one. Constants and messages unchanged.

- [ ] **Step 1: failing tests** (`ReloadRunTest`, built on the existing `Harness` / `ForceHarness`): `test_reload_run_key_sequence` (keys = `save_keys(slot) + exit_keys() + load_keys(slot)` of the loaded world's slot); `test_waits_for_the_slot_event_not_for_the_advice` (advice `PLAY` throughout, no `saved` → stays in WAIT_SAVED until `SAVE_TIMEOUT` → `MSG_SAVE_TIMEOUT`); `test_other_world_loaded_fails` (`MSG_OTHER_WORLD`); `test_bad_advice_stops`; `test_date_change_before_exit_stops`; `test_cannot_start_while_running`; `test_normal_switch_unchanged` (the existing `full_run` still passes — no edit of existing tests).
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: save-and-reload run of the automatic switch`.

---

### Task 9: Chain of stages for one click

**Files:**
- Create: `dualml/syncchain.py`, `tests/test_syncchain.py`

**Interfaces — Produces (pure, no I/O):**
- `WRITE, RELOAD, VERIFY, SWITCH, SETTLE, BORN = "write", "reload", "verify", "switch", "settle", "born"`.
- `@dataclass(frozen=True) Stage(kind: str, role: str)` — `role` = the world the stage acts on (for `SWITCH`: the world to load).
- `syncchain.plan(loaded: str, target: str, step_here: bool) -> tuple[Stage, ...]` — `(WRITE, RELOAD, VERIFY)` on `loaded` when `step_here`; then, when `target != loaded`: `SWITCH` to `target` and `(WRITE, RELOAD, VERIFY)` on `target`. Empty when there is nothing to do.
- `syncchain.birth_plan(stage: str) -> tuple[Stage, ...]` — from the master loaded: `""` → `SETTLE master, SWITCH slave, SETTLE slave, WRITE slave, RELOAD slave, VERIFY slave, SWITCH master, WRITE master, RELOAD master, VERIFY master, BORN master`; `"slave_done"` → from `WRITE master` on.
- `class syncchain.Chain(stages)`: `current() -> Stage | None`; `done(result: str) -> None` with `result` in `("ok", "nothing", "again", "failed")`: `"ok"` → next stage; `"nothing"` (only after `WRITE`) → skips the `RELOAD` and `VERIFY` that follow; `"again"` (only after `SETTLE`, at most once per `SETTLE`) → the same `SETTLE` once more, a second `"again"` counts as `"failed"`; `"failed"` → no stage left; `saved_here(role: str) -> bool` — a `RELOAD` of `role` completed in this chain and no `WRITE` on it since (the following `SWITCH` may leave without saving again); `finished() -> bool`, `failed() -> bool`.

- [ ] **Step 1: failing tests:** `test_plan_master_to_slave_with_a_step_here` (7 stages in order), `test_plan_slave_to_master` (4 stages), `test_plan_stay_with_a_step` (3), `test_plan_nothing`; `test_nothing_written_skips_reload_and_verify`; Review Focus 5: `test_failed_write_leaves_no_stage` (after `done("failed")` on a `WRITE`, `current() is None` and no `RELOAD` was ever current); `test_settle_again_once_then_failed`; `test_saved_here_after_reload_until_the_next_write`; `test_birth_plan_resumes_after_the_slave`.
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: stage chain of a sync click`.

---

### Task 10: Command line for one step

**Files:**
- Create: `dualml/syncstep.py`, `tests/test_syncstep.py`

**Interfaces:**
- Consumes: `syncwrite.write_block`, `syncwrite.MonitorGame`, `steps.*`, `giro.next_move`, `synctext.*`, `pair.*`, `snapshots.SnapshotStore`, `predump.PreDumpStore`, `backups.BackupStore`, `restoredump.lock_age` and `LOCK_MAX_AGE` (a young `auto.lock` refuses, as in `restoredump`), `birthcheck.*` and `transplant.birth_*` (after Task 13; until then the `nascita` command prints "non disponibile").
- Produces: `python -m dualml.syncstep <comando>`; `syncstep.run(argv, *, env, out, ask, clock) -> int` (0 done, 1 refused or failed, 2 usage) with `env` = an object holding `cfg`, `game`, `snaps`, `predumps`, `backups`, `pair_path`, `written` (tests pass fakes), `syncstep.main()`.
  - `stato` — prints the two worlds (club, date), the move (`synctext.reason` / `blocked`), the step of the loaded world: recipe, number of ranges and bytes, each finding with its class.
  - `esegui [--si] [--prova-passi-6-7]` — the step of the loaded world (`master_step` / `slave_step` with the pair's digest; the other world = its photograph in `snapshots\`); a stop prints its text and exits 1; asks need the typed answer `sì`; then the typed word `sincronizza` (or `--si`); `write_block`; on success stores `Pending` and the written block, prints `SAFETY_DONE` and "Ora salva nello slot N, torna al menu principale, ricarica lo slot, poi: python -m dualml.syncstep verifica". `--prova-passi-6-7` (acceptance only, says so on screen): the findings `result_not_returned` and `master_played_b` coming from `kept_b_matches` / `replaced_master_results` are printed and do not stop.
  - `verifica` — `steps.pending_state(written, before, live)`: `verified` → prints "0 differenze impreviste", saves the loaded block as the role's photograph (`snaps.save(role, live, date, sha256 of the slot file)`), stores the step's digest, clears the pending, exit 0; `not_reloaded` → says to save and reload, exit 1; `lost` → clears the pending, prints `WRITE_LOST`, exit 1; `differs` → prints each range with its region name (player record n, club record, detail record n, tail…) and the `reload_differs` text, sets `pair.blocked`, exit 1.
  - `fotografa` — saves the loaded block as the photograph of its role with the sha256 of its slot file (the controller runs it right after a save made without the window).
  - `nascita [--si]` — with the slave loaded: `birth_slave`; with the master loaded: `birth_master`; `birthcheck.refusals` first; same confirmation, write, pending and `verifica` as above; the master's `verifica` runs `birthcheck.born_check` on the written block before clearing it, then sets `pair.born`.

- [ ] **Step 1: failing tests** (fakes of Task 2's tests; `out` collected in a list): `test_stato_prints_move_and_step_and_writes_nothing`; `test_esegui_stop_exits_1_without_a_write`; `test_esegui_needs_the_word_sincronizza`; `test_esegui_ask_needs_si`; `test_esegui_stores_pending_and_written_block`; `test_young_lock_refuses`; `test_verifica_verified_clears_pending_and_saves_the_photograph`; `test_verifica_differs_blocks_the_pair_and_lists_ranges`; `test_verifica_lost_clears_pending`; `test_prova_passi_6_7_lets_kept_results_through_and_says_it_is_a_test`; `test_usage`.
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: command line for one sync step`.

---

### Task 11: Turn and reason in the window (read side)

**Files:**
- Create: `dualml/appsync.py`, `tests/test_appsync.py`
- Modify: `dualml/advisor.py`, `dualml/app.py`, `tests/test_advisor.py`, `tests/test_app.py`

**Interfaces:**
- Consumes: `giro.next_move`, `steps.master_step`, `steps.slave_step`, `steps.pending_state`, `synctext.*`, `pair.*`, `snapshots.SnapshotStore.info/load`, `monitor.Monitor.read_loaded_block`, `slots.SlotTracker.current`.
- Produces:
  - `advisor.SYNC = "sincronizza"`, `advisor.BLOCKED = "fermo"`.
  - `@dataclass(frozen=True) advisor.SyncView(world: str = "", text: str = "", step_needed: bool = False, blocked: str = "")` — `world`: the world to be in; `text`: the Italian reason; `blocked`: Italian stop text.
  - `advisor.advise(cfg, state, current, status, protected, sync: SyncView | None = None) -> Advice`. With `sync is None` nothing changes (pair not born). With a view, after the existing `UNREGISTERED`, `WRONG_SLOT`, `FOREIGN`, `WAIT`, `OLD_SAVE` answers: `blocked` → `Advice(BLOCKED, blocked)`; the target world is `sync.world` instead of `target_role(...)`; loaded world = target and `step_needed` → `Advice(SYNC, synctext.SYNC_NEEDED, role)`; loaded world = target → `Advice(PLAY, sync.text, role)`; otherwise the existing `SAVE` / `WAIT_COPY` / `LOAD` advices with `" " + sync.text` appended; no world loaded → `Advice(LOAD, "Carica lo slot %d%s." + " " + sync.text, world)`.
  - `class appsync.SyncController(cfg, *, pair_path: str, written: pair.WrittenStore, snaps, predumps, backups, mon, game)`:
    - `pair: pair.Pair` (loaded at construction; every change saved at once).
    - `view(self, status, current: dict[str, str | None]) -> advisor.SyncView | None` — `None` when the pair is not born. Else, in order: `pair.blocked` → its text; a `Pending` whose world is loaded → `SyncView(world=that role, step_needed=True, text=…)`; for each world not loaded, its photograph must exist with `info.save_sha256 == current[role]`, else blocked `no_snapshot` (Review Focus 3); with no world loaded both photographs are needed; then `giro.next_move` on (live or photograph) blocks and, for the loaded world, the step (`master_step` / `slave_step`) to know `step_needed` (a step with a block, or a stop: a stop is shown as `blocked` with the first stop finding's text); any exception → blocked `unreadable`.
    - The result is cached on `(status.role, status.date, current["master"], current["slave"], pair)`: with an unchanged key no block is read or unpacked.
    - `set_config(cfg)`; `forget()` (registration changed → `pair.forget`); `restored()` (a restore of the save files succeeded → `pair.after_restore`).
  - `app.App.__init__(..., sync=None)`; in `_update_switch` the advice is `advisor.advise(..., sync=self.sync.view(self._status, self.tracker.current) if self.sync else None)`; `NOTIFY_KINDS` gains `SYNC` and `BLOCKED` (loud sound for `BLOCKED`); `_register_world` calls `sync.forget()` when it replaces a club; `_do_restore` success calls `sync.restored()`; `REASON_TEXT` gains `syncwrite.BACKUP_REASON`; `_run()` builds the controller (`coppia.json`, `sync\` in the program folder).

- [ ] **Step 1: failing tests**
  - `tests/test_advisor.py`: `test_no_view_is_the_old_behaviour` (every existing test untouched and passing); `test_view_replaces_the_date_rule` (slave behind in date but view says master → `PLAY` for the master); `test_blocked_view`; `test_sync_kind_when_a_step_is_needed`; `test_load_text_carries_the_reason`; `test_wrong_slot_still_wins_over_the_view`.
  - `tests/test_appsync.py` (fake monitor returning a `syncfake` block, fake snapshot store, temp folder): `test_not_born_gives_none`; Review Focus 3: `test_missing_photograph_blocks_with_no_snapshot_text`, `test_photograph_of_an_older_save_blocks`; `test_view_for_the_master_with_a_result_to_return_needs_a_step`; `test_view_is_cached_until_something_changes` (monitor and snapshot store read once for two calls); `test_pair_blocked_wins`; `test_exception_inside_gives_unreadable_not_a_crash`; `test_pending_for_the_loaded_world_needs_a_step`.
  - `tests/test_app.py`: `test_window_shows_the_reason_and_logs_it_once` (`advice_var` = the view's text; one "Consiglio:" line); `test_registering_another_club_forgets_the_pair`; `test_without_controller_nothing_changes`.
- [ ] **Step 2–4:** run (fail), implement, run (pass); full suite.
- [ ] **Step 5:** Commit: `feat: sync turn and reason in the window`.

---

### Task 12: The switch runs the sync (write side)

**Files:**
- Modify: `dualml/appsync.py`, `dualml/app.py`, `tests/test_appsync.py`, `tests/test_app.py`, `README.md` (section "Coppia sincronizzata": what the button does now, what the stops mean)

**Interfaces:**
- Consumes: Tasks 2, 5, 8, 9, 11.
- Produces in `appsync.SyncController`:
  - `@dataclass(frozen=True) Preflight(stages: tuple[syncchain.Stage, ...], stop: str = "", question: str = "", accepted: frozenset[str] = frozenset())`.
  - `preflight(self, status, current) -> Preflight` — fresh reads (live block, photograph of the other world), no cache: `giro.next_move`; the step here = the step of the loaded world when the move stays, `master_step` when leaving the master, none when leaving the slave; the step there predicted on (`step_here.block` or the live block) and the photograph. Any stop (blocked move, stop verdict here or predicted there) → `stop` text and no stages; asks of both → one `question` and their codes in `accepted`; stages = `syncchain.plan(...)`.
  - `do_write(self, status, accepted: frozenset[str]) -> tuple[str, list[str]]` — recomputes the step of the loaded world on fresh reads; verdict must be go, or ask with every ask code in `accepted`, else `("failed", [text])`; `syncwrite.write_block`; `"nothing"` → `("nothing", [])` (and stores the step's digest when it has one); `ok` → saves the written block and a `Pending`, returns `("ok", lines)` with `SAFETY_DONE` and one line per note; any refusal → `("failed", [synctext.write_refusal(...)])`, and for `write_failed` also `pair.blocked = "write_failed"`.
  - `do_verify(self, status, current) -> tuple[str, list[str]]` — `steps.pending_state(written, predump of pending.dump, live)`: `verified` → photograph saved (`snaps.save(role, live, date, current[role])`), `pair.b_digest` = the pending's digest when it has one, pending and written block cleared, `("ok", [VERIFIED or TRANSPLANT_DONE])`; `lost` → pending cleared, `("failed", [WRITE_LOST])`; `not_reloaded` → `("failed", …)`; `differs` → `pair.blocked = "reload_differs"` with the count and the pending's backup version, `("failed", [blocked text])`.
- Produces in `app.App`:
  - `WRITE_READY_TIMEOUT = 60.0` (seconds a `WRITE` stage waits for `_ready_quiet()` before failing with the `menu` refusal).
  - `_start_auto` with a born pair: `preflight`; a `stop` → logged, shown in a message box, no key, no lock; a `question` → `messagebox.askyesno("Passaggio", question)`, "No" → nothing started; then lock, chain, first stage. With no controller or a pair not born: the existing behaviour, untouched.
  - Stage execution: `WRITE` → wait for `_ready_quiet()`, line `WRITING`, `do_write`; `RELOAD` → `switcher.start_reload(...)`, line `RELOADING`; `VERIFY` → after the run ended DONE and `_ready_quiet()`, line `VERIFYING`, `do_verify`; `SWITCH` → the existing run with `force_save = not chain.saved_here(loaded role)` (Plan decision 3). A stage starts only from `_end_auto` of the previous run ending `DONE`, or directly after a synchronous stage; an engine run ending `FAILED`, «Ferma», a window close, a stray save: `chain.done("failed")`, no further stage. `auto.lock` is rewritten at the start of every stage and removed when the chain ends.
  - «Esegui passaggio» is enabled also on the `SYNC` advice (`switcher.can_start_reload`); on `BLOCKED` it is disabled.
  - A chain that ends without failure logs nothing more than its stages' lines and plays the "done" sound once.

- [ ] **Step 1: failing tests**
  - `tests/test_appsync.py`: `test_preflight_master_to_slave_plans_seven_stages`; `test_preflight_stop_plans_nothing`; `test_preflight_collects_the_jump_question`; `test_preflight_predicts_the_slave_step_on_the_master_block_to_be_written`; `test_do_write_refuses_a_new_ask_not_accepted`; `test_do_write_saves_pending_before_returning`; `test_do_write_failed_blocks_the_pair`; Review Focus 2: `test_do_verify_verified_stores_photograph_and_digest`, `test_do_verify_lost_clears_the_pending`, `test_do_verify_differs_blocks_with_the_backup_number`, `test_controller_built_with_a_pending_on_disk_asks_for_the_step` (a new controller on the same folder: `view().step_needed`).
  - `tests/test_app.py` (`FakeSwitcher`, `FakeSender`, a fake controller with scripted `preflight` / `do_write` / `do_verify`): `test_stop_at_the_click_sends_no_key_and_writes_no_lock`; `test_question_no_starts_nothing`; `test_full_chain_order` (controller and switcher calls: `do_write`, `start_reload`, `do_verify`, `start`, `do_write`, `start_reload`, `do_verify`); `test_nothing_to_write_skips_the_reload`; Review Focus 5: `test_failed_write_never_starts_a_reload` (`FakeSwitcher` got no `start_reload`, `sender.pressed == []` after the write); `test_engine_failure_ends_the_chain`; `test_ferma_ends_the_chain`; `test_write_waits_for_the_ready_menu_then_times_out`; `test_lock_is_rewritten_per_stage_and_removed_at_the_end`; `test_switch_after_a_reload_does_not_force_a_second_save`; `test_not_born_pair_uses_the_old_run` (existing `AutoSwitchTest` untouched).
- [ ] **Step 2–4:** run (fail), implement, run (pass); full suite.
- [ ] **Step 5:** Commit: `feat: the automatic switch runs the sync steps`.

---

### Task 13: Birth checks (pure)

**Files:**
- Create: `dualml/sync/birthcheck.py`, `tests/test_sync_birthcheck.py`

**Interfaces:**
- Consumes: `overlay.check_pair`, `matches.details`, `matches.league_of`, `order.members`, `order.list_off`, `order.league_ranges`, `bmatches.league_case`, `clubs.player_id`, `verify.outside_overlay`, `verify.drop_reload_noise`, `verify.unexpected_after_reload`, `blockmap.clubs`.
- Produces:
  - `@dataclass(frozen=True) Refusal(code: str, data: tuple = ())`.
  - `birthcheck.refusals(master: bytes, slave: bytes, a: int, b: int) -> list[Refusal]` — every reason found, in this order (an empty list = the birth may run):
    - `structure` `(str(e),)` when `overlay.check_pair` raises (then nothing else is checked);
    - `dates_differ` `(dm, ds)`;
    - `not_day_zero` `(club token,)` per world that holds a played detail record, or whose date is not before the earliest dated detail record (Plan decision 1; §R 5 has no rule, §R 7 item 17);
    - `different_setup` when the sets of club tokens differ or any of the `PLAYER_COUNT` slots holds another player id (design §5.2 "con le stesse impostazioni");
    - `no_league` `(club token,)` when `league_of` is `None` for A in the master or B in the slave (note 10: split-phase and calendar-year leagues); `structure` when `league_of` raises (two leagues);
    - `members_differ` `(club token,)` when `order.members(master, L) != order.members(slave, L)` for A's league or B's league (ledger Task 5 minor);
    - `structure` when `order.list_off` or `order.league_ranges` raises for B's league in either block.
  - `birthcheck.settled(before: bytes, after_reload: bytes) -> bool` — `verify.unexpected_after_reload(before, after_reload) == []` (§R 6: the first load of a fresh career changes 165,107 bytes, later loads only the expected bytes).
  - `birthcheck.born_check(master_written: bytes, slave_reloaded: bytes, a: int, b: int) -> list[Range]` — `verify.drop_reload_noise(verify.outside_overlay(master_written, slave_reloaded, a, b, same_league_comp), max_sheet_lists=1)`; `[]` = "i due blocchi differiscono solo nella parte utente" (design §5.2 point 5).

- [ ] **Step 1: failing tests:** `test_equal_day_zero_pair_has_no_refusal` (synthetic); `test_dates_differ`; `test_played_match_is_not_day_zero`; `test_date_on_or_after_the_first_match_is_not_day_zero`; `test_other_player_id_in_a_slot_is_different_setup`; `test_club_with_29_league_records_is_no_league`; `test_two_leagues_is_structure`; `test_members_differ`; `test_template_block_is_structure_only`; `test_settled_true_with_pointer_noise_false_with_a_changed_club_record`; `test_born_check_allows_0x113_and_one_sheet_list`, `test_born_check_reports_a_player_record`.
  - Goldens: `refusals(master, live_before, a, b) == []` for `birth_slave_diff`, `birth_slave_same`, `birth_slave_brentford`; `refusals` on the pair of `loop_same_date_diff_r3` contains `not_day_zero`; `born_check(birth_master_diff.written, birth_slave_diff.reloaded, a, b) == []` and the same for the same-league pair (both measured while planning: 0 ranges). A golden expectation that does not hold is reported, never adjusted.
- [ ] **Step 2–4:** run (fail), implement, run (pass).
- [ ] **Step 5:** Commit: `feat: birth refusals and born-pair check`.

---

### Task 14: Birth of the pair in the window

**Files:**
- Modify: `dualml/appsync.py`, `dualml/app.py`, `dualml/syncstep.py` (`nascita` now available), `tests/test_appsync.py`, `tests/test_app.py`, `tests/test_syncstep.py`, `README.md` (section "Far nascere la coppia": create two careers with the same settings, save each without advancing, register both, load the master, press the button; the refusals)

**Interfaces:**
- Consumes: `birthcheck.*`, `transplant.birth_slave`, `transplant.birth_master`, `syncchain.birth_plan`, Task 12's stage execution.
- Produces in `appsync.SyncController`:
  - `birth_preflight(self, status, current) -> Preflight` — stop texts, first that applies: both worlds registered, else the existing "registra" advice text; a born pair → "La coppia è già nata."; the master loaded, else `BIRTH_HINT`; both photographs fresh (as in `view`), else `no_snapshot`; `birthcheck.refusals(live master, slave photograph, a, b)` → their texts, one per line. Stages = `syncchain.birth_plan(pair.birth_stage)`.
  - `begin_settle(self, status) -> bool` — at the start of a `SETTLE` stage: reads and keeps the live block (False when it cannot be read: the stage fails). `do_settle(self, status, current) -> tuple[str, list[str]]` — after the `RELOAD` run of that stage: `birthcheck.settled(kept block, live)` → `"ok"` and the photograph of that world saved (`snaps.save(role, live, date, current[role])`); else `"again"`; the chain turns a second `"again"` into a failure, logged with the `not_settled` text.
  - `do_write` in a birth chain: slave loaded → `birthcheck.refusals` again on (master photograph, live slave), then `birth_slave`; master loaded → the live master must equal the photograph taken at its `SETTLE` except reload noise (`birthcheck.settled`), then `birth_master(live master, slave photograph)`; `SyncError` → `sync_error` text; then exactly as a loop write (safety copies, pending).
  - `do_verify` in a birth chain: as in Task 12; after the slave: `pair.a`, `pair.b`, `pair.birth_stage = "slave_done"`; after the master the written block is kept for `do_born`, which clears it.
  - `do_born(self) -> tuple[str, list[str]]` — `birthcheck.born_check(written master block, slave photograph, a, b)`: `[]` → `pair.born = True`, `born_on`, `b_digest = overlay.club_digest(slave photograph, b)`, `birth_stage = ""`, `("ok", [BIRTH_DONE])`; else `pair.blocked = "birth_differs"`, `("failed", [text])`.
- Produces in `app.App`: button `synctext.BIRTH_BUTTON` in the switch panel, shown while both worlds are registered and the pair is not born, enabled under the same conditions as «Esegui passaggio» minus the advice (menu gate, no run, no restore); the click runs `birth_preflight` and the chain as in Task 12 (`SETTLE` = `begin_settle`, a `RELOAD` run, `do_settle`; `BORN` = `do_born`); a stop is shown in a message box with every refusal line. While the pair is not born the advice is the old one (dates), unchanged.

- [ ] **Step 1: failing tests**
  - `tests/test_appsync.py`: `test_birth_preflight_lists_every_refusal_in_italian`; `test_birth_preflight_needs_the_master_loaded`; `test_birth_preflight_already_born`; `test_do_settle_ok_again`; `test_begin_settle_unreadable_block_fails_the_stage`; `test_birth_write_slave_then_master_blocks_equal_the_recipes` (synthetic day-zero pair: the block given to the fake game = `transplant.birth_slave(...)` / `birth_master(...)`); `test_master_changed_since_its_settle_refuses`; `test_do_born_sets_the_pair_born_with_digest`; `test_do_born_differences_block_the_pair`; `test_birth_resumes_from_slave_done`.
  - Golden (`birth_slave_diff` + `birth_master_diff`, and the same-league pair): driving the controller with a fake game whose loaded block is the golden `live_before` → the block passed to `write_ranges` reproduces `written` on the written ranges; `do_born` with the golden `reloaded` slave → born.
  - `tests/test_app.py`: `test_birth_button_hidden_when_born_or_unregistered`; `test_birth_refusals_shown_and_nothing_started`; `test_birth_chain_stage_order` (11 stages; one extra `SETTLE` when the first answers `"again"`).
  - `tests/test_syncstep.py`: `test_nascita_slave_then_master_then_born`.
- [ ] **Step 2–4:** run (fail), implement, run (pass); full suite.
- [ ] **Step 5:** Commit: `feat: birth of the pair`.

---

## Order and parallel work

- "Before Task 1", then Task 1 alone (it touches the core modules everything else reads).
- After Task 1, four tracks may run in parallel worktrees (copy `dumps\*.bin` and `tests\golden_data\*.bin.z` into each):
  - **A:** Task 4 → Task 5 → Task 6 (only `dualml/sync/gate.py`, `steps.py`, `giro.py` and their tests).
  - **B:** Task 2 (only `blockwrite.py`, `monitor.py`, `syncwrite.py`, `restoredump.py` docstring, their tests).
  - **C:** Task 3 and Task 8 (only `pair.py`, `.gitignore`; `autoswitch.py`; their tests) — independent of each other too.
  - **D:** Task 13 (only `dualml/sync/birthcheck.py` and its test).
- Merge A, B, C, D (no shared file). Then Task 7 (needs the codes of 4, 6, 13), then Task 9 (pure, needs nothing but may run beside 7).
- Then in sequence, same checkout: Task 10 → Task 11 → Task 12 → Task 14 (they share `appsync.py`, `app.py`, `syncstep.py`).
- Final whole-branch review, then the real-game acceptance below. Nothing is merged into `esplorazione-sync` before the acceptance: the merge is the user's call.

## Where the 15 notes of the final review land

| Note | Where |
|---|---|
| 1 order inside one switch | Task 5 (`master_step` on arrival and before leaving; `slave_step` needs the digest), Task 12 (stage order) |
| 2 cup round days | Task 1 (round gate, national cups only), Task 6 rows 4 and 7, Task 4 (`cup_placement_lost`, `cup_not_placed`); acceptance 7 |
| 3 non-empty channels are stops | Task 4 table |
| 4 `master_may_advance` on the stop day | Task 6 rows 8 and 9 (strict); acceptance 6 answers the open question |
| 5 deadline day | Task 4 (`jump_across`, flags never passed), Task 6 row 6 |
| 6 jump and B's players | Task 5 (`keep_b` rule), texts `jump`, `jump_losses`; the field-by-field merge of design §8.10: not in this plan |
| 7 loop steps 6–7 without a golden | Task 4 (stop), Task 10 (`--prova-passi-6-7`), acceptance 10 |
| 8 outside region | not in this plan; text `TRANSPLANT_DONE` says the tables lag |
| 9 `verify` with meant differences | Task 5 (`outside_overlay` with `also_allowed`); the reload check allows nothing more than §R 6 |
| 10 leagues the core refuses | Task 13 (`no_league`, `structure`), text in Task 7 |
| 11 season change, day zero | day zero: Task 13; the rest: not in this plan (loop blocked at 30/06, Task 6 row 3) |
| 12 whole-block writer | Task 2 |
| 13 the dump must be the live block | Task 2 steps 2 and 6 |
| 14 DOC TODOs | already in the reference (`2c269ba`); checked in "Before Task 1" |
| 15 golden data on this machine only | "Before Task 1"; Global Constraints |

Deferred minors marked "integration plan": `put_detail` without a date, `league_of` tie, day-calendar index 365, `_sheet_lists`, cup gate per round, cup scope, real-stop re-score, slow golden switch → Task 1; "clash" label after the master's next stop → Task 6 (`eff`); birth list `members` equality and the day-zero precondition → Task 13. Parked: R31 → Task 1; R30, the `+0x10` directory, the silent skip of `StandingsGoldenTest`, `apply_table` on cup and continental slots → "Not in this plan".

## Not in this plan

- **Season change** (design §5.5, §R 4.g; the May rule of design §5.4, second bullet): its own plan, after probes 10 and 12 of `probes-pending.md`. Here the loop stops before 30/06.
- **Deals between the two clubs, club B's deals with AI clubs, "growth travels with the player"** (design §5.6, §8.17): after probe 7; here a player whose club differs between the worlds stops the loop.
- **Training re-credit** for jumped days (design §5.8, decision 2): after the growth probe; here the loss is said in the Registro.
- **Club B's friendlies** kept across transplants (design §5.9, decision 9): after probe 8; here the user is asked before one is lost.
- **Undo of AI moves on club B** (§R 4.h; AI sale half-written, §R 7 items 31, 51): after probe 13; here contracts and lists are overwritten by the slave's records, a change of club stops the loop.
- **Outside-region tables** (design §5.7, decision 8; `standings.copy_tables`, R29, R30, the `+0x10` directory, `StandingsGoldenTest`): barred until validity and reporting are settled and probe 10 has run; here the displayed tables of the slave lag until the next matchday.
- **European tables and knockout placements** (§R 4.f step 7, §R 7 items 26, 50; `apply_table` on cup and continental slots; two-legged European ties): after probe 14; here club B's European results are returned as records, a missing European or Supercup placement stops the loop.
- **Field-by-field merge of club B's players in a jump** (design §5.3, §8.10) and **`TIMESTATE`** (§R 1.9.5): open design; here whole records from one world, no jump out of a deadline day.
- **Versions of the pair and restore beyond the safe write** (design §6 part 10): later plan. Included here, because a safe write needs it: the predump and the backup version taken before every write, the message naming the version to restore, `pair.after_restore`.
- **Coach leaving or losing a club** (design §5.10), **same player bought by both clubs** (decision 5): later plans.
- **Known defects that stay** (design §5.12: arrows, news, awards, job offers): nothing to build.

---

## Real-game acceptance (run by the controller outside the user's hours)

Rules of `probes-pending.md` apply (session `Attivo` + desktop screenshot; elevated shell; `helpers\awake.py`; no blind key loops; `Salta l'incontro` unless a check says otherwise; game closed with `WM_CLOSE` at the end). Only spike test careers, in the free slots 3, 8, 9, 12, 17, 18, 20 (copy the old files to `save_prove11\old_slots\` first); protected slots byte-identical at the end (sha256 list before and after). Before starting: copy `dualml.json`, `stato.json`, `coppia.json`, `snapshots\`, `sync\` to `save_prove11\dualml_prima\` and put them back at the end; point `dualml.json` at the two free slots in use. For every write keep: the predump (block before), the block written (`sync\scritto.bin.z` copied aside), a dump after the reload. "`verify` clean" = `verify.unexpected_after_reload(written, reloaded) == []` (what `syncstep verifica` prints as "0 differenze impreviste"). Report: `stage-11-report.md` in the spike folder, a new section in `docs\re-notes.md`.

1. **Refusals of the write.** Pair B day zero (copies of slots 4+5 in 3+8). With the `Sistema` submenu open, then on the `Database` screen, then at the main menu: `syncstep nascita`. Expected: refusal text each time; dump before = dump after (0 bytes).
2. **Birth with the command line, different leagues.** Same pair: `fotografa` both worlds after a load + save each, `nascita` in the slave, save, reload, `verifica`; `nascita` in the master, save, reload, `verifica`. `verify` clean twice; `born_check` empty; written slave block = golden `birth_slave_diff` on every byte outside the tail (same source files). On screen: the slave's strip shows the master's cup draw; `Database` in the master shows club B's squad; the slave's `Programma` has club B first.
3. **Birth with the window, same league.** Pair C day zero (copies of slots 1+2 in 9+12): register, press «Fai nascere la coppia». Expected: 11 stages (12 if a world needed a second settle), no stop, `BIRTH_DONE`; `verify` clean twice; `Programma` of both worlds equal after the reorder (compare with stage 9 §1). Then advance one day in a copy and press the button again on a fresh registration: refusal `not_day_zero`.
4. **First round, different leagues, with the window.** Born pair B: follow the advice only. Slave plays club B's first league match (`Salta`), «Esegui passaggio»: on arrival the master receives the result (`verify` clean; `match_returned` in the Registro); master advances as advised; B's match not replayed (flags `0x60`), league table of B's league right on the master's `Database` screen; back to the slave: transplant (`verify` clean; `outside_overlay` empty on the dumps). Note every advice text and whether it was right.
5. **Reload noise of a ranges-only write.** From checks 2–4: list the bytes that differed at each reload; they must be within §R 6. Any other byte: stop the acceptance, report.
6. **Stop day (note 4, open question).** On copies: master at a stop the day before a B match day X where A also plays, B's match X unreturned. (a) advance to X: is B's match X played in the dump at the stop? (b) `Salta` A's match: is B's match played at the next stop, and when (dump at every written date with `tools\sealog.py`)? This answers whether row 9 of Task 6 can be relaxed to the design's wording; the product rule stays strict until the user decides.
7. **Cup tie.** Same-league pair at 15/10 (files of stage 10 item 2, copies): slave plays club B's Coppa Italia tie, the window keeps the slave (`cup_day`) until it advanced; return; master passes the round day; before leaving, the master step writes the placement (`cup_placed`; `verify` clean); transplant: `lost_cup_placements` empty; next round shows the right club in both worlds after two more advances. Also once: try to leave the slave on the round day → the advice refuses.
8. **Jump keeping club B.** A round where the master's stop is later than the slave's date (stage 9 §4 files): question `jump` at the click; transplant with `keep_b`; `verify` clean; club B's contracts and shirt numbers in the slave unchanged on screen; slave plays its next match without a hang.
9. **Clash.** Same-league pair before Roma–Cagliari (stage 9 §3 files): advice `clash`; alignment visit when the slave is behind; same-date return (`players_returned`); clash played in the master; transplant with the master's club-B records (`keep_b` False); `verify` clean; appearances counted once (player screen in both worlds).
10. **Loop steps 6–7, first real run (no golden; barred in the product).** On copies only: let the master's AI play a B match the slave also played (advance the master past it without the return); in the slave `syncstep esegui --prova-passi-6-7`: the block keeps the slave's result and recomputes the league's stat slots; save, reload, `verifica`. Expected: `verify` clean; the slave's league table on screen = the table computed from its records; the next matchday plays without a hang. The result decides, with the user, whether the stop `master_played_b` can ever become a question; the product is not changed by this check.
11. **Stops on screen.** (a) Master advanced past an unreturned B match: advice `master_played_b`, button off, no write. (b) Clash played in the slave: `clash_in_slave`. (c) A player bought by club B from an AI club in the slave: `moved_player` at the return. (d) Restore the proposed backup version with «Ripristina» (game closed): the pair works again after a load + save of each slot.
12. **Period days.** Pair B at 30–31/08 (copies of slots 13+14 advanced): the window sends the slave first across 31/08; no jump out of deadline day is ever proposed; `verify` clean on both sides on 01/09 or the first stop after. Same at 31/12 with the 03/01 pair's earlier files if available.
13. **Interrupted chain.** Kill DualML (a) after `WRITING` before the save, (b) after the save before the reload, (c) during the reload. Restart: (a) → `WRITE_LOST` after a manual reload without saving, step redone; (b), (c) → the step is verified at the next «Esegui passaggio»; never a second write over an unverified one.
14. **Asks.** A B friendly in pre-season (pair at 01/08): `friendly_lost` asked before the transplant, "No" starts nothing. A pending renewal in the slave across a jump: still pending after the transplant (as stage 10 §5).
15. **A user-club cup tie on penalties** (probe 15 of `probes-pending.md`), if one occurs during checks 7–9: return and placement as check 7.
16. **Performance and stability.** Time of each stage (write, save, reload, verify) and of a full round; number of ranges of the largest write (births: about 19,000–26,000); the menu signal reads ready before every write and after every reload within `WRITE_READY_TIMEOUT`.
17. **End.** Protected slots identical; DualML's own files put back; processes closed.

Open questions this acceptance must answer for the user: check 6 (stop day); whether a placement survives when written before a later round is drawn (check 7, two advances); how long the slave's displayed tables lag (checks 4, 8); whether every switch really needs three reloads or the master's last check can wait for its next load (timings of check 16).
