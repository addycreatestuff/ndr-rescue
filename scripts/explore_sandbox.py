"""Creates a sandbox key, tries one reschedule on a made-up shipment and prints
the SHAPE of each response. Keys and customer details are never printed.
Run from the project folder: python -m scripts.explore_sandbox
"""
import json, os, urllib.request, uuid
from ndr_rescue.tms_client import TMSClient, allowed_dates

BASE = "https://d2fx6o52qv8n2b.cloudfront.net"
SAFE = {"status", "type", "action", "event", "kind", "state", "slot", "date",
        "mode", "next_page", "serviceable"}


def shape(v, name=""):
    if isinstance(v, dict):
        return {k: shape(x, k) for k, x in v.items()}
    if isinstance(v, list):
        return [shape(x, name) for x in v[:8]]
    return v if name in SAFE else type(v).__name__


def find(v, word):
    if isinstance(v, dict):
        for k, x in v.items():
            if word in k.lower() and isinstance(x, str):
                return x
            if found := find(x, word):
                return found


def api_key():
    if os.path.exists(".env"):
        for line in open(".env"):
            if line.startswith("TMS_API_KEY="):
                return line.split("=", 1)[1].strip()
    req = urllib.request.Request(
        BASE + "/v1/sandbox/tenants", json.dumps({"name": "ndr-rescue"}).encode(),
        {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        reply = json.load(r)
    key = find(reply, "key") or find(reply, "token")
    if not key:
        raise SystemExit(f"No key found. Response shape: {shape(reply)}")
    with open(".env", "a") as f:
        f.write(f"\nTMS_API_KEY={key}\n")
    return key


def show(title, value):
    print(f"\n== {title}\n{json.dumps(shape(value), indent=1)}")


def main():
    tms = TMSClient(BASE, api_key())
    show("NDR page", tms.get("/v1/ndr", {"status": "open", "page": 1, "per_page": 1}))
    made = tms._send("POST", "/v1/sandbox/ndr", {
        "reason_code": "CUSTOMER_NOT_REACHABLE", "language": "en",
        "customer_name": "Test User"})
    show("new test NDR", made)
    awb = find(made, "awb")
    if not awb:
        raise SystemExit("No AWB in that response; paste the output so far.")
    body = {"date": allowed_dates()[-1], "slot": "morning", "note": "test"}
    header = {"Idempotency-Key": uuid.uuid4().hex}
    path = f"/v1/shipments/{awb}/reattempt"
    for n in (1, 2):  # same key twice: the timeline should show one re-attempt
        show(f"reattempt, send {n}", tms._send("POST", path, body, header))
    show("shipment after", tms.shipment(awb))
    show("pincode", tms.pincode("560001"))


if __name__ == "__main__":
    main()