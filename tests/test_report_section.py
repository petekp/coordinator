"""Tests for what delegate_start.py adds to a brief."""
from __future__ import annotations

import unittest

from tests.helpers import POINTS, Sandbox, add_script_paths

add_script_paths()
import brief_additions  # noqa: E402
import watch_agents  # noqa: E402


class TestReportSection(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()

    def tearDown(self):
        self.sb.cleanup()

    def add_to(self, brief):
        return self.call(f"add_report_section({str(brief)!r}, 't1')")

    def ask_about_points(self, brief):
        return self.call(f"add_points_request({str(brief)!r})")

    def call(self, code):
        res = self.sb.run_python(f"import brief_additions; print(brief_additions.{code})")
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout.strip()

    def test_the_request_on_points_goes_right_after_the_report_heading_once(self):
        brief = self.sb.root / "BRIEF.md"
        head = f"# Brief\n\n{POINTS}## Report\n"
        rest = ("\nWrite `REPORT.md`. Then add these three headings:\n\n## Questions for the user\n\n## Issues filed\n\n"
                "## Findings\n\nA point is met, not met or not tried.\n")
        asked = f"{head}\n{brief_additions.POINTS_REQUEST}\n{rest}"
        for line_break in ("\n", "\r\n"):
            brief.write_bytes((head + rest).replace("\n", line_break).encode())
            self.assertEqual(self.ask_about_points(brief), "True")
            self.assertEqual(brief.read_bytes().decode(), asked.replace("\n", line_break))
            self.assertEqual(self.ask_about_points(brief), "False")

        brief.write_text(f"# Brief\n\n{POINTS}## Report\n\n- Each point: met, not met, or\n  not tried.\n")
        self.assertEqual(self.ask_about_points(brief), "False")

    def test_the_request_on_points_closes_a_code_block_that_a_brief_without_a_report_heading_leaves_open(self):
        brief = self.sb.root / "BRIEF.md"
        start = f"{POINTS}## Questions for the user\n\n## Issues filed\n\n## Findings\n\n~~~text\nx"
        brief.write_text(start)
        self.assertEqual(self.ask_about_points(brief), "True")
        self.assertEqual(brief.read_text(), f"{start}\n~~~\n\n{brief_additions.POINTS_REQUEST}\n")

    def test_only_a_brief_with_points_is_asked_about_them(self):
        brief = self.sb.root / "BRIEF.md"
        not_visible = "## Points\n\nNot visible to the user: it renames a helper.\n"
        for start, asks in ((POINTS, 1), (not_visible, 0)):
            brief.write_text(start)
            self.assertEqual(self.add_to(brief), "True")
            self.assertEqual(self.ask_about_points(brief), "False")
            self.assertEqual(brief.read_text().count("met, not met or not tried"), asks, brief.read_text())
        brief.write_text(f"{not_visible}\n## Report\n\nReply with a summary.\n")
        self.add_to(brief)
        self.assertEqual(self.ask_about_points(brief), "False")
        self.assertNotIn("not tried", brief.read_text())

    def test_report_headings_quoted_only_in_a_code_block_are_appended(self):
        brief = self.sb.root / "BRIEF.md"
        quoted = "# Brief\n\n````markdown\n## Questions for the user\n```\n- `## Issues filed`: x\n## Findings\n````\n"
        brief.write_text(quoted)
        self.assertEqual(self.add_to(brief), "True")
        appended = brief.read_text()[len(quoted):]
        for heading in ("## Questions for the user", "## Issues filed", "## Findings"):
            self.assertIn(f"- `{heading}`", appended)

    def test_a_briefs_own_report_section_gets_only_the_missing_headings(self):
        brief = self.sb.root / "BRIEF.md"
        own = ("# Brief\n\n```\n## Report\n```\n\n## report:\n\nReply with a summary.\n\n"
               "### Findings\n\nList them.\n")
        rest = "## Notes\n\nKeep it short.\n"
        brief.write_text(f"{own}\n{rest}")
        self.assertEqual(self.add_to(brief), "True")
        written = brief.read_text()
        self.assertTrue(written.startswith(own), written)
        self.assertTrue(written.endswith(f"\n\n{rest}"), written)
        added = written[len(own):-len(rest)]
        self.assertIn("`REPORT.md`", added)
        self.assertIn("- `## Questions for the user`: each question", added)
        self.assertIn("- `## Issues filed`: each issue", added)
        self.assertNotIn("- `## Findings`", added)
        self.assertNotIn("## Report", added)
        self.assertNotIn("made outside the worktree", added)
        self.assertEqual(self.add_to(brief), "False")
        self.assertEqual(brief.read_text(), written)

        brief.write_text("# Brief\n\n## Report\n\n~~~text\n## Notes")
        self.add_to(brief)
        self.assertIn("## Notes\n~~~\n\nIn `REPORT.md`", brief.read_text())

        brief.write_bytes(b"## Report\r\n\r\nx\x0cy\r\n## Notes\r\n")
        self.add_to(brief)
        crlf = brief.read_bytes()
        self.assertTrue(crlf.startswith(b"## Report\r\n\r\nx\x0cy\r\n\r\nIn `REPORT.md`"), crlf)
        self.assertTrue(crlf.endswith(b"\r\n\r\n## Notes\r\n"), crlf)
        self.assertEqual(crlf.count(b"\n"), crlf.count(b"\r\n"), crlf)

    def test_the_shell_commands_line_goes_before_the_report_heading_once(self):
        line = brief_additions.SHELL_COMMANDS_LINE
        with_report = self.sb.root / "with-report.md"
        with_report.write_text("# Brief\n\n## Goal\n\nShip it.\n\n## Report\n\nWrite REPORT.md.\n")
        self.assertTrue(brief_additions.add_shell_commands_line(str(with_report)))
        self.assertFalse(brief_additions.add_shell_commands_line(str(with_report)))
        self.assertEqual(with_report.read_text(),
                         f"# Brief\n\n## Goal\n\nShip it.\n\n{line}\n\n## Report\n\nWrite REPORT.md.\n")
        open_fence = self.sb.root / "open-fence.md"
        open_fence.write_text("# Brief\n\n```sh\nmake check")
        self.assertTrue(brief_additions.add_shell_commands_line(str(open_fence)))
        self.assertEqual(open_fence.read_text(), f"# Brief\n\n```sh\nmake check\n```\n\n{line}\n")

    def test_a_heading_indented_up_to_three_spaces_counts_unless_a_list_entry_holds_it(self):
        brief = self.sb.root / "BRIEF.md"
        own = "# Brief\n\n   ## Report\n\n- Item.\n\n  ## Held by the item\n"
        rest = " ## Notes\n\nKeep it short.\n"
        brief.write_text(f"{own}\n{rest}")
        self.assertEqual(self.add_to(brief), "True")
        written = brief.read_text()
        self.assertTrue(written.startswith(f"{own}\nIn `REPORT.md`"), written)
        self.assertTrue(written.endswith(f"\n\n{rest}"), written)

        report = self.sb.root / "REPORT.md"
        report.write_text("  ## Findings\n\n- one\n\n  ## Detail\n\n- two\n ## Other\n- not a finding\n")
        self.assertEqual(watch_agents.report_entries(str(report))["findings"], ["one", "two"])

    def test_lines_in_an_html_comment_block_are_skipped(self):
        brief = self.sb.root / "BRIEF.md"
        commented = "<!--\n## Report\n## Findings\n-->\n<!-- `## Issues filed` -->\n"
        brief.write_text(f"# Brief\n\n{commented}")
        self.assertEqual(self.add_to(brief), "True")
        appended = brief.read_text()
        self.assertIn("\n## Report\n", appended.split(commented)[1])
        for heading in ("## Questions for the user", "## Issues filed", "## Findings"):
            self.assertIn(f"- `{heading}`", appended)

        brief.write_text("## Report\n\n<!--\n## Notes")
        self.assertEqual(self.add_to(brief), "True")
        self.assertIn("## Notes\n-->\n\nIn `REPORT.md`", brief.read_text())
        self.assertEqual(self.add_to(brief), "False")


if __name__ == "__main__":
    unittest.main()
