# Brief

The brief is the file a delegate reads first, and the contract you verify
its work against. Put it at `<worktree>/.scratch/BRIEF.md` for repo work,
or at `<notes_dir>/briefs/<agent>/BRIEF.md` when the domain has no repo.
`delegate_start.py` makes Git ignore `.scratch/`, adds any of the three
report headings the brief lacks (to the end of its own "Report" section, or
else by appending the Report section below), asks there for a report on each
point when the brief does not, adds once a line on the shell
commands Claude Code's permission check stops at (not for a Codex
delegate), and starts the delegate
with one line: "Read `<path>` and do what it says."

Fill every heading. Quote the user where they decided something, so the
delegate neither asks again nor widens it.

The Goal says what the task produces. The **points** say how the user will
know it is good, in one to three list entries. Each says what the user does
and what they then see, as in "Press Esc in the open menu. It closes, and the
text typed before is still in the field.", or what a reader understands after
one read. "Looks good" is not a point. Use the user's words where they exist,
and add what they did not mention, such as what is left on screen after
backing out. For work that runs unseen but that the user relies on, name
what they find afterwards, such as one backup for each night. Only when they
will find no difference, as after a refactor, put one line under the heading
instead: `Not visible to the user: <reason>`.
`delegate_start.py` refuses a brief that has neither.

A newer message from the user always replaces a point. Keep the old entry and
end it with "replaced by the user, <date>", so that it no longer counts toward
the three. Write the new point below it, unless the message only makes the old
one pointless.

```markdown
# Brief: <task in a few words>

You own <what>, on branch `<branch>` in this worktree. Your coordinator is
the session in terminal `<coordinator's address>`. The user reads your
terminal too.

Read first: <repo guides, the project's decision record, the plan or spec, by path>.

## Goal

<What this task produces, in one or two sentences.>

## Points

- <What the user does, and what they then see.>

## Decided

- <Decision for this task>. The user, <date>: "<their words>". For a decision
  the project's record already holds, link the record under "Read first".
- <Assumption made because asking would not change this brief.>
- <Choice the coordinator decided, and why.>

## Boundary

Change only <files, apps or areas>. Write only inside this worktree.
<Shared files you may touch, and how.> Anything else is a question for the
coordinator, not a change.

## Long runs

Start a run you expect to take more than about 10 minutes as its own terminal
with `hc run --bg --outlive-parent`, or in a named tmux session. Have it log
to a file, and poll the log. End that terminal yourself with `hc kill <t>`
when the run is done. Never start it as a Claude Code background shell, which
dies when Claude Code restarts.

## Stop points

Push to `<branch>` once <the checks that gate the push, each by command> pass.
<When tests run only in CI: name the local checks that run before the push,
and say the task is done only when CI passes.>
Stop and report before a force-push, merging, bumping a version, releasing,
sending a message to a person, and changing CI or infrastructure. Also stop
before a second round of measurement or evaluation, and after two failed
attempts at the same check.
<When the task runs models from a script: the call limit.>
<For a new look or a rewritten text: stop at the first visible version and
report it as an early look, so that the user sees it before it is polished.>
<Task-specific stop points, including a choice the user still has to make.>

## Report

Before your final report, stop the background shells, monitors and subagents
you started, unless the user needs one running, such as a server to review.

Whenever you stop, write `REPORT.md` beside this brief, with:

- status: done, waiting on the user's yes, or stopped on a question
- each point: met, not met or not tried, and how it was tried
- what changed: files and commits
- what you verified and how: the command, the log path, the exit status
- what waits on the user, and any answer they gave you directly
- made outside the worktree: everything you created that removing this
  worktree would not remove, each with how to remove it. That covers
  running processes with PID or port, tmux sessions, browser tabs, virtual
  machines, folders, simulators with their UDIDs and other worktrees. Write
  "nothing" when there is none. The coordinator removes these when your
  task lands.

Then add these three headings, each with one list entry per item, and no
entries when it has none:

- `## Questions for the user`: each question or task for the user, with its
  options and your recommendation.
- `## Issues filed`: each issue you filed, by link, and whether this task
  fixes it.
- `## Findings`: each problem you noticed and did not fix, each
  work-around, and each part you did not check.

The coordinator's watcher counts the entries under each heading, so give
each item its own entry. Put questions and tasks for the user here, not in
an inbox of your own. The coordinator asks the user in one place and relays
their answers.

Send your coordinator no message for progress or for a question. Write
`REPORT.md` and end your turn with the same in your reply, and the
coordinator's fleet watcher wakes it. Use
`hc send <coordinator's address> "<text>"` only when you are blocked on
something another session holds, such as a shared check or a virtual
machine.
```
