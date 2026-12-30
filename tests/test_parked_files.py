"""Tests for the parked items delegate_start.py names when a new brief mentions a file they wait on."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import COORD_SCRIPTS, POINTS, add_script_paths, make_terminal
from tests.screens import CLAUDE_CODE_TRUST_SCREEN
from tests.start_case import StartCase

add_script_paths()
import parked_files  # noqa: E402

ROOTS = ["/work/worktrees/app/task", "/work/app"]


def matches(brief: str, path: str) -> bool:
    return parked_files.mentions(parked_files.without_commands(brief), path, ROOTS)


class TestMentions(unittest.TestCase):
    def test_a_whole_path_matches_from_the_root_or_absolute_in_either_checkout(self):
        for written in ("src/search/cache.ts", "`src/search/cache.ts`", "./src/search/cache.ts", "src/search/cache.ts:12",
                        "(see src/search/cache.ts).", "**src/search/cache.ts**", "/work/app/src/search/cache.ts",
                        "/work/worktrees/app/task/src/search/cache.ts", "`src/a.ts src/search/cache.ts`"):
            self.assertTrue(matches(f"Change {written} first.", "src/search/cache.ts"), written)

    def test_part_of_a_path_or_a_path_elsewhere_does_not_match(self):
        for written in ("cache.ts", "search/cache.ts", "src/search/cache.ts.bak", "src/search/cache.tsx",
                        "src/search/cache.ts-old", "lib/src/search/cache.ts", "/other/src/search/cache.ts",
                        "https://example.com/app/src/search/cache.ts"):
            self.assertFalse(matches(f"Change {written} first.", "src/search/cache.ts"), written)

    def test_a_folder_trigger_matches_itself_and_every_path_below_it_only(self):
        for written in ("src/index/a.ts", "src/index/deep/b.ts", "src/index/", "`src/index`", "src/index/*.ts"):
            self.assertTrue(matches(f"Change {written}.", "src/index/"), written)
        for written in ("src/index-old/a.ts", "src/index.ts", "src/indexes/a.ts", "src/"):
            self.assertFalse(matches(f"Change {written}.", "src/index/"), written)

    def test_a_folder_in_the_brief_matches_files_below_it_only_when_it_is_deep_enough(self):
        path = "packages/app/src/search/cache.ts"
        for written in ("packages/app/src/search/", "`packages/app/src/search`", "packages/app/src/", "packages/app/src/**"):
            self.assertTrue(matches(f"Change {written}.", path), written)
        for written in ("packages/app/", "packages/", "packages/app/src/search/other.ts", "packages/app/src/{a,b}.ts",
                        "packages/app/src/search-old/", "packages/app/src/(auth)/page.tsx"):
            self.assertFalse(matches(f"Change {written}.", path), written)

    def test_a_path_in_a_command_does_not_match_and_text_between_code_spans_does(self):
        self.assertFalse(matches("Run `npx lint --config tools/lint/config.ts`.", "tools/lint/"))
        self.assertTrue(matches("Read `notes`, then tools/lint/config.ts and `more`.", "tools/lint/"))


    def test_a_path_through_a_symlinked_worktree_or_home_matches(self):
        with tempfile.TemporaryDirectory() as folder:
            top = Path(folder).resolve()
            (top / "real" / "app" / "sub").mkdir(parents=True)
            (top / "home").symlink_to(top / "real")
            with mock.patch.dict("os.environ", {"HOME": str(top / "home")}):
                roots = parked_files.repo_roots(str(top / "home" / "app"))
                for start in ("~/app", f"{top}/home/app", f"{top}/real/app"):
                    self.assertTrue(parked_files.mentions(f"Change {start}/src/a.ts.", "src/a.ts", roots), start)

    def test_commas_between_a_triggers_paths_are_ignored(self):
        self.assertEqual(parked_files.paths_of("- Item.\n  wakes: files src/a.ts, src/b/, src/c.ts"),
                         ["src/a.ts", "src/b/", "src/c.ts"])

    def test_only_a_fence_that_hides_a_later_items_files_is_reported(self):
        later = "## Later\n\n- One.\n{0}  wakes: files a.ts\n- Two.\n{1}  wakes: files b.ts\n\n## Done\n{2}"
        fence = "  ```\n"
        for fences, reported in ((("", "", ""), []), (("", "", fence), []), ((fence + fence, "", ""), []),
                                 ((fence, "", ""), [4]), ((fence, fence, ""), [4]), (("", fence, ""), [6])):
            self.assertEqual(parked_files.fences_hiding_files(later.format(*fences)), reported, fences)


class TestStartNamesParkedItems(StartCase):
    def park(self, *items: str) -> None:
        self.later = self.sb.backlog_dir / "demo-later.md"
        self.later.write_text("# demo later\n\n## Later\n\n" + "\n".join(items) + "\n\n## Done\n")

    def write_brief(self, text: str) -> None:
        self.brief.write_text(f"# Brief\n\n{text}\n\n{POINTS}")

    def test_a_start_names_the_items_by_title_and_line_and_says_how_to_add_one(self):
        _, worktree = self.make_repo()
        self.park("- **Rename the cache helper.** Two names.\n  wakes: files src/search/cache.ts",
                  "- **Unrelated.** Other work.\n  wakes: files src/other.ts")
        self.write_brief(f"Change {worktree.resolve()}/src/search/cache.ts.")
        started = self.start_claude(worktree)
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        after_handle = started.stdout.split("Handle:")[1]
        self.assertIn('"Rename the cache helper. Two names." (demo-later.md line 5)', after_handle)
        self.assertIn("delegate_cap.py --to d1 --send", after_handle)
        self.assertNotIn("Unrelated", started.stdout)

    def test_a_resumed_delegate_gets_nothing_about_parked_items(self):
        _, worktree = self.make_repo()
        self.park("- **Rename the cache helper.** Two names.\n  wakes: files src/search/cache.ts")
        self.write_brief("Change src/search/cache.ts.")
        started = self.start_claude(worktree)
        self.assertIn("Rename the cache helper", started.stdout)
        session = started.stdout.split("Handle:")[1].split(" | ")[5]
        transcripts = self.sb.root / ".claude" / "projects" / "demo"
        transcripts.mkdir(parents=True)
        (transcripts / f"{session}.jsonl").write_text('{"type":"user","timestamp":"2026-11-23T00:00:00Z"}\n')
        (self.sb.root / "spawned").unlink()
        resumed = self.sb.run_script(COORD_SCRIPTS / "delegate_start.py", "d1", "--task", "t", "--cwd", str(worktree),
                                     "--resume", session, env_extra={"HC_TERMINAL_ID": "t1"})
        self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
        self.assertNotIn("arked item", resumed.stdout)

    def test_a_title_the_output_cannot_encode_keeps_the_exit_status_and_the_waiting_screen_line(self):
        _, worktree = self.make_repo()
        self.park(f"- {'A long title ' * 8}\n  wakes: files src/a.ts")
        self.write_brief("Change src/a.ts.")
        waiting = dict(make_terminal("t2", "d1", "demo", "working"), state="live", status=None, exit_code=None,
                       foreground={"pid": 1001, "argv": ["claude", "--model", "sonnet"]})
        started = self.start(worktree, "--model", "sonnet", delegate=waiting, screen=CLAUDE_CODE_TRUST_SCREEN,
                             listed_delegate={"address": "t2", "agent": "claude-code", "state": "live", "status": "idle"},
                             env_extra={"PYTHONIOENCODING": "ascii"})
        self.assertEqual(started.returncode, 3, started.stdout + started.stderr)
        self.assertIn('A long title', started.stdout)
        self.assertIn("Nothing was typed", started.stdout)

    def test_a_brief_that_touches_no_such_file_adds_nothing(self):
        _, worktree = self.make_repo()
        self.park("- **Rename the cache helper.** Two names.\n  wakes: files src/search/cache.ts")
        self.write_brief("Change src/search/query.ts.")
        started = self.start_claude(worktree)
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        self.assertNotIn("arked item", started.stdout)

    def test_a_parked_start_names_five_items_and_counts_the_rest(self):
        _, worktree = self.make_repo()
        self.park(*(f"- Item {number}.\n  wakes: files src/a.ts" for number in range(1, 8)))
        self.write_brief("Change src/a.ts.")
        (self.sb.state_dir / "parked-offers.json").write_text(json.dumps(
            {"domains": {"demo": {"offered": time.time(), "used": None}}, "day": "", "starts": 0}))
        started = self.start_claude(worktree, "--parked")
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        self.assertIn('"Item 5." (demo-later.md line 13), and 2 more.', started.stdout)
        self.assertNotIn("Item 6", started.stdout)

    def test_a_start_says_which_parked_items_an_open_code_fence_hides(self):
        _, worktree = self.make_repo()
        self.park("- **Broken.** Fence.\n  ```", "- **Rename.** Two names.\n  wakes: files src/a.ts")
        self.write_brief("Change src/a.ts.")
        fenced = self.start_claude(worktree)
        self.assertEqual(fenced.returncode, 0, fenced.stdout + fenced.stderr)
        self.assertIn("Parked items after demo-later.md line 6 were not checked", fenced.stdout)

    def test_notes_that_cannot_be_read_give_one_line_and_no_error(self):
        self.park("- **Rename.** Two names.\n  wakes: files src/a.ts")
        self.later.write_bytes(b"## Later\n\xff\n")
        read = self.sb.run_python("import parked_files\n"
                                  f"print(*parked_files.lines('demo', 'd1', {str(self.brief)!r}, {str(self.sb.root)!r}), sep='\\n')")
        self.assertEqual(read.returncode, 0, read.stderr)
        self.assertRegex(read.stdout, r"\AThe parked items were not checked: .+\n\Z")


if __name__ == "__main__":
    unittest.main()
