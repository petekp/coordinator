"""Tests for offering parked work when slots are free: parked_offers.py and delegate_start.py --parked."""
from __future__ import annotations

import json
import time
import unittest
from datetime import datetime, timezone

from tests.helpers import COORD_SCRIPTS, Sandbox, make_terminal
from tests.start_case import LISTED_COORDINATOR, StartCase

CLAIM = """
import json, parked_offers
parked_offers.watcher_can_offer = lambda domain: True
print(json.dumps(parked_offers.OfferWatch({domain!r}).claim({agents!r})))
"""


def agent(address: str, domain: str, parked: bool = False, status: str = "working", role: str | None = None) -> dict:
    return {"address": address, "name": address, "domain": domain, "status": status, "tab_label": "", "role": role,
            "session": "", "task": None, "parked": "yes" if parked else None, "still_running": "",
            "only_waiting": False, "status_since": None}


def notes(sb: Sandbox, domain: str, *titles: str) -> None:
    items = "".join(f"- **{title}.**\n  wakes: slot\n" for title in titles)
    sb.write_notes(domain, f"# {domain}\n\n## Open\n", f"## Later\n\n{items}\n## Done\n")


class TestOffers(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox({"parked_offer_domains": ["app", "web"]})
        self.record = self.sb.state_dir / "parked-offers.json"
        notes(self.sb, "app", "Fix the label", "Trim the list")
        notes(self.sb, "web", "Fix the link")

    def tearDown(self):
        self.sb.cleanup()

    def claim(self, domain: str, agents: list | None = None) -> list[str]:
        res = self.sb.run_python(CLAIM.format(domain=domain, agents=agents or []))
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)

    def age(self, domain: str, seconds: int) -> None:
        record = json.loads(self.record.read_text())
        record["domains"][domain]["offered"] -= seconds
        self.record.write_text(json.dumps(record))

    def test_one_offer_is_open_at_a_time_and_a_passed_one_moves_to_the_next_domain_for_4_hours(self):
        self.assertEqual(self.claim("web"), [])
        first = self.claim("app")
        self.assertIn('2 parked items ready, next: "Fix the label."', first[0])
        self.assertEqual(self.claim("web"), [])
        self.age("app", 31 * 60)
        self.assertEqual(self.claim("app"), [])
        self.assertEqual(len(self.claim("web")), 1)
        self.age("web", 31 * 60)
        self.assertEqual(self.claim("app"), [])
        self.age("app", 4 * 3600)
        self.assertEqual(len(self.claim("app")), 1)

    def test_no_offer_takes_the_last_free_slot_or_adds_a_second_parked_delegate(self):
        self.assertEqual(self.claim("app", [agent("t2", "x"), agent("t3", "x"), agent("t4", "x")]), [])
        for status in ("working", "blocked"):
            with self.subTest(status=status):
                self.assertEqual(self.claim("app", [agent("t2", "app", parked=True, status=status)]), [])
        finished = agent("t4", "app", parked=True, status="done")
        self.assertEqual(len(self.claim("app", [agent("t2", "x"), agent("t3", "app"), finished])), 1)

    def test_no_offer_while_a_coordinator_waits_for_a_slot(self):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        entry = {"at": now, "coordinator": "coordinator-web", "decision": "refused: global_cap"}
        (self.sb.state_dir / "cap-checks.jsonl").write_text(json.dumps(entry) + "\n")
        self.assertEqual(self.claim("app", [agent("t2", "web", status="done", role="coordinator")]), [])
        self.assertEqual(len(self.claim("app")), 1)

    def test_the_daily_number_and_an_unreadable_record_stop_offers(self):
        today = time.strftime("%Y-%m-%d")
        for text in (json.dumps({"domains": {}, "day": today, "starts": 3}), "{", json.dumps({"domains": []})):
            with self.subTest(record=text):
                self.record.write_text(text)
                self.assertEqual(self.claim("app"), [])
        self.record.write_text(json.dumps({"domains": {}, "day": "2000-01-01", "starts": 3}))
        self.assertEqual(len(self.claim("app")), 1)

    def test_a_domain_the_config_does_not_list_gets_no_offer(self):
        self.sb.config_path.write_text(json.dumps(
            {"notes_dir": str(self.sb.backlog_dir), "state_dir": str(self.sb.state_dir)}))
        self.assertEqual(self.claim("app"), [])
        self.assertFalse(self.record.exists())

    def test_ready_lists_only_slot_items_oldest_first(self):
        self.sb.write_stub("hc", "echo '{\"terminals\": []}'\n")
        self.sb.write_notes("app", "# app\n\n## Open\n",
                            "## Later\n\n- Newer.\n  wakes: slot\n  kept: 2026-03-01\n- Not ready.\n  wakes: user\n"
                            "- Older.\n  wakes: slot\n  kept: 2026-01-01\n\n## Done\n")
        out = self.sb.run_script(COORD_SCRIPTS / "parked.py", "app", "--ready").stdout
        self.assertEqual([line.split(" · ")[1] for line in out.splitlines()[1:]], ["Older.", "Newer."], out)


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
