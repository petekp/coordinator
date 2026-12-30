"""
What each running session's inbox holds, read from the summaries that Inbox
documents for other tools in docs/for-other-tools.md of petekp/inbox. Inbox
removes a session's summary when the session ends, so delegate_end.py keeps
the open items of a delegate it ends.

Here an item is a dict with kind ("question", "task", "finding", or "ask" for
one that only a terminal's count shows), title, at (milliseconds since 1970,
0 when not known), count, and handed_off, true when it waits on the agent.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path

from claude_transcripts import SESSION_FILES
from fleet import CODEX, HOME, age, session_of

SUMMARY_FORMAT = 1
CLAUDE_CODE_CLIENT, CODEX_CLIENT = "claude-code", "codex"
ITEM_LISTS = ("asks", "findings", "handedOff")
FINDING = "finding"
# The other kinds in asks are open in the agent's own app, and are read from its terminal.
SAVED_ASKS = ("question", "task")
LIVE_KINDS = ("ask", "dialog", "stopped")
# A session file's procStart on macOS, as `ps` writes a start time in UTC. Another form is not compared.
PROCESS_START = re.compile(r"[A-Z][a-z]{2} [A-Z][a-z]{2} +\d+ \d\d:\d\d:\d\d \d{4}")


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
    return Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local" / "state")


def summaries_folder() -> Path:
    return state_home() / "inbox" / "summaries"


def inbox_plugins() -> list[Path]:
    """The folders Claude Code loads Inbox from: a marketplace's that its settings do not disable, or a named
    plugin folder."""
    folders = []
    settings = as_dict(read_json(HOME / ".claude" / "settings.json"))
    enabled = as_dict(settings.get("enabledPlugins"))
    installed = as_dict(read_json(HOME / ".claude" / "plugins" / "installed_plugins.json"))
    for name, entries in as_dict(installed.get("plugins")).items():
        if name.startswith("inbox@") and enabled.get(name) is not False:
            folders += [Path(str(entry.get("installPath") or "")) for entry in map(as_dict, as_list(entries))]
    named = (os.environ.get("CLAUDE_CODE_PLUGIN_DIRS")
             or as_dict(settings.get("env")).get("CLAUDE_CODE_PLUGIN_DIRS") or "")
    for folder in filter(None, str(named).split(os.pathsep)):
        manifest = as_dict(read_json(Path(folder).expanduser() / ".claude-plugin" / "plugin.json"))
        if manifest.get("name") == "inbox":
            folders.append(Path(folder).expanduser())
    return folders


def client_of(summary: dict) -> str:
    return str(summary.get("client") or CLAUDE_CODE_CLIENT)


def is_running(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except (OSError, OverflowError):
        return False
    return True


def process_starts(pids: list[int]) -> dict[int, list[str]]:
    """When each of these processes started, in UTC, as the words `ps` writes. Empty when `ps` cannot say."""
    if not pids:
        return {}
    try:
        listed = subprocess.run(["ps", "-o", "pid=,lstart=", "-p", ",".join(map(str, pids))], capture_output=True,
                                text=True, timeout=5, env={**os.environ, "TZ": "UTC", "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return {}
    rows = [line.split() for line in listed.stdout.splitlines()]
    return {int(row[0]): row[1:] for row in rows if row and row[0].isdigit()}


def has_reused_pid(saved: dict, starts: dict[int, list[str]]) -> bool:
    """Whether the process that now has the session file's pid started at another time than the one that wrote it."""
    recorded = str(saved.get("procStart"))
    now = starts.get(saved["pid"])
    return bool(PROCESS_START.fullmatch(recorded)) and now is not None and now != recorded.split()


def running_sessions() -> dict[str, float]:
    """When the earliest running Claude Code process of each session started, in seconds since 1970."""
    files = [as_dict(read_json(path)) for path in SESSION_FILES.glob("*.json")]
    alive = [saved for saved in files if is_running(saved.get("pid"))]
    starts = process_starts([saved["pid"] for saved in alive])
    started = {}
    for saved in alive:
        at = saved.get("startedAt")
        if isinstance(at, (int, float)) and not has_reused_pid(saved, starts):
            session = str(saved.get("sessionId"))
            started[session] = min(at / 1000, started.get(session, float("inf")))
    return started


def current_summaries() -> list[dict]:
    """The summaries that show Inbox is loaded now. One of Claude Code's can be left from before Inbox was turned
    off, so it counts only when a running process has written it."""
    started = running_sessions()
    return [summary for written, summary in dated_summaries()
            if client_of(summary) != CLAUDE_CODE_CLIENT or written >= started.get(session_id(summary), float("inf"))]


def is_installed() -> bool:
    """Whether anything on this computer has Inbox. A project's settings or a session's arguments can load it, and
    Codex and other apps load it from their own places, so its summaries show it too."""
    return bool(inbox_plugins()) or bool(current_summaries())


def is_installed_for(agent: dict, summaries: dict[str, dict]) -> bool:
    """Whether the agent has Inbox: its own label or summary shows it, or else its app loads Inbox."""
    shows_inbox = agent.get("has_inbox_label") or summary_of(agent, summaries) is not None
    if shows_inbox:
        return True
    if agent.get("program") == CODEX:
        return any(client_of(summary) == CODEX_CLIENT for summary in summaries.values())
    return bool(inbox_plugins())


def holds_the_asks(inbox_setting: str, coordinators: list[dict]) -> bool:
    """Whether Inbox, not the notes, holds a domain's asks: the config's inbox setting leaves it on, and either the
    user's Claude Code loads it or each of the domain's running coordinators has a summary Coordinator reads."""
    if inbox_setting == "off":
        return False
    if inbox_plugins():
        return True
    summaries = {session_id(summary): summary for summary in current_summaries()
                 if summary.get("format") == SUMMARY_FORMAT}
    return bool(coordinators) and all(summary_of(agent, summaries) is not None for agent in coordinators)


def dated_summaries() -> list[tuple[float, dict]]:
    """Every summary, in any format, with when it was written, the last written one last."""
    found = []
    for path in summaries_folder().glob("*.json"):
        try:
            written = path.stat().st_mtime
        except OSError:
            continue
        summary = read_json(path)
        if isinstance(summary, dict):
            found.append((written, path.name, summary))
    return [(written, summary) for written, _, summary in sorted(found, key=lambda entry: entry[:2])]


def read_summaries() -> list[dict]:
    return [summary for _, summary in dated_summaries()]


def session_id(summary: dict) -> str:
    return str(summary.get("sessionId") or "")


def summaries_by_session() -> dict[str, dict]:
    return {session_id(summary): summary for summary in read_summaries()}


def summary_of(agent: dict, summaries: dict[str, dict]) -> dict | None:
    return summaries.get(agent.get("inbox_session") or session_of(agent))


def shown_format(summary: dict) -> str:
    return json.dumps(summary.get("format"))


def why_not_known(agent: dict, summaries: dict[str, dict]) -> str:
    """Why the agent's summary does not say everything its inbox holds open. Empty when it does, or without Inbox."""
    if not is_installed_for(agent, summaries):
        return ""
    summary = summary_of(agent, summaries)
    if summary is None:
        return "Inbox keeps no summary of its session"
    if summary.get("format") != SUMMARY_FORMAT:
        return f"its summary has format {shown_format(summary)}, and Coordinator reads format {SUMMARY_FORMAT}"
    missing = [name for name in ITEM_LISTS if not isinstance(summary.get(name), list)]
    if missing == ["handedOff"]:
        return "an older Inbox wrote its summary, without what waits on the agent"
    return f"its summary has no {' or '.join(missing)} list" if missing else ""


def not_known_line(tasks: list[str]) -> str:
    return (f"Not fully known, so read the terminal for questions, tasks and findings: the inbox of "
            f"{', '.join(f'[{task}]' for task in tasks)}.")


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def time_from(at) -> dt.datetime | None:
    """The time that at gives in milliseconds since 1970. None when it gives none, or one Python cannot hold."""
    try:
        return dt.datetime.fromtimestamp(at / 1000, dt.timezone.utc) if at else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def printable(title) -> str:
    """The title without half of an emoji that a cut left, which print cannot encode."""
    return str(title or "").encode("utf-8", "replace").decode("utf-8")


def item(entry: dict, kind: str, *, handed_off: bool = False, count: int = 1) -> dict:
    at = entry.get("at")
    return dict(kind=kind, title=printable(entry.get("title")), at=at if time_from(at) else 0,
                count=count, handed_off=handed_off)


def open_items(agent: dict, summaries: dict[str, dict]) -> list[dict]:
    """What the agent's inbox holds open, as far as its summary and its terminal's labels say. The labels stand in
    for asks without a readable summary, and for findings they count beyond those the summary lists."""
    summary = summary_of(agent, summaries) or {}
    if summary.get("format") != SUMMARY_FORMAT:
        summary = {}
    asks, findings, handed_off = (list(map(as_dict, as_list(summary.get(name)))) for name in ITEM_LISTS)
    items = [item(ask, ask["kind"]) for ask in asks if ask.get("kind") in SAVED_ASKS]
    if not isinstance(summary.get("asks"), list) and agent["inbox_asks"]:
        items.append(item({"title": agent["inbox_status"]}, "ask", count=agent["inbox_asks"]))
    items += [item(finding, FINDING) for finding in findings]
    items += [item(entry, entry["kind"], handed_off=True) for entry in handed_off
              if entry.get("kind") in (*SAVED_ASKS, FINDING)]
    shown = agent.get("inbox_findings", 0)
    unlisted = shown - len(findings_in(items))
    if unlisted > 0:
        title = f"{plural(unlisted, 'finding')} not in an Inbox summary; its terminal shows {shown}"
        items.append(item({"title": title}, FINDING, count=unlisted))
    return items


def items_in_record(record: dict) -> list[dict]:
    """The items delegate_end.py saved in a delegate's ended record, none for one made before it saved them."""
    return [item(entry, str(entry.get("kind")), count=entry.get("count", 1))
            for entry in map(as_dict, as_list(record.get("open_items")))]


def findings_in(items: list[dict]) -> list[dict]:
    return [found for found in items if found["kind"] == FINDING]


def questions_and_tasks_in(items: list[dict]) -> list[dict]:
    return [found for found in items if found["kind"] != FINDING]


def waiting_on_the_user(items: list[dict]) -> list[dict]:
    """The questions and tasks the user has not answered or handed to the agent."""
    return [found for found in questions_and_tasks_in(items) if not found["handed_off"]]


def line_of(found: dict) -> str:
    if found["kind"] == "ask":
        return f"not in an Inbox summary; its terminal shows {plural(found['count'], 'ask')}: {found['title']}"
    return f"{found['kind']}: {found['title']}"


def added_at(found: dict) -> dt.datetime | None:
    """When the item was added. None when not known."""
    return time_from(found["at"])


def waited(ask: dict, now: dt.datetime) -> str:
    """How long an ask has waited: "now" for what the terminal shows now, "?" for one saved without a time."""
    return age(ask["since"], now) if ask["since"] or ask["kind"] not in LIVE_KINDS else "now"
