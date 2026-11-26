# Dual Master League — Fase 1 "Base e sicurezza" — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un programma con finestra che riconosce quale Master League è caricata nel gioco (club, data, rosa), e che fa copie di sicurezza dei due salvataggi con 10 versioni a rotazione e ripristino. Non scrive mai nella memoria del gioco.

**Architecture:** Pacchetto Python `dualml` in `D:\Games\SP Football Life 2027\DualML`. Quattro moduli senza interfaccia (lettura del blocco, accesso al processo, copie di sicurezza, configurazione), un modulo che li unisce in uno stato leggibile (`monitor`), e una finestra `tkinter` che mostra quello stato. Offset e formati stanno solo in `blockmap.py`.

**Tech Stack:** Python 3.13, sola libreria standard (`ctypes`, `tkinter`, `unittest`, `json`, `shutil`, `hashlib`). Nessuna dipendenza da installare. Windows 11.

**Spec:** `D:\Games\SP Football Life 2027\DualML\docs\design.md` (§3.1, §3.2, §5.1, §5.2, §5.6, §6 fase 1).

## Global Constraints

- Nessuna scrittura nella memoria del gioco in questa fase: il processo si apre solo con `PROCESS_QUERY_INFORMATION | PROCESS_VM_READ` (`0x0400 | 0x0010`).
- Nessun indirizzo fisso: la base del blocco si cerca a ogni avvio.
- Offset, dimensioni e formati del blocco compaiono solo in `dualml/blockmap.py`.
- Processo del gioco: `FL_2027.exe`.
- Blocco Master League: regione di esattamente `0x1880000` byte.
- Cartella salvataggi: `%USERPROFILE%\Documents\SPGAME\Football Life\2027\save`. Slot `n` (da 1) = file `ML%08d` con numero `n-1` (slot 1 = `ML00000000`).
- Versioni di sicurezza tenute: 10. La più vecchia viene eliminata.
- Mai sovrascrivere un file di salvataggio senza averne prima fatto una versione di sicurezza.
- Testi della finestra in italiano. Nomi di giocatori e club in UTF-8.
- Test con `python -m unittest discover -s tests -v`, eseguito da `D:\Games\SP Football Life 2027\DualML`.
- I test usano come dati reali i file in `dumps\` (`roma_start.bin`, `fros_start.bin`, `fros_after_md1.bin`, `adv_after.bin`). Non vanno modificati né aggiunti a git.

## Review Focus

1. **Gioco non avviato, o avviato senza Master League caricata** → la finestra mostra lo stato in chiaro e continua a controllare; nessun errore, nessuna chiusura. (Task 2, Task 5)
2. **Gioco aggiornato o regione simile ma non valida** (stessa dimensione, contenuto diverso) → il blocco non viene riconosciuto e lo stato è "struttura non riconosciuta", non dati sbagliati mostrati come buoni. (Task 1, Task 2)
3. **File di salvataggio copiato mentre il gioco lo sta scrivendo** → la copia parte solo quando dimensione e data di modifica sono ferme da due controlli consecutivi; mai una versione con un file a metà. (Task 5)
4. **Ripristino con il gioco aperto** → rifiutato con messaggio; il ripristino crea sempre prima una versione dello stato attuale. (Task 3, Task 5)
5. **Uno dei due file della coppia mancante, o configurazione assente/rovinata** → la versione si fa con i file presenti e lo annota; una configurazione illeggibile viene sostituita dai valori predefiniti senza perdere le versioni esistenti. (Task 3, Task 4)

---

### Task 1: Struttura del progetto e lettura del blocco (`blockmap`)

**Files:**
- Create: `.gitignore`, `dualml/__init__.py`, `dualml/blockmap.py`
- Test: `tests/__init__.py`, `tests/test_blockmap.py`

**Interfaces:**
- Consumes: niente.
- Produces (tutte funzioni pure su `bytes`):
  - `SIZE = 0x1880000`, `HEAD_LEN = 0x400`
  - `@dataclass(frozen=True) class Club: token: int; team_id: int; index: int; name: str`
  - `@dataclass(frozen=True) class Player: slot: int; player_id: int; name: str; club_token: int; contract_end: datetime.date | None; joined: datetime.date | None`
  - `looks_like_block_head(head: bytes) -> bool` — vero se a `+0x40` e a `+0x40+0x17C` ci sono due u32 uguali e diversi da zero seguiti da un nome che inizia con un carattere stampabile.
  - `current_date(block: bytes) -> datetime.date | None` — `None` se anno fuori da 2000–2100 o data non valida.
  - `user_club_token(block: bytes) -> int`
  - `clubs(block: bytes) -> dict[int, Club]` — chiave: token.
  - `players(block: bytes) -> list[Player]`
  - `roster(block: bytes, club_token: int) -> list[Player]`
  - `is_consistent(block: bytes) -> bool` — vero se `looks_like_block_head`, `current_date` non è `None`, e `user_club_token` è una chiave di `clubs`.

Valori dal progetto, verificati sulle copie:

| Cosa | Offset / formato |
|---|---|
| Array giocatori | `0x40`, passo `0x17C`; fine quando i due u32 iniziali differiscono o valgono 0 |
| Giocatore: id | `+0x00` e `+0x04` (u32 uguali) |
| Giocatore: nome | `+0x08`, UTF-8 terminato da zero, max 40 byte |
| Giocatore: club | `+0xFC` u32 |
| Giocatore: scadenza contratto | `+0x108` (u16 anno, u8 mese, u8 giorno) |
| Giocatore: data di arrivo | `+0x138` (stesso formato) |
| Data corrente | `0x1642A34` (u16 anno, u8 mese, u8 giorno) |
| Club utente | `0x1642A3C` u32 |
| Tabella club | primo token a `0xADF4CC`, passo `0x690`; il record `i` è valido finché `token & 0x3FFF == i`; nome a `+4`, UTF-8 terminato da zero, max 46 byte |
| Token club | `team_id = token >> 14`, `index = token & 0x3FFF` |

Date con anno `0xFFFF` o non valide → `None`.

- [ ] **Step 1: Inizializza il progetto**

```bash
cd "D:/Games/SP Football Life 2027/DualML"
git init
printf 'dumps/\nsave_backup/\nbackups/\n__pycache__/\n*.pyc\ndualml.json\n' > .gitignore
```

Crea `dualml/__init__.py` e `tests/__init__.py` vuoti.

- [ ] **Step 2: Scrivi i test che falliscono** in `tests/test_blockmap.py`

```python
import datetime, os, unittest
from dualml import blockmap as bm

DUMPS = os.path.join(os.path.dirname(__file__), "..", "dumps")
def load(name):
    with open(os.path.join(DUMPS, name), "rb") as f:
        return f.read()

ROMA, FROS = 0x001F4023, 0x04228019

class BlockmapTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.roma = load("roma_start.bin")
        cls.fros = load("fros_start.bin")

    def test_size(self):
        self.assertEqual(len(self.roma), bm.SIZE)

    def test_head_recognised(self):
        self.assertTrue(bm.looks_like_block_head(self.roma[:bm.HEAD_LEN]))
        self.assertFalse(bm.looks_like_block_head(bytes(bm.HEAD_LEN)))
        self.assertFalse(bm.looks_like_block_head(b"\xff" * bm.HEAD_LEN))
        self.assertFalse(bm.looks_like_block_head(b"short"))

    def test_date(self):
        self.assertEqual(bm.current_date(self.roma), datetime.date(2026, 8, 1))
        self.assertEqual(bm.current_date(load("adv_after.bin")), datetime.date(2026, 8, 4))
        self.assertEqual(bm.current_date(load("fros_after_md1.bin")), datetime.date(2026, 8, 29))
        self.assertIsNone(bm.current_date(bytes(bm.SIZE)))

    def test_user_club(self):
        self.assertEqual(bm.user_club_token(self.roma), ROMA)
        self.assertEqual(bm.user_club_token(self.fros), FROS)

    def test_clubs(self):
        c = bm.clubs(self.roma)
        self.assertEqual(len(c), 731)
        self.assertEqual(c[ROMA], bm.Club(ROMA, 125, 35, "AS Roma"))
        self.assertEqual(c[FROS].name, "Frosinone Calcio")
        self.assertEqual(c[FROS].team_id, 4234)

    def test_players(self):
        p = bm.players(self.roma)
        self.assertEqual(len(p), 26475)
        self.assertEqual((p[0].player_id, p[0].name), (101520, "David Raya"))
        dybala = p[1195]
        self.assertEqual((dybala.player_id, dybala.name, dybala.club_token), (47179, "Paulo Dybala", ROMA))
        self.assertEqual(dybala.contract_end, datetime.date(2030, 8, 31))
        self.assertEqual(dybala.joined, datetime.date(2026, 7, 1))

    def test_roster(self):
        self.assertEqual(len(bm.roster(self.roma, ROMA)), 33)
        fr = bm.roster(self.roma, FROS)
        self.assertEqual(len(fr), 31)
        self.assertIn("Aleksa Terzić", [x.name for x in fr])

    def test_consistency(self):
        self.assertTrue(bm.is_consistent(self.roma))
        broken = bytearray(self.roma)
        broken[0x1642A3C:0x1642A40] = b"\x99\x99\x99\x09"
        self.assertFalse(bm.is_consistent(bytes(broken)))
        self.assertFalse(bm.is_consistent(bytes(bm.SIZE)))

if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 3: Verifica che falliscano**

Run: `python -m unittest tests.test_blockmap -v`
Expected: errore di importazione, `cannot import name 'blockmap'`.

- [ ] **Step 4: Implementa `dualml/blockmap.py`** con le firme e gli offset dell'elenco sopra. `struct.unpack_from` sul blocco; nessuna dipendenza dal processo.

- [ ] **Step 5: Verifica che passino**

Run: `python -m unittest tests.test_blockmap -v`
Expected: 8 test, `OK`.

- [ ] **Step 6: Commit**

```bash
git add .gitignore dualml tests docs tools
git commit -m "feat: block layout reader"
```

---

### Task 2: Accesso in sola lettura al processo (`process`)

**Files:**
- Create: `dualml/process.py`, `tests/fake_game.py`
- Test: `tests/test_process.py`

**Interfaces:**
- Consumes: `blockmap.SIZE`, `blockmap.HEAD_LEN`, `blockmap.looks_like_block_head`.
- Produces:
  - `GAME_EXE = "FL_2027.exe"`
  - `find_pid(exe_name: str = GAME_EXE) -> int | None`
  - `class GameProcess:` 
    - `GameProcess(pid: int)` — apre con `0x0400 | 0x0010`; solleva `ProcessGone` se non riesce.
    - `access_mask: int` (attributo, valore `0x0410`)
    - `read(addr: int, size: int) -> bytes | None` — `None` se la lettura fallisce o è incompleta.
    - `find_block() -> int | None` — base dell'unica regione scrivibile e impegnata di esattamente `SIZE` byte la cui testa supera `looks_like_block_head`; `None` se sono zero o più di una.
    - `read_block(base: int) -> bytes | None` — tutti i `SIZE` byte, o `None`.
    - `alive() -> bool`
    - `close() -> None`; utilizzabile con `with`.
  - `class ProcessGone(Exception)`

`tests/fake_game.py` è un finto gioco per i test: riceve il percorso di una copia del blocco, riserva con `VirtualAlloc` (`MEM_COMMIT|MEM_RESERVE`, `PAGE_READWRITE`) esattamente `SIZE` byte, ci copia il file, stampa `READY` e resta in attesa su `stdin`. Con l'argomento `--empty` non riserva nulla. Con `--two` riserva due regioni identiche.

La logica di enumerazione delle regioni si può prendere da `tools/mlscan.py` (`regions`, `read`, struttura `MBI`).

- [ ] **Step 1: Scrivi `tests/fake_game.py`** come descritto.

- [ ] **Step 2: Scrivi i test che falliscono** in `tests/test_process.py`

```python
import os, subprocess, sys, unittest
from dualml import blockmap as bm, process

HERE = os.path.dirname(__file__)
DUMP = os.path.join(HERE, "..", "dumps", "roma_start.bin")

def start(*args):
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_game.py"), *args],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "READY"
    return p

def stop(p):
    p.stdin.close(); p.wait(timeout=10)

class ProcessTest(unittest.TestCase):
    def test_find_pid_missing(self):
        self.assertIsNone(process.find_pid("no_such_game_123.exe"))

    def test_read_only_access(self):
        p = start("--empty")
        try:
            with process.GameProcess(p.pid) as g:
                self.assertEqual(g.access_mask, 0x0410)
        finally:
            stop(p)

    def test_block_found_and_read(self):
        p = start(DUMP)
        try:
            with process.GameProcess(p.pid) as g:
                base = g.find_block()
                self.assertIsNotNone(base)
                block = g.read_block(base)
                self.assertEqual(len(block), bm.SIZE)
                self.assertEqual(bm.user_club_token(block), 0x001F4023)
        finally:
            stop(p)

    def test_no_block(self):
        p = start("--empty")
        try:
            with process.GameProcess(p.pid) as g:
                self.assertIsNone(g.find_block())
        finally:
            stop(p)

    def test_two_blocks_is_ambiguous(self):
        p = start(DUMP, "--two")
        try:
            with process.GameProcess(p.pid) as g:
                self.assertIsNone(g.find_block())
        finally:
            stop(p)

    def test_process_exit(self):
        p = start(DUMP)
        g = process.GameProcess(p.pid)
        base = g.find_block()
        stop(p)
        self.assertFalse(g.alive())
        self.assertIsNone(g.read(base, 16))
        self.assertIsNone(g.find_block())
        g.close()

    def test_bad_pid(self):
        with self.assertRaises(process.ProcessGone):
            process.GameProcess(0x7FFFFFF0)
```

- [ ] **Step 3: Verifica che falliscano**

Run: `python -m unittest tests.test_process -v`
Expected: errore di importazione di `process`.

- [ ] **Step 4: Implementa `dualml/process.py`** con le firme sopra. `find_pid` tramite `CreateToolhelp32Snapshot`/`Process32FirstW` (niente `tasklist`: è lento e dipende dalla lingua). `alive()` tramite `GetExitCodeProcess` (`STILL_ACTIVE = 259`).

- [ ] **Step 5: Verifica che passino**

Run: `python -m unittest tests.test_process -v`
Expected: 7 test, `OK`.

- [ ] **Step 6: Commit**

```bash
git add dualml/process.py tests/fake_game.py tests/test_process.py
git commit -m "feat: read-only game process access"
```

---

### Task 3: Copie di sicurezza a versioni (`backups`)

**Files:**
- Create: `dualml/backups.py`
- Test: `tests/test_backups.py`

**Interfaces:**
- Consumes: niente.
- Produces:
  - `KEEP = 10`
  - `slot_filename(slot: int) -> str` — `slot_filename(1) == "ML00000000"`, `slot_filename(3) == "ML00000002"`; `ValueError` se `slot < 1`.
  - `@dataclass(frozen=True) class Version: number: int; created: datetime.datetime; reason: str; files: tuple[str, ...]; missing: tuple[str, ...]; path: str`
  - `class BackupStore:`
    - `BackupStore(root: str, save_dir: str, slots: tuple[int, int])`
    - `create(reason: str) -> Version | None` — copia i file dei due slot in una nuova cartella; `None` se i contenuti sono identici a quelli dell'ultima versione; poi elimina le versioni oltre `KEEP`. Un file mancante finisce in `missing`. Se mancano entrambi: `None`.
    - `list() -> list[Version]` — dalla più recente.
    - `restore(number: int, game_running: bool) -> Version` — solleva `RestoreRefused` se `game_running`; solleva `KeyError` se la versione non esiste; prima chiama `create("prima del ripristino")`, poi copia i file della versione nella cartella salvataggi; restituisce la versione ripristinata. I file in `missing` di quella versione non vengono toccati.
  - `class RestoreRefused(Exception)`

Formato su disco: `root/<number 6 cifre>/` con i file di salvataggio e `meta.json` (`number`, `created` ISO, `reason`, `files`, `missing`, `sha256` per file). `number` cresce sempre, anche dopo le eliminazioni. Ogni copia va scritta in `root/.tmp-<number>` e rinominata alla fine, così una copia interrotta non lascia una versione a metà; le cartelle `.tmp-*` rimaste vengono cancellate all'avvio dello `BackupStore`.

- [ ] **Step 1: Scrivi i test che falliscono** in `tests/test_backups.py`

```python
import os, tempfile, unittest
from dualml import backups

class BackupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.save = os.path.join(self.tmp.name, "save"); os.mkdir(self.save)
        self.root = os.path.join(self.tmp.name, "backups")
        self.write(1, b"roma-1"); self.write(2, b"fros-1")
        self.store = backups.BackupStore(self.root, self.save, (1, 2))

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, slot, data):
        with open(os.path.join(self.save, backups.slot_filename(slot)), "wb") as f:
            f.write(data)

    def read(self, slot):
        with open(os.path.join(self.save, backups.slot_filename(slot)), "rb") as f:
            return f.read()

    def test_slot_filename(self):
        self.assertEqual(backups.slot_filename(1), "ML00000000")
        self.assertEqual(backups.slot_filename(3), "ML00000002")
        with self.assertRaises(ValueError):
            backups.slot_filename(0)

    def test_create_and_list(self):
        v = self.store.create("manuale")
        self.assertEqual((v.number, v.reason), (1, "manuale"))
        self.assertEqual(set(v.files), {"ML00000000", "ML00000001"})
        self.assertEqual([x.number for x in self.store.list()], [1])

    def test_unchanged_files_make_no_version(self):
        self.store.create("a")
        self.assertIsNone(self.store.create("b"))
        self.assertEqual(len(self.store.list()), 1)

    def test_rotation_keeps_ten(self):
        for i in range(13):
            self.write(1, b"roma-%d" % (i + 2))
            self.store.create("auto")
        nums = [v.number for v in self.store.list()]
        self.assertEqual(nums, list(range(13, 3, -1)))
        self.assertEqual(len(os.listdir(self.root)), 10)

    def test_missing_file_is_recorded(self):
        os.remove(os.path.join(self.save, "ML00000001"))
        v = self.store.create("manuale")
        self.assertEqual(v.files, ("ML00000000",))
        self.assertEqual(v.missing, ("ML00000001",))

    def test_both_missing(self):
        os.remove(os.path.join(self.save, "ML00000000"))
        os.remove(os.path.join(self.save, "ML00000001"))
        self.assertIsNone(self.store.create("manuale"))

    def test_restore(self):
        self.store.create("a")
        self.write(1, b"roma-2"); self.write(2, b"fros-2")
        self.store.restore(1, game_running=False)
        self.assertEqual((self.read(1), self.read(2)), (b"roma-1", b"fros-1"))
        latest = self.store.list()[0]
        self.assertEqual(latest.reason, "prima del ripristino")
        with open(os.path.join(latest.path, "ML00000000"), "rb") as f:
            self.assertEqual(f.read(), b"roma-2")

    def test_restore_refused_while_game_runs(self):
        self.store.create("a")
        self.write(1, b"roma-2")
        with self.assertRaises(backups.RestoreRefused):
            self.store.restore(1, game_running=True)
        self.assertEqual(self.read(1), b"roma-2")

    def test_restore_unknown_version(self):
        with self.assertRaises(KeyError):
            self.store.restore(99, game_running=False)

    def test_numbers_survive_reopen_and_stale_tmp_is_removed(self):
        self.store.create("a")
        os.mkdir(os.path.join(self.root, ".tmp-000002"))
        store2 = backups.BackupStore(self.root, self.save, (1, 2))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".tmp-000002")))
        self.write(1, b"roma-9")
        self.assertEqual(store2.create("b").number, 2)
```

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m unittest tests.test_backups -v`
Expected: errore di importazione di `backups`.

- [ ] **Step 3: Implementa `dualml/backups.py`** con le firme e il formato su disco sopra.

- [ ] **Step 4: Verifica che passino**

Run: `python -m unittest tests.test_backups -v`
Expected: 10 test, `OK`.

- [ ] **Step 5: Commit**

```bash
git add dualml/backups.py tests/test_backups.py
git commit -m "feat: versioned save backups with rotation and restore"
```

---

### Task 4: Configurazione e coppia di mondi (`config`)

**Files:**
- Create: `dualml/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Consumes: niente.
- Produces:
  - `@dataclass class World: slot: int; club_token: int | None = None; club_name: str = ""`
  - `@dataclass class Config: save_dir: str; backup_dir: str; master: World; slave: World`
  - `default_config(app_dir: str) -> Config` — `save_dir` = `%USERPROFILE%\Documents\SPGAME\Football Life\2027\save`; `backup_dir` = `<app_dir>\backups`; master slot 1, slave slot 2, nessun club.
  - `load(path: str, app_dir: str) -> Config` — se il file manca o non è leggibile restituisce `default_config`; un file illeggibile viene prima rinominato in `<path>.rotto`.
  - `save(cfg: Config, path: str) -> None` — scrive su file temporaneo e rinomina.
  - `role_of(cfg: Config, club_token: int) -> str` — `"master"`, `"slave"` o `"sconosciuto"`.
  - `register(cfg: Config, role: str, club_token: int, club_name: str) -> Config` — `ValueError` se `role` non è `"master"`/`"slave"` o se lo stesso club è già registrato per l'altro ruolo.

- [ ] **Step 1: Scrivi i test che falliscono** in `tests/test_config.py`

```python
import os, tempfile, unittest
from dualml import config

ROMA, FROS = 0x001F4023, 0x04228019

class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "dualml.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults(self):
        c = config.load(self.path, self.tmp.name)
        self.assertEqual((c.master.slot, c.slave.slot), (1, 2))
        self.assertTrue(c.save_dir.endswith(os.path.join("SPGAME", "Football Life", "2027", "save")))
        self.assertEqual(c.backup_dir, os.path.join(self.tmp.name, "backups"))
        self.assertIsNone(c.master.club_token)

    def test_round_trip(self):
        c = config.load(self.path, self.tmp.name)
        c = config.register(c, "master", ROMA, "AS Roma")
        c = config.register(c, "slave", FROS, "Frosinone Calcio")
        config.save(c, self.path)
        c2 = config.load(self.path, self.tmp.name)
        self.assertEqual((c2.master.club_token, c2.slave.club_name), (ROMA, "Frosinone Calcio"))

    def test_roles(self):
        c = config.register(config.default_config(self.tmp.name), "master", ROMA, "AS Roma")
        self.assertEqual(config.role_of(c, ROMA), "master")
        self.assertEqual(config.role_of(c, FROS), "sconosciuto")

    def test_same_club_twice_refused(self):
        c = config.register(config.default_config(self.tmp.name), "master", ROMA, "AS Roma")
        with self.assertRaises(ValueError):
            config.register(c, "slave", ROMA, "AS Roma")
        with self.assertRaises(ValueError):
            config.register(c, "altro", FROS, "Frosinone Calcio")

    def test_corrupt_file_falls_back(self):
        with open(self.path, "w") as f:
            f.write("{non json")
        c = config.load(self.path, self.tmp.name)
        self.assertEqual(c.master.slot, 1)
        self.assertTrue(os.path.exists(self.path + ".rotto"))
```

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m unittest tests.test_config -v`
Expected: errore di importazione di `config`.

- [ ] **Step 3: Implementa `dualml/config.py`** con le firme sopra. JSON con `dataclasses.asdict`.

- [ ] **Step 4: Verifica che passino**

Run: `python -m unittest tests.test_config -v`
Expected: 5 test, `OK`.

- [ ] **Step 5: Commit**

```bash
git add dualml/config.py tests/test_config.py
git commit -m "feat: config and world pair registration"
```

---

### Task 5: Stato complessivo e copia automatica (`monitor`)

**Files:**
- Create: `dualml/monitor.py`
- Test: `tests/test_monitor.py`

**Interfaces:**
- Consumes: `process.find_pid`, `process.GameProcess`, `process.ProcessGone`, tutte le funzioni di `blockmap`, `config.Config`, `config.role_of`, `backups.BackupStore`.
- Produces:
  - `NO_GAME = "gioco non avviato"`, `NO_ML = "nessuna Master League caricata"`, `BAD_LAYOUT = "struttura non riconosciuta"`, `LOADED = "Master League caricata"`
  - `@dataclass(frozen=True) class Status: state: str; role: str = ""; club: blockmap.Club | None = None; date: datetime.date | None = None; roster: tuple[blockmap.Player, ...] = ()`
  - `class Monitor:`
    - `Monitor(cfg: config.Config, pid_finder: Callable[[], int | None] = process.find_pid)`
    - `poll() -> Status` — non solleva mai eccezioni per cause legate al gioco; riapre il processo se il pid cambia; ricerca la base del blocco solo quando non è nota o non è più valida.
    - `game_running() -> bool`
    - `close() -> None`
  - `class SaveWatcher:`
    - `SaveWatcher(store: backups.BackupStore, paths: tuple[str, str])`
    - `check() -> backups.Version | None` — da chiamare a intervalli; confronta `(dimensione, mtime)` dei due file con il controllo precedente. Crea una versione con motivo `"automatico"` solo quando la firma è cambiata rispetto all'ultima versione fatta **ed** è uguale a quella del controllo precedente (file fermi). Il primo controllo non crea nulla.

Regole di `poll()`:
- nessun pid → `NO_GAME`;
- pid ma `find_block()` è `None` → `NO_ML`;
- blocco letto ma `is_consistent` falso → `BAD_LAYOUT`;
- altrimenti `LOADED` con `club` = club utente, `role` da `config.role_of`, `date`, `roster` del club utente.

- [ ] **Step 1: Scrivi i test che falliscono** in `tests/test_monitor.py`

```python
import datetime, os, tempfile, time, unittest
from dualml import backups, config, monitor
from tests.test_process import start, stop, DUMP

ROMA = 0x001F4023

class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = config.register(config.default_config(self.tmp.name), "master", ROMA, "AS Roma")

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_game(self):
        m = monitor.Monitor(self.cfg, pid_finder=lambda: None)
        self.assertEqual(m.poll().state, monitor.NO_GAME)
        self.assertFalse(m.game_running())

    def test_no_ml(self):
        p = start("--empty")
        try:
            m = monitor.Monitor(self.cfg, pid_finder=lambda: p.pid)
            self.assertEqual(m.poll().state, monitor.NO_ML)
            self.assertTrue(m.game_running())
            m.close()
        finally:
            stop(p)

    def test_loaded(self):
        p = start(DUMP)
        try:
            m = monitor.Monitor(self.cfg, pid_finder=lambda: p.pid)
            s = m.poll()
            self.assertEqual((s.state, s.role, s.club.name), (monitor.LOADED, "master", "AS Roma"))
            self.assertEqual(s.date, datetime.date(2026, 8, 1))
            self.assertEqual(len(s.roster), 33)
            m.close()
        finally:
            stop(p)

    def test_bad_layout(self):
        broken = os.path.join(self.tmp.name, "broken.bin")
        with open(DUMP, "rb") as f:
            data = bytearray(f.read())
        data[0x1642A34:0x1642A38] = b"\xff\xff\xff\xff"
        with open(broken, "wb") as f:
            f.write(data)
        p = start(broken)
        try:
            m = monitor.Monitor(self.cfg, pid_finder=lambda: p.pid)
            self.assertEqual(m.poll().state, monitor.BAD_LAYOUT)
            m.close()
        finally:
            stop(p)

    def test_game_closes_then_reopens(self):
        p = start(DUMP)
        pid = [p.pid]
        m = monitor.Monitor(self.cfg, pid_finder=lambda: pid[0])
        self.assertEqual(m.poll().state, monitor.LOADED)
        stop(p); pid[0] = None
        self.assertEqual(m.poll().state, monitor.NO_GAME)
        p2 = start(DUMP); pid[0] = p2.pid
        try:
            self.assertEqual(m.poll().state, monitor.LOADED)
            m.close()
        finally:
            stop(p2)

class SaveWatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.save = os.path.join(self.tmp.name, "save"); os.mkdir(self.save)
        self.a = os.path.join(self.save, "ML00000000"); self.b = os.path.join(self.save, "ML00000001")
        for path, data in ((self.a, b"a1"), (self.b, b"b1")):
            with open(path, "wb") as f: f.write(data)
        self.store = backups.BackupStore(os.path.join(self.tmp.name, "bk"), self.save, (1, 2))
        self.w = monitor.SaveWatcher(self.store, (self.a, self.b))

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, path, data):
        with open(path, "wb") as f: f.write(data)
        t = time.time() + 5; os.utime(path, (t, t))

    def test_first_check_does_nothing(self):
        self.assertIsNone(self.w.check())

    def test_waits_until_file_is_stable(self):
        self.w.check()
        self.touch(self.a, b"a2-partial")
        self.assertIsNone(self.w.check())          # appena cambiato: aspetta
        v = self.w.check()                         # fermo da un controllo: copia
        self.assertEqual(v.reason, "automatico")
        self.assertIsNone(self.w.check())          # niente di nuovo

    def test_still_changing_file_is_not_copied(self):
        self.w.check()
        self.touch(self.a, b"a2")
        self.assertIsNone(self.w.check())
        self.touch(self.a, b"a2-more")
        self.assertIsNone(self.w.check())
        self.assertEqual(len(self.store.list()), 0)
```

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m unittest tests.test_monitor -v`
Expected: errore di importazione di `monitor`.

- [ ] **Step 3: Implementa `dualml/monitor.py`** con le firme e le regole sopra.

- [ ] **Step 4: Verifica che passino, insieme a tutti gli altri**

Run: `python -m unittest discover -s tests -v`
Expected: tutti i test, `OK`.

- [ ] **Step 5: Commit**

```bash
git add dualml/monitor.py tests/test_monitor.py
git commit -m "feat: world status monitor and automatic save backup"
```

---

### Task 6: Finestra (`app`) e avvio

**Files:**
- Create: `dualml/app.py`, `DualML.pyw`, `README.md`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `monitor.Monitor`, `monitor.SaveWatcher`, `monitor.Status` e le costanti di stato, `backups.BackupStore`, `backups.RestoreRefused`, `config.load/save/register`.
- Produces:
  - `class App(tk.Tk)`: `App(mon, watcher, store, cfg, cfg_path, poll_ms: int = 1000)`
    - `refresh() -> None` — un giro: `mon.poll()`, `watcher.check()`, aggiornamento dei testi. Chiamato da un timer `after(poll_ms)`, mai da un altro thread.
    - attributi leggibili dai test: `status_var`, `world_var`, `date_var` (`tk.StringVar`), `roster_list`, `versions_list` (`tk.Listbox`).
  - `main() -> None` in `dualml/app.py`; `DualML.pyw` lo chiama.

Contenuto della finestra, titolo `Dual Master League`:

```
┌ Dual Master League ───────────────────────────────────────────┐
│ Stato:  Master League caricata                                 │
│ Mondo:  AS Roma (master)            Data: 01/08/2026           │
│ [Registra come master] [Registra come slave]                   │
├ Rosa (33) ─────────────────┬ Copie di sicurezza ───────────────┤
│ Mile Svilar      31/08/2029│ 12  26/11 01:13  automatico       │
│ Gianluca Mancini 31/08/2031│ 11  26/11 00:58  manuale          │
│ ...                        │ ...                               │
│                            │ [Copia ora]  [Ripristina]         │
├ Registro ──────────────────┴───────────────────────────────────┤
│ 01:13  Copia automatica n. 12                                  │
└────────────────────────────────────────────────────────────────┘
```

Regole:
- Con stato diverso da `LOADED`: `world_var` e `date_var` mostrano `—`, la rosa è vuota, i pulsanti "Registra" sono disattivati.
- Un mondo già registrato mostra il ruolo tra parentesi; se il club non è registrato mostra `(non registrato)`.
- "Registra come…" chiama `config.register` e salva; un `ValueError` diventa una riga nel registro, non una finestra di errore bloccante.
- "Ripristina" chiede conferma (`messagebox.askyesno`); `RestoreRefused` mostra: `Chiudi il gioco prima di ripristinare.`
- Date in formato `GG/MM/AAAA`; contratto assente → `—`.
- Qualunque eccezione dentro `refresh` finisce nel registro e il timer continua.

- [ ] **Step 1: Scrivi il test che fallisce** in `tests/test_app.py`

```python
import datetime, tkinter, unittest
from dualml import app, blockmap as bm, config, monitor

class StubMonitor:
    def __init__(self, status): self.status = status
    def poll(self): return self.status
    def game_running(self): return self.status.state != monitor.NO_GAME
    def close(self): pass

class StubWatcher:
    def check(self): return None

class StubStore:
    def list(self): return []

class AppTest(unittest.TestCase):
    def make(self, status):
        try:
            a = app.App(StubMonitor(status), StubWatcher(), StubStore(),
                        config.default_config("."), "unused.json", poll_ms=10**9)
        except tkinter.TclError:
            self.skipTest("nessuno schermo disponibile")
        self.addCleanup(a.destroy)
        a.refresh()
        return a

    def test_no_game(self):
        a = self.make(monitor.Status(monitor.NO_GAME))
        self.assertEqual(a.status_var.get(), "gioco non avviato")
        self.assertEqual(a.world_var.get(), "—")
        self.assertEqual(a.roster_list.size(), 0)

    def test_loaded_unregistered(self):
        club = bm.Club(0x001F4023, 125, 35, "AS Roma")
        pl = bm.Player(1195, 47179, "Paulo Dybala", club.token, datetime.date(2030, 8, 31), None)
        a = self.make(monitor.Status(monitor.LOADED, "sconosciuto", club, datetime.date(2026, 8, 1), (pl,)))
        self.assertEqual(a.world_var.get(), "AS Roma (non registrato)")
        self.assertEqual(a.date_var.get(), "01/08/2026")
        self.assertEqual(a.roster_list.size(), 1)
        self.assertIn("31/08/2030", a.roster_list.get(0))

    def test_refresh_survives_monitor_error(self):
        class Boom(StubMonitor):
            def poll(self): raise RuntimeError("x")
        try:
            a = app.App(Boom(monitor.Status(monitor.NO_GAME)), StubWatcher(), StubStore(),
                        config.default_config("."), "unused.json", poll_ms=10**9)
        except tkinter.TclError:
            self.skipTest("nessuno schermo disponibile")
        self.addCleanup(a.destroy)
        a.refresh()   # non deve sollevare
```

- [ ] **Step 2: Verifica che fallisca**

Run: `python -m unittest tests.test_app -v`
Expected: errore di importazione di `app`.

- [ ] **Step 3: Implementa `dualml/app.py` e `DualML.pyw`** secondo schema e regole sopra. `main()` usa come cartella dell'applicazione quella di `DualML.pyw`, con `dualml.json` e `backups\` al suo interno.

- [ ] **Step 4: Verifica che passino tutti i test**

Run: `python -m unittest discover -s tests -v`
Expected: tutti i test, `OK`.

- [ ] **Step 5: Scrivi `README.md`**: cosa fa la fase 1, come si avvia (doppio clic su `DualML.pyw`), dove stanno le copie, che non scrive nel gioco.

- [ ] **Step 6: Verifica sul gioco vero** (la esegue l'utente, seguendo le istruzioni)

1. Avvia `DualML.pyw` a gioco chiuso → `Stato: gioco non avviato`.
2. Avvia il gioco, resta nel menu iniziale → `nessuna Master League caricata`.
3. Carica lo slot 1 → `AS Roma (non registrato)`, data e rosa corrette (33 giocatori).
4. Premi "Registra come master" → `AS Roma (master)`.
5. Salva nel gioco → entro pochi secondi compare una copia `automatico`.
6. Premi "Ripristina" a gioco aperto → messaggio `Chiudi il gioco prima di ripristinare.`
7. Chiudi il gioco → lo stato torna a `gioco non avviato` senza errori.

- [ ] **Step 7: Commit**

```bash
git add dualml/app.py DualML.pyw README.md tests/test_app.py
git commit -m "feat: status window with backups"
```
