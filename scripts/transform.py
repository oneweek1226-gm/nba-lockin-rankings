"""Transform cached games + Sleeper metadata into the public data files."""

from __future__ import annotations

import csv
import json
import logging
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .cache import write_json_atomic
from .config import (
    CONFIG_DIR,
    DATA_DIR,
    HIT_RATE_WINDOW,
    LAST_GAMES_DETAIL,
    NBA_TZ,
    RECENT_WINDOWS,
    SCORING,
    SLEEPER_TEAM_NAMES,
    USER_TZ,
    VALID_POSITIONS,
    WEEKLY_GAMES,
    ZERO_WEIGHT,
)
from .names import normalize_name
from .scoring import compute_fp, hit_rate, weekly_probability

log = logging.getLogger(__name__)

POSITION_ORDER = ["PG", "SG", "SF", "PF", "C"]
TAB_ORDER = ["PG", "SG", "G", "SF", "PF", "F", "C", "U"]


def _load_json(path, default):
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Cannot read %s: %s", path, exc)
        return default


def load_aliases() -> dict[str, str]:
    data = _load_json(CONFIG_DIR / "player_aliases.json", {})
    aliases = data.get("aliases") if isinstance(data, dict) else {}
    if not isinstance(aliases, dict):
        return {}
    result: dict[str, str] = {}
    for key, value in aliases.items():
        text = str(key)
        if "|" in text:
            name, team = text.split("|", 1)
            result[f"{normalize_name(name)}|{team.strip().upper()}"] = str(value)
        else:
            result[normalize_name(text)] = str(value)
    return result


def load_manual_fouls() -> dict[str, Any]:
    data = _load_json(CONFIG_DIR / "manual_fouls.json", {})
    return data if isinstance(data, dict) else {}


def apply_manual_fouls(games: list[dict[str, Any]], overrides: dict[str, Any]) -> int:
    """Apply hand-maintained TF/FF corrections and recompute affected FP."""
    game_overrides = overrides.get("games") or {}
    if not isinstance(game_overrides, dict):
        return 0
    applied = 0
    for game in games:
        rows = game_overrides.get(str(game.get("id"))) or {}
        if not isinstance(rows, dict):
            continue
        for player in game.get("players") or []:
            patch = rows.get(player.get("espn_id")) or rows.get(player.get("name"))
            if not isinstance(patch, dict):
                continue
            if "tf" in patch:
                player["tf"] = max(0, int(patch["tf"]))
            if "ff" in patch:
                player["ff"] = max(0, int(patch["ff"]))
            fp, bonus = compute_fp(player)
            player["fp"] = fp
            player["bonus"] = bonus
            player["dd"] = 1 if bonus["dd"] else 0
            player["td"] = 1 if bonus["td"] else 0
            applied += 1
    if applied:
        log.info("Applied %s manual TF/FF corrections", applied)
    return applied


def player_positions(player: dict[str, Any]) -> list[str]:
    raw = player.get("fantasy_positions") or []
    if isinstance(raw, str):
        raw = [raw]
    values = [str(item).upper() for item in raw if item]
    position = str(player.get("position") or "").upper()
    valid = [item for item in values if item in VALID_POSITIONS]
    if not valid and position in VALID_POSITIONS:
        valid = [position]
    if not valid and position == "G":
        valid = ["PG", "SG"]
    if not valid and position == "F":
        valid = ["SF", "PF"]
    ordered: list[str] = []
    for pos in POSITION_ORDER:
        if pos in valid and pos not in ordered:
            ordered.append(pos)
    return ordered


def eligible_tabs(positions: list[str]) -> list[str]:
    pos = set(positions)
    tabs: set[str] = {"U"}
    if "PG" in pos:
        tabs.update({"PG", "G"})
    if "SG" in pos:
        tabs.update({"SG", "G"})
    if "SF" in pos:
        tabs.update({"SF", "F"})
    if "PF" in pos:
        tabs.update({"PF", "F"})
    if "C" in pos:
        tabs.add("C")
    return [tab for tab in TAB_ORDER if tab in tabs]


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def _avg1(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _max(values: list[float]) -> float | None:
    return round(max(values), 2) if values else None


def _game_date(game: dict[str, Any]) -> date | None:
    try:
        return datetime.strptime(str(game.get("date")), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _game_log(game: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    return {
        "game_id": str(game.get("id")),
        "date": game.get("date"),
        "team": row.get("team"),
        "opp": row.get("opp"),
        "home": bool(row.get("home")),
        "result": row.get("result"),
        "min": row.get("min"),
        "pts": row.get("pts"),
        "fgm": row.get("fgm"),
        "fga": row.get("fga"),
        "tpm": row.get("tpm"),
        "tpa": row.get("tpa"),
        "ftm": row.get("ftm"),
        "fta": row.get("fta"),
        "reb": row.get("reb"),
        "ast": row.get("ast"),
        "stl": row.get("stl"),
        "blk": row.get("blk"),
        "to": row.get("to"),
        "pf": row.get("pf"),
        "plus_minus": row.get("plus_minus"),
        "tf": row.get("tf", 0),
        "ff": row.get("ff", 0),
        "dd": row.get("dd", 0),
        "td": row.get("td", 0),
        "bonus": row.get("bonus") or {},
        "fp": row.get("fp", 0.0),
    }


def build_game_logs(
    games: list[dict[str, Any]],
    mapping: dict[str, str],
) -> dict[str, list[dict[str, Any]]]:
    logs: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for game in games:
        seen: dict[str, dict[str, Any]] = {}
        for row in game.get("players") or []:
            sleeper_id = mapping.get(str(row.get("espn_id")))
            if not sleeper_id:
                continue
            # DNP / 0-minute rows are not game appearances: exclude them from
            # GP, hit-rate samples and averages instead of counting a 0 FP miss.
            if float(row.get("min") or 0) <= 0:
                continue
            entry = _game_log(game, row)
            existing = seen.get(sleeper_id)
            if existing is None or float(entry.get("min") or 0) > float(existing.get("min") or 0):
                seen[sleeper_id] = entry
        for sleeper_id, entry in seen.items():
            logs[sleeper_id].append(entry)
    for sleeper_id in logs:
        logs[sleeper_id].sort(key=lambda g: (g.get("date") or "", g.get("game_id") or ""), reverse=True)
    return logs


def compute_metrics(games: list[dict[str, Any]], reference: date) -> dict[str, Any]:
    """Compute hit rates, 3.5-game probabilities and recent form."""
    ordered = sorted(games, key=lambda g: (g.get("date") or "", g.get("game_id") or ""), reverse=True)
    sample = ordered[:HIT_RATE_WINDOW]
    last10 = ordered[:LAST_GAMES_DETAIL]
    sample_fps = [float(g.get("fp") or 0) for g in sample]

    h24 = hit_rate(sample, 24)
    h30 = hit_rate(sample, 30)
    h40 = hit_rate(sample, 40)

    def window(days: int) -> dict[str, Any]:
        cutoff = reference - timedelta(days=days - 1)
        rows = [g for g in ordered if (gd := _game_date(g)) and gd >= cutoff]
        fps = [float(g.get("fp") or 0) for g in rows]
        mins = [float(g.get("min") or 0) for g in rows]
        return {
            "games": len(rows),
            "avg_fp": _avg(fps),
            "max_fp": _max(fps),
            "avg_min": _avg1(mins),
        }

    def usage(rows: list[dict[str, Any]]) -> float | None:
        values = [
            float(g.get("fga") or 0) + 0.44 * float(g.get("fta") or 0)
            + float(g.get("to") or 0) + float(g.get("ast") or 0)
            for g in rows
        ]
        return _avg1(values)

    last10_fps = [float(g.get("fp") or 0) for g in last10]
    last10_minutes = [float(g.get("min") or 0) for g in last10]
    season_fps = [float(g.get("fp") or 0) for g in ordered]
    season_mins = [float(g.get("min") or 0) for g in ordered]

    return {
        "gp": len(ordered),
        "sample": len(sample),
        "hit24": round(h24, 4) if h24 is not None else None,
        "hit30": round(h30, 4) if h30 is not None else None,
        "hit40": round(h40, 4) if h40 is not None else None,
        "prob30": round(weekly_probability(h30), 4) if h30 is not None else None,
        "prob40": round(weekly_probability(h40), 4) if h40 is not None else None,
        "season_avg_fp": _avg(season_fps),
        "season_avg_min": _avg1(season_mins),
        "last10_avg_fp": _avg(last10_fps),
        "fp_per_min_l10": round(sum(last10_fps) / sum(last10_minutes), 3) if sum(last10_minutes) > 0 else None,
        "max_fp": _max(season_fps),
        "last10_max_fp": _max(last10_fps),
        "avg_min": _avg1([float(g.get("min") or 0) for g in last10]),
        "usage_proxy": usage(last10),
        "last7": window(RECENT_WINDOWS[0]),
        "last14": window(RECENT_WINDOWS[1]),
        "last_game_date": ordered[0].get("date") if ordered else None,
    }


def _resolve_candidate(
    row: dict[str, Any],
    name_index: dict[str, list[str]],
    players: dict[str, dict[str, Any]],
    aliases: dict[str, str],
) -> str | None:
    norm = normalize_name(row.get("name"))
    team = str(row.get("team") or "")
    for key in (f"{norm}|{team}", norm):
        if key in aliases:
            candidate = str(aliases[key])
            if candidate in players:
                return candidate
    candidates = name_index.get(norm) or []
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        team_matches = [pid for pid in candidates if players[pid].get("team") == team]
        pool = team_matches or candidates
        espn_position = str(row.get("position") or "")
        compatible = []
        for pid in pool:
            positions = set(player_positions(players[pid]))
            if (
                (espn_position == "G" and positions & {"PG", "SG"})
                or (espn_position == "F" and positions & {"SF", "PF"})
                or (espn_position == "C" and "C" in positions)
                or not espn_position
            ):
                compatible.append(pid)
        if len(compatible) == 1:
            return compatible[0]
        log.warning("Ambiguous player name %r (%s); candidates=%s", row.get("name"), team, candidates)
    return None


def map_players(
    games: list[dict[str, Any]],
    players: dict[str, dict[str, Any]],
    aliases: dict[str, str],
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Resolve ESPN player ids to Sleeper ids and return diagnostics."""
    name_index: dict[str, list[str]] = defaultdict(list)
    for pid, player in players.items():
        if player.get("position") == "DEF":
            continue
        name_index[normalize_name(player.get("full_name"))].append(pid)

    mapping: dict[str, str] = {}
    unmatched: dict[str, dict[str, Any]] = {}
    for game in games:
        for row in game.get("players") or []:
            espn_id = str(row.get("espn_id"))
            if not espn_id or espn_id in mapping:
                continue
            sleeper_id = _resolve_candidate(row, name_index, players, aliases)
            if sleeper_id:
                mapping[espn_id] = sleeper_id
            else:
                norm = normalize_name(row.get("name"))
                entry = unmatched.setdefault(norm, {
                    "name": row.get("name"),
                    "teams": Counter(),
                    "position": row.get("position"),
                    "games": 0,
                })
                entry["teams"][row.get("team")] += 1
                entry["games"] += 1

    diagnostics = []
    for entry in sorted(unmatched.values(), key=lambda e: (-e["games"], e["name"] or "")):
        diagnostics.append({
            "name": entry["name"],
            "teams": dict(entry["teams"]),
            "position": entry["position"],
            "games": entry["games"],
            "normalized": normalize_name(entry["name"]),
        })
    return mapping, diagnostics


def _fmt_pct(value: float | None) -> str:
    return "" if value is None else f"{value * 100:.1f}"


def _fmt_num(value: float | None, digits: int = 1) -> str:
    return "" if value is None else f"{value:.{digits}f}"


def small_sample_threshold(highest_gp: int | float) -> float:
    """Dynamic small-sample cutoff: max(8, 40% of league max GP), capped at 15."""
    return round(min(15.0, max(8.0, float(highest_gp or 0) * 0.4)), 1)


def build_daily_watch(players: list[dict[str, Any]], latest_game_date: str | None) -> dict[str, Any]:
    """Select 30+ FP players and FA/Waivers 24+ FP from the latest game date."""
    entries: list[dict[str, Any]] = []
    if latest_game_date:
        for player in players:
            game = next((row for row in (player.get("last10") or [])
                         if row.get("date") == latest_game_date), None)
            if not game:
                continue
            fp = float(game.get("fp") or 0)
            is_fa = bool((player.get("roster") or {}).get("is_free_agent"))
            if fp < 30 and not (is_fa and fp >= 24):
                continue
            avg_min = player.get("avg_min")
            minutes = float(game.get("min") or 0)
            entries.append({
                "id": str(player.get("id") or ""),
                "name": player.get("name") or "",
                "team": player.get("team") or "",
                "position_label": player.get("position_label") or "",
                "is_free_agent": is_fa,
                "watch_type": "FA / Waivers · 24+" if is_fa and fp >= 24 else "30+ FP",
                "fp": round(fp, 1),
                "min": round(minutes, 1),
                "avg_min_l10": avg_min,
                "min_delta": round(minutes - float(avg_min), 1) if avg_min is not None else None,
            })
    entries.sort(key=lambda row: (-row["fp"], row["name"]))
    return {
        "schema_version": 1,
        "latest_game_date": latest_game_date,
        "thresholds": {"regular_fp": 30, "free_agent_fp": 24},
        "players": entries,
    }


def injury_detail_for_player(
    sleeper_id: str,
    sleeper_to_espn: dict[str, str],
    injury_details: dict[str, str],
) -> str:
    """Resolve a Sleeper player to the ESPN-keyed injury-detail lookup."""
    espn_id = sleeper_to_espn.get(str(sleeper_id))
    return injury_details.get(str(espn_id), "") if espn_id else ""


def build_public_data(
    games: list[dict[str, Any]],
    players: dict[str, dict[str, Any]],
    league: dict[str, Any],
    state: dict[str, Any],
    context: dict[str, Any],
    mapping: dict[str, str],
    injury_details: dict[str, str],
    unmatched: list[dict[str, Any]],
    warnings: list[str],
    reference: date,
    cache_stats: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    logs = build_game_logs(games, mapping)
    teams = context["teams"]
    player_roster = context["player_roster"]

    sleeper_to_espn: dict[str, str] = {}
    for espn_id, sleeper_id in mapping.items():
        sleeper_to_espn.setdefault(sleeper_id, espn_id)

    public_players: list[dict[str, Any]] = []
    for pid, player in players.items():
        if player.get("position") == "DEF":
            continue
        positions = player_positions(player)
        if not positions:
            continue
        roster = player_roster.get(pid)
        player_games = logs.get(pid, [])
        if roster is None and not player_games:
            continue
        if roster is None and not player.get("team"):
            continue

        is_fa = roster is None
        if roster is None:
            roster = {
                "team_id": None,
                "team_name": "FA / Waivers",
                "owner": None,
                "slot": "FA",
                "is_starter": False,
                "is_ir": False,
                "is_free_agent": True,
                "is_iamgm": False,
            }
        else:
            roster = dict(roster)
            roster["is_iamgm"] = roster.get("team_id") == 1
            roster["is_free_agent"] = False

        team_abbr = player.get("team")
        metrics = compute_metrics(player_games, reference)
        last10 = player_games[:LAST_GAMES_DETAIL]
        trend = [float(g.get("fp") or 0) for g in reversed(last10)]
        public_players.append({
            "id": str(pid),
            "espn_id": sleeper_to_espn.get(str(pid)),
            "name": player.get("full_name") or f"Player {pid}",
            "team": team_abbr,
            "team_name": SLEEPER_TEAM_NAMES.get(team_abbr, team_abbr),
            "positions": positions,
            "position_label": "/".join(positions),
            "tabs": eligible_tabs(positions),
            "status": player.get("status"),
            "injury_status": player.get("injury_status"),
            "injury_detail": injury_detail_for_player(str(pid), sleeper_to_espn, injury_details),
            "active": player.get("active"),
            "number": player.get("number"),
            "depth_chart_order": player.get("depth_chart_order"),
            "headshot": f"https://sleepercdn.com/content/nba/players/{pid}.jpg",
            "roster": roster,
            **metrics,
            "last10": last10,
            "trend": trend,
        })

    def rank_key(p: dict[str, Any]):
        h30 = p.get("hit30") if p.get("hit30") is not None else -1
        h40 = p.get("hit40") if p.get("hit40") is not None else -1
        l14 = p.get("last14", {}).get("avg_fp")
        l14 = l14 if l14 is not None else -999
        return (-h30, -h40, -l14, p.get("name") or "")

    public_players.sort(key=rank_key)
    highest_gp = max((int(player.get("gp") or 0) for player in public_players), default=0)
    sample_cutoff = small_sample_threshold(highest_gp)
    for index, player in enumerate(public_players, start=1):
        player["rank"] = index
        player["small_sample"] = int(player.get("gp") or 0) < sample_cutoff
        player["small_sample_threshold"] = sample_cutoff

    fa_count = sum(1 for p in public_players if p["roster"].get("is_free_agent"))
    rostered_count = len(public_players) - fa_count
    latest_game = max((g.get("date") for g in games), default=None)

    now_utc = datetime.now(ZoneInfo("UTC")).replace(microsecond=0)
    now_hkt = now_utc.astimezone(ZoneInfo(USER_TZ))
    generated_hkt = now_hkt.strftime("%Y-%m-%d %H:%M HKT")

    if unmatched:
        warnings.append(
            f"{len(unmatched)} 個 ESPN 球員未能對應 Sleeper 名單（共 {sum(u['games'] for u in unmatched)} 場），已排除；詳見 data/cache/unmatched_players.json"
        )

    meta = {
        "schema_version": 1,
        "generated_at_utc": now_utc.isoformat(),
        "generated_at_hkt": generated_hkt,
        "league": {
            "id": league.get("league_id"),
            "name": league.get("name"),
            "season": str(league.get("season") or state.get("season") or ""),
            "week": state.get("week") or (league.get("settings") or {}).get("leg"),
            "season_type": league.get("season_type"),
            "status": league.get("status"),
            "teams": len(teams),
            "median": (league.get("settings") or {}).get("league_average_match") == 1,
            "roster_positions": league.get("roster_positions") or [],
            "season_start": state.get("season_start_date"),
            "scoring_settings": (league.get("scoring_settings") or {}),
        },
        "teams": teams,
        "counts": {
            "players": len(public_players),
            "free_agents": fa_count,
            "rostered": rostered_count,
            "games": len(games),
            "matched_espn_players": len(mapping),
            "unmatched_espn_players": len(unmatched),
        },
        "window": {
            "hit_rate_games": HIT_RATE_WINDOW,
            "small_sample_threshold": sample_cutoff,
            "small_sample_max_threshold": 15,
            "league_max_gp": highest_gp,
            "weekly_games": WEEKLY_GAMES,
            "recent_days": list(RECENT_WINDOWS),
            "detail_games": LAST_GAMES_DETAIL,
        },
        "scoring": SCORING,
        "zero_weight": ZERO_WEIGHT,
        "data_sources": [
            "Sleeper API（聯盟、名單、球員位置資格）",
            "ESPN NBA scoreboard / summary（逐場 Box Score、play-by-play）",
            "ESPN NBA injuries（球員傷病狀態與 Injury Detail）",
        ],
        "notes": [
            "小樣本標記為 GP < min(15, max(8, 聯盟最高 GP × 0.4))；Hit Rate 仍使用最近 20 場有出賽紀錄。",
            "3.5 場達標機率為 1-(1-hit_rate)^3.5，屬規劃參考，非實際保證。",
            "TF/FF 由 ESPN play-by-play 解析；教練與團隊技術犯規不計入球員。",
            "Usage Proxy = 場均（FGA + 0.44×FTA + TO + AST），為球權參與代理，不是官方 USG%。",
        ],
        "cache": cache_stats,
        "latest_game_date": latest_game,
        "warnings": warnings,
        "last_success_hkt": generated_hkt,
    }

    payload = {
        "schema_version": 1,
        "generated_at_utc": now_utc.isoformat(),
        "season": meta["league"]["season"],
        "players": public_players,
    }
    daily_watch = build_daily_watch(public_players, latest_game)

    csv_rows = []
    for p in public_players:
        last7 = p.get("last7") or {}
        last14 = p.get("last14") or {}
        csv_rows.append({
            "Rank": p["rank"],
            "Player": p["name"],
            "NBA Team": p["team"] or "",
            "Positions": p["position_label"],
            "Status": "FA" if p["roster"].get("is_free_agent") else (p.get("status") or ""),
            "Injury": p.get("injury_status") or "",
            "Injury Detail": p.get("injury_detail") or "",
            "Fantasy Team": p["roster"].get("team_name") or "",
            "Slot": p["roster"].get("slot") or "",
            "GP": p["gp"],
            "Sample (L20)": p["sample"],
            "Avg FP": _fmt_num(p.get("season_avg_fp"), 2),
            "L7 Avg FP": _fmt_num(last7.get("avg_fp"), 2),
            "L14 Avg FP": _fmt_num(last14.get("avg_fp"), 2),
            "Max FP": _fmt_num(p.get("max_fp"), 2),
            "Hit 24%": _fmt_pct(p.get("hit24")),
            "Hit 30%": _fmt_pct(p.get("hit30")),
            "Hit 40%": _fmt_pct(p.get("hit40")),
            "3.5G 30+ Prob %": _fmt_pct(p.get("prob30")),
            "3.5G 40+ Prob %": _fmt_pct(p.get("prob40")),
            "Avg MIN (L10)": _fmt_num(p.get("avg_min"), 1),
            "FP/MIN (L10)": _fmt_num(p.get("fp_per_min_l10"), 3),
            "Usage Proxy (L10)": _fmt_num(p.get("usage_proxy"), 1),
            "Last Game": p.get("last_game_date") or "",
            "Sleeper ID": p["id"],
            "ESPN ID": p.get("espn_id") or "",
            "Updated (HKT)": generated_hkt,
        })
    return payload, meta, csv_rows, daily_watch


def write_outputs(
    payload: dict[str, Any],
    meta: dict[str, Any],
    csv_rows: list[dict[str, Any]],
    daily_watch: dict[str, Any],
) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    write_json_atomic(DATA_DIR / "players.json", payload, indent=1)
    write_json_atomic(DATA_DIR / "meta.json", meta, indent=2)
    write_json_atomic(DATA_DIR / "daily_watch.json", daily_watch, indent=2)
    csv_path = DATA_DIR / "fantasy_rankings.csv"
    tmp = csv_path.with_suffix(".csv.tmp")
    fieldnames = list(csv_rows[0].keys()) if csv_rows else [
        "Rank", "Player", "NBA Team", "Positions", "Status", "Injury", "Injury Detail",
        "Fantasy Team", "Slot", "GP", "Sample (L20)", "Avg FP", "L7 Avg FP",
        "L14 Avg FP", "Max FP", "Hit 24%", "Hit 30%", "Hit 40%",
        "3.5G 30+ Prob %", "3.5G 40+ Prob %", "Avg MIN (L10)",
        "FP/MIN (L10)", "Usage Proxy (L10)", "Last Game", "Sleeper ID", "ESPN ID", "Updated (HKT)",
    ]
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(csv_rows)
    tmp.replace(csv_path)


def write_unmatched(unmatched: list[dict[str, Any]]) -> None:
    write_json_atomic(DATA_DIR / "cache" / "unmatched_players.json", {
        "generated_at_utc": datetime.now(ZoneInfo("UTC")).replace(microsecond=0).isoformat(),
        "count": len(unmatched),
        "players": unmatched,
    }, indent=1)
