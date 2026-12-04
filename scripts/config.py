"""Central configuration for the NBA Lock-In data pipeline.

All values that a maintainer may reasonably want to change live here or in the
JSON files under ``config/``.  The scoring weights mirror the league's Sleeper
settings (league 1417917808020361216) and the written specification.
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
CONFIG_DIR = ROOT / "config"
LOG_DIR = ROOT / "logs"

# ---------------------------------------------------------------------------
# League / season
# ---------------------------------------------------------------------------
LEAGUE_ID = os.getenv("SLEEPER_LEAGUE_ID", "1417917808020361216")
# The team the user follows.  Sleeper stores this as the account display name.
OWNER_DISPLAY_NAME = os.getenv("LOCKIN_OWNER", "iamgm")

USER_TZ = "Asia/Hong_Kong"
NBA_TZ = "America/New_York"

# ---------------------------------------------------------------------------
# Metric definitions
# ---------------------------------------------------------------------------
HIT_RATE_WINDOW = 20          # last N player games for hit-rate samples
WEEKLY_GAMES = 3.5            # Lock-In weekly benchmark from the spec
SMALL_SAMPLE_GAMES = 8        # fewer than this => show a small-sample flag
RECENT_WINDOWS = (7, 14)      # calendar-day windows (ET game dates)
LAST_GAMES_DETAIL = 10        # rows shown in the expandable game log

# ---------------------------------------------------------------------------
# Network / cache
# ---------------------------------------------------------------------------
REQUEST_TIMEOUT = 30
REQUEST_RETRIES = 3
RETRY_BACKOFF = 1.5
MAX_WORKERS = int(os.getenv("LOCKIN_MAX_WORKERS", "6"))
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 nba-lockin/1.0"
)

# Keep the cache bounded if a season unexpectedly contains a huge number of
# games.  The current NBA regular season is ~1,230 games; 2,000 is a safety
# ceiling, not an expected value.
MAX_CACHE_GAMES = 2000

# ---------------------------------------------------------------------------
# Scoring (must stay in sync with the league settings)
# ---------------------------------------------------------------------------
SCORING = {
    "pts": 0.5,
    "tpm": 0.5,
    "reb": 1.0,
    "ast": 1.0,
    "stl": 2.0,
    "blk": 2.0,
    "to": -1.0,
    "tf": -2.0,
    "ff": -2.0,
    "dd": 1.0,
    "td": 2.0,
    "bonus_pt_40p": 2.0,
    "bonus_pt_50p": 2.0,
    "bonus_ast_15p": 2.0,
    "bonus_reb_20p": 2.0,
}

ZERO_WEIGHT = [
    "FGM", "FGA", "FG Missed", "FTM", "FTA", "FT Missed", "3PA", "3P Missed",
    "OREB", "DREB", "Personal Foul", "Plus/Minus",
]

# ---------------------------------------------------------------------------
# Team name normalisation
# ---------------------------------------------------------------------------
# ESPN uses several abbreviations that differ from Sleeper / NBA.com.
ESPN_ABBR_TO_SLEEPER = {
    "GS": "GSW",
    "NO": "NOP",
    "NY": "NYK",
    "SA": "SAS",
    "UTAH": "UTA",
    "WSH": "WAS",
}

ESPN_NAME_TO_SLEEPER = {
    "Atlanta Hawks": "ATL",
    "Boston Celtics": "BOS",
    "Brooklyn Nets": "BKN",
    "Charlotte Hornets": "CHA",
    "Chicago Bulls": "CHI",
    "Cleveland Cavaliers": "CLE",
    "Dallas Mavericks": "DAL",
    "Denver Nuggets": "DEN",
    "Detroit Pistons": "DET",
    "Golden State Warriors": "GSW",
    "Houston Rockets": "HOU",
    "Indiana Pacers": "IND",
    "LA Clippers": "LAC",
    "Los Angeles Clippers": "LAC",
    "Los Angeles Lakers": "LAL",
    "Memphis Grizzlies": "MEM",
    "Miami Heat": "MIA",
    "Milwaukee Bucks": "MIL",
    "Minnesota Timberwolves": "MIN",
    "New Orleans Pelicans": "NOP",
    "New York Knicks": "NYK",
    "Oklahoma City Thunder": "OKC",
    "Orlando Magic": "ORL",
    "Philadelphia 76ers": "PHI",
    "Phoenix Suns": "PHX",
    "Portland Trail Blazers": "POR",
    "Sacramento Kings": "SAC",
    "San Antonio Spurs": "SAS",
    "Toronto Raptors": "TOR",
    "Utah Jazz": "UTA",
    "Washington Wizards": "WAS",
}

SLEEPER_TEAM_NAMES = {
    "ATL": "Atlanta Hawks",
    "BOS": "Boston Celtics",
    "BKN": "Brooklyn Nets",
    "CHA": "Charlotte Hornets",
    "CHI": "Chicago Bulls",
    "CLE": "Cleveland Cavaliers",
    "DAL": "Dallas Mavericks",
    "DEN": "Denver Nuggets",
    "DET": "Detroit Pistons",
    "GSW": "Golden State Warriors",
    "HOU": "Houston Rockets",
    "IND": "Indiana Pacers",
    "LAC": "LA Clippers",
    "LAL": "Los Angeles Lakers",
    "MEM": "Memphis Grizzlies",
    "MIA": "Miami Heat",
    "MIL": "Milwaukee Bucks",
    "MIN": "Minnesota Timberwolves",
    "NOP": "New Orleans Pelicans",
    "NYK": "New York Knicks",
    "OKC": "Oklahoma City Thunder",
    "ORL": "Orlando Magic",
    "PHI": "Philadelphia 76ers",
    "PHX": "Phoenix Suns",
    "POR": "Portland Trail Blazers",
    "SAC": "Sacramento Kings",
    "SAS": "San Antonio Spurs",
    "TOR": "Toronto Raptors",
    "UTA": "Utah Jazz",
    "WAS": "Washington Wizards",
}

VALID_POSITIONS = ("PG", "SG", "SF", "PF", "C")


def sleeper_team(abbr: str | None, full_name: str | None = None) -> str | None:
    """Return a Sleeper team abbreviation from ESPN data."""
    if full_name and full_name in ESPN_NAME_TO_SLEEPER:
        return ESPN_NAME_TO_SLEEPER[full_name]
    if not abbr:
        return None
    abbr = abbr.upper()
    return ESPN_ABBR_TO_SLEEPER.get(abbr, abbr)
