"""What delegate_start.py adds to a brief before the delegate reads it: the report headings it lacks, the request to
report on each point, and for a Claude Code delegate the line on the shell commands Claude Code's permission check
stops at."""

from __future__ import annotations

from pathlib import Path

import brief_points
import watch_agents
from check_error import CheckError

BRIEF_TEMPLATE = Path(__file__).resolve().parent.parent / "brief.md"
SHELL_COMMANDS_LINE_START = "Claude Code's permission check stops for the user's answer at a shell command"
SHELL_COMMANDS_LINE = (
    f"{SHELL_COMMANDS_LINE_START} it cannot fully parse, such as `sh -c`, or `rm` on a variable or a glob. "
    "Run one literal command per shell call, and put a multi-step check "
    "in a `.scratch/` script that you run with `sh <file>`. The check also stops at `rm -r` on a folder your shell is "
    "in: `cd` out of the folder in an earlier call. It stops at copying a subagent's `tasks/<id>.output` file too: "
    "have the subagent return its text, and write the file yourself."
)

POINTS_ENTRY_START = "- each point:"
POINTS_REQUEST = (
    "In `REPORT.md` beside this brief, say for each point under \"## Points\" whether it is met, not met or not tried, "
    "and how it was tried."
)
POINTS_REQUEST_WORDS = "met not met or not tried"


def report_section(coordinator_address: str) -> str:
    """brief.md's Report section, from its heading to the end of the brief template's code block."""
    lines = BRIEF_TEMPLATE.read_text(encoding="utf-8").splitlines()
    if "## Report" not in lines:
        raise CheckError(f"no \"## Report\" line in {BRIEF_TEMPLATE}")
    section = []
    for line in lines[lines.index("## Report"):]:
        if line.startswith("```"):
            break
        section.append(line)
    return "\n".join(section).strip().replace("<coordinator's address>", coordinator_address)


def without_entries(section: str, entry_starts: tuple[str, ...]) -> str:
    """The Report section without its list entries that start with one of entry_starts, given in lower case."""
    kept, dropping = [], False
    for line in section.splitlines():
        if not line.startswith("  "):
            dropping = line.lower().startswith(entry_starts)
        if not dropping:
            kept.append(line)
    return "\n".join(kept)


def without_headings(section: str, present: list[str]) -> str:
    """The Report section without its list entries for the report headings the brief already has."""
    kept = without_entries(section, tuple(f"- `## {title}`" for title in present))
    return kept.replace("these three headings", "these headings")


def heading_list(section: str) -> str:
    """The part of brief.md's Report section that asks for the report headings: its lead sentence and list."""
    lines = section.splitlines()
    start = next((number for number, line in enumerate(lines) if line.startswith("Then add these")), None)
    if start is None:
        raise CheckError(f"no \"Then add these\" line in the Report section of {BRIEF_TEMPLATE}")
    kept, in_list = [], False
    for line in lines[start:]:
        if in_list and not line.strip():
            break
        in_list = in_list or line.startswith("- ")
        kept.append(line)
    return "\n".join(kept).replace("Then add these", "In `REPORT.md` beside this brief, add these", 1)


def own_report_section(headings: dict[int, tuple[int, str]]) -> tuple[int | None, int | None]:
    """The line of the brief's own Report heading, and the line of the heading that ends its section. Either is None
    when there is none."""
    start = next((number for number, (_, title) in headings.items() if title == "report"), None)
    if start is None:
        return None, None
    level = headings[start][0]
    return start, next((number for number, (other, _) in headings.items() if number > start and other <= level), None)


def insert_before(text: str, end: int | None, addition: str, closing_line: str | None) -> str:
    """The brief with addition as a paragraph of its own before line end, or at the end of the brief when end is None.
    closing_line closes a block that the brief leaves open."""
    lines = text.splitlines(keepends=True)
    head, tail = "".join(lines[:end]), "" if end is None else "".join(lines[end:])
    line_break = "\r\n" if "\r\n" in text else "\n"
    added = "" if head.endswith(("\n", "\r")) else line_break
    if closing_line and not tail:
        added += closing_line + line_break
    if (head + added).splitlines()[-1:] != [""]:
        added += line_break
    added += addition.replace("\n", line_break) + line_break
    if tail and tail.splitlines()[0].strip():
        added += line_break
    return head + added + tail


def add_report_section(brief: str, coordinator_address: str) -> bool:
    """Add the report headings a brief lacks. True when it did.

    A brief with its own "Report" section gets only the list of missing headings and its lead sentence, at the
    end of that section. Any other brief gets brief.md's Report section appended, without the entry on points when
    the brief has none.
    """
    path = Path(brief)
    with path.open(encoding="utf-8", newline="") as opened:
        text = opened.read()
    outside_code, closing_line = watch_agents.read_fences(text)
    words = " ".join(" ".join(line for _, line in outside_code).split()).lower()
    headings = watch_agents.headings_in(outside_code)
    titles = {title for _, title in headings.values()}
    present = [title for title, _, _ in watch_agents.REPORT_HEADINGS
               if title in titles or f"`## {title}`" in words]
    if len(present) == len(watch_agents.REPORT_HEADINGS):
        return False
    section = report_section(coordinator_address)
    own, own_end = own_report_section(headings)
    if own is not None:
        section = heading_list(section)
    elif not brief_points.has_points(text):
        section = without_entries(section, (POINTS_ENTRY_START,))
    if present:
        section = without_headings(section, present)
    with path.open("w", encoding="utf-8", newline="") as written:
        written.write(insert_before(text, own_end, section, closing_line))
    return True


def add_points_request(brief: str) -> bool:
    """Ask for a report on each point, right after the brief's Report heading, or at the brief's end when it has
    none. True when it did. A brief without points, or one that already asks, is left as it is."""
    path = Path(brief)
    with path.open(encoding="utf-8", newline="") as opened:
        text = opened.read()
    if not brief_points.has_points(text):
        return False
    outside_code, closing_line = watch_agents.read_fences(text)
    own, own_end = own_report_section(watch_agents.headings_in(outside_code))
    asked_in = [line for number, line in outside_code
                if (own is None or number >= own) and (own_end is None or number < own_end)]
    if POINTS_REQUEST_WORDS in " ".join(" ".join(asked_in).lower().replace(",", "").split()):
        return False
    with path.open("w", encoding="utf-8", newline="") as written:
        written.write(insert_before(text, None if own is None else own + 1, POINTS_REQUEST, closing_line))
    return True


def add_shell_commands_line(brief: str) -> bool:
    """Add SHELL_COMMANDS_LINE to a brief without its opening words, before its Report heading or at its end. True when
    it did."""
    path = Path(brief)
    with path.open(encoding="utf-8", newline="") as opened:
        text = opened.read()
    if SHELL_COMMANDS_LINE_START in text:
        return False
    outside_code, closing_line = watch_agents.read_fences(text)
    report = next((number for number, (_, title) in watch_agents.headings_in(outside_code).items() if title == "report"),
                  None)
    line_break = "\r\n" if "\r\n" in text else "\n"
    if report is None:
        head, tail = text, ""
        if head and not head.endswith(("\n", "\r")):
            head += line_break
        if closing_line:
            head += closing_line + line_break
    else:
        lines = text.splitlines(keepends=True)
        head, tail = "".join(lines[:report]), line_break + "".join(lines[report:])
    head = head.rstrip("\r\n") + line_break * 2 if head.strip() else ""
    with path.open("w", encoding="utf-8", newline="") as written:
        written.write(head + SHELL_COMMANDS_LINE + line_break + tail)
    return True
