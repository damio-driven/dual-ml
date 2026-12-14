"""Command line: one sync step on the loaded world, through the window's write gate.

    python -m dualml.syncstep stato [--prova-stagione]
    python -m dualml.syncstep esegui [--si] [--prova-passi-6-7] [--prova-partita-simulata]
                                     [--prova-mercato] [--prova-stagione]
    python -m dualml.syncstep verifica
    python -m dualml.syncstep fotografa
    python -m dualml.syncstep nascita [--si] [--coppia-di-prova [--conferma-slot N]]
    python -m dualml.syncstep tabelle [--si] --prova-tabelle

The instrument of the real-game acceptance checks, as safe as the window: the
game's memory is reached only through `syncwrite.write_block` (predump and
backup version first, live block and menu checked twice, read back) and, for
the outside region, `syncwrite.write_region` (the same order); every
refusal writes nothing and exits 1. A young `auto.lock` (the window is running
an automatic switch) refuses every command that writes, as in `restoredump`.

`stato`     the two worlds, the turn rule's move and the step of the loaded world.
`esegui`    the step of the loaded world (the other world = its photograph in
            `snapshots\\`, which must belong to its slot file as it is now); asks
            need the typed answer "sì", then the typed word "sincronizza" (or
            `--si`); the written block and a `pair.Pending` are stored before the
            first byte is written.
`verifica`  after save + reload: `steps.pending_state` on the pending write (verified
            only when the slot file changed since the write was recorded); for a
            write of the birth, the slave's binds the pair to the two clubs, the
            master's runs the check of the born pair. A slave write of "loop_slave"
            or "birth_slave" verified becomes the base (the world the slave last
            received, against which the master AI's moves are told).
`fotografa` the loaded block saved as its world's photograph (with the outside
            region's, as at every photograph: without a region, the line saying so).
`nascita`   the birth of a pair of day-zero careers, the slave first, then the
            master (each photographed after a load and a save); the same
            confirmation, write, pending and `verifica` as `esegui`. With
            `--coppia-di-prova` on an empty pair the pair is born a test pair
            (`pair.mark_prova`, ruling R91): DualML's folder said, the warning, and
            the master's slot number asked (or `--conferma-slot N`; `--si` never
            skips it) before the first save. Only a test pair whose mark fits takes
            a test flag (`--prova-affari`, `--prova-passi-6-7`, `--prova-tabelle`,
            `--prova-partita-simulata`, `--prova-mercato`: `_GATED`, `_gate_ok`). F-3 [Q2-A]: `esegui
            --prova-partita-simulata` runs the slave's accept path of a match the master's
            game simulated after a clash (`steps.slave_step`'s `accept_clash_leg`) with
            `proven.CLASH_LEG_ACCEPT` off (the game check of F-3 design sec 2.8.5). R167:
            `esegui --prova-mercato` runs the master's carry of club B's market with
            `proven.B_MARKET` off (`steps.master_step`'s `accept_b_market`; session M7).
            T14, Task 18: with `--prova-stagione` (on a test pair, `_GATED`) `stato` and `esegui`
            run the turn rule with `proven.SEASON_CHANGE` as if on (`next_move(season_change=True)`)
            and the season step as the window would build it (`steps.season_carry_step` with the
            master loaded, `steps.season_step` with the slave loaded, `steps.season_master_step`
            for the master leg); the master's step undoes the AI's moves after the change
            (`accept_season`). Without the flag a season state is refused: the turn rule's own stop
            and `synctext.NOT_PROVEN_SEASON`. `verifica` of a verified season write makes it the
            base (`Pair.base_after_change` when both legs are verified) and checks the master leg's
            league after its reload (`steps.league_check`).
`tabelle`   the master's tables copied into the slave right after `esegui`
            wrote its transplant, before the save and reload (acceptance check
            T-1): the copy rule on the master's region photograph and the live
            region, through `syncwrite.write_region` (the whole region saved to
            `sync\tabelle_prima.bin.z` and a backup version first); the written
            region joins the transplant's pending, and `verifica` then checks
            the copied blocks too. While `proven.TABLE_COPY` is off (it is on since 13/12/2026) it runs
            only with `--prova-tabelle`.

`run` is the testable core; `env` (an `Env`) holds everything it touches:
`cfg` (config.Config), `game` (the `game` of `syncwrite.write_block`), `snaps`
(snapshots.SnapshotStore), `predumps` (predump.PreDumpStore), `backups`
(backups.BackupStore), `pair_path` (coppia.json), `written` (pair.WrittenStore;
the base, the world the slave last received, is kept next to it: `pair.base_store`),
`poll` (monitor.Monitor.poll: `MonitorGame` sees the block of the last poll,
so the monitor is polled before the step is built and again before the write),
`region` (monitor.Monitor.read_region: the outside region, found afresh, for
the photographs and the check of `verifica`; `tabelle` reads and writes the
region through `game`, as the write gate does) and `acquire` / `release`
(instance.acquire / instance.release: DualML's single-instance mutex, the one the
window holds). The window keeps the pair in memory and writes coppia.json too, so
there is one writer at a time: a command takes the mutex for as long as it runs
(and refuses when it cannot), except the read-only commands (`_READ_ONLY`), which
read the pair through `pair.peek` (it never renames a file); the window started
while a command runs finds the mutex taken and does not open.

A pair file held (coppia.json.rotto on disk) or not readable now is told first by
every command (`synctext.PAIR_BROKEN` / `synctext.PAIR_UNREADABLE`); the commands
that hold the mutex then refuse, `stato` and `misura` show what they can without
a pair. A file that cannot be read now is never set aside.
"""
import dataclasses
import datetime
import hashlib
import os
import statistics
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

from . import (appsync, backups, blockmap, config, fileio, instance, monitor, pair, predump,
               restoredump, snapshots, synctext)
from . import syncwrite
from .sync import (SyncError, birthcheck, bmatches, clubs, gate, giro, layout as L, matches, overlay, proven,
                   steps, transplant, verify)

APP_DIR = restoredump.APP_DIR
LOCK_PATH = restoredump.LOCK_PATH
CFG_PATH = os.path.join(APP_DIR, "dualml.json")
PAIR_PATH = os.path.join(APP_DIR, "coppia.json")

# Italian lines of this command line only (the sync's own texts live in synctext).
USAGE = ("Uso: python -m dualml.syncstep stato [--prova-stagione] | esegui [--si] [--prova-passi-6-7] "
         "[--prova-stagione] [--prova-affari [--conferma-slot N]] "
         "| verifica | fotografa | nascita [--si] [--coppia-di-prova [--conferma-slot N]] "
         "| tabelle [--si] [--prova-tabelle] | misura [--volte N] "
         "| affare cessione GIOCATORE --costo N --ingaggio N --anni N [--si] [--prova-affari "
         "[--conferma-slot N]] "
         "| affare scambio GIOCATORE_A GIOCATORE_B --costo N --ingaggio N --anni N --ingaggio-altro N "
         "--anni-altro N [--si] [--prova-affari [--conferma-slot N]] "
         "| affare prestito GIOCATORE --costo N --mesi 6|12 [--riscatto N --ingaggio-riscatto N "
         "--anni-riscatto N] [--si] [--prova-affari [--conferma-slot N]] "
         "| affare annulla NUMERO [--si] | affare dimentica [--si] | riscatto NUMERO [--si] [--prova-affari "
         "[--conferma-slot N]]\n"
         "Clausole (ancora spente): --rescissione N --bonus-presenze N --bonus-vittoria N --zero-gol N "
         "--solidarieta N")
# `stato`'s list of the deals (N40)
DEALS_HEADER = "Affari:"
DEAL_ITEM = "  n. %s %s, %s: %s"
# after a market row's Registro line (N33), what acceptance check D-7 (a) needs (N40)
MARKET_DETAIL = "Dettaglio tecnico: riga %d, slot %d, id %d."
# R74 (7): `--prova-affari` asks for the master's slot number, also with `--si` (typed at the
# question, or `--conferma-slot N` for a scripted acceptance run); % (master slot, A, slave
# slot, B)
PROVA_AFFARI_RECORD = ("PROVA DI ACCETTAZIONE (--prova-affari): l'affare si registra anche se la sua "
                       "funzione è ancora spenta nella finestra, e «esegui --prova-affari» lo scriverà. "
                       "Solo su copie di prova, mai sulla carriera vera: qui la master è lo slot %d (%s), "
                       "la slave lo slot %d (%s).")
PROVA_AFFARI_WRITE = ("PROVA DI ACCETTAZIONE (--prova-affari): l'affare si scrive nella master anche se "
                      "la sua funzione è ancora spenta nella finestra. Solo su copie di prova, mai sulla "
                      "carriera vera: qui la master è lo slot %d (%s), la slave lo slot %d (%s).")
PROVA_SLOT_PROMPT = "Per continuare scrivi il numero dello slot della master: "
PROVA_SLOT_WRONG = ("Il numero non è lo slot della master registrata (slot %d): nessuna registrazione e "
                    "nessuna scrittura.")
NASCITA_SLAVE_FIRST = ("La coppia nasce prima nella slave: carica lo slot %d, poi: "
                       "python -m dualml.syncstep nascita")
NASCITA_MASTER = ("La slave è nata: ora carica la master (slot %d), poi: "
                  "python -m dualml.syncstep nascita")
NO_WORLD = "Nessun mondo della coppia caricato (%s): carica la master o la slave e fermati sul menu."
UNREGISTERED = "club non registrato"
NOT_BORN = "La coppia non è nata: nessun passaggio."
PENDING_FIRST = ("C'è una scrittura nella %s ancora da verificare: prima "
                 "python -m dualml.syncstep verifica")
READ_FAILED = "Il gioco non si legge (%s): non scrivo nulla."
IN_GAME = "Nel gioco: %s, %s al %s."
PHOTO_LINE = "Fotografia della %s: %s al %s."
MOVE_LINE = "Turno: %s. %s"
MOVE_BLOCKED = "Turno: fermo. %s"
STEP_LINE = "Passo della %s: %s, %d intervalli, %d byte."
STEP_NOTHING = "Passo della %s: %s, niente da scrivere."
FINDING_LINE = "  %s (%s): %s"
KINDS = {gate.NOTE: "nota", gate.ASK: "domanda", gate.STOP: "stop"}
ASK_PROMPT = "Rispondi sì per continuare: "
YES_ANSWER = "sì"
CONFIRM_WORD = "sincronizza"
PROMPT = "Scrivi sincronizza per scrivere nel gioco: "
NOTHING = "Niente da scrivere: per questo passo i due mondi sono già allineati."
SAVE_NOW = ("Ora salva nello slot %d, torna al menu principale, ricarica lo slot, poi: "
            "python -m dualml.syncstep verifica")
FILE_FAILED = "Non riesco a scrivere i file di DualML (%s)."
NO_PENDING = "Nessuna scrittura da verificare."
WRONG_WORLD = "La scrittura da verificare è nella %s: carica lo slot %d."
NOT_RELOADED = ("Il mondo scritto non è ancora stato salvato e ricaricato: salva nello slot %d, "
                "torna al menu principale, ricarica lo slot, poi: python -m dualml.syncstep verifica")
ZERO_DIFF = "0 differenze impreviste."
DIFF_LINE = "Differenza imprevista: %s (0x%07X-0x%07X, %d byte)"
SLOT_UNREADABLE = "Il file dello slot %d non si legge."
PHOTO_DONE = "Fotografia della %s salvata: %s al %s."
PROVA = ("PROVA DI ACCETTAZIONE (--prova-passi-6-7): i risultati di %s tenuti dalla slave non "
         "fermano la scrittura. Solo su copie di prova, mai sulla carriera vera.")
PROVA_SLAVE_ONLY = "--prova-passi-6-7 vale solo con la slave caricata."
# a finding `--prova-passi-6-7` lets through (% the match numbers): a note, not a stop text
PROVA_KEPT = "partite n. %s: resta il risultato della slave (prova di accettazione)."
# after WRITE_LOST: the command line never writes again by itself (% the command)
RUN_AGAIN = "Per rifare la scrittura: python -m dualml.syncstep %s"
START_FAILED = "Impossibile avviare: %s"
# ruling F2: one writer of coppia.json at a time (the mutex taken by the window or by
# another command)
WINDOW_OPEN = ("DualML è già in uso (la finestra aperta o un altro comando syncstep): chiudi la "
               "finestra o aspetta che il comando finisca. Con la finestra aperta funzionano solo "
               "«stato» e «misura».")
# `tabelle` (acceptance check T-1)
PROVA_TABELLE = ("PROVA DI ACCETTAZIONE (--prova-tabelle): la copia delle classifiche è ancora "
                 "spenta nella finestra. Solo su copie di prova, mai sulla carriera vera.")
TABLES_NOT_NOW = ("Le classifiche si copiano subito dopo il trapianto nella slave, prima di salvare: "
                  "python -m dualml.syncstep esegui con la slave caricata, poi "
                  "python -m dualml.syncstep tabelle.")
TABLES_LINE = "Classifiche della master: %d da copiare, %d senza posto nella slave."

YES_FLAG = "--si"
PROVA_FLAG = "--prova-passi-6-7"
PROVA_TABELLE_FLAG = "--prova-tabelle"
PROVA_AFFARI_FLAG = "--prova-affari"
# F-3 [Q2-A] (R96, design sec 2.8.5): the acceptance-only accept path of a match the master's game
# simulated after a clash, with `proven.CLASH_LEG_ACCEPT` off; on a test pair only (`_GATED`)
PROVA_PARTITA_FLAG = "--prova-partita-simulata"
# R167 (M6 review D3): the acceptance-only carry of club B's market with `proven.B_MARKET` off;
# on a test pair only (`_GATED`)
PROVA_MERCATO_FLAG = "--prova-mercato"
# T14, Task 18 (check S-2): the acceptance-only season change with `proven.SEASON_CHANGE` off; on a
# test pair only (`_GATED`)
PROVA_STAGIONE_FLAG = "--prova-stagione"
TEST_BIRTH_FLAG = "--coppia-di-prova"     # ruling R91: `nascita` of a test pair
# R74 (7): the master's slot, only with --prova-affari (`esegui`, `affare`, `riscatto`) or with
# --coppia-di-prova (`nascita`)
SLOT_OPTION = "--conferma-slot"
_COMMANDS = {"stato": (PROVA_STAGIONE_FLAG,),
             "esegui": (YES_FLAG, PROVA_FLAG, PROVA_AFFARI_FLAG, PROVA_PARTITA_FLAG, PROVA_MERCATO_FLAG,
                        PROVA_STAGIONE_FLAG),
             "verifica": (),
             "fotografa": (), "nascita": (YES_FLAG, TEST_BIRTH_FLAG),
             "tabelle": (YES_FLAG, PROVA_TABELLE_FLAG), "misura": ()}
# the command that takes `--conferma-slot N`, and the flag it needs
_SLOT_NEEDS = {"esegui": PROVA_AFFARI_FLAG, "nascita": TEST_BIRTH_FLAG}
# ruling R91: the test flags that run only on a test pair whose mark fits (`_gate_ok`). T2 (R137
# (4)): PROVA_FLAG and PROVA_TABELLE_FLAG too - `_esegui` and `_tabelle` call the gate; F-3:
# PROVA_PARTITA_FLAG (`_esegui`); R167: PROVA_MERCATO_FLAG (`_esegui`)
_GATED = frozenset({PROVA_AFFARI_FLAG, PROVA_FLAG, PROVA_TABELLE_FLAG, PROVA_PARTITA_FLAG,
                    PROVA_MERCATO_FLAG, PROVA_STAGIONE_FLAG})
# T14: the flag of `_GATED` that a read-only command (`stato`) may take: it only changes which move and
# step are shown, nothing is ever written
_READ_ONLY_FLAGS = frozenset({PROVA_STAGIONE_FLAG})
VOLTE_FLAG = "--volte"
MISURA_DEFAULT = 20

# `affare` / `riscatto` (Task 14-2): the sub-commands, their positional arguments (plain
# digits: player ids, a deal number), their valued options (an integer each) and flags.
# `_parse` carries a sub-command as "@sub=<name>", a positional as "@<i>=<value>" and a
# valued option as "<option>=<value>"
_TERM_OPTIONS = {"--rescissione": "release_fee", "--bonus-presenze": "bonus_appearance",
                 "--bonus-vittoria": "bonus_win", "--zero-gol": "bonus_clean_sheet",
                 "--solidarieta": "solidarity"}
_DEAL_FLAGS = (YES_FLAG, PROVA_AFFARI_FLAG)
_AFFARE = {
    "cessione": (1, ("--costo", "--ingaggio", "--anni", SLOT_OPTION) + tuple(_TERM_OPTIONS), _DEAL_FLAGS),
    "scambio": (2, ("--costo", "--ingaggio", "--anni", "--ingaggio-altro", "--anni-altro", SLOT_OPTION)
                + tuple(_TERM_OPTIONS), _DEAL_FLAGS),
    "prestito": (1, ("--costo", "--mesi", "--riscatto", "--ingaggio-riscatto", "--anni-riscatto", SLOT_OPTION)
                 + tuple(_TERM_OPTIONS), _DEAL_FLAGS),
    "annulla": (1, (), (YES_FLAG,)),
    "dimentica": (0, (), (YES_FLAG,)),        # Part 14-4: «Dimentica gli affari»
}
_RISCATTO = (1, (SLOT_OPTION,), _DEAL_FLAGS)
_SIGNED = ("scambio", "--costo")          # the one option whose value may be negative

# Italian names of the block's regions for the `verifica` listing; the first match wins
# (the pointer, the date unit, the day calendar and the agenda lie inside the tail).
# The fourth item gives the record number: a stride, or a function of the offset (a
# player record is the bytes its player owns, record boundary of stage 11: the last
# 0x2D bytes of stride n are player n+1's; None = the tail of the last stride).
_REGIONS = (
    (L.POINTER[0], L.POINTER[1], "puntatore", None),
    (L.DATE_UNIT[0], L.DATE_UNIT[1], "data", None),
    (L.DAYCAL_OFF, L.DAYCAL_OFF + L.DAYCAL_COUNT * L.DAYCAL_ENTRY, "calendario giornaliero", None),
    (L.AGENDA_OFF, L.AGENDA_OFF + L.AGENDA_COUNT * L.AGENDA_ENTRY, "agenda", None),
    (L.TAIL[0], L.TAIL[1], "coda", None),
    (L.FORMATION[0], L.FORMATION[1], "formazione", None),
    (L.PLAYERS_OFF, L.player_off(L.PLAYER_COUNT), "record giocatore n. %d", L.player_owner),
    (L.CLUBS_OFF, L.CLUBS_OFF + L.CLUB_COUNT * L.CLUB_STRIDE, "record club n. %d", L.CLUB_STRIDE),
    (L.SHEET_OFF, L.SHEET_OFF + L.CLUB_COUNT * L.SHEET_STRIDE, "distinta n. %d", L.SHEET_STRIDE),
    (L.ORDER_SCAN[0], L.ORDER_SCAN[1], "liste dei campionati", None),
    (L.MATCHDAY_OFF, L.MATCHDAY_END, "giornate", None),
    (L.DETAIL_OFF, L.detail_off(L.DETAIL_SCAN_COUNT), "record partita n. %d", L.DETAIL_STRIDE),
)
REGION_OTHER = "altro"
# the last 0x2D bytes of the last player stride: no player's (stage 11)
REGION_NO_PLAYER = "fine dei record giocatore (di nessun giocatore)"

# The stops `--prova-passi-6-7` may let through, and the check it runs again.
# (the first three become notes; on a jump the slave's result the master lacks is
# `result_not_in_master`, not `result_not_returned`)
_PROVA_CODES = ("result_not_returned", "master_played_b", "result_not_in_master", "outside_overlay")


@dataclass
class Env:
    """Everything `run` touches (tests pass fakes); see the module doc."""
    cfg: config.Config
    game: object
    snaps: object
    predumps: object
    backups: object
    pair_path: str
    written: object
    poll: Callable[[], monitor.Status]
    region: Callable[[], tuple[int, bytes] | None]
    acquire: Callable[[], object | None]      # the mutex handle; None when someone else holds it
    release: Callable[[object], None]
    perf: Callable[[], float] = time.perf_counter    # `misura`'s clock; tests pass a fake


# -- small helpers -------------------------------------------------------------------

def _digits(text: str, signed: bool = False) -> bool:
    body = text[1:] if signed and text.startswith("-") else text
    return body.isascii() and body.isdigit()


def _parse_deal(command: str, args: list[str]) -> tuple[str, frozenset[str]] | None:
    """`affare <sub> …` / `riscatto <n> …`: positionals (plain digits), valued options (an
    integer, a leading minus only for `--costo` of `scambio`), flags; each option at most
    once; None for anything else."""
    if command == "affare":
        if not args or args[0] not in _AFFARE:
            return None
        sub, args = args[0], args[1:]
        positional, valued, flags = _AFFARE[sub]
        out = {"@sub=" + sub}
    else:
        sub, (positional, valued, flags), out = "", _RISCATTO, set()
    seen, given = set(), 0
    i = 0
    while i < len(args):
        a = args[i]
        if a in seen:
            return None
        if a in flags:
            seen.add(a)
            out.add(a)
        elif a in valued:
            if i + 1 >= len(args) or not _digits(args[i + 1], (sub, a) == _SIGNED):
                return None
            seen.add(a)
            out.add("%s=%d" % (a, int(args[i + 1])))
            i += 1
        elif not a.startswith("-") and _digits(a) and given < positional:
            out.add("@%d=%d" % (given, int(a)))
            given += 1
        else:
            return None
        i += 1
    if given != positional or (SLOT_OPTION in seen and PROVA_AFFARI_FLAG not in seen):
        return None
    return command, frozenset(out)


def _value(flags, key: str) -> int | None:
    """The integer `_parse` carried for `key` ("--costo", "@0", ...), None when absent."""
    prefix = key + "="
    return next((int(f[len(prefix):]) for f in flags if f.startswith(prefix)), None)


def _sub(flags) -> str:
    return next((f[len("@sub="):] for f in flags if f.startswith("@sub=")), "")


def _parse(argv) -> tuple[str, frozenset[str]] | None:
    """(command, flags); None for a wrong usage."""
    args = list(argv)
    if args and args[0] in ("affare", "riscatto"):
        return _parse_deal(args[0], args[1:])
    if not args or args[0] not in _COMMANDS:
        return None
    flags = args[1:]
    if args[0] == "misura":               # `--volte N`: carried as the one flag "--volte=N"
        if not flags:
            return "misura", frozenset({"%s=%d" % (VOLTE_FLAG, MISURA_DEFAULT)})
        if len(flags) == 2 and flags[0] == VOLTE_FLAG and flags[1].isascii() and flags[1].isdigit() \
                and int(flags[1]) >= 1:
            return "misura", frozenset({"%s=%d" % (VOLTE_FLAG, int(flags[1]))})
        return None
    if args[0] in _SLOT_NEEDS and SLOT_OPTION in flags:    # R74 (7), R91: `--conferma-slot N`
        i = flags.index(SLOT_OPTION)
        if (i + 1 >= len(flags) or not _digits(flags[i + 1]) or _SLOT_NEEDS[args[0]] not in flags
                or flags.count(SLOT_OPTION) != 1):
            return None
        value = "%s=%d" % (SLOT_OPTION, int(flags[i + 1]))
        flags = flags[:i] + flags[i + 2:]
        if len(set(flags)) != len(flags) or any(f not in _COMMANDS[args[0]] for f in flags):
            return None
        return args[0], frozenset(flags) | {value}
    if len(set(flags)) != len(flags) or any(f not in _COMMANDS[args[0]] for f in flags):
        return None
    return args[0], frozenset(flags)


def _young(clock) -> bool:
    """A run of the window is going on (restoredump's rule: a negative age is young)."""
    age = restoredump.lock_age(LOCK_PATH, clock)
    return age is not None and age < restoredump.LOCK_MAX_AGE


def _other(role: str) -> str:
    return "slave" if role == "master" else "master"


def _world(cfg: config.Config, role: str) -> config.World:
    return cfg.master if role == "master" else cfg.slave


def _date(d) -> str:
    return d.strftime("%d/%m/%Y") if d is not None else "?"


def _slot_sha(cfg: config.Config, role: str) -> str | None:
    """sha256 of the save file of `role`'s slot, None when it cannot be read."""
    h = hashlib.sha256()
    try:
        with open(os.path.join(cfg.save_dir, backups.slot_filename(_world(cfg, role).slot)), "rb") as f:
            while chunk := f.read(1 << 20):
                h.update(chunk)
    except (OSError, ValueError):
        return None
    return h.hexdigest()


def _names(cfg: config.Config, *blocks: bytes, p: pair.Pair | None = None) -> synctext.Names:
    """The names of the clubs and players of `blocks`; with the pair `p` (R87) also the players
    of its forgotten deals, for the text of a step's stop on one of them."""
    known, players = {}, {}
    for block in blocks:
        known.update({token: club.name for token, club in blockmap.clubs(block).items()})
        players.update(synctext.player_names(block))
    return synctext.Names(cfg.master.club_name or known.get(cfg.master.club_token, ""),
                          cfg.slave.club_name or known.get(cfg.slave.club_token, ""), known,
                          players, pair.forgotten_players(p) if p is not None else {})


def _base(env: Env, p: pair.Pair) -> bytes | None:
    """The base of the pair (`pair.Pair.base_sha256`), None when there is none or its
    file is gone or damaged."""
    store = pair.base_store(env.written)
    if p.base_sha256 is None or store is None:
        return None
    return store.load(p.base_sha256)


def _known(p: pair.Pair, base: bytes | None) -> dict:
    """T12 review S1 (as `appsync.SyncController._known`): the date of the base (its block's, else
    the pair file's) and the birth date, for the turn rule and the steps."""
    return {"base_date": blockmap.current_date(base) if base is not None else p.base_date,
            "born_on": p.born_on}


def _new_base(env: Env, p: pair.Pair, pend: pair.Pending, written: bytes) -> pair.Pair:
    """`p` once `pend` is verified: a slave write of "loop_slave" or "birth_slave"
    makes its written block the base, recorded with the pending's backup version
    (ruling R10; saved next to the written block, may raise OSError); any other
    write keeps the pair's."""
    if pend.recipe not in (steps.LOOP_SLAVE, appsync.BIRTH_SLAVE, steps.SEASON_SLAVE):
        return p
    # as the window (`SyncController._new_base`): a different-league pair's master leg sets
    # `base_after_change` once its league is checked; a same-league pair has one leg
    after = (pend.recipe == steps.SEASON_SLAVE and p.a is not None and p.b is not None
             and matches.league_of(written, p.a) == matches.league_of(written, p.b))
    return appsync.with_new_base(p, pair.base_store(env.written), written, pend.version, env.backups,
                                 after_change=after)


def _club(names: synctext.Names, role: str) -> str:
    return names.a if role == "master" else names.b


def _hold_text(state: str, detail: str) -> str:
    """The text of a pair file that holds every write (`pair.peek` / `pair.load_state`
    states): set aside or not valid, PAIR_BROKEN; not readable now, PAIR_UNREADABLE;
    "" when the pair is known (read, or no file yet)."""
    if state in (pair.HELD, pair.INVALID):
        return synctext.PAIR_BROKEN
    if state == pair.UNREADABLE:
        return synctext.PAIR_UNREADABLE.format(detail=detail)
    return ""


def _load(env: Env, say) -> pair.Pair | None:
    """The pair file for a command that holds the mutex (`pair.load_state`: a file whose
    content is not a pair is set aside); None (its text said) when it is held or cannot
    be read now: never an empty pair standing for one not known. F-6 (ruling R82): then
    the pair against the settings (`appsync.bind_check`): made for other settings, its
    hold said and None (nothing changed); a pair file of before F-6 takes the settings
    once, written now and its line said; an empty pair comes bound to the settings, so
    the first save of a new pair carries them."""
    p, state, detail, _reset = pair.load_state(env.pair_path)
    hold = _hold_text(state, detail)
    if hold:
        say(hold)
        return None
    p, adopted, hold = appsync.bind_check(p, env.cfg, _pair_dir(env))
    if hold:
        say(hold)
        return None
    if adopted:
        if not _save_pair(p, env, say):
            return None
        say(adopted)
    return p


def _peek(env: Env) -> tuple[pair.Pair | None, str]:
    """(the pair, the text of its hold) for a command that only reads (`pair.peek_detail`,
    never renames, never writes): a pair file held or not readable (`_hold_text`), or made
    for other settings (F-6, `appsync.bind_check`: its hold, the pair None); a pair file
    of before F-6 is read as if it took the settings, nothing written."""
    p, state, detail = pair.peek_detail(env.pair_path)
    hold = _hold_text(state, detail)
    if hold or p is None:
        return p, hold
    p, _adopted, hold = appsync.bind_check(p, env.cfg, _pair_dir(env))
    return (None, hold) if hold else (p, "")


def _pair_dir(env: Env) -> str:
    """DualML's own folder as a test pair's mark records it (ruling R91): the folder of
    coppia.json."""
    return os.path.dirname(os.path.abspath(env.pair_path))


def _gate_ok(p: pair.Pair, flags, env: Env, say) -> bool:
    """Ruling R91: a flag of `_GATED` runs only on a test pair whose mark fits this place
    (`pair.is_prova_pair`; a held pair never gets here, `_load` holds it); else TEST_NOT_MARKED
    is said and False returned, before anything is read from the game, asked or written. True
    when no gated flag is given."""
    if not _GATED & set(flags) or pair.is_prova_pair(p, env.cfg, _pair_dir(env)):
        return True
    say(_not_marked(flags))
    return False


def _not_marked(flags) -> str:
    """TEST_NOT_MARKED naming the first gated flag given (in the order given)."""
    return synctext.TEST_NOT_MARKED.format(flag=next(f for f in flags if f in _GATED))


def _blocked_text(p: pair.Pair, names: synctext.Names) -> str:
    # the format of `pair.blocked_detail` is owned by appsync (one for the window and here)
    data, version = appsync.decode_detail(p.blocked_detail)
    return synctext.blocked(p.blocked, names, data, version=version)


def _born(p: pair.Pair, cfg: config.Config) -> bool:
    """Born, and bound to the two registered clubs (decision 4)."""
    return (p.born and p.a is not None and p.b is not None
            and p.a == cfg.master.club_token and p.b == cfg.slave.club_token)


def _region(off: int) -> str:
    for lo, hi, name, stride in _REGIONS:
        if lo <= off < hi:
            if stride is None:
                return name
            index = stride(off) if callable(stride) else (off - lo) // stride
            return REGION_NO_PLAYER if index is None else name % index
    return REGION_OTHER


def _answer(ask, prompt: str) -> str | None:
    try:
        answer = ask(prompt)
    except (EOFError, KeyboardInterrupt):
        return None
    return answer.strip() if isinstance(answer, str) else None


# -- reading the game ------------------------------------------------------------------

def _polled_role(env: Env, say) -> str | None:
    """The role of the world the monitor finds now; None (said) unless it is a loaded,
    registered world."""
    status = env.poll()
    if status.state != monitor.LOADED:
        say(NO_WORLD % status.state)
        return None
    if status.role not in config.ROLES:
        say(NO_WORLD % UNREGISTERED)
        return None
    return status.role


def _loaded(env: Env, say) -> tuple[str, bytes] | None:
    """(role, live block) after a fresh poll; None (said) otherwise."""
    role = _polled_role(env, say)
    if role is None:
        return None
    try:
        found = env.game.loaded()
    except Exception as e:
        say(READ_FAILED % e)
        return None
    if found is None:
        say(NO_WORLD % monitor.NO_ML)
        return None
    live = bytes(found[1])
    if config.role_of(env.cfg, blockmap.user_club_token(live)) != role:
        say(NO_WORLD % UNREGISTERED)
        return None
    return role, live


def _clear_tables(env: Env) -> list[str]:
    """The written region goes with its pending (the copy made before it stays); the
    line of a file left behind (`appsync.cleared`)."""
    return appsync.cleared(pair.tables_store(env.written))


_FRESH = object()       # `_photograph`: the region found now


def _photograph(env: Env, role: str, live: bytes, date, sha: str, say, region=_FRESH) -> bool:
    """The live block saved as `role`'s photograph, the outside region with it
    (`region`, as `env.region` gives it; by default found now:
    `appsync.save_photographs`; without a region the line saying so); False
    (said) when a file cannot be written."""
    if region is _FRESH:
        region = env.region()
    try:
        lines = appsync.save_photographs(env.snaps, role, live, date, sha, region)
    except (OSError, ValueError) as e:
        say(_file_failed(e))
        return False
    for line in lines:
        say(line)
    return True


def _quiet_photo(env: Env, role: str) -> bytes | None:
    """`role`'s photograph when it belongs to its slot file as it is now; None (nothing
    said) otherwise, also when the store cannot be read (ruling R39: no photograph, no
    change of a loan's state)."""
    world = _world(env.cfg, role)
    try:
        found = env.snaps.load(role)
    except (OSError, ValueError):
        return None
    sha = _slot_sha(env.cfg, role)
    if (found is None or sha is None or found[1].save_sha256 != sha
            or blockmap.user_club_token(found[0]) != world.club_token):
        return None
    return found[0]


def _photo(env: Env, role: str, names: synctext.Names, say) -> bytes | None:
    """The photograph of `role`'s world when it belongs to its slot file as it is now
    (Review Focus 3); None (the `no_snapshot` text said) otherwise. A photograph that
    exists but cannot be read now (another program holds it, F-5, R76 m-2): the plain
    FILE_UNREADABLE line, never "no photograph"."""
    world = _world(env.cfg, role)
    try:
        found = env.snaps.load(role)
    except fileio.Unreadable as e:
        say(synctext.file_busy(e, synctext.AGAIN_COMMAND))
        return None
    sha = _slot_sha(env.cfg, role)
    if (found is None or sha is None or found[1].save_sha256 != sha
            or blockmap.user_club_token(found[0]) != world.club_token):
        say(synctext.blocked("no_snapshot", names, (world.club_name or world.club_token, world.slot)))
        return None
    return found[0]


# -- the step ---------------------------------------------------------------------------

def _without_steps_6_7(r: transplant.LoopResult, world: bytes) -> bytes:
    """The loop's block with the bytes of its steps 6-7 put back as the master's world
    (`world`, numbered as the block) holds them: the flags byte and the result part of
    every kept match, the stat slot of every club of every recomputed competition."""
    block = bytes(r.block)
    out = bytearray(block)
    lo, hi = L.DETAIL_RESULT_REL
    for number in r.kept_b_matches:
        off = L.detail_off(number)
        out[off + L.DETAIL_FLAGS] = world[off + L.DETAIL_FLAGS]
        out[off + lo:off + hi] = world[off + lo:off + hi]
    for comp in r.recomputed:
        for club in clubs.computed_table(block, comp):
            off = clubs.stat_slot_off(block, club, comp)
            if off is not None:
                out[off:off + L.STAT_SLOT_SIZE] = world[off:off + L.STAT_SLOT_SIZE]
    return bytes(out)


def prova_slave_step(master: bytes, slave: bytes, a: int, b: int, b_digest: str | None,
                     base: bytes | None = None, pending_deals=(), **known) -> steps.Step:
    """Acceptance check 10 only (`--prova-passi-6-7`): `steps.slave_step`, except that the
    stops `result_not_returned` / `result_not_in_master` and `master_played_b` coming from the loop's
    `kept_b_matches` / `replaced_master_results` become notes, and the overlay check
    runs on the block with the bytes of steps 6-7 put back (they are meant).

    Any other stop still stops: when the product step has a stop outside these three
    codes it is returned as it is. Otherwise the loop runs again exactly as
    `slave_step` runs it (same `keep_b`) to get the block a stop withholds. No core
    flag is passed: a B match played in both worlds is not one the master's AI
    "played alone" (`ai_played_b_matches`), so the loop builds it without
    `accept_ai_played`; a match only the master played still makes the loop raise,
    which stays a stop. `pending_deals`: every deal of the pair (R66 (6)); a step that
    delivers a deal (`master_written` deals) is returned as the product gives it.
    """
    step = steps.slave_step(master, slave, a, b, b_digest, base, pending_deals=pending_deals, **known)
    if any(d.state == "master_written" for d in pending_deals):
        return step                                    # no acceptance shortcut over a delivery
    if any(f.code == "clash_leg_b_match" for f in step.verdict.findings):
        return step                                    # F-3 (m7): never a shortcut over P3
    stops = [f for f in step.verdict.findings if f.kind == gate.STOP]
    if not stops or any(f.code not in _PROVA_CODES for f in stops):
        return step
    try:
        r = transplant.loop_slave(master, slave, a, b, keep_b_players=step.keep_b)
        world, league, same = bmatches.master_world(master, slave, a, b)
        allowed = verify.club_player_ranges(master, slave, b) if step.keep_b else []
        # R151 (owner, 10/12/2026): the loop takes the contract end and wage of B's players
        # on loan at A from the slave
        allowed = [*allowed, *overlay.loan_owned_ranges(master, slave, a, b, b)]
        outside = verify.outside_overlay(master, _without_steps_6_7(r, world), a, b,
                                         league if same else None, also_allowed=allowed)
    except SyncError as e:
        return steps.Step(steps.LOOP_SLAVE, None, gate.verdict([gate.sync_error(e)]))
    through = set()
    if not r.ai_played_b_matches:
        through = {("result_not_returned", r.kept_b_matches),
                   ("result_not_in_master", r.kept_b_matches),
                   ("master_played_b", tuple(o.number for o in r.replaced_master_results))}
    findings = []
    for f in step.verdict.findings:
        if f.code == "outside_overlay":
            continue                                   # checked again below
        if f.kind == gate.STOP and f.data and (f.code, f.data) in through:
            f = gate.Finding(f.code, gate.NOTE, f.data)
        findings.append(f)
    if outside:
        findings.append(gate.Finding("outside_overlay", gate.STOP, (len(outside),)))
    verdict = gate.verdict(findings)
    block = None if verdict.kind == gate.STOP or r.block == slave else bytes(r.block)
    return steps.Step(steps.LOOP_SLAVE, block, verdict, keep_b=step.keep_b)


def _season_step(env: Env, p: pair.Pair, reason: str, role: str, live: bytes, photo: bytes,
                 base: bytes | None) -> steps.Step:
    """T14: the step of a season move for the loaded world, as the window builds it
    (`appsync.SyncController._season_step`): the master's region photograph of its save file, the
    slave's live region (the slave loaded) or its photograph."""
    master, slave = (live, photo) if role == "master" else (photo, live)
    if reason == "season_carry":
        return steps.season_carry_step(master, slave, p.a, p.b, base, p.deals)
    if reason == "season_master_league":
        return steps.season_master_step(master, slave, p.a, p.b)
    found = env.region() if role == "slave" else None
    sreg = found[1] if found is not None else (
        None if role == "slave" else appsync.master_region(env.snaps, _slot_sha(env.cfg, "slave"), "slave"))
    return steps.season_step(master, slave, p.a, p.b, base,
                             appsync.master_region(env.snaps, _slot_sha(env.cfg, "master")), sreg, p.deals)


def _step(role: str, live: bytes, photo: bytes, p: pair.Pair, prova: bool,
          base: bytes | None, accept: bool = False, market: bool = False,
          season: bool = False) -> steps.Step:
    """The step of the loaded world, every deal of the pair passed (R66 (6)). `accept` (F-3
    [Q2-A], `--prova-partita-simulata`): the slave's step takes the accept path of a match the
    master's game simulated after a clash, the switch off. `market` (R167, `--prova-mercato`):
    the master's step carries club B's market with `proven.B_MARKET` off. `season` (T14,
    `--prova-stagione`): the master's undo after a season change is allowed with the switch off."""
    if role == "master":
        return steps.master_step(live, photo, p.a, p.b, base, pending_deals=p.deals,
                                 accept_b_market=market, after_change=p.base_after_change,
                                 accept_season=season, **_known(p, base))
    if prova:
        return prova_slave_step(photo, live, p.a, p.b, p.b_digest, base, pending_deals=p.deals,
                                **_known(p, base))
    return steps.slave_step(photo, live, p.a, p.b, p.b_digest, base, pending_deals=p.deals,
                            accept_clash_leg=accept, **_known(p, base))


def _finding_text(f: gate.Finding, names: synctext.Names, prova: bool) -> str:
    """The text of a finding line; with `prova` a stop the test lets through (now a
    note) names its matches instead of the product's stop text."""
    if prova and f.kind == gate.NOTE and f.code in _PROVA_CODES[:3]:
        return PROVA_KEPT % ", ".join(str(x) for x in f.data)
    return synctext.finding(f, names) or "-"


def _step_lines(role: str, live: bytes, step: steps.Step, names: synctext.Names,
                prova: bool = False, stale_digest: bool = False) -> list[str]:
    """The step line and one line per finding. `stale_digest` (F-8, stage 21 D15): the
    `b_not_returned` stop is left out, as the window leaves out a slave step whose only
    stop is the stale digest (ruling F1, `appsync._stale_digest_only`)."""
    if step.block is None:
        lines = [STEP_NOTHING % (role, step.recipe)]
    else:
        ranges = verify.diff_ranges(live, step.block)
        lines = [STEP_LINE % (role, step.recipe, len(ranges), sum(hi - lo for lo, hi in ranges))]
    return lines + [FINDING_LINE % (KINDS[f.kind], f.code, _finding_text(f, names, prova))
                    for f in step.verdict.findings
                    if not (stale_digest and f.kind == gate.STOP and f.code == "b_not_returned")]


# -- commands ---------------------------------------------------------------------------

def _stato(env: Env, flags, say, ask, clock) -> int:
    """Read only, no mutex (the window may be open and writing coppia.json): the pair
    through `pair.peek`, which never renames. A pair file held or not readable is told
    first; then the worlds, and nothing that needs the pair. F-6: a pair made for other
    settings is told the same way (`_peek`)."""
    p, hold = _peek(env)
    if hold:
        say(hold)
    elif p is not None and p.prova_mark is not None:   # R91: a test pair whose mark fits
        say(synctext.prova_pair_text(p.prova_mark, p.binding))
    world = _loaded(env, say)
    if world is None:
        return 1
    role, live = world
    names = _names(env.cfg, live)
    say(IN_GAME % (role, _club(names, role), _date(blockmap.current_date(live))))
    other = _other(role)
    photo = _photo(env, other, names, say)
    if photo is None:
        return 1
    names = _names(env.cfg, live, photo, p=p)
    say(PHOTO_LINE % (other, _club(names, other), _date(blockmap.current_date(photo))))
    if hold:                                           # the pair is not known: never "not born"
        return 0
    if p is None or not _born(p, env.cfg):
        say(NOT_BORN)
        return 0
    _say_deals(p, names, say)
    if p.blocked:
        say(_blocked_text(p, names))
        return 0
    if p.pending is not None:
        say(PENDING_FIRST % p.pending.role)
        return 0
    master, slave = (live, photo) if role == "master" else (photo, live)
    try:
        base = _base(env, p)
        season = PROVA_STAGIONE_FLAG in flags
        move = giro.next_move(master, slave, p.a, p.b, p.b_digest, pending_deals=p.deals, base=base,
                              season_change=True if season else None, **_known(p, base))
        if move.reason in appsync.SEASON_STEP_ROLE and appsync.SEASON_STEP_ROLE[move.reason] == role:
            step = _season_step(env, p, move.reason, role, live, photo, base)
        else:
            step = _step(role, live, photo, p, False, base, season=season)
    except Exception as e:
        say(synctext.blocked("unreadable", names, (str(e),)))
        return 1
    # F-4 (D6): as the window (`appsync`'s view), a step's stop takes the place of the turn:
    # the master's step always, the slave's while the slave is the world to be in and its
    # stop is not only the stale digest (ruling F1); a jump the slave's step writes comes
    # before B's match
    stale = role == "slave" and move.world == "slave" and appsync._stale_digest_only(step)
    shown = role == "master" or (move.world == "slave" and not stale)
    stops = shown and step.verdict.kind == gate.STOP
    jump = (synctext.jump_dates(step.verdict.findings)
            if role == "slave" and step.block is not None else None)
    copy = (appsync.season_sync_copy(p, _known(p, base)["base_date"], env.backups)
            if move.blocked in appsync.SYNC_COPY_STOPS else None)
    text = synctext.reason(move, names, jump, blockmap.current_date(master), copy)
    if not move.blocked:                                # T12 review S5: the 26/06 advice, by the dates
        text = synctext.with_sacking_advice(text, blockmap.current_date(master),
                                            blockmap.current_date(slave))
    # R76 (m-6): as the window, a deal the window may not write (R42, its switches) or whose
    # receiving tables have no place (R74 (1)) is a stop before the step's own
    deal_stop = (appsync.deal_switch_stop(step, p.deals, names, proven.DEAL_KINDS, proven.DEAL_TERMS)
                 or appsync.deal_table_stop(step, role, master, slave, p.deals, p.a, p.b, names)
                 if shown and not move.blocked else "")
    if move.blocked:
        say(MOVE_BLOCKED % text)
    elif deal_stop:
        say(MOVE_BLOCKED % deal_stop)
    elif not stops:
        say(MOVE_LINE % (move.world, text))
    warning = synctext.warning(move, names)            # option_due (plan L603)
    if warning:
        say(warning)
    for line in synctext.ahead(move, names):            # F-3: the early warnings after a clash
        say(line)
    for line in _step_lines(role, live, step, names, stale_digest=stale):   # F-8 (D15)
        say(line)
    return 0


def _say_deals(p: pair.Pair, names: synctext.Names, say) -> None:
    """`stato`'s list of the pair's deals (N40): the header, then one line each, by number."""
    if not p.deals:
        return
    say(DEALS_HEADER)
    for d in sorted(p.deals, key=lambda d: d.number):
        say(DEAL_ITEM % (d.number, synctext.function_name(appsync.deal_function(d, p.deals), names),
                         names.player(d.player), synctext.deal_state(d.state)))


def _ms(values: list[float]) -> tuple[float, float]:
    """(median, maximum) of `values`, seconds to milliseconds."""
    return statistics.median(values) * 1000, max(values) * 1000


def _measure_compute(env: Env, role: str, live: bytes, p: pair.Pair | None) -> float | None:
    """Seconds of one `view`-equivalent computation (the other world's photograph, the
    turn, the step) for the pair `p` (`pair.peek`'s, None: no file); None when the pair
    gives nothing to compute. Writes nothing."""
    if p is None or not _born(p, env.cfg) or p.blocked or p.pending is not None:
        return None
    other = _other(role)
    sha = _slot_sha(env.cfg, other)                 # the window has it from its own poll: not timed
    t0 = env.perf()
    try:
        found = env.snaps.load(other)
        if found is None or sha is None or found[1].save_sha256 != sha:
            return None
        photo = found[0]
        master, slave = (live, photo) if role == "master" else (photo, live)
        base = _base(env, p)
        giro.next_move(master, slave, p.a, p.b, p.b_digest, pending_deals=p.deals, base=base,
                       **_known(p, base))
        _step(role, live, photo, p, False, base)
    except Exception:
        return None
    return env.perf() - t0


def _misura(env: Env, flags, say, ask, clock) -> int:
    """Read only: N rounds of a poll (`env.poll`, the monitor's poll a window check
    runs first), a read of the live block (and its fingerprint) and of the outside
    region, one computation; the median and the maximum of each, and whether poll +
    block read + key, what each check of the window costs on its own thread, is within
    the window's threshold. No mutex: the pair through `pair.peek` (never renames); a pair
    file held or not readable is told first, and the computation is not measured."""
    count = next(int(f.split("=")[1]) for f in flags if f.startswith(VOLTE_FLAG + "="))
    p, hold = _peek(env)
    if hold:
        say(hold)
    world = _loaded(env, say)
    if world is None:
        return 1
    role, live = world
    polls, reads, keys, regions, missing = [], [], [], [], False
    for _ in range(count):
        try:
            t0 = env.perf()
            env.poll()
            t1 = env.perf()
            found = env.game.loaded()
            t2 = env.perf()
            if found is None:
                say(READ_FAILED % monitor.NO_ML)
                return 1
            appsync.matches_fingerprint(found[1])
            t3 = env.perf()
            polls.append(t1 - t0)
            reads.append(t2 - t1)
            keys.append(t3 - t2)
            t0 = env.perf()
            region = env.region()
            t1 = env.perf()
        except Exception as e:
            say(READ_FAILED % e)
            return 1
        if region is None:
            missing = True
        else:
            regions.append(t1 - t0)
    say(synctext.MISURA_POLL % _ms(polls))
    say(synctext.MISURA_READ % (*_ms(reads), count))
    say(synctext.MISURA_KEY % _ms(keys))
    if regions:
        say(synctext.MISURA_REGION % _ms(regions))
    if missing:
        say(synctext.MISURA_REGION_MISSING)
    if hold:
        say(synctext.MISURA_NO_PAIR)
    else:
        spent = _measure_compute(env, role, live, p)
        say(synctext.MISURA_NO_COMPUTE if spent is None else synctext.MISURA_COMPUTE % _ms([spent]))
    check = [p + r + k for p, r, k in zip(polls, reads, keys)]
    median, worst = statistics.median(check), max(check)
    ok = median <= synctext.MISURA_MEDIAN_MAX and worst <= synctext.MISURA_WORST_MAX
    say(synctext.MISURA_VERDICT % (median * 1000, worst * 1000,
                                   synctext.MISURA_WITHIN if ok else synctext.MISURA_OVER,
                                   synctext.MISURA_MEDIAN_MAX * 1000, synctext.MISURA_WORST_MAX * 1000))
    return 0


def _file_failed(e: BaseException) -> str:
    """The line of a file of DualML that could not be written: the plain text when
    another program still held it after the retries (`fileio.Busy`, F-5), else
    FILE_FAILED with the error."""
    if isinstance(e, (fileio.Busy, fileio.Unreadable)):
        return synctext.file_busy(e, synctext.AGAIN_COMMAND)
    return FILE_FAILED % e


def _save_pair(p: pair.Pair, env: Env, say) -> bool:
    try:
        pair.save(p, env.pair_path)
    except OSError as e:
        say(_file_failed(e))
        return False
    return True


def _esegui(env: Env, flags, say, ask, clock) -> int:
    prova = PROVA_FLAG in flags
    p = _load(env, say)
    if p is None:
        return 1
    if not _gate_ok(p, flags, env, say):               # R91: a test flag on a test pair only
        return 1
    if not _born(p, env.cfg):
        say(NOT_BORN)
        return 1
    if p.blocked:                                      # any value is a stop
        say(_blocked_text(p, _names(env.cfg)))
        return 1
    if p.pending is not None:                          # never a second write over an unverified one
        say(PENDING_FIRST % p.pending.role)
        return 1
    world = _loaded(env, say)
    if world is None:
        return 1
    role, live = world
    if prova and role != "slave":
        say(PROVA_SLAVE_ONLY)
        return 1
    names = _names(env.cfg, live)
    photo = _photo(env, _other(role), names, say)
    if photo is None:
        return 1
    names = _names(env.cfg, live, photo, p=p)
    if prova:
        say(PROVA % names.b)
    master, slave = (live, photo) if role == "master" else (photo, live)
    # R76 (m-6): the turn rule's deal rows act here as in the window, before the step (a
    # turn rule that raises leaves the step's own stops, as before: no row covered it)
    season = PROVA_STAGIONE_FLAG in flags
    try:
        base = _base(env, p)
        move = giro.next_move(master, slave, p.a, p.b, p.b_digest, pending_deals=p.deals,
                              base=base, season_change=True if season else None, **_known(p, base))
    except Exception:
        move = None
    refused = _deal_row_stop(move, role, names)
    if refused:
        say(refused)
        return 1
    if move is not None and move.blocked == "season_change_unproven" and not season:
        say(synctext.NOT_PROVEN_SEASON)                # T14: a season step needs the acceptance flag
        return 1
    try:
        if move is not None and appsync.SEASON_STEP_ROLE.get(move.reason) == role:
            step = _season_step(env, p, move.reason, role, live, photo, _base(env, p))
        else:
            step = _step(role, live, photo, p, prova, _base(env, p), PROVA_PARTITA_FLAG in flags,
                         PROVA_MERCATO_FLAG in flags, season)
    except fileio.Unreadable as e:                     # a base held now (F-5)
        say(synctext.file_busy(e, synctext.AGAIN_COMMAND))
        return 1
    except Exception as e:
        say(synctext.blocked("unreadable", names, (str(e),)))
        return 1
    for line in _step_lines(role, live, step, names, prova):
        say(line)
    if role == "master" and step.recipe == steps.DEAL:
        if not _deal_step_allowed(p, step, names, PROVA_AFFARI_FLAG in flags, say):
            return 1
    master, slave = (live, photo) if role == "master" else (photo, live)
    refused = appsync.deal_table_stop(step, role, master, slave, p.deals, p.a, p.b, names)
    if refused:                                        # R74 (1): read again before the write
        say(refused)
        return 1
    # a stop's recipe is not reliable: only the verdict decides
    if step.verdict.kind == gate.STOP:
        return 1
    if step.block is None:
        return _nothing(env, p, step, say)
    try:
        # R61 (4), R63 (6): the market rows the write overwrites, read before it
        rows = appsync.market_rows(step, live, role, p.deals, p.a, p.b)
    except SyncError as e:
        say(synctext.finding(gate.Finding("sync_error", gate.STOP, (str(e),)), names))
        return 1
    told = []
    for line, (index, old, _new) in zip(appsync.market_lines(rows, role, names), rows):
        told += [line, MARKET_DETAIL % (index, old[0], old[1])]
    # R74 (7): the slot asked and the warning said only for the master's deal write, the one
    # step the flag lets through; any other step runs as without it
    if (PROVA_AFFARI_FLAG in flags and role == "master" and step.recipe == steps.DEAL
            and not _prova_confirmed(env, flags, names, PROVA_AFFARI_WRITE, say, ask)):
        return 1
    return _write(env, p, role, live, step, names, flags, say, ask, clock,
                  lambda: _nothing(env, p, step, say), told)


# the turn rule's deal rows (`giro._deal_row`) whose stop `esegui` says as the window does
DEAL_ROW_STOPS = ("loan_not_ended", "deal_needs_same_date", "deal_slave_changed", "deal_date_passed")


def _deal_row_stop(move, role: str, names: synctext.Names) -> str:
    """R76 (m-6), the same rule as the window for `esegui`: a turn rule blocked by a deal row
    is that stop's text (`synctext.blocked`), never the step's technical `sync_error` or
    the looping `b_not_returned`; a deal to write keeps the master (`deal_to_write`), so in
    the slave nothing is written and the reason's text says what to do. "" otherwise (also
    `move` None: no turn rule)."""
    if move is None:
        return ""
    if move.blocked in DEAL_ROW_STOPS:
        return MOVE_BLOCKED % synctext.blocked(move.blocked, names, move.data)
    if move.reason == "deal_to_write" and role != move.world:
        return MOVE_LINE % (move.world, synctext.reason(move, names))
    return ""


def _deal_step_allowed(p: pair.Pair, step: steps.Step, names: synctext.Names, prova: bool, say) -> bool:
    """Ruling R42 for `esegui`: the master's step of recipe `steps.DEAL` (the lowest `new`
    deal, its line said) is written only when its function is in `proven.DEAL_KINDS`
    (else `NOT_PROVEN_DEAL`) and no term outside `proven.DEAL_TERMS` is set; with
    `--prova-affari` only when the function is in `proven.PROBED_DEALS` (else `NOT_PROBED`)
    and no term is set (`term_not_proven`, R64 OPEN-12). False (said) when refused."""
    new = sorted((d for d in p.deals if d.state == "new"), key=lambda d: d.number)
    if new:
        say(appsync.deal_line(new[0], p.deals, names))
    enabled, terms = (proven.PROBED_DEALS, frozenset()) if prova else (proven.DEAL_KINDS, proven.DEAL_TERMS)
    if new and appsync.deal_function(new[0], p.deals) not in enabled:
        say(synctext.NOT_PROBED if prova else synctext.NOT_PROVEN_DEAL)
        return False
    refused = appsync.deal_switch_stop(step, p.deals, names, enabled, terms)
    if refused:
        say(refused)
        return False
    return True


def _prova_confirmed(env: Env, flags, names: synctext.Names, warning: str, say, ask) -> bool:
    """R74 (7): with `--prova-affari` the run goes on only when the master's registered slot
    number is given - `--conferma-slot N`, else typed at the question (`--si` never skips
    it); the warning (`PROVA_AFFARI_RECORD` / `_WRITE`, or R91's `synctext.TEST_BIRTH_WARNING` at
    `nascita --coppia-di-prova`) names both slots and clubs first. False (said) otherwise."""
    slot = env.cfg.master.slot
    say(warning % (slot, names.a, env.cfg.slave.slot, names.b))
    given = _value(flags, SLOT_OPTION)
    if given is None:
        answer = _answer(ask, PROVA_SLOT_PROMPT)
        ok = answer is not None and answer.isascii() and answer.isdigit() and int(answer) == slot
    else:
        ok = given == slot
    if not ok:
        say(PROVA_SLOT_WRONG % slot)
    return ok


def _write(env: Env, p: pair.Pair, role: str, live: bytes, step: steps.Step,
           names: synctext.Names, flags, say, ask, clock, nothing, told=()) -> int:
    """The asks and the confirmation, then `step.block` through the write gate
    over `live`. The written block and the pending are stored inside the gate,
    after its last check and before the first byte (ruling F3): a write that
    fails keeps its pending and blocks the pair `write_failed`; a record that
    cannot be stored refuses the write. `nothing()` answers when the gate
    finds nothing to write. `told`: lines said once the write is done (the market
    rows it overwrote)."""
    asks = [f for f in step.verdict.findings if f.kind == gate.ASK]
    if asks:
        say(synctext.question(asks, names))
        if _answer(ask, ASK_PROMPT) != YES_ANSWER:
            say(restoredump.CANCELLED)
            return 1
    if not _confirmed(env, role, flags, say, ask, clock):
        return 1
    slot = _world(env.cfg, role).slot
    recorded = []                                      # the pair with its pending, once on disk

    def record(dump: int, version: int | None) -> None:
        sha = env.written.save(step.block)
        if version is None:                            # no new copy: the newest holds the files
            version = appsync.newest_backup(env.backups)
        # M1: the slot file as it is when the write is recorded
        new = appsync.pending_pair(p, role, step, sha, dump, version, _slot_sha(env.cfg, role))
        pair.save(new, env.pair_path)
        recorded.append(new)
    try:
        got = syncwrite.write_block(env.game, live, step.block, role=role,
                                    club_name=_club(names, role),
                                    predumps=env.predumps, backups=env.backups,
                                    before_write=record)
    except Exception as e:                             # loaded() / menu(): nothing written
        say(READ_FAILED % e)
        return 1
    if got.code == "ok":
        say(synctext.safety_done(got.dump, got.version))
        for line in told:
            say(line)
        say(SAVE_NOW % slot)
        return 0
    if got.code == "nothing":
        return nothing()
    say(synctext.write_refusal(got.code, got.detail, slot))
    if got.code == "write_failed":
        # the pending stays: a restore clears it, `verifica` never runs on a blocked pair
        _save_pair(dataclasses.replace(recorded[-1] if recorded else p, blocked="write_failed",
                                       blocked_detail=appsync.encode_detail((slot,))), env, say)
    return 1


def _confirmed(env: Env, role: str, flags, say, ask, clock) -> bool:
    """The typed word (or `--si`), then the lock and the monitor again right before
    the write (the user may have waited): False (said) unless `role` is still loaded."""
    if YES_FLAG not in flags and _answer(ask, PROMPT) != CONFIRM_WORD:
        say(restoredump.CANCELLED)
        return False
    if _young(clock):
        say(restoredump.AUTO_RUNNING)
        return False
    now = _polled_role(env, say)
    if now is None:
        return False
    if now != role:
        say(synctext.write_refusal("changed"))
        return False
    return True


def _nothing(env: Env, p: pair.Pair, step: steps.Step, say) -> int:
    """No block to write; a master step at the same date still gives club B's digest."""
    if step.b_digest is not None and step.b_digest != p.b_digest:
        if not _save_pair(dataclasses.replace(p, b_digest=step.b_digest), env, say):
            return 1
    say(NOTHING)
    return 0


def _nascita(env: Env, flags, say, ask, clock) -> int:
    """The birth write of the loaded world: the slave (the refusals of the pair,
    then `transplant.birth_slave` on the master's photograph), then, once its
    check bound the pair, the master (its photograph, taken after a load and a
    save, must still be the live block except reload noise; then
    `transplant.birth_master` on the born slave's photograph).

    Ruling R91, `--coppia-di-prova`: on an empty pair this run marks it a test pair, after every
    refusal and the step's lines, before anything is saved (DualML's folder said, then
    `_prova_confirmed` with TEST_BIRTH_WARNING; `pair.mark_prova`); on a pair already begun and not
    marked, TEST_BIRTH_LATE; on a marked pair (its mark fits, else `_load` held it) nothing more.
    A marked pair's line is said once at every step of its birth, with the flag or without."""
    p = _load(env, say)
    if p is None:
        return 1
    marking = False
    if TEST_BIRTH_FLAG in flags and p.prova_mark is None:
        if p != pair.Pair():                           # begun: the mark only at the first step
            say(synctext.TEST_BIRTH_LATE)
            return 1
        marking = True
    if p.prova_mark is not None:
        say(synctext.prova_pair_text(p.prova_mark, p.binding))
    if p.born:
        say(synctext.BIRTH_ALREADY)
        return 1
    if p.blocked:
        say(_blocked_text(p, _names(env.cfg)))
        return 1
    if p.pending is not None:                          # never a second write over an unverified one
        say(PENDING_FIRST % p.pending.role)
        return 1
    world = _loaded(env, say)
    if world is None:
        return 1
    role, live = world
    a, b = env.cfg.master.club_token, env.cfg.slave.club_token
    if a is None or b is None:
        say(NO_WORLD % UNREGISTERED)
        return 1
    if role == "master" and p.birth_stage != "slave_done":
        say(NASCITA_SLAVE_FIRST % env.cfg.slave.slot)
        return 1
    if role == "slave" and p.birth_stage == "slave_done":
        say(NASCITA_MASTER % env.cfg.master.slot)
        return 1
    names = _names(env.cfg, live)
    photo = _photo(env, _other(role), names, say)
    if photo is None:
        return 1
    names = _names(env.cfg, live, photo)
    try:
        if role == "slave":
            found = birthcheck.refusals(photo, live, a, b)
            if found:
                for line in appsync.refusal_lines(found, names):
                    say(line)
                return 1
            block, recipe = bytes(transplant.birth_slave(photo, live, a, b)), appsync.BIRTH_SLAVE
        else:
            own = _photo(env, "master", names, say)
            if own is None:
                return 1
            if not birthcheck.settled(own, live):          # changed since its photograph
                say(synctext.write_refusal("changed"))
                return 1
            block, recipe = bytes(transplant.birth_master(live, photo, a, b)), appsync.BIRTH_MASTER
    except SyncError as e:
        say(synctext.finding(gate.Finding("sync_error", gate.STOP, (str(e),)), names))
        return 1
    step = steps.Step(recipe, None if block == live else block, gate.verdict([]))
    for line in _step_lines(role, live, step, names):
        say(line)
    if marking:                                        # the slave's step of an empty pair only
        say(synctext.TEST_BIRTH_FOLDER % _pair_dir(env))
        if not _prova_confirmed(env, flags, names, synctext.TEST_BIRTH_WARNING, say, ask):
            return 1
        p = pair.mark_prova(p, "birth", datetime.date.fromtimestamp(clock()), _pair_dir(env))

    def nothing() -> int:
        return _birth_nothing(env, p, role, live, photo, names, say)

    if step.block is None:
        return nothing()
    return _write(env, p, role, live, step, names, flags, say, ask, clock, nothing)


def _birth_nothing(env: Env, p: pair.Pair, role: str, live: bytes, slave: bytes,
                   names: synctext.Names, say) -> int:
    """The world already holds its birth block: the slave is born as its check
    would have left it, its live block (the birth block) the base with the newest
    backup now as its version (I1); the master's live block goes to the check of
    the pair."""
    say(NOTHING)
    a, b = env.cfg.master.club_token, env.cfg.slave.club_token
    if role == "slave":
        store = pair.base_store(env.written)
        try:
            new = appsync.with_new_base(dataclasses.replace(p, a=a, b=b, birth_stage="slave_done"),
                                        store, live, appsync.newest_backup(env.backups), env.backups)
        except (OSError, ValueError) as e:
            say(_file_failed(e))
            return 1
        if not _save_pair(new, env, say):
            return 1
        appsync.prune_bases(new, store)
        say(NASCITA_MASTER % env.cfg.master.slot)
        return 0
    return _born_check(env, p, live, slave, None, names, say)


def _born_check(env: Env, p: pair.Pair, written: bytes, slave: bytes, version: int | None,
                names: synctext.Names, say) -> int:
    """`appsync.born_pair` (`p` holds no pending): the pair born, or blocked
    `birth_differs`; its lines. The written block is cleared once the pair is
    saved."""
    new, lines = appsync.born_pair(p, written, slave, env.cfg.master.club_token,
                                   env.cfg.slave.club_token, version, names)
    if not _save_pair(new, env, say):
        return 1
    for line in appsync.cleared(env.written) + lines:
        say(line)
    return 0 if new.born else 1


def _birth_verified(env: Env, p: pair.Pair, pend: pair.Pending, written: bytes, live: bytes,
                    sha: str, names: synctext.Names, say) -> int:
    """A write of the birth checked good: the live block is the world's
    photograph. The slave: the pair is bound to the two clubs ("slave_done").
    The master: the check of the born pair, on the block written and the
    slave's photograph."""
    slave = None
    if pend.role == "master":
        slave = _photo(env, "slave", names, say)
        if slave is None:
            return 1
    if not _photograph(env, pend.role, live, blockmap.current_date(live), sha, say):
        return 1
    rest = dataclasses.replace(p, pending=None)
    if pend.role == "slave":
        try:
            rest = _new_base(env, dataclasses.replace(rest, a=env.cfg.master.club_token,
                                                      b=env.cfg.slave.club_token,
                                                      birth_stage="slave_done"), pend, written)
        except (OSError, ValueError) as e:
            say(_file_failed(e))
            return 1
        if not _save_pair(rest, env, say):
            return 1
        for line in appsync.cleared(env.written):
            say(line)
        appsync.prune_bases(rest, pair.base_store(env.written))
        say(ZERO_DIFF)
        say(synctext.VERIFIED)
        say(NASCITA_MASTER % env.cfg.master.slot)
        return 0
    say(ZERO_DIFF)
    say(synctext.VERIFIED)
    return _born_check(env, rest, written, slave, pend.version, names, say)


def _slave_block(env: Env) -> bytes | None:
    """The slave's block after a fresh poll, None (nothing said) unless the slave is
    loaded and readable: `appsync.prepare_tables`' reading right before the write."""
    world = _loaded(env, lambda _line: None)
    return world[1] if world is not None and world[0] == "slave" else None


def _tabelle(env: Env, flags, say, ask, clock) -> int:
    """The master's tables copied into the slave over the transplant `esegui` has
    just written (its pending "loop_slave", the written block still live, no
    tables yet), as the window's stage TABLES, with its checks
    (`appsync.prepare_tables`); then save, reload, `verifica`."""
    prova = PROVA_TABELLE_FLAG in flags
    if not prova and not proven.TABLE_COPY:
        say(synctext.NOT_PROVEN)
        return 1
    p = _load(env, say)
    if p is None:
        return 1
    if not _gate_ok(p, flags, env, say):               # R91 (P3: PROVA_TABELLE_FLAG in _GATED)
        return 1
    if not _born(p, env.cfg):
        say(NOT_BORN)
        return 1
    if p.blocked:
        say(_blocked_text(p, _names(env.cfg)))
        return 1
    pend = p.pending
    due = appsync.tables_due(pend)
    if due == appsync.COPIED:
        say(synctext.TABLES_ALREADY)
        return 1
    if due != appsync.DUE:
        say(TABLES_NOT_NOW)
        return 1
    world = _loaded(env, say)
    if world is None:
        return 1
    role, live = world
    slot = _world(env.cfg, "slave").slot
    if role != "slave":
        say(WRONG_WORLD % ("slave", slot))
        return 1
    if prova:
        say(PROVA_TABELLE)

    def skipped(line: str | None = None) -> int:
        # the transplant is written and waits for its save and reload (ruling R24)
        if line is not None:
            say(line)
        say(synctext.TABLES_SKIPPED)
        return 1
    tables, before = pair.tables_store(env.written), pair.tables_before_store(env.written)
    if tables is None or before is None:
        return skipped(FILE_FAILED % "nessuna cartella per le classifiche")
    names = _names(env.cfg, live)
    try:
        copy = appsync.prepare_tables(env.written.load(pend.written_sha256), live, env.snaps,
                                      _slot_sha(env.cfg, "master"), env.game,
                                      lambda: _slave_block(env))
    except Exception as e:
        return skipped(synctext.blocked("unreadable", names, (str(e) or type(e).__name__,)))
    if copy.code == "changed":                         # saved and reloaded already
        say(TABLES_NOT_NOW)
        return 1
    if copy.code == "no_photo":
        return skipped(synctext.finding(gate.Finding("tables_no_photo", gate.NOTE), names))
    if copy.code == "no_region":
        say(synctext.TABLES_NO_REGION)
        return 1
    found, out = copy.found, copy.out
    copied, missing, notes = appsync.table_notes(copy.verdicts, names)
    say(TABLES_LINE % (len(copied), missing))
    if not copied:
        for line in notes:
            say(line)
        say(NOTHING)
        return 0
    if not _confirmed(env, "slave", flags, say, ask, clock):
        return skipped()
    # the user may have waited: the transplant still live and the region where it was
    # (a reload moves it), right before the gate
    try:
        now, again = env.game.loaded(), env.game.region()
    except Exception as e:
        return skipped(READ_FAILED % e)
    if now is None or bytes(now[1]) != live or again is None or tuple(again) != tuple(found):
        return skipped(synctext.write_refusal("changed"))

    recorded = []                                      # the pair with its tables, once on disk

    def record(version: int | None) -> None:
        sha = tables.save(out)
        new = dataclasses.replace(p, pending=dataclasses.replace(
            pend, region_sha256=sha, region_blocks=copied))
        pair.save(new, env.pair_path)
        recorded.append(new)
    try:
        got = syncwrite.write_region(env.game, found[1], out, role="slave", copy_store=before,
                                     backups=env.backups, before_write=record, base=found[0],
                                     still_there=copy.still_there)
    except Exception as e:                             # region() / menu(): nothing written
        return skipped(READ_FAILED % e)
    if got.code == "ok":
        for line in notes:
            say(line)
        say(SAVE_NOW % slot)
        return 0
    if got.code == "nothing":
        say(NOTHING)
        return 0
    if got.code == "no_world":                         # ruling R22: the region's own line
        say(synctext.TABLES_NO_REGION)
        return 1
    if got.code != "write_failed":
        return skipped(synctext.write_refusal(got.code, got.detail, slot))
    say(synctext.write_refusal(got.code, got.detail, slot))
    # the pending with its tables stays: a restore clears it. The pair blocked is the one
    # recorded before the first byte, never one read again (a failed read is no pair)
    _save_pair(dataclasses.replace(recorded[-1] if recorded else p, blocked="write_failed",
                                   blocked_detail=appsync.encode_detail((slot,))), env, say)
    return 1


def _verifica(env: Env, flags, say, ask, clock) -> int:
    p = _load(env, say)
    if p is None:
        return 1
    if p.blocked:                                      # a failed write keeps its pending: only a restore clears it
        say(_blocked_text(p, _names(env.cfg)))
        return 1
    pend = p.pending
    if pend is None:
        say(NO_PENDING)
        return 1
    world = _loaded(env, say)
    if world is None:
        return 1
    role, live = world
    slot = _world(env.cfg, pend.role).slot
    if role != pend.role:
        say(WRONG_WORLD % (pend.role, slot))
        return 1
    names = _names(env.cfg, live)
    sha = _slot_sha(env.cfg, role)
    try:
        # the window's check (M3): a written block gone differs, a predump gone never says
        # lost; M1: verified only once the slot file changed since the write
        check = appsync.check_pending(pend, env.written, env.predumps, live,
                                      appsync.saved_since(pend, sha))
    except fileio.Unreadable as e:                     # F-5b: a store held now, nothing changed
        say(_file_failed(e))
        return 1
    except Exception as e:                             # a block that is not whole: fail closed
        say(synctext.blocked("unreadable", names, (str(e) or type(e).__name__,)))
        return 1
    state, written = check.state, check.written
    if state == "not_reloaded":
        say(NOT_RELOADED % slot)
        return 1
    if state == "lost":
        if not _save_pair(dataclasses.replace(p, pending=None), env, say):
            return 1
        for line in appsync.cleared(env.written) + _clear_tables(env):
            say(line)
        say(synctext.WRITE_LOST)
        say(RUN_AGAIN % ("esegui" if p.born else "nascita"))
        return 1
    if state == "verified":
        if sha is None:
            say(SLOT_UNREADABLE % slot)
            return 1
        if not p.born:                                 # a write of the birth
            return _birth_verified(env, p, pend, written, live, sha, names, say)
        region = env.region()                          # found afresh: its base moves at every load
        if pend.region_sha256 is not None:
            try:
                found = appsync.tables_check(pend, pair.tables_store(env.written), region)
            except fileio.Unreadable as e:             # F-5b: the stored tables held now
                say(_file_failed(e))
                return 1
            if found != "ok":
                code = appsync.TABLES_BLOCKED.get(found, "tables_differ")
                _save_pair(dataclasses.replace(p, blocked=code,
                                               blocked_detail=appsync.encode_detail((), pend.version)),
                           env, say)
                say(synctext.blocked(code, names, (), version=pend.version))
                return 1
        # ruling R39: the deal states move with this check, in the same pair save; decided
        # before any file changes (a SyncError keeps the pending, nothing moves)
        pm = ps = None                                 # both worlds, only for a loan's end
        if p.deals:
            other = _quiet_photo(env, _other(role))
            if other is not None:
                pm, ps = (live, other) if role == "master" else (other, live)
        try:
            kept, events = appsync.verified_deals(p, pend, pm, ps)
        except SyncError as e:
            say(synctext.finding(gate.Finding("sync_error", gate.STOP, (str(e),)), names))
            return 1
        league = []
        if pend.recipe == steps.SEASON_MASTER:             # T14 fix round, m3: decided before any file changes
            other = _quiet_photo(env, "slave")
            if other is None:                              # the pending stays: the check can run again
                say(synctext.blocked("no_snapshot", names, (names.b, _world(env.cfg, "slave").slot)))
                return 1
            league = steps.league_check(live, other, p.b)
        if not _photograph(env, role, live, blockmap.current_date(live), sha, say, region):
            return 1
        digest = pend.b_digest if pend.b_digest is not None else p.b_digest
        try:
            new = _new_base(env, dataclasses.replace(p, pending=None, b_digest=digest, deals=kept),
                            pend, written)
        except (OSError, ValueError) as e:
            say(_file_failed(e))
            return 1
        if not _save_pair(new, env, say):
            return 1
        for line in appsync.cleared(env.written) + _clear_tables(env):     # F-5b: told, no error
            say(line)
        appsync.prune_bases(new, pair.base_store(env.written))
        say(ZERO_DIFF)
        for line in synctext.reload_notes(check.notes):    # F-4: R65's accepted change of the load
            say(line)
        for line in appsync.event_lines(events, names, p.a, p.b):
            say(line)
        if pend.region_sha256 is not None:
            say(synctext.transplant_done(names, blockmap.current_date(live), tables=True))
        if pend.recipe == steps.SEASON_MASTER:
            return _master_leg_verified(env, new, league, names, say)
        say(synctext.VERIFIED)
        return 0
    code, data = appsync.reload_stop(check)            # ruling R31: the window's codes
    if code == appsync.RELOAD_DIFFERS:                 # the other two: no range is unexpected
        borders = [edge for lo, hi, _name, _stride in _REGIONS for edge in (lo, hi)]
        for lo, hi in verify.split_by_owner(check.unexpected, borders):
            say(DIFF_LINE % (_region(lo), lo, hi, hi - lo))
    for line in synctext.reload_notes(check.notes):
        say(line)
    _save_pair(dataclasses.replace(p, blocked=code,
                                   blocked_detail=appsync.encode_detail(data, pend.version)), env, say)
    say(synctext.blocked(code, names, data, version=pend.version))
    return 1


def _master_leg_verified(env: Env, p: pair.Pair, found: list, names: synctext.Names, say) -> int:
    """T14, Task 18 row 3f, as `appsync.SyncController._master_leg_verified`: `found` = the check
    that the reloaded master holds the slave's league byte for byte (`steps.league_check` with the
    slave's photograph, made before the pending was cleared, T14 fix round m3): else the pair is
    blocked `league_not_equal` with the copy of the season write; equal: the pair's
    `base_after_change` (both legs verified)."""
    if found:
        version = appsync.season_sync_copy(p, p.base_date, env.backups, days=((7, 1),))
        _save_pair(dataclasses.replace(p, blocked="league_not_equal",
                                       blocked_detail=appsync.encode_detail(found[0].data, version)), env, say)
        say(synctext.blocked("league_not_equal", names, found[0].data, version))
        return 1
    if not _save_pair(dataclasses.replace(p, base_after_change=True), env, say):
        return 1
    say(synctext.VERIFIED)
    return 0


def _fotografa(env: Env, flags, say, ask, clock) -> int:
    p = _load(env, say)
    if p is None:
        return 1
    if p.pending is not None:
        say(PENDING_FIRST % p.pending.role)
        return 1
    world = _loaded(env, say)
    if world is None:
        return 1
    role, live = world
    sha = _slot_sha(env.cfg, role)
    if sha is None:
        say(SLOT_UNREADABLE % _world(env.cfg, role).slot)
        return 1
    date = blockmap.current_date(live)
    if not _photograph(env, role, live, date, sha, say):
        return 1
    say(PHOTO_DONE % (role, _club(_names(env.cfg, live), role), _date(date)))
    return 0


def _deal_pair(env: Env, say, any_stop: bool = True, *, flags) -> pair.Pair | None:
    """The pair for a deal command: a test flag of `flags` only on a test pair (R91, `_gate_ok`;
    `flags` has no default, F-8 m-2: a command that forgets them raises, never passes by),
    born and bound to the two clubs (`NOT_BORN`), not held
    by an unknown restore (R53: the `deals_unknown` text) and, with `any_stop` (recording a
    deal or an exercise), not stopped at all: the stop's own text, as the window (m-5: never
    «prima «Esegui passaggio»», which only shows the stop again); None (said) otherwise."""
    p = _load(env, say)
    if p is None:
        return None
    if not _gate_ok(p, flags, env, say):
        return None
    if not _born(p, env.cfg):
        say(NOT_BORN)
        return None
    if p.blocked == pair.DEALS_UNKNOWN or (any_stop and p.blocked):
        say(_blocked_text(p, _names(env.cfg)))
        return None
    return p


def _deal_worlds(env: Env, say) -> tuple[bytes, bytes, synctext.Names] | None:
    """(the live master, the slave's photograph of its slot file now, the names); None
    (said) unless the master is loaded (`DEAL_NEEDS_MASTER`) and the photograph is current."""
    world = _loaded(env, say)
    if world is None:
        return None
    role, live = world
    if role != "master":
        say(synctext.DEAL_NEEDS_MASTER.format(slot=env.cfg.master.slot))
        return None
    names = _names(env.cfg, live)
    photo = _photo(env, "slave", names, say)
    if photo is None:
        return None
    return live, photo, _names(env.cfg, live, photo)


def _deal_lines(items, names: synctext.Names, prova: bool, a: int, b: int) -> list[str]:
    """The refusal lines of a deal command: `kind_not_proven` is `NOT_PROVEN_DEAL` without
    `--prova-affari` (R44) and `NOT_PROBED` with it (R64 OPEN-12); the others as the
    window says them."""
    out = []
    for item in items:
        if item[0] == "kind_not_proven":
            line = synctext.NOT_PROBED if prova else synctext.NOT_PROVEN_DEAL
        else:
            line = appsync.refusal_text(item, names, a, b)
        if line not in out:
            out.append(line)
    return out


def _switches(prova: bool) -> tuple[frozenset[str], frozenset[str]]:
    """Ruling R42: the functions and terms a deal command records - the window's switches,
    or with `--prova-affari` every function probed and no term."""
    return (proven.PROBED_DEALS, frozenset()) if prova else (proven.DEAL_KINDS, proven.DEAL_TERMS)


def _form(flags) -> appsync.DealForm:
    sub = _sub(flags)
    terms = {field: _value(flags, opt) for opt, field in _TERM_OPTIONS.items()}
    if sub == "cessione":
        return appsync.DealForm("sale", _value(flags, "@0"), fee=_value(flags, "--costo"),
                                wage=_value(flags, "--ingaggio"), contract_years=_value(flags, "--anni"),
                                **terms)
    if sub == "scambio":
        return appsync.DealForm("swap", _value(flags, "@0"), other_player=_value(flags, "@1"),
                                fee=_value(flags, "--costo"), wage=_value(flags, "--ingaggio"),
                                contract_years=_value(flags, "--anni"),
                                other_wage=_value(flags, "--ingaggio-altro"),
                                other_contract_years=_value(flags, "--anni-altro"), **terms)
    return appsync.DealForm("loan", _value(flags, "@0"), fee=_value(flags, "--costo"),
                            months=_value(flags, "--mesi"), option_fee=_value(flags, "--riscatto"),
                            option_wage=_value(flags, "--ingaggio-riscatto"),
                            option_contract_years=_value(flags, "--anni-riscatto"), **terms)


def _record(env: Env, p: pair.Pair, deal, names: synctext.Names, flags, say, ask,
            prova: bool = False) -> int:
    """The deal said, the question (unless `--si`), then the pair with the deal `new`."""
    line = appsync.deal_line(deal, p.deals + (deal,), names)
    say(line)
    if deal.option_end is not None:                    # a loan with option (plan L617)
        say(synctext.option_end_shown(deal.option_end))
    if prova:
        if not _prova_confirmed(env, flags, names, PROVA_AFFARI_RECORD, say, ask):
            return 1
    elif YES_FLAG not in flags and _answer(ask, ASK_PROMPT) != YES_ANSWER:
        say(restoredump.CANCELLED)
        return 1
    if not _save_pair(appsync.with_deal(p, deal), env, say):
        return 1
    say(synctext.DEAL_RECORDED)
    return 0


def _affare(env: Env, flags, say, ask, clock) -> int:
    """`affare cessione|scambio|prestito …`: a deal recorded as the window records it
    (`appsync.deal_refusals`, `appsync.deal_of`: rows from the world each player leaves),
    with the live master and the slave's photograph; `affare annulla <n>`: a `new` deal
    cancelled. Takes the mutex (R27); nothing is written to the game."""
    if _sub(flags) == "annulla":
        return _annulla(env, flags, say, ask)
    if _sub(flags) == "dimentica":
        return _dimentica(env, flags, say, ask)
    prova = PROVA_AFFARI_FLAG in flags
    p = _deal_pair(env, say, flags=flags)
    if p is None:
        return 1
    worlds = _deal_worlds(env, say)
    if worlds is None:
        return 1
    master, slave, names = worlds
    form = _form(flags)
    enabled, terms = _switches(prova)
    refused = appsync.deal_refusals(form, master, slave, p, p.a, p.b, enabled, terms)
    if refused:
        for line in _deal_lines(refused, names, prova, p.a, p.b):
            say(line)
        return 1
    try:
        deal = appsync.deal_of(form, master, slave, p.a, p.b, p.next_deal)
    except SyncError as e:
        say(appsync.refusal_text(("sync_error", (str(e),)), names))
        return 1
    return _record(env, p, deal, names, flags, say, ask, prova)


def _riscatto(env: Env, flags, say, ask, clock) -> int:
    """`riscatto <n>`: the exercise of the buy option of the `done` loan `n`, recorded as
    the window's «Esercita il riscatto» (`appsync.option_refusals`, R51)."""
    prova = PROVA_AFFARI_FLAG in flags
    p = _deal_pair(env, say, flags=flags)
    if p is None:
        return 1
    worlds = _deal_worlds(env, say)
    if worlds is None:
        return 1
    master, slave, names = worlds
    enabled, terms = _switches(prova)
    deal, refused = appsync.option_refusals(_value(flags, "@0"), master, slave, p, p.a, p.b,
                                            enabled, terms)
    if refused or deal is None:
        for line in _deal_lines(refused, names, prova, p.a, p.b):
            say(line)
        return 1
    return _record(env, p, deal, names, flags, say, ask, prova)


def _annulla(env: Env, flags, say, ask) -> int:
    """`affare annulla <n>` (R43 part 2): a `new` deal removed, its number retired; refused
    while a write waits for its check (`cancel_pending`), for a deal past `new`
    (`cancel_not_new`) or no such deal (`cancel_unknown`). No game needed."""
    number = _value(flags, "@0")
    p = _deal_pair(env, say, any_stop=False, flags=flags)   # a stop other than R53's: cancel, as the window
    if p is None:
        return 1
    if p.pending is not None:
        say(synctext.cancel_refusal("cancel_pending", number))
        return 1
    try:
        new = pair.cancel_deal(p, number)
    except ValueError as e:
        code = str(e)
        say(synctext.cancel_refusal(code, number) if code in ("cancel_not_new", "cancel_unknown")
            else synctext.finding(gate.Finding("sync_error", gate.STOP, (code,)), _names(env.cfg)))
        return 1
    names = _names(env.cfg)
    deal = next(d for d in p.deals if d.number == number)
    say(appsync.deal_line(deal, p.deals, names))
    if YES_FLAG not in flags and _answer(ask, ASK_PROMPT) != YES_ANSWER:
        say(restoredump.CANCELLED)
        return 1
    if not _save_pair(new, env, say):
        return 1
    say(synctext.deal_event("deal_cancelled", number, deal.player, names))
    return 0


def _forget_names(env: Env) -> synctext.Names:
    """The names of the forget's texts: the players' from the photographs that read (the game is
    not read: it may be closed during the hold)."""
    blocks = []
    for role in ("master", "slave"):
        try:
            found = env.snaps.load(role)
        except Exception:
            continue
        if found is not None:
            blocks.append(found[0])
    try:
        return _names(env.cfg, *blocks)
    except Exception:
        return _names(env.cfg)


def _dimentica(env: Env, flags, say, ask) -> int:
    """`affare dimentica [--si]` (Part 14-4; OPEN-2, the owner's decision of 05/12, option 1): the
    window's «Dimentica gli affari» - only while the pair is held by an unknown restore
    (`deals_unknown`, R53; FORGET_NOT_HELD otherwise); the question naming every deal, then (yes,
    or `--si`) the deals go from coppia.json only (`pair.forget_deals`, remembered by the newest
    copy listed), one `deal_forgotten` line each. The mutex, a pair file held or not readable and
    a pair made for other settings (F-6) are refused before (`run`, `_guarded`, `_load`). No game
    needed; the saves, the stores, the photographs and the copies are not touched."""
    p = _load(env, say)
    if p is None:
        return 1
    if p.blocked != pair.DEALS_UNKNOWN:
        say(synctext.FORGET_NOT_HELD)
        return 1
    listed = appsync.backup_numbers(env.backups)
    if listed is None:
        say(synctext.FORGET_NO_LIST.format(again=synctext.AGAIN_COMMAND))
        return 1
    names = _forget_names(env)
    say(synctext.forget_question(appsync.forget_items(p), names))
    if YES_FLAG not in flags and _answer(ask, ASK_PROMPT) != YES_ANSWER:
        say(restoredump.CANCELLED)
        return 1
    lines = appsync.forgotten_lines(p, names)
    try:
        pair.save(pair.forget_deals(p, max(listed, default=None), listed), env.pair_path)
    except OSError as e:
        say(synctext.forget_not_written(e, synctext.AGAIN_COMMAND))
        return 1
    for line in lines:
        say(line)
    return 0


_RUN = {"stato": _stato, "esegui": _esegui, "verifica": _verifica, "fotografa": _fotografa,
        "nascita": _nascita, "tabelle": _tabelle, "misura": _misura, "affare": _affare,
        "riscatto": _riscatto}


# the commands that take no mutex and write nothing (they read the pair through
# `pair.peek`); a later read-only one joins them. Every other command holds the mutex and
# refuses while the pair file is held or not readable (M-2)
_READ_ONLY = frozenset({"stato", "misura"})


def run(argv, *, env: Env, out, ask, clock) -> int:
    """0 done, 1 refused or failed, 2 wrong usage. `out(line)` prints a line, `ask(prompt)`
    reads an answer, `clock()` gives the wall-clock time of `auto.lock`."""
    parsed = _parse(argv)
    if parsed is None:
        out(USAGE)
        return 2
    command, flags = parsed
    if command in _READ_ONLY:
        return _guarded(command, flags, env, out, ask, clock)
    if _young(clock):
        out(restoredump.AUTO_RUNNING)
        return 1
    handle = _take(env)
    if handle is None:
        out(WINDOW_OPEN)
        return 1
    try:
        return _guarded(command, flags, env, out, ask, clock)
    finally:
        try:
            env.release(handle)
        except Exception:
            pass                           # nothing to do: the process ends with the command


def _guarded(command, flags, env: Env, out, ask, clock) -> int:
    """A command that holds the mutex first reads the pair file (`_load`): held or not
    readable now, its text and a refusal before anything is read from the game or
    written. `stato` and `misura` tell it themselves and go on (`pair.peek`).
    F-8 (marker review m-2): a flag of `_GATED` meets the gate here, once for every command
    (`_gate_ok` right after the pair is read; a command that takes no mutex is refused with
    such a flag), so a command that forgets its own gate fails closed."""
    gated = bool(_GATED & set(flags))
    if command in _READ_ONLY:
        if _GATED & set(flags) - _READ_ONLY_FLAGS:
            out(_not_marked(flags))
            return 1
    else:
        p = _load(env, out)
        if p is None:
            return 1
        if gated and not _gate_ok(p, flags, env, out):
            return 1
    return _RUN[command](env, flags, out, ask, clock)


def _take(env: Env):
    """The mutex handle, or None when it is taken or cannot be asked (fail closed)."""
    try:
        return env.acquire()
    except Exception:
        return None


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    try:
        cfg = config.load(CFG_PATH, APP_DIR)
    except fileio.Unreadable as e:         # F-5: never the default slots for a file that exists
        print(synctext.file_busy(e, synctext.AGAIN_COMMAND))
        return 1
    except config.Missing as e:            # F-6 (R82 (2)): never the defaults next to a pair
        print(synctext.config_stop(e, synctext.AGAIN_COMMAND))
        return 1
    mon = monitor.Monitor(cfg)
    try:
        try:
            store = backups.BackupStore(cfg.backup_dir, cfg.save_dir, (cfg.master.slot, cfg.slave.slot))
        except (OSError, ValueError) as e:
            print(START_FAILED % e)
            return 1
        env = Env(cfg=cfg, game=syncwrite.MonitorGame(mon),
                  snaps=snapshots.SnapshotStore(os.path.join(APP_DIR, "snapshots")),
                  predumps=predump.PreDumpStore(os.path.join(APP_DIR, "predump")),
                  backups=store, pair_path=PAIR_PATH,
                  written=pair.WrittenStore(os.path.join(APP_DIR, "sync")), poll=mon.poll,
                  region=mon.read_region, acquire=instance.acquire, release=instance.release)
        return run(argv, env=env, out=print, ask=input, clock=time.time)
    finally:
        mon.close()


if __name__ == "__main__":
    sys.exit(main())
