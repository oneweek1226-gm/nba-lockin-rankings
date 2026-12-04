"""Small HTTP helper with retries and consistent headers."""

from __future__ import annotations

import logging
import time
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import REQUEST_RETRIES, REQUEST_TIMEOUT, RETRY_BACKOFF, USER_AGENT

log = logging.getLogger(__name__)

_session: requests.Session | None = None


def session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        retry = Retry(
            total=REQUEST_RETRIES,
            connect=REQUEST_RETRIES,
            read=REQUEST_RETRIES,
            status=REQUEST_RETRIES,
            backoff_factor=RETRY_BACKOFF,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=16, pool_maxsize=16)
        _session.mount("https://", adapter)
        _session.mount("http://", adapter)
        _session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.8",
        })
    return _session


def get_json(url: str, *, timeout: int = REQUEST_TIMEOUT, params: dict | None = None) -> Any | None:
    """Fetch JSON, returning ``None`` after logging an error instead of raising.

    A failed request must never abort the whole daily update: the caller can
    keep the previous cache and retry on the next run.
    """
    try:
        resp = session().get(url, params=params, timeout=timeout)
        if resp.status_code >= 400:
            log.warning("HTTP %s for %s", resp.status_code, url)
            return None
        return resp.json()
    except (requests.RequestException, ValueError) as exc:
        log.warning("Request failed for %s: %s", url, exc)
        return None
