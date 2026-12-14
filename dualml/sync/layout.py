"""Block layout constants and offset formulas (docs/sync-reference.md).

Offsets are relative to the block base. Status in comments is the confidence the
reference gives: proven, seen once, inferred.
"""

# Player records, sec 1.1 (proven)
PLAYERS_OFF = 0x40
PLAYER_STRIDE = 0x17C
PLAYER_COUNT = 26475
PLAYER_ID = 0x00                  # u32 player id (proven)
PLAYER_CLUB_FIELD = 0xFC          # u32 club token (proven)
# u32 just before P(slot), in the bytes the player owns (player_own_range): his squad
# word, slot | high word << 16. Every squad entry the game writes is the record word of
# its slot, and the game's own moves write it in the new club's list, not the old
# entry's word (measured in dumps, F-9: 0 differences outside the spike's and the
# product's undo in stages 6, 7, 13, 19, 21; stage 13 Ciocci to Udinese 10/08/2027).
# The high word is one value per career, on slots 19392-26474 only, 0 elsewhere: 0xE6FC
# in the Roma career of stages 1-19, 21, 22, 0xE656 in stage 20's, 0xE6E3 in stage 7's
# career E; never seen changing through play, a save or a load (F-9 review). No code
# names a value. The game keys the player's user-table rows with this word too (F-10)
PLAYER_SQUAD_WORD_REL = -4
# u8 volatile at load, excused as a whole byte after a reload (sec 6): bits 6-7 per the
# reference (proven), bits 3-5 seen changing instead after a date jump (175 players).
# Not the same byte as PLAYER_FLAGS (+0x10C, the transfer / loan / release flags)
PLAYER_FLAGS_REL = 0x113
# Fields of a deal between the two user clubs, sec 2.1 (proven): u32 wage in MONEY_UNIT,
# u32 previous club / owner of a loan, date4 joined, date4 loan end (FF FF 00 00 = none),
# date4 contract end
PLAYER_WAGE = 0x12C
PLAYER_PREV_CLUB = 0x130
PLAYER_JOINED = 0x138
PLAYER_LOAN_END = 0x13C
PLAYER_CONTRACT_END = 0x108
# Ruling R151 (owner, 10/12/2026; stage 24 D-a, Pisilli): while a loan between the two user
# clubs lasts, the lending club's world owns the loaned player's contract end and wage
# (A -> B: the master's; B -> A: the slave's). Half-open record ranges; a renewal changes
# these two fields only (stage 24, m7 -> m8, besides the daily bytes)
LOAN_OWNED = ((PLAYER_CONTRACT_END, PLAYER_CONTRACT_END + 4), (PLAYER_WAGE, PLAYER_WAGE + 4))
# u8 flags, sec 2.1 (proven): bits 0-5 the transfer / loan / release flags, bits 6-7 the
# appearances (PLAYER_TIME_MASKS). Not the same byte as PLAYER_FLAGS_REL (+0x113, volatile)
PLAYER_FLAGS = 0x10C
PLAYER_LOAN_FLAG = 0x11A          # u8, 1 = on loan; the contracts screen reads it (proven, sec 2.1; stage 8 sec 4)
# F-12 (R120 S1): "on loan" is bit 0 of PLAYER_LOAN_FLAG (`loan_marked`). Measured (16 dump
# folders, 1,959,150 records): all 12,920 records with a loan end and an owner at +0x130
# hold 1, 3, 5 or 7 (1,314 hold 3, 5 or 7); off loan bit 0 is clear in every game-made record
# (one exception, stage 8's Morucci, the spike's option recipe). A game loan return never
# leaves bit 0, but often leaves other bits (F-12 review S-1, R125; 4,793 same-world dump
# pairs): on the loan's end date 3,565 of 3,568 returns leave 0; a loan cut short leaves 2, 4
# or 6 in 1,402 of 1,481 distinct loans (mostly 6); and the owner lists players after a return
# at its usual rate (off loan bit 1 ~25 %, bit 2 ~18 %; stage 18's Mannini holds 6 on 03/01).
# Bit 2 = the loan list (set the day before 83 % of 12,045 loan starts, against ~18 %); bit 1
# unknown from the data (sync-reference: the transfer list, stage 5 screens); bit 3 only off
# loan. The product reads bits 1-3 only in `gate._LOAN_FIELDS`' whole-byte equality, and
# writes them only by whole-byte copies (`MOVE_FIELDS`, `return_b`); a deal writes the byte
# whole (1 at a loan, 0 at an option). False puts back the test before F-12: on loan only
# with 1, ended only with 0 (`loan_cleared`)
LOAN_MARK_BIT0 = True
# u8 that the spike's deal writes or-ed with 0x40 (sale) and 0x41 (loan out): measured
# (stage 8, tools\dlwrite.py), meaning unknown; written only as the once-run recipe
PLAYER_DEAL_BYTE = 0x117
# The codes a deal between the two user clubs or-s into the record, as the spike's recipe
# did (tools\dlwrite.py do_sell, tools\dealwrite.py do_buy; measured in the stage-8 and
# stage-18 written dumps; meanings unknown, written only as that recipe ran on the game):
# into PLAYER_FLAGS (+0x10C) at every move between the clubs (measured)
PLAYER_FLAGS_DEAL = 0x30
# into PLAYER_DEAL_BYTE (+0x117) at a sale A -> B and at a loan out A -> B; nothing at
# B -> A (measured)
DEAL_BYTE_SALE = 0x40
DEAL_BYTE_LOAN = 0x41
# PLAYER_LOAN_END (date4) of a player on no loan, FF FF 00 00 (proven, sec 2.1; the
# recipe's NOLOAN, tools\dlwrite.py)
LOAN_END_NONE = bytes.fromhex("FFFF0000")
# Competition entries of the player record, half-open record range: 15 entries of 4 bytes,
# u16 competition code then u16 value, little-endian (measured in dumps, offline-6-report.md
# sec 1-3). Read by `deals.club_entries`; never written from outside on the game (P-10)
COMP_ENTRIES = (0xC0, 0xFC)
# Entries 0-2 (+0xC0..+0xCB) are the player's own, the rest his current club's: measured
# (1 change in 417 AI moves, offline-6 sec 1); that the boundary is always 3 is inferred
COMP_OWN = 3
COMP_CARD_MASK = 0x003F           # bits 0-5 of a value count cards (seen once, stage 10 sec 3)
COMP_EMPTY = (0xFFFF, 0)          # empty entry FF FF 00 00 (measured, offline-6)
# Money: a stored amount x MONEY_UNIT = yen (proven)
MONEY_UNIT = 12500
BUDGET_OFF = 0x16ECC04            # i32 budget of the user club, in MONEY_UNIT (proven, sec 1.9.3)

# User club tables, sec 1.9.3: (start of row 0, stride, rows, rule). Each row starts with
# its key, u32 slot then u32 player id. Rules: "fill" = a newcomer takes the first free
# row, a leaver's row is reset in place; "status" = the row is kept, +STATUS_REL the
# status; "compact" = kept closed up in squad order (a newcomer appended, a leaver's row
# closed up); "short" = the short table, ruling R48 (`usertables.short_place`).
# Offsets and rules proven (sec 1.9.3), except: the short table's origin, measured in every
# dump (O-5, offline-5-report.md sec 1, 6; verified independently 03/12) - sec 1.9.3's
# 0x1674E38 is its row 6, and its 40 rows end where statistics row 0 begins;
# 0x16BF720 / 0x16E8E58 with 82 rows seen (stage 11 sec 7: free keys through row 81 in four
# dumps; the game used up to row 76, offline-5 sec 6). Rows 72-81 were never written from
# outside: the spike tools stopped at 72 (never port that bound). 0x16EE864 measured.
# 0x17B5AB4: 40 rows as the plan; offline-5 infers 64 (rows 40-63 held no key in 15 dumps
# read 03/12): never read or written past 40
USER_TABLES = ((0x1674DA8, 0x18, 40, "short"), (0x1675168, 0x2C, 69, "fill"),
               (0x16BF720, 0x170, 82, "fill"), (0x16E8E58, 0xC0, 82, "fill"),
               (0x16EE864, 0x34, 40, "fill"), (0x1719B94, 0x15FC, 40, "fill"),
               (0x17B5AB4, 0x10, 40, "status"), (0x181C1C0, 0x18, 40, "fill"),
               (0x1872FB0, 0x6C, 40, "compact"), (0x187458C, 0x6C, 40, "compact"),
               (0x1875B68, 0x6C, 40, "compact"))
SHORT_TABLE = 0x1674DA8           # the short table, 40 rows of 0x18 (measured, every dump: O-5)
STATS_TABLE = 0x1675168           # statistics table; a newcomer's row is zeroed (proven offset, sec 1.9.3)
CONTRACTS_TABLE = 0x181C1C0       # contracts: key, 8 x 0, date4, 4 x 0 as the tools wrote it (proven offset)
ROW_FREE_KEYS = ((0xFFFF, 0), (0, 0))   # keys of a free row; the first one the game's (proven)
# Status table: u8 at row +STATUS_REL; bought, loaned in, left (sold / exchanged), empty row (proven)
STATUS_REL = 0x0C
STATUS_BOUGHT, STATUS_LOAN_IN, STATUS_LEFT, STATUS_EMPTY = 0xC1, 0xC2, 0xC3, 0xC7
# A player's own rows, which travel with him (stage 11 sec 10): (table, body start, body
# end) relative to the row: development, history, training points (proven offsets; the copy
# run B -> A once, stage 18 sec 3.1, screens equal: seen once)
OWN_ROWS = ((0x16BF720, 0x08, 0x170), (0x16E8E58, 0x08, 0xC0), (0x16EE864, 0x08, 0x34))
# +0x08 of a newcomer's short row, the rest of the body zero: the recipe that ran (stage 8,
# real rows of the table, held: seen). The game gave 0x1E to a loan in and 0x28 to a buy
# (dump, three cases, offline-5 sec 2); the recipe's value stays
NEWCOMER_SHORT = 0x1E
# Record boundary, sec 1.2 (stage 11, seen on screen: 150/150 ability values of 6 players,
# and the club-B return of two switches): the last 0x2D bytes of the stride of slot s,
# P(s)+0x14F..+0x17B, are player s+1's (his 25 ability values and his current age).
# Player s owns P(s)-0x2D .. P(s)+0x14E: P(s-1)+0x14F..+0x17B, then P(s)+0x000..+0x14E
# (`player_own_range`). A "record offset" rel >= PLAYER_NEXT_REL of player s is the byte
# P(s) + rel - PLAYER_STRIDE, in the stride before.
PLAYER_NEXT_REL = 0x14F           # first byte of the stride of slot s that is player s+1's
PLAYER_NEXT_SIZE = PLAYER_STRIDE - PLAYER_NEXT_REL   # 0x2D
# Change classes of the player record, sec 2.1 (offline-1 item 1); half-open ranges
# relative to the record, as record offsets of the player who owns the bytes (offsets
# from +0x14F on lie in the stride before, record boundary above). Read only: they
# choose which bytes a comparison leaves out, never what is written.
# Bytes that differ for club B between the two worlds at the same date: form +0x10E
# (proven, measured), +0x113 (volatile, proven), condition +0x116 (inferred meaning,
# measured dynamics). Measured on golden loop_same_date_diff_r3: 11 records, only these
PLAYER_DAILY = ((0x10E, 0x10F), (0x113, 0x114), (0x116, 0x117))
# Every class `b` / `d` field plus the per-competition counters +0xC0-+0xFB (proven
# written, inferred meaning): +0x100 national team (inferred), +0x10D appearances high
# byte and +0x10E-+0x10F (proven / inferred), +0x113, +0x116-+0x119 (inferred /
# measured), +0x120-+0x125 (seen once / inferred), +0x14F-+0x168 abilities and the
# yearly byte (inferred / seen once). Left: class `a` and `c` (club, contract end,
# flags bits 0-5, +0x11A, wage, previous club, joined, loan end) and +0x16E (rare)
PLAYER_TIME = ((0xC0, 0xFC), (0x100, 0x104), (0x10D, 0x110), (0x113, 0x114), (0x116, 0x11A),
               (0x120, 0x126), (0x14F, 0x169))
# (offset, bits not compared): appearances, bits 6-7 of +0x10C (proven); bits 0-5 are
# the transfer / loan / release flags, class c, compared
PLAYER_TIME_MASKS = ((0x10C, 0xC0),)
# Record ranges an undo of an AI move restores (sec 4.h step 1), half-open: the history
# pairs +0xC0-+0xFB, the club +0xFC, the contract end +0x108, the loan / list byte +0x11A,
# wage, previous club / owner, joined and loan end +0x12C-+0x13F. Each field proven
# (sec 2.1); the undo run on the game in stages 8, 12 and 13
MOVE_FIELDS = ((0xC0, 0xFC), (0xFC, 0x100), (0x108, 0x10C), (0x11A, 0x11B), (0x12C, 0x140))

# Club records, sec 1.3 (proven)
CLUBS_OFF = 0xADF4CC
CLUB_STRIDE = 0x690
CLUB_COUNT = 731
CLUB_NAME_FIELD = 4               # NUL-ended, 46 bytes max (proven)
SQUAD_LIST_REL = 0x14C            # 40 x (u32 slot, u32 id) (proven)
SQUAD_MAX = 40
SQUAD_ENTRY = 8
SQUAD_SLOT_MASK = 0xFFFF         # the slot is the low u16 of the entry's first u32; high word seen non-zero for 638 entries (sec 1.3, stage 13 sec 5) (proven)
SQUAD_FREE = (0xFFFF, 0)          # free entry (slot, id) (proven)
SQUAD_COUNT_REL = 0x426           # u8, valid entries; the load reads only this many (proven)
SHIRTS_REL = 0x29A                # 40 x u16 shirt numbers, parallel to the squad list (proven, sec 1.3); 0 = none
SHIRT_MAX = 99                    # highest shirt number given to a newcomer; the lowest-free rule is inferred (sec 4.h, 4.i), used only as the recipe did on the game
# Copy unit of a club-B copy, half-open ranges: squad list + user markers gap
# excluded, shirt numbers and unknowns up to the stat slots, squad count (proven)
SQUAD_PARTS_REL = ((0x14C, 0x28C), (0x294, 0x2EC), (0x426, 0x427))
# Never copied: user markers (proven as overlay, meaning inferred)
USER_MARKERS_REL = ((0x28C, 0x294), (0x41C, 0x420))
# Stat slots, sec 1.3 / 2.2: league (proven), national cup (seen once), continental (seen once)
STAT_SLOTS_REL = (0x2EC, 0x300, 0x314)
STAT_SLOT_SIZE = 0x14
STAT_NONE = 0xFFFF                # competition code of an unused slot
STAT_HEAD_FORMAT = "<HBBBBBB"     # comp, points, played, won, drawn, lost, away wins (proven)
STAT_GOALS_REL = 0x08             # 3 x u32: goals for, against, away goals for (proven)
STAT_GOALS_FORMAT = "<III"
STAT_POINTS_REL = 0x02            # first byte after the comp code; rewritten with the rest
STAT_COUNTS_FORMAT = "<BBBBBB"    # at STAT_POINTS_REL: points, played, won, drawn, lost, away wins
STAT_COUNT_MAX = 0xFF             # largest value of a u8 count
POINTS_WIN = 3                    # computed rule, sec 2.2 (proven)
POINTS_DRAW = 1

# Detail records, sec 1.6 / 2.3 (proven)
DETAIL_OFF = 0xE9FF18
DETAIL_STRIDE = 0x254
DETAIL_SCAN_COUNT = (0x1600000 - 0xE9FF18) // 0x254   # 12,975, scan bound of tmtime.py
DETAIL_NUMBER = 0x00              # u32, valid when equal to the index (proven)
DETAIL_COMP = 0x04                # u16 (proven)
DETAIL_ROUND = 0x06               # u8 (proven)
DETAIL_FLAGS = 0x07               # u8: 0x20 unplayed, 0x60 played (proven; 0x50 seen once)
DETAIL_DATE = 0x08                # date4 (proven)
DETAIL_HOME = 0x14                # u32 token (proven)
DETAIL_AWAY = 0x18                # u32 token (proven)
DETAIL_HOME_GOALS = 0x1C          # u8 (proven)
DETAIL_AWAY_GOALS = 0x1F          # u8 (proven)
# u8 goals in extra time, home / away (seen on screen in 4 ties and in dumps in 8 ties,
# stage-10 sec 4). Read only (the goals a returned match is told with); +0x1E / +0x21
# are the shoot-out goals, not counted
DETAIL_HOME_EXTRA_GOALS = 0x1D
DETAIL_AWAY_EXTRA_GOALS = 0x20
FLAG_PLAYED = 0x40
# T11 h6 (stage 20, the S6 pair): the u16 at +0x12 of the detail record of an UNPLAYED qualifier match
# of a competition whose low byte is 0x29 (comps 0x429, 0x829, 0xC29, 0x1029, 0x1429, 0x1829): written
# 0x1D, the game's load rewrites it to 0x06 or 0x46 (8 of 8 records, only these values), a load-time
# value of its own. Read by `verify.unexpected_after_reload` only, to excuse exactly that.
DETAIL_QUALIFIER_HEADER = 0x12
DETAIL_QUALIFIER_COMP_LOW = 0x29
DETAIL_QUALIFIER_WRITTEN = 0x1D
DETAIL_QUALIFIER_RELOADED = (0x06, 0x46)
FLAGS_UNPLAYED = 0x20
FLAGS_PLAYED = 0x60
# Body of a detail record that a same-league reorder moves between two numbers:
# from the flags to the end; the head (number, competition, round) stays (sec 4.c, proven)
DETAIL_BODY_REL = (0x07, 0x254)
# Result part of a detail record (copy unit, sec 2.3, proven): the played bit
# FLAG_PLAYED of the flags plus these bytes (score and player entries to the end)
DETAIL_RESULT_REL = (0x1C, 0x254)

# Matchday array, sec 1.5 / 2.3 (proven)
MATCHDAY_OFF = 0x0D65F74
MATCHDAY_STRIDE = 0x208
MATCHDAY_END = 0x0E63DF4          # end of the scan; inferred (sec 1.5, after the 02/07 rebuild)
MATCHDAY_COMP = 0x00              # u32 header code; 0 or 0xFFFF = free slot
MATCHDAY_FREE_CODES = (0, 0xFFFF)
MATCHDAY_RECORDS = 0x04           # 16 records of 0x20
MATCHDAY_RECORD_STRIDE = 0x20
MATCHDAY_RECORD_COUNT = 16
MATCHDAY_TRAILER = 0x204          # u32: low byte = matches, top byte >> 2 = round
TRAILER_ROUND_BYTE_SHIFT = 24     # top byte of the trailer
TRAILER_ROUND_SHIFT = 2           # round index = top byte >> 2
RECORD_HOME = 0x00                # u32, 0xFFFFFFFF = not decided
RECORD_AWAY = 0x04                # u32
RECORD_NUMBER = 0x08              # u16 match number; then u16 0xFFFF, u16 competition
RECORD_SLOT = 0x0E                # u16 (position << 6) | round (proven, sec 2.3); read only
RECORD_POSITION_SHIFT = 6         # position of the record in its round = RECORD_SLOT >> 6 (proven)
# Bracket order: ties 2k and 2k+1 of a round (positions) feed record k of the next (seen,
# stage 12 sec 3.1: 5479/5480 -> 5495, 5481/5482 -> 5496, 5483/5484 -> 5497, 5485/5486 -> 5498).
# In a seeded round only one of the two exists (seen: Coppa Italia round 46 at positions
# 1, 6, 9..., play-off 0x55 round 46 at 1, 2): the seed is placed at the draw, the other
# side waits for its one feeder. A second leg has no array record and takes its first
# leg's feeders. Read only: it finds a record's feeders, never what is written
BRACKET_FEED = 2
# Pairing of a match record (home, away) that a same-league reorder swaps; the
# number, 0xFFFF, competition and (position << 6 | round) stay (sec 4.c, proven)
RECORD_PAIRING_REL = (0x00, 0x08)
NO_TOKEN = 0xFFFFFFFF
LEAGUE_MIN_RECORDS = 30           # a league: >= 30 records of the club (proven, lpsync.py)

# Competition codes, sec 2.6. National cups (proven): the only competitions whose
# next-round placement is written (Plan decision 9)
NATIONAL_CUPS = frozenset({0x17, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x35, 0x7A, 0x7B, 0x7C, 0x7D, 0x89, 0x8E})
FRIENDLY = 0x67                   # friendly (#10277): seen once, read only

# Competition membership / order lists, sec 1.4 (proven): a league's list is found by
# scanning this area in 4-byte steps for its member set (lpsync.py:order_off)
ORDER_SCAN = (0x0C13000, 0x0C36000)
ORDER_TOKEN = 4                   # u32 token per list entry

# Team sheets, sec 1.7 (proven)
SHEET_OFF = 0x0C4CA1C
SHEET_STRIDE = 0x258
SHEET_LIST_REL = 0x220            # squad-index list of a team sheet, to the entry end (proven)
SHEET_INDEX = 0x00                # u32 = club token & CLUB_INDEX_MASK, the entry's own index (proven)
USER_SHEET = 731                  # entry 731, one past the last club = the user formation (proven)
# Role bytes of a sheet (captain, takers), half-open ranges relative to the sheet entry: the
# 0x28..0x2D and 0x31 bytes after the list (inferred, sec 1.7). Written only as the recipe of
# sec 4.h / 4.i did on the game (run four times), never on their own
SHEET_ROLES_REL = ((0x248, 0x24E), (0x251, 0x252))
# A sheet's line-up, half-open, relative to the entry: the formation presets and tactics, the
# squad-index list and the role bytes, everything after the manager's head (index, manager id,
# name, the bytes up to +0x3C). In every golden block and the stage-27 pair a club's own entry
# and entry 731 for the same club differ before +0x40 only by the manager's head, and after it
# only where the user changed his tactics or list (inferred)
SHEET_LINEUP_REL = (0x40, SHEET_STRIDE)
XI = 11                           # the first 11 list entries are the starting XI (sec 1.7) (proven)
LIST_EMPTY = 0xFF                 # empty place of a squad-index list (proven)

# Copy ranges, sec 1.8 / 1.9 (proven)
TAIL = (0x1642A30, 0x1880000)
FORMATION = (0x0CB7000, 0x0CB8000)
POINTER = (0x1877070, 0x1877078)
DATE_UNIT = (0x1642A2C, 0x1642A38)

# Date and user club, sec 1.9.1 (proven)
DATE_OFF = 0x1642A34              # date4
DATE4_SIZE = 4                    # date4 = u16 year, u8 month, u8 day (sec 0)
YEAR_OFF = 0x1642A2E              # u16 year; no longer the rebuild's `Y` (that is the season of DATE_OFF, sec 1.9.2)
USER_CLUB_OFF = 0x1642A3C         # u32; 0xFFFFFFFF = main-menu template

# Time state, sec 1.9.5 (stage 19 analysis, D3; ruling R65). TIME_STATE_DATE_OFF: a date4
# of the time state; a jump transplant keeps the slave's, so it stays behind DATE_OFF
# (measured, stages 10, 13, 19). TIME_STATE_STOP_BYTE_OFF: a u8 of the current stop's
# record (meaning unknown; 0x1D during an advance); the game's load sets it to 0x1D when
# TIME_STATE_DATE_OFF differs from DATE_OFF (measured 4 of 4 loads). Read only
TIME_STATE_DATE_OFF = 0x1789488   # date4
TIME_STATE_STOP_BYTE_OFF = 0x17894AA
# u8 in the u32 list before the window flag 0x1789518: cleared (1 -> 0) by the game on load;
# set only in a live session after advancing the master (ruling R182, owner pair 14/12)
TIME_STATE_LIVE_FLAG_OFF = TIME_STATE_DATE_OFF + 0x88

# Per-day calendar of the user club, sec 1.9.2 (proven)
DAYCAL_OFF = 0x1642A40
DAYCAL_ENTRY = 0x10
DAYCAL_COUNT = 365
DAYCAL_EMPTY = bytes.fromhex("FFFFFFFF" "37000000" "03000000" "FFFFFFFF")
# Match entry: u16 number, u16 competition, u32 round, u32 leg (below), u32 user token (proven)
DAYCAL_ENTRY_FORMAT = "<HHIII"
# Entry +0x08 (the u32 after the round) = (detail record flags >> DAYCAL_LEG_SHIFT) &
# DAYCAL_LEG_MASK, the flags being the u8 at DETAIL_FLAGS of the match's detail record
# (not the matchday array): single match 2 (flags 0x20/0x60), first leg of a two-legged
# tie 0 (0x00/0x40), second leg 1 (0x10/0x50). Seen: 538 blocks of the spike dumps of
# stages 12, 13, 14 and 17, 23,541 entries, no exception (22,269 single, 636 first legs,
# 636 second legs); never yet written on the game by the product for a two-legged tie
DAYCAL_LEG_SHIFT = 4
DAYCAL_LEG_MASK = 0x3
DAYCAL_NUMBER_FORMAT = "<H"
DAYCAL_PLACEHOLDER = 0xFFFF       # number of a cup round not drawn yet; kept by rebuilds (proven)

# Agenda, sec 1.9.4: 12 months x 16 entries of 0x20, August first (proven)
AGENDA_OFF = 0x182157C
AGENDA_ENTRY = 0x20
AGENDA_COUNT = 12 * 16
# u32 kind: 1, 4, 7 matches, 0x0E non-match stop, 0 with year 0xFFFF empty. Seen in 3
# runs, kind meanings not settled (sec 7 item 39): read only as a filter, never written
AGENDA_KIND = 0x00
AGENDA_KIND_STOP = 0x0E           # non-match stop (seen in 3 runs)
AGENDA_DATE = 0x04                # date4 (proven)
AGENDA_EMPTY_YEAR = 0xFFFF        # year of an empty entry (seen in 3 runs)
AGENDA_NUMBER = 0x08              # u32 match number (proven)
AGENDA_COMP = 0x0C                # u32 competition (proven)
AGENDA_OPPONENT = 0x18            # u32 opponent token (proven)
AGENDA_EXTRA = 0x1C               # u32: for kind 0x0E, which stop (proven)
AGENDA_NO_MATCH_KINDS = (0, 0xFFFFFFFF)   # entries the agenda fix skips (sec 4.c step 6)
AGENDA_NO_COMP = 0xFFFF           # competition of a non-match entry, skipped (sec 4.c step 6)
AGENDA_COMP_MASK = 0xFFFF         # the u32 competition compared with a detail's u16 one

# Fixed stop dates of the next-stop predictor, sec 5 (measured): (month, day) of the
# current calendar year, and of the next calendar year
STOP_DAYS_THIS_YEAR = ((6, 30), (7, 1), (8, 27), (8, 31), (12, 31))
STOP_DAYS_NEXT_YEAR = ((1, 1),)
# Transfer deadline days (month, day): summer 31/08, winter 31/01 (sec 5 "Transfer
# window", inferred). A date jump out of one needs TIMESTATE (sec 1.9.5, sec 4.e:
# hang without it, seen once)
DEADLINE_DAYS = ((8, 31), (1, 31))
# Last days of a period (month, day) that a world lives itself, never jumped: 31/12
# (year change: +0x168 of every player, seen once), the transfer deadline days 31/01
# and 31/08 (inferred, as DEADLINE_DAYS). Read only
# plus (T12, Task 16): 28/06, the day the game evaluates the coach's season (the sacking box,
# seen six times, stages 12-20): the slave lives it itself, as in stage 17, and a jump across it
# is the gate's `jump_across`. It is no month's last day.
PERIOD_LAST_DAYS = ((12, 31), (1, 31), (8, 31), (6, 28))
# Season end (sec 5 predictor, measured: a fixed stop); the season change is not synced
SEASON_LAST_DAY = (6, 30)
# Transfer windows by date, ((first month, day), (last month, day)): summer, then winter
# (inferred, sec 5 "Transfer window"; read only)
WINDOWS = (((7, 1), (8, 31)), ((1, 1), (1, 31)))
# Loan end of a loan made in a window: (window, months) -> ((month, day) of the end, years
# after the deal's year). Summer: the game's own loan screens (stage 5 sec 1, shots5\c15:
# 6 months -> 31/12/2026, 1 year -> 30/06/2027 for a deal on 31/08/2026; seen). Winter:
# the game's own loan screens on 03/01/2027 (P-1, stage 18 sec 1, shots18\P1_loan6,
# P1_loan12: 6 months -> 30/06/2027, 1 year -> 31/12/2027; seen once)
LOAN_ENDS = {("summer", 6): ((12, 31), 0), ("summer", 12): ((6, 30), 1),
             ("winter", 6): ((6, 30), 0), ("winter", 12): ((12, 31), 0)}
# Contract end of a transfer: 31/08 of (the deal's year + years); seen in the summer (stage 5
# sec 1, stage 18 sec 2.1: 01/08/2026 + 1 -> 31/08/2027), seen once in January (stage 18
# sec 1: 03/01/2027 + 1 -> 31/08/2028, + 2 -> 31/08/2029). From the year of the deal's
# date, never from the season's start year: in January that would be one year short
CONTRACT_END = (8, 31)

CLUB_INDEX_MASK = 0x3FFF


def player_off(slot: int) -> int:
    return PLAYERS_OFF + slot * PLAYER_STRIDE


def loan_marked(value: int) -> bool:
    """The loan byte `value` (PLAYER_LOAN_FLAG) marks the player on loan: bit 0, or exactly
    1 when LOAN_MARK_BIT0 is False (read at each call)."""
    return value & 1 == 1 if LOAN_MARK_BIT0 else value == 1


def loan_cleared(value: int) -> bool:
    """The loan byte `value` shows no loan, as the game's loan return leaves it: bit 0
    clear, or exactly 0 when LOAN_MARK_BIT0 is False (read at each call)."""
    return value & 1 == 0 if LOAN_MARK_BIT0 else value == 0


def player_own_range(slot: int) -> tuple[int, int]:
    """Half-open range of the bytes player `slot` owns (record boundary, stage 11):
    P(slot) - 0x2D .. P(slot) + 0x14E, one run (the tail of the stride before, then
    the head of his own).

    Slot 0 has no stride before: the range starts at PLAYERS_OFF. The stage-11 report
    does not say what the 0x2D bytes before PLAYERS_OFF hold (nor where slot 0's
    abilities are), so they are never taken (clamped, not guessed). The tail of the
    last slot's stride, P(PLAYER_COUNT-1)+0x14F .. +0x17B, is in no player's range.
    The ranges of adjacent slots touch and never overlap.
    """
    return max(player_off(slot) - PLAYER_NEXT_SIZE, PLAYERS_OFF), player_off(slot) + PLAYER_NEXT_REL


def player_owner(off: int) -> int | None:
    """Slot of the player whose `player_own_range` holds byte `off`; None outside the
    record area and in the tail of the last slot's stride."""
    if not PLAYERS_OFF <= off < player_off(PLAYER_COUNT):
        return None
    slot = (off - PLAYERS_OFF + PLAYER_NEXT_SIZE) // PLAYER_STRIDE
    return slot if slot < PLAYER_COUNT else None


def club_off(token: int) -> int:
    return CLUBS_OFF + (token & CLUB_INDEX_MASK) * CLUB_STRIDE


def record_off(matchday_off: int, position: int) -> int:
    """Offset of the match record at `position` of the matchday at `matchday_off`."""
    return matchday_off + MATCHDAY_RECORDS + position * MATCHDAY_RECORD_STRIDE


def detail_off(number: int) -> int:
    return DETAIL_OFF + number * DETAIL_STRIDE


def sheet_off(token: int) -> int:
    return SHEET_OFF + (token & CLUB_INDEX_MASK) * SHEET_STRIDE


# Outside region, sec 3 (not part of the block). Base changes at every load; the region is found by size, then checked by magic.
REGION_SIZE = 0x3B0000            # exactly this size (proven); region of displayed tables
REGION_MAGIC_OFF = 0x08           # u32 (seen once)
REGION_MAGIC = 0x003AFFE0         # REGION_SIZE - 0x20 (seen once)
TABLE_BLOCK_OFF = 0x4660          # block k at TABLE_BLOCK_OFF + k * stride (proven, 34 addresses)
TABLE_BLOCK_STRIDE = 0x187C       # also the block size (proven)
TABLE_BLOCK_COUNT = (REGION_SIZE - TABLE_BLOCK_OFF) // TABLE_BLOCK_STRIDE   # whole blocks; derived
TABLE_HEADER_COMP = 0x00          # u16 match competition code (seen once)
TABLE_HEADER_YEAR = 0x02          # u16 season year (seen once)
TABLE_YEARS = (2000, 2200)        # plausible season years, half-open (inferred)
TABLE_BLOCKS_WRITABLE = 600       # blocks k >= 600 hold other records (seen once, sec 3); a bound on writes only
# Directory in front of the blocks (sec 3; seen, 5 master snapshots and a pair; read only): 100 entries of
# 0xB4 bytes from +0x10, each a u32 id and 2 season slots of 0x58 bytes: u32 id (0xFFFF = free), u32 season
# year, 20 u32 block indices (0xFFFFFFFF ends the list)
REGION_DIR_OFF = 0x10
REGION_DIR_ENTRY = 0xB4
REGION_DIR_COUNT = 100
REGION_DIR_SEASONS = 2
REGION_DIR_SEASON = 0x58          # size of a season slot; the first starts at entry +0x04
REGION_DIR_SEASON_YEAR = 0x04     # u32 within a season slot
REGION_DIR_SEASON_BLOCKS = 0x08   # first of the u32 block indices within a season slot
REGION_DIR_SEASON_BLOCK_COUNT = 20
REGION_DIR_FREE_ID = 0xFFFF
TABLE_ROWS_REL = 0x318            # current table (proven)
PREV_ROWS_REL = 0x6DC             # previous table, after its row count (seen)
SCORERS_REL = 0xAD8               # 40 rows (proven)
ASSISTS_REL = 0xE04               # 40 rows (proven)
SEASON_FIRST_MONTH = 7            # season year = year if month >= 7 else year - 1 (inferred)
SEASON_FIRST_DAY = (7, 1)         # the day the game stops at after a season change (seen 6 of 6, stage 20)
# T12, Task 15 (light): the sacked flag of the user coach's club spell. Not in the reference;
# read only. Bit 0x80 set in the six sackings of stages 12-16 and in every 20c/20k sacked world
# (dump), clear in the kept worlds (stage 17 at 28/06 and 30/06; stage 20 `e_M_0630`,
# `k_M_obs_0630`). The only product use: the stop that ends the pair, before any region read.
SPELL_SACKED_OFF = 0x17B579B
SPELL_SACKED_BIT = 0x80
# T13, Task 17 (for Task 18a): the league level of the four pairs of leagues between which
# clubs moved at the 2027 season change, 1 = the higher. Read from the stage-20 dumps, not
# assumed: in `e_M_0630` -> `e_M_0701` (and the slave's `e_S_0630_synced` -> `e_S_0701`) the
# clubs that went 0x11 -> 0x4F were those of final places 18, 19, 20 of 0x11, and those that
# went 0x4F -> 0x11 places 1, 2, 6 of 0x4F; the same for 0x12 / 0x52 (18-20; 1, 2, 6),
# 0x13 / 0x50 (18-20; 1, 2, 5) and 0x14 / 0x51 (17, 18; 1, 2). A league not listed is not
# a league DualML has seen move clubs: Task 18a stops `season_case_unseen`.
LEAGUE_LEVEL = {0x11: 1, 0x12: 1, 0x13: 1, 0x14: 1, 0x4F: 2, 0x50: 2, 0x51: 2, 0x52: 2}
# Task 18a: the promotion play-off competitions seen (created 12/06 and 13/06, each world plays
# its own, stage 20c): a club that is a member of one in its own world ends the pair (Q2 = A)
PLAYOFF_COMPS = (0x53, 0x55)
# Q5 = B (owner, 06/12): the generic objective reminder starts at this many league matches left
SACKING_WARN_LEFT = 8


def table_block_off(index: int) -> int:
    return TABLE_BLOCK_OFF + index * TABLE_BLOCK_STRIDE
