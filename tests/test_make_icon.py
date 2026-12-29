import io
import os
import shutil
import struct
import sys
import tempfile
import unittest
import zlib
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.join(HERE, "..", "herdr", "mods", "coordinator-agents")
with mock.patch.object(sys, "dont_write_bytecode", True), mock.patch.object(sys, "path", [MOD, *sys.path]):
    import icon_programs
    import make_icon


def setUpModule():
    empty = tempfile.mkdtemp()
    unittest.addModuleCleanup(shutil.rmtree, empty)
    only_stand_ins = (mock.patch.dict(os.environ, {"PATH": empty, "HOME": empty, "CODEX_HOME": empty}), mock.patch.object(icon_programs, "INSTALL_FOLDERS", ()))
    for patch in only_stand_ins:
        patch.start()
        unittest.addModuleCleanup(patch.stop)


GREEN, MAGENTA, CORAL, MINT = (0, 254, 0), (254, 0, 254), (242, 105, 92), (102, 205, 170)


def picture(background, subject, size=40):
    return [[subject if 10 <= x < 30 and 15 <= y < 25 else background for x in range(size)] for y in range(size)]


class CutOutTest(unittest.TestCase):
    def test_the_subject_keeps_its_color_and_the_background_goes(self):
        for background, subject in ((GREEN, CORAL), (MAGENTA, MINT)):
            rows = make_icon.cut_out(picture(background, subject))
            self.assertEqual(rows[20][20], (*subject, 255))
            self.assertEqual(rows[2][2][3], 0)

    def test_a_soft_edge_takes_the_color_of_the_subject(self):
        gold = (240, 180, 60)
        for background, subject in ((GREEN, gold), (MAGENTA, MINT)):
            rows = picture(background, subject)
            rows[20][9] = tuple((a + b) // 2 for a, b in zip(background, subject))
            *color, alpha = make_icon.cut_out(rows)[20][9]
            self.assertEqual(tuple(color), subject)
            self.assertTrue(0 < alpha < 255)

    def test_a_picture_with_no_plain_background_is_refused(self):
        with self.assertRaises(make_icon.UnusableImage):
            make_icon.cut_out(picture((120, 120, 120), CORAL))

    def test_a_subject_close_to_the_background_color_is_refused(self):
        with self.assertRaises(make_icon.UnusableImage):
            make_icon.cut_out(picture(GREEN, (60, 180, 60)))

    def test_the_picture_is_cropped_to_a_square_around_the_subject(self):
        rows = make_icon.square_around_subject(make_icon.cut_out(picture(GREEN, CORAL)))
        self.assertEqual((len(rows), len(rows[0])), (20, 20))
        self.assertEqual(rows[10][0][3], 255)
        self.assertEqual(rows[0][0][3], 0)

    def test_a_png_reads_back_as_it_was_written(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.png")
            make_icon.write_png(path, [[(*CORAL, 255), (*MINT, 0)]])
            self.assertEqual(make_icon.read_png(path), [[(*CORAL, 255), (*MINT, 0)]])


def filtered_png(rows):
    """A PNG whose lines use each of the five line filters in turn."""
    lines, above = b"", bytes(len(rows[0]) * 3)
    for y, row in enumerate(rows):
        line = bytes(value for pixel in row for value in pixel)
        packed = bytearray()
        for i, value in enumerate(line):
            left, up, corner = (line[i - 3], above[i], above[i - 3]) if i >= 3 else (0, above[i], 0)
            estimate = left + up - corner
            nearest = min((left, up, corner), key=lambda near: abs(estimate - near))
            packed.append((value - (0, left, up, (left + up) // 2, nearest)[y % 5]) % 256)
        lines += bytes([y % 5]) + packed
        above = line
    chunk = lambda kind, body: struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    header = struct.pack(">IIBBBBB", len(rows[0]), len(rows), 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(lines)) + chunk(b"IEND", b"")


class ReadPngTest(unittest.TestCase):
    def test_every_line_filter_is_undone(self):
        rows = [[((x * 37 + y * 91) % 256, (x * y * 13) % 256, (200 - x * 29 + y * 7) % 256) for x in range(9)] for y in range(10)]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.png")
            with open(path, "wb") as f:
                f.write(filtered_png(rows))
            self.assertEqual(make_icon.read_png(path), rows)


class AskAgyTest(unittest.TestCase):
    def test_agy_is_stopped_once_its_picture_is_saved(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as out:
            image = os.path.join(folder, "a.png")
            make_icon.write_png(image, [[(*CORAL, 255)]])
            agy = os.path.join(folder, "agy")
            with open(agy, "w") as f:
                f.write(f'#!/bin/sh\n[ "$1" = login ] && exit 0\necho $$ > "{folder}/pid"\nexec /bin/sleep 60\n')
            os.chmod(agy, 0o755)
            pid_file = os.path.join(folder, "pid")

            def saved(_name):
                return image if os.path.exists(pid_file) and os.path.getsize(pid_file) else None
            with mock.patch.dict(os.environ, {"PATH": folder}), \
                    mock.patch.object(make_icon, "saved_image", side_effect=saved):
                drawn, _ = make_icon.ask_agy("a kite", out, None)
            self.assertEqual(make_icon.read_png(drawn), [[(*CORAL, 255)]])
            with open(pid_file) as f, self.assertRaises(ProcessLookupError):
                os.kill(int(f.read()), 0)


class FindAgyTest(unittest.TestCase):
    def test_agy_is_found_in_its_install_folder_when_the_path_lacks_it(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(icon_programs, "INSTALL_FOLDERS", (folder,)):
                with self.assertRaisesRegex(icon_programs.IconError, "not installed"):
                    icon_programs.find("agy")
                agy = os.path.join(folder, "agy")
                with open(agy, "w") as f:
                    f.write("#!/bin/sh\n")
                os.chmod(agy, 0o755)
                self.assertEqual(icon_programs.find("agy"), agy)


class DrawTest(unittest.TestCase):
    def draw(self, answers):
        with mock.patch.object(make_icon, "ask_agy", side_effect=answers) as asked, \
                mock.patch.object(make_icon, "pixels", side_effect=lambda image, folder: image), \
                mock.patch.object(make_icon, "cut_out", side_effect=self.cut_out), \
                mock.patch.object(make_icon, "save_icon"), \
                mock.patch.object(make_icon.time, "sleep"):
            try:
                make_icon.draw(["agy"], "a kite", "out.png", "folder")
                return asked.call_count, None
            except make_icon.IconError as e:
                return asked.call_count, str(e)

    def cut_out(self, image):
        if image == "no-background":
            raise make_icon.UnusableImage("no background")

    def test_a_busy_model_or_an_unusable_picture_is_asked_again(self):
        self.assertEqual(self.draw([(None, "HTTP 503"), ("no-background", ""), ("good", "")]), (3, None))

    def test_it_gives_up_after_three_tries_and_says_why(self):
        tries, problem = self.draw([(None, "HTTP 503")] * 3)
        self.assertEqual(tries, 3)
        self.assertIn("busy", problem)

    def test_any_other_failure_is_not_repeated(self):
        tries, problem = self.draw([(None, "You are not signed in.")])
        self.assertEqual(tries, 1)
        self.assertIn("not signed in", problem)


class MainTest(unittest.TestCase):
    def test_a_missing_logo_stops_it_before_agy_runs(self):
        with mock.patch.object(sys, "argv", ["make_icon.py", "--like=/nowhere/kite.png", "--", "a kite", "out.png"]), \
                mock.patch.object(make_icon.shutil, "which", return_value="/usr/bin/sips"), \
                mock.patch.object(make_icon.signal, "signal"), \
                mock.patch.object(make_icon, "ask_agy") as asked, \
                mock.patch.object(sys, "stderr", io.StringIO()) as said:
            try:
                code = make_icon.main()
            except SystemExit as e:
                code = e.code
        self.assertTrue(code)
        self.assertIn("kite.png is gone", said.getvalue())
        asked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
