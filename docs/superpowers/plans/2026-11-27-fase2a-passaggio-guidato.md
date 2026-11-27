# Fase 2a — Passaggio tra mondi guidato: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Il programma sa quale dei due mondi deve essere giocato (regola "mondo più indietro"), dice all'utente quando salvare e quale slot caricare, e lo avverte se salva nello slot sbagliato.

**Architecture:** Il programma non invia tasti e non scrive in memoria: osserva. Sa che cosa contiene ogni file di salvataggio perché, quando un file cambia mentre un mondo registrato è caricato, associa l'sha256 del file a (ruolo, data). Da questa mappa, dagli sha256 correnti dei due file e dallo stato letto in memoria, una funzione pura calcola il consiglio da mostrare. Niente macchina a stati persistente: dopo un riavvio o un ripristino il consiglio si ricalcola dai file.

**Tech Stack:** Python 3.13, solo libreria standard (`hashlib`, `json`, `zlib`, `winsound`, `tkinter`, `unittest`). Windows 11.

**Spec:** `docs/design.md` (§5.2, §5.3, §5.6, §6 punto 2). Note di decodifica: `docs/re-notes.md`.

**Perché "2a":** `design.md` §6 punto 2 chiede automazione dei tasti *e* ripiego manuale. Il ripiego manuale non dipende da nessuna prova sul gioco e si costruisce ora. L'automazione dipende dalla prova del Task 8; il suo piano (2b) si scrive dopo, e riuserà il consiglio calcolato qui come condizione di avanzamento.

## Global Constraints

- Python 3.13, solo libreria standard. Nessuna dipendenza esterna.
- Nessuna scrittura nella memoria del gioco: maschera di accesso al processo `0x0410`, nessuna API di scrittura.
- Nessun tasto inviato al gioco in questo piano.
- Offset e formati del blocco stanno solo in `dualml/blockmap.py`.
- Testi visibili all'utente in italiano.
- I salvataggi veri (`%USERPROFILE%\Documents\SPGAME\Football Life\2027\save`) si leggono soltanto; si scrivono solo con un ripristino confermato a gioco chiuso.
- I test usano solo cartelle temporanee. Mai modificare `dumps\`, `save_backup\`, i file esistenti di `tools\`, `dualml.json`, `backups\`.
- Test: `unittest`, file `tests/test_<modulo>.py`. Comando completo: `python -W default -m unittest discover -s tests` → `OK`, nessun avviso.
- Commit locali, nessun push, nessun remoto.
- Regola del mondo attivo (`design.md` §5.3): "è attivo il mondo più indietro nel tempo; a parità, la master".
- Nomi dei file di salvataggio: `backups.slot_filename(slot)` → `ML%08d` con `slot - 1`.

## Review Focus

1. **Salvataggio nello slot sbagliato** (Roma salvata nello slot della slave). Atteso: avviso immediato, sonoro, con la via per recuperare lo slot sovrascritto senza perdere l'altro. Test: Task 3 (`test_wrong_slot_is_remembered_as_other_role`), Task 4 (`test_wrong_slot_wins_over_everything`), Task 2 (`test_restore_only_one_file`), Task 6 (`test_wrong_slot_shows_restore_button`).
2. **Salvataggio mentre la data cambia** (l'utente salva e preme subito "avanti"). Atteso: il file non viene associato a una data incerta. Test: Task 3 (`test_date_changed_during_save_is_not_attributed`).
3. **File sostituiti a programma chiuso** (ripristino di una copia vecchia, copia a mano). Atteso: contenuto riconosciuto dall'sha256 se già visto, altrimenti "non rilevato"; mai una data vecchia data per buona. Test: Task 3 (`test_startup_hashes_files_without_events`), Task 4 (`test_unknown_other_slot_asks_to_learn`).
4. **Riavvio del programma o del gioco a metà passaggio.** Atteso: il consiglio riprende dal punto giusto, perché si calcola dai file. Test: Task 4 (`test_no_world_loaded_points_to_target_slot`), Task 6 (`test_state_survives_restart`).
5. **Mondo non registrato o terzo slot caricato.** Atteso: nessuna associazione, nessun consiglio di passaggio sbagliato. Test: Task 3 (`test_unregistered_world_is_not_attributed`), Task 4 (`test_foreign_world_loaded`).
6. **`stato.json` corrotto.** Atteso: rinominato in `.rotto`, tutto "non rilevato", nessun arresto. Test: Task 1 (`test_malformed_file_is_set_aside`).

## File Structure

| File | Responsabilità |
|---|---|
| `dualml/worldstate.py` (nuovo) | Che cosa contiene ogni sha256 visto; lettura e scrittura di `stato.json`. |
| `dualml/slots.py` (nuovo) | Osserva i due file di slot, calcola gli sha256, produce eventi di salvataggio con ruolo e data. |
| `dualml/advisor.py` (nuovo) | Funzione pura: dallo stato al consiglio. Unico posto della regola "mondo più indietro". |
| `dualml/snapshots.py` (nuovo) | Fotografia compressa del blocco di ciascun mondo. |
| `dualml/backups.py` | `hashes`, `find_version`, ripristino di un solo file. |
| `dualml/monitor.py` | `Monitor.read_loaded_block`, `SaveWatcher.is_current_protected`. |
| `dualml/app.py` | Riquadro "Passaggio tra mondi", suono, pulsante di recupero dello slot. |
| `.gitignore` | `stato.json`, `snapshots/`. |
| `README.md` | Uso del passaggio guidato. |
| `tools/keyprobe.py` (nuovo), `docs/re-notes.md` | Prova per l'automazione (Task 8). |

---

### Task 1: Stato dei contenuti (`worldstate`)

**Files:**
- Create: `dualml/worldstate.py`
- Test: `tests/test_worldstate.py`
- Modify: `.gitignore` (aggiungere le righe `stato.json` e `snapshots/`)

**Interfaces:**
- Consumes: niente.
- Produces:
  ```python
  KNOWN_MAX = 60

  @dataclass(frozen=True)
  class Content:
      role: str                 # "master" | "slave"
      date: datetime.date

  @dataclass(frozen=True)
  class State:
      known: tuple[tuple[str, Content], ...] = ()   # (sha256, content), dal più vecchio al più nuovo
      last_good: tuple[tuple[str, str], ...] = ()   # (role, sha256) dell'ultimo file giusto nel proprio slot

  def content_of(state: State, sha256: str | None) -> Content | None
  def last_good_of(state: State, role: str) -> str | None
  def remember(state: State, sha256: str, role: str, date: datetime.date) -> State
  def set_last_good(state: State, role: str, sha256: str) -> State
  def load(path: str) -> State
  def save(state: State, path: str) -> None
  ```
- `remember`: restituisce un nuovo `State`; uno sha256 già presente viene spostato in coda con il nuovo contenuto; oltre `KNOWN_MAX` elimina i più vecchi, mai uno sha256 presente in `last_good`.
- `load`: file mancante → `State()`. File illeggibile o malformato → rinominato `<path>.rotto` → `State()`. Legge con `utf-8-sig`.
- `save`: scrittura atomica (file temporaneo nella stessa cartella, `fsync`, `os.replace`), come `config.save`.
- Formato di `stato.json`:
  ```json
  {"known": [{"sha256": "ab…", "role": "master", "date": "2026-08-04"}],
   "last_good": {"master": "ab…"}}
  ```

- [ ] **Step 1: Scrivere i test (falliscono)**

```python
import datetime, json, os, tempfile, unittest
from dualml import worldstate as ws

D = datetime.date

class WorldStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "stato.json")

    def test_remember_and_lookup(self):
        s = ws.remember(ws.State(), "a" * 64, "master", D(2026, 8, 4))
        self.assertEqual(ws.content_of(s, "a" * 64), ws.Content("master", D(2026, 8, 4)))
        self.assertIsNone(ws.content_of(s, "b" * 64))
        self.assertIsNone(ws.content_of(s, None))

    def test_remember_does_not_change_input(self):
        s0 = ws.State()
        ws.remember(s0, "a" * 64, "master", D(2026, 8, 4))
        self.assertEqual(s0, ws.State())

    def test_same_hash_is_replaced_not_duplicated(self):
        s = ws.remember(ws.State(), "a" * 64, "master", D(2026, 8, 4))
        s = ws.remember(s, "a" * 64, "slave", D(2026, 8, 5))
        self.assertEqual(len(s.known), 1)
        self.assertEqual(ws.content_of(s, "a" * 64).role, "slave")

    def test_oldest_evicted_but_never_last_good(self):
        s = ws.remember(ws.State(), "g" * 64, "master", D(2026, 8, 1))
        s = ws.set_last_good(s, "master", "g" * 64)
        for i in range(ws.KNOWN_MAX + 5):
            s = ws.remember(s, "%064x" % i, "slave", D(2026, 8, 2))
        self.assertEqual(len(s.known), ws.KNOWN_MAX)
        self.assertIsNotNone(ws.content_of(s, "g" * 64))
        self.assertIsNone(ws.content_of(s, "%064x" % 0))

    def test_round_trip(self):
        s = ws.remember(ws.State(), "a" * 64, "master", D(2026, 8, 4))
        s = ws.set_last_good(s, "master", "a" * 64)
        ws.save(s, self.path)
        self.assertEqual(ws.load(self.path), s)
        self.assertEqual(os.listdir(self.tmp.name), ["stato.json"])   # nessun file temporaneo

    def test_missing_file_is_empty(self):
        self.assertEqual(ws.load(self.path), ws.State())

    def test_malformed_file_is_set_aside(self):
        for bad in ("{", "[]", json.dumps({"known": [{"sha256": "x", "role": "boh",
                                                       "date": "2026-08-04"}], "last_good": {}}),
                    json.dumps({"known": [{"sha256": "x", "role": "master", "date": "ieri"}],
                                "last_good": {}})):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(bad)
            self.assertEqual(ws.load(self.path), ws.State())
            self.assertTrue(os.path.exists(self.path + ".rotto"))
            os.remove(self.path + ".rotto")

    def test_bom_file_loads(self):
        ws.save(ws.remember(ws.State(), "a" * 64, "master", D(2026, 8, 4)), self.path)
        data = open(self.path, "rb").read()
        open(self.path, "wb").write(b"\xef\xbb\xbf" + data)
        self.assertEqual(len(ws.load(self.path).known), 1)
```

- [ ] **Step 2:** `python -W default -m unittest tests.test_worldstate -v` → fallisce con `ImportError`.
- [ ] **Step 3:** Implementare `dualml/worldstate.py` secondo le interfacce. Ruoli validi: `config.ROLES`.
- [ ] **Step 4:** Stesso comando → 8 test `OK`.
- [ ] **Step 5:** Aggiungere a `.gitignore` le righe `stato.json` e `snapshots/`. Commit: `feat: world content state file`.

---

### Task 2: Copie: hash per versione e ripristino di un solo slot

**Files:**
- Modify: `dualml/backups.py` (`BackupStore.restore`, due metodi nuovi)
- Test: `tests/test_backups.py`

**Interfaces:**
- Consumes: `BackupStore` esistente.
- Produces:
  ```python
  def hashes(self, number: int) -> dict[str, str] | None      # nome file → sha256; None se la versione manca o ha meta illeggibile
  def find_version(self, name: str, sha256: str) -> int | None  # la versione più recente, non incompleta, che contiene quel file con quell'hash
  def restore(self, number: int, game_running: bool,
              only: tuple[str, ...] | None = None) -> Version
  ```
- `restore` con `only`: tutte le regole attuali restano (rifiuto a gioco aperto, pulizia dei residui, versione incompleta rifiutata, verifica degli hash, copia di sicurezza di **entrambi** i file prima di toccare qualcosa, annullamento). Vengono preparati e sostituiti solo i file elencati in `only`; gli altri non vengono toccati né letti dopo la copia di sicurezza. Un nome in `only` che non è in `version.files` → `ValueError` prima di ogni scrittura. `only=None` o `only=()` → comportamento attuale.

- [ ] **Step 1: Scrivere i test (falliscono).** Nella classe che usa il fixture di `BackupTest` (seguire i metodi d'aiuto già presenti per scrivere e leggere i file di slot):

```python
    def test_hashes_and_find_version(self):
        self.write(0, b"roma-1"); self.write(1, b"fros-1")
        v1 = self.store.create("a")
        self.write(0, b"roma-2")
        v2 = self.store.create("b")
        h1 = self.store.hashes(v1.number)
        self.assertEqual(set(h1), {"ML00000000", "ML00000001"})
        self.assertEqual(self.store.find_version("ML00000001", h1["ML00000001"]), v2.number)  # la più recente
        self.assertEqual(self.store.find_version("ML00000000", h1["ML00000000"]), v1.number)
        self.assertIsNone(self.store.find_version("ML00000000", "0" * 64))
        self.assertIsNone(self.store.hashes(99))

    def test_find_version_skips_incomplete(self):
        self.write(0, b"roma-1"); self.write(1, b"fros-1")
        v1 = self.store.create("a")
        h = self.store.hashes(v1.number)["ML00000000"]
        self.store.mark_incomplete(v1.number)
        self.assertIsNone(self.store.find_version("ML00000000", h))

    def test_restore_only_one_file(self):
        self.write(0, b"roma-1"); self.write(1, b"fros-1")
        v1 = self.store.create("a")
        self.write(0, b"roma-2"); self.write(1, b"ROMA-IN-WRONG-SLOT")
        self.store.restore(v1.number, game_running=False, only=("ML00000001",))
        self.assertEqual(self.read(0), b"roma-2")      # non toccato
        self.assertEqual(self.read(1), b"fros-1")      # recuperato
        safety = self.store.last_safety_version
        self.assertEqual(set(self.store.hashes(safety)), {"ML00000000", "ML00000001"})

    def test_restore_only_unknown_name_refused_before_any_write(self):
        self.write(0, b"roma-1"); self.write(1, b"fros-1")
        v1 = self.store.create("a")
        self.write(1, b"x")
        before = len(self.store.list())
        with self.assertRaises(ValueError):
            self.store.restore(v1.number, game_running=False, only=("ML00000009",))
        self.assertEqual(self.read(1), b"x")
        self.assertEqual(len(self.store.list()), before)
```

- [ ] **Step 2:** `python -W default -m unittest tests.test_backups -v` → i quattro test nuovi falliscono.
- [ ] **Step 3:** Implementare. Nel ciclo di preparazione e in quello di sostituzione usare `names = only or version.files`.
- [ ] **Step 4:** Stesso comando → tutto `OK`, compresi i test di annullamento esistenti.
- [ ] **Step 5:** Commit: `feat: version hashes and single-slot restore`.

---

### Task 3: Osservazione degli slot (`slots`)

**Files:**
- Create: `dualml/slots.py`
- Modify: `dualml/monitor.py` (`SaveWatcher.is_current_protected`)
- Test: `tests/test_slots.py`, `tests/test_monitor.py`

**Interfaces:**
- Consumes: `monitor.Status`, `monitor.LOADED`, `config.ROLES`, `worldstate.State/remember/set_last_good`.
- Produces:
  ```python
  @dataclass(frozen=True)
  class SlotEvent:
      role: str                         # ruolo proprietario dello slot il cui file è cambiato
      name: str                         # nome del file, es. "ML00000001"
      sha256: str
      loaded_role: str | None           # mondo caricato durante il salvataggio; None se non attribuibile
      date: datetime.date | None        # data di quel mondo; None se non attribuibile

  class SlotTracker:
      def __init__(self, paths: dict[str, str], hasher=None)   # ruolo → percorso del file; hasher(path) -> sha256
      current: dict[str, str | None]    # ruolo → sha256 del file all'ultimo controllo stabile; None se manca o sta cambiando
      def check(self, status: monitor.Status | None) -> list[SlotEvent]

  def apply(state: worldstate.State, event: SlotEvent) -> worldstate.State

  # monitor.py
  def is_current_protected(self) -> bool     # SaveWatcher: i file come sono ora hanno già una copia e non c'è errore
  ```
- Regole di `SlotTracker.check`:
  - Primo controllo: calcola lo sha256 dei file presenti, riempie `current`, nessun evento.
  - Firma del file = `(dimensione, mtime_ns)`. Quando la firma cambia: `current[ruolo] = None`; si memorizza il mondo caricato in quell'istante (`status.role`, `status.date`) se `status.state == LOADED`, `status.role in config.ROLES` e `status.date` non è `None`; altrimenti si memorizza "nessuno".
  - Quando la firma resta uguale per due controlli consecutivi dopo un cambio: calcola lo sha256, aggiorna `current`, produce un `SlotEvent`. `loaded_role`/`date` sono valorizzati solo se il mondo caricato **ora** ha lo stesso ruolo e la stessa data memorizzati all'inizio del cambio; altrimenti `None`/`None`.
  - Se la firma cambia di nuovo prima di stabilizzarsi, resta valido il mondo memorizzato al **primo** cambio.
  - `OSError` durante lo hash: `current` resta `None`, si riprova al controllo successivo, nessun evento.
  - File mancante: `current[ruolo] = None`, nessun evento.
- `apply`: se `event.loaded_role` è `None` restituisce lo stato invariato. Altrimenti `remember(sha256, loaded_role, date)`; se `loaded_role == event.role` anche `set_last_good(role, sha256)`.
- `is_current_protected`: `True` quando la firma corrente dei file è uguale a `_handled` e `last_error is None`.

- [ ] **Step 1: Scrivere i test (falliscono).** `tests/test_slots.py`:

```python
import datetime, os, tempfile, unittest
from dualml import blockmap, monitor, slots, worldstate as ws

D = datetime.date
ROMA = blockmap.Club(0x1F4023, 125, 35, "AS Roma")

def loaded(role, date):
    return monitor.Status(monitor.LOADED, role=role, club=ROMA, date=date)

class SlotTrackerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = {"master": os.path.join(self.tmp.name, "ML00000000"),
                      "slave": os.path.join(self.tmp.name, "ML00000001")}
        self.n = 0
        self.write("master", b"m0"); self.write("slave", b"s0")
        self.t = slots.SlotTracker(self.paths)

    def write(self, role, data):
        self.n += 1                      # mtime sempre diverso, anche a pari dimensione
        with open(self.paths[role], "wb") as f:
            f.write(data)
        os.utime(self.paths[role], ns=(self.n * 10**9, self.n * 10**9))

    def test_startup_hashes_files_without_events(self):
        self.assertEqual(self.t.check(None), [])
        self.assertEqual(len(self.t.current["master"]), 64)
        self.assertNotEqual(self.t.current["master"], self.t.current["slave"])

    def test_save_is_attributed_after_two_stable_checks(self):
        st = loaded("master", D(2026, 8, 4))
        self.t.check(st)
        self.write("master", b"m1")
        self.assertEqual(self.t.check(st), [])
        self.assertIsNone(self.t.current["master"])          # sta cambiando
        ev = self.t.check(st)
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0].role, ev[0].name, ev[0].loaded_role, ev[0].date),
                         ("master", "ML00000000", "master", D(2026, 8, 4)))
        self.assertEqual(self.t.current["master"], ev[0].sha256)
        self.assertEqual(self.t.check(st), [])               # una volta sola

    def test_date_changed_during_save_is_not_attributed(self):
        self.t.check(loaded("master", D(2026, 8, 4)))
        self.write("master", b"m1")
        self.t.check(loaded("master", D(2026, 8, 4)))
        ev = self.t.check(loaded("master", D(2026, 8, 7)))
        self.assertEqual((ev[0].loaded_role, ev[0].date), (None, None))

    def test_unregistered_world_is_not_attributed(self):
        st = loaded("sconosciuto", D(2026, 8, 4))
        self.t.check(st); self.write("master", b"m1"); self.t.check(st)
        ev = self.t.check(st)
        self.assertEqual((ev[0].loaded_role, ev[0].date), (None, None))

    def test_change_with_no_world_loaded_is_not_attributed(self):
        st = monitor.Status(monitor.NO_GAME)
        self.t.check(st); self.write("slave", b"s1"); self.t.check(st)
        ev = self.t.check(st)
        self.assertEqual((ev[0].role, ev[0].loaded_role), ("slave", None))

    def test_wrong_slot_event_names_slot_and_loaded_world(self):
        st = loaded("master", D(2026, 8, 4))
        self.t.check(st); self.write("slave", b"roma!"); self.t.check(st)
        ev = self.t.check(st)
        self.assertEqual((ev[0].role, ev[0].loaded_role), ("slave", "master"))

    def test_first_change_decides_when_file_keeps_changing(self):
        self.t.check(loaded("master", D(2026, 8, 4)))
        self.write("master", b"m1"); self.t.check(loaded("master", D(2026, 8, 4)))
        self.write("master", b"m2"); self.t.check(loaded("master", D(2026, 8, 4)))
        ev = self.t.check(loaded("master", D(2026, 8, 4)))
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0].loaded_role, "master")

    def test_hash_error_is_retried(self):
        calls = []
        def hasher(path):
            calls.append(path)
            if len(calls) == 3:                 # i primi due sono l'avvio
                raise OSError("locked")
            return "%064x" % len(calls)
        t = slots.SlotTracker(self.paths, hasher=hasher)
        st = loaded("master", D(2026, 8, 4))
        t.check(st); self.write("master", b"m1"); t.check(st)
        self.assertEqual(t.check(st), [])       # hash fallito
        self.assertIsNone(t.current["master"])
        self.assertEqual(len(t.check(st)), 1)   # riprovato

    def test_missing_file(self):
        os.remove(self.paths["slave"])
        t = slots.SlotTracker(self.paths)
        self.assertEqual(t.check(None), [])
        self.assertIsNone(t.current["slave"])

class ApplyTest(unittest.TestCase):
    def test_right_slot_sets_last_good(self):
        e = slots.SlotEvent("master", "ML00000000", "a" * 64, "master", D(2026, 8, 4))
        s = slots.apply(ws.State(), e)
        self.assertEqual(ws.content_of(s, "a" * 64), ws.Content("master", D(2026, 8, 4)))
        self.assertEqual(ws.last_good_of(s, "master"), "a" * 64)

    def test_wrong_slot_is_remembered_as_other_role(self):
        e = slots.SlotEvent("slave", "ML00000001", "b" * 64, "master", D(2026, 8, 4))
        s = slots.apply(ws.State(), e)
        self.assertEqual(ws.content_of(s, "b" * 64).role, "master")
        self.assertIsNone(ws.last_good_of(s, "slave"))

    def test_unattributed_event_changes_nothing(self):
        e = slots.SlotEvent("slave", "ML00000001", "b" * 64, None, None)
        self.assertEqual(slots.apply(ws.State(), e), ws.State())
```

In `tests/test_monitor.py`, accanto ai test di `SaveWatcher` esistenti (stesso fixture):

```python
    def test_is_current_protected(self):
        w = self.make_watcher()                      # come negli altri test della classe
        w.check(); self.assertFalse(w.is_current_protected())
        w.check(); self.assertTrue(w.is_current_protected())     # copia iniziale fatta
        self.touch(0)                                # il file cambia
        self.assertFalse(w.is_current_protected())
```

- [ ] **Step 2:** `python -W default -m unittest tests.test_slots tests.test_monitor -v` → i test nuovi falliscono.
- [ ] **Step 3:** Implementare `dualml/slots.py` e `SaveWatcher.is_current_protected`. Hasher predefinito: sha256 a blocchi da 1 MiB.
- [ ] **Step 4:** Stesso comando → `OK`.
- [ ] **Step 5:** Commit: `feat: slot tracker with save attribution`.

---

### Task 4: Il consiglio (`advisor`)

**Files:**
- Create: `dualml/advisor.py`
- Test: `tests/test_advisor.py`

**Interfaces:**
- Consumes: `config.Config`, `config.ROLES`, `worldstate.State/content_of/Content`, `monitor.Status/LOADED`.
- Produces:
  ```python
  UNREGISTERED = "registra"     # manca la registrazione di un mondo
  WRONG_SLOT = "slot_sbagliato"
  FOREIGN = "estraneo"          # caricato un mondo non registrato
  WAIT = "attesa"               # dato non ancora leggibile
  PLAY = "gioca"
  SAVE = "salva"
  WAIT_COPY = "attendi_copia"
  LOAD = "carica"
  LEARN = "rileva"              # slot dal contenuto sconosciuto

  @dataclass(frozen=True)
  class Advice:
      kind: str
      text: str                 # frase italiana da mostrare
      role: str = ""            # mondo a cui si riferisce (slot da caricare, da salvare, da recuperare)

  def target_role(master_date: datetime.date, slave_date: datetime.date) -> str
  def advise(cfg: config.Config, state: worldstate.State,
             current: dict[str, str | None], status: monitor.Status | None,
             protected: bool) -> Advice
  ```
- `target_role`: `"slave"` se `slave_date < master_date`, altrimenti `"master"`.
- Regole di `advise`, nell'ordine (vince la prima che vale). `O` è l'altro ruolo rispetto a `L`; "contenuto di R" = `content_of(state, current.get(R))`:
  1. Un mondo ha `club_token is None` → `UNREGISTERED`, testo `Registra entrambi i mondi: carica ogni slot e premi il pulsante di registrazione.`
  2. Per `R` in `("master", "slave")`: il contenuto di R esiste e ha ruolo diverso da R → `WRONG_SLOT`, `role=R`, testo `ATTENZIONE: lo slot {slot R} contiene {club dell'altro}, non {club R}. Salva subito {club dell'altro} nello slot {slot dell'altro}, poi chiudi il gioco e recupera lo slot {slot R}.`
  3. `status` è `LOADED` con ruolo non in `config.ROLES` → `FOREIGN`, testo `Il mondo caricato non è registrato: non viene seguito.`
  4. `status` è `LOADED` con ruolo `L`:
     - `status.date is None` → `WAIT`, testo `Lettura della data in corso…`
     - `salvato` = contenuto di L == `Content(L, status.date)`.
     - Contenuto di O sconosciuto: se non `salvato` → `SAVE`, `role=L`, testo `Salva nello slot {slot L}.`; se non `protected` → `WAIT_COPY`; altrimenti `LEARN`, `role=O`, testo `Slot {slot O} non ancora rilevato: torna al menu principale, carica lo slot {slot O} e salvalo subito nello stesso slot.`
     - Altrimenti `t = target_role(...)` con la data **viva** di L (`status.date`) e la data del contenuto di O.
     - `t == L` → `PLAY`, `role=L`, testo `Gioca con {club L}.`
     - `t == O`: se non `salvato` → `SAVE`, `role=L`, testo `Passaggio a {club O}: salva nello slot {slot L}.`; se non `protected` → `WAIT_COPY`, `role=L`, testo `Attendo la copia di sicurezza…`; altrimenti `LOAD`, `role=O`, testo `Passaggio: torna al menu principale e carica lo slot {slot O} ({club O}).`
  5. Nessun mondo caricato (`status` è `None` o altro stato): se un contenuto è sconosciuto → `LEARN` per il primo ruolo sconosciuto (master prima), testo `Slot {slot} non ancora rilevato: caricalo e salvalo subito nello stesso slot.`; altrimenti `LOAD`, `role=t`, testo `Carica lo slot {slot t} ({club t}).` con `t = target_role` sulle date dei due contenuti.
- Nomi dei club: `cfg.master.club_name`, `cfg.slave.club_name`.
- **Correzioni dopo la revisione del Task 4** (lacune di questo elenco, prevalgono su quanto sopra):
  - La regola 5 vale solo con `status` `None`, `NO_GAME` o `NO_ML`. Ogni altro stato non caricato (`NO_ACCESS`, `NO_LIST`, `BAD_LAYOUT`) → `BLIND = "cieco"`, testo `Stato del gioco non leggibile: nessun consiglio finché non torna leggibile.` Nel gioco potrebbe esserci un mondo con progressi non salvati.
  - Regola 4, subito dopo `WAIT`: se il contenuto dello slot di L ha ruolo L e data **successiva** a `status.date` → `OLD_SAVE = "vecchio"`, `role=L`: è stato caricato un salvataggio più vecchio di quello nello slot; mai consigliare di salvarci sopra.
  - `status is None` → `BLIND`, non regola 5: la finestra passa `None` quando la lettura del gioco fallisce.
  - Regola 2, la coda del testo segue un principio: nello stato "slot sbagliato" si dice "salva" solo se i file correnti hanno già una copia (`protected`) e il salvataggio non sostituisce nulla di più recente. Slot R contiene il mondo X; prima regola che vale:
    1. mondo registrato caricato e `protected` falso → `Non salvare ancora: attendi la copia di sicurezza.`
    2. X caricato, e lo slot di X è sconosciuto oppure contiene X più vecchio della data viva → `Salva subito {club X} nello slot {slot X}, poi chiudi il gioco e recupera lo slot {slot R}.`
    3. R caricato, non più vecchio dell'ultimo file buono di R, e la copia di X finita nello slot R è superflua (lo slot di X contiene X almeno altrettanto recente) → `Salva subito {club R} nello slot {slot R}: lo rimette a posto.`
    4. gioco non avviato → `Recupera lo slot {slot R}.`
    5. tutto il resto (scambio dei due slot compreso) → `Non salvare nello slot {slot R}. Chiudi il gioco e recupera lo slot {slot R}.`
  - `WAIT_COPY` ha sempre `role=L`. Nome di club vuoto → `slot {n}`.
  - Limite accettato: "salvato" confronta solo la data. Modifiche fatte nello stesso giorno di gioco dopo il salvataggio non si vedono; chi carica l'altro slot senza risalvare le perde, come in ogni gioco.

- [ ] **Step 1: Scrivere i test (falliscono)**

```python
import datetime, unittest
from dualml import advisor as ad, blockmap, config, monitor, worldstate as ws

D = datetime.date
A, B, X = "a" * 64, "b" * 64, "c" * 64
CFG = config.Config("save", "bk",
                    config.World(1, 0x1F4023, "AS Roma"),
                    config.World(2, 0x04228019, "Frosinone"))
CUR = {"master": A, "slave": B}

def state(master_date, slave_date):
    s = ws.remember(ws.State(), A, "master", master_date)
    return ws.remember(s, B, "slave", slave_date)

def loaded(role, date):
    return monitor.Status(monitor.LOADED, role=role,
                          club=blockmap.Club(1, 1, 1, "x"), date=date)

class TargetRoleTest(unittest.TestCase):
    def test_rule(self):
        self.assertEqual(ad.target_role(D(2026, 8, 4), D(2026, 8, 1)), "slave")
        self.assertEqual(ad.target_role(D(2026, 8, 1), D(2026, 8, 4)), "master")
        self.assertEqual(ad.target_role(D(2026, 8, 4), D(2026, 8, 4)), "master")   # parità

class AdviseTest(unittest.TestCase):
    def test_unregistered_pair(self):
        cfg = config.Config("s", "b", config.World(1, 0x1F4023, "AS Roma"), config.World(2))
        self.assertEqual(ad.advise(cfg, ws.State(), CUR, None, True).kind, ad.UNREGISTERED)

    def test_play_when_loaded_world_is_behind_or_tied_master(self):
        a = ad.advise(CFG, state(D(2026, 8, 1), D(2026, 8, 1)), CUR, loaded("master", D(2026, 8, 1)), True)
        self.assertEqual((a.kind, a.role), (ad.PLAY, "master"))
        self.assertIn("AS Roma", a.text)

    def test_switch_asks_to_save_first(self):
        a = ad.advise(CFG, state(D(2026, 8, 1), D(2026, 8, 1)), CUR, loaded("master", D(2026, 8, 4)), True)
        self.assertEqual((a.kind, a.role), (ad.SAVE, "master"))
        self.assertIn("slot 1", a.text)

    def test_switch_waits_for_copy_then_asks_to_load(self):
        s = state(D(2026, 8, 4), D(2026, 8, 1))             # master già salvata al 4/8
        st = loaded("master", D(2026, 8, 4))
        self.assertEqual(ad.advise(CFG, s, CUR, st, False).kind, ad.WAIT_COPY)
        a = ad.advise(CFG, s, CUR, st, True)
        self.assertEqual((a.kind, a.role), (ad.LOAD, "slave"))
        self.assertIn("slot 2", a.text); self.assertIn("Frosinone", a.text)

    def test_slave_tied_with_master_must_switch_back(self):
        a = ad.advise(CFG, state(D(2026, 8, 4), D(2026, 8, 4)), CUR, loaded("slave", D(2026, 8, 4)), True)
        self.assertEqual((a.kind, a.role), (ad.LOAD, "master"))

    def test_slave_behind_plays(self):
        a = ad.advise(CFG, state(D(2026, 8, 4), D(2026, 8, 1)), CUR, loaded("slave", D(2026, 8, 2)), True)
        self.assertEqual(a.kind, ad.PLAY)

    def test_no_world_loaded_points_to_target_slot(self):
        s = state(D(2026, 8, 4), D(2026, 8, 1))
        for st in (None, monitor.Status(monitor.NO_GAME), monitor.Status(monitor.NO_ML)):
            a = ad.advise(CFG, s, CUR, st, True)
            self.assertEqual((a.kind, a.role), (ad.LOAD, "slave"))

    def test_unknown_other_slot_asks_to_learn(self):
        s = ws.remember(ws.State(), A, "master", D(2026, 8, 1))
        st = loaded("master", D(2026, 8, 1))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, st, True)
        self.assertEqual((a.kind, a.role), (ad.LEARN, "slave"))
        a = ad.advise(CFG, s, {"master": A, "slave": None}, None, True)
        self.assertEqual((a.kind, a.role), (ad.LEARN, "slave"))
        a = ad.advise(CFG, ws.State(), {"master": X, "slave": X}, None, True)
        self.assertEqual((a.kind, a.role), (ad.LEARN, "master"))            # master prima

    def test_unknown_other_slot_saves_loaded_world_first(self):
        s = ws.remember(ws.State(), A, "master", D(2026, 8, 1))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, loaded("master", D(2026, 8, 4)), True)
        self.assertEqual((a.kind, a.role), (ad.SAVE, "master"))

    def test_wrong_slot_wins_over_everything(self):
        s = ws.remember(state(D(2026, 8, 1), D(2026, 8, 1)), X, "master", D(2026, 8, 4))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, loaded("master", D(2026, 8, 4)), True)
        self.assertEqual((a.kind, a.role), (ad.WRONG_SLOT, "slave"))
        self.assertIn("slot 2", a.text); self.assertIn("AS Roma", a.text)

    def test_foreign_world_loaded(self):
        a = ad.advise(CFG, state(D(2026, 8, 1), D(2026, 8, 1)), CUR, loaded("sconosciuto", D(2026, 8, 9)), True)
        self.assertEqual(a.kind, ad.FOREIGN)

    def test_date_not_readable_yet(self):
        a = ad.advise(CFG, state(D(2026, 8, 1), D(2026, 8, 1)), CUR, loaded("master", None), True)
        self.assertEqual(a.kind, ad.WAIT)
```

- [ ] **Step 2:** `python -W default -m unittest tests.test_advisor -v` → `ImportError`.
- [ ] **Step 3:** Implementare `dualml/advisor.py`. Funzioni pure, nessun accesso a file o processi.
- [ ] **Step 4:** Stesso comando → `OK`.
- [ ] **Step 5:** Commit: `feat: world switch advisor`.

---

### Task 5: Fotografie del blocco (`snapshots`)

**Files:**
- Create: `dualml/snapshots.py`
- Modify: `dualml/monitor.py` (`Monitor.read_loaded_block`)
- Test: `tests/test_snapshots.py`, `tests/test_monitor.py`

**Interfaces:**
- Consumes: `blockmap.SIZE`, `blockmap.is_consistent`.
- Produces:
  ```python
  # snapshots.py
  @dataclass(frozen=True)
  class SnapshotInfo:
      role: str
      date: datetime.date
      save_sha256: str          # sha256 del file di salvataggio a cui corrisponde
      taken: datetime.datetime

  class SnapshotStore:
      def __init__(self, root: str)
      def save(self, role: str, block: bytes, date: datetime.date, save_sha256: str) -> SnapshotInfo
      def info(self, role: str) -> SnapshotInfo | None
      def load(self, role: str) -> tuple[bytes, SnapshotInfo] | None

  # monitor.py
  def read_loaded_block(self) -> bytes | None     # Monitor
  ```
- File: `<root>\<role>.bin.z` (zlib livello 1) e `<root>\<role>.json` (`role`, `date`, `save_sha256`, `taken`, `size`, `block_sha256`). Scrittura: prima il `.bin.z` poi il `.json`, ciascuno con file temporaneo e `os.replace`.
- `save`: `ValueError` se `role` non è in `config.ROLES` o `len(block) != blockmap.SIZE`.
- `load`/`info`: `None` se un file manca, il JSON è malformato, la dimensione o `block_sha256` non tornano. Mai un'eccezione per dati corrotti.
- `Monitor.read_loaded_block`: legge alla base in cache; restituisce il blocco solo se `is_consistent`; `None` se non c'è base, la lettura fallisce o il blocco non è coerente. Non fa ricerche e non cambia la cache.

- [ ] **Step 1: Scrivere i test (falliscono).** `tests/test_snapshots.py`:

```python
import datetime, os, tempfile, unittest
from dualml import blockmap, snapshots

D = datetime.date

class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = snapshots.SnapshotStore(os.path.join(self.tmp.name, "snapshots"))
        self.block = bytes(range(256)) * (blockmap.SIZE // 256)

    def test_round_trip(self):
        info = self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        data, got = self.store.load("master")
        self.assertEqual(data, self.block)
        self.assertEqual(got, info)
        self.assertEqual((got.role, got.date, got.save_sha256), ("master", D(2026, 8, 4), "a" * 64))
        self.assertEqual(self.store.info("master"), info)
        self.assertIsNone(self.store.load("slave"))
        self.assertLess(os.path.getsize(os.path.join(self.store.root, "master.bin.z")), blockmap.SIZE)

    def test_overwrite_keeps_latest_and_no_temp_files(self):
        self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        self.store.save("master", self.block, D(2026, 8, 7), "b" * 64)
        self.assertEqual(self.store.info("master").date, D(2026, 8, 7))
        self.assertEqual(sorted(os.listdir(self.store.root)), ["master.bin.z", "master.json"])

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            self.store.save("master", b"short", D(2026, 8, 4), "a" * 64)
        with self.assertRaises(ValueError):
            self.store.save("boh", self.block, D(2026, 8, 4), "a" * 64)

    def test_corrupt_data_gives_none(self):
        self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        with open(os.path.join(self.store.root, "master.bin.z"), "r+b") as f:
            f.seek(100); f.write(b"\x00\x00\x00\x00")
        self.assertIsNone(self.store.load("master"))
        with open(os.path.join(self.store.root, "master.json"), "w") as f:
            f.write("{")
        self.assertIsNone(self.store.info("master"))
```

In `tests/test_monitor.py`, con il doppio di processo già usato dai test `StaleBaseTest`:

```python
    def test_read_loaded_block(self):
        m, proc = self.make_monitor(found=[0x1000], blocks={0x1000: self.loaded_block})
        self.assertIsNone(m.read_loaded_block())          # nessuna base prima del primo poll
        m.poll()
        self.assertEqual(m.read_loaded_block(), self.loaded_block)
        finds = proc.finds
        proc.blocks[0x1000] = self.template_block         # non più coerente
        self.assertIsNone(m.read_loaded_block())
        self.assertEqual(proc.finds, finds)                # nessuna ricerca
```
(adattare i nomi `make_monitor`, `loaded_block`, `template_block`, `finds` a quelli presenti nel file).

- [ ] **Step 2:** `python -W default -m unittest tests.test_snapshots tests.test_monitor -v` → i test nuovi falliscono.
- [ ] **Step 3:** Implementare.
- [ ] **Step 4:** Stesso comando → `OK`.
- [ ] **Step 5:** Commit: `feat: block snapshots per world`.

---

### Task 6: Finestra: riquadro "Passaggio tra mondi"

**Files:**
- Modify: `dualml/app.py`, `README.md`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: tutto ciò che producono i Task 1–5.
- Produces:
  ```python
  class App(tk.Tk):
      def __init__(self, mon, watcher, store, cfg, cfg_path, poll_ms: int = 1000, *,
                   tracker=None, state=None, state_path: str | None = None,
                   snaps=None, notify=None)
      advice_var: tk.StringVar            # testo del consiglio
      world_vars: dict[str, tk.StringVar] # ruolo → riga del mondo
      recover_btn: ttk.Button             # "Recupera slot"
  ```
- Con `tracker=None` il riquadro non viene costruito e la finestra si comporta come oggi (i test esistenti restano validi senza modifiche).
- Riquadro `ttk.LabelFrame` "Passaggio tra mondi", tra la parte alta e le liste:
  - una riga per ruolo: `Master: AS Roma — slot 1 — salvata al 04/08/2026`; data sconosciuta → `non rilevata`; mondo non registrato → `Master: non registrato`; contenuto di un altro ruolo → `contiene Frosinone`;
  - il consiglio in grassetto (`advice_var`);
  - pulsante `Recupera slot`, visibile solo con consiglio `WRONG_SLOT`.
- In `refresh`, dopo il poll e dopo `watcher.check()`:
  1. `events = tracker.check(self._status)`;
  2. per ogni evento: `state = slots.apply(state, event)`; se lo stato è cambiato, `worldstate.save(state, state_path)`; riga di registro `Salvataggio rilevato: {club} al {data} nello slot {n}.` oppure, se non attribuito, `Lo slot {n} è cambiato: contenuto non rilevato.`;
  3. per ogni evento attribuito con `loaded_role == role`: `block = mon.read_loaded_block()`; se non è `None` e `blockmap.current_date(block) == event.date`, `snaps.save(role, block, event.date, event.sha256)`; un errore viene scritto nel registro e non interrompe il refresh;
  4. `advice = advisor.advise(cfg, state, tracker.current, self._status, watcher.is_current_protected())`; aggiornare riquadro e pulsante.
- Suono: quando `advice.kind` cambia rispetto al refresh precedente e diventa `SAVE`, `LOAD` o `WRONG_SLOT`, chiamare `notify(advice.kind)`. `notify` predefinito: `winsound.MessageBeep(winsound.MB_ICONHAND)` per `WRONG_SLOT`, `winsound.MessageBeep(winsound.MB_ICONASTERISK)` per gli altri; un'eccezione del suono viene ignorata. Anche il cambio di consiglio va nel registro, una volta.
- `Recupera slot`: `number = store.find_version(nome del file di advice.role, worldstate.last_good_of(state, advice.role))`. Se `None` → messaggio `Nessuna copia contiene lo slot {n} com'era prima.` Altrimenti conferma `Recuperare lo slot {n} ({club}) dalla copia n. {N}? L'altro slot non viene toccato.` e poi `store.restore(number, mon.game_running(), only=(nome,))` con la stessa gestione degli errori di `_restore` (riusarla, non copiarla); a esito buono `watcher.mark_current_as_handled()`.
- `main()`: `state_path = <APP_DIR>\stato.json`; `SlotTracker({"master": percorso slot master, "slave": percorso slot slave})`; `SnapshotStore(<APP_DIR>\snapshots)`.
- Dopo una registrazione riuscita (`_register_world`) il consiglio si ricalcola al refresh successivo con il nuovo `cfg`.
- `README.md`: sezione "Passaggio tra mondi" con la preparazione (caricare lo slot 1, registrare master, salvare nello slot 1; caricare lo slot 2, registrare slave, salvare nello slot 2), il significato dei consigli e il recupero dello slot.

- [ ] **Step 1: Scrivere i test (falliscono).** Seguire il modo in cui `tests/test_app.py` costruisce `App` con i doppi (`StubMonitor`, `StubWatcher`, `StubStore`), aggiungendo ai doppi `is_current_protected`, `read_loaded_block`, `find_version` dove servono. Casi e asserzioni:

| Test | Situazione | Asserzioni |
|---|---|---|
| `test_panel_absent_without_tracker` | `App(...)` senza `tracker` | `hasattr(a, "advice_var")` è `False`; `a.refresh()` non solleva |
| `test_advice_shown` | stato e tracker tali da dare `SAVE` | `"salva nello slot 1"` in `a.advice_var.get().lower()` |
| `test_world_lines` | master nota al 4/8, slave non rilevata | `"04/08/2026"` nella riga master; `"non rilevata"` nella riga slave |
| `test_event_updates_state_and_file` | il tracker restituisce un evento attribuito | `worldstate.load(state_path)` contiene lo sha256; registro con `Salvataggio rilevato` |
| `test_snapshot_taken_on_right_slot_save` | evento con `loaded_role == role`, blocco con la stessa data | `snaps.saved == [("master", D(2026, 8, 4), sha)]` |
| `test_no_snapshot_on_wrong_slot_or_date_mismatch` | evento nello slot sbagliato; poi blocco con data diversa | `snaps.saved == []` |
| `test_snapshot_error_does_not_break_refresh` | `snaps.save` solleva `OSError` | consiglio comunque aggiornato; registro con l'errore |
| `test_notify_once_per_change` | due refresh con `SAVE`, poi `LOAD` | `notified == [advisor.SAVE, advisor.LOAD]` |
| `test_wrong_slot_shows_restore_button` | consiglio `WRONG_SLOT` | `a.recover_btn.winfo_manager() != ""`; con `PLAY` è `""` |
| `test_recover_calls_single_slot_restore` | conferma accettata, `find_version` → 7 | `store.restored == [(7, False, ("ML00000001",))]`; `watcher.marked` è `True` |
| `test_recover_without_version` | `find_version` → `None` | nessun ripristino; messaggio `Nessuna copia contiene` |
| `test_recover_refused_while_game_runs` | `store.restore` solleva `RestoreRefused` | messaggio `Chiudi il gioco prima di ripristinare.` |
| `test_state_survives_restart` | salvare lo stato, costruire una seconda `App` con `worldstate.load` | stesso consiglio della prima |

- [ ] **Step 2:** `python -W default -m unittest tests.test_app -v` → i test nuovi falliscono.
- [ ] **Step 3:** Implementare in `dualml/app.py`. Il codice del riquadro va in metodi propri (`_build_switch_panel`, `_update_switch`, `_recover_slot`), non dentro `refresh`.
- [ ] **Step 4:** `python -W default -m unittest discover -s tests` → `OK`, nessun avviso.
- [ ] **Step 5:** Aggiornare `README.md`. Commit: `feat: guided world switch panel`.

---

### Task 7: Prova sul gioco vero (passaggio guidato)

Serve il PC libero e il gioco aperto. Chi esegue legge lo stato da sé (`dualml.monitor`, `stato.json`, `backups\`); all'utente si chiedono solo le azioni dentro il gioco. Slot di prova: 1 (Roma) e 2 (Frosinone). Prima di cominciare: `Copia ora`, e annotare il numero della copia.

- [ ] **Step 1:** Avviare DualML da terminale amministratore. A gioco chiuso atteso: `Slot 1 non ancora rilevato: caricalo e salvalo subito nello stesso slot.`
- [ ] **Step 2:** Caricare lo slot 1, salvare nello slot 1. Atteso: `Salvataggio rilevato: AS Roma al … nello slot 1`, riga master con la data, `snapshots\master.bin.z` presente, consiglio che chiede lo slot 2.
- [ ] **Step 3:** Tornare al menu, caricare lo slot 2, registrare slave, salvare nello slot 2. Atteso: entrambe le righe con data; consiglio coerente con la regola.
- [ ] **Step 4:** Nel mondo indicato da `Gioca con …`, premere "avanti" fino alla fermata. Atteso: suono, `Passaggio a …: salva nello slot N.` Salvare: `Attendo la copia…` poi `Passaggio: torna al menu principale e carica lo slot M`.
- [ ] **Step 5:** Caricare l'altro slot. Atteso: `Gioca con …`. Ripetere un passaggio nell'altro senso.
- [ ] **Step 6 (slot sbagliato):** salvare il mondo caricato nello slot dell'altro. Atteso: suono di errore, `ATTENZIONE: lo slot …`, pulsante `Recupera slot`. Salvare nello slot giusto, chiudere il gioco, `Recupera slot`, confermare. Verificare con sha256 che lo slot recuperato è tornato uguale alla copia e che l'altro non è cambiato.
- [ ] **Step 7:** Chiudere e riaprire DualML a metà di un passaggio. Atteso: stesso consiglio di prima.
- [ ] **Step 8:** Annotare in `docs/re-notes.md`: se il caricamento di uno slot modifica il file (se sì, il file risulterebbe "non rilevato" dopo ogni caricamento: è un difetto da correggere prima di chiudere il task); quanto dura un salvataggio; se durante "avanti" il gioco scrive i file.
- [ ] **Step 9:** Correggere quanto emerso con commit successivi; suite completa `OK`.

---

### Task 8: Prova per l'automazione dei tasti (porta d'ingresso del piano 2b)

Nessun codice di prodotto. Serve il PC libero per 15–30 minuti: i tasti vanno alla finestra in primo piano. Si lavora sullo slot 3 (prova) o su una coppia di slot copiata prima con `Copia ora`.

**Files:**
- Create: `tools/keyprobe.py` (invio di un tasto con `SendInput` a codice di scansione, solo se la finestra in primo piano ha titolo `SP Football Life 2027`; uso: `python -I keyprobe.py <tasto> [ripetizioni] [pausa_ms]`)
- Modify: `docs/re-notes.md` (sezione "Automazione dei tasti")

Domande a cui la prova deve rispondere, con il metodo:

- [ ] **Step 1 — Il gioco accetta tasti simulati?** Nel menu principale inviare freccia giù con `keyprobe.py` e confrontare due catture dello schermo. Ripetere con il controller PS5 collegato e scollegato (`sys.ini` ha `Controller=ps5`). Se la tastiera simulata non funziona: provare `keybd_event` e i codici virtuali; annotare l'esito. Se nessun metodo della libreria standard funziona, il piano 2b non si scrive e il prodotto resta il passaggio guidato.
- [ ] **Step 2 — Percorsi dei menu.** Annotare la sequenza esatta di tasti per: menu della Master League → salvataggio → scelta dello slot → conferma di sovrascrittura; uscita al menu principale; menu principale → Master League → carica → scelta dello slot. Annotare dove il cursore parte ogni volta (posizione ricordata o fissa).
- [ ] **Step 3 — Segnali in memoria.** Con `dualml.monitor` in ciclo: quando si esce al menu principale il blocco torna "modello vuoto"? Dopo quanto dal comando di caricamento il blocco è coerente con il nuovo club? Cercare con `tools\mlscan.py new|next` un valore che identifichi la schermata corrente o l'indice del cursore.
- [ ] **Step 4 — Momento sicuro.** Stabilire come distinguere il menu principale della Master League da una schermata intermedia o da un'animazione (`design.md` §7).
- [ ] **Step 5 — Tempi e imprevisti.** Durata di salvataggio e caricamento; messaggi che possono comparire (conferme, notizie, avvisi) e come si chiudono.
- [ ] **Step 6:** Scrivere gli esiti in `docs/re-notes.md` e fare commit: `docs: key automation probe`. Poi scrivere il piano 2b.

---

## Fuori da questo piano

- Invio dei tasti e passaggio automatico: piano 2b, dopo il Task 8.
- Sincronizzazione del blocco appena caricato (`design.md` §5.3 punto 3): fase 3. Le fotografie del Task 5 ne sono la base.
- Controllo che la coppia sia "nata insieme" (`design.md` §5.6, segnato "da confermare"): non imposto qui. Il consiglio funziona con qualunque coppia di date.
