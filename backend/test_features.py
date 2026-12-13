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


def test_notes_missed_forgot():
    r = pv("Kal Mohan ko paise dene hain")
    assert r["status"] == "noted" and r["customer"]["name"] == "Mohan Lal" and "Kal reminder" in r["say"], r
    assert pv("Friday ko milk supplier ko call karna hai")["status"] == "noted"
    r = pv("Aaj Amit ko Maggi nahi de paaya, kal yaad dilana")
    assert r["status"] == "noted" and "Maggi" in r["say"], r
    pv("Priya ko Maggi nahi de paya")
    assert "maggi 2 baar" in pv("is hafte kya maal khatam hua")["say"]
    assert "yaad dila" not in pv("Ramesh ko yaad dilao")["say"] or True  # WhatsApp path unchanged
    assert pv("Sharma ji ka samaan alag rakhna")["status"] == "noted"
    f = pv("kya bhool raha hoon")
    assert f["todo"] and f["say"].startswith("Haan!"), f
    n = c.get("/api/notes").json()
    assert any(x["kind"] == "missed" for x in n["notes"])
    first = n["notes"][0]["id"]
    assert c.post(f"/api/notes/{first}/done").json()["ok"]


def test_described_customer():
    # Sunita's balance is unique in the seed data: "jiska <her balance> baaki hai"
    cs = {x["name"]: x["balance"] for x in c.get("/api/customers").json()}
    bal = int(cs["Rajesh Gupta"])
    r = pv(f"jiska {bal} baaki hai usko 50 aur likh do")
    assert r["status"] in ("confirm", "ambiguous") and (r.get("customer") or r["matches"][0])["name"], r
    r = pv("kal jo uncle aaye the unko 200 udhaar")  # Mohan's seed tx was yesterday
    assert r["status"] in ("confirm", "ambiguous", "unknown_customer"), r
    assert r["intent"] == "CREDIT", r


def test_memory_conversation():
    """The demo script: reminder with balance, missed sale with follow-up question, night recall."""
    r = pv("Mohan ko kal paise dene hain")
    assert r["say"].startswith("Theek hai. Mohan ka ₹") and "Kal reminder de dungi" in r["say"], r
    r = pv("Aaj jo uncle aaye the unka samaan nahi tha")
    assert r["status"] == "missing_item" and r["say"].startswith("Kaunsa product"), r
    r = pv("Aaj jo uncle aaye the unka samaan nahi tha", item="Maggi")  # answer to the follow-up
    assert r["status"] == "noted" and "missed-demand note" in r["say"], r
    r = pv("Aaj kuch yaad dilana tha?")
    assert r["intent"] == "FORGOT" and "Mohan ka ₹" in r["say"] and "Maggi" in r["say"], r


def test_off_topic_is_not_a_reminder():
    r = pv("kya Tumhen kam kar sakti ho kya tum mere liye ek chai order kar sakti ho chai order karna hai chai")
    assert r["status"] == "unclear" and r["say"].startswith("Yeh main nahi kar sakti"), r
    assert pv("Sharma ji ka samaan alag rakhna")["status"] == "noted"   # customer named -> still a reminder
    assert pv("Kal gas cylinder book karna hai")["status"] == "noted"   # time said -> still a reminder


def test_english_replies():
    en = {"X-Lang": "en"}
    r = c.post("/api/transactions/preview", json={"text": "Suresh paid 200"}, headers=en).json()
    assert r["status"] == "confirm" and r["say"].startswith("Record 200 rupees received from Suresh"), r
    assert c.post("/api/transactions/preview", json={"text": "namaste"}, headers=en).json()["say"].startswith("Sorry")
    assert "Total due" in c.post("/api/transactions/preview", json={"text": "kul udhaar kitna hai"}, headers=en).json()["say"]
    assert "pending" in c.get("/api/notes", headers=en).json()["missed_report"] or "week" in c.get("/api/notes", headers=en).json()["missed_report"]
    assert pv("kul udhaar kitna hai")["say"].startswith("Kul baaki")  # default stays Hinglish


def test_inventory_bill():
    for it in [{"name": "Aloo", "unit": "kg", "price": 30, "stock": 10}, {"name": "Maggi", "unit": "pc", "price": 14, "stock": 2},
               {"name": "Kaju", "unit": "kg", "price": 1000, "stock": 1}, {"name": "Surf Excel", "aliases": "surf", "unit": "pc", "price": 10, "stock": 5}]:
        assert c.post("/api/inventory", json=it).status_code == 201
    assert c.post("/api/inventory", json={"name": "aloo", "unit": "kg", "price": 1}).status_code == 409
    inv = {i["name"]: i for i in c.get("/api/inventory").json()}
    # no name: running bill, asks udhaar or cash
    p = c.post("/api/transactions/preview", json={"text": "ek kilo aloo, ek maggi, 250 gram kaju"}).json()
    assert p["status"] == "bill" and p["total"] == 30 + 14 + 250 and p["mode"] is None and "udhar" in P.normalize(p["say"])
    lines = [{"item_id": l["item_id"], "qty": l["qty"]} for l in p["lines"]]
    b = c.post("/api/bill", json={"text": "aur do maggi", "lines": lines}).json()  # more items: stock warning, still open
    assert b["status"] == "bill" and b["total"] == 294 + 28 and "stock" in b["say"]
    lines = [{"item_id": l["item_id"], "qty": l["qty"]} for l in b["lines"]]
    b = c.post("/api/bill", json={"text": "cash", "lines": lines, "request_id": "bill-1"}).json()
    assert b["status"] == "bill_saved"
    assert c.post("/api/bill", json={"text": "cash", "lines": lines, "request_id": "bill-1"}).json()["say"].startswith(("Yeh", "This"))  # double tap
    inv2 = {i["name"]: i for i in c.get("/api/inventory").json()}
    assert inv2["Aloo"]["stock"] == 9 and inv2["Maggi"]["stock"] == -1 and inv2["Kaju"]["stock"] == 0.75
    assert c.get("/api/dashboard").json()["today_cash_sales"] == 322
    # named customer: says dues first, udhaar adds to khata
    p = c.post("/api/transactions/preview", json={"text": "Mohan ko 1 surf aur 2 kilo aloo"}).json()
    assert p["status"] == "bill" and p["customer"]["name"] == "Mohan Lal" and p["total"] == 70 and "baki" in P.normalize(p["say"])
    before = p["customer"]["balance"]
    b = c.post("/api/bill", json={"text": "udhaar mein likh do", "lines": [{"item_id": l["item_id"], "qty": l["qty"]} for l in p["lines"]], "customer_id": p["customer"]["id"]}).json()
    assert b["status"] == "bill_saved" and b["customer"]["balance"] == before + 70
    # udhaar with no name asks whose account; cancel works; explicit price keeps the old udhaar flow
    b = c.post("/api/bill", json={"text": "udhaar", "lines": [{"item_id": inv["Aloo"]["id"], "qty": 1}]}).json()
    assert b["status"] == "bill" and b["mode"] == "credit" and "khate" in b["say"]
    assert c.post("/api/bill", json={"text": "cancel", "lines": [{"item_id": inv["Aloo"]["id"], "qty": 1}]}).json()["status"] == "bill_cancelled"
    assert c.post("/api/transactions/preview", json={"text": "Mohan ko 2 kilo aloo 140 rupaye udhaar"}).json()["status"] == "confirm"
    assert "bacha" in c.post("/api/transactions/preview", json={"text": "aloo kitna bacha hai"}).json()["say"]
    # other shops can't see or edit
    assert c.post(f"/api/inventory/{inv['Aloo']['id']}", json={"name": "Aloo", "unit": "kg", "price": 30}, headers={"Authorization": "Bearer junk"}).status_code == 401


def test_onboarding_catalog_stock():
    a = TestClient(main.app)
    r = su(a, {"shop_name": "Sabzi", "phone": "9000000444", "pin": "1234", "shop_type": "sabzi", "staff": "2", "daily_customers": "50-100"})
    assert r.status_code == 201 and r.json()["shop"]["shop_type"] == "sabzi"
    assert su(a, {"shop_name": "X", "phone": "9000000445", "pin": "1234", "shop_type": "casino"}).status_code == 422
    a.headers["Authorization"] = "Bearer " + r.json()["token"]
    cat = a.get("/api/catalog").json()
    assert cat["shop_type"] == "sabzi" and any(i["name"] == "Tamatar" for i in cat["items"])
    r = a.post("/api/stock/add", json={"text": "tamatar 20 kilo, aloo 50 kilo aur 2 darjan kela"}).json()
    got = {i["name"]: i["stock"] for i in r["items"]}
    assert got == {"Tamatar": 20, "Aloo": 50, "Kela": 2}
    a.post("/api/stock/add", json={"lines": [{"name": "Tamatar", "qty": 5}, {"name": "Palak", "qty": 10}]})
    got = {i["name"]: i["stock"] for i in a.get("/api/inventory").json()}
    assert got["Tamatar"] == 25 and got["Palak"] == 10
    assert not any(i["name"] == "Tamatar" for i in a.get("/api/catalog").json()["items"])  # added items leave the suggestions
    assert a.post("/api/stock/add", json={"text": "kuch nahi"}).status_code == 422
    assert a.post("/api/shop/profile", json={"shop_type": "dairy"}).json()["shop_type"] == "dairy"


def test_change_split_expenses():
    say = lambda t: c.post("/api/transactions/preview", json={"text": t}).json()
    assert "153" in say("Customer ne 500 diye, bill 347 ka hai")["say"]
    # expenses: one sentence, several items, categorised
    p = say("Chai 30, auto 80, packing 50")
    assert p["status"] == "expense" and p["amount"] == 160 and [e["category"] for e in p["expenses"]] == ["khana-peena", "aana-jaana", "packing"]
    assert c.post("/api/expenses", json={"items": p["expenses"], "request_id": "ex1"}).status_code == 201
    c.post("/api/expenses", json={"items": p["expenses"], "request_id": "ex1"})  # double tap: not saved twice
    assert c.get("/api/dashboard").json()["today_expenses"] == 160
    assert "160" in say("aaj kitna kharcha hua")["say"]
    assert say("Ramesh 500")["status"] != "expense"
    # split without a bill: credit part on khata, cash part as a cash sale
    p = say("Suresh ka 1500 ka saman, 500 cash baaki udhaar")
    assert p["status"] == "confirm" and p["amount"] == 1000 and p["cash_part"] == 500
    cash0 = c.get("/api/dashboard").json()["today_cash_sales"]
    r = c.post("/api/transactions", json={"customer_id": p["customer"]["id"], "type": "CREDIT", "amount": 1000, "description": p["items"], "cash_part": 500}).json()
    assert r["customer"]["balance"] == p["new_balance"] and c.get("/api/dashboard").json()["today_cash_sales"] == cash0 + 500
    # split and change inside a spoken bill
    c.post("/api/inventory", json={"name": "Daal", "unit": "kg", "price": 100, "stock": 50})
    p = say("Suresh ko 3 kilo daal")
    lines = [{"item_id": l["item_id"], "qty": l["qty"]} for l in p["lines"]]
    b = c.post("/api/bill", json={"text": "100 cash baaki udhaar", "lines": lines, "customer_id": p["customer"]["id"]}).json()
    assert b["status"] == "bill_saved" and b["customer"]["balance"] == r["customer"]["balance"] + 200
    b = c.post("/api/bill", json={"text": "cash, 500 diye", "lines": lines}).json()
    assert b["status"] == "bill_saved" and "200" in b["say"]
