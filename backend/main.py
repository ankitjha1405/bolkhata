import base64, contextvars, hashlib, hmac, json, os, secrets, sqlite3, time, urllib.request, uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field
import parser as P
import re

# shortcut: on Vercel with no Postgres, SQLite in /tmp resets on cold start; set DATABASE_URL (Neon) for real persistence
DB = os.getenv("DATABASE_PATH", "/tmp/bolkhata.db" if os.getenv("VERCEL") else "bolkhata.db")
DUP_WINDOW_MIN = int(os.getenv("DUPLICATE_WINDOW_MINUTES", "5"))
app = FastAPI(title="BolKhata API")
LANG = contextvars.ContextVar("lang", default="hinglish")


@app.middleware("http")
async def _lang(request, call_next):
    LANG.set("en" if request.headers.get("x-lang") == "en" else "hinglish")
    return await call_next(request)


def T(hinglish, english):
    """Pick the reply in the app language chosen in Profile."""
    return english if LANG.get() == "en" else hinglish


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
        CREATE TABLE IF NOT EXISTS email_otps(email TEXT PRIMARY KEY, code_hash TEXT NOT NULL, expires REAL NOT NULL,
          tries INTEGER NOT NULL DEFAULT 0, sent_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS sales(id INTEGER PRIMARY KEY, shop_id INTEGER NOT NULL REFERENCES shops(id), customer_id INTEGER REFERENCES customers(id),
          mode TEXT NOT NULL CHECK(mode IN ('cash','credit')), total REAL NOT NULL, items TEXT NOT NULL, created_at TEXT NOT NULL, request_id TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS inventory(id INTEGER PRIMARY KEY, shop_id INTEGER NOT NULL REFERENCES shops(id), name TEXT NOT NULL,
          aliases TEXT, unit TEXT NOT NULL DEFAULT 'pc', price REAL NOT NULL CHECK(price >= 0), stock REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS reminders(id INTEGER PRIMARY KEY, shop_id INTEGER NOT NULL REFERENCES shops(id), customer_id INTEGER NOT NULL REFERENCES customers(id),
          channel TEXT NOT NULL CHECK(channel IN ('whatsapp','call')), amount REAL NOT NULL, provider_id TEXT, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS app_secret(id INTEGER PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS customers(id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT,
          opening_balance REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS transactions(id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
          type TEXT NOT NULL CHECK(type IN ('CREDIT','PAYMENT')), amount REAL NOT NULL CHECK(amount > 0),
          description TEXT, created_at TEXT NOT NULL, request_id TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS shop_days(id INTEGER PRIMARY KEY, opened_at TEXT NOT NULL, closed_at TEXT,
          open_outstanding REAL NOT NULL, close_outstanding REAL);
        CREATE TABLE IF NOT EXISTS shop_aliases(shop_id INTEGER NOT NULL, heard TEXT NOT NULL, customer_id INTEGER NOT NULL REFERENCES customers(id),
          PRIMARY KEY(shop_id, heard));
        """)
        # columns added after launch; rows from before login stay hidden (shop_id NULL)
        added = [(t, "shop_id", "INTEGER REFERENCES shops(id)") for t in ("customers", "shop_days")]
        added += [("customers", "title", "TEXT"), ("customers", "relation", "TEXT"), ("shops", "email", "TEXT"), ("shops", "auto_remind", "INTEGER NOT NULL DEFAULT 0"), ("transactions", "spoken", "TEXT"), ("shops", "items_seeded", "INTEGER NOT NULL DEFAULT 0"), ("shops", "is_demo", "INTEGER NOT NULL DEFAULT 0")]
        for t, col, typ in added:
            if PG_URL:
                c.execute(f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS {col} {typ}")
            elif col not in [r[1] for r in c.execute(f"PRAGMA table_info({t})")]:
                c.execute(f"ALTER TABLE {t} ADD COLUMN {col} {typ}")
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
        raise HTTPException(401, T("Login karein", "Please log in"))
    return int(sid)


def _phone(p):
    d = "".join(ch for ch in p if ch.isdigit())[-10:]
    if len(d) != 10:
        raise HTTPException(422, T("10 digit mobile number daaliye", "Enter a 10-digit mobile number"))
    return d


class SignupIn(BaseModel):
    shop_name: str = Field(min_length=1, max_length=80)
    owner: str | None = Field(None, max_length=80)
    phone: str = Field(max_length=20)
    pin: str = Field(pattern=r"^\d{4,6}$")
    email: str = Field(max_length=120)
    otp: str = Field(max_length=6)
    demo: bool = False  # fill with sample customers to try the app


class LoginIn(BaseModel):
    phone: str = Field(max_length=20)
    pin: str = Field(max_length=6)


def _shop_out(r):
    return {"id": r["id"], "name": r["name"], "owner": r["owner"], "phone": r["phone"], "auto_remind": bool(r["auto_remind"])}


# ---- email OTP: verify the email once, at signup ----
OTP_TTL, OTP_TRIES, OTP_GAP = 10 * 60, 5, 60
EMAIL_FROM = os.getenv("EMAIL_FROM", "BolKhata <otp@bolkhata.ankitjha1405.tech>")


def _email(e):
    e = e.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", e):
        raise HTTPException(422, T("Sahi email daaliye", "Enter a valid email"))
    return e


def _otp_hash(email, code):
    return hmac.new(SECRET, f"otp.{email}.{code}".encode(), hashlib.sha256).hexdigest()


def _send_email(to, code):
    key = os.getenv("RESEND_API_KEY")
    if not key:
        return False
    req = urllib.request.Request("https://api.resend.com/emails", method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "bolkhata"},
        data=json.dumps({"from": EMAIL_FROM, "to": [to], "subject": f"BolKhata code: {code}",
                         "text": f"Aapka BolKhata verification code: {code}\nYour BolKhata verification code: {code}\n\n10 minute tak valid. Kisi ko na batayein."}).encode())
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except Exception as ex:
        print("email send failed:", getattr(ex, "read", lambda: ex)())
        raise HTTPException(502, T("Email nahi gaya. Thodi der baad try karein.", "Could not send the email. Try again shortly."))
    return True


class OtpIn(BaseModel):
    email: str = Field(max_length=120)


@app.post("/api/auth/otp")
def send_otp(body: OtpIn):
    email = _email(body.email)
    code = f"{secrets.randbelow(10**6):06d}"
    with db() as c:
        if c.execute("SELECT 1 FROM shops WHERE email=?", (email,)).fetchone():
            raise HTTPException(409, T("Is email se khata pehle se hai.", "An account with this email already exists."))
        r = c.execute("SELECT sent_at FROM email_otps WHERE email=?", (email,)).fetchone()
        if r and time.time() - r["sent_at"] < OTP_GAP:
            raise HTTPException(429, T("1 minute baad dobara bhejein.", "Wait a minute before resending."))
        c.execute("DELETE FROM email_otps WHERE email=?", (email,))
        c.execute("INSERT INTO email_otps(email,code_hash,expires,sent_at) VALUES(?,?,?,?)",
                  (email, _otp_hash(email, code), time.time() + OTP_TTL, time.time()))
    if _send_email(email, code):
        return {"sent": True}
    if os.getenv("VERCEL"):  # never leak the code in production
        raise HTTPException(503, T("Email abhi band hai.", "Email is not configured."))
    return {"sent": False, "dev_code": code}  # local/dev without RESEND_API_KEY


def _check_otp(c, email, code):
    r = c.execute("SELECT * FROM email_otps WHERE email=?", (email,)).fetchone()
    bad = T("OTP galat ya purana hai. Naya OTP mangaiye.", "Wrong or expired code. Request a new one.")
    if not r or r["expires"] < time.time() or r["tries"] >= OTP_TRIES:
        raise HTTPException(400, bad)
    if not hmac.compare_digest(_otp_hash(email, code.strip()), r["code_hash"]):
        return r["tries"] + 1
    c.execute("DELETE FROM email_otps WHERE email=?", (email,))
    return 0


@app.post("/api/auth/signup", status_code=201)
def signup(body: SignupIn):
    phone, email = _phone(body.phone), _email(body.email)
    with db() as c:
        if c.execute("SELECT 1 FROM shops WHERE phone=?", (phone,)).fetchone():
            raise HTTPException(409, T("Is number se khata pehle se hai. Login karein.", "An account with this number already exists. Please log in."))
        if c.execute("SELECT 1 FROM shops WHERE email=?", (email,)).fetchone():
            raise HTTPException(409, T("Is email se khata pehle se hai.", "An account with this email already exists."))
        tries = _check_otp(c, email, body.otp)
        if tries:
            c.execute("UPDATE email_otps SET tries=? WHERE email=?", (tries, email))
    if tries:  # raised after the with-block so the try count is committed
        raise HTTPException(400, T("OTP galat hai.", "Wrong code."))
    with db() as c:
        sid = c.execute("INSERT INTO shops(name,owner,phone,pin_hash,created_at,email) VALUES(?,?,?,?,?,?) RETURNING id",
                        (body.shop_name.strip(), (body.owner or "").strip() or None, phone, _hash_pin(body.pin), now(), email)).fetchone()[0]
        if body.demo:
            seed(c, sid)
        shop = c.execute("SELECT * FROM shops WHERE id=?", (sid,)).fetchone()
        return {"token": _token(sid), "shop": _shop_out(shop)}


@app.post("/api/auth/demo")
def demo_login():
    """'Use demo user': one shared sample shop, no signup. Real calls/WhatsApp are blocked for it (see _send_reminder)."""
    with db() as c:
        r = c.execute("SELECT id FROM shops WHERE is_demo=1 ORDER BY id LIMIT 1").fetchone()
        if r:
            sid = r[0]
        else:
            sid = c.execute("INSERT INTO shops(name,owner,phone,pin_hash,created_at,is_demo) VALUES(?,?,?,?,?,1) RETURNING id",
                            ("Sharma Kirana (Demo)", "Demo", "demo", _hash_pin(secrets.token_hex(8)), now())).fetchone()[0]
        if not c.execute("SELECT 1 FROM customers WHERE shop_id=?", (sid,)).fetchone():
            seed(c, sid)  # first use, or visitors deleted everyone: refill
        return {"token": _token(sid), "shop": _shop_out(c.execute("SELECT * FROM shops WHERE id=?", (sid,)).fetchone())}


@app.post("/api/auth/login")
def login(body: LoginIn):
    phone = _phone(body.phone)
    with db() as c:
        r = c.execute("SELECT * FROM shops WHERE phone=?", (phone,)).fetchone()
        if not r:
            raise HTTPException(401, T("Is number se koi khata nahi. Naya khata banaiye.", "No account with this number. Create a new one."))
        if r["locked_until"] > time.time():
            raise HTTPException(429, (lambda m: T(f"Bahut galat PIN. {m} minute baad try karein.", f"Too many wrong PINs. Try again in {m} minutes."))(int((r['locked_until'] - time.time()) // 60) + 1))
        good = _check_pin(body.pin, r["pin_hash"])
        fails = 0 if good else r["failed"] + 1
        c.execute("UPDATE shops SET failed=?, locked_until=? WHERE id=?",
                  (0 if fails >= MAX_FAILS else fails, time.time() + LOCK_SEC if fails >= MAX_FAILS else 0, r["id"]))
    if not good:  # raised after the with-block so the fail count is committed, not rolled back
        raise HTTPException(401, T("PIN galat hai.", "Wrong PIN."))
    return {"token": _token(r["id"]), "shop": _shop_out(r)}


@app.get("/api/auth/me")
def me(sid: int = Depends(auth)):
    with db() as c:
        r = c.execute("SELECT * FROM shops WHERE id=?", (sid,)).fetchone()
        if not r:
            raise HTTPException(401, T("Login karein", "Please log in"))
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
        cash = c.execute("SELECT COALESCE(SUM(total),0) FROM sales WHERE shop_id=? AND mode='cash' AND created_at>=?", (sid, today)).fetchone()[0]
        return {"today_credit": s("CREDIT"), "today_payments": s("PAYMENT"), "today_cash_sales": cash,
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


# ---- Saaman: the shop's price list. A spoken list of items becomes a bill with the total worked out. ----
STARTER = [  # common kirana items; rough prices the shop edits (not looked up anywhere)
    ("Aata", "kg", 45, "atta, gehun ka aata"), ("Chawal", "kg", 60, "chaawal, rice"), ("Cheeni", "kg", 45, "chini, shakkar, sugar"),
    ("Toor Daal", "kg", 160, "arhar daal, toor dal"), ("Moong Daal", "kg", 130, "moong dal"), ("Chana Daal", "kg", 100, "chana dal"),
    ("Sarson Tel", "litre", 170, "sarso ka tel, mustard oil"), ("Refined Tel", "litre", 140, "refined, refined oil"),
    ("Namak", "packet", 28, "salt"), ("Haldi", "packet", 20, "turmeric"), ("Mirch Powder", "packet", 25, "laal mirch"),
    ("Chai Patti", "packet", 60, "chai, tea"), ("Maggi", "pc", 14, "maggie, noodles"), ("Parle-G", "pc", 10, "parle g, parle"),
    ("Bread", "pc", 45, "double roti"), ("Anda", "pc", 7, "ande, egg, eggs"), ("Doodh", "packet", 33, "milk, doodh packet"),
    ("Surf Excel", "pc", 10, "surf"), ("Rin", "pc", 12, "rin sabun"), ("Lifebuoy", "pc", 35, "lifebuoy sabun, sabun, soap"),
    ("Colgate", "pc", 55, "toothpaste, manjan"), ("Aloo", "kg", 30, "aalu, potato"), ("Pyaaz", "kg", 40, "pyaj, onion, kanda"),
    ("Tamatar", "kg", 40, "tomato"), ("Besan", "kg", 90, "gram flour"), ("Poha", "kg", 60, "chivda"), ("Suji", "kg", 50, "rava, sooji"),
    ("Ghee", "litre", 600, "desi ghee"), ("Kaju", "kg", 1000, "cashew"), ("Matchbox", "pc", 2, "machis, maachis"), ("Agarbatti", "packet", 20, "agarbatti"),
    ("Biscuit", "pc", 10, "biskut"), ("Chips", "pc", 20, "lays, kurkure"), ("Cold Drink", "pc", 40, "coke, pepsi, thums up"),
]


def _inv(c, sid):
    rows = [dict(r) for r in c.execute("SELECT * FROM inventory WHERE shop_id=? ORDER BY name", (sid,))]
    if rows or c.execute("SELECT items_seeded FROM shops WHERE id=?", (sid,)).fetchone()[0]:
        return rows
    c.executemany("INSERT INTO inventory(shop_id,name,unit,price,aliases,created_at) VALUES(?,?,?,?,?,?)", [(sid, n, u, p, a, now()) for n, u, p, a in STARTER])
    c.execute("UPDATE shops SET items_seeded=1 WHERE id=?", (sid,))  # seed once; a list the shop emptied stays empty
    return _inv(c, sid)


def _bill(c, sid, d):
    """'Ramu ne 2 kilo aata aur 3 maggi liya' -> d gets bill lines, items text and (unless a rupee amount was also said) the total."""
    if d["intent"] not in ("CREDIT", "PAYMENT") and not P._has(d["normalized"], P._words(["liya", "li", "le li", "le gaya", "le gaye", "le gayi", "took", "bought", "diya", "diye", "de do", "kharida", "kharidi", "kharide", "purchased"])) \
            and not re.search(r"(?<!ke )(?<!mere )(?<!tere )\bliye\b", d["normalized"]):  # "6 ande liye" buys; "mere liye" doesn't
        return  # only purchases ("dukaan kholo", chit-chat about chai are not bills)
    inv = _inv(c, sid)
    found, rest = P.find_items(d["normalized"], inv) if inv else ([], [])
    unpriced = _unpriced(d, inv, bool(found))
    if unpriced and P.parse_amount(" ".join(rest)) is None:
        d["unpriced"] = unpriced  # ask its price, add it to Saaman, then price the whole bill
    if not found:
        return
    words = {w for i in inv for n in [i["name"], *(i["aliases"] or "").split(",")] for w in P.normalize(n).split()}
    if d["name"] and (d["name"] in words or P.normalize(d["name"]) in words):
        d["name"] = P.parse_name(" ".join(rest))  # the "name" was an item word ("arhar"): pick the name from what's left
    _priced(d, inv, found, P.parse_amount(" ".join(rest)))  # a rupee amount said besides the quantities wins over the price list


def _unpriced(d, inv, priced_some):
    """Parts of a purchase that name something not on the price list: 'aur 1 kilo kaju' -> [{name: Kaju, qty: 1, unit: kg}]."""
    out = []
    for part in P.split_entries(d["normalized"]):
        t = P.normalize(part)
        if inv and P.find_items(t, inv)[0]:
            continue
        ws = t.split()
        unit = next((u for w, u in [("kilo", "kg"), ("kg", "kg"), ("kilogram", "kg"), ("litre", "litre"), ("liter", "litre"), ("ltr", "litre"),
                                     ("packet", "packet"), ("dozen", "dozen"), ("darjan", "dozen")] if w in ws), None)
        runs = P._runs(t)
        goods = d["intent"] == "CREDIT" and re.search(r"\b(liya|liye|li|le gaya|le gaye|le gayi|di|diya|diye|de diya|took|bought|kharida|kharidi|kharide|purchased)\b", t)
        if not (priced_some or unit or runs or goods):
            continue  # nothing says this is goods ("Ramu ka udhar likh lo")
        what = P.items(t, d["name"])
        words = [w for w in (what or "").split() if w.isalpha() and P._num(w) is None and w not in P._UNITS and w not in P._words(["bhi", "add", "karo", "kar", "le", "gaya", "liya", "liye", "li", "di", "diya", "diye", "gayi", "gaye", "took", "bought", "kharida", "kharidi", "kharide", "purchased"])]
        if words:
            orig = {P.normalize(w): w for w in re.findall(r"[A-Za-z]+", d.get("heard") or "")}  # keep the Roman spelling as said ("notebook", not "notebuk")
            out.append({"name": " ".join(orig.get(w, w) for w in words).title(), "qty": runs[0][0] if runs else 1, "unit": unit or "pc"})
    return out


def _priced(d, inv, found, said):
    """found: [{id, qty}] from the price list -> bill lines, total, items text; amount = said or total."""
    by = {i["id"]: i for i in inv}
    lines = [{"name": by[f["id"]]["name"], "qty": f["qty"], "unit": by[f["id"]]["unit"], "price": by[f["id"]]["price"],
              "total": round(f["qty"] * by[f["id"]]["price"], 2)} for f in found]
    total = round(sum(l["total"] for l in lines), 2)
    q = lambda l: f"{l['qty']:g} {l['unit']} " if l["unit"] in ("kg", "litre") or l["qty"] != 1 else ""
    d.update(bill=lines, bill_total=total, amount=said or total, intent=d["intent"] if d["intent"] in ("CREDIT", "PAYMENT") else "CREDIT",
             items=", ".join(f"{q(l)}{l['name']} ₹{_fmt(l['total'])}" for l in lines)[:200])


class YesNoIn(BaseModel):
    text: str = Field(max_length=500)
    old: str | None = Field(None, max_length=80)  # customer on the open card: a reply naming someone else switches to them


class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    unit: str = Field("pc", max_length=12)
    price: float = Field(ge=0, le=1_000_000)
    aliases: str | None = Field(None, max_length=200)


@app.get("/api/inventory")
def list_items(sid: int = Depends(auth)):
    with db() as c:
        return _inv(c, sid)


@app.post("/api/inventory", status_code=201)
def add_item(body: ItemIn, sid: int = Depends(auth)):
    with db() as c:
        iid = c.execute("INSERT INTO inventory(shop_id,name,aliases,unit,price,created_at) VALUES(?,?,?,?,?,?) RETURNING id",
                        (sid, body.name.strip().title(), body.aliases, body.unit, body.price, now())).fetchone()[0]
        return dict(c.execute("SELECT * FROM inventory WHERE id=?", (iid,)).fetchone())


@app.post("/api/inventory/say")
def say_items(body: YesNoIn, sid: int = Depends(auth)):
    """Spoken price list: 'badam 900 rupaye kilo, dettol 50, 1 kilo kaju 1000' -> add new items / update prices of existing ones."""
    with db() as c:
        return _say_items(c, sid, body.text)


ITEM_ADD = P._words(["saman list", "saaman list", "saman mein", "saaman mein", "saman me", "list mein jodo", "list mein add", "list me add", "daam", "rate",
                     "price", "add item", "naya saman", "naya saaman", "inventory", "item list"])


def _say_items(c, sid, text):
    done = []
    inv = _inv(c, sid)
    have = {P.normalize(i["name"]): i for i in inv} | {P.normalize(a): i for i in inv for a in (i["aliases"] or "").split(",") if a.strip()}
    if (got := _llm_prices(text)):  # Claude keeps only the product name ("Medical Box"), not the filler around it
        for x in got:
            name, per, unit = str(x["name"]).strip().title()[:60], round(float(x["price"]), 2), x.get("unit") or "pc"
            if (it := have.get(P.normalize(name))):
                c.execute("UPDATE inventory SET price=?, unit=? WHERE id=? AND shop_id=?", (per, unit, it["id"], sid))
                done.append({"name": it["name"], "price": per, "unit": unit, "updated": True})
            else:
                c.execute("INSERT INTO inventory(shop_id,name,unit,price,created_at) VALUES(?,?,?,?,?)", (sid, name, unit, per, now()))
                done.append({"name": name, "price": per, "unit": unit, "updated": False})
        text = ""  # done; skip the word rules below
    for raw in P.split_entries(text):
        part = P.normalize(raw)
        ws, runs = part.split(), P._runs(part)
        if not runs:
            continue
        unit = next((u for w, u in [("kilo", "kg"), ("kg", "kg"), ("litre", "litre"), ("liter", "litre"), ("ltr", "litre"), ("packet", "packet"),
                                     ("dozen", "dozen"), ("darjan", "dozen")] if w in ws), None)
        qty, price = (runs[0][0], runs[-1][0]) if len(runs) > 1 else (1, runs[0][0])  # "2 kilo chawal 120" = 60 per kg
        used = {i for r in runs for i in range(r[1], r[2])}
        skip = set(P._words(["rupaye", "rupay", "rs", "ka", "ki", "ke", "per", "daam", "price", "rate", "hai", "kar", "do", "karo", "add", "jodo", "naya", "item",
                             "saman", "saaman", "list", "mein", "me", "inventory", "dal", "daalo", "likho", "set", "rakho", "badlo", "change", "maine", "mainne",
                             "kiya", "karke", "karake", "usko", "usake", "uske", "iska", "iske", "isko", "ek", "eka", "bechna", "bechana", "bechenge", "rakhna", "wala", "wali",
                             "hum", "ham", "mera", "meri", "jiska", "jo", "yeh", "ye", "woh", "wo", "jodna", "joda", "jod"])) | P._UNITS | P._STOP
        name = " ".join(w for i, w in enumerate(ws) if i not in used and w not in skip and w.isalpha())
        if not name or price <= 0:
            continue
        orig = {P.normalize(w): w for w in re.findall(r"[A-Za-z]+", text)}
        name = " ".join(orig.get(w, w) for w in name.split()).title()
        per = round(price / qty, 2) if qty else price
        if (it := have.get(P.normalize(name))):
            c.execute("UPDATE inventory SET price=?, unit=? WHERE id=? AND shop_id=?", (per, unit or it["unit"], it["id"], sid))
            done.append({"name": it["name"], "price": per, "unit": unit or it["unit"], "updated": True})
        else:
            c.execute("INSERT INTO inventory(shop_id,name,unit,price,created_at) VALUES(?,?,?,?,?)", (sid, name, unit or "pc", per, now()))
            done.append({"name": name, "price": per, "unit": unit or "pc", "updated": False})
    say = ", ".join(f"{x['name']} ₹{_fmt(x['price'])}{'' if x['unit'] == 'pc' else '/' + x['unit']}" for x in done)
    return {"items": done, "say": T(f"Jod diya: {say}.", f"Added: {say}.") if done else T("Samajh nahi aaya. Aise boliye: badam 900 rupaye kilo.", "I didn't get that. Say it like: almonds 900 rupees a kilo.")}


@app.post("/api/inventory/{iid}")
def edit_item(iid: int, body: ItemIn, sid: int = Depends(auth)):
    with db() as c:
        if not c.execute("UPDATE inventory SET name=?, aliases=?, unit=?, price=? WHERE id=? AND shop_id=? RETURNING id",
                         (body.name.strip().title(), body.aliases, body.unit, body.price, iid, sid)).fetchone():
            raise HTTPException(404, T("Saaman nahi mila", "Item not found"))
        return dict(c.execute("SELECT * FROM inventory WHERE id=?", (iid,)).fetchone())


@app.post("/api/inventory/{iid}/delete")
def delete_item(iid: int, sid: int = Depends(auth)):
    with db() as c:
        c.execute("DELETE FROM inventory WHERE id=? AND shop_id=?", (iid, sid))
        return {"ok": True}


class CustomerEdit(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    title: str | None = Field(None, max_length=30)  # how the shop addresses them: ji, bhaiya, aunty
    phone: str | None = Field(None, max_length=20)
    relation: str | None = Field(None, max_length=40)  # padosi, rishtedaar, regular...


@app.post("/api/customers/{cid}")
def edit_customer(cid: int, body: CustomerEdit, sid: int = Depends(auth)):
    clean = lambda v: (v or "").strip() or None
    with db() as c:
        if not customers(c, sid, cid):
            raise HTTPException(404, T("Grahak nahi mila", "Customer not found"))
        c.execute("UPDATE customers SET name=?, title=?, phone=?, relation=? WHERE id=? AND shop_id=?",
                  (body.name.strip().title(), clean(body.title), clean(body.phone), clean(body.relation), cid, sid))
        return customers(c, sid, cid)[0]


@app.get("/api/customers/{cid}")
def get_customer(cid: int, sid: int = Depends(auth)):
    with db() as c:
        cs = customers(c, sid, cid)
        if not cs:
            raise HTTPException(404, T("Grahak nahi mila", "Customer not found"))
        return cs[0] | {"transactions": tx_rows(c, sid, "AND t.customer_id=?", (cid,), 500),
                        "reminders": [dict(r) for r in c.execute("SELECT channel, amount, created_at FROM reminders WHERE customer_id=? ORDER BY id DESC LIMIT 20", (cid,))]}


def _split(d):
    """'1500 ka saman, 500 cash baaki udhaar': the udhaar part goes through the normal confirm flow; save() records the cash part as a sale."""
    if (sp := P.split_pay(d["normalized"])):
        cash, credit, total = sp
        d.update(intent="CREDIT", amount=credit, cash_part=cash,
                 items=T(f"{_fmt(total)} ka bill: {_fmt(cash)} cash, {_fmt(credit)} udhaar", f"{_fmt(total)} bill: {_fmt(cash)} cash, {_fmt(credit)} credit"))


class PreviewIn(BaseModel):
    text: str = Field(max_length=500)
    customer_id: int | None = None  # set when the user already picked from a list
    alternatives: list[str] = Field(default_factory=list, max_length=5)  # other speech-to-text guesses, best first
    last_customer_id: int | None = None  # who we were just talking about, for "uske / usko"
    customer_name: str | None = Field(None, max_length=80)  # "Ramu nahi, Ankit ke account mein": same sentence, this customer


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
    return T(f"Namaste {cust['name']} ji 🙏\nAapka hamari dukaan par ₹{_fmt(cust['balance'])} ka udhaar baaki hai. "
             f"Jab suvidha ho, chuka dijiye. Dhanyavaad!\n— BolKhata se bheja gaya",
             f"Hello {cust['name']} 🙏\nYou have ₹{_fmt(cust['balance'])} due at our shop. "
             f"Please pay when convenient. Thank you!\n— Sent via BolKhata")


def _receipt_text(cust, typ, amount, note):
    what = T("udhaar likha gaya", "added on credit") if typ == "CREDIT" else T("payment mila", "payment received")
    return (f"{T('Namaste', 'Hello')} {cust['name']}{T(' ji', '')} 🙏\n₹{_fmt(amount)} {what}{f' ({note})' if note else ''}.\n"
            f"{T('Ab kul baaki', 'Total due now')}: ₹{_fmt(cust['balance'])}.\n— BolKhata")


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
    return None if paid else T(f"{cust['name']} ne 30 din se koi payment nahi diya, aur baaki {_fmt(new_balance)} ho jayega.", f"{cust['name']} hasn't paid in 30 days, and the due will become {_fmt(new_balance)}.")


def _today(c, sid, cs):
    ist = timezone(timedelta(hours=5, minutes=30))
    start = datetime.now(ist).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat(timespec="seconds")
    s = lambda typ: c.execute(f"SELECT COALESCE(SUM(amount),0), COUNT(*) FROM transactions WHERE type=? AND created_at>=? AND {MINE}", (typ, start, sid)).fetchone()
    (cr, ncr), (pa, npa) = s("CREDIT"), s("PAYMENT")
    top = max(cs, key=lambda x: x["balance"], default=None)
    say = T(f"Aaj {ncr} entry mein {_fmt(cr)} rupaye udhaar gaya, aur {npa} payment mein {_fmt(pa)} rupaye aaye.", f"Today {_fmt(cr)} rupees went on credit in {ncr} entries, and {_fmt(pa)} rupees came in from {npa} payments.")
    if top and top["balance"] > 0:
        say += T(f" Sabse zyada baaki {top['name']} par hai, {_fmt(top['balance'])} rupaye.", f" {top['name']} owes the most, {_fmt(top['balance'])} rupees.")
    return say


_LLM_TOOL = {"name": "entry", "description": "The ledger entry the shopkeeper meant.", "input_schema": {"type": "object", "properties": {
    "intent": {"type": "string", "enum": ["CREDIT", "PAYMENT", "QUERY_CUSTOMER", "REMIND", "UNKNOWN"],
               "description": "CREDIT = customer took goods/money on udhaar (owes more). PAYMENT = customer paid back. QUERY_CUSTOMER = asking a customer's balance. REMIND = remind a customer."},
    "name": {"type": ["string", "null"], "description": "Customer name in Roman letters; use the exact spelling from the known list when it is the same person."},
    "amount": {"type": ["number", "null"], "description": "Rupees as a number (ek hazaar = 1000, dedh sau = 150). Null if only items were said."},
    "items": {"type": "array", "description": "Every product taken. Use the exact price-list name when it is that product; otherwise the product's own name in Roman letters (e.g. Light, Dettol). Empty only if no product was named.",
              "items": {"type": "object", "properties": {"item": {"type": "string"}, "qty": {"type": "number", "description": "In the item's unit (aadha kilo = 0.5, 250 gram = 0.25)."}}, "required": ["item", "qty"]}}},
    "required": ["intent", "name", "amount"]}}


def _mixed(d) -> bool:
    """Udhaar words and payment words in one sentence ('saamaan bhej diya'): the rules can't tell which."""
    return d["intent"] in ("CREDIT", "PAYMENT") and P._has(d["normalized"], P.CREDIT_WORDS) and P._has(d["normalized"], P.PAYMENT_WORDS)


def _openrouter(system: str, text: str, tool: dict) -> dict:
    """One forced tool call to Claude via OpenRouter -> the tool's arguments. Raises on any failure (callers fall back to rules)."""
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}", "Content-Type": "application/json"},
                                 data=json.dumps({"model": os.getenv("BOLKHATA_LLM_MODEL", "anthropic/claude-haiku-5.5"), "max_tokens": 400,
                                                  "messages": [{"role": "system", "content": system}, {"role": "user", "content": text[:500]}],
                                                  "tools": [{"type": "function", "function": {"name": tool["name"], "description": tool["description"], "parameters": tool["input_schema"]}}],
                                                  "tool_choice": {"type": "function", "function": {"name": tool["name"]}}}).encode())
    with urllib.request.urlopen(req, timeout=6) as r:
        return json.loads(json.load(r)["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"])


_PRICE_TOOL = {"name": "price_list", "description": "Products and prices the shopkeeper said.", "input_schema": {"type": "object", "properties": {
    "items": {"type": "array", "items": {"type": "object", "properties": {
        "name": {"type": "string", "description": "Just the product name, properly spelled in Roman letters, Title Case (e.g. Medical Box, Dettol, Badam). No filler words."},
        "price": {"type": "number", "description": "Rupees for one unit."},
        "unit": {"type": "string", "enum": ["pc", "kg", "litre", "packet", "dozen"]}}, "required": ["name", "price", "unit"]}}},
    "required": ["items"]}}


def _llm_prices(text: str) -> list[dict] | None:
    """'Mainne kiya medikal boks usake karake 100 rupaye' -> [{name: Medical Box, price: 100, unit: pc}]. None without a key or on error."""
    if not os.getenv("OPENROUTER_API_KEY"):
        return None
    try:
        g = _openrouter("An Indian kirana shopkeeper is adding products to the shop's price list by voice (Hindi, Hinglish or English, "
                        "speech-to-text may be messy or in Devanagari). Extract each product with its price per unit. Ignore filler words.", text, _PRICE_TOOL)
        return [x for x in g.get("items", []) if isinstance(x, dict) and str(x.get("name", "")).strip() and float(x.get("price") or 0) > 0]
    except Exception:
        return None


def _llm(text: str, names: list[str], recent: str | None = None, inv: list[dict] | None = None) -> dict | None:
    """LLM fallback (Claude via OpenRouter) for sentences the rules can't read. None when no OPENROUTER_API_KEY or on any error (rules' answer stands)."""
    key = os.getenv("OPENROUTER_API_KEY")
    if not key or not text.strip():
        return None
    price_list = ", ".join(f"{i['name']}/{i['unit']}" for i in (inv or [])[:300])
    system = ("You read one spoken sentence from an Indian kirana shopkeeper (Hindi, Hinglish or English; Hindi may be in Devanagari, "
              "English words may be written in Devanagari) and extract the udhaar ledger entry. Speech-to-text may mishear names. "
              "Owes / will pay later / hasn't paid / baad mein dega / paise lene hain / udhaar likh lo = CREDIT (amount null if not said). "
              "Paid / de diye / jama / udhaar hata do = PAYMENT. Asking or stating what is due (kitna baaki, ka udhar, 500 baaki hai) = QUERY_CUSTOMER. "
              "REMIND only when asked to send a reminder, message or call. "
              f"Known customers: {', '.join(names[:200]) or 'none'}. "
              f"Price list (name/unit): {price_list or 'none'}. "
              "Items: use a price-list name only for that same product; anything else (a different brand or product) keeps its own name. "
              "If no customer name was said, name is null (never 'unknown')." + (f" The shopkeeper was just talking about {recent}; 'usko/uska/he' means them." if recent else ""))
    try:
        g = _openrouter(system, text, _LLM_TOOL)
        if g.get("intent") not in _LLM_TOOL["input_schema"]["properties"]["intent"]["enum"]:
            return None
        name = str(g.get("name") or "").strip().lower()
        name = None if not name or re.search(r"[<>]|^(unknown|null|none|n/?a|customer)$", name) else name
        return {"intent": g["intent"], "name": name, "amount": float(g["amount"]) if g.get("amount") else None,
                "items": [x for x in g.get("items") or [] if isinstance(x, dict) and x.get("item") and (x.get("qty") or 0) > 0]}
    except Exception:
        return None


@app.post("/api/transactions/preview")
def preview(body: PreviewIn, sid: int = Depends(auth)):
    """Reply in the language the shopkeeper just spoke (English or Hindi/Hinglish); undecided ('500', 'ok') keeps the app language."""
    if (l := P.spoken_lang(body.text)):
        LANG.set(l)
    return _preview(body, sid) | {"lang": LANG.get()}


def _preview(body: PreviewIn, sid: int):
    """Parse speech, validate, and return what WOULD be saved. Never writes."""
    with db() as c:
        cs = customers(c, sid)
        text = P.best_guess([body.text, *[a[:500] for a in body.alternatives]], cs)
        rest, desc = P.describe(text) if not body.customer_id else (text, None)
        if P._has(P.normalize(text), ITEM_ADD) and not body.customer_id:  # "saaman mein badam 900 rupaye kilo jodo" / "maggi ka daam 15 kar do"
            r = _say_items(c, sid, text)
            if r["items"]:
                return {"status": "answer", "intent": "ITEMS", "name": None, "amount": None, "heard": text, "say": r["say"]}
        d = P.detect(rest) | {"heard": text}
        if body.customer_name:
            d["name"], d["pronoun"] = P.normalize(body.customer_name), False
        if not body.customer_id:
            _split(d)
        if "cash_part" not in d:
            _bill(c, sid, d)
        if not body.customer_id and not desc and "cash_part" not in d and (d["intent"] == "UNKNOWN" or _mixed(d) or (d["intent"] in ("CREDIT", "PAYMENT") and
                (d["amount"] is None or (not d["name"] and not body.last_customer_id)))) and (g := _llm(text, [x["name"] for x in cs], next((x["name"] for x in cs if x["id"] == body.last_customer_id), None), _inv(c, sid))):
            inv = _inv(c, sid)
            key = {P.normalize(i["name"]): i["id"] for i in inv}
            its = g.pop("items", [])
            found = [{"id": key[P.normalize(x["item"])], "qty": round(float(x["qty"]), 3)} for x in its if P.normalize(x["item"]) in key]
            if its:
                d.pop("unpriced", None)  # Claude's item list replaces the rules' guess
            if (new := [{"name": str(x["item"]).title()[:60], "qty": float(x["qty"]), "unit": "pc"} for x in its if P.normalize(x["item"]) not in key]) and d["amount"] is None:
                d["unpriced"] = new
            if d["intent"] != "UNKNOWN" and not _mixed(d):  # rules knew the kind of entry, only a name/amount was missing: Claude fills gaps, doesn't overrule
                g = {"intent": d["intent"], "name": d["name"] or g["name"], "amount": d["amount"] if d["amount"] is not None else g["amount"]}
            d |= g | {"normalized": P.normalize(f"{g['name'] or ''} {g['amount'] or ''}"), "llm": True}  # rules got stuck: Claude read it; confirm step still guards
            if found and "bill" not in d:
                _priced(d, inv, found, d["amount"])
        if desc:  # "jiska 500 baaki hai" / "kal jo aaye the": find who from the ledger
            found = _described(c, sid, desc, cs)
            if not found:
                return d | {"status": "unknown_customer", "say": T("Aisa koi grahak nahi mila. Naam bataiye.", "No such customer found. Tell me the name.")}
            if len(found) > 1:
                names = ", ".join(m["name"] for m in found[:4])
                return d | {"status": "ambiguous", "matches": found[:4], "say": T(f"Kaun se? {names}. Naam boliye ya chuniye.", f"Which one? {names}. Say the name or pick one.")}
            body.customer_id = found[0]["id"]
        if not body.customer_id and "cash_part" not in d and (multi := _multi(c, sid, text, cs, d)):
            return multi
        if not body.customer_id and not d["name"] and body.last_customer_id and (d["pronoun"] or d["intent"] in ("CREDIT", "PAYMENT", "REMIND", "QUERY_ITEMS")):
            body.customer_id = body.last_customer_id  # no name said: "aur 200 udhaar" / "uska kitna baaki" = the customer we were just talking about
            if d["intent"] == "QUERY_TOTAL":
                d["intent"] = "QUERY_CUSTOMER"
        if body.customer_id:
            matches = [x for x in cs if x["id"] == body.customer_id]
            d["name"] = d["name"] or (matches[0]["name"] if matches else None)
        else:
            matches = _match(c, sid, d["name"], cs)
        if d["intent"] in ("OPEN_SHOP", "CLOSE_SHOP"):
            return d | {"status": "shop", "action": "open" if d["intent"] == "OPEN_SHOP" else "close", "say": ""}
        if d["intent"] == "QUERY_TODAY":
            return d | {"status": "answer", "say": _today(c, sid, cs)}
        if d["intent"] == "REMIND" and P._has(d["normalized"], P.ALL_WORDS):
            due = [x for x in cs if x["balance"] > 0]
            ch = "call" if P._has(d["normalized"], P.CALL_WORDS) else "whatsapp"
            return d | {"status": "remind_all", "channel": ch, "say": T(f"{len(due)} grahakon par {_fmt(_outstanding(cs))} rupaye baaki hain. Sabko {'call karke' if ch == 'call' else 'WhatsApp par'} yaad dila doon?",
                                                                     f"{len(due)} customers owe {_fmt(_outstanding(cs))} rupees. Remind them all {'by call' if ch == 'call' else 'on WhatsApp'}?")}
        if d["intent"] in ("REMIND", "QUERY_ITEMS"):
            if not matches:
                return d | {"status": "unknown_customer", "say": T(f"{d['name'] or 'Is'} naam ka koi grahak nahi mila.", f"No customer named {d['name'] or 'that'} found.")}
            m = matches[0]
            if d["intent"] == "REMIND":
                if m["balance"] <= 0:
                    return d | {"status": "answer", "customer": m, "say": T(f"{m['name']} ka koi udhaar baaki nahi hai.", f"{m['name']} has nothing due.")}
                ch = "call" if P._has(d["normalized"], P.CALL_WORDS) else "whatsapp"
                how = T("call karke", "by phone call") if ch == "call" else T("WhatsApp par", "on WhatsApp")
                return d | {"status": "remind", "customer": m, "channel": ch, "link": _wa(m, _remind_text(m)),
                            "say": T(f"{m['name']} ka {_fmt(m['balance'])} baaki hai. {how} yaad dila doon?", f"{m['name']} owes {_fmt(m['balance'])}. Remind them {how}?")}
            since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
            got = [r["description"] for r in tx_rows(c, sid, "AND t.customer_id=? AND t.type='CREDIT' AND t.created_at>=?", (m["id"], since), 10) if r["description"]]
            return d | {"status": "answer", "customer": m,
                        "say": T(f"Is mahine {m['name']} ne liya: {', '.join(got[:5])}.", f"This month {m['name']} took: {', '.join(got[:5])}.") if got else T(f"Is mahine {m['name']} ki koi udhaar entry nahi hai.", f"{m['name']} has no credit entries this month.")}
        if d["intent"] == "QUERY_TOTAL":
            tot = sum(max(x["balance"], 0) for x in cs)
            return d | {"status": "answer", "say": T(f"Kul baaki udhaar {_fmt(tot)} rupaye hai, {sum(x['balance'] > 0 for x in cs)} grahakon par.", f"Total due is {_fmt(tot)} rupees, across {sum(x['balance'] > 0 for x in cs)} customers.")}
        if d["intent"] == "QUERY_CUSTOMER":
            if not matches:
                return d | {"status": "unknown_customer", "say": T(f"{d['name']} naam ka koi grahak nahi mila.", f"No customer named {d['name']} found.")}
            m = matches[0]
            return d | {"status": "answer", "customer": m, "say": T(f"{m['name']} ka baaki udhaar {_fmt(m['balance'])} rupaye hai.", f"{m['name']} owes {_fmt(m['balance'])} rupees.")}
        who = matches[0]["name"] if matches else (d["name"] or "").title()
        if d["intent"] == "UNKNOWN":
            if d["amount"] is not None or matches:  # we got part of it: ask only for what is missing
                what = T(f"{who} ke {_fmt(d['amount'])} rupaye", f"{who}, {_fmt(d['amount'])} rupees") if d["name"] and d["amount"] is not None else (who if d["name"] else T(f"{_fmt(d['amount'])} rupaye", f"{_fmt(d['amount'])} rupees"))
                return d | {"status": "missing_intent", "say": T(f"{what}: udhaar likhna hai ya payment mila hai?", f"{what}: is this credit given or a payment received?")}
            if len(d["normalized"].split()) >= 4:  # a real request, just not something BolKhata does
                return d | {"status": "unclear", "say": T("Yeh main nahi kar sakti. Main udhaar, payment, hisaab aur yaad dilane mein madad karti hoon. Kya entry karni hai?", "I can't do that. I help with credit, payments, accounts and reminders. What entry do you want to make?")}
            return d | {"status": "unclear", "say": T("Hmm, samjhi nahi. Udhaar likhna hai, payment lena hai, ya hisaab dekhna hai?", "Sorry, I didn't get that. Add credit, take a payment, or check accounts?")}
        if not d["name"] and not body.customer_id:
            ask = T("Kiske account mein?", "Which customer's account?") if d["intent"] == "CREDIT" else T("Kisne diye?", "Who paid?")
            if d["pronoun"]:
                ask += T(" Naam bataiye.", " Tell me the name.")
            return d | {"status": "missing_customer", "say": ask}
        if d.get("unpriced"):
            u = d["unpriced"][0]
            per = {"kg": T("ek kilo", "one kg"), "litre": T("ek litre", "one litre"), "packet": T("ek packet", "one packet"), "dozen": T("ek darjan", "one dozen")}.get(u["unit"], T("ek", "one"))
            return d | {"status": "missing_price", "matches": matches, "say": T(f"{u['name']} list mein nahi hai. {per} ka daam kitna hai?", f"{u['name']} isn't on the list. What's the price for {per}?")}
        if d["amount"] is None:
            ask = T(f"{who} ko kitne ka udhaar?", f"How much credit for {who}?") if d["intent"] == "CREDIT" else T(f"{who} ne kitne diye?", f"How much did {who} pay?")
            return d | {"status": "missing_amount", "matches": matches, "say": ask}
        if not (0 < d["amount"] <= 1_000_000):
            return d | {"status": "invalid_amount", "say": T("Yeh rakam sahi nahi lagti. Dobara boliye.", "That amount doesn't look right. Please say it again.")}
        if not matches:
            return d | {"status": "new_customer", "say": T(f"{d['name'].title()} naya grahak hai. Naya khata banakar entry karoon?", f"{d['name'].title()} is a new customer. Create an account and add the entry?")}
        exact = [m for m in matches if m.get("score", 1) >= 0.95]
        if len(matches) > 1 and len(exact) != 1:
            names = ", ".join(m["name"] for m in matches[:4])
            return d | {"status": "ambiguous", "matches": matches[:4], "say": T(f"Kaunse grahak? {names}. Naam boliye ya chuniye.", f"Which customer? {names}. Say the name or pick one.")}
        m = exact[0] if exact else matches[0]
        delta = d["amount"] if d["intent"] == "CREDIT" else -d["amount"]
        since = (datetime.now(timezone.utc) - timedelta(minutes=DUP_WINDOW_MIN)).isoformat(timespec="seconds")
        dup = c.execute("SELECT id FROM transactions WHERE customer_id=? AND type=? AND amount=? AND created_at>=?",
                        (m["id"], d["intent"], d["amount"], since)).fetchone()
        a = _fmt(d["amount"])
        say = (T(f"{m['name']} ke khate mein {a} rupaye jod doon?", f"Add {a} rupees credit to {m['name']}'s account?") if d["intent"] == "CREDIT"
               else T(f"{m['name']} se {a} rupaye jama kar loon?", f"Record {a} rupees received from {m['name']}?"))
        if d.get("cash_part"):
            say = T(f"{_fmt(d['cash_part'])} cash mila. Baaki {a} rupaye {m['name']} ke khate mein jod doon?", f"{_fmt(d['cash_part'])} received in cash. Add the remaining {a} rupees to {m['name']}'s account?")
        if dup:
            say = T(f"Dhyaan dein, yahi entry abhi kuch der pehle bhi hui thi. {say}", f"Careful, the same entry was made a few minutes ago. {say}")
        risk = _risk(c, m, m["balance"] + delta) if d["intent"] == "CREDIT" else None
        if risk:
            say = T(f"Savdhaan: {risk} {say}", f"Warning: {risk} {say}")
        return d | {"status": "confirm", "customer": m, "new_balance": m["balance"] + delta, "duplicate": bool(dup), "risk": risk, "say": say}


def _multi(c, sid, text, cs, whole):
    """'Ramesh ko 200, Suresh ne 500 diye aur Sunita ko dedh sau' -> several entries, only if EVERY part is a known customer + amount."""
    inv, groups = _inv(c, sid), []
    for p in P.split_entries(text):  # a part with no person of its own ("3 biscuit liye") belongs to the person before it
        n = P.detect(p)["name"]
        if groups and (not n or n in P._UNITS or P.find_items(n, inv)[0]):
            groups[-1] += f" aur {p}"
        else:
            groups.append(p)
    parts = groups
    if len(parts) < 2:
        return None
    entries = []
    if P._has(whole["normalized"], P.GROUP_WORDS) and whole["amount"] is not None:  # "Rohit, Sonu aur Pinky teeno ko 100": 100 each
        names = [n for n in (P.detect(p)["name"] for p in parts) if n]
        parts = [f"{n} ko {_fmt(whole['amount'])} {'udhaar' if whole['intent'] != 'PAYMENT' else 'diye'}" if whole["intent"] != "PAYMENT" else f"{n} ne {_fmt(whole['amount'])} diye" for n in names]
        if len(parts) < 2:
            return None
    for p in parts:
        d = P.detect(p)
        if d["intent"] == "UNKNOWN" and whole["intent"] in ("CREDIT", "PAYMENT"):
            d["intent"] = whole["intent"]  # "Rohit ne 2 maggi" gets "liya" from the rest of the sentence
        if "cash_part" not in d:
            _bill(c, sid, d)  # "Rohit ne 2 maggi liya aur Sonu ne 1 kilo aata liya": each person's own bill
            if d.get("unpriced"):
                return None  # a new item: the single-entry flow asks its price
        intent = d["intent"] if d["intent"] in ("CREDIT", "PAYMENT") else whole["intent"]
        m = _match(c, sid, d["name"], cs) if d["name"] else []
        if intent not in ("CREDIT", "PAYMENT") or d["amount"] is None or not d["name"] or not (0 < d["amount"] <= 1_000_000):
            return None
        m = m[0] if m else None  # unknown name: a new customer, created on save
        delta = d["amount"] if intent == "CREDIT" else -d["amount"]
        entries.append({"customer": m, "name": d["name"].title(), "intent": intent, "amount": d["amount"], "items": d["items"],
                        "new_balance": (m["balance"] if m else 0) + delta})
    lines = [T(f"{(e['customer'] or e)['name']}{'' if e['customer'] else ' (naya)'} {'ko' if e['intent'] == 'CREDIT' else 'se'} {_fmt(e['amount'])} {'udhaar' if e['intent'] == 'CREDIT' else 'jama'}",
               f"{(e['customer'] or e)['name']}{'' if e['customer'] else ' (new)'} {_fmt(e['amount'])} {'credit' if e['intent'] == 'CREDIT' else 'paid'}") for e in entries]
    return {"status": "multi", "intent": "MULTI", "name": None, "amount": None, "heard": text, "entries": entries,
            "say": f"{len(entries)} {T('entry', 'entries')}: " + ", ".join(lines) + T(". Sab save karoon?", ". Save all?")}


# shortcut: the inventory table (stock list, removed) is left in existing databases untouched
def _standing(cust):
    b = cust["balance"]
    if b > 0:
        return T(f"{cust['name']} par pehle se {_fmt(b)} rupaye baaki hai.", f"{cust['name']} already owes {_fmt(b)} rupees.")
    if b < 0:
        return T(f"{cust['name']} ka {_fmt(-b)} rupaye advance jama hai.", f"{cust['name']} has {_fmt(-b)} rupees paid in advance.")
    return T(f"{cust['name']} ka koi baaki nahi hai.", f"{cust['name']} has nothing due.")


class TtsIn(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    lang: str = Field("hinglish", pattern="^(hinglish|en)$")


@app.post("/api/tts")
def tts(body: TtsIn, sid: int = Depends(auth)):
    """Cloud voice: ElevenLabs if its key is set, else Sarvam (Bulbul). Login required so nobody else spends the key.
    503 = none set up: the app uses the browser voice."""
    if os.getenv("CLOUD_VOICE") == "off":  # keys kept but paused to save credits; delete the var (or set "on") for the demo
        raise HTTPException(503, "tts off")
    if key := os.getenv("ELEVENLABS_API_KEY"):
        voice = os.getenv("ELEVENLABS_VOICE_ID", "EXAVITQu4vr4xnSDxMaL")  # Sarah: a premade voice, allowed on the free plan
        req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=mp3_44100_64", method="POST",
            headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg", "User-Agent": "bolkhata"},
            data=json.dumps({"text": body.text, "model_id": os.getenv("ELEVENLABS_MODEL", "eleven_flash_v2_5"),
                             "language_code": "hi" if body.lang == "hinglish" else "en"}).encode())
        try:
            return Response(urllib.request.urlopen(req, timeout=8).read(), media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})
        except Exception as ex:
            print("elevenlabs tts failed:", getattr(ex, "read", lambda: ex)())
            raise HTTPException(502, "tts failed")
    key = os.getenv("SARVAM_API_KEY")
    if not key:
        raise HTTPException(503, "tts off")
    req = urllib.request.Request("https://api.sarvam.ai/text-to-speech", method="POST",
        headers={"api-subscription-key": key, "Content-Type": "application/json", "User-Agent": "bolkhata"},
        data=json.dumps({"text": body.text, "language_code": "hi-IN" if body.lang == "hinglish" else "en-IN", "model": "bulbul:v3",
                         "speaker": os.getenv("SARVAM_SPEAKER", "priya"), "output_audio_codec": "mp3"}).encode())
    try:
        audio = json.loads(urllib.request.urlopen(req, timeout=8).read())["audios"][0]
    except Exception as ex:
        print("sarvam tts failed:", getattr(ex, "read", lambda: ex)())
        raise HTTPException(502, "tts failed")
    return Response(base64.b64decode(audio), media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})


class TxIn(BaseModel):
    customer_id: int | None = None
    new_customer_name: str | None = Field(None, max_length=80)
    type: str = Field(pattern="^(CREDIT|PAYMENT)$")
    amount: float = Field(gt=0, le=1_000_000)
    description: str | None = Field(None, max_length=200)
    request_id: str = Field(default_factory=lambda: uuid.uuid4().hex, max_length=64)
    spoken: str | None = Field(None, max_length=1000)  # what the shopkeeper said for this entry (voice log)
    cash_part: float | None = Field(None, gt=0, le=1_000_000)  # split bill: this much was paid in cash, recorded as a cash sale


@app.post("/api/transactions", status_code=201)
def save(body: TxIn, sid: int = Depends(auth)):
    with db() as c:  # customer create + tx insert are one atomic transaction
        prior = c.execute("SELECT customer_id FROM transactions WHERE request_id=?", (body.request_id,)).fetchone()
        if prior and not customers(c, sid, prior[0]):
            raise HTTPException(409, "request_id already used")
        if prior:  # same submit twice (double tap / retry): return the original, don't double-count
            cust = customers(c, sid, prior[0])[0]
            return {"customer": cust, "duplicate_submit": True, "say": T(f"Yeh entry pehle hi ho chuki hai. {cust['name']} ka total udhaar {_fmt(cust['balance'])} rupaye hai.", f"This entry is already saved. {cust['name']} owes {_fmt(cust['balance'])} rupees in total.")}
        cid = body.customer_id
        if cid is None:
            if not (body.new_customer_name or "").strip():
                raise HTTPException(422, "customer_id or new_customer_name required")
            cid = c.execute("INSERT INTO customers(name,opening_balance,created_at,shop_id) VALUES(?,0,?,?) RETURNING id",
                            (body.new_customer_name.strip().title(), now(), sid)).fetchone()[0]
        elif not customers(c, sid, cid):
            raise HTTPException(404, T("Grahak nahi mila", "Customer not found"))
        before = customers(c, sid, cid)[0]["balance"]
        c.execute("INSERT INTO transactions(customer_id,type,amount,description,created_at,request_id,spoken) VALUES(?,?,?,?,?,?,?)",
                  (cid, body.type, body.amount, body.description, now(), body.request_id, body.spoken))
        if body.cash_part and body.type == "CREDIT":
            c.execute("INSERT INTO sales(shop_id,customer_id,mode,total,items,created_at,request_id) VALUES(?,?,'cash',?,?,?,?)",
                      (sid, cid, body.cash_part, (body.description or "split")[:200], now(), body.request_id + "-cash"))
        cust = customers(c, sid, cid)[0]
        say = T(f"Ho gaya! {cust['name']} ka total udhaar ab {_fmt(cust['balance'])} rupaye hai.", f"Done! {cust['name']} now owes {_fmt(cust['balance'])} rupees in total.")
        if before < AUTO_MIN <= cust["balance"] and _e164(cust.get("phone")) and c.execute("SELECT auto_remind FROM shops WHERE id=?", (sid,)).fetchone()[0]:
            done = {"whatsapp": 0, "call": 0}
            _auto_one(c, sid, cust, done)  # just crossed the line: remind right away
            if done["call"] or done["whatsapp"]:
                say += T(f" {_fmt(AUTO_MIN)} paar ho gaya, isliye unhe yaad dila diya.", f" That crossed {_fmt(AUTO_MIN)}, so they've been reminded.")
        return {"customer": cust, "receipt_link": _wa(cust, _receipt_text(cust, body.type, body.amount, body.description)), "say": say}


@app.get("/api/transactions")
def history(customer_id: int | None = None, limit: int = 100, sid: int = Depends(auth)):
    with db() as c:
        return tx_rows(c, sid, "AND t.customer_id=?" if customer_id else "", (customer_id,) if customer_id else (), min(limit, 500))



class TxEdit(BaseModel):
    customer_id: int
    type: str = Field(pattern="^(CREDIT|PAYMENT)$")
    amount: float = Field(gt=0, le=1_000_000)
    description: str | None = Field(None, max_length=200)


def _own_tx(c, sid, tid):
    if not c.execute("SELECT 1 FROM transactions t JOIN customers c ON c.id=t.customer_id WHERE t.id=? AND c.shop_id=?", (tid, sid)).fetchone():
        raise HTTPException(404, T("Entry nahi mili", "Entry not found"))


@app.post("/api/transactions/{tid}")
def edit_tx(tid: int, body: TxEdit, sid: int = Depends(auth)):
    """Fix a misheard entry: customer, udhaar/jama, amount, note. Balances are computed from entries, so they follow."""
    with db() as c:
        _own_tx(c, sid, tid)
        if not customers(c, sid, body.customer_id):
            raise HTTPException(404, T("Grahak nahi mila", "Customer not found"))
        c.execute("UPDATE transactions SET customer_id=?, type=?, amount=?, description=? WHERE id=?",
                  (body.customer_id, body.type, body.amount, (body.description or "").strip() or None, tid))
        return tx_rows(c, sid, "AND t.id=?", (tid,), 1)[0]


@app.post("/api/transactions/{tid}/delete")
def delete_tx(tid: int, sid: int = Depends(auth)):
    with db() as c:
        _own_tx(c, sid, tid)
        c.execute("DELETE FROM transactions WHERE id=?", (tid,))
        return {"ok": True}


@app.post("/api/amount")
def amount(body: YesNoIn, sid: int = Depends(auth)):
    """A spoken price ('saadhe teen sau', '900 rupaye') -> number."""
    return {"amount": P.parse_amount(P.normalize(body.text))}


@app.post("/api/yesno")
def yesno(body: YesNoIn, sid: int = Depends(auth)):
    sw = P.switch_name(body.text, body.old) if body.old else None
    return {"answer": None if sw else P.yes_no(body.text), "switch": sw}


class AliasIn(BaseModel):
    heard: str = Field(min_length=1, max_length=80)
    customer_id: int


@app.post("/api/aliases", status_code=201)
def learn_alias(body: AliasIn, sid: int = Depends(auth)):
    """Remember that this shop's mic hears 'remix' for Ramesh."""
    key = P.loose(body.heard)
    with db() as c:
        if not customers(c, sid, body.customer_id):
            raise HTTPException(404, T("Grahak nahi mila", "Customer not found"))
        c.execute("DELETE FROM shop_aliases WHERE shop_id=? AND heard=?", (sid, key))
        c.execute("INSERT INTO shop_aliases(shop_id, heard, customer_id) VALUES(?,?,?)", (sid, key, body.customer_id))
    return {"heard": key, "customer_id": body.customer_id}


@app.get("/api/customers/{cid}/remind")
def remind(cid: int, sid: int = Depends(auth)):
    with db() as c:
        cust = customers(c, sid, cid)
        if not cust:
            raise HTTPException(404, T("Grahak nahi mila", "Customer not found"))
        return {"link": _wa(cust[0], _remind_text(cust[0]))}


# ---- udhaar reminders that BolKhata sends itself: Twilio WhatsApp message or a Hindi voice call ----
REMIND_GAP_H = 12  # don't chase the same customer on the same channel more than this often


def _twilio(kind, data):
    """POST to Twilio (Messages / Calls). None = Twilio not configured (caller falls back to a tap-to-send link)."""
    sid_, tok = os.getenv("TWILIO_ACCOUNT_SID"), os.getenv("TWILIO_AUTH_TOKEN")
    if not (sid_ and tok):
        return None
    from urllib.parse import urlencode
    req = urllib.request.Request(f"https://api.twilio.com/2010-04-01/Accounts/{sid_}/{kind}.json", data=urlencode(data).encode() if data else None, method="POST" if data else "GET",
                                 headers={"Authorization": "Basic " + base64.b64encode(f"{sid_}:{tok}".encode()).decode(), "User-Agent": "bolkhata"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=15).read())
    except Exception as ex:
        detail = getattr(ex, "read", lambda: b"")()
        print("twilio failed:", detail[:300] or ex)
        msg = (json.loads(detail).get("message") if detail[:1] == b"{" else None) or str(ex)
        raise HTTPException(502, T(f"Bhej nahi paayi: {msg}", f"Couldn't send: {msg}"))


def _wa_failed(msg_sid):
    """Twilio accepts a WhatsApp first and fails it a moment later (e.g. 63015: number not in the sandbox). Check once so we never say 'sent' falsely."""
    time.sleep(2.5)
    try:
        m = _twilio(f"Messages/{msg_sid}", None) or {}
    except HTTPException:
        return None
    if m.get("status") not in ("failed", "undelivered"):
        return None
    why = {63015: T("grahak ka number WhatsApp sandbox se juda nahi hai", "the customer's number hasn't joined the WhatsApp sandbox"),
           63016: T("24 ghante ke baad sirf approved template bhej sakte hain", "outside 24 hours only an approved template can be sent")}.get(m.get("error_code"), f"error {m.get('error_code')}")
    return T(f"WhatsApp nahi pahuncha: {why}. Neeche ke button se khud bhejiye.", f"WhatsApp wasn't delivered: {why}. Send it yourself with the button below.")


def _e164(phone):
    d = "".join(ch for ch in (phone or "") if ch.isdigit())
    return "+91" + d[-10:] if len(d) >= 10 else None


def _call_twiml(cust, shop):
    """What the customer hears. Devanagari so the Hindi voice pronounces it right; names stay as written."""
    from xml.sax.saxutils import escape
    line = escape(f"नमस्ते {cust['name']} जी। {shop} दुकान पर आपका {_fmt(cust['balance'])} रुपये उधार बाकी है। कृपया जल्दी चुका दीजिए। धन्यवाद।")
    say = f'<Say language="hi-IN" voice="{os.getenv("TWILIO_CALL_VOICE", "Polly.Aditi")}">{line}</Say>'
    return f"<Response>{say}<Pause length=\"1\"/>{say}</Response>"


def _send_reminder(c, sid, cust, channel, since="gap"):
    """since: ISO time after which an earlier reminder blocks this one; "gap" = last REMIND_GAP_H hours; None = always send (demo)."""
    """-> dict for the app: sent, or why not (no phone, nothing due, too soon, Twilio off -> link)."""
    if c.execute("SELECT is_demo FROM shops WHERE id=?", (sid,)).fetchone()[0]:  # anyone can use the demo: never spend Twilio on numbers they type in
        return {"sent": False, "say": T("Demo khata se asli call ya WhatsApp nahi jaata. Apna khata banakar try kijiye.", "The demo account doesn't send real calls or WhatsApp. Create your own account to try it.")}
    if cust["balance"] <= 0:
        return {"sent": False, "say": T(f"{cust['name']} ka koi udhaar baaki nahi hai.", f"{cust['name']} has nothing due.")}
    to = _e164(cust.get("phone"))
    if not to:
        return {"sent": False, "say": T(f"{cust['name']} ka mobile number nahi hai. Khata kholkar number jodiye.", f"No mobile number for {cust['name']}. Add it in their account.")}
    if since == "gap":
        since = (datetime.now(timezone.utc) - timedelta(hours=REMIND_GAP_H)).isoformat(timespec="seconds")
    if since and c.execute("SELECT 1 FROM reminders WHERE customer_id=? AND channel=? AND created_at>=?", (cust["id"], channel, since)).fetchone():
        return {"sent": False, "say": T(f"{cust['name']} ko aaj pehle hi yaad dilaya ja chuka hai.", f"{cust['name']} was already reminded today.")}
    shop = c.execute("SELECT name FROM shops WHERE id=?", (sid,)).fetchone()["name"]
    if channel == "whatsapp":
        r = _twilio("Messages", {"From": os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886"), "To": "whatsapp:" + to,
                                 "Body": _remind_text(cust).replace("hamari dukaan", shop).replace("our shop", shop)})
    else:
        r = _twilio("Calls", {"From": os.getenv("TWILIO_CALL_FROM", ""), "To": to, "Twiml": _call_twiml(cust, shop)})
    if r and channel == "whatsapp" and r.get("status") in ("queued", "accepted", "sending") and (err := _wa_failed(r["sid"])):
        return {"sent": False, "link": _wa(cust, _remind_text(cust)), "say": err}
    if r is None:
        return {"sent": False, "link": _wa(cust, _remind_text(cust)),
                "say": T("Auto-bhejna abhi chalu nahi hai. WhatsApp button dabakar bhejiye.", "Auto-send isn't set up. Tap the WhatsApp button to send.")}
    c.execute("INSERT INTO reminders(shop_id,customer_id,channel,amount,provider_id,created_at) VALUES(?,?,?,?,?,?)",
              (sid, cust["id"], channel, cust["balance"], r.get("sid"), now()))
    what = T("WhatsApp bhej diya", "WhatsApp sent") if channel == "whatsapp" else T("call laga di", "call placed")
    return {"sent": True, "say": T(f"{cust['name']} ko {_fmt(cust['balance'])} rupaye ke liye {what}.", f"{what.capitalize()} to {cust['name']} for {_fmt(cust['balance'])} rupees.")}


class RemindIn(BaseModel):
    channel: str = Field("whatsapp", pattern="^(whatsapp|call)$")


@app.post("/api/customers/{cid}/remind")
def remind_send(cid: int, body: RemindIn, sid: int = Depends(auth)):
    with db() as c:
        cust = customers(c, sid, cid)
        if not cust:
            raise HTTPException(404, T("Grahak nahi mila", "Customer not found"))
        return _send_reminder(c, sid, cust[0], body.channel, since=None)  # the shopkeeper asked for this one: always send


@app.post("/api/remind/all")
def remind_all(body: RemindIn, sid: int = Depends(auth)):
    """Remind everyone who owes money (skips: no phone, reminded recently)."""
    with db() as c:
        due = [x for x in customers(c, sid) if x["balance"] > 0]
        res = [_send_reminder(c, sid, x, body.channel) for x in due]
    sent = sum(r["sent"] for r in res)
    if due and not sent and any("link" in r for r in res):
        return {"sent": 0, "say": T("Auto-bhejna abhi chalu nahi hai.", "Auto-send isn't set up.")}
    return {"sent": sent, "say": T(f"{sent} grahakon ko yaad dila diya. {len(due) - sent} chhoot gaye (number nahi, ya aaj pehle hi bheja).",
                                    f"Reminded {sent} customers. {len(due) - sent} skipped (no number, or already reminded today).")}


# ---- automatic reminders: dues >= AUTO_MIN get the fixed WhatsApp + call when they cross it, then daily at 8 PM IST;
#      at most 1 call + 1 WhatsApp per customer per calendar day ----
AUTO_MIN = float(os.getenv("AUTO_REMIND_MIN", "1000"))


def _ist_day_start():
    ist = timezone(timedelta(hours=5, minutes=30))
    return datetime.now(ist).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat(timespec="seconds")


def _auto_one(c, sid, cust, done, force=False):
    for ch in done:
        try:
            done[ch] += _send_reminder(c, sid, cust, ch, since=None if force else _ist_day_start())["sent"]
        except HTTPException as ex:  # one failing send never stops the rest
            print(f"auto remind shop {sid} customer {cust['id']} {ch}:", ex.detail)


def _auto_run(c, sid, force=False):
    done = {"whatsapp": 0, "call": 0}
    for cust in customers(c, sid):
        if cust["balance"] >= AUTO_MIN and _e164(cust.get("phone")):
            _auto_one(c, sid, cust, done, force)
    return done


class AutoIn(BaseModel):
    auto_remind: bool


@app.post("/api/shop/auto-remind")
def set_auto(body: AutoIn, sid: int = Depends(auth)):
    with db() as c:
        c.execute("UPDATE shops SET auto_remind=? WHERE id=?", (int(body.auto_remind), sid))
        return _shop_out(c.execute("SELECT * FROM shops WHERE id=?", (sid,)).fetchone())


@app.post("/api/remind/auto")
def run_auto_now(sid: int = Depends(auth)):
    """'Abhi chalao' (demo): remind every big due now, ignoring the once-a-day limit."""
    with db() as c:
        d = _auto_run(c, sid, force=True)
    return d | {"say": T(f"{_fmt(AUTO_MIN)} se zyada baaki wale grahakon ko: {d['call']} call, {d['whatsapp']} WhatsApp bheje.",
                         f"Customers owing over {_fmt(AUTO_MIN)}: {d['call']} calls, {d['whatsapp']} WhatsApps sent.")}


@app.get("/api/cron/reminders")
def cron_reminders(authorization: str | None = Header(None)):
    """Daily run (Vercel Cron, 20:00 IST) for every shop that turned auto reminders on. Vercel sends 'Bearer <CRON_SECRET>'."""
    secret = os.getenv("CRON_SECRET")
    if not secret or not hmac.compare_digest(authorization or "", f"Bearer {secret}"):
        raise HTTPException(401, "no")
    with db() as c:
        shops = [r["id"] for r in c.execute("SELECT id FROM shops WHERE auto_remind=1")]
        return {str(s): _auto_run(c, s) for s in shops}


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
            return {"open": True, "say": T(f"Dukaan pehle se khuli hai. Kul baaki udhaar {_fmt(out)} rupaye hai.", f"The shop is already open. Total due is {_fmt(out)} rupees.")}
        c.execute("INSERT INTO shop_days(opened_at, open_outstanding, shop_id) VALUES(?,?,?)", (now(), out, sid))
        say = T(f"Dukaan khul gayi. Kul baaki udhaar {_fmt(out)} rupaye hai, {sum(x['balance'] > 0 for x in cs)} grahakon par.", f"Shop is open. Total due is {_fmt(out)} rupees, across {sum(x['balance'] > 0 for x in cs)} customers.")
        if last and last["close_outstanding"] is not None and last["close_outstanding"] != out:
            say += T(f" Kal band karte waqt {_fmt(last['close_outstanding'])} tha.", f" At last close it was {_fmt(last['close_outstanding'])}.")
        if (top := _top_dues(cs)):
            say += T(f" Aaj inse vasooli kar sakte hain: {top}.", f" You can collect from these today: {top}.")
        return {"open": True, "outstanding": out, "top": top, "say": say}


@app.post("/api/shop/close")
def shop_close(sid: int = Depends(auth)):
    with db() as c:
        day = c.execute("SELECT * FROM shop_days WHERE closed_at IS NULL AND shop_id=? ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
        cs = customers(c, sid)
        out = _outstanding(cs)
        if not day:
            return {"open": False, "say": T(f"Dukaan aaj khuli hi nahi thi. Kul baaki udhaar {_fmt(out)} rupaye hai.", f"The shop wasn't open today. Total due is {_fmt(out)} rupees.")}
        s = lambda typ: c.execute(f"SELECT COALESCE(SUM(amount),0), COUNT(*) FROM transactions WHERE type=? AND created_at>=? AND {MINE}",
                                  (typ, day["opened_at"], sid)).fetchone()
        (cr, ncr), (pa, npa) = s("CREDIT"), s("PAYMENT")
        c.execute("UPDATE shop_days SET closed_at=?, close_outstanding=? WHERE id=?", (now(), out, day["id"]))
        diff = out - day["open_outstanding"]
        trend = (T(f"{_fmt(abs(diff))} rupaye badh gaya", f"up by {_fmt(abs(diff))} rupees") if diff > 0
                 else T(f"{_fmt(abs(diff))} rupaye kam hua", f"down by {_fmt(abs(diff))} rupees") if diff < 0 else T("utna hi raha", "unchanged"))
        say = T(f"Dukaan band. Aaj {ncr} udhaar entry, {_fmt(cr)} rupaye; {npa} payment, {_fmt(pa)} rupaye aaye. "
                f"Subah baaki {_fmt(day['open_outstanding'])} tha, ab {_fmt(out)} hai, yaani {trend}.",
                f"Shop closed. Today {ncr} credit entries, {_fmt(cr)} rupees; {npa} payments, {_fmt(pa)} rupees received. "
                f"Due was {_fmt(day['open_outstanding'])} this morning, now {_fmt(out)}, {trend}.")
        if (top := _top_dues(cs)):
            say += T(f" Sabse zyada baaki: {top}.", f" Highest dues: {top}.")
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




if os.getenv("SERVE_FRONTEND"):  # local demo: the API also serves the built app, so one tunnel covers everything
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=os.getenv("SERVE_FRONTEND"), html=True), name="app")
