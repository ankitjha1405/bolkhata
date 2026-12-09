"""Hackathon features: multi-entry, corrections, items, remind, today, risk, receipt, learned aliases."""
import os, tempfile
os.environ["DATABASE_PATH"] = tempfile.mktemp(suffix=".db")
from fastapi.testclient import TestClient
import parser as P, main

c = TestClient(main.app)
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
    s = c.post("/api/transactions", json={"customer_id": 1, "type": "CREDIT", "amount": 90, "description": "2 kilo atta"}).json()
    assert "wa.me" in s["receipt_link"]
    assert "2 kilo atta" in pv("Ramesh ne kya kya liya")["say"]


def test_risk_flag():
    r = pv("Mohan ko 900 udhaar")  # Mohan: no payment in 30 days, balance goes >= 1000
    assert r["risk"] and r["say"].startswith("Savdhaan"), r
    assert pv("Sunita ko 10 udhaar")["risk"] is None  # paid within 30 days


def test_learned_alias():
    assert pv("Remix ko 100 udhaar")["status"] == "new_customer"
    assert c.post("/api/aliases", json={"heard": "remix", "customer_id": 1}).status_code == 201
    r = pv("Remix ko 100 udhaar")
    assert r["status"] == "confirm" and r["customer"]["name"] == "Ramesh Kumar", r
