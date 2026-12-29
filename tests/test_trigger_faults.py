"""Failing, slow and malformed GitHub lookups of parked items, and the fleet watcher that runs the checks."""
from __future__ import annotations

import json
import time
import unittest

from tests.helpers import COORD_SCRIPTS, add_script_paths
from tests.test_parked_triggers import ISSUE, MERGED, RELEASES, ParkedCase, item

add_script_paths()

HARNESS = """
import json, time, trigger_watch, trigger_lookups
from mac_clock import MacClock
trigger_watch.ROUND_SECONDS = 2
clock = MacClock(None)
watch = trigger_watch.TriggerWatch(json.load(open('state.json')), 'demo', True, time.time())
"""
WATCH_ONCE = """
import sys, fleet_watch
fleet_watch.GATHER_SECONDS = fleet_watch.NON_URGENT_GAP_SECONDS = 0
sys.argv = ["fleet_watch.py", "--domain", "demo"]
sys.exit(fleet_watch.main())
"""
CLOSED = {"state": "closed"}


def issue(number: int) -> str:
    return f"repos/example/app/issues/{number}"


def closes(number: int) -> str:
    return f"wakes: closed example/app#{number}"


class FaultCase(ParkedCase):
    def setUp(self):
        super().setUp()
        self.save({})

    def save(self, state: dict) -> None:
        (self.sb.root / "state.json").write_text(json.dumps(state))

    def harness(self, code: str) -> list:
        return json.loads(self.run_code(HARNESS + code))

    def round(self) -> list:
        return self.harness("watch.check(clock)\nprint(json.dumps(watch.lines()))\nwatch.printed()\n"
                            "json.dump(watch.saved_fields(), open('state.json', 'w'))")

    def slower(self, answers: dict) -> None:
        (self.sb.bin_dir / "gh-answers.json").write_text(json.dumps(answers))


class TestLookupFaults(FaultCase):
    def test_a_network_loss_drops_a_failing_line_that_waits_to_print(self):
        self.notes(item("Rename", closes(198)))
        lines = self.harness(
            "watch.failures = {'closed example/app#198': {'since': time.time() - 3600}}\n"
            "watch.check(clock)\nassert watch.has_lines()\n"
            "trigger_lookups.look_up = lambda *a: (None, 'error connecting to api.github.com')\n"
            "watch.check(clock)\nprint(json.dumps(watch.lines()))\nwatch.printed()")
        self.assertEqual(lines, [])

    def test_after_a_network_loss_the_next_check_starts_with_the_following_trigger(self):
        self.notes(item("One", closes(1)), item("Two", closes(2)))
        asked = self.harness(
            "asked = []\n"
            "def lost(trigger, deadline):\n    asked.append(trigger.number)\n"
            "    return None, 'error connecting to api.github.com'\n"
            "trigger_lookups.look_up = lost\n"
            "watch.check(clock)\nwatch.check(clock)\nprint(json.dumps(asked))")
        self.assertEqual(asked, [1, 2])

    def test_a_release_list_never_read_to_the_end_is_said_and_one_left_off_starts_over(self):
        self.notes(item("Trim", "wakes: release example/app 2.0"))
        self.answers({RELEASES: [{"tag_name": "v1.0"}]})
        part = self.sb.state_dir / "trigger-cache" / "release__example__app.part.json"
        part.parent.mkdir(exist_ok=True)
        for quiet_for, lines in ((3600, 0), (60, 1)):
            (part.parent / "release__example__app.json").unlink(missing_ok=True)
            now = time.time()
            part.write_text(json.dumps({"started_at": now - 7300, "saved_at": now - quiet_for,
                                        "page": 9, "entries": []}))
            found = self.round()
            self.assertEqual(len(found), lines, found)
        self.assertRegex(found[0], r"^wake unchecked · release example/app 2.0 · .*too slow to read to the end")

    def test_a_hanging_lookup_ends_the_check_and_the_next_one_starts_after_it(self):
        self.notes(item("Slow", closes(1)), item("Fast", closes(2)))
        self.answers({issue(1): {"sleep": 30}, issue(2): CLOSED})
        self.assertEqual(self.round(), [])
        self.assertEqual(self.calls(), [issue(1)])
        saved = json.loads((self.sb.root / "state.json").read_text())
        self.assertEqual(list(saved["trigger_failures"]), ["closed example/app#1"])
        self.assertIn('parked: "Fast."', self.round()[0])

    def test_a_release_list_too_long_for_one_check_is_read_on_from_where_it_stopped(self):
        self.notes(item("Trim", "wakes: release example/app 2.0"))
        first, second = [{"tag_name": "v1.0"}] * 100, RELEASES[:-1] + "2"
        self.answers({RELEASES: first, second: {"sleep": 30}})
        self.assertEqual(self.round(), [])
        self.assertEqual(json.loads((self.sb.root / "state.json").read_text())["trigger_failures"], {})
        self.slower({RELEASES: first, second: [{"tag_name": "v2.0"}]})
        self.assertIn("release v2.0 is out", self.round()[0])
        self.assertEqual(self.calls().count(RELEASES), 1)

    def test_a_long_release_list_is_read_again_only_after_an_hour(self):
        self.notes(item("Trim", "wakes: release example/app 2.0"))
        self.answers({RELEASES: [{"tag_name": "v1.0"}] * 100, RELEASES[:-1] + "2": []})
        self.round()
        cache = self.sb.state_dir / "trigger-cache" / "release__example__app.json"
        for age, reads in ((600, 1), (3700, 2)):
            saved = json.loads(cache.read_text())
            saved["fetched_at"] -= age
            cache.write_text(json.dumps(saved))
            self.round()
            self.assertEqual(self.calls().count(RELEASES), reads)

    def test_malformed_answers_and_cache_files_read_as_unknown_and_are_replaced(self):
        self.notes(item("Rename", closes(198)), item("Trim", "wakes: release example/app 2.0"))
        self.answers({ISSUE: {"state": "closed", "pull_request": "x"}, RELEASES: ["v2.0"]})
        listed = self.sb.run_script(COORD_SCRIPTS / "parked.py", "demo")
        self.assertEqual((listed.returncode, listed.stdout.count("unknown ·")), (0, 2), listed.stdout + listed.stderr)
        self.answers({ISSUE: MERGED, RELEASES: [{"tag_name": "v2.0"}]})
        cache = self.sb.state_dir / "trigger-cache"
        cache.mkdir(exist_ok=True)
        (cache / "closed__example__app__198.json").write_bytes(b"\xff")
        (cache / "release__example__app.json").write_text('{"fetched_at": "now", "answer": []}')
        self.assertEqual(len(self.round()), 2)
        self.assertIn("fetched_at", json.loads((cache / "closed__example__app__198.json").read_text()))


class TestLinesAboutItems(FaultCase):
    def test_every_waiting_item_is_counted_and_the_command_lists_the_rest(self):
        self.notes(*(item("Same title", closes(198)) for _ in range(7)))
        self.answers({ISSUE: CLOSED})
        line = self.round()[0]
        self.assertEqual(line.count('"Same title."'), 5)
        self.assertRegex(line, r"and 2 more, listed by \S+/parked.py demo")

    def test_an_item_parked_between_the_check_and_the_print_is_named(self):
        self.notes(item("First", closes(198)))
        self.answers({ISSUE: CLOSED})
        later = self.sb.backlog_dir / "demo-later.md"
        both = later.read_text().replace("## Done", item("Second", closes(198)) + "## Done")
        lines = self.harness(f"watch.check(clock)\nopen({str(later)!r}, 'w').write({both!r})\n"
                             "watch.read_again()\nprint(json.dumps(watch.lines()))")
        self.assertIn('parked: "First.", "Second."', lines[0])

    def test_a_trigger_that_no_later_item_holds_any_more_prints_nothing(self):
        self.notes(item("First", closes(198)))
        self.answers({ISSUE: CLOSED})
        moved = f"# demo\n\n## Open\n{item('First', closes(198))}"
        notes = self.sb.backlog_dir / "demo-notes.md"
        later = self.sb.backlog_dir / "demo-later.md"
        lines = self.harness(f"watch.check(clock)\nopen({str(notes)!r}, 'w').write({moved!r})\n"
                             f"open({str(later)!r}, 'w').write('## Later\\n')\n"
                             "watch.read_again()\nprint(json.dumps(watch.lines()))")
        self.assertEqual(lines, [])

    def test_an_open_fence_and_a_long_unreadable_line_are_reported_with_their_lines(self):
        self.notes(item("Typo", "wakes: " + "x" * 200), item("Fence", "```"), item("Hidden", closes(1)))
        out = self.run_code("import watch_rules\nprint('\\n'.join(watch_rules.rule_lines('demo')))")
        line = next(line for line in out.splitlines() if "cannot be read" in line)
        self.assertIn("demo-later.md line 6 opens a code fence that never closes", line)
        self.assertIn("demo-later.md line 4 `wakes: " + "x" * 72 + "…`", line)


class TestWatcherRunsTheChecks(FaultCase):
    def test_the_watcher_keeps_watching_when_the_item_is_removed_before_its_line_prints(self):
        self.notes(item("First", closes(1)))
        self.answers({issue(1): CLOSED, issue(2): CLOSED})
        later = self.sb.backlog_dir / "demo-later.md"
        first = later.read_text()
        files = [first.replace(item("First", closes(1)), ""), first.replace(closes(1), closes(2))]
        code = f"""
import trigger_lookups, trigger_watch
trigger_lookups.CHECK_SECONDS = 1
check, files = trigger_watch.TriggerWatch.check, {files!r}
def changed_around_the_check(watch, clock):
    if len(files) == 1:
        open({str(later)!r}, "w").write(files.pop())
    check(watch, clock)
    if len(files) == 2:
        open({str(later)!r}, "w").write(files.pop(0))
trigger_watch.TriggerWatch.check = changed_around_the_check
""" + WATCH_ONCE
        res = self.sb.run_python(code, {"HC_TERMINAL_ID": ""})
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("wake · closed example/app#2 ", res.stdout)

    def test_the_watcher_prints_a_trigger_once_across_two_runs_on_one_state_file(self):
        def watch() -> str:
            res = self.sb.run_python(WATCH_ONCE, {"HC_TERMINAL_ID": ""})
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            return res.stdout

        self.notes(item("First", closes(1)))
        self.answers({issue(1): CLOSED, issue(2): CLOSED})
        self.assertIn("wake · closed example/app#1 ", watch())
        self.notes(item("First", closes(1)), item("Second", closes(2)))
        second = watch()
        self.assertIn("wake · closed example/app#2 ", second)
        self.assertNotIn("example/app#1 ", second)


if __name__ == "__main__":
    unittest.main()
