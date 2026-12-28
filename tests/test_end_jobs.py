"""delegate_end.py and the watcher's rule line about quiet delegates, when a delegate still runs jobs."""
from __future__ import annotations

import datetime as dt
import json
import unittest

from tests.helpers import COORD_SCRIPTS, Sandbox, make_terminal

HC = """
cd "{root}/hc" || exit 9
case "$1" in
  machine)
    listings=$(cat listings 2>/dev/null || echo 0)
    if [ -f machines.$listings.json ]; then cat machines.$listings.json; else cat machines.json; fi ;;
  ls)
    listings=$(($(cat listings 2>/dev/null || echo 0) + 1))
    echo $listings > listings
    if [ -f ls.$listings.json ]; then cat ls.$listings.json; else cat ls.json; fi ;;
  get) cat "$(echo "$2" | tr / _).json" 2>/dev/null || exit 3 ;;
  read) if [ -d during_read ]; then cp during_read/* .; fi; echo shown ;;
  kill|rm) echo "$1 $2" >> ended.log ;;
  *) echo "unexpected hc $*" >&2; exit 9 ;;
esac
"""


def listed(address: str, parent: str | None = None, name: str | None = None, agent: str = "zsh", **fields) -> dict:
    return {"address": address, "agent": agent, "state": "live",
            **({"parent": parent} if parent else {}), **({"name": name} if name else {}), **fields}


COORDINATOR = listed("t1", agent="claude-code", status="done")
DELEGATE = listed("t2", "t1", "d1", "claude-code", status="done")
CHILD = listed("t5", "t2", "build", "make")


class TestEndWithRunningJobs(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.cleanup)
        self.sb.write_backlog("demo", "# demo\n\n## Boundary\nOwns.\n\n## Standing yes\n\n## Open\n\n## Done\n")
        self.hc = self.sb.root / "hc"
        (self.hc / "during_read").mkdir(parents=True)
        self.sb.write_stub("hc", HC.format(root=self.sb.root))
        self.record = self.sb.state_dir / "ended" / "sess-d1.json"
        self.delegate = make_terminal("t2", "d1", "demo", "done")
        self.delegate["labels"]["inbox.session"] = "sess-d1"
        self.sb.write_summary("sess-d1")
        self.save("t1.json", make_terminal("t1", None, "demo", "done", role="coordinator"))
        self.save("t2.json", self.delegate)
        self.machines("machines.json", m2="connected")
        self.runs()

    def save(self, name: str, value) -> None:
        (self.hc / name).write_text(json.dumps(value))

    def runs(self, *jobs: dict, file: str = "ls.json") -> None:
        self.save(file, {"terminals": [COORDINATOR, DELEGATE, *jobs]})

    def machines(self, file: str, **states: str) -> None:
        self.save(file, {"machines": [{"name": name, "state": state} for name, state in states.items()]})

    def responded(self, hours_ago: float) -> None:
        folder = self.sb.root / ".claude" / "projects" / "demo"
        folder.mkdir(parents=True, exist_ok=True)
        at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours_ago)
        (folder / "sess-d1.jsonl").write_text(json.dumps(
            {"type": "assistant", "timestamp": at.isoformat(), "message": {"model": "m", "usage": {"input_tokens": 1}}},
            separators=(",", ":")) + "\n")

    def delegate_end(self, *args: str):
        (self.hc / "listings").unlink(missing_ok=True)
        return self.sb.run_script(COORD_SCRIPTS / "delegate_end.py", *args,
                                  env_extra={"HC_TERMINAL_ID": "t1", "HOME": str(self.sb.root)})

    def rule_lines(self) -> str:
        (self.hc / "listings").unlink(missing_ok=True)
        res = self.sb.run_python("import watch_rules; print('\\n'.join(watch_rules.rule_lines('demo')))",
                                 env_extra={"HOME": str(self.sb.root)})
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def with_task(self, title: str, state: str = "working") -> dict:
        return dict(self.delegate, status={"state": "done", "msg": "The report is written"},
                    records={"b1": {"app": "claude-code", "state": state, "title": title}})

    def assert_refused(self, *args: str) -> str:
        res = self.delegate_end("d1", *args)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertFalse((self.hc / "ended.log").exists())
        self.assertFalse(self.record.exists())
        return res.stdout

    def assert_ended(self, *args: str) -> str:
        res = self.delegate_end("d1", *args)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual((self.hc / "ended.log").read_text(), "kill t2\nrm t2\n")
        self.assertTrue(self.record.exists())
        return res.stdout

    def test_a_live_child_is_named_and_only_the_job_flag_ends_it(self):
        self.runs(CHILD, listed("t6", "t1", "other", "make"))
        refused = self.assert_refused("--now", "--relayed", "--allow-unseen")
        self.assertIn("t5 build (make)", refused)
        self.assertIn("--end-jobs", refused)
        self.assertNotIn("t6", refused)
        self.assertIn("t5 build (make)", self.assert_ended("--now", "--end-jobs"))

    def test_a_grandchild_under_a_plain_shell_counts(self):
        self.runs(listed("t5", "t2"), listed("t6", "t5", "server", "node"))
        refused = self.assert_refused("--now")
        self.assertIn("t5 (zsh)", refused)
        self.assertIn("t6 server (node)", refused)

    def test_a_child_and_a_grandchild_on_another_machine_count(self):
        self.runs(listed("m2/t3", "t2", "tests", "cargo"), listed("m2/t4", "m2/t3", agent="node"),
                  listed("m2/t2", None, "elsewhere"), listed("m2/t9", "m2/t2", "unrelated"))
        refused = self.assert_refused("--now")
        self.assertIn("m2/t3 tests (cargo)", refused)
        self.assertIn("m2/t4 (node)", refused)
        self.assertNotIn("unrelated", refused)

    def test_a_finished_child_does_not_count(self):
        self.runs(CHILD)
        self.assert_refused("--now")
        self.runs(dict(CHILD, state="finished"))
        self.assert_ended("--now")

    def test_a_machine_not_connected_on_either_side_of_the_listing_has_its_own_flag(self):
        for listings_so_far, state in ((1, "connecting"), (2, "needs_login")):
            with self.subTest(state):
                self.machines(f"machines.{listings_so_far}.json", m2=state)
                self.assertIn(f"jobs on m2 cannot be seen ({state}); connect it, or pass --allow-unseen",
                              self.assert_refused("--now", "--end-jobs"))
                (self.hc / f"machines.{listings_so_far}.json").unlink()
        self.machines("machines.json", m2="disconnected")
        self.runs(CHILD)
        with_a_job = self.assert_refused("--now", "--allow-unseen")
        self.assertIn("t5 build (make)", with_a_job)
        self.assertNotIn("m2", with_a_job)
        self.runs()
        self.assert_ended("--now", "--allow-unseen")

    def test_a_failing_machine_list_blocks_the_ending(self):
        (self.hc / "machines.json").unlink()
        self.assertIn("jobs on any other machine cannot be seen", self.assert_refused("--now", "--end-jobs"))
        self.assert_ended("--now", "--allow-unseen")

    def test_what_changes_between_the_two_checks_refuses_despite_every_flag(self):
        every_flag = ("--now", "--end-jobs", "--allow-unseen", "--relayed")
        changes = {
            "t6 late (make)": ("ls.json", {"terminals": [COORDINATOR, DELEGATE, CHILD, listed("t6", "t5", "late", "make")]}),
            "jobs on m2 cannot be seen": ("machines.json", {"machines": [{"name": "m2", "state": "disconnected"}]}),
            "d1 is working": ("t2.json", dict(self.delegate, status={"state": "working"})),
            "stopped on a dialog": ("t2.json", dict(self.delegate, status={"state": "blocked"})),
            "background task: late watch": ("t2.json", self.with_task("late watch")),
            "no longer runs d1's session": ("t2.json", dict(
                self.delegate, labels=dict(self.delegate["labels"], **{"inbox.session": "sess-other"}))),
        }
        for expected, (name, value) in changes.items():
            with self.subTest(expected):
                self.runs(CHILD)
                self.machines("machines.json", m2="connected")
                self.save("t2.json", self.delegate)
                self.save(f"during_read/{name}", value)
                self.assertIn(expected, self.assert_refused(*every_flag))
                (self.hc / "during_read" / name).unlink()
        self.runs(CHILD)
        self.save("t2.json", self.delegate)
        self.assert_ended(*every_flag)

    def test_a_background_task_of_a_delegate_that_settled_as_done_blocks_the_ending(self):
        self.responded(hours_ago=30)
        self.save("t2.json", self.with_task("watch the build"))
        for flags in ((), ("--now", "--relayed", "--allow-unseen")):
            refused = self.assert_refused(*flags)
            self.assertIn("background task: watch the build", refused)
            self.assertIn("--end-jobs", refused)
        self.assertRegex(self.delegate_end("--list-idle").stdout, r"delegate_end\.py d1 .*watch the build")
        self.assertIn("watch the build", self.assert_ended("--end-jobs"))

    def test_a_finished_background_task_does_not_count(self):
        self.save("t2.json", self.with_task("watch the build", state="done"))
        self.assert_ended("--now")

    def test_a_resumed_delegate_is_not_quiet_from_its_last_response_before_it_was_ended(self):
        self.responded(hours_ago=30)
        a_minute_ago = (dt.datetime.now(dt.timezone.utc).timestamp() - 60) * 1000
        self.save("t2.json", dict(self.delegate, created_ms=a_minute_ago))
        self.assertIn("No delegate of yours has been quiet", self.delegate_end("--list-idle").stdout)
        self.assertNotIn("quiet", self.rule_lines())
        self.assertIn("d1 last responded or was resumed 1m ago, under a day; pass --now", self.assert_refused())
        self.assert_ended("--now")

    def test_every_block_is_reported_at_once_with_its_flag(self):
        self.responded(hours_ago=1)
        self.runs(CHILD)
        self.machines("machines.json", m2="disconnected")
        self.save("t2.json", dict(self.delegate, labels=dict(self.delegate["labels"], **{"inbox.findings": "1"})))
        refused = self.assert_refused()
        for expected in ("d1 last responded or was resumed 1h ago", "--now", "t5 build (make)", "--end-jobs", "jobs on m2", "--allow-unseen",
                         "d1's inbox holds 1 item", "--relayed"):
            self.assertIn(expected, refused)
        self.assert_ended("--now", "--end-jobs", "--allow-unseen", "--relayed")

    def test_a_job_started_to_outlive_its_parent_is_reported_as_still_running(self):
        self.runs(CHILD, listed("t6", "t2", "server", "node"), listed("t7", "t6", agent="esbuild"))
        self.save("t5.json", {"address": "t5", "die_with_parent": True})
        self.save("t6.json", {"address": "t6", "die_with_parent": False})
        self.save("t7.json", {"address": "t7", "die_with_parent": True})
        ended = self.assert_ended("--now", "--end-jobs")
        self.assertIn("1 job ended with it: t5 build (make).", ended)
        self.assertIn("outlive its parent: t6 server (node); t7 (esbuild).", ended)

    def test_the_quiet_list_names_a_running_job_and_the_rule_line_counts_only_what_can_end_now(self):
        self.responded(hours_ago=30)
        self.assertIn("1 of your delegates quiet", self.rule_lines())
        self.runs(CHILD)
        idle = self.delegate_end("--list-idle")
        self.assertEqual(idle.returncode, 0, idle.stdout + idle.stderr)
        self.assertRegex(idle.stdout, r"delegate_end\.py d1 .*t5 build \(make\)")
        self.assertNotIn("quiet", self.rule_lines())
        self.runs()
        unrelayed = dict(self.delegate, labels=dict(self.delegate["labels"], **{"inbox.findings": "1"}))
        for blocked in (self.with_task("watch"), unrelayed):
            self.save("t2.json", blocked)
            self.assertNotIn("quiet", self.rule_lines())
        self.save("t2.json", self.delegate)
        self.machines("machines.json", m2="disconnected")
        self.assertIn("jobs on m2 cannot be seen", self.delegate_end("--list-idle").stdout)
        self.assertNotIn("quiet", self.rule_lines())

    def test_a_failed_check_of_quiet_delegates_keeps_the_rules_from_the_notes(self):
        self.responded(hours_ago=30)
        self.sb.write_backlog("demo", "# demo\n\n## Boundary\nOwns.\n\n## Standing yes\n\n## Open\n\n## Done\n" + "- old\n" * 4000)
        (self.hc / "ls.2.json").write_text("not json")
        lines = self.rule_lines()
        self.assertIn("rule · in your notes, Done is", lines)
        self.assertNotIn("quiet", lines)


if __name__ == "__main__":
    unittest.main()
