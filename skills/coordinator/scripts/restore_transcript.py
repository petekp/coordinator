"""Make sure a session's transcript is where Claude Code looks before the session is resumed."""

from __future__ import annotations

import os
import subprocess

from check_error import CheckError
from claude_transcripts import transcript_of

SECONDS_TO_RESTORE = 120


def ensure_transcript(session: str, restore_command: list[str]) -> None:
    """Run the restore_transcript_command setting when the transcript is missing. Raise CheckError if it stays missing."""
    if transcript_of(session):
        return
    missing = f"no transcript for session {session} in ~/.claude/projects"
    if not restore_command:
        raise CheckError(f"{missing}. If a tool of yours moved or compressed it, put it back and run this again. The "
                         "config key restore_transcript_command names a command that does so")
    command = [os.path.expanduser(restore_command[0]), *restore_command[1:], session]
    shown = " ".join(command)
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=SECONDS_TO_RESTORE)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CheckError(f"{missing}, and restore_transcript_command failed: {error}") from error
    if done.returncode != 0:
        raise CheckError(f"{missing}, and `{shown}` exited {done.returncode}: {(done.stderr or done.stdout).strip()}")
    if not transcript_of(session):
        raise CheckError(f"{missing}, also after `{shown}`")
    print(f"restored the transcript of session {session}")
