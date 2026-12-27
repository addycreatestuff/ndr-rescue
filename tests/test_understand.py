import unittest
from ndr_rescue.understand import outcome


def action(*turns):
    return outcome(list(turns))["action"]


class Tests(unittest.TestCase):
    def test_stop_in_a_complaint_is_not_opt_out(self):
        self.assertEqual(action("STOP"), "opt_out")
        self.assertEqual(action("You idiots, stop wasting my time"), "close_politely")

    def test_nothing_is_final_without_a_yes(self):
        self.assertEqual(action("tomorrow evening"), "unconfirmed")
        self.assertEqual(action("tomorrow evening", "no, that is wrong"), "unconfirmed")

    def test_later_choice_wins(self):
        got = outcome(["tomorrow evening", "actually parso subah", "haan"])
        self.assertEqual((got["day_offset"], got["slot"]), (2, "morning"))

    def test_conflicting_days_are_not_guessed(self):
        self.assertNotEqual(action("kal nahi, parso shaam", "haan"), "reattempt")

    def test_refusing_an_option_does_not_choose_it(self):
        self.assertNotEqual(action("Don't cancel, I will take it", "haan"), "rto")
        got = action("I can't pay online, bring it tomorrow evening", "yes")
        self.assertEqual(got, "reattempt")

    def test_off_topic(self):
        self.assertEqual(action("आज मैच कौन जीता?"), "redirect")


if __name__ == "__main__":
    unittest.main()