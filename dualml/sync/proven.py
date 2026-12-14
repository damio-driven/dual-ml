"""The switches of the features built but not yet proven on the real game.

A feature written on the game once (by a spike tool) is built, tested and
runnable from `syncstep` with an acceptance-only flag; the window uses it only
when its switch here is on. Every switch the window reads is off until the
acceptance check named next to it has passed (`PROBED_DEALS` is read by the
acceptance flag only, and is full). Each change of a switch is one commit.

Who may change a switch:

- `TABLE_COPY`, `SEASON_CHANGE`, `PROBED_DEALS`, `DEAL_TERMS` and `B_MARKET` change
  only on the user's word.
- `DEAL_KINDS` gains a function under the user's standing go-ahead of 03/12
  (Decision 7 of Phase 3): its on-game check passed cleanly, the controller
  reports to the user what was seen, and probes P-10 (cards and suspensions
  after a move) and Q-B (overwriting a market row) have run first. At the
  slightest doubt the function stays off and the user decides. The full list
  of functions on and off goes to the user at the end.

The switches:

- `TABLE_COPY`: the window copies the master's league tables, scorers and
  assists into the slave with the transplant (the chain's stage `TABLES`).
  Acceptance checks T-1 (the copy after a transplant: `syncstep esegui`,
  `syncstep tabelle --prova-tabelle`, save, reload, `syncstep verifica`) and
  T-2 (a matchday played on top of the copy); T-3 is the turning on. On since
  13/12/2026 on the owner's word (session 26, S2: T-1 and T-2 seen; M-4 not seen).
- `DEAL_KINDS`: the deal functions between the two user clubs the window
  writes (`deals.FUNCTIONS` names). The window writes a recorded deal only
  when its function is in `DEAL_KINDS`. The check of each function:
  `sale_ab` D-1, D-6; `sale_ba` D-2; `swap` D-3; `loan_ab_1231` and
  `option_owner_a` D-4; `loan_ba_1231` and `option_owner_b` D-5;
  `loan_ab_0630` and `loan_ba_0630` D-8 (after S-2 and `SEASON_CHANGE`);
  `loan_ab_jan_1y` and `loan_ba_jan_1y` D-10, run last. D-7 covers a full
  short table; D-12 repeats the checks on a Roma + Wrexham pair before the
  user plays.
- `PROBED_DEALS`: the functions whose write recipe has run on the game at
  least once (by a spike tool). `syncstep esegui --prova-affari` writes only
  these, on copies (ruling R42, wired by Tasks 13-14).
- `DEAL_TERMS`: the terms of an offer (`deals.TERMS`) the window writes. No
  write recipe: Task 14a blocked, probes P-8, P-9; then check D-9.
- `SEASON_CHANGE`: the transplant across the season change (Task 16), after
  check S-2 (`syncstep esegui --prova-stagione` on a test pair: the carry of the slave's agreement
  players into the master, the slave's season step with the tables, the master leg of a
  different-league pair and its league check; T14). It is turned on only with `TABLE_COPY`
  already on (the walked order copied the tables at 30/06 and at the change).
- `CLASH_LEG_ACCEPT` (F-3 [Q2-A], ruling R96, owner's choice A2 of R137 (1)): after
  a direct clash, a match of club B against a third club that the master's game
  simulated in the days it made by itself after the clash (P3) is accepted as
  simulated: the turn rule gives the slave's jump with those numbers, and the
  slave's step runs the loop with the core's flag `accept_ai_played` and asks
  (`clash_leg_b_match`). This is the one product use of that flag on a written
  block (the integration plan otherwise forbids it). Off, P3 is the named stop
  `clash_leg_b_match`. It changes only on the user's word, after the game check
  of F-3 design sec 2.8.5 (`syncstep esegui --prova-partita-simulata` on a test
  pair, session S1); one commit per change.

- `B_MARKET` (ruling R167, M6 review D3): the master's step at one date carries club B's
  deals with third clubs made in the slave (`market.carry`: the record, the AI clubs'
  lists and line-ups). The append to an AI club's list has never run on the game. Off,
  that step stops `b_market_not_proven` with nothing written (the note
  `b_market_waiting` still comes while the master is behind). It changes only on the
  user's word, after the game check of b-market-design.md sec 5 (`syncstep esegui
  --prova-mercato` on a test pair, session M7); one commit per change. Turned on by the
  owner's word of 14/12/2026 after the on-game check M7 (stage 27, ruling R175) passed.

Pure: this module imports nothing.
"""

TABLE_COPY = True
DEAL_KINDS: frozenset[str] = frozenset()
PROBED_DEALS: frozenset[str] = frozenset({
    "sale_ab", "sale_ba", "swap", "loan_ab_1231", "loan_ab_0630", "loan_ba_1231",
    "loan_ba_0630", "loan_ab_jan_1y", "loan_ba_jan_1y", "option_owner_a", "option_owner_b"})
DEAL_TERMS: frozenset[str] = frozenset()
SEASON_CHANGE = False
CLASH_LEG_ACCEPT = False
B_MARKET = True
