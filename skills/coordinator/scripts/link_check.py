#!/usr/bin/env python3
"""
Say for each link between Coordinator, Herdr, Inbox and Vignette whether it
works on this computer.

  link_check.py [--json]

Each link reads "works", "not installed", "broken" or "not known". Coordinator's
own links are tried with the functions its scripts read with. Another tool's
link is judged by the report that tool writes, in
~/.local/state/<tool>/links.json. The check only reads. Exit 0 when nothing is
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
from dataclasses import asdict, dataclass
from pathlib import Path

import config
import fleet
import inbox_state

WORKS, NOT_INSTALLED, BROKEN, NOT_KNOWN = "works", "not installed", "broken", "not known"
NAMES = {"coordinator": "Coordinator", "herdr": "Herdr", "inbox": "Inbox", "vignette": "Vignette"}
REPORT_FORMAT = 1
SUMMARY_FORMAT = 1
# How many entries the source must hold before a reader that found none counts as broken.
MANY = 3

GOALS = "session goals"
QUESTIONS = "saved questions and tasks"
FINDINGS = "saved findings"
COUNTS = "counts on terminals"

# The links another tool makes, which only that tool's report can speak for: (reader, source, what, also needed).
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


def home() -> Path:
    return Path.home()


def read_json(path: Path):
    """The file's JSON, or None when there is no file or it cannot be read."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None


def as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def as_list(value) -> list:
    return value if isinstance(value, list) else []


def state_home() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or home() / ".local" / "state")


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
    candidates = (home() / "Applications" / f"{name}.app", Path("/Applications") / f"{name}.app")
    return next((path for path in candidates if path.exists()), None)


def summaries_folder() -> Path:
    return state_home() / "inbox" / "summaries"


def read_summaries() -> list[dict]:
    """The summary Inbox writes for each running session."""
    found = (read_json(path) for path in sorted(summaries_folder().glob("*.json")))
    return [summary for summary in found if isinstance(summary, dict)]


def claude_summaries(summaries: list[dict]) -> list[dict]:
    return [s for s in summaries if s.get("client") == "claude-code" and s.get("format") == SUMMARY_FORMAT]


def session_id(summary: dict) -> str:
    return str(summary.get("sessionId") or "")


def holds_ask(summary: dict) -> bool:
    """Whether the summary lists a question or task. Its asks also hold stops and dialogs, which are never saved."""
    return any(as_dict(ask).get("kind") in ("question", "task") for ask in as_list(summary.get("asks")))


def inbox_plugins() -> list[Path]:
    """The folders Claude Code loads Inbox from: installed from a marketplace, or named as a plugin folder."""
    folders = []
    installed = as_dict(read_json(home() / ".claude" / "plugins" / "installed_plugins.json"))
    for name, entries in as_dict(installed.get("plugins")).items():
        if name.startswith("inbox@"):
            folders += [Path(str(entry.get("installPath") or "")) for entry in map(as_dict, as_list(entries))]
    settings = as_dict(read_json(home() / ".claude" / "settings.json"))
    named = (os.environ.get("CLAUDE_CODE_PLUGIN_DIRS")
             or as_dict(settings.get("env")).get("CLAUDE_CODE_PLUGIN_DIRS") or "")
    for folder in filter(None, str(named).split(os.pathsep)):
        manifest = as_dict(read_json(Path(folder).expanduser() / ".claude-plugin" / "plugin.json"))
        if manifest.get("name") == "inbox":
            folders.append(Path(folder).expanduser())
    return folders


def is_installed(tool: str) -> bool:
    if tool == "herdr":
        return bool(shutil.which("hc") or app_bundle("Herdr") or (home() / ".local" / "bin" / "hc").exists())
    if tool == "inbox":
        # Codex and other apps load Inbox from places of their own, and show it by the summaries it writes.
        return bool(inbox_plugins() or config.CONFIG["inbox_store"] or any(summaries_folder().glob("*.json")))
    if tool == "vignette":
        return app_bundle("Vignette") is not None
    return True


def updated_at(tool: str) -> float:
    """When the tool was last updated, as the newest time the files an update replaces were written or changed.
    An installed app keeps the modified time it was built with. 0 when unknown."""
    paths: list[Path] = []
    if tool == "vignette" or tool == "herdr":
        bundle = app_bundle(NAMES[tool])
        if bundle:
            paths.append(bundle / "Contents" / "Info.plist")
    if tool == "herdr" and shutil.which("hc"):
        paths.append(Path(shutil.which("hc")))
    if tool == "inbox":
        for folder in inbox_plugins():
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
        local = home() / ".local" / "bin" / "hc"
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
    if len(running) >= MANY:
        lost += [field for field in ("status", "session") if not any(agent[field] for agent in running)]
    if lost:
        return link(BROKEN, f"Coordinator found no {' or '.join(lost)} on any terminal Herdr gave it. "
                            f"{next_step('coordinator', 'herdr')}"), agents
    if not read:
        state = BROKEN if len(listed) >= MANY else NOT_KNOWN
        return link(state, f"Herdr lists {len(listed)} terminals and gave Coordinator none of them"), agents
    return link(WORKS, f"read {len(read)} of {len(listed)} terminals"), agents


def saved_data_links(summaries: list[dict]) -> list[Link]:
    """Coordinator reading what Inbox saved, one line for questions and tasks and one for findings."""
    def links(state: str, detail: str) -> list[Link]:
        return [Link("coordinator", "inbox", what, state, detail) for what in (QUESTIONS, FINDINGS)]

    if not is_installed("inbox"):
        return links(NOT_INSTALLED, "Inbox is not installed")
    if config.CONFIG["inbox"] == "off":
        return links(NOT_KNOWN, "Coordinator's config turns Inbox off")
    try:
        store = inbox_state.inbox_store()
        if not inbox_state.is_installed(store):
            return links(NOT_KNOWN, "Inbox has saved nothing for Claude Code yet")
        saved = inbox_state.saved_inbox(store)
        held = {session: inbox_state.inbox_items(dict(session=session, inbox_asks=0, inbox_status=""), store)
                for session in saved}
        raw = json.loads(store.read_text(encoding="utf-8"))
        stored = [value for key, value in raw.items() if key.startswith("s:")]
        versions = sorted({str(value.get("version")) for value in stored} - {str(inbox_state.SESSION_VERSION)})
    except fleet.CheckError as error:
        return links(BROKEN, str(error))
    except Exception as error:  # a renamed field fails inside the real reading functions
        cause = f"it has no {error} field" if isinstance(error, KeyError) else repr(error)
        return links(BROKEN, f"Coordinator could not read what Inbox saved: {cause}. "
                             f"{next_step('coordinator', 'inbox')}")
    if len(stored) - len(saved) >= MANY and len(stored) - len(saved) > len(saved):
        return links(BROKEN, f"Inbox saved its sessions as version {', '.join(versions)}, and Coordinator reads "
                             f"version {inbox_state.SESSION_VERSION}. {next_step('coordinator', 'inbox')}")
    result = []
    claude = claude_summaries(summaries)
    in_summaries_by_what = {QUESTIONS: sum(map(holds_ask, claude)), FINDINGS: sum(bool(s.get("findings")) for s in claude)}
    for what, is_finding in ((QUESTIONS, False), (FINDINGS, True)):
        lines = [[text for _, text in items if text.startswith("finding: ") == is_finding] for items in held.values()]
        with_text = sum(any(not text.endswith(": None") for text in texts) for texts in lines)
        in_summaries = in_summaries_by_what[what]
        if with_text:
            state, detail = WORKS, f"read them for {with_text} of {len(saved)} saved sessions"
        elif any(lines) or in_summaries >= MANY:
            holds = f"{in_summaries} of Inbox's summaries hold some" if in_summaries else "the saved entries have no text"
            state = BROKEN
            detail = f"Coordinator read no {what} from what Inbox saved, and {holds}. {next_step('coordinator', 'inbox')}"
        else:
            state, detail = NOT_KNOWN, f"Inbox has no {what.replace('saved ', '')} to read"
        result.append(Link("coordinator", "inbox", what, state, detail))
    return result


def counts_link(summaries: list[dict], agents: list[dict]) -> Link:
    """Coordinator reading the labels Inbox puts on terminals."""
    def link(state: str, detail: str) -> Link:
        return Link("coordinator", "inbox", COUNTS, state, detail)

    missing = [NAMES[tool] for tool in ("inbox", "herdr") if not is_installed(tool)]
    if missing:
        return link(NOT_INSTALLED, not_installed(missing))
    waiting = {session_id(s) for s in claude_summaries(summaries) if as_dict(s.get("counts")).get("needsYou")}
    owed = [agent for agent in agents if agent["session"] in waiting]
    labelled = sum(bool(agent["inbox_asks"]) for agent in owed)
    if labelled:
        return link(WORKS, f"found them on {labelled} of {len(owed)} terminals with something waiting")
    if len(owed) >= MANY:
        return link(BROKEN, f"Inbox has something waiting in {len(owed)} terminals, and Coordinator found the count on "
                            f"none. {next_step('coordinator', 'inbox')}")
    return link(NOT_KNOWN, "too few terminals have something waiting to tell")


def report_of(tool: str):
    return read_json(home() / ".local" / "state" / tool / "links.json")


def report_entries(report, source: str) -> list[dict]:
    listed = as_list(as_dict(report).get("links")) if as_dict(report).get("format") == REPORT_FORMAT else []
    return [entry for entry in listed if isinstance(entry, dict) and entry.get("with") == source]


def read_time(entry: dict) -> float:
    try:
        return dt.datetime.fromisoformat(str(entry.get("at")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


def goals_field_problem(summaries: list[dict]) -> str:
    """What is wrong with the goals in Inbox's summaries, which no report is needed to see."""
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
    """What a report's entry says about its link."""
    updated = max(updated_at(reader), updated_at(source))
    if read_time(entry) < updated:
        return NOT_KNOWN, f"{NAMES[reader]}'s report is older than the last update. Use {NAMES[reader]}, then run this again."
    goals = sum(bool(s.get("goal")) for s in claude_summaries(summaries)) if what == GOALS else 0
    state, found, of = entry.get("state"), entry.get("found"), entry.get("of")
    if state == "failed":
        return BROKEN, (f"{NAMES[reader]} could not read {NAMES[source]}: {entry.get('why') or 'no reason given'}. "
                        f"{next_step(reader, source)}")
    if state == "missing":
        if goals >= MANY:
            return BROKEN, (f"{NAMES[reader]} found no data from {NAMES[source]}, which holds {goals} goals. "
                            f"{next_step(reader, source)}")
        return NOT_KNOWN, f"{NAMES[reader]} found no data from {NAMES[source]} yet"
    if state != "read" or not isinstance(found, int) or not isinstance(of, int):
        return NOT_KNOWN, f"{NAMES[reader]}'s report cannot be understood"
    if of == 0:
        return NOT_KNOWN, f"{NAMES[reader]} had no entry it could use"
    if found:
        return WORKS, f"found {found} of {of}"
    if goals >= MANY:
        return BROKEN, (f"{NAMES[reader]} read {of} sessions and found no goal, and Inbox's summaries hold {goals}. "
                        f"{next_step(reader, source)}")
    return NOT_KNOWN, f"{NAMES[reader]} found none in {of}, and there is no count to compare"


def reported_links(summaries: list[dict]) -> list[Link]:
    result = []
    for reader, source, what, also in REPORTED_LINKS:
        missing = [NAMES[tool] for tool in (reader, source, *also) if not is_installed(tool)]
        if missing:
            result.append(Link(reader, source, what, NOT_INSTALLED, not_installed(missing)))
            continue
        problem = goals_field_problem(summaries) if what == GOALS else ""
        if problem:
            result.append(Link(reader, source, what, BROKEN, f"{problem}. {next_step(reader, source)}"))
            continue
        report = report_of(reader)
        entries = report_entries(report, source)
        if not entries:
            why = "has not reported what it read" if report is None else "reports nothing about this link"
            result.append(Link(reader, source, what, NOT_KNOWN, f"{NAMES[reader]} {why}"))
        if entries and what == GOALS and not any(entry.get("what") == GOALS for entry in entries):
            detail = f"{NAMES[reader]} reports nothing about this link"
            result.append(Link(reader, source, what, NOT_KNOWN, detail))
        for entry in entries:
            named = str(entry.get("what") or what)
            result.append(Link(reader, source, named, *judged(reader, source, named, entry, summaries)))
    expected = {(reader, source) for reader, source, _, _ in REPORTED_LINKS}
    for reader in ("herdr", "inbox", "vignette"):
        report = report_of(reader)
        for source in NAMES:
            if (reader, source) in expected or not is_installed(reader) or not is_installed(source):
                continue
            for entry in report_entries(report, source):
                named = str(entry.get("what") or "data")
                result.append(Link(reader, source, named, *judged(reader, source, named, entry, summaries)))
    return result


def check_links() -> list[Link]:
    summaries = read_summaries()
    terminals, agents = terminals_link()
    return [terminals, *saved_data_links(summaries), counts_link(summaries, agents), *reported_links(summaries)]


def title(link: Link) -> str:
    return f"{NAMES[link.tool]} reads {NAMES[link.source]}: {link.what}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args()
    links = check_links()
    if args.json:
        print(json.dumps({"links": [asdict(link) for link in links]}, indent=2))
    else:
        width = max(len(title(link)) for link in links)
        for link in links:
            print(f"{link.state:<13}  {title(link):<{width}}  {' '.join(link.detail.split())}")
    return 1 if any(link.state == BROKEN for link in links) else 0


if __name__ == "__main__":
    sys.exit(main())
