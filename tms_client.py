"""Resilient TMS client (stdlib only).

Idempotency-Key: the TMS dedupes on it (kick-off call, Karan). The `applied`
read-back before a retry is a second safeguard.

UNVERIFIED against the sandbox docs: the Authorization header and the
"data" / "next_cursor" / "cursor" pagination fields.
"""
import hashlib, http.client, json, random, sqlite3, threading, time
import urllib.error, urllib.parse, urllib.request
from collections import deque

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
    def __init__(self, base_url, api_key, applied, db_path="outbox.db",
                 transport=urllib_transport, limiter=None, max_attempts=5,
                 sleep=time.sleep):
        """applied(client, ndr_id, path, body) -> bool reads the TMS and says
        whether this write already took effect."""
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
        params, seen = dict(params or {}), set()
        while True:
            page = self.get(path, params, priority=False)
            yield from page["data"]
            cursor = page.get("next_cursor")
            if not cursor:
                return
            if cursor in seen:
                raise Unavailable("pagination cursor repeated")
            seen.add(cursor)
            params["cursor"] = cursor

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
        done = lambda: self.applied(self, ndr_id, path, body)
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