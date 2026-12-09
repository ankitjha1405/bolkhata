"""Real-world phrasings a shopkeeper says. Each row: text, intent, name prefix, amount."""
import pytest
import parser as P

CASES = [
    ("Ramesh ne 500 ka saman liya", "CREDIT", "ramesh", 500),
    ("Ramesh 500 ka saman le gaya", "CREDIT", "ramesh", 500),
    ("Ramesh ke khate mein 200 likh do", "CREDIT", "ramesh", 200),
    ("Ramesh ke naam 200 likho", "CREDIT", "ramesh", 200),
    ("200 Ramesh ke khate me daal do", "CREDIT", "ramesh", 200),
    ("Ramesh ko 1200 ka maal diya", "CREDIT", "ramesh", 1200),
    ("Suresh ne 300 de diye", "PAYMENT", "suresh", 300),
    ("Suresh ne 300 lautaye", "PAYMENT", "suresh", 300),
    ("Suresh se 300 mil gaye", "PAYMENT", "suresh", 300),
    ("Suresh se 300 aaye", "PAYMENT", "suresh", 300),
    ("Suresh ka 300 aaya", "PAYMENT", "suresh", 300),
    ("Suresh ka payment 300 aaya", "PAYMENT", "suresh", 300),
    ("Suresh ne 300 online bheja", "PAYMENT", "suresh", 300),
    ("Suresh ne gpay kiya 300", "PAYMENT", "suresh", 300),
    ("Sunita ne pura hisaab chukta kar diya 450", "PAYMENT", "sunita", 450),
    ("ढाई सौ रुपये रमेश को उधार", "CREDIT", "ramesh", 250),
    ("Ramesh ko teen sau pachas udhaar", "CREDIT", "ramesh", 350),
    ("Ramesh ko do hazaar paanch sau udhaar", "CREDIT", "ramesh", 2500),
    ("Ramesh ko 2 hazar 500 udhaar", "CREDIT", "ramesh", 2500),
    ("Ramesh ko ढाई हज़ार उधार", "CREDIT", "ramesh", 2500),
    ("Ramesh ko pachchis udhaar", "CREDIT", "ramesh", 25),
    ("Ramesh ko barah sau udhaar", "CREDIT", "ramesh", 1200),
    ("Ramesh ko Rs. 250 udhaar", "CREDIT", "ramesh", 250),
    ("Ramesh ko two fifty udhaar", "CREDIT", "ramesh", 250),
    ("Ramesh ko 250/- udhaar", "CREDIT", "ramesh", 250),
    ("Ramesh ka kitna baki hai", "QUERY_CUSTOMER", "ramesh", None),
    ("Ramesh ka hisaab batao", "QUERY_CUSTOMER", "ramesh", None),
    ("Ramesh pe kitna hai", "QUERY_CUSTOMER", "ramesh", None),
    ("sabka total udhaar", "QUERY_TOTAL", None, None),
    ("Ramesh ko सौ रुपये udhaar", "CREDIT", "ramesh", 100),
    ("ramesh ko 100 udhar de do", "CREDIT", "ramesh", 100),
    ("रमेश जी ने ₹500 का सामान लिया", "CREDIT", "rames", 500),
    ("सुरेश ने 300 रुपए लौटा दिए", "PAYMENT", "sures", 300),
    ("सुरेश से तीन सौ मिले", "PAYMENT", "sures", 300),
]

@pytest.mark.parametrize("text,intent,name,amount", CASES)
def test_phrase(text, intent, name, amount):
    d = P.detect(text)
    assert d["intent"] == intent, d
    assert d["amount"] == amount, d
    if name:
        assert (d["name"] or "").startswith(name), d


def test_best_guess_prefers_known_customer():
    cs = [{"id": 1, "name": "Ramesh Kumar"}]
    assert P.best_guess(["remix ko 250 udhaar", "Ramesh ko 250 udhaar"], cs) == "Ramesh ko 250 udhaar"
    assert P.best_guess(["Ramesh ko 250 udhaar", "Ramesh ko 250 udhaar diya"], cs) == "Ramesh ko 250 udhaar"  # tie keeps top guess
