"""The watcher's line about delegates that have not responded for idle_hours, on a scripted clock."""
from __future__ import annotations

import json
import unittest

from tests.helpers import Sandbox

WATCH = """
import contextlib, datetime, io, json, os, sys, threading, time
from pathlib import Path
from unittest import mock
import claude_transcripts, end_check, fleet, fleet_watch, terminal_agents

FOLDER = Path(FOLDER)
MINUTE, HOUR = 60, 3600
START = 1_800_000_000.0
now = [START]
later = []
delegates = {}
jobs = []
printed_at = []
never = threading.Event()
real_last_response = claude_transcripts.last_response

def delegate(name, quiet_for, **fields):
    delegates[name] = dict(dict(address="a-" + name, status="done", turn=1, created=START - 100 * HOUR, records={}), **fields)
    (FOLDER / name / ".scratch").mkdir(parents=True, exist_ok=True)
    respond(name, now[0] - quiet_for)

def respond(name, at=None):
    at = now[0] if at is None else at
    stamp = datetime.datetime.fromtimestamp(at, datetime.timezone.utc).isoformat()
    folder = FOLDER / ".claude" / "projects" / "demo"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"s-{name}.jsonl").write_text(json.dumps(
        {"type": "assistant", "timestamp": stamp, "message": {"model": "m", "usage": {"input_tokens": 1}}},
        separators=(",", ":")) + "\\n")

def works_for(name, seconds):
    delegates[name].update(status="working", turn=delegates[name]["turn"] + 1)
    def settle():
        delegates[name].update(status="done")
        respond(name)
    after(seconds, settle)

def after(seconds, change):
    later.append((now[0] + seconds, change))

def job(name, owner):
    jobs.append({"address": "j-" + name, "name": name, "agent": "make", "parent": "a-" + owner, "state": "live"})

def machines(**states):
    (FOLDER / "machines.json").write_text(json.dumps(
        {"machines": [{"name": name, "state": state} for name, state in states.items()]}))

def settings(**changes):
    path = Path(os.environ["COORDINATOR_CONFIG"])
    path.write_text(json.dumps(dict(json.loads(path.read_text()), **changes)))

def terminals():
    coordinator = {"address": "t1", "name": None, "cwd": str(FOLDER), "turn": 1, "status": {"state": "idle"},
                   "labels": {"fleet.role": "coordinator", "fleet.domain": "demo"}, "foreground": {"argv": ["claude"]}}
    yield coordinator
    for name, d in delegates.items():
        yield {"address": d["address"], "name": name, "cwd": str(FOLDER / name), "turn": d["turn"], "parent": "t1",
               "status": {"state": d["status"]}, "records": d["records"], "created_ms": d["created"] * 1000,
               "labels": {"fleet.domain": "demo", "fleet.task": name, "fleet.session": d.get("session", "s-" + name)},
               "foreground": {"argv": ["claude"]}}

class StillWatching(BaseException):
    pass

class Stream:
    def __init__(self, *args, **kwargs):
        pass
    def wait(self, timeout):
        for thread in threading.enumerate():
            if thread.daemon and not never.waited_on:
                thread.join(10)
        now[0] += timeout
        for change in [c for c in later if c[0] <= now[0]]:
            later.remove(change)
            change[1]()
        if now[0] > self.stop_at:
            raise StillWatching
        return False
    def close(self):
        pass

never.waited_on = False

def last_response_that_hangs(session, at=None):
    never.waited_on = True
    never.wait()

def watch(for_seconds, *armed_with):
    Stream.stop_at = now[0] + for_seconds
    out = io.StringIO()
    argv = ["fleet_watch.py", "--owner", "t1", *(armed_with or ("--domain", "demo"))]
    with mock.patch.object(sys, "argv", argv), \\
         mock.patch.object(time, "time", lambda: now[0]), \\
         mock.patch.object(time, "monotonic", lambda: now[0]), \\
         mock.patch.object(fleet_watch, "live_agents", lambda changed_at: [fleet.as_agent(t) for t in terminals()]), \\
         mock.patch.object(fleet, "listed_terminals", lambda: [*terminals(), *jobs]), \\
         mock.patch.object(fleet, "terminal_or_none", lambda address: next(
             (t for t in terminals() if t["address"] == address), None)), \
         mock.patch.object(fleet_watch, "take_state_lock", lambda path: None), \\
         mock.patch.object(fleet_watch, "HcEventStream", Stream), \\
         mock.patch.object(fleet_watch, "print_rules"), \\
         contextlib.redirect_stdout(out):
        try:
            fleet_watch.main()
        except StillWatching:
            pass
    return [line for line in out.getvalue().splitlines() if line != "alive"]

machines(m2="connected")
"""


class TestQuietReminder(unittest.TestCase):
    def watch(self, scenario: str, hc: str = 'cat "$(dirname "$0")/../machines.json"\n',
              inbox: str = "off") -> list[list[str]]:
        sandbox = Sandbox({"github": "off", "inbox": inbox, "idle_hours": 4})
        self.addCleanup(sandbox.cleanup)
        sandbox.write_backlog("demo", "# demo\n\n## Boundary\nOwns.\n\n## Standing yes\n\n## Open\n\n## Done\n")
        sandbox.write_stub("hc", f": machine ls\n{hc}")
        run = sandbox.run_python(
            f"FOLDER = {str(sandbox.root)!r}\n{WATCH}\nruns = []\n{scenario}\n"
            "print(json.dumps(runs), flush=True)\nos._exit(0)\n", env_extra={"HOME": str(sandbox.root)})
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)
        return json.loads(run.stdout.splitlines()[-1])

    def assert_one_quiet_line(self, lines: list[str], *expected: str) -> None:
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], r"^quiet \d+ delegates? without a response for ")
        for text in expected:
            self.assertIn(text, lines[0])

    def test_delegates_that_go_quiet_close_together_share_one_line_and_a_restart_does_not_repeat_it(self):
        first, second = self.watch("""
delegate("d1", 4 * HOUR - 4 * MINUTE)
delegate("d2", 4 * HOUR - 7 * MINUTE)
delegate("d3", 1 * HOUR)
delegate("d4", 9 * HOUR, status="working")
delegate("d5", 9 * HOUR, status="blocked")
runs += [watch(30 * MINUTE), watch(30 * MINUTE)]
""")
        self.assert_one_quiet_line(first, "quiet 2 delegates", "4 hours or more: d1 (4h), d2 (4h)", "--list-idle")
        self.assertEqual(second, [])

    def test_a_new_quiet_spell_is_announced_again(self):
        first, second = self.watch("""
delegate("d1", 5 * HOUR)
runs.append(watch(30 * MINUTE))
settings(idle_hours=1)
works_for("d1", 10)
runs.append(watch(5 * MINUTE)[1:] + watch(2 * HOUR))
""")
        self.assert_one_quiet_line(first, "d1 (5h)")
        self.assert_one_quiet_line(second, "1 hour or more: d1 (1h)")

    def test_a_resumed_delegate_counts_as_quiet_from_when_it_was_resumed(self):
        just_resumed, an_hour_later, resumed_again, never_worked = self.watch("""
settings(idle_hours=1)
delegate("d1", 30 * HOUR, created=START - MINUTE)
runs += [watch(50 * MINUTE), watch(HOUR)]
delegates["d1"].update(address="a-new", created=now[0])
runs += [watch(50 * MINUTE), watch(HOUR)]
""")
        self.assertEqual(just_resumed, [])
        self.assert_one_quiet_line(an_hour_later, "d1 (1h)")
        self.assertEqual(resumed_again, [])
        self.assert_one_quiet_line(never_worked, "d1 (1h)")

    def test_the_line_says_what_holds_when_it_prints_not_when_the_wake_was_first_due(self):
        first, second = self.watch("""
delegate("d1", 5 * HOUR)
runs.append(watch(30 * MINUTE))
delegate("d2", 5 * HOUR)
delegate("d3", 5 * HOUR)
job("build", "d3")
after(9 * MINUTE + 50, lambda: works_for("d2", HOUR))
after(9 * MINUTE + 50, jobs.clear)
runs.append(watch(30 * MINUTE))
""")
        self.assert_one_quiet_line(first, "d1")
        self.assert_one_quiet_line(second, "quiet 1 delegate ", "d3 (5h)")

    def test_a_running_job_is_named_once_and_its_end_announces_the_delegate_again(self):
        first, while_it_runs, once_it_ended, afterwards = self.watch("""
delegate("d1", 5 * HOUR)
delegate("d2", 6 * HOUR, records={"b1": {"state": "working", "title": "serve docs"}})
job("build", "d1")
runs += [watch(30 * MINUTE), watch(HOUR)]
jobs.clear()
runs += [watch(30 * MINUTE), watch(HOUR)]
""")
        self.assert_one_quiet_line(first, "d1 (5h, still runs j-build build (make))",
                                   "d2 (6h, still runs background task: serve docs)")
        self.assertEqual(while_it_runs, [])
        self.assert_one_quiet_line(once_it_ended, "quiet 1 delegate ", "d1 (6h)")
        self.assertEqual(afterwards, [])

    def test_an_unseen_machine_is_named_and_its_return_announces_the_delegate_again(self):
        offline, still_offline, connected = self.watch("""
delegate("d1", 5 * HOUR)
machines(m2="disconnected")
runs += [watch(30 * MINUTE), watch(HOUR)]
machines(m2="connected")
runs.append(watch(30 * MINUTE))
""")
        self.assert_one_quiet_line(offline, "d1 (5h)", "jobs on m2 could not be seen (disconnected)")
        self.assertEqual(still_offline, [])
        self.assert_one_quiet_line(connected, "d1 (6h)")
        self.assertNotIn("could not be seen", connected[0])

    def test_an_hc_without_machine_ls_still_announces(self):
        lines, = self.watch('delegate("d1", 5 * HOUR)\nruns.append(watch(30 * MINUTE))', hc="exit 9\n")
        self.assert_one_quiet_line(lines, "d1 (5h)", "jobs on any other machine could not be seen")

    def test_a_finding_to_relay_is_named(self):
        lines, = self.watch("""
delegate("d1", 5 * HOUR)
(FOLDER / "d1" / ".scratch" / "REPORT.md").write_text("## Findings\\n\\n- The retry never stops.\\n")
runs.append(watch(30 * MINUTE))
""")
        self.assert_one_quiet_line(lines, "d1 (5h, its report lists 1 finding, to relay first)")

    def test_settings_are_read_again_while_the_watcher_runs(self):
        kept, lowered = self.watch("""
delegate("d1", 2 * HOUR)
settings(idle_hours=1, keep_running=["demo"])
runs.append(watch(30 * MINUTE))
settings(idle_hours=24, keep_running=[])
after(20 * MINUTE, lambda: settings(idle_hours=2))
runs.append(watch(HOUR))
""")
        self.assertEqual(kept, [])
        self.assert_one_quiet_line(lowered, "2 hours or more: d1")

    def test_a_transcript_that_cannot_be_read_hides_only_its_own_delegate(self):
        lines, = self.watch("""
delegate("d1", 5 * HOUR)
delegate("d2", 5 * HOUR)
transcript = FOLDER / ".claude" / "projects" / "demo" / "s-d1.jsonl"
transcript.write_text(transcript.read_text().replace('"timestamp":"', '"timestamp":"not a time '))
runs.append(watch(30 * MINUTE))
""")
        self.assert_one_quiet_line(lines, "quiet 1 delegate ", "d2 (5h)")

    def test_an_inbox_that_is_not_fully_known_is_named_as_something_to_relay(self):
        lines, = self.watch("""
folder = FOLDER / ".local" / "state" / "inbox" / "summaries"
folder.mkdir(parents=True)
(FOLDER / ".claude" / "plugins").mkdir(parents=True)
(FOLDER / ".claude" / "plugins" / "installed_plugins.json").write_text('{"plugins": {"inbox@inbox": [{}]}}')
empty = {"format": 1, "asks": [], "findings": [], "handedOff": []}
(folder / "one.json").write_text(json.dumps({"format": 1, "sessionId": "s-d1", "asks": [], "findings": []}))
(folder / "two.json").write_text(json.dumps(dict(empty, sessionId="s-d2")))
delegate("d1", 5 * HOUR)
delegate("d2", 5 * HOUR)
runs.append(watch(30 * MINUTE))
""", inbox="auto")
        self.assert_one_quiet_line(lines, "d1 (5h, its inbox is not fully known, to relay first)", "d2 (5h)")

    def test_a_check_that_fails_drops_what_the_one_before_it_found(self):
        failing, working_again = self.watch("""
delegate("d1", 5 * HOUR)
delegate("d2", 1 * HOUR)
config_file = Path(os.environ["COORDINATOR_CONFIG"])
saved = config_file.read_text()
after(MINUTE, lambda: config_file.write_text("not json"))
after(3 * MINUTE + 10, lambda: works_for("d2", 5))
runs.append(watch(30 * MINUTE))
config_file.write_text(saved)
runs.append(watch(30 * MINUTE))
""")
        self.assertEqual(failing, ["settled d2 done"])
        self.assert_one_quiet_line(working_again, "d1 (5h)")

    def test_a_watcher_armed_with_a_list_prints_no_quiet_line(self):
        listed, by_domain = self.watch("""
delegate("d1", 5 * HOUR)
runs.append(watch(30 * MINUTE, "--agent", "d1", "--state", str(FOLDER / "list.json")))
runs.append(watch(30 * MINUTE))
""")
        self.assertEqual(listed, [])
        self.assert_one_quiet_line(by_domain, "d1 (")

    def test_a_transcript_read_that_hangs_holds_back_no_other_event(self):
        hung, answered = self.watch("""
delegate("d1", 5 * HOUR)
delegate("d2", 1 * HOUR)
with mock.patch.object(terminal_agents, "last_response", last_response_that_hangs):
    after(MINUTE, lambda: works_for("d2", 10))
    began = now[0]
    runs.append([*watch(30 * MINUTE), now[0] - began])
never.waited_on = False
never.set()
runs.append(watch(30 * MINUTE))
""")
        *lines, seconds = hung
        self.assertEqual(lines, ["settled d2 done"])
        self.assertLess(seconds, 100)
        self.assert_one_quiet_line(answered, "d1 (5h)")

    def test_another_event_carries_the_line_without_a_delegate_that_changed_since_the_check(self):
        lines, = self.watch("""
delegate("d1", 5 * HOUR)
delegate("d2", 1 * HOUR)
delegate("d3", 5 * HOUR)
delegate("d4", 5 * HOUR)
after(20, lambda: works_for("d2", 10))
after(20, lambda: works_for("d3", HOUR))
after(20, lambda: delegates["d4"].update(session="s-other"))
runs.append(watch(30 * MINUTE))
""")
        self.assertEqual(lines[0], "settled d2 done")
        self.assert_one_quiet_line(lines[1:], "quiet 1 delegate ", "d1 (5h)")


if __name__ == "__main__":
    unittest.main()
