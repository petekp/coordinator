"""Tests for resuming a Codex delegate by the session id codex_session_hook.py records."""
from __future__ import annotations

import json
import subprocess
import sys
import time
import unittest

from tests.helpers import COORD_SCRIPTS, Sandbox, make_terminal

HOOK = COORD_SCRIPTS / "codex_session_hook.py"
ENV = {"HC_TERMINAL_ID": "t1"}


def listed(*terminals: tuple[str, str, str]) -> str:
    return json.dumps({"terminals": [{"address": a, "agent": agent, "status": status} for a, agent, status in terminals]})


class TestCodexSessionHook(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.calls = self.sb.root / "calls.log"

    def tearDown(self):
        self.sb.cleanup()

    def run_hook(self, labels: dict, stdin: str, env: dict | None = None):
        terminal = make_terminal("t1", "d1", "demo", "working")
        terminal["labels"].update(labels)
        self.sb.write_stub("hc", f"""
echo "$@" >> "{self.calls}"
case "$1" in
  get) echo '{json.dumps(terminal)}' ;;
  label) echo '{{}}' ;;
esac
""")
        return subprocess.run([sys.executable, str(HOOK)], input=stdin, capture_output=True, text=True,
                              env=self.sb.env(env or ENV), timeout=30)

    def calls_made(self) -> list[str]:
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def test_it_labels_a_codex_delegate_terminal_with_the_session_id(self):
        done = self.run_hook({"fleet.agent": "codex"}, json.dumps({"session_id": "abc-123", "source": "startup"}))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls_made(), ["get t1 --json", "label t1 codex.session=abc-123"])

    def test_it_does_nothing_outside_a_codex_delegate_terminal(self):
        stdin = json.dumps({"session_id": "abc-123", "source": "startup"})
        no_terminal = {**ENV, "HC_TERMINAL_ID": ""}
        for labels, env in (({}, ENV), ({"fleet.agent": "claude"}, ENV), ({"fleet.agent": "codex"}, no_terminal)):
            self.calls.write_text("")
            done = self.run_hook(labels, stdin, env=env)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertNotIn("label t1 codex.session=abc-123", self.calls_made())

    def test_it_skips_a_codex_session_nested_in_the_delegate_terminal(self):
        stdin = json.dumps({"session_id": "nested-id", "source": "startup"})
        skipped = self.run_hook({"fleet.agent": "codex"}, stdin, env={**ENV, "CODEX_THREAD_ID": "parent-id"})
        self.assertEqual(skipped.returncode, 0, skipped.stderr)
        self.assertEqual(self.calls_made(), [])
        own = self.run_hook({"fleet.agent": "codex"}, stdin, env={**ENV, "CODEX_THREAD_ID": "nested-id"})
        self.assertEqual(own.returncode, 0, own.stderr)
        self.assertIn("label t1 codex.session=nested-id", self.calls_made())

    def test_it_exits_zero_on_bad_input(self):
        for stdin in ("", "not json", json.dumps({"source": "startup"}), json.dumps(["x"])):
            done = self.run_hook({"fleet.agent": "codex"}, stdin)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertFalse([c for c in self.calls_made() if c.startswith("label")])


class TestCodexResume(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.sb.write_backlog("demo", "# demo\n\n## Boundary\nOwns.\n\n## Standing yes\n\n## Open\n\n## Done\n")
        self.coord = make_terminal("t1", None, "demo", "done", role="coordinator")

    def tearDown(self):
        self.sb.cleanup()

    def run_script(self, *args: str):
        return self.sb.run_script(COORD_SCRIPTS / "delegate_end.py", *args,
                                  env_extra={"HC_TERMINAL_ID": "t1", "HOME": str(self.sb.root)})

    def end_codex(self, extra_labels: dict):
        codex = make_terminal("t2", "d1", "demo", "working")
        codex["labels"].update({"fleet.agent": "codex", "fleet.session": "fleet-id", "fleet.brief": "/none/BRIEF.md",
                                **extra_labels})
        codex["foreground"] = {"pid": 1001, "argv": ["/opt/codex/bin/codex", "--no-daemon"]}
        codex["status"] = {"state": "idle"}
        codex["status_ms"] = int((time.time() - 2 * 24 * 3600) * 1000)
        self.sb.write_stub("hc", f"""
case "$1 $2" in
  "ls "*) echo '{listed(("t1", "claude-code", "done"), ("t2", "codex", "idle"))}' ;;
  "get t1") echo '{json.dumps(self.coord)}' ;;
  "get t2") echo '{json.dumps(codex)}' ;;
  "read --lines") echo shown ;;
  "kill t2"|"rm t2") ;;
  *) echo "unexpected hc $*" >&2; exit 9 ;;
esac
""")
        return self.run_script("d1")

    def test_ending_a_codex_delegate_keeps_its_codex_session_and_offers_the_resume_command(self):
        ended = self.end_codex({"codex.session": "codex-id"})
        self.assertEqual(ended.returncode, 0, ended.stdout + ended.stderr)
        self.assertIn("delegate_end.py --resume d1", ended.stdout)
        record = json.loads((self.sb.state_dir / "ended" / "fleet-id.json").read_text())
        self.assertEqual(record["codex_session"], "codex-id")

    def test_ending_a_codex_delegate_without_the_hook_label_says_to_resume_by_hand(self):
        ended = self.end_codex({})
        self.assertEqual(ended.returncode, 0, ended.stdout + ended.stderr)
        self.assertIn("`codex resume` in", ended.stdout)
        record = json.loads((self.sb.state_dir / "ended" / "fleet-id.json").read_text())
        self.assertIsNone(record["codex_session"])

    def test_resume_runs_codex_resume_with_the_codex_session_in_a_terminal_labelled_like_the_original(self):
        work = self.sb.root / "wt"
        work.mkdir()
        run_log = self.sb.root / "runs.log"
        (self.sb.state_dir / "ended").mkdir()
        (self.sb.state_dir / "ended" / "fleet-id.json").write_text(json.dumps({
            "name": "d1", "task": "task one", "domain": "demo", "session": "fleet-id", "program": "codex",
            "codex_session": "codex-id", "model": "gpt-test", "brief": "/b/BRIEF.md", "cwd": str(work),
            "tab_label": "demo [task one]", "ended_at": "2026-11-23T00:00:00+00:00",
            "quiet_since": "2026-11-22T00:00:00+00:00", "session_made_by_fleet": True,
        }))
        resumed = make_terminal("t3", "d1", "demo", "working")
        resumed["labels"].update({"fleet.agent": "codex", "fleet.session": "fleet-id"})
        resumed["foreground"] = {"pid": 1002, "argv": ["/opt/codex/bin/codex", "--no-daemon", "resume", "codex-id"]}
        self.sb.write_stub("hc", f"""
case "$1" in
  ls)
    if [ -f "{self.sb.root}/resumed" ]; then echo '{listed(("t1", "claude-code", "done"), ("t3", "codex", "working"))}'
    else echo '{listed(("t1", "claude-code", "done"))}'; fi ;;
  get) if [ "$2" = "t1" ]; then echo '{json.dumps(self.coord)}'; else echo '{json.dumps(resumed)}'; fi ;;
  read) echo "Codex" ;;
  run) echo "$@" >> "{run_log}"; touch "{self.sb.root}/resumed"; echo '{{"address":"t3"}}' ;;
esac
""")
        res = self.run_script("--resume", "d1")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        launched = run_log.read_text()
        self.assertIn("codex --no-daemon resume codex-id -m gpt-test", launched)
        self.assertNotIn("claude", launched.replace("--parent", ""))
        for label in ("fleet.agent=codex", "fleet.session=fleet-id", "codex.session=codex-id", "fleet.model=gpt-test",
                      "fleet.brief=/b/BRIEF.md", "fleet.task=task one", "--name d1"):
            self.assertIn(label, launched)
        self.assertFalse((self.sb.state_dir / "ended" / "fleet-id.json").exists())
        saved = json.loads(next((self.sb.state_dir / "delegates").glob("*.json")).read_text())
        self.assertEqual((saved["session"], saved["program"]), ("fleet-id", "codex"))


if __name__ == "__main__":
    unittest.main()
