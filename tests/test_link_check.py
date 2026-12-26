"""The link check, run as a command against a home folder of its own."""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import unittest
from pathlib import Path

from tests.helpers import COORD_SCRIPTS, Sandbox

SESSIONS = ("s1", "s2", "s3", "s4")
STORE = ".claude/plugins/store/inbox_inbox-1.json"
SUMMARY = ".local/state/inbox/summaries/claude-code-{}.json"


class TestLinkCheck(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.cleanup)
        self.home = self.sb.root / "home"
        self.home.mkdir()
        self.herdr_socket = self.sb.root / "hc.sock"
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(listener.close)
        listener.bind(str(self.herdr_socket))
        listener.listen()

    def write_json(self, relative: str, value) -> Path:
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        return path

    def install_tools(self, items_field: str = "items", goal_field: str = "goal"):
        self.write_json(".claude/plugins/installed_plugins.json", {"plugins": {"inbox@inbox": [{}]}})
        ledger = {items_field: [{"kind": "ask", "ask": "Which one?"}], "findings": [{"title": "A slow query"}]}
        self.write_json(".claude/plugins/store/inbox_inbox-1.json",
                        {f"s:{session}": {"version": 1, "ledger": ledger} for session in SESSIONS})
        for session in SESSIONS:
            self.write_json(f".local/state/inbox/summaries/claude-code-{session}.json",
                            {"format": 1, "client": "claude-code", "sessionId": session, goal_field: "Ship it",
                             "asks": [{"kind": "question"}], "findings": [{}], "counts": {"needsYou": 1}})
        self.write_json("Applications/Vignette.app/Contents/Info.plist", {})
        terminals = [dict(address=f"t{n}", agent="claude-code", state="live") for n, _ in enumerate(SESSIONS)]
        cases = []
        for listed, session in zip(terminals, SESSIONS):
            got = dict(address=listed["address"], foreground={"argv": ["claude", "--resume", session]},
                       labels={"inbox.needs-you": "1"}, status={"state": "idle"})
            cases.append(f"  'get {listed['address']}') echo '{json.dumps(got)}' ;;")
        self.sb.write_stub("hc", "\n".join(
            ['case "$1 $2" in', f"  'ls --json') echo '{json.dumps(dict(terminals=terminals))}' ;;", *cases, "esac"]))

    def report(self, found: int, of: int = 4, at: str = "2999-01-01T00:00:00Z"):
        self.write_json(".local/state/vignette/links.json", {"format": 1, "tool": "vignette", "links": [
            {"with": "inbox", "what": "session goals", "state": "read", "found": found, "of": of, "at": at}]})

    def check(self) -> tuple[int, dict]:
        env = {"HOME": str(self.home), "PATH": f"{self.sb.bin_dir}:/usr/bin:/bin",
               "COORDINATOR_CONFIG": str(self.sb.config_path), "HC_SOCKET": str(self.herdr_socket)}
        done = subprocess.run([sys.executable, str(COORD_SCRIPTS / "link_check.py"), "--json"],
                              capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(done.stderr, "")
        return done.returncode, {(l["tool"], l["source"], l["what"]): l for l in json.loads(done.stdout)["links"]}

    def test_with_only_coordinator_every_link_reads_not_installed_and_the_command_succeeds(self):
        code, links = self.check()
        self.assertEqual(code, 0)
        self.assertEqual({link["state"] for link in links.values()}, {"not installed"})

    def test_installed_tools_that_read_each_other_work_and_an_unreported_link_is_not_known(self):
        self.install_tools()
        self.report(found=3)
        code, links = self.check()
        self.assertEqual(code, 0, links)
        self.assertEqual(links["coordinator", "herdr", "terminals"]["state"], "works")
        self.assertEqual(links["coordinator", "inbox", "saved questions and tasks"]["state"], "works")
        self.assertEqual(links["coordinator", "inbox", "saved findings"]["state"], "works")
        self.assertEqual(links["coordinator", "inbox", "question counts on terminals"]["state"], "works")
        self.assertEqual(links["vignette", "inbox", "session goals"]["state"], "works")
        self.assertEqual(links["inbox", "herdr", "terminals"]["state"], "not known")

    def test_herdr_that_is_not_running_is_left_alone(self):
        self.install_tools()
        self.sb.write_stub("hc", f"touch {self.sb.root}/hc-ran")
        self.herdr_socket = self.sb.root / "gone.sock"
        code, links = self.check()
        self.assertEqual(code, 0, links)
        self.assertEqual(links["coordinator", "herdr", "terminals"]["state"], "not known")
        self.assertFalse((self.sb.root / "hc-ran").exists())

    def test_a_renamed_field_in_what_inbox_saved_breaks_coordinators_link(self):
        self.install_tools(items_field="entries")
        code, links = self.check()
        self.assertEqual(code, 1)
        link = links["coordinator", "inbox", "saved questions and tasks"]
        self.assertEqual(link["state"], "broken")
        self.assertIn("'items'", link["detail"])

    def test_a_renamed_goal_field_breaks_vignettes_link_and_names_both_tools(self):
        self.install_tools(goal_field="aim")
        code, links = self.check()
        self.assertEqual(code, 1)
        link = links["vignette", "inbox", "session goals"]
        self.assertEqual(link["state"], "broken")
        self.assertIn("Vignette", link["detail"])
        self.assertIn("Inbox", link["detail"])

    def change(self, relative: str, change):
        value = json.loads((self.home / relative).read_text())
        change(value)
        self.write_json(relative, value)

    def test_how_many_running_sessions_it_takes_to_break_a_saved_data_link(self):
        def unreadable(store):
            store["s:s1"]["ledger"]["items"] = [{"kind": "ask", "prompt": "Which one?"}]

        def no_findings_field(store):
            store["s:s1"]["ledger"].pop("findings")

        def absent(*sessions):
            return lambda store: [store.pop(f"s:{session}") for session in sessions]

        def empty(*sessions):
            return lambda store: [store[f"s:{session}"]["ledger"].update(items=[]) for session in sessions]

        def title_ending_in_none(store):
            store["s:s1"]["ledger"]["findings"] = [{"title": "Timeout default: None"}]

        def another_version(store):
            for saved in store.values():
                saved["version"] = 2

        questions, findings = "saved questions and tasks", "saved findings"
        cases = [
            ("an item that cannot be read", unreadable, questions, "broken", "1 running session"),
            ("an entry without the field", no_findings_field, findings, "broken", "no findings field"),
            ("two absent entries", absent("s1", "s2"), questions, "works", "2 running sessions"),
            ("three absent entries", absent("s1", "s2", "s3"), questions, "broken", "3 of 4"),
            ("two empty lists", empty("s1", "s2"), questions, "works", "2 running sessions"),
            ("three empty lists", empty("s1", "s2", "s3"), questions, "broken", "3 of 4"),
            ("a title ending in None", title_ending_in_none, findings, "works", "4 running sessions"),
            ("another saved version", another_version, questions, "broken", "version 2"),
        ]
        for name, change, what, state, detail in cases:
            with self.subTest(name):
                self.install_tools()
                self.change(STORE, change)
                link = self.check()[1]["coordinator", "inbox", what]
                self.assertEqual(link["state"], state, link)
                self.assertIn(detail, link["detail"])

    def test_one_absent_entry_and_no_other_session_read_is_not_known(self):
        self.install_tools()
        self.change(STORE, lambda store: store.pop("s:s1"))
        for session in SESSIONS[1:]:
            (self.home / SUMMARY.format(session)).unlink()
        code, links = self.check()
        self.assertEqual(code, 0, links)
        self.assertEqual(links["coordinator", "inbox", "saved questions and tasks"]["state"], "not known")

    def test_herdr_terminals_without_the_fields_coordinator_reads_are_broken(self):
        self.install_tools()
        hc = self.sb.bin_dir / "hc"
        hc.write_text(hc.read_text().replace('"labels"', '"tags"'))
        link = self.check()[1]["coordinator", "herdr", "terminals"]
        self.assertEqual(link["state"], "broken")
        self.assertIn("labels", link["detail"])

    def test_data_a_reader_reports_missing_is_not_known_unless_inbox_holds_goals(self):
        self.install_tools()
        entries = [{"with": source, "what": what, "state": "missing", "at": "2999-01-01T00:00:00Z"}
                   for source, what in (("herdr", "the session in front"), ("inbox", "session goals"))]
        self.write_json(".local/state/vignette/links.json", {"format": 1, "links": entries})
        links = self.check()[1]
        front = links["vignette", "herdr", "the session in front"]
        self.assertEqual(front["state"], "not known")
        self.assertIn("window was closed", front["detail"])
        self.assertEqual(links["vignette", "inbox", "session goals"]["state"], "broken")

    def test_a_current_report_is_believed_over_what_the_summaries_look_like(self):
        self.install_tools(goal_field="aim")
        self.report(found=3)
        code, links = self.check()
        self.assertEqual(code, 0, links)
        self.assertEqual(links["vignette", "inbox", "session goals"]["state"], "works")

    def test_too_few_agents_without_a_status_or_session_to_tell_reads_not_known(self):
        self.install_tools()
        terminal = {"address": "t0", "agent": "claude-code"}
        got = {"address": "t0", "foreground": {}, "labels": {}}
        self.sb.write_stub("hc", f"if [ $1 = ls ]; then echo '{json.dumps({'terminals': [terminal]})}'; "
                                 f"else echo '{json.dumps(got)}'; fi")
        self.assertEqual(self.check()[1]["coordinator", "herdr", "terminals"]["state"], "not known")

    def test_a_reader_that_reports_a_failure_is_broken_and_says_why(self):
        self.install_tools()
        self.write_json(".local/state/vignette/links.json", {"format": 1, "links": [
            {"with": "inbox", "what": "session goals", "state": "failed", "why": "bad file",
             "at": "2999-01-01T00:00:00Z"}]})
        code, links = self.check()
        self.assertEqual(code, 1)
        link = links["vignette", "inbox", "session goals"]
        self.assertEqual(link["state"], "broken")
        self.assertIn("bad file", link["detail"])

    def test_a_report_that_found_nothing_is_broken_only_when_current_and_the_reader_had_entries(self):
        self.install_tools()
        cases = [(dict(found=0), "broken"), (dict(found=0, of=0), "not known"),
                 (dict(found=0, at="2000-01-01T00:00:00Z"), "not known")]
        for report, state in cases:
            with self.subTest(report=report):
                self.report(**report)
                self.assertEqual(self.check()[1]["vignette", "inbox", "session goals"]["state"], state)


if __name__ == "__main__":
    unittest.main()
