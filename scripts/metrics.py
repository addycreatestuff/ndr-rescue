"""Metrics from the saved timeline, against the pilot targets.
    python -m scripts.metrics [app.db]
"""
import datetime, statistics, sys
from ndr_rescue.store import Store

FIXES = {"reattempt: saved", "address_update: saved", "prepaid: saved"}


def seconds(iso):
    when = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return when.replace(tzinfo=when.tzinfo or datetime.timezone.utc).timestamp()


def compute(store):
    chats = {}
    for at, chat_id, kind, text in store.run(
            "SELECT at, chat_id, kind, text FROM events ORDER BY rowid"):
        c = chats.setdefault(chat_id, {"tms": set()})
        if kind == "failed_at" and text:
            c["failed"] = seconds(text)
        elif kind == "agent":
            c.setdefault("contacted", at)
        elif kind == "customer":
            c["replied"] = True
        elif kind == "status":
            c["status"] = text
        elif kind == "tms":
            c["tms"].add(text)
            if text in FIXES:
                c.setdefault("fixed", at)
    reached = [c for c in chats.values() if "contacted" in c]
    waits = [c["contacted"] - c["failed"] for c in reached if "failed" in c]
    fixes = [c["fixed"] - c["failed"] for c in reached if "fixed" in c and "failed" in c]
    fixed = sum("fixed" in c for c in reached)
    return {
        "contacted": len(reached),
        "replied": sum("replied" in c for c in reached),
        "fix captured": fixed,
        "fix captured %": round(100 * fixed / len(reached), 1) if reached else None,
        "RTO confirmed": sum("rto: saved" in c["tms"] for c in reached),
        "opted out": sum(any(t.startswith("opt_out") for t in c["tms"]) for c in reached),
        "with the desk": sum(c.get("status") == "handoff" for c in reached),
        "contacted within 30 min %":
            round(100 * sum(w <= 1800 for w in waits) / len(waits), 1) if waits else None,
        "median hours to resolve":
            round(statistics.median(fixes) / 3600, 2) if fixes else None,
    }


if __name__ == "__main__":
    result = compute(Store(sys.argv[1] if len(sys.argv) > 1 else "app.db"))
    for name, value in result.items():
        print(f"{name:28} {'no data' if value is None else value}")
    print("""
Targets
  Median time to resolve < 2 h : see above (test replies are not real customers)
  Contact within 30 minutes    : see above
  RTO rate 31% -> below 24%    : NOT MEASURABLE, no delivery or return results
  Re-attempt success > 70%     : NOT MEASURABLE, no delivery results
  Cost per rescue <= Rs 10     : NOT MEASURABLE, no paid AI or messaging yet""")