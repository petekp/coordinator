"""Tests for starting parked work under an offer: delegate_start.py --parked."""
from __future__ import annotations

import json
import time
import unittest

from tests.helpers import COORD_SCRIPTS, make_terminal
from tests.start_case import LISTED_COORDINATOR, StartCase


class TestParkedStart(StartCase):
    def setUp(self):
        super().setUp()
        self.record = self.sb.state_dir / "parked-offers.json"

    def offer(self) -> None:
        self.record.write_text(json.dumps(
            {"domains": {"demo": {"offered": time.time(), "used": None}}, "day": "", "starts": 0}))

    def saved(self) -> tuple:
        record = json.loads(self.record.read_text())
        return record["starts"], record["domains"]["demo"]["used"] is not None

    def test_a_parked_start_needs_an_offer_uses_it_up_and_labels_the_delegate(self):
        _, worktree = self.make_repo()
        refused = self.start_claude(worktree, "--parked")
        self.assertEqual(refused.returncode, 1, refused.stderr)
        self.assertIn("demo holds no open parked offer", refused.stdout)
        self.offer()
        started = self.start_claude(worktree, "--parked")
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        self.assertIn("--label fleet.parked=yes", self.hc_run_line())
        self.assertEqual(self.saved(), (1, True))
        again = self.start_claude(worktree, "--parked")
        self.assertEqual(again.returncode, 1, again.stdout)

    def test_a_parked_start_under_an_open_offer_never_takes_the_last_slot(self):
        self.sb.config_path.write_text(json.dumps(
            {**json.loads(self.sb.config_path.read_text()), "max_global_working_delegates": 1}))
        coordinator = json.dumps(make_terminal("t1", None, "demo", "done", role="coordinator"))
        self.sb.write_stub("hc", f"""case "$1" in
  ls) echo '{json.dumps({"terminals": [LISTED_COORDINATOR]})}' ;;
  get) echo '{coordinator}' ;;
esac
""")
        self.offer()
        refused = self.sb.run_script(COORD_SCRIPTS / "delegate_cap.py", "--starting", "d1", "--parked",
                                     env_extra={"HC_TERMINAL_ID": "t1"})
        self.assertIn("parked work needs 2 free global slots, and 1 is free", refused.stdout, refused.stderr)

    def test_new_work_changes_no_parked_count_and_a_failed_parked_start_keeps_the_offer(self):
        _, worktree = self.make_repo()
        self.offer()
        self.assertEqual(self.start_claude(worktree).returncode, 0)
        self.assertNotIn("fleet.parked", self.hc_run_line())
        self.assertEqual(self.saved(), (0, False))
        self.sb.write_stub("hc", f"""case "$1" in
  ls) echo '{{"terminals": []}}' ;;
  get) echo '{json.dumps(make_terminal("t1", None, "demo", "done", role="coordinator"))}' ;;
  run) exit 1 ;;
esac
""")
        failed = self.sb.run_script(COORD_SCRIPTS / "delegate_start.py", "d2", "--task", "t", "--cwd", str(worktree),
                                    "--brief", str(self.brief), "--model", "sonnet", "--parked",
                                    env_extra={"HC_TERMINAL_ID": "t1"})
        self.assertEqual(failed.returncode, 2, failed.stdout + failed.stderr)
        self.assertEqual(self.saved(), (0, False))
        self.sb.config_path.write_text(json.dumps({**json.loads(self.sb.config_path.read_text()),
                                                   "max_global_working_delegates": 3}))
        coordinator = json.dumps(make_terminal("t1", None, "demo", "done", role="coordinator"))
        self.sb.write_stub("hc", f"""case "$1" in
  ls) echo '{json.dumps({"terminals": [LISTED_COORDINATOR]})}' ;;
  get) echo '{coordinator}' ;;
esac
""")
        retried = self.sb.run_script(COORD_SCRIPTS / "delegate_cap.py", "--starting", "d2", "--parked",
                                     env_extra={"HC_TERMINAL_ID": "t1"})
        self.assertEqual(retried.returncode, 0, retried.stdout + retried.stderr)


if __name__ == "__main__":
    unittest.main()
