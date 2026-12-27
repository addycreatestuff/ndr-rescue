"""One conversation about one failed delivery."""
import re, uuid
from datetime import datetime, timedelta

from . import smart
from .messages import DAY, LANGS, SLOT, say
from .tms_client import IST, Rejected, Unavailable, allowed_dates
from .understand import ABUSE, NO, OPT_OUT, PROMISE, has, outcome


def language(text, current):
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    if re.search(r"[\u0b80-\u0bff]", text):
        return "ta"
    if has(r"\b(haan|nahi|hai|kal|aaj|parso|chahiye|mera|shaam|subah|karo|bhej\w*)\b", text):
        return "hinglish"
    if has(r"\b(the|is|my|please|tomorrow|today|yes|deliver|want)\b", text):
        return "en"
    return current  # too short to tell


class Conversation:
    ask = None  # set to smart.call_model to use an AI model

    def __init__(self, tms, ndr, today=lambda: datetime.now(IST).date()):
        self.tms, self.ndr, self.today = tms, ndr, today
        self.id = uuid.uuid4().hex
        preferred = ndr["customer"].get("preferred_language")
        self.lang = preferred if preferred in LANGS else "en"
        self.turns, self.pins = [], {}
        self.actions = []  # writes made, for the timeline
        self.notes, self.history, self.pending_text = [], [], None
        self.name = ndr["customer"].get("name", "")
        self.status, self.date = "open", None  # open | resolved | handoff | closed
        self.decisions = self.misses = 0
        self.reminded = self.replied = False

    def start(self):
        return [f"{self.ndr['brand']}: {say(self.lang, self.ndr['reason_code'])}"]

    def reminder(self):
        """Call when the reply timer expires. One reminder, then the desk."""
        if self.status != "open" or self.replied:
            return []
        if self.reminded:
            self.status = "handoff"
            return []
        self.reminded = True
        return [say(self.lang, "reminder")]

    def receive(self, text):
        if self.status == "closed":
            return []
        self.replied = True
        self.lang = language(text, self.lang)
        if self.status == "human":  # the desk replies; STOP still applies
            if not has(OPT_OUT, text):
                return []
            self._write("opt_out")
            return self._end("closed", "opt_out")
        self.notes, said, reply = [], text, None
        if (self.ask and self.status != "handoff"
                and not has(OPT_OUT, text) and not has(ABUSE, text)):
            got = self._model(text)
            if got:
                if got["intent"] == "human":
                    return self._end("handoff", "handoff")
                said, reply = got["phrase"], got["reply"]
                if got["intent"] == "yes" and has(NO, text):
                    said = ""
        self.turns.append(said)
        try:
            got = outcome(self.turns, self._serviceable)
        except Unavailable:
            return self._end("handoff", "handoff")
        action = got["action"]
        if action == "close_politely":
            return self._end("closed", action)
        if action == "opt_out":
            self._write("opt_out")
            return self._end("closed", action)
        if self.status == "handoff":
            return []  # the desk owns it now
        if action not in ("unconfirmed", "redirect", "no_promise"):
            return self._commit(got)
        replies = [say(self.lang, "no_promise")] if has(PROMISE, text) else []
        pending = got.get("pending")
        if pending:
            return replies + self._read_back(pending)
        if got.get("need_pin") and got.get("rejected"):
            return replies + [say(self.lang, "bad_pin")]
        if replies:
            return replies
        self.misses += 1
        if self.misses > 2:
            return self._end("handoff", "handoff")
        if reply:
            return [reply]
        first = self.ndr["reason_code"] == "ADDRESS_ISSUE"
        return [say(self.lang, "ADDRESS_ISSUE" if first else "unclear")]

    def _model(self, text):
        reason = self.ndr["reason_code"]
        if smart.is_private(text, reason):
            self.notes.append("model skipped: message may hold private data")
            return None
        safe = smart.mask(text, self.name)
        context = {"reason": reason, "language": self.lang,
                   "today": self.today().strftime("%A"),
                   "pending_request": self.pending_text,
                   "earlier_messages": self.history[-4:], "message": safe}
        self.history = (self.history + [safe])[-4:]
        try:
            got = smart.interpret(self.ask, context)
        except Exception as e:  # any model failure falls back to the rules
            self.notes.append(f"model unavailable: {type(e).__name__}")
            return None
        if got["blocked"]:
            self.notes.append("model reply blocked by guardrail")
        return got

    def _read_back(self, p):
        i, values = LANGS.index(self.lang), dict(p)
        if p["action"] == "reattempt":
            day = self.today() + timedelta(p["day_offset"])
            if day.isoformat() not in allowed_dates(self.today()):
                return self._bad_date()
            self.date = day.isoformat()
            values = {"date": day.strftime("%d/%m"), "slot": SLOT[p["slot"]][i]}
        # Addresses are never put in what the model is told.
        self.pending_text = p["action"] if p["action"] != "reattempt" else (
            f"delivery {self.date} {p['slot']}")
        what = say(self.lang, p["action"], **values)
        return [say(self.lang, "confirm", what=what)]

    def _bad_date(self):
        self.turns = []
        open_days = allowed_dates(self.today())
        words = [DAY[n][LANGS.index(self.lang)] for n in range(3)
                 if (self.today() + timedelta(n)).isoformat() in open_days]
        return [say(self.lang, "bad_date", days=" / ".join(words))]

    def _commit(self, p):
        if p["action"] == "reattempt" and self.date not in allowed_dates(self.today()):
            return self._bad_date()
        try:
            self._write(p["action"], p)
        except Rejected:
            return self._end("handoff", "handoff")
        except Unavailable:  # saved in the outbox; replay() will finish it
            self.turns = []
            return [say(self.lang, "saving")]
        self.turns, self.pending_text = [], None  # a change of mind starts afresh
        self.status = "closed" if p["action"] == "rto" else "resolved"
        return [say(self.lang, "done")]

    def _write(self, action, p=None):
        self.decisions += 1
        awb, decision = self.ndr["awb"], f"{self.id}:{self.decisions}"
        try:
            if action == "reattempt":
                self.tms.reattempt(awb, decision, self.date, p["slot"])
            elif action == "address_update":
                city = self.ndr.get("address", {}).get("city", "")
                self.tms.update_address(awb, decision, p["line1"], p["landmark"],
                                        city, p["pincode"])
            elif action == "prepaid":
                self.tms.set_prepaid(awb, decision)
            elif action == "rto":
                self.tms.rto(awb, decision, "customer confirmed")
            else:
                self.tms.opt_out(awb, decision)
        except (Rejected, Unavailable) as e:
            self.actions.append(f"{action}: {type(e).__name__}")
            if action != "opt_out":  # opt-out: stay silent even if the save is late
                raise
        else:
            self.actions.append(f"{action}: saved")

    def _serviceable(self, pincode):
        if pincode not in self.pins:
            try:
                self.pins[pincode] = self.tms.pincode(pincode).get("serviceable") is True
            except Rejected:
                self.pins[pincode] = False
        return self.pins[pincode]

    def _end(self, status, key):
        self.status = status
        return [say(self.lang, key)]