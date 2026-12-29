#!/usr/bin/env python3
"""List a domain's parked items with their triggers and which have happened.

  parked.py DOMAIN
  parked.py DOMAIN --ready

It reads the notes' Later sections and asks GitHub about each `wakes: closed`
and `wakes: release` line, sharing answers with the fleet watchers. It changes
nothing, so a watcher still prints each `wake` line it has not printed.
--ready lists only the items with `wakes: slot`, oldest first, with each one's
age in days, and asks GitHub nothing.
"""
import argparse
import datetime as dt
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import config  # noqa: E402
import fleet  # noqa: E402
import parked_items  # noqa: E402
import parked_offers  # noqa: E402
import trigger_lookups  # noqa: E402
import triggers  # noqa: E402


def state_of(trigger, github_off):
    if trigger.kind not in ("closed", "release"):
        return "not checked by the watcher", ""
    if github_off:
        return "unknown", "GitHub is off"
    what, failure = trigger_lookups.look_up(trigger)
    if failure:
        return "unknown", failure
    return ("happened", what) if what else ("waiting", "")


def listing(domain, today):
    github = config.effective_config(domain)["github"]
    github_off = github == "off" or (github == "auto" and shutil.which("gh") is None)
    read = parked_items.read(fleet.domain_files(domain))
    found = read.items
    out = [f"{len(found)} parked items in the {domain} notes"]
    out += [f"{path.name} line {line} · a code fence that never closes hides every trigger after it"
            for path, line in read.open_fences]
    for parked in found:
        out.append(f"{parked.place} · {parked.title}")
        wake = triggers.wake_lines(parked.item.text)
        dates = triggers.due_dates(parked.item.text)
        out += [f"  {'happened' if date <= today else 'waiting'} · due: {date}" for date in dates]
        for trigger in wake.triggers:
            state, detail = state_of(trigger, github_off)
            out.append(f"  {state} · {trigger.text}" + (f" · {detail}" if detail else ""))
        out += [f"  unreadable · {text}" for _, text in wake.unreadable]
        if not (dates or wake.triggers):
            out.append("  no trigger")
    return out


def ready_listing(domain, now):
    found = parked_offers.oldest_first(parked_offers.ready(domain), now)
    out = [f"{len(found)} ready parked items in the {domain} notes, oldest first"]
    return out + [f"{parked.place} · {parked.title} · {'age unknown' if age is None else f'{age}d'}"
                  for parked, age in found]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("domain")
    parser.add_argument("--ready", action="store_true", help="only the items with wakes: slot, oldest first")
    args = parser.parse_args()
    try:
        found = ready_listing(args.domain, time.time()) if args.ready else listing(args.domain, dt.date.today().isoformat())
        print("\n".join(found))
    except fleet.CheckError as error:
        print(f"parked: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
