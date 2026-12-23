"""Screen text captured from Claude Code and Codex, for the tests of waiting screens."""

CODEX_TRUST_SCREEN = (
    "\n  Folder access\n  /home/user/work/repo/.scratch/probe\n\n"
    "  Note: You're in a subdirectory of a Git project. Trusting will apply to the repository root:\n"
    "  /home/user/work/repo\n\n"
    "  Trust this folder? Codex can read, edit, and run files here, subject to your permission settings. Folder "
    "settings can run code automatically, even without a model request. Continue only if you\n"
    "  trust these files. Your trust decision will be saved.\n\n"
    "› 1. Trust and continue\n  2. Back to Agent Command Center\n\n  enter continue · esc back · ⌃c quit\n"
)
CODEX_HOOKS_SCREEN = (
    "\n  Hooks need review\n  6 hooks are new or changed.\n  Hooks can run outside the sandbox after you trust them.\n\n"
    "› 1. Review hooks\n  2. Trust all and continue\n  3. Continue without trusting (hooks won't run)\n"
)
CODEX_UPDATE_SCREEN = (
    "\n  ✨ Update available! 0.177.3 -> 0.178.0\n\n"
    "› 1. Update now (runs `npm install -g @openai/codex`)\n  2. Skip\n  3. Skip until next version\n"
)
CLAUDE_CODE_TRUST_SCREEN = " Trust this folder?\n\n /home/user/work/repo\n\n Files here can run code without asking.\n"
CLAUDE_CODE_SAFETY_CHECK_SCREEN = (" Accessing workspace:\n\n /home/user/work/repo\n\n Quick safety check: Is this a project you "
                            "created or one you trust?\n\n ❯ 1. Yes, I trust this folder\n   2. No, exit\n")
CODEX_WORKING_SCREEN = "› Read /home/user/work/repo/.scratch/BRIEF.md and do what it says.\n\n• Working (3s • esc to interrupt)\n"

# A turn that has ended, with a reply that quotes all of Codex's startup screens.
CODEX_REPLIED_SCREEN = (
    "› Read /home/user/work/repo/.scratch/BRIEF.md and do what it says.\n\n\n"
    "• The brief quotes: Continue only if you trust these files. Trust all and continue. Skip until next\n"
    "  version.\n\n  Worked for <1s • 9:41 PM\n\n"
    + "─" * 100 + "\n› Ask Codex to do anything\n" + "─" * 100 + "\n"
    "  gpt-5 default · /home/user/work/repo\n  ← for agents · ? for shortcuts\n"
)

ACCOUNT_DIALOG_SCREEN = """  This session belongs to another account

  Started as    first@example.com
  Logged in as  second@example.com (Second Person)

  \u276f Exit Claude Code
    Change login
    Copy to second@example.com (Second Person) and continue
    Continue, and don't ask again for first@example.com \u2192 second@example.com (Second Person)


  enter to confirm \u00b7 esc to exit
[hc] only its screen: it is blocked; history is not scrolled in this state
"""
