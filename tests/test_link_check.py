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
        self.assertEqual(links["coordinator", "inbox", "counts on terminals"]["state"], "works")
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
