"""Tests for offering parked work when slots are free: parked_offers.py."""
from __future__ import annotations

import json
import time
import unittest
from datetime import datetime, timezone

from tests.helpers import COORD_SCRIPTS, Sandbox, make_terminal

CLAIM = """
import json, parked_offers, slot_queue
slot_queue.watcher_can_wake = lambda domain: domain in {awake!r}
parked_offers.watcher_can_offer = lambda domain: True
parked_offers.FREE_FOR_SECONDS = parked_offers.FREE_FOR_SECONDS if {steady} else 0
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


BUSY = [agent("t2", "x"), agent("t3", "x"), agent("t4", "x")]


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
              steady: bool = False) -> list[str]:
        res = self.sb.run_python(CLAIM.format(domain=domain, agents=agents or [], awake=awake, steady=steady))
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

    def free_since(self, minutes: float, seen: float = 0) -> None:
        record = json.loads(self.record.read_text()) if self.record.exists() else {"domains": {}, "day": "", "starts": 0}
        record.update(free_since=time.time() - minutes * 60, free_seen=time.time() - seen * 60)
        self.record.write_text(json.dumps(record))

    def test_two_slots_must_stay_free_for_5_minutes_before_an_offer(self):
        self.assertEqual(self.claim("app", steady=True), [])
        self.free_since(4)
        self.assertEqual(self.claim("app", steady=True), [])
        self.free_since(6)
        self.assertEqual(self.claim("web", BUSY, steady=True), [])
        self.assertEqual(self.claim("app", steady=True), [])
        self.free_since(6)
        self.assertEqual(len(self.claim("app", steady=True)), 1)

    def test_the_5_minutes_start_again_after_a_time_without_checks_or_a_clock_set_back(self):
        for since, seen in ((300, 5), (-1440, -1440)):
            with self.subTest(since=since, seen=seen):
                self.free_since(since, seen)
                self.assertEqual(self.claim("app", steady=True), [])
                self.assertLess(time.time() - json.loads(self.record.read_text())["free_since"], 60)

    def test_a_start_refused_for_want_of_free_slots_never_leaves_the_domain_quiet(self):
        self.offered("app", ago=3600, used_ago=3500)
        self.configure(parked_offer_domains=["app"])
        for attempt in range(4):
            with self.subTest(attempt=attempt):
                self.assertEqual(len(self.claim("app")), 1)
                self.assertIn("app gets another without the 4 hours of quiet", self.use(agents=BUSY))
                self.assertIn("holds no open parked offer", self.use())
                self.assertNotIn("free_since", json.loads(self.record.read_text()))
        self.assertEqual(len(self.claim("app")), 1)
        self.assertEqual(self.use().strip(), "None")

    def test_a_second_refused_start_in_a_row_puts_the_domain_behind_the_others(self):
        for domain in ("app", "app", "web", "web", "app", "app", "web"):
            other = "web" if domain == "app" else "app"
            self.assertEqual(self.claim(other), [])
            self.assertEqual(len(self.claim(domain)), 1)
            self.assertIn("This ended the offer", self.use(domain=domain, agents=BUSY))
            time.sleep(0.01)

    def test_a_start_refused_because_a_skipped_waiter_can_be_woken_again_leaves_no_quiet(self):
        self.log("refused: global_cap")
        time.sleep(1.1)
        self.assertEqual(len(self.claim("app", awake=())), 1)
        self.assertIn("a coordinator waits for a global slot. This ended the offer", self.use())
        self.log("left")
        self.assertEqual(len(self.claim("app")), 1)

    def test_a_start_refused_for_another_reason_leaves_the_offer_open(self):
        self.assertEqual(len(self.claim("app")), 1)
        self.configure(parked_starts_per_day=0)
        self.assertIn("the daily number of parked starts, 0, is reached", self.use())
        self.configure(parked_starts_per_day=3)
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
        self.assertIn("another offer follows", cut("app"))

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


if __name__ == "__main__":
    unittest.main()
