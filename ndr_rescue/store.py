"""Saved conversations, per-shipment timeline and the do-not-contact list."""
import hashlib, json, re, sqlite3, threading, time

from .agent import Conversation


def phone_hash(phone):
    return hashlib.sha256(str(phone).encode()).hexdigest()


class Store:
    def __init__(self, path="app.db"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY, tenant TEXT, state TEXT);"
            "CREATE TABLE IF NOT EXISTS events(at REAL, chat_id TEXT, awb TEXT, kind TEXT, text TEXT);"
            "CREATE TABLE IF NOT EXISTS blocked(phone TEXT PRIMARY KEY);"
            "CREATE TABLE IF NOT EXISTS contacted(tenant TEXT, ndr_id TEXT,"
            " PRIMARY KEY(tenant, ndr_id));")

    def run(self, sql, *args):
        with self.lock, self.db:
            return self.db.execute(sql, args).fetchall()

    def save(self, chat, tenant):
        state = {k: v for k, v in vars(chat).items()
                 if k not in ("tms", "today", "ndr", "actions")}
        # Keep only what the agent needs: no name, phone or street address.
        ndr = chat.ndr
        state["ndr"] = {"awb": ndr["awb"], "brand": ndr["brand"],
                        "reason_code": ndr["reason_code"], "customer": {},
                        "address": {"city": ndr.get("address", {}).get("city", "")},
                        "phone_hash": ndr.get("phone_hash")}
        self.run("REPLACE INTO chats VALUES(?,?,?)", chat.id, tenant, json.dumps(state))

    def load(self, chat_id, clients):
        """clients maps tenant to TMS client. Raises KeyError if unknown."""
        rows = self.run("SELECT tenant, state FROM chats WHERE id=?", chat_id)
        if not rows:
            raise KeyError("unknown conversation")
        state = json.loads(rows[0][1])
        chat = Conversation(clients[rows[0][0]], state.pop("ndr"))
        vars(chat).update(state)
        return chat

    def log(self, chat, kind, text=""):
        text = re.sub(r"(?<!\d)(\+?91[- ]?)?[6-9]\d{9}(?!\d)", "[phone]", text)
        self.run("INSERT INTO events VALUES(?,?,?,?,?)",
                 time.time(), chat.id, chat.ndr["awb"], kind, text)

    def timeline(self, awb):
        rows = self.run("SELECT at, kind, text FROM events WHERE awb=? ORDER BY rowid", awb)
        return [{"at": at, "kind": kind, "text": text} for at, kind, text in rows]

    def quiet_since(self, cutoff):
        rows = self.run(
            "SELECT c.id FROM chats c JOIN events e ON e.chat_id=c.id"
            " GROUP BY c.id HAVING MAX(e.at) < ?", cutoff)
        return [r[0] for r in rows]

    def claim(self, tenant, ndr_id):
        """True only the first time, so no NDR is messaged twice."""
        with self.lock, self.db:
            return self.db.execute("INSERT OR IGNORE INTO contacted VALUES(?,?)",
                                   (tenant, ndr_id)).rowcount == 1

    def unclaim(self, tenant, ndr_id):
        self.run("DELETE FROM contacted WHERE tenant=? AND ndr_id=?", tenant, ndr_id)

    def block(self, hashed):
        if hashed:
            self.run("INSERT OR IGNORE INTO blocked VALUES(?)", hashed)

    def is_blocked(self, hashed):
        return bool(self.run("SELECT 1 FROM blocked WHERE phone=?", hashed))