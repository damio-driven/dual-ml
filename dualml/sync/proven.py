"""The switches of the features built but not yet proven on the real game.

A feature written on the game once (by a spike tool) is built, tested and
runnable from `syncstep` with an acceptance-only flag; the window uses it only
when its switch here is on. Every switch is off until the acceptance check
named next to it has passed, and is turned on only on the user's word, one
commit:

- `TABLE_COPY`: the window copies the master's league tables, scorers and
  assists into the slave with the transplant (the chain's stage `TABLES`).
  Acceptance checks T-1 (the copy after a transplant: `syncstep esegui`,
  `syncstep tabelle --prova-tabelle`, save, reload, `syncstep verifica`) and
  T-2 (a matchday played on top of the copy); T-3 is the turning on.
- `DEAL_KINDS`: the deal functions between the two user clubs the window
  writes (Task 10 names them); each function after its own check D-1 ... D-11.
- `SEASON_CHANGE`: the transplant across the season change (Task 16), after
  check S-2.

Pure: this module imports nothing.
"""

TABLE_COPY = False
DEAL_KINDS: frozenset[str] = frozenset()
SEASON_CHANGE = False
