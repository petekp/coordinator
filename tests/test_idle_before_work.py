"""Tests for when the watcher holds a line back: idle before a delegate's first work, and gone after one reading."""
from __future__ import annotations

import unittest
from unittest import mock

from tests.helpers import Sandbox, add_script_paths

add_script_paths()
import fleet  # noqa: E402
import fleet_watch  # noqa: E402
import watch_agents  # noqa: E402


class TestIdleBeforeFirstWork(unittest.TestCase):
    def test_agent_events_ignores_idle_before_a_delegate_has_worked(self):
        def snapshot(status, turns, worked):
            return {"d1": {"present": True, "status": status, "turns": turns, "worked": worked, "asks": 0,
                           "report": None, "report_mtime": None, "stuck": False, "responded": None,
                           "compacted": None}}

        unstarted = snapshot(None, 0, False)
        idle = snapshot("idle", 0, False)
        working = snapshot("working", 0, True)
        idle_after_work = snapshot("idle", 0, True)
        self.assertEqual(list(watch_agents.agent_events(unstarted, idle)), [])
        self.assertEqual(list(watch_agents.agent_events(working, idle)), [])
        self.assertEqual(list(watch_agents.agent_events(working, idle_after_work)), ["settled d1 idle"])

    def test_snapshot_marks_a_delegate_worked_once_it_is_working_and_keeps_it(self):
        def agent(status, turn):
            return {"name": "d1", "address": "t1", "status": status, "turn": turn, "cwd": "/nowhere",
                    "inbox_asks": 0, "inbox_status": "", "session": "s1", "brief": None}

        clock = fleet_watch.MacClock(None)
        steps = [("idle", 0), (None, 0), ("working", 0), ("idle", 0)]
        seen, worked = {}, []
        with mock.patch.object(watch_agents, "transcript_marks", return_value=(None, None)):
            for status, turn in steps:
                snap = watch_agents.agent_snapshot(["d1"], [agent(status, turn)], seen, clock,
                                                   saved_inbox=lambda: {}, inbox_enabled=False)
                worked.append(snap["d1"]["worked"])
                seen = {**seen, **snap}
        self.assertEqual(worked, [False, False, True, True])

    def test_idle_without_work_prints_once_after_two_awake_minutes(self):
        def agent(status, turn):
            return {"name": "d1", "address": "t1", "status": status, "turn": turn, "cwd": "/nowhere",
                    "inbox_asks": 0, "inbox_status": "", "session": "s1", "brief": None}

        clock = mock.Mock()
        clock.read.return_value = 1000.0
        clock.awake_seconds_since.side_effect = lambda since: clock.now - since
        steps = [(1000.0, "idle"), (1001.0, "idle"), (1060.0, "idle"), (1121.0, "idle"), (1200.0, "idle")]
        seen, lines = {}, []
        with mock.patch.object(watch_agents, "transcript_marks", return_value=(None, None)):
            for now, status in steps:
                clock.now = now
                clock.read.return_value = now
                snap = watch_agents.agent_snapshot(["d1"], [agent(status, 0)], seen, clock,
                                                   saved_inbox=lambda: {}, inbox_enabled=False)
                lines.append(list(watch_agents.agent_events(seen, snap)))
                seen = {**seen, **snap}
        self.assertEqual(lines[:3], [[], [], []])
        self.assertEqual(lines[3], ["settled d1 idle"])
        self.assertEqual(lines[4], [])


class TestStartingDelegate(unittest.TestCase):
    def unknown_lines(self, foreground_argv, turn=0, times=(1000.0, 1200.0, 1400.0, 1700.0)):
        terminal = {"address": "t1", "name": "d1", "cwd": "/nowhere", "labels": {}, "turn": turn,
                    "foreground": {"argv": foreground_argv, "cwd": "/nowhere"}}
        clock = mock.Mock()
        clock.awake_seconds_since.side_effect = lambda since: clock.now - since
        seen, lines = {}, []
        with mock.patch.object(watch_agents, "transcript_marks", return_value=(None, None)):
            for now in times:
                clock.now = now
                clock.read.return_value = now
                snap = watch_agents.agent_snapshot(["d1"], [fleet.as_agent(terminal)], seen, clock,
                                                   saved_inbox=lambda: {}, inbox_enabled=False)
                lines += [line for line in watch_agents.agent_events(seen, snap) if line.startswith("unknown")]
                seen = {**seen, **snap}
        return lines

    def test_a_delegate_whose_agent_runs_before_its_first_turn_is_starting(self):
        self.assertEqual(self.unknown_lines(["claude", "--model", "sonnet"]), [])

    def test_a_start_that_never_reports_a_status_is_unknown_after_fifteen_minutes(self):
        self.assertEqual(self.unknown_lines(["claude"], times=(1000.0, 1800.0, 1950.0, 2000.0)), ["unknown d1"])

    def test_no_status_is_unknown_once_the_agent_has_worked_or_left_the_foreground(self):
        self.assertEqual(self.unknown_lines(["claude"], turn=3), ["unknown d1"])
        self.assertEqual(self.unknown_lines(["/bin/zsh"]), ["unknown d1"])


WATCH_WITH_SCRIPTED_READINGS = """
import sys, time, fleet, fleet_watch
from unittest import mock

now = [1_800_000_000.0]
first_missed = []

def terminal(address, name, status, role=None):
    labels = {"fleet.role": role, "fleet.domain": "demo"} if role else {}
    return fleet.as_agent({"address": address, "name": name, "cwd": FOLDER, "labels": labels, "turn": 1,
                           "status": {"state": status}, "foreground": {"argv": ["claude"]}})

def readings():
    coordinator = terminal("t1", None, "idle", "coordinator")
    yield [coordinator, terminal("t2", "d1", "working"), terminal("t3", "d2", "working")]
    first_missed.append(now[0])
    yield [coordinator]
    while True:
        yield [coordinator, terminal("t2", "d1", "done")]

class Stream:
    def __init__(self, *args, **kwargs):
        pass
    def wait(self, timeout):
        now[0] += timeout
        return False
    def close(self):
        pass

read = readings()
argv = ["fleet_watch.py", "--state", FOLDER + "/watch.json", "--agent", "d1", "--agent", "d2", "--owner", "t1"]
with mock.patch.object(sys, "argv", argv), \\
     mock.patch.object(time, "time", lambda: now[0]), \\
     mock.patch.object(time, "monotonic", lambda: now[0]), \\
     mock.patch.object(fleet_watch, "live_agents", lambda changed_at: next(read)), \\
     mock.patch.object(fleet_watch, "HcEventStream", Stream), \\
     mock.patch.object(fleet_watch, "print_rules"):
    fleet_watch.main()
print(now[0] - first_missed[0])
"""


WATCH_THROUGH_THE_SHARED_SNAPSHOT = """
import sys, time, fleet, fleet_watch
from unittest import mock

START = 1_800_000_000.0
now = [START]
NAMES = {"t2": "d1", "t3": "d2"}

def listed():
    at = now[0] - START
    lost = {"d1"} if 10 <= at < 10.6 else {"d2"} if at >= 30 else set()
    return [{"address": address, "agent": "claude-code", "status": "working", "turn": 1}
            for address, name in [("t1", None), *NAMES.items()] if name not in lost]

def terminal(address):
    labels = {"fleet.role": "coordinator", "fleet.domain": "demo"} if address == "t1" else {}
    return {"address": address, "name": NAMES.get(address), "cwd": FOLDER, "labels": labels, "turn": 1,
            "status": {"state": "working"}, "foreground": {"argv": ["claude"]}}

class Stream:
    other_script_read = False
    def __init__(self, *args, **kwargs):
        pass
    def wait(self, timeout):
        until = now[0] + timeout
        if not self.other_script_read and until >= START + 10.3:
            now[0] = START + 10.3
            fleet.load_agents(fresh_after=START + 10.2)
            self.other_script_read = True
        now[0] = until
        if now[0] > START + 120:
            raise SystemExit("still watching")
        return False
    def close(self):
        pass

argv = ["fleet_watch.py", "--state", FOLDER + "/watch.json", "--agent", "d1", "--agent", "d2", "--owner", "t1"]
with mock.patch.object(sys, "argv", argv), \\
     mock.patch.object(time, "time", lambda: now[0]), \\
     mock.patch.object(time, "monotonic", lambda: now[0]), \\
     mock.patch.object(fleet, "listed_terminals", listed), \\
     mock.patch.object(fleet, "terminal_or_none", terminal), \\
     mock.patch.object(fleet_watch, "HcEventStream", Stream), \\
     mock.patch.object(fleet_watch, "print_rules"):
    fleet_watch.main()
"""


class TestGoneNeedsASecondReading(unittest.TestCase):
    def test_a_delegate_one_reading_lacks_keeps_its_state_and_only_one_still_missing_is_gone(self):
        sandbox = Sandbox({"github": "off", "inbox": "off"})
        self.addCleanup(sandbox.cleanup)
        sandbox.write_stub("hc", "exit 0\n")
        watch = sandbox.run_python(f"FOLDER = {str(sandbox.root)!r}\n{WATCH_WITH_SCRIPTED_READINGS}")
        self.assertEqual(watch.returncode, 0, watch.stdout + watch.stderr)
        *lines, seconds_to_exit = watch.stdout.splitlines()
        self.assertEqual(sorted(lines), ["gone d2", "settled d1 done"])
        self.assertLessEqual(float(seconds_to_exit), 16)

    def test_a_snapshot_saved_during_the_wait_is_not_the_second_reading(self):
        sandbox = Sandbox({"github": "off", "inbox": "off"})
        self.addCleanup(sandbox.cleanup)
        sandbox.write_stub("hc", "exit 0\n")
        watch = sandbox.run_python(f"FOLDER = {str(sandbox.root)!r}\n{WATCH_THROUGH_THE_SHARED_SNAPSHOT}")
        self.assertEqual(watch.returncode, 0, watch.stdout + watch.stderr)
        self.assertEqual(watch.stdout.splitlines(), ["gone d2"])


if __name__ == "__main__":
    unittest.main()
