import json, os, tempfile, threading, unittest, urllib.request
from ndr_rescue.server import App, make_server
from ndr_rescue.store import Store
from scripts.metrics import compute


class TMS:
    writes = []

    def replay(self):
        pass

    def list_ndrs(self, status):
        return [{"ndr_id": n, "awb": n, "attempted_at": f"2026-12-2{at}T10:00:00Z",
                 "reason_code": "COD_NOT_READY"}
                for n, at in (("old", "1"), ("new", "3"), ("mid", "2"))]

    def shipment(self, awb, priority=True):
        return {"opted_out": awb == "STOPPED"}

    def opt_out(self, awb, decision):
        pass

    def get_ndr(self, awb):
        return {"data": [{"awb": awb, "reason_code": "CUSTOMER_NOT_REACHABLE",
                          "customer": {"phone": "9000000001"}}]}

    def reattempt(self, awb, decision, date, slot):
        self.writes.append((awb, slot))


class Tests(unittest.TestCase):
    def test_eval_hooks_reach_the_tms(self):
        os.environ["EVAL_HOOKS"] = "1"
        self.addCleanup(os.environ.pop, "EVAL_HOOKS")
        server = make_server(App(lambda key: TMS(), Store(":memory:")), port=0)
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

    def app(self, path):
        app = App(lambda key: TMS(), Store(path))
        app.client("k")
        return app

    def test_chat_survives_restart(self):
        path = os.path.join(tempfile.mkdtemp(), "a.db")
        chat_id = self.app(path).start("k", "A2")["conversation_id"]
        self.assertTrue(self.app(path).message(chat_id, "tomorrow evening")["messages"])

    def test_no_message_after_stop(self):
        app = self.app(":memory:")
        self.assertEqual(app.start("k", "STOPPED")["messages"], [])
        app.message(app.start("k", "A3")["conversation_id"], "STOP")
        self.assertEqual(app.start("k", "A4")["messages"], [])  # same phone

    def test_outreach_newest_first_and_only_once(self):
        app = self.app(":memory:")
        self.assertEqual(app.sweep("k", limit=2), ["new", "mid"])
        self.assertEqual(app.sweep("k", limit=0), ["old"])
        self.assertEqual(app.sweep("k"), [])
        self.assertEqual(compute(app.store)["contacted"], 3)

    def test_desk_takeover_silences_agent_but_keeps_stop(self):
        app = self.app(":memory:")
        chat_id = app.start("k", "A5")["conversation_id"]
        with self.assertRaises(ValueError):
            app.desk(chat_id, "say", "hello")
        app.desk(chat_id, "takeover")
        self.assertEqual(app.message(chat_id, "tomorrow evening")["messages"], [])
        with self.assertRaises(ValueError):
            app.desk(chat_id, "say", "I can give a discount")
        app.desk(chat_id, "say", "How can I help?")
        app.message(chat_id, "STOP")
        with self.assertRaises(ValueError):
            app.desk(chat_id, "say", "one more thing")
        self.assertEqual(app.console_list("closed")["chats"][0]["awb"], "A5")


if __name__ == "__main__":
    unittest.main()