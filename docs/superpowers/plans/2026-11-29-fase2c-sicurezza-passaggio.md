# Fase 2c — sicurezza del passaggio automatico — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `Esegui passaggio` si attiva solo con il menu della Master League davvero pronto; prima di ogni passaggio DualML salva un dump del blocco; esiste uno strumento provato per riscrivere un dump; un'opzione fa salvare anche il passaggio che parte da "carica".

**Architecture:** Un modulo nuovo (`menustate`) legge in sola lettura lo stato del menu e lo aggiunge a `monitor.Status`; finestra e motore lo usano come condizione in più, con ripieghi quando vale "sconosciuto". Un deposito `predump` (stesso formato di `snapshots`) riceve il blocco prima del primo tasto. La scrittura in memoria vive in due moduli separati (`blockwrite`, `restoredump`) che la finestra non importa.

**Tech Stack:** Python 3.13, tkinter/ttk, ctypes (kernel32, user32), unittest. Nessuna dipendenza esterna.

**Spec:** `docs/superpowers/specs/2026-11-29-fase2c-sicurezza-passaggio-design.md` (da leggere insieme a `docs/design.md` e `docs/re-notes.md`).

## Global Constraints

- Test: `python -W default -m unittest discover -s tests` dalla cartella `DualML`. Devono passare tutti a ogni commit. Solo cartelle temporanee: mai `Documents\SPGAME`, mai il gioco vero nei test automatici.
- TDD: il test che fallisce viene scritto ed eseguito prima del codice.
- Testi per l'utente (finestra, registro, riga di comando, README, `re-notes`) in italiano; codice, commenti e commit in inglese, come nel resto del progetto.
- Il processo del gioco si apre in sola lettura (maschera `0x0410`) ovunque tranne che in `dualml/blockwrite.py`. `dualml/process.py` non acquista funzioni di scrittura. `dualml/app.py` non importa `blockwrite` né `restoredump`.
- Scrittura in memoria: solo il blocco intero, solo da `restoredump`, solo sulle carriere di test (slot 1 e 2). `tools\mlpoke.py` e `tools\mlswap.py` non si eseguono.
- Non modificare né cancellare i file in `dumps\`, `save_backup\`, `tools\` (in `tools\` solo file nuovi).
- Nessun push, nessun repository remoto.
- Un valore "sconosciuto" del segnale non vale mai "sì".
- Task sul gioco vero (1, 4, 8, 9): seguire "How to drive the real game" in `.superpowers\sdd\2026-11-28-fase2b-passaggio-automatico\progress.md`; gli aiuti stanno in `.superpowers\sdd\2026-11-28-fase2b-passaggio-automatico\helpers\`. Shell elevata. `helpers\awake.py` acceso per tutta la prova. Alla fine di ogni task: gioco chiuso con `WM_CLOSE` dal menu principale, DualML e aiuti chiusi. Gioco bloccato: riavviare e continuare; al terzo blocco sulla stessa prova abbandonarla e scriverlo nel rapporto. Le carriere negli slot 1 e 2 sono di test e possono avanzare; gli slot 3 e 5 non si toccano.
- Ogni risultato sul gioco vero, anche negativo, va in `docs/re-notes.md`.

## Review Focus

1. `dualml.json` scritto dalla versione di prima (senza `always_save`): deve caricarsi con l'opzione spenta, non finire in `.rotto` → test nel Task 6.
2. Cartella `predump\` non scrivibile o disco pieno al momento di `Esegui passaggio`: il passaggio non parte e il registro dice perché; nessun file a metà resta → test nel Task 5.
3. Il gioco viene chiuso, riavviato o carica un altro mondo tra due letture: il lettore del menu non deve mai restituire "sì" da un indirizzo vecchio → test nel Task 2.
4. `restoredump` con il dump dell'altro mondo, con un dump alterato, o con il gioco sul menu principale: rifiuto, zero scritture → test nel Task 7.
5. DualML chiuso male durante un passaggio lascia il segnaposto `auto.lock`: `restoredump` non deve restare bloccato per sempre → test nel Task 7.

## File

| File | Responsabilità |
|---|---|
| `tools/menuprobe.py` (nuovo) | strumento di ricerca del Task 1, sola lettura |
| `dualml/menustate.py` (nuovo) | `MenuState`, `MenuReader`, `FOUND` |
| `dualml/process.py` | eventuali aiuti di sola lettura per `MenuReader` |
| `dualml/monitor.py` | `Status.menu` |
| `dualml/autoswitch.py` | attesa del menu in FOCUS; tasti di riallineamento (Task 4); salvataggio forzato (Task 6) |
| `dualml/predump.py` (nuovo) | deposito dei dump con rotazione |
| `dualml/config.py` | `always_save` |
| `dualml/blockwrite.py` (nuovo) | unica apertura in scrittura |
| `dualml/restoredump.py` (nuovo) | riga di comando del ripristino |
| `dualml/app.py` | condizioni del pulsante, dump all'avvio, casella, `auto.lock` |

## Prima di cominciare (chi coordina)

- [ ] Copiare l'intera cartella `%USERPROFILE%\Documents\SPGAME\Football Life\2027\save` in `<workspace del piano>\save_prima_2c` e annotare nel registro gli sha256 di `ML00000000` e `ML00000001`.

---

### Task 1: Ricerca del segnale "menu pronto" (gioco vero)

**Files:**
- Create: `tools/menuprobe.py`, `tests/data/menu/*.bin` (campioni), `tests/data/menu/README.md`
- Modify: `docs/re-notes.md` (sezione nuova "Segnale del menu (29/11/2026)"), questo piano (blocco "Risultato del Task 1" in fondo al task, e i valori del Task 2)

**Interfaces:**
- Produces: per ciascuno dei tre livelli (spec §4.1) il verdetto trovato / non trovato; per i livelli trovati la ricetta completa per ritrovarli a ogni avvio (da dove si parte, quali offset, quali valori significano cosa); campioni di memoria reali per i test del Task 2.

- [x] **Step 1: Leggere** spec §4.1, `docs/re-notes.md` "Automazione dei tasti" (indice della scheda già trovato nell'heap), `tools/mlscan.py`, `dualml/process.py`.
- [x] **Step 2: Scrivere `tools/menuprobe.py`** (sola lettura, `python -I`): ricerca di valori con filtro successivo come `mlscan.py`, più ciò che serve per la ricetta stabile: base e dimensione del modulo `FL_2027.exe`, elenco delle regioni, ricerca di puntatori verso un indirizzo, lettura di una catena di puntatori, ricerca di oggetti che cominciano con un dato valore relativo al modulo.
- [x] **Step 3: Livello 2 (scheda).** Ritrovare l'intero con l'indice della scheda (0…5) e cercare una ricetta stabile: prima un puntatore dal modulo, poi il riconoscimento dell'oggetto dalla sua testa. Verificare la ricetta dopo un "esci e ricarica" senza indirizzi scritti a mano.
- [x] **Step 4: Livello 1 (menu a schermo e in ascolto).** Cercare un valore che distingua: menu fermo; animazione dopo "avanti"; schermata del giorno di partita; menu principale; caricamento. Punti di partenza: campi dello stesso oggetto del livello 2 (esiste? è attivo?), contatori di schermate aperte, confronto per pagine tra "menu fermo" e "animazione".
- [x] **Step 5: Livello 3 (sottomenu, elenco, conferma).** Stessa tecnica: sottomenu di ogni scheda, elenco `Salva`, finestra "Vuoi sovrascrivere", finestra di uscita.
- [x] **Step 6: Verifica dei criteri** (spec §4.1) per ogni livello candidato: 3 riavvii del gioco, entrambi i mondi, almeno 30 momenti campionati con schermata accanto, tempo di lettura a regime e di nuova ricerca. Tabella dei campioni in `re-notes`. Un livello che dice "pronto" anche una sola volta a torto è **non trovato**.
- [x] **Step 7: Campioni per i test.** Salvare in `tests/data/menu/` i byte reali degli oggetti letti (pochi kB ciascuno) per: menu fermo su «Avanzamento», su un'altra scheda, sottomenu aperto, animazione, menu principale. `README.md` della cartella dice cosa contiene ogni file e a quale indirizzo relativo si leggono i campi.
- [x] **Step 8: Scrivere il risultato** in `re-notes` e nel blocco qui sotto; aggiornare nel Task 2 i valori di `FOUND` e la ricetta. Limiti di tempo: 90 minuti sul gioco per il livello 1, 60 per i livelli 2 e 3 insieme; scaduti, il livello è non trovato.
- [x] **Step 9: Commit** `docs: menu signal probe` (strumento, campioni, note, piano).

**Risultato del Task 1:** livelli 1, 2 e 3 **trovati** (dettagli, valori per schermata, tabella dei 121 campioni e limiti in `docs/re-notes.md`, "Segnale del menu (29/11/2026)"; campioni in `tests/data/menu/`, formato nel loro `README.md`; prototipo in `tools/menuprobe.py`, funzioni `find_widgets`, `head_ok`, `read_state`). Circa 60 minuti sul gioco, 5 avvii.

Ricetta (base = base del modulo `FL_2027.exe` da `EnumProcessModulesEx`, finora sempre `0x140000000`; tutto in sola lettura):

1. Contatori: c1 = i32 a base + `0x36F95E8`, con controllo i32 a base + `0x36F95F0` = 256; c2 = i32 a base + `0x372CFD8`, con controllo qword a base + `0x372CFD0` = base + `0x2999888`. Lettura fallita o controllo diverso → `UNKNOWN` (tutti e tre `None`).
2. Selettori: oggetti dell'heap il cui primo qword vale base + `0x27C1AC0` e il cui qword a −8 (testa del blocco) `h` ha `(h & 0xF) == 3` e `0xB0 <= (h & ~0xF) <= 0x100`. Campi: i32 a +`0x90` indicatore (1 = finestra Sì/No), i32 a +`0x94` indice della voce selezionata. Ricerca: regioni `MEM_COMMIT` + `MEM_PRIVATE` (`0x20000`) + protezione esattamente `0x04` + dimensione ≤ `0x100000`, qword allineato a 8 (0,29-0,32 s). Indirizzi tenuti in memoria; a ogni lettura si rileggono `0xA0` byte da indirizzo − 8 (testa, tabella dei metodi, campi); pid diverso → si butta tutto. Nuova ricerca, al massimo una ogni 2 s, in tre casi:
   - un selettore tenuto non torna più;
   - l'elenco tenuto è vuoto (dopo l'avvio, il titolo, un caricamento), e in particolare quando i contatori valgono (130, 57) senza nessun selettore tenuto. Senza questo caso nulla fallirebbe mai e il segnale resterebbe "non pronto" per sempre;
   - (per `clear`, vedi sotto) i contatori sono diversi da (130, 57) e i selettori tenuti sono meno di due.

   Un selettore nuovo (per esempio quello di un sottomenu) non si vede fino alla ricerca successiva. Per `ready` non è un pericolo, perché i contatori cambiano prima (entro 0,1 s dal tasto) e da soli dicono "non pronto".
3. Stato: `ready` = (c1, c2) == (130, 57) e un solo selettore vivo, con indicatore 0 e indice 0…5. `on_advance` = indice == 0 se `ready`, altrimenti `None`. `clear` = `True` se `ready`; `False` se ci sono almeno due selettori vivi; altrimenti `None`.
   - Il `True` di `clear` è affidabile, perché coincide con `ready`.
   - Il `False` compare solo se il lettore rifà la ricerca mentre il sottomenu o la finestra è aperto (terzo caso del punto 2). Con quella regola compare al più circa 2,3 s dopo l'apertura. La regola non è stata misurata così: nella prova la ricerca girava di continuo in un thread, e il secondo selettore si vedeva 0,2-0,6 s dopo il cambio dei contatori.
   - Senza il terzo caso, `clear` va trattato come "`True` quando pronto, altrimenti `None`": il `False` può mancare.
   - Anche il menu principale dà `False` (due selettori).
4. Tempi: lettura a regime 0,03-0,05 ms; nuova ricerca 0,29-0,32 s.

Avvertenze per chi costruisce:
- **Falso "pronto" di circa 0,1 s dopo un tasto.** Dopo Invio o Esc sulla riga, il segnale dice ancora "pronto" per circa 0,1 s, finché i contatori non cambiano. Il criterio (b) tollera solo l'errore opposto, quindi il ricontrollo del motore subito prima del primo tasto resta necessario.
- **Controllo a schermo con passo di 1 s.** Tre periodi "pronto" di 0,6 s non contengono nessuna schermata: li ho ricostruiti dai tempi dei tasti, non li ho visti a schermo.
- **"Pronto" prima dell'immagine centrale.** Dopo un caricamento, "pronto" arriva circa 0,5 s prima che finisca di caricarsi l'immagine della notizia al centro del menu. La riga è già a schermo, e un tasto mandato in quel momento è stato accettato 5 volte su 5.
- **Valori (130, 57) visti in un intervallo stretto.** Date dal 23/09 al 03/10/2026, una carriera AS Roma e una Frosinone. Mai visti: precampionato, finestra del mercato, fine stagione, messaggi a comparsa di infortuni o notizie, la schermata di una partita vera, una carriera nuova. Dove i valori sono diversi, il risultato resta lo stesso finché dura quel contenuto: `ready` = `False`, `on_advance` = `None`, `clear` = `None` o `False`. Il ripiego del prodotto per questo caso lo decide chi coordina (Task 3).
- **Discese di c2.** c2 scende per 0,2-1,5 s dopo un cambio di scheda: falso "non pronto", tollerato.
- **Sconosciuto.** "Sconosciuto" non vale mai "sì".
- **Slot 4 fuori coppia.** Imprevisto della prova: salvataggio accidentale di AS Roma nello slot 4 vuoto. Slot 1, 2, 3 e 5 sono invariati. Il file `ML00000003` è ancora sul disco: le prove successive sul gioco vero devono considerarlo parte dello stato di partenza, come lo slot 5.

---

### Task 2: `menustate` e `Status.menu`

**Files:**
- Create: `dualml/menustate.py`, `tests/test_menustate.py`
- Modify: `dualml/monitor.py`, `dualml/process.py` (solo aiuti di lettura, se servono), `tests/test_monitor.py`

**Interfaces:**
- Consumes: ricetta e campioni del Task 1.
- Produces:

```python
# dualml/menustate.py
@dataclass(frozen=True)
class MenuState:
    ready: bool | None = None       # livello 1: menu a schermo e in ascolto
    on_advance: bool | None = None  # livello 2: scheda «Avanzamento»
    clear: bool | None = None       # livello 3: niente sottomenu, elenchi, finestre
UNKNOWN = MenuState()
FOUND = {"ready": True, "on_advance": True, "clear": True}   # dal Task 1 (ricetta nel "Risultato del Task 1")

class MenuReader:
    def __init__(self, proc): ...          # proc: process.GameProcess
    def read(self) -> MenuState: ...       # non solleva mai; campo None se non determinabile
```
`monitor.Status` acquista `menu: menustate.MenuState = menustate.UNKNOWN`. `Monitor.__init__` acquista `reader_factory=menustate.MenuReader`.

- [ ] **Step 1: Test che falliscono** in `tests/test_menustate.py`, con un processo finto che serve i campioni di `tests/data/menu/`:
  - un test per campione: lo `MenuState` atteso, campo per campo;
  - un livello con `FOUND[...] is False` vale sempre `None`;
  - lettura che restituisce `None` o byte insensati → campo `None`, mai `True`;
  - indirizzo tenuto in memoria che non contiene più l'oggetto → nuova ricerca; se non si ritrova, `None` (Review Focus 3);
  - `read()` non solleva nemmeno se il processo finto solleva `OSError`.
- [ ] **Step 2:** eseguirli, vederli fallire.
- [ ] **Step 3: Implementare `MenuReader`** secondo la ricetta del "Risultato del Task 1" (contatori a base + `0x36F95E8` / `0x372CFD8` con i due controlli, selettori con tabella dei metodi base + `0x27C1AC0` e testa del blocco, regole di `ready` / `on_advance` / `clear`; base del modulo da `EnumProcessModulesEx`; i tre casi di nuova ricerca del punto 2, compreso l'elenco vuoto). La ricerca completa è ammessa solo nei tre casi del punto 2 della ricetta (indirizzo tenuto non più valido; elenco tenuto vuoto; contatori diversi da (130, 57) con meno di due selettori tenuti), e non più di una volta ogni 2 s. Se nessun livello è stato trovato, il modulo esiste lo stesso e `read()` restituisce `UNKNOWN`.
- [ ] **Step 4: Monitor.** Test prima: `Status.menu` è quello del lettore quando lo stato è `LOADED`; è `UNKNOWN` in ogni altro stato; il lettore viene ricreato quando cambia il pid e lasciato in `_drop`; un lettore che solleva dà `UNKNOWN` e lo stato resta `LOADED`. I test esistenti che confrontano `Status` devono continuare a passare (campo con valore di base).
- [ ] **Step 5:** suite completa verde.
- [ ] **Step 6: Commit** `feat: read the Master League menu state`.

---

### Task 3: Il pulsante e il motore usano il segnale

**Files:**
- Modify: `dualml/app.py`, `dualml/autoswitch.py`, `tests/test_app.py`, `tests/test_autoswitch.py`, `README.md`

**Interfaces:**
- Consumes: `Status.menu`, `menustate.FOUND`.
- Produces: `app.QUIET_TIME = 45.0`, `app.QUIET_READY = 3.0`, `app.auto_hint(found: dict) -> str`, `autoswitch.MSG_MENU`.

Regole:

1. Condizione in più per `Esegui passaggio`: `menu.on_advance is not False` e `menu.clear is not False`, e
   - se `menu.ready is True`: `ready` è rimasto `True` in tutte le letture degli ultimi `QUIET_READY` secondi, e sono passati `QUIET_READY` secondi dalla fine dell'ultimo passaggio;
   - se `menu.ready is None`: vale l'attesa di oggi con `QUIET_TIME` (ora 45 s);
   - se `menu.ready is False`: spento, salvo il **ripiego "menu non riconosciuto"** (aggiunto in esecuzione, vedi registro): se `menu.clear is not False` e nulla è cambiato (stato, consiglio: la stessa misura di `_note_change`) da `QUIET_TIME` secondi e nessuna lettura ha dato `ready is True` dall'ultimo cambio di stato, mondo o data, il pulsante si attiva come con `ready is None`. Motivo: i contatori del livello 1 sono stati visti solo tra il 23/09 e il 03/10; dove valgono altro il pulsante resterebbe spento per sempre.
2. Riga accanto ai pulsanti (`auto_wait_var`), una sola, nell'ordine: `ready is False` → `Attendo il menu della Master League…`; `on_advance is False` → `Porta il cursore su «Avanzamento».`; `clear is False` → `Chiudi il sottomenu.`; attesa in corso → `Attendo che il gioco sia fermo…`; altrimenti vuota. Solo quando tutte le altre condizioni del pulsante sono vere, come oggi. Eccezione: quando il pulsante è attivo per il ripiego "menu non riconosciuto" la riga dice `Menu non riconosciuto: premi solo dal menu della Master League, con il cursore su «Avanzamento» e senza sottomenu aperti.` (costante `AUTO_UNRECOGNISED`), e la stessa frase va nel registro all'avvio di quel passaggio.
3. Testo fisso sotto i pulsanti: `auto_hint(menustate.FOUND)`. Con tutti i livelli trovati: `Non toccare tastiera e controller finché non finisce.` Altrimenti: `Premi «Esegui passaggio» solo ` + le parti dei livelli non trovati (`dal menu della Master League` / `con il cursore su «Avanzamento»` / `senza sottomenu aperti`, unite da virgole, l'ultima da ` e `) + `. Non toccare tastiera e controller finché non finisce.` Con nessun livello trovato il testo è identico a quello di oggi.
4. Motore, fase FOCUS: se al momento di cominciare i tasti uno dei tre campi vale `False`, non parte e azzera l'attesa del primo piano; se dura fino a `FOCUS_TIMEOUT` si ferma con `MSG_MENU = "Passaggio automatico fermato: il menu del gioco non è pronto." + TAIL`. I campi `None` non fermano nulla. Dopo il primo tasto il segnale non si guarda più. `Switcher.start(now, status, advice, trust_ready: bool = True)`: la finestra passa `trust_ready=False` quando avvia dal ripiego "menu non riconosciuto"; in quel caso in FOCUS `ready is False` non trattiene i tasti (`on_advance` e `clear` sì).
5. `_note_change` non considera `menu`.

- [ ] **Step 1: Test del motore** (falliscono): FOCUS con `ready=False` non manda tasti e riparte quando torna `True` dopo altri `FOCUS_WAIT`; idem `on_advance=False`, `clear=False`; `False` fino a `FOCUS_TIMEOUT` → `FAILED` con `MSG_MENU`; `UNKNOWN` → comportamento di oggi (tutti i test esistenti invariati); `ready=False` durante SAVING non ferma.
- [ ] **Step 2: Test della finestra** (falliscono): le quattro righe della regola 2; pulsante attivo dopo 3 s di `ready=True` e non prima; `ready` che torna `False` per una lettura riazzera i 3 s; con `ready=None` servono 45 s; 3 s dopo la fine di un passaggio; `auto_hint` nei casi tutti / nessuno / solo `clear` mancante; ripiego "menu non riconosciuto": con `ready=False`, `clear=None` il pulsante si attiva dopo 45 s senza cambi e mostra `AUTO_UNRECOGNISED`, con `clear=False` resta spento, un cambio di stato riazzera i 45 s, l'avvio passa `trust_ready=False` e scrive la frase nel registro. Motore: con `trust_ready=False` e `ready=False` i tasti partono; con `clear=False` no.
- [ ] **Step 3:** implementare.
- [ ] **Step 4: README**, sezione "Passaggio automatico": cosa controlla il pulsante adesso e cosa resta regola d'uso, secondo `FOUND`.
- [ ] **Step 5:** suite verde. **Commit** `feat: gate the automatic switch on the menu state`.

---

### Task 4: Tasti di riallineamento (solo se `FOUND["clear"]` è `False`; gioco vero)

Se il Task 1 ha trovato il livello 3, questo task si salta e lo si scrive nel registro.

**Files:**
- Modify: `dualml/autoswitch.py`, `tests/test_autoswitch.py`, `docs/re-notes.md`, `README.md`, piano 2b non si tocca

**Interfaces:**
- Produces: `save_keys(slot)` = `["right"]*TABS_RIGHT + ["enter","enter"] + ["up"]*UP_PRESSES + ["down"]*(slot-1) + ["enter","right"] + ["up"]*UP_PRESSES + ["down"]*(slot-1) + ["enter"]`.

- [ ] **Step 1: Prova a mano sul gioco** (tasti con `tools\keyprobe.py`): nella finestra "Vuoi sovrascrivere" con il cursore su `Sì`, 22 "su" e i "giù" non spostano il cursore e l'Invio conferma (3 volte su 3, slot 1 e slot 2). Se spostano il cursore: il task finisce qui, esito negativo in `re-notes`, nessuna modifica al codice.
- [ ] **Step 2: Test** della nuova `save_keys` (slot 1 e slot 2, lista intera) e aggiornamento dei test che contano i tasti; vederli fallire; implementare; suite verde.
- [ ] **Step 3: Prova D3 sul gioco** con DualML: pulsante premuto con il sottomenu di `Sistema` aperto (la regola 1 del Task 3 non lo impedisce perché `clear` è sconosciuto). Atteso: nessun file `ML…` nuovo o modificato fuori dagli slot 1 e 2, slot 1 e 2 invariati, fermo per `SAVE_TIMEOUT`. Poi 5 passaggi normali riusciti su 5.
- [ ] **Step 4:** se lo Step 3 fallisce: `git revert` del commit del codice, esito in `re-notes`, la regola scritta resta. Se riesce: README aggiornato (durata del passaggio, circa 20 s in più).
- [ ] **Step 5: Commit** `feat: realign the cursor before confirming a save` (oppure `docs: realign probe failed`).

---

### Task 5: Dump prima del passaggio

**Files:**
- Create: `dualml/predump.py`, `tests/test_predump.py`
- Modify: `dualml/app.py` (`App.__init__`, `_start_auto`, `_run`), `tests/test_app.py`, `.gitignore` (`predump/`), `README.md`

**Interfaces:**
- Produces:

```python
# dualml/predump.py
KEEP = 10
@dataclass(frozen=True)
class DumpInfo:
    number: int
    role: str
    club_token: int
    club_name: str
    date: datetime.date
    taken: datetime.datetime
class PreDumpStore:
    def __init__(self, root: str, keep: int = KEEP): ...
    def save(self, role: str, club_token: int, club_name: str, block: bytes,
             date: datetime.date) -> DumpInfo: ...        # OSError / ValueError on failure
    def list(self) -> list[DumpInfo]: ...                  # crescente per numero; salta le voci rotte
    def load(self, number: int) -> tuple[bytes, DumpInfo] | None: ...   # None se manca o non torna l'impronta
```
File: `predump\NNNNNN.bin.z` e `predump\NNNNNN.json` (sei cifre), scrittura atomica e compressione come in `snapshots.py` (riusare, non copiare, ciò che si può importare). `App(..., predumps=None)`.

Regole nella finestra (`_start_auto`), solo se `predumps` non è `None`:

1. Dopo `_auto_can_start()` e prima di `focus_game()`: `auto_wait_var` = `Salvo il dump…`, `update_idletasks()`, poi `block = mon.read_loaded_block()`.
2. Rifiuto, senza avviare, con riga di registro `Passaggio automatico non avviato: dump non riuscito (%s).` e motivo: `blocco non leggibile` se `block is None`; `il mondo in gioco è cambiato` se club o data del blocco differiscono da quelli dello stato usato per l'avvio; il testo dell'eccezione se `save` solleva.
3. Riuscito: riga `Dump n. %d salvato: %s al %s.` (numero, nome del club, data `gg/mm/aaaa` come le altre righe), poi l'avvio di oggi.
4. `save` cancella i dump più vecchi oltre `keep` solo dopo aver scritto quello nuovo; un errore nella cancellazione non fa fallire `save`.

- [ ] **Step 1: Test del deposito** (falliscono): andata e ritorno; numerazione che continua dopo una rotazione; restano gli ultimi 10; `load` di un file alterato → `None`; blocco di dimensione sbagliata → `ValueError`; cartella non creabile → `OSError` e nessun file `.tmp` rimasto (Review Focus 2); `list` salta un JSON rotto.
- [ ] **Step 2:** implementare, verdi.
- [ ] **Step 3: Test della finestra** (falliscono): dump salvato prima di `focus_game` e prima di ogni tasto (ordine delle chiamate); i tre rifiuti con le righe esatte, motore fermo in `IDLE`, pulsante di nuovo attivo; con `predumps=None` tutto come prima.
- [ ] **Step 4:** implementare; `_run()` passa `predump.PreDumpStore(os.path.join(app_dir, "predump"))`.
- [ ] **Step 5: README**: paragrafo "Dump prima del passaggio" (dove sta, quanti, a cosa serve, cosa non contiene: le trattative in corso).
- [ ] **Step 6:** suite verde. **Commit** `feat: dump the block before every automatic switch`.

---

### Task 6: Opzione "Salva sempre prima di uscire"

**Files:**
- Modify: `dualml/config.py`, `dualml/autoswitch.py`, `dualml/app.py`, `tests/test_config.py`, `tests/test_autoswitch.py`, `tests/test_app.py`, `README.md`

**Interfaces:**
- Produces: `config.Config.always_save: bool = False`; `Switcher.start(now, status, advice, force_save: bool = False)`; `Switcher.tick(now, status, advice, in_front, key_ok=True, saved=False)`; `app.AUTO_STARTED_LOAD_SAVE = "Passaggio automatico avviato: salvo, poi carico l'altro mondo."`; casella `App.always_chk` con variabile `App.always_var`.

Regole:

1. Config: voce assente nel file → `False` (Review Focus 1); valore non booleano → come gli altri campi sbagliati. `save` la scrive sempre.
2. Motore: `force_save` conta solo se l'avvio è da consiglio "carica". In quel caso il percorso è FOCUS → SAVING → WAIT_SAVED → EXITING… come da "salva", ma il consiglio atteso in FOCUS e SAVING è "carica" verso il mondo di arrivo, e in WAIT_SAVED si prosegue solo quando `saved` è stato `True` in un giro **e** il consiglio è "carica" verso il mondo di arrivo. Nell'attesa sono ammessi "carica" verso l'arrivo, "salva" e `WAIT_COPY`; altro consiglio → fermo con il suo testo. `saved` conta solo se visto in WAIT_SAVED: un `True` in FOCUS o SAVING si ignora e non resta. Senza `saved` entro `SAVE_TIMEOUT` → `MSG_SAVE_TIMEOUT`. `POST_SAVE_WAIT` vale come sempre.
3. Finestra: `saved` diventa vero quando, a passaggio in corso e dopo l'ultimo tasto del salvataggio (fase WAIT_SAVED), arriva un evento di slot con `event.role == event.loaded_role ==` mondo di partenza e `event.date ==` data all'avvio; resta vero fino alla fine del passaggio.
4. Casella `Salva sempre prima di uscire` nel riquadro del passaggio, sotto i pulsanti. Al clic: `config.save` subito; se fallisce, riga `Impossibile salvare le impostazioni: %s` e la casella torna com'era. Disattivata durante un passaggio.
5. Riga di avvio: da "carica" con l'opzione accesa → `AUTO_STARTED_LOAD_SAVE`; gli altri due casi come oggi.

- [ ] **Step 1: Test** (falliscono) per ognuna delle cinque regole; in più: da "salva" con `force_save=True` il comportamento è identico a oggi; un evento di slot dell'altro mondo o con altra data non vale come `saved`.
- [ ] **Step 2:** implementare. **Step 3: README** (opzione, durata circa 83 s invece di 47 s). **Step 4:** suite verde. **Commit** `feat: option to always save before leaving a world`.

---

### Task 7: `blockwrite` e `restoredump`

**Files:**
- Create: `dualml/blockwrite.py`, `dualml/restoredump.py`, `tests/test_blockwrite.py`, `tests/test_restoredump.py`
- Modify: `dualml/app.py` (segnaposto `auto.lock`), `tests/test_app.py`, `.gitignore` (`auto.lock`), `README.md`

**Interfaces:**
- Consumes: `predump.PreDumpStore`, `menustate.MenuReader`, `process.GameProcess`, `blockmap`.
- Produces:

```python
# dualml/blockwrite.py — the only module that opens the game for writing
CHUNK = 0x100000
class BlockWriter:
    def __init__(self, pid: int, kernel32=None): ...   # QUERY|VM_READ|VM_WRITE|VM_OPERATION
    def write(self, base: int, data: bytes) -> bool: ...   # a pezzi; False al primo pezzo fallito
    def close(self) -> None: ...

# dualml/restoredump.py
LOCK_MAX_AGE = 300.0     # secondi: un auto.lock più vecchio è un residuo
def refusal(loaded: bytes | None, dump: bytes | None, info, menu, lock_age: float | None) -> str | None
def run(argv, *, store, game, out, ask, clock) -> int    # 0 fatto, 1 rifiutato o fallito, 2 uso sbagliato
def main(argv=None) -> int
```
`App(..., lock_path=None)`: all'avvio di un passaggio scrive in `lock_path` l'ora (`time.time()`), alla fine lo cancella; errori ignorati. `_run()` passa `os.path.join(app_dir, "auto.lock")`.

Comportamento di `python -m dualml.restoredump`:

- senza argomenti: elenco dei dump (`numero  mondo  data  ora`), uscita 0;
- argomento = numero di un dump, oppure percorso di un `.bin.z` con il suo `.json` accanto; `--si` salta la conferma.
- Rifiuti, in quest'ordine, ciascuno con il suo testo e uscita 1, zero scritture: `Il gioco non è avviato.` · `Avvia questo comando come amministratore.` · `Nessuna Master League caricata, oppure più di una: carica il mondo giusto e fermati sul menu.` · `Dump n. %d non leggibile o alterato.` · `Il dump è di %s, nel gioco c'è %s: carica il mondo giusto.` · `Il menu della Master League non è pronto.` (solo se `menu.ready is False`; `None` non rifiuta) · `DualML sta eseguendo un passaggio automatico: aspetta che finisca.` (`auto.lock` più giovane di `LOCK_MAX_AGE`).
- Poi mostra `Nel gioco: %s al %s` / `Nel dump:  %s al %s` e chiede di scrivere `ripristina`; altro → `Annullato.`, uscita 1.
- Salva il blocco attuale con `store.save(...)` e dice `Blocco attuale salvato come dump n. %d.`; se fallisce: rifiuto, zero scritture.
- Scrive, rilegge, confronta. Uguale → `Ripristino completato. Controlla il menu del gioco, poi salva dal gioco nello slot giusto.`, uscita 0. Diverso o scrittura fallita → `Ripristino NON riuscito: la memoria non corrisponde al dump. Per tornare indietro: ripristina il dump n. %d, oppure esci senza salvare e ricarica.`, uscita 1. Nessun secondo tentativo.
- Non tocca nulla fuori dal blocco.

- [ ] **Step 1: Test** (falliscono), tutti con oggetti finti, nessun processo vero: ogni rifiuto con testo esatto e zero chiamate a `write` (Review Focus 4); `auto.lock` vecchio di 301 s non rifiuta, di 299 s sì, file illeggibile non rifiuta (Review Focus 5); conferma sbagliata; salvataggio preventivo prima della scrittura (ordine); rilettura diversa → uscita 1 e messaggio con il numero del dump preventivo; `BlockWriter.write` con un `kernel32` finto: pezzi da `CHUNK`, stop al primo fallimento, maschera di apertura `0x0438`; un test in sottoprocesso: dopo `import dualml.app`, `dualml.blockwrite` e `dualml.restoredump` non sono in `sys.modules`; `App` scrive e cancella `auto.lock`.
- [ ] **Step 2:** implementare. **Step 3: README**: sezione "Ripristino di un dump" (uso, controlli, limiti; affidabilità "da provare" finché il Task 8 non la aggiorna). **Step 4:** suite verde. **Commit** `feat: command-line restore of a block dump`.

---

### Task 8: Prova del ripristino sul gioco vero

**Files:**
- Modify: `docs/re-notes.md` (sezione "Prova del ripristino di un dump (29/11/2026)"), `README.md`

- [ ] **Step 1: Rumore.** Con un mondo fermo sul menu, due letture del blocco a 30 s di distanza: elenco degli intervalli di byte che cambiano da soli.
- [ ] **Step 2: Controlli negativi**, senza `--si` e rispondendo `no` quando serve: dump dell'altro mondo; copia di un dump con un byte alterato (in una cartella di lavoro, non in `predump\`); gioco sul menu principale. Atteso: rifiuto con il testo giusto, blocco in memoria invariato (sha256 prima e dopo, tolto il rumore).
- [ ] **Step 3: Prova completa** nel mondo dello slot 1, passi 1–5 della spec §4.3, con schermate di calendario, rosa e notizie prima del salvataggio. Il dump P1 si prende con un piccolo script che usa `PreDumpStore` (o con un passaggio automatico fermato con `Ferma` prima del primo tasto). Salvare nello slot solo dopo che le schermate mostrano lo stato D1 senza anomalie.
- [ ] **Step 4:** confronto dopo "salva, esci, ricarica": blocco contro P1, tolto il rumore; elencare ogni differenza residua.
- [ ] **Step 5:** ripetere i passi 3–4 nel mondo dello slot 2.
- [ ] **Step 6: Verdetto** in `re-notes` e nel README: affidabile / affidabile con limiti (quali) / non affidabile. Se il gioco si blocca o i dati risultano rotti: ripristinare lo slot dalla copia `save_prima_2c` o da una copia di DualML, scriverlo, e dichiarare lo strumento non affidabile nel README.
- [ ] **Step 7: Commit** `docs: real-game test of the dump restore`.

---

### Task 9: Prova finale e documenti

**Files:**
- Modify: `docs/re-notes.md` (sezione "Prova finale della fase 2c"), `README.md`, `docs/design.md` (una riga in §7, questione "momento sicuro": chiusa o no, con rimando)

- [ ] **Step 1:** suite completa, output nel rapporto.
- [ ] **Step 2: Prova sul gioco** secondo spec §5, punto per punto, con una riga di esito per punto: 6 passaggi alternati con "avanti" in mezzo e tempi del pulsante rispetto al ritorno del menu; cursore su altra scheda; sottomenu aperto; un dump per passaggio e rotazione a 10 (11 avvii: per arrivare a 11 si possono usare avvii fermati con `Ferma`); opzione accesa e spenta su un passaggio da "carica"; `Ferma`; durata del dump (dal clic alla riga `Dump n. … salvato`).
- [ ] **Step 3: Stato finale:** slot 1 e 2 coerenti con `stato.json`; nessun file `ML…` nuovo fuori coppia rispetto all'inizio della sessione; elenco dei dump in `predump\`.
- [ ] **Step 4: Documenti** allineati a ciò che è stato misurato (durate, cosa controlla il pulsante, limiti). Nessuna frase che prometta più di quanto provato.
- [ ] **Step 5: Commit** `docs: phase 2c acceptance on the real game`.
