"""Starter item lists per shop type. Prices are rough suggestions the shop edits; they are not looked up anywhere.
(name, unit, suggested price per unit, other names people say)"""

TYPES = {
    "kirana": ("Kirana / General store", "Kirana / General store"),
    "sabzi": ("Sabzi aur phal", "Vegetables & fruits"),
    "dairy": ("Doodh, dairy aur bakery", "Dairy & bakery"),
    "stationery": ("Stationery", "Stationery"),
    "paan": ("Paan, chai aur snacks", "Paan, tea & snacks"),
    "other": ("Kuch aur", "Something else"),
}

CATALOG = {
    "kirana": [
        ("Aata", "kg", 45, "atta, gehun ka aata"), ("Chawal", "kg", 60, "chaawal, rice"), ("Cheeni", "kg", 45, "chini, shakkar, sugar"),
        ("Toor Daal", "kg", 160, "arhar daal, toor dal"), ("Moong Daal", "kg", 130, "moong dal"), ("Chana Daal", "kg", 100, "chana dal"),
        ("Sarson Tel", "litre", 170, "sarso ka tel, mustard oil"), ("Refined Tel", "litre", 140, "refined, refined oil"),
        ("Namak", "packet", 28, "salt"), ("Haldi", "packet", 20, "turmeric"), ("Mirch Powder", "packet", 25, "laal mirch"),
        ("Chai Patti", "packet", 60, "chai, tea"), ("Maggi", "pc", 14, "maggie, noodles"), ("Parle-G", "pc", 10, "parle g, parle"),
        ("Bread", "pc", 45, "double roti"), ("Anda", "pc", 7, "ande, egg"), ("Doodh", "packet", 33, "milk, doodh packet"),
        ("Surf Excel", "pc", 10, "surf"), ("Rin", "pc", 12, "rin sabun"), ("Lifebuoy", "pc", 35, "lifebuoy sabun"),
        ("Colgate", "pc", 55, "toothpaste, manjan"), ("Aloo", "kg", 30, "aalu, potato"), ("Pyaaz", "kg", 40, "pyaj, onion, kanda"),
        ("Kaju", "kg", 1000, "cashew"), ("Matchbox", "pc", 2, "machis, maachis"), ("Agarbatti", "packet", 20, "agarbatti"),
    ],
    "sabzi": [
        ("Aloo", "kg", 30, "aalu, potato"), ("Pyaaz", "kg", 40, "pyaj, onion, kanda"), ("Tamatar", "kg", 40, "tomato"),
        ("Hari Mirch", "kg", 80, "mirchi, green chilli"), ("Adrak", "kg", 120, "ginger"), ("Lahsun", "kg", 200, "garlic, lasun"),
        ("Gobhi", "pc", 30, "phool gobhi, cauliflower"), ("Patta Gobhi", "pc", 25, "band gobhi, cabbage"), ("Bhindi", "kg", 50, "okra, lady finger"),
        ("Baingan", "kg", 40, "baigan, brinjal"), ("Lauki", "pc", 30, "ghiya, bottle gourd"), ("Palak", "packet", 20, "spinach"),
        ("Dhaniya", "packet", 10, "coriander, dhania"), ("Nimbu", "pc", 5, "lemon, nimboo"), ("Kela", "dozen", 60, "banana, kele"),
        ("Seb", "kg", 150, "apple"), ("Santra", "kg", 80, "orange, narangi"), ("Angoor", "kg", 100, "grapes"),
    ],
    "dairy": [
        ("Doodh", "litre", 66, "milk"), ("Doodh Packet", "packet", 33, "milk packet"), ("Dahi", "kg", 80, "curd, dahi packet"),
        ("Paneer", "kg", 400, "cottage cheese"), ("Makkhan", "packet", 60, "butter, amul butter"), ("Ghee", "litre", 650, "desi ghee"),
        ("Chhaach", "packet", 15, "chaas, buttermilk, lassi"), ("Bread", "pc", 45, "double roti"), ("Bun", "pc", 10, "pav"),
        ("Rusk", "packet", 40, "toast"), ("Cake", "pc", 20, "cake slice"), ("Anda", "pc", 7, "ande, egg"),
    ],
    "stationery": [
        ("Notebook", "pc", 40, "copy, kaapi"), ("Register", "pc", 80, "long book"), ("Pen", "pc", 10, "ball pen, pen"),
        ("Pencil", "pc", 5, "pencil"), ("Rubber", "pc", 5, "eraser"), ("Sharpener", "pc", 5, "chhilni, katar"),
        ("Scale", "pc", 10, "ruler, foot"), ("Gum", "pc", 20, "fevistick, glue"), ("Chart Paper", "pc", 10, "chart"),
        ("A4 Paper", "packet", 300, "a4, rim"), ("Geometry Box", "pc", 80, "compass box"), ("Colour Box", "pc", 50, "crayons, colour"),
    ],
    "paan": [
        ("Chai", "pc", 10, "cutting chai, tea"), ("Coffee", "pc", 20, "coffee"), ("Samosa", "pc", 15, "samose"),
        ("Biscuit", "pc", 10, "parle g, biskit"), ("Namkeen", "packet", 10, "bhujia, kurkure"), ("Chips", "packet", 20, "lays, wafers"),
        ("Cold Drink", "pc", 20, "thanda, coke, pepsi"), ("Paani Bottle", "pc", 20, "water, bisleri"), ("Meetha Paan", "pc", 30, "paan, meetha"),
        ("Toffee", "pc", 1, "chocolate, candy, tofi"), ("Matchbox", "pc", 2, "machis"), ("Mint", "pc", 2, "pass pass, chewing gum"),
    ],
    "other": [],
}


def catalog(shop_type):
    return [{"name": n, "unit": u, "price": p, "aliases": a} for n, u, p, a in CATALOG.get(shop_type or "", [])]
