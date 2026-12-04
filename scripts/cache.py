"""Season game cache stored as append-only JSONL.

Appending one line per game keeps daily git diffs small.  A game that is
re-fetched (for a stat correction) is appended again; loading uses the last
record for each game id.  The file is compacted only when duplicates grow
beyond a threshold, avoiding a full rewrite on every run.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from .config import CACHE_DIR, MAX_CACHE_GAMES

log = logging.getLogger(__name__)


def games_path(season: str) -> Path:
    return CACHE_DIR / f"games_{season}.jsonl"


def missing_path(season: str) -> Path:
    return CACHE_DIR / f"missing_{season}.json"


def load_games(season: str) -> dict[str, dict[str, Any]]:
    path = games_path(season)
    games: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return games
    bad = 0
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                bad += 1
                continue
            game_id = str(record.get("id") or "")
            if not game_id:
                bad += 1
                continue
            games[game_id] = record
    if bad:
        log.warning("Skipped %s malformed cache lines in %s", bad, path)
    if len(games) > MAX_CACHE_GAMES:
        log.warning("Cache has %s games (above %s); keeping the newest games", len(games), MAX_CACHE_GAMES)
        ordered = sorted(games.values(), key=lambda g: (g.get("date", ""), g.get("id", "")))
        games = {g["id"]: g for g in ordered[-MAX_CACHE_GAMES:]}
    return games


def append_games(season: str, records: list[dict[str, Any]]) -> None:
    if not records:
        return
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = games_path(season)
    with path.open("a", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


def maybe_compact(season: str, games: dict[str, dict[str, Any]]) -> bool:
    """Rewrite the cache when duplicate lines exceed a modest threshold."""
    # Never rewrite an existing cache to zero records: an empty ``games`` map
    # can mean a transient load failure, and truncating here would destroy the
    # retry source for the next run.
    if not games:
        return False
    path = games_path(season)
    if not path.exists():
        return False
    line_count = sum(1 for _ in path.open("r", encoding="utf-8"))
    if line_count <= len(games) + 30:
        return False
    ordered = sorted(games.values(), key=lambda g: (g.get("date", ""), g.get("id", "")))
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        for record in ordered:
            fh.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    tmp.replace(path)
    log.info("Compacted game cache: %s lines -> %s games", line_count, len(games))
    return True


def load_missing(season: str) -> list[dict[str, Any]]:
    path = missing_path(season)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_missing(season: str, rows: list[dict[str, Any]]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = missing_path(season)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def write_json_atomic(path: Path, data: Any, *, indent: int | None = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=indent)
        fh.write("\n")
    os.replace(tmp, path)
