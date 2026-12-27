"""Web chat and test hooks.  Run: python -m ndr_rescue.server
Settings (environment or .env): TMS_API_KEY, EVAL_HOOKS=1, HOST, PORT.
"""
import json, os, re, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .agent import Conversation
from .tms_client import TMSClient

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
    def __init__(self, client_factory):
        self.factory, self.clients, self.chats = client_factory, {}, {}
        self.lock = threading.Lock()

    def client(self, key):
        with self.lock:
            if key not in self.clients:
                self.clients[key] = self.factory(key)
                threading.Thread(target=self.clients[key].replay, daemon=True).start()
            return self.clients[key]

    def start(self, key, awb):
        tms = self.client(key)
        ndr = find(tms.get_ndr(awb), "reason_code", "awb")
        if ndr is None:
            raise LookupError("no NDR found for that AWB")
        ndr.setdefault("brand", "Dellivery")
        ndr.setdefault("customer", {})
        chat = Conversation(tms, ndr)
        self.chats[chat.id] = chat, threading.Lock()
        return {"conversation_id": chat.id, "awb": awb, "messages": wrap(chat.start())}

    def message(self, chat_id, text):
        chat, lock = self.chats[chat_id]
        with lock:
            return {"messages": wrap(chat.receive(text))}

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
            return self.client(key).shipment(body["awb"])
        raise FileNotFoundError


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
            if self.path == "/" and host == "127.0.0.1":
                self.reply(200, PAGE.read_bytes(), "text/html")
            else:
                self.reply(404, b"{}")

        def do_POST(self):
            status, result = 200, None
            try:
                if host != "127.0.0.1" and self.path.startswith("/api/chat/"):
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
    print(f"Open http://{host}:{port}")
    make_server(App(lambda key: TMSClient(BASE, key)), host, port).serve_forever()