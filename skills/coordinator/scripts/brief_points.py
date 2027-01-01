"""The "## Points" section of a delegate's brief, which says how the user will know that the result is good."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import watch_agents
from check_error import CheckError

MOST_POINTS = 3
NOT_VISIBLE = re.compile(r"^[*_`]*not visible to the user[*_`]*:(.*)", re.IGNORECASE)
UNFILLED = re.compile(r"^<[^<>]*>\.?$")
REPLACED = re.compile(r"replaced by the user, (?=\D*\d)[\w/:.-]+(?:,? [\w/:.-]+){0,3}[)\].*_ ]*$", re.IGNORECASE)
BYTE_ORDER_MARK = "\N{ZERO WIDTH NO-BREAK SPACE}"
TEXT_TO_ADD = """\
Right after "## Goal", give the brief one to three points. Each says what the user does and what they then see, or
what a reader understands after one read. For example:

## Points

- Press Esc in the open menu. It closes, and the text typed before is still in the field.

Only when the user will find no difference, as after a refactor, put this one line under the heading instead, with the
reason filled in:

Not visible to the user: <reason>"""


def blocks_under_points(text: str) -> list[tuple[bool, str]] | None:
    """Each top-level list entry and paragraph under the brief's Points heading, on one line, and whether it is a
    list entry. None when the brief has no such heading."""
    outside_code, _ = watch_agents.read_fences(text.removeprefix(BYTE_ORDER_MARK))
    headings = watch_agents.headings_in(outside_code)
    own = next(((number, level) for number, (level, title) in headings.items() if title == "points"), None)
    if own is None:
        return None
    blocks: list[tuple[bool, str]] = []
    entry_indent, continues = 0, False
    for number, raw_line in outside_code:
        line = raw_line.expandtabs(4)
        if number <= own[0]:
            continue
        if number in headings:
            if headings[number][0] <= own[1]:
                break
            entry_indent, continues = 0, False
            continue
        if not line.strip():
            continues = False
            continue
        indent = watch_agents.indent_of(line)
        marker = watch_agents.LIST_MARKER.match(line)
        if marker and indent < (entry_indent or 4):
            blocks.append((True, line[marker.end():].strip()))
            entry_indent = len(marker.group(0))
        elif continues or (entry_indent and indent >= entry_indent):
            is_entry, start = blocks[-1]
            blocks[-1] = is_entry, f"{start} {line.strip()}".strip()
        else:
            blocks.append((False, line.strip()))
            entry_indent = 0
        continues = True
    return blocks


def points_among(blocks: list[tuple[bool, str]]) -> list[str]:
    return [text for is_entry, text in blocks
            if is_entry and text and not NOT_VISIBLE.match(text) and not REPLACED.search(text)]


def has_points(text: str) -> bool:
    return bool(points_among(blocks_under_points(text) or []))


def reasons_among(blocks: list[tuple[bool, str]]) -> list[str]:
    """The reason of each "Not visible to the user:" line, which may stand in the paragraph after it."""
    reasons = []
    for (_, text), (next_is_entry, next_text) in zip(blocks, [*blocks[1:], (True, "")]):
        found = NOT_VISIBLE.match(text)
        if found:
            reason = found.group(1).strip(" *_`")
            reasons.append(next_text if not reason and not next_is_entry else reason)
    return reasons


def points_problem(text: str) -> str | None:
    """What keeps a new delegate from starting with this brief's points, or None."""
    blocks = blocks_under_points(text)
    if blocks is None:
        return 'has no "## Points" heading outside code blocks and comments'
    points = points_among(blocks)
    reasons = reasons_among(blocks)
    if points and reasons:
        return 'has both points and a "Not visible to the user:" line under "## Points". Keep one of the two'
    if reasons:
        has_reason = re.search(r"\w", reasons[0]) and not UNFILLED.match(reasons[0])
        return None if has_reason else 'gives no reason after "Not visible to the user:"'
    unfilled = next((point for point in points if UNFILLED.match(point)), None)
    if unfilled:
        return f'still has the template\'s text as a point under "## Points": {unfilled}'
    if not points:
        return 'has no current point and no "Not visible to the user:" line under "## Points"'
    if len(points) > MOST_POINTS:
        return f'has {len(points)} points under "## Points". The most is {MOST_POINTS}'
    return None


def check_brief(brief: str) -> None:
    """Refuse a new delegate's brief that is not UTF-8 text or whose points do not let it start."""
    try:
        problem = points_problem(Path(brief).read_text(encoding="utf-8"))
    except UnicodeDecodeError as error:
        raise CheckError(f"{brief} is not UTF-8 text. Save it as UTF-8. Nothing was started and the brief was not "
                         "changed") from error
    if problem:
        raise CheckError(f"{brief} {problem}. Nothing was started and the brief was not changed.\n{TEXT_TO_ADD}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check a queued brief's points without starting a delegate or editing the brief.")
    parser.add_argument("brief", help="path to the delegate's brief")
    args = parser.parse_args()
    try:
        check_brief(args.brief)
    except (CheckError, OSError) as error:
        parser.error(str(error))
    print("brief points ok")
