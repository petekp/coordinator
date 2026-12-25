"""Tests for terminal_snapshot.py and watch_cache.py (shared PR cache, StateSaver, pruning, backoff)."""
from __future__ import annotations

import fcntl
import os
import time
import unittest
from unittest import mock

from tests.helpers import Sandbox, add_script_paths

add_script_paths()
import fleet  # noqa: E402
import terminal_snapshot  # noqa: E402
import watch_cache  # noqa: E402


class Clock:
    def awake_seconds_since(self, wall_time):
        return 10_000.0 - wall_time


class TestWatchCache(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()

    def tearDown(self):
        self.sb.cleanup()

    def test_terminal_snapshot_is_shared_while_fresh_and_read_again_after_a_change_or_a_held_lock(self):
        listed = [
            {"address": "t1", "agent": "claude-code", "status": "done", "turn": 5},
            {"address": "t2", "agent": None, "status": None},
            {"address": "t3", "agent": "claude-code", "status": "working", "turn": 2},
        ]
        gets: list[str] = []

        def fake_get(addr):
            gets.append(addr)
            argv = ["zsh"] if addr == "t2" else ["claude"]
            return {"address": addr, "labels": {"fleet.domain": "demo"}, "status": {"state": "done"},
                    "foreground": {"pid": 1, "argv": argv}}

        def addresses(agents):
            return [a["address"] for a in agents]

        with mock.patch.object(fleet, "STATE_DIR", self.sb.state_dir), \
                mock.patch.object(fleet, "listed_terminals", side_effect=lambda: listed), \
                mock.patch.object(fleet, "terminal_or_none", side_effect=fake_get):
            changed_at = time.time() - 1
            self.assertEqual(addresses(fleet.load_agents(fresh_after=changed_at)), ["t1", "t3"])
            self.assertEqual(addresses(fleet.load_agents(fresh_after=changed_at)), ["t1", "t3"])
            self.assertEqual(gets, ["t1", "t2", "t3"])

            gets.clear()
            with mock.patch.object(terminal_snapshot, "FRESH_SECONDS", 0.0):
                self.assertEqual(addresses(fleet.load_agents(fresh_after=changed_at)), ["t1", "t3"])
                self.assertEqual(gets, ["t3"])
                listed[0] = dict(listed[0], turn=6)
                fleet.load_agents(fresh_after=changed_at)
                self.assertEqual(gets, ["t3", "t1", "t3"])

            gets.clear()
            fleet.load_agents(fresh_after=time.time())
            self.assertEqual(gets, ["t1", "t2", "t3"])

            gets.clear()
            with open(f"{terminal_snapshot.snapshot_path(self.sb.state_dir)}.lock", "a") as held, \
                    mock.patch.object(terminal_snapshot, "LOCK_WAIT_SECONDS", 0.1):
                fcntl.flock(held, fcntl.LOCK_EX)
                past_lock = time.time()
                self.assertEqual(addresses(fleet.load_agents(fresh_after=past_lock)), ["t1", "t3"])
                self.assertEqual(gets, ["t1", "t2", "t3"])
                fleet.load_agents(fresh_after=past_lock)
                self.assertEqual(gets, ["t1", "t2", "t3"])

    def test_a_reading_of_another_hc_server_never_replaces_the_shared_terminals(self):
        def listed():
            if os.environ["XDG_STATE_HOME"] == "another-server":
                return []
            return [{"address": "t1", "agent": "claude-code", "status": "done"}]

        def addresses(state_home, fresh_after):
            with mock.patch.dict(os.environ, {"XDG_STATE_HOME": state_home}):
                return [a["address"] for a in fleet.load_agents(fresh_after=fresh_after)]

        with mock.patch.object(fleet, "STATE_DIR", self.sb.state_dir), \
                mock.patch.object(fleet, "listed_terminals", side_effect=listed), \
                mock.patch.object(fleet, "terminal_or_none",
                                  side_effect=lambda addr: {"address": addr, "foreground": {"argv": ["claude"]}}):
            changed_at = time.time() - 1
            self.assertEqual(addresses("this-server", changed_at), ["t1"])
            self.assertEqual(addresses("another-server", time.time()), [])
            self.assertEqual(addresses("this-server", changed_at), ["t1"])

    def test_shared_pr_cache_reuses_within_ttl_and_refreshes_after(self):
        calls = 0

        def fake_open(slug):
            nonlocal calls
            calls += 1
            return [10, 20] if calls == 1 else [10, 21]

        with mock.patch.object(fleet, "STATE_DIR", self.sb.state_dir), \
                mock.patch.object(fleet, "open_pull_request_numbers", side_effect=fake_open):
            self.assertEqual(watch_cache.cached_open_pr_numbers("org/repo", ttl=60.0, now=1000.0), [10, 20])
            self.assertEqual(watch_cache.cached_open_pr_numbers("org/repo", ttl=60.0, now=1030.0), [10, 20])
            self.assertEqual(calls, 1)
            self.assertEqual(watch_cache.cached_open_pr_numbers("org/repo", ttl=60.0, now=1061.0), [10, 21])
            self.assertEqual(calls, 2)

    def test_state_saver_skips_clock_only_writes_until_heartbeat_or_change(self):
        state_path = str(self.sb.state_dir / "watch.json")
        saver = watch_cache.StateSaver(state_path, heartbeat_seconds=60.0)
        base = {"source": "hc", "agents": {}, "prs": {}, "pending": [], "clock": [100.0, 50.0, 0]}

        self.assertTrue(saver.save(base, now=100.0))
        self.assertFalse(saver.save({**base, "clock": [105.0, 55.0, 0]}, now=105.0))
        self.assertTrue(saver.save({**base, "pending": ["gone a"], "clock": [110.0, 60.0, 0]}, now=110.0))
        self.assertFalse(saver.save({**base, "pending": ["gone a"], "clock": [120.0, 70.0, 0]}, now=120.0))
        # Heartbeat elapsed -> saves even when only clock moved
        self.assertTrue(saver.save({**base, "pending": ["gone a"], "clock": [175.0, 125.0, 0]}, now=175.0))
        # Force always writes
        self.assertTrue(saver.save({**base, "pending": ["gone a"], "clock": [176.0, 126.0, 0]}, force=True, now=176.0))
        self.assertTrue(os.path.exists(state_path))

    def test_prune_state_drops_stale_unwatched_agents_and_closed_prs(self):
        agents_seen = {
            "active": {"present": True},
            "still-live-unwatched": {"present": True},
            "old-gone": {"present": False},
            "old-stale-true": {"present": True},
        }
        prs_seen = {
            "org/repo#1": {"slug": "org/repo", "state": "OPEN"},
            "/tmp/repo#1": {"slug": "org/repo", "state": "OPEN"},  # alias of watched #1
            "org/repo#2": {"slug": "org/repo", "state": "MERGED"},
            "org/repo#3": {"slug": "org/repo", "state": "OPEN"},  # no longer in open_numbers
            "org/repo#4": {"slug": "org/repo", "state": "OPEN"},  # still open in open_numbers
            "org/repo#5": {"slug": "org/repo", "state": "CLOSED"},
            "org/repo#6": {"slug": "org/repo", "state": "MISSING"},
        }
        live = [{"address": "t1", "name": "active"}, {"address": "t2", "name": "still-live-unwatched"}]

        def prune(now):
            watch_cache.prune_state(
                agents_seen,
                prs_seen,
                watched_agents={"active"},
                watched_prs={"org/repo#1"},
                live_agents=live,
                open_numbers={"org/repo": [1, 4]},
                now=now,
            )

        prune(now=1000.0)
        self.assertEqual(set(agents_seen), {"active", "still-live-unwatched"})
        self.assertEqual(len(prs_seen), 7)
        prune(now=1000.0 + 23 * 3600)
        self.assertEqual(len(prs_seen), 7)
        prune(now=1000.0 + 24 * 3600)
        self.assertEqual(set(prs_seen), {"org/repo#1", "/tmp/repo#1", "org/repo#4"})

    def test_failing_since_carries_over_only_between_back_to_back_watchers(self):
        saved = {"clock": [5000.0, 10.0, 0.0], "github_failing_since": {"org/repo": 4000.0}}
        self.assertEqual(watch_cache.failures_carried_over(saved, started_at=5060.0), {"org/repo": 4000.0})
        self.assertEqual(watch_cache.failures_carried_over(saved, started_at=5000.0 + 3600), {})
        self.assertEqual(watch_cache.failures_carried_over({}, started_at=5060.0), {})

    def test_blind_line_counts_from_the_first_failure_and_clears_on_success(self):
        failing = {"org/repo": 10_000.0 - 899}
        self.assertIsNone(watch_cache.github_blind_line("org/repo", "HTTP 401", failing, Clock(), 900))
        failing = {"org/repo": 10_000.0 - 900}
        line = watch_cache.github_blind_line("org/repo", "HTTP 401", failing, Clock(), 900)
        self.assertEqual(line, "blind repo · GitHub queries failed for 15 minutes · HTTP 401")
        self.assertEqual(failing, {})
        failing = {"org/repo": 10_000.0 - 900}
        self.assertIsNone(watch_cache.github_blind_line("org/repo", None, failing, Clock(), 900))
        self.assertEqual(failing, {})

    def test_github_outages_and_rate_limits_keep_the_longer_limit(self):
        for reason in ("HTTP 503 Service Unavailable", "API rate limit exceeded"):
            failing = {"org/repo": 10_000.0 - 3599}
            self.assertIsNone(watch_cache.github_blind_line("org/repo", reason, failing, Clock(), 900))
            failing = {"org/repo": 10_000.0 - 3600}
            line = watch_cache.github_blind_line("org/repo", reason, failing, Clock(), 900)
            self.assertIn("for 60 minutes", line)

    def test_other_failures_with_a_reachable_github_end_the_watch_at_the_default_limit(self):
        for reason in ("gh auth login required", "Could not resolve to a Repository"):
            failing = {"org/repo": 10_000.0 - 900}
            self.assertIn("for 15 minutes", watch_cache.github_blind_line("org/repo", reason, failing, Clock(), 900))

    def test_a_network_loss_of_any_length_ends_nothing(self):
        failing = {"org/repo": 10_000.0 - 3 * 3600}
        for reason in ("error connecting to api.github.com", "dial tcp: i/o timeout"):
            self.assertIsNone(watch_cache.github_blind_line("org/repo", reason, failing, Clock(), 900))
        self.assertEqual(failing, {})

    def test_the_failure_clock_starts_again_after_a_network_return(self):
        failing = {"org/repo": 10_000.0 - 3600}
        watch_cache.github_blind_line("org/repo", "error connecting to api.github.com", failing, Clock(), 900)
        self.assertIsNone(watch_cache.github_blind_line("org/repo", "HTTP 401", failing, Clock(), 900))
        self.assertIn("org/repo", failing)

    def test_a_network_reason_does_not_hide_another_failure_for_the_same_repo(self):
        network, auth = "error connecting to api.github.com", "gh auth login required"
        self.assertEqual(watch_cache.merge_failures({"a": auth}, {"a": network}), {"a": auth})
        self.assertEqual(watch_cache.merge_failures({"a": network}, {"a": auth}), {"a": auth})
        self.assertEqual(watch_cache.merge_failures({"a": "HTTP 401"}, {"a": auth, "b": network}),
                         {"a": auth, "b": network})

    def test_a_hung_gh_call_is_an_outage_not_a_network_loss(self):
        for reason in ("gh timed out after 60 seconds", "Command ['gh', 'pr', 'list'] timed out after 60 seconds"):
            self.assertFalse(watch_cache.is_network_loss(reason))
            self.assertEqual(watch_cache.github_blind_limit(reason), 3600)
        self.assertEqual(watch_cache.github_blind_limit("HTTP 500 Internal Server Error"), 3600)

    def test_network_error_classification_and_backoff(self):
        self.assertTrue(watch_cache.is_network_loss("error connecting to api.github.com"))
        self.assertTrue(watch_cache.is_network_loss("dial tcp: lookup api.github.com: no such host"))
        self.assertTrue(watch_cache.is_network_loss("TLS handshake timeout"))
        self.assertFalse(watch_cache.is_network_loss("HTTP 503 Service Unavailable"))
        self.assertFalse(watch_cache.is_network_loss("gh auth login required"))
        self.assertEqual(watch_cache.github_blind_limit("API rate limit exceeded"), 3600)
        self.assertEqual(watch_cache.github_blind_limit("HTTP 401 Unauthorized"), 900)
        self.assertEqual(watch_cache.pr_poll_delay(0, base=90, cap=300), 90)
        self.assertEqual(watch_cache.pr_poll_delay(1, base=90, cap=300), 90)
        self.assertEqual(watch_cache.pr_poll_delay(2, base=90, cap=300), 180)
        self.assertEqual(watch_cache.pr_poll_delay(3, base=90, cap=300), 300)
        self.assertEqual(watch_cache.pr_poll_delay(8, base=90, cap=300), 300)


if __name__ == "__main__":
    unittest.main()
