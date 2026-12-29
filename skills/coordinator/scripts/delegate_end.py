#!/usr/bin/env python3
"""
End a delegate that has gone quiet, and resume it when something arrives.

  delegate_end.py --list-idle       your delegates quiet for idle_hours or more
  delegate_end.py <agent>           end one of your delegates
  delegate_end.py --resume <agent>  bring an ended delegate back

Run it from the coordinator's terminal. Ending stops the delegate's Claude
Code or Codex process and removes its herdr-core terminal, which closes its tab. Its
worktree, branch, item in the notes and transcript stay, and so do the questions,
tasks and findings in its inbox. fleet_status.py keeps listing it and them, as ended. The record in
<state_dir>/ended/, named by its session id, holds what resuming
needs, with the text its terminal showed.

A delegate whose turn ended while a background task it started still runs counts as
idle, and that task is one of its running jobs.

The open questions, tasks and findings are saved in that record too, because
Inbox drops a session's summary when the session ends.

idle_hours is a config key, 24 by default. How long a delegate has been quiet
comes from its Claude Code transcript. A Codex delegate has none these scripts
read, so for one that is settled it is the time herdr-core last saw its status
change. A resumed delegate has been quiet at most since its terminal started.

Ending refuses a delegate that is working, one stopped on a dialog, and one
that is not yours. It also refuses for each of these, and lists all that apply:

  quiet under idle_hours, or no model response found in its transcript
                           pass --now to end it anyway
  a job still runs         a live terminal it started, one that such a terminal
                           started, or a background task of its own. Wait for
                           it, or pass --end-jobs when it is a leftover, such
                           as a dev server
  a machine is not seen    jobs on a machine that `hc machine ls` does not
                           show as connected cannot be listed. Connect it, or
                           pass --allow-unseen
  items in its inbox       questions, tasks and open findings, those already
                           handed to the delegate too, or an inbox with no
                           summary that says all it holds
  findings in its report   list entries under "## Findings" in its REPORT.md,
                           the file the fleet watcher reads, or a REPORT.md
                           that cannot be read
  no way to tell which     it shares its folder with another delegate, has no
  report is its own        fleet.brief label and has no report under the
                           briefs folder
                           Relay each question, task and finding to the user
                           in your own inbox, leave a note for the owner of
                           one outside your domain, or close the ones already
                           settled, then pass --relayed

Right before it ends the terminal it checks again, and refuses whatever the
flags when the delegate started work or a job, or a machine dropped, since the
first check. A job started in the moment after that second check still ends with
the delegate, because hc has no way to end a terminal only when it has no jobs.

Resuming starts the same session in a new terminal and tab with the same
name and tab label, in the delegate's folder, with the delegate flags. It
runs the cap check first, since a resumed delegate counts toward your three.
Send the delegate its work afterwards. When its Claude Code transcript is no
longer where Claude Code keeps it, the config key restore_transcript_command is run
to put it back; without one, resuming refuses. A Codex delegate resumes with
`codex resume <its Codex session id>` when its terminal had the label
codex.session, which codex_session_hook.py sets. Without that label the
refusal says how to resume it with `codex resume` in its folder.

Exit status: 0 done, 1 refused, 2 the command could not run.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assignments  # noqa: E402
import config  # noqa: E402
import end_check  # noqa: E402
import fleet  # noqa: E402
from background_tasks import is_working  # noqa: E402
from delegate_resume import Refused, resume  # noqa: E402
from end_check import Blocks, Job, counted, idle_phrase  # noqa: E402
from fleet import CheckError, age  # noqa: E402

THIS_SCRIPT = f"{fleet.SCRIPTS}/delegate_end.py"


class Allowed(NamedTuple):
    """The blocks the coordinator chose to pass, one for each flag."""
    now: bool = False
    end_jobs: bool = False
    unseen: bool = False
    relayed: bool = False


def list_idle(herd: fleet.Fleet, domain: str, now: dt.datetime) -> int:
    effective = config.effective_config(domain)
    if domain in set(effective["keep_running"]):
        print(f"{domain} is in keep_running, so its delegates are not ended.")
        return 0
    span = idle_phrase(effective["idle_hours"])
    quiet = end_check.quiet_delegates(herd, domain, now)
    if not quiet:
        print(f"No delegate of yours has been quiet for {span}.")
        return 0
    print(f"Quiet for {span} or more: {len(quiet)} of your delegates. End each with:")
    for member, name, blocks in quiet:
        running = f"   still runs {'; '.join(blocks.running)}: --end-jobs ends a leftover" if blocks.running else ""
        relay = f"   {blocks.unrelayed_summary}: relay first, then add --relayed" if blocks.unrelayed else ""
        print(f"  {THIS_SCRIPT} {name}   # [{member['task']}] quiet {age(blocks.quiet_since, now)}{running}{relay}")
    for line in unseen_lines(quiet[0][2].unseen):
        print(line)
    print("Each keeps its worktree, branch and item in the notes. Resume one with --resume <agent> "
          "when a review, an answer or a check result arrives for it. A Codex one without a codex.session label is "
          "resumed with `codex resume` in its folder.")
    return 0


def unseen_lines(unseen: dict[str, str]) -> list[str]:
    return [f"jobs on {machine} cannot be seen ({why}); connect it, or pass --allow-unseen to end without checking it"
            for machine, why in unseen.items()]


def refusals(blocks: Blocks, agent: dict, name: str, settings: dict, now: dt.datetime, allowed: Allowed) -> list[str]:
    """Every block the flags do not pass, each with the flag that passes it."""
    lines = []
    if not blocks.quiet_long_enough and not allowed.now:
        if blocks.quiet_since is None:
            where = ("no settled status from its Codex session" if agent.get("program") == fleet.CODEX
                     else f"no model response found in {name}'s transcript")
            lines.append(f"{where}, so how long it has been quiet is unknown; pass --now to end it anyway")
        else:
            lines.append(f"{name} last responded or was resumed {age(blocks.quiet_since, now)} ago, under "
                         f"{idle_phrase(settings['idle_hours'])}; pass --now to end it anyway")
    if blocks.running and not allowed.end_jobs:
        lines += [f"{name} still runs:", *(f"  {job}" for job in blocks.running),
                  "Wait until it ends, or pass --end-jobs when it is a leftover, such as a dev server"]
    if not allowed.unseen:
        lines += unseen_lines(blocks.unseen)
    if blocks.unrelayed and not allowed.relayed:
        where = "in your own inbox" if settings["inbox"] != "off" else "in your reply and your notes"
        lines += [*blocks.unrelayed,
                  f"Relay each question, task and finding to the user {where}, leave a note for the owner of a "
                  "finding outside your domain, or close the ones already settled, then pass --relayed"]
    return lines


def refuse_mid_turn(agent: dict, name: str) -> None:
    if is_working(agent):
        raise Refused(f"{name} is working")
    if agent["status"] == "blocked":
        raise Refused(f"{name} is stopped on a dialog or a question, which is the user's to answer")


def refuse_what_changed(blocks: Blocks, agent: dict, name: str) -> None:
    """Read the delegate again and refuse anything the first check did not find, whatever the flags."""
    seen = end_check.look()
    terminal = fleet.terminal_or_none(agent["address"])
    if terminal is None:
        raise Refused(f"{name}'s terminal {agent['address']} is gone")
    current = fleet.overlay_assignments([fleet.as_agent(terminal)])[0]
    if fleet.session_of(current) != fleet.session_of(agent):
        raise Refused(f"terminal {agent['address']} no longer runs {name}'s session")
    refuse_mid_turn(current, name)
    known = {job.address for job in blocks.jobs}
    found = [str(job) for job in end_check.jobs_of(agent["address"], seen.terminals) if job.address not in known]
    found += [end_check.task_line(title) for task, title in current["running_tasks"].items()
              if task not in blocks.leftover_tasks]
    found += [f"jobs on {machine} cannot be seen ({why})" for machine, why in seen.unseen.items()
              if machine not in blocks.unseen]
    if found:
        listed = "\n".join(f"  {line}" for line in found)
        raise Refused(f"{name} was not ended, because this changed during the check:\n{listed}\nRun the command again")


def started_to_outlive(jobs: list[Job]) -> list[Job]:
    """The jobs that hc keeps running when the delegate's terminal ends, and the jobs those started."""
    kept: dict[str, Job] = {}
    for job in jobs:
        try:
            terminal = fleet.terminal_or_none(job.address) or {}
        except CheckError:
            terminal = {}
        if job.parent in kept or terminal.get("die_with_parent") is False:
            kept[job.address] = job
    return list(kept.values())


def end(herd: fleet.Fleet, domain: str, target: str, now: dt.datetime, allowed: Allowed) -> int:
    effective = config.effective_config(domain)
    if domain in set(effective["keep_running"]):
        raise Refused(f"the user chose to keep {domain}'s delegates running")
    member = next(
        (m for m in herd.members_of(domain) if target in (m["agent"].get("name"), m["agent"]["address"])), None
    )
    if member is None:
        raise Refused(f"{target} is not a live delegate of {domain}; only its own coordinator ends a delegate")
    agent, task = member["agent"], member["task"]
    name = agent.get("name") or fleet.session_of(agent)[:fleet.SHORT_SESSION_ID]
    refuse_mid_turn(agent, name)
    since = end_check.quiet_since(agent, now)
    blocks = end_check.blocks_on(herd, domain, agent, name, end_check.look(), since, now, effective)
    refused = refusals(blocks, agent, name, effective, now, allowed)
    if refused:
        raise Refused("\n".join(refused))

    fleet.check_runtime(agent.get("runtime"))
    slug, branch, _, _ = fleet.repo_of(agent["cwd"], herd.checkouts)
    session_id = fleet.session_of(agent)
    terminal_text = fleet.run(["hc", "read", "--lines", "80", agent["address"]])
    existing = (assignments.find_assignment(session=session_id) if session_id else None) or {}
    terminal_info = fleet.terminal_or_none(agent["address"]) or {}
    terminal_labels = terminal_info.get("labels") or {}
    tab_label = agent["tab_label"] or existing.get("tab_label") or f"{domain} [{task}]"
    record = dict(
        name=name, task=task, domain=domain, tab_label=tab_label, session=session_id,
        program=agent["program"], brief=existing.get("brief") or agent.get("brief"),
        model=existing.get("model") or agent.get("model") or terminal_labels.get("fleet.model"),
        effort=existing.get("effort") or agent.get("effort") or terminal_labels.get("fleet.effort"),
        parked=bool(existing.get("parked") or agent.get("parked")),
        cwd=agent["cwd"], repo=slug, branch=branch, ended_at=now.isoformat(),
        quiet_since=since.isoformat() if since else None, terminal_text=terminal_text,
        session_made_by_fleet=terminal_labels.get("fleet.session") == session_id,
        codex_session=terminal_labels.get("codex.session") if agent["program"] == fleet.CODEX else None,
        open_items=[dict(kind=found["kind"], title=found["title"], count=found["count"],
                         at=now.timestamp() * 1000 if found["kind"] == "ask" else found["at"])
                    for found in blocks.inbox_items],
    )
    if not record["session"]:
        raise CheckError(f"no session id found for {name}, so it could not be resumed. To end it anyway, run "
                         f"`hc kill {agent['address']}`, then `hc rm {agent['address']}`")
    path = fleet.ended_record_path(record["session"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=1))
    try:
        refuse_what_changed(blocks, agent, name)
    except BaseException:
        path.unlink()
        raise
    try:
        fleet.end_terminal(agent["address"])
    except CheckError as error:
        if any(fleet.session_of(a) == record["session"] for a in fleet.load_agents()):
            path.unlink()
            raise CheckError(f"{name} still runs, so it was not ended: {error}")
        print(f"{name}'s session ended, but its terminal record stayed: {error}")
    assignments.remove_assignment(record["session"], expected_address=agent["address"])
    kept = started_to_outlive(blocks.jobs)
    ended_jobs = [str(job) for job in blocks.jobs if job not in kept]
    stopped = (f" Its leftover tasks stopped with it ({'; '.join(blocks.leftover_tasks.values())})."
               if blocks.leftover_tasks else "")
    stopped += f" {counted(len(ended_jobs), 'job')} ended with it: {'; '.join(ended_jobs)}." if ended_jobs else ""
    stopped += (f" Still running, since it was started to outlive its parent: {'; '.join(map(str, kept))}. End one with "
                "`hc kill <address>`." if kept else "")
    if agent.get("program") != fleet.CODEX or record["codex_session"]:
        how_to_resume = f"\n  {THIS_SCRIPT} --resume {name}"
    elif record["session_made_by_fleet"]:
        how_to_resume = f" `codex resume` in {agent['cwd']}, picking its session from the list"
    else:
        how_to_resume = f" `codex resume {record['session']}` in {agent['cwd']}"
    print(f"ended {name}.{stopped} Its worktree, branch and item in the notes stay. Resume it with:{how_to_resume}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("agent", nargs="?", help="the delegate's name or terminal address")
    parser.add_argument("--list-idle", action="store_true", help="list your delegates quiet for the config's idle_hours (default 24) or more")
    parser.add_argument("--resume", action="store_true", help="resume the ended delegate")
    parser.add_argument("--relayed", action="store_true",
                        help="its inbox's questions, tasks and findings, and its report's findings, are relayed or settled")
    parser.add_argument("--now", action="store_true",
                        help="end it though it responded or was resumed within the last idle_hours")
    parser.add_argument("--end-jobs", action="store_true",
                        help="end it though a terminal or background task it started still runs, and end those with it")
    parser.add_argument("--allow-unseen", action="store_true",
                        help="end it though jobs on a machine that is not connected cannot be seen")
    args = parser.parse_args()
    if not args.list_idle and not args.agent:
        parser.error("name a delegate, or pass --list-idle")

    try:
        herd = fleet.Fleet()
        domain = herd.own_domain()
        now = dt.datetime.now(dt.timezone.utc)
        if args.list_idle:
            return list_idle(herd, domain, now)
        if args.resume:
            return resume(herd, domain, args.agent)
        return end(herd, domain, args.agent, now,
                   Allowed(now=args.now, end_jobs=args.end_jobs, unseen=args.allow_unseen, relayed=args.relayed))
    except Refused as refusal:
        print(f"REFUSED  {refusal}")
        return 1
    except (CheckError, OSError, KeyError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"delegate_end: could not run: {type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
