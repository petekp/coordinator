"""Tests for what sweep.py remove refuses."""
from __future__ import annotations

import json
import subprocess
import unittest

from tests.helpers import SWEEP_SCRIPTS, Sandbox


class TestRemoveRefusesWhatReportKeeps(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.cleanup)
        self.repo = self.sb.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@e.com")
        self.git("config", "user.name", "T")
        self.git("commit", "-q", "--allow-empty", "-m", "init")
        self.sb.write_stub("hc", 'echo \'{"terminals":[]}\'\n')
        self.sb.write_stub("lsof", "exit 0\n")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", "-C", str(cwd or self.repo), *args], check=True, capture_output=True, text=True).stdout.strip()

    def add_worktree(self, name, *args):
        path = self.sb.root / "worktrees" / "repo" / name
        self.git("worktree", "add", "-q", str(path), *args)
        return path

    def sweep(self, *args):
        return self.sb.run_script(SWEEP_SCRIPTS / "sweep.py", *args)

    def assert_kept(self, path, why, *remove_args):
        rows = self.sweep("report", str(self.repo), "--no-sizes").stdout.splitlines()
        self.assertTrue(any(row.startswith("KEEP ") and f"/{path.name} " in row and why in row for row in rows), rows)
        removed = self.sweep("remove", str(path), *remove_args)
        self.assertEqual(removed.returncode, 1, removed.stdout)
        self.assertIn(why, removed.stderr)
        self.assertTrue(path.exists())

    def test_a_locked_worktree_stays_even_when_parking(self):
        self.sb.write_stub("gh", "echo '[]'\n")
        live = self.add_worktree("live", "--detach", "main")
        self.git("worktree", "lock", "--reason", "apps load it", str(live))
        self.assert_kept(live, "locked: apps load it")
        self.assert_kept(live, "locked: apps load it", "--park")
        self.git("worktree", "unlock", str(live))
        self.assertEqual(self.sweep("remove", str(live)).returncode, 0)
        self.assertFalse(live.exists())

    def test_a_base_branch_stays(self):
        self.sb.write_stub("gh", "echo '[]'\n")
        path = self.add_worktree("release", "-b", "next", "main")
        self.assert_kept(path, "base branch")
        self.git("tag", "next")
        self.assert_kept(path, "base branch")

    def test_work_merged_into_another_base_goes_with_that_base(self):
        self.sb.write_stub("gh", "echo '[]'\n")
        path = self.add_worktree("feature", "-b", "feature", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "work", cwd=path)
        self.git("branch", "release", "feature")
        report = self.sweep("report", str(self.repo), "--no-sizes", "--base", "release").stdout
        self.assertRegex(report, r"SAFE +worktree \S+/feature ")
        self.assertEqual(self.sweep("remove", str(path), "--base", "release").returncode, 0)
        self.assertFalse(path.exists())

    def test_work_with_an_open_pr_stays_until_parked(self):
        path = self.add_worktree("feature", "-b", "feature", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "work", cwd=path)
        head = self.git("rev-parse", "HEAD", cwd=path)
        self.git("update-ref", "refs/remotes/origin/feature", head)
        prs = [{"headRefName": "feature", "headRefOid": head, "state": "OPEN", "number": 7, "mergedAt": None}]
        self.sb.write_stub("gh", f"echo '{json.dumps(prs)}'\n")
        self.assert_kept(path, "#7 open")
        self.assertEqual(self.sweep("remove", str(path), "--park").returncode, 0)
        self.assertFalse(path.exists())
        self.assertEqual(self.git("rev-parse", "feature"), head)
