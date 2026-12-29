"""
Offering parked work when delegate slots are free.

A parked item with `wakes: slot` is ready to start. A --domain watcher of a
domain in the config's parked_offer_domains offers such work to its
coordinator with one "parked offer" line, and delegate_start.py --parked takes
the offer up. An offer is made only when all of these hold:

  - no coordinator that could get a turn now waits in slot_queue.py's line.
    One that the line skips does not count;
  - at least two global slots are free, so parked work never takes the last,
    and have been for 5 minutes. A paused delegate that wakes up takes its slot
    back without a check, so a shorter gap is often no room at all;
  - the domain is under its max_working_delegates and has no parked delegate
    with unfinished work: working, blocked, starting, or with tasks running;
  - fewer than parked_starts_per_day parked delegates started today, in local
    time, across all domains;
  - no other offer is open.

An offer is open for 30 minutes. A coordinator that could get a turn joining
the line ends it sooner. After one such cut the domain may be offered again as
soon as the conditions hold, in the same place among the domains; a second cut
in a row counts like an offer that ran out. An offer taken up, or one that runs
out, starts that count again. A domain whose offer runs its 30 minutes unused
gets no other for 4 hours after that. Among the domains that qualify, the one
offered longest ago, or never, is next.

An offer reserves no slot. A start refused because fewer than two are free, or
because a coordinator waits for one, ends the offer. The domain needs no 4 hours
of quiet, and it keeps its place the first time. After a second such refusal in a
row it goes behind the other domains.

A cut is written into the record when first seen and stays. An offer nobody saw
cut while it was open is judged once, from the log's times.

All watchers share <state_dir>/parked-offers.json, read and written under the
cap check's lock. While it cannot be read, there is no offer and no parked
start.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import fleet  # noqa: E402
import parked_items  # noqa: E402
import slot_queue  # noqa: E402
import triggers  # noqa: E402
from background_tasks import is_working  # noqa: E402
from watch_cache import load_json, save_json_atomic  # noqa: E402
from watch_lock import watcher_running  # noqa: E402

RECORD = fleet.STATE_DIR / "parked-offers.json"
OFFER_SECONDS = 30 * 60
QUIET_SECONDS = 4 * 3600
CHECK_SECONDS = 60
FREE_SLOTS_NEEDED = 2
FREE_FOR_SECONDS = 5 * 60
UNSEEN_SECONDS_THAT_START_THE_COUNT_AGAIN = 3 * 60
CUTS_THAT_COUNT_AS_A_TURN = 2
REFUSALS_THAT_COST_THE_PLACE = 2


def ready(domain: str) -> list:
    """The domain's Later items that hold `wakes: slot`, as the notes list them."""
    return [parked for parked in parked_items.read(fleet.domain_files(domain)).items
            if any(trigger.kind == "slot" for trigger in triggers.wake_lines(parked.item.text).triggers)]


def oldest_first(found: list, now: float) -> list:
    """(item, age in days or None) pairs. An item with no known age comes after those with one."""
    today = dt.date.fromtimestamp(now)
    times = {path: parked_items.line_times(path, now) for path in {one.path for one in found}}
    aged = [(one, parked_items.days_untouched(one, times[one.path], today, now)) for one in found]
    return sorted(aged, key=lambda pair: -1 if pair[1] is None else pair[1], reverse=True)


def is_time(value) -> bool:
    return type(value) in (int, float)


def load() -> dict | None:
    """The shared record, a new one when there is none yet, or None when it cannot be read."""
    try:
        data = json.loads(RECORD.read_text())
    except FileNotFoundError:
        return {"domains": {}, "day": "", "starts": 0}
    except (OSError, ValueError):
        return None
    try:
        offers_hold = all(is_time(one["offered"]) and (one["used"] is None or is_time(one["used"]))
                          and is_time(one.get("before", 0)) and type(one.get("cut", False)) is bool
                          and type(one.get("cuts", 0)) is int and type(one.get("refusals", 0)) is int
                          for one in data["domains"].values())
        counts_hold = (isinstance(data["day"], str) and type(data["starts"]) is int and data["starts"] >= 0
                       and is_time(data.get("free_since", 0)) and is_time(data.get("free_seen", 0)))
    except (KeyError, TypeError, AttributeError):
        return None
    return data if offers_hold and counts_hold else None


def day_of(now: float) -> str:
    return dt.date.fromtimestamp(now).isoformat()


def starts_today(record: dict, now: float) -> int:
    return record["starts"] if record["day"] == day_of(now) else 0


def joined_while_open(offer: dict, entries: list[dict], slots: slot_queue.Slots) -> bool:
    """A coordinator that could get a turn joined the slot line while the offer was open."""
    opened, closes = int(offer["offered"]), offer["offered"] + OFFER_SECONDS
    joined = {slot_queue.domain_of(entry) for entry in entries
              if entry.get("decision") in slot_queue.JOINS_THE_LINE and opened <= entry["at"] < closes}
    return any(name and (name in slots.turns or name not in slots.skipped) for name in joined)


def judge_cuts(record: dict, entries: list[dict], slots: slot_queue.Slots, now: float) -> bool:
    """Write into the record each unused offer's cut, or that it ran out uncut. A written verdict is never judged
    again. True when the record changed."""
    changed = False
    for offer in record["domains"].values():
        if offer["used"] is not None or "cut" in offer:
            continue
        cut = joined_while_open(offer, entries, slots)
        ran_out = now >= offer["offered"] + OFFER_SECONDS
        if cut or ran_out:
            offer["cut"] = cut
            if cut:
                offer["cuts"] = offer.get("cuts", 0) + 1
            changed = True
    return changed


def note_free_slots(record: dict, slots: slot_queue.Slots, now: float) -> bool:
    """Write into the record since when enough slots for parked work are free. True when the record changed."""
    if slots.free < FREE_SLOTS_NEEDED:
        return forget_free_slots(record)
    seen_lately = 0 <= now - record.get("free_seen", 0) <= UNSEEN_SECONDS_THAT_START_THE_COUNT_AGAIN
    if not seen_lately or "free_since" not in record:
        record["free_since"] = now
    record["free_seen"] = now
    return True


def forget_free_slots(record: dict) -> bool:
    known = [key for key in ("free_since", "free_seen") if key in record]
    for key in known:
        del record[key]
    return bool(known)


def free_long_enough(record: dict, now: float) -> bool:
    return "free_since" in record and now - record["free_since"] >= FREE_FOR_SECONDS


def ended_blameless(offer: dict) -> bool:
    """The offer ended early, by the slot line or a refused start, and not by the line twice in a row."""
    return offer.get("cut", False) and offer.get("cuts", 0) < CUTS_THAT_COUNT_AS_A_TURN


def keeps_its_place(offer: dict) -> bool:
    return ended_blameless(offer) and offer.get("refusals", 0) < REFUSALS_THAT_COST_THE_PLACE


def is_open(offer: dict, now: float) -> bool:
    unused = offer["used"] is None
    in_time = 0 <= now - offer["offered"] < OFFER_SECONDS
    return unused and in_time and not offer.get("cut", False)


def is_quiet(record: dict, domain: str, now: float) -> bool:
    """The domain's last offer passed unused too recently for another."""
    offer = record["domains"].get(domain)
    if not offer or offer["used"] is not None or ended_blameless(offer):
        return False
    return now < offer["offered"] + OFFER_SECONDS + QUIET_SECONDS


def turn_of(record: dict, domain: str) -> float:
    """When the domain last had its turn at an offer, 0 for never."""
    offer = record["domains"].get(domain)
    if not offer:
        return 0
    return offer.get("before", 0) if keeps_its_place(offer) else offer["offered"]


def unfinished(agent: dict) -> bool:
    return agent.get("status") not in ("idle", "done") or bool(agent.get("still_running"))


def no_room(slots: slot_queue.Slots, holds: int = 0) -> str | None:
    if slots.line or slots.turns:
        return "a coordinator waits for a global slot"
    free = max(0, slots.free + holds)
    if free >= FREE_SLOTS_NEEDED:
        return None
    return f"parked work needs {FREE_SLOTS_NEEDED} free global slots, and {free} {'is' if free == 1 else 'are'} free"


def why_not(slots: slot_queue.Slots, record: dict, domain: str, now: float, holds: int = 0) -> str | None:
    """Why the domain may not start parked work now, offer aside, or None when it may. holds is the number of
    slots this same start already holds."""
    if crowded := no_room(slots, holds):
        return crowded
    limit = config.effective_config()["parked_starts_per_day"]
    if starts_today(record, now) >= limit:
        return f"the daily number of parked starts, {limit}, is reached"
    delegates = [member["agent"] for member in slots.members.get(domain, [])]
    working = [agent for agent in delegates if is_working(agent)]
    if len(working) >= config.effective_config(domain)["max_working_delegates"]:
        return f"{domain} is at its own limit"
    last_start = (record["domains"].get(domain) or {}).get("used")
    just_started = last_start is not None and now - last_start < slot_queue.HOLD_SECONDS
    if just_started or any(agent.get("parked") and unfinished(agent) for agent in delegates):
        return f"{domain} already runs a parked delegate"
    return None


def use(slots: slot_queue.Slots, entries: list[dict], domain: str, now: float, holds: int) -> str | None:
    """Take up the domain's open offer and count one start, or return why it may not. The caller holds the lock."""
    record = load()
    if record is None:
        return f"{RECORD} cannot be read; delete it to start a new record"
    if judge_cuts(record, entries, slots, now):
        try:
            save_json_atomic(RECORD, record)
        except OSError as error:
            return f"{RECORD} cannot be written: {error}"
    offer = record["domains"].get(domain)
    if offer and offer["used"] is None and offer.get("cut"):
        follows = ("another offer follows when slots are free" if ended_blameless(offer)
                   else "this was the second offer in a row cut short, so the next comes in about 4 hours")
        return (f"{domain} holds no open parked offer: a coordinator joined the slot line or too few slots were free, "
                f"which ended it. Other work goes first, and {follows}. Do not start this work without --parked")
    if not offer or not is_open(offer, now):
        return f"{domain} holds no open parked offer"
    if crowded := no_room(slots, holds):
        offer.update(cut=True, refusals=offer.get("refusals", 0) + 1)
        forget_free_slots(record)
        try:
            save_json_atomic(RECORD, record)
        except OSError as error:
            return f"{RECORD} cannot be written: {error}"
        return (f"{crowded}. This ended the offer. {domain} gets another without the 4 hours of quiet, once "
                f"{FREE_SLOTS_NEEDED} slots have been free for {FREE_FOR_SECONDS // 60} minutes. Keep the brief, and "
                "do not start this work without --parked")
    problem = why_not(slots, record, domain, now, holds)
    if problem:
        return problem
    record.update(day=day_of(now), starts=starts_today(record, now) + 1)
    offer["used"] = now
    try:
        save_json_atomic(RECORD, record)
    except OSError as error:
        return f"{RECORD} cannot be written: {error}"
    return None


def give_back(domain: str) -> None:
    """Reopen the offer a start took up and then failed to use."""
    try:
        with slot_queue.log_lock():
            record = load()
            offer = record and record["domains"].get(domain)
            if not offer or offer["used"] is None:
                return
            if record["day"] == day_of(offer["used"]):
                record["starts"] = max(0, record["starts"] - 1)
            offer["used"] = None
            offered_since = any(other["offered"] > offer["offered"] for other in record["domains"].values())
            if offered_since:
                offer["offered"] = 0
            save_json_atomic(RECORD, record)
    except OSError:
        pass


def watcher_can_offer(domain: str) -> bool:
    """A watcher that makes offers runs on the domain's default state file."""
    state = fleet.WATCH_DIR / f"{domain}.json"
    try:
        running = watcher_running(state)
    except fleet.CheckError:
        running = True
    return bool(running) and bool((load_json(state) or {}).get("offer_wake"))


def holds_ready_work(domain: str) -> bool:
    try:
        return bool(ready(domain))
    except (OSError, fleet.CheckError):
        return False


def next_turn(domain: str, agents: list[dict], now: float) -> float | None:
    """When an offer may be made now and this domain is the one to get it, the turn it had before; else None. Records
    the cuts and the free slots it sees, so the caller holds the lock."""
    record, entries = load(), slot_queue.read_entries(now)
    if record is None:
        return None
    herd = fleet.Fleet(agents=agents)
    slots = slot_queue.Slots(herd, entries, now)
    cuts_changed, slots_changed = judge_cuts(record, entries, slots, now), note_free_slots(record, slots, now)
    if cuts_changed or slots_changed:
        save_json_atomic(RECORD, record)
    if not free_long_enough(record, now):
        return None
    if not holds_ready_work(domain) or any(is_open(offer, now) for offer in record["domains"].values()):
        return None

    def may_have_one(name: str) -> bool:
        return not is_quiet(record, name, now) and not why_not(slots, record, name, now)

    def place(name: str) -> tuple:
        return turn_of(record, name), name

    if not may_have_one(domain):
        return None
    ahead = [name for name in config.effective_config()["parked_offer_domains"] if place(name) < place(domain)]
    outranked = any(name in herd.backlogs and may_have_one(name) and holds_ready_work(name) and watcher_can_offer(name)
                    for name in ahead)
    return None if outranked else place(domain)[0]


def line(domain: str, found: list, now: float) -> str:
    next_item = found[0][0]
    until = time.strftime("%H:%M", time.localtime(now + OFFER_SECONDS))
    return (f"parked offer · {len(found)} parked item{'s' if len(found) > 1 else ''} ready, next: "
            f"\"{next_item.title}\" ({next_item.place}) · start it by {until} with "
            "delegate_start.py --parked, and put the ready items that touch the same files or screen in one brief · "
            f"list them: {fleet.SCRIPTS}/parked.py {domain} --ready · no slot is reserved: when the start is refused "
            "for want of free slots, another offer follows · if you have a reason not to start it, "
            "let the offer pass")


class OfferWatch:
    """A --domain watcher's part: due says an offer looks ready to make, and claim() makes it."""

    def __init__(self, domain: str | None):
        listed = domain in config.effective_config()["parked_offer_domains"]
        self.domain = domain if listed else None
        self.due = False
        self.next_check_at = 0.0

    def poll(self, agents: list[dict] | None) -> None:
        now = time.time()
        if not self.domain or agents is None or now < self.next_check_at:
            return
        self.next_check_at = now + CHECK_SECONDS
        try:
            with slot_queue.log_lock():
                self.due = next_turn(self.domain, agents, now) is not None
        except Exception:
            self.due = False

    def claim(self, agents: list[dict] | None) -> list[str]:
        """Record the offer and return its line to print, or nothing when it may no longer be made."""
        self.due = False
        if agents is None:
            return []
        try:
            found = oldest_first(ready(self.domain), time.time())
            if not found:
                return []
            with slot_queue.log_lock():
                now = time.time()
                before = next_turn(self.domain, agents, now)
                if before is None:
                    return []
                record = load()
                last = record["domains"].get(self.domain) or {}
                record["domains"][self.domain] = {
                    "offered": now, "used": None, "before": before,
                    "cuts": last.get("cuts", 0) if ended_blameless(last) else 0,
                    "refusals": last.get("refusals", 0) if keeps_its_place(last) else 0}
                save_json_atomic(RECORD, record)
            return [line(self.domain, found, now)]
        except Exception:
            return []
