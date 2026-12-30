# Notes

A domain's notes are two Markdown files in `<notes_dir>`:

- The notes file, `<domain>-notes.md`, is the entry point. It says what the
  domain owns, links the domain's longer documents, and holds the user's
  standing decisions and the items in flight. You read it whole at every
  start, so it stays small.
- The second file, `<domain>-later.md`, beside it, holds parked items and
  finished work. You search it and do not read it whole.

The scripts read these two names. They also read `<domain>-backlog.md`, the
older name of the notes file, when no file has the new name. Every other
document the notes link can live wherever the project keeps documents.

`<scripts>` below is this skill's `scripts/` folder.

## Where each kind of text goes

| Kind of text | Where it goes | When you read it |
|---|---|---|
| What the domain owns and borders | Notes file, `## Boundary` | Every start |
| Where the domain's longer documents are, including the second file | Notes file, `## References` | Every start |
| A decision of the user's for every later case: an approval, a limit or a refusal, in their words with its date | Notes file, `## Standing yes` | Every start |
| An item in flight | Notes file, `## Open` | Every start |
| A question for the user | The inbox item when there is one, and an `Ask:` sentence in the item in Open | The `Ask:` at every start |
| An idea not started, a problem seen once, work set aside until a date or an event | Second file, `## Later` | Its first line at every start, the rest when you search |
| What finished | Second file, `## Done`, for recent work. Git history for the rest | When you search |
| A product, design or architecture decision | The project's own record, such as an ADR folder, a spec or a docs page. A domain with none keeps one decisions file with its documents, linked from References | When an item or a brief links it |
| A plan, research, evidence or findings | A document where the domain keeps documents, linked from References or from the item | When the item needs it |
| One delegate's task and its result | `BRIEF.md` and `REPORT.md` in its worktree | When it settles |

The notes file holds only Boundary, References, Standing yes and Open, in
that order. The second file holds only Later and Done. Notes in one piece,
an older shape, keep Done at the end of the notes file. Keep coordinator
state in these files, where the scripts read it. Claude
Code's memory folder is out of the scripts' reach.

## Open or Later

- An item is in Open while work on it is in flight: a delegate works on
  it, it is queued to start, the user owes an answer, or it waits on a
  named person, PR or check. Its text is its state now and what to do when
  the wait ends.
- An item is in Later when nothing is in flight. Its first line gives its
  title, and a trigger says what wakes it, such as a date, a merge or the
  user's yes. A start shows only those two. See Triggers.
- An `Ask:` and a delegate's handle are only ever in Open.
- A yes the user gave for one night or one plan goes in its item. Standing
  yes holds only what governs every later case.
- A References line says what the document is, where it is, and when to
  read it.

Text leaves the notes for a document of its own in three cases:

- Someone other than you must read it: a delegate, the user or a teammate.
- It outlives the item, as a decision does. The item keeps each decision
  its next step depends on, one line each, and links the record.
- It is a document, such as a plan or findings. An item still over about
  1.5 KB after its decisions have moved is usually one.

## An example

The notes file, `search-notes.md`:

```markdown
# search notes

Search in the storefront app: the query box, ranking and the results page.

## Boundary

Owns `~/src/app` and `~/src/search-index`.

Adjacent: `~/src/design-system`. A change there needs the user's yes.

## References

- Later and Done: `search-later.md`, beside this file. Search it. Do not read it whole.
- Decisions: `~/src/app/docs/adr/`. Read before changing ranking or the query API.
- Spec: `~/src/app/docs/search.md`. Read before writing a brief.

## Standing yes

- Merge a search PR once review is clean and CI is green (03-02: "Yes, merge those").
- The public query API changes only with a yes (03-09: "Ask me first").

## Open

- **One query per keystroke.** Touches `src/search/query.ts`. Decided: drop the
  debounce (03-14: "Drop it"); reasons in ADR 0012. Ask: keep the old endpoint
  for a release, or remove it now? I recommend keeping it, so older clients
  still work. PR #212.
  search-query | t24 | "search [query]" | ~/src/worktrees/app/search-query | search-query | a1b2c3d4 | sonnet; started 03-14 10:02; brief ~/src/worktrees/app/search-query/.scratch/BRIEF.md
- **Typo tolerance.** Queued behind #212, which changes the same file.
- **Index rebuild, PR #198.** Waits on Sam's review. Then rerun the ranking check.
```

The second file, `search-later.md`:

```markdown
## Later

- **Synonyms from the support log.** Wakes on the user's yes (03-11: "maybe later").
  wakes: user
- **Re-measure ranking.** Wakes when #198 merges. due: 2026-04-01

## Done

- 03-13: the results page shows the query time, #208 (4e1f9a2).
```

For a checkout that Boundary names, the scripts read the GitHub repo of its
`origin` remote. When `origin` is another project's repo, such as the one you
forked, run `gh repo set-default <owner>/<name>` in the checkout to choose the
repo they read issues and pull requests from. A default set to the `upstream`
remote is not followed when the checkout also has `origin`, because
`gh repo clone` and `gh repo fork --clone` save that default for a fork
themselves.

A new domain starts with both files: the notes file with its four sections,
and the second file with `## Later` and `## Done`, each empty.

## Triggers

A Later item needs a `due:` mark, or a `wakes:` line of its own, indented like
its text, in lower case, with nothing else on the line:

- `wakes: release <owner>/<repo> <version>`: that release or a later one, or
  a version tag when the repo has no releases. Drafts and pre-releases do not
  count.
- `wakes: closed <owner>/<repo>#<number>`: that pull request or issue closes.
- `wakes: files <path> <path>`, from the repo's root, a folder ending in `/`:
  `delegate_start.py` names the item when a new delegate's brief mentions one
  or a folder 3+ deep above it.
- `wakes: user`; `wakes: event <words>`. The watcher does not act on these.
- `wakes: slot`: a fix or leftover that is ready to start when a slot is free.

In a domain the config's `parked_offer_domains` lists, a `parked offer` line
names the oldest `wakes: slot` item. `<scripts>/parked.py <domain> --ready`
lists them all. Within 30 minutes, start it with `delegate_start.py --parked`,
with the ready items that touch the same files or screen in one brief. Move
them to Open once it runs. An offer reserves no slot: when the start is refused
for want of one, keep the brief, and another offer follows. When you have a
reason not to start, let the offer pass: you get no other for 4 hours. When the same wake asks you to keep or drop items, ask that
first: an offer can name one of them.

The watcher prints one `wake` line when a `closed` or `release` trigger happens.
Move the item to Open or take the trigger out. An item parked on a trigger that
has already printed for another item still in the notes gets no line of its own.
A release of a repo with over 100 releases or tags may print an hour or more late.
`wake unchecked` means GitHub lookups of the trigger keep failing, so it may
have happened: correct the line or gh's access. `<scripts>/parked.py <domain>`
lists every item's triggers. When the user keeps an item, write
`kept: YYYY-MM-DD` on a line of its own in it.

## Writing an item

- Write the user's words as a quote after its date, as in
  `(03-14: "Drop it")`. Write each open ask as a sentence that starts
  `Ask:`, followed by its options and your recommendation. The trim check
  finds both by these forms, so a trim cannot drop them unnoticed.
- Write the handle `delegate_start.py` prints in the item, and keep it there
  until the task finishes. The cap check counts a working delegate as yours
  by its session id there when its terminal has no `fleet.domain` label.
- Write each PR's number in its item. The watcher follows the open PRs the
  notes name.
- Mark a step due on a date with `due: YYYY-MM-DD`, in Open or Later. The
  watcher prints a `due` line on that date. Take the marker out once the
  step is done, or change the date.
- When an item's state changes, replace its text. Each commit keeps the
  earlier text, so the notes do not repeat an item's history.
- When an item finishes, take it out of Open and add one line for it to
  Done: the date, what changed, its PR or commit, and any hash or parked path
  the sweep printed. First move any decision of the user's that governs
  later work to Standing yes or the project's record, so nobody asks them
  again.
- An item from another domain's coordinator is marked "from <domain>". It
  goes in Later, or in Open while the domain's notes are in one piece.
  Notes in one piece keep parked items in Open too, until a trim splits
  them.

When `<notes_dir>` is in a Git repo that does not ignore it, commit the
notes by file name, with `git commit --only <notes file> <second file>`,
so other sessions' staged work stays out.

## The coordinator improvements file

`<notes_dir>/coordinator-improvements.md` collects friction with the
coordinator, meta-coordinator and fleet-sweep skills and their scripts,
from every domain. Each coordinator and meta-coordinator writes there. The
config's `improvements_owner` names the domain whose coordinator brings
its items to the user. `sweep.py report` counts the items that wait for
a finding.

The first session to add an item creates the file with a title and two
sections, `## Open` and then `## Shipped`. Each item is a `###` heading
and five fields:

```markdown
### The watcher prints "settled <name> idle" right after a delegate starts
Kind: issue
State: open
Evidence:
- 2026-03-06 · search · `settled query-cache idle` 20 s after `delegate_start.py`, while `hc ls` showed it working.
- 2026-03-09 · billing · the same line within a minute of starting `refund-copy`.
Change: in `fleet_watch.py`, ignore idle for a delegate until its first working state.
How we will know: no `settled … idle` line within a minute of a start, in two weeks of watcher logs.
```

- `Kind:` `issue` when something failed, `opportunity` when something
  could work better.
- `Evidence:` one line per sighting, `- YYYY-MM-DD · <domain> · <what
  happened>`, naming the session, PR or log that shows it.
- `Change:` the change you propose, and `How we will know:` what shows
  that it worked, where to read it and for how long. Write both with the
  first sighting, so the finding is ready at the second.
- `State:` starts with one of these words. The sweep reads them.
  - `open`: collecting evidence.
  - `finding recorded <date>`: the user has it, in the inbox or in your reply.
  - `approved <date>` with the user's words: building. The item names
    the PR or handle.
  - `declined <date>` with the user's words. The item stays in Open, so
    a later sighting lands under it. It goes back to the user only when
    their words say when, such as "if it happens again".
  - `shipped <PR link>`: under `## Shipped`.
  - `reopened <date>, the fix did not hold (<PR link>)`: back in Open.

The loop:

1. Read the whole file before adding. When an item describes what you
   saw, in any wording, add an evidence line under it. Otherwise add an
   item to Open with `State: open`.
2. An item in Open at two or more sightings with `State: open` or
   `reopened` waits for a finding. The coordinator of the
   `improvements_owner` domain records it in its inbox as a finding, or, without the inbox or its tools, in its reply and in Later:
   the problem, the evidence, the change and how we will know. With no
   owner set, the session that adds the second sighting records it, and
   a coordinator whose sweep prints the count records the items still
   waiting. Read the item again first, and record it only while its
   State still starts `open` or `reopened`. Then set
   `State: finding recorded <date>`, in the same turn.
3. Build nothing until the user says yes. Their yes makes the change an
   item of the owner's, built like any other.
4. When its PR merges, move the item under `## Shipped` with
   `State: shipped <PR link>`.
5. A sighting of a shipped item moves it back to Open, with the new
   evidence line and `State: reopened <date>, the fix did not hold (<PR
   link>)`. It then waits for a finding at once.

## What `--resume` prints

`<scripts>/fleet_status.py --resume <domain>` is how a coordinator loads its notes at
a start, after compaction and after a restart. A notes file within its
limit, 20 KB, keeps that output under 30,000 characters, the size at which
a tool result can lose its middle. A long status table, or Later items that
hold an `Ask:`, can still push it over. Its first line is then a `WARNING`
that names the notes file: read that file in parts. Each part of the output
says what it is.

A notes file in one piece still holds Later and Done. For it, `--resume`
prints Boundary, Standing yes and Open. Over its limit, it prints only each
section's size: read Boundary and Standing yes yourself, and search Open for
each delegate and ask you handle. Split it into two files as the trim steps
below say.

## Size limits and the rule lines

The notes are in two files once the notes file has no `## Done` section
and the second file exists. A file in one piece keeps its older limits.

| Part | Two files | One piece |
|---|---|---|
| What you read at each start | The whole notes file, 20 KB | Everything outside Done, 40 KB |
| Done | 100 KB | 20 KB |

`notes_limit_kb` and `done_limit_kb` in the config change these limits.
`<scripts>/backlog_check.py <domain>` prints each section's size.

The fleet watcher prints a `rule ·` line for each of these, with its
command:

- Done is over its limit: run `<scripts>/backlog_check.py <domain> --cut-done`.
  It deletes the oldest lines of Done until Done is at most half its limit.
  When Git tracks the file, it deletes only lines the last commit holds, so
  Git keeps them. Otherwise it first saves them to `<notes_dir>/trims/`.
- The notes file is over its limit: take the trim steps below.
- At most once every 7 days each: Later items with no trigger; `wakes:`
  lines it cannot read; and items to keep or drop, those untouched for 30
  days and those `--resume` hides with no trigger. Bring the user the last as
  one question.
- A file under the older name is a separate file: see "The older name".

## Trim the notes

1. Save the text as it is now. When Git tracks the notes, commit both files
   if they have changes, and keep the hash of the last commit. Otherwise
   copy each file to `<notes_dir>/trims/`, with the date in its name.
2. When the notes file is in one piece, split it. Create the second file
   with two sections, `## Later` and then `## Done`. Move the text of the
   notes file's Done section under the second file's `## Done`, and delete
   that section from the notes file. Add a References line that links the
   second file.
3. Sort Open. Take each finished item out, leaving one line for it in Done.
   Move each item with nothing in flight to Later, with a title line and a
   trigger. Move each product, design or architecture decision
   to the project's record, leaving one line and the link in its item. Cut
   each item that stays to its state now. Keep the user's words where they
   are the decision, each `Ask:` sentence, each dated step and each handle.
   Move what is still open in any other section into Open or Later, and
   delete that section.
4. When Done is over its limit, run
   `<scripts>/backlog_check.py <domain> --cut-done`. Outside Git, it prints
   the path of the copy it saved.
5. Keep a ledger file beside your work as you cut. List each item you
   dropped with the reason, and each quote of the user's with where it
   went. Words of theirs that govern later work go to Standing yes or the
   project's record. Words about one open item stay in that item. Words
   about finished work are dropped and listed.
6. Write `Trimmed <date>. Earlier text: <commit hash or saved copies>.` as
   the line under the notes file's title.
7. Run `<scripts>/backlog_check.py <domain> --since <hash> --ledger <file>`,
   or `--before <saved notes file> --before <saved second file>` in place of
   `--since <hash>`. Handle each line it prints:
   - The ledger clears a `LOST` line for the user's words when it quotes
     exactly those words with the reason they are dropped, and one for a
     sentence that held an open ask when it repeats the sentence with the
     reason, such as that the user answered.
   - A Standing yes entry ends only on the user's words. Standing yes also
     holds limits, and a limit dropped by mistake lets you act without
     asking. The ledger clears the entry when its line repeats the entry and
     quotes the user's dated words that end it, as in
     `- Merge on green CI (03-02: "Yes"). Ended: (04-01: "Ask me again")`.
   - Put back every other `LOST` line as it was: a Standing yes entry, a
     live delegate's session and an open PR.
   - Put back what each `CHECK` line names unless it is finished or
     answered.
   - A `CHECK` line for a local path that no longer exists: correct the path
     when the file moved. When it was deleted on purpose, reword the mention
     so it no longer starts with `~/` or a folder at the root, such as "the
     removed worktree `search-query`".
8. Have one subagent that did not write the trim read the ledger against
   the earlier text, and put back what it shows was dropped in error.

The trim is done when the check prints no `LOST` line and no `OVER` line,
the reviewer's findings are handled, and both files are committed in one
`git commit --only`, or saved. When `OVER` still prints and only live items
are left, cut each item to its state now, and leave the detail to the PR,
brief, report or record it links. If the line remains, tell the user the
size.

## Notes too large to read

A delegate trims notes whose part read at each start is over 150 KB, about
37,000 tokens, because reading them would fill your context. The config's
`trim_by_delegate_over_kb` changes this size. Start one delegate for the
trim, with these steps as its brief and the two files as its boundary. It
reads the notes section by section and checks what is live against
`fleet_status.py`, the open PRs and `hc ls`. Then it sends you one list of
"is this still open?" questions. It writes the trimmed text to new files and
leaves the notes themselves to you.

Keep working meanwhile, and replace an item's text instead of adding a
note. Before its result lands, the delegate reads what you changed since
step 1, with `git diff <hash> -- <notes file> <second file>` or `diff`
against the saved copies, and carries each change into its text. You
approve the result and copy it over the notes. Then restart as
[restart.md](restart.md) says, so the old text leaves your context.

## The older name

To move a domain to the new name, run
`git mv <domain>-backlog.md <domain>-notes.md` in `<notes_dir>`, or `mv`
outside Git. A session that started before the rename may still write to
the old name. A symbolic link at the old name, committed with the rename,
sends most of those writes to the notes file. Commit the notes by the new
name.

A tool that writes a temporary file and renames it over the old name, such
as `perl -pi`, replaces the link with a separate file. Its edit is then only
in that file. `--resume` and the watcher then name that stray file. Move what
it holds that the notes file lacks into the notes file, then delete it.
