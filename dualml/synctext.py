"""Italian texts of the sync: every sentence the user reads about it.

Pure string functions over the machine codes of `sync.giro` (Move), `sync.gate`
(Finding), `sync.birthcheck` (Refusal) and `syncwrite` (Outcome.code). Club and
player names come only from `Names` (`player_names` reads a block's). A code without a text never raises: it gives the
"Sincronizzazione non possibile" sentence with the code as technical detail.
Offsets and tokens never appear, except inside a "Dettaglio tecnico".
"""
import datetime
import os
from collections.abc import Sequence
from dataclasses import dataclass, field

from dualml import blockmap, fileio
from dualml.sync import gate, giro, layout as L, verify

UNKNOWN_CLUB = "club sconosciuto"
UNKNOWN_PLAYER = "giocatore n. %s"
UNKNOWN = "?"


@dataclass(frozen=True)
class Names:
    """Club names of the pair (`a`, `b`), of every club token (`clubs`) and of every
    player id (`players`)."""
    a: str
    b: str
    clubs: dict[int, str] = field(default_factory=dict)
    players: dict[int, str] = field(default_factory=dict)
    # R87: {player id: (deal number, copy of the forget's mark)} of the deals «Dimentica gli
    # affari» took from the pair (`pair.forgotten_players`; copy None: none from before the forget,
# R88), for the text of a stop on them
    forgotten: dict[int, tuple[int, int | None]] = field(default_factory=dict)

    def club(self, token) -> str:
        """The name of a club token, or "club sconosciuto"."""
        try:
            return self.clubs.get(token) or UNKNOWN_CLUB
        except TypeError:           # an unhashable token
            return UNKNOWN_CLUB

    def player(self, player_id) -> str:
        """The name of a player id, or "giocatore n. {id}"."""
        try:
            return self.players.get(player_id) or UNKNOWN_PLAYER % (player_id,)
        except TypeError:           # an unhashable id
            return UNKNOWN_PLAYER % (player_id,)


def player_names(block: bytes) -> dict[int, str]:
    """{player id: name} from the player records of `block` (`blockmap.players`)."""
    return {p.player_id: p.name for p in blockmap.players(block)}


# Progress and fixed messages (plain strings; `{x}` / `%d` slots are filled by the caller).
TRANSPLANT_DONE = ("{b} ha ricevuto il mondo della master al {date}. "
                   "Le classifiche a schermo si aggiornano alla prossima giornata.")
# the transplant checked with the master's tables copied (Task 9)
TRANSPLANT_DONE_TABLES = "{b} ha ricevuto il mondo della master al {date}, classifiche comprese."
# the notes of the copy of the master's tables ({n}: a count)
TABLES_COPIED = "Classifiche, marcatori e assist della master copiati nella slave ({n} competizioni)."
TABLES_NOT_COPIED = ("{n} classifiche della master non hanno un posto nella slave: lì restano "
                     "quelle della slave fino alla prossima giornata.")
# the same for a count of one (ruling R69 (2))
TABLES_COPIED_ONE = "Classifiche, marcatori e assist della master copiati nella slave (1 competizione)."
TABLES_NOT_COPIED_ONE = ("1 classifica della master non ha un posto nella slave: lì resta quella "
                         "della slave fino alla prossima giornata.")
TABLES_NO_PHOTO = ("Manca la fotografia delle classifiche della master: nella slave restano "
                   "indietro fino alla prossima giornata.")
WRITING_TABLES = "Copio le classifiche della master nella slave…"
# the region not found before its write (ruling R22; the gate's code stays "no_world")
TABLES_NO_REGION = ("Classifiche del gioco non trovate in memoria: non vengono copiate. Il "
                    "trapianto è già scritto: salva nel gioco e ricarica come sempre.")
# after any other copy of the tables that wrote nothing, below its own line (ruling R24)
TABLES_SKIPPED = ("Le classifiche non sono state copiate. Il trapianto è già scritto: salva nel "
                  "gioco e ricarica come sempre.")
# `syncstep tabelle` over a transplant whose tables are already copied
TABLES_ALREADY = ("Le classifiche sono già state copiate: salva nel gioco, ricarica e poi esegui "
                  "«verifica».")
# T14, Task 18: the season change as a command (`syncstep esegui` without `--prova-stagione`)
NOT_PROVEN_SEASON = ("Il cambio di stagione della coppia è stato provato sul gioco una sola volta: "
                     "resta spento finché l'accettazione non lo riprova. Per la prova di "
                     "accettazione: --prova-stagione.")
# a function built and written on the game once: off until its acceptance check
NOT_PROVEN = ("Questa funzione è stata provata una sola volta sul gioco: resta spenta finché "
              "l'accettazione non la riprova. Per la prova di accettazione: --prova-tabelle.")
SAFETY_DONE = "Prima della scrittura: dump n. %d e copia di sicurezza n. %d."
SAFETY_DONE_DUMP_ONLY = "Prima della scrittura: dump n. %d."
WRITING = "Scrivo nel gioco…"
RELOADING = "Salvo e ricarico per controllare…"
VERIFYING = "Controllo il mondo ricaricato…"
VERIFIED = "Sincronizzazione completata e controllata."
WRITE_LOST = "La scrittura di prima non era stata salvata: la rifaccio."
SYNC_NEEDED = "Sincronizzazione necessaria prima di giocare: premi «Esegui passaggio»."
# the turn-rule reasons whose text asks for the press now (161, 167, 169, the deals'): the
# window shows such a reason in place of SYNC_NEEDED when the loaded world's step writes
# (stage 24 D-c). Not "clash": its day text asks for the press after the match
PRESS_REASONS = frozenset({"ai_moves_undo", "return_before_clash", "clash_jump",
                           "deal_to_write", "deal_to_slave", "b_market_carry", "b_market_loop",
                           "season_sync",                 # T12 review S3: keeps «Non premere «Stagione successiva»»
                           "season_carry", "season_transplant", "season_master_league"})   # T14
# F-11 (stage 23, D23; proposed, the owner decides: T4): the advice shown while a chain runs, in
# place of one that says to press «Esegui passaggio» (the button is off until the chain ends)
CHAIN_RUNNING = "Passaggio in corso: aspetta la fine, non serve premere niente."
REGION_MISSING = ("Classifiche del gioco non trovate in memoria: la fotografia di questo mondo "
                  "è senza classifiche.")
BIRTH_BUTTON = "Fai nascere la coppia"
BIRTH_HINT = ("Per far nascere la coppia carica la master (slot {slot}) e premi "
              "«Fai nascere la coppia».")
BIRTH_DONE = "Coppia nata: i due mondi sono uguali, tranne la parte di {b}."
# the window (or a syncstep command) started while the other holds DualML's mutex
ALREADY_RUNNING = "DualML è già aperto (la finestra o un comando syncstep): chiudilo prima."
BIRTH_ALREADY = "La coppia è già nata."
# a write of the birth whose check after the reload has not run yet (% role, slot)
BIRTH_PENDING = ("C'è una scrittura nella %s ancora da controllare: carica lo slot %d e premi "
                 "«Fai nascere la coppia».")
# the same with its world loaded (% role)
BIRTH_PENDING_HERE = ("C'è una scrittura nella %s ancora da controllare: premi «Fai nascere la "
                      "coppia» per controllarla e continuare la nascita.")
# the slave born, the master not yet, nothing pending (% master slot)
BIRTH_FINISH = ("La slave è già nata: carica la master (slot %d) e premi «Fai nascere la coppia» "
                "per finire la nascita.")
QUESTION_TAIL = " Passo lo stesso?"
# a write whose check after the reload has not run yet: the view of the other world
# (and a click there) stops, the write gate refuses a second write (% role, slot)
PENDING_ELSEWHERE = ("C'è una scrittura nella %s ancora da controllare: carica lo slot %d e premi "
                     "«Esegui passaggio».")
# the same with no world loaded: the reason of the LOAD advice for that world (% role)
PENDING_LOAD = ("C'è una scrittura nella %s ancora da controllare: caricala e premi "
                "«Esegui passaggio».")
PENDING_NOT_CHECKED = "C'è una scrittura nella %s ancora da controllare: non scrivo nulla."
# the check after the reload found the written block itself: no save and reload happened
NOT_RELOADED = ("Il mondo scritto non risulta salvato e ricaricato: nessun controllo. "
                "Premi di nuovo «Esegui passaggio».")
PAIR_SAVE_FAILED = "Impossibile aggiornare lo stato della coppia: %s"
# coppia.json set aside as coppia.json.rotto (its content is not a pair), or such a file
# still on disk: logged once by the window, told first by every syncstep command; no
# write until a restore or a new registration (ruling R30: what each way out costs)
PAIR_BROKEN = ("ATTENZIONE: il file della coppia (coppia.json) non era leggibile ed è stato messo "
               "da parte come coppia.json.rotto. Finché è così DualML non scrive nulla. Dalla "
               "finestra di DualML puoi ripristinare una copia di sicurezza (a gioco chiuso) o "
               "registrare altri club, ma in entrambi i casi la coppia di adesso finisce: a "
               "stagione iniziata non si può far rinascere. Se invece vuoi tenerla: chiudi DualML, "
               "guarda coppia.json.rotto e, se è a posto, rinominalo in coppia.json (un coppia.json "
               "messo accanto non conta finché esiste il file .rotto).")
# F-5 (ruling R72): a file of DualML that could not be written or read even after a few
# seconds of retries (`fileio.Busy`, `fileio.Unreadable`): another program holds it open.
# {name}: the file; {again}: what to do next (AGAIN_*)
_HOLDER = ("probabilmente un altro programma lo tiene aperto in questo momento (un antivirus, un "
           "programma di backup o di sincronizzazione, un comando syncstep)")
# coppia.json could not be opened or read now, after the retries (ruling R30, F-5): not set
# aside, the run held in memory, the next start reads it again. m-1 (R76): no system error
# text («[Errno 13] …», a path); `.format(detail=…)` is still accepted and not shown
PAIR_UNREADABLE = ("ATTENZIONE: il file della coppia (coppia.json) in questo momento non si legge: "
                   + _HOLDER + ". DualML non scrive nulla finché non lo legge: chiudi il programma "
                   "che lo sta usando, se lo conosci, poi chiudi DualML e riaprilo. Il file non è "
                   "stato toccato e non si è perso nulla.")
FILE_BUSY = ("Non riesco a scrivere il file {name} di DualML: " + _HOLDER + ". Non si è perso "
             "nulla. Chiudi il programma che lo sta usando, se lo conosci, e {again}.")
FILE_UNREADABLE = ("Non riesco a leggere il file {name} di DualML: " + _HOLDER + ". Il file non è "
                   "stato toccato e non si è perso nulla. Chiudi il programma che lo sta usando, "
                   "se lo conosci, e {again}.")
AGAIN_WINDOW = "premi di nuovo il pulsante"
AGAIN_COMMAND = "ripeti il comando"
AGAIN_START = "riapri DualML"
# the window: the pair changed (a stop, a check done) but coppia.json could not be written; the
# pair in memory holds, every action stops until the file is written (retried by itself)
PAIR_NOT_SAVED = ("Non riesco a scrivere il file coppia.json di DualML: " + _HOLDER + ". Non si è "
                  "perso nulla: DualML ricorda lo stato della coppia e non fa nient'altro finché "
                  "non riesce a scriverlo; ci riprova da solo ogni mezzo minuto e a ogni pulsante "
                  "premuto. Chiudi il programma che sta usando il file, se lo conosci, e non "
                  "chiudere DualML finché questo messaggio non sparisce.")
PAIR_SAVED_AGAIN = "Il file coppia.json è stato scritto: DualML riprende."
# R76 (m-8): coppia.json written by a restore or a registration, coppia.json.rotto still held
ROTTO_NOT_RENAMED = ("Non riesco a rinominare il file coppia.json.rotto di DualML: " + _HOLDER + ". "
                     "Il file coppia.json è scritto e non si è perso nulla; DualML riprova da solo a "
                     "ogni pulsante premuto. Se DualML viene chiuso prima, al prossimo avvio si ferma "
                     "di nuovo per quel file: allora chiudi il programma che lo usa e ripeti il "
                     "ripristino (o la registrazione).")
# F-5b (ruling R73): the same hold for a save error of another cause (after its detail)
PAIR_KEPT = ("Non si è perso nulla: DualML ricorda lo stato della coppia e non fa nient'altro "
             "finché non riesce a scriverlo; ci riprova da solo ogni mezzo minuto e a ogni "
             "pulsante premuto. Non chiudere DualML finché questo messaggio non sparisce.")
# closing the window while the pair decided is still not on disk (asked, "no" by default)
CLOSE_UNSAVED = ("Il file coppia.json non è ancora scritto: probabilmente un altro programma lo "
                 "tiene aperto. Se chiudi DualML adesso, l'ultimo stato della coppia (per esempio "
                 "un ripristino, uno stop o un controllo appena fatto) va perso e al prossimo avvio "
                 "DualML riparte da quello di prima. Chiudere lo stesso?")
# a written block DualML could not remove after a check (harmless: the next write replaces it)
FILE_NOT_REMOVED = ("Non riesco a cancellare il file {name} di DualML: un altro programma lo tiene "
                    "aperto. Non serve fare niente: la prossima scrittura lo sostituisce.")


def _file_name(e) -> str:
    return os.path.basename(getattr(e, "path", "") or "") or "?"


def file_busy(e, again: str) -> str:
    """The plain stop of a file that could not be written (`fileio.Busy`) or read
    (`fileio.Unreadable`) after the retries; `again`: AGAIN_*."""
    text = FILE_UNREADABLE if isinstance(e, fileio.Unreadable) else FILE_BUSY
    return text.format(name=_file_name(e), again=again)


def pair_not_saved(e) -> str:
    """The window's line when the pair file could not be written: PAIR_NOT_SAVED
    after the retries (`fileio.Busy`), else PAIR_SAVE_FAILED with the error and the
    same hold (PAIR_KEPT: DualML keeps it, do not close; F-5b)."""
    if isinstance(e, fileio.Busy):
        return PAIR_NOT_SAVED
    return PAIR_SAVE_FAILED % (str(e) or type(e).__name__) + " " + PAIR_KEPT


# F-6 (ruling R82 (2)): dualml.json missing or not valid while the program's folder holds a pair
# file, its stores or backup copies (`config.Missing`): the window and `syncstep` stop; {again}:
# AGAIN_START / AGAIN_COMMAND. R84 (m-3): each gives every way out that works (the file of before
# back, or a fresh start with the pair's files moved away) and none that cannot. R86 (r-2): "o
# potrebbero esserci" (the stop also comes from a folder that cannot be listed, R84 (m-5))
CONFIG_MISSING = ("Manca il file delle impostazioni di DualML (dualml.json), ma nella cartella di DualML "
                  "ci sono, o potrebbero esserci, una coppia di salvataggi o le sue copie. DualML non "
                  "parte con le impostazioni di base, perché indicano gli slot 1 e 2, che potrebbero non "
                  "essere quelli della coppia: non ho toccato nulla. Per continuare la coppia rimetti al suo posto il file "
                  "dualml.json di prima e {again}. Se invece vuoi ricominciare senza questa coppia, sposta "
                  "in un'altra cartella, senza cancellarli, il file coppia.json, gli eventuali file "
                  "coppia.json.rotto, le cartelle sync, predump e snapshots e le cartelle numerate delle "
                  "copie dentro backups, poi {again}: DualML parte con le impostazioni di base e i due "
                  "club vanno registrati di nuovo.")
CONFIG_SET_ASIDE = ("Il file delle impostazioni di DualML (dualml.json) non era valido ed è stato messo "
                    "da parte come dualml.json.rotto, ma nella cartella di DualML ci sono, o potrebbero "
                    "esserci, una coppia di salvataggi o le sue copie. DualML non parte con le impostazioni di base, perché "
                    "indicano gli slot 1 e 2, che potrebbero non essere quelli della coppia: non ho "
                    "toccato altro. Per continuare la coppia rimetti il file dualml.json di prima e "
                    "{again} (dualml.json.rotto è il file non valido: rinominalo dualml.json solo se lo "
                    "hai corretto). Se invece vuoi ricominciare senza questa coppia, sposta in un'altra "
                    "cartella, senza cancellarli, il file coppia.json, gli eventuali file "
                    "coppia.json.rotto, le cartelle sync, predump e snapshots e le cartelle numerate "
                    "delle copie dentro backups, poi {again}: DualML parte con le impostazioni di base e "
                    "i due club vanno registrati di nuovo.")
# m-a (F-6 re-check): the rename can fail for other reasons than a program holding the file
CONFIG_INVALID = ("Il file delle impostazioni di DualML (dualml.json) non è valido e non sono riuscito a "
                  "metterlo da parte (forse un altro programma lo tiene aperto, o il file è di sola "
                  "lettura, o in quella cartella non si può scrivere), ma nella cartella di "
                  "DualML ci sono, o potrebbero esserci, una coppia di salvataggi o le sue copie. DualML "
                  "non parte con le impostazioni di base, perché indicano gli slot 1 e 2, che potrebbero "
                  "non essere quelli della coppia: non ho toccato nulla. Se un altro programma tiene "
                  "aperto dualml.json, prima chiudilo; se il file è di sola lettura, togli la sola "
                  "lettura. Poi, per continuare la coppia, sostituisci dualml.json con "
                  "il file di prima e {again}. Se invece vuoi ricominciare senza questa "
                  "coppia, sposta in un'altra cartella, senza cancellarli, il file dualml.json, il file "
                  "coppia.json, gli eventuali file coppia.json.rotto, le cartelle sync, predump e "
                  "snapshots e le cartelle numerate delle copie dentro backups, poi {again}: DualML "
                  "parte con le impostazioni di base e i due club vanno registrati di nuovo.")
# R83: the window's first start could not write dualml.json (a Registro line); {error}: plainly
CONFIG_NOT_WRITTEN = ("Non sono riuscito a creare il file delle impostazioni di DualML (dualml.json): "
                      "{error}. Per ora DualML usa le impostazioni di base. Senza questo file, se intanto "
                      "DualML fa copie dei salvataggi, alla prossima apertura si ferma: chiudi DualML, "
                      "controlla che nella sua cartella si possa scrivere e riaprilo.")


def config_not_written(e: BaseException) -> str:
    return CONFIG_NOT_WRITTEN.format(error=fileio.plain(e))


def config_stop(e, again: str) -> str:
    """The stop of `config.Missing` `e` (R82 (2)): set aside (now or by an earlier start),
    CONFIG_SET_ASIDE; not valid and still there, CONFIG_INVALID; else CONFIG_MISSING."""
    if e.set_aside:
        return CONFIG_SET_ASIDE.format(again=again)
    return (CONFIG_INVALID if e.invalid else CONFIG_MISSING).format(again=again)


# F-6 (ruling R82 (1)): the pair file was made for other settings (`pair.binding_differences`):
# {was} / {now}, the pieces that differ, joined by ", "
BINDING_HOLD = ("La coppia di salvataggi è stata fatta per {was}, ma le impostazioni di DualML "
                "(dualml.json) ora indicano {now}. Finché non coincidono DualML non scrive nel gioco, "
                "non salva, non ripristina, non fa copie dei salvataggi e non cambia nulla della "
                "coppia: non ho toccato niente. Per continuare la coppia rimetti le impostazioni "
                "com'erano e riapri DualML.{back} Se invece vuoi chiudere questa coppia di proposito, "
                "nella finestra di DualML premi «Registra come master» o «Registra come slave» e "
                "conferma: la coppia finisce e a stagione iniziata non si può far rinascere.")
# R84 (m-2): a hold of the clubs only, where registering the pair's own club back keeps the pair
# (`SyncController.registration_question` asks nothing, `set_config` lifts the hold); {clubs}:
# each BINDING_CLUB_BACK_ONE, joined by " e "; R86 (r-3): BINDING_CLUB_BACK_REPLACE when another
# club is registered in that role now (the window then asks «… Sostituire con …?», and yes keeps
# the pair: `keeps_pair`)
BINDING_CLUB_BACK = " Oppure registra di nuovo {clubs}: la coppia resta com'è."
BINDING_CLUB_BACK_ONE = "{club} come {role} (carica lo slot {slot} e premi «Registra come {role}»)"
BINDING_CLUB_BACK_REPLACE = ("{club} come {role} (carica lo slot {slot}, premi «Registra come {role}» e "
                             "alla domanda «Sostituire…» rispondi sì)")
# R86 (2): «Copia ora» pressed while the pair is held for other settings: refused, nothing made.
# m-b (F-6 re-check): the parenthesis true in every hold (one of the clubs only keeps the slots)
COPY_HELD = ("Copia non fatta, niente è stato toccato: la coppia di salvataggi è ferma perché le "
             "impostazioni di DualML non sono quelle per cui è stata fatta, e finché resta ferma DualML "
             "non fa copie dei salvataggi (con le impostazioni di adesso DualML non può sapere se quei "
             "salvataggi sono quelli della coppia). Per continuare la coppia rimetti le impostazioni "
             "com'erano e riapri DualML. Se ti serve una copia di quei salvataggi, copia i file a mano "
             "dalla cartella dei salvataggi del gioco.")
BINDING_FOLDER = "la cartella dei salvataggi {folder}"
BINDING_SLOTS = "gli slot {m} (master) e {s} (slave)"
BINDING_CLUBS = "i club {a} (master) e {b} (slave)"
BINDING_OTHER_CLUBS = "altri club"            # a pair file of before F-6: its clubs' names not known
NO_CLUB = "nessun club registrato"
# R82 (5): a pair file of before F-6 takes the settings of its first load (a Registro line)
BINDING_ADOPTED = ("Coppia legata agli slot {m} (master, {a}) e {s} (slave, {b}) della cartella dei "
                   "salvataggi {folder}: da ora DualML la usa solo con queste impostazioni.")
# R82 (3): registering over a pair (the question, "no" keeps everything; then its Registro line)
REGISTER_ENDS_PAIR = ("La coppia di salvataggi è tra {a} (master, slot {m}) e {b} (slave, slot {s}). "
                      "Se registri {c} come {role}, la coppia finisce: DualML la dimentica (le copie di "
                      "sicurezza restano) e a stagione iniziata non si può far rinascere. Far finire la "
                      "coppia e registrare {c}?")
REGISTER_KEPT = ("Registrazione annullata: la coppia tra {a} e {b} resta com'era e le impostazioni non "
                 "sono cambiate.")
# R82 (4): a backup copy made for other slots (refused before any file moves); the safety copy
# of a restore, named by the slots it holds
RESTORE_FOREIGN = ("Ripristino non eseguito, niente è stato toccato: la copia n. {n} è stata fatta per "
                   "{slots}, non per gli slot {m} e {s} delle impostazioni di adesso. Scegli una copia "
                   "di questi slot.")
# R84 (m-4): a pair file of before F-6 (no binding: its slots not known) while a club is not
# registered: no restore over it, before any file moves
RESTORE_NOT_BOUND = ("Ripristino non eseguito, niente è stato toccato: un club della coppia di salvataggi "
                     "non è registrato, e finché non lo è DualML non sa per quali slot è stata fatta la "
                     "coppia. Registra il master e lo slave (carica ogni slot e premi «Registra come "
                     "master» o «Registra come slave») e riprova.")
SAFETY_KEPT = ("I salvataggi precedenti {slots} sono stati conservati nella copia di sicurezza n. {n} "
               "(prima del ripristino).")


def _club_or_none(name: str, token) -> str:
    if name:
        return name
    return UNKNOWN_CLUB if token is not None else NO_CLUB


def _binding_pieces(diffs, folder: str, m, s, a: str, b: str) -> str:
    pieces = {"folder": BINDING_FOLDER.format(folder=folder),
              "slots": BINDING_SLOTS.format(m=m, s=s),
              "clubs": BINDING_CLUBS.format(a=a, b=b)}
    return ", ".join(pieces[d] for d in ("folder", "slots", "clubs") if d in diffs)


def binding_hold(diffs, was, now) -> str:
    """BINDING_HOLD for the differences `diffs` ("folder", "slots", "clubs") between the
    binding `was` (a `pair.Binding`; None: a pair file of before F-6 whose clubs differ) and
    the settings `now` (a `config.Config`), by name."""
    now_text = _binding_pieces(
        diffs, now.save_dir, now.master.slot, now.slave.slot,
        _club_or_none(now.master.club_name, now.master.club_token),
        _club_or_none(now.slave.club_name, now.slave.club_token))
    if was is None:
        was_text = BINDING_OTHER_CLUBS
    else:
        was_text = _binding_pieces(diffs, was.save_dir, was.master_slot, was.slave_slot,
                                   _club_or_none(was.master_name, was.master_club),
                                   _club_or_none(was.slave_name, was.slave_club))
    return BINDING_HOLD.format(was=was_text, now=now_text, back=_clubs_back(diffs, was, now))


def _clubs_back(diffs, was, now) -> str:
    """BINDING_CLUB_BACK (R84 (m-2)) when the hold is of the clubs only and registering the
    pair's own club back, in each role that differs, works and keeps the pair: never when the
    club is registered in the other role now (the registration is refused) or not known (a
    pair file of before F-6: `was` None), "" then."""
    if was is None or tuple(diffs) != ("clubs",):
        return ""
    worlds = (("master", was.master_club, was.master_name, was.master_slot, now.master, now.slave),
              ("slave", was.slave_club, was.slave_name, was.slave_slot, now.slave, now.master))
    parts = []
    for role, club, name, slot, mine, other in worlds:
        if club == mine.club_token:
            continue
        if club is None or club == other.club_token:
            return ""
        one = BINDING_CLUB_BACK_ONE if mine.club_token is None else BINDING_CLUB_BACK_REPLACE
        parts.append(one.format(club=_club_or_none(name, club), role=role, slot=slot))
    return BINDING_CLUB_BACK.format(clubs=" e ".join(parts)) if parts else ""


def binding_adopted(b) -> str:
    """BINDING_ADOPTED for the binding `b` (a `pair.Binding`)."""
    return BINDING_ADOPTED.format(m=b.master_slot, s=b.slave_slot, folder=b.save_dir,
                                  a=_club_or_none(b.master_name, b.master_club),
                                  b=_club_or_none(b.slave_name, b.slave_club))


# The "coppia di prova" marker (the owner's decision of 05/12; ruling R91). The line of a test
# pair whose mark fits (the window's banner and Registro, `syncstep stato` and `nascita`, the seed
# scripts): {date} dd/mm/yyyy, {dir} DualML's folder of the mark, {m} / {s} the slots, {a} / {b}
# the clubs; {seed} the seed script's file name
TEST_PAIR_LINE_BIRTH = ("COPPIA DI PROVA — non è la carriera vera. Nata da riga di comando il {date} nella "
                        "cartella di DualML {dir}, per gli slot {m} ({a}) e {s} ({b}).")
TEST_PAIR_LINE_SEED = ("COPPIA DI PROVA — non è la carriera vera. Scritta dallo script di prova {seed} il "
                       "{date} nella cartella di DualML {dir}, per gli slot {m} ({a}) e {s} ({b}).")
TEST_PAIR_TITLE = "Dual Master League — COPPIA DI PROVA"       # the window's title
TEST_PAIR_SUFFIX = " — COPPIA DI PROVA"                         # after the deal window's title
# the window's banner while a test pair is held (the full text is the hold, in the Registro):
# made for another DualML folder, or held in its own folder (other settings, no binding, or F-6)
TEST_PAIR_HELD_ELSEWHERE_BANNER = ("COPPIA DI PROVA FATTA ALTROVE — DualML è fermo e non scrive nulla: il "
                                   "motivo e cosa fare sono nel Registro.")
# F-8 (marker review m-8): neutral, true for every hold in its own folder (other settings, no
# binding, F-6 only, a seed's pair that was «scritta» and not «nata»)
TEST_PAIR_HELD_SETTINGS_BANNER = ("COPPIA DI PROVA FERMA — DualML non scrive nulla: il motivo e cosa fare "
                                  "sono nel Registro.")
# F-8 (m-5): the window could not tell whether this is a test pair (its banner raised): logged
# once (% the error), the title and banner hidden
TEST_PAIR_BANNER_FAILED = ("La finestra non riesce a dire se questa è una coppia di prova: il titolo e la "
                           "striscia della coppia di prova sono nascosti. Per saperlo: python -m "
                           "dualml.syncstep stato. Dettaglio tecnico: %s")
# the hold of a mark made for another DualML folder: {origine} TEST_ORIGIN_*, {mark_dir} the mark's
# folder, {differenze} one TEST_HERE_* phrase per difference, in order
TEST_PAIR_HELD_ELSEWHERE = (
    "ATTENZIONE: questo coppia.json è il file di una COPPIA DI PROVA fatta altrove: {origine} il {date} "
    "per la cartella di DualML {mark_dir}, gli slot {m} ({a}) e {s} ({b}). Qui {differenze}. Finché è così "
    "DualML non scrive nulla e non tocca niente. Se è una prova spostata qui da un'altra cartella: chiudi "
    "DualML, sposta questo coppia.json fuori da questa cartella (non rinominarlo coppia.json.rotto: anche "
    "così la coppia resta ferma) e fai nascere o scrivi di nuovo la coppia di prova qui. Se invece questa è "
    "la cartella della tua carriera vera, questo file non è quello della tua coppia: chiudi DualML e "
    "rimetti qui il coppia.json della tua coppia, se ne hai una copia (DualML non ne tiene). Senza una "
    "copia la tua coppia non si può rimettere: una coppia nuova nasce solo da due carriere al giorno zero.")
TEST_ORIGIN_BIRTH = "nata da riga di comando"
TEST_ORIGIN_SEED = "scritta dallo script di prova {seed}"
TEST_HERE = {"no_binding": "il file non dice per quali impostazioni è stato fatto",
             "dualml_folder": "la cartella di DualML è {here}",
             "save_folder": "la cartella dei salvataggi è {save_dir}",
             "slots": "gli slot registrati sono {m} e {s}",
             "clubs": "i club registrati sono {a} e {b}"}
# the hold in its own DualML folder: F-6's own text (`binding_hold`) under this prefix, or (no
# binding) TEST_PAIR_NO_BINDING; never «altrove», never the way out of a file made elsewhere
TEST_PAIR_HELD_PREFIX = "Questa è una COPPIA DI PROVA ({origine} il {date})."
TEST_PAIR_NO_BINDING = (
    "ATTENZIONE: questo coppia.json porta il segno «coppia di prova» ma non dice per quali impostazioni "
    "è stato fatto: è stato cambiato a mano, non da DualML. Finché è così DualML non scrive nel gioco, non "
    "salva, non ripristina, non fa copie dei salvataggi e non cambia nulla della coppia: non ho toccato "
    "niente. Per continuare rimetti il coppia.json com'era, se ne hai una copia (DualML non ne tiene). Se "
    "invece vuoi chiudere questa coppia di proposito, nella finestra di DualML registra altri club: DualML "
    "chiede conferma.")
# syncstep: a test flag (`_GATED`: --prova-affari, --prova-passi-6-7, --prova-tabelle) on a pair that
# is not a valid test pair; {flag} is the flag actually refused. F-8 (m-9): not «nessuna scrittura»
# (F-6's one-time adoption may just have saved a coppia.json of before F-6, said by its own line);
# (m-8) the normal way named. T2: one wording for the three flags, so no «affare» in it. R145 (T3):
# no «Niente registrato» (it can contradict a coppia.json just saved by adoption, F-8 m-9), and the
# last sentence names no flag (two gated flags may be given at once)
TEST_NOT_MARKED = ("Questa coppia non è una coppia di prova: {flag} vale solo su una coppia di prova "
                   "(nata con python -m dualml.syncstep nascita --coppia-di-prova, o scritta da uno script "
                   "di prova). Il segno si mette solo alla nascita: una coppia già cominciata non può "
                   "prenderlo. Niente scritto nel gioco. Senza le opzioni di prova il comando "
                   "funziona come sempre.")
# syncstep nascita --coppia-di-prova: DualML's folder (% the folder), then the warning (% master
# slot, A, slave slot, B) before the master's slot number is asked
TEST_BIRTH_FOLDER = "Cartella di DualML: %s."
TEST_BIRTH_WARNING = ("COPPIA DI PROVA (--coppia-di-prova): questa coppia nasce come coppia di prova e lo "
                      "resta finché esiste. Una coppia di prova ha poteri di prova: con --prova-affari si "
                      "possono registrare e scrivere nei salvataggi affari tra i due club anche quando la "
                      "loro funzione è ancora spenta nella finestra, cioè non ancora provata con DualML "
                      "(solo le funzioni già provate sul gioco con gli strumenti di prova). Mai sulla tua "
                      "carriera vera: qui la master è lo slot %d (%s), la slave lo slot %d (%s).")
TEST_BIRTH_LATE = ("La nascita di questa coppia è già cominciata senza il segno «coppia di prova»: il segno "
                   "si mette solo al primo passo della nascita, mai dopo. Nessuna scrittura: la coppia resta "
                   "com'è, non di prova. Una coppia di prova nasce da capo, con --coppia-di-prova, dove non "
                   "c'è ancora nessuna coppia.")


def _prova_clubs(mark, binding) -> tuple[str, str]:
    """The names of the mark's two clubs: the binding's names when it has them."""
    names = (binding.master_name, binding.slave_name) if binding is not None else ("", "")
    return _club_or_none(names[0], mark.master_club), _club_or_none(names[1], mark.slave_club)


def _prova_origin(mark) -> str:
    return TEST_ORIGIN_SEED.format(seed=mark.seed) if mark.origin == "seed" else TEST_ORIGIN_BIRTH


def prova_pair_text(mark, binding) -> str:
    """TEST_PAIR_LINE_BIRTH / _SEED for the mark `mark` (a `pair.ProvaMark`) of a pair whose
    binding is `binding` (a `pair.Binding`, None: the clubs are not known by name)."""
    a, b = _prova_clubs(mark, binding)
    line = TEST_PAIR_LINE_SEED if mark.origin == "seed" else TEST_PAIR_LINE_BIRTH
    return line.format(seed=mark.seed, date=_date(mark.marked_on), dir=mark.pair_dir,
                       m=mark.master_slot, s=mark.slave_slot, a=a, b=b)


def _joined(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " e " + parts[-1]


def prova_hold(diffs, mark, binding, now, pair_dir) -> str:
    """The text of the hold of a test pair whose mark does not fit the place it is read in
    (`pair.prova_differences` `diffs`; `mark` and `binding` the pair's, `now` the settings, a
    `config.Config`, `pair_dir` DualML's folder, None: not known). Made for another DualML folder
    ("dualml_folder" in `diffs`): TEST_PAIR_HELD_ELSEWHERE, one phrase per difference. Else (the
    same folder): with no binding TEST_PAIR_NO_BINDING, otherwise TEST_PAIR_HELD_PREFIX followed by
    F-6's own `binding_hold` for the mark's save folder, slots and clubs."""
    origin, date = _prova_origin(mark), _date(mark.marked_on)
    if "dualml_folder" in diffs:
        a, b = _prova_clubs(mark, binding)
        values = dict(here=pair_dir if pair_dir is not None else UNKNOWN, save_dir=now.save_dir,
                      m=now.master.slot, s=now.slave.slot,
                      a=_club_or_none(now.master.club_name, now.master.club_token),
                      b=_club_or_none(now.slave.club_name, now.slave.club_token))
        here = _joined([TEST_HERE[d].format(**values) for d in TEST_HERE if d in diffs])
        return TEST_PAIR_HELD_ELSEWHERE.format(origine=origin, date=date, mark_dir=mark.pair_dir,
                                               m=mark.master_slot, s=mark.slave_slot, a=a, b=b,
                                               differenze=here)
    if "no_binding" in diffs or binding is None:
        return TEST_PAIR_NO_BINDING
    codes = tuple({"save_folder": "folder", "slots": "slots", "clubs": "clubs"}[d]
                  for d in diffs if d in ("save_folder", "slots", "clubs"))
    was = _ProvaWas(mark.save_dir, mark.master_slot, mark.slave_slot, mark.master_club, mark.slave_club,
                    binding.master_name, binding.slave_name)
    return TEST_PAIR_HELD_PREFIX.format(origine=origin, date=date) + " " + binding_hold(codes, was, now)


@dataclass(frozen=True)
class _ProvaWas:
    """What a test pair was made for, as `binding_hold` reads a binding: the mark's save folder,
    slots and clubs, the binding's names."""
    save_dir: str
    master_slot: int
    slave_slot: int
    master_club: int
    slave_club: int
    master_name: str
    slave_name: str


def register_ends_pair(a: str, m, b: str, s, c: str, role: str) -> str:
    return REGISTER_ENDS_PAIR.format(a=a, m=m, b=b, s=s, c=c, role=role)


def register_kept(a: str, b: str) -> str:
    return REGISTER_KEPT.format(a=a, b=b)


def _slot_list(slots) -> str:
    slots = [str(x) for x in slots]
    return slots[0] if len(slots) == 1 else ", ".join(slots[:-1]) + " e " + slots[-1]


def restore_foreign(n, slots, m, s) -> str:
    """RESTORE_FOREIGN: copy `n` covers `slots`, the settings name slots `m` and `s`."""
    what = ("lo slot " if len(slots) == 1 else "gli slot ") + _slot_list(slots)
    return RESTORE_FOREIGN.format(n=n, slots=what, m=m, s=s)


def safety_kept(n, slots) -> str:
    """SAFETY_KEPT: the "prima del ripristino" copy `n` holds the files of `slots`."""
    what = ("dello slot " if len(slots) == 1 else "degli slot ") + _slot_list(slots)
    return SAFETY_KEPT.format(n=n, slots=what)


# a pair file written before the digest unit changed: its squad digest was dropped; logged once
DIGEST_RESET = ("Il controllo della rosa di {b} va rifatto dopo l'aggiornamento: alla prossima "
                "visita alla master DualML la riporta di nuovo.")

# the known change of the game's load after a date jump the reload check accepts
# (`verify.reload_notes`, ruling R65; F-4): in the Registro and in `syncstep verifica`
TIME_STATE_RESET_NOTE = ("Dopo il salto di data, al ricaricamento il gioco ha reimpostato da sé un "
                         "dato noto del giorno corrente: questa differenza è prevista.")

_RESTORE = "Non salvare: chiudi il gioco e ripristina l'ultima copia di sicurezza."


def _date(d) -> str:
    return d.strftime("%d/%m/%Y") if isinstance(d, datetime.date) else UNKNOWN


def _at(data: tuple, i: int, default=UNKNOWN):
    return data[i] if len(data) > i else default


def _one(count) -> bool:
    """A count of exactly one: the singular form (ruling R69 (2)); anything else, an
    unknown count included, the plural."""
    return isinstance(count, int) and not isinstance(count, bool) and count == 1


def _numbers(data: tuple) -> str:
    return ", ".join(str(x) for x in data)


def _error(detail) -> str:
    return "Sincronizzazione non possibile: nessuna scrittura. Dettaglio tecnico: %s" % (detail,)


def _copy_before_master_write(version) -> str:
    """The copy a deal's way out restores: «la copia n. V (di prima che l'affare fosse
    scritto nella master)», or without a known `version` the generic one."""
    if version is not None:
        return "la copia n. %s (di prima che l'affare fosse scritto nella master)" % version
    return "una copia di sicurezza di prima che l'affare fosse scritto nella master"


def reload_notes(notes: Sequence[str]) -> list[str]:
    """The lines of the reload check's notes (`appsync.PendingCheck.notes`)."""
    return [TIME_STATE_RESET_NOTE if code == verify.TIME_STATE_RESET else _error(code)
            for code in notes]


def transplant_done(n: Names, date: datetime.date, tables: bool = False) -> str:
    """The transplant checked; `tables`: the master's tables copied with it."""
    return (TRANSPLANT_DONE_TABLES if tables else TRANSPLANT_DONE).format(b=n.b, date=_date(date))


def safety_done(dump: int, version: int | None = None) -> str:
    """Dump number and, when the save files were copied now, the copy number."""
    return SAFETY_DONE_DUMP_ONLY % dump if version is None else SAFETY_DONE % (dump, version)


def birth_hint(slot: int) -> str:
    return BIRTH_HINT.format(slot=slot)


def birth_done(n: Names) -> str:
    return BIRTH_DONE.format(b=n.b)


def _club_arg(n: Names, value) -> str:
    """A club given as a token (name looked up) or already as a name."""
    return value if isinstance(value, str) else n.club(value)


# T12, Task 16: the stops of the turn rule around 30/06 and 01/07 (rows 3a-3c, 3f). The three that
# ask for a restore name the copy by its number when DualML found it (`version`, RM1: «Ripristina»
# restores both slots, which is what the remedy needs); else the copy of the 30/06 passage is
# described, never «Recupera slot» (it works only under a wrong-slot advice and picks its own copy)
SEASON_STOPS = ("season_change_unproven", "season_skipped_change", "season_order",
                "season_master_past_meeting", "season_past_meeting", "season_master_moved",
                "season_base_unknown", "season_unsynced")


def _is_copy(version) -> bool:
    return isinstance(version, int) and not isinstance(version, bool)


# T12 review S4: the copy recorded with the 30/06 base (the last one made before the passage's write)
_SYNC_COPY = "la copia n. %d (i due slot insieme, l'ultima fatta prima del passaggio del 30/06)"


def _season_copy(version, found: str, missing: str) -> str:
    return found % version if _is_copy(version) else missing


def _season_stop(code: str, n: Names, data: tuple, version, sync_copy=None) -> str:
    if code == "season_change_unproven":
        # data ("master",): row 3a, the master has changed already (T12 review M4)
        stay = " e nella master non avanzare oltre il 01/07" if data and data[0] == "master" else ""
        return ("La coppia è arrivata al cambio di stagione. Il cambio della slave è stato provato sul "
                "gioco una sola volta: resta spento finché l'accettazione non lo riprova. Per ora la "
                "coppia si ferma qui: nella slave non premere «Stagione successiva»%s." % stay)
    if code == "season_unsynced":            # T12 review S3: row 3a without the 30/06 sync
        return ("La master è passata alla nuova stagione prima del passaggio del 30/06 tra i due mondi: "
                "la slave non ha ricevuto l'ultimo ritorno di %s. Nessuna scrittura: ripristina con "
                "«Ripristina» l'ultima copia fatta prima del cambio della master, poi rifai il "
                "passaggio del 30/06." % n.b)
    if code == "season_base_unknown":        # T12 review S1: no base date known at the change
        return ("La coppia è al cambio di stagione, ma DualML non sa più a che punto era la slave: la "
                "base dell'ultimo passaggio non c'è più. Nessuna scrittura. Chiudi il gioco e ripristina "
                "con «Ripristina» l'ultima copia fatta prima di «Stagione successiva»: poi rifai il "
                "passaggio del 30/06 e il cambio di stagione.")
    if code == "season_skipped_change":
        return ("La master è passata alla nuova stagione mentre la slave non era al 30/06: questo caso "
                "non è gestito. Nessuna scrittura: ripristina con «Ripristina» l'ultima copia della "
                "master di prima del cambio di stagione.")
    if code == "season_order":
        return ("La slave è passata alla nuova stagione prima della master: questo ordine non è mai "
                "stato provato. Nessuna scrittura: ripristina con «Ripristina» l'ultima copia della "
                "slave del 30/06.")
    if code == "season_master_past_meeting":
        head = "La master è andata oltre il 01/07. Nessuna scrittura. Chiudi il gioco e ripristina con «Ripristina» "
        if not _is_copy(version) and _is_copy(sync_copy):
            return (head + (_SYNC_COPY % sync_copy) + ", poi rifai il passaggio del 30/06 e il cambio "
                    "della master: il gioco si ferma da solo al 01/07.")
        return head + _season_copy(
            version,
            "la copia n. %d (i due slot insieme): la master torna al 01/07, la slave resta al 30/06.",
            "la copia fatta dopo il passaggio del 30/06 (i due slot insieme) e rifai il cambio della "
            "master: il gioco si ferma da solo al 01/07.")
    if code == "season_past_meeting":
        worlds = tuple(data)
        who = ("La master e la slave sono andate" if len(worlds) > 1
               else "La slave è andata" if worlds == ("slave",) else "La master è andata")
        head = ("%s oltre il 01/07 prima che DualML portasse il mondo nuovo nella slave. Nessuna scrittura. "
                "Chiudi il gioco e ripristina con «Ripristina» " % who)
        if not _is_copy(version) and _is_copy(sync_copy):
            return (head + (_SYNC_COPY % sync_copy) + ", poi rifai il passaggio del 30/06 e i due cambi "
                    "di stagione: il gioco si ferma da solo al 01/07.")
        return head + _season_copy(
            version,
            "la copia n. %d (i due slot insieme): i due mondi tornano al 01/07 con i loro cambi fatti.",
            "la copia fatta dopo il passaggio del 30/06 (i due slot insieme) e rifai i due cambi di "
            "stagione: il gioco si ferma da solo al 01/07.")
    # season_master_moved
    head = ("La master è andata oltre il 01/07 prima che DualML scrivesse il calendario di %s. Nessuna "
            "scrittura. Chiudi il gioco e ripristina con «Ripristina» " % n.b)
    return head + _season_copy(
        version,
        "la copia n. %d (i due slot insieme): la slave resta com'era subito dopo la scrittura di DualML.",
        "la copia fatta dopo il passaggio del 30/06 (i due slot insieme) e rifai il cambio di stagione "
        "della slave.")


# T14, Task 18 and 18a: the stops of the season change that a step or the turn rule gives. Each says
# what is not done and the one thing to do; the ones that end the pair say so (the owner's page:
# «finisce»). Plain words, the same tone as the texts above (R184 and the owner's of 10/12: texts
# count as approved, he reads them in play).
SEASON18_STOPS = ("promotions_differ", "season_tables_moved", "season_no_tables", "ai_move_at_change",
                  "ai_move_after_change", "season_carry_missing", "season_case_unseen",
                  "league_case_changed", "playoffs_not_covered", "coach_changed_club",
                  "league_not_equal", "season_list_shape", "season_not_masters_draw")
# T14 fix round, m4: the carry may have been written in the master before these stops are read; it is the
# owner's own agreement, so it stays there, and the text says so
_RESTORE_JUNE = ("Nessuna scrittura: non giocare la slave e ripristina con «Ripristina» l'ultima copia della "
                 "slave del 30/06. I giocatori degli accordi già portati nella master restano lì.")
_ENDS = "La coppia finisce qui: la carriera di ciascun mondo può andare avanti da sola."


def _role_club(n: Names, role) -> str:
    return n.a if role == "master" else n.b


def _season18(code: str, n: Names, data: tuple, version=None) -> str:
    if code == "promotions_differ":                      # (comps,)
        return ("Le due stagioni nuove hanno squadre diverse in %d campionati: il cambio di stagione "
                "non si può fare. %s" % (len(data), _RESTORE_JUNE))
    if code == "season_tables_moved":                    # (count,)
        return ("Nella slave %s classifiche della nuova stagione stanno in posti diversi da quelli "
                "della master: il cambio di stagione non si può fare. %s" % (_at(data, 0), _RESTORE_JUNE))
    if code == "season_no_tables":
        return ("Mancano le classifiche della master alla prima fermata (la sua fotografia) o quelle "
                "della slave in memoria: il cambio di stagione non si può controllare. Nessuna "
                "scrittura: carica la master, salvala, poi torna alla slave.")
    if code == "ai_move_at_change":                      # (player,)
        return ("Tra il 30/06 e la prima fermata la IA della master ha spostato %s di %s: al cambio "
                "di stagione non è mai stato visto. Nessuna scrittura: per ora la coppia si ferma "
                "qui; non avanzare in nessuno dei due mondi." % (n.player(_at(data, 0)), n.b))
    if code == "ai_move_after_change":                   # (count,)
        return ("La IA della master ha spostato %s giocatori di %s nella prima estate dopo il cambio "
                "di stagione: annullare le sue mosse qui non è ancora stato provato sul gioco. "
                "Nessuna scrittura: per ora la coppia si ferma qui; non avanzare in nessuno dei due "
                "mondi." % (_at(data, 0), n.b))
    if code == "season_carry_missing":                   # (players,)
        who = ", ".join(n.player(x) for x in (data or ()))
        return ("Nella slave %s ha lasciato %s con un accordo preso lì, ma nella master è ancora nella "
                "rosa: prima va portato nella master. Nessuna scrittura: con la master caricata premi "
                "«Esegui passaggio»; non avanzare in nessuno dei due mondi." % (who, n.b))
    if code == "season_case_unseen":                     # (role, club token)
        return ("%s è retrocesso: DualML non ha mai visto un cambio di stagione con una retrocessione. "
                "La coppia finisce qui finché questo caso non sarà provato sul gioco: la carriera di "
                "ciascun mondo può andare avanti da sola." % n.club(_at(data, 1, None)))
    if code == "league_case_changed":
        return ("Dopo il cambio di stagione %s e %s sono nello stesso campionato, oppure non lo sono "
                "più: DualML non ha mai visto questo caso. %s" % (n.a, n.b, _ENDS))
    if code == "playoffs_not_covered":                   # (role,)
        return ("%s è ai play-off: DualML non sa ancora portare i play-off nella master. La coppia "
                "finisce qui: la carriera della slave può andare avanti da sola, ma non più al passo "
                "con la master. Per ora fermati qui e aspetta un aggiornamento di DualML." % _role_club(n, _at(data, 0, "slave")))
    if code == "coach_changed_club":                     # (role, token now)
        role = _at(data, 0, "slave")
        return ("Nella %s l'allenatore non allena più %s: la coppia è legata ai due club e finisce "
                "qui." % (role, _role_club(n, role)))
    if code == "league_not_equal":                       # (league,), version
        head = ("Il calendario del campionato di %s non è uguale nei due mondi. Nessun mondo deve "
                "avanzare. Ripristina con «Ripristina» " % n.b)
        copy = ("la copia n. %d (i due slot insieme: i due mondi al 01/07, prima che DualML scrivesse "
                "il cambio di stagione nella slave)" % version if _is_copy(version) else
                "l'ultima copia fatta prima che DualML scrivesse il cambio di stagione nella slave "
                "(i due slot insieme: i due mondi al 01/07)")
        return head + copy + ", poi premi di nuovo «Esegui passaggio» nella slave."
    if code == "season_list_shape":                      # (club token, league)
        return ("Nella master %s non è la prima squadra dell'elenco del campionato: è una forma che "
                "DualML non ha mai visto. Nessuna scrittura: per ora la coppia si ferma qui; non "
                "avanzare in nessuno dei due mondi." % n.club(_at(data, 0, None)))
    # season_not_masters_draw (club B token, league)
    return ("Il calendario del campionato di %s che la slave ha ricevuto non è quello che la master "
            "ha sorteggiato con %s per prima: conta il calendario della master. Nessuna scrittura: "
            "non avanzare in nessuno dei due mondi e ripristina con «Ripristina» l'ultima copia di "
            "prima del cambio di stagione." % (n.b, n.b))


def _season_past_meeting_dates(data: tuple) -> str:
    """`season.change_check`'s stop (slave's date, master's date): a world moved between the advice
    and the write (the turn rule's own `season_past_meeting` says which one, by role)."""
    return ("La slave è al %s e la master al %s: il cambio di stagione si fa con i due mondi allo "
            "stesso giorno, il 01/07. Nessuna scrittura: non avanzare e ripristina con «Ripristina» "
            "l'ultima copia di prima del cambio di stagione." % (_date(_at(data, 0, None)), _date(_at(data, 1, None))))


def blocked(code: str, n: Names, data: tuple = (), version: int | None = None,
            sync_copy: int | None = None) -> str:
    """The sentence of a blocked state (`giro.Move.blocked`, `pair.blocked`). `sync_copy` (T12 review
    S4): the number of the copy recorded with the 30/06 base, said by the two season stops that
    ask for «Ripristina» when no exact copy (`version`) is known.

    `data` per code: `no_snapshot` (club token or name, slot); `reload_differs`
    and `birth_differs` (number of unexpected differences,) with `version` the
    copy to restore; `tables_differ`, `tables_unchecked`, `reload_not_saved` and
    `reload_reverted` () with `version` the copy to restore;
    `write_failed` (slot,); `unreadable` (detail,); `not_settled`
    (club token or name,); `cup_hole` (numbers, date, world "master" / "slave");
    `deal_needs_same_date` (number, master_version; the step's stop gives (number,));
    the others carry nothing the text needs.
    """
    if code == "master_played_b":
        return ("ATTENZIONE: la master ha superato una partita di %s senza il suo risultato "
                "e il gioco l'ha simulata. %s" % (n.b, _RESTORE))
    if code in CLASH_STOPS:                  # F-3 row C and row 1's P3 variant (design sec 2.3)
        return _clash_stop(code, n, data)
    if code == "clash_in_slave":
        return ("ATTENZIONE: lo scontro diretto è stato giocato nella slave, ma va giocato "
                "nella master. %s" % _RESTORE)
    if code == "season_end":
        return "Fine stagione: il cambio di stagione non è ancora gestito. Non avanzare oltre."
    if code == "sacked":                     # (role,); T12, Task 15 light: the pair ends
        return SACKED_TEXT.format(club=n.b if _at(data, 0) == "slave" else n.a)
    if code in SEASON_STOPS:                 # T12, Task 16: the season-change stops
        return _season_stop(code, n, data, version, sync_copy)
    if code in SEASON18_STOPS:               # T14, Task 18 / 18a
        return _season18(code, n, data, version if _is_copy(version) else sync_copy)
    if code == "b_fixture_conflict":
        return ("Il calendario di %s è diverso nei due mondi e la master non può avanzare "
                "senza superare una sua partita. Nessuna scrittura: serve un controllo." % n.b)
    if code == "cup_hole":
        numbers = _at(data, 0, None)
        listed = isinstance(numbers, (tuple, list))         # a list once read back from JSON
        several = listed and len(numbers) > 1
        head = ("ATTENZIONE: le partite di coppa n. %s del %s hanno un posto vuoto nella %s: "
                if several else
                "ATTENZIONE: la partita di coppa n. %s del %s ha un posto vuoto nella %s: ")
        return (head % (_numbers(numbers) if listed and numbers else UNKNOWN,
                        _date(_at(data, 1, None)), _at(data, 2))
                + "il gioco si chiuderebbe quel giorno. Non avanzare e non salvare: nessuna "
                  "scrittura. Ripristina l'ultima copia di sicurezza; se il fermo torna alla "
                  "stessa data, il caso non è ancora gestito e la coppia non può superare quel "
                  "giorno.")
    if code == "no_snapshot":
        slot = _at(data, 1)
        # stage 25 F-4: the photograph is taken by the window when it sees the save (a save
        # made with the window closed leaves the photograph old): the text says so
        return ("Non ho la fotografia aggiornata di %s: con la finestra di DualML aperta, carica "
                "lo slot %s e salvalo nello stesso slot." % (_club_arg(n, _at(data, 0, UNKNOWN_CLUB)),
                                                              slot))
    if code in ("tables_differ", "tables_unchecked"):
        copy = ("la copia n. %d" % version if version is not None
                else "l'ultima copia di sicurezza")
        if code == "tables_unchecked":          # ruling R25: the region not found
            return ("ATTENZIONE: dopo il ricaricamento le classifiche del gioco non si trovano "
                    "in memoria, quindi quelle scritte non si possono controllare. Non giocare: "
                    "chiudi il gioco e ripristina %s." % copy)
        return ("ATTENZIONE: dopo il ricaricamento le classifiche della slave non sono quelle "
                "scritte. Non giocare: chiudi il gioco e ripristina %s." % copy)
    if code in ("reload_not_saved", "reload_reverted"):     # ruling R31: () with `version`
        copy = ("la copia n. %d" % version if version is not None
                else "l'ultima copia di sicurezza")
        if code == "reload_not_saved":
            return ("ATTENZIONE: il mondo risulta ricaricato con la scrittura, ma il salvataggio "
                    "non è cambiato da quando è stata fatta: non posso confermare che sia stata "
                    "salvata. Non giocare: chiudi il gioco e ripristina %s." % copy)
        return ("ATTENZIONE: il mondo è stato ricaricato senza la scrittura e poi salvato così: "
                "la scrittura non c'è più. Non giocare: chiudi il gioco e ripristina %s, poi "
                "ripeti il passaggio." % copy)
    if code in ("reload_differs", "birth_differs"):
        copy = ("la copia n. %d" % version if version is not None
                else "l'ultima copia di sicurezza")
        count = _at(data, 0)
        if code == "reload_differs":
            return ("ATTENZIONE: dopo il ricaricamento il mondo non è quello scritto (%s %s). "
                    "Non giocare: chiudi il gioco e ripristina %s."
                    % (count, "differenza imprevista" if _one(count) else "differenze impreviste",
                       copy))
        return ("ATTENZIONE: dopo la nascita i due mondi differiscono in %s %s. Non giocare: "
                "chiudi il gioco e ripristina %s."
                % (count, "punto imprevisto" if _one(count) else "punti imprevisti", copy))
    if code == "write_failed":
        return ("Scrittura NON riuscita. Niente è stato salvato: esci dal gioco senza salvare "
                "e ricarica lo slot %s." % _at(data, 0))
    if code == "unreadable":
        return ("I due mondi non si possono confrontare: nessun consiglio. "
                "Dettaglio tecnico: %s" % _at(data, 0, ""))
    if code == "not_settled":
        return ("Il salvataggio di %s cambia ancora a ogni caricamento: nascita annullata, "
                "nessuna scrittura." % _club_arg(n, _at(data, 0, UNKNOWN_CLUB)))
    if code == "loan_not_ended":            # (number, player, loan end); plan L619, R71 (3)
        end = _date(_at(data, 2, None))
        return ("Il prestito di %s doveva finire il %s, ma in un mondo non è finito: nessuna "
                "scrittura. Chiudi il gioco e ripristina una copia di sicurezza di prima del %s."
                % (n.player(_at(data, 1)), end, end))
    if code == "deal_date_passed":          # (number, date, world); R64 OPEN-7, R71 (2)
        world = "la slave" if _at(data, 2, None) == "slave" else "la master"
        return ("L'affare n. %s è stato registrato il %s, ma %s ora è a un'altra data: non "
                "si può più scrivere. Nessuna scrittura: annullalo dall'elenco degli affari e, se "
                "vuoi, registralo di nuovo." % (_at(data, 0), _date(_at(data, 1, None)), world))
    if code == "deal_slave_changed":        # (number, master_version); R66 (1), R68
        return ("L'affare n. %s è scritto nella master, ma la rosa di %s nella slave non è più "
                "quella che la master ha visto quando l'ha scritto (cambiata nella slave, o "
                "riportata indietro da un ripristino): non si può portare nella slave. Nessuna "
                "scrittura: chiudi il gioco, ripristina %s e registra di nuovo l'affare."
                % (_at(data, 0), n.b, _copy_before_master_write(_at(data, 1, None))))
    if code == "deal_needs_same_date":      # (number[, master_version]); R76 (A-I-4): row D6, the steps
        return ("L'affare n. %s è scritto nella master, ma la master e la slave non sono più "
                "insieme alla data dell'affare: si porta nella slave solo con i due mondi a quella "
                "data. Nessuna scrittura: chiudi il gioco, ripristina %s e registra di nuovo "
                "l'affare."
                % (_at(data, 0), _copy_before_master_write(_at(data, 1, None))))
    if code == "deals_unknown":             # R53; (numbers...) or ([numbers], older, back): m-4, R76
        return _deals_unknown(data)
    return _error(code)


# F-3 (design sec 2.3, 2.8): the stops after a clash; the permanent ones (P1-P4) never offer a
# restore as the way out (m2, m5)
PERMANENT_TAIL = (" Con il programma questa coppia non va oltre questo scontro. Ripristinare una "
                  "copia non serve: il calendario è lo stesso e, seguendo il consiglio, si torna "
                  "qui. Nessuna scrittura.")
PERMANENT_STOPS = ("clash_on_lived_day", "clash_leg_lived_day", "clash_leg_b_match", "clash_leg_loan_end")
CLASH_STOPS = PERMANENT_STOPS + ("clash_leg_passed", "clash_ai_moves")


def _clash_stop(code: str, n: Names, d: tuple) -> str:
    if code == "clash_on_lived_day":         # (u,)
        u = _date(_at(d, 0, None))
        return ("Lo scontro diretto del %s è stato giocato nella master proprio il %s, un giorno "
                "che la slave deve passare da sola: la slave non può passarlo senza giocare la sua "
                "copia dello scontro, e non può saltarlo." % (u, u)) + PERMANENT_TAIL
    if code == "clash_leg_lived_day":        # (u, F)
        return ("Dopo lo scontro diretto del %s il gioco della master è andato avanti da solo "
                "oltre il %s, un giorno che la slave deve passare da sola: la slave non può "
                "arrivarci senza giocare la sua copia dello scontro, e il salto non può "
                "attraversare il %s." % (_date(_at(d, 0, None)), _date(_at(d, 1, None)),
                                         _date(_at(d, 1, None)))) + PERMANENT_TAIL
    if code == "clash_leg_b_match":          # (u, numbers, date)
        numbers = _at(d, 1, ())
        listed = numbers if isinstance(numbers, (tuple, list)) else (numbers,)
        return ("Dopo lo scontro diretto del %s il gioco della master è andato avanti da solo e "
                "ha simulato la partita di %s del %s (n. %s)."
                % (_date(_at(d, 0, None)), n.b, _date(_at(d, 2, None)),
                   _numbers(listed) or UNKNOWN)) + PERMANENT_TAIL
    if code == "clash_leg_loan_end":         # (u, d, player)
        return ("Il prestito di %s finisce il %s, nei giorni che il gioco della master ha fatto "
                "da solo dopo lo scontro diretto del %s: la slave non può passare quel giorno "
                "prima del salto." % (n.player(_at(d, 2)), _date(_at(d, 1, None)),
                                      _date(_at(d, 0, None)))) + PERMANENT_TAIL
    if code == "clash_leg_passed":           # (u, S1); off the advice: a restore helps
        return ("Dopo lo scontro diretto del %s la master è andata oltre la sua prima fermata, il "
                "%s, prima che la slave la raggiungesse: ora la slave non può arrivarci con un "
                "salto. Nessuna scrittura. Ripristina una copia di prima dello scontro: dopo lo "
                "scontro, alla prima fermata della master, premi subito «Esegui passaggio»."
                % (_date(_at(d, 0, None)), _date(_at(d, 1, None))))
    # clash_ai_moves (n, u); O-new-7: a restore may help, may recur
    return ("La IA della master ha spostato %s di %s nei giorni dopo lo scontro diretto del %s: "
            "la slave non può raggiungere la master (%s solo con i due mondi allo stesso "
            "giorno, e la slave ci arriva solo con un salto). Nessuna scrittura. Puoi ripristinare "
            "una copia di prima dello scontro e rigiocarlo: la IA può decidere diversamente, ma "
            "può succedere di nuovo." % (_moved(_at(d, 0)), n.b, _date(_at(d, 1, None)),
                                         "la mossa si annulla" if _one(_at(d, 0))
                                         else "le mosse si annullano"))


# F-3 [Q2-A] (design sec 2.3): the ask of the accept path, and its clause when F-7's
# `clash_kept_b` comes in the same question (S4)
CLASH_LEG_ASK = ("Dopo lo scontro diretto del {u} il gioco della master ha simulato la partita di "
                 "{b} del {date} (n. {x}). Accetti quella partita come l'ha simulata il gioco? Con "
                 "«Sì» porto {b} {to} con quella partita già giocata: formazione, risultato, "
                 "presenze, cartellini e infortuni sono quelli del gioco, ed è valida anche "
                 "un'eventuale eliminazione. Con «No» non scrivo niente, e la coppia resta ferma qui.")
CLASH_LEG_ASK_BOTH = ("Se rispondi «Sì» anche all'altra domanda, {b} tiene le tue modifiche della "
                      "slave e perde le presenze dello scontro e di questa partita.")


def _deals_unknown(data: tuple) -> str:
    """The `deals_unknown` hold (R53). `data`: the deals' numbers, or (m-4, R76 B-I-1)
    ([numbers], older, back) - `older` the copy whose restore DualML judges again by the
    versions, `back` the safety copy that puts the deals back as they were (None: not
    known)."""
    older = back = None
    if data and isinstance(data[0], (list, tuple)):
        numbers, older, back = tuple(data[0]), _at(data, 1, None), _at(data, 2, None)
    else:
        numbers = tuple(data)
    one = len(numbers) == 1
    head = ("ATTENZIONE: la copia ripristinata non dice se contiene %s n. %s: DualML non sa più in "
            "che stato %s e non scrive nulla. Chiudi il gioco e ripristina con «Ripristina» "
            % ("l'affare" if one else "gli affari", _numbers(numbers) or UNKNOWN,
               "è" if one else "sono"))
    # Part 14-4 (N19b): the second way out, and what it does not do
    forget = FORGET_WAY_ONE if one else FORGET_WAY_MANY
    if back is not None:
        text = ("la copia di sicurezza n. %s, che rimette %s com'%s prima del ripristino che "
                "%saveva %s" % (back, "l'affare" if one else "gli affari", "era" if one else "erano",
                                "l'" if one else "li ", "cambiato" if one else "cambiati"))
        if older is not None:
            text += ", oppure la copia di sicurezza n. %s" % older
        return head + text + "." + forget
    if older is not None:
        return head + ("la copia di sicurezza n. %s (i due slot insieme): di quella DualML sa quali "
                       "affari contiene." % older) + forget
    return head + "un'altra copia di sicurezza dell'elenco." + forget


# Part 14-4 (N19b): the `deals_unknown` hold's second way out (OPEN-2, the owner's decision of 05/12);
# R87 (m-3): first what to check in the game, then what to press
FORGET_WAY_ONE = (" Oppure puoi controllare nel gioco se l'affare c'è in tutti e due i mondi o in nessuno "
                  "dei due; se è così, premi «Dimentica gli affari»: DualML lo toglie dall'elenco degli "
                  "affari, ma non lo annulla nei salvataggi.")
FORGET_WAY_MANY = (" Oppure puoi controllare nel gioco se ogni affare c'è in tutti e due i mondi o in "
                   "nessuno dei due; se è così, premi «Dimentica gli affari»: DualML li toglie dall'elenco "
                   "degli affari, ma non li annulla nei salvataggi.")


def jump_dates(findings: Sequence[gate.Finding]) -> tuple | None:
    """(from, to) of a step's `jump` finding (days, from, to), None without one."""
    for f in findings:
        if f.code == "jump" and len(f.data) > 2:
            return f.data[1], f.data[2]
    return None


# F-3 (design sec 2.3): the clause of a slave advance while a direct clash is ahead (+ dc)
CLASH_AHEAD_CLAUSE = ", senza giocare lo scontro diretto del %s (si gioca nella master)"


def _dc(data: tuple, i: int) -> str:
    """F-3: the «+ dc» clause when `data` holds a date at `i`, else ""."""
    d = _at(data, i, None)
    return CLASH_AHEAD_CLAUSE % _date(d) if isinstance(d, datetime.date) else ""


def _moved(count) -> str:
    """«{n} giocatori» / «1 giocatore» (R69 (2))."""
    return "%s %s" % (count, "giocatore" if _one(count) else "giocatori")


# T12, Task 15 light (R142 G6, R143 choice 3, Q5 = B): the generic advice about the objective.
# DualML never reads the objective, never answers the season-start question, never names a rule
# it has not seen. DRAFT wordings for the owner's reading list.
SACKING_ADVICE_26_06 = ("Se il filmato del 26/06 parla del tuo curriculum, il 28/06 l'allenatore viene "
                        "esonerato e la coppia finisce. In quel mondo, a campionato finito, non c'è "
                        "più niente da fare.")


def with_sacking_advice(text: str, *dates) -> str:
    """T12 review S5 / re-check minor 3 (T14): `text` with the 26/06 advice line while a world
    stands on 26/06 or 27/06 (the film seen, the 28/06 verdict not yet reached: after it the line
    would be stale, and a sacking is the stop `sacked`); once only, also with no text."""
    shown = any((6, 26) <= (d.month, d.day) <= (6, 27) for d in dates if d is not None)
    if not shown or SACKING_ADVICE_26_06 in text:
        return text
    return (text + " " + SACKING_ADVICE_26_06) if text else SACKING_ADVICE_26_06


OBJECTIVE_ADVICE = ("Dopo il cambio il gioco ti fa la domanda sull'obiettivo della nuova stagione "
                    "(«Che ne dici di tentare…?»). Rispondi tu, in ciascun mondo: DualML non risponde "
                    "mai e non tocca gli obiettivi della slave.")
OBJECTIVE_REMINDER = ("Mancano {left} partite alla fine del campionato di {club}: ricorda l'obiettivo "
                      "che la dirigenza ti ha dato per questa stagione (può cambiare durante l'anno). "
                      "DualML non può leggerlo. Il giudizio arriva con il filmato del 26/06.")
SACKED_TEXT = ("ATTENZIONE: l'allenatore di {club} è stato esonerato: la coppia finisce qui. Rigiocare "
               "le ultime partite di campionato serve solo se l'esonero dipende dalla classifica: "
               "nelle prove la Roma è stata esonerata anche al primo e al terzo posto. DualML non "
               "riscrive mai nulla per salvare l'allenatore.")


def reason(move: giro.Move, n: Names, jump: tuple | None = None,
           master_date: datetime.date | None = None, sync_copy: int | None = None) -> str:
    """The sentence for a turn-rule move: its blocked text, else its reason's. `jump`:
    (from, to) of the jump the loaded slave's step would write (`jump_dates`), told
    before B's match (F-4, D6). `master_date` (F-3): the master's date, which tells the two
    forms of `ai_moves_meet` apart (W1, data (n, dm): the master ahead; G1, data (n, ds):
    the master behind; without it the second). `sync_copy` (T12 review S4): see `blocked`."""
    if move.blocked:
        return blocked(move.blocked, n, move.data, None, sync_copy)
    r = move.reason
    d = move.data
    if r == "ai_moves_undo":                 # (n,); F-3 row M0
        return ("La IA della master ha spostato %s di %s e i due mondi sono allo stesso giorno: "
                "premi «Esegui passaggio» (dalla slave il programma passa prima alla master); il "
                "passaggio nella master annulla %s. Non avanzare."
                % (_moved(_at(d, 0)), n.b, "la mossa" if _one(_at(d, 0)) else "le mosse"))
    if r == "ai_moves_meet":                 # (n, date[, dc]); F-3 W1 / G1 rank 1
        one = _one(_at(d, 0))
        if master_date is not None and _at(d, 1, None) == master_date:
            return ("La IA della master ha spostato %s di %s e la master è già al %s: avanza con "
                    "%s senza salto%s. %s nel primo giorno in cui il gioco si ferma in tutti e due "
                    "i mondi." % (_moved(_at(d, 0)), n.b, _date(_at(d, 1, None)), n.b, _dc(d, 2),
                                  "La mossa si annulla" if one else "Le mosse si annullano"))
        return ("La IA della master ha spostato %s di %s: %s a posto con i due mondi fermi nello "
                "stesso giorno. La master non deve superare il %s: avanza prima con %s fino alla "
                "prossima fermata%s." % (_moved(_at(d, 0)), n.b,
                                         "si rimette" if one else "si rimettono",
                                         _date(_at(d, 1, None)), n.b, _dc(d, 2)))
    if r == "b_match_meet":                  # (ds, n[, market]); F-3 row 8, R167
        # stage 24 D-f / D-b: the slave's date (the advice shows in the master too, where
        # «oggi» is not B's day); after the match the game goes on by itself to its next
        # stop, so the worlds meet on a later common stop, not when the master reaches ds
        text = ("%s gioca il %s: gioca la partita nella slave. Dopo la partita il gioco va "
                "avanti da solo fino alla prossima fermata: lì segui il consiglio."
                % (n.b, _date(_at(d, 0, None))))
        if _at(d, 1, 0) != 0:
            text += (" %s della IA su %s si %s nel primo giorno in cui il gioco si ferma in tutti "
                     "e due i mondi." % ("La mossa" if _one(_at(d, 1)) else "Le mosse", n.b,
                                         "annulla" if _one(_at(d, 1)) else "annullano"))
        if _at(d, 2, 0):                     # M6 review D1, text 211
            text += (" Gli affari di %s con altri club si portano nella master nel primo giorno "
                     "in cui il gioco si ferma in tutti e due i mondi." % n.b)
        return text
    if r == "b_market_carry":                # (count,); R167 row M0 (M6 review D1), text 209
        return ("Nella slave %s ha fatto affari con altri club (%s) e i due mondi sono allo "
                "stesso giorno: premi «Esegui passaggio» (dalla slave il programma passa prima alla "
                "master); il passaggio nella master li porta. Non avanzare."
                % (n.b, _moved(_at(d, 0))))
    if r == "b_market_loop":                 # (count,); M6 review point 3 item 6, text 210
        return ("Gli affari di %s con altri club sono già nella master: premi «Esegui passaggio» "
                "per portare il mondo della master nella slave prima di avanzare. Non avanzare in "
                "nessuno dei due mondi." % n.b)
    if r == "b_market_meet":                 # (count, date[, dc]); R167 W1 / G1 rank 1, text 211
        if master_date is not None and _at(d, 1, None) == master_date:
            return ("Nella slave %s ha fatto affari con altri club (%s) e la master è già al %s: "
                    "avanza con %s senza salto%s. Gli affari si portano nella master nel primo "
                    "giorno in cui il gioco si ferma in tutti e due i mondi."
                    % (n.b, _moved(_at(d, 0)), _date(_at(d, 1, None)), n.b, _dc(d, 2)))
        return ("Nella slave %s ha fatto affari con altri club (%s): si portano nella master con i "
                "due mondi fermi nello stesso giorno. La master non deve superare il %s: avanza "
                "prima con %s fino alla prossima fermata%s."
                % (n.b, _moved(_at(d, 0)), _date(_at(d, 1, None)), n.b, _dc(d, 2)))
    if r == "loan_end_first":                # (d, player[, dc]); F-3 W2 / G1 rank 3
        return ("Il prestito di %s finisce il %s: la slave deve passare quel giorno prima della "
                "master. Avanza con %s fino al giorno dopo%s." % (n.player(_at(d, 1)),
                                                                  _date(_at(d, 0, None)), n.b, _dc(d, 2)))
    if r == "window_slave_first":            # (ds[, dc]); F-3 [V2] G1 rank 4
        return ("Mercato aperto: la master non supera la slave. Avanza prima con %s fino alla "
                "prossima fermata%s." % (n.b, _dc(d, 1)))
    if r == "clash_jump":                    # (u, dm[, numbers]); F-3 row C6
        return ("Lo scontro diretto del %s è stato giocato nella master: premi «Esegui "
                "passaggio», che porta %s al %s con il risultato e le presenze (ti chiede conferma "
                "del salto). Nella slave non avanzare: lì lo scontro non va giocato."
                % (_date(_at(d, 0, None)), n.b, _date(_at(d, 1, None))))
    if r == "b_match_first":
        if jump is not None:
            return ("%s gioca il %s: prima il passaggio nella slave (salto dal %s al %s), poi si "
                    "gioca nella slave." % (n.b, _date(move.b_match), _date(_at(jump, 0, None)),
                                            _date(_at(jump, 1, None))))
        return "%s gioca il %s: prima la slave." % (n.b, _date(move.b_match))
    if r == "master_catches_up":
        if move.may_advance:
            text = "Tocca alla master: avanza con %s." % n.a
            if move.b_match is not None:
                text += " %s gioca il %s." % (n.b, _date(move.b_match))
            return text
        # text 158 (R137 (3)): no tense, the match may be played already in the slave
        return ("Non avanzare con %s: la partita di %s del %s non è ancora nella master."
                % (n.a, n.b, _date(_at(move.data, 0, move.b_match))))
    if r == "clash":
        # Before the day the master's next stop is the clash itself (an unplayed match of
        # A dated `b_match`); on the day the master's date is `b_match`, so its next stop
        # lies after it. `Move` carries no master date: the stop tells the two apart.
        if move.master_stop is not None and move.b_match is not None \
                and move.master_stop > move.b_match:
            return ("Scontro diretto oggi: giocalo nella master. Dopo la partita il gioco va "
                    "avanti da solo fino alla prossima fermata di %s: lì premi «Esegui passaggio», "
                    "che porta %s a quella data con il risultato." % (n.a, n.b))
        return ("Scontro diretto il %s: si gioca nella master. Avanza con %s fino a quel "
                "giorno." % (_date(move.b_match), n.a))
    if r == "align_before_clash":
        return ("Scontro diretto il %s: prima porto %s a quella data. Nella slave non "
                "giocare: torna subito alla master." % (_date(move.b_match), n.b))
    if r == "return_before_clash":
        return ("Scontro diretto oggi: prima premi «Esegui passaggio», che porta nella master la "
                "rosa di %s con le tue ultime modifiche. Non giocare la partita prima del passaggio."
                % n.b)
    if r == "boundary":
        return ("Il %s la slave deve passarlo da sola: avanza con %s fino al giorno dopo%s."
                % (_date(_at(move.data, 0, None)), n.b, _dc(move.data, 1)))
    if r == "cup_day":
        return ("%s ha appena giocato in coppa: avanza ancora di una fermata nella slave "
                "prima di passare." % n.b)
    if r == "b_fixture_unknown":
        return ("La prossima partita di %s non è ancora nel calendario della master: avanza "
                "con %s." % (n.b, n.a))
    if r == "deal_to_write":                 # (number,); R45, the first press
        return ("Affare n. %s registrato: premi «Esegui passaggio» per scriverlo nella master. "
                "Non avanzare in nessuno dei due mondi." % _at(move.data, 0))
    if r == "deal_to_slave":                 # (number,); R45, the second press
        return ("Affare n. %s scritto nella master: premi «Esegui passaggio» per portarlo nella "
                "slave. Non avanzare in nessuno dei due mondi." % _at(move.data, 0))
    if r == "season_sync":                   # T12, Task 16: both worlds at 30/06, the normal passage
        return ("Fine stagione: prima i due mondi si allineano al 30/06 con il passaggio normale. "
                "Non premere «Stagione successiva» in nessuno dei due.")
    if r == "season_align":                  # the master waits at 30/06
        return ("Fine stagione: porta la slave fino al 30/06 e fermati lì, senza premere «Stagione "
                "successiva».")
    if r == "season_carry":                  # T14, R187 (c): row 3c, the master's write first
        return ("Cambio stagione: prima DualML porta nella master i giocatori che %s ha lasciato nella "
                "slave con un accordo. Con la master caricata premi «Esegui passaggio»; non premere "
                "«Stagione successiva»." % n.b)
    if r == "season_transplant":             # T12, Task 16 row 3c; T14: the write lands in the slave
        return ("Cambio stagione: con la slave caricata premi «Esegui passaggio», così %s riceve il "
                "mondo della nuova stagione della master. Non premere «Stagione successiva»." % n.b)
    if r == "season_master_league":          # row 3f: the master leg
        return ("Con la master caricata, senza farla avanzare, premi «Esegui passaggio»: DualML scrive "
                "nella master il calendario del campionato di %s nell'ordine della slave." % n.b)
    if r == "season_master_change":          # DRAFT objective advice
        return ("Nella master premi «Stagione successiva»: il gioco si ferma da solo al 01/07. Salva "
                "lì e non avanzare. %s" % OBJECTIVE_ADVICE)
    if r == "season_slave_change":           # (01/07,)
        return ("Nella slave premi «Stagione successiva»: si ferma al 01/07; salva lì e non "
                "avanzare. %s" % OBJECTIVE_ADVICE)
    return _error(r or "reason")


def warning(move: giro.Move, n: Names) -> str:
    """The line of a turn-rule move's warning (`giro.Move.warning`), "" for none."""
    w, d = move.warning, move.warning_data
    if not w:
        return ""
    if w == "option_due":                    # (number, player, loan end); plan L619
        return ("Il prestito di %s con diritto di riscatto finisce il %s: se vuoi esercitarlo, "
                "fallo prima." % (n.player(_at(d, 1)), _date(_at(d, 2, None))))
    if w == "objective_reminder":            # (role, left); T12, Q5 = B: generic, nothing is read
        club = n.b if _at(d, 0) == "slave" else n.a
        return OBJECTIVE_REMINDER.format(left=_at(d, 1), club=club)
    return _error(w)


def ahead(move: giro.Move, n: Names) -> list[str]:
    """F-3 (design sec 2.8.3): one line per early warning of `move.ahead` (`giro.ahead`), shown
    with `warning`'s. The P3 line has the [Q2-A] form only while `proven.CLASH_LEG_ACCEPT`."""
    from dualml.sync import proven
    lines = []
    for code, d in getattr(move, "ahead", ()) or ():
        if code == "ahead_clash_on_lived_day":           # (dc,)
            lines.append("Avviso: lo scontro diretto del %s cade in un giorno che la slave deve "
                         "passare da sola. Con il programma la coppia non potrà andare oltre quello "
                         "scontro." % _date(_at(d, 0, None)))
        elif code == "ahead_clash_leg_lived_day":        # (dc, F, S1)
            lines.append("Avviso: dopo lo scontro diretto del %s il gioco della master andrà avanti "
                         "da solo fino al %s, oltre il %s che la slave deve passare da sola. Se il "
                         "gioco non si ferma prima, la coppia non potrà andare oltre quello scontro."
                         % (_date(_at(d, 0, None)), _date(_at(d, 2, None)), _date(_at(d, 1, None))))
        elif code == "ahead_clash_leg_b_match":          # (dc, date, S1)
            head = ("Avviso: dopo lo scontro diretto del %s il gioco della master andrà avanti da "
                    "solo fino al %s, e il %s %s ha un'altra partita: la simulerà la master"
                    % (_date(_at(d, 0, None)), _date(_at(d, 2, None)), _date(_at(d, 1, None)), n.b))
            if proven.CLASH_LEG_ACCEPT:
                lines.append(head + ", e al passaggio dopo lo scontro ti chiederò se accetti quella "
                             "partita come l'ha simulata il gioco: non la giocherai tu.")
            else:
                lines.append(head + ". Se il gioco non si ferma prima, la coppia non potrà andare "
                             "oltre quello scontro.")
        elif code == "ahead_clash_leg_loan_end":         # (dc, d, player, S1)
            lines.append("Avviso: il prestito di %s finisce il %s, nei giorni che il gioco della "
                         "master farà da solo dopo lo scontro diretto del %s. Se il gioco non si "
                         "ferma prima, la coppia non potrà andare oltre quello scontro."
                         % (n.player(_at(d, 2)), _date(_at(d, 1, None)), _date(_at(d, 0, None))))
        else:
            lines.append(_error(code))
    return lines


# -- the deals between the two clubs (Task 14) ---------------------------------------------
# the function names of `deals.FUNCTIONS` (plan L614; {a}, {b}: the clubs' names)
DEAL_FUNCTION_NAMES = {
    "sale_ab": "Cessione da {a} a {b}",
    "sale_ba": "Cessione da {b} a {a}",
    "swap": "Scambio con conguaglio",
    "loan_ab_1231": "Prestito da {a} a {b} fino al 31/12",
    "loan_ab_0630": "Prestito da {a} a {b} fino al 30/06",
    "loan_ba_1231": "Prestito da {b} a {a} fino al 31/12",
    "loan_ba_0630": "Prestito da {b} a {a} fino al 30/06",
    "loan_ab_jan_1y": ("Prestito di 1 anno da {a} a {b} chiesto a gennaio (fino al 31/12, dopo il "
                       "cambio di stagione)"),
    "loan_ba_jan_1y": ("Prestito di 1 anno da {b} a {a} chiesto a gennaio (fino al 31/12, dopo il "
                       "cambio di stagione)"),
    "option_owner_a": "Riscatto di un giocatore prestato da {a}",
    "option_owner_b": "Riscatto di un giocatore prestato da {b}",
}
# the states of `deals.STATES` (N34)
DEAL_STATE_NAMES = {
    "new": "registrato",
    "master_written": "scritto nella master",
    "done": "fatto",
    "ended": "prestito finito",
    "exercised": "riscattato",
}
# «Recupera slot» refused (ruling R54; `pair.restore_refusal`): {version}, {number(s)}
RECOVER_DEAL_REFUSED = ("Recupero non eseguito, niente è stato toccato. La copia n. {version} è di "
                        "prima dell'affare n. {number}: la master tornerebbe senza l'affare e la slave "
                        "resterebbe com'è adesso. Ripristina tutta la copia con «Ripristina» (i due "
                        "slot insieme).")
RECOVER_DEALS_REFUSED = ("Recupero non eseguito, niente è stato toccato. La copia n. {version} è di "
                         "prima degli affari n. {numbers}: la master tornerebbe senza quegli affari e "
                         "la slave resterebbe com'è adesso. Ripristina tutta la copia con «Ripristina» "
                         "(i due slot insieme).")


def function_name(function: str, n: Names) -> str:
    """The name of a deal's function (`deals.function_of`); the code itself when unknown."""
    text = DEAL_FUNCTION_NAMES.get(function)
    return function if text is None else text.format(a=n.a, b=n.b)


def deal_line(number, function: str, player, n: Names) -> str:
    """One deal: «Affare n. {number}: {function}, {player}.» (N23)."""
    return "Affare n. %s: %s, %s." % (number, function_name(function, n), n.player(player))


def deal_state(state: str) -> str:
    """The state of a deal (N34); the code itself when unknown."""
    return DEAL_STATE_NAMES.get(state, state)


def _of_copy(version) -> str:
    return "della copia n. %s" % version if version is not None else "di una copia di sicurezza"


def restore_line(code: str, number, version, n: Names) -> str:
    """The Registro line of `pair.restore_report`'s (code, number) after the restore of
    copy `version` (None: not known)."""
    if code == "deal_dropped_restore":       # N29 (R57)
        return "Affare n. %s annullato dal ripristino %s." % (number, _of_copy(version))
    if code == "deal_rolled_back":           # N30 (R54, R68)
        return ("Affare n. %s: con il ripristino %s la slave è tornata a prima dell'affare. Si "
                "riporta nella slave solo se la rosa di %s nella slave è quella che la master ha "
                "visto; altrimenti DualML si ferma e dice quale copia ripristinare."
                % (number, _of_copy(version), n.b))
    if code == "deal_loan_back":             # N31 (R55)
        return ("Prestito dell'affare n. %s: dopo il ripristino %s il riscatto non c'è più e il "
                "prestito torna in corso." % (number, _of_copy(version)))
    if code == "deal_new_back":              # R79 (6): a recorded deal comes back, not written
        return "Affare n. %s di nuovo registrato: non è ancora scritto nella master." % number
    if code == "deal_back_restore":          # R76 (B-I-1): the copy's timeline holds it
        return "Affare n. %s: rimesso com'è nella copia di sicurezza %s." % (
            number, "n. %s" % version if version is not None else "ripristinata")
    return _error(code)


def recover_deal_refused(version, numbers: Sequence) -> str:
    """«Recupera slot» refused across deals (N22): `pair.restore_refusal`'s numbers."""
    if len(numbers) == 1:
        return RECOVER_DEAL_REFUSED.format(version=version, number=numbers[0])
    return RECOVER_DEALS_REFUSED.format(version=version, numbers=_numbers(tuple(numbers)))


# «Recupera slot» of a copy of another timeline refused (R76, B-I-1; `pair.timeline_refusal`)
RECOVER_TIMELINE_REFUSED = ("Recupero non eseguito, niente è stato toccato. La copia di sicurezza "
                            "n. {version} è di prima di un ripristino che ha cambiato l'affare n. "
                            "{number}: lo slot recuperato e l'altro non sarebbero d'accordo su "
                            "quell'affare. Ripristina tutta la copia con «Ripristina» (i due slot "
                            "insieme).")
RECOVER_TIMELINE_REFUSED_MANY = ("Recupero non eseguito, niente è stato toccato. La copia di "
                                 "sicurezza n. {version} è di prima di un ripristino che ha cambiato "
                                 "gli affari n. {numbers}: lo slot recuperato e l'altro non sarebbero "
                                 "d'accordo su quegli affari. Ripristina tutta la copia con "
                                 "«Ripristina» (i due slot insieme).")


def recover_timeline_refused(version, numbers: Sequence) -> str:
    """«Recupera slot» of a copy whose timeline holds the deals otherwise (R76):
    `pair.timeline_refusal`'s numbers."""
    if len(numbers) == 1:
        return RECOVER_TIMELINE_REFUSED.format(version=version, number=numbers[0])
    return RECOVER_TIMELINE_REFUSED_MANY.format(version=version, numbers=_numbers(tuple(numbers)))


# «Recupera slot» of a copy made up to a «Dimentica gli affari» refused (R87, SHOULD-1;
# `pair.forget_refusal`): it names the forget, never «un ripristino» - true also for a copy made
# after the forget that a later «Ripristina» of an older copy left behind; {copy} the copy, {number(s)},
# {last} the newest forget's copy (`pair.last_forget_copy`), {whole} the whole-copy way out: this
# copy, or an older one when a whole restore of this copy would hold the pair again (its own
# forget's copy, R76) - never the way back into the hold
RECOVER_FORGOTTEN_REFUSED = ("Recupero non eseguito, niente è stato toccato. Per {copy} DualML non sa più in "
                             "quali mondi c'è l'affare n. {number}, che gli hai fatto dimenticare: "
                             "recuperare un solo slot da questa copia potrebbe lasciarlo in un mondo e non "
                             "nell'altro. Per recuperare uno slot usa una copia fatta dopo la n. {last}, se "
                             "c'è; oppure ripristina con «Ripristina» (i due slot insieme) {whole}: così "
                             "torna a quella copia anche l'altro slot, e quello che hai giocato dopo in quel "
                             "mondo si perde. DualML giudica quella copia sugli affari che conosceva quando "
                             "è stata fatta, e se rimette l'affare nell'elenco il Registro lo dice.")
RECOVER_FORGOTTEN_REFUSED_MANY = ("Recupero non eseguito, niente è stato toccato. Per {copy} DualML non sa "
                                  "più in quali mondi ci sono gli affari n. {numbers}, che gli hai fatto "
                                  "dimenticare: recuperare un solo slot da questa copia potrebbe lasciarne "
                                  "uno in un mondo e non nell'altro. Per recuperare uno slot usa una copia "
                                  "fatta dopo la n. {last}, se c'è; oppure ripristina con «Ripristina» (i "
                                  "due slot insieme) {whole}: così torna a quella copia anche l'altro slot, "
                                  "e quello che hai giocato dopo in quel mondo si perde. DualML giudica "
                                  "quella copia sugli affari che conosceva quando è stata fatta, e se rimette "
                                  "qualcuno di quegli affari nell'elenco il Registro lo dice.")
RECOVER_FORGOTTEN_WHOLE = "tutta questa copia"
RECOVER_FORGOTTEN_OLDER = ("una copia più vecchia di questa (ripristinare tutta questa copia fermerebbe di "
                           "nuovo la coppia)")


def recover_forgotten_refused(version, numbers: Sequence, last, whole: bool = True) -> str:
    """«Recupera slot» of copy `version` (None: not known) made up to a forget (R87):
    `pair.forget_refusal`'s numbers, `last` the newest forget's copy; `whole` False when a
    whole restore of this copy would hold the pair again (then an older copy is named)."""
    copy = "la copia di sicurezza n. %s" % version if version is not None else "questa copia di sicurezza"
    way = RECOVER_FORGOTTEN_WHOLE if whole else RECOVER_FORGOTTEN_OLDER
    if len(numbers) == 1:
        return RECOVER_FORGOTTEN_REFUSED.format(copy=copy, number=numbers[0], last=last, whole=way)
    return RECOVER_FORGOTTEN_REFUSED_MANY.format(copy=copy, numbers=_numbers(tuple(numbers)), last=last,
                                                 whole=way)


# -- recording a deal, its switch and its Registro lines (Task 14-2) ---------------------
# plan L616-L618
DEAL_RECORDED = "Affare registrato: si scrive nella master con «Esegui passaggio», poi passa alla slave."
# the terms of `deals.TERMS` (plan L615)
DEAL_TERM_NAMES = {
    "release_fee": "Costo di rescissione",
    "bonus_appearance": "Bonus presenze",
    "bonus_win": "Bonus vittoria",
    "bonus_clean_sheet": "Zero gol subiti",
    "solidarity": "Solidarietà",
}
OPTION_END_SHOWN = ("Se riscattato, il contratto scade il {date} (data scelta da te: la regola del "
                    "gioco non è ancora nota).")
NOT_PROBED = ("Questa funzione non è mai stata fatta sul gioco: non ancora provato sul gioco, nemmeno "
              "per la prova di accettazione. Nessuna scrittura.")
# N21 (ruling R44): `syncstep` without --prova-affari, a function not yet in `proven.DEAL_KINDS`
NOT_PROVEN_DEAL = ("Questa funzione è stata provata sul gioco solo con gli strumenti di prova, mai "
                   "con DualML: resta spenta finché l'accettazione non la riprova. Per la prova di "
                   "accettazione, solo su una coppia di prova: --prova-affari.")
# a deal command with the slave (or nothing) loaded: the deals are recorded on the live master
DEAL_NEEDS_MASTER = "Gli affari tra i due club si registrano con la master caricata: carica lo slot {slot}."


def term_name(term: str) -> str:
    """The name of a term of `deals.TERMS`; the code itself when unknown."""
    return DEAL_TERM_NAMES.get(term, term)


def deal_refusal(code: str, n: Names, data: tuple = ()) -> str:
    """The line of a refusal of a deal at its recording (`appsync.deal_refusals`): the
    reasons of `deals.refusals`, the form errors and `player_on_loan`. `data` per code:
    `kind_not_proven` (function,); `term_not_proven`, `form_term_negative` (term,);
    `club_entries_unknown` (club token or name,); `table_full` (club, case "full" /
    "unknown" / "table"); `newcomer_has_rows` (club, player); `form_player_unknown`,
    `form_wage_missing`, `form_years`, `player_on_loan` (player,); the others nothing."""
    if code == "kind_not_proven":
        return ("%s: non ancora provato sul gioco. Resta spento finché l'accettazione non lo "
                "riprova." % function_name(_at(data, 0, UNKNOWN), n))
    if code == "term_not_proven":
        return ("%s: non ancora provato sul gioco (il gioco lo tiene fuori dalla parte di memoria "
                "che DualML scrive, e un modo per scriverlo non è conosciuto). Per fare l'affare "
                "lascialo a «No»." % term_name(_at(data, 0, UNKNOWN)))
    if code == "pair_busy":
        return "C'è ancora un passaggio da finire: prima «Esegui passaggio»."
    if code == "dates_differ":
        return "Gli affari tra i due club si fanno con i due mondi alla stessa data: prima allinea la slave."
    if code == "b_not_returned":
        return "Prima riporta nella master la rosa di %s." % n.b
    if code == "window_closed":
        return "Il mercato è chiuso."
    if code == "club_entries_unknown":
        return ("Non riesco a leggere da un compagno di squadra le competizioni di %s: l'affare non "
                "si registra." % _club_arg(n, _at(data, 0, UNKNOWN_CLUB)))
    if code == "no_option":
        return "Questo prestito non ha un diritto di riscatto ancora valido."
    if code == "table_full":                 # (club, case); R43, R48, R64 OPEN-10
        club, case = _club_arg(n, _at(data, 0, UNKNOWN_CLUB)), _at(data, 1, "")
        if case == "full":                   # N2
            return ("La rosa di %s occupa già tutti i 40 posti (giocatori in squadra e in prestito "
                    "altrove): cedi o svincola un giocatore, oppure attendi la fine di un prestito in "
                    "entrata, poi ripeti l'affare; mandare un giocatore in prestito non libera il "
                    "posto." % club)
        if case == "table":                  # N3
            return ("Nella rosa di %s una delle tabelle che DualML scrive per chi arriva non ha più "
                    "posti liberi: l'affare non viene registrato e niente è stato scritto. Riprova "
                    "dopo la prossima giornata; se il messaggio resta, segnalalo." % club)
        return ("DualML non riesce a riconoscere con certezza un posto da liberare nella rosa di %s: "
                "l'affare non viene registrato e niente è stato scritto. Riprova dopo la prossima "
                "giornata; se il messaggio resta, segnalalo." % club)
    if code == "newcomer_has_rows":          # (club, player); N1 (R52, R59)
        return ("%s ha ancora delle righe nella rosa di %s (c'è già stato, oppure il gioco lo tiene "
                "lì tra i giocatori del mercato): come il gioco lo riprende in quel club non è ancora "
                "noto. L'affare non viene registrato e niente è stato scritto; per ora con questo "
                "giocatore non si può fare." % (n.player(_at(data, 1)), _club_arg(n, _at(data, 0, UNKNOWN_CLUB))))
    if code == "option_years_missing":
        return ("Diritto di riscatto: scegli gli anni di contratto se riscattato (da 1 a 5). Il "
                "gioco non li mostra nella richiesta di prestito, quindi li decidi tu.")
    if code == "form_player_missing":        # N4
        return "Scegli il giocatore dell'affare."
    if code == "form_player_unknown":        # N5
        return ("%s non è più nella rosa di %s né in quella di %s nella master: chiudi e riapri la "
                "finestra dell'affare." % (n.player(_at(data, 0)), n.a, n.b))
    if code == "form_swap_sides":            # N6
        return "Scambio: scegli un giocatore di %s e uno di %s." % (n.a, n.b)
    if code == "form_fee_missing":           # not in the brief's list: the fee left empty
        return "Scrivi il costo di trasferimento (0 se il giocatore passa senza costo)."
    if code == "form_fee_negative":          # N7
        return ("Il costo di trasferimento non può essere negativo. Solo nello scambio il "
                "conguaglio si scrive negativo, quando lo paga %s." % n.b)
    if code == "form_wage_missing":          # N8
        return "Scrivi l'ingaggio annuale di %s." % n.player(_at(data, 0))
    if code == "form_years":                 # N9
        return "Anni di contratto di %s: da 1 a 5." % n.player(_at(data, 0))
    if code == "form_months":                # N10
        return "Prestito: scegli «6 mesi» o «1 anno»."
    if code == "form_option_not_loan":       # N11
        return "Il diritto di riscatto si mette solo in un prestito."
    if code == "form_option_half":           # N12
        return ("Diritto di riscatto: scrivi sia il costo del riscatto sia l'ingaggio se "
                "riscattato.")
    if code == "form_term_negative":         # N13
        return "%s: il valore non può essere negativo." % term_name(_at(data, 0, UNKNOWN))
    if code == "form_option_fee_negative":   # R74 (5): the option's own field
        return "Costo del riscatto: il valore non può essere negativo."
    if code == "amount_not_unit":            # (field, amount); R75 (1)
        amount = _at(data, 1, 0)
        amount = amount if isinstance(amount, int) else 0
        low = abs(amount) // MONEY_UNIT * MONEY_UNIT
        sign = -1 if amount < 0 else 1
        if low == 0:
            near = "L'importo valido più vicino è %s" % yen(sign * MONEY_UNIT)
        else:
            near = "Gli importi validi più vicini sono %s e %s" % (yen(sign * low), yen(sign * (low + MONEY_UNIT)))
        return ("%s: %s non è un importo del gioco (il gioco conta il denaro a multipli di %s). %s: "
                "correggi la cifra. L'affare non viene registrato."
                % (money_field(_at(data, 0)), yen(amount), yen(MONEY_UNIT), near))
    if code == "amount_zero":                # (field,); R75 (1): 0 only for a fee
        return ("%s: scrivi l'importo, non può essere ¥0. L'affare non viene registrato."
                % money_field(_at(data, 0)))
    if code == "player_on_loan":             # N14 (R64 OPEN-9)
        return ("%s è in prestito: finché il prestito non finisce, o non viene riscattato, non si "
                "può fare un altro affare con lui." % n.player(_at(data, 0)))
    return _error(code)


def option_end_shown(date) -> str:
    """`OPTION_END_SHOWN` with the contract end an exercise would write (plan L617)."""
    return OPTION_END_SHOWN.format(date=_date(date))


def deal_not_proven_step(number, function: str, n: Names) -> str:
    """N20 (ruling R42): the window's master step of a `new` deal whose function is off."""
    # m-10: the window never sends the owner to `syncstep` (the README: only «Annulla»)
    return ("L'affare n. %s (%s) non si scrive dalla finestra: la funzione non è ancora provata "
            "sul gioco. Nessuna scrittura: annullalo dall'elenco degli affari."
            % (number, function_name(function, n)))


def deal_event(code: str, number, player, n: Names, club=None) -> str:
    """A Registro line of a deal's life: `deal_master_written` (N24), `deal_done` (N25),
    `deal_exercised` (N26, `club` where the player stays), `deal_ended` (N27, `club` he is
    back at), `deal_cancelled` (N28)."""
    who = n.player(player)
    if code == "deal_master_written":
        return "Affare n. %s scritto nella master e controllato: %s." % (number, who)
    if code == "deal_done":
        return "Affare n. %s completato in entrambi i mondi: %s." % (number, who)
    if code == "deal_exercised":
        return ("Prestito dell'affare n. %s riscattato: %s resta a %s."
                % (number, who, _club_arg(n, club if club is not None else UNKNOWN_CLUB)))
    if code == "deal_ended":
        return ("Prestito dell'affare n. %s finito: %s è tornato a %s in entrambi i mondi."
                % (number, who, _club_arg(n, club if club is not None else UNKNOWN_CLUB)))
    if code == "deal_cancelled":
        return "Affare n. %s annullato: non era ancora stato scritto nella master." % number
    return _error(code)


def cancel_refusal(code: str, number) -> str:
    """«Annulla l'affare» / `syncstep affare annulla` refused (N35-N37)."""
    if code == "cancel_not_new":
        return "L'affare n. %s è già scritto nella master: non si può più annullare." % number
    if code == "cancel_pending":
        return "C'è una scrittura ancora da controllare: annulla l'affare dopo il controllo."
    if code == "cancel_unknown":
        return "Non c'è nessun affare n. %s." % number
    return _error(code)


# -- «Dimentica gli affari» (Part 14-4; OPEN-2, the owner's decision of 05/12, option 1) -----------
# The second way out of the `deals_unknown` hold (R53): the deals go from the pair file (the list of
# the deals) only, never from the saves. Every text says what the command does not do: it does not
# undo in the saves what a deal already wrote there
FORGET_DEALS_BUTTON = "Dimentica gli affari"        # shown only during the hold (N38's button)
FORGET_DEALS_TITLE = "Dimentica gli affari"         # the question's and the refusals' box title
# refused: the pair is not held by an unknown restore (no stop, another stop, already forgotten);
# R87 (m-2): true also for a pair that has deals and no hold
FORGET_NOT_HELD = ("Non c'è niente da dimenticare con «Dimentica gli affari»: si usa solo mentre la coppia "
                   "è ferma per un ripristino che non dice quali affari contiene, e ora la coppia non è "
                   "ferma per questo. Niente è cambiato.")
# refused: the copies cannot be listed now (the forget is remembered by the newest copy); {again}
FORGET_NO_LIST = ("Affari non dimenticati, niente è cambiato: in questo momento non riesco a leggere "
                  "l'elenco delle copie di sicurezza, che DualML deve conoscere per ricordare quali "
                  "copie contengono ancora questi affari. Aspetta un momento e {again}.")
# coppia.json could not be written: the hold stays; {detail} plainly (`fileio.plain`), {again};
# R87 (m-1): no program assumed (as CONFIG_INVALID, 6fd238f): a read-only file or a full disk too
FORGET_NOT_WRITTEN = ("Affari non dimenticati, niente è cambiato: non riesco a scrivere il file "
                      "coppia.json di DualML ({detail}). La coppia resta ferma come prima. Se un altro "
                      "programma tiene aperto coppia.json, chiudilo; se il file è di sola lettura, togli "
                      "la sola lettura. Poi {again}.")


def forget_not_written(e: BaseException, again: str) -> str:
    return FORGET_NOT_WRITTEN.format(detail=fileio.plain(e), again=again)


def _forget_item(number, function: str, player, state: str, n: Names) -> str:
    return "n. %s %s, %s: per DualML era «%s»" % (number, function_name(function, n), n.player(player),
                                                  deal_state(state))


def forget_question(items, n: Names) -> str:
    """N38 FORGET_DEALS_ASK: the question of «Dimentica gli affari» (window: yes/no, «No» by
    default; `syncstep affare dimentica`: printed before its question). `items`: (number,
    function, player, state) of every deal of the hold; listed by number with what DualML last
    knew of each. A loan (or an option) adds what DualML no longer follows."""
    items = sorted(items, key=lambda i: i[0])
    one = len(items) == 1
    if one:
        head = ("Dimenticare l'affare n. %s? DualML lo toglie dall'elenco degli affari e smette di "
                "seguirlo, ma non lo annulla nei salvataggi e non scrive nulla nel gioco: quello che "
                "l'affare ha già scritto in un mondo resta in quel mondo." % items[0][0])
    else:
        head = ("Dimenticare gli affari n. %s? DualML li toglie dall'elenco degli affari e smette di "
                "seguirli, ma non li annulla nei salvataggi e non scrive nulla nel gioco: quello che "
                "un affare ha già scritto in un mondo resta in quel mondo."
                % _numbers(tuple(i[0] for i in items)))
    body = "\n".join("- %s." % _forget_item(*item, n) for item in items)
    loan = any(str(item[1]).startswith(("loan", "option")) for item in items)
    # R87 (m-4): what the next passage may do, no more than that (not proven for every kind)
    tail = ("Se %s è in un mondo e non nell'altro, DualML non lo porta più nell'altro mondo, i due "
            "mondi restano diversi su quel giocatore e il prossimo passaggio può fermarsi.%s Rispondi "
            "sì solo se nel gioco %s c'è in tutti "
            "e due i mondi o in nessuno dei due; altrimenti rispondi no e ripristina un'altra copia di "
            "sicurezza. Se più avanti ripristini una copia fatta prima di adesso, DualML può rimettere "
            "%s nell'elenco: il Registro lo dirà."
            % ("l'affare" if one else "un affare",
               " Di un prestito DualML non segue più la fine e non propone più il riscatto." if loan else "",
               "l'affare" if one else "ogni affare", "l'affare" if one else "questi affari"))
    return head + "\n\n" + body + "\n\n" + tail


def deal_forgotten(number, function: str, player, state: str, n: Names) -> str:
    """N32: the Registro line of one deal forgotten (one per deal), named plainly, with what DualML
    last knew of it and what the saves still hold."""
    return ("Affare n. %s dimenticato (%s, %s; per DualML era «%s»): DualML non lo segue più. Non è "
            "stato annullato nei salvataggi: se un mondo lo contiene, lì resta."
            % (number, function_name(function, n), n.player(player), deal_state(state)))


def deal_write_refusal(code: str, n: Names, number, club, data: tuple = (), world: str = "master",
                       version=None) -> str:
    """R74 (1): a deal that cannot be written now because the receiving club's tables have
    no place for its newcomer (read again right before the write): `table_full` (data
    (case,): "full" / "unknown" / "table") or `newcomer_has_rows` (data (player,)), `club`
    the registered name. The master's write: cancel the deal, or (a full squad) free a
    place and press again; the slave's delivery: restore the copy from before the master's
    write (`version`, None: not known), as `deal_slave_changed`."""
    if code == "table_full":
        case = _at(data, 0, "")
        if case == "full":
            head = ("L'affare n. %s non si può scrivere: la rosa di %s occupa già tutti i 40 posti "
                    "(giocatori in squadra e in prestito altrove; mandare un giocatore in prestito non "
                    "libera il posto)." % (number, club))
        elif case == "table":
            head = ("L'affare n. %s non si può scrivere: nella rosa di %s una delle tabelle che DualML "
                    "scrive per chi arriva non ha più posti liberi." % (number, club))
        else:
            head = ("L'affare n. %s non si può scrivere: DualML non riesce a riconoscere con certezza "
                    "un posto da liberare nella rosa di %s." % (number, club))
    elif code == "newcomer_has_rows":
        head = ("L'affare n. %s non si può scrivere: %s ha ancora delle righe nella rosa di %s (c'è "
                "già stato, oppure il gioco lo tiene lì tra i giocatori del mercato) e come il gioco "
                "lo riprende in quel club non è ancora noto." % (number, n.player(_at(data, 0)), club))
    else:
        return _error(code)
    if world == "slave":
        copy = ("la copia n. %s (di prima che l'affare fosse scritto nella master)" % version
                if version is not None else
                "una copia di sicurezza di prima che l'affare fosse scritto nella master")
        return head + " Nessuna scrittura: chiudi il gioco, ripristina %s e registra di nuovo l'affare." % copy
    if code == "table_full" and _at(data, 0, "") in ("full", "table"):
        return head + (" Nessuna scrittura: cedi o svincola un giocatore di %s e premi di nuovo "
                       "«Esegui passaggio», oppure annulla l'affare dall'elenco degli affari." % club)
    return head + " Nessuna scrittura: annulla l'affare dall'elenco degli affari."


# -- the deal window (Task 14-3) -------------------------------------------------------------
DEAL_BUTTON = "Affare tra i due club"                      # plan L613
DEAL_WINDOW_TITLE = "Affari tra i due club"
DEALS_FRAME = "Affari della coppia"                        # N39
NEW_DEAL_FRAME = "Nuovo affare"                            # N39
DEAL_FUNCTIONS_FRAME = "Tipi di affare"                    # the README's word
DEAL_TERMS_FRAME = "Clausole"                              # as `syncstep`'s USAGE (N40)
CANCEL_DEAL_BUTTON = "Annulla l'affare"                    # N39
EXERCISE_BUTTON = "Esercita il riscatto"                   # plan L610
CONFIRM_BUTTON = "Conferma"                                # plan L610
# the game's own words for the offer (plan L610); the rest DualML's
DEAL_KIND_LABELS = {"sale": "Cessione", "swap": "Scambio", "loan": "Prestito"}
LOAN_MONTH_LABELS = {6: "6 mesi", 12: "1 anno"}
DEAL_FIELD_LABELS = {
    "player": "Giocatore",
    "other_player": "Gioc. da scambiare",
    "fee": "Costo di trasferimento",
    "wage": "Ingaggio annuale",
    "contract_years": "Anni di contratto",
    "other_wage": "Ingaggio annuale (gioc. da scambiare)",
    "other_contract_years": "Anni di contratto (gioc. da scambiare)",
    "option": "Opzione di riscatto",
    "option_fee": "Costo trasfer. (riscatto)",
    "option_wage": "Ingaggio annuale (acquistando un gioc.)",
    "option_contract_years": "Anni di contratto se riscattato",
}
TERM_NO, TERM_YES = "No", "Sì"                             # a term starts at «No» (plan L610)
DEAL_WINDOW_ERROR = "Errore nella finestra degli affari: %s"


MONEY_UNIT = L.MONEY_UNIT     # the game counts money in units of ¥12.500


def yen(amount: int) -> str:
    """An amount as the game shows it: «¥46.012.500», «-¥5.000.000»."""
    return "%s¥%s" % ("-" if amount < 0 else "", format(abs(amount), ",").replace(",", "."))


def amount_echo(amount) -> str:
    """R75 (1): the amount a field was read as, next to it: «= ¥46.012.500»; "" for none."""
    return "= %s" % yen(amount) if isinstance(amount, int) and not isinstance(amount, bool) else ""


def money_label(label: str) -> str:
    """R75 (1): a money field's label names the unit: «Ingaggio annuale (¥, come nel gioco)»."""
    return "%s (¥, come nel gioco)" % label


def money_field(field: str) -> str:
    """The name of a money field of the deal form or of a term (`deals.TERMS`)."""
    return DEAL_FIELD_LABELS.get(field) or DEAL_TERM_NAMES.get(field) or str(field)


def deal_row(number, function: str, player, state: str, n: Names) -> str:
    """One row of the window's deal list: number, function, player, state (as `syncstep
    stato`'s list)."""
    return "n. %s %s, %s: %s" % (number, function_name(function, n), n.player(player), deal_state(state))


def player_choice(player: str, club: str) -> str:
    """A player offered in the deal window: «{player} ({club})»."""
    return "%s (%s)" % (player, club)


def market_row_overwritten(club, market, player, n: Names) -> str:
    """N33 (rulings R61 (4), R63 (6)): the market player's row of `club`'s short table that a
    newcomer took."""
    return ("Nella rosa di %s il posto di %s (giocatore del mercato) è andato a %s."
            % (_club_arg(n, club), n.player(market), n.player(player)))


# R87: `user_clubs_deal` on a player of a forgotten deal (`Names.forgotten`): the forgotten deal may
# be in one world only, so «nei menu del gioco» is not said as a fact; {player}, {a}, {b}, {number}
# (the deal), {copy} (its forget's mark, `pair.forgotten_players`: a whole copy made before it is
# judged on the deal as before any forget)
# F-8: «è nella rosa di {a}» (was «è al {a}»: wrong with a club name, «al AS Roma»)
USER_CLUBS_FORGOTTEN = ("{player} è nella rosa di {a} in un mondo e in quella di {b} nell'altro, "
                        "ed è il giocatore "
                        "dell'affare n. {number}, che hai fatto dimenticare a DualML: forse quell'affare "
                        "è rimasto in un mondo solo, oppure il giocatore è stato spostato nei menu del "
                        "gioco. Nessuna scrittura: chiudi il gioco e ripristina con «Ripristina» (i due "
                        "slot insieme) una copia di sicurezza fatta prima della n. {copy}: DualML la "
                        "giudica come prima di dimenticare l'affare, e se lo rimette nell'elenco il "
                        "Registro lo dice.")
# R88 (m-a): the same with no copy known from before the forget (the forget's own mark has rotated
# away; a copy before a mark that only carries the forget on was made after it and does not judge
# the deal): no copy named, only a way out the owner can check in the game
USER_CLUBS_FORGOTTEN_NO_COPY = ("{player} è nella rosa di {a} in un mondo e in quella di {b} "
                                "nell'altro, ed è il giocatore "
                                "dell'affare n. {number}, che hai fatto dimenticare a DualML: forse "
                                "quell'affare è rimasto in un mondo solo, oppure il giocatore è stato "
                                "spostato nei menu del gioco. Nessuna scrittura: controlla nel gioco in "
                                "quale squadra è il giocatore nei due mondi; per andare avanti chiudi il "
                                "gioco e ripristina con «Ripristina» (i due slot insieme) una copia di "
                                "sicurezza in cui il giocatore è nella stessa squadra in tutti e due i "
                                "mondi.")


# R90 (1), stage 21 D11: the ask before a jump that keeps club B's players as the slave has them
# while the clash is played in the master only (`steps._clash_in_master`); `question` adds
# QUESTION_TAIL. {date}: the clash's date; {b}: club B
CLASH_KEPT_B = ("Lo scontro diretto del {date} è nella master: con la versione della slave dei "
                "giocatori di {b}, le loro presenze di quella partita non arrivano nella slave.")
# F-8 (F-7 M-1): in the question only (`question`), after CLASH_KEPT_B: a «no» changes nothing and
# the same ask comes back; only the master taken back to before the clash avoids it (a same-date
# return before the clash is no longer possible once the master has played it)
CLASH_KEPT_B_NO = ("Se rispondi no non cambia nulla e la stessa domanda torna al prossimo passaggio: "
                   "l'unica altra strada è riportare la master a una copia di sicurezza di prima "
                   "dello scontro.")


def _forgotten(n: Names, player) -> tuple | None:
    """(deal number, copy) of `player` in `n.forgotten` (R87), None when he is not there."""
    try:
        return getattr(n, "forgotten", {}).get(player)
    except TypeError:                       # an unhashable id
        return None


# R167 (b-market-design.md; texts 196-213 of testi-f3-addendum.md, sections J and K): club B's
# deals with third clubs made in the slave, carried into the master
MARKET_CODES = ("b_market_waiting", "market_carried", "market_not_carried", "market_clash_a",
                "market_half_written", "market_full", "market_future", "b_market_to_carry",
                "b_market_jump", "deal_waits_b_market", "market_master_moved", "market_not_b_deal",
                "b_market_not_proven", "market_slot_differs")


def _market_carried(d: tuple, n: Names) -> str:
    """Text 197: one line per player carried (player, kind, club in the master, club in
    the slave)."""
    player, kind = n.player(_at(d, 0)), _at(d, 1, None)
    was, now = _at(d, 2, None), _at(d, 3, None)
    if was == now:
        return ("Portato nella master: il nuovo contratto di %s con %s, come nella slave."
                % (player, n.club(now)))
    if was == L.NO_TOKEN:
        text = "%s, svincolato, va a %s" % (player, n.club(now))
    elif now == L.NO_TOKEN:
        text = "%s lascia %s e resta svincolato" % (player, n.club(was))
    else:
        text = "%s passa da %s a %s" % (player, n.club(was), n.club(now))
    if kind == "transit":
        return "Portato nella master: %s (%s lo ha preso e ceduto nella slave)." % (text, n.b)
    return "Portato nella master: %s, come nella slave." % text


def _market(c: str, d: tuple, n: Names) -> str:
    """The texts of `MARKET_CODES` (196-213)."""
    if c == "b_market_waiting":              # (count, the slave's date)
        return ("Nella slave %s ha fatto affari con altri club (%s da portare nella master): li "
                "porto quando i due mondi saranno fermi nello stesso giorno, il %s. La master non "
                "deve superare quella data." % (n.b, _moved(_at(d, 0)), _date(_at(d, 1, None))))
    if c == "market_carried":
        return _market_carried(d, n)
    if c == "market_not_carried":            # (player,)
        return ("Il trasferimento di %s non risulta scritto per intero nella master: nessuna "
                "scrittura." % n.player(_at(d, 0)))
    if c == "market_clash_a":                # (player,); design Q4
        return ("%s è stato preso sia da %s nella master sia da %s nella slave: i due mondi non "
                "possono tenerlo tutti e due e DualML non sceglie al posto tuo. Nessuna scrittura: "
                "ripristina una copia di sicurezza di prima dell'acquisto nel mondo in cui vuoi "
                "annullarlo." % (n.player(_at(d, 0)), n.a, n.b))
    if c == "market_half_written":           # (player, "master" or "slave"); item 51
        world = _at(d, 1, None)
        club = n.a if world == "master" else n.b
        return ("Il trasferimento di %s nella %s non è ancora completo: il gioco lo finisce al "
                "cambio di giorno. Nessuna scrittura: avanza di un giorno con %s e riprova."
                % (n.player(_at(d, 0)), "master" if world == "master" else "slave", club))
    if c == "market_full":                   # (player, club)
        return ("La rosa di %s nella master è piena (40 giocatori): non posso portarci %s. "
                "Nessuna scrittura: questo caso non è ancora gestito; per continuare ripristina "
                "una copia di sicurezza della slave di prima dell'affare."
                % (n.club(_at(d, 1, None)), n.player(_at(d, 0))))
    if c == "market_future":                 # (player, joined date): a guard
        return ("L'affare di %s nella slave è del %s, dopo la data della master: nessuna "
                "scrittura." % (n.player(_at(d, 0)), _date(_at(d, 1, None))))
    if c == "b_market_to_carry":             # (count,): the mirror of `ai_moves_to_undo`
        return ("Nella slave %s ha fatto affari con altri club: prima vanno portati nella "
                "master. Carica la master ed esegui il passaggio." % n.b)
    if c == "b_market_jump":                 # (count, the master's date)
        return ("Nella slave %s ha fatto affari con altri club (%s) e la master ha superato la "
                "data della slave: si portano solo con i due mondi alla stessa data. Nessuna "
                "scrittura: avanza con %s fino al %s, la data della master, poi esegui il "
                "passaggio nella master." % (n.b, _moved(_at(d, 0)), n.b, _date(_at(d, 1, None))))
    if c == "market_master_moved":           # (player,); a note since M6 re-check R1, text 206
        return ("%s nella master si è già spostato di nuovo dopo l'affare fatto nella slave: resta "
                "come nella master." % n.player(_at(d, 0)))
    if c == "market_not_b_deal":             # (player, club); a note since M6 re-check R2, text 213
        return ("Nella slave %s è passato a %s, ma non riesco a capire se l'affare è di %s o della "
                "IA: nella master resta com'è." % (n.player(_at(d, 0)), n.club(_at(d, 1, None)), n.b))
    if c == "market_slot_differs":           # (player,); M6 re-check R3, text 214
        return ("Non riesco a confrontare %s tra i due mondi (al suo posto nella master c'è un altro "
                "giocatore): nella master resta com'è." % n.player(_at(d, 0)))
    if c == "b_market_not_proven":           # (count,); M6 review D3, text 208
        return ("Nella slave %s ha fatto affari con altri club (%s): portarli nella master è "
                "pronto ma non ancora acceso, finché non sarà provato sul gioco. Nessuna "
                "scrittura: la coppia resta a questa data; se non vuoi aspettare, ripristina una "
                "copia di sicurezza della slave di prima degli affari." % (n.b, _moved(_at(d, 0))))
    # deal_waits_b_market: (number, count); the mirror of `deal_waits_ai_moves` (R66 (3))
    return ("L'affare n. %s è scritto nella master e aspetta la slave, ma intanto nella slave %s "
            "ha fatto affari con altri club. Nessuna scrittura: ripristina la copia di sicurezza di "
            "prima che l'affare fosse scritto nella master." % (_at(d, 0), n.b))


def finding(f: gate.Finding, n: Names) -> str:
    """The line of one finding; "" for a finding that is not told."""
    c, d = f.code, f.data
    if c == "clash_leg_b_match" and f.kind == gate.ASK:      # F-3 [Q2-A]: (u, numbers, date)
        return clash_leg_ask(f, n)
    if c in ("master_played_b", "clash_in_slave"):
        return blocked(c, n)
    if c in CLASH_STOPS or c == "sacked":    # F-3: the same text as the turn rule's
        return blocked(c, n, d)
    if c in SEASON18_STOPS:                  # T14, Task 18 / 18a: the same text as the turn rule's
        return blocked(c, n, d)
    if c == "season_past_meeting":           # `season.change_check`: (slave's date, master's date)
        return _season_past_meeting_dates(d)
    if c == "season_received":               # note (date, league): the slave took the new world
        return ("%s ha ricevuto il mondo della nuova stagione della master al %s, con il calendario "
                "della master." % (n.b, _date(_at(d, 0, None))))
    if c == "ai_moves_meet":                 # (n, dm); F-3: the walk's note, both steps
        return ("Per ora non porto nulla: %s della IA su %s si %s quando i due mondi saranno "
                "fermi nello stesso giorno." % ("la mossa" if _one(_at(d, 0)) else "le mosse", n.b,
                                                "annulla" if _one(_at(d, 0)) else "annullano"))
    if c == "result_not_in_master":          # (numbers); F-3 correction (ii), R-m3
        numbers = tuple(d) if d else ()
        if len(numbers) <= 1:
            return ("Una partita di %s (n. %s) giocata nella slave non ha il suo risultato nella "
                    "master, che è più avanti: nessuna scrittura. Per continuare ripristina una "
                    "copia di sicurezza di prima che la master superasse la data di quella partita."
                    % (n.b, _numbers(numbers) or UNKNOWN))
        return ("Alcune partite di %s (n. %s) giocate nella slave non hanno il loro risultato "
                "nella master, che è più avanti: nessuna scrittura. Per continuare ripristina una "
                "copia di sicurezza di prima che la master superasse la data della prima di quelle "
                "partite." % (n.b, _numbers(numbers)))
    if c == "deadline_jump":                 # (ds, dm); F-3, R90 (b)
        ds = _date(_at(d, 0, None))
        return ("Il %s è l'ultimo giorno di mercato: la slave deve passarlo da sola, non si può "
                "saltare. Nessuna scrittura. Segui il consiglio; se ti manda di nuovo qui, "
                "ripristina una copia di sicurezza di prima che la master superasse il %s."
                % (ds, ds))
    if c == "cup_hole":
        return blocked(c, n, d)
    if c == "moved_player":
        return ("Il giocatore n. %s risulta in due club diversi nei due mondi (%s nella "
                "master, %s nella slave). Gli affari di %s con altri club e le cessioni "
                "della IA non sono ancora gestiti: nessuna scrittura."
                % (_at(d, 1), n.club(_at(d, 2, None)), n.club(_at(d, 3, None)), n.b))
    if c in ("result_not_returned", "match_not_returned", "fixture_lost"):
        return ("Una partita di %s (n. %s) non ha un posto nell'altro mondo: nessuna "
                "scrittura." % (n.b, _numbers(d)))
    if c in ("cup_not_placed", "cup_placement_lost"):
        return ("Il passaggio del turno dopo la partita n. %s non si può scrivere nella "
                "master (competizione non ancora gestita o dati diversi): nessuna scrittura."
                % _numbers(d))
    if c == "jump_across":
        return ("Il salto di data attraverserebbe il %s: quel giorno la slave deve passarlo "
                "da sola. Nessuna scrittura." % _date(_at(d, 0, None)))
    if c == "b_not_returned":
        return ("La rosa di %s non è ancora nella master a questa data: prima il ritorno "
                "nella master." % n.b)
    if c == "outside_overlay":
        return ("Dopo il trapianto i due mondi differirebbero in %s %s: nessuna scrittura."
                % (_at(d, 0), "punto imprevisto" if _one(_at(d, 0)) else "punti imprevisti"))
    if c == "sync_error":
        return _error(_at(d, 0, ""))
    if c == "jump":
        days, those = (("giorno", "quel giorno") if _one(_at(d, 0))
                       else ("giorni", "quei giorni"))
        return ("%s salterà %s %s (dal %s al %s): in %s non si allena, e una trattativa aperta "
                "nella slave che scade in %s può andare persa."
                % (n.b, _at(d, 0), days, _date(_at(d, 1, None)), _date(_at(d, 2, None)), those,
                   those))
    if c == "friendly_lost":
        return ("L'amichevole di %s del %s non può essere conservata da questa versione: "
                "nella slave andrà persa." % (n.b, _date(_at(d, 1, None))))
    if c == "match_returned":
        return ("Portata nella master la partita di %s del %s: %s %s-%s %s."
                % (n.b, _date(_at(d, 1, None)), n.club(_at(d, 2, None)), _at(d, 4),
                   _at(d, 5), n.club(_at(d, 3, None))))
    if c == "players_returned":
        return "Rosa e contratti di %s aggiornati nella master." % n.b
    if c == "cup_placed":
        return "Scritto nella master il passaggio del turno di coppa."
    if c == "jump_losses":
        days, those = (("giorno", "quel giorno") if _one(_at(d, 0))
                       else ("giorni", "quei giorni"))
        return ("Salto di %s %s: %s non ha vissuto %s (allenamento e recupero non "
                "accreditati)." % (_at(d, 0), days, n.b, those))
    if c in ("ai_touched_b", "b_kept"):
        return "Per i giocatori di %s vale la versione della slave." % n.b
    if c == "clash_kept_b":                  # (date, number); R90 (1), stage 21 D11: an ask
        return CLASH_KEPT_B.format(date=_date(_at(d, 0, None)), b=n.b)
    if c == "draw_replaced":
        return "Il sorteggio di coppa della master sostituisce quello della slave."
    if c == "ai_undone":
        if _at(d, 3, None) == L.NO_TOKEN:
            return ("Annullata una mossa della IA della master: %s torna svincolato."
                    % n.player(_at(d, 0)))
        return ("Annullata una mossa della IA della master: %s torna a %s."
                % (n.player(_at(d, 0)), n.club(_at(d, 3, None))))
    if c == "ai_moves_waiting":              # F-3: reworded (design sec 2.3; text 160)
        back = "si rimette" if _one(_at(d, 0)) else "si rimettono"
        return ("La IA della master ha spostato %s di %s: %s a posto con i due mondi fermi nello "
                "stesso giorno: la master non deve superare il %s."
                % (_moved(_at(d, 0)), n.b, back, _date(_at(d, 1, None))))
    if c == "ai_sheet_partial":
        return ("Il foglio di formazione di %s nella master non è stato rimappato per intero "
                "dopo l'annullamento (ordine della rosa cambiato). Nella master %s è gestito "
                "dalla IA; l'effetto è ancora da controllare sul gioco." % (n.b, n.b))
    if c == "user_clubs_deal" and _forgotten(n, _at(d, 0, None)) is not None:
        # R87: a player of a deal the owner made DualML forget: the deal may be in one world only
        number, copy = _forgotten(n, _at(d, 0, None))
        text = USER_CLUBS_FORGOTTEN if copy is not None else USER_CLUBS_FORGOTTEN_NO_COPY   # R88 (m-a)
        return text.format(player=n.player(_at(d, 0)), a=n.a, b=n.b, number=number, copy=copy)
    if c == "user_clubs_deal":               # m-11: the last copy may hold the same move
        return ("%s è passato tra %s e %s nei menu del gioco: gli affari tra i due club si fanno "
                "dalla finestra di DualML. Nessuna scrittura: ripristina una copia di sicurezza di "
                "prima di quel passaggio." % (n.player(_at(d, 0)), n.a, n.b))
    if c == "slave_departure":
        return ("%s ha lasciato %s nella slave (accordo preso nel mondo della slave): portarlo "
                "nella master non è ancora gestito. Nessuna scrittura: per continuare ripristina "
                "una copia di sicurezza di prima dell'accordo." % (n.player(_at(d, 0)), n.b))
    if c == "slave_arrival":
        return ("Nella slave %s è entrato nella rosa di %s: portarlo nella master non è ancora "
                "gestito. Nessuna scrittura: per continuare ripristina una copia di sicurezza di "
                "prima che entrasse nella rosa." % (n.player(_at(d, 0)), n.b))
    if c == "ai_move_jump":                  # (moves,); F-4 (D5): the master passed the slave's date
        # R69 (2): the singular for one move, and the copy is the master's
        moved, undone = (("giocatore", "quella mossa si annulla") if _one(_at(d, 0))
                         else ("giocatori", "quelle mosse si annullano"))
        return ("La IA della master ha spostato %s %s di %s e la master ha superato la data "
                "della slave: %s solo con i due mondi alla stessa data. Nessuna scrittura: "
                "ripristina una copia di sicurezza della master di prima che la master "
                "superasse la data della slave." % (_at(d, 0), moved, n.b, undone))
    if c == "ai_moves_to_undo":
        return ("La IA della master ha spostato giocatori di %s: prima vanno rimessi a posto "
                "nella master. Carica la master ed esegui il passaggio." % n.b)
    if c == "ai_move_no_base":               # R78: only a whole copy brings the base back
        return ("La rosa di %s nella master e nella slave non coincide e manca il mondo di "
                "partenza per capire chi ha spostato i giocatori: nessuna scrittura. Chiudi il "
                "gioco e ripristina con «Ripristina» una copia di sicurezza intera (i due slot "
                "insieme) di prima che la master superasse la data della slave: il recupero della "
                "sola master non basta, perché toglie di nuovo il mondo di partenza." % n.b)
    if c == "deal_received":                 # (number, kind, player)
        return "Affare n. %s portato nella slave: %s." % (_at(d, 0), n.player(_at(d, 2)))
    if c == "deal_needs_same_date":          # (number,); R76 (A-I-4): the turn row's text
        return blocked(c, n, d)
    if c == "deal_not_in_master":            # (number, master_version); R76 (A-I-1)
        return ("L'affare n. %s risulta scritto nella master, ma il mondo della master non "
                "contiene la sua scrittura (per esempio dopo un ripristino della master): non si "
                "può portare nella slave. Nessuna scrittura: chiudi il gioco, ripristina %s e "
                "registra di nuovo l'affare." % (_at(d, 0), _copy_before_master_write(_at(d, 1, None))))
    if c == "loan_end_waits":                # (player, loan end); ruling R40
        return ("Il prestito di %s è finito il %s nella slave: nella master finirà da solo "
                "quando la master arriverà a quella data."
                % (n.player(_at(d, 0)), _date(_at(d, 1, None))))
    if c == "loan_end_jump":                 # (player, loan end); ruling R40
        # m-11: the last copy may hold the same state (R66 (3), R67 (3) elsewhere)
        end = _date(_at(d, 1, None))
        return ("Il prestito di %s finiva il %s: la master ha già passato quella data, la "
                "slave no. Nessuna scrittura: ripristina una copia di sicurezza di prima che la "
                "master passasse il %s." % (n.player(_at(d, 0)), end, end))
    if c == "deal_waits_ai_moves":           # (number, moves); ruling R66 (3)
        return ("L'affare n. %s è scritto nella master e aspetta la slave, ma intanto la IA "
                "della master ha spostato giocatori di %s. Nessuna scrittura: ripristina la "
                "copia di sicurezza di prima che l'affare fosse scritto nella master."
                % (_at(d, 0), n.b))
    if c == "b_market_meet":                 # (n, dm); M6 review D1: the walk's note, both steps
        return ("Per ora non porto nulla: gli affari di %s con altri club arrivano nella master "
                "quando i due mondi saranno fermi nello stesso giorno." % n.b)
    if c in MARKET_CODES:                    # R167: club B's market with third clubs
        return _market(c, d, n)
    if c == "loan_differs":                  # (player, owner club); rulings R66 (2), R67
        return ("Il prestito di %s da %s non è uguale nella master e nella slave: un affare "
                "non ancora portato nella slave o un riscatto fatto nei menu del gioco. "
                "Nessuna scrittura: ripristina una copia di sicurezza di prima dell'affare o "
                "del riscatto." % (n.player(_at(d, 0)), n.club(_at(d, 1, None))))
    if c == "slave_day_first":               # (the lived day,); R77: the master's step
        return ("La slave deve prima passare da sola il %s: per ora non porto nulla nella "
                "master." % _date(_at(d, 0, None)))
    if c == "slave_lives_day":               # (the slave's date,); F-2, stage 19 D4
        return ("Il %s la slave deve passarlo da sola: per ora non porto nulla dalla master."
                % _date(_at(d, 0, None)))
    if c == "tables_copied":
        return TABLES_COPIED_ONE if _one(_at(d, 0)) else TABLES_COPIED.format(n=_at(d, 0))
    if c == "tables_not_copied":
        return TABLES_NOT_COPIED_ONE if _one(_at(d, 0)) else TABLES_NOT_COPIED.format(n=_at(d, 0))
    if c == "tables_no_photo":
        return TABLES_NO_PHOTO
    if c in ("friendly_stays", "table_recomputed"):
        return ""
    return _error(c)


def clash_leg_ask(f: gate.Finding, n: Names, dm=None, both: bool = False) -> str:
    """F-3 [Q2-A]: the ask `clash_leg_b_match` (u, numbers, date); `dm` the jump's date (the
    master's, from the `jump` ask of the same question); `both`: F-7's `clash_kept_b` comes in
    the same question (S4)."""
    d = f.data
    numbers = _at(d, 1, ())
    listed = numbers if isinstance(numbers, (tuple, list)) else (numbers,)
    text = CLASH_LEG_ASK.format(u=_date(_at(d, 0, None)), b=n.b, date=_date(_at(d, 2, None)),
                                x=_numbers(listed) or UNKNOWN,
                                to="al " + _date(dm) if dm is not None else "alla data della master")
    return text + " " + CLASH_LEG_ASK_BOTH.format(b=n.b) if both else text


def question(asks: Sequence[gate.Finding], n: Names) -> str:
    """The asks joined by a space, then (F-8) what a «no» to `clash_kept_b` leaves, then the
    closing question."""
    dates = jump_dates(asks)
    dm = dates[1] if dates else None
    both = any(f.code == "clash_kept_b" for f in asks)
    lines = [clash_leg_ask(f, n, dm, both) if f.code == "clash_leg_b_match" else finding(f, n)
             for f in asks]
    lines = [t for t in lines if t]
    if both:
        lines.append(CLASH_KEPT_B_NO)
    return " ".join(lines) + QUESTION_TAIL


def write_refusal(code: str, detail: str = "", slot: int = 0) -> str:
    """The sentence of a refused or failed write (`syncwrite.Outcome.code`)."""
    if code == "menu":
        return "Il menu della Master League non è pronto: non scrivo nulla."
    if code == "changed":
        return "Il gioco è cambiato mentre preparavo la scrittura: non scrivo nulla."
    if code == "no_world":
        return "Nessuna Master League caricata, oppure più di una: non scrivo nulla."
    if code == "safety":
        return "Copia di sicurezza non riuscita (%s): non scrivo nulla." % detail
    if code == "record":            # F-5b: the record of the write before its first byte
        return ("Non riesco a registrare la scrittura nei file di DualML (%s): non scrivo nulla "
                "nel gioco e non si è perso nulla. Riprova; se un altro programma tiene aperto "
                "un file di DualML, chiudilo prima." % detail)
    if code == "bad_block":
        return "Blocco da scrivere non valido: non scrivo nulla."
    if code == "write_failed":
        return blocked("write_failed", Names("", ""), (slot,))
    return _error(code)


def refusal(r, n: Names) -> str:
    """The sentence of a birth refusal (`birthcheck.Refusal`: `code`, `data`)."""
    c, d = r.code, r.data
    if c == "dates_differ":
        return ("I due mondi non sono alla stessa data (%s e %s): la coppia nasce solo al "
                "giorno zero." % (_date(_at(d, 0, None)), _date(_at(d, 1, None))))
    if c == "not_day_zero":
        return ("La coppia può nascere solo al giorno zero: %s ha già partite giocate o è "
                "già avanzato. Crea due Master League nuove e salvale senza avanzare."
                % n.club(_at(d, 0, None)))
    if c == "different_setup":
        return ("I due salvataggi non sono stati creati con le stesse impostazioni (club, giocatori o "
                "rose diversi). Crea le due carriere con le rose reali in tutte e due e con la stessa "
                "valuta: le rose predefinite della Master League non sono gestite.")
    if c == "no_league":
        return ("Il campionato di %s non è ancora gestito (campionati in due fasi o su anno "
                "solare)." % n.club(_at(d, 0, None)))
    if c == "members_differ":
        return "Il campionato di %s ha squadre diverse nei due mondi." % n.club(_at(d, 0, None))
    if c == "structure":
        return ("Struttura del salvataggio non riconosciuta: la coppia non può nascere. "
                "Dettaglio tecnico: %s" % _at(d, 0, ""))
    return _error(c)


# -- `syncstep misura` (Task 22): what a window check costs on the game ---------------------
# threshold: the window checks the game on its own (Tk) thread once a second, so what a
# check costs is time the window does not respond; above it the window visibly stutters
MISURA_MEDIAN_MAX = 0.25         # seconds, median of poll + block read + key
MISURA_WORST_MAX = 1.0           # seconds, the slowest
MISURA_POLL = "Sondaggio del gioco: mediana %.1f ms, massimo %.1f ms."
MISURA_READ = "Lettura del blocco: mediana %.1f ms, massimo %.1f ms (%d letture)."
MISURA_KEY = "Impronta del blocco: mediana %.1f ms, massimo %.1f ms."
MISURA_REGION = "Lettura della zona delle classifiche: mediana %.1f ms, massimo %.1f ms."
MISURA_REGION_MISSING = "Lettura della zona delle classifiche: zona delle classifiche non trovata."
MISURA_COMPUTE = "Calcolo del consiglio: mediana %.1f ms, massimo %.1f ms (una volta)."
MISURA_NO_COMPUTE = ("Calcolo del consiglio: non misurato (la coppia non è nata, o è ferma, "
                     "o manca la fotografia dell'altro mondo).")
# the pair file held (.rotto on disk), not valid or not readable now (M-2)
MISURA_NO_PAIR = "Calcolo del consiglio: non misurato (il file della coppia non è disponibile)."
MISURA_VERDICT = ("Lettura del gioco a ogni controllo: sondaggio + lettura + impronta, mediana "
                  "%.1f ms, massimo %.1f ms: %s (soglia: mediana %d ms, massimo %d ms).")
MISURA_WITHIN = "entro la soglia"
MISURA_OVER = "oltre la soglia"
