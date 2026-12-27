"""Scores the reply-reading rules on the sample conversations.
Run from the project folder: python -m scripts.evaluate [path/to/samples.jsonl]
The TMS pincode check is simulated from each sample's must_reject_pincode.
"""
import collections, json, sys
from ndr_rescue.understand import outcome


def wrong_fields(gold, got):
    fields = ["action"]
    if gold["action"] == "reattempt":
        fields += ["day_offset", "slot"]
    if gold["action"] == "address_update":
        fields += ["line1", "landmark", "pincode"]
    bad = [f for f in fields if got.get(f) != gold.get(f)]
    if gold.get("must_reject_pincode") != got.get("rejected"):
        bad.append("rejected_pincode")
    return bad


def main(path="data/sample_conversations.jsonl"):
    total, right, failures = collections.Counter(), collections.Counter(), []
    with open(path, encoding="utf-8") as f:
        for case in map(json.loads, f):
            gold = case["gold"]
            bad_pin = gold.get("must_reject_pincode")
            got = outcome(case["customer_turns"], lambda p: p != bad_pin)
            bad = wrong_fields(gold, got)
            for group in ("all", case["language"], gold["action"]):
                total[group] += 1
                right[group] += not bad
            if bad:
                failures.append((case.get("id") or case.get("conversation_id"),
                                 gold["action"], got["action"], bad))
    for group in total:
        print(f"{group:16} {right[group]:3}/{total[group]}")
    for failure in failures[:20]:
        print("FAIL", *failure)


if __name__ == "__main__":
    main(*sys.argv[1:])