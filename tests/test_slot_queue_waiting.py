"""Tests for slot_queue.waiting(): who waits in line for a global slot, read from the cap check's log."""
from __future__ import annotations

import unittest

from tests.helpers import add_script_paths

add_script_paths()
import slot_queue  # noqa: E402


def entry(domain: str, decision: str, when: float, **extra) -> dict:
    return dict(coordinator=f"coordinator-{domain}", decision=decision, at=when, **extra)


class TestWaiting(unittest.TestCase):
    def test_the_line_goes_by_first_refusal_and_a_later_refusal_keeps_the_place(self):
        waits = slot_queue.waiting([
            entry("beta", "refused: global_cap", 100),
            entry("gamma", "refused: global_cap", 110),
            entry("beta", "refused: queue", 120),
            entry("delta", "refused: cap", 130),
        ], 200)
        self.assertEqual(sorted(waits), ["beta", "gamma"])
        self.assertEqual(waits["beta"]["place"], 100)

    def test_a_wait_ends_at_an_allowed_start_or_leave_and_a_failed_send_restores_it(self):
        waits = slot_queue.waiting([
            entry("beta", "refused: global_cap", 100),
            entry("gamma", "refused: global_cap", 110),
            entry("delta", "refused: global_cap", 115),
            entry("beta", "allowed", 120, adds=False),
            entry("gamma", "allowed", 130, adds=True),
            entry("delta", "allowed", 140, adds=True),
            entry("delta", "sent", 141, sent=False),
        ], 200)
        self.assertEqual(sorted(waits), ["beta", "delta"])
        self.assertEqual(waits["delta"]["place"], 115)
        left = slot_queue.waiting([entry("beta", "refused: global_cap", 100), entry("beta", "left", 150)], 200)
        self.assertEqual(left, {})

    def test_a_failed_send_restores_only_the_wait_its_own_step_ended(self):
        ended = [
            entry("beta", "refused: global_cap", 100),
            entry("beta", "allowed", 120, adds=True, to="one", delegate="one"),
        ]
        failed_later = entry("beta", "sent", 900, sent=False, to="two", delegate="two")
        self.assertEqual(slot_queue.waiting([*ended, failed_later], 901), {})
        arrived = entry("beta", "sent", 121, sent=True, to="one", delegate="one")
        failed_again = entry("beta", "sent", 900, sent=False, to="one", delegate="one")
        self.assertEqual(slot_queue.waiting([*ended, arrived, failed_again], 901), {})

    def test_an_unused_turn_moves_to_the_back_and_two_in_a_row_end_the_wait(self):
        first_turn = [entry("beta", "refused: global_cap", 100), entry("beta", "turn", 200)]
        moved = slot_queue.waiting(first_turn, 200 + slot_queue.TURN_SECONDS)
        self.assertEqual(moved["beta"], dict(place=200 + slot_queue.TURN_SECONDS, turn=None, unused=1))
        second_turn = first_turn + [entry("beta", "turn", 600)]
        self.assertEqual(slot_queue.waiting(second_turn, 600 + slot_queue.TURN_SECONDS), {})
        used_between = first_turn + [entry("beta", "refused: global_cap", 560), entry("beta", "turn", 600)]
        kept = slot_queue.waiting(used_between, 600 + slot_queue.TURN_SECONDS)
        self.assertEqual(kept["beta"]["unused"], 1)


if __name__ == "__main__":
    unittest.main()
