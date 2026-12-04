"""Daily entry point: fetch, cache, compute and write the public data files.

Run from the repository root:

    python -m scripts.update_data
    python -m scripts.update_data --full-backfill
    python -m scripts.update_data --skip-fetch   # rebuild from cache
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .cache import (
    append_games,
    games_path,
    load_games,
    load_missing,
    maybe_compact,
    save_missing,
)
from .config import (
    DATA_DIR,
    HIT_RATE_WINDOW,
    LAST_GAMES_DETAIL,
    LEAGUE_ID,
    LOG_DIR,
    MAX_WORKERS,
    NBA_TZ,
    RECENT_WINDOWS,
    SMALL_SAMPLE_GAMES,
    WEEKLY_GAMES,
)
from .espn import fetch_games, fetch_injury_details, fetch_scoreboard
from .sleeper import (
    fetch_sleeper,
    league_context,
    load_snapshot,
    merge_with_snapshot,
    save_snapshot,
    validate_league,
)
from .transform import (
    apply_manual_fouls,
    build_public_data,
    load_aliases,
    load_manual_fouls,
    map_players,
    write_outputs,
    write_unmatched,
)

log = logging.getLogger("nba_lockin")


def setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
    root.addHandler(console)
    file_handler = logging.FileHandler(LOG_DIR / "update.log", mode="w", encoding="utf-8")
    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.addHandler(file_handler)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def parse_date(text: str | None) -> date | None:
    if not text:
        return None
    try:
        return datetime.strptime(str(text)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def date_range(start: date, end: date) -> list[date]:
    if start > end:
        return []
    days = (end - start).days + 1
    return [start + timedelta(days=offset) for offset in range(days)]


def fetch_scoreboards(dates: list[date], max_workers: int) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Fetch scoreboards concurrently and deduplicate events by id."""
    events: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    if not dates:
        return events, warnings

    def work(day: date):
        return day, fetch_scoreboard(day.strftime("%Y%m%d"))

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(work, day): day for day in dates}
        for future in as_completed(futures):
            day = futures[future]
            try:
                _, payload = future.result()
            except Exception:
                log.exception("Scoreboard failure for %s", day)
                payload = None
            if payload is None:
                warnings.append(f"{day.isoformat()} 賽程抓取失敗，保留既有快取")
                continue
            for event in payload:
                if event.get("completed") and event.get("id"):
                    events[str(event["id"])] = event
    return events, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Update NBA Lock-In rankings")
    parser.add_argument("--full-backfill", action="store_true", help="fetch every final game since season start")
    parser.add_argument("--days", type=int, default=None, help="only refresh the most recent N ET dates")
    parser.add_argument("--skip-fetch", action="store_true", help="rebuild outputs from the existing cache")
    parser.add_argument("--max-workers", type=int, default=MAX_WORKERS)
    args = parser.parse_args(argv)
    max_workers = max(1, min(12, args.max_workers))

    setup_logging()
    log.info("=== NBA Lock-In update started ===")
    warnings: list[str] = []

    try:
        # ------------------------------------------------------------------
        # 1. Sleeper metadata
        # ------------------------------------------------------------------
        fresh, sleeper_errors = fetch_sleeper(LEAGUE_ID)
        snapshot = load_snapshot()
        sleeper, fallback_warnings = merge_with_snapshot(fresh, snapshot)
        warnings.extend(fallback_warnings)
        if sleeper_errors:
            warnings.extend(sleeper_errors)
        required = ("league", "rosters", "users", "players")
        missing_required = [key for key in required if not sleeper.get(key)]
        if missing_required:
            log.error("Sleeper data unavailable and no usable snapshot: %s", missing_required)
            return 1
        if not sleeper_errors:
            save_snapshot(sleeper)
        else:
            log.warning("Sleeper had errors; keeping previous snapshot untouched")

        league = sleeper["league"]
        rosters = sleeper["rosters"]
        users = sleeper["users"]
        players = sleeper["players"]
        state = sleeper.get("state") or {}

        warnings.extend(validate_league(league, rosters))
        context = league_context(league, rosters, users)

        season = str(state.get("season") or league.get("season") or "")
        if not season:
            log.error("Cannot determine NBA season")
            return 1
        season_start = parse_date(state.get("season_start_date")) or date(int(season), 10, 20)
        today_et = datetime.now(ZoneInfo(NBA_TZ)).date()

        # ------------------------------------------------------------------
        # 2. Game cache / fetch window
        # ------------------------------------------------------------------
        games = load_games(season)
        previous_missing = load_missing(season)
        cache_dates = [parse_date(g.get("date")) for g in games.values()]
        cache_dates = [d for d in cache_dates if d]
        max_cached = max(cache_dates) if cache_dates else None

        if args.full_backfill or not games:
            start = season_start
            log.info("Backfill window: %s -> %s", start, today_et)
        elif args.days:
            start = max(season_start, today_et - timedelta(days=args.days - 1))
        else:
            start = max(season_start, (max_cached or season_start) - timedelta(days=2))

        dates = date_range(start, today_et)
        # Always retry dates with previously failed summaries, even if older.
        missing_dates = {parse_date(row.get("date")) for row in previous_missing}
        missing_dates = {d for d in missing_dates if d}
        dates = sorted(set(dates) | missing_dates)

        if args.skip_fetch:
            events: dict[str, dict[str, Any]] = {}
            log.info("Skipping network fetch; rebuilding from %s cached games", len(games))
        else:
            events, scoreboard_warnings = fetch_scoreboards(dates, max_workers)
            warnings.extend(scoreboard_warnings)
            log.info("Scoreboards: %s dates, %s final events", len(dates), len(events))

        # Refresh the last two days even if already cached (stat corrections),
        # plus any game that previously failed.
        missing_ids = {str(row.get("id")) for row in previous_missing}
        to_fetch = []
        for event in events.values():
            event_date = parse_date(event.get("date"))
            stale = event_date is not None and max_cached is not None and event_date >= max_cached - timedelta(days=1)
            if args.full_backfill or str(event["id"]) not in games or stale or str(event["id"]) in missing_ids:
                to_fetch.append(event)
        to_fetch.sort(key=lambda e: (e.get("date") or "", e.get("id") or ""))

        new_records: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        if to_fetch:
            log.info("Fetching %s box scores (workers=%s)", len(to_fetch), max_workers)
            new_records, failures = fetch_games(to_fetch, season, max_workers=max_workers)
            append_games(season, new_records)
            games.update({str(record["id"]): record for record in new_records})
            log.info("New/updated games: %s; failures: %s", len(new_records), len(failures))
        else:
            log.info("No new final games to fetch")

        # Keep retrying only games that are still missing.
        missing_rows = []
        for row in previous_missing:
            if str(row.get("id")) not in games and str(row.get("id")) not in {str(f.get("id")) for f in failures}:
                missing_rows.append(row)
        missing_rows.extend(failures)
        # de-duplicate by game id, newest entry wins
        missing_by_id = {str(row.get("id")): row for row in missing_rows if row.get("id")}
        missing_rows = sorted(missing_by_id.values(), key=lambda r: (r.get("date") or "", r.get("id") or ""))[-100:]
        save_missing(season, missing_rows)
        if missing_rows:
            warnings.append(f"{len(missing_rows)} 場比賽 Box Score 抓取失敗，將於下次自動重試")

        if not games:
            log.error("No games in cache; refusing to overwrite existing data")
            return 1
        maybe_compact(season, games)

        # ------------------------------------------------------------------
        # 3. Compute and write
        # ------------------------------------------------------------------
        game_list = sorted(games.values(), key=lambda g: (g.get("date") or "", g.get("id") or ""))
        apply_manual_fouls(game_list, load_manual_fouls())

        aliases = load_aliases()
        mapping, unmatched = map_players(game_list, players, aliases)
        log.info("Mapped %s ESPN players; %s unmatched", len(mapping), len(unmatched))

        injury_details = fetch_injury_details()
        if injury_details is None:
            warnings.append("ESPN 傷病資料抓取失敗；保留上次已發佈的 Injury Detail")
            try:
                previous = json.loads((DATA_DIR / "players.json").read_text(encoding="utf-8"))
                injury_details = {
                    str(player.get("espn_id")): str(player.get("injury_detail") or "")
                    for player in previous.get("players", [])
                    if player.get("espn_id") and player.get("injury_detail")
                }
            except (OSError, json.JSONDecodeError, AttributeError, TypeError):
                injury_details = {}

        latest_game = parse_date(max((g.get("date") for g in game_list), default=None))
        reference = max(today_et, latest_game) if latest_game else today_et

        cache_stats = {
            "season": season,
            "file": str(games_path(season).relative_to(DATA_DIR.parent)),
            "games": len(game_list),
            "new_or_updated_this_run": len(new_records),
            "missing_games": len(missing_rows),
            "latest_game_date": latest_game.isoformat() if latest_game else None,
        }
        payload, meta, csv_rows = build_public_data(
            game_list, players, league, state, context, mapping, injury_details, unmatched,
            warnings, reference, cache_stats,
        )
        if not payload["players"]:
            log.error("No players built; refusing to overwrite existing data")
            return 1

        write_outputs(payload, meta, csv_rows)
        write_unmatched(unmatched)

        log.info("Wrote %s players (%s FA), %s games, %s warnings",
                 len(payload["players"]), meta["counts"]["free_agents"], len(game_list), len(meta["warnings"]))
        for warning in meta["warnings"]:
            log.warning("DATA: %s", warning)
        log.info("=== Update complete: %s ===", meta["generated_at_hkt"])
        return 0
    except Exception:
        log.exception("Fatal error during update; existing data files were not replaced")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
