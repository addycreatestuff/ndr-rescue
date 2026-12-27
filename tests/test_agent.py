import datetime, unittest
from ndr_rescue.agent import Conversation
from ndr_rescue.tms_client import Unavailable

SATURDAY = datetime.date(2026, 12, 26)


class TMS:
    def __init__(self, down=False):
        self.calls, self.down = [], down

    def __getattr__(self, name):
        def call(awb, decision, *args):
            self.calls.append((name, *args))
            if self.down:
                raise Unavailable
        return call


def chat(tms, today=SATURDAY - datetime.timedelta(2)):
    ndr = {"awb": "A1", "brand": "B", "reason_code": "CUSTOMER_NOT_REACHABLE",
           "customer": {"preferred_language": None}}
    return Conversation(tms, ndr, lambda: today)


class Tests(unittest.TestCase):
    def test_writes_once_after_yes_in_each_language(self):
        for ask, yes in (("tomorrow evening", "yes"), ("kal shaam", "haan"),
                         ("कल शाम", "हाँ"), ("நாளை மாலை", "ஆம்")):
            tms = TMS()
            c = chat(tms)
            c.receive(ask)
            self.assertEqual(tms.calls, [])
            c.receive(yes)
            self.assertEqual(tms.calls, [("reattempt", "2026-12-25", "evening")])

    def test_sunday_is_refused(self):
        tms = TMS()
        c = chat(tms, SATURDAY)
        self.assertIn("No delivery", c.receive("tomorrow evening")[0])
        c.receive("yes")
        self.assertEqual(tms.calls, [])

    def test_stop_then_silence(self):
        tms = TMS(down=True)
        c = chat(tms)
        self.assertEqual(len(c.receive("STOP")), 1)
        self.assertEqual(c.receive("hello"), [])
        self.assertEqual(tms.calls, [("opt_out",)])

    def test_unsaved_write_is_not_reported_as_done(self):
        c = chat(TMS(down=True))
        c.receive("tomorrow evening")
        self.assertIn("still saving", c.receive("yes")[0])

    def test_one_reminder_then_desk(self):
        c = chat(TMS())
        self.assertEqual(len(c.reminder()), 1)
        self.assertEqual(c.reminder(), [])
        self.assertEqual(c.status, "handoff")


if __name__ == "__main__":
    unittest.main()