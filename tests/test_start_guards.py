"""Tests for what delegate_start.py and delegate_cap.py check before a delegate starts, and Codex delegates."""
from __future__ import annotations

import json
import subprocess
import time
import unittest
import uuid

from tests.helpers import COORD_SCRIPTS, POINTS, ROOT, Sandbox, add_script_paths, make_terminal
from tests.screens import CODEX_HOOKS_SCREEN, CLAUDE_CODE_TRUST_SCREEN, CODEX_WORKING_SCREEN

add_script_paths()
import brief_additions  # noqa: E402
import delegate_start  # noqa: E402
import fleet  # noqa: E402

LISTED_COORDINATOR = {"address": "t1", "agent": "claude-code", "status": "done"}


def git(*args: str) -> None:
    subprocess.run(["git", *args], check=True, capture_output=True)


class TestStartGuards(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.sb.write_backlog("demo", "# demo\n\n## Boundary\nOwns.\n\n## Standing yes\n\n## Open\n\n## Done\n")
        self.brief = self.sb.root / "BRIEF.md"
        self.brief.write_text(f"# Brief\n\n{POINTS}")
        self.calls = self.sb.root / "hc_calls.log"
        self.screen = self.sb.root / "screen.txt"

    def tearDown(self):
        self.sb.cleanup()

    def make_repo(self):
        repo = self.sb.root / "repo"
        git("init", "-q", "-b", "main", str(repo))
        git("-C", str(repo), "-c", "user.email=t@e.com", "-c", "user.name=T", "commit", "-q", "--allow-empty", "-m", "init")
        worktree = self.sb.root / "worktrees" / "repo" / "task"
        git("-C", str(repo), "worktree", "add", "-q", "-b", "task", str(worktree))
        return repo, worktree

    def start(self, cwd, *flags: str, listed_delegate: dict, delegate: dict, screen: str = "",
              name: str = "d1"):
        """Run delegate_start.py <name> against a fake hc whose new terminal t2 is listed as listed_delegate and got as
        delegate, and whose `hc read` prints screen. Every hc call is logged to self.calls."""
        self.screen.write_text(screen)
        spawned = self.sb.root / "spawned"
        if spawned.exists():
            spawned.unlink()
        before = json.dumps({"terminals": [LISTED_COORDINATOR]})
        after = json.dumps({"terminals": [LISTED_COORDINATOR, listed_delegate]})
        coordinator = json.dumps(make_terminal("t1", None, "demo", "done", role="coordinator"))
        self.sb.write_stub("hc", f"""echo "$@" >> "{self.calls}"
case "$1" in
  ls) if [ -f "{spawned}" ]; then echo '{after}'; else echo '{before}'; fi ;;
  get) if [ "$2" = "t1" ]; then echo '{coordinator}'; else echo '{json.dumps(delegate)}'; fi ;;
  run) touch "{spawned}"; echo '{{"address":"t2"}}' ;;
  read) cat "{self.screen}" ;;
esac
""")
        return self.sb.run_script(COORD_SCRIPTS / "delegate_start.py", name, "--task", "t", "--cwd", str(cwd),
                                  "--brief", str(self.brief), *flags, env_extra={"HC_TERMINAL_ID": "t1"})

    def start_claude(self, cwd, *flags: str):
        return self.start(cwd, "--model", "sonnet", *flags,
                          listed_delegate={"address": "t2", "agent": "claude-code", "status": "working"},
                          delegate=make_terminal("t2", "d1", "demo", "working"))

    def hc_run_line(self) -> str:
        return next(line for line in self.calls.read_text().splitlines() if line.startswith("run "))

    def test_a_start_after_its_own_allowed_check_uses_the_slot_that_check_held(self):
        self.sb.write_backlog("other", "# other\n\n## Boundary\nOwns.\n\n## Open\n")
        settings = json.loads(self.sb.config_path.read_text())
        settings["max_global_working_delegates"] = 2
        self.sb.config_path.write_text(json.dumps(settings))
        terms = [make_terminal("t1", None, "demo", "done", role="coordinator"),
                 make_terminal("t2", "o1", "other", "working")]
        tf = self.sb.root / "terms.json"
        tf.write_text(json.dumps(terms))

        def check(*flags):
            return self.sb.run_script(COORD_SCRIPTS / "delegate_cap.py", "--domain", "demo", "--terminals", str(tf),
                                      *flags, env_extra={"HC_TERMINAL_ID": "t1"})

        first = check("--starting", "d1")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        again = check("--starting", "d1")
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn("d1 already holds a slot", again.stdout)
        another = check("--starting", "d2")
        self.assertEqual(another.returncode, 1, another.stdout + another.stderr)

    def test_a_name_hc_would_reject_is_refused_before_the_cap_check_holds_a_slot(self):
        work = self.sb.root / "wt"
        work.mkdir()
        refused = self.start(work, "--model", "sonnet", name="release-0.8.0",
                             listed_delegate={"address": "t2", "agent": "claude-code", "status": "working"},
                             delegate=make_terminal("t2", "d1", "demo", "working"))
        self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
        self.assertIn("a-z, 0-9, - and _", refused.stderr)
        self.assertFalse((self.sb.state_dir / "cap-checks.jsonl").exists())

    def test_main_checkout_detection_covers_its_subfolders_but_not_a_linked_worktree_or_a_plain_folder(self):
        repo, worktree = self.make_repo()
        (repo / "sub").mkdir()
        plain = self.sb.root / "notes-folder"
        plain.mkdir()
        self.assertTrue(delegate_start.main_checkout(str(repo)))
        self.assertTrue(delegate_start.main_checkout(str(repo / "sub")))
        self.assertFalse(delegate_start.main_checkout(str(worktree)))
        self.assertFalse(delegate_start.main_checkout(str(plain)))

    def test_a_main_checkout_is_refused_with_the_way_forward_and_starts_with_in_main_checkout(self):
        repo, _ = self.make_repo()
        refused = self.start_claude(repo)
        self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
        self.assertIn("main checkout", refused.stderr)
        self.assertIn("worktree add", refused.stderr)
        self.assertIn("--in-main-checkout", refused.stderr)
        self.assertFalse(any(line.startswith("run ") for line in self.calls.read_text().splitlines()))

        allowed = self.start_claude(repo, "--in-main-checkout")
        self.assertEqual(allowed.returncode, 0, allowed.stdout + allowed.stderr)
        self.assertIn(f"--cwd {repo.resolve()}", self.hc_run_line())

    def test_a_linked_worktree_and_a_folder_outside_git_start_without_the_flag(self):
        _, worktree = self.make_repo()
        plain = self.sb.root / "notes-folder"
        plain.mkdir()
        for cwd in (worktree, plain):
            started = self.start_claude(cwd)
            self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
            self.assertIn("started d1 as terminal t2", started.stdout)
            self.calls.unlink()
            for record in (self.sb.state_dir / "delegates").glob("*.json"):
                record.unlink()

    def test_a_brief_without_points_is_refused_before_anything_changes_but_its_session_resumes(self):
        repo, worktree = self.make_repo()
        exclude = repo / ".git" / "info" / "exclude"
        excluded = exclude.read_text() if exclude.exists() else None
        without_points = "# Brief\n\n## Goal\n\nShip it.\n"
        self.brief.write_text(without_points)
        for flags, agent in ((("--model", "sonnet"), "claude-code"), (("--agent", "codex"), "codex")):
            with self.subTest(agent=agent):
                refused = self.start(worktree, *flags, screen=CODEX_WORKING_SCREEN,
                                     listed_delegate={"address": "t2", "agent": agent, "status": "working"},
                                     delegate=make_terminal("t2", "d1", "demo", "working"))
                self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
                for text in ("Nothing was started", "\n## Points\n\n- ", "\nNot visible to the user: <reason>"):
                    self.assertIn(text, refused.stderr)
                self.assertNotIn("\nrun ", self.calls.read_text())
                self.assertEqual(self.brief.read_text(), without_points)
                self.assertEqual(exclude.read_text() if exclude.exists() else None, excluded)
                self.assertFalse((self.sb.state_dir / "cap-checks.jsonl").exists())

        transcripts = self.sb.root / ".claude" / "projects" / "demo"
        transcripts.mkdir(parents=True)
        (transcripts / "s1.jsonl").write_text('{"type":"user","timestamp":"2026-11-23T00:00:00Z"}\n')
        resumed = self.sb.run_script(COORD_SCRIPTS / "delegate_start.py", "d1", "--task", "t", "--cwd", str(worktree),
                                     "--resume", "s1", env_extra={"HC_TERMINAL_ID": "t1", "HOME": str(self.sb.root)})
        self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)

    def test_a_brief_starts_only_with_one_to_three_filled_points_or_a_reason_for_none(self):
        work = self.sb.root / "wt"
        work.mkdir()
        template = (ROOT / "skills" / "coordinator" / "brief.md").read_text().split("```markdown\n")[1].split("\n```")[0]
        point = "- Save the form. It shows a tick.\n"
        refused = {
            "the unfilled template": (template, "still has the template's text"),
            "an empty heading": ("## Points\n\n## Boundary\n\n- Only docs.\n", "has no list entry"),
            "four points": (f"## Points\n\n{point * 4}", "has 4 points"),
            "one point unfilled": (f"## Points\n\n{point}- <What the user does,\n  and sees.>\n", "still has the template's"),
            "no reason": ("## Points\n\nNot visible to the user:\n", "gives no reason"),
            "an unfilled reason": ("## Points\n\nNot visible to the user: <reason>\n", "gives no reason"),
            "points and a reason": (f"## Points\n\n{point}\nNot visible to the user: a refactor.\n", "has both"),
            "a heading in a code block": (f"```\n## Points\n\n{point}```\n", 'has no "## Points" heading'),
        }
        for case, (brief, problem) in refused.items():
            with self.subTest(case):
                self.brief.write_text(brief)
                result = self.start_claude(work)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn(problem, result.stderr)
        accepted = {
            "key names and tags": "## Points\n\n- <Esc> closes the <dialog>\n- Press <Esc>.\n  - The menu closes.\n",
            "a replaced point": f"## Points\n\n{point * 3}- Old. (replaced by the user, 03-14)\n",
            "a reason": "## Points\n\nNot visible to the user: it renames a helper.\n",
        }
        for case, brief in accepted.items():
            with self.subTest(case):
                self.brief.write_text(brief)
                result = self.start_claude(work)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                for record in (self.sb.state_dir / "delegates").glob("*.json"):
                    record.unlink()

    def test_agent_codex_starts_codex_with_the_brief_the_fleet_labels_and_a_record(self):
        settings = json.loads(self.sb.config_path.read_text())
        settings["delegate_claude_args"] = ["--autocompact", "300000"]
        self.sb.config_path.write_text(json.dumps(settings))
        work = self.sb.root / "wt"
        work.mkdir()
        codex_terminal = dict(make_terminal("t2", "d1", "demo", "working"), state="live",
                              foreground={"pid": 1001, "argv": ["/opt/codex/bin/codex", "--no-daemon"]})
        started = self.start(work, "--agent", "codex", "--model", "gpt-test",
                             listed_delegate={"address": "t2", "agent": "codex", "status": "working"},
                             delegate=codex_terminal, screen=CODEX_WORKING_SCREEN)
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        run_line = self.hc_run_line()
        self.assertIn(f"codex --no-daemon -m gpt-test Read {self.brief.resolve()} and do what it says.", run_line)
        self.assertNotIn("--autocompact", run_line)
        self.assertNotIn("claude", run_line)
        for label in ("fleet.domain=demo", "fleet.task=t", "fleet.agent=codex", "fleet.model=gpt-test",
                      f"fleet.brief={self.brief.resolve()}"):
            self.assertIn(f"--label {label}", run_line)
        written = self.brief.read_text()
        self.assertIn("`## Findings`", written)
        self.assertNotIn(brief_additions.SHELL_COMMANDS_LINE, written)
        records = [json.loads(path.read_text()) for path in (self.sb.state_dir / "delegates").glob("*.json")]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["program"], "codex")
        self.assertEqual(str(uuid.UUID(records[0]["session"])), records[0]["session"])
        self.assertIn(f"--label fleet.session={records[0]['session']}", run_line)
        self.assertIn(records[0]["session"], started.stdout)

    def test_codex_without_a_model_runs_its_default_and_refuses_effort_and_resume(self):
        work = self.sb.root / "wt"
        work.mkdir()
        codex_terminal = dict(make_terminal("t2", "d1", "demo", "working"), state="live")
        started = self.start(work, "--agent", "codex",
                             listed_delegate={"address": "t2", "agent": "codex", "status": "working"},
                             delegate=codex_terminal, screen=CODEX_WORKING_SCREEN)
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        self.assertIn("codex --no-daemon Read ", self.hc_run_line())
        self.assertNotIn(" -m ", self.hc_run_line())

        for flags in (("--brief", "/b", "--effort", "high"), ("--resume", "s1")):
            refused = self.sb.run_script(COORD_SCRIPTS / "delegate_start.py", "d2", "--task", "t", "--cwd", str(work),
                                         "--agent", "codex", *flags)
            self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
        claude_with_codex_model = self.sb.run_script(COORD_SCRIPTS / "delegate_start.py", "d2", "--task", "t", "--cwd",
                                                     str(work), "--brief", "/b", "--model", "gpt-test")
        self.assertIn("--model for Claude Code is one of", claude_with_codex_model.stderr)

    def test_a_codex_waiting_screen_is_reported_with_its_tab_and_never_answered(self):
        work = self.sb.root / "wt"
        work.mkdir()
        self.brief.write_text(f"# Brief\n\n{POINTS}The screen reads:\n{CODEX_HOOKS_SCREEN}")
        waiting = dict(make_terminal("t2", "d1", "demo", "working"), state="live", status=None, exit_code=None,
                       foreground={"pid": 1001, "argv": ["/opt/codex/bin/codex", "--no-daemon"]})
        started = self.start(work, "--agent", "codex",
                             listed_delegate={"address": "t2", "agent": "zsh", "state": "live"},
                             delegate=waiting, screen=CODEX_HOOKS_SCREEN)
        self.assertEqual(started.returncode, delegate_start.WAITS_ON_THE_USER, started.stdout + started.stderr)
        waits = [line for line in started.stdout.splitlines() if "Hooks need review" in line]
        self.assertEqual(len(waits), 1, started.stdout)
        self.assertIn('tab "demo [t]"', waits[0])
        self.assertIn("Nothing was typed", waits[0])
        commands = {line.split()[0] for line in self.calls.read_text().splitlines()}
        self.assertEqual(commands - {"ls", "get", "run", "read"}, set())
        self.assertEqual(len(list((self.sb.state_dir / "delegates").glob("*.json"))), 1)

    def test_a_claude_code_trust_screen_at_start_is_reported_with_its_tab_and_never_answered(self):
        work = self.sb.root / "wt"
        work.mkdir()
        waiting = dict(make_terminal("t2", "d1", "demo", "working"), state="live", status=None, exit_code=None,
                       foreground={"pid": 1001, "argv": ["claude", "--model", "sonnet"]})
        started = self.start(work, "--model", "sonnet",
                             listed_delegate={"address": "t2", "agent": "claude-code", "state": "live",
                                              "status": "idle"},
                             delegate=waiting, screen=CLAUDE_CODE_TRUST_SCREEN)
        self.assertEqual(started.returncode, delegate_start.WAITS_ON_THE_USER, started.stdout + started.stderr)
        waits = [line for line in started.stdout.splitlines() if "Trust this folder?" in line]
        self.assertEqual(len(waits), 1, started.stdout)
        self.assertIn("Claude Code's", waits[0])
        self.assertIn('tab "demo [t]"', waits[0])
        self.assertIn("Nothing was typed", waits[0])
        self.assertIn("Handle:", started.stdout)
        commands = {line.split()[0] for line in self.calls.read_text().splitlines()}
        self.assertEqual(commands - {"ls", "get", "run", "read"}, set())
        self.assertEqual(len(list((self.sb.state_dir / "delegates").glob("*.json"))), 1)

    def test_a_codex_delegate_counts_as_working_and_ends_once_quiet_by_its_status(self):
        coord = make_terminal("t1", None, "demo", "done", role="coordinator")
        codex = make_terminal("t2", "d1", "demo", "working")
        codex["labels"].update({"fleet.agent": "codex", "fleet.session": "6f0e7a52-codex", "fleet.brief": "/none/BRIEF.md"})
        codex["foreground"] = {"pid": 1001, "argv": ["/opt/codex/bin/codex", "--no-daemon"]}
        codex["status"] = {"state": "working"}
        tf = self.sb.root / "terms.json"
        tf.write_text(json.dumps([coord, codex]))
        cap = self.sb.run_script(COORD_SCRIPTS / "delegate_cap.py", "--domain", "demo", "--terminals", str(tf))
        self.assertEqual(cap.returncode, 0, cap.stdout + cap.stderr)
        self.assertIn("1 of 3 working", cap.stdout)

        two_days_ago_ms = int((time.time() - 2 * 24 * 3600) * 1000)
        idle = dict(codex, status={"state": "idle"}, status_ms=two_days_ago_ms)
        listed = json.dumps({"terminals": [LISTED_COORDINATOR, {"address": "t2", "agent": "codex",
                                                                "status": "idle"}]})
        self.sb.write_stub("hc", f"""
case "$1 $2" in
  "ls "*) echo '{listed}' ;;
  "get t1") echo '{json.dumps(coord)}' ;;
  "get t2") echo '{json.dumps(idle)}' ;;
  "read --lines") echo shown ;;
  "kill t2"|"rm t2") ;;
  *) echo "unexpected hc $*" >&2; exit 9 ;;
esac
""")
        ended = self.sb.run_script(COORD_SCRIPTS / "delegate_end.py", "d1",
                                   env_extra={"HC_TERMINAL_ID": "t1", "HOME": str(self.sb.root)})
        self.assertEqual(ended.returncode, 0, ended.stdout + ended.stderr)
        self.assertIn("`codex resume` in", ended.stdout)
        self.assertNotIn("--resume d1", ended.stdout)
        record = json.loads((self.sb.state_dir / "ended" / "6f0e7a52-codex.json").read_text())
        self.assertEqual(record["program"], "codex")
        self.assertIsNotNone(record["quiet_since"])
        self.assertTrue(record["session_made_by_fleet"])
        refused = self.sb.run_script(COORD_SCRIPTS / "delegate_end.py", "--resume", "d1",
                                     env_extra={"HC_TERMINAL_ID": "t1", "HOME": str(self.sb.root)})
        self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
        self.assertIn("`codex resume` and pick its session from the list", refused.stdout + refused.stderr)


if __name__ == "__main__":
    unittest.main()
