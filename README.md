# BolKhata 📒

Voice-first digital khata for Indian kirana shops. Speak a credit or repayment in Hindi or Hinglish; BolKhata understands it, reads it back, saves it only after you say "haan", and speaks the new balance.

## How it works

![Floorplan of BolKhata: a React browser app (voice assistant, overview, customers, transactions, settings) calls a FastAPI backend (preview parser, save, read endpoints) that stores data in SQLite on a Docker volume](docs/floorplan.svg)

- **Browser (React + Vite + Tailwind):** Chrome Web Speech API listens, SpeechSynthesis talks back. Typing and sample buttons are the fallback.
- **API (FastAPI):** `/preview` parses the sentence and validates it without writing; `/transactions` saves atomically. Balances are always computed on the server.
- **Language:** Profile → Bhasha switches every word in the app and the assistant's replies between Hinglish and English (sent to the API as an `X-Lang` header).
- **Login:** each shop signs up with mobile number + 4–6 digit PIN (hashed, locks for 15 min after 5 wrong tries). The app keeps a signed 30-day token; every API call is scoped to that shop.
- **Data (SQLite / Postgres):** shops, customers, transactions, shop days, notes. SQLite on the `bolkhata-data` Docker volume; Postgres (Neon) when `DATABASE_URL` is set, required on Vercel so data survives.

Flow: tap mic → "Namaste! Aaj kya entry karni hai?" → *"Ramesh ko 250 rupaye ka samaan udhaar diya"* → "Ramesh Kumar ke khate mein 250 rupaye jod doon?" → *"haan"* → "Ho gaya! Ramesh Kumar ka total udhaar ab 750 rupaye hai."

<sub>Map updated 2026-11-28 from the code. Source: docs/floorplan.json</sub>

**Live:** https://bolkhata.ankitjha1405.tech (open in Chrome, allow the microphone)

## Run

```bash
docker compose up --build
```

Open **http://localhost:3000** in Chrome. No `.env` and no API keys needed (`.env.example` lists the optional settings, e.g. `FRONTEND_PORT`). Data persists across restarts; `docker compose down -v` resets to demo data.

Open the app, tap **Naya khata banaiye**, and tick "Sample grahak" to get demo data: 6 customers (Ramesh Kumar ₹500 opening, Suresh Yadav, Sunita Devi, Mohan Lal, Priya Sharma, Rajesh Gupta) with recent entries.

## Hackathon demo (no API keys)

```bash
scripts/demo.sh
```

Builds the app, runs it on this Mac and prints a public **https** link (Cloudflare quick tunnel; the mic needs https). Photos of paper notes are read by the Claude Code CLI on this Mac (its own login), so no `ANTHROPIC_API_KEY` is needed. Uses the local SQLite data, never the production database. Ctrl-C stops it; each run gets a new link.

## Try saying

| Say | Result |
|---|---|
| Ramesh ko 250 rupaye ka samaan udhaar diya | Credit +₹250, confirm, save |
| Suresh ne 200 rupaye wapas diye | Payment −₹200 |
| सुनीता को पांच सौ रुपये उधार दिए | Hindi + number words → Sunita Devi +₹500 |
| Mohan ko dedh hazaar udhaar | ₹1,500 |
| Kamla ko 90 rupaye udhaar | New customer → asks before creating |
| Mohan ka balance kitna hai / kul udhaar kitna hai | Spoken balance answer |
| Ek kilo aloo, ek Maggi, 1 kg kaju, 1 surf | Bill from your **Maal** (stock) list: reads total → "aur kuch?" → say *udhaar* or *cash* |
| Ramesh ko 2 kilo aloo aur ek Rin | Same bill, but first tells Ramesh's dues / advance; *udhaar* adds it to his khata |
| Aloo kitna bacha hai | Stock left |

Then answer **haan / nahi** by voice (or the buttons). Mic blocked or not Chrome? The app shows how to allow it and the sample buttons + text box run the same flow.

## Rules it follows

- Nothing is saved without confirmation; "nahi"/"cancel" discards.
- Missing amount → asks for the amount; missing name → asks who; unclear → asks to repeat; amount ≤ 0 or > ₹10 lakh rejected.
- Similar names (two "Ramesh") → lists them, pick by voice or tap.
- Same customer + amount + type within 5 minutes → duplicate warning before saving.
- Each confirm carries a `request_id`; a double submit returns the first result instead of saving twice.
- Outstanding = opening balance + credit − payments, computed in SQL.

## Features

Dashboard (today's credit and repayments, total outstanding, recent activity) · big voice mic with live transcript · customer list with search, add customer, per-customer ledger · transaction history · Hindi / Hinglish setting (recognition `hi-IN` / `en-IN`). New languages: add an entry in `frontend/src/voice.ts` and keywords in `backend/parser.py`.

**Talk like a real shop (all keyless, no AI API):**
- **Many entries, one breath:** "Mohan ko 200, Suresh ne 500 diye aur Sunita ko dedh sau" → one confirm card, 3 entries.
- **Self-correction:** "Priya ko 500… nahi nahi, 300 udhaar" saves 300.
- **Items, not just money:** "Mohan ne 2 kilo cheeni aur ek Parle-G liya, 140" stores "2 kilo chini ek parle g"; ask "Mohan ne kya kya liya?"
- **WhatsApp reminder + receipt:** "Sunita ko yaad dilao" → ready Hindi message (wa.me link); every save offers a receipt to the customer.
- **Hands-free:** tick Hands-free and say "Bol Khata, Ramesh ko 200 udhaar"; no tap.
- **Closing summary:** "aaj ka hisaab batao" speaks today's totals and the biggest due.
- **Risk flag:** warns before more credit when the balance would cross ₹1,000 with no payment in 30 days.
- **Learns your shop:** misheard "remix"? Say the right name once; next time "remix" means Ramesh.
- **Smarter hearing:** Chrome's top 5 guesses are ranked against your customer list.
- **Offline:** installable app shell; entries spoken without internet are queued and replayed.

## API

`POST /api/auth/signup` · `POST /api/auth/login` · `GET /api/auth/me` · (all below need `Authorization: Bearer <token>`) `GET /api/dashboard` · `GET|POST /api/customers` · `GET /api/customers/{id}` · `POST /api/customers/{id}` (edit name, title, phone, relation) · `POST /api/transactions/preview` · `POST /api/transactions` · `GET /api/transactions`

## Dev

```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest httpx
.venv/bin/pytest -q            # parser + flow tests
.venv/bin/uvicorn main:app --reload
cd ../frontend && npm i && npm run dev   # proxies /api to :8000
```
