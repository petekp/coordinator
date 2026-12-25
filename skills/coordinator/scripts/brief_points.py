"""The "## Points" section of a delegate's brief, which says how the user will know that the result is good."""

from __future__ import annotations

import re

import watch_agents

MOST_POINTS = 3
NOT_VISIBLE = re.compile(r"^[*_`]*not visible to the user[*_`]*:(.*)", re.IGNORECASE)
UNFILLED = re.compile(r"^<[^<>]*>\.?$")
REPLACED = re.compile(r"replaced by the user,\s*\d", re.IGNORECASE)
TEXT_TO_ADD = """\
Right after "## Goal", give the brief one to three points. Each says what the user does and what they then see, or
what a reader understands after one read. For example:

## Points

- Press Esc in the open menu. It closes, and the text typed before is still in the field.

For work the user will not see or use, put this one line under the heading instead, with the reason filled in:

Not visible to the user: <reason>"""


def blocks_under_points(text: str) -> list[tuple[bool, str]] | None:
    """Each top-level list entry and paragraph under the brief's Points heading, on one line, and whether it is a
    list entry. None when the brief has no such heading."""
    outside_code, _ = watch_agents.read_fences(text)
    headings = watch_agents.headings_in(outside_code)
    own = next(((number, level) for number, (level, title) in headings.items() if title == "points"), None)
    if own is None:
        return None
    blocks: list[tuple[bool, str]] = []
    entry_indent, continues = 0, False
    for number, line in outside_code:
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


def points_problem(text: str) -> str | None:
    """What keeps a new delegate from starting with this brief's points, or None."""
    blocks = blocks_under_points(text)
    if blocks is None:
        return 'has no "## Points" heading outside code blocks and comments'
    points = points_among(blocks)
    reasons = [found.group(1).strip(" *_`") for found in (NOT_VISIBLE.match(block) for _, block in blocks) if found]
    if points and reasons:
        return 'has both points and a "Not visible to the user:" line under "## Points". Keep one of the two'
    if reasons:
        has_reason = re.search(r"\w", reasons[0]) and not UNFILLED.match(reasons[0])
        return None if has_reason else 'gives no reason after "Not visible to the user:"'
    unfilled = next((point for point in points if UNFILLED.match(point)), None)
    if unfilled:
        return f'still has the template\'s text as a point under "## Points": {unfilled}'
    if not points:
        return 'has no list entry and no "Not visible to the user:" line under "## Points"'
    if len(points) > MOST_POINTS:
        return f'has {len(points)} points under "## Points". The most is {MOST_POINTS}'
    return None
