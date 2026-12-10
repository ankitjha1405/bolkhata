import base64, hashlib, hmac, os, secrets, sqlite3, time, uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
import parser as P

# shortcut: on Vercel with no Postgres, SQLite in /tmp resets on cold start; set DATABASE_URL (Neon) for real persistence
DB = os.getenv("DATABASE_PATH", "/tmp/bolkhata.db" if os.getenv("VERCEL") else "bolkhata.db")
DUP_WINDOW_MIN = int(os.getenv("DUPLICATE_WINDOW_MINUTES", "5"))
app = FastAPI(title="BolKhata API")


PG_URL = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")  # set on Vercel (Neon); Docker uses SQLite


class _Row(dict):
    """dict row that also allows row[0], like sqlite3.Row."""
    def __getitem__(self, k):
        return list(self.values())[k] if isinstance(k, int) else super().__getitem__(k)


class _Pg:
    """Tiny sqlite3-style facade over psycopg so the queries below run on both."""
    def __init__(self, con):
        self.con = con

    def execute(self, sql, args=()):
        return self.con.execute(sql.replace("?", "%s"), args)

    def executemany(self, sql, rows):
        with self.con.cursor() as cur:
            cur.executemany(sql.replace("?", "%s"), rows)

    def executescript(self, sql):
        sql = sql.replace("INTEGER PRIMARY KEY", "SERIAL PRIMARY KEY").replace("REAL", "DOUBLE PRECISION")
        for stmt in filter(str.strip, sql.split(";")):
            self.con.execute(stmt)


@contextmanager
def db():
    if PG_URL:
        import psycopg
        with psycopg.connect(PG_URL, row_factory=lambda cur: (lambda vals: _Row(zip([d.name for d in cur.description], vals)))) as con:
            yield _Pg(con)  # psycopg commits on success, rolls back on error
        return
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        with con:  # one transaction: commit on success, rollback on error
            yield con
    finally:
        con.close()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS shops(id INTEGER PRIMARY KEY, name TEXT NOT NULL, owner TEXT, phone TEXT NOT NULL UNIQUE,
          pin_hash TEXT NOT NULL, failed INTEGER NOT NULL DEFAULT 0, locked_until REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS app_secret(id INTEGER PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS customers(id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT,
          opening_balance REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS transactions(id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
          type TEXT NOT NULL CHECK(type IN ('CREDIT','PAYMENT')), amount REAL NOT NULL CHECK(amount > 0),
          description TEXT, created_at TEXT NOT NULL, request_id TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS shop_days(id INTEGER PRIMARY KEY, opened_at TEXT NOT NULL, closed_at TEXT,
          open_outstanding REAL NOT NULL, close_outstanding REAL);
        CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('todo','missed')), text TEXT NOT NULL,
          customer_id INTEGER REFERENCES customers(id), item TEXT, due TEXT, done INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS shop_aliases(shop_id INTEGER NOT NULL, heard TEXT NOT NULL, customer_id INTEGER NOT NULL REFERENCES customers(id),
          PRIMARY KEY(shop_id, heard));
        """)
        for t in ("customers", "shop_days", "notes"):  # older DBs: add owner column; rows from before login stay hidden (shop_id NULL)
            if PG_URL:
                c.execute(f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS shop_id INTEGER REFERENCES shops(id)")
            elif "shop_id" not in [r[1] for r in c.execute(f"PRAGMA table_info({t})")]:
                c.execute(f"ALTER TABLE {t} ADD COLUMN shop_id INTEGER REFERENCES shops(id)")
        if not c.execute("SELECT 1 FROM app_secret").fetchone():
            c.execute("INSERT INTO app_secret(id, value) VALUES(1, ?)", (secrets.token_hex(32),))
        global SECRET
        SECRET = (os.getenv("AUTH_SECRET") or c.execute("SELECT value FROM app_secret").fetchone()[0]).encode()


def seed(c, sid):
    """Sample khata for demos/tests."""
    t0 = datetime.now(timezone.utc)
    ago = lambda **k: (t0 - timedelta(**k)).isoformat(timespec="seconds")
    people = [("Ramesh Kumar", "9876500001", 500), ("Suresh Yadav", "9876500002", 0), ("Sunita Devi", None, 1200),
              ("Mohan Lal", "9876500004", 300), ("Priya Sharma", None, 0), ("Rajesh Gupta", "9876500006", 800)]
    ids = [c.execute("INSERT INTO customers(name,phone,opening_balance,created_at,shop_id) VALUES(?,?,?,?,?) RETURNING id",
                     (n, p, ob, ago(days=30), sid)).fetchone()[0] for n, p, ob in people]
    txs = [(2, "CREDIT", 450, "Atta, daal", ago(days=3)), (3, "PAYMENT", 500, "Cash", ago(days=2)), (4, "CREDIT", 120, "Doodh", ago(days=1)),
           (5, "CREDIT", 680, "Mahine ka samaan", ago(hours=5)), (6, "PAYMENT", 300, "UPI", ago(hours=3)), (2, "PAYMENT", 200, "Cash", ago(hours=1))]
    c.executemany("INSERT INTO transactions(customer_id,type,amount,description,created_at) VALUES(?,?,?,?,?)", [(ids[i - 1], *r) for i, *r in txs])


BAL_SQL = """SELECT c.*, c.opening_balance
  + COALESCE(SUM(CASE WHEN t.type='CREDIT' THEN t.amount END),0)
  - COALESCE(SUM(CASE WHEN t.type='PAYMENT' THEN t.amount END),0) AS balance,
  MAX(t.created_at) AS last_activity
  FROM customers c LEFT JOIN transactions t ON t.customer_id=c.id WHERE c.shop_id=? {where} GROUP BY c.id ORDER BY c.name"""
MINE = "customer_id IN (SELECT id FROM customers WHERE shop_id=?)"  # scopes transactions to one shop


def customers(c, sid, cid=None):
    rows = c.execute(BAL_SQL.format(where="AND c.id=?" if cid else ""), (sid, cid) if cid else (sid,)).fetchall()
    return [dict(r) for r in rows]


def tx_rows(c, sid, where="", args=(), limit=100):
    return [dict(r) for r in c.execute(
        f"SELECT t.*, c.name AS customer_name FROM transactions t JOIN customers c ON c.id=t.customer_id WHERE c.shop_id=? {where} ORDER BY t.created_at DESC, t.id DESC LIMIT ?",
        (sid, *args, limit))]


SECRET = b""
init()


# ---- auth: phone + PIN, stateless signed token (no SMS provider needed) ----
TOKEN_DAYS, MAX_FAILS, LOCK_SEC = 30, 5, 15 * 60


def _hash_pin(pin, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 200_000).hex()


def _check_pin(pin, stored):
    return hmac.compare_digest(_hash_pin(pin, stored.split("$")[0]), stored)


def _token(sid):
    body = f"{sid}.{int(time.time()) + TOKEN_DAYS * 86400}"
    sig = hmac.new(SECRET, body.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{body}.{sig}".encode()).decode()


def auth(authorization: str | None = Header(None)) -> int:
    """Dependency: returns the logged-in shop id or 401."""
    try:
        sid, exp, sig = base64.urlsafe_b64decode(authorization.removeprefix("Bearer ").encode()).decode().split(".")
        ok = hmac.compare_digest(hmac.new(SECRET, f"{sid}.{exp}".encode(), hashlib.sha256).hexdigest(), sig) and int(exp) > time.time()
    except Exception:
        ok = False
    if not ok:
        raise HTTPException(401, "Login karein")
    return int(sid)


def _phone(p):
    d = "".join(ch for ch in p if ch.isdigit())[-10:]
    if len(d) != 10:
        raise HTTPException(422, "10 digit mobile number daaliye")
    return d


class SignupIn(BaseModel):
    shop_name: str = Field(min_length=1, max_length=80)
    owner: str | None = Field(None, max_length=80)
    phone: str = Field(max_length=20)
    pin: str = Field(pattern=r"^\d{4,6}$")
    demo: bool = False  # fill with sample customers to try the app


class LoginIn(BaseModel):
    phone: str = Field(max_length=20)
    pin: str = Field(max_length=6)


def _shop_out(r):
    return {"id": r["id"], "name": r["name"], "owner": r["owner"], "phone": r["phone"]}


@app.post("/api/auth/signup", status_code=201)
def signup(body: SignupIn):
    phone = _phone(body.phone)
    with db() as c:
        if c.execute("SELECT 1 FROM shops WHERE phone=?", (phone,)).fetchone():
            raise HTTPException(409, "Is number se khata pehle se hai. Login karein.")
        sid = c.execute("INSERT INTO shops(name,owner,phone,pin_hash,created_at) VALUES(?,?,?,?,?) RETURNING id",
                        (body.shop_name.strip(), (body.owner or "").strip() or None, phone, _hash_pin(body.pin), now())).fetchone()[0]
        if body.demo:
            seed(c, sid)
        shop = c.execute("SELECT * FROM shops WHERE id=?", (sid,)).fetchone()
        return {"token": _token(sid), "shop": _shop_out(shop)}


@app.post("/api/auth/login")
def login(body: LoginIn):
    phone = _phone(body.phone)
    with db() as c:
        r = c.execute("SELECT * FROM shops WHERE phone=?", (phone,)).fetchone()
        if not r:
            raise HTTPException(401, "Is number se koi khata nahi. Naya khata banaiye.")
        if r["locked_until"] > time.time():
            raise HTTPException(429, f"Bahut galat PIN. {int((r['locked_until'] - time.time()) // 60) + 1} minute baad try karein.")
        good = _check_pin(body.pin, r["pin_hash"])
        fails = 0 if good else r["failed"] + 1
        c.execute("UPDATE shops SET failed=?, locked_until=? WHERE id=?",
                  (0 if fails >= MAX_FAILS else fails, time.time() + LOCK_SEC if fails >= MAX_FAILS else 0, r["id"]))
    if not good:  # raised after the with-block so the fail count is committed, not rolled back
        raise HTTPException(401, "PIN galat hai.")
    return {"token": _token(r["id"]), "shop": _shop_out(r)}


@app.get("/api/auth/me")
def me(sid: int = Depends(auth)):
    with db() as c:
        r = c.execute("SELECT * FROM shops WHERE id=?", (sid,)).fetchone()
        if not r:
            raise HTTPException(401, "Login karein")
        return _shop_out(r)


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/dashboard")
def dashboard(sid: int = Depends(auth)):
    # shortcut: "today" is fixed to IST (+5:30); make it a shop setting if shops outside India are added
    ist = timezone(timedelta(hours=5, minutes=30))
    today = datetime.now(ist).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat(timespec="seconds")
    with db() as c:
        cs = customers(c, sid)
        s = lambda typ: c.execute(f"SELECT COALESCE(SUM(amount),0) FROM transactions WHERE type=? AND created_at>=? AND {MINE}", (typ, today, sid)).fetchone()[0]
        return {"today_credit": s("CREDIT"), "today_payments": s("PAYMENT"),
                "total_outstanding": sum(max(x["balance"], 0) for x in cs), "customer_count": len(cs),
                "recent": tx_rows(c, sid, limit=8)}


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    phone: str | None = None
    opening_balance: float = Field(0, ge=0)


@app.get("/api/customers")
def list_customers(q: str | None = None, sid: int = Depends(auth)):
    with db() as c:
        cs = customers(c, sid)
    if q:
        ids = {m["id"] for m in P.match_customers(q, cs)}
        cs = [x for x in cs if x["id"] in ids or q.lower() in x["name"].lower()]
    return cs


@app.post("/api/customers", status_code=201)
def create_customer(body: CustomerIn, sid: int = Depends(auth)):
    with db() as c:
        cid = c.execute("INSERT INTO customers(name,phone,opening_balance,created_at,shop_id) VALUES(?,?,?,?,?) RETURNING id",
                        (body.name.strip().title(), body.phone, body.opening_balance, now(), sid)).fetchone()[0]
        return customers(c, sid, cid)[0]


@app.get("/api/customers/{cid}")
def get_customer(cid: int, sid: int = Depends(auth)):
    with db() as c:
        cs = customers(c, sid, cid)
        if not cs:
            raise HTTPException(404, "Customer not found")
        return cs[0] | {"transactions": tx_rows(c, sid, "AND t.customer_id=?", (cid,), 500)}


class PreviewIn(BaseModel):
    text: str = Field(max_length=500)
    customer_id: int | None = None  # set when the user already picked from a list
    alternatives: list[str] = Field(default_factory=list, max_length=5)  # other speech-to-text guesses, best first
    last_customer_id: int | None = None  # who we were just talking about, for "uske / usko"
    item: str | None = Field(None, max_length=80)  # answer to "Kaunsa product nahi tha?"


def _fmt(n):
    return f"{n:,.0f}" if n == int(n) else f"{n:,.2f}"


def _wa(cust, text):
    """WhatsApp click-to-chat link; no API key. Indian 10-digit numbers get +91."""
    from urllib.parse import quote
    digits = "".join(ch for ch in (cust.get("phone") or "") if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits
    return f"https://wa.me/{digits}?text={quote(text)}"


def _remind_text(cust):
    return (f"Namaste {cust['name']} ji 🙏\nAapka hamari dukaan par ₹{_fmt(cust['balance'])} ka udhaar baaki hai. "
            f"Jab suvidha ho, chuka dijiye. Dhanyavaad!\n— BolKhata se bheja gaya")


def _receipt_text(cust, typ, amount, note):
    what = "udhaar likha gaya" if typ == "CREDIT" else "payment mila"
    return (f"Namaste {cust['name']} ji 🙏\n₹{_fmt(amount)} {what}{f' ({note})' if note else ''}.\n"
            f"Ab kul baaki: ₹{_fmt(cust['balance'])}.\n— BolKhata")


def _match(c, sid, name, cs):
    """Customer matches for a heard name: learned aliases first ('remix' -> Ramesh), then fuzzy."""
    if not name:
        return []
    a = c.execute("SELECT customer_id FROM shop_aliases WHERE shop_id=? AND heard=?", (sid, P.loose(name))).fetchone()
    if a:
        return [x | {"score": 1.0} for x in cs if x["id"] == a[0]]
    return [next(x for x in cs if x["id"] == m["id"]) | {"score": m["score"]} for m in P.match_customers(name, cs)]


def _risk(c, cust, new_balance):
    """Simple credit-risk rule: big balance and no payment in 30 days."""
    if new_balance < 1000:
        return None
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
    paid = c.execute("SELECT 1 FROM transactions WHERE customer_id=? AND type='PAYMENT' AND created_at>=?", (cust["id"], since)).fetchone()
    return None if paid else f"{cust['name']} ne 30 din se koi payment nahi diya, aur baaki {_fmt(new_balance)} ho jayega."


def _today(c, sid, cs):
    ist = timezone(timedelta(hours=5, minutes=30))
    start = datetime.now(ist).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat(timespec="seconds")
    s = lambda typ: c.execute(f"SELECT COALESCE(SUM(amount),0), COUNT(*) FROM transactions WHERE type=? AND created_at>=? AND {MINE}", (typ, start, sid)).fetchone()
    (cr, ncr), (pa, npa) = s("CREDIT"), s("PAYMENT")
    top = max(cs, key=lambda x: x["balance"], default=None)
    say = f"Aaj {ncr} entry mein {_fmt(cr)} rupaye udhaar gaya, aur {npa} payment mein {_fmt(pa)} rupaye aaye."
    if top and top["balance"] > 0:
        say += f" Sabse zyada baaki {top['name']} par hai, {_fmt(top['balance'])} rupaye."
    return say


@app.post("/api/transactions/preview")
def preview(body: PreviewIn, sid: int = Depends(auth)):
    """Parse speech, validate, and return what WOULD be saved. Never writes."""
    with db() as c:
        cs = customers(c, sid)
        text = P.best_guess([body.text, *[a[:500] for a in body.alternatives]], cs)
        rest, desc = P.describe(text) if not body.customer_id else (text, None)
        d = P.detect(rest) | {"heard": text}
        if desc and d["intent"] in ("NOTE", "MISSED"):  # a note about "woh uncle" is fine without knowing who
            found = _described(c, sid, desc, cs)
            if len(found) == 1:
                body.customer_id = found[0]["id"]
        elif desc:  # "jiska 500 baaki hai" / "kal jo aaye the": find who from the ledger
            found = _described(c, sid, desc, cs)
            if not found:
                return d | {"status": "unknown_customer", "say": "Aisa koi grahak nahi mila. Naam bataiye."}
            if len(found) > 1:
                names = ", ".join(m["name"] for m in found[:4])
                return d | {"status": "ambiguous", "matches": found[:4], "say": f"Kaun se? {names}. Naam boliye ya chuniye."}
            body.customer_id = found[0]["id"]
        if not body.customer_id and (multi := _multi(c, sid, text, cs, d)):
            return multi
        if not body.customer_id and not d["name"] and d["pronoun"] and body.last_customer_id:
            body.customer_id = body.last_customer_id  # "uske account mein" = the customer we just discussed
        if body.customer_id:
            matches = [x for x in cs if x["id"] == body.customer_id]
            d["name"] = d["name"] or (matches[0]["name"] if matches else None)
        else:
            matches = _match(c, sid, d["name"], cs)
        if d["intent"] == "NOTE" and not (P.has_note_words(text) or P.due_in_days(text) is not None or matches):
            d["intent"] = "UNKNOWN"  # "chai order karna hai": a 'karna hai' with no time, no customer, no 'yaad' is not a shop reminder
        if d["intent"] in ("NOTE", "MISSED"):
            return _save_note(c, sid, d, text, matches, body.item)
        if d["intent"] == "QUERY_MISSED":
            return d | {"status": "answer", "say": _missed_report(c, sid)}
        if d["intent"] == "FORGOT":
            items = _forgot(c, sid, cs)
            say = f"Haan! {_join(items)}." if items else "Nahi, abhi kuch pending nahi hai."
            return d | {"status": "answer", "items": None, "todo": items, "say": say}
        if d["intent"] in ("OPEN_SHOP", "CLOSE_SHOP"):
            return d | {"status": "shop", "action": "open" if d["intent"] == "OPEN_SHOP" else "close", "say": ""}
        if d["intent"] == "QUERY_TODAY":
            return d | {"status": "answer", "say": _today(c, sid, cs)}
        if d["intent"] in ("REMIND", "QUERY_ITEMS"):
            if not matches:
                return d | {"status": "unknown_customer", "say": f"{d['name'] or 'Is'} naam ka koi grahak nahi mila."}
            m = matches[0]
            if d["intent"] == "REMIND":
                if m["balance"] <= 0:
                    return d | {"status": "answer", "customer": m, "say": f"{m['name']} ka koi udhaar baaki nahi hai."}
                return d | {"status": "remind", "customer": m, "link": _wa(m, _remind_text(m)),
                            "say": f"{m['name']} ka {_fmt(m['balance'])} baaki hai. WhatsApp message taiyaar hai, bhejiye button dabaiye."}
            since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
            got = [r["description"] for r in tx_rows(c, sid, "AND t.customer_id=? AND t.type='CREDIT' AND t.created_at>=?", (m["id"], since), 10) if r["description"]]
            return d | {"status": "answer", "customer": m,
                        "say": f"Is mahine {m['name']} ne liya: {', '.join(got[:5])}." if got else f"Is mahine {m['name']} ki koi udhaar entry nahi hai."}
        if d["intent"] == "QUERY_TOTAL":
            tot = sum(max(x["balance"], 0) for x in cs)
            return d | {"status": "answer", "say": f"Kul baaki udhaar {_fmt(tot)} rupaye hai, {sum(x['balance'] > 0 for x in cs)} grahakon par."}
        if d["intent"] == "QUERY_CUSTOMER":
            if not matches:
                return d | {"status": "unknown_customer", "say": f"{d['name']} naam ka koi grahak nahi mila."}
            m = matches[0]
            return d | {"status": "answer", "customer": m, "say": f"{m['name']} ka baaki udhaar {_fmt(m['balance'])} rupaye hai."}
        who = matches[0]["name"] if matches else (d["name"] or "").title()
        if d["intent"] == "UNKNOWN":
            if d["amount"] is not None or matches:  # we got part of it: ask only for what is missing
                what = f"{who} ke {_fmt(d['amount'])} rupaye" if d["name"] and d["amount"] is not None else (who if d["name"] else f"{_fmt(d['amount'])} rupaye")
                return d | {"status": "missing_intent", "say": f"{what}: udhaar likhna hai ya payment mila hai?"}
            if len(d["normalized"].split()) >= 4:  # a real request, just not something BolKhata does
                return d | {"status": "unclear", "say": "Yeh main nahi kar sakti. Main udhaar, payment, hisaab aur yaad dilane mein madad karti hoon. Kya entry karni hai?"}
            return d | {"status": "unclear", "say": "Hmm, samjhi nahi. Udhaar likhna hai, payment lena hai, ya hisaab dekhna hai?"}
        if not d["name"] and not body.customer_id:
            ask = "Kiske account mein?" if d["intent"] == "CREDIT" else "Kisne diye?"
            if d["pronoun"]:
                ask = "Kiske account mein? Naam bataiye." if d["intent"] == "CREDIT" else "Kisne diye? Naam bataiye."
            return d | {"status": "missing_customer", "say": ask}
        if d["amount"] is None:
            ask = f"{who} ko kitne ka udhaar?" if d["intent"] == "CREDIT" else f"{who} ne kitne diye?"
            return d | {"status": "missing_amount", "matches": matches, "say": ask}
        if not (0 < d["amount"] <= 1_000_000):
            return d | {"status": "invalid_amount", "say": "Yeh rakam sahi nahi lagti. Dobara boliye."}
        if not matches:
            return d | {"status": "new_customer", "say": f"{d['name'].title()} naya grahak hai. Naya khata banakar entry karoon?"}
        exact = [m for m in matches if m.get("score", 1) >= 0.95]
        if len(matches) > 1 and len(exact) != 1:
            names = ", ".join(m["name"] for m in matches[:4])
            return d | {"status": "ambiguous", "matches": matches[:4], "say": f"Kaunse grahak? {names}. Naam boliye ya chuniye."}
        m = exact[0] if exact else matches[0]
        delta = d["amount"] if d["intent"] == "CREDIT" else -d["amount"]
        since = (datetime.now(timezone.utc) - timedelta(minutes=DUP_WINDOW_MIN)).isoformat(timespec="seconds")
        dup = c.execute("SELECT id FROM transactions WHERE customer_id=? AND type=? AND amount=? AND created_at>=?",
                        (m["id"], d["intent"], d["amount"], since)).fetchone()
        verb = "ke khate mein {a} rupaye jod doon?" if d["intent"] == "CREDIT" else "se {a} rupaye jama kar loon?"
        say = f"{m['name']} " + verb.format(a=_fmt(d["amount"]))
        if dup:
            say = f"Dhyaan dein, yahi entry abhi kuch der pehle bhi hui thi. {say}"
        risk = _risk(c, m, m["balance"] + delta) if d["intent"] == "CREDIT" else None
        if risk:
            say = f"Savdhaan: {risk} {say}"
        return d | {"status": "confirm", "customer": m, "new_balance": m["balance"] + delta, "duplicate": bool(dup), "risk": risk, "say": say}


def _multi(c, sid, text, cs, whole):
    """'Ramesh ko 200, Suresh ne 500 diye aur Sunita ko dedh sau' -> several entries, only if EVERY part is a known customer + amount."""
    parts = P.split_entries(text)
    if len(parts) < 2:
        return None
    entries = []
    for p in parts:
        d = P.detect(p)
        intent = d["intent"] if d["intent"] in ("CREDIT", "PAYMENT") else whole["intent"]
        m = _match(c, sid, d["name"], cs)
        if intent not in ("CREDIT", "PAYMENT") or d["amount"] is None or not m or not (0 < d["amount"] <= 1_000_000):
            return None
        m = m[0]
        delta = d["amount"] if intent == "CREDIT" else -d["amount"]
        entries.append({"customer": m, "intent": intent, "amount": d["amount"], "items": d["items"], "new_balance": m["balance"] + delta})
    lines = [f"{e['customer']['name']} {'ko' if e['intent'] == 'CREDIT' else 'se'} {_fmt(e['amount'])} {'udhaar' if e['intent'] == 'CREDIT' else 'jama'}" for e in entries]
    return {"status": "multi", "intent": "MULTI", "name": None, "amount": None, "heard": text, "entries": entries,
            "say": f"{len(entries)} entry: " + ", ".join(lines) + ". Sab save karoon?"}


class TxIn(BaseModel):
    customer_id: int | None = None
    new_customer_name: str | None = Field(None, max_length=80)
    type: str = Field(pattern="^(CREDIT|PAYMENT)$")
    amount: float = Field(gt=0, le=1_000_000)
    description: str | None = Field(None, max_length=200)
    request_id: str = Field(default_factory=lambda: uuid.uuid4().hex, max_length=64)


@app.post("/api/transactions", status_code=201)
def save(body: TxIn, sid: int = Depends(auth)):
    with db() as c:  # customer create + tx insert are one atomic transaction
        prior = c.execute("SELECT customer_id FROM transactions WHERE request_id=?", (body.request_id,)).fetchone()
        if prior and not customers(c, sid, prior[0]):
            raise HTTPException(409, "request_id already used")
        if prior:  # same submit twice (double tap / retry): return the original, don't double-count
            cust = customers(c, sid, prior[0])[0]
            return {"customer": cust, "duplicate_submit": True, "say": f"Yeh entry pehle hi ho chuki hai. {cust['name']} ka total udhaar {_fmt(cust['balance'])} rupaye hai."}
        cid = body.customer_id
        if cid is None:
            if not (body.new_customer_name or "").strip():
                raise HTTPException(422, "customer_id or new_customer_name required")
            cid = c.execute("INSERT INTO customers(name,opening_balance,created_at,shop_id) VALUES(?,0,?,?) RETURNING id",
                            (body.new_customer_name.strip().title(), now(), sid)).fetchone()[0]
        elif not customers(c, sid, cid):
            raise HTTPException(404, "Customer not found")
        c.execute("INSERT INTO transactions(customer_id,type,amount,description,created_at,request_id) VALUES(?,?,?,?,?,?)",
                  (cid, body.type, body.amount, body.description, now(), body.request_id))
        cust = customers(c, sid, cid)[0]
        return {"customer": cust, "receipt_link": _wa(cust, _receipt_text(cust, body.type, body.amount, body.description)),
                "say": f"Ho gaya! {cust['name']} ka total udhaar ab {_fmt(cust['balance'])} rupaye hai."}


@app.get("/api/transactions")
def history(customer_id: int | None = None, limit: int = 100, sid: int = Depends(auth)):
    with db() as c:
        return tx_rows(c, sid, "AND t.customer_id=?" if customer_id else "", (customer_id,) if customer_id else (), min(limit, 500))


class YesNoIn(BaseModel):
    text: str = Field(max_length=200)


@app.post("/api/yesno")
def yesno(body: YesNoIn, sid: int = Depends(auth)):
    return {"answer": P.yes_no(body.text)}


class AliasIn(BaseModel):
    heard: str = Field(min_length=1, max_length=80)
    customer_id: int


@app.post("/api/aliases", status_code=201)
def learn_alias(body: AliasIn, sid: int = Depends(auth)):
    """Remember that this shop's mic hears 'remix' for Ramesh."""
    key = P.loose(body.heard)
    with db() as c:
        if not customers(c, sid, body.customer_id):
            raise HTTPException(404, "Customer not found")
        c.execute("DELETE FROM shop_aliases WHERE shop_id=? AND heard=?", (sid, key))
        c.execute("INSERT INTO shop_aliases(shop_id, heard, customer_id) VALUES(?,?,?)", (sid, key, body.customer_id))
    return {"heard": key, "customer_id": body.customer_id}


@app.get("/api/customers/{cid}/remind")
def remind(cid: int, sid: int = Depends(auth)):
    with db() as c:
        cust = customers(c, sid, cid)
        if not cust:
            raise HTTPException(404, "Customer not found")
        return {"link": _wa(cust[0], _remind_text(cust[0]))}


def _outstanding(cs):
    return sum(max(x["balance"], 0) for x in cs)


def _top_dues(cs, n=3):
    top = sorted((x for x in cs if x["balance"] > 0), key=lambda x: -x["balance"])[:n]
    return ", ".join(f"{x['name']} {_fmt(x['balance'])}" for x in top)


@app.get("/api/shop")
def shop_state(sid: int = Depends(auth)):
    with db() as c:
        r = c.execute("SELECT * FROM shop_days WHERE shop_id=? ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
        return {"day": dict(r) if r else None, "open": bool(r and not r["closed_at"])}


@app.post("/api/shop/open")
def shop_open(sid: int = Depends(auth)):
    with db() as c:
        last = c.execute("SELECT * FROM shop_days WHERE shop_id=? ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
        cs = customers(c, sid)
        out = _outstanding(cs)
        if last and not last["closed_at"]:
            return {"open": True, "say": f"Dukaan pehle se khuli hai. Kul baaki udhaar {_fmt(out)} rupaye hai."}
        c.execute("INSERT INTO shop_days(opened_at, open_outstanding, shop_id) VALUES(?,?,?)", (now(), out, sid))
        say = f"Dukaan khul gayi. Kul baaki udhaar {_fmt(out)} rupaye hai, {sum(x['balance'] > 0 for x in cs)} grahakon par."
        if last and last["close_outstanding"] is not None and last["close_outstanding"] != out:
            say += f" Kal band karte waqt {_fmt(last['close_outstanding'])} tha."
        if (top := _top_dues(cs)):
            say += f" Aaj inse vasooli kar sakte hain: {top}."
        due = c.execute("SELECT COUNT(*) FROM notes WHERE shop_id=? AND done=0 AND (due IS NULL OR due<=?)", (sid, _today_ist().isoformat())).fetchone()[0]
        if due:
            say += f" Aaj ke {due} kaam bhi yaad dilane hain; poochiye 'aaj kya yaad dilana hai'."
        return {"open": True, "outstanding": out, "top": top, "say": say}


@app.post("/api/shop/close")
def shop_close(sid: int = Depends(auth)):
    with db() as c:
        day = c.execute("SELECT * FROM shop_days WHERE closed_at IS NULL AND shop_id=? ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
        cs = customers(c, sid)
        out = _outstanding(cs)
        if not day:
            return {"open": False, "say": f"Dukaan aaj khuli hi nahi thi. Kul baaki udhaar {_fmt(out)} rupaye hai."}
        s = lambda typ: c.execute(f"SELECT COALESCE(SUM(amount),0), COUNT(*) FROM transactions WHERE type=? AND created_at>=? AND {MINE}",
                                  (typ, day["opened_at"], sid)).fetchone()
        (cr, ncr), (pa, npa) = s("CREDIT"), s("PAYMENT")
        c.execute("UPDATE shop_days SET closed_at=?, close_outstanding=? WHERE id=?", (now(), out, day["id"]))
        diff = out - day["open_outstanding"]
        trend = f"{_fmt(abs(diff))} rupaye badh gaya" if diff > 0 else f"{_fmt(abs(diff))} rupaye kam hua" if diff < 0 else "utna hi raha"
        say = (f"Dukaan band. Aaj {ncr} udhaar entry, {_fmt(cr)} rupaye; {npa} payment, {_fmt(pa)} rupaye aaye. "
               f"Subah baaki {_fmt(day['open_outstanding'])} tha, ab {_fmt(out)} hai, yaani {trend}.")
        if (top := _top_dues(cs)):
            say += f" Sabse zyada baaki: {top}."
        return {"open": False, "credit": cr, "payments": pa, "open_outstanding": day["open_outstanding"],
                "close_outstanding": out, "top": top, "say": say}


def _today_ist():
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date()


def _described(c, sid, desc, cs):
    if "amount" in desc:
        n = desc["amount"]
        near = [x for x in cs if abs(x["balance"] - n) <= max(1, 0.05 * n)]
        return near or sorted([x for x in cs if abs(x["balance"] - n) <= 0.2 * n], key=lambda x: abs(x["balance"] - n))
    a, b = desc["days"]
    ist = timezone(timedelta(hours=5, minutes=30))
    day0 = datetime.combine(_today_ist(), datetime.min.time(), ist)
    lo = (day0 - timedelta(days=b)).astimezone(timezone.utc).isoformat(timespec="seconds")
    hi = (day0 - timedelta(days=a - 1)).astimezone(timezone.utc).isoformat(timespec="seconds")
    ids = [r[0] for r in c.execute(f"SELECT DISTINCT customer_id FROM transactions WHERE created_at>=? AND created_at<? AND {MINE}", (lo, hi, sid))]
    return [x for x in cs if x["id"] in ids]


def _due_date(text):
    d = P.due_in_days(text)
    if d is None:
        return None
    today = _today_ist()
    if isinstance(d, str):  # weekday name
        d = (P.WEEKDAYS[d] - today.weekday()) % 7 or 7
    return (today + timedelta(days=d)).isoformat()


def _when(due):
    if not due:
        return ""
    n = (datetime.fromisoformat(due).date() - _today_ist()).days
    return {0: " aaj", 1: " kal", 2: " parso"}.get(n, f" {datetime.fromisoformat(due).strftime('%A')} ko" if 0 < n < 7 else f" {due} ko")


_MONEY_NOTE = ("paise", "paisa", "payment", "udhar", "rupaye", "baki", "hisab", "vasuli", "tagada")


def _save_note(c, sid, d, text, matches, item=None):
    """Reminders and missed sales are saved straight away (no money moves, so no confirm step)."""
    cust = matches[0] if matches and matches[0].get("score", 1) >= 0.85 else None
    due = _due_date(text)
    when = _when(due).strip()
    if d["intent"] == "MISSED":
        item = (P.normalize(item) if item else None) or P.missed_item(text, d["name"])
        if not item:
            return d | {"status": "missing_item", "customer": cust, "say": "Kaunsa product nahi tha? Main yaad rakh sakti hoon."}
        c.execute("INSERT INTO notes(kind,text,customer_id,item,due,created_at,shop_id) VALUES('missed',?,?,?,?,?,?)",
                  (text, cust and cust["id"], item, due, now(), sid))
        say = f"Theek hai, {item.title()} ka ek missed-demand note jod diya."
        return d | {"status": "noted", "customer": cust, "say": say + (f" {when.capitalize()} yaad dila dungi." if due else "")}
    c.execute("INSERT INTO notes(kind,text,customer_id,due,created_at,shop_id) VALUES('todo',?,?,?,?,?)", (text, cust and cust["id"], due, now(), sid))
    later = f"{when.capitalize()} reminder de dungi." if due else "Yaad rakh liya, poochne par bata dungi."
    if cust and cust["balance"] > 0 and any(w in d["normalized"] for w in _MONEY_NOTE):
        return d | {"status": "noted", "customer": cust, "say": f"Theek hai. {cust['name'].split()[0]} ka ₹{_fmt(cust['balance'])} pending hai. {later}"}
    return d | {"status": "noted", "customer": cust, "say": f"Theek hai. {later}"}


def _missed_report(c, sid):
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    rows = c.execute("SELECT item, customer_id FROM notes WHERE shop_id=? AND kind='missed' AND created_at>=?", (sid, since)).fetchall()
    if not rows:
        return "Is hafte koi maal ki kami note nahi hui."
    counts = {}
    for r in rows:
        counts[r["item"] or "kuch aur"] = counts.get(r["item"] or "kuch aur", 0) + 1
    top = ", ".join(f"{k} {v} baar" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])[:5])
    return f"Is hafte {len(rows)} baar grahakon ne aisa maal maanga jo nahi tha: {top}. Yeh stock mangwa lijiye."


def _forgot(c, sid, cs):
    """What the shopkeeper should remember now: reminders due up to tomorrow, unmet demand, risky dues. Phrases, best first."""
    today = _today_ist()
    upto = (today + timedelta(days=1)).isoformat()
    out, missed = [], {}
    for r in c.execute("SELECT n.*, cu.name AS cname FROM notes n LEFT JOIN customers cu ON cu.id=n.customer_id "
                       "WHERE n.shop_id=? AND n.done=0 AND (n.due IS NULL OR n.due<=?) ORDER BY n.due IS NULL, n.due, n.id LIMIT 12", (sid, upto)):
        tag = "" if not r["due"] else " (der ho gayi)" if r["due"] < today.isoformat() else " (kal)" if r["due"] > today.isoformat() else ""
        if r["kind"] == "missed":
            missed.setdefault((r["item"] or "kuch").title(), []).append(r["cname"])
            continue
        cust = next((x for x in cs if x["id"] == r["customer_id"]), None)
        if cust and cust["balance"] > 0 and any(w in P.normalize(r["text"]) for w in _MONEY_NOTE):
            out.append(f"{cust['name'].split()[0]} ka ₹{_fmt(cust['balance'])} payment{tag}")
        else:
            out.append(f"{r['text'].strip().rstrip('.?')}{tag}")
    for item, who in missed.items():
        named = [w for w in who if w]
        if len(who) == 1:
            out.append(f"{named[0] if named else 'ek grahak'} ne {item} maanga tha jo nahi tha")
        else:
            out.append(f"{len(who)} grahakon ne {item} maanga jo nahi tha")
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
    for x in sorted(cs, key=lambda x: -x["balance"]):
        if len(out) >= 6:
            break
        if x["balance"] >= 1000 and not c.execute("SELECT 1 FROM transactions WHERE customer_id=? AND type='PAYMENT' AND created_at>=?", (x["id"], since)).fetchone():
            out.append(f"{x['name'].split()[0]} ka ₹{_fmt(x['balance'])} 30 din se baaki")
    return out


def _join(xs):
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + ", aur " + xs[-1]


@app.get("/api/notes")
def list_notes(sid: int = Depends(auth)):
    with db() as c:
        rows = c.execute("SELECT n.*, cu.name AS customer_name FROM notes n LEFT JOIN customers cu ON cu.id=n.customer_id "
                         "WHERE n.shop_id=? ORDER BY n.done, n.due IS NULL, n.due, n.id DESC LIMIT 200", (sid,)).fetchall()
        return {"notes": [dict(r) for r in rows], "missed_report": _missed_report(c, sid), "forgot": _forgot(c, sid, customers(c, sid))}


@app.post("/api/notes/{nid}/done")
def note_done(nid: int, sid: int = Depends(auth)):
    with db() as c:
        if not c.execute("SELECT 1 FROM notes WHERE id=? AND shop_id=?", (nid, sid)).fetchone():
            raise HTTPException(404, "Note not found")
        c.execute("UPDATE notes SET done=1 WHERE id=? AND shop_id=?", (nid, sid))
    return {"ok": True}
