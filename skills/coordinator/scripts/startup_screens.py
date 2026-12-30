"""
The screens that stop Claude Code or Codex before it starts and wait for the user, read from a terminal's text.
"""
from __future__ import annotations

import re

import fleet
from restart_screen import REPLY_MARK, TRUST_SCREEN_MARKERS, prompt_box_content

# Text that only Codex's blocking startup screens show, mapped to each screen's title. The titles themselves also
# appear in lines a running Codex shows, such as its update banner and its "hooks need review" warning.
CODEX_WAITING_SCREENS = {
    "Continue only if you trust these files": "Trust this folder?",
    "Trust all and continue": "Hooks need review",
    "Skip until next version": "Update available!",
    "Update now (runs": "Update available!",
}
CLAUDE_CODE_TRUST_SCREEN = "Trust this folder?"
CLAUDE_CODE_WAITING_SCREENS = {marker: CLAUDE_CODE_TRUST_SCREEN for marker in TRUST_SCREEN_MARKERS}
WAITING_SCREENS = {fleet.CLAUDE: CLAUDE_CODE_WAITING_SCREENS, fleet.CODEX: CODEX_WAITING_SCREENS}
# Codex starts a reply or command with "• ", a sent message with "› ", and its prompt box with "› ", or "» " at
# ultra effort. Its startup screens have no "• " or "» " line, and put "› " only before a numbered option.
CODEX_SESSION_LINE = re.compile(r"^(• |[›»] (?!\d+\. )\S)")


def collapsed(text: str) -> str:
    return " ".join(text.lower().split())


def shows_claude_code_session(screen: str) -> bool:
    """The screen holds a prompt box or a reply, which Claude Code shows only once it is past its startup screens."""
    return prompt_box_content(screen) is not None or any(line.startswith(REPLY_MARK) for line in screen.splitlines())


def shows_codex_session(screen: str) -> bool:
    """The screen holds a reply, a command, a prompt box or a sent message, which Codex shows only once it is past
    its startup screens."""
    return any(CODEX_SESSION_LINE.match(line) for line in screen.splitlines())


def waiting_screen(agent: str, screen: str) -> str:
    """The title of the screen that stops Claude Code or Codex before it starts and waits for the user, or ""."""
    past_startup = shows_codex_session(screen) if agent == fleet.CODEX else shows_claude_code_session(screen)
    shown = "" if past_startup else collapsed(screen)
    return next((title for text, title in WAITING_SCREENS[agent].items() if text.lower() in shown), "")
