import base64, contextvars, hashlib, hmac, json, os, secrets, sqlite3, time, urllib.request, uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field
import parser as P
import catalog as K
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
        CREATE TABLE IF NOT EXISTS inventory(id INTEGER PRIMARY KEY, shop_id INTEGER NOT NULL REFERENCES shops(id), name TEXT NOT NULL,
          aliases TEXT, unit TEXT NOT NULL DEFAULT 'pc', price REAL NOT NULL CHECK(price >= 0), stock REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sales(id INTEGER PRIMARY KEY, shop_id INTEGER NOT NULL REFERENCES shops(id), customer_id INTEGER REFERENCES customers(id),
          mode TEXT NOT NULL CHECK(mode IN ('cash','credit')), total REAL NOT NULL, items TEXT NOT NULL, created_at TEXT NOT NULL, request_id TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY, shop_id INTEGER NOT NULL REFERENCES shops(id), label TEXT NOT NULL,
          category TEXT NOT NULL, amount REAL NOT NULL CHECK(amount > 0), created_at TEXT NOT NULL, request_id TEXT UNIQUE);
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
        # columns added after launch; rows from before login stay hidden (shop_id NULL)
        added = [(t, "shop_id", "INTEGER REFERENCES shops(id)") for t in ("customers", "shop_days", "notes")]
        added += [("customers", "title", "TEXT"), ("customers", "relation", "TEXT"), ("shops", "email", "TEXT"), ("shops", "shop_type", "TEXT"), ("shops", "staff", "TEXT"), ("shops", "daily_customers", "TEXT")]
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
    shop_type: str | None = Field(None, pattern="^(" + "|".join(K.TYPES) + ")$")
    staff: str | None = Field(None, pattern=r"^(1|2|3-5|6\+)$")  # people who will use the app
    daily_customers: str | None = Field(None, pattern=r"^(<20|20-50|50-100|100\+)$")
    demo: bool = False  # fill with sample customers to try the app


class LoginIn(BaseModel):
    phone: str = Field(max_length=20)
    pin: str = Field(max_length=6)


def _shop_out(r):
    return {"id": r["id"], "name": r["name"], "owner": r["owner"], "phone": r["phone"],
            "shop_type": r["shop_type"], "staff": r["staff"], "daily_customers": r["daily_customers"]}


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
        sid = c.execute("INSERT INTO shops(name,owner,phone,pin_hash,created_at,email,shop_type,staff,daily_customers) VALUES(?,?,?,?,?,?,?,?,?) RETURNING id",
                        (body.shop_name.strip(), (body.owner or "").strip() or None, phone, _hash_pin(body.pin), now(), email,
                         body.shop_type, body.staff, body.daily_customers)).fetchone()[0]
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
        spent = c.execute("SELECT COALESCE(SUM(amount),0) FROM expenses WHERE shop_id=? AND created_at>=?", (sid, today)).fetchone()[0]
        return {"today_credit": s("CREDIT"), "today_payments": s("PAYMENT"), "today_cash_sales": cash, "today_expenses": spent,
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
        return cs[0] | {"transactions": tx_rows(c, sid, "AND t.customer_id=?", (cid,), 500)}


def _small_talk(c, sid, d, cs):
    """Change to return, expenses, and 'X cash, Y udhaar' splits, before the khata flow."""
    t = d["normalized"]
    if (ch := P.change_due(t)):
        paid, bill, back = ch
        return {"status": "answer", "say": T(f"Bill {_fmt(bill)}, diye {_fmt(paid)}. {_fmt(back)} rupaye wapas dijiye." if back else "Poore paise mil gaye, kuch wapas nahi dena.",
                                             f"Bill {_fmt(bill)}, paid {_fmt(paid)}. Give back {_fmt(back)} rupees." if back else "Exact amount, nothing to give back.")}
    if P._has(t, P.EXPENSE_QUERY):
        return {"status": "answer", "say": _expense_report(c, sid)}
    if (ex := P.expenses(t)):
        tot = sum(e["amount"] for e in ex)
        return {"status": "expense", "expenses": ex, "amount": tot,
                "say": T(f"{len(ex)} kharche, kul {_fmt(tot)} rupaye: ", f"{len(ex)} expenses, total {_fmt(tot)} rupees: ") + ", ".join(f"{e['label']} {_fmt(e['amount'])}" for e in ex) + T(". Likh doon?", ". Save them?")}
    if (sp := P.split_pay(t)):
        cash, credit, total = sp
        d.update(intent="CREDIT", amount=credit, items=T(f"{_fmt(total)} ka bill: {_fmt(cash)} cash, {_fmt(credit)} udhaar", f"{_fmt(total)} bill: {_fmt(cash)} cash, {_fmt(credit)} credit"))
        d["cash_part"] = cash  # the confirm flow below handles who / new customer; save() records the cash part as a sale
    return None


def _expense_report(c, sid):
    rows = c.execute("SELECT category, SUM(amount) AS s FROM expenses WHERE shop_id=? AND created_at>=? GROUP BY category ORDER BY s DESC",
                     (sid, _day_start())).fetchall()
    if not rows:
        return T("Aaj koi kharcha nahi likha gaya.", "No expenses recorded today.")
    tot = sum(r["s"] for r in rows)
    return T(f"Aaj ka kharcha {_fmt(tot)} rupaye: ", f"Today's expenses {_fmt(tot)} rupees: ") + ", ".join(f"{r['category']} {_fmt(r['s'])}" for r in rows) + "."


def _day_start():
    ist = timezone(timedelta(hours=5, minutes=30))
    return datetime.now(ist).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat(timespec="seconds")


class ExpenseLine(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    amount: float = Field(gt=0, le=1_000_000)
    category: str = Field("aur", max_length=30)


class ExpensesIn(BaseModel):
    items: list[ExpenseLine] = Field(min_length=1, max_length=30)
    request_id: str = Field(default_factory=lambda: uuid.uuid4().hex, max_length=64)


@app.post("/api/expenses", status_code=201)
def save_expenses(body: ExpensesIn, sid: int = Depends(auth)):
    with db() as c:
        if not c.execute("SELECT 1 FROM expenses WHERE request_id=? AND shop_id=?", (body.request_id + "-0", sid)).fetchone():
            for i, e in enumerate(body.items):
                c.execute("INSERT INTO expenses(shop_id,label,category,amount,created_at,request_id) VALUES(?,?,?,?,?,?)",
                          (sid, e.label.strip(), e.category, e.amount, now(), f"{body.request_id}-{i}"))
        return {"say": T("Ho gaya! ", "Done! ") + _expense_report(c, sid)}


@app.get("/api/expenses")
def list_expenses(sid: int = Depends(auth)):
    with db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM expenses WHERE shop_id=? ORDER BY created_at DESC, id DESC LIMIT 200", (sid,))]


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


@app.post("/api/transactions/preview")
def preview(body: PreviewIn, sid: int = Depends(auth)):
    """Parse speech, validate, and return what WOULD be saved. Never writes."""
    with db() as c:
        cs = customers(c, sid)
        text = P.best_guess([body.text, *[a[:500] for a in body.alternatives]], cs)
        rest, desc = P.describe(text) if not body.customer_id else (text, None)
        d = P.detect(rest) | {"heard": text}
        if not body.customer_id and (x := _small_talk(c, sid, d, cs)):
            return d | x
        if not body.customer_id and (b := _bill_route(c, sid, text, d, cs)):
            return d | b
        if desc and d["intent"] in ("NOTE", "MISSED"):  # a note about "woh uncle" is fine without knowing who
            found = _described(c, sid, desc, cs)
            if len(found) == 1:
                body.customer_id = found[0]["id"]
        elif desc:  # "jiska 500 baaki hai" / "kal jo aaye the": find who from the ledger
            found = _described(c, sid, desc, cs)
            if not found:
                return d | {"status": "unknown_customer", "say": T("Aisa koi grahak nahi mila. Naam bataiye.", "No such customer found. Tell me the name.")}
            if len(found) > 1:
                names = ", ".join(m["name"] for m in found[:4])
                return d | {"status": "ambiguous", "matches": found[:4], "say": T(f"Kaun se? {names}. Naam boliye ya chuniye.", f"Which one? {names}. Say the name or pick one.")}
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
            say = T(f"Haan! {_join(items)}.", f"Yes! {_join(items)}.") if items else T("Nahi, abhi kuch pending nahi hai.", "No, nothing is pending right now.")
            return d | {"status": "answer", "items": None, "todo": items, "say": say}
        if d["intent"] in ("OPEN_SHOP", "CLOSE_SHOP"):
            return d | {"status": "shop", "action": "open" if d["intent"] == "OPEN_SHOP" else "close", "say": ""}
        if d["intent"] == "QUERY_TODAY":
            return d | {"status": "answer", "say": _today(c, sid, cs)}
        if d["intent"] in ("REMIND", "QUERY_ITEMS"):
            if not matches:
                return d | {"status": "unknown_customer", "say": T(f"{d['name'] or 'Is'} naam ka koi grahak nahi mila.", f"No customer named {d['name'] or 'that'} found.")}
            m = matches[0]
            if d["intent"] == "REMIND":
                if m["balance"] <= 0:
                    return d | {"status": "answer", "customer": m, "say": T(f"{m['name']} ka koi udhaar baaki nahi hai.", f"{m['name']} has nothing due.")}
                return d | {"status": "remind", "customer": m, "link": _wa(m, _remind_text(m)),
                            "say": T(f"{m['name']} ka {_fmt(m['balance'])} baaki hai. WhatsApp message taiyaar hai, bhejiye button dabaiye.", f"{m['name']} owes {_fmt(m['balance'])}. The WhatsApp message is ready, tap the send button.")}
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
    lines = [T(f"{e['customer']['name']} {'ko' if e['intent'] == 'CREDIT' else 'se'} {_fmt(e['amount'])} {'udhaar' if e['intent'] == 'CREDIT' else 'jama'}",
               f"{e['customer']['name']} {_fmt(e['amount'])} {'credit' if e['intent'] == 'CREDIT' else 'paid'}") for e in entries]
    return {"status": "multi", "intent": "MULTI", "name": None, "amount": None, "heard": text, "entries": entries,
            "say": f"{len(entries)} {T('entry', 'entries')}: " + ", ".join(lines) + T(". Sab save karoon?", ". Save all?")}


# ---- stock list + spoken bills: "ek kilo aloo, do maggi" -> total -> udhaar or cash ----
UNITS = ("kg", "litre", "pc", "packet", "dozen")


class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    aliases: str | None = Field(None, max_length=200)  # other names people say: "aalu, potato"
    unit: str = Field("pc", pattern="^(" + "|".join(UNITS) + ")$")
    price: float = Field(ge=0, le=100_000)
    stock: float = Field(0, ge=-100_000, le=1_000_000)


def _items(c, sid):
    return [dict(r) for r in c.execute("SELECT * FROM inventory WHERE shop_id=? ORDER BY name", (sid,))]


@app.get("/api/inventory")
def list_items(sid: int = Depends(auth)):
    with db() as c:
        return _items(c, sid)


@app.post("/api/inventory", status_code=201)
def add_item(body: ItemIn, sid: int = Depends(auth)):
    with db() as c:
        if any(P.loose(i["name"]) == P.loose(body.name) for i in _items(c, sid)):
            raise HTTPException(409, T(f"{body.name} pehle se list mein hai.", f"{body.name} is already in the list."))
        iid = c.execute("INSERT INTO inventory(shop_id,name,aliases,unit,price,stock,created_at) VALUES(?,?,?,?,?,?,?) RETURNING id",
                        (sid, body.name.strip().title(), (body.aliases or "").strip() or None, body.unit, body.price, body.stock, now())).fetchone()[0]
        return dict(c.execute("SELECT * FROM inventory WHERE id=?", (iid,)).fetchone())


@app.post("/api/inventory/{iid}")
def edit_item(iid: int, body: ItemIn, sid: int = Depends(auth)):
    with db() as c:
        if not c.execute("UPDATE inventory SET name=?, aliases=?, unit=?, price=?, stock=? WHERE id=? AND shop_id=? RETURNING id",
                         (body.name.strip().title(), (body.aliases or "").strip() or None, body.unit, body.price, body.stock, iid, sid)).fetchone():
            raise HTTPException(404, T("Saaman nahi mila", "Item not found"))
        return dict(c.execute("SELECT * FROM inventory WHERE id=?", (iid,)).fetchone())


@app.post("/api/inventory/{iid}/delete")
def delete_item(iid: int, sid: int = Depends(auth)):
    with db() as c:
        c.execute("DELETE FROM inventory WHERE id=? AND shop_id=?", (iid, sid))
        return {"ok": True}


class ProfileIn(BaseModel):
    shop_type: str = Field(pattern="^(" + "|".join(K.TYPES) + ")$")


@app.post("/api/shop/profile")
def set_profile(body: ProfileIn, sid: int = Depends(auth)):
    with db() as c:
        c.execute("UPDATE shops SET shop_type=? WHERE id=?", (body.shop_type, sid))
        return _shop_out(c.execute("SELECT * FROM shops WHERE id=?", (sid,)).fetchone())


@app.get("/api/catalog")
def get_catalog(sid: int = Depends(auth)):
    """Suggested items for this shop type that are not in the stock list yet."""
    with db() as c:
        st = c.execute("SELECT shop_type FROM shops WHERE id=?", (sid,)).fetchone()[0]
        have = {P.loose(i["name"]) for i in _items(c, sid)}
        return {"shop_type": st, "types": [{"id": k, "label": T(*v)} for k, v in K.TYPES.items()],
                "items": [x for x in K.catalog(st) if P.loose(x["name"]) not in have]}


class StockLine(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    qty: float = Field(gt=0, le=1_000_000)


class StockIn(BaseModel):
    text: str = Field("", max_length=1000)  # spoken: "aloo 20 kilo, maggi 48"
    lines: list[StockLine] = Field(default_factory=list, max_length=200)  # typed on the list


@app.post("/api/stock/add")
def add_stock(body: StockIn, sid: int = Depends(auth)):
    """Add quantities to the stock list. Items from the shop-type list are created on first use with the suggested price."""
    with db() as c:
        st = c.execute("SELECT shop_type FROM shops WHERE id=?", (sid,)).fetchone()[0]
        have = {P.loose(i["name"]): i for i in _items(c, sid)}
        pool = list(have.values()) + [x | {"id": "new:" + x["name"]} for x in K.catalog(st) if P.loose(x["name"]) not in have]
        by = {str(x["id"]): x for x in pool}
        want = [(by[str(f["id"])], f["qty"]) for f in P.find_items(P.normalize(body.text), pool, after=True)[0]] if body.text.strip() else []
        for l in body.lines:
            x = have.get(P.loose(l.name)) or next((p for p in pool if P.loose(p["name"]) == P.loose(l.name)), None)
            if x:
                want.append((x, l.qty))
        if not want:
            raise HTTPException(422, T("Koi saaman samajh nahi aaya. Jaise boliye: aloo 20 kilo, maggi 48.", "No items understood. Say it like: potatoes 20 kilo, Maggi 48."))
        done = []
        for x, q in want:
            if str(x["id"]).startswith("new:"):
                x["id"] = c.execute("INSERT INTO inventory(shop_id,name,aliases,unit,price,stock,created_at) VALUES(?,?,?,?,?,0,?) RETURNING id",
                                    (sid, x["name"], x["aliases"], x["unit"], x["price"], now())).fetchone()[0]
            c.execute("UPDATE inventory SET stock=stock+? WHERE id=? AND shop_id=?", (q, x["id"], sid))
            done.append(f"{x['name']} {_q(q, x['unit'])}")
        return {"items": _items(c, sid), "say": T(f"Stock mein jod diya: {', '.join(done)}.", f"Added to stock: {', '.join(done)}.")}


def _q(qty, unit):
    """1 -> 'ek', 0.25 kg -> '250 gram' for speech/notes."""
    if unit in ("kg", "litre") and qty < 1:
        return f"{_fmt(qty * 1000)} {'gram' if unit == 'kg' else 'ml'}"
    return f"{_fmt(qty)} {dict(kg='kilo', litre='litre', dozen='darjan', packet='packet').get(unit, '')}".strip()


def _standing(cust):
    b = cust["balance"]
    if b > 0:
        return T(f"{cust['name']} par pehle se {_fmt(b)} rupaye baaki hai.", f"{cust['name']} already owes {_fmt(b)} rupees.")
    if b < 0:
        return T(f"{cust['name']} ka {_fmt(-b)} rupaye advance jama hai.", f"{cust['name']} has {_fmt(-b)} rupees paid in advance.")
    return T(f"{cust['name']} ka koi baaki nahi hai.", f"{cust['name']} has nothing due.")


class Line(BaseModel):
    item_id: int
    qty: float = Field(gt=0, le=10_000)


class BillIn(BaseModel):
    text: str = Field("", max_length=500)
    lines: list[Line] = Field(default_factory=list, max_length=100)
    customer_id: int | None = None
    mode: str | None = Field(None, pattern="^(cash|credit|split)$")
    cash_part: float | None = Field(None, gt=0)  # split: paid in cash now, the rest goes on udhaar
    request_id: str = Field(default_factory=lambda: uuid.uuid4().hex, max_length=64)


def _bill_route(c, sid, text, d, cs):
    """From the main voice flow: items from the shop's list spoken without a rupee amount -> open a bill (or answer stock)."""
    inv = _items(c, sid)
    if not inv or d["intent"] in ("PAYMENT", "NOTE", "MISSED", "QUERY_ITEMS", "REMIND", "OPEN_SHOP", "CLOSE_SHOP", "FORGOT", "QUERY_MISSED", "QUERY_TODAY"):
        return None
    found, rest = P.find_items(d["normalized"], inv)
    if not found or P.parse_amount(" ".join(rest)) is not None:  # "2 kilo cheeni 140": the shop said the price, keep the plain udhaar flow
        return None
    if P._has(d["normalized"], P.STOCK_WORDS):
        by = {i["id"]: i for i in inv}
        say = " ".join(T(f"{by[f['id']]['name']} {_q(max(by[f['id']]['stock'], 0), by[f['id']]['unit'])} bacha hai.", f"{_q(max(by[f['id']]['stock'], 0), by[f['id']]['unit'])} of {by[f['id']]['name']} left.") for f in found)
        return {"status": "answer", "say": say}
    return _bill(c, sid, BillIn(text=text))


@app.post("/api/bill")
def bill(body: BillIn, sid: int = Depends(auth)):
    """One step of a spoken bill. The app sends back the running lines/customer/mode each time; saves when udhaar/cash is chosen."""
    with db() as c:
        return _bill(c, sid, body)


def _bill(c, sid, body: BillIn):
    inv = {i["id"]: i for i in _items(c, sid)}
    t = P.normalize(body.text)
    if t and (P.yes_no(t) == "no" or P._has(t, P._words(["cancel", "radd", "rehne do", "chhodo", "bill hatao"]))) and not P.find_items(t, list(inv.values()))[0]:
        return {"status": "bill_cancelled", "say": T("Theek hai, bill radd kar diya.", "Okay, bill cancelled.")}
    found, rest = P.find_items(t, list(inv.values())) if t else ([], [])
    qty = {l.item_id: l.qty for l in body.lines if l.item_id in inv}
    for f in found:
        qty[f["id"]] = qty.get(f["id"], 0) + f["qty"]
    rest_t = " ".join(rest)
    # udhaar/cash counts only as an answer after the total was read out, never in a sentence that adds items
    mode = body.mode or (None if found else "cash" if P._has(rest_t, P.CASH_WORDS) else "credit" if P._has(rest_t, P.CREDIT_WORDS) else None)
    cs, cust = customers(c, sid), None
    if body.customer_id:
        cust = next((x for x in cs if x["id"] == body.customer_id), None)
    name = P.parse_name(rest_t)
    if name and not P._has(name, P.DONE_WORDS + P.CASH_WORDS):
        m = [x for x in _match(c, sid, name, cs) if x["score"] >= 0.85]
        cust = m[0] if m else cust
    lines = [{"item_id": i, "name": inv[i]["name"], "unit": inv[i]["unit"], "qty": round(q, 3), "price": inv[i]["price"],
              "amount": round(q * inv[i]["price"], 2), "stock": inv[i]["stock"]} for i, q in qty.items()]
    total = round(sum(l["amount"] for l in lines), 2)
    cash_part = body.cash_part
    if not found and body.mode is None and (sp := P.split_pay(rest_t, total)):  # "500 cash, baaki udhaar"
        mode, cash_part = "split", sp[0]
    paid = P.parse_amount(rest_t) if mode == "cash" and not found else None  # "cash, 500 diye" -> change
    out = {"status": "bill", "lines": lines, "total": total, "customer": cust, "mode": mode, "cash_part": cash_part}
    if not lines:
        return out | {"status": "bill_cancelled" if not t else "bill", "say": T("Kaunsa saaman? List wale naam boliye, jaise ek kilo aloo.", "Which items? Say names from your list, like one kilo potatoes.")}
    short = [l for l in lines if l["qty"] > l["stock"]]
    warn = " ".join(T(f"{l['name']} stock mein sirf {_q(max(l['stock'], 0), l['unit'])} hai.", f"Only {_q(max(l['stock'], 0), l['unit'])} of {l['name']} in stock.") for l in short)
    if mode in ("credit", "split") and not cust:
        return out | {"say": T(f"Kul {_fmt(total)} rupaye. Kiske khate mein likhoon?", f"Total {_fmt(total)} rupees. Whose account should I add it to?")}
    if not mode:
        said = ", ".join(f"{_q(l['qty'], l['unit'])} {l['name']}" for l in lines[-len(found):] or lines) if found else ""
        ask = T(f"{said + '. ' if said else ''}Kul {_fmt(total)} rupaye. {_standing(cust) + ' ' if cust else ''}{warn + ' ' if warn else ''}Aur kuch? Nahi to boliye udhaar ya cash.",
                f"{said + '. ' if said else ''}Total {_fmt(total)} rupees. {_standing(cust) + ' ' if cust else ''}{warn + ' ' if warn else ''}Anything else? Otherwise say credit or cash.")
        return out | {"say": ask}
    # save: one atomic write; request_id makes a double tap harmless
    if c.execute("SELECT 1 FROM sales WHERE request_id=? AND shop_id=?", (body.request_id, sid)).fetchone():
        return out | {"status": "bill_saved", "say": T("Yeh bill pehle hi save ho chuka hai.", "This bill is already saved.")}
    note = ", ".join(f"{_q(l['qty'], l['unit'])} {l['name']}" for l in lines)[:200]
    c.execute("INSERT INTO sales(shop_id,customer_id,mode,total,items,created_at,request_id) VALUES(?,?,?,?,?,?,?)",
              (sid, cust["id"] if cust else None, "cash" if mode == "split" else mode, cash_part if mode == "split" else total, note, now(), body.request_id))  # split: the sale row is the cash part
    for l in lines:
        c.execute("UPDATE inventory SET stock=stock-? WHERE id=? AND shop_id=?", (l["qty"], l["item_id"], sid))
    if mode == "split":
        credit = round(total - cash_part, 2)
        c.execute("INSERT INTO transactions(customer_id,type,amount,description,created_at,request_id) VALUES(?,?,?,?,?,?)",
                  (cust["id"], "CREDIT", credit, f"{note} ({_fmt(cash_part)} cash)"[:200], now(), body.request_id))
        cust = customers(c, sid, cust["id"])[0]
        return out | {"status": "bill_saved", "customer": cust, "receipt_link": _wa(cust, _receipt_text(cust, "CREDIT", credit, note)),
                      "say": T(f"Ho gaya! {_fmt(cash_part)} cash, aur {_fmt(credit)} {cust['name']} ke khate mein. Ab kul baaki {_fmt(cust['balance'])} rupaye.",
                               f"Done! {_fmt(cash_part)} in cash and {_fmt(credit)} added to {cust['name']}'s account. Total due now {_fmt(cust['balance'])} rupees.")}
    if mode == "credit":
        c.execute("INSERT INTO transactions(customer_id,type,amount,description,created_at,request_id) VALUES(?,?,?,?,?,?)",
                  (cust["id"], "CREDIT", total, note, now(), body.request_id))
        cust = customers(c, sid, cust["id"])[0]
        return out | {"status": "bill_saved", "customer": cust, "receipt_link": _wa(cust, _receipt_text(cust, "CREDIT", total, note)),
                      "say": T(f"Ho gaya! {_fmt(total)} rupaye {cust['name']} ke khate mein. Ab kul baaki {_fmt(cust['balance'])} rupaye.", f"Done! {_fmt(total)} rupees added to {cust['name']}'s account. Total due now {_fmt(cust['balance'])} rupees.")
                      if cust["balance"] >= 0 else T(f"Ho gaya! Advance se kata, {cust['name']} ka {_fmt(-cust['balance'])} rupaye advance bacha hai.", f"Done! Taken from the advance; {cust['name']} still has {_fmt(-cust['balance'])} rupees in advance.")}
    back = T(f" {_fmt(paid - total)} rupaye wapas dijiye.", f" Give back {_fmt(paid - total)} rupees.") if paid and paid > total else ""
    return out | {"status": "bill_saved", "say": T(f"Ho gaya! {_fmt(total)} rupaye cash.{back} Stock update kar diya.", f"Done! {_fmt(total)} rupees cash.{back} Stock updated.")}


# ---- Paper-to-Promise: photo of a paper note -> one Hinglish sentence -> the normal voice flow ----
SCAN_PROMPT = """This is a photo of a handwritten or printed note from a small Indian kirana shop (Hindi, Hinglish or English).
Rewrite what it says as ONE short sentence in Roman-script Hinglish, the way the shopkeeper would say it out loud to a ledger app.
Examples: "Ramesh ko kal 2 packet doodh dena hai, yaad dilana" / "Suresh ko 450 rupaye udhaar" / "Mohan ne 200 wapas diye" / "chai 30, auto 80 kharcha".
Keep names, numbers, items and dates exactly. Reply with only that sentence. If the photo has no readable shop note, reply exactly: NONE"""


class ScanIn(BaseModel):
    image: str = Field(max_length=6_000_000)  # base64 JPEG, already shrunk in the browser
    media_type: str = Field("image/jpeg", pattern="^image/(jpeg|png|webp)$")


@app.post("/api/scan")
def scan(body: ScanIn, sid: int = Depends(auth)):
    """Read a photographed note with Claude. Login required (paid key). 503 = no ANTHROPIC_API_KEY."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        if os.getenv("SCAN_VIA_CLAUDE_CLI") == "1":
            return {"text": _scan_cli(body)}
        raise HTTPException(503, T("Photo padhna abhi chalu nahi hai.", "Reading photos is not set up yet."))
    import anthropic
    try:
        r = anthropic.Anthropic(timeout=40, max_retries=1).beta.messages.create(
            model="claude-opus-5-5", max_tokens=16000, output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",  # on a refusal, the API retries on a fallback model
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": body.media_type, "data": body.image}},
                {"type": "text", "text": SCAN_PROMPT}]}])
    except anthropic.BadRequestError:
        raise HTTPException(422, T("Photo theek se nahi khuli. Dobara khinchiye.", "Couldn't open that photo. Please take it again."))
    except (anthropic.RateLimitError, anthropic.APIStatusError, anthropic.APIConnectionError) as ex:
        print("scan failed:", ex)
        raise HTTPException(502, T("Photo abhi padh nahi paayi. Thodi der baad try karein.", "Couldn't read the photo right now. Try again shortly."))
    text = "" if r.stop_reason == "refusal" else " ".join(b.text for b in r.content if b.type == "text").strip().strip('"')
    if not text or text == "NONE":
        raise HTTPException(422, T("Photo mein koi note samajh nahi aaya. Saaf photo lijiye.", "No note found in the photo. Take a clearer photo."))
    return {"text": text[:500]}


def _scan_cli(body):
    """shortcut: local demo only (scripts/demo.sh) - reads the photo with the Claude Code CLI on this Mac (its own login, no API key).
    Only the Read tool is allowed. Use ANTHROPIC_API_KEY for a real deployment."""
    import subprocess, tempfile
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "note." + body.media_type.split("/")[1])
        with open(path, "wb") as f:
            f.write(base64.b64decode(body.image))
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_CODE") and k != "CLAUDECODE"}
        try:
            out = subprocess.run(["claude", "-p", f"Read the image file {path}. {SCAN_PROMPT}", "--allowedTools", "Read", "--add-dir", d,
                                  "--disallowedTools", "Bash,Edit,Write,WebFetch,WebSearch"],
                                 capture_output=True, text=True, timeout=120, env=env, cwd=d)
        except (OSError, subprocess.TimeoutExpired) as ex:
            print("claude cli scan failed:", ex)
            raise HTTPException(502, T("Photo abhi padh nahi paayi. Dobara try karein.", "Couldn't read the photo. Try again."))
    text = out.stdout.strip().strip('"').splitlines()[-1].strip().strip('"') if out.stdout.strip() else ""
    if out.returncode or not text or text == "NONE":
        print("claude cli scan:", out.returncode, out.stderr[-300:])
        raise HTTPException(422, T("Photo mein koi note samajh nahi aaya. Saaf photo lijiye.", "No note found in the photo. Take a clearer photo."))
    return text[:500]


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
        voice = os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")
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
        c.execute("INSERT INTO transactions(customer_id,type,amount,description,created_at,request_id) VALUES(?,?,?,?,?,?)",
                  (cid, body.type, body.amount, body.description, now(), body.request_id))
        if body.cash_part and body.type == "CREDIT":
            c.execute("INSERT INTO sales(shop_id,customer_id,mode,total,items,created_at,request_id) VALUES(?,?,'cash',?,?,?,?)",
                      (sid, cid, body.cash_part, (body.description or "split")[:200], now(), body.request_id + "-cash"))
        cust = customers(c, sid, cid)[0]
        return {"customer": cust, "receipt_link": _wa(cust, _receipt_text(cust, body.type, body.amount, body.description)),
                "say": T(f"Ho gaya! {cust['name']} ka total udhaar ab {_fmt(cust['balance'])} rupaye hai.", f"Done! {cust['name']} now owes {_fmt(cust['balance'])} rupees in total.")}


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
        due = c.execute("SELECT COUNT(*) FROM notes WHERE shop_id=? AND done=0 AND (due IS NULL OR due<=?)", (sid, _today_ist().isoformat())).fetchone()[0]
        if due:
            say += T(f" Aaj ke {due} kaam bhi yaad dilane hain; poochiye 'aaj kya yaad dilana hai'.", f" You also have {due} reminders today; ask 'what am I forgetting'.")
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
    wd = datetime.fromisoformat(due).strftime('%A')
    if LANG.get() == "en":
        return {0: " today", 1: " tomorrow", 2: " day after tomorrow"}.get(n, f" on {wd}" if 0 < n < 7 else f" on {due}")
    return {0: " aaj", 1: " kal", 2: " parso"}.get(n, f" {wd} ko" if 0 < n < 7 else f" {due} ko")


_MONEY_NOTE = ("paise", "paisa", "payment", "udhar", "rupaye", "baki", "hisab", "vasuli", "tagada")


def _save_note(c, sid, d, text, matches, item=None):
    """Reminders and missed sales are saved straight away (no money moves, so no confirm step)."""
    cust = matches[0] if matches and matches[0].get("score", 1) >= 0.85 else None
    due = _due_date(text)
    when = _when(due).strip()
    if d["intent"] == "MISSED":
        item = (P.normalize(item) if item else None) or P.missed_item(text, d["name"])
        if not item:
            return d | {"status": "missing_item", "customer": cust, "say": T("Kaunsa product nahi tha? Main yaad rakh sakti hoon.", "Which product was out of stock? I'll remember it.")}
        c.execute("INSERT INTO notes(kind,text,customer_id,item,due,created_at,shop_id) VALUES('missed',?,?,?,?,?,?)",
                  (text, cust and cust["id"], item, due, now(), sid))
        say = T(f"Theek hai, {item.title()} ka ek missed-demand note jod diya.", f"Okay, added a missed-demand note for {item.title()}.")
        return d | {"status": "noted", "customer": cust, "say": say + (T(f" {when.capitalize()} yaad dila dungi.", f" I'll remind you {when}.") if due else "")}
    c.execute("INSERT INTO notes(kind,text,customer_id,due,created_at,shop_id) VALUES('todo',?,?,?,?,?)", (text, cust and cust["id"], due, now(), sid))
    later = T(f"{when.capitalize()} reminder de dungi.", f"I'll remind you {when}.") if due else T("Yaad rakh liya, poochne par bata dungi.", "Noted, I'll tell you when you ask.")
    if cust and cust["balance"] > 0 and any(w in d["normalized"] for w in _MONEY_NOTE):
        return d | {"status": "noted", "customer": cust, "say": T(f"Theek hai. {cust['name'].split()[0]} ka ₹{_fmt(cust['balance'])} pending hai. {later}", f"Okay. {cust['name'].split()[0]} has ₹{_fmt(cust['balance'])} pending. {later}")}
    return d | {"status": "noted", "customer": cust, "say": T(f"Theek hai. {later}", f"Okay. {later}")}


def _missed_report(c, sid):
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    rows = c.execute("SELECT item, customer_id FROM notes WHERE shop_id=? AND kind='missed' AND created_at>=?", (sid, since)).fetchall()
    if not rows:
        return T("Is hafte koi maal ki kami note nahi hui.", "No out-of-stock items noted this week.")
    counts = {}
    for r in rows:
        counts[r["item"] or "kuch aur"] = counts.get(r["item"] or "kuch aur", 0) + 1
    top = ", ".join(T(f"{k} {v} baar", f"{k} {v} times") for k, v in sorted(counts.items(), key=lambda kv: -kv[1])[:5])
    return T(f"Is hafte {len(rows)} baar grahakon ne aisa maal maanga jo nahi tha: {top}. Yeh stock mangwa lijiye.", f"This week customers asked {len(rows)} times for items you didn't have: {top}. Restock these.")


def _forgot(c, sid, cs):
    """What the shopkeeper should remember now: reminders due up to tomorrow, unmet demand, risky dues. Phrases, best first."""
    today = _today_ist()
    upto = (today + timedelta(days=1)).isoformat()
    out, missed = [], {}
    for r in c.execute("SELECT n.*, cu.name AS cname FROM notes n LEFT JOIN customers cu ON cu.id=n.customer_id "
                       "WHERE n.shop_id=? AND n.done=0 AND (n.due IS NULL OR n.due<=?) ORDER BY n.due IS NULL, n.due, n.id LIMIT 12", (sid, upto)):
        tag = "" if not r["due"] else T(" (der ho gayi)", " (overdue)") if r["due"] < today.isoformat() else T(" (kal)", " (tomorrow)") if r["due"] > today.isoformat() else ""
        if r["kind"] == "missed":
            missed.setdefault((r["item"] or "kuch").title(), []).append(r["cname"])
            continue
        cust = next((x for x in cs if x["id"] == r["customer_id"]), None)
        if cust and cust["balance"] > 0 and any(w in P.normalize(r["text"]) for w in _MONEY_NOTE):
            out.append(T(f"{cust['name'].split()[0]} ka ₹{_fmt(cust['balance'])} payment{tag}", f"{cust['name'].split()[0]}'s ₹{_fmt(cust['balance'])} payment{tag}"))
        else:
            out.append(f"{r['text'].strip().rstrip('.?')}{tag}")
    for item, who in missed.items():
        named = [w for w in who if w]
        if len(who) == 1:
            out.append(T(f"{named[0] if named else 'ek grahak'} ne {item} maanga tha jo nahi tha", f"{named[0] if named else 'A customer'} asked for {item}, which was out of stock"))
        else:
            out.append(T(f"{len(who)} grahakon ne {item} maanga jo nahi tha", f"{len(who)} customers asked for {item}, which was out of stock"))
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
    for x in sorted(cs, key=lambda x: -x["balance"]):
        if len(out) >= 6:
            break
        if x["balance"] >= 1000 and not c.execute("SELECT 1 FROM transactions WHERE customer_id=? AND type='PAYMENT' AND created_at>=?", (x["id"], since)).fetchone():
            out.append(T(f"{x['name'].split()[0]} ka ₹{_fmt(x['balance'])} 30 din se baaki", f"{x['name'].split()[0]}'s ₹{_fmt(x['balance'])} due for 30 days"))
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
            raise HTTPException(404, T("Note nahi mila", "Note not found"))
        c.execute("UPDATE notes SET done=1 WHERE id=? AND shop_id=?", (nid, sid))
    return {"ok": True}


if os.getenv("SERVE_FRONTEND"):  # local demo: the API also serves the built app, so one tunnel covers everything
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=os.getenv("SERVE_FRONTEND"), html=True), name="app")
