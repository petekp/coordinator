"""Shared setup for tests that run delegate_start.py against a fake hc."""
from __future__ import annotations

import json
import subprocess
import unittest

from tests.helpers import COORD_SCRIPTS, POINTS, Sandbox, make_terminal

LISTED_COORDINATOR = {"address": "t1", "agent": "claude-code", "status": "done"}


def git(*args: str) -> None:
    subprocess.run(["git", *args], check=True, capture_output=True)


class StartCase(unittest.TestCase):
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
              name: str = "d1", env_extra: dict | None = None):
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
                                  "--brief", str(self.brief), *flags,
                                  env_extra={"HC_TERMINAL_ID": "t1", **(env_extra or {})})

    def start_claude(self, cwd, *flags: str):
        return self.start(cwd, "--model", "sonnet", *flags,
                          listed_delegate={"address": "t2", "agent": "claude-code", "status": "working"},
                          delegate=make_terminal("t2", "d1", "demo", "working"))

    def hc_run_line(self) -> str:
        return next(line for line in self.calls.read_text().splitlines() if line.startswith("run "))
