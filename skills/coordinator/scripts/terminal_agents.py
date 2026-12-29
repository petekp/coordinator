"""What a herdr-core terminal is as a fleet agent: the agent record the coordinator scripts read, whether it runs
Claude Code or Codex, and how long it has been quiet."""

from __future__ import annotations

import datetime as dt
import os

from background_tasks import only_waiting, running_tasks, still_running
from claude_transcripts import last_response
from fleet_sessions import session_of, session_of_process
from terminal_fields import label_count, session_in_arguments, started_at, status_since

AGENT_PROGRAM = "claude-code"
CLAUDE = "claude"
CODEX = "codex"
AGENT_COMMANDS = (CLAUDE, CODEX)
AGENT_NAMES = {CLAUDE: "Claude Code", CODEX: "Codex"}


def as_agent(terminal: dict) -> dict:
    """One agent, from a terminal as `hc get` prints it."""
    labels = terminal.get("labels") or {}
    foreground = terminal.get("foreground") or {}
    status = terminal.get("status") or {}
    has_own_tab = bool(labels.get("herdr.tab"))
    return dict(
        address=terminal["address"],
        name=terminal.get("name"),
        started_at=started_at(terminal),
        status=status.get("state"),
        status_since=status_since(terminal),
        still_running=still_running(terminal),
        running_tasks=running_tasks(terminal),
        only_waiting=only_waiting(terminal),
        turn=terminal.get("turn"),
        cwd=foreground.get("cwd") or terminal.get("cwd") or "",
        parent=terminal.get("parent"),
        session=session_of_terminal(terminal),
        inbox_session=inbox_session_of_terminal(terminal),
        has_inbox_label=bool(labels.get("inbox.session")),
        program=program_of(terminal),
        agent_in_foreground=agent_started_from_its_shell(terminal),
        role=labels.get("fleet.role"),
        domain=labels.get("fleet.domain"),
        fleet_parent=labels.get("fleet.parent"),
        inbox_title=labels.get("inbox.title"),
        task=labels.get("fleet.task"),
        brief=labels.get("fleet.brief"),
        parked=labels.get("fleet.parked"),
        model=labels.get("fleet.model"),
        effort=labels.get("fleet.effort"),
        runtime="herdr",
        tab_label=(labels.get("where") or "").split(" / ", 1)[-1] if has_own_tab else "",
        space=labels.get("herdr.space"),
        tab=labels.get("herdr.tab"),
        inbox_asks=label_count(labels, "inbox.needs-you"),
        inbox_findings=label_count(labels, "inbox.findings"),
        inbox_status=labels.get("inbox.status") or "",
    )


def session_of_terminal(terminal: dict) -> str:
    """The session the terminal's agent runs. A Claude Code process's own session comes first, so a fleet.session
    label left from a Codex delegate cannot name it. A Codex delegate's session is its fleet.session label."""
    labels = terminal.get("labels") or {}
    foreground = terminal.get("foreground") or {}
    runs_claude_code = program_of(terminal) == CLAUDE
    own_session = session_of_process(foreground.get("pid")) if runs_claude_code else ""
    return (own_session or labels.get("fleet.session") or labels.get("inbox.session")
            or session_in_arguments(foreground.get("argv") or []))


def inbox_session_of_terminal(terminal: dict) -> str:
    """The id Inbox knows the terminal's session by, which is the one the agent's own app gives it. A Codex
    delegate's fleet.session label holds an id that delegate_start.py made up."""
    labels = terminal.get("labels") or {}
    own_codex_session = labels.get("inbox.session") or labels.get("codex.session")
    return (own_codex_session if program_of(terminal) == CODEX else "") or session_of_terminal(terminal)


def runs_an_agent(listed_terminal: dict) -> bool:
    """A terminal as `hc ls` lists it: its foreground program is Claude Code, or reports a status."""
    return listed_terminal.get("agent") == AGENT_PROGRAM or listed_terminal.get("status") is not None


SETTLED_STATUSES = ("idle", "done", "blocked", "error")


def quiet_since(agent: dict, now: dt.datetime) -> dt.datetime | None:
    """When the delegate last responded: from its Claude Code transcript, or for Codex, whose transcript these
    scripts do not read, when herdr-core last saw its status change while settled. None when unknown."""
    if agent.get("program") == CODEX:
        return agent.get("status_since") if agent.get("status") in SETTLED_STATUSES else None
    return last_response(session_of(agent), now)


def foreground_command(terminal: dict) -> str:
    argv = (terminal.get("foreground") or {}).get("argv") or []
    return os.path.basename(argv[0]) if argv else ""


def program_of(terminal: dict) -> str:
    """The agent in the terminal's foreground. When none runs there, CODEX for a terminal labelled
    fleet.agent=codex, else CLAUDE."""
    command = foreground_command(terminal)
    if command in AGENT_COMMANDS:
        return command
    return CODEX if (terminal.get("labels") or {}).get("fleet.agent") == CODEX else CLAUDE


def agent_started_from_its_shell(terminal: dict) -> bool:
    """`hc ls` lists such a terminal by its shell, with no status; `hc get` shows the agent in the foreground."""
    return foreground_command(terminal) in AGENT_COMMANDS
