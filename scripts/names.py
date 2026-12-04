"""Name normalisation used to match ESPN box scores to Sleeper players."""

from __future__ import annotations

import re
import unicodedata

_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def normalize_name(name: str | None) -> str:
    """Return a punctuation-, accent- and suffix-insensitive key.

    Examples: ``Luka Dončić`` -> ``luka doncic``; ``P.J. Washington`` ->
    ``pj washington``; ``Robert Williams III`` -> ``robert williams``.
    """
    if not name:
        return ""
    text = unicodedata.normalize("NFKD", name)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("&", " and ").replace("-", " ")
    text = re.sub(r"[^a-z0-9\s]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    parts = text.split()
    while len(parts) > 1 and parts[-1] in _SUFFIXES:
        parts.pop()
    return " ".join(parts)


def clean_display_name(name: str | None) -> str:
    return re.sub(r"\s+", " ", (name or "").strip())
