"""Tests for watch_default_branch.py."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import add_script_paths
from tests.test_watcher import checkout

add_script_paths()
import fleet_watch  # noqa: E402
import watch_default_branch  # noqa: E402
import watch_issues  # noqa: E402


def workflow_run(run_id, conclusion, workflow_id=1, name="CI", event="push", branch="main"):
    return {"id": run_id, "workflow_id": workflow_id, "name": name, "event": event, "head_branch": branch,
            "conclusion": conclusion, "head_sha": f"{run_id:07d}abcdef",
            "html_url": f"https://github.com/example/app/actions/runs/{run_id}"}


class FakeActions:
    def __init__(self, runs_by_repo):
        self.runs_by_repo = runs_by_repo
        self.calls = []

    def __call__(self, *command):
        path = command[2]
        self.calls.append(path)
        slug = "/".join(path.split("/")[1:3])
        if path == f"repos/{slug}":
            return {"default_branch": "main"}, None
        if "/jobs?" in path:
            return {"jobs": [{"name": "test", "conclusion": "failure"}, {"name": "lint", "conclusion": "success"},
                             {"name": "build", "conclusion": "timed_out"}]}, None
        return {"workflow_runs": self.runs_by_repo[slug]}, None


class TestDefaultBranchLines(unittest.TestCase):
    def setUp(self):
        watch_default_branch.default_branches.clear()

    def poll(self, gh, seen, slugs=("example/app",)):
        with mock.patch.object(watch_default_branch, "run_json", gh):
            lines, seen, failed = watch_default_branch.default_branch_lines(set(slugs), seen)
        self.assertEqual(failed, {})
        return lines, json.loads(json.dumps(seen))

    def test_a_red_run_prints_once_and_a_restart_does_not_repeat_it(self):
        gh = FakeActions({"example/app": [workflow_run(7, "failure"), workflow_run(6, "success")]})
        lines, seen = self.poll(gh, {})
        self.assertEqual(lines, ["main red example/app 0000007 CI · test, build · "
                                 "https://github.com/example/app/actions/runs/7"])
        self.assertTrue(fleet_watch.URGENT.search(lines[0]))
        self.assertEqual(self.poll(gh, seen)[0], [])
        watch_default_branch.default_branches.clear()
        self.assertEqual(self.poll(gh, seen)[0], [])
        self.assertEqual(sum("/jobs?" in path for path in gh.calls), 1)

    def test_a_new_red_run_prints_again_and_recovery_prints_green_once(self):
        gh = FakeActions({"example/app": [workflow_run(7, "failure")]})
        _, seen = self.poll(gh, {})
        gh.runs_by_repo["example/app"].insert(0, workflow_run(8, "timed_out"))
        lines, seen = self.poll(gh, seen)
        self.assertEqual(lines, ["main red example/app 0000008 CI · test, build · "
                                 "https://github.com/example/app/actions/runs/8"])
        gh.runs_by_repo["example/app"].insert(0, workflow_run(9, "success"))
        lines, seen = self.poll(gh, seen)
        self.assertEqual(lines, ["main green example/app CI · 0000009"])
        self.assertFalse(fleet_watch.URGENT.search(lines[0]))
        self.assertEqual(self.poll(gh, seen)[0], [])

    def test_cancelled_and_skipped_runs_change_nothing(self):
        gh = FakeActions({"example/app": [workflow_run(7, "failure")]})
        _, seen = self.poll(gh, {})
        gh.runs_by_repo["example/app"][:0] = [workflow_run(9, "skipped"), workflow_run(8, "cancelled")]
        self.assertEqual(self.poll(gh, seen)[0], [])
        gh.runs_by_repo["example/app"][:0] = [workflow_run(10, "success"), workflow_run(11, "cancelled")]
        lines, seen = self.poll(gh, seen)
        self.assertEqual(lines, ["main green example/app CI · 0000010"])
        gh = FakeActions({"example/app": [workflow_run(12, "cancelled"), workflow_run(3, "success")]})
        self.assertEqual(self.poll(gh, {})[0], [])

    def test_runs_from_events_other_than_ci_and_other_branches_are_left_out(self):
        gh = FakeActions({"example/app": [workflow_run(11, "failure", event="workflow_dispatch"),
                                          workflow_run(10, "failure", event="dynamic"),
                                          workflow_run(9, "failure", event="pull_request"),
                                          workflow_run(8, "failure", branch="feature"),
                                          workflow_run(7, "success")]})
        self.assertEqual(self.poll(gh, {})[0], [])
        self.assertFalse(any("/jobs?" in path for path in gh.calls))

    def test_a_repo_a_poll_does_not_read_keeps_its_red_runs(self):
        gh = FakeActions({"example/app": [workflow_run(7, "failure")], "example/api": [workflow_run(5, "failure")]})
        _, seen = self.poll(gh, {}, ("example/app", "example/api"))
        lines, seen = self.poll(gh, seen, ("example/api",))
        self.assertEqual(lines, [])
        self.assertEqual(self.poll(gh, seen, ("example/app", "example/api"))[0], [])
        gh.runs_by_repo["example/app"].insert(0, workflow_run(8, "success"))
        self.assertEqual(self.poll(gh, seen, ("example/app",))[0], ["main green example/app CI · 0000008"])

    def test_a_failed_read_keeps_the_record_and_reports_why(self):
        record = {"example/app": {"red": {"1": {"run": 7, "name": "CI"}}}}
        with mock.patch.object(watch_default_branch, "run_json", lambda *command: (None, "gh exit 1: boom")):
            lines, seen, failed = watch_default_branch.default_branch_lines({"example/app"}, record)
        self.assertEqual((lines, seen, failed), ([], record, {"example/app": "gh exit 1: boom"}))

    def test_adjacent_repos_are_not_polled(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(os.path.realpath(folder))
            owned = checkout(root, "app", "https://github.com/example/app.git")
            adjacent = checkout(root, "lib", "https://github.com/example/lib.git")
            text = f"# demo\n\n## Boundary\n\n- Owns: {owned}\nAdjacent: {adjacent}\n\n## Open\n"
            slugs = watch_issues.owned_repos(text, {})
        gh = FakeActions({"example/app": [workflow_run(7, "failure")], "example/lib": [workflow_run(5, "failure")]})
        lines, seen = self.poll(gh, {}, slugs)
        self.assertEqual([line.split()[2] for line in lines], ["example/app"])
        self.assertEqual(set(seen), {"example/app"})
        self.assertFalse(any("example/lib" in path for path in gh.calls))



if __name__ == "__main__":
    unittest.main()
