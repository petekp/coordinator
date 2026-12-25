# Start a delegate

`<scripts>` is this skill's `scripts/` folder. `delegate_start.py` runs the
cap check in [fleet.md](fleet.md) and sets the labels it describes.

1. Worktree, in the user's worktree folder. Without a convention of theirs,
   use `<parent>/worktrees/<repo>/<name>`, where `<parent>` is the folder
   that holds the repo; fleet-sweep looks there for leftover processes:
   `git -C <repo> worktree add <parent>/worktrees/<repo>/<name> -b <branch> <base>`.
   Then install the repo's dependencies in the worktree, the way the repo's
   own docs or lockfile say, so its checks run there: formatter and linter
   plugins resolve from the worktree's own folder, not the main checkout's.
   For a pnpm repo that is `pnpm install --frozen-lockfile --offline`,
   which hardlinks from the pnpm store and costs little disk.
   A domain with no repo skips this; the delegate's folder is the domain's.
   `delegate_start.py` refuses a `--cwd` inside a repo's main checkout, the
   working tree the repo was cloned into, and prints the worktree command. A
   domain that works in a shared main checkout on purpose, such as a dotfiles
   repo or a notes folder inside one, passes `--in-main-checkout`. A linked
   worktree and a folder outside Git need neither.
2. Brief: write it from brief.md into the worktree's `.scratch/BRIEF.md`.
   Without points, or the line that says why there are none,
   `delegate_start.py` refuses it before the cap check and prints what to add.
3. Start it:
   `<scripts>/delegate_start.py <name> --task "<task>" --cwd <worktree> --brief <brief path> --model <sonnet|opus|fable> [--effort <low|medium|high|xhigh|max|ultracode>]`.
   For a Codex delegate pass `--agent codex` instead of the Claude Code
   options:
   `<scripts>/delegate_start.py <name> --task "<task>" --cwd <worktree> --brief <brief path> --agent codex [--model <Codex model>]`.
   It runs the cap check, starts Claude Code or Codex in a new terminal named
   `<name>` with the brief as its first message, and opens the tab
   "<domain> [<task>]". The terminal is your child, so the app lists the
   delegate under you, and it keeps running when your session ends. What it
   adds to the brief is in brief.md. Choose the agent, Claude Code or Codex,
   and the model for each task in this order. Use the agent and model the
   user asked for. Otherwise use the ones the user suggested for that kind
   of work. When the user named only one of them, use it and choose the
   other by the rule below. When the user named neither, start Claude Code
   and pick the model from the brief, with no default. Pick the cheapest
   model that will do this task well. A brief that settles what to build
   and how to check it needs less than one that leaves design, ambiguous
   requirements or a hard diagnosis to the delegate. Say in one line why
   you chose the agent and model, in the reply that names the tab. Pass
   `fable` or `--effort` only when the user names them: without `--effort`
   the delegate runs at the effort in their Claude Code settings.
   `--effort ultracode` runs the delegate at `xhigh` effort with multi-agent
   workflows for substantive tasks, so it can use many more tokens: pass it
   only when the user asks for it for that task, and never put it in
   `delegate_claude_args`, settings or another default. Give it a model that
   has `xhigh` effort, such as `sonnet` or `opus`. Ultracode stays off, with no
   error, on a model without that effort or where workflows are turned off.

   Every Claude Code delegate also gets the config's `delegate_claude_args`, such
   as `["--autocompact", "300000"]` to compact earlier and keep each
   response cheaper, and every delegate gets the environment variables in
   the config's `delegate_env`.

   The models differ by agent. Claude Code takes `sonnet`, `opus` or `fable`,
   and `--model` is required. Codex takes any model name Codex accepts, passed
   as `codex -m <model>`. Without `--model` it runs Codex's own default. A
   Codex delegate takes no `--effort` and no `delegate_claude_args`. It runs
   `codex --no-daemon`, so its commands run in its own terminal.
   `delegate_end.py` ends it, and measures how long it has been
   quiet from its last status change. It resumes it with `--resume` when the
   Codex session hook in SETUP.md recorded its session id, as the
   `codex.session` label. Without the hook, resume it with `codex resume` in
   its folder.
4. Write the handle the script prints in the task's item in Open. It holds
   the name, terminal address, tab label, worktree, branch, session id and
   model.
5. Confirm it started: `hc get <name>` shows `working`. When it does not
   within a minute, read the terminal with `hc read <name>`. A dialog is the
   user's: name the tab. Start the next delegate only after this one shows
   `working`, so the next cap check counts it. When a new delegate stops on a
   screen that waits for the user before it starts, `delegate_start.py` types
   nothing, prints the tab and the screen, and exits 3. For Claude Code that
   is the folder trust screen in a new worktree, "Trust this folder?" or
   "Trust this repository?". For Codex it is "Trust this folder?", "Hooks need
   review" or "Update available!". It still prints the handle: write it in Open,
   and tell the user which tab waits on them.
