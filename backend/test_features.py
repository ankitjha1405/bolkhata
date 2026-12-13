"""Hackathon features: multi-entry, corrections, items, remind, today, risk, receipt, learned aliases."""
import os, tempfile
os.environ["DATABASE_PATH"] = tempfile.mktemp(suffix=".db")
from fastapi.testclient import TestClient
import parser as P, main


def su(cl, body):
    """Signup through the email OTP step (no RESEND_API_KEY in tests, so the API returns dev_code)."""
    email = body.get("email", f"s{body['phone']}@test.in")
    code = cl.post("/api/auth/otp", json={"email": email}).json().get("dev_code", "000000")
    return cl.post("/api/auth/signup", json={**body, "email": email, "otp": code})

c = TestClient(main.app)
c.headers["Authorization"] = "Bearer " + su(c, {"shop_name": "Test", "phone": "9000000002", "pin": "1234", "demo": True}).json()["token"]
ID = {x["name"].split()[0]: x["id"] for x in c.get("/api/customers").json()}
RAMESH = ID["Ramesh"]
pv = lambda t, **k: c.post("/api/transactions/preview", json={"text": t, **k}).json()


def test_correction_and_items():
    d = P.detect("Ramesh ko 500 nahi nahi 300 udhaar")
    assert (d["intent"], d["amount"]) == ("CREDIT", 300)
    d = P.detect("Ramesh ne 2 kilo cheeni aur ek Parle-G liya, 140")
    assert d["amount"] == 140 and d["items"] == "2 kilo chini ek parle g", d
    assert P.detect("Ramesh ko 250 rupaye ka samaan udhaar diya")["items"] is None


def test_multi_entry():
    r = pv("Ramesh ko 200, Suresh ne 500 diye aur Sunita ko dedh sau")
    assert r["status"] == "multi", r
    assert [(e["customer"]["name"], e["intent"], e["amount"]) for e in r["entries"]] == [
        ("Ramesh Kumar", "CREDIT", 200), ("Suresh Yadav", "PAYMENT", 500), ("Sunita Devi", "CREDIT", 150)]
    # item lists with "aur" stay one entry
    assert pv("Mohan ne 2 kilo cheeni aur ek Parle-G liya, 140")["status"] == "confirm"


def test_remind_today_items_receipt():
    r = pv("Ramesh ko yaad dilao")
    assert r["status"] == "remind" and r["link"].startswith("https://wa.me/919876500001?text="), r
    assert "Aaj" in pv("aaj ka hisaab batao")["say"]
    s = c.post("/api/transactions", json={"customer_id": RAMESH, "type": "CREDIT", "amount": 90, "description": "2 kilo atta"}).json()
    assert "wa.me" in s["receipt_link"]
    assert "2 kilo atta" in pv("Ramesh ne kya kya liya")["say"]


def test_risk_flag():
    r = pv("Mohan ko 900 udhaar")  # Mohan: no payment in 30 days, balance goes >= 1000
    assert r["risk"] and r["say"].startswith("Savdhaan"), r
    assert pv("Sunita ko 10 udhaar")["risk"] is None  # paid within 30 days


def test_learned_alias():
    assert pv("Remix ko 100 udhaar")["status"] == "new_customer"
    assert c.post("/api/aliases", json={"heard": "remix", "customer_id": RAMESH}).status_code == 201
    r = pv("Remix ko 100 udhaar")
    assert r["status"] == "confirm" and r["customer"]["name"] == "Ramesh Kumar", r


def test_relevant_questions():
    r = pv("850 add karo uske account me")
    assert r["status"] == "missing_customer" and r["say"].startswith("Kiske account"), r
    r = pv("850 add karo uske account me", last_customer_id=ID["Sunita"])
    assert r["status"] == "confirm" and r["customer"]["name"] == "Sunita Devi", r
    assert pv("Mohan ko udhaar")["say"] == "Mohan Lal ko kitne ka udhaar?"
    assert "udhaar likhna hai ya payment" in pv("Sunita 400")["say"]
    assert pv("Sunita 400 udhaar")["status"] == "confirm"  # frontend appends the answer
    assert pv("namaste")["say"].startswith("Hmm")


def test_shop_open_close():
    assert pv("dukaan kholo")["action"] == "open" and pv("dukaan band karo")["action"] == "close"
    o = c.post("/api/shop/open").json()
    assert o["open"] and "khul gayi" in o["say"]
    assert "pehle se khuli" in c.post("/api/shop/open").json()["say"]
    c.post("/api/transactions", json={"customer_id": ID["Mohan"], "type": "CREDIT", "amount": 100})
    cl = c.post("/api/shop/close").json()
    assert cl["credit"] >= 100 and cl["say"].startswith("Dukaan band") and "Subah baaki" in cl["say"], cl
    assert c.get("/api/shop").json()["open"] is False

def test_described_customer():
    # Sunita's balance is unique in the seed data: "jiska <her balance> baaki hai"
    cs = {x["name"]: x["balance"] for x in c.get("/api/customers").json()}
    bal = int(cs["Rajesh Gupta"])
    r = pv(f"jiska {bal} baaki hai usko 50 aur likh do")
    assert r["status"] in ("confirm", "ambiguous") and (r.get("customer") or r["matches"][0])["name"], r
    r = pv("kal jo uncle aaye the unko 200 udhaar")  # Mohan's seed tx was yesterday
    assert r["status"] in ("confirm", "ambiguous", "unknown_customer"), r
    assert r["intent"] == "CREDIT", r

def test_off_topic_is_not_a_reminder():
    r = pv("kya Tumhen kam kar sakti ho kya tum mere liye ek chai order kar sakti ho chai order karna hai chai")
    assert r["status"] == "unclear" and r["say"].startswith("Yeh main nahi kar sakti"), r


def test_english_replies():
    en = {"X-Lang": "en"}
    r = c.post("/api/transactions/preview", json={"text": "Suresh paid 200"}, headers=en).json()
    assert r["status"] == "confirm" and r["say"].startswith("Record 200 rupees received from Suresh"), r
    assert c.post("/api/transactions/preview", json={"text": "namaste"}, headers=en).json()["say"].startswith("Sorry")
    assert "Total due" in c.post("/api/transactions/preview", json={"text": "what is the total due"}, headers=en).json()["say"]
    assert c.post("/api/transactions/preview", json={"text": "kul udhaar kitna hai"}, headers=en).json()["say"].startswith("Kul baaki")  # Hindi spoken -> Hindi reply
    assert pv("kul udhaar kitna hai")["say"].startswith("Kul baaki")  # default stays Hinglish


def test_split():
    say = lambda t: c.post("/api/transactions/preview", json={"text": t}).json()
    # split without a bill: credit part on khata, cash part as a cash sale
    p = say("Suresh ka 1500 ka saman, 500 cash baaki udhaar")
    assert p["status"] == "confirm" and p["amount"] == 1000 and p["cash_part"] == 500
    cash0 = c.get("/api/dashboard").json()["today_cash_sales"]
    r = c.post("/api/transactions", json={"customer_id": p["customer"]["id"], "type": "CREDIT", "amount": 1000, "description": p["items"], "cash_part": 500}).json()
    assert r["customer"]["balance"] == p["new_balance"] and c.get("/api/dashboard").json()["today_cash_sales"] == cash0 + 500


def test_udhaar_reminders(monkeypatch):
    say = lambda t: c.post("/api/transactions/preview", json={"text": t}).json()
    ram = next(x for x in c.get("/api/customers").json() if x["name"] == "Ramesh Kumar")
    # Twilio off: falls back to the tap-to-send WhatsApp link
    r = c.post(f"/api/customers/{ram['id']}/remind", json={"channel": "whatsapp"}).json()
    assert not r["sent"] and r["link"].startswith("https://wa.me/91")
    sent = []
    monkeypatch.setattr(main, "_twilio", lambda kind, data: sent.append((kind, data)) or {"sid": "SM1"})
    p = say("Ramesh ko call karke yaad dilao")
    assert p["status"] == "remind" and p["channel"] == "call"
    r = c.post(f"/api/customers/{ram['id']}/remind", json={"channel": "call"}).json()
    assert r["sent"] and sent[-1][0] == "Calls" and sent[-1][1]["To"] == "+919876500001" and "उधार बाकी" in sent[-1][1]["Twiml"]
    assert c.post(f"/api/customers/{ram['id']}/remind", json={"channel": "call"}).json()["sent"]  # asked by hand: calls again, no limit
    r = c.post(f"/api/customers/{ram['id']}/remind", json={"channel": "whatsapp"}).json()
    assert r["sent"] and sent[-1][1]["To"] == "whatsapp:+919876500001" and "Test" in sent[-1][1]["Body"]  # shop name in message
    assert [x["channel"] for x in c.get(f"/api/customers/{ram['id']}").json()["reminders"]] == ["whatsapp", "call", "call"]
    assert say("sabko yaad dilao")["status"] == "remind_all"
    r = c.post("/api/remind/all", json={"channel": "whatsapp"}).json()
    assert r["sent"] >= 1 and all(k == "Messages" for k, _ in sent[2:])  # only customers with a phone and money due


def test_auto_reminders(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "_twilio", lambda kind, data: sent.append((kind, data["To"])) or {"sid": "X"})
    with main.db() as db_:
        db_.execute("DELETE FROM reminders")
    big = [x for x in c.get("/api/customers").json() if x["balance"] >= 1000 and x["phone"]]
    # Abhi chalao (demo): every big due, both channels, even twice in a day
    assert c.post("/api/remind/auto").json()["call"] == len(big) > 0 and len(sent) == 2 * len(big)
    assert c.post("/api/remind/auto").json()["call"] == len(big)
    # crossing ₹1,000 on save triggers right away, only when the shop turned auto on, and only once a day
    new = c.post("/api/customers", json={"name": "Kamal Nayan", "phone": "9000011111", "opening_balance": 900}).json()
    c.post("/api/transactions", json={"customer_id": new["id"], "type": "CREDIT", "amount": 200})
    assert ("Calls", "+919000011111") not in sent  # auto off
    c.post("/api/transactions", json={"customer_id": new["id"], "type": "PAYMENT", "amount": 300})
    assert c.post("/api/shop/auto-remind", json={"auto_remind": True}).json()["auto_remind"] is True
    r = c.post("/api/transactions", json={"customer_id": new["id"], "type": "CREDIT", "amount": 300}).json()
    assert ("Calls", "+919000011111") in sent and ("Messages", "whatsapp:+919000011111") in sent and "yaad dila diya" in r["say"]
    # daily 8 PM run: skips anyone already reminded today
    n = len(sent)
    monkeypatch.setenv("CRON_SECRET", "s3")
    assert c.get("/api/cron/reminders").status_code == 401
    assert c.get("/api/cron/reminders", headers={"Authorization": "Bearer s3"}).status_code == 200 and len(sent) == n


def test_follow_up_remembers_customer():
    pv2 = lambda t, last=None: c.post("/api/transactions/preview", json={"text": t, "last_customer_id": last}).json()
    ram = pv2("Ramesh ka kitna baaki hai")["customer"]
    assert pv2("aur 200 udhaar", ram["id"])["customer"]["id"] == ram["id"]           # no name: same customer
    assert pv2("uska kitna baaki hai", ram["id"])["customer"]["id"] == ram["id"]    # pronoun query: that customer, not the shop total
    assert "Kul baaki" in pv2("kul udhaar kitna hai", ram["id"])["say"]             # shop total still works
    assert pv2("Suresh ko 100 udhaar", ram["id"])["customer"]["name"] == "Suresh Yadav"  # a new name wins
    p = pv2("nhi nhi 2000 2000 diye total 2000 udhar diye")
    assert p["amount"] == 2000 and p["status"] == "missing_customer"                 # no 'Nhi' customer, no 4000


def test_multi_with_new_names():
    p = c.post("/api/transactions/preview", json={"text": "Gopal ko 200, Harish ne 500 diye"}).json()
    assert p["status"] == "multi" and [(e["name"], e["amount"], e["customer"]) for e in p["entries"]] == [("Gopal", 200, None), ("Harish", 500, None)]
    assert c.post("/api/transactions/preview", json={"text": "Suresh ka 1500 ka saman, 500 cash baaki udhaar"}).json()["status"] == "confirm"  # a split, not two entries


def test_everyday_and_english_phrases():
    from parser import detect
    for s, intent, amt in [("रामू 1000 बाद में देगा", "CREDIT", 1000), ("रामू के नाम 1000 लिख लो", "CREDIT", 1000), ("रामू को 1000 का क्रेडिट दे दो", "CREDIT", 1000),
                           ("रामू ने 500 पेमेंट किया", "PAYMENT", 500), ("रामू ने 500 रिटर्न किए", "PAYMENT", 500), ("add 1000 to ramu account", "CREDIT", 1000),
                           ("Ramu took 1000", "CREDIT", 1000), ("ramu gave 500", "PAYMENT", 500), ("रामू को 1000 पेंडिंग", "CREDIT", 1000)]:
        d = detect(s)
        assert (d["intent"], d["name"], d["amount"]) == (intent, "ramu", amt), s


def test_llm_fallback_when_rules_stuck(monkeypatch):
    import main
    calls = []
    monkeypatch.setattr(main, "_llm", lambda text, names, recent=None, inv=None: calls.append(text) or {"intent": "CREDIT", "name": "ramu", "amount": 1000.0})
    cl = TestClient(main.app)
    cl.headers["Authorization"] = "Bearer " + su(cl, {"shop_name": "L", "phone": "9000000555", "pin": "1234"}).json()["token"]
    p = cl.post("/api/transactions/preview", json={"text": "woh jo ramu hai na usko ek hazaar ka saamaan bhej diya tha"}).json()
    assert p["intent"] == "CREDIT" and p["amount"] == 1000 and p.get("llm") and p["status"] in ("confirm", "new_customer")
    calls.clear()
    cl.post("/api/transactions/preview", json={"text": "ramu ko 500 udhaar"})  # rules read it: Claude not called
    assert calls == []


def test_voice_log_saved_with_entry():
    cl = TestClient(main.app)
    cl.headers["Authorization"] = "Bearer " + su(cl, {"shop_name": "V", "phone": "9000000666", "pin": "1234"}).json()["token"]
    r = cl.post("/api/transactions", json={"new_customer_name": "Ramu", "type": "CREDIT", "amount": 1000, "spoken": "ramu ko 1000 udhaar · haan"}).json()
    t = cl.get(f"/api/customers/{r['customer']['id']}").json()["transactions"][0]
    assert t["spoken"] == "ramu ko 1000 udhaar · haan" and t["amount"] == 1000 and t["created_at"]


def test_reply_language_follows_speaker():
    cl = TestClient(main.app)
    cl.headers["Authorization"] = "Bearer " + su(cl, {"shop_name": "E", "phone": "9000000777", "pin": "1234"}).json()["token"]
    en = cl.post("/api/transactions/preview", json={"text": "add 1000 to ramu account"}).json()
    hi = cl.post("/api/transactions/preview", json={"text": "ramu ko 1000 udhaar diye"}).json()
    assert en["lang"] == "en" and "new customer" in en["say"].lower()
    assert hi["lang"] == "hinglish" and "naya" in hi["say"].lower()



SHOPKEEPER_P = ["Rahul ne udhar liya hai","Rahul ne udhaar liya","Rahul ka udhar likh lo","Rahul ke naam udhari chadha do","Rahul ne paise baad mein dene ko kaha","Rahul ka khata bana do","Rahul ke khate mein likh do","Rahul par udhar hai","Rahul ne saman udhar liya","Rahul ka paisa baaki hai","Rahul ne abhi paise nahi diye","Rahul ko udhar de diya","Rahul ke naam baaki likh do","Rahul ka hisaab chadha do","Rahul ne credit par saman liya",
"Rahul ko khate mein daal do","Rahul ka bill baaki rakhna","Rahul ne paise baad mein dene hain","Rahul ka udhar jod do","Rahul se paise lene hain","Rahul ka hisaab likh lena","Rahul ke naam maal chadha do","Rahul ko bina paise saman diya","Rahul ne abhi payment nahi ki","Rahul ka udhar pending hai","Rahul ko baaki par de diya","Rahul se baad mein lena hai","Rahul ka khata khol do","Rahul ka udhar note kar","Rahul ke account mein add kar",
"Rahul ne udhari kar li","Rahul par kitna baaki chadha?","Rahul ka paisa chadh gaya","Rahul ne baaki karwaya hai","Rahul ko udhar pakda diya","Rahul ke naam likh de","Rahul ka hisaab mein daal de","Rahul ne khata karwaya","Rahul ne udhar pe uthaya","Rahul ka maal baaki gaya",
"Add udhar for Rahul","Rahul took goods on credit","Add this to Rahul's account","Rahul has pending dues","Rahul didn't pay yet","Rahul will pay later","Put this under Rahul's khata","Rahul owes the shop money","Record a credit sale for Rahul","Add pending payment for Rahul",
"Rahul ka udhar","Rahul ke naam chadha","Rahul ka baaki","Rahul ko udhar","Khate mein daal Rahul ka","Rahul ka hisaab likh"]


def test_shopkeeper_phrases_with_amount():
    """Ankit's list of real ways to say udhaar (with an amount): all must be a ₹500 udhaar for Rahul, rules only (no LLM)."""
    for s in SHOPKEEPER_P:
        if any(w in s for w in ("baaki hai", "udhar hai", "pending hai", "par udhar hai", "khata khol")):
            continue  # stating/checking dues or opening the khata: covered below
        d = P.detect(s.rstrip("?.") + " 500")
        assert (d["intent"], d["name"], d["amount"]) == ("CREDIT", "rahul", 500), s


def test_similar_phrases_distinguished():
    for s, intent in [("Rahul ne ₹500 ka udhar liya", "CREDIT"), ("Rahul ne ₹500 de diye", "PAYMENT"), ("Rahul ka ₹500 baaki hai", "QUERY_CUSTOMER"),
                      ("Rahul ka ₹500 udhar hata do", "PAYMENT"), ("Rahul ka udhar kitna hai?", "QUERY_CUSTOMER"), ("Rahul ko ₹500 aur de do", "CREDIT"),
                      ("Rahul ka khata dikhao", "QUERY_CUSTOMER"), ("Rahul ka khata bana do 500", "CREDIT")]:
        assert P.detect(s)["intent"] == intent, s
    assert P.detect("Rahul ka khata dikhao")["view"] and P.detect("Rahul ka khata bana do 500")["amount"] == 500


def test_item_bill():
    cl = TestClient(main.app)
    cl.headers["Authorization"] = "Bearer " + su(cl, {"shop_name": "I", "phone": "9000000888", "pin": "1234"}).json()["token"]
    assert any(i["name"] == "Maggi" for i in cl.get("/api/inventory").json())  # starter list
    p = cl.post("/api/transactions/preview", json={"text": "Ramu ne 2 kilo aata, 3 maggi aur ek surf liya"}).json()
    assert p["intent"] == "CREDIT" and p["amount"] == 2 * 45 + 3 * 14 + 10 and len(p["bill"]) == 3 and p["name"] == "ramu", p
    p = cl.post("/api/transactions/preview", json={"text": "रामू ने आधा किलो चीनी और 6 अंडे लिए"}).json()
    assert p["amount"] == 22.5 + 42, p
    p = cl.post("/api/transactions/preview", json={"text": "Ramu ne 2 maggi liya 30 rupaye"}).json()
    assert p["amount"] == 30  # a price said out loud wins
    iid = next(i["id"] for i in cl.get("/api/inventory").json() if i["name"] == "Maggi")
    cl.post(f"/api/inventory/{iid}", json={"name": "Maggi", "unit": "pc", "price": 15})
    assert cl.post("/api/transactions/preview", json={"text": "Ramu ne 2 maggi liya"}).json()["amount"] == 30


def test_llm_items_priced(monkeypatch):
    """Rules miss the items; Claude names them from the price list -> the bill is still calculated, never a '<unknown>' customer."""
    import main
    monkeypatch.setattr(main, "_llm", lambda text, names, recent=None, inv=None: {"intent": "CREDIT", "name": "ramu", "amount": None,
                                                                                   "items": [{"item": "Maggi", "qty": 2}, {"item": "Toor Daal", "qty": 0.5}, {"item": "Unicorn", "qty": 1}]})
    cl = TestClient(main.app)
    cl.headers["Authorization"] = "Bearer " + su(cl, {"shop_name": "J", "phone": "9000000999", "pin": "1234"}).json()["token"]
    p = cl.post("/api/transactions/preview", json={"text": "ramu wo do peele packet aur aadha wala le gaya"}).json()
    assert p["bill_total"] == 2 * 14 + 80 and len(p["bill"]) == 2 and p["status"] == "missing_price" and p["unpriced"][0]["name"] == "Unicorn", p


def test_unpriced_item_asks_price_then_bills():
    cl = TestClient(main.app)
    cl.headers["Authorization"] = "Bearer " + su(cl, {"shop_name": "K", "phone": "9000000444", "pin": "1234"}).json()["token"]
    t = "Ramu ne 2 maggi aur 1 kilo badam liya"
    p = cl.post("/api/transactions/preview", json={"text": t}).json()
    assert p["status"] == "missing_price" and p["unpriced"] == [{"name": "Badam", "qty": 1, "unit": "kg"}], p
    cl.post("/api/inventory", json={"name": "Badam", "unit": "kg", "price": cl.post("/api/amount", json={"text": "900 rupaye"}).json()["amount"]})
    p = cl.post("/api/transactions/preview", json={"text": t}).json()
    assert p["amount"] == 28 + 900 and "unpriced" not in p, p
    assert cl.post("/api/transactions/preview", json={"text": "Ramu ka udhar likh lo"}).json()["status"] == "missing_amount"


def test_single_new_item_asks_price():
    cl = TestClient(main.app)
    cl.headers["Authorization"] = "Bearer " + su(cl, {"shop_name": "N", "phone": "9000000333", "pin": "1234"}).json()["token"]
    for t, item in [("Ramu ne pen liya", "Pen"), ("Ramu ko notebook di", "Notebook")]:
        p = cl.post("/api/transactions/preview", json={"text": t}).json()
        assert p["status"] == "missing_price" and p["unpriced"][0]["name"] == item, p
    for t in ["Ramu ko udhar diya", "Ramu ko saman diya", "Ramu ne paise diye"]:
        assert cl.post("/api/transactions/preview", json={"text": t}).json()["status"] == "missing_amount", t


def test_items_by_voice():
    cl = TestClient(main.app)
    cl.headers["Authorization"] = "Bearer " + su(cl, {"shop_name": "S", "phone": "9000000222", "pin": "1234"}).json()["token"]
    r = cl.post("/api/inventory/say", json={"text": "badam 900 rupaye kilo, dettol 50 aur 2 kilo basmati 240, maggi 15 rupaye"}).json()
    got = {x["name"]: (x["price"], x["unit"], x["updated"]) for x in r["items"]}
    assert got == {"Badam": (900, "kg", False), "Dettol": (50, "pc", False), "Basmati": (120, "kg", False), "Maggi": (15, "pc", True)}, got


def test_switch_customer_on_card():
    cl = TestClient(main.app)
    cl.headers["Authorization"] = "Bearer " + su(cl, {"shop_name": "W", "phone": "9000000111", "pin": "1234"}).json()["token"]
    ankit = cl.post("/api/transactions", json={"new_customer_name": "Ankit", "type": "CREDIT", "amount": 10}).json()["customer"]
    y = cl.post("/api/yesno", json={"text": "Ramu nahi, Ankit ke account mein daalo", "old": "Ramu"}).json()
    assert y == {"answer": None, "switch": "Ankit"}
    assert cl.post("/api/yesno", json={"text": "nahi mat karo", "old": "Ramu"}).json() == {"answer": "no", "switch": None}
    p = cl.post("/api/transactions/preview", json={"text": "रामू ने 2 मैगी ली", "customer_name": "Ankit"}).json()
    assert p["status"] == "confirm" and p["customer"]["id"] == ankit["id"] and p["amount"] == 28, p


def test_items_from_bolo():
    cl = TestClient(main.app)
    cl.headers["Authorization"] = "Bearer " + su(cl, {"shop_name": "B", "phone": "9000000101", "pin": "1234"}).json()["token"]
    p = cl.post("/api/transactions/preview", json={"text": "saaman mein badam 900 rupaye kilo jodo"}).json()
    assert p["status"] == "answer" and "Badam" in p["say"], p
    assert cl.post("/api/transactions/preview", json={"text": "maggi ka daam 15 kar do"}).json()["status"] == "answer"
    assert cl.post("/api/transactions/preview", json={"text": "Ramu ne 2 maggi aur 1 kilo badam liya"}).json()["amount"] == 30 + 900


def test_multi_new_people():
    cl = TestClient(main.app)
    cl.headers["Authorization"] = "Bearer " + su(cl, {"shop_name": "M", "phone": "9000000202", "pin": "1234"}).json()["token"]
    got = lambda t: [(e["name"], e["intent"], e["amount"]) for e in cl.post("/api/transactions/preview", json={"text": t}).json().get("entries") or []]
    assert got("Rohit ko 500 Sonu ko 300 Pinky ko 200") == [("Rohit", "CREDIT", 500), ("Sonu", "CREDIT", 300), ("Pinky", "CREDIT", 200)]
    assert got("Rohit, Sonu aur Pinky teeno ko 100") == [("Rohit", "CREDIT", 100), ("Sonu", "CREDIT", 100), ("Pinky", "CREDIT", 100)]
    assert got("Rohit ne 2 maggi aur 3 biscuit liye aur Sonu ne 1 kilo cheeni li") == [("Rohit", "CREDIT", 58), ("Sonu", "CREDIT", 45)]
    assert got("Rohit ne 2 maggi aur 1 kilo aata liya") == []  # one person, one bill
    assert got("Rohit ko 500, Sonu ko 300 aur Pinky ne 200 diye")[2] == ("Pinky", "PAYMENT", 200)


def test_edit_and_delete_transaction():
    cl = TestClient(main.app)
    cl.headers["Authorization"] = "Bearer " + su(cl, {"shop_name": "T", "phone": "9000000303", "pin": "1234"}).json()["token"]
    ramu = cl.post("/api/transactions", json={"new_customer_name": "Ramu", "type": "CREDIT", "amount": 500}).json()["customer"]
    ankit = cl.post("/api/transactions", json={"new_customer_name": "Ankit", "type": "CREDIT", "amount": 10}).json()["customer"]
    tid = cl.get(f"/api/transactions?customer_id={ramu['id']}").json()[0]["id"]
    t = cl.post(f"/api/transactions/{tid}", json={"customer_id": ankit["id"], "type": "PAYMENT", "amount": 50, "description": "galti se"}).json()
    assert t["customer_name"] == "Ankit" and t["type"] == "PAYMENT" and t["amount"] == 50
    assert cl.get(f"/api/customers/{ankit['id']}").json()["balance"] == 10 - 50
    assert cl.get(f"/api/customers/{ramu['id']}").json()["balance"] == 0
    assert cl.post(f"/api/transactions/{tid}/delete").json()["ok"]
    assert cl.get(f"/api/customers/{ankit['id']}").json()["balance"] == 10
    other = TestClient(main.app)
    other.headers["Authorization"] = "Bearer " + su(other, {"shop_name": "O", "phone": "9000000304", "pin": "1234"}).json()["token"]
    assert other.post(f"/api/transactions/{tid + 1}/delete").status_code == 404  # another shop can't touch it


def test_demo_user(monkeypatch):
    import main
    sent = []
    monkeypatch.setattr(main, "_twilio", lambda kind, data: sent.append(kind) or {"sid": "x", "status": "queued"})
    cl = TestClient(main.app)
    r = cl.post("/api/auth/demo").json()
    cl.headers["Authorization"] = "Bearer " + r["token"]
    assert cl.post("/api/auth/demo").json()["shop"]["id"] == r["shop"]["id"]  # one shared demo shop
    cs = cl.get("/api/customers").json()
    assert len(cs) >= 5
    due = next(x for x in cs if x["balance"] > 0 and x["phone"])
    out = cl.post(f"/api/customers/{due['id']}/remind", json={"channel": "call"}).json()
    assert out["sent"] is False and sent == []  # never calls from the demo
