"""Automatic world switch: a pure state machine. Each `tick` gets the time,
the game status, the current advice and whether the game is in the foreground,
and returns at most one key to send. It never sleeps and never touches Windows.
At any doubt it stops and sends nothing more."""
from dataclasses import dataclass

from dualml import advisor, config, menustate, monitor

FOCUS_WAIT = 2.5        # secondi senza tasti dopo aver preso il primo piano
KEY_PAUSE = 0.9         # secondi tra un tasto e il successivo
UP_PRESSES = 22         # "su" per portare il cursore sullo slot 1: 20 slot, senza giro, + 2 di margine (il primo tasto dopo l'apertura dell'elenco può andare perso)
TABS_RIGHT = 5          # da Avanzamento a Sistema
SAVE_TIMEOUT = 30.0     # dalla fine dei tasti al consiglio LOAD
EXIT_TIMEOUT = 15.0     # dalla fine dei tasti a "nessuna Master League"
LOAD_TIMEOUT = 45.0     # dalla fine dei tasti al club atteso caricato
FOCUS_TIMEOUT = 30.0     # da start(): se la fase FOCUS dura oltre (primo piano mai avuto o mai tenuto per FOCUS_WAIT), ci si ferma
POST_SAVE_WAIT = 6.0    # dall'ultimo tasto del salvataggio al primo tasto di uscita: sulla riga delle schede il gioco accetta tasti solo 3-3,5 s dopo l'Invio (misurato col gioco vero); il consiglio LOAD arriva già dopo 1,4-1,7 s
POST_EXIT_WAIT = 4.0    # dall'ultimo tasto di uscita al primo tasto di caricamento: il menu principale ignora i tasti fino a 1,6-1,9 s dopo l'Invio su Sì, ma "nessuna Master League" si vede già dopo 0,7-1,7 s
SETTLE = 10.0           # dopo il caricamento, prima di dichiarare finito

IDLE, FOCUS, SAVING, WAIT_SAVED, EXITING, WAIT_MENU, LOADING, WAIT_LOADED, SETTLING, DONE, FAILED = (
    "IDLE", "FOCUS", "SAVING", "WAIT_SAVED", "EXITING", "WAIT_MENU", "LOADING",
    "WAIT_LOADED", "SETTLING", "DONE", "FAILED")

_EPS = 1e-9
_STOP = "Passaggio automatico fermato: "
TAIL = " Controlla il gioco e continua a mano."   # also ends the window's stop texts
MSG_FOREGROUND = _STOP + "il gioco non è in primo piano."
MSG_SAVE_TIMEOUT = _STOP + "il salvataggio non è arrivato." + TAIL
MSG_EXIT_TIMEOUT = _STOP + "il gioco non è tornato al menu principale." + TAIL
MSG_LOAD_TIMEOUT = _STOP + "il caricamento non è arrivato." + TAIL
MSG_OTHER_WORLD = _STOP + "è stato caricato un altro mondo."
MSG_NOT_RESPONDING = _STOP + "il gioco non risponde."
MSG_STATE_CHANGED = _STOP + "lo stato del gioco è cambiato." + TAIL
MSG_MENU = _STOP + "il menu del gioco non è pronto." + TAIL
MSG_DONE = "Passaggio automatico completato."

_DEAD = (monitor.NO_GAME, monitor.NO_ACCESS, monitor.NO_LIST, monitor.BAD_LAYOUT)
_KEY_PHASES = (SAVING, EXITING, LOADING)
# Advice that never fits once the engine is past the save: stop at the first sight.
_BAD_ADVICE = (advisor.WRONG_SLOT, advisor.FOREIGN, advisor.BLIND, advisor.OLD_SAVE,
               advisor.UNREGISTERED)
_RUNNING = (FOCUS, SAVING, WAIT_SAVED, EXITING, WAIT_MENU, LOADING, WAIT_LOADED, SETTLING)
# Phases where the loaded world's date must stay the one seen at start: the engine
# never presses "avanti", so a new date there means keys went astray or the user plays.
_SAME_DATE = (FOCUS, SAVING, WAIT_SAVED, EXITING)


def save_keys(slot: int) -> list[str]:
    return (["right"] * TABS_RIGHT + ["enter", "enter"] + ["up"] * UP_PRESSES
            + ["down"] * (slot - 1) + ["enter", "right", "enter"])


def exit_keys() -> list[str]:
    return ["esc", "right", "enter"]


def load_keys(slot: int) -> list[str]:
    return (["enter", "down", "down", "enter"] + ["up"] * UP_PRESSES
            + ["down"] * (slot - 1) + ["enter"])


@dataclass(frozen=True)
class Tick:
    keys: tuple[str, ...] = ()   # al massimo un tasto per giro
    message: str = ""            # riga per il registro, vuota se nulla di nuovo


def _other(role: str) -> str:
    return "slave" if role == "master" else "master"


class Switcher:
    def __init__(self, cfg: config.Config):
        self._cfg = cfg
        self.phase = IDLE
        self._reset()

    def _reset(self) -> None:
        self._source = ""
        self._target = ""
        self._skip_save = False
        # a LOAD start that saves anyway: the advice is LOAD -> target before and
        # after the save, so only the window's slot event (`saved`) proves it
        self._force_save = False
        # a save-and-reload run: source and target are the loaded world, the advice
        # never decides a phase (it only stops the run when it is in _BAD_ADVICE)
        self._reload = False
        self._saved = False            # `saved` was True in some WAIT_SAVED tick of this run
        self._started = 0.0
        self._date = None              # date of the loaded world at start
        self._not_before = 0.0         # no key before this time (post-save / post-exit wait)
        self._focus_since: float | None = None
        self._trust_ready = True       # False: the window starts from an unrecognised menu
        self._require_ready = False    # True: the window starts from a ready reading
        self._menu_held = False        # FOCUS was last held back by the menu signal
        self._keys: list[str] = []
        self._next = 0
        self._last_key: float | None = None
        self._wait_since = 0.0
        self._pending_key = False      # the previous tick returned a key
        self._message = ""             # delivered by the next tick

    def _slot(self, role: str) -> int:
        return (self._cfg.master if role == "master" else self._cfg.slave).slot

    def running(self) -> bool:
        return self.phase in _RUNNING

    def can_start(self, status, advice) -> bool:
        return (status.state == monitor.LOADED
                and status.role in config.ROLES
                and self.phase in (IDLE, DONE, FAILED)
                and (advice.kind == advisor.SAVE
                     or (advice.kind == advisor.LOAD and advice.role in config.ROLES
                         and advice.role != status.role)))

    def start(self, now: float, status, advice, trust_ready: bool = True,
              force_save: bool = False, require_ready: bool = False) -> None:
        """With trust_ready=False (the window starts from an unrecognised menu)
        menu.ready=False does not hold the keys back in FOCUS; on_advance and
        clear still do. With require_ready=True (the window starts from a
        ready reading) FOCUS holds the keys back while menu.ready is not True,
        so an unknown reading holds too. With force_save=True a start from the
        LOAD advice saves first, then leaves only once `saved` was given to
        tick (ignored on a start from the SAVE advice)."""
        if not self.can_start(status, advice):
            raise ValueError("cannot start the automatic switch now")
        self._reset()
        self._trust_ready = trust_ready
        self._require_ready = require_ready
        self._source = status.role               # the world loaded now
        self._date = status.date
        self._started = now
        if advice.kind == advisor.SAVE:          # rule 1
            self._target = _other(status.role)
        elif force_save:
            self._force_save = True
            self._target = advice.role
        else:
            self._skip_save = True
            self._target = advice.role
        self.phase = FOCUS

    def can_start_reload(self, status) -> bool:
        return (status.state == monitor.LOADED
                and status.role in config.ROLES
                and self.phase in (IDLE, DONE, FAILED))

    def start_reload(self, now: float, status, require_ready: bool = True) -> None:
        """Save the loaded world, exit to the menu and load the same slot again.
        Leaves the save only once `saved` was given to tick (see tick)."""
        if not self.can_start_reload(status):
            raise ValueError("cannot start the reload run now")
        self._reset()
        self._require_ready = require_ready
        self._reload = True
        self._source = self._target = status.role
        self._date = status.date
        self._started = now
        self.phase = FOCUS

    def stop(self, reason: str = "Fermato.") -> None:
        if self.running():
            self.phase = FAILED
            self._message = reason

    def _fail(self, message: str) -> Tick:
        self.phase = FAILED
        self._message = ""
        return Tick(message=message)

    def _begin_keys(self, phase: str) -> None:
        self.phase = phase
        self._keys = {SAVING: lambda: save_keys(self._slot(self._source)),
                      EXITING: exit_keys,
                      LOADING: lambda: load_keys(self._slot(self._target))}[phase]()
        self._next = 0

    def _menu_not_ready(self, status) -> bool:
        """A field of the menu signal says no. None holds nothing back, except
        menu.ready when the run was started with require_ready."""
        m = getattr(status, "menu", menustate.UNKNOWN)
        return ((self._require_ready and m.ready is not True)
                or (self._trust_ready and m.ready is False)
                or m.on_advance is False or m.clear is False)

    def _guard(self, status, advice) -> Tick | None:
        """The world and the advice this phase expects; None if all is as expected."""
        ph = self.phase
        if ph in (FOCUS, SAVING, EXITING):
            if status.state != monitor.LOADED or status.role != self._source:
                return self._fail(MSG_STATE_CHANGED)
        elif ph == LOADING and status.state != monitor.NO_ML:
            return self._fail(MSG_STATE_CHANGED)
        if ph in _SAME_DATE and (status.date is None or status.date != self._date):
            return self._fail(MSG_STATE_CHANGED)   # a missing date counts as changed
        if self._reload:
            if advice.kind in _BAD_ADVICE:
                return self._fail(_STOP + advice.text)
            return None
        if ph in (FOCUS, SAVING) and self._force_save:
            ok = advice.kind == advisor.LOAD and advice.role == self._target
        elif ph in (FOCUS, SAVING) and not self._skip_save:
            ok = advice.kind == advisor.SAVE
        elif ph in (FOCUS, EXITING):
            ok = advice.kind == advisor.LOAD and advice.role == self._target
        elif ph in (LOADING, WAIT_MENU, WAIT_LOADED, SETTLING):
            ok = advice.kind not in _BAD_ADVICE
            if ph in (LOADING, WAIT_MENU) and advice.kind == advisor.LOAD:
                ok = ok and advice.role == self._target
        else:
            ok = True                              # WAIT_SAVED has its own rule 5
        return None if ok else self._fail(_STOP + advice.text)

    def tick(self, now: float, status, advice, in_front: bool, key_ok: bool = True,
             saved: bool = False) -> Tick:
        """One turn. `now` must come from a monotonic clock. `saved`: the window
        saw the slot event of the loaded world's save at the start date after
        the last save key (used only by a forced save or a reload run, and only
        when given in WAIT_SAVED). Order of checks: rule 9, the
        world and advice this phase expects, foreground / key_ok (rule 4),
        timing, key."""
        if not self.running():                    # rule 10
            msg, self._message = self._message, ""
            return Tick(message=msg)
        if saved and (self._force_save or self._reload) and self.phase == WAIT_SAVED:
            # only after the last save key: an earlier slot event proves nothing
            # about this save, and is not carried over
            self._saved = True                    # latched for the rest of the run
        if status.state in _DEAD:                 # rule 9
            return self._fail(MSG_NOT_RESPONDING)
        stopped = self._guard(status, advice)
        if stopped is not None:
            return stopped
        start_phase = self.phase
        if self._pending_key and not key_ok:      # rule 4: previous key not sent
            return self._fail(MSG_FOREGROUND)
        self._pending_key = False

        if self.phase == FOCUS:                   # rule 2
            if now - self._started >= FOCUS_TIMEOUT - _EPS:
                return self._fail(MSG_MENU if self._menu_held else MSG_FOREGROUND)
            if not in_front:
                self._focus_since = None
                self._menu_held = False
                return Tick()
            if self._menu_not_ready(status):      # a full FOCUS_WAIT again once it is not
                self._focus_since = None
                self._menu_held = True
                return Tick()
            if self._focus_since is None:
                self._focus_since = now
            if now - self._focus_since < FOCUS_WAIT - _EPS:
                return Tick()
            self._begin_keys(EXITING if self._skip_save else SAVING)

        elif self.phase == WAIT_SAVED and self._reload:       # rule 5, reload run
            # only the slot event proves the save, whatever the advice says
            if self._saved:
                self._begin_keys(EXITING)
            elif now - self._wait_since >= SAVE_TIMEOUT - _EPS:
                return self._fail(MSG_SAVE_TIMEOUT)
            else:
                return Tick()

        elif self.phase == WAIT_SAVED and self._force_save:   # rule 5, forced save
            # the advice was LOAD -> target before the save too: it proves
            # nothing alone, the slot event does
            load = advice.kind == advisor.LOAD and advice.role == self._target
            if load and self._saved:
                self._begin_keys(EXITING)
            elif load or advice.kind in (advisor.SAVE, advisor.WAIT_COPY):
                if now - self._wait_since >= SAVE_TIMEOUT - _EPS:
                    return self._fail(MSG_SAVE_TIMEOUT)
                return Tick()
            else:
                return self._fail(_STOP + advice.text)

        elif self.phase == WAIT_SAVED:            # rule 5
            if advice.kind == advisor.LOAD and advice.role == self._target:
                self._begin_keys(EXITING)
            elif advice.kind in (advisor.SAVE, advisor.WAIT_COPY):
                if now - self._wait_since >= SAVE_TIMEOUT - _EPS:
                    return self._fail(MSG_SAVE_TIMEOUT)
                return Tick()
            else:
                return self._fail(_STOP + advice.text)

        elif self.phase == WAIT_MENU:             # rule 6
            if status.state == monitor.NO_ML:
                self._begin_keys(LOADING)
            elif now - self._wait_since >= EXIT_TIMEOUT - _EPS:
                return self._fail(MSG_EXIT_TIMEOUT)
            else:
                return Tick()

        elif self.phase == WAIT_LOADED:           # rule 7
            if status.state == monitor.LOADED:
                if status.role != self._target:
                    return self._fail(MSG_OTHER_WORLD)
                self.phase = SETTLING
                self._wait_since = now
            elif now - self._wait_since >= LOAD_TIMEOUT - _EPS:
                return self._fail(MSG_LOAD_TIMEOUT)
            return Tick()

        elif self.phase == SETTLING:              # rule 8
            if now - self._wait_since >= SETTLE - _EPS:
                self.phase = DONE
                return Tick(message=MSG_DONE)
            return Tick()

        if self.phase in _KEY_PHASES:             # rule 3
            if self.phase != start_phase:         # entered a key phase on this tick
                stopped = self._guard(status, advice)
                if stopped is not None:
                    return stopped
            if not in_front:
                return self._fail(MSG_FOREGROUND)
            if now < self._not_before - _EPS:     # the game is not listening yet
                return Tick()
            if self._last_key is not None and now - self._last_key < KEY_PAUSE - _EPS:
                return Tick()
            key = self._keys[self._next]
            self._next += 1
            self._last_key = now
            self._pending_key = True
            self._not_before = 0.0
            if self._next == len(self._keys):
                self._wait_since = now
                if self.phase == SAVING:
                    self._not_before = now + POST_SAVE_WAIT
                elif self.phase == EXITING:
                    self._not_before = now + POST_EXIT_WAIT
                self.phase = {SAVING: WAIT_SAVED, EXITING: WAIT_MENU,
                              LOADING: WAIT_LOADED}[self.phase]
            return Tick(keys=(key,))
        return Tick()
