#!/usr/bin/env python3
"""
Start a delegate in its own Herdr app tab, listed under its coordinator.

  delegate_start.py <name> --task "<task>" --cwd <worktree> --brief <path> --model sonnet|opus|fable [--effort <effort>]
  delegate_start.py <name> --task "<task>" --cwd <worktree> --brief <path> --agent codex [--model <Codex model>]
  delegate_start.py <name> --task "<task>" --cwd <worktree> --resume <session id> [--model sonnet|opus|fable] [--effort <effort>]

Run it from the coordinator's terminal, after the worktree and the brief
exist. It runs the cap check, then starts Claude Code, or Codex with
--agent codex, in a new herdr-core terminal whose first message is
"Read <brief> and do what it says."

A new delegate's brief needs a "## Points" heading that holds one to three
list entries, or the line "Not visible to the user: <reason>". Without them
the script refuses before the cap check, changes nothing and prints what to
add. brief.md says how to write a point.

When the brief lacks any of the report headings "## Questions for the user",
"## Issues filed" and "## Findings", it first adds to the brief file. A brief
with its own "Report" heading gets only brief.md's list of the missing
headings and its lead sentence, at the end of that section. Any other brief
gets brief.md's Report section appended, with your terminal's address in it and without
the entries for headings the brief already has. A brief with points whose
Report section does not ask about them also gets the request to say whether
each is met, not met or not tried. A code block or HTML comment
the brief leaves open is closed before anything is added after it. For a
Claude Code delegate it also adds, once, a line on the shell commands Claude
Code's permission check stops at, before the brief's Report heading or at its
end.

A new delegate's --cwd may not be inside a repo's main checkout, the working
tree a repo was cloned into: create a linked worktree for it. A domain that
works in a shared main checkout on purpose, such as a dotfiles repo, passes
--in-main-checkout. A linked worktree and a folder outside Git need neither.

A Codex delegate runs `codex --no-daemon`, with `-m <model>` when --model is
given and Codex's own default model otherwise. It takes no --effort, does not
get the config's delegate_claude_args, and cannot be resumed with --resume.
Codex cannot be given a session id, so its terminal carries a fleet-made one
as fleet.session, and fleet.agent=codex.

When a new delegate's agent stops on a screen that waits for the user before
it starts, nothing is typed: the script prints the tab and the screen and exits 3. The
user answers it in that tab. For Claude Code that is its folder trust screen,
"Trust this folder?" or "Trust this repository?". For Codex it is "Trust this
folder?", "Hooks need review" or "Update available!". A running agent may print
these screens' text, so a screen that shows a running session is past startup.
For Claude Code that is a prompt box or a reply. For Codex it is a line that
starts with "• ", or with "› " or "» " and no option number.
A --resume start reads no screen: the session redraws its earlier transcript,
which can quote these screens, and its folder was trusted when it first started.

--parked starts work from the notes' Later section: it takes up the domain's
open parked offer (parked_offers.py) and is refused without one.

With --resume it starts that existing session again and sends nothing: use it
for a delegate whose terminal is gone, with the session id from its backlog
handle. A delegate ended with delegate_end.py comes back with
`delegate_end.py --resume <name>`. The terminal is this coordinator's child,
so the app lists the delegate under it, and it keeps running when the
coordinator's session ends. The Coordinator layout's sidebar names its tab
"<domain> [<task>]", and its
terminal carries fleet.domain=<domain>, which is how delegate_cap.py,
fleet_status.py and fleet_watch.py find it. It also carries
fleet.brief=<the brief's absolute path>, so fleet_watch.py and
delegate_end.py read the REPORT.md beside the brief. --resume sets it again
from the ended record, when there is one.

<name> is the terminal's name: 1 to 32 of a-z, 0-9, - and _. Use it with
`hc send`, `hc read`, `hc get` and the other scripts.

It prints the delegate's handle. Write that line in the task's item in
your notes' Open section.

Exit status: 0 started, 1 refused by the cap check, 2 the start could not run,
3 started, but the agent waits on a screen the user must answer.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assignments  # noqa: E402
import brief_points  # noqa: E402
import config  # noqa: E402
import fleet  # noqa: E402
import live_without_status  # noqa: E402
import parked_offers  # noqa: E402
from brief_additions import add_points_request, add_report_section, add_shell_commands_line  # noqa: E402
from fleet import CheckError  # noqa: E402
from restart_screen import REPLY_MARK, TRUST_SCREEN_MARKERS, prompt_box_content  # noqa: E402
from restore_transcript import ensure_transcript  # noqa: E402

CLAUDE_CODE_EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultracode")
CLAUDE_CODE_MODELS = ("sonnet", "opus", "fable")
WAITS_ON_THE_USER = 3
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


def main_checkout(cwd: str) -> bool:
    """cwd is in a repo's main working tree, not in a linked worktree."""
    git_dir = fleet.git(cwd, "rev-parse", "--path-format=absolute", "--git-dir")
    common_dir = fleet.git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    in_work_tree = fleet.git(cwd, "rev-parse", "--is-inside-work-tree") == "true"
    return in_work_tree and bool(git_dir) and git_dir == common_dir


def keep_scratch_out_of_git(cwd: str) -> bool:
    """Make Git ignore the .scratch folder that holds a delegate's brief and report. True when it changed.

    The rule goes in the repo's info/exclude, which is not committed.
    """
    if fleet.git(cwd, "rev-parse", "--git-dir") is None or fleet.git(cwd, "check-ignore", "-q", ".scratch/BRIEF.md") is not None:
        return False
    common = fleet.git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    exclude = Path(common) / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude.read_text() if exclude.is_file() else ""
    exclude.write_text(existing + ("" if existing.endswith("\n") or not existing else "\n") + ".scratch/\n")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", help="the delegate's terminal name")
    parser.add_argument("--task", required=True, help='a few words for the tab, as in "retry button"')
    parser.add_argument("--cwd", required=True, help="the delegate's worktree, or the domain's folder when it has no repo")
    parser.add_argument("--brief", help="path to the brief the delegate reads first")
    parser.add_argument("--agent", choices=[fleet.CLAUDE, fleet.CODEX], default=fleet.CLAUDE,
                        help="the coding agent to start: Claude Code (the default) or Codex")
    parser.add_argument("--model", help=f"Claude Code: {', '.join(CLAUDE_CODE_MODELS)}, for a new delegate or a resumed "
                                        "one that finished no turn yet. Codex: any model Codex takes; without it, "
                                        "Codex's default")
    parser.add_argument("--effort", choices=CLAUDE_CODE_EFFORTS,
                        help="Claude Code's effort level, or ultracode, which only the user may ask for; "
                             "pass again with --resume when set at start")
    parser.add_argument("--resume", metavar="SESSION", help="start this existing session again instead of a new one")
    parser.add_argument("--in-main-checkout", action="store_true",
                        help="allow a --cwd inside a repo's main checkout, for a domain that works there on purpose")
    parser.add_argument("--parked", action="store_true", help="this is parked work, started under a parked offer")
    args = parser.parse_args()
    if not fleet.TERMINAL_NAME.fullmatch(args.name):
        parser.error(f"{args.name!r} is not a terminal name: 1 to 32 of a-z, 0-9, - and _")
    starts_codex = args.agent == fleet.CODEX
    if args.resume and args.brief:
        parser.error("--resume takes an existing session, not --brief")
    if starts_codex and args.resume:
        parser.error("--resume starts a Claude Code session again; a Codex delegate is resumed with `codex resume` "
                     "in its folder")
    if starts_codex and args.effort:
        parser.error("--effort is for Claude Code; Codex takes its effort from its own settings")
    if not starts_codex and args.model and args.model not in CLAUDE_CODE_MODELS:
        parser.error(f"--model for Claude Code is one of {', '.join(CLAUDE_CODE_MODELS)}")
    if not args.resume and not (args.brief and (args.model or starts_codex)):
        parser.error("for a new delegate pass --brief with --model, or --brief with --agent codex; "
                     "for an existing one pass --resume <session id>")

    offer_taken = False
    try:
        herd = fleet.Fleet()
        domain = assignments.validate_safe_id(herd.own_domain(), "domain")
        coordinator = herd.coordinator_of(domain)
        cwd = os.path.realpath(os.path.expanduser(args.cwd))
        brief = os.path.realpath(os.path.expanduser(args.brief)) if args.brief else None
        if not os.path.isdir(cwd):
            raise CheckError(f"no folder at {cwd}")
        if brief and not os.path.isfile(brief):
            raise CheckError(f"no brief at {brief}")
        if not args.resume and not args.in_main_checkout and main_checkout(cwd):
            raise CheckError(
                f"{cwd} is inside a repo's main checkout. A delegate works in a linked worktree of its own: create "
                f"one with `git -C {cwd} worktree add <parent>/worktrees/<repo>/<name> -b <branch> <base>` and pass "
                "it as --cwd. A domain that works in this shared checkout on purpose passes --in-main-checkout")
        if brief:
            brief_points.check_brief(brief)
        if keep_scratch_out_of_git(cwd):
            print(f"Git did not ignore .scratch/ in {cwd}, so it was added to the repo's info/exclude")
        if fleet.find_agent(herd.agents, args.name):
            raise CheckError(f"a live agent is already named {args.name}")
        if args.resume and any(fleet.session_of(a) == args.resume for a in herd.agents):
            raise CheckError(f"session {args.resume} is already running")
        effective = config.effective_config(domain)
        if args.resume:
            ensure_transcript(args.resume, effective)
        if not coordinator.get("space"):
            raise CheckError(f"terminal {coordinator['address']} has no herdr.space label, so the new tab has no space to open in")

        cap_flags = ["--resuming", args.name] if args.resume else ["--starting", args.name]
        cap_flags += ["--parked"] if args.parked else []
        cap = subprocess.run([sys.executable, str(Path(__file__).with_name("delegate_cap.py")), *cap_flags],
                             capture_output=True, text=True)
        print(cap.stdout + cap.stderr, end="")
        if cap.returncode != 0:
            return cap.returncode
        offer_taken = args.parked

        if brief and add_report_section(brief, coordinator["address"]):
            print(f"The brief lacked report headings, so they were added from brief.md's Report section to {brief}")
        if brief and add_points_request(brief):
            print(f"Added the request to report on each point to {brief}")
        if brief and not starts_codex and add_shell_commands_line(brief):
            print(f"Added the line about shell commands and Claude Code's permission check to {brief}")

        tab_label = f"{domain} [{args.task}]"
        instr_path, _ = config.load_instructions(domain, cfg=effective)
        first_message = None if args.resume else (
            f"Read {brief} and do what it says."
            + (f" Also follow the user's instructions in {instr_path}." if instr_path else "")
        )
        session = args.resume or str(uuid.uuid4())
        ended_record = fleet.ended_record_path(session)
        existing_assignment = assignments.find_assignment(session=session) if args.resume else None
        if args.resume and ended_record.is_file():
            saved = json.loads(ended_record.read_text())
        else:
            saved = existing_assignment or {}
        chosen_model = args.model or saved.get("model")
        chosen_effort = args.effort or saved.get("effort")
        prior = fleet.last_response(session, dt.datetime.now(dt.timezone.utc)) if args.resume else None
        model_flags = ["--model", chosen_model] if chosen_model and (not args.resume or prior is None) else []
        effort_flags = ["--effort", chosen_effort] if chosen_effort else []
        how_it_starts = (["--resume", session, *model_flags, *effort_flags] if args.resume
                         else [*model_flags, *effort_flags, "--session-id", session, first_message])
        delegate_flags = [str(arg) for arg in effective["delegate_claude_args"]]
        if starts_codex:
            program = [fleet.CODEX, "--no-daemon", *(["-m", chosen_model] if chosen_model else []), first_message]
        else:
            program = [fleet.CLAUDE, *delegate_flags, "--name", tab_label, *how_it_starts]
        labels = {"fleet.domain": domain, "fleet.task": args.task, "fleet.parent": coordinator["address"],
                  "fleet.agent": args.agent}
        if starts_codex:
            labels["fleet.session"] = session
        parked = args.parked or bool(saved.get("parked"))
        if parked:
            labels["fleet.parked"] = "yes"
        brief_label = brief or saved.get("brief")
        if brief_label:
            labels["fleet.brief"] = brief_label
        if chosen_model:
            labels["fleet.model"] = chosen_model
        if chosen_effort:
            labels["fleet.effort"] = chosen_effort
        started, handle = fleet.start_delegate(
            args.name, cwd, tab_label, labels,
            config.with_delegate_env(program, env=effective["delegate_env"]), coordinator,
            waiting_screen=None if args.resume else lambda screen: waiting_screen(args.agent, screen),
        )
        address = started["address"]
        if not (started["running"] or live_without_status.process_alive(address)):
            raise CheckError(f"no agent showed in terminal {address} within {fleet.SECONDS_TO_WAIT_FOR_AGENT} "
                             f"seconds. It shows:\n{fleet.terminal_text(address)}\n"
                             f"Remove a finished terminal with `hc rm {address}` before trying again")
        offer_taken = False
        try:
            assignments.save_assignment({
                "name": args.name,
                "domain": domain,
                "session": session,
                "cwd": cwd,
                "runtime": "herdr",
                "program": args.agent,
                "task": args.task,
                "brief": brief_label,
                "parked": parked,
                "model": chosen_model,
                "effort": chosen_effort,
                "tab_label": tab_label,
                "handle": handle,
            })
        except (OSError, ValueError) as error:
            raise CheckError(
                f"started {args.name} in terminal {address} (session {session}), "
                f"but could not save assignment record: {error}"
            ) from error
        if ended_record.exists():
            ended_record.unlink()
    except (CheckError, OSError, KeyError, ValueError, subprocess.TimeoutExpired) as error:
        if offer_taken:
            parked_offers.give_back(domain)
        print(f"delegate_start: could not start: {type(error).__name__}: {error}", file=sys.stderr)
        return 2

    _, branch, commit, _ = fleet.repo_of(cwd, {})
    started_at = dt.datetime.now(dt.timezone.utc).strftime("%m-%d %H:%MZ")
    model_and_effort = " ".join(filter(None, [chosen_model, chosen_effort]))
    resume_tail = f"{model_and_effort + '; ' if model_and_effort else ''}resumed {started_at}"
    print(f"started {args.name} as terminal {address}, tab \"{tab_label}\". Handle:")
    print(f"  - {args.name} | {address} | \"{tab_label}\" | {cwd} | {branch or commit or 'no repo'} | {session} | "
          + (resume_tail if args.resume else f"{model_and_effort}; started {started_at}; brief {brief}"))
    if started["waiting_on"]:
        agent_name = fleet.AGENT_NAMES[args.agent]
        print(f"{args.name} waits on {agent_name}'s \"{started['waiting_on']}\" screen in tab \"{tab_label}\" "
              f"(terminal {address}). Nothing was typed: the user answers it there, and {agent_name} then reads the "
              "brief.")
        return WAITS_ON_THE_USER
    if not started["running"]:
        print(live_without_status.note(address, args.agent))
    if args.resume:
        print(f"Nothing was sent. Send it the work with:\n"
              f"  {fleet.SCRIPTS}/delegate_cap.py --to {args.name} --send \"<what arrived>\"")
    return 0


if __name__ == "__main__":
    sys.exit(main())
