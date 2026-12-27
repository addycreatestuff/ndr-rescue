"""Resilient TMS client (stdlib only).

Endpoints follow the sandbox docs. Not yet run against the sandbox, and the docs
do not name the list field in a page of NDRs.
"""
import hashlib, http.client, json, random, sqlite3, threading, time
import urllib.error, urllib.parse, urllib.request
from collections import deque
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def allowed_dates(today=None):
    """Re-attempt dates: today to 3 days ahead in IST, never Sunday."""
    today = today or datetime.now(IST).date()
    days = (today + timedelta(i) for i in range(4))
    return [d.isoformat() for d in days if d.weekday() != 6]

RETRYABLE = {408, 429, 500, 502, 503, 504}


class Rejected(Exception):
    """The TMS refused the request; retrying will not help."""
    def __init__(self, status, body):
        super().__init__(f"TMS {status}: {body[:200]!r}")
        self.status = status


class Unavailable(Exception):
    """Gave up for now. For a write, the outcome is unknown."""


class RateLimiter:
    """Sliding window. Polling cannot use the slots reserved for customer work."""
    def __init__(self, limit=30, window=61, reserve=8,
                 clock=time.monotonic, sleep=time.sleep):
        self.limit, self.window, self.reserve = limit, window, reserve
        self.clock, self.sleep = clock, sleep
        self.calls, self.lock = deque(), threading.Lock()

    def acquire(self, priority=True):
        cap = self.limit if priority else self.limit - self.reserve
        while True:
            with self.lock:
                now = self.clock()
                while self.calls and self.calls[0] <= now - self.window:
                    self.calls.popleft()
                if len(self.calls) < cap:
                    self.calls.append(now)
                    return
                wait = self.calls[len(self.calls) - cap] + self.window - now
            self.sleep(wait)


_limiters = {}

def limiter_for(api_key):
    """One shared limiter per key, however many clients use it."""
    return _limiters.setdefault(api_key, RateLimiter())


def urllib_transport(method, url, headers, body):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


class TMSClient:
    def __init__(self, base_url, api_key, applied=None, db_path="outbox.db",
                 transport=urllib_transport, limiter=None, max_attempts=5,
                 sleep=time.sleep):
        """applied(client, ndr_id, path, body) -> bool is an optional read-back
        that says whether a write already took effect."""
        self.base, self.key, self.applied = base_url.rstrip("/"), api_key, applied
        self.transport, self.max_attempts, self.sleep = transport, max_attempts, sleep
        self.limiter = limiter or limiter_for(api_key)
        self.tenant = hashlib.sha256(api_key.encode()).hexdigest()[:16]
        self.lock = threading.RLock()  # writes are serialised
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS outbox(key TEXT PRIMARY KEY, tenant TEXT,"
            " ndr_id TEXT, decision_id TEXT, topic TEXT, path TEXT, body TEXT,"
            " status TEXT, response TEXT)")

    # ---- HTTP ----
    def _send(self, method, path, body=None, headers=None, priority=True,
              before_retry=None):
        url = self.base + path
        head = {"Authorization": f"Bearer {self.key}",
                "Content-Type": "application/json", **(headers or {})}
        data = None if body is None else json.dumps(body).encode()
        last = None
        for attempt in range(self.max_attempts):
            if attempt and before_retry and before_retry():
                return {}
            self.limiter.acquire(priority)
            retry_after = 0.0
            try:
                status, h, raw = self.transport(method, url, head, data)
                if status < 300:
                    return json.loads(raw or b"{}")
                if status not in RETRYABLE:
                    raise Rejected(status, raw)
                last = f"HTTP {status}"
                try:
                    retry_after = float(h.get("Retry-After", 0))
                except ValueError:
                    pass
            except (OSError, http.client.HTTPException, ValueError) as e:
                last = type(e).__name__
            if attempt < self.max_attempts - 1:
                backoff = random.uniform(0, min(20, 0.5 * 2 ** attempt))
                self.sleep(max(retry_after, backoff))
        raise Unavailable(f"{method} {path.split('?')[0]}: {last}")

    def get(self, path, params=None, priority=True):
        query = "?" + urllib.parse.urlencode(params) if params else ""
        return self._send("GET", path + query, priority=priority)

    def paginate(self, path, params=None):
        params = {"per_page": 50, **(params or {}), "page": 1}
        while True:
            page = self.get(path, params, priority=False)
            lists = [v for v in page.values() if isinstance(v, list)]
            if len(lists) != 1 or "next_page" not in page:
                raise Unavailable("unexpected page shape")
            yield from lists[0]
            following = page["next_page"]
            if following is None:
                return
            if following <= params["page"]:
                raise Unavailable("pagination did not advance")
            params["page"] = following

    # ---- endpoints ----
    def list_ndrs(self, status="open"):
        return self.paginate("/v1/ndr", {"status": status})

    def get_ndr(self, awb):
        return self.get("/v1/ndr", {"awb": awb})

    def shipment(self, awb, priority=True):
        return self.get(self._shipment(awb), priority=priority)

    def pincode(self, pincode):
        return self.get("/v1/pincodes/" + urllib.parse.quote(str(pincode), safe=""))

    def register_webhook(self, url):
        return self._send("POST", "/v1/webhooks", {"url": url})

    @staticmethod
    def _shipment(awb, action=""):
        path = "/v1/shipments/" + urllib.parse.quote(awb, safe="")
        return f"{path}/{action}" if action else path

    def _act(self, awb, decision_id, topic, action, body):
        return self.write(awb, decision_id, topic, self._shipment(awb, action), body)

    def reattempt(self, awb, decision_id, date, slot, note=""):
        return self._act(awb, decision_id, "next_step", "reattempt",
                         {"date": date, "slot": slot, "note": note})

    def update_address(self, awb, decision_id, line1, landmark, city, pincode):
        return self._act(awb, decision_id, "address", "address",
                         {"line1": line1, "landmark": landmark, "city": city,
                          "pincode": pincode})

    def set_prepaid(self, awb, decision_id):
        return self._act(awb, decision_id, "payment", "payment-mode", {"mode": "prepaid"})

    def rto(self, awb, decision_id, reason):
        return self._act(awb, decision_id, "next_step", "rto", {"reason": reason})

    def opt_out(self, awb, decision_id):
        return self._act(awb, decision_id, "opt_out", "opt-out", {})

    # ---- write-backs ----
    def write(self, ndr_id, decision_id, topic, path, body):
        """decision_id identifies one customer confirmation. topic is 'next_step'
        (re-attempt or RTO) or 'address'; a newer decision on a topic cancels
        older unsent ones. Returns (status, response)."""
        key = hashlib.sha256(json.dumps(
            [self.tenant, ndr_id, decision_id, path]).encode()).hexdigest()
        text = json.dumps(body, sort_keys=True)
        with self.lock:
            row = self.db.execute(
                "SELECT status, body, response FROM outbox WHERE key=?", (key,)).fetchone()
            if row:
                if row[1] != text:
                    raise ValueError("decision_id reused with a different body")
                if row[0] == "pending":
                    return self._deliver(key, ndr_id, path, body, resumed=True)
                if row[0] == "rejected":
                    raise Rejected(422, b"rejected earlier")
                return row[0], json.loads(row[2] or "{}")
            with self.db:  # committed BEFORE the first send
                self.db.execute(
                    "UPDATE outbox SET status='superseded' WHERE tenant=? AND ndr_id=?"
                    " AND topic=? AND status='pending'", (self.tenant, ndr_id, topic))
                self.db.execute(
                    "INSERT INTO outbox VALUES(?,?,?,?,?,?,?,'pending',NULL)",
                    (key, self.tenant, ndr_id, decision_id, topic, path, text))
            return self._deliver(key, ndr_id, path, body, resumed=False)

    def _deliver(self, key, ndr_id, path, body, resumed):
        done = lambda: bool(self.applied and self.applied(self, ndr_id, path, body))
        try:
            if resumed and done():
                response = {}
            else:
                response = self._send("POST", path, body,
                                      {"Idempotency-Key": key}, before_retry=done)
        except Rejected:
            if not done():
                self._mark(key, "rejected")
                raise
            response = {}
        self._mark(key, "done", response)
        return "done", response

    def _mark(self, key, status, response=None):
        with self.db:
            self.db.execute("UPDATE outbox SET status=?, response=? WHERE key=?",
                            (status, json.dumps(response), key))

    def replay(self):
        """Run at startup and on a timer to finish writes left pending."""
        with self.lock:
            rows = self.db.execute(
                "SELECT key, ndr_id, path, body FROM outbox WHERE tenant=? AND"
                " status='pending' ORDER BY rowid", (self.tenant,)).fetchall()
            for key, ndr_id, path, body in rows:
                try:
                    self._deliver(key, ndr_id, path, json.loads(body), resumed=True)
                except (Rejected, Unavailable):
                    pass