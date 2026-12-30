"""Tests for which screens stop Claude Code or Codex before they start, and which session a terminal's agent runs."""
from __future__ import annotations

import unittest
from unittest import mock

from tests.helpers import add_script_paths, make_terminal
from tests.screens import CODEX_TRUST_SCREEN, CODEX_HOOKS_SCREEN, CODEX_UPDATE_SCREEN, CLAUDE_CODE_TRUST_SCREEN, CLAUDE_CODE_SAFETY_CHECK_SCREEN, CODEX_WORKING_SCREEN, CODEX_REPLIED_SCREEN

add_script_paths()
import fleet  # noqa: E402
import startup_screens  # noqa: E402
import terminal_agents  # noqa: E402


class TestWaitingScreens(unittest.TestCase):
    def test_the_codex_waiting_screens_are_named_and_a_working_screen_is_not(self):
        self.assertEqual(startup_screens.waiting_screen("codex", CODEX_TRUST_SCREEN), "Trust this folder?")
        self.assertEqual(startup_screens.waiting_screen("codex", CODEX_HOOKS_SCREEN), "Hooks need review")
        self.assertEqual(startup_screens.waiting_screen("codex", CODEX_UPDATE_SCREEN), "Update available!")
        self.assertEqual(startup_screens.waiting_screen("codex", CODEX_WORKING_SCREEN), "")

    def test_a_running_codex_showing_its_update_banner_or_hooks_warning_is_not_waiting(self):
        running = (CODEX_WORKING_SCREEN + "✨ Update available! 0.177.3 -> 0.178.0\n"
                   "⚠ 6 hooks need review before they can run.\n")
        self.assertEqual(startup_screens.waiting_screen("codex", running), "")

    def test_the_claude_code_trust_screen_is_named_and_a_running_session_quoting_its_option_is_not(self):
        for screen in (CLAUDE_CODE_TRUST_SCREEN, CLAUDE_CODE_SAFETY_CHECK_SCREEN):
            self.assertEqual(startup_screens.waiting_screen("claude", screen), "Trust this folder?")
        self.assertEqual(startup_screens.waiting_screen("claude", CODEX_TRUST_SCREEN), "")
        running = ("❯ Read /home/user/work/repo/.scratch/BRIEF.md and do what it says.\n"
                   '⏺ "Yes, I trust this folder and its repository" is added but ignored (see the debug log)\n'
                   "⏺ This session hasn't worked here before. Is this a directory you created or one you trust?\n")
        self.assertEqual(startup_screens.waiting_screen("claude", running), "")

    def test_a_running_codex_that_shows_a_startup_screens_text_is_not_waiting(self):
        command_output = ("• Ran cat .scratch/BRIEF.md\n"
                          "  └ Trust all and continue\n"
                          "    › 2. Trust all and continue\n")
        output_filling_the_screen = ("    Trust all and continue\n\n"
                                     "› Ask Codex to do anything\n")
        ultra_effort_prompt_box = output_filling_the_screen.replace("›", "»")
        for running in (CODEX_REPLIED_SCREEN, command_output, output_filling_the_screen, ultra_effort_prompt_box):
            self.assertEqual(startup_screens.waiting_screen("codex", running), "")

    def test_the_claude_code_trust_screens_text_does_not_count_in_a_running_session(self):
        reply = "⏺ Read(.scratch/BRIEF.md)\n  ⎿  Files here can run code without asking.\n"
        prompt_box = "  Files here can run code without asking.\n" + "─" * 40 + "\n❯ \n" + "─" * 40 + "\n"
        for running in (reply, prompt_box):
            self.assertEqual(startup_screens.waiting_screen("claude", running), "")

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
