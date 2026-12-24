"""
What git says about a worktree and its branch, and whether sweep.py must keep them.
report and remove share these, so they give the same answer.
"""
from prs import is_ancestor, run

PROTECTED_BRANCHES = {"main", "master", "next", "develop"}


def git(repo, *args):
    return run("git", "-C", repo, *args)


def default_bases(repo, extra):
    head = git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    local_default = next((b for b in ("main", "master") if git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{b}")), None)
    bases = [head.strip()] if head else [local_default] if local_default else []
    return bases + [b for b in extra if git(repo, "rev-parse", "--verify", "-q", b)]


def worktrees(repo):
    """(path, branch, lock) for each worktree. `lock` is None, or the reason given to `git worktree lock`."""
    out = git(repo, "worktree", "list", "--porcelain") or ""
    for block in out.strip().split("\n\n"):
        fields = dict(
            line.split(" ", 1) if " " in line else (line, "")
            for line in block.splitlines()
        )
        yield fields.get("worktree", ""), fields.get("branch", "").removeprefix("refs/heads/"), fields.get("locked")


def unsaved_commits(worktree, bases, landed=()):
    out = git(worktree, "log", "--oneline", "HEAD", "--not", "--remotes", *bases, *landed)
    return None if out is None else len(out.splitlines())


def dirty_files(worktree):
    out = git(worktree, "status", "--porcelain")
    return None if out is None else out.splitlines()


def never_committed(repo, branch):
    """Such a branch is an ancestor of its base, like a merged one. A missing
    reflog leaves it unknown, and it then counts as committed."""
    log = git(repo, "reflog", "show", "--format=%gs", f"refs/heads/{branch}")
    if not log:
        return False
    return not any(entry.startswith(("commit", "cherry-pick", "revert")) for entry in log.splitlines())


def branch_landed(repo, branch, bases, pr_state):
    if pr_state == "MERGED":
        return True
    return any(is_ancestor(repo, branch, base) for base in bases)


def why_it_stays(branch, bases, lock):
    """Why a worktree stays whatever its work's state, or None."""
    if lock is not None:
        return f"locked: {lock}" if lock else "locked"
    on_base = branch in PROTECTED_BRANCHES or any(b.split("/")[-1] == branch for b in bases)
    return "base branch" if on_base else None


def branch_finished(repo, branch, bases, pr_state):
    """(finished, landed). A branch whose PR closed without merging is finished and not landed."""
    not_started = not pr_state and never_committed(repo, branch)
    landed = not not_started and branch_landed(repo, branch, bases, pr_state)
    return landed or pr_state == "CLOSED", landed
