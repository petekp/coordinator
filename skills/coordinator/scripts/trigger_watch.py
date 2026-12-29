"""
A fleet watcher's check of the triggers on parked items.

A trigger that has happened is remembered by its own key, such as
"closed example/app#198", never by the item that holds it, and only once its
line is printed. It is forgotten only when the notes were read in full and no
longer hold it.
"""
from __future__ import annotations

import time

import fleet
import parked_items
import trigger_lookups
import triggers
from watch_cache import WATCHER_GAP_THAT_FORGETS_FAILURES_SECONDS, github_blind_limit, is_network_loss

LOOKED_UP = ("closed", "release")
MOST_LINES = 3
ITEMS_NAMED = 5
FAILING_SECONDS = 900


def waiting_triggers(items: list) -> dict:
    """Each trigger GitHub can answer, by key, with the titles of the items that wait on it."""
    found: dict = {}
    for parked in items:
        for trigger in triggers.wake_lines(parked.item.text).triggers:
            if trigger.kind in LOOKED_UP:
                titles = found.setdefault(trigger.key, (trigger, []))[1]
                if parked.title not in titles:
                    titles.append(parked.title)
    return found


def named(titles: list) -> str:
    more = f" and {len(titles) - ITEMS_NAMED} more" if len(titles) > ITEMS_NAMED else ""
    return ", ".join(f"\"{title}\"" for title in titles[:ITEMS_NAMED]) + more


class TriggerWatch:
    def __init__(self, saved: dict, domain: str | None, enabled: bool, started_at: float):
        self.domain = domain
        self.enabled = enabled
        fired = saved.get("triggers_fired")
        self.fired = set(fired) if isinstance(fired, list) else set()
        failures = saved.get("trigger_failures")
        self.failures = failures if isinstance(failures, dict) else {}
        clock = saved.get("clock")
        watched_lately = bool(clock) and started_at - clock[0] <= WATCHER_GAP_THAT_FORGETS_FAILURES_SECONDS
        if not watched_lately:
            self.failures = {key: entry for key, entry in self.failures.items() if entry.get("told")}
        self.happened: dict = {}
        self.failing: dict = {}
        self.next_check_at = started_at if domain else float("inf")

    def check(self, clock) -> None:
        self.next_check_at = time.time() + trigger_lookups.CHECK_SECONDS
        try:
            notes = parked_items.read(fleet.domain_files(self.domain))
        except Exception:
            return
        if notes.complete:
            self.fired &= notes.held
            self.failures = {key: entry for key, entry in self.failures.items() if key in notes.held}
        self.happened = {key: found for key, found in self.happened.items() if key in notes.held}
        self.failing = {key: found for key, found in self.failing.items() if key in notes.held}
        if not self.enabled:
            return
        for key, (trigger, titles) in waiting_triggers(notes.items).items():
            if key in self.fired:
                continue
            try:
                what, failure = trigger_lookups.look_up(trigger)
            except Exception as error:
                what, failure = None, f"{type(error).__name__}: {error}"[:200]
            if failure:
                if self._failed(key, titles, failure, clock):
                    break
                continue
            self.failures.pop(key, None)
            self.failing.pop(key, None)
            if what:
                self.happened[key] = (what, titles)
            else:
                self.happened.pop(key, None)

    def _failed(self, key: str, titles: list, reason: str, clock) -> bool:
        """Note the failed lookup. True when this Mac cannot reach GitHub, so the rest would fail too."""
        entry = self.failures.get(key)
        if is_network_loss(reason):
            if entry and not entry.get("told"):
                del self.failures[key]
            return True
        if not entry:
            entry = self.failures[key] = {"since": time.time()}
        limit = github_blind_limit(reason, FAILING_SECONDS)
        if not entry.get("told") and clock.awake_seconds_since(entry["since"]) >= limit:
            self.failing[key] = (f"for {limit // 60} minutes · {reason}", titles)
        return False

    def has_lines(self) -> bool:
        return bool(self.happened or self.failing)

    def lines(self) -> list[str]:
        command = f"{fleet.SCRIPTS}/parked.py {self.domain}"
        if len(self.happened) > MOST_LINES:
            lines = [f"wake · {len(self.happened)} triggers of parked items happened · list them with {command}, "
                     "then move each of those items to Open or take its trigger out"]
        else:
            lines = [f"wake · {key} · {what} · parked: {named(titles)} · move each to Open or take its trigger out"
                     for key, (what, titles) in self.happened.items()]
        if len(self.failing) > MOST_LINES:
            lines.append(f"wake unchecked · {len(self.failing)} triggers of parked items cannot be looked up on "
                         f"GitHub · list them with {command}")
        else:
            lines += [f"wake unchecked · {key} · GitHub lookups failed {why} · parked: {named(titles)} · "
                      "correct the trigger line or gh's access"
                      for key, (why, titles) in self.failing.items()]
        return lines

    def printed(self) -> None:
        """Remember what lines() gave, now that it is out."""
        self.fired |= set(self.happened)
        for key in self.failing:
            self.failures[key]["told"] = True
        self.happened, self.failing = {}, {}

    def saved_fields(self) -> dict:
        return {"triggers_fired": sorted(self.fired), "trigger_failures": self.failures}
