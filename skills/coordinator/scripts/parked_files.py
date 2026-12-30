"""
The parked items whose `wakes: files` line names a file that a new delegate's brief mentions.

The files come from the brief's text, since a new worktree has no changes yet. A path counts when the brief writes it
whole: from the repo's root, or absolute inside the delegate's worktree or the repo's main checkout. A folder in the
trigger matches every path below it. A folder in the brief matches the triggers below it when it is at least
MIN_FOLDER_DEPTH folders deep, because one nearer the root holds too much of the repo to say what the work touches. A
path inside a command in a code span, such as `npx lint --config tools/lint/config.ts`, does not count: the delegate
runs it. One in a fenced code block does.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import backlog
import fleet
import notes_files
import parked_items
import triggers
from due_steps import CODE_FENCE, LIST_ENTRY

MIN_FOLDER_DEPTH = 3
NAMED_AT_MOST = 5
CODE_SPAN = re.compile(r"`([^`\n]+)`")
COMMAND = re.compile(r"[^\s/]+\s")
PATH_STARTS = r"(?<![\w.@%+~/-])"
FILE_ENDS = r"(?![\w@%+~/-]|\.\w)"
FOLDER_ENDS = r"(?:/?\*\*|/\*?)?(?![\w@%+~/*{<[($-]|\.\w)"


def without_commands(brief: str) -> str:
    return CODE_SPAN.sub(lambda span: " " if COMMAND.match(span.group(1)) else span.group(0), brief)


def repo_roots(cwd: str) -> list[str]:
    """The folders an absolute path in the brief may start with: the worktree's root, resolved and as cwd writes it, and
    the repo's main checkout."""
    given = Path(os.path.abspath(os.path.expanduser(cwd)))
    root = fleet.git(str(given), "rev-parse", "--show-toplevel") or os.path.realpath(given)
    as_given = [str(folder) for folder in (given, *given.parents) if os.path.realpath(folder) == root]
    common_dir = fleet.git(str(given), "rev-parse", "--path-format=absolute", "--git-common-dir")
    main = [str(Path(common_dir).parent)] if common_dir and Path(common_dir).name == ".git" else []
    return list(dict.fromkeys([root, *as_given, *main]))


def before_a_path(roots: list[str]) -> str:
    """A pattern for what may stand before a path from the repo's root: nothing, `./`, or a root, also from `~`."""
    home = os.path.expanduser("~")
    homes = [home, os.path.realpath(home)]
    from_home = [start + root[len(one):] for root in roots for one in homes if root.startswith(one + "/")
                 for start in ("~", *homes)]
    return "(?:" + "|".join(re.escape(f"{start}/") for start in [*roots, *from_home, "."]) + ")?"


def folders_above(path: str) -> list[str]:
    """The folders that hold the path and are deep enough to count."""
    parts = path.rstrip("/").split("/")[:-1]
    return ["/".join(parts[:depth]) for depth in range(MIN_FOLDER_DEPTH, len(parts) + 1)]


def mentions(brief: str, path: str, roots: list[str]) -> bool:
    """The brief names the trigger's path, a path below it when it is a folder, or a folder that holds it."""
    if path.endswith("/"):
        folder = re.escape(path.rstrip("/"))
        ways = [folder + "/", folder + FOLDER_ENDS]
    else:
        ways = [re.escape(path) + FILE_ENDS]
    ways += [re.escape(folder) + FOLDER_ENDS for folder in folders_above(path)]
    return re.search(PATH_STARTS + before_a_path(roots) + "(?:" + "|".join(ways) + ")", brief) is not None


def paths_of(item_text: str) -> list[str]:
    """The paths of the item's `wakes: files` lines."""
    return [path.rstrip(",") for trigger in triggers.wake_lines(item_text).triggers if trigger.kind == "files"
            for path in trigger.text.split()[2:] if path.rstrip(",")]


def fences_hiding_files(text: str) -> list[int]:
    """The line of each code fence that never closes and hides a `wakes: files` line under Later. A fence that another
    item's fence closes counts too."""
    found, opened, in_later = [], None, False
    hides_files = holds_an_item = False
    for number, line in enumerate(text.splitlines(), start=1):
        marker = LIST_ENTRY.match(line)
        body = line[marker.end():] if marker else line
        if CODE_FENCE.match(body):
            if opened and hides_files and holds_an_item:
                found.append(opened)
            opened = None if opened else number
            hides_files = holds_an_item = False
        elif notes_files.SECTION_HEADING.match(line):
            in_later = line.rstrip() == "## Later"
        else:
            holds_an_item = holds_an_item or bool(backlog.LIST_ITEM.match(line) or backlog.BLOCK_HEADING.match(line))
            hides_files = hides_files or (in_later and body.strip().startswith("wakes: files "))
    return found + ([opened] if opened and hides_files else [])


def waiting_on(brief: str, parked: list, roots: list[str]) -> list:
    """The parked items that wait on a file the brief mentions."""
    text = without_commands(brief)
    return [one for one in parked if any(mentions(text, path, roots) for path in paths_of(one.item.text))]


def named(found: list, delegate: str) -> str:
    items = ", ".join(f"\"{one.title}\" ({one.place})" for one in found[:NAMED_AT_MOST])
    more = f", and {len(found) - NAMED_AT_MOST} more" if len(found) > NAMED_AT_MOST else ""
    return (f"Parked items that wait on files this brief names: {items}{more}. If one belongs in this work, send it with "
            f"`{fleet.SCRIPTS}/delegate_cap.py --to {delegate} --send \"<the item>\"`, then move it from Later to Open.")


def lines(domain: str, delegate: str, brief_path: str, cwd: str) -> list[str]:
    """What to print about the domain's parked items once the delegate has started. Never raises: the delegate already
    runs."""
    try:
        files = fleet.domain_files(domain)
        read = parked_items.read(files)
        brief = Path(brief_path).read_text(errors="replace")
        found = waiting_on(brief, read.items, repo_roots(cwd))
        texts = [(path, path.read_text()) for path in (files.notes, files.later) if path.is_file()]
        hidden = [f"Parked items after {path.name} line {line} were not checked: the code fence there never closes."
                  for path, text in texts for line in fences_hiding_files(text)]
        return ([named(found, delegate)] if found else []) + hidden
    except Exception as error:
        return [f"The parked items were not checked: {' '.join(str(error).split()) or type(error).__name__}"]


def print_lines(domain: str, delegate: str, brief_path: str, cwd: str) -> None:
    """Print them with each character the output cannot encode escaped, so that printing never raises either."""
    encoding = sys.stdout.encoding or "utf-8"
    for line in lines(domain, delegate, brief_path, cwd):
        print(line.encode(encoding, "backslashreplace").decode(encoding))
