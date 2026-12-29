#!/usr/bin/env python3
"""
Refuse a coordinator's fourth working delegate.

A coordinator runs this before starting a delegate, and sends a delegate
new work or an answer through it with --send. It exits 0 when the step may
go ahead and 1 when it must wait, queued in the notes' Open section.

  delegate_cap.py                       may I start another delegate?
  delegate_cap.py --to <agent>          may I send <agent> work or an answer?
  delegate_cap.py --to <agent> --send "<text>"
                                        send it, unless the check refuses
  delegate_cap.py --starting <agent>    delegate_start.py's check before it starts <agent>

Run it from the coordinator's terminal, or name the domain. A delegate is
yours when its terminal carries fleet.domain=<your domain>, which
delegate_start.py sets, or carries no such label and your notes' Open
or Later section names its session id (the first 8 characters are enough). An
unlabelled agent named in two domains' notes counts toward both. A delegate is
working when `hc ls` shows its status as "working", unless its turn ended and only
background tasks it started still run.

Sending to a delegate that is already working leaves the count unchanged,
so it is allowed even at the cap. So is sending to one that settled less
than three minutes ago, whose slot is held for its coordinator. A start
whose delegate already holds a slot from an allowed --starting or
--resuming check under the same name, as when delegate_start.py follows
such a check, uses that slot.

The global limit, max_global_working_delegates, counts every domain's
working delegates. Coordinators refused at it wait in one line, which
slot_queue.py describes: a step that adds a working delegate is allowed only
when the waiters ahead leave a free slot, and is otherwise refused as
"refused: queue". A refused coordinator does not run this check again until
its fleet watcher prints "slot free". A refusal at the global limit lists the
domains whose delegates hold the slots.

A run with neither --send nor --starting, nor --resuming, only asks. It holds
no slot and leaves the line unchanged, though a refusal still joins it.

Each run is logged to <state_dir>/cap-checks.jsonl, deciding and logging
under a lock so that two checks at once decide in turn.

--send reads a Claude Code delegate's screen before and after sending, because Claude
Code's "This session belongs to another account" dialog opens on the first
message a session gets after the login changed, and `hc send` still succeeds.

Exit status: 0 allowed, 1 refused, 2 the check could not run. With --send,
an allowed message that `hc send` fails to deliver, or that meets the account
dialog, exits with 2.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import fleet  # noqa: E402
import parked_offers  # noqa: E402
import slot_queue  # noqa: E402
from background_tasks import is_working  # noqa: E402
from fleet import CheckError  # noqa: E402
from restart_screen import prompt_box_content  # noqa: E402
from slot_queue import record  # noqa: E402

SECONDS_FOR_A_DIALOG_TO_OPEN = 2
ACCOUNT_DIALOG_TITLE = "This session belongs to another account"
LINES_A_DIALOG_CAN_FILL = 30


def described(member: dict) -> str:
    agent = member["agent"]
    placed_by = "labelled fleet.domain" if member["by_label"] else "notes name its session"
    return f"{agent.get('name') or '(unnamed)'} {agent['address']} [{member['task']}]  ({placed_by})"


def shows_account_dialog(screen: str) -> bool:
    """A line near the bottom starts with the account dialog's title, and there is no prompt box.

    The dialog replaces the prompt box, so a transcript that quotes the title above the box is not the dialog.
    The options and footer are worded differently across Claude Code versions.
    """
    bottom = [line.strip() for line in screen.splitlines() if line.strip()][-LINES_A_DIALOG_CAN_FILL:]
    titled = any(line.startswith(ACCOUNT_DIALOG_TITLE) for line in bottom)
    return titled and prompt_box_content(screen) is None


def account_dialog_in(to: dict) -> str:
    """Where the account dialog is open and how the user answers it, or "" when it is not.

    Only Claude Code's screen is read. Codex has no prompt box to tell a printed title from the dialog.
    """
    if to.get("program") != fleet.CLAUDE or not shows_account_dialog(fleet.read_screen(to["address"], 0)):
        return ""
    return (f"{to.get('name') or to['address']} (terminal {to['address']}) shows Claude Code's "
            f'"{ACCOUNT_DIALOG_TITLE}" dialog. The user answers it in that tab: pick an option with the arrow keys '
            "and press enter. No keys were pressed for you")


def sent(to: dict, text: str, entry: dict) -> int:
    """Send the allowed message unless the account dialog is open, print what hc printed, and log whether it arrived."""
    dialog = account_dialog_in(to)
    if dialog:
        failure = f"NOT SENT, {dialog}"
    else:
        printed, send_failure = fleet.send(to["address"], text, fleet.SEND_TIMEOUT_SECONDS)
        if printed:
            print(printed)
        failure = f"NOT SENT, {send_failure}" if send_failure else ""
        if not failure:
            time.sleep(SECONDS_FOR_A_DIALOG_TO_OPEN)
            opened = account_dialog_in(to)
            failure = (f"NOT DELIVERED, the message waits behind a dialog. {opened}. Check the tab after it is "
                       "answered, before sending again") if opened else ""
    record(dict(coordinator=entry["coordinator"], to=entry["to"], delegate=entry.get("delegate"), decision="sent",
                sent=not failure))
    if failure:
        print(f"delegate_cap: {failure}", file=sys.stderr)
        return 2
    return 0


def refused_globally(slots: slot_queue.Slots, domain: str, head: str, step: str, not_sent: str) -> tuple[str, str]:
    """The refusal at the global limit or behind the line, and its decision."""
    ahead = slots.ahead(domain) + slots.turns_of_others(domain)
    behind_the_line = slots.free > 0
    waiters, take = ("1 coordinator", "takes") if ahead == 1 else (f"{ahead} coordinators", "take")
    because = (f", and {waiters} ahead of you in line {take} the free slots" if behind_the_line
               else (f"; {waiters} {'is' if ahead == 1 else 'are'} ahead of you in line" if ahead else ""))
    arm = ("" if slot_queue.watcher_can_wake(domain)
           else f" Arm your watcher with fleet_watch.py --domain {domain}; it prints that line.")
    text = (f"REFUSED  {head}{because};{not_sent} queue {step} in Open. Your watcher prints \"slot free\" on your "
            f"turn: do not run this check again before then.{arm}")
    return "\n".join([text, *slot_queue.holders(slots)]), "refused: queue" if behind_the_line else "refused: global_cap"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--domain", help="the coordinator's domain; default: the coordinator in this terminal")
    parser.add_argument("--to", metavar="AGENT", help="the delegate you are about to send work or an answer")
    parser.add_argument("--send", metavar="TEXT", help="send this text to the --to delegate when the check allows it")
    parser.add_argument("--starting", metavar="AGENT", help="the start that follows creates this delegate")
    parser.add_argument("--resuming", metavar="AGENT", help="the start resumes this ended delegate")
    parser.add_argument("--parked", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--terminals", metavar="FILE", help="read a saved JSON list of `hc get` output instead of running hc")
    args = parser.parse_args()
    if args.send is not None and not args.to:
        parser.error("--send needs --to <agent>")
    if args.send is not None and not args.send.strip():
        parser.error("--send needs the text to send")
    if args.parked and not (args.starting or args.resuming):
        parser.error("--parked needs --starting or --resuming")

    try:
        herd = fleet.Fleet(args.terminals)
        domain = args.domain or herd.own_domain()
        coordinator = f"coordinator-{domain}"
        eff = config.effective_config(domain)
        cap_limit = eff["max_working_delegates"]
        members = herd.members_of(domain)
        target = (
            (fleet.find_agent([m["agent"] for m in members], args.to) or fleet.find_agent(herd.agents, args.to))
            if args.to else None
        )
        if args.to and target is None:
            raise CheckError(f"no live agent named {args.to} in hc ls")
        fleet.check_runtime((target or {}).get("runtime"))
    except (CheckError, OSError, KeyError, json.JSONDecodeError) as error:
        print(f"delegate_cap: {error}", file=sys.stderr)
        return 2

    working = [member for member in members if is_working(member["agent"])]
    for member in working:
        print(f"working  {described(member)}")
    count = len(working)
    delegate = args.to if args.send is not None else (args.starting or args.resuming)
    step = f"sending {args.to} work" if args.to else "starting a delegate"
    not_sent = " NOT SENT." if args.send is not None else ""
    target_is_working = target is not None and any(member["agent"] is target for member in working)
    starting = args.starting or args.resuming

    with slot_queue.log_lock():
        now = time.time()
        entries = slot_queue.read_entries(now)
        slots = slot_queue.Slots(herd, entries, now)
        global_limit = slots.limit
        entry = dict(coordinator=coordinator, to=args.to, working=count, global_working=slots.occupied)
        if delegate:
            entry["delegate"] = delegate
        if args.send is not None:
            entry["sending"] = True
        if args.resuming:
            entry["resuming"] = args.resuming
        counts = f"{count} of {cap_limit} working ({slots.occupied} of {global_limit} globally)"
        keeps_its_slot = target is not None and slots.holds_slot_for(domain, target)
        own_hold = slots.held.get(starting) or {}
        start_holds_its_slot = own_hold.get("domain") == domain and own_hold.get("reason") == "start allowed"
        if target_is_working or keeps_its_slot:
            why = "is already one of them" if target_is_working else "settled moments ago and keeps its slot for you"
            print(f"ALLOWED  {coordinator}: {counts}; {args.to} {why}")
            record(dict(entry, decision="allowed" if delegate else "asked", adds=False))
            allowed = True
        elif count >= cap_limit:
            print(f"REFUSED  {coordinator}: {count} of {cap_limit} working;{not_sent} queue {step} in Open until one settles")
            record(dict(entry, decision="refused: cap"))
            allowed = False
        elif args.parked:
            problem = parked_offers.use(herd, slots, entries, domain, now, int(start_holds_its_slot))
            print(f"REFUSED  {coordinator}: no parked start, {problem}" if problem
                  else f"ALLOWED  {coordinator}: {counts}; parked work")
            record(dict(entry, decision="refused: parked") if problem else dict(entry, decision="allowed", adds=True))
            allowed = not problem
        elif start_holds_its_slot:
            print(f"ALLOWED  {coordinator}: {counts}; {starting} already holds a slot from an allowed start")
            record(dict(entry, decision="allowed", adds=False))
            allowed = True
        elif not slots.may_add(domain):
            head = f"{coordinator}: {slots.occupied} of {global_limit} working globally ({count} of {cap_limit} in {domain})"
            text, decision = refused_globally(slots, domain, head, step, not_sent)
            print(text)
            record(dict(entry, decision=decision))
            allowed = False
        else:
            last_free_slot = " That was the last free slot." if delegate and slots.free == 1 else ""
            print(f"ALLOWED  {coordinator}: {counts}" + (f".{last_free_slot} If another step is queued in Open, run the check for it now."
                                                     if delegate else ""))
            record(dict(entry, decision="allowed", adds=True) if delegate else dict(entry, decision="asked"))
            allowed = True
    if not allowed:
        return 1
    return sent(target, args.send, entry) if args.send is not None else 0


if __name__ == "__main__":
    sys.exit(main())
