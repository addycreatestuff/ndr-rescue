import json, os, threading, unittest, urllib.request
from ndr_rescue.server import App, make_server


class TMS:
    writes = []

    def replay(self):
        pass

    def get_ndr(self, awb):
        return {"data": [{"awb": awb, "reason_code": "CUSTOMER_NOT_REACHABLE"}]}

    def reattempt(self, awb, decision, date, slot):
        self.writes.append((awb, slot))


class Tests(unittest.TestCase):
    def test_eval_hooks_reach_the_tms(self):
        os.environ["EVAL_HOOKS"] = "1"
        self.addCleanup(os.environ.pop, "EVAL_HOOKS")
        server = make_server(App(lambda key: TMS()), port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/api/eval/conversations"

        def post(u, body):
            with urllib.request.urlopen(u, json.dumps(body).encode()) as r:
                return json.load(r)

        started = post(url, {"awb": "A1", "tms_api_key": "k"})
        self.assertTrue(started["messages"][0]["text"])
        turns = f"{url}/{started['conversation_id']}/messages"
        post(turns, {"text": "today evening"})
        post(turns, {"text": "yes"})
        # "today" is never offered on a Sunday
        from ndr_rescue.tms_client import allowed_dates, datetime, IST
        today = datetime.now(IST).date()
        expected = [("A1", "evening")] if today.isoformat() in allowed_dates() else []
        self.assertEqual(TMS.writes, expected)


if __name__ == "__main__":
    unittest.main()