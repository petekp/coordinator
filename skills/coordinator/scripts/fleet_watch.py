#!/usr/bin/env python3
"""Wait until something in a coordinator's fleet needs attention, then exit. watch_help.py is its help."""
import argparse
import functools
import os
import re
import shutil
import signal
import sys
import time

AGENT_POLL_SECONDS = 5
PR_POLL_SECONDS = 90
GATHER_SECONDS = 15
NON_URGENT_GAP_SECONDS = 600
ALIVE_SECONDS = 600
BLIND_SECONDS = 900
OWNER_GONE_SECONDS = AGENT_POLL_SECONDS
NAME_UNKNOWN_SECONDS = AGENT_POLL_SECONDS
URGENT = re.compile(r"^(ask|gone|unknown|owner|slot free|main red|pr \S+ (merged|closed|checks failure|merge conflict|review changes_requested|not found))"
                    r"|^settled \S+ (blocked|error|idle|done)\b")
STATE_SOURCE = "hc"
RULE_SECONDS = 20

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import config  # noqa: E402
import fleet  # noqa: E402
import notes_files  # noqa: E402
from due_steps import due_lines  # noqa: E402
from mac_clock import MacClock  # noqa: E402
from parked_offers import OfferWatch  # noqa: E402
from slot_watch import SlotWatch  # noqa: E402
from trigger_watch import TriggerWatch  # noqa: E402
from update_check import update_line  # noqa: E402
from waiting_label import declare_waiting  # noqa: E402
from watch_cache import StateSaver, load_json as load, prune_state  # noqa: E402
from watch_agents import MissingDelegates, agent_events, agent_snapshot, ended_delegates, was_ended  # noqa: E402
import watch_help  # noqa: E402
from watch_domain import (copy_to_same_terminal, domain_member_names, given_terminals, named,  # noqa: E402
                          under_watch_names, watched_agent_names, written_before_domain)
from watch_events import HcEventStream  # noqa: E402
from watch_github import GithubWatch  # noqa: E402
from watch_lock import take_state_lock  # noqa: E402
from watch_parent import parent_shell_gone, started_with_trailing_ampersand, tell_owner_it_stopped  # noqa: E402
from watch_prs import ended_lines  # noqa: E402
from watch_quiet import QuietReminder  # noqa: E402
from watch_rules import rule_lines  # noqa: E402


def live_agents(changed_at):
    """Every live agent as read after changed_at, or None when herdr-core could not be read."""
    try:
        return fleet.load_agents(fresh_after=changed_at)
    except Exception:
        return None


class RulesTimeout(BaseException):
    pass


def print_rules(agents, owner, stop_waiting, later_reviewed):
    """New lines may fail; the events above them are already printed and saved.

    A newer watcher's SIGTERM in this window ends the process without
    `stopped`, which would tell the coordinator to ignore the events above.
    """
    def give_up(signum, frame):
        raise RulesTimeout()
    signal.signal(signal.SIGTERM, lambda signum, frame: (stop_waiting(), os._exit(0)))
    try:
        owning_agent = next((a for a in agents or [] if a["address"] == owner), None)
        if not owning_agent or owning_agent["role"] != "coordinator" or not owning_agent["domain"]:
            return
        signal.signal(signal.SIGALRM, give_up)
        signal.alarm(RULE_SECONDS)
        rule_lines(owning_agent["domain"], later_reviewed, out=functools.partial(print, flush=True))
    except BaseException as error:
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
    finally:
        signal.alarm(0)
    print_update_line()


def print_update_line():
    try:
        signal.alarm(RULE_SECONDS)
        line = update_line(time.strftime("%Y-%m-%d"))
        if line:
            print(line, flush=True)
    except BaseException as error:
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
    finally:
        signal.alarm(0)


def merged(old, new):
    """Keep entries that a failed poll left out of the new snapshot."""
    return {**old, **new}


def print_stopped_and_exit(signum, frame):
    print("stopped", flush=True)
    sys.exit(0)


def owner_present(agents, owner, owner_session):
    """The owner's terminal still runs an agent, or its Claude session runs in another terminal."""
    return any(a["address"] == owner or (owner_session and a["session"] == owner_session) for a in agents)


def wake_time(first_event_at, first_urgent_at, last_wake_at):
    if first_urgent_at is not None:
        return first_urgent_at + GATHER_SECONDS
    if first_event_at is not None:
        return max(first_event_at + GATHER_SECONDS, last_wake_at + NON_URGENT_GAP_SECONDS)
    return None


def main():
    parser = argparse.ArgumentParser(description=watch_help.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--state", help="default: <state_dir>/watch/<domain>.json")
    parser.add_argument("--agent", action="append", default=[])
    parser.add_argument("--pr", action="append", default=[])
    parser.add_argument("--owner", default=os.environ.get("HC_TERMINAL_ID"))
    parser.add_argument("--domain")
    args = parser.parse_args()
    if not args.state:
        try:
            args.state = str(fleet.WATCH_DIR / f"{args.domain or fleet.Fleet().own_domain()}.json")
        except Exception as error:
            print(f"fleet_watch: pass --state, since the default needs this terminal's domain: {error}", flush=True)
            return 2
    args.state = os.path.realpath(os.path.expanduser(args.state))

    if started_with_trailing_ampersand():
        tell_owner_it_stopped(args.owner)
        return 2
    if args.domain:
        try:
            notes_files.open_section_of(args.domain)
        except Exception as error:
            print(f"no notes {args.domain} · {error}", flush=True)
            return 2
        if not args.agent and not args.pr and written_before_domain(load(args.state) or {}, STATE_SOURCE):
            print(f"old state {args.state} · it was written before --domain, so it does not say what the last "
                  "watcher watched. Arm once with --domain and the --agent and --pr arguments the last watcher "
                  "used, then with --domain alone. Without that list, name the delegates and PRs in your "
                  "notes' Open section, and drop any that `no agent` reports.", flush=True)
            return 2
    os.makedirs(os.path.dirname(args.state), exist_ok=True)
    lock = take_state_lock(args.state)
    if isinstance(lock, str):
        print(f"locked {lock}", flush=True)
        return 2
    stop_waiting = declare_waiting()
    config_domain = args.domain
    if not config_domain and args.owner:
        try:
            owner_term = fleet.terminal_or_none(args.owner)
            config_domain = (owner_term.get("labels") or {}).get("fleet.domain") if owner_term else None
        except Exception:
            config_domain = None
    effective = config.effective_config(config_domain)
    github_off = effective["github"] == "off" or (effective["github"] == "auto" and shutil.which("gh") is None)
    inbox_enabled = effective["inbox"] != "off"
    new_prs_enabled = effective["new_prs"] != "none"
    slot_watch = SlotWatch(args.domain) if args.domain else None
    fleet_shown = fleet.hc_on_path()
    if not fleet_shown:
        print(f"no fleet · {fleet.FLEET_NOT_SHOWN}", flush=True)
        if not (args.domain or args.pr):
            return 2
    offers = OfferWatch(args.domain if fleet_shown else None)
    event_stream = HcEventStream(domain=args.domain if (args.domain and not args.agent) else None, enabled=fleet_shown)

    def handle_sigterm(signum, frame):
        event_stream.close()
        print_stopped_and_exit(signum, frame)

    signal.signal(signal.SIGTERM, handle_sigterm)

    saved = load(args.state) or {}
    agents_seen = saved.get("agents", {}) if saved.get("source") == STATE_SOURCE else {}
    events = saved.get("pending", [])
    last_wake_at = saved.get("last_wake_at", 0)
    domain_agents = set(saved.get("watched_agents", [])) if args.domain else set()
    due_fired = saved.get("due_fired") if isinstance(saved.get("due_fired"), list) else []
    later_reviewed = saved.get("later_reviewed") if isinstance(saved.get("later_reviewed"), dict) else {}
    last_agents = None
    owner_session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    started_at = time.time()
    agents_ok_at = started_at
    backlog_ok_at = started_at
    github = GithubWatch(saved, started_at, args.domain, args.pr, enabled=not github_off,
                         inbox_enabled=inbox_enabled, new_prs_enabled=new_prs_enabled)
    quiet = QuietReminder(saved, args.domain if fleet_shown else None)
    parked = TriggerWatch(saved, args.domain, not github_off, started_at)
    clock = MacClock(saved.get("clock"))
    owner_missing_since = None
    name_missing_since = {name: None for name in args.agent if not agents_seen.get(name, {}).get("present")}
    missing = MissingDelegates()
    changed_at = started_at
    state_saver = StateSaver(args.state)
    next_pr_poll = 0
    next_alive_at = started_at + ALIVE_SECONDS
    first_event_at = None
    first_urgent_at = None

    def watched_names():
        return list(dict.fromkeys(args.agent + sorted(domain_agents)))

    def save_state(pending, force=False):
        state_saver.save({"source": STATE_SOURCE, "agents": agents_seen, "pending": pending,
                          "last_wake_at": last_wake_at, "clock": clock.reading(), "watched_agents": watched_names(),
                          "due_fired": due_fired, "later_reviewed": later_reviewed, **github.saved_fields(), **quiet.saved_fields(),
                          **parked.saved_fields(),
                          "slot_wake": bool(args.domain) and fleet_shown, "offer_wake": bool(offers.domain)}, force=force)

    def prune():
        prune_state(agents_seen, github.prs_seen, set(watched_names()), set(github.specs()), last_agents,
                    github.open_numbers)

    def end(line):
        event_stream.close()
        save_state(events, force=True)
        print(line, flush=True)
        return 0

    try:
        while True:
            clock.read()
            if parent_shell_gone():
                return end("parent gone")

            agents = live_agents(missing.read_after(changed_at, clock)) if fleet_shown else None
            members = None
            if args.domain and (agents is not None or not fleet_shown):
                members, backlog_failure = domain_member_names(agents or [], args.domain)
                if members is not None:
                    backlog_ok_at = time.time()
                elif clock.awake_seconds_since(backlog_ok_at) >= BLIND_SECONDS:
                    return end(f"blind notes · the {args.domain} notes could not be read for "
                               f"{BLIND_SECONDS // 60} minutes · {backlog_failure}")
            if agents is None:
                if fleet_shown and clock.awake_seconds_since(agents_ok_at) >= BLIND_SECONDS:
                    return end(f"blind hc · hc ls failed for {BLIND_SECONDS // 60} minutes")
            else:
                agents_ok_at = time.time()
                last_agents = agents
                if args.owner:
                    if owner_present(agents, args.owner, owner_session):
                        owner_missing_since = None
                    else:
                        mono_now = time.monotonic()
                        if owner_missing_since is None:
                            owner_missing_since = mono_now
                        elif mono_now - owner_missing_since >= OWNER_GONE_SECONDS:
                            return end("owner gone")
                ended = ended_delegates()
                listed = set(named(agents))
                mono_now = time.monotonic()
                for name in list(name_missing_since):
                    if name in listed or was_ended(name, {}, ended):
                        del name_missing_since[name]
                    elif name_missing_since[name] is None:
                        name_missing_since[name] = mono_now
                never_listed = [
                    name for name, since in name_missing_since.items()
                    if since is not None and mono_now - since >= NAME_UNKNOWN_SECONDS
                ]
                if never_listed:
                    for name in never_listed:
                        print(f"no agent {name}", flush=True)
                    return 2
                if members is not None:
                    domain_agents = watched_agent_names(members, under_watch_names(domain_agents, agents, agents_seen),
                                                        agents_seen, listed)
                    domain_agents -= given_terminals(args.agent, agents)
                now_agents = agent_snapshot(watched_names(), agents, agents_seen, clock, ended, inbox_enabled=inbox_enabled)
                confirmed_gone_since = missing.hold(agents_seen, now_agents, clock)
                if confirmed_gone_since:
                    first_urgent_at = min([first_urgent_at or time.time(), *confirmed_gone_since])
                events += agent_events(agents_seen, now_agents)
                agents_seen = merged(agents_seen, now_agents)
                copy_to_same_terminal(agents_seen, now_agents, agents)
                if slot_watch:
                    events += slot_watch.poll(agents)

            if time.time() >= next_pr_poll:
                events += github.poll(last_agents if fleet_shown else [])
                prune()
                next_pr_poll = time.time() + github.seconds_to_next_poll(PR_POLL_SECONDS)
                if args.domain:
                    lines, due_fired = due_lines(args.domain, time.strftime("%Y-%m-%d"), due_fired)
                    events += lines or []
                blind = github.blind_line(clock, BLIND_SECONDS)
                if blind:
                    return end(blind)

            if time.time() >= parked.next_check_at:
                parked.check(clock)
            offers.poll(agents)
            save_state(events)
            quiet.poll(last_agents)

            now = time.time()
            if not (events or parked.has_lines() or offers.due):
                first_event_at = None
            elif first_event_at is None:
                first_event_at = now
            if first_urgent_at is None and any(URGENT.search(line) for line in events):
                first_urgent_at = now
            wake_at = wake_time(first_event_at, first_urgent_at, last_wake_at)
            events_due = wake_at is not None and now >= wake_at
            if events_due and parked.has_lines():
                parked.read_again()
                events_due = bool(events or parked.has_lines() or offers.due)
            offer = []
            if events_due and offers.due:
                offer = offers.claim(agents)
                events_due = bool(events or parked.has_lines() or offer)
            reminder_due = wake_at is None and quiet.due(last_agents, last_wake_at + NON_URGENT_GAP_SECONDS)
            if events_due or reminder_due:
                event_stream.close()
                for line in events + parked.lines() + offer:
                    print(line, flush=True)
                parked.printed()
                for line in quiet.take_line(last_agents):
                    print(line, flush=True)
                last_wake_at = now
                prune()
                save_state([], force=True)
                try:
                    for line in ended_lines(events, github.prs_seen, ended_delegates()):
                        print(line, flush=True)
                except Exception:
                    pass
                if args.owner:
                    print_rules(agents, args.owner, stop_waiting, later_reviewed)
                    save_state([], force=True)
                return 0
            if now >= next_alive_at:
                print("alive", flush=True)
                next_alive_at = now + ALIVE_SECONDS
            deadlines = [now + AGENT_POLL_SECONDS, next_pr_poll, next_alive_at, parked.next_check_at]
            if agents is not None:
                mono_now = time.monotonic()
                if owner_missing_since is not None:
                    deadlines.append(now + max(0.0, OWNER_GONE_SECONDS - (mono_now - owner_missing_since)))
                for since in name_missing_since.values():
                    if since is not None:
                        deadlines.append(now + max(0.0, NAME_UNKNOWN_SECONDS - (mono_now - since)))
                deadlines += missing.due_times(now, clock)
            if wake_at is not None:
                deadlines.append(wake_at)
            sleep_for = max(0.05, min(deadlines) - now)
            if event_stream.wait(sleep_for):
                changed_at = time.time()
    finally:
        event_stream.close()


if __name__ == "__main__":
    sys.exit(main())
