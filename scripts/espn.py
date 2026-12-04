"""ESPN NBA scoreboard and box-score parsing.

ESPN's public site API is used because it exposes complete player box scores
and a play-by-play feed without an API key.  Technical and flagrant fouls are
not columns in the box score, so they are parsed from the play-by-play text
(and can be corrected through ``config/manual_fouls.json``).
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any

from .config import MAX_WORKERS, SLEEPER_TEAM_NAMES, sleeper_team
from .http import get_json
from .names import normalize_name
from .scoring import compute_fp

log = logging.getLogger(__name__)

SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary"
INJURIES_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _injury_espn_id(athlete: dict[str, Any]) -> str | None:
    """Extract an ESPN athlete id from fields observed in public injury records."""
    value = athlete.get("id")
    if value:
        return str(value)
    uid = str(athlete.get("uid") or "")
    match = re.search(r"(?:^|~)a:(\d+)(?:$|~)", uid)
    if match:
        return match.group(1)
    for link in athlete.get("links") or []:
        href = str((link or {}).get("href") or "")
        match = re.search(r"/id/(\d+)(?:/|$)", href)
        if match:
            return match.group(1)
    return None


def _injury_detail(record: dict[str, Any]) -> str:
    status = str(record.get("status") or "").strip()
    comment = str(record.get("shortComment") or "").strip()
    if not comment:
        comment = str(record.get("longComment") or "").strip()
        return_date = record.get("returnDate")
        if isinstance(return_date, str) and return_date.strip():
            comment = f"{comment} (預計回歸 {return_date.strip()})" if comment else f"預計回歸 {return_date.strip()}"
    detail = f"{status} — {comment}" if status and comment else status or comment
    return " ".join(detail.split())[:320]


def fetch_injury_details() -> dict[str, str] | None:
    """Fetch concise injury notes keyed by ESPN athlete id; None means failure."""
    try:
        data = get_json(INJURIES_URL)
        if not isinstance(data, dict) or not isinstance(data.get("injuries"), list):
            log.warning("ESPN injury payload is missing the injuries list")
            return None
        details: dict[str, str] = {}
        for team in data["injuries"]:
            if not isinstance(team, dict):
                continue
            for record in team.get("injuries") or []:
                if not isinstance(record, dict):
                    continue
                athlete = record.get("athlete") or {}
                if not isinstance(athlete, dict):
                    continue
                espn_id = _injury_espn_id(athlete)
                detail = _injury_detail(record)
                if espn_id and detail:
                    details[espn_id] = detail
        log.info("ESPN injury report: %s athlete records parsed", len(details))
        return details
    except Exception:
        log.exception("Unexpected error parsing ESPN injury report")
        return None


def _num(value: Any) -> int:
    if value is None:
        return 0
    text = str(value).strip()
    if not text or text in ("--", "-"):
        return 0
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return 0


def parse_minutes(value: Any) -> float:
    if value is None:
        return 0.0
    text = str(value).strip()
    if not text or text in ("--", "-"):
        return 0.0
    if ":" in text:
        parts = text.split(":")
        try:
            return round(float(parts[0]) + float(parts[1]) / 60.0, 1)
        except (ValueError, IndexError):
            return 0.0
    try:
        return round(float(text), 1)
    except ValueError:
        return 0.0


def parse_made_attempted(value: Any) -> tuple[int, int]:
    if value is None:
        return 0, 0
    text = str(value).strip()
    if not text or text in ("--", "-"):
        return 0, 0
    for separator in ("-", "/"):
        if separator in text:
            made, attempted = text.split(separator, 1)
            return _num(made), _num(attempted)
    return _num(text), 0


def parse_plus_minus(value: Any) -> int:
    if value is None:
        return 0
    text = str(value).strip()
    if not text or text in ("--", "-"):
        return 0
    try:
        return int(float(text.replace("+", "")))
    except ValueError:
        return 0


def fetch_scoreboard(date_str: str) -> list[dict[str, Any]] | None:
    """Return all games for an ET calendar date (``YYYYMMDD``)."""
    data = get_json(SCOREBOARD_URL, params={"dates": date_str})
    if data is None:
        return None
    iso_date = f"{date_str[0:4]}-{date_str[4:6]}-{date_str[6:8]}"
    events: list[dict[str, Any]] = []
    for event in data.get("events") or []:
        comp = (event.get("competitions") or [{}])[0]
        status = ((comp.get("status") or {}).get("type")
                  or (event.get("status") or {}).get("type") or {})
        competitors = comp.get("competitors") or []
        sides: dict[str, dict[str, Any]] = {}
        for competitor in competitors:
            team = competitor.get("team") or {}
            side = competitor.get("homeAway") or ""
            sides[side] = {
                "abbr": sleeper_team(team.get("abbreviation"), team.get("displayName")),
                "name": team.get("displayName"),
                "score": _num(competitor.get("score")),
            }
        completed = bool(status.get("completed")) or status.get("state") == "post"
        events.append({
            "id": str(event.get("id")),
            "date": iso_date,
            "date_utc": event.get("date"),
            "name": event.get("name"),
            "short_name": event.get("shortName"),
            "completed": completed,
            "status": status.get("detail") or status.get("description") or "",
            "home": sides.get("home"),
            "away": sides.get("away"),
        })
    return events


def _extract_fouls(play: dict[str, Any]) -> list[tuple[str, str]]:
    """Return ``[(player_name, 'tf'|'ff')]`` for one play.

    Handles: personal technical, flopping technical, double technical and
    flagrant type 1/2.  Defensive 3-seconds is a team technical and is
    deliberately excluded from player TF.  Free-throw plays are ignored so a
    technical free throw is not counted as a second technical.
    """
    type_text = ((play.get("type") or {}).get("text") or "").strip()
    text = (play.get("text") or "").strip()
    low = text.lower()
    type_low = type_text.lower()
    if "free throw" in type_low or "free throw" in low:
        return []

    # A defensive 3-second violation is a team technical used to award one
    # free throw; the named defender is not charged with a player technical
    # in the official box score.  Do not subtract 2 FP from that player.
    if "defensive 3-seconds" in low:
        return []

    if "double technical" in low:
        if ":" not in text:
            return []
        after = text.split(":", 1)[1]
        names = re.split(r"\s+and\s+", after, flags=re.I)
        return [(name.strip(" ."), "tf") for name in names if name.strip(" .")]

    if "technical" in type_low or "technical foul" in low:
        patterns = (
            r"^(.+?)\s+defensive 3-seconds",
            r"^(.+?)\s+flopping",
            r"^(.+?)\s+technical foul",
            r"^(.+?)\s+technical",
        )
        for pattern in patterns:
            match = re.match(pattern, text, re.I)
            if match:
                name = match.group(1).strip(" .")
                if name:
                    return [(name, "tf")]
        return []

    if "flagrant" in type_low or "flagrant foul" in low:
        match = re.match(r"^(.+?)\s+flagrant foul", text, re.I)
        if match:
            name = match.group(1).strip(" .")
            if name:
                return [(name, "ff")]
    return []


def parse_summary(
    summary: dict[str, Any],
    event_id: str,
    game_date: str,
    season: str,
) -> dict[str, Any] | None:
    """Convert one ESPN summary payload into a compact cache record."""
    header = summary.get("header") or {}
    competitions = header.get("competitions") or []
    if not competitions:
        log.warning("No header competition for event %s", event_id)
        return None
    competition = competitions[0]
    competitors = competition.get("competitors") or []
    sides: dict[str, dict[str, Any]] = {}
    for competitor in competitors:
        team = competitor.get("team") or {}
        side = competitor.get("homeAway") or ""
        abbr = sleeper_team(team.get("abbreviation"), team.get("displayName"))
        sides[side] = {
            "abbr": abbr,
            "name": team.get("displayName"),
            "score": _num(competitor.get("score")),
            "winner": bool(competitor.get("winner")),
        }
    home = sides.get("home")
    away = sides.get("away")
    if not home or not away or not home.get("abbr") or not away.get("abbr"):
        log.warning("Incomplete competitors for event %s", event_id)
        return None
    if home["abbr"] not in SLEEPER_TEAM_NAMES or away["abbr"] not in SLEEPER_TEAM_NAMES:
        log.warning("Unknown team mapping for event %s: %s vs %s", event_id, away["abbr"], home["abbr"])
        return None

    team_blocks = ((summary.get("boxscore") or {}).get("players") or [])
    if not team_blocks:
        log.warning("No player box score for event %s", event_id)
        return None

    rows_by_id: dict[str, dict[str, Any]] = {}
    exact_names: dict[str, list[str]] = {}
    normalized_names: dict[str, list[str]] = {}

    for block in team_blocks:
        team_info = block.get("team") or {}
        team_abbr = sleeper_team(team_info.get("abbreviation"), team_info.get("displayName"))
        if team_abbr not in (home["abbr"], away["abbr"]):
            log.warning("Unexpected team block %s in event %s", team_abbr, event_id)
            continue
        opponent = away["abbr"] if team_abbr == home["abbr"] else home["abbr"]
        is_home = team_abbr == home["abbr"]
        team_score = home["score"] if is_home else away["score"]
        opp_score = away["score"] if is_home else home["score"]

        stat_blocks = block.get("statistics") or []
        stats_block = next((s for s in stat_blocks if s.get("athletes")), None)
        if not stats_block:
            continue
        names = stats_block.get("names") or stats_block.get("labels") or []
        for athlete_wrapper in stats_block.get("athletes") or []:
            athlete = athlete_wrapper.get("athlete") or {}
            espn_id = str(athlete.get("id") or "")
            display_name = athlete.get("displayName") or ""
            if not espn_id or not display_name:
                continue
            stat_values = athlete_wrapper.get("stats") or []
            raw = {str(name): stat_values[i] for i, name in enumerate(names) if i < len(stat_values)}
            did_not_play = bool(athlete_wrapper.get("didNotPlay"))

            pts = _num(raw.get("PTS"))
            reb = _num(raw.get("REB"))
            ast = _num(raw.get("AST"))
            stl = _num(raw.get("STL"))
            blk = _num(raw.get("BLK"))
            to = _num(raw.get("TO"))
            pf = _num(raw.get("PF"))
            fgm, fga = parse_made_attempted(raw.get("FG"))
            tpm, tpa = parse_made_attempted(raw.get("3PT"))
            ftm, fta = parse_made_attempted(raw.get("FT"))
            minutes = parse_minutes(raw.get("MIN"))
            plus_minus = parse_plus_minus(raw.get("+/-"))

            if did_not_play and not any((pts, reb, ast, stl, blk, to, tpm)):
                # Keep the row temporarily: a bench technical still matters.
                pass

            result = "T"
            if team_score > opp_score:
                result = "W"
            elif team_score < opp_score:
                result = "L"

            row = {
                "espn_id": espn_id,
                "name": display_name,
                "position": ((athlete.get("position") or {}).get("abbreviation") or ""),
                "team": team_abbr,
                "opp": opponent,
                "home": is_home,
                "result": f"{result} {team_score}-{opp_score}",
                "min": minutes,
                "pts": pts,
                "fgm": fgm,
                "fga": fga,
                "tpm": tpm,
                "tpa": tpa,
                "ftm": ftm,
                "fta": fta,
                "reb": reb,
                "ast": ast,
                "stl": stl,
                "blk": blk,
                "to": to,
                "pf": pf,
                "plus_minus": plus_minus,
                "tf": 0,
                "ff": 0,
                "did_not_play": did_not_play,
            }
            rows_by_id[espn_id] = row
            exact_names.setdefault(display_name, []).append(espn_id)
            normalized_names.setdefault(normalize_name(display_name), []).append(espn_id)

    if not rows_by_id:
        log.warning("No players parsed for event %s", event_id)
        return None

    for play in summary.get("plays") or []:
        for player_name, kind in _extract_fouls(play):
            ids = exact_names.get(player_name)
            if not ids:
                ids = normalized_names.get(normalize_name(player_name), [])
            if len(ids) == 1:
                rows_by_id[ids[0]][kind] += 1
            elif len(ids) > 1:
                log.warning("Ambiguous foul attribution %r in event %s", player_name, event_id)
            else:
                # Coaches and team/bench technicals are not fantasy players.
                log.debug("Ignoring non-player foul %r in event %s", player_name, event_id)

    players: list[dict[str, Any]] = []
    for row in rows_by_id.values():
        if row["did_not_play"] and row["tf"] == 0 and row["ff"] == 0:
            continue
        fp, bonus = compute_fp(row)
        row["fp"] = fp
        row["bonus"] = bonus
        row["dd"] = 1 if bonus["dd"] else 0
        row["td"] = 1 if bonus["td"] else 0
        players.append(row)

    players.sort(key=lambda r: (r["team"], r["name"]))
    if not players:
        log.warning("No active players for event %s", event_id)
        return None

    return {
        "id": str(event_id),
        "date": game_date,
        "season": str(season),
        "status": "final",
        "home": {"abbr": home["abbr"], "name": home["name"], "score": home["score"]},
        "away": {"abbr": away["abbr"], "name": away["name"], "score": away["score"]},
        "players": players,
        "source": "espn",
        "fetched_at": _now(),
    }


def fetch_game(event: dict[str, Any], season: str) -> dict[str, Any] | None:
    event_id = str(event.get("id"))
    try:
        data = get_json(SUMMARY_URL, params={"event": event_id})
        if data is None:
            return None
        return parse_summary(data, event_id, str(event.get("date")), season)
    except Exception:  # defensive: a malformed payload must not kill the run
        log.exception("Unexpected error parsing event %s", event_id)
        return None


def fetch_games(
    events: list[dict[str, Any]],
    season: str,
    *,
    max_workers: int = MAX_WORKERS,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch final games concurrently; return ``(records, failures)``."""
    records: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    if not events:
        return records, failures
    done = 0
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(fetch_game, event, season): event for event in events}
        for future in as_completed(futures):
            event = futures[future]
            done += 1
            try:
                record = future.result()
            except Exception:
                log.exception("Unhandled failure for event %s", event.get("id"))
                record = None
            if record:
                records.append(record)
            else:
                failures.append({
                    "id": str(event.get("id")),
                    "date": event.get("date"),
                    "name": event.get("name"),
                })
            if done % 25 == 0 or done == len(events):
                log.info("ESPN summaries: %s/%s processed, %s cached, %s failed",
                         done, len(events), len(records), len(failures))
    return records, failures
