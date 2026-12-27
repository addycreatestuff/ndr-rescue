"""Reads customer replies with local rules (no AI model, so nothing leaves the
server) and works out the outcome. Nothing is final until the customer confirms.
"""
import re

OPT_OUT = (r"^\W*stop\W*$|stop (sending|messaging|texting|bhej)|bhejna band|"
           r"(message|msg)\w* (mat|band)|do ?n.?t (message|text) me|unsubscribe|"
           r"मैसेज मत|संदेश मत|செய்தி அனுப்ப வேண்டாம்|மெசேஜ் அனுப்ப வேண்டாம்")
PROMISE = r"discount|refund|free delivery|\boffer\b|छूट|रिफंड|रिफ़ंड|தள்ளுபடி|ரீஃபண்ட்|பணத்தைத் திருப்பி"
ABUSE = r"idiot|useless|worst|go to hell|pagal|bekaar|dimaag mat|बेकार|பயனற்ற"
PREPAID = r"online|\bupi\b|pay now|ऑनलाइन|ஆன்லை"
RTO = (r"do ?n.?t want|never ordered|order hi nahi|\bcancel\b|return it|nahi chahiye|"
       r"wapas le|नहीं चाहिए|रद्द|ऑर्डर नहीं|வேண்டாம்|ரத்து")
# Refusals of an option, so "don't cancel" is never read as a return.
NOT_RTO = r"(do ?n.?t|not|never|mat) cancel\b|cancel (mat|nahi|na)\b"
NOT_PREPAID = r"(can.?t|cannot|won.?t) pay (online|by upi)|online (pay )?(nahi|नहीं)|\bno (online|upi)"
YES = r"\b(yes|haan|haa|ok|okay|correct|sahi)\b|हाँ|हां|सही|ஆம்|சரி"
NO = r"\b(no|not|nahi|nahin|wrong|galat)\b|नहीं|गलत|இல்லை|தவறு"

# Longer phrases come first and are removed once matched.
DAYS = [(2, r"day after tomorrow|\bparson?\b|परसों|நாளை ?மறு ?(நாள்|தினம்)|நாளன்னைக்கு"),
        (1, r"\btomorrow\b|\bkal\b|कल|நாளை"),
        (0, r"\btoday\b|\baaj\b|आज|இன்று")]
SLOTS = [("morning", r"morning|subah|सुबह|காலை"),
         ("afternoon", r"afternoon|dopahar|दोपहर|மதியம்|பிற்பகல்"),
         ("evening", r"evening|sha+m\b|शाम|மாலை")]

HOUSE = r"(?i)(\b(house|flat|plot|h\.? ?no\.?)\s*\S*\d.*|\b[a-z]-\d+.*)"
NEAR = [r"(?i)^near (.+)", r"(?i)^landmark[: ]+(.+)", r"(?i)^(.+?) ke paas$",
        r"^(.+?) के पास$", r"^(.+?) அருகில்$"]


def has(pattern, text):
    return re.search(pattern, text, re.I) is not None


def when(text):
    """(day_offset, slot), with None for anything missing or ambiguous."""
    days = []
    for offset, pattern in DAYS:
        if has(pattern, text):
            days.append(offset)
            text = re.sub(pattern, " ", text, flags=re.I)
    slots = [name for name, pattern in SLOTS if has(pattern, text)]
    return (days[0] if len(days) == 1 else None,
            slots[0] if len(slots) == 1 else None)


def address(text):
    """{'line1', 'landmark'} from a comma-separated address, else None."""
    start = re.search(HOUSE, text)
    if not start:
        return None
    line1, landmark = [], None
    for part in (p.strip(" .।") for p in start.group(0).split(",")):
        found = next((m for p in NEAR if (m := re.match(p, part))), None)
        if found:
            landmark = found.group(1).strip()
        elif not re.search(r"\d{6}|(?i:pin ?code|\bpin\b)", part) and not landmark:
            line1.append(part)
    return {"line1": ", ".join(line1), "landmark": landmark} if landmark else None


def outcome(turns, serviceable=lambda pincode: True):
    if not turns:
        return {"action": "no_reply"}
    pending = partial = rejected = None
    asked = False
    fallback = "redirect"  # anything not understood: steer back to the delivery
    for text in turns:
        if has(OPT_OUT, text):
            return {"action": "opt_out"}
        if has(ABUSE, text):
            return {"action": "close_politely"}
        if has(PROMISE, text):
            fallback = "no_promise"
            continue
        day, slot = when(text)
        addr = address(text)
        pins = re.findall(r"(?<!\d)\d{5,7}(?!\d)", text)  # catches mistyped ones
        if addr:
            partial = addr
        if partial and (addr or pins):
            pending = None
            if pins and len(pins[-1]) == 6 and serviceable(pins[-1]):
                pending = {"action": "address_update", **partial,
                           "pincode": pins[-1], "rejected": rejected}
            elif pins:
                rejected = pins[-1]
            continue
        proposals = []
        if day is not None and slot:
            proposals.append({"action": "reattempt", "day_offset": day, "slot": slot})
        if has(PREPAID, text) and not has(NOT_PREPAID, text):
            proposals.append({"action": "prepaid"})
        if has(RTO, text) and not has(NOT_RTO, text):
            proposals.append({"action": "rto"})
        if proposals:  # two conflicting requests: ask again, do not guess
            asked = True
            pending = proposals[0] if len(proposals) == 1 else None
        elif pending and has(YES, text) and not has(NO, text):
            return pending
        elif has(NO, text):
            pending = None
    return {"action": "unconfirmed" if asked or partial else fallback,
            "pending": pending, "rejected": rejected,
            "need_pin": bool(partial and not pending)}