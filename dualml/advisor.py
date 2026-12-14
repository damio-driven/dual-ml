"""What to tell the user: play, save, wait for the backup, load the other
slot, or a warning. Pure function of the configuration and what is known."""
import dataclasses
import datetime

from dualml import config, monitor, synctext, worldstate

UNREGISTERED = "registra"     # manca la registrazione di un mondo
WRONG_SLOT = "slot_sbagliato"
FOREIGN = "estraneo"          # caricato un mondo non registrato
WAIT = "attesa"               # dato non ancora leggibile
PLAY = "gioca"
SAVE = "salva"
WAIT_COPY = "attendi_copia"
LOAD = "carica"
LEARN = "rileva"              # slot dal contenuto sconosciuto
BLIND = "cieco"               # stato del gioco non leggibile
OLD_SAVE = "vecchio"          # caricato un salvataggio più vecchio dello slot
SYNC = "sincronizza"          # coppia nata: serve un passo di sincronizzazione
BLOCKED = "fermo"             # coppia nata: giro fermo
WAIT_COPY_PHRASE = "Non salvare ancora: attendi la copia di sicurezza."


@dataclasses.dataclass(frozen=True)
class Advice:
    kind: str
    text: str
    role: str = ""
    recover: bool = False   # WRONG_SLOT only: recovering the slot loses nothing


@dataclasses.dataclass(frozen=True)
class SyncView:
    """What a born pair says now (built by `appsync.SyncController.view`).

    `world`: the world to be in; `text`: the Italian reason; `step_needed`: the
    loaded world needs a sync step before it is played; `blocked`: the Italian
    text of a stop (not empty: the loop is stopped); `warning`: the Italian line
    of the turn rule's warning (`giro.Move.warning`, Task 14: a buy option due),
    shown under the advice whatever it is, "" for none; `press_asked`: the reason asks
    for the press itself (`synctext.PRESS_REASONS`), so a step to write shows it whole."""
    world: str = ""
    text: str = ""
    step_needed: bool = False
    blocked: str = ""
    warning: str = ""
    press_asked: bool = False


def target_role(master_date: datetime.date, slave_date: datetime.date) -> str:
    return "slave" if slave_date < master_date else "master"


def _world(cfg: config.Config, role: str) -> config.World:
    return cfg.master if role == "master" else cfg.slave


def _club(w: config.World) -> str:
    return w.club_name or "slot %d" % w.slot


def _passaggio(w: config.World) -> str:
    """«Passaggio a X» - «ad» only before a name that starts with «a»/«A» (text 157 A)."""
    name = _club(w)
    return "Passaggio %s %s" % ("ad" if name[:1] in ("a", "A") else "a", name)


def _paren(w: config.World) -> str:
    return " (%s)" % w.club_name if w.club_name else ""


def _wrong_slot(cfg, state, current, r, x, status, protected) -> tuple[str, bool]:
    """Text and `recover` flag for slot r holding the content of world x."""
    w, other = _world(cfg, r), _world(cfg, x)
    head = "ATTENZIONE: lo slot %d contiene %s, non %s. " % (w.slot, _club(other), _club(w))
    loaded = (status is not None and status.state == monitor.LOADED
              and status.role in (r, x))
    live = status.date if loaded else None
    own_x = worldstate.content_of(state, current.get(x))
    stray = worldstate.content_of(state, current.get(r))
    if own_x is not None and own_x.role == r:
        return ("ATTENZIONE: gli slot %d e %d sono scambiati (%s nello slot %d, %s nello slot %d). "
                "Non salvare su questi due slot e non recuperare. Usa un terzo slot libero del "
                "gioco: carica lo slot %d e salvalo nel terzo slot; carica lo slot %d e salvalo "
                "nello slot %d; carica il terzo slot e salvalo nello slot %d."
                % (w.slot, other.slot, _club(other), w.slot, _club(w), other.slot,
                   w.slot, other.slot, w.slot, other.slot)), False
    recover = own_x is not None and own_x.role == x and own_x.date >= stray.date
    # recovering restores R's last good file: never bring back an older save of R.
    # Only the saves of R recorded after that file count: earlier ones were left behind on purpose.
    lg = worldstate.last_good_of(state, r)
    pos = next((i for i, (sha, _) in enumerate(state.known) if sha == lg), None) if lg else None
    good_r = state.known[pos][1] if pos is not None else None
    later = state.known[pos + 1:] if pos is not None else state.known
    dates_r = [c.date for _, c in later if c.role == r]
    newest_r = max(dates_r) if dates_r else None
    stale = newest_r is not None and (good_r is None or good_r.date < newest_r)
    recover_ok = recover and not stale
    save_x = (loaded and status.role == x and live is not None and live >= stray.date
              and (own_x is None or own_x.date < live))
    if loaded and not protected:
        return head + WAIT_COPY_PHRASE, recover_ok
    if stale and (recover or save_x):
        if recover and loaded and status.role == r and live is not None and live >= newest_r:
            return head + "Salva subito %s nello slot %d: lo rimette a posto." % (_club(w), w.slot), False
        lead = "Salva subito %s nello slot %d. " % (_club(other), other.slot) if save_x else ""
        tail = ("Il salvataggio più recente di %s (%s) non è nello slot %d: se lo hai in un altro "
                "slot del gioco, caricalo e salvalo nello slot %d. Non recuperare lo slot %d"
                % (_club(w), newest_r.strftime("%d/%m/%Y"), w.slot, w.slot, w.slot))
        if good_r is not None:
            tail += ": tornerebbe al %s" % good_r.date.strftime("%d/%m/%Y")
        return head + lead + tail + ".", False
    if recover:
        if loaded and status.role == x and live is not None and own_x.date < live:
            return head + ("Salva subito %s nello slot %d, poi chiudi il gioco e recupera lo slot %d."
                           % (_club(other), other.slot, w.slot)), True
        if loaded and status.role == r and live is not None:
            good = worldstate.content_of(state, worldstate.last_good_of(state, r))
            if good is None or live >= good.date:
                return head + "Salva subito %s nello slot %d: lo rimette a posto." % (_club(w), w.slot), True
        if status is not None and status.state == monitor.NO_GAME:
            return head + "Recupera lo slot %d." % w.slot, True
        return head + "Non salvare nello slot %d. Chiudi il gioco e recupera lo slot %d." % (w.slot, w.slot), True
    if (loaded and status.role == x and live is not None and live >= stray.date
            and (own_x is None or own_x.date < live)):
        return head + ("Salva subito %s nello slot %d, poi chiudi il gioco e recupera lo slot %d."
                       % (_club(other), other.slot, w.slot)), False
    return head + ("Lo slot %d contiene il salvataggio più recente di %s. Prima mettilo al sicuro: "
                   "carica lo slot %d e salva %s nello slot %d. Poi chiudi il gioco e recupera "
                   "lo slot %d." % (w.slot, _club(other), w.slot, _club(other), other.slot, w.slot)), False


def _advise_view(cfg: config.Config, sync: SyncView, lr: str, saved: bool,
                 protected: bool) -> Advice:
    """A world of the pair is loaded and readable: the view decides the target."""
    if sync.blocked:
        return Advice(BLOCKED, sync.blocked)
    t = sync.world
    if t == lr:
        if sync.step_needed:
            # stage 24 D-c: a reason that asks for the press itself (161, 167, 169, the deals')
            # says why, as `stato` does; any other reason gives way to the generic sentence
            text = sync.text if sync.press_asked else synctext.SYNC_NEEDED
            if synctext.SACKING_ADVICE_26_06 in sync.text and synctext.SACKING_ADVICE_26_06 not in text:
                text += " " + synctext.SACKING_ADVICE_26_06     # T12 re-check minor 2: not lost
            return Advice(SYNC, text, lr)
        return Advice(PLAY, sync.text, lr)
    lw, tw = _world(cfg, lr), _world(cfg, t)
    tail = " " + sync.text
    if not saved:
        return Advice(SAVE, "%s: salva nello slot %d." % (_passaggio(tw), lw.slot) + tail, lr)
    if not protected:
        return Advice(WAIT_COPY, "Attendo la copia di sicurezza…" + tail, lr)
    return Advice(LOAD, "Passaggio: torna al menu principale e carica lo slot %d%s."
                  % (tw.slot, _paren(tw)) + tail, t)


def advise(cfg: config.Config, state: worldstate.State,
           current: dict[str, str | None], status: monitor.Status | None,
           protected: bool, sync: SyncView | None = None) -> Advice:
    """The advice. `sync` is the view of a born pair (None: not born): after the
    registration, wrong-slot, foreign, wait and older-save answers, its stop wins
    and its world replaces the date rule."""
    missing = [r for r in config.ROLES if _world(cfg, r).club_token is None]
    if len(missing) == 1:
        r = missing[0]
        return Advice(UNREGISTERED, "Registra la %s: carica lo slot %d e premi «Registra come %s»."
                      % (r, _world(cfg, r).slot, r))
    if missing:
        return Advice(UNREGISTERED, "Registra entrambi i mondi: carica ogni "
                      "slot e premi il pulsante di registrazione.")
    content = {r: worldstate.content_of(state, current.get(r)) for r in config.ROLES}

    for r in config.ROLES:
        c = content[r]
        if c is not None and c.role != r:
            text, recover = _wrong_slot(cfg, state, current, r, c.role, status, protected)
            return Advice(WRONG_SLOT, text, r, recover)

    if status is not None and status.state == monitor.LOADED:
        if status.role not in config.ROLES:
            return Advice(FOREIGN, "Il mondo caricato non è registrato: non viene seguito.")
        lr = status.role
        orr = "slave" if lr == "master" else "master"
        lw, ow = _world(cfg, lr), _world(cfg, orr)
        if status.date is None:
            return Advice(WAIT, "Lettura della data in corso…")
        own = content[lr]
        if own is not None and own.role == lr and own.date > status.date:
            return Advice(OLD_SAVE,
                          "Il mondo caricato (%s, %s) è più indietro del salvataggio nello "
                          "slot %d (%s). Se hai caricato un salvataggio vecchio, torna al "
                          "menu principale e carica lo slot %d; non salvare nello slot %d."
                          % (_club(lw), status.date.strftime("%d/%m/%Y"), lw.slot,
                             own.date.strftime("%d/%m/%Y"), lw.slot, lw.slot), lr)
        saved = content[lr] == worldstate.Content(lr, status.date)
        if sync is not None:
            return _advise_view(cfg, sync, lr, saved, protected)
        if content[orr] is None:
            if not saved:
                return Advice(SAVE, "Salva nello slot %d." % lw.slot, lr)
            if not protected:
                return Advice(WAIT_COPY, "Attendo la copia di sicurezza…", lr)
            return Advice(LEARN, "Slot %d non ancora rilevato: torna al menu principale, "
                          "carica lo slot %d e salvalo subito nello stesso slot."
                          % (ow.slot, ow.slot), orr)
        dates = {lr: status.date, orr: content[orr].date}
        t = target_role(dates["master"], dates["slave"])
        if t == lr:
            return Advice(PLAY, "Gioca con %s." % _club(lw), lr)
        if not saved:
            return Advice(SAVE, "%s: salva nello slot %d."
                          % (_passaggio(ow), lw.slot), lr)
        if not protected:
            return Advice(WAIT_COPY, "Attendo la copia di sicurezza…", lr)
        return Advice(LOAD, "Passaggio: torna al menu principale e carica lo slot %d%s."
                      % (ow.slot, _paren(ow)), orr)

    if sync is not None and sync.blocked:
        return Advice(BLOCKED, sync.blocked)
    if status is None or status.state not in (monitor.NO_GAME, monitor.NO_ML):
        return Advice(BLIND, "Stato del gioco non leggibile: nessun consiglio finché "
                      "non torna leggibile.")
    if sync is not None:
        w = _world(cfg, sync.world)
        return Advice(LOAD, "Carica lo slot %d%s." % (w.slot, _paren(w)) + " " + sync.text,
                      sync.world)
    for r in config.ROLES:
        if content[r] is None:
            return Advice(LEARN, "Slot %d non ancora rilevato: caricalo e salvalo "
                          "subito nello stesso slot." % _world(cfg, r).slot, r)
    t = target_role(content["master"].date, content["slave"].date)
    w = _world(cfg, t)
    return Advice(LOAD, "Carica lo slot %d%s." % (w.slot, _paren(w)), t)
