import datetime, json, os, tempfile, unittest
from ndr_rescue.tms_client import TMSClient, RateLimiter, Rejected, Unavailable, allowed_dates


class FakeTMS:
    def __init__(self, honours_keys=True):
        self.honours, self.faults, self.writes, self.keys = honours_keys, [], [], set()

    def __call__(self, method, url, headers, body):
        fault = self.faults.pop(0) if self.faults else "ok"
        if fault == "500":
            return 500, {}, b""
        if fault == "422":
            return 422, {}, b"unserviceable pincode"
        if method == "GET":
            second = "page=2" in url
            page = {"data": [2] if second else [1], "next_page": None if second else 2}
            return 200, {}, json.dumps(page).encode()
        key = headers["Idempotency-Key"]
        if not (self.honours and key in self.keys):
            self.writes.append(json.loads(body))
            self.keys.add(key)
        if fault == "lost":  # applied, but the reply never arrives
            raise TimeoutError
        return 200, {}, b"{}"


class Clock:
    now = 0.0
    def __call__(self): return self.now
    def sleep(self, s): self.now += s


A, B = {"slot": "morning"}, {"slot": "evening"}


class Tests(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "t.db")

    def client(self, tms, attempts=5):
        applied = lambda c, ndr, path, body: bool(tms.writes) and tms.writes[-1] == body
        return TMSClient("http://x", "k", applied, self.db, tms,
                         RateLimiter(limit=1000), attempts, sleep=lambda s: None)

    def write(self, c, decision, body):
        return c.write("N1", decision, "next_step", "/w", body)

    def test_lost_response_never_duplicates(self):
        for honours in (True, False):
            self.setUp()
            tms = FakeTMS(honours)
            tms.faults = ["lost"]
            self.assertEqual(self.write(self.client(tms), "d1", A)[0], "done")
            self.assertEqual(tms.writes, [A])

    def test_restart_finishes_without_duplicate(self):
        tms = FakeTMS(honours_keys=False)
        tms.faults = ["lost"]
        with self.assertRaises(Unavailable):
            self.write(self.client(tms, attempts=1), "d1", A)
        c = self.client(tms)
        c.replay()
        self.assertEqual(self.write(c, "d1", A)[0], "done")
        self.assertEqual(tms.writes, [A])

    def test_newer_decision_cancels_unsent_one(self):
        tms = FakeTMS()
        tms.faults = ["500"]
        c = self.client(tms, attempts=1)
        with self.assertRaises(Unavailable):
            self.write(c, "d1", A)
        self.write(c, "d2", B)
        c.replay()
        self.assertEqual(tms.writes, [B])

    def test_changing_mind_back_is_sent(self):
        tms = FakeTMS()
        c = self.client(tms)
        for decision, body in (("d1", A), ("d2", B), ("d3", A)):
            self.write(c, decision, body)
        self.assertEqual(tms.writes, [A, B, A])

    def test_rejection_is_not_retried(self):
        tms = FakeTMS()
        tms.faults = ["422", "ok"]
        with self.assertRaises(Rejected):
            self.write(self.client(tms), "d1", A)
        self.assertEqual(tms.faults, ["ok"])

    def test_pagination_survives_500(self):
        tms = FakeTMS()
        tms.faults = ["ok", "500"]
        self.assertEqual(list(self.client(tms).paginate("/ndrs")), [1, 2])

    def test_rate_limit_keeps_room_for_customers(self):
        k = Clock()
        r = RateLimiter(clock=k, sleep=k.sleep)
        for _ in range(22):
            r.acquire(priority=False)
        for _ in range(8):
            r.acquire()
        self.assertEqual(k.now, 0)
        r.acquire()
        self.assertEqual(k.now, 61)

    def test_endpoint_paths(self):
        seen = []
        def tms(method, url, headers, body):
            seen.append((method, url[len("http://x"):], "Idempotency-Key" in headers))
            return 200, {}, b"{}"
        c = self.client(tms)
        c.reattempt("A/1", "d1", "2026-12-28", "morning")
        c.opt_out("A2", "d2")
        self.assertEqual(seen, [("POST", "/v1/shipments/A%2F1/reattempt", True),
                                ("POST", "/v1/shipments/A2/opt-out", True)])

    def test_no_sunday_reattempts(self):
        saturday = datetime.date(2026, 12, 26)
        self.assertEqual(allowed_dates(saturday),
                         ["2026-12-26", "2026-12-28", "2026-12-29"])


if __name__ == "__main__":
    unittest.main()