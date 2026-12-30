import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.join(HERE, "..", "herdr", "mods", "coordinator-agents")
with mock.patch.object(sys, "dont_write_bytecode", True), mock.patch.object(sys, "path", [MOD, *sys.path]):
    import describe_icon
    import icon_programs
    import icon_svg
    import make_icon

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9">{}</svg>'
SHAPE = '<path d="M0 0h9v9z" fill="url(#a)"/>'
OPENED, SUB_AGENT, OTHER = (f"{n * 8}-2222-3333-4444-555555555555" for n in "123")
RECORDS = 'printf "%s\\n" "$*" >> "$HOME/{name}.args"; [ "$2" = --status ] && exit 0; /bin/cat >> "$HOME/{name}.typed"'


class StandInsTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        for patch in (mock.patch.dict(os.environ, {"PATH": self.home, "HOME": self.home, "CODEX_HOME": self.home}),
                      mock.patch.object(icon_programs, "INSTALL_FOLDERS", ()), mock.patch.object(icon_programs, "SIPS_SECONDS", 1),
                      mock.patch.object(icon_programs, "STOP_SECONDS", 0.3), mock.patch.object(make_icon.time, "sleep"),
                      mock.patch.object(make_icon.signal, "signal")):
            patch.start()
            self.addCleanup(patch.stop)
        self.icon = self.path("project-icons", "icon.png")

    def path(self, *names):
        return os.path.join(self.home, *names)

    def install(self, name, body):
        with open(self.path(name), "w") as f:
            f.write(f"#!/bin/sh\n{RECORDS.format(name=name)}\n{body}\n")
        os.chmod(self.path(name), 0o755)

    def install_answering(self, name, answer):
        printed = {
            "agy": [{"event": "init", "conversation_id": OPENED}, {"event": "result", "result": {"status": "SUCCESS", "response": answer}}],
            "codex": [{"type": "thread.started", "thread_id": "t1"}, {"type": "item.completed", "item": {"type": "agent_message", "text": answer}}],
            "claude": [{"type": "result", "is_error": False, "result": answer}],
        }[name]
        with open(self.path(f"{name}.answer"), "w") as f:
            f.write("\n".join(json.dumps(event) for event in printed))
        self.install(name, f'/bin/cat "$HOME/{name}.answer"')

    def install_sips(self):
        solid = [[(200, 90, 40, 255) if 10 <= x < 30 and 10 <= y < 30 else (0, 0, 0, 0) for x in range(40)] for y in range(40)]
        make_icon.write_png(self.path("drawn.png"), solid)
        self.install("sips", 'for last; do :; done; /bin/cp "$HOME/drawn.png" "$last"')

    def assert_ended(self, name):
        with open(self.path(name)) as f:
            process = int(f.read())
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                os.kill(process, 0)
            except ProcessLookupError:
                return
        self.fail(f"{name} still runs")

    def said_to(self, name):
        found = ""
        for part in ("args", "typed"):
            if os.path.exists(self.path(f"{name}.{part}")):
                with open(self.path(f"{name}.{part}")) as f:
                    found += f.read()
        return found

    def run_script(self, script, *args):
        with mock.patch.object(sys, "argv", ["script", *args]), mock.patch.object(sys, "stdout", io.StringIO()) as out, \
                mock.patch.object(sys, "stderr", io.StringIO()) as problem:
            code = script.main()
        return code, out.getvalue(), problem.getvalue()

    def describe(self, *args):
        return self.run_script(describe_icon, "--with=agy,codex,claude", *args)

    def draw(self):
        return self.run_script(make_icon, "--with=agy,codex,claude", "--", "a red kite", self.icon)


class DescribeTest(StandInsTest):
    def test_codex_never_gets_the_readme(self):
        self.install("agy", "exit 1")
        self.install("claude", "exit 1")
        self.install_answering("codex", "a red kite")
        code, out, _ = self.describe("--name=Tidewheel", "--readme=Plans beach clean-ups.")
        self.assertEqual((code, json.loads(out)), (0, {"subject": "a red kite", "logo": None}))
        self.assertIn("Plans beach clean-ups.", self.said_to("agy"))
        self.assertIn("Plans beach clean-ups.", self.said_to("claude"))
        self.assertIn("Tidewheel", self.said_to("codex"))
        self.assertNotIn("Plans beach clean-ups.", self.said_to("codex"))

    def test_codex_is_not_asked_about_a_project_with_no_name(self):
        self.install_answering("codex", "a red kite")
        code, _, problem = self.describe("--readme=Plans beach clean-ups.")
        self.assertEqual(code, 1)
        self.assertTrue(problem.strip())
        self.assertEqual(self.said_to("codex"), "")

    def test_no_program_gets_a_path_that_it_would_open(self):
        for name in ("agy", "claude", "codex"):
            self.install(name, "exit 1")
        self.describe("--name=@~/.name", '--readme=Thanks to @~/.ssh/config and @"a b"')
        for name in ("agy", "claude", "codex"):
            self.assertIn("~/.name", self.said_to(name))
            self.assertNotIn("@", self.said_to(name))
        self.assertIn('{"deny": ["Read"]}', self.said_to("claude"))

    def test_a_logo_that_keeps_sips_busy_is_left_out(self):
        self.install("sips", 'echo $$ > "$HOME/sips.pid"; trap "" TERM; while :; do :; done')
        self.install_answering("claude", "a red kite")
        _, out, _ = self.describe("--name=Tidewheel", "--logo=logo.svg")
        self.assertEqual(json.loads(out), {"subject": "a red kite", "logo": None})
        self.assert_ended("sips.pid")

    def test_a_helper_ends_with_the_program_that_left_it(self):
        self.install_answering("claude", "a red kite")
        with open(self.path("claude"), "a") as f:
            f.write('(trap "" TERM; while :; do /bin/sleep 1; done) &\necho $! > "$HOME/helper.pid"\n')
        self.assertEqual(self.describe("--name=Tidewheel")[0], 0)
        self.assert_ended("helper.pid")

    def test_an_answer_of_another_form_counts_as_a_failure(self):
        opened = f'{{"event": "init", "conversation_id": "{OPENED}"}}'
        done = '{"event": "result", "result": {"status": "SUCCESS", "response": "a blue boat"}}'
        for printed in (f'{opened}\n{{"event": "result", "result": "a blue boat"}}', done):
            with self.subTest(printed):
                with open(self.path("agy.answer"), "w") as f:
                    f.write(printed)
                self.install("agy", '/bin/cat "$HOME/agy.answer"')
                self.install_answering("claude", "a red kite")
                _, out, _ = self.describe("--name=Tidewheel")
                self.assertEqual(json.loads(out)["subject"], "a red kite")

    def test_an_answer_too_long_to_be_a_description_goes_to_the_next_program(self):
        self.install_answering("agy", "words " * 500)
        self.install_answering("claude", '"a red\nkite."')
        _, out, _ = self.describe("--name=Tidewheel")
        self.assertEqual(json.loads(out)["subject"], "a red kite")

    def test_only_the_conversations_that_agy_opened_are_deleted(self):
        saved = self.path(".gemini", "antigravity-cli", "brain")
        for conversation in (OPENED, SUB_AGENT, OTHER):
            os.makedirs(os.path.join(saved, conversation))
        self.install_answering("agy", "a red kite")
        with open(self.path("agy"), "a") as f:
            f.write(f'[ "$2" = clean ] && printf "  {OPENED}  1 KB  main  about {OTHER}\\n  └─ {SUB_AGENT}  1 KB  subagent\\n"\nexit 0\n')
        self.describe("--name=Tidewheel")
        self.assertEqual(os.listdir(saved), [OTHER])

    def test_an_api_key_is_kept_from_the_programs(self):
        self.install("claude", 'echo "key:$ANTHROPIC_API_KEY" >> "$HOME/claude.typed"')
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k-123"}):
            self.describe("--name=Tidewheel")
        self.assertIn("key:\n", self.said_to("claude"))


class DrawInTurnTest(StandInsTest):
    def test_codex_draws_when_agy_is_signed_out(self):
        self.install_sips()
        with open(self.path("agy"), "w") as f:
            f.write('#!/bin/sh\necho "$1" >> "$HOME/agy.args"\nexit 1\n')
        os.chmod(self.path("agy"), 0o755)
        self.install("codex", '/bin/mkdir -p "$HOME/generated_images/t1"; /bin/cp "$HOME/drawn.png" "$HOME/generated_images/t1/a.png"; '
                              'echo \'{"type":"thread.started","thread_id":"t1"}\'')
        self.assertEqual(self.draw()[0], 0)
        self.assertTrue(make_icon.is_complete(self.icon))
        self.assertEqual(self.said_to("agy"), "login\n")
        self.assertIn('permissions.icon.filesystem={":minimal"="read",":workspace_roots"={"."="read"}}', self.said_to("codex"))
        self.assertIn("--web-search disabled", self.said_to("codex"))
        self.assertFalse(os.path.exists(self.path("generated_images", "t1")))

    def test_the_persons_own_pictures_stay_when_codex_names_no_folder_of_its_own(self):
        self.install_sips()
        self.install_answering("claude", SVG.format(SHAPE))
        saved = self.path("generated_images")
        os.makedirs(os.path.join(saved, "mine"))
        for folder in (self.home, saved, os.path.join(saved, "mine")):
            shutil.copy(self.path("drawn.png"), os.path.join(folder, "a.png"))
        for thread in ({}, {"thread_id": ""}, {"thread_id": None}, {"thread_id": "."}, {"thread_id": ".."}, {"thread_id": "../generated_images"},
                       {"thread_id": self.home}):
            with self.subTest(thread):
                self.install("codex", f"echo '{json.dumps({'type': 'thread.started', **thread})}'")
                self.assertEqual(self.draw()[0], 0)
                self.assertTrue(os.path.exists(os.path.join(saved, "mine", "a.png")))
                self.assertTrue(os.path.exists(self.path("a.png")))

    def test_a_description_with_a_path_is_drawn_without_it(self):
        self.install_sips()
        for name in ("agy", "claude", "codex"):
            self.install(name, "exit 1")
        self.run_script(make_icon, "--with=agy,codex,claude", "--", "a kite like @~/.ssh/config", self.icon)
        for name in ("agy", "claude", "codex"):
            self.assertIn("a kite like", self.said_to(name))
            self.assertNotIn("@", self.said_to(name))

    def test_agy_can_send_no_file_but_the_logo_while_it_draws(self):
        self.install_sips()
        self.install("agy", '/bin/cp -R .agents "$HOME/agents"')
        for more, allowed in ([], []), ([f"--like={self.path('drawn.png')}"], ["reference.png"]):
            with self.subTest(more):
                shutil.rmtree(self.path("agents"), ignore_errors=True)
                self.run_script(make_icon, "--with=agy", *more, "--", "a red kite", self.icon)
                with open(self.path("agents", "agents", "icon-artist.md")) as f:
                    self.assertIn("\ntools: [generate_image]\nexcludeDefaultComponents: true\n", f.read())
                with open(self.path("agents", "hooks.json")) as f:
                    [handler] = [h for hook in json.load(f).values() for group in hook["PreToolUse"] for h in group["hooks"]
                                 if group["matcher"] == "generate_image"]
                answer = json.loads(subprocess.run(["/bin/sh", "-c", handler["command"]], cwd=self.path("agents"), capture_output=True).stdout)
                self.assertEqual([os.path.basename(p) for p in answer["overwrite"]["ImagePaths"]], allowed)
        self.assertIn("--agent icon-artist", self.said_to("agy"))
        self.assertIn("read_file(*)", self.said_to("agy"))

    def test_an_svg_is_drawn_when_agy_stays_busy_and_codex_fails(self):
        self.install_sips()
        self.install("agy", "echo HTTP 503")
        self.install("codex", "exit 1")
        self.install_answering("claude", SVG.format(SHAPE))
        self.assertEqual(self.draw()[0], 0)
        self.assertTrue(make_icon.is_complete(self.icon))

    def test_when_nothing_can_draw_it_says_why_the_first_could_not(self):
        self.install_sips()
        self.install("agy", "echo HTTP 503")
        self.install_answering("claude", "I cannot draw that.")
        code, _, problem = self.draw()
        self.assertEqual(code, 1)
        self.assertIn("busy", problem)
        self.assertFalse(os.path.exists(self.icon))


class CheckedSvgTest(unittest.TestCase):
    def test_plain_shapes_are_kept_without_the_text_around_them(self):
        drawing = icon_svg.checked("Here it is:\n" + SVG.format(SHAPE) + "\nDone.")
        self.assertTrue(drawing.startswith("<svg") and drawing.endswith("</svg>"))
        self.assertIn("url(#a)", drawing)

    def test_scripts_pictures_and_links_to_the_outside_are_refused(self):
        for inside in ("<script>1</script>", '<image href="a.png"/>', "<foreignObject/>", "<style>a{}</style>", '<g onload="a()"/>',
                       '<g xmlns:x="http://www.w3.org/1999/xlink" x:href="http://a/b"/>', '<g fill="url(http://a/b#c)"/>',
                       '<g fill="url( \'//a/b\')"/>', '<g fill="u\\72l(http://a)"/>', '<g style="fill:URL(http://a)"/>', '<g xmlns="x"/>',
                       '<g xml:base="http://a/"/>', '<g style="fill:image-set(\'a.png\' 1x)"/>', '<g fill="src(\'http://a\')"/>'):
            with self.subTest(inside), self.assertRaises(icon_programs.IconError):
                icon_svg.checked(SVG.format(SHAPE + inside))

    def test_a_drawing_nested_too_deep_is_refused(self):
        with self.assertRaises(icon_programs.IconError):
            icon_svg.checked(SVG.format("<g>" * 5000 + SHAPE + "</g>" * 5000))

    def test_an_answer_without_a_drawing_is_refused(self):
        for answer in ("", "No.", SVG.format(""), "<svg><path</svg>", SVG.format("<!DOCTYPE a>" + SHAPE)):
            with self.subTest(answer), self.assertRaises(icon_programs.IconError):
                icon_svg.checked(answer)


if __name__ == "__main__":
    unittest.main()
