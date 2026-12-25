"""
The watcher's one line about delegates that have not responded for the idle_hours setting.

A thread checks every CHECK_SECONDS, so a slow transcript or `hc machine ls` holds back nothing else the watcher
does, and a check that fails leaves the line out until the next one. The line is built when it is printed, and
leaves out a delegate that started a turn after the check.

A delegate is announced once for each quiet spell, which its session and the time of its last response name. One
announced while a job ran or a machine could not be seen is announced once more when neither blocks its ending.
"""

from __future__ import annotations

import datetime as dt
import threading
import time
from typing import NamedTuple

import config
import end_check
import fleet
from background_tasks import is_working

CHECK_SECONDS = 180
GATHER_SECONDS = 180
ANNOUNCEMENTS_KEPT = 200


class QuietDelegate(NamedTuple):
    name: str
    address: str
    session: str
    turn: int | None
    blocks: end_check.Blocks

    @property
    def spell(self) -> str:
        return self.blocks.quiet_since.isoformat()

    @property
    def held(self) -> bool:
        return bool(self.blocks.running or self.blocks.unseen)


class Check(NamedTuple):
    started_at: float
    idle_hours: int
    delegates: list[QuietDelegate]


def session_or_address(agent: dict) -> str:
    return fleet.session_of(agent) or agent["address"]


def utc(seconds: float) -> dt.datetime:
    return dt.datetime.fromtimestamp(seconds, dt.timezone.utc)


def check(domain: str, agents: list[dict], started_at: float) -> Check:
    """The domain's quiet delegates, by the settings as they are now. A resumed delegate keeps its last response
    from before it was ended, so its terminal must also have run for idle_hours."""
    settings = config.effective_config(domain, base=config.load_config())
    now = utc(started_at)
    newest_terminal_start = now - dt.timedelta(hours=settings["idle_hours"])
    delegates = []
    for member, name, blocks in end_check.quiet_delegates(fleet.Fleet(agents=agents), domain, now, settings):
        agent = member["agent"]
        if agent["started_at"] is None or agent["started_at"] <= newest_terminal_start:
            delegates.append(QuietDelegate(name, agent["address"], session_or_address(agent), agent["turn"], blocks))
    return Check(started_at, settings["idle_hours"], delegates)


def still_quiet(delegate: QuietDelegate, agents: list[dict]) -> bool:
    agent = next((a for a in agents if a["address"] == delegate.address), None)
    return (agent is not None and session_or_address(agent) == delegate.session and agent["turn"] == delegate.turn
            and agent["status"] != "blocked" and not is_working(agent))


def described(delegate: QuietDelegate, now: dt.datetime) -> str:
    blocks = delegate.blocks
    parts = [fleet.age(blocks.quiet_since, now)]
    parts += [f"still runs {'; '.join(blocks.running)}"] if blocks.running else []
    parts += [f"{blocks.unrelayed_summary}, to relay first"] if blocks.unrelayed else []
    return f"{delegate.name} ({', '.join(parts)})"


class QuietReminder:
    def __init__(self, saved: dict, domain: str | None):
        announced = saved.get("quiet_announced")
        self.announced = {session: was for session, was in announced.items() if isinstance(was, dict)} \
            if isinstance(announced, dict) else {}
        self.domain = domain
        self.latest: Check | None = None
        self.finished: Check | None = None
        self.thread: threading.Thread | None = None
        self.next_check_at = 0.0
        self.first_found_at: float | None = None

    def saved_fields(self) -> dict:
        return {"quiet_announced": self.announced}

    def poll(self, agents: list[dict] | None) -> None:
        """Take over the check that finished, if one did, and start another when it is due."""
        now = time.time()
        if self.thread is not None:
            if self.thread.is_alive():
                return
            self.latest, self.thread = self.finished, None
        if not self.domain or agents is None or now < self.next_check_at:
            return
        self.next_check_at = now + CHECK_SECONDS
        self.thread = threading.Thread(target=self.run_check, args=(agents, now), daemon=True)
        self.thread.start()

    def run_check(self, agents: list[dict], started_at: float) -> None:
        try:
            self.finished = check(self.domain, agents, started_at)
        except Exception:
            self.finished = None

    def was_announced(self, delegate: QuietDelegate) -> bool:
        was = self.announced.get(delegate.session, {})
        no_longer_held = bool(was.get("held")) and not delegate.held
        return was.get("quiet_since") == delegate.spell and not no_longer_held

    def to_announce(self, agents: list[dict] | None) -> list[QuietDelegate]:
        return [delegate for delegate in (self.latest.delegates if self.latest else [])
                if still_quiet(delegate, agents or []) and not self.was_announced(delegate)]

    def due(self, agents: list[dict] | None, not_before: float) -> bool:
        """True once the line may end the watch by itself: GATHER_SECONDS after the first delegate was found, so
        that those that go quiet close together share a line, not before not_before, and after a new check."""
        now = time.time()
        if not self.to_announce(agents):
            self.first_found_at = None
            return False
        self.first_found_at = self.first_found_at or now
        due_at = max(self.first_found_at + GATHER_SECONDS, not_before)
        if now < due_at:
            return False
        checked_since_due = self.latest.started_at >= due_at
        if not checked_since_due:
            self.next_check_at = min(self.next_check_at, now)
        return checked_since_due

    def take_line(self, agents: list[dict] | None) -> list[str]:
        """The line for every delegate to announce, now counted as announced, or nothing."""
        delegates = self.to_announce(agents)
        if not delegates:
            return []
        for delegate in delegates:
            self.announced.pop(delegate.session, None)
            self.announced[delegate.session] = {"quiet_since": delegate.spell, "held": delegate.held}
        for session in list(self.announced)[:-ANNOUNCEMENTS_KEPT]:
            del self.announced[session]
        now = utc(time.time())
        unseen = [f"jobs on {machine} could not be seen ({why})" for machine, why in delegates[0].blocks.unseen.items()]
        return [" · ".join([
            f"quiet {end_check.counted(len(delegates), 'delegate')} without a response for "
            f"{end_check.idle_phrase(self.latest.idle_hours)} or more: {', '.join(described(d, now) for d in delegates)}",
            *unseen, f"list the commands that end them with {fleet.SCRIPTS}/delegate_end.py --list-idle"])]
