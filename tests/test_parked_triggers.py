"""Tests for the triggers of parked items: triggers.py, parked_items.py, trigger_watch.py and parked.py."""
from __future__ import annotations

import json
import os
import subprocess
import time
import unittest

from tests.helpers import COORD_SCRIPTS, Sandbox, add_script_paths

add_script_paths()
import triggers  # noqa: E402

FAKE_GH = """#!/usr/bin/env python3
import json, os, sys, time
folder = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(folder, "gh-calls"), "a") as log:
    log.write(sys.argv[2] + "\\n")
with open(os.path.join(folder, "gh-answers.json")) as f:
    answers = json.load(f)
answer = answers.get(sys.argv[2])
if answer is None:
    answer = "gh: Not Found (HTTP 404)"
if isinstance(answer, str):
    print(answer, file=sys.stderr)
    sys.exit(1)
if isinstance(answer, dict) and "sleep" in answer:
    time.sleep(answer["sleep"])
print(json.dumps(answer))
"""

CHECK = """
import json, sys, trigger_watch
from mac_clock import MacClock
saved = json.load(open('state.json')) if __import__('os').path.exists('state.json') else {}
watch = trigger_watch.TriggerWatch(saved, 'demo', True, __import__('time').time())
watch.check(MacClock(None))
print(json.dumps(watch.lines()))
watch.printed()
json.dump(watch.saved_fields(), open('state.json', 'w'))
"""

ISSUE = "repos/example/app/issues/198"
RELEASES = "repos/example/app/releases?per_page=100&page=1"
TAGS = "repos/example/app/tags?per_page=100&page=1"
MERGED = {"state": "closed", "pull_request": {"merged_at": "2026-12-01T00:00:00Z"}}


def later(*items: str) -> str:
    return "## Later\n\n" + "".join(items) + "\n## Done\n"


def item(title: str, *lines: str) -> str:
    return f"- **{title}.**\n" + "".join(f"  {line}\n" for line in lines)


class ParkedCase(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.sb.write_stub("hc", "echo '{\"terminals\": []}'\n")
        gh = self.sb.bin_dir / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        self.answers({})

    def tearDown(self):
        self.sb.cleanup()

    def answers(self, answers: dict) -> None:
        (self.sb.bin_dir / "gh-answers.json").write_text(json.dumps(answers))
        cache = self.sb.state_dir / "trigger-cache"
        for path in cache.glob("*.json"):
            path.unlink()

    def calls(self) -> list[str]:
        log = self.sb.bin_dir / "gh-calls"
        return log.read_text().splitlines() if log.exists() else []

    def notes(self, *items: str, open_items: str = "") -> None:
        self.sb.write_notes("demo", f"# demo\n\n## Open\n{open_items}", later(*items))

    def run_code(self, code: str) -> str:
        res = self.sb.run_python(code)
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def check(self) -> list[str]:
        return json.loads(self.run_code(CHECK))


class TestParsing(unittest.TestCase):
    def test_each_kind_parses_and_anything_else_that_starts_wakes_is_unreadable(self):
        text = ("- Item. Wakes when the release is out.\n"
                "  wakes: release Example/App v2.4\n  wakes: closed example/app#198\n"
                "  wakes: files src/a.ts src/index/\n  wakes: slot\n  wakes: user\n  wakes: event a second report\n"
                "  wakes: closed #3\n  wakes: release example/app 2.0.0-rc.1\n  Wakes: slot\n  wakes: slot soon\n"
                "  - wakes: slot\n  wakes: files /etc/hosts\n  wakes: closed ../app#1\n"
                "  ```\n  wakes: closed example/app#1\n  ```\n")
        found = triggers.wake_lines(text)
        self.assertEqual([trigger.key for trigger in found.triggers],
                         ["release example/app 2.4", "closed example/app#198", "wakes: files src/a.ts src/index/"[7:],
                          "slot", "user", "event a second report"])
        self.assertEqual(len(found.unreadable), 7)
        self.assertIsNone(found.open_fence)

    def test_versions_compare_by_number_and_a_suffix_is_not_a_version(self):
        wanted = triggers.version_of("2.4.0")
        self.assertTrue(triggers.at_least(triggers.version_of("v2.10"), wanted))
        self.assertTrue(triggers.at_least(triggers.version_of("2.4"), wanted))
        self.assertFalse(triggers.at_least(triggers.version_of("2.3.9"), wanted))
        self.assertIsNone(triggers.version_of("v3.0.0-rc.1"))


class TestWake(ParkedCase):
    def test_a_closed_trigger_prints_once_for_every_item_through_edits_moves_and_restarts(self):
        waits = "wakes: closed example/app#198"
        self.notes(item("Rename", waits), item("Trim", waits))
        self.answers({ISSUE: {"state": "open"}})
        self.assertEqual(self.check(), [])
        self.answers({ISSUE: MERGED})
        lines = self.check()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith(
            'wake · closed example/app#198 · pull request merged · parked: "Rename.", "Trim." · '), lines[0])
        self.assertEqual(self.check(), [])
        self.notes(item("Renamed again", "New words.", waits))
        self.assertEqual(self.check(), [])
        self.notes(open_items=item("Started", waits))
        self.assertEqual(self.check(), [])
        self.notes(item("Back", waits))
        self.assertEqual(self.check(), [])

    def test_a_fired_trigger_is_forgotten_only_after_the_notes_are_read_in_full_without_it(self):
        self.notes(item("Rename", "wakes: closed example/app#198"))
        self.answers({ISSUE: {"state": "closed"}})
        self.assertIn("issue closed", self.check()[0])
        (self.sb.backlog_dir / "demo-later.md").write_text("")
        self.check()
        self.notes(item("Rename", "wakes: closed example/app#198"))
        self.assertEqual(self.check(), [])
        self.notes(item("Other", "wakes: user"))
        self.check()
        self.notes(item("Rename", "wakes: closed example/app#198"))
        self.assertEqual(len(self.check()), 1)

    def test_a_release_skips_drafts_and_pre_releases_and_reads_every_page(self):
        self.notes(item("Trim", "wakes: release example/app 2.4.0"))
        skipped = [{"tag_name": "v3.0.0", "draft": True}, {"tag_name": "v3.0.0", "prerelease": True}]
        older = [{"tag_name": "v2.3.0"}] * 98
        self.answers({RELEASES: skipped + older, RELEASES[:-1] + "2": [], TAGS: [{"name": "v9.0.0"}]})
        self.assertEqual(self.check(), [])
        self.assertNotIn(TAGS, self.calls())
        self.answers({RELEASES: skipped + older, RELEASES[:-1] + "2": [{"tag_name": "v2.10.0"}]})
        self.assertIn("release v2.10.0 is out", self.check()[0])

    def test_tags_count_only_when_github_answers_that_there_are_no_releases(self):
        self.notes(item("Trim", "wakes: release example/app 2.4.0"))
        self.answers({TAGS: [{"name": "v2.4.0"}]})
        self.assertEqual(self.check(), [])
        self.assertNotIn(TAGS, self.calls())
        self.answers({RELEASES: [], TAGS: [{"name": "v2.5.0-rc.1"}, {"name": "v2.4.0"}]})
        self.assertIn("tag v2.4.0 is out", self.check()[0])

    def test_more_than_three_at_once_print_one_line_that_counts_them(self):
        self.notes(*(item(f"Item {n}", f"wakes: closed example/app#{n}") for n in range(1, 5)))
        self.answers({f"repos/example/app/issues/{n}": {"state": "closed"} for n in range(1, 5)})
        lines = self.check()
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^wake · 4 triggers of parked items happened · list them with \S+/parked.py demo")
        listed = self.sb.run_script(COORD_SCRIPTS / "parked.py", "demo").stdout
        self.assertEqual(listed.count("happened · wakes: closed"), 4, listed)

    def test_a_lookup_that_keeps_failing_is_said_once_and_the_trigger_still_fires(self):
        self.notes(item("Rename", "wakes: closed example/app#198"))
        self.assertEqual(self.check(), [])
        state = self.sb.root / "state.json"
        saved = json.loads(state.read_text())
        saved["trigger_failures"]["closed example/app#198"]["since"] -= 3600
        saved["clock"] = [time.time()]
        state.write_text(json.dumps(saved))
        lines = self.check()
        self.assertRegex(lines[0], r"^wake unchecked · closed example/app#198 · GitHub lookups failed for 15 minutes")
        self.assertEqual(self.check(), [])
        self.answers({ISSUE: MERGED})
        self.assertEqual(len(self.check()), 1)

    def test_watchers_share_one_lookup(self):
        self.notes(item("Rename", "wakes: closed example/app#198"))
        self.answers({ISSUE: {"state": "open"}})
        self.check()
        self.check()
        self.assertEqual(self.calls(), [ISSUE])


class TestWeeklyLines(ParkedCase):
    def rule_lines(self, seen: dict | None = None) -> list[str]:
        out = self.run_code(f"import json, watch_rules\nseen = {seen or {}!r}\n"
                            "print(json.dumps(watch_rules.rule_lines('demo', seen)))")
        return json.loads(out)

    def age(self, days: int) -> None:
        stamp = f"{int(time.time()) - days * 86400} +0000"
        os.environ["GIT_AUTHOR_DATE"] = stamp
        try:
            self.sb.commit_all()
        finally:
            del os.environ["GIT_AUTHOR_DATE"]

    def test_items_with_no_trigger_and_unreadable_lines_are_named_with_their_lines(self):
        self.notes(item("No trigger", "Text."), item("Has one", "due: 2027-01-15"), item("Typo", "wakes: closd x"))
        lines = self.rule_lines()
        self.assertEqual(len(lines), 2, lines)
        self.assertIn('2 Later items have no trigger: "No trigger." (demo-later.md line 3), "Typo." '
                      "(demo-later.md line 7)", lines[0])
        self.assertIn("demo-later.md line 8 `wakes: closd x`", lines[1])

    def test_a_weekly_line_is_recorded_only_once_it_is_out(self):
        self.notes(item("No trigger", "Text."))
        out = self.run_code(
            "import watch_rules\nseen = {}\n"
            "def fail(line): raise KeyboardInterrupt\n"
            "try:\n    watch_rules.rule_lines('demo', seen, out=fail)\n"
            "except KeyboardInterrupt:\n    print(seen)\n"
            "watch_rules.rule_lines('demo', seen)\nprint(sorted(seen), watch_rules.rule_lines('demo', seen))")
        self.assertEqual(out.splitlines(), ["{}", "['demo untriggered'] []"])

    def test_items_untouched_for_30_days_are_asked_about_unless_kept_or_uncommitted(self):
        old = item("Old", "wakes: user")
        kept = item("Kept", "wakes: user", f"kept: {time.strftime('%Y-%m-%d')}")
        self.notes(old, kept)
        self.age(40)
        self.notes(old, kept, item("New", "wakes: user"))
        lines = self.rule_lines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("1 Later item to keep or drop, 1 untouched for 30 days", lines[0])
        self.assertIn("on line 3 of", lines[0])

    def test_outside_git_only_kept_gives_an_age_and_resume_shows_triggers(self):
        self.notes(item("Old", "wakes: user", "kept: 2020-01-01"), item("Undated", "due: 2027-01-15", "wakes: slot"))
        lines = self.rule_lines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("on line 3 of", lines[0])
        resumed = self.run_code("import resume; print(resume.resume_text('demo', 'status'))")
        self.assertIn("- Undated. · due: 2027-01-15 · wakes: slot\n", resumed)


if __name__ == "__main__":
    unittest.main()
