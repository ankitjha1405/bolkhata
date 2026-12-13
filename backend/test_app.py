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
c.headers["Authorization"] = "Bearer " + su(c, {"shop_name": "Test", "phone": "9000000001", "pin": "1234", "demo": True}).json()["token"]
RAMESH = next(x["id"] for x in c.get("/api/customers").json() if x["name"] == "Ramesh Kumar")

def test_parser():
    d = P.detect("Ramesh ko 250 rupaye ka samaan udhaar diya")
    assert (d["intent"], d["name"], d["amount"]) == ("CREDIT", "ramesh", 250)
    d = P.detect("रमेश को 250 रुपये का सामान उधार दिया")
    assert (d["intent"], d["name"], d["amount"]) == ("CREDIT", "ramesh", 250), d
    d = P.detect("Suresh ne 100 rupaye wapas diye")
    assert (d["intent"], d["name"], d["amount"]) == ("PAYMENT", "suresh", 100)
    d = P.detect("सुनीता ने पांच सौ रुपये जमा किए")
    assert (d["intent"], d["name"], d["amount"]) == ("PAYMENT", "sunita", 500), d
    assert P.match_customers(d["name"], [{"id": 1, "name": "Sunita Devi"}, {"id": 2, "name": "Suresh"}])[0]["id"] == 1
    assert P.detect("Mohan ko dedh hazaar udhaar")["amount"] == 1500
    assert P.detect("Maine Suresh ko 250 diye the")["intent"] == "CREDIT"
    assert P.detect("Ramesh ne 100 diye")["intent"] == "PAYMENT"
    assert P.detect("Ramesh ne 300 ka samaan udhaar liya")["intent"] == "CREDIT"
    assert P.detect("Ramesh ka balance kitna hai")["intent"] == "QUERY_CUSTOMER"
    assert P.detect("kul udhaar kitna hai")["intent"] == "QUERY_TOTAL"
    assert P.detect("Sharma ji ko 50 udhaar")["name"] == "sharma"
    assert P.yes_no("हाँ जोड़ दो") == "yes" and P.yes_no("nahi cancel karo") == "no"

def test_flow():
    r = c.post("/api/transactions/preview", json={"text": "Ramesh ko 250 rupaye ka samaan udhaar diya"}).json()
    assert r["status"] == "confirm" and r["customer"]["name"] == "Ramesh Kumar" and r["new_balance"] == 750, r
    s = c.post("/api/transactions", json={"customer_id": r["customer"]["id"], "type": "CREDIT", "amount": 250, "request_id": "abc"})
    assert s.status_code == 201 and s.json()["customer"]["balance"] == 750
    again = c.post("/api/transactions", json={"customer_id": r["customer"]["id"], "type": "CREDIT", "amount": 250, "request_id": "abc"}).json()
    assert again["duplicate_submit"] and again["customer"]["balance"] == 750
    assert c.post("/api/transactions/preview", json={"text": "Ramesh ko 250 udhaar"}).json()["duplicate"] is True
    # PRD example: 500 + 250 - 100 = 650
    c.post("/api/transactions", json={"customer_id": r["customer"]["id"], "type": "PAYMENT", "amount": 100})
    assert c.get(f"/api/customers/{r['customer']['id']}").json()["balance"] == 650

def test_edges():
    p = lambda t: c.post("/api/transactions/preview", json={"text": t}).json()["status"]
    assert p("Ramesh ko udhaar diya") == "missing_amount"
    assert p("250 udhaar diya") == "missing_customer"
    assert p("Kamla ko 90 udhaar") == "new_customer"
    assert p("namaste") == "unclear"
    c.post("/api/customers", json={"name": "Ramesh Verma"})
    assert p("Ramesh ko 10 udhaar") == "ambiguous"
    assert c.post("/api/transactions", json={"customer_id": RAMESH, "type": "CREDIT", "amount": -5}).status_code == 422
    n = c.post("/api/transactions", json={"new_customer_name": "kamla", "type": "CREDIT", "amount": 90}).json()
    assert n["customer"]["name"] == "Kamla" and n["customer"]["balance"] == 90


def test_auth_and_isolation():
    a = TestClient(main.app)
    assert a.get("/api/customers").status_code == 401
    assert a.get("/api/customers", headers={"Authorization": "Bearer junk"}).status_code == 401
    assert su(a, {"shop_name": "X", "phone": "9000000001", "pin": "1234"}).status_code == 409
    assert a.post("/api/auth/login", json={"phone": "+91 90000 00001", "pin": "1234"}).status_code == 200
    t = su(a, {"shop_name": "Other", "phone": "9000000009", "pin": "5678"}).json()["token"]
    a.headers["Authorization"] = "Bearer " + t
    assert a.get("/api/customers").json() == [] and a.get("/api/transactions").json() == []
    assert a.get(f"/api/customers/{RAMESH}").status_code == 404  # other shop's customer
    assert a.post("/api/transactions", json={"customer_id": RAMESH, "type": "CREDIT", "amount": 5}).status_code == 404
    assert a.get("/api/dashboard").json()["total_outstanding"] == 0
    for _ in range(5):
        assert a.post("/api/auth/login", json={"phone": "9000000009", "pin": "0000"}).status_code == 401
    assert a.post("/api/auth/login", json={"phone": "9000000009", "pin": "5678"}).status_code == 429  # locked after 5 wrong


def test_edit_customer():
    r = c.post(f"/api/customers/{RAMESH}", json={"name": "ramesh kumar", "title": "Bhaiya", "phone": "9876500001", "relation": "Padosi"})
    assert r.status_code == 200 and (r.json()["title"], r.json()["relation"], r.json()["balance"] > 0) == ("Bhaiya", "Padosi", True)
    assert c.post(f"/api/customers/{RAMESH}", json={"name": ""}).status_code == 422
    other = TestClient(main.app, headers={"Authorization": "Bearer " + su(c, {"shop_name": "Y", "phone": "9000000077", "pin": "1111"}).json()["token"]})
    assert other.post(f"/api/customers/{RAMESH}", json={"name": "Hacked"}).status_code == 404


def test_email_otp():
    a = TestClient(main.app)
    body = {"shop_name": "O", "phone": "9000000055", "pin": "1234", "email": "Otp@Test.in"}
    assert a.post("/api/auth/signup", json={**body, "otp": "123456"}).status_code == 400  # no code requested
    assert a.post("/api/auth/otp", json={"email": "bad"}).status_code == 422
    code = a.post("/api/auth/otp", json={"email": "otp@test.in"}).json()["dev_code"]
    assert a.post("/api/auth/otp", json={"email": "otp@test.in"}).status_code == 429  # resend too soon
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert a.post("/api/auth/signup", json={**body, "otp": wrong}).status_code == 400
    assert a.post("/api/auth/signup", json={**body, "otp": code}).status_code == 400  # locked after 5 wrong
    with main.db() as c2:
        c2.execute("DELETE FROM email_otps")
    code = a.post("/api/auth/otp", json={"email": "otp@test.in"}).json()["dev_code"]
    assert a.post("/api/auth/signup", json={**body, "otp": code}).status_code == 201
    assert a.post("/api/auth/signup", json={**body, "otp": code}).status_code == 409  # used / taken
    assert a.post("/api/auth/otp", json={"email": "otp@test.in"}).status_code == 409  # email taken


def test_tts_off_without_key():
    assert TestClient(main.app).post("/api/tts", json={"text": "नमस्ते"}).status_code == 401
    assert c.post("/api/tts", json={"text": "नमस्ते"}).status_code == 503  # no SARVAM_API_KEY: app falls back to the browser voice


def test_scan_needs_key():
    assert TestClient(main.app).post("/api/scan", json={"image": "x"}).status_code == 401
    assert c.post("/api/scan", json={"image": "x"}).status_code == 503  # no ANTHROPIC_API_KEY
