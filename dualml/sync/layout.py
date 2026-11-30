"""Block layout constants and offset formulas (docs/sync-reference.md).

Offsets are relative to the block base. Status in comments is the confidence the
reference gives: proven, seen once, inferred.
"""

# Player records, sec 1.1 (proven)
PLAYERS_OFF = 0x40
PLAYER_STRIDE = 0x17C
PLAYER_COUNT = 26475
PLAYER_CLUB_FIELD = 0xFC          # u32 club token (proven)

# Club records, sec 1.3 (proven)
CLUBS_OFF = 0xADF4CC
CLUB_STRIDE = 0x690
CLUB_COUNT = 731
CLUB_NAME_FIELD = 4               # NUL-ended, 46 bytes max (proven)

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
FLAG_PLAYED = 0x40
FLAGS_UNPLAYED = 0x20
FLAGS_PLAYED = 0x60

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
RECORD_HOME = 0x00                # u32, 0xFFFFFFFF = not decided
RECORD_AWAY = 0x04                # u32
RECORD_NUMBER = 0x08              # u16 match number
RECORD_NUMBER_PAD = 0x0A          # u16 0xFFFF
RECORD_COMP = 0x0C                # u16
RECORD_POSITION_ROUND = 0x0E      # u16 (position << 6) | round
NO_TOKEN = 0xFFFFFFFF
LEAGUE_MIN_RECORDS = 30           # a league: >= 30 records of the club (proven, lpsync.py)

# Team sheets, sec 1.7 (proven)
SHEET_OFF = 0x0C4CA1C
SHEET_STRIDE = 0x258

# Copy ranges, sec 1.8 / 1.9 (proven)
TAIL = (0x1642A30, 0x1880000)
FORMATION = (0x0CB7000, 0x0CB8000)
POINTER = (0x1877070, 0x1877078)
DATE_UNIT = (0x1642A2C, 0x1642A38)

# Date and user club, sec 1.9.1 (proven)
DATE_OFF = 0x1642A34              # date4
USER_CLUB_OFF = 0x1642A3C         # u32; 0xFFFFFFFF = main-menu template

# Per-day calendar of the user club, sec 1.9.2 (proven)
DAYCAL_OFF = 0x1642A40
DAYCAL_ENTRY = 0x10
DAYCAL_COUNT = 365
DAYCAL_EMPTY = bytes.fromhex("FFFFFFFF" "37000000" "03000000" "FFFFFFFF")

CLUB_INDEX_MASK = 0x3FFF


def player_off(slot: int) -> int:
    return PLAYERS_OFF + slot * PLAYER_STRIDE


def club_off(token: int) -> int:
    return CLUBS_OFF + (token & CLUB_INDEX_MASK) * CLUB_STRIDE


def detail_off(number: int) -> int:
    return DETAIL_OFF + number * DETAIL_STRIDE


def sheet_off(token: int) -> int:
    return SHEET_OFF + (token & CLUB_INDEX_MASK) * SHEET_STRIDE


# --- Task 9: turns ---

# Agenda, sec 1.9.4 (proven): 12 month blocks x 16 entries, August first
AGENDA_OFF = 0x182157C
AGENDA_ENTRY = 0x20
AGENDA_MONTHS = 12
AGENDA_MONTH_ENTRIES = 16
AGENDA_COUNT = AGENDA_MONTHS * AGENDA_MONTH_ENTRIES   # 192, end 0x1822D7C
AGENDA_END = 0x1822D7C
AGENDA_KIND = 0x00                # u32: 1, 4, 7 matches; 0x0E non-match stop; 0 + year 0xFFFF = empty
AGENDA_DATE = 0x04                # date4 (proven)
AGENDA_NUMBER = 0x08              # u32 match number (proven)
AGENDA_COMP = 0x0C                # u32 competition (proven)
AGENDA_ROUND = 0x10               # u32 round (seen once)
AGENDA_OPPONENT = 0x18            # u32 opponent token (proven)
AGENDA_EXTRA = 0x1C               # u32: for kind 0x0E, which stop (proven)
AGENDA_KIND_STOP = 0x0E
AGENDA_EMPTY_YEAR = 0xFFFF

# Fixed stop dates of the next-stop predictor, sec 5 (measured): (month, day) of the
# current calendar year, and of the next calendar year
STOP_DAYS_THIS_YEAR = ((6, 30), (7, 1), (8, 27), (8, 31), (12, 31))
STOP_DAYS_NEXT_YEAR = ((1, 1),)
