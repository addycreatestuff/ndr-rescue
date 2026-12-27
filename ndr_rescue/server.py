"""Web chat and test hooks.  Run: python -m ndr_rescue.server
Settings (environment or .env): TMS_API_KEY, EVAL_HOOKS=1, HOST, PORT,
OUTREACH=1, OUTREACH_LIMIT, OUTREACH_EVERY_MIN, REMIND_AFTER_MIN.
"""
import json, os, re, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .agent import Conversation
from .smart import call_model
from .store import Store, phone_hash
from .tms_client import TMSClient
from .understand import PROMISE, has
from scripts.metrics import compute

BASE = "https://d2fx6o52qv8n2b.cloudfront.net"
PAGE = Path(__file__).with_name("chat.html")


def load_env(path=".env"):
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            name, found, value = line.strip().partition("=")
            if found and not name.startswith("#"):
                os.environ.setdefault(name, value)


def find(value, *keys):
    """First dict, at any depth, holding all the keys."""
    if isinstance(value, dict) and all(k in value for k in keys):
        return value
    children = value.values() if isinstance(value, dict) else value
    if isinstance(value, (dict, list)):
        for child in children:
            if (found := find(child, *keys)) is not None:
                return found


class App:
    def __init__(self, client_factory, store=None):
        self.factory, self.clients, self.tenants = client_factory, {}, {}
        self.store = store or Store()
        self.lock, self.chat_locks = threading.Lock(), {}

    def client(self, key):
        with self.lock:
            if key not in self.clients:
                tms = self.clients[key] = self.factory(key)
                self.tenants[tenant_of(tms)] = tms
                threading.Thread(target=tms.replay, daemon=True).start()
            return self.clients[key]

    def start(self, key, awb):
        tms = self.client(key)
        ndr = find(tms.get_ndr(awb), "reason_code", "awb")
        if ndr is None:
            raise LookupError("no NDR found for that AWB")
        self.store.claim(tenant_of(tms), ndr.get("ndr_id", awb))
        return self.open(tms, ndr)

    def open(self, tms, ndr, priority=True):
        awb = ndr["awb"]
        ndr.setdefault("brand", "Dellivery")
        ndr.setdefault("customer", {})
        phone = ndr["customer"].get("phone")
        ndr["phone_hash"] = phone and phone_hash(phone)
        chat = Conversation(tms, ndr)
        if tms.shipment(awb, priority=priority).get("opted_out") or self.store.is_blocked(ndr["phone_hash"]):
            chat.status, replies = "closed", []  # never message after STOP
            self.store.log(chat, "not contacted", "opted out")
        else:
            self.store.log(chat, "failed_at", ndr.get("attempted_at", ""))
            replies = chat.start()
        self.record(chat, replies)
        return {"conversation_id": chat.id, "awb": awb, "messages": wrap(replies)}

    def record(self, chat, replies):
        for action in chat.actions:
            self.store.log(chat, "tms", action)
            if action.startswith("opt_out"):
                self.store.block(chat.ndr.get("phone_hash"))
        for note in chat.notes:
            self.store.log(chat, "guard", note)
        for reply in replies:
            self.store.log(chat, "agent", reply)
        self.store.log(chat, "status", chat.status)
        self.store.save(chat, tenant_of(chat.tms))

    def sweep(self, key, limit=10):
        """Contact open NDRs not yet messaged, newest first. limit 0 means all."""
        tms, done = self.client(key), []
        ndrs = sorted(tms.list_ndrs("open"), reverse=True,
                      key=lambda n: n.get("attempted_at", ""))
        for ndr in ndrs:
            if limit and len(done) >= limit:
                break
            ident = tenant_of(tms), ndr.get("ndr_id", ndr["awb"])
            if not self.store.claim(*ident):
                continue
            try:
                self.open(tms, ndr, priority=False)
                done.append(ndr["awb"])
            except Exception as e:  # try this one again next round
                self.store.unclaim(*ident)
                print(f"outreach failed for {ndr['awb']}: {type(e).__name__}")
        return done

    def outreach_forever(self, key, minutes, limit):
        while True:
            try:
                done = self.sweep(key, limit)
                print(f"outreach: contacted {len(done)} {done[:10]}", flush=True)
            except Exception as e:
                print(f"outreach round failed: {type(e).__name__}", flush=True)
            time.sleep(minutes * 60)

    def chat_lock(self, chat_id):
        with self.lock:
            return self.chat_locks.setdefault(chat_id, threading.Lock())

    def console_list(self, status="", reason=""):
        rows = self.store.run(
            "SELECT c.id, c.state FROM chats c JOIN events e ON e.chat_id=c.id"
            " GROUP BY c.id ORDER BY MAX(e.rowid) DESC")
        chats = []
        for chat_id, state in rows:
            s = json.loads(state)
            row = {"id": chat_id, "awb": s["ndr"]["awb"], "status": s["status"],
                   "reason": s["ndr"]["reason_code"]}
            if status in ("", row["status"]) and reason in ("", row["reason"]):
                chats.append(row)
        return {"chats": chats[:200], "metrics": compute(self.store)}

    def console_chat(self, chat_id):
        chat = self.store.load(chat_id, self.tenants)
        rows = self.store.run(
            "SELECT kind, text FROM events WHERE chat_id=? AND kind NOT IN"
            " ('status','failed_at') ORDER BY rowid", chat_id)
        return {"awb": chat.ndr["awb"], "status": chat.status,
                "events": [{"kind": k, "text": t} for k, t in rows]}

    def desk(self, chat_id, action, text=""):
        with self.chat_lock(chat_id):
            chat = self.store.load(chat_id, self.tenants)
            stopped = self.store.is_blocked(chat.ndr.get("phone_hash")) or any(
                e["text"].startswith("opt_out")
                for e in self.store.timeline(chat.ndr["awb"]) if e["kind"] == "tms")
            if stopped:
                raise ValueError("This customer opted out and cannot be messaged")
            if action == "takeover":
                chat.status = "human"
            elif chat.status != "human":
                raise ValueError("Take over the conversation first")
            elif action == "release":
                chat.status, chat.turns = "open", []
            elif has(PROMISE, text):
                raise ValueError("Refunds, discounts and free delivery cannot be offered")
            if action == "say":
                self.store.log(chat, "desk", text)
            else:
                self.store.log(chat, "desk action", action)
            self.store.log(chat, "status", chat.status)
            self.store.save(chat, tenant_of(chat.tms))
            return {}

    def turn(self, chat_id, text=None):
        """A customer message, or a reminder check when text is None."""
        with self.chat_lock(chat_id):
            chat = self.store.load(chat_id, self.tenants)
            if text is None:
                before = chat.status, chat.reminded
                replies = chat.reminder()
                if before == (chat.status, chat.reminded):
                    return []
            else:
                self.store.log(chat, "customer", text)
                replies = chat.receive(text)
            self.record(chat, replies)
            return replies

    def message(self, chat_id, text):
        return {"messages": wrap(self.turn(chat_id, text))}

    def remind_forever(self, minutes):
        while True:
            time.sleep(30)
            for chat_id in self.store.quiet_since(time.time() - minutes * 60):
                try:
                    self.turn(chat_id)
                except KeyError:
                    pass  # belongs to a key not loaded since the restart

    def route(self, path, body):
        hooks = os.environ.get("EVAL_HOOKS") == "1"
        if hooks and path == "/api/eval/conversations":
            return self.start(body["tms_api_key"], body["awb"])
        if hooks and (m := re.fullmatch(r"/api/eval/conversations/(\w+)/messages", path)):
            return self.message(m[1], body["text"])
        key = os.environ.get("TMS_API_KEY")
        if path == "/api/chat/start":
            awb = body.get("awb")
            if not awb:  # make a fresh made-up NDR in your sandbox
                made = self.client(key)._send("POST", "/v1/sandbox/ndr", {
                    "reason_code": body["reason_code"], "language": body["language"],
                    "customer_name": "Test User"})
                awb = find(made, "awb")["awb"]
            return self.start(key, awb)
        if path == "/api/chat/message":
            return self.message(body["conversation_id"], body["text"])
        if path == "/api/chat/shipment":
            return {"tms": self.client(key).shipment(body["awb"]),
                    "agent_timeline": self.store.timeline(body["awb"])}
        if path == "/api/console/list":
            return self.console_list(body["status"], body["reason"])
        if path == "/api/console/chat":
            return self.console_chat(body["id"])
        if m := re.fullmatch(r"/api/console/(takeover|release|say)", path):
            return self.desk(body["id"], m[1], body.get("text", ""))
        raise FileNotFoundError


def tenant_of(tms):
    return getattr(tms, "tenant", "test")


def wrap(replies):
    return [{"text": r} for r in replies]


def make_server(app, host="127.0.0.1", port=8000):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, data, kind="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            # The browser chat uses your own key, so it is for this computer only.
            pages = {"/": PAGE, "/console": PAGE.with_name("console.html")}
            if self.path in pages and host == "127.0.0.1":
                self.reply(200, pages[self.path].read_bytes(), "text/html")
            else:
                self.reply(404, b"{}")

        def do_POST(self):
            status, result = 200, None
            try:
                if host != "127.0.0.1" and self.path.startswith(("/api/chat/", "/api/console/")):
                    raise FileNotFoundError
                length = min(int(self.headers.get("Content-Length", 0)), 10_000)
                result = app.route(self.path, json.loads(self.rfile.read(length)))
            except FileNotFoundError:
                status, result = 404, {"error": "not found"}
            except Exception as e:  # report the kind of failure, not customer data
                status, result = 502, {"error": f"{type(e).__name__}: {str(e)[:120]}"}
            self.reply(status, json.dumps(result).encode())

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer((host, port), Handler)


if __name__ == "__main__":
    load_env()
    if not os.environ.get("TMS_API_KEY"):
        raise SystemExit("No TMS_API_KEY. Run: python -m scripts.explore_sandbox")
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", 8000))
    if os.environ.get("LLM_API_KEY") and os.environ.get("LLM_MODEL"):
        Conversation.ask = staticmethod(call_model)
        print("AI model on:", os.environ["LLM_MODEL"])
    app = App(lambda key: TMSClient(BASE, key))
    app.client(os.environ["TMS_API_KEY"])  # so saved chats can resume
    minutes = float(os.environ.get("REMIND_AFTER_MIN", 30))
    threading.Thread(target=app.remind_forever, args=(minutes,), daemon=True).start()
    if os.environ.get("OUTREACH") == "1":
        threading.Thread(target=app.outreach_forever, daemon=True, args=(
            os.environ["TMS_API_KEY"],
            float(os.environ.get("OUTREACH_EVERY_MIN", 5)),
            int(os.environ.get("OUTREACH_LIMIT", 10)))).start()
    print(f"Open http://{host}:{port}", flush=True)
    make_server(app, host, port).serve_forever()