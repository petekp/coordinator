"""Tests for the points a delegate's brief needs before delegate_start.py starts it."""
from __future__ import annotations

import unittest

from tests.helpers import COORD_SCRIPTS, POINTS, ROOT, make_terminal
from tests.screens import CODEX_WORKING_SCREEN
from tests.start_case import StartCase


class TestBriefPoints(StartCase):
    def test_queued_points_can_be_checked_without_a_terminal_or_edits(self):
        point = "- Save the form. It shows a tick.\n"
        for count, status in ((4, 2), (3, 0)):
            brief = f"## Points\n\n{point * count}"
            self.brief.write_text(brief)
            checked = self.sb.run_script(COORD_SCRIPTS / "brief_points.py", str(self.brief),
                                         env_extra={"HC_TERMINAL_ID": ""})
            self.assertEqual(checked.returncode, status, checked.stderr)
            if status:
                self.assertIn("has 4 points", checked.stderr)
            self.assertEqual(self.brief.read_text(), brief)
            self.assertFalse((self.sb.state_dir / "cap-checks.jsonl").exists())

    def test_a_brief_without_points_is_refused_before_anything_changes_but_its_session_resumes(self):
        repo, worktree = self.make_repo()
        no_git_settings = {"XDG_CONFIG_HOME": str(self.sb.root / "xdg"), "GIT_CONFIG_GLOBAL": "/dev/null"}
        exclude = repo / ".git" / "info" / "exclude"
        excluded = exclude.read_text() if exclude.exists() else None
        without_points = "# Brief\n\n## Goal\n\nShip it.\n"
        self.brief.write_text(without_points)
        for flags, agent in ((("--model", "sonnet"), "claude-code"), (("--agent", "codex"), "codex")):
            with self.subTest(agent=agent):
                refused = self.start(worktree, *flags, screen=CODEX_WORKING_SCREEN, env_extra=no_git_settings,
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
            "an empty heading": ("## Points\n\n## Boundary\n\n- Only docs.\n", "has no current point"),
            "only a replaced point": ("## Points\n\n- Old. (replaced by the user, Dec 25)\n", "has no current point"),
            "four points": (f"## Points\n\n{point * 4}", "has 4 points"),
            "four kinds of bullet": ("## Points\n\n- One.\n* Two.\n+ Three.\n1. Four.\n", "has 4 points"),
            "one point unfilled": (f"## Points\n\n{point}- <What the user does,\n  and sees.>\n", "still has the template's"),
            "no reason": ("## Points\n\nNot visible to the user:\n", "gives no reason"),
            "an unfilled reason": ("## Points\n\nNot visible to the user: <reason>\n", "gives no reason"),
            "points and a reason": (f"## Points\n\n{point}\nNot visible to the user: a refactor.\n", "has both"),
            "a heading in a code block": (f"```\n## Points\n\n{point}```\n", 'has no "## Points" heading'),
        }
        for case, (brief, problem) in refused.items():
            with self.subTest(case):
                self.brief.write_text(brief, encoding="utf-8")
                result = self.start_claude(work)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn(problem, result.stderr)
        accepted = {
            "key names and tags": "## Points\n\n- <Esc> closes the <dialog>\n- Press <Esc>.\n",
            "nested entries": f"## Points\n\n{point}  - One.\n  - Two.\n  - Three.\n{point}\t- One.\n\t- Two.\n",
            "replaced points": f"## Points\n\n{point * 3}- Old. (replaced by the user, 03-14)\n"
                               "- Older, replaced by the user, December 25, 2026.\n",
            "a point that quotes the mark": "## Points\n\n- Open it. \"Replaced by the user, 03-14\" ends the old line.\n",
            "a byte order mark": f"\N{ZERO WIDTH NO-BREAK SPACE}## Points\n\n{point}",
            "a reason": "## Points\n\nNot visible to the user: it renames a helper.\n",
            "a reason in the next paragraph": "## Points\n\nNot visible to the user:\n\nIt renames a helper.\n",
        }
        for case, brief in accepted.items():
            with self.subTest(case):
                self.brief.write_text(brief, encoding="utf-8")
                result = self.start_claude(work)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                for record in (self.sb.state_dir / "delegates").glob("*.json"):
                    record.unlink()

    def test_a_brief_that_is_not_utf_8_is_refused_by_name(self):
        self.brief.write_bytes(b"## Points\n\n- Open the caf\xe9 page.\n")
        refused = self.start_claude(self.sb.root)
        self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
        self.assertIn(f"{self.brief.resolve()} is not UTF-8 text", refused.stderr)

    def test_a_start_asks_for_a_report_on_each_point_in_the_briefs_own_report_section(self):
        self.brief.write_text(f"# Brief\n\n{POINTS}## Report\n\nReply with a summary.\n")
        started = self.start_claude(self.sb.root)
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        self.assertEqual(self.brief.read_text().count("met, not met or not tried"), 1)


if __name__ == "__main__":
    unittest.main()
