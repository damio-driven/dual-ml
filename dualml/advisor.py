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


@dataclasses.dataclass(frozen=True)
class Advice:
    kind: str
    text: str
    role: str = ""


def target_role(master_date: datetime.date, slave_date: datetime.date) -> str:
    return "slave" if slave_date < master_date else "master"


def _world(cfg: config.Config, role: str) -> config.World:
    return cfg.master if role == "master" else cfg.slave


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
            w, other = _world(cfg, r), _world(cfg, c.role)
            return Advice(WRONG_SLOT,
                          "ATTENZIONE: lo slot %d contiene %s, non %s. Salva subito %s "
                          "nello slot %d, poi chiudi il gioco e recupera lo slot %d."
                          % (w.slot, other.club_name, w.club_name,
                             other.club_name, other.slot, w.slot), r)

    if status is not None and status.state == monitor.LOADED:
        if status.role not in config.ROLES:
            return Advice(FOREIGN, "Il mondo caricato non è registrato: non viene seguito.")
        lr = status.role
        orr = "slave" if lr == "master" else "master"
        lw, ow = _world(cfg, lr), _world(cfg, orr)
        if status.date is None:
            return Advice(WAIT, "Lettura della data in corso…")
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
            return Advice(PLAY, "Gioca con %s." % lw.club_name, lr)
        if not saved:
            return Advice(SAVE, "Passaggio a %s: salva nello slot %d."
                          % (ow.club_name, lw.slot), lr)
        if not protected:
            return Advice(WAIT_COPY, "Attendo la copia di sicurezza…", lr)
        return Advice(LOAD, "Passaggio: torna al menu principale e carica lo slot %d (%s)."
                      % (ow.slot, ow.club_name), orr)

    for r in config.ROLES:
        if content[r] is None:
            return Advice(LEARN, "Slot %d non ancora rilevato: caricalo e salvalo "
                          "subito nello stesso slot." % _world(cfg, r).slot, r)
    t = target_role(content["master"].date, content["slave"].date)
    w = _world(cfg, t)
    return Advice(LOAD, "Carica lo slot %d (%s)." % (w.slot, w.club_name), t)
