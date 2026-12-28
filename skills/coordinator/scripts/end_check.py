"""
Whether a delegate may be ended now, and what blocks it. delegate_end.py and
the watcher's `quiet` and `rule ·` lines about quiet delegates ask here.

A delegate's jobs are the live terminals it started, and the ones those
started. Ending the delegate ends them, except one started to outlive it, whose
notice that it ended then reaches nobody. `hc ls` lists the jobs of every
connected machine: one the delegate started there names the delegate's own
address as its parent, and one that job started names `<machine>/<address>`.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import NamedTuple

import config
import fleet
import inbox_state
import watch_agents
import watch_domain
from background_tasks import is_working
from fleet import CheckError

CONNECTED = "connected"
MACHINES_TIMEOUT_SECONDS = 5
ANY_OTHER_MACHINE = "any other machine"


class Job(NamedTuple):
    address: str
    name: str
    program: str
    parent: str

    def __str__(self) -> str:
        return " ".join(part for part in (self.address, self.name, f"({self.program})") if part)


class Look(NamedTuple):
    """The live terminals as `hc ls` lists them, and why each machine it may leave out could not be seen."""
    terminals: list[dict]
    unseen: dict[str, str]


class Blocks(NamedTuple):
    """What blocks ending a delegate that is neither working nor stopped on a dialog. quiet_since is None when
    unknown. Every field after quiet_long_enough is empty when it blocks nothing."""
    quiet_since: dt.datetime | None
    quiet_long_enough: bool
    leftover_tasks: dict[str, str]
    jobs: list[Job]
    unseen: dict[str, str]
    unrelayed_summary: str
    unrelayed: list[str]
    inbox_items: list[dict]

    @property
    def may_end_now(self) -> bool:
        return self.quiet_long_enough and not (self.leftover_tasks or self.jobs or self.unseen or self.unrelayed)

    @property
    def running(self) -> list[str]:
        return [str(job) for job in self.jobs] + [task_line(title) for title in self.leftover_tasks.values()]


def task_line(title: str) -> str:
    return f"background task: {title}"


def counted(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def idle_phrase(hours: int) -> str:
    return "a day" if hours == 24 else "1 hour" if hours == 1 else f"{hours} hours"


def machine_states() -> dict[str, str]:
    try:
        listed = json.loads(fleet.run(["hc", "machine", "ls", "--json"], timeout=MACHINES_TIMEOUT_SECONDS))
        return {machine["name"]: machine["state"] for machine in listed["machines"]}
    except (CheckError, ValueError, KeyError, TypeError) as error:
        return {ANY_OTHER_MACHINE: f"`hc machine ls` failed: {error}"}


def look() -> Look:
    """A machine that connects or drops while `hc ls` runs may be missing from it, so its state is read on both sides."""
    before = machine_states()
    terminals = fleet.listed_terminals()
    after = machine_states()
    unseen = {}
    for machine in {**before, **after}:
        states = [reading.get(machine, "not listed") for reading in (before, after)]
        not_connected = [state for state in states if state != CONNECTED]
        if not_connected:
            unseen[machine] = not_connected[-1]
    return Look(terminals, unseen)


def jobs_of(address: str, terminals: list[dict]) -> list[Job]:
    started_by: dict[str, list[dict]] = {}
    for terminal in terminals:
        if terminal.get("state", "live") == "live" and terminal.get("parent"):
            started_by.setdefault(terminal["parent"], []).append(terminal)
    jobs, parents, reached = [], [address], {address}
    while parents:
        parent = parents.pop(0)
        for terminal in started_by.get(parent, []):
            if terminal["address"] in reached:
                continue
            reached.add(terminal["address"])
            parents.append(terminal["address"])
            jobs.append(Job(terminal["address"], terminal.get("name") or "", terminal.get("agent") or "unknown program",
                            parent))
    return jobs


def report_holds(herd: fleet.Fleet, domain: str, agent: dict, name: str) -> tuple[str, list[str]]:
    """What the delegate's REPORT.md, found as the fleet watcher finds it, holds back from ending it: a few
    words for --list-idle and the refusal's lines. Both are empty when there is nothing to relay."""
    cwds = [member["agent"]["cwd"] for member in herd.members_of(domain)]
    cwd, brief = agent["cwd"], agent.get("brief")
    cwd_is_shared = cwds.count(cwd) > 1
    path, _ = watch_agents.report_mtime(cwd, watch_domain.watch_name(agent), cwd_is_shared, brief)
    if path is None:
        if brief or not cwd_is_shared:
            return "", []
        return "its report cannot be identified", [
            f"cannot tell which REPORT.md is {name}'s: it shares {cwd} with another delegate, its terminal has "
            "no fleet.brief label, and it has none under the briefs folder. Read the reports there"]
    entries = watch_agents.report_entries(path)
    if entries is None:
        return "its report cannot be read", [f"{name}'s report cannot be read, so its findings are unknown: {path}"]
    findings = entries.get("findings", [])
    if not findings:
        return "", []
    summary = f"its report lists {counted(len(findings), 'finding')}"
    return summary, [f"{name}'s report lists {counted(len(findings), 'finding')}, in {path}:",
                     *(f"  finding: {finding}" for finding in findings)]


def inbox_holds(agent: dict, name: str) -> tuple[str, list[str], list[dict]]:
    """What the delegate's inbox holds back from ending it, as report_holds gives it for the report, and its open
    items. An inbox that Inbox does not fully describe holds it back too. A summary left from before Inbox was turned
    off does not."""
    summaries = inbox_state.summaries_by_session()
    items = inbox_state.open_items(agent, summaries)
    held = items if inbox_state.is_installed_for(agent, summaries) else inbox_state.open_items(agent, {})
    why = inbox_state.why_not_known(agent, summaries)
    parts, lines = [], []
    if held:
        count = counted(sum(found["count"] for found in held), "item")
        parts.append(f"its inbox holds {count}")
        lines += [f"{name}'s inbox holds {count}:", *(f"  {inbox_state.line_of(found)}" for found in held)]
    if why:
        parts.append("its inbox is not fully known")
        lines.append(f"{name}'s inbox is not fully known: {why}. Read its terminal for open questions, tasks and findings")
    return " and ".join(parts), lines, items


def blocks_to_relay(herd: fleet.Fleet, domain: str, agent: dict, name: str, inbox_enabled: bool) -> dict:
    """The fields of Blocks that say what the delegate's inbox and report hold that the user has not been given."""
    inbox_summary, inbox_lines, items = inbox_holds(agent, name) if inbox_enabled else ("", [], [])
    report_summary, report_lines = report_holds(herd, domain, agent, name)
    return dict(unrelayed_summary=" and ".join(part for part in (inbox_summary, report_summary) if part),
                unrelayed=inbox_lines + report_lines, inbox_items=items)


def blocks_on(herd: fleet.Fleet, domain: str, agent: dict, name: str, seen: Look, since: dt.datetime | None,
              now: dt.datetime, settings: dict) -> Blocks:
    return Blocks(
        quiet_since=since,
        quiet_long_enough=since is not None and now - since >= dt.timedelta(hours=settings["idle_hours"]),
        leftover_tasks=agent.get("running_tasks") or {},
        jobs=jobs_of(agent["address"], seen.terminals),
        unseen=seen.unseen,
        **blocks_to_relay(herd, domain, agent, name, inbox_enabled=settings["inbox"] != "off"),
    )


def quiet_since(agent: dict, now: dt.datetime) -> dt.datetime | None:
    """When the delegate last responded, or when its terminal started if that is later, since a resumed delegate
    keeps its last response from before it was ended. None when no response is found or it cannot be read."""
    try:
        responded = fleet.quiet_since(agent, now)
    except (OSError, ValueError):
        return None
    return max(responded, agent.get("started_at") or responded) if responded else None


def quiet_delegates(herd: fleet.Fleet, domain: str, now: dt.datetime,
                    settings: dict | None = None) -> list[tuple[dict, str, Blocks]]:
    """The domain's delegates quiet for idle_hours or more, longest first, each with its name and what blocks ending
    it. None for a domain in keep_running. Left out are one that is working or stopped on a dialog, and one whose
    last response cannot be read. settings default to those read when the script started."""
    settings = settings or config.effective_config(domain)
    if domain in set(settings["keep_running"]):
        return []
    idle_window = dt.timedelta(hours=settings["idle_hours"])
    quiet = []
    for member in herd.members_of(domain):
        agent = member["agent"]
        if agent["status"] == "blocked" or is_working(agent):
            continue
        since = quiet_since(agent, now)
        if since is not None and now - since >= idle_window:
            quiet.append((since, agent.get("name") or agent["address"], member))
    if not quiet:
        return []
    seen = look()
    return [(member, name, blocks_on(herd, domain, member["agent"], name, seen, since, now, settings))
            for since, name, member in sorted(quiet, key=lambda row: row[:2])]
