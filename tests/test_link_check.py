"""The link check, run as a command against a home folder of its own."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.helpers import COORD_SCRIPTS, Sandbox

SESSIONS = ("s1", "s2", "s3", "s4")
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

    def install_tools(self, goal_field: str = "goal", program: str = "claude",
                      labels: dict[str, dict] | None = None):
        self.write_json(".claude/plugins/installed_plugins.json", {"plugins": {"inbox@inbox": [
            {"installPath": str(self.home / "inbox-plugin")}]}})
        for session in SESSIONS:
            self.write_json(SUMMARY.format(session), {
                "format": 1, "client": "claude-code", "sessionId": session, goal_field: "Ship it",
                "asks": [{"kind": "question", "title": "Which one?", "at": 1}],
                "findings": [{"title": "A slow query", "at": 1}], "handedOff": []})
        self.write_json("Applications/Vignette.app/Contents/Info.plist", {})
        terminals = [dict(address=f"t{n}", agent="claude-code", state="live") for n, _ in enumerate(SESSIONS)]
        cases = []
        for listed, session in zip(terminals, SESSIONS):
            got = dict(address=listed["address"], foreground={"argv": [program, "--resume", session]},
                       labels={"inbox.needs-you": "1", "inbox.findings": "1", **(labels or {}).get(session, {})}, status={"state": "idle"})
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

    def test_counts_are_found_on_codex_terminals_whose_fleet_session_is_not_the_one_inbox_knows(self):
        self.install_tools(program="codex", labels={
            session: {"fleet.session": f"made-by-fleet-{session}", "inbox.session": session} for session in SESSIONS})
        link = self.check()[1]["coordinator", "inbox", "question counts on terminals"]
        self.assertEqual(link["state"], "works", link)
        self.assertIn("4 of 4", link["detail"])

    def test_herdr_that_is_not_running_is_left_alone(self):
        self.install_tools()
        self.sb.write_stub("hc", f"touch {self.sb.root}/hc-ran")
        self.herdr_socket = self.sb.root / "gone.sock"
        code, links = self.check()
        self.assertEqual(code, 0, links)
        self.assertEqual(links["coordinator", "herdr", "terminals"]["state"], "not known")
        self.assertFalse((self.sb.root / "hc-ran").exists())

    def test_a_renamed_list_in_a_summary_breaks_coordinators_link(self):
        self.install_tools()
        self.change(lambda summary: summary.update(questions=summary.pop("asks")), "s1")
        code, links = self.check()
        self.assertEqual(code, 1)
        link = links["coordinator", "inbox", "saved questions and tasks"]
        self.assertEqual(link["state"], "broken")
        self.assertIn("no asks list", link["detail"])

    def test_a_renamed_goal_field_breaks_vignettes_link_and_names_both_tools(self):
        self.install_tools(goal_field="aim")
        code, links = self.check()
        self.assertEqual(code, 1)
        link = links["vignette", "inbox", "session goals"]
        self.assertEqual(link["state"], "broken")
        self.assertIn("Vignette", link["detail"])
        self.assertIn("Inbox", link["detail"])

    def change(self, change, *sessions):
        for session in sessions or SESSIONS:
            summary = json.loads((self.home / SUMMARY.format(session)).read_text())
            change(summary)
            self.write_json(SUMMARY.format(session), summary)

    def test_what_a_saved_data_link_says_of_summaries_it_reads_in_part(self):
        questions, findings = "saved questions and tasks", "saved findings"
        cases = [
            ("no title", lambda s: s["asks"][0].pop("title"), ("s1",), questions, "broken", "1 running session"),
            ("no list", lambda s: s.pop("findings"), ("s1",), findings, "broken", "no findings list"),
            ("some empty lists", lambda s: s.update(asks=[]), ("s1", "s2"), questions, "works", "2 running sessions"),
            ("only empty lists", lambda s: s.update(asks=[]), (), questions, "not known", "no running session"),
            ("only a dialog", lambda s: s["asks"][0].update(kind="dialog"), (), questions, "not known", "no running session"),
            ("one unknown format", lambda s: s.update(format=2), ("s1",), questions, "works", "skipped 1 session in format 2"),
            ("only an unknown format", lambda s: s.update(format=2), (), questions, "broken", "format 2"),
            ("an older Inbox", lambda s: s.pop("handedOff"), ("s1",), questions, "works", "not known in 1 session"),
        ]
        for name, change, sessions, what, state, detail in cases:
            with self.subTest(name):
                self.install_tools()
                self.change(change, *sessions)
                link = self.check()[1]["coordinator", "inbox", what]
                self.assertEqual(link["state"], state, link)
                self.assertIn(detail, link["detail"])

    def test_a_terminal_without_a_count_breaks_the_link_only_when_inbox_should_have_set_one(self):
        what = "finding counts on terminals"
        cases = [
            ("open findings", lambda s: None, "broken"),
            ("a stopped session", lambda s: s["asks"].append({"kind": "stop", "title": "Usage limit"}), "not known"),
            ("no findings", lambda s: s.update(findings=[]), "not known"),
            ("a finding the agent has", lambda s: s.update(
                findings=[], handedOff=[{"kind": "finding", "title": "A slow query", "at": 1}]), "not known"),
        ]
        for name, change, state in cases:
            with self.subTest(name):
                self.install_tools()
                hc = self.sb.bin_dir / "hc"
                hc.write_text(hc.read_text().replace("inbox.findings", "inbox.found"))
                self.change(change)
                self.assertEqual(self.check()[1]["coordinator", "inbox", what]["state"], state)

    def test_a_report_from_inbox_counts_for_two_hours(self):
        self.install_tools()
        now = datetime.now(timezone.utc)
        for age, is_old in ((timedelta(minutes=110), False), (timedelta(minutes=130), True)):
            with self.subTest(age=age):
                self.write_json(".local/state/inbox/links.json", {"format": 1, "tool": "inbox", "links": [
                    {"with": "herdr", "what": "terminals", "state": "read",
                     "found": 4, "of": 4, "at": (now - age).isoformat()}]})
                link = self.check()[1]["inbox", "herdr", "terminals"]
                self.assertEqual("over two hours old" in link["detail"], is_old, link)
                if is_old:
                    self.assertEqual(link["state"], "not known")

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

    def test_inbox_that_only_a_running_session_loads_is_installed_once_that_session_has_written_a_summary(self):
        ended = subprocess.Popen([sys.executable, "-c", ""])
        ended.wait()
        now = time.time()
        listed = subprocess.run(["ps", "-o", "lstart=", "-p", str(os.getpid())], capture_output=True, text=True,
                                env={**os.environ, "TZ": "UTC", "LC_ALL": "C"})
        own_start = listed.stdout.strip()
        cases = [("a running session", os.getpid(), now - 60, own_start, "works"),
                 ("a summary left from before the session started", os.getpid(), now + 60, own_start, "not installed"),
                 ("a session whose process ended", ended.pid, now - 60, own_start, "not installed"),
                 ("another process with the session's pid", os.getpid(), now - 60, "Thu Jan  1 00:00:00 1970",
                  "not installed")]
        self.install_tools()
        (self.home / ".claude" / "plugins" / "installed_plugins.json").unlink()
        for name, pid, started, process_start, state in cases:
            with self.subTest(name):
                self.write_json(f".claude/sessions/{pid}.json",
                                {"pid": pid, "sessionId": "s1", "startedAt": int(started * 1000),
                                 "procStart": process_start})
                link = self.check()[1]["coordinator", "inbox", "saved questions and tasks"]
                self.assertEqual(link["state"], state, link)
                (self.home / ".claude" / "sessions" / f"{pid}.json").unlink()


if __name__ == "__main__":
    unittest.main()
