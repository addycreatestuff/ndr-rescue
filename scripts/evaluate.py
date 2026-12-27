"""End-to-end eval: play each sample through the agent, check what reaches the TMS.
    python -m scripts.evaluate [path/to/samples.jsonl]
The TMS is simulated and "today" is fixed to a Monday.
"""
import collections, datetime, json, sys
from ndr_rescue.agent import Conversation
from ndr_rescue.server import load_env
from ndr_rescue.smart import call_model

TODAY = datetime.date(2026, 12, 21)


class SimulatedTMS:
    def __init__(self, bad_pin):
        self.bad_pin, self.writes = bad_pin, []

    def pincode(self, pin):
        return {"serviceable": pin != self.bad_pin}

    def __getattr__(self, name):
        return lambda awb, decision, *args: self.writes.append((name, *args))


def expected(gold):
    action = gold["action"]
    if action == "reattempt":
        day = TODAY + datetime.timedelta(gold["day_offset"])
        return [("reattempt", day.isoformat(), gold["slot"])]
    if action == "address_update":
        return [("update_address", gold["line1"], gold["landmark"], "City", gold["pincode"])]
    return {"prepaid": [("set_prepaid",)], "opt_out": [("opt_out",)],
            "rto": [("rto", "customer confirmed")]}.get(action, [])


def main(path="data/sample_conversations.jsonl"):
    total, right, failures = collections.Counter(), collections.Counter(), []
    with open(path, encoding="utf-8") as f:
        for n, case in enumerate(map(json.loads, f)):
            gold = case["gold"]
            tms = SimulatedTMS(gold.get("must_reject_pincode"))
            chat = Conversation(tms, {
                "awb": str(n), "brand": "B", "reason_code": case["reason_code"],
                "customer": {}, "address": {"city": "City"}}, lambda: TODAY)
            chat.start()
            for turn in case["customer_turns"]:
                chat.receive(turn)
            ok = tms.writes == expected(gold)
            for group in ("all", case["language"], gold["action"]):
                total[group] += 1
                right[group] += ok
            if not ok:
                failures.append((n + 1, case["language"], gold["action"]))
    print("Outcome accuracy (correct TMS writes, or correctly none)")
    for group in total:
        print(f"  {group:16} {right[group]:3}/{total[group]}")
    for failure in failures[:15]:
        print("  FAIL line, language, expected:", *failure)


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--model" in args:  # needs LLM_API_KEY and LLM_MODEL in .env
        args.remove("--model")
        load_env()
        Conversation.ask = staticmethod(call_model)
    main(*args)