"""
The parked items in a domain's Later sections, and the three lines a fleet
watcher prints about them at most once a week: the items with no trigger, the
`wakes:` lines that cannot be read, and the items to keep or drop.

An item is kept or dropped when nobody has touched it for KEEP_OR_DROP_DAYS,
or when --resume hides it and it has no trigger. Its age is that of its newest
line in `git blame`, where an uncommitted line is new, or of its
`kept: YYYY-MM-DD` line when that is later. Outside Git only `kept:` gives an age.
"""
from __future__ import annotations

import datetime as dt
import re
import subprocess
from pathlib import Path
from typing import NamedTuple

import backlog
import fleet
import notes_files
import triggers

KEEP_OR_DROP_DAYS = 30
TITLE_CHARS = 60
NAMED_IN_A_LINE = 5
UNREADABLE_CHARS = 80
BLAME_SECONDS = 10
KEPT = re.compile(r"^\s*kept: (\d{4}-\d{2}-\d{2})\s*$", re.MULTILINE)
BLAME_HEADER = re.compile(r"^([0-9a-f]{40,64}) \d+ (\d+)")


class Parked(NamedTuple):
    path: Path
    item: backlog.Item

    @property
    def title(self) -> str:
        return backlog.cut(self.item.title, TITLE_CHARS)

    @property
    def place(self) -> str:
        return f"{self.path.name} line {self.item.line}"


class Read(NamedTuple):
    """The parked items; the key of every trigger anywhere in the notes; and each code fence that never closes,
    as its file and line. The notes are read in full, so that a key they lack is one they no longer hold, when
    complete is true."""
    items: list
    held: set
    open_fences: list
    complete: bool


def later_sections(text: str) -> list[tuple[int, str]]:
    """Each `## Later` section's text with the number of its first line."""
    found, body, in_fence = [], None, False
    for number, line in enumerate(text.splitlines(), start=1):
        if notes_files.FENCE.match(line):
            in_fence = not in_fence
        if not in_fence and notes_files.SECTION_HEADING.match(line):
            body = None
            if line.rstrip() == "## Later":
                body = []
                found.append((number + 1, body))
        elif body is not None:
            body.append(line)
    return [(first, "\n".join(lines)) for first, lines in found]


def read(files: notes_files.DomainFiles) -> Read:
    notes_files.open_section(files.notes)
    texts = [(files.notes, files.notes.read_text())]
    if files.later.is_file():
        texts.append((files.later, files.later.read_text()))
    items, held, open_fences, has_later = [], set(), [], False
    for path, text in texts:
        whole = triggers.wake_lines(text)
        held |= {trigger.key for trigger in whole.triggers}
        if whole.open_fence is not None:
            open_fences.append((path, whole.open_fence + 1))
        for first, section in later_sections(text):
            has_later = True
            items += [Parked(path, item) for item in backlog.items(section, first)
                      if not triggers.checked_off(item.text)]
    return Read(items, held, open_fences, has_later and not open_fences)


def line_times(path: Path, now: float) -> dict[int, float] | None:
    """When each line of the file was last written, from git blame, or None outside Git."""
    real = path.resolve()
    try:
        done = subprocess.run(["git", "-C", str(real.parent), "blame", "--line-porcelain", "--", real.name],
                              capture_output=True, text=True, errors="replace", timeout=BLAME_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode:
        return None
    times, number, uncommitted = {}, 0, False
    for line in done.stdout.split("\n"):
        header = BLAME_HEADER.match(line)
        if header:
            number, uncommitted = int(header.group(2)), not header.group(1).strip("0")
        elif line.startswith("author-time "):
            times[number] = now if uncommitted else float(line.split()[1])
    return times


def days_kept(parked: Parked, today: dt.date) -> int | None:
    """Days since the item's latest `kept:` date, or None when it has none."""
    ages = [triggers.today_after(date, today) for date in KEPT.findall(parked.item.text)]
    return min((age for age in ages if age is not None), default=None)


def days_untouched(parked: Parked, times: dict[int, float] | None, today: dt.date, now: float) -> int | None:
    """The item's age in days, or None when neither Git nor a `kept:` line gives one."""
    ages = [days_kept(parked, today)]
    if times is not None:
        first = parked.item.line
        newest = max(times.get(number, now) for number in range(first, first + len(parked.item.text.splitlines())))
        ages.append((today - dt.date.fromtimestamp(newest)).days)
    return min((age for age in ages if age is not None), default=None)


def where(found: list[Parked]) -> str:
    """"lines 3, 8 of <file>" for each file the items are in."""
    by_file: dict[Path, list[int]] = {}
    for parked in found:
        by_file.setdefault(parked.path, []).append(parked.item.line)
    return " and ".join(f"line{'s' if len(lines) > 1 else ''} {', '.join(map(str, lines))} of {path}"
                        for path, lines in by_file.items())


def review_line(notes: backlog.Notes, parked: list[Parked], now: float) -> str | None:
    """One question's worth of items to keep or drop, or None when there are none. An item kept within
    KEEP_OR_DROP_DAYS is left out."""
    today = dt.date.fromtimestamp(now)
    hidden = {item.line for item in notes.later_hidden_and_shown()[0]} if notes.two_files else set()
    times = {path: line_times(path, now) for path in {one.path for one in parked}}
    old, bare = [], []
    for one in parked:
        kept = days_kept(one, today)
        if kept is not None and kept < KEEP_OR_DROP_DAYS:
            continue
        age = days_untouched(one, times[one.path], today, now)
        if age is not None and age >= KEEP_OR_DROP_DAYS:
            old.append(one)
        elif one.path == notes.files.later and one.item.line in hidden and not triggers.has_trigger(one.item.text):
            bare.append(one)
    asked = sorted(old + bare, key=lambda one: (str(one.path), one.item.line))
    if not asked:
        return None
    reasons = [f"{len(old)} untouched for {KEEP_OR_DROP_DAYS} days" if old else "",
               f"{len(bare)} hidden by --resume with no trigger" if bare else ""]
    return (f"in your notes, {len(asked)} Later item{'s' if len(asked) > 1 else ''} to keep or drop, "
            f"{' and '.join(filter(None, reasons))} · Bring the user the items on {where(asked)} as one question: "
            f"keep or drop each. Delete each dropped one. In each kept one write `kept: {today.isoformat()}` "
            "on a line of its own.")


def untriggered_line(parked: list[Parked]) -> str | None:
    bare = [one for one in parked if not triggers.has_trigger(one.item.text)]
    if not bare:
        return None
    named = ", ".join(f"\"{one.title}\" ({one.place})" for one in bare[:NAMED_IN_A_LINE])
    rest = bare[NAMED_IN_A_LINE:]
    more = f", and {len(rest)} more on {where(rest)}" if rest else ""
    return (f"in your notes, {len(bare)} Later item{'s have' if len(bare) > 1 else ' has'} no trigger: {named}{more} · "
            f"Give each a `due:` or `wakes:` line, as {backlog.TRIM_STEPS} says under Triggers.")


def unreadable_line(domain: str, parked: list[Parked], open_fences: list) -> str | None:
    found = [f"{path.name} line {line} opens a code fence that never closes, which hides every trigger after it"
             for path, line in open_fences]
    found += [f"{one.path.name} line {one.item.line + offset} `{backlog.cut(text, UNREADABLE_CHARS)}`"
              for one in parked for offset, text in triggers.wake_lines(one.item.text).unreadable]
    if not found:
        return None
    more = f", and {len(found) - NAMED_IN_A_LINE} more" if len(found) > NAMED_IN_A_LINE else ""
    return (f"in your notes, {len(found)} trigger line{'s or fences' if len(found) > 1 else ' or fence'} cannot "
            f"be read: {', '.join(found[:NAMED_IN_A_LINE])}{more} · Fix each, as {backlog.TRIM_STEPS} says under "
            f"Triggers. {fleet.SCRIPTS}/parked.py {domain} lists every one.")
