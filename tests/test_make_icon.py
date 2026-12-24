import importlib.util
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "herdr", "mods", "coordinator-agents", "make_icon.py")
spec = importlib.util.spec_from_file_location("make_icon", SCRIPT)
make_icon = importlib.util.module_from_spec(spec)
with mock.patch.object(sys, "dont_write_bytecode", True):
    spec.loader.exec_module(make_icon)

GREEN, MAGENTA, CORAL, MINT = (0, 254, 0), (254, 0, 254), (242, 105, 92), (102, 205, 170)


def picture(background, subject, size=40):
    return [[subject if 10 <= x < 30 and 15 <= y < 25 else background for x in range(size)] for y in range(size)]


class CutOutTest(unittest.TestCase):
    def test_the_subject_keeps_its_color_and_the_background_goes(self):
        for background, subject in ((GREEN, CORAL), (MAGENTA, MINT)):
            rows = make_icon.cut_out(picture(background, subject))
            self.assertEqual(rows[20][20], (*subject, 255))
            self.assertEqual(rows[2][2][3], 0)

    def test_a_soft_edge_loses_the_background_color(self):
        rows = picture(GREEN, CORAL)
        rows[20][9] = tuple((a + b) // 2 for a, b in zip(GREEN, CORAL))
        r, g, b, alpha = make_icon.cut_out(rows)[20][9]
        self.assertLessEqual(g, max(r, b))
        self.assertTrue(0 < alpha < 255)

    def test_a_picture_with_no_plain_background_is_refused(self):
        with self.assertRaises(make_icon.UnusableImage):
            make_icon.cut_out(picture((120, 120, 120), CORAL))

    def test_the_picture_is_cropped_to_a_square_around_the_subject(self):
        rows = make_icon.square_around_subject(make_icon.cut_out(picture(GREEN, CORAL)))
        self.assertEqual((len(rows), len(rows[0])), (20, 20))
        self.assertEqual(rows[10][0][3], 255)
        self.assertEqual(rows[0][0][3], 0)

    def test_a_png_reads_back_as_it_was_written(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.png")
            make_icon.write_png(path, [[(*CORAL, 255), (*MINT, 0)]])
            self.assertEqual(make_icon.read_png(path), (2, 1, [[CORAL, MINT]]))


class DrawTest(unittest.TestCase):
    def draw(self, answers):
        with mock.patch.object(make_icon, "ask_agy", side_effect=answers) as asked, \
                mock.patch.object(make_icon, "make_icon", side_effect=lambda image, out, folder: self.finish(image)), \
                mock.patch.object(make_icon.time, "sleep"):
            try:
                make_icon.draw("a kite", "out.png", "folder")
                return asked.call_count, None
            except make_icon.IconError as e:
                return asked.call_count, str(e)

    def finish(self, image):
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


if __name__ == "__main__":
    unittest.main()
