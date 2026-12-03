"""Tests for Step 4 deeper Herdr upgrades: HcEventStream, restart regrouping, and fleet.parent."""
from __future__ import annotations

import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import COORD_SCRIPTS, Sandbox, add_script_paths, make_terminal

add_script_paths()
import assignments  # noqa: E402
import watch_cache  # noqa: E402
import watch_events  # noqa: E402


class TestHcEventStream(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()

    def tearDown(self):
        self.sb.cleanup()

    def _write_py_hc(self, body: str) -> Path:
        path = self.sb.bin_dir / "hc"
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(0o755)
        return path

    def test_stream_wakes_immediately_on_event_and_drains_bursts(self):
        arg_log = self.sb.root / "hc_events_args.json"
        self._write_py_hc(
            "import json, sys, time\n"
            f"with open({str(arg_log)!r}, 'w') as f:\n"
            "    json.dump(sys.argv[1:], f)\n"
            "if sys.argv[1:2] == ['events']:\n"
            "    sys.stdout.write('{\"terminals\":[]}\\n')\n"
            "    sys.stdout.flush()\n"
            "    time.sleep(0.15)\n"
            "    sys.stdout.write('{\"seq\":1}\\n{\"seq\":2}\\n')\n"
            "    sys.stdout.flush()\n"
            "    time.sleep(10)\n"
        )
        stream = watch_events.HcEventStream(domain="demo", backoff_base=0.05)
        try:
            with mock.patch.dict(os.environ, self.sb.env()):
                t0 = time.monotonic()
                # First wait returns immediately with reconnect reconciliation after initial snapshot.
                first = stream.wait(5.0)
                self.assertTrue(first)
                self.assertTrue(stream.connected)
                self.assertLess(time.monotonic() - t0, 2.0)

                t1 = time.monotonic()
                # Second wait wakes immediately when the 0.15s event burst arrives and drains both lines.
                second = stream.wait(5.0)
                self.assertTrue(second)
                self.assertLess(time.monotonic() - t1, 2.0)
                self.assertEqual(bytes(stream._buf), b"")
                self.assertEqual(json.loads(arg_log.read_text()), ["events", "--json", "--label", "fleet.domain=demo"])
        finally:
            stream.close()
        self.assertIsNone(stream._proc)

    def test_stream_reconnects_after_eof_and_invalidates_cache(self):
        mode_file = self.sb.root / "mode"
        mode_file.write_text("eof_after_snapshot")
        self._write_py_hc(
            "import sys, time\n"
            "if sys.argv[1:2] == ['events']:\n"
            f"    with open({str(mode_file)!r}) as f:\n"
            "        mode = f.read().strip()\n"
            "    sys.stdout.write('{\"terminals\":[]}\\n')\n"
            "    sys.stdout.flush()\n"
            "    if mode == 'stay':\n"
            "        time.sleep(10)\n"
            "    else:\n"
            "        time.sleep(0.1)\n"
            "        sys.exit(0)\n"
        )
        stream = watch_events.HcEventStream(domain="demo", backoff_base=0.05)
        try:
            with mock.patch.dict(os.environ, self.sb.env()):
                self.assertTrue(stream.wait(2.0))  # snapshot connect reconcile
                self.assertTrue(stream.wait(2.0))  # wakes promptly on EOF and sets reconcile
                self.assertFalse(stream.connected)
                mode_file.write_text("stay")
                time.sleep(0.08)
                self.assertTrue(stream.wait(2.0))  # reconnects and asks caller to reconcile
                self.assertTrue(stream.connected)
        finally:
            stream.close()

        # Verify AgentCache.invalidate() forces a fresh hc get read
        term = make_terminal("t2", "d1", "demo", "idle")
        calls = self.sb.root / "get_calls"
        self.sb.write_stub("hc", f"""
case "$1" in
  ls) echo '{{"terminals":[{{"address":"t2","agent":"claude-code","status":{{"state":"idle"}}}}]}}' ;;
  get) echo call >> "{calls}"; echo '{json.dumps(term)}' ;;
esac
""")
        res = self.sb.run_python(
            "import watch_cache\n"
            "c = watch_cache.AgentCache(ttl=300)\n"
            "c.load(now=100.0)\n"
            "c.load(now=101.0)\n"
            "c.invalidate()\n"
            "c.load(now=102.0)\n"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(calls.read_text().splitlines()), 2)

    def test_stream_degrades_cleanly_when_events_unsupported(self):
        self.sb.write_stub("hc", "exit 2\n")
        stream = watch_events.HcEventStream(domain="demo", backoff_base=5.0)
        try:
            with mock.patch.dict(os.environ, self.sb.env()):
                self.assertFalse(stream.ensure_connected())
                self.assertFalse(stream.connected)
                self.assertFalse(stream.wait(0.02))
        finally:
            stream.close()


class TestRestartRegroupingAndParentLabel(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.sb.write_notes("demo", "# demo\n\n## Boundary\nOwns.\n\n## Open\n\n", "## Later\n\n## Done\n")

    def tearDown(self):
        self.sb.cleanup()

    def test_delegate_start_sets_fleet_parent_label(self):
        work = self.sb.root / "wt"
        work.mkdir()
        brief = self.sb.root / "BRIEF.md"
        brief.write_text("# Brief\n\n## Report\n\n- `## Questions for the user`\n- `## Issues filed`\n- `## Findings`\n")
        coord = make_terminal("t1", None, "demo", "done", role="coordinator")
        spawned = make_terminal("t2", "d1", "demo", "working")
        run_log = self.sb.root / "hc_run.log"
        self.sb.write_stub("hc", f"""
case "$1" in
  ls)
    if [ -f "{self.sb.root}/up" ]; then
      echo '{{"terminals":[{{"address":"t1","agent":"claude-code","status":{{"state":"done"}}}},{{"address":"t2","agent":"claude-code","status":{{"state":"working"}}}}]}}'
    else
      echo '{{"terminals":[{{"address":"t1","agent":"claude-code","status":{{"state":"done"}}}}]}}'
    fi ;;
  get)
    if [ "$2" = "t1" ]; then echo '{json.dumps(coord)}'; else echo '{json.dumps(spawned)}'; fi ;;
  run) echo "$@" > "{run_log}"; touch "{self.sb.root}/up"; echo '{{"address":"t2"}}' ;;
esac
""")
        self.sb.write_stub("herdr-app", "echo '{}'\n")
        res = self.sb.run_script(
            COORD_SCRIPTS / "delegate_start.py", "d1", "--task", "task one", "--cwd", str(work),
            "--brief", str(brief), "--model", "sonnet",
            env_extra={"HC_TERMINAL_ID": "t1", "HOME": str(self.sb.root)},
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("--label fleet.parent=t1", run_log.read_text())

    def test_coordinator_restart_start_and_restart_regroup_surviving_delegates(self):
        cwd = self.sb.root / "repo"
        cwd.mkdir()
        wt = self.sb.root / "wt"
        wt.mkdir()
        sess_dir = self.sb.root / ".claude" / "sessions"
        sess_dir.mkdir(parents=True)
        (sess_dir / "2001.json").write_text(json.dumps({"sessionId": "sess-d1"}))
        (sess_dir / "3001.json").write_text(json.dumps({"sessionId": "sess-coord-new"}))

        assignments.save_assignment({
            "name": "d1",
            "domain": "demo",
            "session": "sess-d1",
            "cwd": str(wt),
            "runtime": "herdr",
            "task": "surviving task",
            "handle": {"address": "t2", "parent": "t1", "space": "sp1"},
        }, state_dir=self.sb.state_dir)

        delegate_term = make_terminal("t2", "d1", "demo", "idle")
        delegate_term["foreground"] = {"pid": 2001, "argv": ["claude"]}
        delegate_term["labels"]["fleet.parent"] = "t1"
        new_coord = make_terminal("t9", None, "demo", "idle", role="coordinator")
        new_coord["foreground"] = {"pid": 3001, "argv": ["claude"]}
        new_coord["cwd"] = str(cwd)

        label_log = self.sb.root / "hc_label.log"
        self.sb.write_stub("hc", f"""
case "$1" in
  ls)
    if [ -f "{self.sb.root}/started" ]; then
      echo '{{"terminals":[{{"address":"t2","agent":"claude-code","status":{{"state":"idle"}}}},{{"address":"t9","agent":"claude-code","status":{{"state":"idle"}}}}]}}'
    else
      echo '{{"terminals":[{{"address":"t2","agent":"claude-code","status":{{"state":"idle"}}}}]}}'
    fi ;;
  get)
    if [ "$2" = "t2" ]; then echo '{json.dumps(delegate_term)}'; else echo '{json.dumps(new_coord)}'; fi ;;
  run) touch "{self.sb.root}/started"; echo '{{"address":"t9"}}' ;;
  label) echo "$@" >> "{label_log}" ;;
esac
""")
        self.sb.write_stub("herdr-app", "echo '{}'\n")

        res = self.sb.run_script(
            COORD_SCRIPTS / "coordinator_restart.py", "start", "demo", "--cwd", str(cwd), "--space", "sp1",
            env_extra={"HOME": str(self.sb.root)},
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("Regrouped 1 surviving delegate under t9: d1", res.stdout)
        self.assertIn("t2 fleet.parent=t9 fleet.domain=demo", label_log.read_text())

        updated = assignments.find_assignment(session="sess-d1", state_dir=self.sb.state_dir)
        self.assertEqual(updated["handle"]["parent"], "t9")
        coords = assignments.load_coordinators(state_dir=self.sb.state_dir)
        self.assertEqual(coords["demo"]["handle"]["address"], "t9")
        self.assertEqual(coords["demo"]["session"], "sess-coord-new")


if __name__ == "__main__":
    unittest.main()
