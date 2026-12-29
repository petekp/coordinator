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
ROUND_SECONDS = 20
FAIR_SHARE_OF_A_ROUND = 0.9


def waiting_triggers(items: list) -> dict:
    """Each trigger GitHub can answer, by key, with the title of each item that waits on it."""
    found: dict = {}
    for parked in items:
        own = {trigger.key: trigger for trigger in triggers.wake_lines(parked.item.text).triggers}
        for key, trigger in own.items():
            if trigger.kind in LOOKED_UP:
                found.setdefault(key, (trigger, []))[1].append(parked.title)
    return found


def named(titles: list, command: str) -> str:
    more = f" and {len(titles) - ITEMS_NAMED} more, listed by {command}" if len(titles) > ITEMS_NAMED else ""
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
        next_key = saved.get("trigger_next")
        self.next_key = next_key if isinstance(next_key, str) else None
        self.happened: dict = {}
        self.failing: dict = {}
        self.next_check_at = started_at if domain else float("inf")

    def check(self, clock) -> None:
        self.next_check_at = time.time() + trigger_lookups.CHECK_SECONDS
        notes = self._read_notes()
        if not notes or not self.enabled:
            return
        waiting = {key: found for key, found in waiting_triggers(notes.items).items() if key not in self.fired}
        keys = list(waiting)
        if self.next_key in waiting:
            first = keys.index(self.next_key)
            keys = keys[first:] + keys[:first]
        self.next_key = None
        deadline = time.monotonic() + ROUND_SECONDS
        for position, key in enumerate(keys):
            trigger, titles = waiting[key]
            left = deadline - time.monotonic()
            if left <= 0:
                self.next_key = key
                break
            try:
                what, failure = trigger_lookups.look_up(trigger, deadline)
            except trigger_lookups.OutOfTime as out:
                had_a_fair_go = left >= ROUND_SECONDS * FAIR_SHARE_OF_A_ROUND
                if had_a_fair_go and not out.progressed:
                    self._failed(key, titles, f"gh timed out after {ROUND_SECONDS} seconds", clock)
                done_for_now = had_a_fair_go or out.progressed
                self.next_key = keys[(position + 1) % len(keys)] if done_for_now else key
                break
            if failure:
                if self._failed(key, titles, failure, clock):
                    self.next_key = keys[(position + 1) % len(keys)]
                    break
                continue
            self.failures.pop(key, None)
            self.failing.pop(key, None)
            if what:
                self.happened[key] = (what, titles)
            else:
                self.happened.pop(key, None)

    def _read_notes(self):
        """The notes, after dropping what they no longer hold, or None when they cannot be read."""
        try:
            notes = parked_items.read(fleet.domain_files(self.domain))
        except Exception:
            return None
        if notes.complete:
            self.fired &= notes.held
            self.failures = {key: entry for key, entry in self.failures.items() if key in notes.held}
            self.happened = {key: found for key, found in self.happened.items() if key in notes.held}
            self.failing = {key: found for key, found in self.failing.items() if key in notes.held}
        return notes

    def read_again(self) -> None:
        """Before the lines print: name the items that wait on each trigger now, and drop the line of a
        trigger that no Later item holds any more."""
        notes = self._read_notes() if self.has_lines() else None
        if not notes:
            return
        waiting = waiting_triggers(notes.items)
        self.happened = {key: (what, waiting[key][1]) for key, (what, _) in self.happened.items() if key in waiting}
        self.failing = {key: (why, waiting[key][1]) for key, (why, _) in self.failing.items() if key in waiting}

    def _failed(self, key: str, titles: list, reason: str, clock) -> bool:
        """Note the failed lookup. True when this Mac cannot reach GitHub, so the rest would fail too."""
        entry = self.failures.get(key)
        if is_network_loss(reason):
            if entry and not entry.get("told"):
                del self.failures[key]
                self.failing.pop(key, None)
            return True
        if not entry:
            entry = self.failures[key] = {"since": time.time()}
        if reason == trigger_lookups.NEVER_READ_TO_THE_END:
            entry["since"] = min(entry["since"], time.time() - trigger_lookups.PART_READ_KEPT_SECONDS)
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
            lines = [f"wake · {key} · {what} · parked: {named(titles, command)} · move each to Open or take its trigger out"
                     for key, (what, titles) in self.happened.items()]
        if len(self.failing) > MOST_LINES:
            lines.append(f"wake unchecked · {len(self.failing)} triggers of parked items cannot be looked up on "
                         f"GitHub · list them with {command}")
        else:
            lines += [f"wake unchecked · {key} · GitHub lookups failed {why} · parked: {named(titles, command)} · "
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
        return {"triggers_fired": sorted(self.fired), "trigger_failures": self.failures,
                "trigger_next": self.next_key}
