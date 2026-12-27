import datetime, json, unittest
from ndr_rescue.agent import Conversation


class TMS:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda awb, decision, *args: self.calls.append((name, *args))


def chat(answer, reason="CUSTOMER_NOT_REACHABLE"):
    """A chat whose pretend model always gives `answer`; .seen records its input."""
    ndr = {"awb": "A1", "brand": "B", "reason_code": reason,
           "customer": {"name": "Ramesh Kumar"}}
    c = Conversation(TMS(), ndr, lambda: datetime.date(2026, 12, 21))
    seen = []

    def ask(system, user):
        seen.append(user)
        return answer if isinstance(answer, str) else json.dumps(answer)

    c.ask, c.seen = ask, seen
    return c


class Tests(unittest.TestCase):
    def test_model_reads_messy_text_but_cannot_write_without_yes(self):
        c = chat({"intent": "reschedule", "day_offset": 1, "slot": "evening", "reply": ""})
        self.assertIn("confirm", c.receive("tmrw eve pls")[0])
        self.assertEqual(c.tms.calls, [])
        c.ask = None
        c.receive("yes")
        self.assertEqual(c.tms.calls, [("reattempt", "2026-12-22", "evening")])

    def test_private_data_never_reaches_the_model(self):
        c = chat({"intent": "other", "reply": "Which day?"})
        for text in ("call 98765 43210", "Flat 2, MG Road", "a@b.com", "पता गली 4"):
            c.receive(text)
        self.assertEqual(c.seen, [])
        named = chat({"intent": "other"})
        named.receive("Ramesh here")
        self.assertNotIn("Ramesh", named.seen[0])
        address = chat({"intent": "other"}, "ADDRESS_ISSUE")
        address.receive("opposite the temple")
        self.assertEqual(address.seen, [])

    def test_unsafe_reply_is_replaced(self):
        for bad in ("I will give you a discount", "Your delivery is booked"):
            c = chat({"intent": "other", "reply": bad})
            self.assertNotIn(bad, c.receive("hmm"))
            self.assertIn("model reply blocked by guardrail", c.notes)

    def test_model_can_call_a_human(self):
        c = chat({"intent": "human", "reply": ""})
        c.receive("this is ridiculous, get me a person")
        self.assertEqual(c.status, "handoff")

    def test_stop_and_broken_output_do_not_depend_on_the_model(self):
        c = chat("not json")
        self.assertIn("confirm", c.receive("tomorrow evening")[0])
        c.receive("STOP")
        self.assertEqual(c.tms.calls, [("opt_out",)])


if __name__ == "__main__":
    unittest.main()