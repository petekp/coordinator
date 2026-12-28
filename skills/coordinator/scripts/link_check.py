#!/usr/bin/env python3
"""
Say for each link between Coordinator, Herdr, Inbox and Vignette whether it
works on this computer.

  link_check.py [--json]

Each link reads "works", "not installed", "broken" or "not known". Coordinator's
own links are tried with the functions its scripts read with. Another tool's
link is judged by the report that tool writes, in
~/.local/state/<tool>/links.json, or under XDG_STATE_HOME. The check only reads. Exit 0 when nothing is
broken, 1 when a link is broken.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import socket
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import config
import fleet
import inbox_state
from inbox_state import SUMMARY_FORMAT, as_dict, as_list, plural, read_json, session_id, state_home

WORKS, NOT_INSTALLED, BROKEN, NOT_KNOWN = "works", "not installed", "broken", "not known"
NAMES = {"coordinator": "Coordinator", "herdr": "Herdr", "inbox": "Inbox", "vignette": "Vignette"}
REPORT_FORMAT = 1
# Inbox writes its report at least once an hour while its pane is open.
INBOX_REPORT_SECONDS = 2 * 60 * 60
# How many entries the source must hold before a reader that found none counts as broken.
MANY = 3

GOALS = "session goals"
QUESTIONS = "saved questions and tasks"
FINDINGS = "saved findings"
# Each count Inbox labels a terminal with: (line, the kinds it counts, the field Coordinator reads it into).
COUNTS = (("question counts on terminals", inbox_state.SAVED_ASKS, "inbox_asks"),
          ("finding counts on terminals", (inbox_state.FINDING,), "inbox_findings"))

# Links only the reader's report can speak for: (reader, source, what, also needed).
REPORTED_LINKS = (
    ("vignette", "inbox", GOALS, ()),
    ("vignette", "herdr", "the session in front", ()),
    ("inbox", "herdr", "terminals", ()),
    ("inbox", "coordinator", "which session a sub-session reports to", ("herdr",)),
)


@dataclass
class Link:
    tool: str
    source: str
    what: str
    state: str
    detail: str


def herdr_is_running() -> bool:
    """Whether Herdr's core listens. Every `hc` command starts a stopped one, so ask its socket before running any."""
    named = os.environ.get("HC_SOCKET") or os.environ.get("HC_TERMINAL_SOCKET")
    folder = state_home() / "herdr-core" / (os.environ.get("HC_SESSION") or "default")
    for path in [named] if named else sorted(folder.glob("*.sock")):
        if ".holder." in Path(path).name:
            continue
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            probe.settimeout(2)
            try:
                probe.connect(str(path))
                return True
            except OSError:
                pass
    return False


def app_bundle(name: str) -> Path | None:
    candidates = (Path.home() / "Applications" / f"{name}.app", Path("/Applications") / f"{name}.app")
    return next((path for path in candidates if path.exists()), None)


def claude_summaries(summaries: list[dict]) -> list[dict]:
    return [s for s in summaries if s.get("client") == "claude-code" and s.get("format") == SUMMARY_FORMAT]


def is_installed(tool: str) -> bool:
    if tool == "herdr":
        return bool(shutil.which("hc") or app_bundle("Herdr") or (Path.home() / ".local" / "bin" / "hc").exists())
    if tool == "inbox":
        return inbox_state.is_installed()
    if tool == "vignette":
        return app_bundle("Vignette") is not None
    return True


def updated_at(tool: str) -> float:
    """When the tool was last updated, as the newest time the files an update replaces were written or changed.
    An installed app keeps the modified time it was built with. 0 when unknown."""
    paths: list[Path] = []
    if tool in ("vignette", "herdr"):
        bundle = app_bundle(NAMES[tool])
        if bundle:
            paths.append(bundle / "Contents" / "Info.plist")
    if tool == "herdr" and shutil.which("hc"):
        paths.append(Path(shutil.which("hc")))
    if tool == "inbox":
        for folder in inbox_state.inbox_plugins():
            paths.append(folder / ".claude-plugin" / "plugin.json")
            paths += [path for path in folder.glob("*") if path.is_file()]
    if tool == "coordinator":
        paths += Path(__file__).resolve().parent.glob("*.py")
    times = [path.stat() for path in paths if path.exists()]
    return max((max(found.st_mtime, found.st_ctime) for found in times), default=0)


def next_step(reader: str, source: str) -> str:
    return f"Update {NAMES[reader]} and {NAMES[source]}. If it stays broken, report it to the {NAMES[reader]} project."


def not_installed(tools: list[str]) -> str:
    return f"{' and '.join(tools)} {'is' if len(tools) == 1 else 'are'} not installed"


def terminals_link() -> tuple[Link, list[dict]]:
    """Coordinator reading Herdr, and the agents it read."""
    def link(state: str, detail: str) -> Link:
        return Link("coordinator", "herdr", "terminals", state, detail)

    if not shutil.which("hc"):
        local = Path.home() / ".local" / "bin" / "hc"
        if local.exists():
            return link(BROKEN, f"hc is at {local} but not on PATH. Add that folder to PATH."), []
        return link(NOT_INSTALLED, "hc, Herdr's command, is not installed"), []
    if not herdr_is_running():
        return link(NOT_KNOWN, "Herdr is not running. Open Herdr, then run this again."), []
    try:
        listed = fleet.listed_terminals()
        details = [(entry, fleet.terminal_or_none(entry["address"])) for entry in listed]
        read = [(entry, terminal) for entry, terminal in details if terminal is not None]
        agents = [fleet.as_agent(terminal) for entry, terminal in read
                  if fleet.runs_an_agent(entry) or fleet.agent_started_from_its_shell(terminal)]
        running = [fleet.as_agent(terminal) for entry, terminal in read if entry.get("agent")]
    except Exception as error:  # any failure of the real reading functions is what this line reports
        return link(BROKEN, f"Coordinator could not read Herdr's terminals: {error!r}. "
                            f"{next_step('coordinator', 'herdr')}"), []
    if not listed:
        return link(NOT_KNOWN, "Herdr has no terminals open"), agents
    lost = [field for field in ("foreground", "labels") if read and not any(field in terminal for _, terminal in read)]
    blank = [field for field in ("status", "session") if not any(agent[field] for agent in running)]
    if len(running) >= MANY:
        lost += blank
    if lost:
        return link(BROKEN, f"Coordinator found no {' or '.join(lost)} on any terminal Herdr gave it. "
                            f"{next_step('coordinator', 'herdr')}"), agents
    if not read:
        state = BROKEN if len(listed) >= MANY else NOT_KNOWN
        return link(state, f"Herdr lists {len(listed)} terminals and gave Coordinator none of them"), agents
    if blank:
        why = f"found no {' or '.join(blank)}, with too few agents to tell" if running else "found no agent to try"
        return link(NOT_KNOWN, f"Coordinator read {len(read)} terminals and {why}"), agents
    return link(WORKS, f"read {len(read)} of {len(listed)} terminals"), agents


def items_of(summary: dict) -> list[dict]:
    """The summary's open items, as Coordinator reads them for a session whose terminal has no count labels."""
    unlabelled = dict(session=session_id(summary), inbox_asks=0, inbox_status="")
    return inbox_state.open_items(unlabelled, {session_id(summary): summary})


def saved_data_links(summaries: list[dict]) -> list[Link]:
    """Coordinator reading Inbox's summaries, one line for questions and tasks and one for findings."""
    def links(state: str, detail: str) -> list[Link]:
        return [Link("coordinator", "inbox", what, state, detail) for what in (QUESTIONS, FINDINGS)]

    if not is_installed("inbox"):
        return links(NOT_INSTALLED, "Inbox is not installed")
    if config.CONFIG["inbox"] == "off":
        return links(NOT_KNOWN, "Coordinator's config turns Inbox off")
    if not summaries:
        return links(NOT_KNOWN, "Inbox has written no summary of a running session yet")
    known = [s for s in summaries if s.get("format") == SUMMARY_FORMAT]
    others = sorted({inbox_state.shown_format(s) for s in summaries if s not in known})
    if not known:
        return links(BROKEN, f"Inbox writes its summaries in format {', '.join(others)}, and Coordinator reads "
                             f"{SUMMARY_FORMAT}. {next_step('coordinator', 'inbox')}")
    older = sum("handedOff" not in s for s in known)
    notes = []
    if others:
        notes.append(f"skipped {plural(len(summaries) - len(known), 'session')} in format {', '.join(others)}")
    if older:
        notes.append(f"what waits on the agent is not known in {plural(older, 'session')} opened before an Inbox update")
    result = []
    for what, field, kinds in ((QUESTIONS, "asks", inbox_state.SAVED_ASKS), (FINDINGS, "findings", (inbox_state.FINDING,))):
        found = [[item for item in items_of(s) if item["kind"] in kinds] for s in known]
        lacking = sum(not isinstance(s.get(field), list) for s in known)
        untitled = sum(any(not item["title"] for item in items) for items in found)
        read = sum(map(bool, found))
        state = BROKEN
        if lacking:
            detail = f"The summary of {plural(lacking, 'running session')} has no {field} list, which Coordinator reads."
        elif untitled:
            detail = f"Coordinator could not read the text of {what} in {plural(untitled, 'running session')}."
        elif read:
            state, detail = WORKS, "; ".join([f"found in {plural(read, 'running session')}", *notes])
        else:
            state, detail = NOT_KNOWN, "; ".join([f"no running session has {what} to try", *notes])
        if state == BROKEN:
            detail = f"{detail} {next_step('coordinator', 'inbox')}"
        result.append(Link("coordinator", "inbox", what, state, detail))
    return result


def is_stopped(summary: dict) -> bool:
    return any(as_dict(ask).get("kind") == "stop" for ask in as_list(summary.get("asks")))


def counts_links(summaries: list[dict], agents: list[dict]) -> list[Link]:
    """Coordinator reading Inbox's count labels. Inbox sets none for a stopped session, a permission or a dialog."""
    missing = [NAMES[tool] for tool in ("inbox", "herdr") if not is_installed(tool)]
    result = []
    for what, kinds, field in COUNTS:
        counted = {session_id(s) for s in summaries if not is_stopped(s)
                   and any(item["kind"] in kinds and not item["handed_off"] for item in items_of(s))}
        owed = [agent for agent in agents if agent["inbox_session"] in counted]
        labelled = sum(bool(agent[field]) for agent in owed)
        if missing:
            state, detail = NOT_INSTALLED, not_installed(missing)
        elif labelled:
            state, detail = WORKS, f"found on {labelled} of {len(owed)} terminals that have some"
        elif len(owed) >= MANY:
            state = BROKEN
            detail = (f"Inbox counts some in {len(owed)} terminals, and Coordinator found the count on none. "
                      f"{next_step('coordinator', 'inbox')}")
        else:
            state, detail = NOT_KNOWN, "too few terminals have some to tell"
        result.append(Link("coordinator", "inbox", what, state, detail))
    return result


def report_of(tool: str) -> tuple[list[dict], str]:
    """The entries of the tool's report, and what to say of a link that none of them speaks for."""
    path = state_home() / tool / "links.json"
    if not path.exists():
        return [], "has not reported what it read"
    report = as_dict(read_json(path))
    if report.get("format") != REPORT_FORMAT or not isinstance(report.get("links"), list):
        return [], "wrote a report that cannot be understood"
    return [entry for entry in report["links"] if isinstance(entry, dict)], "reports nothing about this link"


def read_time(entry: dict) -> float:
    try:
        return dt.datetime.fromisoformat(str(entry.get("at")).replace("Z", "+00:00")).timestamp()
    except (ValueError, OverflowError, OSError):
        return 0


def goals_field_problem(summaries: list[dict]) -> str:
    """What is wrong with the goals in Inbox's summaries, for a link that no current report speaks for."""
    claude = [s for s in summaries if s.get("client") == "claude-code"]
    if not claude:
        return ""
    formats = {str(s.get("format")) for s in claude}
    if str(SUMMARY_FORMAT) not in formats:
        return f"Inbox writes its summaries in format {', '.join(sorted(formats))}, and Vignette reads {SUMMARY_FORMAT}"
    lacking = sum("goal" not in s for s in claude)
    if lacking >= MANY or lacking == len(claude):
        return "Inbox's summaries have no goal field, which Vignette reads"
    return ""


def judged(reader: str, source: str, what: str, entry: dict, summaries: list[dict]) -> tuple[str, str]:
    if reader == "inbox" and time.time() - read_time(entry) > INBOX_REPORT_SECONDS:
        return NOT_KNOWN, "Inbox's report is over two hours old. Open its pane in Herdr, then run this again."
    updated = max(updated_at(reader), updated_at(source))
    if read_time(entry) < updated:
        return NOT_KNOWN, f"{NAMES[reader]}'s report is older than the last update. Use {NAMES[reader]}, then run this again."
    goals = sum(bool(s.get("goal")) for s in claude_summaries(summaries)) if what == GOALS else 0
    state, found, of = entry.get("state"), entry.get("found"), entry.get("of")
    if state == "failed":
        return BROKEN, (f"{NAMES[reader]} could not read {NAMES[source]}: {entry.get('why') or 'no reason given'}. "
                        f"{next_step(reader, source)}")
    if state == "missing":
        if goals < MANY:
            gone = "Herdr's window was closed" if source == "herdr" else f"{NAMES[source]}'s data was not there"
            return NOT_KNOWN, f"{gone} when {NAMES[reader]} last looked"
        state, found, of = "read", 0, goals
    if state != "read" or not all(type(count) is int and count >= 0 for count in (found, of)):
        return NOT_KNOWN, f"{NAMES[reader]}'s report cannot be understood"
    if of == 0:
        return NOT_KNOWN, f"{NAMES[reader]} had no entry it could use"
    if found:
        return WORKS, f"found {found} of {of}"
    if goals >= MANY:
        return BROKEN, (f"{NAMES[reader]} found no goal, and Inbox's summaries hold {goals}. "
                        f"{next_step(reader, source)}")
    return NOT_KNOWN, f"{NAMES[reader]} found none in {of}, and there is no count to compare"


def reported_links(summaries: list[dict]) -> list[Link]:
    result = []
    for reader, source, what, also in REPORTED_LINKS:
        missing = [NAMES[tool] for tool in (reader, source, *also) if not is_installed(tool)]
        if missing:
            result.append(Link(reader, source, what, NOT_INSTALLED, not_installed(missing)))
            continue
        listed, why = report_of(reader)
        lines = []
        for entry in listed:
            if entry.get("with") == source:
                named = str(entry.get("what") or what)
                lines.append((named, *judged(reader, source, named, entry, summaries)))
        if not lines or (what == GOALS and all(named != GOALS for named, _, _ in lines)):
            lines.insert(0, (what, NOT_KNOWN, f"{NAMES[reader]} {why}"))
        problem = goals_field_problem(summaries) if what == GOALS else ""
        for named, state, detail in lines:
            if problem and named == GOALS and state == NOT_KNOWN:
                state, detail = BROKEN, f"{problem}. {next_step(reader, source)}"
            result.append(Link(reader, source, named, state, detail))
    return result


def check_links() -> list[Link]:
    summaries = inbox_state.read_summaries()
    terminals, agents = terminals_link()
    return [terminals, *saved_data_links(summaries), *counts_links(summaries, agents), *reported_links(summaries)]


def title(link: Link) -> str:
    return f"{NAMES[link.tool]} reads {NAMES[link.source]}: {link.what}"


def printable(text: str) -> str:
    """One line the output can hold, whatever a report put in the text."""
    line = " ".join("".join(char if char.isprintable() else " " for char in text).split())
    encoding = sys.stdout.encoding or "utf-8"
    return line.encode(encoding, "replace").decode(encoding)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args()
    links = check_links()
    if args.json:
        print(json.dumps({"links": [asdict(link) for link in links]}, indent=2))
    else:
        titles = [printable(title(link)) for link in links]
        width = max(map(len, titles))
        for link, name in zip(links, titles):
            print(f"{link.state:<13}  {name:<{width}}  {printable(link.detail)}")
    return 1 if any(link.state == BROKEN for link in links) else 0


if __name__ == "__main__":
    sys.exit(main())
