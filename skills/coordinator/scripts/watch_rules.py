"""The standing rules the watcher prints after its events: notes over a limit, quiet delegates and Later items to review."""
from __future__ import annotations

import time

import backlog
import config
import end_check
import fleet

LATER_REVIEW_EVERY_SECONDS = 7 * 24 * 3600


def later_review_lines(notes, domain, reviewed_at, now):
    """One line asking for a review of the Later items that --resume hides, for a notes file in two files, at most
    once every LATER_REVIEW_EVERY_SECONDS. It records the time in reviewed_at, which maps each domain to a time."""
    hidden, shown = notes.later_hidden_and_shown() if notes.two_files else ([], [])
    last = reviewed_at.get(domain)
    printed_lately = isinstance(last, (int, float)) and 0 <= now - last < LATER_REVIEW_EVERY_SECONDS
    if not hidden or printed_lately:
        return []
    reviewed_at[domain] = now
    return [f"in your notes, --resume hides the oldest {len(hidden)} of {len(hidden) + len(shown)} Later items · "
            f"Bring the user those {len(hidden)}, which start on lines {hidden[0].line} to {hidden[-1].line} of "
            f"{notes.files.later}, as one question: keep or drop each."]


def rule_lines(domain, later_reviewed=None):
    """Standing rules for the domain's coordinator, each with its command."""
    herd = fleet.Fleet()
    if domain not in herd.backlogs:
        return []
    notes = backlog.Notes(herd.files(domain))
    reviewed_at = {} if later_reviewed is None else later_reviewed
    rules = notes.standing_rules() + later_review_lines(notes, domain, reviewed_at, time.time())
    lines = [f"rule · {rule}" for rule in rules]
    try:
        lines += quiet_delegate_lines(herd, domain)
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
