"""Wait until something in a coordinator's fleet needs attention, then exit.

  fleet_watch.py --domain DOMAIN [--agent NAME]... [--pr REPO#N]...
                 [--state FILE] [--owner TERMINAL]
  fleet_watch.py [--agent NAME]... [--pr REPO#N]... [--state FILE]
                 [--owner TERMINAL]

The state file defaults to <state_dir>/watch/<domain>.json, for --domain
or else the domain of the coordinator in this terminal.

Watches delegates and pull requests, prints one line per event, and exits.
With --domain it finds them on each poll: the domain's live delegates, as
fleet.py finds them, and the open pull requests from the signed-in GitHub
account that the domain's notes name, as fleet_status.py finds them. A
delegate or PR that joins while it runs is watched from then on, with no
line for joining. One that leaves the domain while it still runs, or a PR
that stays open after the backlog stops naming it, is dropped with no line.
A PR whose repo the domain no longer lists stays watched while the backlog
still names it, until it leaves the open state.
--agent and --pr name more to watch, or, without --domain, all of them.
An agent is named by its herdr-core terminal name or address, a PR by its
checkout's path or owner/name, and its number. The owner is
the terminal the watcher reports to: by default the one it runs in.
herdr-core is polled every 5 seconds and GitHub every 90. An urgent
event exits after a 15-second pause that gathers events that happen
together. Other events wait until 10 minutes after the last exit.

Urgent events:

  ask <agent> <count> · <text>   its inbox holds more questions and tasks for the user
  gone <agent>                   no live terminal runs it any more, in two
                                 readings at least 5 seconds apart
  unknown <agent>                its terminal has reported no status for 5 minutes
                                 with the Mac awake. A delegate that has not
                                 worked yet while its agent runs, as during its
                                 SessionStart hooks, is starting, and prints
                                 this after 15 minutes instead.
  settled <agent> idle|done      finished a turn. A compaction while idle is
                                 not a turn and prints nothing.
  settled <agent> blocked        stopped on a dialog or a question
  settled <agent> error          stopped on an error: read its terminal
                                 A settled line ends with · <n> findings in
                                 its inbox when that holds open findings.
  pr <repo>#<n> merged|closed    the PR left the open state
  pr <repo>#<n> checks failure   checks finished and failed
  pr <repo>#<n> merge conflict   the PR conflicts with its base, so its
                                 pull_request checks do not run
  pr <repo>#<n> review changes_requested
  pr <repo>#<n> not found        GitHub has no such PR: fix the --pr argument
  main red <owner>/<repo> <sha> <workflow> · <failed jobs> · <run url>
                                 with --domain: a workflow's newest finished
                                 run on the default branch of a repo the
                                 domain owns failed, timed out or did not
                                 start. Each run prints once.
  slot free · <n> of <limit> delegates working globally · your turn until <time>: …
                                 with --domain: a global slot is free and this
                                 coordinator is next in slot_queue.py's line.
                                 Run the queued step through delegate_cap.py
                                 before that time.

Other events:

  parked offer · <n> parked items ready, next: "<item>" (<place>) · …
                                 with --domain, for a domain in the config's
                                 parked_offer_domains: global slots have been
                                 free for 5 minutes, none of them reserved for
                                 parked work, the oldest `wakes: slot`
                                 item in Later next. Start it with
                                 delegate_start.py --parked before the time it
                                 names, or let it pass. parked_offers.py says
                                 when one is made.

  report <agent> <path> · <n> questions, <n> issues, <n> findings
                                 its REPORT.md changed and its turn ended.
                                 The counts are the list entries under the
                                 report's "Questions for the user", "Issues
                                 filed" and "Findings" headings it has. Then
                                 · <n> findings in its inbox, as for settled,
                                 and · <what still runs> when a task it
                                 started still runs.
  pr <repo>#<n> checks success   checks finished and passed, at least one of
                                 them on the PR's own code: pull_request_target
                                 runs alone do not count
  pr <repo>#<n> review <state>   review decision changed, and read again on the next
                                 poll; a value seen on one poll alone prints nothing
  pr <repo>#<n> comments <n>     new reviews or comments from other accounts
  main green <owner>/<repo> <workflow> · <sha>
                                 with --domain: a workflow that printed
                                 main red passed again on the default branch.
                                 A cancelled or skipped run changes neither.
  quiet <n> delegates without a response for <idle_hours> hours or more: <name> (<how long>, …), …
                                 with --domain: delegates neither working nor
                                 stopped on a dialog that passed the config's
                                 idle_hours, 24 by default. One line names all
                                 of them, with the jobs each still runs and
                                 what its inbox or report holds to relay, then
                                 each machine whose jobs could not be seen.
                                 It prints once until the delegate responds
                                 and goes quiet again, and once more when its
                                 last job ends or the machine connects. A
                                 resumed delegate counts from when it was
                                 resumed. The settings are read again at each
                                 check, every 3 minutes. Not printed for a
                                 domain in keep_running.
  due <date> · <text>            with --domain: a list entry in the notes'
                                 Open or Later section carries due: <date>,
                                 and that date has come. An entry starts with -, *, +
                                 or a number and . or ). One checked off with
                                 [x], or under one, is skipped, and a nested
                                 one is shown after its parent's first words.
                                 It prints once for the date and the entry's
                                 own first 60 characters.
  wake · <trigger> · <what happened> · parked: "<item>", … · …
                                 with --domain: a `wakes: closed` or
                                 `wakes: release` line in the notes' Later
                                 section happened. GitHub is asked every 5
                                 minutes, and about a repo with over 100
                                 releases or tags hourly. One check takes at
                                 most 20 seconds. It prints once for the trigger,
                                 however the item is edited or moved. More
                                 than 3 at once print one line that counts
                                 them. parked.py DOMAIN lists them.
  wake unchecked · <trigger> · GitHub lookups failed for <n> minutes · …
                                 with --domain: that trigger cannot be looked
                                 up, so it may have happened. It prints once.
  issue <number> · <title> · <url>
                                 with --domain: an open issue was created in
                                 a repo the domain owns, and neither the
                                 backlog nor the title of an open question or
                                 task in the coordinator's inbox names it.
                                 watch_issues.py says how. Each issue prints once.
  pr <owner>/<repo>#<n> opened by <login> · <title> · <url>
                                 with --domain: another GitHub account than
                                 the signed-in one opened a pull request in a
                                 repo the domain owns, and neither names it,
                                 as for issue. Each prints once. Not printed, and not
                                 asked of GitHub, when the domain sets new_prs to none.

Lines that end the watch without an event:

  blind hc|notes|<repo> · <reason>
                                 that source failed for 15 minutes with the Mac
                                 awake, or 60 for a GitHub 5xx, rate limit
                                 or gh timeout: arm again. A network loss is waited out
  owner gone                     the owner's terminal ran no agent in two polls
  parent gone                    the shell that started it exited: arm again
  stopped                        you or a newer watcher stopped this one

Lines that end the watch with exit status 2:

  no agent <name>                no live agent has that name: fix or drop the --agent argument
  no notes <domain> · <why>      --domain names no readable notes file with an Open section
  old state <file> · <what to do>
                                 --domain alone on a state file from a watcher
                                 older than --domain: arm once with --domain
                                 and the last watcher's --agent and --pr
  locked <pid>                   the watcher holding the state file's lock did not stop

Lines printed after the events, when the owner is a coordinator.
They never end the watch on their own:

  ended <agent> holds <repo>#<n> · resume: <command>
                                 an event above is for the PR of a delegate
                                 you ended with delegate_end.py. Run the
                                 command to give it the work.
  rule · <text>                  a standing rule and its command: delegates
                                 quiet for idle_hours (24 by default) that
                                 could be ended now, notes over a size
                                 limit or with a stray copy, and an update
                                 to these skills, checked at most daily. At
                                 most once in 7 days each: Later items with no
                                 trigger, `wakes:` lines and open code fences
                                 that cannot be read,
                                 and Later items to keep or drop, which are
                                 those untouched for 30 days by git blame or
                                 `kept:` date and those --resume hides with no
                                 trigger. Follow each.

A delegate ended with delegate_end.py prints no `gone` and no `no agent`.

`no fleet · <reason>` is printed once at the start when hc is not on PATH.
The watcher then watches only pull requests, issues, due dates and the
notes. With neither --domain nor --pr it has nothing to watch and exits
with status 2.

`alive` is printed every 10 minutes while nothing fires, so Claude Code
sees output and sends no quiet-task check-in. It needs nothing.

The state file keeps the last snapshot, held events, the last exit time,
which quiet delegates were announced, when the weekly lines about Later items
last printed and which triggers have printed, so a change made while the watch was not running fires once it is armed
again. The first run with a new state file records a snapshot and waits,
apart from `due` lines, which print once whenever their date has come.
A delegate that comes back after `gone` starts a new snapshot. It also
keeps what the watcher watched, and --domain starts from that list, so a
delegate or PR from a watcher armed with --agent and --pr keeps its events.
A delegate or PR named one way by --agent or --pr and another by --domain
(terminal address or name, checkout path or owner/name) shares one
snapshot, so switching between the forms neither loses nor repeats events.

A watcher holds a lock on <state>.lock while it runs. Starting one stops
the watcher holding that lock. Under Claude Code, a watcher started with a
trailing & cannot wake the session when it exits, so it refuses to start
and messages the owner instead.

While it runs, it labels its terminal fleet.waiting.<task ID>, as
waiting_label.py says.
"""
