"""The standing rules the watcher prints after its events: notes over a limit, parked items that need attention and
quiet delegates."""
from __future__ import annotations

import time

import backlog
import config
import end_check
import fleet
import parked_items

LATER_REVIEW_EVERY_SECONDS = 7 * 24 * 3600


def parked_rules(notes, domain, reviewed_at, now):
    """(key, line) for each weekly line about parked items that is due. reviewed_at maps each key to the time its
    line was last printed, which the caller records once the line is out. The review comes last: it runs git blame."""
    def due(key):
        last = reviewed_at.get(key)
        return not (isinstance(last, (int, float)) and 0 <= now - last < LATER_REVIEW_EVERY_SECONDS)

    checks = [(f"{domain} untriggered", lambda read: parked_items.untriggered_line(read.items)),
              (f"{domain} unreadable",
               lambda read: parked_items.unreadable_line(domain, read.items, read.open_fences)),
              (domain, lambda read: parked_items.review_line(notes, read.items, now))]
    waiting = [(key, make) for key, make in checks if due(key)]
    if not waiting:
        return
    read = parked_items.read(notes.files)
    for key, make in waiting:
        line = make(read)
        if line:
            yield key, line


def rule_lines(domain, later_reviewed=None, out=None):
    """Standing rules for the domain's coordinator, each with its command. out is given each line as it is
    found, and a weekly line's time is recorded after out returns."""
    herd = fleet.Fleet()
    if domain not in herd.backlogs:
        return []
    notes = backlog.Notes(herd.files(domain))
    reviewed_at = {} if later_reviewed is None else later_reviewed
    now = time.time()
    lines = []

    def give(line):
        lines.append(line)
        if out:
            out(line)

    for rule in notes.standing_rules():
        give(f"rule · {rule}")
    try:
        for key, rule in parked_rules(notes, domain, reviewed_at, now):
            give(f"rule · {rule}")
            reviewed_at[key] = now
    except Exception:
        pass
    try:
        for line in quiet_delegate_lines(herd, domain):
            give(line)
    except Exception:
        pass
    return lines


def quiet_delegate_lines(herd, domain):
    """One rule when delegates quiet for idle_hours could be ended now. One that a job, an unseen machine or an
    unrelayed item blocks is not counted."""
    now = fleet.dt.datetime.now(fleet.dt.timezone.utc)
    ready = sum(blocks.may_end_now for _, _, blocks in end_check.quiet_delegates(herd, domain, now))
    if not ready:
        return []
    span = end_check.idle_phrase(config.effective_config(domain)["idle_hours"])
    return [f"rule · {ready} of your delegates quiet for over {span} · list them with "
            f"{fleet.SCRIPTS}/delegate_end.py --list-idle and end each one"]
