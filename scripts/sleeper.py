"""Sleeper league, roster and player metadata helpers."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import (
    CACHE_DIR,
    LEAGUE_ID,
    OWNER_DISPLAY_NAME,
    SCORING,
)
from .http import get_json

log = logging.getLogger(__name__)

BASE = "https://api.sleeper.app/v1"
SNAPSHOT_PATH = CACHE_DIR / "sleeper_snapshot.json"

COMPACT_PLAYER_FIELDS = (
    "player_id",
    "full_name",
    "first_name",
    "last_name",
    "team",
    "position",
    "fantasy_positions",
    "status",
    "injury_status",
    "active",
    "search_rank",
    "depth_chart_order",
    "number",
    "espn_id",
)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _compact_player(player: dict[str, Any]) -> dict[str, Any]:
    return {key: player.get(key) for key in COMPACT_PLAYER_FIELDS}


def fetch_sleeper(league_id: str = LEAGUE_ID) -> tuple[dict[str, Any] | None, list[str]]:
    """Fetch all Sleeper data.

    Returns ``(payload, errors)``.  ``payload`` contains whichever pieces were
    fetched successfully; the caller merges in the previous snapshot for any
    missing piece.  A complete payload is written as the new snapshot.
    """
    errors: list[str] = []
    payload: dict[str, Any] = {"fetched_at": _now()}

    endpoints = {
        "league": f"{BASE}/league/{league_id}",
        "rosters": f"{BASE}/league/{league_id}/rosters",
        "users": f"{BASE}/league/{league_id}/users",
        "state": f"{BASE}/state/nba",
    }
    for key, url in endpoints.items():
        data = get_json(url)
        if data is None:
            errors.append(f"Sleeper {key} 抓取失敗")
        payload[key] = data

    raw_players = get_json(f"{BASE}/players/nba", timeout=90)
    if raw_players is None:
        errors.append("Sleeper players 抓取失敗")
        payload["players"] = None
    else:
        payload["players"] = {
            pid: _compact_player(player)
            for pid, player in raw_players.items()
            if isinstance(player, dict)
        }
    return payload, errors


def load_snapshot() -> dict[str, Any] | None:
    if not SNAPSHOT_PATH.exists():
        return None
    try:
        with SNAPSHOT_PATH.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Cannot read Sleeper snapshot: %s", exc)
    return None


def save_snapshot(payload: dict[str, Any]) -> None:
    """Persist a compact snapshot for the next run's fallback."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SNAPSHOT_PATH.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")
    tmp.replace(SNAPSHOT_PATH)


def merge_with_snapshot(fresh: dict[str, Any], snapshot: dict[str, Any] | None) -> tuple[dict[str, Any], list[str]]:
    """Fill failed Sleeper pieces from the previous snapshot."""
    warnings: list[str] = []
    if not snapshot:
        return fresh, warnings
    for key in ("league", "rosters", "users", "state", "players"):
        if fresh.get(key) is None and snapshot.get(key) is not None:
            fresh[key] = snapshot[key]
            warnings.append(f"Sleeper {key} 使用上次快照（{snapshot.get('fetched_at', 'unknown')}）")
    return fresh, warnings


def league_context(league: dict[str, Any], rosters: list[dict[str, Any]], users: list[dict[str, Any]]) -> dict[str, Any]:
    """Build team metadata and a player -> roster-slot index."""
    users_by_id = {str(user.get("user_id")): user for user in users}
    starting_slots = [
        slot for slot in (league.get("roster_positions") or [])
        if slot not in ("BN", "IR", "TAXI")
    ][:9]

    teams: list[dict[str, Any]] = []
    player_roster: dict[str, dict[str, Any]] = {}

    for roster in sorted(rosters, key=lambda r: r.get("roster_id", 0)):
        roster_id = roster.get("roster_id")
        owner = users_by_id.get(str(roster.get("owner_id")), {})
        display_name = owner.get("display_name") or f"Team {roster_id}"
        metadata = owner.get("metadata") or {}
        team_name = metadata.get("team_name") or display_name
        is_iamgm = display_name == OWNER_DISPLAY_NAME
        if is_iamgm:
            team_name = f"Team {OWNER_DISPLAY_NAME}"

        players = [str(pid) for pid in (roster.get("players") or [])]
        starters = [str(pid) for pid in (roster.get("starters") or [])]
        reserve = [str(pid) for pid in (roster.get("reserve") or [])]

        slot_map: dict[str, str] = {}
        for index, pid in enumerate(starters):
            slot = starting_slots[index] if index < len(starting_slots) else "UTIL"
            slot_map[pid] = slot
        for pid in reserve:
            slot_map[pid] = "IR"
        for pid in players:
            slot_map.setdefault(pid, "BN")

        settings = roster.get("settings") or {}
        team = {
            "id": roster_id,
            "name": team_name,
            "owner": display_name,
            "owner_id": str(roster.get("owner_id") or ""),
            "is_iamgm": is_iamgm,
            "record": settings.get("record"),
            "wins": settings.get("wins", 0),
            "losses": settings.get("losses", 0),
            "ties": settings.get("ties", 0),
            "fpts": settings.get("fpts", 0),
            "players_count": len(players),
        }
        teams.append(team)

        for pid in players:
            slot = slot_map.get(pid, "BN")
            player_roster[pid] = {
                "team_id": roster_id,
                "team_name": team_name,
                "owner": display_name,
                "slot": slot,
                "is_starter": pid in starters,
                "is_ir": pid in reserve,
                "is_free_agent": False,
            }

    return {"teams": teams, "player_roster": player_roster, "starting_slots": starting_slots}


def validate_league(league: dict[str, Any], rosters: list[dict[str, Any]]) -> list[str]:
    """Compare the live league with the written specification."""
    warnings: list[str] = []
    settings = league.get("scoring_settings") or {}
    for key, expected in SCORING.items():
        actual = settings.get(key)
        if actual is None:
            warnings.append(f"Sleeper 計分缺少 {key}，本系統仍按規格 {expected} 計算")
        elif abs(float(actual) - float(expected)) > 1e-9:
            warnings.append(f"Sleeper 計分 {key}={actual} 與規格 {expected} 不同；本系統按規格計算")
    if len(rosters) != 6:
        warnings.append(f"聯盟隊數為 {len(rosters)}，與規格 6 隊不同")
    starting = [s for s in (league.get("roster_positions") or []) if s not in ("BN", "IR", "TAXI")]
    if len(starting) != 9:
        warnings.append(f"先發格數為 {len(starting)}，與規格 9 人不同")
    if league.get("settings", {}).get("league_average_match") != 1:
        warnings.append("League Median 未開啟（league_average_match != 1）")
    return warnings


def snapshot_age_hours(snapshot: dict[str, Any] | None) -> float | None:
    if not snapshot or not snapshot.get("fetched_at"):
        return None
    try:
        fetched = datetime.fromisoformat(snapshot["fetched_at"])
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - fetched).total_seconds() / 3600
    except (ValueError, TypeError):
        return None
