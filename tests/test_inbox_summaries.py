"""What the scripts take from the summaries Inbox writes for each running session."""
from __future__ import annotations

import json
import os
import shutil
import time
import unittest

from tests.helpers import COORD_SCRIPTS, Sandbox, make_terminal

HOUR_MS = 60 * 60 * 1000


class TestInboxSummaries(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox({"github": "off"})
        self.addCleanup(self.sb.cleanup)
        self.sb.install_inbox()
        self.sb.write_notes("demo", "# demo\n\n## Boundary\nOwns.\n\n## Open\n\n## Done\n")
        self.coordinator = make_terminal("t1", None, "demo", "idle", role="coordinator")
        self.coordinator["labels"]["inbox.session"] = "sess-t1"
        self.delegate = make_terminal("t2", "d1", "demo", "done")
        self.delegate["labels"]["inbox.session"] = "sess-d1"
        self.now = int(time.time() * 1000)

    def question(self, title: str, hours: int = 1, kind: str = "question") -> dict:
        return {"kind": kind, "title": title, "at": self.now - hours * HOUR_MS}

    def status_text(self, *flags: str, terminals: tuple = (), **env: str) -> str:
        saved = self.sb.root / "terminals.json"
        saved.write_text(json.dumps(terminals or [self.coordinator, self.delegate]))
        shown = self.sb.run_script(COORD_SCRIPTS / "fleet_status.py", "demo", "--terminals", str(saved), *flags,
                                   env_extra=env)
        self.assertEqual(shown.returncode, 0, shown.stdout + shown.stderr)
        return shown.stdout

    def status(self, *terminals: dict, **env: str) -> dict:
        return json.loads(self.status_text("--json", terminals=terminals, **env))

    def run_codex(self, **labels: str) -> None:
        self.delegate["foreground"]["argv"] = ["codex"]
        self.delegate["labels"].update({"fleet.agent": "codex", "fleet.session": "made-by-fleet", **labels})

    def end_d1(self, *flags: str):
        listed = {"terminals": [{"address": address, "agent": "claude-code", "status": {"state": "done"}}
                                for address in ("t1", "t2")]}
        self.sb.write_stub("hc", f"""
case "$1 $2" in
  "ls "*) echo '{json.dumps(listed)}' ;;
  "get t1") echo '{json.dumps(self.coordinator)}' ;;
  "get t2") echo '{json.dumps(self.delegate)}' ;;
  "read --lines") echo shown ;;
  "kill t2"|"rm t2") ;;
  *) echo "unexpected hc $*" >&2; exit 9 ;;
esac
""")
        return self.sb.run_script(COORD_SCRIPTS / "delegate_end.py", "d1", "--now", *flags,
                                  env_extra={"HC_TERMINAL_ID": "t1"})

    def assert_refused(self, *expected: str):
        refused = self.end_d1()
        self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
        for text in (*expected, "--relayed"):
            self.assertIn(text, refused.stdout)

    def assert_ended(self, *flags: str):
        ended = self.end_d1(*flags)
        self.assertEqual(ended.returncode, 0, ended.stdout + ended.stderr)

    def test_status_lists_the_questions_and_tasks_that_wait_on_the_user_with_their_time(self):
        self.sb.write_summary("sess-t1", asks=[self.question("Merge it?", 3), self.question("Sign in", 2, "task"),
                                               {"kind": "question", "title": "Red or blue?", "at": 0}])
        self.sb.write_summary("sess-d1", asks=[self.question("Run a command", kind="permission"),
                                               self.question("Pick one", kind="dialog"),
                                               self.question("Usage limit", kind="stop"),
                                               self.question("Something new", kind="poll")],
                              findings=[self.question("A slow query", 4)],
                              handedOff=[self.question("Answered already"), self.question("Being fixed", kind="finding")])
        status = self.status()
        self.assertEqual([(ask["holder"], ask["kind"], ask["ask"]) for ask in status["asks"]],
                         [("coordinator", "question", "Merge it?"), ("coordinator", "task", "Sign in"),
                          ("coordinator", "question", "Red or blue?")])
        self.assertEqual([bool(ask["since"]) for ask in status["asks"]], [True, True, False])
        self.assertEqual([finding["title"] for finding in status["findings"]], ["A slow query", "Being fixed"])

    def test_status_of_a_session_without_a_readable_summary_shows_what_its_terminal_does(self):
        self.delegate["labels"].update({"inbox.needs-you": "2", "inbox.status": "Merge it?", "inbox.findings": "1"})
        for write in (lambda: None, lambda: self.sb.write_summary("sess-d1", format=2, asks=[self.question("Unread")])):
            write()
            status = self.status()
            self.assertEqual([(ask["ask"], ask["count"]) for ask in status["asks"]], [("Merge it?", 2)])
            self.assertEqual([finding["count"] for finding in status["findings"]], [1])

    def test_a_codex_delegate_is_matched_by_the_session_codex_gave_it(self):
        self.sb.write_summary("sess-d1", client="codex", asks=[self.question("Merge it?")])
        self.run_codex()
        self.assertEqual([ask["ask"] for ask in self.status()["asks"]], ["Merge it?"])
        del self.delegate["labels"]["inbox.session"]
        self.run_codex(**{"codex.session": "sess-d1"})
        self.assertEqual([ask["ask"] for ask in self.status()["asks"]], ["Merge it?"])

    def test_the_newest_summary_of_a_session_wins_in_the_folder_xdg_state_home_names(self):
        newest = self.sb.write_summary("sess-d1", asks=[self.question("New?")])
        older = newest.with_name("z.json")
        older.write_text(newest.read_text().replace("New?", "Old?"))
        os.utime(older, (1, 1))
        self.assertEqual([ask["ask"] for ask in self.status()["asks"]], ["New?"])
        elsewhere = self.sb.root / "elsewhere"
        shutil.copytree(self.sb.root / ".local" / "state", elsewhere)
        shutil.rmtree(self.sb.root / ".local")
        self.assertEqual(self.status()["asks"], [])
        self.assertEqual(len(self.status(XDG_STATE_HOME=str(elsewhere))["asks"]), 1)

    def test_half_an_emoji_or_an_impossible_time_stops_neither_the_status_nor_the_end(self):
        whole_emoji, half_an_emoji = chr(0x1F600), chr(0xD83D)
        summary = self.sb.write_summary("sess-d1", asks=[
            {"kind": "question", "title": f"Ship {half_an_emoji}", "at": self.now * 1000},
            {"kind": "task", "title": f"Sign in {whole_emoji}", "at": 1e400}])
        self.assertIn("   ?  question  [d1]  Ship ?", self.status_text())
        self.assertIn("Ship ?", self.status_text("--after-compaction", HC_TERMINAL_ID="t1"))
        self.assert_refused("question: Ship ?", f"task: Sign in {whole_emoji}")
        self.assert_ended("--relayed")
        summary.unlink()
        record = json.loads((self.sb.state_dir / "ended" / "sess-d1.json").read_text())
        self.assertEqual([(kept["title"], kept["at"]) for kept in record["open_items"]],
                         [("Ship ?", 0), (f"Sign in {whole_emoji}", 0)])
        self.assertEqual(len(self.status(self.coordinator)["asks"]), 2)

    def test_status_names_the_delegates_whose_inbox_is_not_fully_known(self):
        line = "read the terminal for questions, tasks and findings: the inbox of [d1]."
        modes = ((), ("--after-compaction",))
        for flags in modes:
            self.assertIn(line, self.status_text(*flags, HC_TERMINAL_ID="t1"))
        self.sb.write_summary("sess-d1")
        for flags in modes:
            self.assertNotIn("Not fully known", self.status_text(*flags, HC_TERMINAL_ID="t1"))
        self.run_codex(**{"inbox.session": "sess-codex"})
        self.assertEqual(self.status()["inbox_not_known"], [])
        self.sb.write_summary("another", client="codex")
        self.assertEqual(self.status()["inbox_not_known"], ["d1"])

    def test_inbox_disabled_in_claude_code_blocks_no_claude_code_delegate(self):
        self.sb.install_inbox(enabled=False)
        self.assert_ended()
        self.sb.write_summary("another", client="codex")
        self.sb.write_summary("sess-d1", format=2)
        self.assertEqual(self.status()["inbox_not_known"], [])
        self.assert_ended()
        self.sb.write_summary("sess-d1", asks=[self.question("Merge it?")])
        self.assert_ended()
        self.sb.write_summary("sess-d1", client="antigravity", asks=[self.question("Merge it?")])
        self.assert_refused("question: Merge it?")

    def test_ending_refuses_for_an_ask_a_finding_and_what_the_user_handed_to_the_agent(self):
        for lists, text in (({"asks": [self.question("Merge it?")]}, "question: Merge it?"),
                            ({"findings": [self.question("A slow query")]}, "finding: A slow query"),
                            ({"handedOff": [self.question("Being fixed", kind="finding")]}, "finding: Being fixed")):
            with self.subTest(text):
                self.sb.write_summary("sess-d1", **lists)
                self.assert_refused("d1's inbox holds 1 item:", text)

    def test_an_inbox_that_is_not_fully_known_refuses_until_relayed(self):
        self.sb.write_summary("sess-t1")
        self.assert_refused("Inbox keeps no summary of its session")
        summary = self.sb.write_summary("sess-d1", format=2)
        self.assert_refused("its summary has format 2")
        self.sb.write_summary("sess-d1", format="1")
        self.assert_refused('its summary has format "1", and Coordinator reads format 1')
        older = json.loads(summary.read_text())
        older.pop("handedOff")
        summary.write_text(json.dumps(dict(older, format=1, asks=[self.question("Merge it?")])))
        self.assert_refused("an older Inbox wrote its summary", "question: Merge it?")
        self.assert_ended("--relayed")

    def test_ending_needs_no_flag_when_nothing_is_open_or_inbox_is_absent_or_off(self):
        summary = self.sb.write_summary("sess-d1")
        self.assert_ended()
        shutil.rmtree(self.sb.root / ".claude")
        summary.unlink()
        self.assert_ended()
        self.sb.install_inbox()
        self.assert_refused()
        config = json.loads(self.sb.config_path.read_text())
        self.sb.config_path.write_text(json.dumps(dict(config, inbox="off")))
        self.assert_ended()

    def test_an_ended_delegates_open_items_stay_in_the_status_after_its_summary_is_gone(self):
        summary = self.sb.write_summary("sess-d1", asks=[self.question("Merge it?", 3)],
                                        handedOff=[self.question("Being fixed", 5, "finding")])
        self.assert_ended("--relayed")
        summary.unlink()
        status = self.status(self.coordinator)
        self.assertEqual([(ask["holder"], ask["kind"], ask["ask"]) for ask in status["asks"]],
                         [("[d1], ended", "question", "Merge it?")])
        self.assertEqual([(finding["holder"], finding["title"]) for finding in status["findings"]],
                         [("[d1], ended", "Being fixed")])
        self.assertTrue(status["asks"][0]["since"] and status["findings"][0]["since"])

        record = self.sb.state_dir / "ended" / "sess-d1.json"
        saved = json.loads(record.read_text())
        for left_open in ({}, {"open_items": None}):
            saved.pop("open_items", None)
            record.write_text(json.dumps({**saved, **left_open}))
            status = self.status(self.coordinator)
            self.assertEqual((status["asks"], status["findings"]), ([], []))

    def test_an_ended_record_keeps_how_many_asks_the_terminal_counted(self):
        self.delegate["labels"].update({"inbox.needs-you": "2", "inbox.status": "Merge it?"})
        self.assert_ended("--relayed")
        self.assertEqual([(ask["ask"], ask["count"]) for ask in self.status(self.coordinator)["asks"]], [("Merge it?", 2)])

    def test_a_config_that_still_names_inbox_store_loads_and_the_check_says_so_once(self):
        config = json.loads(self.sb.config_path.read_text())
        self.sb.config_path.write_text(json.dumps(dict(
            config, inbox_store="~/gone.json", active_profile="p", profiles={"p": {"inbox_store": None}})))
        checked = self.sb.run_script(COORD_SCRIPTS / "config_ctl.py", "--check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertEqual(checked.stdout.count("IGNORED"), 1)
        self.assertIn("inbox_store and profiles.p.inbox_store", checked.stdout)
        self.assertEqual(self.status()["asks"], [])


if __name__ == "__main__":
    unittest.main()
