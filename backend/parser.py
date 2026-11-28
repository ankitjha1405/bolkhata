"""Hindi/Hinglish transaction parser. Pure functions, no I/O.
Add a language: extend the word lists below (they are per-concept, not per-language)."""
import re
from difflib import SequenceMatcher

# --- Devanagari -> Latin, just good enough to match names and keywords ---
_V = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऋ": "ri"}
_M = {"ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ृ": "ri", "ं": "n", "ँ": "n", "ः": "h", "़": ""}
_C = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह",
              "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h".split()))
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def translit(text: str) -> str:
    out, i = [], 0
    text = text.translate(_DIGITS)
    while i < len(text):
        ch = text[i]
        if ch in _C:
            out.append(_C[ch])
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if nxt == "्":
                i += 1
            elif nxt not in _M:
                out.append("a")  # inherent vowel
        elif ch in _M:
            out.append(_M[ch])
        elif ch in _V:
            out.append(_V[ch])
        else:
            out.append(ch)
        i += 1
    s = "".join(out).lower()
    if s == text.lower():  # Latin input: leave as typed
        return s
    # drop the trailing inherent 'a' on words ("ramesha" -> "ramesh") except short ones
    return re.sub(r"(?<=[a-z]{2}[^aeiou\s])a\b", "", s)


_NUM = {"ek": 1, "do": 2, "teen": 3, "tin": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhah": 6, "chhe": 6, "che": 6,
        "saat": 7, "sat": 7, "aath": 8, "nau": 9, "das": 10, "bees": 20, "bis": 20, "pachaas": 50, "pachas": 50,
        "dedh": 1.5, "dhaai": 2.5, "dhai": 2.5, "dhaee": 2.5}
_MULT = {"sau": 100, "so": 100, "hazaar": 1000, "hazar": 1000, "hajaar": 1000, "hajar": 1000, "lakh": 100000}

PAYMENT_WORDS = ["wapas", "vapas", "jama", "chukaya", "chukaye", "chuka", "lautaya", "lautaye", "bhugtan", "payment", "paid", "pay",
                 "mila", "mile", "mil gaya", "mil gaye", "received", "repay", "jamaa", "lauta", "lautaa"]
CREDIT_WORDS = ["udhaar", "udhar", "udaar", "credit", "khata", "khaate", "khate", "likh", "baaki", "baki", "samaan", "saman", "liya", "le gaya", "le gaye"]
QUERY_WORDS = ["kitna", "kitne", "balance", "baaki hai", "baki hai", "bataao", "batao", "total", "kul", "how much"]
YES = ["haan", "han", "ha", "haa", "ji", "yes", "theek", "thik", "sahi", "kar do", "jod do", "okay", "ok", "bilkul", "confirm"]
NO = ["nahi", "nahin", "nai", "na", "no", "cancel", "mat", "galat", "ruko", "radd"]
_STOP = {"ko", "ne", "se", "ka", "ki", "ke", "ji", "bhai", "rupaye", "rupay", "rupees", "rs", "ru", "aaj", "maine", "mujhe", "mera", "meri", "naam"}
_HONORIFIC = {"ji", "bhai", "bhaiya", "didi", "aunty", "uncle", "sahab"}
_PARTICLES = ("ko", "ne", "se", "ka", "ki", "ke")


def normalize(text: str) -> str:
    t = translit(text.strip())
    t = t.replace("₹", " ").replace(",", "")
    t = re.sub(r"[^\w\s.]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _has(t: str, words) -> bool:
    return any(re.search(rf"\b{re.escape(w)}\b", t) for w in words)


def parse_amount(t: str):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(sau|so|hazaar|hazar|hajaar|hajar|lakh|k)?\b", t)
    if m:
        n = float(m.group(1)) * ({"k": 1000} | _MULT).get(m.group(2) or "", 1)
        return n
    total, cur, seen = 0.0, 0.0, False
    for w in t.split():
        if w in _NUM:
            cur += _NUM[w]; seen = True
        elif w in _MULT and seen:
            cur = (cur or 1) * _MULT[w]
            if _MULT[w] >= 1000:
                total += cur; cur = 0
    return (total + cur) if seen else None


def parse_name(t: str):
    words = t.split()
    for i, w in enumerate(words):
        if w in _PARTICLES and i > 0:
            j = i - 1
            while j > 0 and words[j] in _HONORIFIC:  # "Sharma ji ko"
                j -= 1
            cand = words[j]
            if not cand.replace(".", "").isdigit() and cand not in _STOP and cand not in _MULT and cand not in _NUM:
                return cand
    return None


def detect(text: str) -> dict:
    """-> {intent: CREDIT|PAYMENT|QUERY_CUSTOMER|QUERY_TOTAL|UNKNOWN, name, amount, normalized}"""
    t = normalize(text)
    amount, name = parse_amount(t), parse_name(t)
    if _has(t, QUERY_WORDS) and amount is None:
        intent = "QUERY_CUSTOMER" if name else "QUERY_TOTAL"
    elif _has(t, PAYMENT_WORDS):
        intent = "PAYMENT"
    elif _has(t, CREDIT_WORDS) or re.search(r"\bko\b", t):
        intent = "CREDIT"  # "Suresh ko 250 diye" = we gave to customer
    elif re.search(r"\bne\b.*\b(diy|diye|de)", t):
        intent = "PAYMENT"  # "Ramesh ne 100 diye" = customer paid us
    else:
        intent = "UNKNOWN"
    return {"intent": intent, "name": name, "amount": amount, "normalized": t}


def yes_no(text: str):
    t = normalize(text)
    if _has(t, NO):
        return "no"
    if _has(t, YES):
        return "yes"
    return None


def loose(s: str) -> str:
    """Phonetic-ish key so 'suneetaa', 'sunita', 'सुनीता' compare equal."""
    s = normalize(s)
    for a, b in (("ee", "i"), ("oo", "u"), ("aa", "a"), ("w", "v"), ("ph", "f"), ("z", "j")):
        s = s.replace(a, b)
    return re.sub(r"a\b", "", s)


def match_customers(name: str, customers: list[dict]) -> list[dict]:
    """customers: [{id, name}]. Returns best matches, best first (score >= 0.75)."""
    key = loose(name)
    scored = []
    for c in customers:
        cn = loose(c["name"])
        s = max(SequenceMatcher(None, key, part).ratio() for part in [cn, *cn.split()])
        if s >= 0.75:
            scored.append((s, c))
    scored.sort(key=lambda x: -x[0])
    return [c | {"score": round(s, 2)} for s, c in scored]
