"""Tests for which screens stop Claude Code or Codex before they start, and which session a terminal's agent runs."""
from __future__ import annotations

import unittest
from unittest import mock

from tests.helpers import add_script_paths, make_terminal
from tests.screens import CODEX_TRUST_SCREEN, CODEX_HOOKS_SCREEN, CODEX_UPDATE_SCREEN, CLAUDE_CODE_TRUST_SCREEN, CLAUDE_CODE_SAFETY_CHECK_SCREEN, CODEX_WORKING_SCREEN

add_script_paths()
import delegate_start  # noqa: E402
import fleet  # noqa: E402
import terminal_agents  # noqa: E402


class TestWaitingScreens(unittest.TestCase):
    def test_the_codex_waiting_screens_are_named_and_a_working_screen_is_not(self):
        self.assertEqual(delegate_start.waiting_screen("codex", CODEX_TRUST_SCREEN), "Trust this folder?")
        self.assertEqual(delegate_start.waiting_screen("codex", CODEX_HOOKS_SCREEN), "Hooks need review")
        self.assertEqual(delegate_start.waiting_screen("codex", CODEX_UPDATE_SCREEN), "Update available!")
        self.assertEqual(delegate_start.waiting_screen("codex", CODEX_WORKING_SCREEN), "")

    def test_a_running_codex_showing_its_update_banner_or_hooks_warning_is_not_waiting(self):
        running = (CODEX_WORKING_SCREEN + "✨ Update available! 0.177.3 -> 0.178.0\n"
                   "⚠ 6 hooks need review before they can run.\n")
        self.assertEqual(delegate_start.waiting_screen("codex", running), "")

    def test_the_claude_code_trust_screen_is_named_and_a_running_session_quoting_its_option_is_not(self):
        for screen in (CLAUDE_CODE_TRUST_SCREEN, CLAUDE_CODE_SAFETY_CHECK_SCREEN):
            self.assertEqual(delegate_start.waiting_screen("claude", screen), "Trust this folder?")
        self.assertEqual(delegate_start.waiting_screen("claude", CODEX_TRUST_SCREEN), "")
        running = ("❯ Read /home/user/work/repo/.scratch/BRIEF.md and do what it says.\n"
                   '⏺ "Yes, I trust this folder and its repository" is added but ignored (see the debug log)\n'
                   "⏺ This session hasn't worked here before. Is this a directory you created or one you trust?\n")
        self.assertEqual(delegate_start.waiting_screen("claude", running), "")

    def test_brief_lines_on_screen_are_not_a_waiting_screen_but_the_real_screen_still_is(self):
        brief = ('# Brief\n\nA brief that quotes a screen\'s text, such as "Trust all and continue", matches as a\n'
                 "waiting screen. So does a brief that quotes the trust question, Quick safety check: Is this a\n"
                 "project you created or one you trust?, at length.\n")
        printed_brief = ("• Ran cat .scratch/BRIEF.md\n"
                         "  └ A brief that quotes a screen's text, such as \"Trust all and continue\", matches as a…\n"
                         "    waiting screen. So does a brief that quotes the trust question, Quick safety check: Is this a\n"
                         "    project you created or one you trust?, at length.\n")
        self.assertNotEqual(delegate_start.waiting_screen("codex", printed_brief), "")
        self.assertEqual(delegate_start.waiting_screen("codex", printed_brief, [brief]), "")
        self.assertEqual(delegate_start.waiting_screen("codex", CODEX_HOOKS_SCREEN, [brief]), "Hooks need review")

    def test_a_brief_quoting_the_claude_code_trust_screen_neither_hides_it_nor_counts_once_printed(self):
        brief = "# Brief\n\nThe new screen reads:\nFiles here can run code without asking.\n"
        self.assertEqual(delegate_start.waiting_screen("claude", CLAUDE_CODE_TRUST_SCREEN, [brief]),
                         "Trust this folder?")
        reply = "⏺ Read(.scratch/BRIEF.md)\n  ⎿  Files here can run code without asking.\n"
        prompt_box = "  Files here can run code without asking.\n" + "─" * 40 + "\n❯ \n" + "─" * 40 + "\n"
        for running in (reply, prompt_box):
            self.assertEqual(delegate_start.waiting_screen("claude", running, [brief]), "")

    def test_a_running_claude_process_names_its_own_session_over_a_fleet_session_label(self):
        terminal = make_terminal("t2", "d1", "demo", "working")
        terminal["labels"]["fleet.session"] = "label-session"
        terminal["foreground"] = {"pid": 1001, "argv": ["claude", "--resume", "argv-session"]}
        with mock.patch.object(terminal_agents, "session_of_process", return_value="process-session"):
            self.assertEqual(fleet.as_agent(terminal)["session"], "process-session")
            terminal["foreground"] = {"pid": 1001, "argv": ["/opt/codex/bin/codex", "--no-daemon"]}
            self.assertEqual(fleet.as_agent(terminal)["session"], "label-session")
        with mock.patch.object(terminal_agents, "session_of_process", return_value=""):
            terminal["foreground"] = {"pid": 1001, "argv": ["claude", "--resume", "argv-session"]}
            self.assertEqual(fleet.as_agent(terminal)["session"], "label-session")

    def test_the_agent_in_the_foreground_decides_the_program_over_the_label(self):
        labelled_codex = make_terminal("t2", "d1", "demo", "working")
        labelled_codex["labels"]["fleet.agent"] = "codex"
        labelled_codex["foreground"] = {"pid": 1001, "argv": ["-zsh"]}
        self.assertEqual(fleet.program_of(labelled_codex), "codex")
        labelled_codex["foreground"] = {"pid": 1002, "argv": ["claude", "--resume", "s1"]}
        self.assertEqual(fleet.program_of(labelled_codex), "claude")


if __name__ == "__main__":
    unittest.main()
