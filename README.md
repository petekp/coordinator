# Coordinator
### A higher-level agentic workflow for Claude Code and Herdr

Coordinator turns one coding-agent session into a manager for a body of
work. You give it a domain, such as a repo or a product area, and send it
requests as they come up. It writes a brief for each task and starts a
separate agent session to do it, in its own Git worktree and its own tab.
It watches those sessions, relays their questions to you, checks their
work, and cleans up when a task lands. You talk to one session, and up to
three others work in parallel.

It is a set of four skills for [Claude Code](https://claude.com/claude-code),
with Python scripts that drive [Herdr](https://herdr.dev). Herdr runs each
agent in a terminal that stays alive and shows them all in one app.
`/coordinator` runs one domain, and `fleet-sweep` cleans up after it.
`/coordinator-setup` checks your computer and changes your settings.
`/meta-coordinator` supervises several coordinators from one session: it
reports on each domain and leaves the code to them. Start one by running
`/meta-coordinator <portfolio>` in Claude Code, where `<portfolio>` is a name
for the group (`meta` if you give none).

## How it works

- The coordinator is a Claude Code session you start with
  `/coordinator <domain or project>`. It owns one domain and keeps its state in
  two Markdown files, its **notes**. The notes file says what the domain
  covers, what you approved for good and what is in flight, and the
  coordinator reads it whole at every start. A second file holds parked
  ideas and finished work. Project decisions, plans and reports stay in the
  project's own documents, and the notes link them. The notes are what
  survive a restart.
- Delegates are the sessions it starts, one per task. Each gets a Git
  worktree, a brief that says how you will know the result is good and where
  to stop, and a tab in the Herdr app listed under the coordinator. A
  delegate writes a `REPORT.md` when it stops. The coordinator lists those
  points for you when the task starts, and tries the result against them
  before you see it.
- The watcher, `fleet_watch.py`, runs in the background and wakes the
  coordinator when a delegate finishes, asks something or gets stuck. It
  also wakes it when a pull request is merged, fails its checks or gets a
  review, and when an issue, or someone else's pull request, opens in one
  of the domain's repos and neither the notes nor the coordinator's
  inbox names it. Its line for a finished delegate counts the questions,
  filed issues and findings in the delegate's report.
- The cap check keeps at most three delegates working at once.
- Delegates with unfinished work are ended after `idle_hours` without a
  response, 24 by default, and resumed with the same session when something
  arrives for them. The watcher wakes the coordinator once when delegates
  pass that limit.
- fleet-sweep removes finished worktrees, branches,
  tabs and stray processes. It refuses anything that would lose work and
  asks you about it.

The coordinator decides small, reversible things on its own and says what
it chose. It asks you when the answer changes what gets built, costs time
or money, reaches other people, or is a matter of taste. Questions arrive in
batches of at most five, each with its options and a recommendation.

## Requirements

| Tool | Why |
|---|---|
| [herdr-core](https://herdr.dev) (`hc`) | runs every agent in a terminal that outlives the app |
| [Herdr app](https://herdr.dev) (`herdr-app`) | shows each delegate in its own tab |
| [Claude Code](https://claude.com/claude-code) | runs the coordinator and, unless you choose Codex for them, its delegates |
| Python 3.9 or newer | runs the scripts, which use only the standard library |
| git | worktrees and branches |
| [gh](https://cli.github.com), signed in | pull request status, for domains with a GitHub repo |

Optional:

- Codex, for delegates you choose to run on Codex.
- The [inbox](https://github.com/petekp/inbox) mod for Claude Code collects
  every question in one pane. The scripts read its summary of each running
  session when it is installed.
- [Vignette](https://github.com/petekp/vignette), a Mac screenshot app: agents
  show images, and you answer by drawing on them.
- The Coordinator layout for Herdr is in `herdr/`, described under
  [Herdr sidebar](#herdr-sidebar). Its sidebar names the tabs the scripts
  start. Without it, those tabs keep the app's default names.

Tested on macOS with herdr-core 0.1.21, the Herdr app 0.1.15 and Claude Code
2.1.325.

Install herdr-core with:

```sh
curl -fsSL https://releases.herdr.dev/core/install.sh | sh
```

and download the Herdr app from [herdr.dev](https://herdr.dev).

## Install

To have an agent do it, paste this into Claude Code:

```
Set up the coordinator workflow by following https://raw.githubusercontent.com/petekp/coordinator/main/SETUP.md
```

It installs Herdr, these skills and the Inbox plugin, and offers the
[Herdr sidebar](#herdr-sidebar), asking before each step. To install by hand:

```sh
git clone https://github.com/petekp/coordinator.git ~/src/coordinator
~/src/coordinator/install.sh
```

`install.sh` links the skills into `~/.claude/skills`, where Claude Code
finds them, and `~/.agents/skills`. It then checks
for the tools above. Keep the clone where it is: the links point into it.
To update, run `git pull` in the clone. At its first wake-up each day, the
fleet watcher checks whether the clone is behind its upstream, and the
coordinator tells you when it is. It never pulls by itself. To uninstall, run
`~/src/coordinator/install.sh --remove`, then delete the clone.

## Coordinator-first layout for Herdr, with the Inbox mod

![The Coordinator layout](herdr/preview.png)

The `herdr/` folder holds an optional Herdr layout made for this workflow.
Its sidebar lists pinned coordinators first, in the order you drag them,
with each coordinator's delegates under it. The tab bar hides while a
coordinator's tab shows. Each agent gets a colored tile, and the inbox's
counts follow its name. The layout works without the coordinator or the
inbox, but the counts need the inbox.

It is listed in Herdr's layout gallery at
[herdr.dev/layouts/petekp/coordinator--herdr](https://herdr.dev/layouts/petekp/coordinator--herdr).
The agent that follows SETUP.md offers the layout. To add it yourself, paste
this into an agent running inside the Herdr app:

```
Add the Herdr layout at https://github.com/petekp/coordinator/tree/main/herdr
```

The agent reads [herdr/RECIPE.md](herdr/RECIPE.md) and the layout's files,
then tells you what the mods run. It asks before it changes your keys or
your window. It also offers the inbox plugin, whose Herdr panel is the one on
the right of the picture.

Once a day the sidebar's top row checks GitHub for a newer version of the
layout, and shows a dot when one exists. Clicking the dot gives you a
line to paste to your agent, which updates the files you haven't edited and
asks about the rest. The agent asks at install whether to keep the check.

### Go back to where you were

The two arrows at the left of the sidebar's top row work like a browser's. Back
shows the tab and pane you were in before, in any space, and Forward returns.
They skip tabs that have closed and places you passed through in under a second.
An arrow with nowhere to go is dim. The history starts empty each time the app
starts, and after an update to the `coordinator-topbar` mod.

A mouse's back and forward buttons do the same anywhere in the window. The
arrows hide when the sidebar is narrow or folded to its rail. To use keys,
which work then too, bind `coordinator-topbar.back` and
`coordinator-topbar.forward` in `keys.json`. The arrows, mouse buttons and keys
all need the sidebar shown or folded to its rail: while `layout.toggle` hides
it, they do nothing and no places are recorded.

### Point an agent at another session

In the projects list, right-click a session and choose "Copy session reference".
Tell another agent what you want, such as "coordinate with", and paste. The
pasted line names the session, its project and its folder, and says how to
message it with `hc send`, read its screen with `hc read` and get an answer.
Paste it into an agent on the computer you copied it on: the address works only
there. The agent can run outside Herdr, as Antigravity does. It can't be
messaged back, so it reads the answer from the session's screen.

### Icons for new projects

The New project menu can draw an icon for the project. The first of these
that works draws it: Nano Banana through `agy`, Codex's image tool, or an SVG
that Claude Code, Codex or `agy` writes. This needs macOS.

The menu says which companies get the project's name, README and logo. Codex
gets no README. Uncheck "Draw an icon" to send nothing. To change an icon,
right-click the project and choose "Icon…".

To send nothing for the projects in some folders, list those folders in
`~/.config/herdr-app/project-icons/private-folders.json`. Their projects
show their letter until you choose "Icon…". So does a project whose folder
cannot be found.

```json
["~/Work"]
```

### Show your machines under the projects list

The `coordinator-agents` mod can also draw the sidebar as a list of
projects, as `herdr/layouts/projects.json` does. That list can end with one
row per machine. A row shows the icon of each kind of slot in use, with how
many are taken, after any warning. A click opens the machine's details.

The mod reads the rows from `~/.local/state/machine-glance/snapshot.json`,
which a program of yours writes about once a minute. Without the file there
are no rows. Write a new file and rename it into place, so that the mod never
reads half of it.

```json
{
  "version": 1,
  "written_at": "2026-03-04T15:41:07-08:00",
  "machines": [{
    "id": "studio", "name": "Studio", "reach": "ok",
    "read_at": "2026-03-04T15:41:02-08:00",
    "busy": true, "cores": 16, "cpu_percent": 42,
    "memory_pressure": "normal",
    "disk_available_gb": 85, "disk_total_gb": 995,
    "power": { "source": "battery", "percent": 78, "charging": false },
    "problems": [{ "kind": "battery", "text": "On battery, 78%" }],
    "slots": [{ "kind": "vm", "total": 2, "free": 1,
      "holders": [{ "terminal": "studio/t1a2", "label": "Test run",
        "folder": "/Users/ana/Code/bakery" }] }],
    "top": [{ "terminal": "studio/t1a2", "cores": 1.9, "memory_gb": 8.1 },
      { "name": "Browser", "cores": 0.6, "memory_gb": 7.6 }]
  }]
}
```

- `reach` is `ok`, `no_answer` or `away`. `memory_pressure` is `normal`,
  `warning` or `critical`. A slot's `kind` is `vm`, `chrome`, `gpu` or
  `xcodebuild`.
- A row counts headless Chrome, virtual machines, graphics tests and Xcode
  builds, in that order. The number turns yellow when none is left.
- Before those, a row shows its warnings: a `busy` machine's processor, then
  the first of `problems`. A problem's `kind` is `battery`, `disk`,
  `memory_pressure` or a word of your own. The first three show as an icon
  with its value in yellow or red. A word of your own shows the problem's
  `text`. With nothing else to show, a row says "Room".
- A narrow row drops slot counts from the end. Its tooltip says everything in
  words.
- A slot holder's `folder`, which is optional, is the full path its job runs in
  on its own machine. It gives the project of a holder that has no terminal
  here: the project whose folder holds that path, or for a path in
  `<parent>/worktrees/<repo>/`, the project at `<parent>/<repo>`.
- `disk_total_gb` is optional. It fills the disk's ring, which stays empty
  without it.
- Write `null` for a value that could not be read. The details then say "Not
  read" for the processor, memory, disk or power.
- A machine needs its `id` and `name`, a problem its `text`, and a slot its
  `kind`. The mod ignores a file that breaks this format and keeps the last
  reading.
- Once `written_at` is over 5 minutes old, every row says how old it is.

The details name a terminal or a folder by its project. If your snapshot and Herdr name a
machine differently, add `~/.config/herdr-app/machine-glance.json`. It gives
Herdr's name for each `id`, and `""` for the computer itself, as in
`{ "studio": "", "laptop": "travel" }`.

## Configure

Every setting has a default, so you can skip this at first. To customize
settings interactively, run `/coordinator-setup` in Claude Code or inspect and
update settings from a terminal with `scripts/config_ctl.py` (`--detect`,
`--show`, `--set`, `--check`). By hand, copy `config.example.json` to
`~/.config/coordinator/config.json`, delete the keys you don't need, and edit
the rest; `~/.config/coordinator/instructions.md` holds optional plain-English
rules loaded at start and passed to new delegates. `COORDINATOR_CONFIG` can name
another config file. Supports `profiles` and per-domain overrides (`domains`).

| Key | What it sets | Default |
|---|---|---|
| `notes_dir` | the folder for each domain's notes, `<domain>-notes.md` and `<domain>-later.md`; briefs for domains without a repo go in its `briefs/`. `backlog_dir` is its older name | `~/.config/coordinator/backlogs` |
| `state_dir` | ended delegates, the cap check's log, the global slot order, the watcher's state and the snapshot of live terminals that fleet scripts share | `~/.local/state/coordinator` |
| `new_prs` | `all` or `none`. With `none`, the fleet watcher prints no line for pull requests that other accounts open and does not ask GitHub for them; `issue` lines are unchanged. Often set under `domains.<domain>` | `all` |
| `parked_offer_domains` | domains whose coordinator is offered its `wakes: slot` items when at least two global slots have been free for 5 minutes and no coordinator waits | none |
| `parked_starts_per_day` | most parked delegates that start in one calendar day, across all domains. A domain is offered no more while one runs | 3 |
| `keep_running` | domains whose delegates are never ended for being quiet | none |
| `delegate_claude_args` | extra Claude Code arguments for every delegate, such as `["--autocompact", "300000"]` | none |
| `delegate_env` | environment variables set for every delegate | `{}` |
| `restore_transcript_command` | a command that puts a Claude Code session's transcript back where Claude Code keeps it, `~/.claude/projects` by default, for when a tool of yours archives old ones. It runs with the session id as its last argument when a delegate being resumed has no transcript there, such as `["~/bin/unpack-session", "--id"]` | none |
| `notes_limit_kb` | most kilobytes the coordinator reads at each start: the whole notes file, or everything outside Done in an older notes file that still holds Later and Done. At 20, `fleet_status.py --resume` usually prints the notes and the fleet's status in under 30,000 characters, the size at which a tool result can lose its middle, and warns when it does not. Leave it unset to give each shape its own default; a value you set applies to both. `backlog_limit_kb` is its older name | 20, or 40 for a file in one piece |
| `done_limit_kb` | most kilobytes of the Done section. Leave it unset to give each shape its own default; a value you set applies to both | 100, or 20 for a file in one piece |
| `trim_by_delegate_over_kb` | above this many kilobytes read at each start, about 37,000 tokens at 150, the coordinator has a delegate trim the notes instead of reading them whole | 150 |
| `user_names` | regular expressions for your name, so `backlog_check.py` also finds your words quoted after it, as in `Sam said "..."` | none |
| `open_ask_patterns` | regular expressions, matched ignoring case, for other ways your notes mark an open ask | none |
| `check_for_updates` | whether the fleet watcher checks, at its first wake-up each day, that the clone is up to date with its upstream | `true` |
| `fast_forward_main_checkouts` | whether the fleet sweep's report fetches each main checkout's remote and fast-forwards the checkout when it is on the default branch, has no tracked changes and has no local commits. It never stashes, resets or switches branches | `false` |
| `improvements_owner` | the domain whose coordinator brings the user each repeated problem with the coordinator skills, from `coordinator-improvements.md` in `notes_dir`. Unset, the session that adds an item's second sighting brings it, and the fleet sweep's report names the items still waiting | none |

Put `notes_dir` inside a Git repo if you want the coordinator to commit
each change to the notes.

## First run

1. Open the Herdr app and a terminal tab in it.
2. Start Claude Code in the repo you want coordinated, and run
   `/coordinator <domain>`, for example `/coordinator web-app`.
3. The coordinator asks what the domain covers, creates its notes, and
   reports what it found.
4. Send it a request. For anything bigger than a few files it starts a
   delegate in a new tab and tells you the tab's name.

Ask "where are we" at any time for a status table of delegates, pull
requests and open questions.

To start a coordinator for another domain in its own tab:

```sh
~/.claude/skills/coordinator/scripts/coordinator_restart.py start <domain> --cwd <repo> --space <space id>
```

The space id is the `herdr.space` label that `hc get <terminal>` shows for any terminal in that space.

## Scripts

Each script's `--help` covers it in full.

| Script | What it does |
|---|---|
| `delegate_start.py` | starts a delegate, or resumes one whose terminal is gone |
| `delegate_cap.py` | allows or refuses a new delegate, and sends a message to one when allowed |
| `slot_queue.py` | prints which domains hold the global slots and the line of coordinators waiting for one; `--order` sets which domains go first |
| `reply_skeleton.py` | for a meta-coordinator: prints the skeleton of its reply, with each child domain's state and what changed since the last reply |
| `reply_check.py` | flags a meta-coordinator reply whose domain line runs over three sentences, and a child's report up that lacks one of its three lines |
| `fleet_watch.py` | waits until something in the fleet needs the coordinator |
| `fleet_status.py` | prints the fleet's state, grouped by who acts next; with `--resume`, also the notes to read again and whether the watcher runs; with `--after-compaction`, only the watcher, the questions and tasks waiting on the user and the live delegates, for a SessionStart hook |
| `backlog_check.py` | prints the size of a domain's notes and the local paths in them that no longer exist, lists what a trim dropped that it must put back, and cuts Done |
| `delegate_end.py` | ends a quiet delegate, and resumes it later |
| `coordinator_restart.py` | starts, restarts and stops coordinators |
| `config_ctl.py` | detects tools, validates `config.json`, previews and applies overrides safely |
| `link_check.py` | says for each link between Coordinator, Herdr, Inbox and Vignette whether it works, is not installed, is broken or is not known |
| `watcher_check.py` | run by a scheduler, tells each coordinator with work and no fleet watcher to arm one; SETUP.md has examples |
| `sweep.py` (fleet-sweep) | reports leftovers and removes the safe ones |

## Limits

- Delegates open as tabs in the Herdr app, so the app is required.
- Removing a worktree moves its ignored files, such as `.env` and
  `.scratch/`, into `<main checkout>/.scratch/parked/`. Nothing here
  deletes parked folders, so clear them out now and then.
- Delegates run in your Claude Code permission mode. In the default mode
  each one stops at permission prompts, and at the folder trust prompt in
  each new worktree, until you answer in its tab.
- Delegates start through your login shell when it is zsh, bash or another
  POSIX shell, so they get your PATH. With fish or another non-POSIX shell
  they start through `/bin/sh`, and need `hc`, `claude` and `python3` on
  its PATH.

## License

MIT
