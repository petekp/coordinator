"""Tests for offering parked work when slots are free: parked_offers.py and delegate_start.py --parked."""
from __future__ import annotations

import json
import time
import unittest
from datetime import datetime, timezone

from tests.helpers import COORD_SCRIPTS, Sandbox, make_terminal
from tests.start_case import LISTED_COORDINATOR, StartCase

CLAIM = """
import json, parked_offers, slot_queue
slot_queue.watcher_can_wake = lambda domain: domain in {awake!r}
parked_offers.watcher_can_offer = lambda domain: True
parked_offers.FREE_FOR_SECONDS = {free_for}
print(json.dumps(parked_offers.OfferWatch({domain!r}).claim({agents!r})))
"""
USE = """
import time, fleet, parked_offers, slot_queue
slot_queue.watcher_can_wake = lambda domain: domain in {awake!r}
now = time.time()
entries = slot_queue.read_entries(now)
slots = slot_queue.Slots(fleet.Fleet(agents={agents!r}), entries, now)
print(parked_offers.use(slots, entries, {domain!r}, now, 0))
"""
SIMULATED_DAY = """
import datetime, json, time, parked_offers, slot_queue
clock = [time.time()]
time.time = lambda: clock[0]
slot_queue.watcher_can_wake = lambda domain: True
parked_offers.watcher_can_offer = lambda domain: True


def log(decision):
    at = datetime.datetime.fromtimestamp(clock[0], datetime.timezone.utc).isoformat(timespec="seconds")
    slot_queue.LOG.parent.mkdir(parents=True, exist_ok=True)
    with slot_queue.LOG.open("a") as out:
        out.write(json.dumps(dict(at=at, coordinator="coordinator-other", decision=decision)) + "\\n")


watches = [parked_offers.OfferWatch(name) for name in ("app", "web")]
offers, joins, leaves = dict(app=[], web=[]), None, None
for minute in range(24 * 60):
    clock[0] += 61
    if minute == joins:
        log("refused: global_cap")
        leaves = minute + 3
    if minute == leaves:
        log("left")
    for watch in watches:
        watch.poll([])
        if watch.due and watch.claim([]):
            offers[watch.domain].append(minute)
            joins = minute + 2
print(json.dumps(offers))
"""
NEXT_FOR_WEB = """
import json, parked_offers
parked_offers.FREE_FOR_SECONDS = 0
parked_offers.watcher_running = lambda state: True
print(json.dumps(parked_offers.OfferWatch("web").claim([])))
"""
WATCH_ONCE = """
import sys, fleet_watch, parked_offers
parked_offers.FREE_FOR_SECONDS = 0
fleet_watch.GATHER_SECONDS = fleet_watch.NON_URGENT_GAP_SECONDS = 0
sys.argv = ["fleet_watch.py", "--domain", "app"]
sys.exit(fleet_watch.main())
"""


def agent(address: str, domain: str, parked: bool = False, status: str = "working", role: str | None = None,
          still_running: str = "") -> dict:
    return {"address": address, "name": address, "domain": domain, "status": status, "tab_label": "", "role": role,
            "session": "", "task": None, "parked": "yes" if parked else None, "still_running": still_running,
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

    def configure(self, **settings) -> None:
        self.sb.config_path.write_text(json.dumps({**json.loads(self.sb.config_path.read_text()), **settings}))

    def log(self, decision: str, domain: str = "web") -> None:
        at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with (self.sb.state_dir / "cap-checks.jsonl").open("a") as log:
            log.write(json.dumps({"at": at, "coordinator": f"coordinator-{domain}", "decision": decision}) + "\n")

    def offered(self, domain: str, ago: float, used_ago: float | None = None) -> None:
        now = time.time()
        used = None if used_ago is None else now - used_ago
        self.record.write_text(json.dumps(
            {"domains": {domain: {"offered": now - ago, "used": used}}, "day": "", "starts": 0}))

    def use(self, awake: tuple = ("web",), domain: str = "app", agents: list | None = None) -> str:
        res = self.sb.run_python(USE.format(awake=awake, domain=domain, agents=agents or []))
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def claim(self, domain: str, agents: list | None = None, awake: tuple = ("web",),
              free_for: int = 0) -> list[str]:
        res = self.sb.run_python(CLAIM.format(domain=domain, agents=agents or [], awake=awake, free_for=free_for))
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

    def test_only_a_waiter_that_could_get_a_turn_stops_offers(self):
        self.log("refused: global_cap")
        self.assertEqual(self.claim("app"), [])
        self.configure(domains={"web": {"max_working_delegates": 1}})
        self.assertEqual(len(self.claim("app", [agent("t2", "web")])), 1, "a waiter at its own limit")
        self.record.unlink()
        self.assertEqual(len(self.claim("app", awake=())), 1, "a waiter no watcher can wake")

    def test_an_offer_cut_short_by_the_line_is_neither_passed_nor_a_turn(self):
        self.assertEqual(len(self.claim("app")), 1)
        self.log("refused: global_cap")
        refusal = self.use()
        self.assertIn("another offer follows when slots are free. Do not start this work without --parked", refusal)
        self.log("left")
        self.assertEqual(self.claim("web"), [])
        self.assertEqual(len(self.claim("app")), 1)

    def test_slots_must_stay_free_for_5_minutes_before_an_offer(self):
        def minutes_pass(minutes: int) -> None:
            record = json.loads(self.record.read_text())
            record["free_since"] -= minutes * 60
            self.record.write_text(json.dumps(record))

        busy = [agent("t2", "x"), agent("t3", "x"), agent("t4", "x")]
        self.assertEqual(self.claim("app", free_for=300), [])
        minutes_pass(4)
        self.assertEqual(self.claim("web", free_for=300), [])
        self.assertEqual(self.claim("web", busy, free_for=300), [])
        self.assertEqual(self.claim("app", free_for=300), [])
        minutes_pass(6)
        self.assertEqual(len(self.claim("app", free_for=300)), 1)

    def test_a_start_refused_for_want_of_free_slots_keeps_the_domains_turn_every_time(self):
        self.offered("app", ago=3600, used_ago=3500)
        self.configure(parked_offer_domains=["app"])
        busy = [agent("t2", "x"), agent("t3", "x"), agent("t4", "x")]
        for attempt in range(3):
            with self.subTest(attempt=attempt):
                self.assertEqual(len(self.claim("app")), 1)
                self.assertIn("This ended the offer, and app keeps its turn", self.use(agents=busy))
                self.assertIn("holds no open parked offer", self.use())
                self.assertNotIn("free_since", json.loads(self.record.read_text()))
        self.assertEqual(len(self.claim("app")), 1)
        self.assertEqual(self.use().strip(), "None")

    def test_a_skipped_waiter_joining_the_line_does_not_end_an_offer(self):
        self.assertEqual(len(self.claim("app")), 1)
        self.log("refused: global_cap")
        self.assertEqual(self.use(awake=()).strip(), "None")

    def test_a_waiter_that_holds_a_turn_stops_offers_and_ends_an_open_one(self):
        self.assertEqual(len(self.claim("app")), 1)
        self.log("refused: global_cap")
        self.log("turn")
        self.assertIn("which ended it", self.use(awake=()))
        self.assertEqual(self.claim("app", awake=()), [])

    def test_a_cut_offer_stays_cut_when_the_waiters_watcher_stops_and_starts(self):
        self.assertEqual(len(self.claim("app")), 1)
        self.log("refused: global_cap")
        self.assertEqual(self.claim("web"), [])
        self.assertIn("which ended it", self.use(awake=()))
        time.sleep(1.1)
        self.assertEqual(len(self.claim("app", awake=())), 1)
        for awake in ((), ("web",)):
            self.assertEqual(self.claim("web", awake=awake), [])

    def test_a_second_cut_in_a_row_costs_the_domain_its_turn_and_4_hours(self):
        def cut(domain: str) -> str:
            self.log("refused: global_cap", "other")
            answer = self.use(awake=("other",), domain=domain)
            self.log("left", "other")
            return answer

        notes(self.sb, "other", "Unlisted")
        self.claim("app")
        self.assertIn("another offer follows", cut("app"))
        time.sleep(1.1)
        self.assertEqual(len(self.claim("app")), 1)
        self.assertIn("the next comes in about 4 hours", cut("app"))
        self.assertEqual(self.claim("app"), [])
        self.assertEqual(len(self.claim("web")), 1)
        self.age("web", 5 * 3600)
        self.age("app", 5 * 3600)
        self.assertEqual(len(self.claim("web")), 0)
        self.assertEqual(len(self.claim("app")), 1)
        self.age("app", 31 * 60)
        self.assertEqual(len(self.claim("web")), 1)

    def test_an_offer_that_is_taken_up_or_runs_out_starts_the_count_of_cuts_again(self):
        def cut() -> str:
            self.log("refused: global_cap", "other")
            answer = self.use(awake=("other",))
            self.log("left", "other")
            return answer

        def offer_again() -> None:
            time.sleep(1.1)
            self.assertEqual(len(self.claim("app")), 1)

        def take_up() -> None:
            self.assertEqual(self.use().strip(), "None")
            record = json.loads(self.record.read_text())
            record["domains"]["app"]["used"] -= 200
            self.record.write_text(json.dumps(record))

        def run_out() -> None:
            self.age("app", 5 * 3600)

        notes(self.sb, "other", "Unlisted")
        self.configure(parked_offer_domains=["app"])
        for end_the_offer in (take_up, run_out):
            with self.subTest(ended_by=end_the_offer.__name__):
                self.record.unlink(missing_ok=True)
                offer_again()
                self.assertIn("another offer follows", cut())
                offer_again()
                end_the_offer()
                offer_again()
                self.assertIn("another offer follows", cut())

    def test_over_a_day_of_offers_that_are_all_cut_both_domains_get_some_and_neither_too_many(self):
        notes(self.sb, "other", "Unlisted")
        day = self.sb.run_python(SIMULATED_DAY)
        self.assertEqual(day.returncode, 0, day.stderr)
        for domain, minutes in json.loads(day.stdout).items():
            with self.subTest(domain=domain, offered_at=minutes):
                self.assertGreaterEqual(len(minutes), 4)
                self.assertLessEqual(len(minutes), 12)

    def test_no_offer_to_a_domain_at_its_limit_or_with_a_parked_delegate_unfinished_or_just_started(self):
        self.configure(parked_offer_domains=["app"])
        waiting_on_a_shell = agent("t2", "app", parked=True, status="done", still_running="1 shell")
        self.assertEqual(self.claim("app", [waiting_on_a_shell]), [])
        self.offered("app", ago=3600, used_ago=60)
        self.assertEqual(self.claim("app"), [])
        self.offered("app", ago=3600, used_ago=200)
        self.assertEqual(len(self.claim("app")), 1)
        self.record.unlink()
        self.configure(domains={"app": {"max_working_delegates": 1}})
        self.assertEqual(self.claim("app", [agent("t2", "app")]), [])

    def test_an_offer_stamped_in_the_future_is_not_open(self):
        self.offered("app", ago=-3600)
        self.assertEqual(len(self.claim("web")), 1)

    def test_the_watcher_prints_the_offer_and_other_domains_wait_their_turn_behind_it(self):
        coordinator = make_terminal("t1", None, "app", "done", role="coordinator")
        listed = {"address": "t1", "agent": "claude-code", "status": "done"}
        self.sb.write_stub("hc", f"""case "$1" in
  ls) echo '{json.dumps({"terminals": [listed]})}' ;;
  get) echo '{json.dumps(coordinator)}' ;;
esac
""")
        self.configure(github="off", inbox="off")
        watched = self.sb.run_python(WATCH_ONCE, env_extra={"HC_TERMINAL_ID": "t1"})
        self.assertIn("parked offer · 2 parked items ready", watched.stdout, watched.stderr)
        self.record.unlink()
        self.assertEqual(json.loads(self.sb.run_python(NEXT_FOR_WEB).stdout), [])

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
