"""Tests for resuming a delegate with delegate_end.py and delegate_start.py."""
from __future__ import annotations

import json
import unittest

from tests.helpers import COORD_SCRIPTS, Sandbox, make_terminal


class ResumeTest(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.sb.write_backlog("demo", "# demo\n\n## Boundary\nOwns.\n\n## Standing yes\n\n## Open\n\n## Done\n")

    def tearDown(self):
        self.sb.cleanup()

    def test_delegate_end_preserves_effort_and_zero_turn_model_on_resume(self):
        work = self.sb.root / "wt"
        work.mkdir()
        run_log = self.sb.root / "hc_runs.log"
        settings = json.loads(self.sb.config_path.read_text())
        settings["delegate_claude_args"] = ["--effort", "low", "--autocompact", "300000"]
        self.sb.config_path.write_text(json.dumps(settings))
        coord = make_terminal("t1", None, "demo", "done", role="coordinator")
        delegate = make_terminal("t2", "d1", "demo", "done")
        delegate["cwd"] = str(work)
        self.sb.write_summary("sess-zero")
        delegate["labels"].update({"inbox.session": "sess-zero", "fleet.model": "sonnet", "fleet.effort": "ultracode", "herdr.tab": "tab1", "where": "sp1 / demo [task one]"})
        resumed = make_terminal("t3", "d1", "demo", "working")
        hc_script = f"""
case "$1" in
  ls)
    if [ -f "{self.sb.root}/ended" ] && [ ! -f "{self.sb.root}/resumed" ]; then
      echo '{{"terminals":[{{"address":"t1","agent":"claude-code","status":"done"}}]}}'
    elif [ -f "{self.sb.root}/resumed" ]; then
      echo '{{"terminals":[{{"address":"t1","agent":"claude-code","status":"done"}},{{"address":"t3","agent":"claude-code","status":"working"}}]}}'
    else
      echo '{{"terminals":[{{"address":"t1","agent":"claude-code","status":"done"}},{{"address":"t2","agent":"claude-code","status":"done"}}]}}'
    fi
    ;;
  get)
    if [ "$2" = "t1" ]; then echo '{json.dumps(coord)}'
    elif [ "$2" = "t2" ] && [ ! -f "{self.sb.root}/ended" ]; then echo '{json.dumps(delegate)}'
    elif [ "$2" = "t2" ]; then exit 3
    else echo '{json.dumps(resumed)}'
    fi
    ;;
  read) echo "done" ;;
  kill|rm) touch "{self.sb.root}/ended"; echo '{{}}' ;;
  run)
    echo "$@" >> "{run_log}"
    touch "{self.sb.root}/resumed"
    echo '{{"address":"t3"}}'
    ;;
esac
"""
        self.sb.write_stub("hc", hc_script)
        self.sb.write_stub("herdr-app", "echo '{}'\n")
        end_res = self.sb.run_script(
            COORD_SCRIPTS / "delegate_end.py", "d1", "--now",
            env_extra={"HC_TERMINAL_ID": "t1", "HOME": str(self.sb.root)},
        )
        self.assertEqual(end_res.returncode, 0, end_res.stdout + end_res.stderr)
        saved = json.loads((self.sb.state_dir / "ended" / "sess-zero.json").read_text())
        self.assertEqual(saved["model"], "sonnet")
        self.assertEqual(saved["effort"], "ultracode")
        self.assertIsNone(saved["quiet_since"])

        transcripts = self.sb.root / ".claude" / "projects" / "demo"
        transcripts.mkdir(parents=True)
        (transcripts / "sess-zero.jsonl").write_text("{}\n")
        res_zero = self.sb.run_script(
            COORD_SCRIPTS / "delegate_end.py", "--resume", "d1",
            env_extra={"HC_TERMINAL_ID": "t1", "HOME": str(self.sb.root)},
        )
        self.assertEqual(res_zero.returncode, 0, res_zero.stdout + res_zero.stderr)
        launched_zero = run_log.read_text()
        self.assertIn("--effort low --autocompact 300000 --name demo [task one] --resume sess-zero --model sonnet --effort ultracode", launched_zero)
        self.assertIn("fleet.model=sonnet", launched_zero)
        self.assertIn("fleet.effort=ultracode", launched_zero)

        (self.sb.root / "resumed").unlink()
        run_log.write_text("")
        (self.sb.state_dir / "ended" / "sess-turned.json").write_text(json.dumps({
            "name": "d2",
            "task": "task two",
            "domain": "demo",
            "session": "sess-turned",
            "program": "claude",
            "model": "sonnet",
            "effort": "ultracode",
            "cwd": str(work),
            "brief": "/b/BRIEF.md",
            "ended_at": "2026-11-23T00:00:00+00:00",
            "quiet_since": "2026-11-22T00:00:00+00:00",
        }))
        no_transcript = self.sb.run_script(
            COORD_SCRIPTS / "delegate_end.py", "--resume", "d2",
            env_extra={"HC_TERMINAL_ID": "t1", "HOME": str(self.sb.root)},
        )
        self.assertNotEqual(no_transcript.returncode, 0)
        self.assertIn("no transcript for session sess-turned", no_transcript.stdout + no_transcript.stderr)
        self.assertEqual(run_log.read_text(), "")
        self.assertTrue((self.sb.state_dir / "ended" / "sess-turned.json").exists())

        self.sb.write_stub("unpack-session", f'[ "$1" = --id ] && echo "{{}}" > "{transcripts}/$2.jsonl"\n')
        settings["restore_transcript_command"] = [str(self.sb.bin_dir / "unpack-session"), "--id"]
        self.sb.config_path.write_text(json.dumps(settings))
        res_turned = self.sb.run_script(
            COORD_SCRIPTS / "delegate_end.py", "--resume", "d2",
            env_extra={"HC_TERMINAL_ID": "t1", "HOME": str(self.sb.root)},
        )
        self.assertEqual(res_turned.returncode, 0, res_turned.stdout + res_turned.stderr)
        launched_turned = run_log.read_text()
        self.assertIn("--resume sess-turned --effort ultracode", launched_turned)
        self.assertIn("fleet.effort=ultracode", launched_turned)
        self.assertIn("fleet.brief=/b/BRIEF.md", launched_turned)
        self.assertNotIn("--model sonnet", launched_turned)

    def test_delegate_start_resume_accepts_effort_and_zero_turn_model(self):
        work = self.sb.root / "wt"
        work.mkdir()
        proj = self.sb.root / ".claude" / "projects" / "demo"
        proj.mkdir(parents=True)
        (proj / "sess-crash.jsonl").write_text('{"type":"user","timestamp":"2026-11-23T00:00:00Z"}\n')
        (proj / "sess-ok.jsonl").write_text(
            '{"type":"assistant","timestamp":"2026-11-23T00:00:00Z","message":{"model":"claude-sonnet-5-5","usage":{"input_tokens":1}}}\n'
        )
        run_log = self.sb.root / "start_resume.log"
        coord = make_terminal("t1", None, "demo", "done", role="coordinator")
        spawned = make_terminal("t2", "d1", "demo", "working")
        hc_script = f"""
case "$1" in
  ls)
    if [ -f "{self.sb.root}/up" ]; then
      echo '{{"terminals":[{{"address":"t1","agent":"claude-code","status":"done"}},{{"address":"t2","agent":"claude-code","status":"idle"}}]}}'
    else
      echo '{{"terminals":[{{"address":"t1","agent":"claude-code","status":"done"}}]}}'
    fi
    ;;
  get)
    if [ "$2" = "t1" ]; then echo '{json.dumps(coord)}'; else echo '{json.dumps(spawned)}'; fi
    ;;
  run)
    echo "$@" >> "{run_log}"
    touch "{self.sb.root}/up"
    echo '{{"address":"t2"}}'
    ;;
  read)
    echo " Accessing workspace: Quick safety check: Is this a project you created or one you trust?"
    ;;
esac
"""
        self.sb.write_stub("hc", hc_script)
        self.sb.write_stub("herdr-app", "echo '{}'\n")
        r1 = self.sb.run_script(
            COORD_SCRIPTS / "delegate_start.py", "d1", "--task", "recover", "--cwd", str(work),
            "--resume", "sess-crash", "--model", "sonnet", "--effort", "ultracode",
            env_extra={"HC_TERMINAL_ID": "t1", "HOME": str(self.sb.root)},
        )
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        self.assertIn("--resume sess-crash --model sonnet --effort ultracode", run_log.read_text())
        self.assertIn("fleet.effort=ultracode", run_log.read_text())
        self.assertIn("sonnet ultracode; resumed", r1.stdout)

        (self.sb.root / "up").unlink()
        run_log.write_text("")
        ended_dir = self.sb.state_dir / "ended"
        ended_dir.mkdir(parents=True, exist_ok=True)
        (ended_dir / "sess-ok.json").write_text(json.dumps({
            "name": "d1", "task": "recover", "domain": "demo", "session": "sess-ok",
            "program": "claude", "model": "sonnet", "effort": "ultracode", "cwd": str(work), "brief": "/b/BRIEF.md",
            "ended_at": "2026-11-23T00:00:00+00:00",
        }))
        r2 = self.sb.run_script(
            COORD_SCRIPTS / "delegate_start.py", "d1", "--task", "recover", "--cwd", str(work),
            "--resume", "sess-ok",
            env_extra={"HC_TERMINAL_ID": "t1", "HOME": str(self.sb.root)},
        )
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertIn("--resume sess-ok --effort ultracode", run_log.read_text())
        self.assertIn("fleet.model=sonnet", run_log.read_text())
        self.assertIn("fleet.effort=ultracode", run_log.read_text())
        self.assertIn("fleet.brief=/b/BRIEF.md", run_log.read_text())
        self.assertNotIn("--model sonnet", run_log.read_text())
        self.assertIn("sonnet ultracode; resumed", r2.stdout)
        self.assertFalse((ended_dir / "sess-ok.json").exists())


if __name__ == "__main__":
    unittest.main()
