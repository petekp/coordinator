"""
The triggers of one parked item: its `due: YYYY-MM-DD` marks and its `wakes:` lines.

A `wakes:` line stands on its own inside the item, in lower case:

  wakes: release <owner>/<repo> <version>
  wakes: closed <owner>/<repo>#<number>
  wakes: files <path> <path>      relative to the repo's root; a folder ends in /
  wakes: slot
  wakes: user
  wakes: event <words>

A line that starts "wakes:" and fits none of these is unreadable. Text inside
code fences does not count.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import NamedTuple

from due_steps import CHECKED_BOX, CODE_FENCE, LIST_ENTRY, dated_steps

WAKES = re.compile(r"^wakes:", re.IGNORECASE)
REPO = r"(?P<repo>[A-Za-z0-9][\w-]*/(?!\.{1,2}(?![\w.-]))[\w.-]+)"
VERSION = re.compile(r"v?(\d+(?:\.\d+)*)", re.ASCII)
KINDS = {
    "release": re.compile(rf"wakes: release {REPO} v?(?P<version>\d+(?:\.\d+)*)", re.ASCII),
    "closed": re.compile(rf"wakes: closed {REPO}#(?P<number>[1-9]\d*)", re.ASCII),
    "files": re.compile(r"wakes: files(?P<paths>(?: +(?![/~])\S+)+)"),
    "slot": re.compile(r"wakes: slot"),
    "user": re.compile(r"wakes: user"),
    "event": re.compile(r"wakes: event (?P<words>\S.*)"),
}


class Trigger(NamedTuple):
    """One `wakes:` line. key names what it waits for, the same however the line is indented or spelled."""
    kind: str
    key: str
    repo: str = ""
    number: int = 0
    version: str = ""
    text: str = ""


class WakeLines(NamedTuple):
    """The triggers, and each unreadable line with its offset from the first line of the text. open_fence is the
    offset of a code fence that never closes, which hides every line after it, or None."""
    triggers: list
    unreadable: list
    open_fence: int | None


def parse(line: str) -> Trigger | None:
    """The trigger a stripped line holds, or None when it fits no kind."""
    for kind, pattern in KINDS.items():
        match = pattern.fullmatch(line)
        if not match:
            continue
        found = match.groupdict()
        repo = (found.get("repo") or "").lower()
        number = int(found.get("number") or 0)
        version = found.get("version") or ""
        if kind == "closed":
            key = f"closed {repo}#{number}"
        elif kind == "release":
            key = f"release {repo} {version}"
        else:
            key = " ".join(line[len("wakes: "):].split())
        return Trigger(kind, key, repo, number, version, line)
    return None


def wake_lines(text: str) -> WakeLines:
    found, unreadable, open_fence = [], [], None
    for offset, line in enumerate(text.splitlines()):
        marker = LIST_ENTRY.match(line)
        body = line[marker.end():] if marker else line
        if CODE_FENCE.match(body):
            open_fence = offset if open_fence is None else None
            continue
        body = body.strip()
        if open_fence is not None or not WAKES.match(body):
            continue
        trigger = None if marker else parse(body)
        if trigger:
            found.append(trigger)
        else:
            unreadable.append((offset, line.strip()))
    return WakeLines(found, unreadable, open_fence)


def checked_off(item_text: str) -> bool:
    """The item's first line is checked off with [x]."""
    first = next((line for line in item_text.splitlines() if line.strip()), "")
    marker = LIST_ENTRY.match(first)
    return bool(marker and CHECKED_BOX.match(first[marker.end():].replace("*", "")))


def due_dates(item_text: str) -> list[str]:
    return list(dict.fromkeys(date for date, _, _ in dated_steps(item_text)))


def has_trigger(item_text: str) -> bool:
    return bool(due_dates(item_text) or wake_lines(item_text).triggers)


def shown_after_title(item_text: str) -> str:
    """The item's triggers, to print after its first line. Empty when it has none or is checked off."""
    if checked_off(item_text):
        return ""
    found = [f"due: {date}" for date in due_dates(item_text)]
    found += [trigger.text for trigger in wake_lines(item_text).triggers]
    return "".join(f" · {one}" for one in found)


def version_of(tag: str) -> tuple[int, ...] | None:
    """The tag's numbers, or None for a tag that is not only a version, such as v2.0.0-rc.1."""
    match = VERSION.fullmatch(tag)
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def at_least(found: tuple[int, ...], wanted: tuple[int, ...]) -> bool:
    width = max(len(found), len(wanted))
    return found + (0,) * (width - len(found)) >= wanted + (0,) * (width - len(wanted))


def today_after(date: str, today: dt.date) -> int | None:
    """How many days ago the date was, or None for a date that does not exist."""
    try:
        return (today - dt.date.fromisoformat(date)).days
    except ValueError:
        return None
