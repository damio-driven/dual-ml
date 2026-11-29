# Fase 2b — Passaggio automatico tra mondi: piano di implementazione

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** un pulsante `Esegui passaggio` che fa da solo, con tasti simulati, ciò che oggi il riquadro "Passaggio tra mondi" chiede all'utente: salvare il mondo caricato nel suo slot, uscire al menu principale, caricare l'altro slot.

**Architecture:** un motore a stati puro (`autoswitch.Switcher`) riceve a ogni giro l'ora, lo stato letto dal gioco e il consiglio corrente, e restituisce i tasti da inviare. Non dorme e non tocca Windows: i tasti passano da `keys.KeySender`, sostituibile nei test. Ogni fase si chiude solo quando un fatto osservato la conferma (file dello slot cambiato e protetto, blocco "nessuna Master League", blocco del club atteso); se il fatto non arriva nel tempo previsto il motore si ferma e resta il passaggio guidato della fase 2a.

**Tech Stack:** Python 3.13, sola libreria standard (`ctypes`, `tkinter`, `unittest`), Windows 11.

**Spec:** `docs/design.md` §5.3 (punti 1–3, senza la sincronizzazione), §6 punto 2, §7 (righe "automazione dei tasti" e "momento sicuro"). Misure di partenza: `docs/re-notes.md`, sezioni "Automazione dei tasti" e "Ambiente".

## Global Constraints

- Nessuna scrittura nella memoria del gioco. Il processo del gioco resta aperto in sola lettura (`0x0410`).
- I tasti si inviano solo se la finestra in primo piano ha titolo esatto `SP Football Life 2027`. Controllo prima di **ogni** tasto.
- Mai inviare tasti senza un clic dell'utente su `Esegui passaggio` in quella stessa esecuzione. Nessun avvio automatico.
- Il motore non decide dove salvare: usa `advisor.advise`. Parte solo da consiglio `SAVE` o `LOAD` con una Master League registrata caricata.
- A ogni dubbio ci si ferma e non si invia altro: tempo scaduto, primo piano perso, consiglio inatteso (`WRONG_SLOT`, `FOREIGN`, `BLIND`, `OLD_SAVE`, `UNREGISTERED`), gioco chiuso.
- I test usano solo cartelle temporanee e oggetti finti: non toccano `Documents\SPGAME`, non inviano tasti veri, non aprono finestre vere. Non modificare `dumps\`, `save_backup\`; in `tools\` solo file nuovi.
- Testi dell'interfaccia in italiano, come scritti qui. Suite completa `python -W default -m unittest discover -s tests` senza errori né avvisi (464 test prima di questo piano).
- Nessun push, nessun repository remoto.

## Review Focus

1. L'utente preme `Esegui passaggio` mentre è dentro un sottomenu del gioco: i tasti finiscono altrove. Atteso: nessun salvataggio arriva, il motore scade e si ferma con un messaggio; non insiste.
2. L'utente clicca un'altra finestra a metà sequenza. Atteso: nessun tasto parte verso quella finestra; il motore si ferma.
3. Il salvataggio finisce nello slot sbagliato (cursore dell'elenco non dove previsto). Atteso: il motore si ferma appena il consiglio diventa `WRONG_SLOT`; non esce dal mondo, non carica nulla.
4. Dopo l'uscita il caricamento porta un club diverso da quello atteso. Atteso: fermo, messaggio, nessun altro tasto.
5. Doppio clic su `Esegui passaggio` o clic durante un ripristino. Atteso: una sola esecuzione; pulsante disattivato mentre gira.

---

### Task 1: Prova sul gioco (chiude le incognite che fissano le costanti)

Serve il PC libero, schermo tenuto acceso (`SetThreadExecutionState`), gioco avviato con `FL 2027 start.exe`. Nessun codice di prodotto. Slot di lavoro: 3 (prova, sovrascrivibile), più carichi senza salvataggio degli slot 1 e 2.

**Files:**
- Modify: `docs/re-notes.md` (sezione "Automazione dei tasti")
- Modify: questo piano, tabella "Costanti" del Task 3, se una misura smentisce un valore

- [ ] **Step 1 — Riga delle schede.** Dal menu della Master League: "destra" 6 volte partendo da `Avanzamento`, e "sinistra" 6 volte partendo da `Sistema`. Annotare se la riga fa il giro. Serve a sapere se "destra × 6" porta a `Sistema` da qualunque scheda.
- [ ] **Step 2 — Elenco degli slot.** Quanti slot ha l'elenco; se "giù" in fondo fa il giro; conferma che "su" in cima non lo fa. Fissa `UP_PRESSES`.
- [ ] **Step 3 — Esc.** Da un sottomenu aperto (`Sistema` aperto, elenco `Salva`, finestra di conferma): quanti Esc servono per tornare alla riga delle schede, e se un Esc in più apre "Tornare al menu principale?". Con la finestra di uscita aperta e cursore su `No`: Invio la chiude?
- [ ] **Step 4 — Pause.** Ripetere il percorso di salvataggio sullo slot 3 con pausa tra i tasti di 0,5 s e 0,3 s, cinque volte ciascuna. Tenere la più breve senza errori, altrimenti 0,9 s.
- [ ] **Step 5 — Primo piano da DualML.** Da un programmino tkinter di prova (in scratchpad): al clic su un pulsante chiamare `SetForegroundWindow` sulla finestra del gioco. Riesce? Dopo quanto il gioco accetta tasti?
- [ ] **Step 6 — Messaggi dopo "avanti".** Sullo slot 3: tre "avanti". Annotare ogni schermata che compare prima del ritorno alla riga delle schede e come si chiude. Non salvare.
- [ ] **Step 7 — Segnale in memoria (al massimo 30 minuti).** Con `tools\mlscan.py new|next`, cercare nel blocco o fuori un valore che cambi con la scheda selezionata o con "sottomenu aperto". Se non si trova, scriverlo: il prodotto userà la regola "premi il pulsante dalla riga delle schede".
- [ ] **Step 8:** Scrivere gli esiti, aggiornare le costanti del Task 3. Commit: `docs: automation probe for plan 2b`.

Se lo Step 5 fallisce, `Esegui passaggio` mostra "Clicca sulla finestra del gioco entro 10 secondi" e il motore parte quando il gioco è in primo piano: il resto del piano non cambia.

---

### Task 2: `dualml/keys.py` — invio dei tasti

**Files:**
- Create: `dualml/keys.py`
- Test: `tests/test_keys.py`

**Interfaces:**
- Produces:
  - `GAME_TITLE = "SP Football Life 2027"`, `HOLD_MS = 60`
  - `SCAN: dict[str, tuple[int, bool]]` con `up (0x48, True)`, `down (0x50, True)`, `left (0x4B, True)`, `right (0x4D, True)`, `enter (0x1C, False)`, `esc (0x01, False)`
  - `class KeySender:` `__init__(self, user32=None, sleep=time.sleep)`; `game_in_front(self) -> bool`; `focus_game(self) -> bool` (`FindWindowW` + `SetForegroundWindow`, nient'altro: niente Alt, niente clic); `press(self, name: str) -> bool` — controlla `game_in_front()`, se falso restituisce `False` senza inviare nulla; altrimenti `SendInput` giù, `sleep(HOLD_MS/1000)`, `SendInput` su, e restituisce `True`. Nome sconosciuto: `ValueError`.
- Il codice ctypes segue `tools/keyprobe.py` (struttura `INPUT`, flag `KEYEVENTF_SCANCODE 0x0008`, `KEYEVENTF_EXTENDEDKEY 0x0001`, `KEYEVENTF_KEYUP 0x0002`) e lo stile di `dualml/process.py`.

- [ ] **Step 1: test che falliscono** con un `user32` finto che registra le chiamate:

```python
def test_press_sends_down_then_up_with_scan_code(self):
    u = FakeUser32(title="SP Football Life 2027")
    self.assertTrue(keys.KeySender(u, sleep=lambda s: None).press("down"))
    self.assertEqual(u.sent, [(0x50, 0x0008 | 0x0001), (0x50, 0x0008 | 0x0001 | 0x0002)])

def test_press_sends_nothing_when_another_window_is_in_front(self):
    u = FakeUser32(title="Blocco note")
    self.assertFalse(keys.KeySender(u, sleep=lambda s: None).press("enter"))
    self.assertEqual(u.sent, [])

def test_enter_is_not_extended(self): ...        # flag 0x0008 soltanto
def test_unknown_key_raises_value_error(self): ...
def test_title_must_match_exactly(self): ...      # "SP Football Life 2027 - x" -> False
def test_focus_game_false_when_window_missing(self): ...
def test_send_input_failure_returns_false(self): ...  # SendInput restituisce 0
```

- [ ] **Step 2:** eseguire, vedere il fallimento. **Step 3:** implementare. **Step 4:** suite completa `OK`. **Step 5:** commit `feat: key sender for the game window`.

---

### Task 3: `dualml/autoswitch.py` — motore del passaggio

**Files:**
- Create: `dualml/autoswitch.py`
- Test: `tests/test_autoswitch.py`

**Interfaces:**
- Consumes: `advisor.Advice` (`kind`, `role`), costanti `advisor.SAVE / WAIT_COPY / LOAD / PLAY / WAIT`, `monitor.Status` (`state`, `role`), `monitor.LOADED`, `monitor.NO_ML`, `config.Config` (`master.slot`, `slave.slot`).
- Produces:

```python
# Costanti (valori di partenza; il Task 1 può correggerli)
FOCUS_WAIT = 2.5        # secondi senza tasti dopo aver preso il primo piano
KEY_PAUSE = 0.9         # secondi tra un tasto e il successivo
UP_PRESSES = 22         # "su" per portare il cursore sullo slot 1: 20 slot, senza giro, + 2 di margine (il primo tasto dopo l'apertura dell'elenco può andare perso)
TABS_RIGHT = 5          # da Avanzamento a Sistema
SAVE_TIMEOUT = 30.0     # dalla fine dei tasti al consiglio LOAD
EXIT_TIMEOUT = 15.0     # dalla fine dei tasti a "nessuna Master League"
LOAD_TIMEOUT = 45.0     # dalla fine dei tasti al club atteso caricato
# Aggiunto in esecuzione: FOCUS_TIMEOUT, POST_SAVE_WAIT, POST_EXIT_WAIT (le due attese dopo la prima prova sul gioco vero, difetti D1 e D2)
FOCUS_TIMEOUT = 30.0    # da start(): se la fase FOCUS dura oltre (primo piano mai avuto o mai tenuto per FOCUS_WAIT), ci si ferma
POST_SAVE_WAIT = 6.0    # dall'ultimo tasto del salvataggio al primo tasto di uscita: sulla riga delle schede il gioco accetta tasti solo 3-3,5 s dopo l'Invio (misurato col gioco vero); il consiglio LOAD arriva già dopo 1,4-1,7 s
POST_EXIT_WAIT = 4.0    # dall'ultimo tasto di uscita al primo tasto di caricamento: il menu principale ignora i tasti fino a 1,6-1,9 s dopo l'Invio su Sì, ma "nessuna Master League" si vede già dopo 0,7-1,7 s
SETTLE = 10.0           # dopo il caricamento, prima di dichiarare finito

def save_keys(slot: int) -> list[str]
    # TABS_RIGHT x "right", "enter", "enter", UP_PRESSES x "up",
    # (slot-1) x "down", "enter", "right", "enter"
def exit_keys() -> list[str]            # ["esc", "right", "enter"]
def load_keys(slot: int) -> list[str]
    # "enter", "down", "down", "enter", UP_PRESSES x "up", (slot-1) x "down", "enter"

IDLE, FOCUS, SAVING, WAIT_SAVED, EXITING, WAIT_MENU, LOADING, WAIT_LOADED, SETTLING, DONE, FAILED

@dataclass(frozen=True)
class Tick:
    keys: tuple[str, ...] = ()   # al massimo un tasto per giro
    message: str = ""            # riga per il registro, vuota se nulla di nuovo

class Switcher:
    def __init__(self, cfg: config.Config): ...
    phase: str                   # una delle costanti sopra
    def can_start(self, status, advice) -> bool
        # status.state == LOADED, status.role in ("master", "slave"),
        # advice.kind in (SAVE, LOAD), phase in (IDLE, DONE, FAILED)
        # Aggiunto in esecuzione: LOAD solo con advice.role registrato e diverso da status.role
    def start(self, now: float, status, advice) -> None   # ValueError se not can_start
    def stop(self, reason: str = "Fermato.") -> None      # -> FAILED, nessun altro tasto
    def tick(self, now: float, status, advice, in_front: bool, key_ok: bool = True) -> Tick
    def running(self) -> bool    # phase non in (IDLE, DONE, FAILED)
```

Regole del motore (ogni regola ha il suo test):

1. `start` con consiglio `SAVE`: ricorda `source = status.role`, `target = l'altro ruolo`, fase `FOCUS`. Con consiglio `LOAD`: salta il salvataggio (dopo `FOCUS` va a `EXITING`), `target = advice.role`.
2. `FOCUS`: nessun tasto finché non sono passati `FOCUS_WAIT` secondi con `in_front` vero senza interruzioni; poi `SAVING` (o `EXITING`).
3. Fasi con tasti (`SAVING`, `EXITING`, `LOADING`): un tasto per giro, e solo se dall'ultimo sono passati almeno `KEY_PAUSE` secondi. Finita la lista si passa alla fase di attesa corrispondente.
4. `in_front` falso in una fase con tasti, o `key_ok` falso (il tasto precedente non è partito): `FAILED`, messaggio `Passaggio automatico fermato: il gioco non è in primo piano.`
5. `WAIT_SAVED`: finisce quando `advice.kind == LOAD` e `advice.role == target` → `EXITING`. `WAIT_COPY` e `SAVE` si aspettano. Qualunque altro tipo di consiglio → `FAILED` con `Passaggio automatico fermato: <advice.text>`. Tempo oltre `SAVE_TIMEOUT` → `FAILED`, `Passaggio automatico fermato: il salvataggio non è arrivato. Controlla il gioco e continua a mano.`
6. `WAIT_MENU`: finisce quando `status.state == NO_ML` → `LOADING`. Oltre `EXIT_TIMEOUT` → `FAILED`, `…: il gioco non è tornato al menu principale. …`
7. `WAIT_LOADED`: `status.state == LOADED` e `status.role == target` → `SETTLING`. `LOADED` con un altro ruolo → `FAILED`, `…: è stato caricato un altro mondo.` Oltre `LOAD_TIMEOUT` → `FAILED`.
8. `SETTLING`: dopo `SETTLE` secondi → `DONE`, messaggio `Passaggio automatico completato.`
9. In ogni fase attiva: `status.state` che indica gioco chiuso o illeggibile (`NO_GAME`, `NO_ACCESS`, `NO_LIST`, `BAD_LAYOUT`) → `FAILED`, `…: il gioco non risponde.`
10. In `DONE`, `FAILED`, `IDLE` `tick` restituisce sempre `Tick()`: nessun tasto.
11. Il messaggio di una transizione esce una volta sola.

Aggiunto in esecuzione (regole 12-15; il codice in `dualml/autoswitch.py` è il riferimento):

12. Guardie per fase, a ogni giro prima di qualunque tasto e di nuovo nel giro in cui si entra in una fase con tasti. Stato: in `FOCUS`, `SAVING` ed `EXITING` serve `status.state == LOADED` e `status.role == source`; in `LOADING` serve `status.state == NO_ML`; altrimenti `FAILED` con `MSG_STATE_CHANGED` = `Passaggio automatico fermato: lo stato del gioco è cambiato. Controlla il gioco e continua a mano.` Consiglio: in `FOCUS` e `SAVING` di una partenza da salvataggio serve `SAVE`; in `FOCUS` di una partenza da caricamento e in `EXITING` serve `LOAD` con `role == target`; in `WAIT_MENU`, `LOADING`, `WAIT_LOADED` e `SETTLING` nessuno fra `WRONG_SLOT`, `FOREIGN`, `BLIND`, `OLD_SAVE`, `UNREGISTERED`, e in `WAIT_MENU` e `LOADING` un `LOAD` solo con `role == target` (aggiunto nella revisione finale); altrimenti `FAILED` con `Passaggio automatico fermato: <advice.text>`. `WAIT_SAVED` segue la regola 5.
13. Guardia della data (aggiunta nella revisione finale): `start` ricorda `status.date`; in `FOCUS`, `SAVING`, `WAIT_SAVED` ed `EXITING` (anche durante `POST_SAVE_WAIT`) una data diversa o assente → `FAILED` con `MSG_STATE_CHANGED`, nessun tasto da quel giro. Il motore non preme mai "avanti": una data nuova vuol dire tasti finiti altrove o qualcuno che gioca. Non vale in `WAIT_MENU`, `LOADING`, `WAIT_LOADED` e `SETTLING`, dove il mondo cambia per costruzione.
14. `FOCUS` oltre `FOCUS_TIMEOUT` da `start` → `FAILED`, `Passaggio automatico fermato: il gioco non è in primo piano.`
15. Attese dopo i tasti: nessun tasto di uscita prima di `POST_SAVE_WAIT` dall'ultimo tasto di salvataggio, nessun tasto di caricamento prima di `POST_EXIT_WAIT` dall'ultimo tasto di uscita, anche se il consiglio o il menu arrivano prima. I tempi limite delle regole 5-7 contano sempre dall'ultimo tasto della fase.

- [ ] **Step 1: test che falliscono.** Un `Harness` nel file di test fa avanzare un orologio finto di 0,1 s per giro e raccoglie i tasti. Test obbligatori, con i valori esatti:

```python
def test_save_keys_slot_2(self):
    self.assertEqual(autoswitch.save_keys(2),
        ["right"] * 5 + ["enter", "enter"] + ["up"] * 22 + ["down", "enter", "right", "enter"])
def test_load_keys_slot_1(self):
    self.assertEqual(autoswitch.load_keys(1),
        ["enter", "down", "down", "enter"] + ["up"] * 22 + ["enter"])
def test_full_switch_from_save_advice_sends_save_exit_load_in_order(self): ...
def test_start_from_load_advice_skips_saving(self): ...
def test_no_key_before_focus_wait(self): ...
def test_keys_are_at_least_key_pause_apart(self): ...
def test_losing_foreground_while_sending_stops_everything(self): ...
def test_losing_foreground_during_focus_restarts_the_wait(self): ...
def test_wrong_slot_advice_after_save_stops_before_exit(self): ...   # nessun "esc" inviato
def test_save_timeout_stops(self): ...
def test_exit_timeout_stops(self): ...
def test_other_world_loaded_stops(self): ...
def test_game_closed_mid_run_stops(self): ...
def test_done_and_failed_send_nothing_more(self): ...
def test_start_refused_when_no_world_loaded_or_advice_is_play(self): ...
def test_stop_sends_nothing_more(self): ...
def test_key_not_sent_fails(self): ...                                # key_ok=False
```

- [ ] **Step 2:** eseguire, vedere il fallimento. **Step 3:** implementare. **Step 4:** suite completa `OK`. **Step 5:** commit `feat: automatic switch engine`.

---

### Task 4: finestra — pulsanti `Esegui passaggio` e `Ferma`

**Files:**
- Modify: `dualml/app.py`, `README.md`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `autoswitch.Switcher`, `keys.KeySender`.
- Produces: `App(..., switcher=None, sender=None, clock=time.monotonic)`; attributi `auto_btn`, `stop_btn`; metodi `_start_auto()`, `_stop_auto()`, `_auto_tick()`. `main()` crea `Switcher(cfg)` e `KeySender()`. Senza `switcher` i pulsanti non compaiono (i test esistenti non cambiano).

Comportamento:

- Nel riquadro "Passaggio tra mondi", sotto il consiglio: `Esegui passaggio` e `Ferma`. `Esegui passaggio` è attivo solo quando `switcher.can_start(status, advice)` e non è in corso un ripristino; `Ferma` solo quando `switcher.running()`.
- `_start_auto`: `sender.focus_game()`; se falso, registro `Porta il gioco in primo piano: il passaggio parte da solo.` (il motore aspetta in `FOCUS`); poi `switcher.start(...)` e primo `_auto_tick`.
- `_auto_tick` (ogni 100 ms mentre `running()`): (Cambiato in esecuzione: il giro non legge il gioco e non tocca file) usa stato e consiglio dell'ultima lettura periodica di `refresh`, ogni 1 s, entrambi da quella sola lettura; i controlli sui file (slot, copie di sicurezza, cartella dei salvataggi) restano solo in `refresh`. Un giro senza consiglio perché un file di slot sta cambiando non chiama il motore (e conserva `key_ok`), ma con il gioco non in primo piano ferma il passaggio con il messaggio del motore. Chiama `switcher.tick(clock(), status, advice, sender.game_in_front(), key_ok)`, invia l'eventuale tasto con `sender.press` e passa l'esito al giro successivo come `key_ok`, scrive `message` nel registro. Alla fine (`DONE`/`FAILED`) un suono: quello d'azione per `DONE`, quello d'errore per `FAILED`.
- Mentre `running()`: `Registra come …`, `Ripristina`, `Recupera slot` disattivati. `set_config` dopo una nuova registrazione crea un nuovo `Switcher`.
- Chiusura della finestra durante l'esecuzione: `switcher.stop()` prima di `flush_on_close`.
- Un'eccezione dentro `_auto_tick`: `switcher.stop()`, riga nel registro, nessun altro tasto.
- Testo fisso sotto i pulsanti: `Premi «Esegui passaggio» solo dal menu della Master League, con il cursore su «Avanzamento» e senza sottomenu aperti. Non toccare tastiera e controller finché non finisce.`
- Aggiunto in esecuzione (revisione finale): `QUIET_TIME = 15.0` in `dualml/app.py`. `Esegui passaggio` si attiva, e `_start_auto` parte, solo se da `QUIET_TIME` secondi non è cambiata la tupla `(status.state, status.role, status.date, advice.kind, advice.role)` delle letture periodiche e non è finito un passaggio (ogni fine: completato, fermo, `Ferma`, errore, registrazione); il conto parte anche alla creazione della finestra. Una sola funzione (`_auto_can_start`) decide per il pulsante e per `_start_auto`. Quando manca solo l'attesa, accanto ai pulsanti `Attendo che il gioco sia fermo…`. È un'attesa, non una verifica che il gioco sia sulla riga delle schede.
- Aggiunto in esecuzione (revisione finale): salvataggi fuori coppia. A `_start_auto` la finestra annota `(size, mtime_ns)` dei file `ML` + 8 cifre della cartella dei salvataggi, esclusi i due slot registrati (`backups.slot_filename`); a ogni `refresh` durante il passaggio e una volta alla fine li rilegge (solo `os.scandir`/`stat`, mai dal giro da 100 ms). Un file nuovo o cambiato: durante il passaggio `Passaggio automatico fermato: il gioco ha scritto nello slot N, che non appartiene alla coppia. Controlla il gioco e continua a mano.`; a passaggio già finito `ATTENZIONE: durante il passaggio il gioco ha scritto nello slot N, che non appartiene alla coppia.` Una riga per passaggio; cartella non leggibile = niente rilevato.
- Aggiunto in esecuzione (revisione finale): una partenza dal consiglio `LOAD` esce senza salvare (conferma "I dati non salvati andranno persi"); la riga di avvio è allora `Passaggio automatico avviato: esco senza salvare e carico l'altro mondo.`, altrimenti `Passaggio automatico avviato.` `Copia ora`, `Ripristina` e `Recupera slot` non fanno nulla durante un passaggio anche se chiamati direttamente. I testi di fermo della finestra finiscono con `autoswitch.TAIL`.

- [ ] **Step 1: test che falliscono** (finestra con `FakeSwitcher`/`Switcher` vero, `FakeSender`, orologio finto, come i test esistenti di `test_app.py`):
  - pulsante attivo con consiglio `SAVE` e mondo registrato caricato; disattivo con `PLAY`, con gioco chiuso, durante un ripristino;
  - un giro con tasto: `sender.press` chiamato una volta con quel tasto;
  - `sender.press` che restituisce `False` → al giro dopo il motore è `FAILED` e non parte altro;
  - `Ferma` → `running()` falso, nessun tasto dopo;
  - mentre gira, `Ripristina` e `Registra come master` sono disattivati;
  - chiusura finestra mentre gira → `stop` chiamato;
  - eccezione in `tick` → fermo, registro scritto, nessun `press`;
  - senza `switcher` i pulsanti non esistono.
- [ ] **Step 2:** eseguire, vedere il fallimento. **Step 3:** implementare. **Step 4:** suite completa `OK`.
- [ ] **Step 5:** `README.md`: sezione "Passaggio automatico" (cosa fa, da dove premere, come fermarlo, cosa succede se si ferma). Commit `feat: automatic world switch button`.

---

### Task 5: Prova sul gioco vero

Serve il PC libero e lo schermo tenuto acceso. Prima di cominciare: `Copia ora` e annotare il numero.

- [ ] **Step 1:** Slot 1 caricato, un "avanti", consiglio `Passaggio a …: salva nello slot 1.` → `Esegui passaggio`. Atteso: salvataggio nello slot 1, copia automatica, uscita, caricamento dello slot 2, `Passaggio automatico completato.`, consiglio `Gioca con …`. Annotare la durata.
- [ ] **Step 2:** Lo stesso nell'altro senso. Poi dieci passaggi di fila alternati: zero errori richiesti. Un solo errore riapre il Task 3 (pause, attese).
- [ ] **Step 3:** `Esegui passaggio` e subito clic su un'altra finestra. Atteso: fermo, nessun tasto arrivato all'altra finestra (verificare con Blocco note in primo piano).
- [ ] **Step 4:** `Esegui passaggio` con il sottomenu `Sistema` aperto. Atteso: nessun danno, fermo per tempo scaduto oppure passaggio riuscito; annotare quale.
- [ ] **Step 5:** `Ferma` a metà dei tasti. Atteso: nessun altro tasto; il consiglio guidato dice come proseguire a mano.
- [ ] **Step 6:** sha256 degli slot 1 e 2 coerenti con `stato.json` alla fine; nessun `WRONG_SLOT` mai comparso.
- [ ] **Step 7:** Esiti in `docs/re-notes.md`; correzioni con commit successivi; suite completa `OK`.

---

## Fuori da questo piano

- Avvio del passaggio senza clic dell'utente, pressione automatica di "avanti": non richiesti da `design.md` §5.3 punto 1.
- Sincronizzazione del blocco appena caricato e salvataggio successivo (§5.3 punto 3, seconda metà): fase 3.
- Avvio del gioco e chiusura dell'avviso `Ignora`: restano all'utente.
- Controller collegato durante l'esecuzione: regola d'uso ("non toccare"), non un blocco tecnico.
