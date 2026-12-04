"""Fantasy-point and Lock-In probability calculations.

The league's Sleeper scoring settings are mirrored in :data:`config.SCORING`.
Every bonus is additive: a triple-double is DD (+1) plus TD (+2), and a
50-point game is 40+ (+2) plus 50+ (+2).
"""

from __future__ import annotations

from typing import Any, Iterable

from .config import SCORING, WEEKLY_GAMES


def _num(value: Any) -> float:
    if value is None or value == "":
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def compute_fp(stats: dict[str, Any]) -> tuple[float, dict[str, float]]:
    """Return ``(fantasy_points, bonus_breakdown)`` for one game.

    ``stats`` uses short keys: pts, tpm, reb, ast, stl, blk, to, tf, ff.
    The returned bonus mapping contains the *points* contributed by each
    bonus, so the values sum directly into the final FP.
    """
    pts = _num(stats.get("pts"))
    tpm = _num(stats.get("tpm"))
    reb = _num(stats.get("reb"))
    ast = _num(stats.get("ast"))
    stl = _num(stats.get("stl"))
    blk = _num(stats.get("blk"))
    to = _num(stats.get("to"))
    tf = _num(stats.get("tf"))
    ff = _num(stats.get("ff"))

    categories = sum(1 for value in (pts, reb, ast, stl, blk) if value >= 10)
    is_dd = categories >= 2
    is_td = categories >= 3

    bonus = {
        "dd": SCORING["dd"] if is_dd else 0.0,
        "td": SCORING["td"] if is_td else 0.0,
        "b40": SCORING["bonus_pt_40p"] if pts >= 40 else 0.0,
        "b50": SCORING["bonus_pt_50p"] if pts >= 50 else 0.0,
        "b15ast": SCORING["bonus_ast_15p"] if ast >= 15 else 0.0,
        "b20reb": SCORING["bonus_reb_20p"] if reb >= 20 else 0.0,
    }

    fp = (
        pts * SCORING["pts"]
        + tpm * SCORING["tpm"]
        + reb * SCORING["reb"]
        + ast * SCORING["ast"]
        + stl * SCORING["stl"]
        + blk * SCORING["blk"]
        + to * SCORING["to"]
        + tf * SCORING["tf"]
        + ff * SCORING["ff"]
        + sum(bonus.values())
    )
    return round(fp, 2), bonus


def hit_rate(games: Iterable[dict[str, Any]], threshold: float) -> float | None:
    """Share of games at or above ``threshold``; ``None`` for an empty sample."""
    rows = list(games)
    if not rows:
        return None
    return sum(1 for game in rows if _num(game.get("fp")) >= threshold) / len(rows)


def weekly_probability(rate: float | None, games: float = WEEKLY_GAMES) -> float | None:
    """Probability of at least one hit across ``games`` independent games.

    Formula required by the specification: ``1 - (1 - hit_rate) ** 3.5``.
    This is an illustrative benchmark, not a guarantee: real game outcomes are
    correlated and the 3.5 figure is a planning assumption.
    """
    if rate is None:
        return None
    rate = max(0.0, min(1.0, float(rate)))
    return 1.0 - (1.0 - rate) ** games


def bonus_label(bonus: dict[str, float]) -> str:
    """Compact human-readable bonus string used in diagnostics."""
    labels = {
        "dd": "DD",
        "td": "TD",
        "b40": "40+",
        "b50": "50+",
        "b15ast": "15AST",
        "b20reb": "20REB",
    }
    parts = [f"{labels[key]}+{int(value)}" for key, value in bonus.items() if value]
    return " / ".join(parts)
