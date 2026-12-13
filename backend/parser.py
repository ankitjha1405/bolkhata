"""Hindi/Hinglish transaction parser. Pure functions, no I/O.
Add a language: extend the word lists below (they are per-concept, not per-language)."""
import re
from difflib import SequenceMatcher

# --- Devanagari -> Latin, just good enough to match names and keywords ---
_V = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऋ": "ri", "ऑ": "o", "ऍ": "e"}
_M = {"ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ृ": "ri", "ॉ": "o", "ॅ": "e", "ं": "n", "ँ": "n", "ः": "h", "़": ""}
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


def _short(s: str) -> str:
    """Collapse long vowels so speech-to-text spelling variants agree: 'liyaa'->'liya', 'jee'->'ji', 'udhaar'->'udhar'."""
    for a, b in (("aa", "a"), ("ee", "i"), ("oo", "u")):
        s = s.replace(a, b)
    return s


def _words(ws):
    return [_short(w) for w in ws]


_NUM = {_short(k): v for k, v in {
    "ek": 1, "eka": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "chhah": 6, "chhe": 6, "che": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10,
    "gyarah": 11, "barah": 12, "baarah": 12, "terah": 13, "chaudah": 14, "pandrah": 15, "solah": 16, "satrah": 17, "atharah": 18,
    "unnis": 19, "bees": 20, "pachees": 25, "pachchees": 25, "pachchis": 25, "tees": 30, "chalees": 40, "chalis": 40,
    "pachaas": 50, "pachpan": 55, "saath": 60, "sattar": 70, "pachattar": 75, "assi": 80, "nabbe": 90,
    "dedh": 1.5, "dhaai": 2.5, "dhaee": 2.5, "dhai": 2.5, "sava": 1.25, "sawa": 1.25,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}.items()}
_MULT = {_short(k): v for k, v in {"sau": 100, "so": 100, "hundred": 100, "hazaar": 1000, "hajaar": 1000, "thousand": 1000,
                                   "k": 1000, "lakh": 100000, "lac": 100000}.items()}
_LONE_MULT = {"sau", "hazar", "hajar", "hundred", "thousand", "lakh"}  # may start an amount alone ("sau rupaye")

PAYMENT_WORDS = _words(["wapas", "vapas", "jama", "chukaya", "chukaye", "chuka", "chukta", "lautaya", "lautaye", "lauta", "bhugtan",
                        "payment", "paid", "pay", "mila", "mile", "mil gaya", "mil gaye", "received", "repay",
                        "aaya", "aaye", "aa gaya", "aa gaye", "bheja", "bheje", "bhej diya", "gpay", "phonepe", "paytm", "upi", "online"])
CREDIT_WORDS = _words(["add", "add karo", "jod", "jodo", "jod do", "chadha", "chadhao", "udhaar", "udaar", "credit", "khata", "khaate", "khate", "likh", "likho", "likha", "naam", "daal", "baaki",
                       "samaan", "maal", "kharida", "kharidi", "kharide", "purchased", "liya", "le gaya", "le gaye", "le gayi"])
QUERY_WORDS = _words(["kitna", "kitne", "balance", "baaki hai", "bataao", "hisaab", "total", "kul", "how much"])
YES = _words(["haan", "han", "ha", "ji", "yes", "theek", "sahi", "kar do", "jod do", "okay", "ok", "bilkul", "confirm"])
NO = _words(["nahi", "nahin", "nai", "na", "no", "cancel", "mat", "galat", "ruko", "radd", "rehne do", "rahne do", "chhodo", "chhod do", "jane do", "jaane do", "don t", "dont", "stop"])
_STOP = set(_words(["ko", "ne", "se", "ka", "ki", "ke", "pe", "par", "ji", "bhai", "rupaye", "rupay", "rupee", "rupees", "rs", "ru",
                    "aaj", "maine", "mujhe", "mera", "meri", "naam", "sabka", "sab", "aur", "abhi", "kal",
                    "account", "khaate", "me", "mein", "main", "mai", "karo", "kar", "do", "dijiye", "please", "plz", "wala", "wale", "dukan", "dukaan", "shop", "to", "for", "from", "of", "in", "the", "a", "rs", "rupees", "dono", "donon", "teeno", "tino", "tinon", "charo", "charon", "sabhi", "both", "each", "usne", "unhone", "isne", "inhone", "usane", "isane", "kharida", "kharidi", "kharide", "kharid", "kharidna", "purchase", "purchased", "what", "is", "how", "much", "does", "do", "did", "has", "have", "my", "on", "by", "with", "it", "this", "please", "him", "her", "and", "remind", "reminder", "whatsapp", "call", "phone", "message", "send", "put", "record", "under", "this", "sale", "goods", "money", "shop", "yet", "later", "pending", "dues", "pay"]))
_DESCRIBE = set(_words(["woh", "wo", "vo", "jo", "jiska", "jinka", "jiske", "jinke", "jisko", "wala", "wali", "wale", "aaye", "aayi",
                         "aaya", "the", "thi", "tha", "pichle", "hafte", "kal", "parso", "subah", "shaam", "uncle", "aunty", "customer", "grahak"]))
PRONOUNS = set(_words(["uske", "usko", "uska", "uski", "unke", "unko", "unka", "iske", "isko", "iska", "wahi", "usi", "unhi", "same", "usne", "unhone", "isne", "inhone", "usane", "unhone", "isane"]))
_HONORIFIC = set(_words(["ji", "jee", "bhai", "bhaiya", "didi", "aunty", "uncle", "sahab", "seth"]))
_PARTICLES = ("ko", "ne", "se", "ka", "ki", "ke", "pe", "par")
_STOP |= PRONOUNS | _DESCRIBE | set(_words(["kya", "is", "hoon", "hun", "call", "phone", "supplier", "wala", "nahi", "nhi", "nahin", "nai", "na", "haan", "total", "kul",
                                                       "cash", "nakad", "nagad", "upi", "online", "paytm", "gpay", "phonepe", "saman", "samaan"]))  # never names
_KEYWORDS = {w for ws in (PAYMENT_WORDS, CREDIT_WORDS, QUERY_WORDS) for p in ws for w in p.split()}


def normalize(text: str) -> str:
    t = translit(text.strip())
    t = t.replace("₹", " ").replace(",", "").replace("/-", " ")
    t = re.sub(r"(\d)k\b", r"\1 k", t)  # "2k" -> "2 k"
    t = re.sub(r"[^\w\s.]", " ", t)
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)  # keep decimal points only
    t = " ".join(_short(_EN.get(w, w)) for w in _short(re.sub(r"\s+", " ", t).strip()).split())
    for a, b in _PHRASE:
        t = re.sub(rf"\b{_short(a)}\b", _short(b), t)
    return t


# Chrome's Hindi recogniser writes English words in Devanagari; translit turns them back into these spellings.
_EN = {"pement": "payment", "pemant": "payment", "kredit": "credit", "kredita": "credit", "ritarn": "return", "ritern": "return",
       "akaunt": "account", "ekaunt": "account", "kesh": "cash", "kaish": "cash", "pending": "pending", "pendinga": "pending",
       "bil": "bill", "men": "mein", "die": "diye", "kie": "kiye", "lie": "liye", "bad": "baad", "yupiai": "upi", "online": "online",
       "ed": "add", "aid": "add", "baikens": "balance", "bailens": "balance", "baileans": "balance", "dyu": "due", "pe": "pe", "tu": "to", "ped": "paid", "pe d": "paid", "hau": "how", "mach": "much", "daj": "does", "dij": "does",
       "rimaind": "remind", "rimaindar": "reminder", "vhatsaep": "whatsapp", "vhatsep": "whatsapp", "vatsap": "whatsapp", "vhatsap": "whatsapp",
       "tuk": "took", "gev": "gave", "risivd": "received", "kastamar": "customer", "plij": "please", "tudae": "today", "tude": "today", "ves": "yes", "yas": "yes"}
# everyday ways of saying udhaar / paid, mapped onto words the intent lists already know
_PHRASE = [(r"(paise|paisa|payment|pement) nahi (diye|diya|di|de|ki|kiya|kari)", "udhaar"), (r"abhi nahi (diye|diya|di|de)", "udhaar"),
           (r"baad mein (dene|dena|lene|lena|dega|degi|denge) (hain|hai|ko kaha|ko bola)", "udhaar"), (r"(paise|paisa) (lene|lena) (hain|hai)", "udhaar"),
           (r"(se )?baad mein (lena|lene) hai", "udhaar"), (r"did ?n t pay( yet)?|has ?n t paid( yet)?|not paid( yet)?|will pay later|pay later|pending (payment|dues)|credit sale|on credit", "udhaar"),
           (r"(udhar |udhari )?(hata do|hata de|hatao|kam kar do|kam kar de|kam karo|maaf kar do|minus kar do|minus karo)", "jama"),
           ("baad mein (dega|degi|denge|dunga|dungi|de dega|de degi|de denge|dene ka)", "udhaar"),
           ("(likh lo|likh do|likh dena|note kar lo|note karo|chadha do|charha do|khate mein daal do|account mein daal do)", "likh"),
           ("(pending|due|baki rakha|baki rakho|baki hai uska|kal dega|kal degi|kal denge)", "udhaar"),
           ("(return kiya|return kiye|return kar diya|wapas kiya|wapas kiye|de gaya|de gayi|de gaye|chuka diya|clear kar diya|clear kiya)", "jama"),
           ("(gave|returned|cleared|settled)", "paid"), ("(took|bought|owes)", "credit")]


def _has(t: str, words) -> bool:
    return any(re.search(rf"\b{re.escape(w)}\b", t) for w in words)


def _num(w):
    return float(w) if re.fullmatch(r"\d+(?:\.\d+)?", w) else _NUM.get(w)


_UNITS = set(_words(["kilo", "kg", "kilogram", "gram", "gm", "litre", "liter", "ltr", "packet", "dozen", "darjan", "piece",
                     "pis", "bottle", "botal", "box", "dabba", "bori", "katta", "pav", "paav", "plate", "cup", "glass", "meter"]))
_MONEY = set(_words(["rupaye", "rupay", "rupee", "rupees", "rs", "ru", "ka", "ki", "ke"]))


def _runs(t: str):
    """All contiguous number runs: [(value, start, end)]. 'do hazar panch sau'=2500, '2 hazar 500'=2500, 'two fifty'=250."""
    ws, out, i = t.split(), [], 0
    while i < len(ws):
        total = cur = 0.0
        started, j = False, i
        while j < len(ws):
            w = ws[j]
            n, m = _num(w), _MULT.get(w)
            nxt = ws[j + 1] if j + 1 < len(ws) else ""
            if started and w[0].isdigit() and ws[j - 1][0].isdigit():
                break  # "2000 2000": two written numbers are two amounts, never a sum
            if w == "do" and not (nxt in _MULT or (_num(nxt) or 0) >= 10 and not nxt[:1].isdigit()):
                n = None  # "de do" / "likh do", not the number two
            if w in ("so", "k") and not started:
                m = None
            if n is not None:
                if started and 0 < cur < 10 and cur == int(cur) and 10 <= n < 100 and total == 0:
                    cur = cur * 100 + n  # "two fifty" / "do pachas" = 250
                else:
                    cur += n
                started = True
            elif m is not None and (started or w in _LONE_MULT):
                cur = (cur or 1) * m
                if m >= 1000:
                    total += cur
                    cur = 0
                started = True
            else:
                break
            j += 1
        if started:
            out.append((total + cur, i, j))
            i = j
        else:
            i += 1
    return out


def _money_run(t: str):
    """The run that is the rupee amount: not a quantity ('2 kilo'); '... rupaye/ka' wins; else the largest."""
    ws = t.split()
    runs = [r for r in _runs(t) if not (r[2] < len(ws) and ws[r[2]] in _UNITS)
            # a lone small number word ("ek chai", "do log") is a count, not rupees, unless "rupaye" follows
            and not (r[2] - r[1] == 1 and not ws[r[1]][0].isdigit() and r[0] < 10 and not (r[2] < len(ws) and ws[r[2]] in _MONEY))]
    if not runs:
        return None
    money = [r for r in runs if r[2] < len(ws) and ws[r[2]] in _MONEY]
    return (money or [max(runs, key=lambda r: r[0])])[0] if money or len(runs) > 1 else runs[0]


def parse_amount(t: str):
    r = _money_run(t)
    return r[0] if r else None


def _is_name(w: str) -> bool:
    return not (_num(w) is not None or w in _MULT or w in _STOP or w in _KEYWORDS or w in _HONORIFIC or w in _FILLER or len(w) < 2)


def parse_name(t: str):
    words = t.split()
    for i, w in enumerate(words):
        if w in _PARTICLES and i > 0:
            j = i - 1
            while j > 0 and words[j] in _HONORIFIC:  # "Sharma ji ko"
                j -= 1
            if _is_name(words[j]):
                return words[j]
    # no particle before a name ("Ramesh 500 ka saman le gaya"): first word that is not a number or keyword
    return next((w for w in words if _is_name(w)), None)


OPEN_WORDS = _words(["dukaan khol", "dukaan kholo", "dukaan khul", "shop open", "open shop", "open the shop", "din shuru", "dukan chalu"])
CLOSE_WORDS = _words(["dukaan band", "shop band", "shop close", "close shop", "close the shop", "din khatam", "aaj ke liye band"])
REMIND_WORDS = _words(["yaad dilao", "yaad dila do", "remind karo", "reminder bhejo", "tagada", "message bhejo", "whatsapp", "call karo", "call karke", "phone karo", "phone karke", "call lagao", "remind", "send reminder", "send a reminder"])
CALL_WORDS = _words(["call", "phone", "fone", "kol"])
ALL_WORDS = _words(["sabko", "sab ko", "sabhi ko", "sab grahakon", "everyone", "all customers"])
WEEKDAYS = {_short(k): v for k, v in {"somvar": 0, "monday": 0, "mangalvar": 1, "mangal": 1, "tuesday": 1, "budhvar": 2, "budh": 2,
            "wednesday": 2, "guruvar": 3, "brihaspativar": 3, "thursday": 3, "shukravar": 4, "shukra": 4, "friday": 4,
            "shanivar": 5, "shani": 5, "saturday": 5, "ravivar": 6, "itvar": 6, "sunday": 6}.items()}
_STOP |= set(WEEKDAYS)  # weekday words are never customer names
_KEYWORDS |= set(WEEKDAYS)
TODAY_WORDS = _words(["aaj ka hisaab", "aaj ka total", "aaj ka summary", "din ka hisaab", "aaj kitna", "summary", "aaj ki report"])
ITEMS_WORDS = _words(["kya kya", "kya liya", "kya kharida", "kya samaan", "kya saman"])
_CORRECTION = re.compile(r"\b(nahi nahi|nahin nahin|nhi nhi|nai nai|na na|no no|matlab|sorry|galti se|i mean|nahi balki)\b")
_FILLER = set(_words(["diya", "diye", "di", "de", "do", "dena", "kiya", "kiye", "kie", "kar", "karo", "hai", "tha", "the", "gaya", "gaye", "gayi",
                      "liya", "liye", "lie", "le", "mein", "me", "aur", "bhi", "wala", "wali", "rupaye", "rupay", "rs", "abhi", "aaj"]))


ACTION_WORDS = _words(["likh", "likho", "likh lo", "likh do", "likh de", "likh lena", "chadha", "chadha do", "chadha de", "chadhao", "daal do", "daal de", "dal do", "dal de",
                       "jod do", "jod de", "add kar", "add karo", "add this", "note kar", "note karo", "udhari kar", "uthaya", "chadh gaya", "chadh gayi", "chadha diya", "pakda diya", "karwaya", "kar li"])
VIEW_WORDS = _words(["dikhao", "dikha do", "dikhana", "khata kholo", "khata khol do", "show", "open khata"])


def _core(t: str) -> dict:
    amount, name = parse_amount(t), parse_name(t)
    if _has(t, OPEN_WORDS):
        intent = "OPEN_SHOP"
    elif _has(t, CLOSE_WORDS):
        intent = "CLOSE_SHOP"
    elif _has(t, REMIND_WORDS):
        intent = "REMIND"
    elif _has(t, TODAY_WORDS):
        intent = "QUERY_TODAY"
    elif _has(t, ITEMS_WORDS) and name:
        intent = "QUERY_ITEMS"
    elif _has(t, VIEW_WORDS) and name:
        intent = "QUERY_CUSTOMER"  # "Rahul ka khata dikhao": detect() marks view=True, the app opens the khata
    elif _has(t, ACTION_WORDS) and not _has(t, PAYMENT_WORDS) and not _has(t, _words(["kitna", "kitne", "how much", "kya"])):
        intent = "CREDIT"  # a command ("likh lo", "chadha do") is an entry, even before the amount is said
    elif re.search(r"\b(baki|udhar|bacha|pending) hai\b", t) and not re.search(r"\b(liya|liye|le|diya|diye|de|di)\b", t):
        intent = "QUERY_CUSTOMER" if name else "QUERY_TOTAL"  # "Rahul ka 500 baaki hai" states/checks dues, not a new entry
    elif _has(t, QUERY_WORDS) and amount is None:
        intent = "QUERY_CUSTOMER" if name else "QUERY_TOTAL"
    elif _has(t, PAYMENT_WORDS):
        intent = "PAYMENT"
    elif _has(t, CREDIT_WORDS) or re.search(r"\bko\b", t):
        intent = "CREDIT"  # "Suresh ko 250 diye" = we gave to customer
    elif re.search(r"\b(ne|se)\b.*\b(diy|diye|de|di)", t):
        intent = "PAYMENT"  # "Ramesh ne 100 diye" = customer paid us
    else:
        intent = "UNKNOWN"
    return {"intent": intent, "name": name, "amount": amount}


def items(t: str, name: str | None) -> str | None:
    """What was bought: words left after removing name, amount, keywords. 'ramesh ne 2 kilo chini liya 140' -> '2 kilo chini'."""
    ws = t.split()
    r = _money_run(t)
    drop = set(range(r[1], r[2])) if r else set()
    keep = [w for i, w in enumerate(ws) if i not in drop and w != name and w not in _STOP and w not in _KEYWORDS
            and w not in _FILLER and w not in _HONORIFIC and w not in _PARTICLES]
    while keep and keep[-1] in _UNITS | {"aur"}:
        keep.pop()
    return " ".join(keep) if any(w.isalpha() and w not in _UNITS for w in keep) else None


def detect(text: str) -> dict:
    """-> {intent, name, amount, items, normalized}. Self-corrections ('500 nahi nahi 300') keep what comes after."""
    t = normalize(text)
    d = _core(t)
    marks = list(_CORRECTION.finditer(t))
    if marks:
        head, tail = t[:marks[-1].start()], t[marks[-1].end():]
        h, tl = _core(head), _core(tail)
        d = {"intent": tl["intent"] if tl["intent"] != "UNKNOWN" else h["intent"],
             "name": tl["name"] or h["name"], "amount": tl["amount"] if tl["amount"] is not None else h["amount"]}
        t_items = tail if tl["amount"] is not None else head
    else:
        t_items = t
    it = items(t_items, d["name"]) if d["intent"] in ("CREDIT", "PAYMENT") else None
    pron = any(w in PRONOUNS for w in t.split())
    if pron and d["name"] and not re.search(rf"\b{re.escape(d['name'])} (ne|ko|se|ka|ki|ke|par|pe)\b", t):
        d["name"] = None  # "usne ek light kharidi": the customer is "usne" (from the conversation), not "light"
        it = items(t_items, None) if d["intent"] in ("CREDIT", "PAYMENT") else None
    return d | {"items": it, "normalized": t, "pronoun": pron, "view": _has(t, VIEW_WORDS)}


def split_entries(text: str) -> list[str]:
    """Candidate parts of a multi-entry sentence. Caller decides if they are really separate entries."""
    text = re.sub(r"(\d)\s+(?=[^\s\d,]+\s+(?:ko|ne|se|को|ने|से)(?:\s|$))", r"\1 , ", text)  # "Rohit ko 500 Sonu ko 300": a new name after an amount starts a new entry
    parts = re.split(r"[,;।|]|\b(?:aur|and|phir|fir|uske baad)\b|\bऔर\b|\bफिर\b", text, flags=re.I)
    return [p.strip() for p in parts if p and p.strip()]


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


def best_guess(texts: list[str], customers: list[dict]) -> str:
    """Pick the speech-to-text guess that makes most sense: known intent, an amount, a name we know. Ties keep the earlier (likelier) one."""
    def score(t):
        d = detect(t)
        return (d["intent"] != "UNKNOWN") * 2 + (d["amount"] is not None) + (bool(d["name"]) and bool(match_customers(d["name"], customers))) * 2
    return max(texts, key=score)  # max returns the first of equal scores


# "jiska 500 baaki hai" / "kal jo uncle aaye the" / "pichle hafte wala": who, described instead of named
_DESC_AMT = re.compile(r"\b(jiska|jinka|jiske|jinke|jisk[ae])\s+(.+?)\s+(?:rupaye\s+|rs\s+)?(baki|udhar|bakaya)\b(?:\s+(?:hai|he|tha|h))?")
_DESC_TIME = re.compile(r"\b(kal|pichle hafte|pichhle hafte|last week|aj)\b(?:\s+\S+){0,4}?\s+(the|thi|tha|wala|wali|wale|aye|ayi|aya)\b")


def describe(text: str):
    """-> (rest_of_sentence, {"amount": N} | {"days": (from_days_ago, to_days_ago)} | None)."""
    t = normalize(text)
    m = _DESC_AMT.search(t)
    if m and (amt := parse_amount(m.group(2))) is not None:
        return (t[:m.start()] + " " + t[m.end():]).strip(), {"amount": amt}
    m = _DESC_TIME.search(t)
    if m and re.search(r"\b(jo|wala|wali|wale)\b", m.group(0)):  # "aaj kuch yaad dilana tha" is not a description
        days = {"kal": (1, 1), "aj": (0, 0)}.get(m.group(1), (1, 7))
        return (t[:m.start()] + " " + t[m.end():]).strip(), {"days": days}
    return text, None


_GRAM = set(_words(["gram", "gm", "grams", "g", "ml"]))  # "250 gram" is a quantity, not rupees


CASH_WORDS = _words(["cash", "nakad", "nagad", "nakd", "upi", "online", "paytm", "phonepe", "gpay", "paise de diye", "paisa de diya", "payment kar diya"])


# ---- small helpers for change, split payments and expenses ----
def _amount_runs(ws):
    """Rupee-like number runs [(value, start, end)], skipping quantities ('2 kilo')."""
    return [r for r in _runs(" ".join(ws)) if not (r[2] < len(ws) and ws[r[2]] in _UNITS | _GRAM)]


def _near(runs, idx):
    return min(runs, key=lambda r: min(abs(r[1] - idx), abs(r[2] - 1 - idx))) if runs else None


def _at(ws, words):
    """Index of the first word of the first phrase in `words` found in ws, else None."""
    t = " ".join(ws)
    for w in words:
        m = re.search(rf"\b{re.escape(w)}\b", t)
        if m:
            return t[:m.start()].count(" ")
    return None


UDHAR_WORDS = _words(["udhaar", "udhar", "udaar", "credit", "khate mein", "baaki"])


def split_pay(t: str, total: float | None = None):
    """'1500 mein se 500 cash aur 1000 udhaar' / (bill total known) '500 cash baaki udhaar' -> (cash, credit, total) or None."""
    ws = t.split()
    ci, ui = _at(ws, CASH_WORDS), _at(ws, UDHAR_WORDS)
    if ci is None or ui is None:
        return None
    runs = _amount_runs(ws)
    cash = _near(runs, ci)
    credit = _near([r for r in runs if r is not cash], ui)
    if credit and cash and abs(credit[1] - ui) > abs(cash[1] - ui) + 2:
        credit = None  # that number belongs to the cash side
    rest = [r for r in runs if r is not cash and r is not credit]
    total = total or (max(rest)[0] if rest else None) or ((cash[0] if cash else 0) + (credit[0] if credit else 0))
    c = cash[0] if cash else (total - credit[0] if credit else None)
    u = credit[0] if credit else (total - c if c is not None else None)
    if c is None or u is None or c < 0 or u <= 0 or abs(c + u - total) > 0.01:
        return None
    return (round(c, 2), round(u, 2), round(total, 2))


_EN_MARK = set(_words(["paid", "pay", "took", "gave", "give", "to", "the", "is", "has", "how", "much", "what", "received", "does", "owe", "in",
                       "remind", "customer", "owes", "returned", "please", "for", "from", "of", "and", "today", "yes", "no", "cancel", "rupees"]))
_HI_MARK = set(_words(["ko", "ne", "ka", "ki", "ke", "hai", "hain", "diye", "diya", "udhar", "jama", "kitna", "kitne", "mein", "de", "do", "liya", "le",
                       "gaya", "gaye", "karo", "kar", "baki", "haan", "nahi", "aur", "wapas", "likh", "sau", "hazar", "rupaye", "dega", "bhai", "ji", "me", "uske", "uska", "usko", "uski", "kya", "karna", "kardo", "abhi", "kal", "aaj"]))


def spoken_lang(text: str) -> str | None:
    """'en' or 'hinglish' from the words used; None when undecided ('500', 'ok') so the conversation keeps its language."""
    ws = normalize(text).split()
    en, hi = sum(w in _EN_MARK for w in ws), sum(w in _HI_MARK for w in ws)
    return None if en == hi else "en" if en > hi else "hinglish"


# ---- items: 'Ramu ne 2 kilo aata, maggi aur surf liya' -> price-list items with quantities ----
_FRAC = {"adha": 0.5, "adhi": 0.5, "half": 0.5}
_PAV = set(_words(["pav", "paav", "pao"]))  # a quarter kilo


def _ikey(s: str) -> str:
    """Looser key for product names: 'maggi', 'मैगी' (maigi), 'magi' all compare close."""
    return re.sub(r"(.)\1+", r"\1", loose(s))


def find_items(t: str, inv: list[dict], after: bool = False):
    """t: normalized text. inv: [{id, name, aliases}]. -> ([{id, qty}], unused word list). Longest name wins.
    after=True (stock talk, "aloo 20 kilo, maggi 48"): quantity after the name first, else before it."""
    ws, cands = re.sub(r"(\d)([a-z])", r"\1 \2", t).split(), []
    for it in inv:
        names = [n for n in [it["name"], *(it.get("aliases") or "").split(",")] if n.strip()]
        keys = {normalize(n) for n in names} | {normalize(n).split()[0] for n in names if len(normalize(n).split()) > 1}
        for k in keys:
            L, key = len(k.split()), _ikey(k)
            if len(k.replace(" ", "")) < 3 or not key:
                continue
            for i in range(len(ws) - L + 1):
                w = " ".join(ws[i:i + L])
                counted = i and (ws[i - 1] in _UNITS | _GRAM or _num(ws[i - 1]) is not None)  # "3 kilo daal" is lentils, "daal do" is a verb
                if _num(ws[i]) is not None or ws[i] in _UNITS or ws[i] in _STOP or (ws[i] in _KEYWORDS and not counted):
                    continue
                s = SequenceMatcher(None, _ikey(w), key).ratio()
                if s >= 0.8:
                    cands.append((L, s, i, it))
    used, found, all_runs = set(), [], _runs(" ".join(ws))
    for L, s, i, it in sorted(cands, key=lambda x: (-x[0], -x[1])):
        span = set(range(i, i + L))
        if span & used:
            continue
        used |= span
        nxt = next((r for r in all_runs if r[1] == i + L and not set(range(r[1], r[2])) & used), None) if after else None
        if nxt:
            qty, end = nxt[0], nxt[2]
            unit = ws[end] if end < len(ws) and ws[end] in _UNITS | _GRAM else None
            end += 1 if unit else 0
            qty = qty / 1000 if unit in _GRAM else qty * 0.25 if unit in _PAV else qty
            used |= set(range(i + L, end))
            found.append((i, {"id": it["id"], "qty": round(qty, 3)}))
            continue
        j, unit, qty = i - 1, None, None
        if j >= 0 and ws[j] in _UNITS | _GRAM:
            unit, j = ws[j], j - 1
        run = next((r for r in _runs(" ".join(ws[:j + 1])) if r[2] == j + 1), None)
        if run and not set(range(run[1], run[2])) & used:
            qty, start = run[0], run[1]
        elif j >= 0 and (ws[j] in _FRAC or _num(ws[j]) is not None or ws[j] == "eka"):  # "do maggi" / Devanagari "एक" -> eka
            qty, start = _FRAC.get(ws[j]) or _num(ws[j]) or 1, j
        else:
            qty, start = 1, j + 1
        if unit in _GRAM:
            qty /= 1000
        elif unit in _PAV:
            qty *= 0.25
        used |= set(range(start, i))
        found.append((i, {"id": it["id"], "qty": round(qty, 3)}))
    return [f for _, f in sorted(found, key=lambda x: x[0])], [w for k, w in enumerate(ws) if k not in used]



_SWITCH_SKIP = set(_words(["member", "change", "badlo", "badal", "badla", "dalo", "daalo", "dal", "entry", "ye", "yeh", "customer", "grahak", "galat",
                           "instead", "wala", "wali", "naam", "pe", "likho", "likh", "account", "khata", "khate", "person", "nahi", "no", "not", "it", "make"]))


def switch_name(reply: str, old: str | None) -> str | None:
    """On a confirm card: 'Ramu nahi, Ankit ke account mein' / 'Ankit ka hai' / 'change to Ankit' -> 'Ankit' (None for plain yes/no)."""
    t = normalize(reply)
    if not t or (yes_no(t) == "yes" and len(t.split()) <= 3):
        return None
    old_n = normalize(old or "")
    names = [w for w in t.split() if _is_name(w) and w not in _SWITCH_SKIP and w not in old_n.split() and w not in YES and w not in NO]
    return names[-1].title() if names else None


GROUP_WORDS = _words(["dono", "donon", "teeno", "tino", "tinon", "charo", "charon", "sabko", "sab ko", "sabhi ko", "both", "each", "all of them", "har ek"])
