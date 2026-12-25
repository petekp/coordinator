"""
Fields of a terminal, as `hc get` prints it, that fleet.as_agent reads.
"""
from __future__ import annotations

import datetime as dt


def session_in_arguments(argv: list[str]) -> str:
    for flag in ("--session-id", "--resume"):
        if flag in argv[:-1]:
            return argv[argv.index(flag) + 1]
    return ""


def time_in(terminal: dict, field: str) -> dt.datetime | None:
    """A time herdr-core gives in milliseconds, or None when it gave none."""
    milliseconds = terminal.get(field)
    return dt.datetime.fromtimestamp(milliseconds / 1000, dt.timezone.utc) if milliseconds else None


def started_at(terminal: dict) -> dt.datetime | None:
    return time_in(terminal, "created_ms")


def status_since(terminal: dict) -> dt.datetime | None:
    """When the terminal's status last changed."""
    return time_in(terminal, "status_ms")


def label_count(labels: dict, key: str) -> int:
    """A count label the inbox mod writes, such as "2". 0 when it is missing or not a whole number."""
    value = str(labels.get(key) or "").strip()
    return int(value) if value.isdigit() else 0
