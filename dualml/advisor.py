"""What to tell the user: play, save, wait for the backup, load the other
slot, or a warning. Pure function of the configuration and what is known."""
import dataclasses
import datetime

from dualml import config, monitor, worldstate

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


@dataclasses.dataclass(frozen=True)
class Advice:
    kind: str
    text: str
    role: str = ""


def target_role(master_date: datetime.date, slave_date: datetime.date) -> str:
    return "slave" if slave_date < master_date else "master"


def _world(cfg: config.Config, role: str) -> config.World:
    return cfg.master if role == "master" else cfg.slave


def _club(w: config.World) -> str:
    return w.club_name or "slot %d" % w.slot


def _paren(w: config.World) -> str:
    return " (%s)" % w.club_name if w.club_name else ""


def _wrong_slot_text(cfg, state, current, r, x, status, protected) -> str:
    w, other = _world(cfg, r), _world(cfg, x)
    head = "ATTENZIONE: lo slot %d contiene %s, non %s. " % (w.slot, _club(other), _club(w))
    loaded = (status is not None and status.state == monitor.LOADED
              and status.role in (r, x))
    if loaded and not protected:
        return head + "Non salvare ancora: attendi la copia di sicurezza."
    live = status.date if loaded else None
    own_x = worldstate.content_of(state, current.get(x))
    if loaded and status.role == x and live is not None:
        if own_x is None or (own_x.role == x and own_x.date < live):
            return head + ("Salva subito %s nello slot %d, poi chiudi il gioco e recupera lo slot %d."
                           % (_club(other), other.slot, w.slot))
    if loaded and status.role == r and live is not None:
        good = worldstate.content_of(state, worldstate.last_good_of(state, r))
        stray = worldstate.content_of(state, current.get(r))
        redundant = (own_x is not None and own_x.role == x and stray is not None
                     and own_x.date >= stray.date)
        if (good is None or live >= good.date) and redundant:
            return head + "Salva subito %s nello slot %d: lo rimette a posto." % (_club(w), w.slot)
    if status is not None and status.state == monitor.NO_GAME:
        return head + "Recupera lo slot %d." % w.slot
    return head + "Non salvare nello slot %d. Chiudi il gioco e recupera lo slot %d." % (w.slot, w.slot)


def advise(cfg: config.Config, state: worldstate.State,
           current: dict[str, str | None], status: monitor.Status | None,
           protected: bool) -> Advice:
    if cfg.master.club_token is None or cfg.slave.club_token is None:
        return Advice(UNREGISTERED, "Registra entrambi i mondi: carica ogni "
                      "slot e premi il pulsante di registrazione.")
    content = {r: worldstate.content_of(state, current.get(r)) for r in config.ROLES}

    for r in config.ROLES:
        c = content[r]
        if c is not None and c.role != r:
            return Advice(WRONG_SLOT, _wrong_slot_text(cfg, state, current, r, c.role, status, protected), r)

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
            return Advice(SAVE, "Passaggio a %s: salva nello slot %d."
                          % (_club(ow), lw.slot), lr)
        if not protected:
            return Advice(WAIT_COPY, "Attendo la copia di sicurezza…", lr)
        return Advice(LOAD, "Passaggio: torna al menu principale e carica lo slot %d%s."
                      % (ow.slot, _paren(ow)), orr)

    if status is None or status.state not in (monitor.NO_GAME, monitor.NO_ML):
        return Advice(BLIND, "Stato del gioco non leggibile: nessun consiglio finché "
                      "non torna leggibile.")
    for r in config.ROLES:
        if content[r] is None:
            return Advice(LEARN, "Slot %d non ancora rilevato: caricalo e salvalo "
                          "subito nello stesso slot." % _world(cfg, r).slot, r)
    t = target_role(content["master"].date, content["slave"].date)
    w = _world(cfg, t)
    return Advice(LOAD, "Carica lo slot %d%s." % (w.slot, _paren(w)), t)
