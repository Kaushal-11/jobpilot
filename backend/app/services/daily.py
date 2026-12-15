"""Once-a-day markers for scheduled runs.

n8n asks for the watchlist check every hour, so that a PC started late in the day still
gets that day's check. The check itself costs Claude calls, so it runs at most once per
local calendar day: the date of the last run is kept in `data/daily_runs.json`, which
survives backend restarts.
"""

import json
import logging
import threading
from datetime import date, datetime
from pathlib import Path

from app.config import get_settings

log = logging.getLogger("jobpilot.daily")
_lock = threading.Lock()


def _path() -> Path:
    return get_settings().db_path.parent / "daily_runs.json"


def _read(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def today() -> date:
    """The local calendar day of this PC."""
    return datetime.now().astimezone().date()


def last_run(name: str, path: Path | None = None) -> date | None:
    value = _read(path or _path()).get(name)
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def claim_today(name: str, path: Path | None = None, *, on: date | None = None) -> bool:
    """Mark `name` as run today. False if it already ran today (then nothing changes)."""
    path = path or _path()
    day = on or today()
    with _lock:
        data = _read(path)
        if data.get(name) == day.isoformat():
            return False
        data[name] = day.isoformat()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    log.info("Daily run '%s' claimed for %s", name, day)
    return True


def mark_today(name: str, path: Path | None = None, *, on: date | None = None) -> None:
    """Record a run for today even if one was already recorded (manual runs)."""
    path = path or _path()
    day = on or today()
    with _lock:
        data = _read(path)
        data[name] = day.isoformat()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
