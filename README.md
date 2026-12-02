# HomeCuras — Caregiving Marketplace (SaaS)

A production-structured Django platform where **care receivers** post needs and
**carers** (nurses, physiotherapists, caregivers, …) respond — with real-time
chat, secure Stripe payments, and async notifications.

> **Designed to run instantly.** Out of the box it uses SQLite, an in-memory
> channel layer, eager Celery, and Stripe **mock mode** — so you can try the
> *entire* flow (including chat, payments, and notifications) with zero external
> services. Flip the flags in `.env` to switch to PostgreSQL + Redis + real Stripe.

---

## ✨ Features

| Area | What's included |
|------|-----------------|
| **Auth** | Custom `CustomUser` (email login), JWT (`/api/.../login`), roles: `carer` / `receiver` |
| **Carers** | Profile: category, experience, **online/offline availability**, per-request quotes, rating aggregation |
| **Requests** | Receivers post care requests; carers see matching ones |
| **Booking** | Lifecycle: Pending → Accepted → Completed / Cancelled / Rejected |
| **Payments** | Pluggable provider — mock / Stripe / **Safepay** (PKR) — escrow enforced at the app level, configurable platform fee (default 85% to carer), `Payment` + `Transaction` models, webhooks |
| **Chat** | Django Channels WebSockets, one `ChatRoom` per booking, persisted `Message`s |
| **Notifications** | In-app (`Notification`) + email via Celery, fired on booking / message / payment / review events, live unread badge |
| **API** | DRF endpoints for every feature + rate limiting |
| **UI** | Bootstrap 5, soft modern design, role-based dashboards |

### Apps
`accounts` (users) · `care` (profiles, requests, bookings, reviews) · `payments` · `chat` · `notifications`

### Models
`CustomUser, CarerProfile, CareRequest, Booking, Review, Payment, Transaction, ChatRoom, Message, Notification`

---

## 🚀 Quick start (zero external services)

```bash
# 1. Install deps
pip install -r requirements.txt

# 2. (optional) copy env — defaults are fine without it
cp .env.example .env

# 3. Migrate
python manage.py migrate

# 4. Seed demo data (creates superuser + sample carers/requests)
python seed_data.py

# 5. Run with Daphne (ASGI — required for WebSocket chat)
daphne -b 127.0.0.1 -p 8000 homecuras.asgi:application
#   …or the classic dev server (also serves ASGI in Django 5):
#   python manage.py runserver
```

Open <http://127.0.0.1:8000>.

### Demo logins (password for all sample users: `Test@1234`)
| Role | Email |
|------|-------|
| Admin | `admin@homecuras.com` / `Admin@1234` |
| Receiver | `receiver@test.com` |
| Nurse | `nurse@test.com` |
| Physio | `physio@test.com` |

---

## 🏭 Production mode (PostgreSQL + Redis + Celery + Stripe)

Set in `.env`:

```env
USE_POSTGRES=True
USE_REDIS=True
STRIPE_SECRET_KEY=sk_test_...
STRIPE_PUBLISHABLE_KEY=pk_test_...
STRIPE_WEBHOOK_SECRET=whsec_...
```

Then run the three processes:

```bash
# Web (ASGI)
daphne -b 0.0.0.0 -p 8000 homecuras.asgi:application

# Celery worker (emails, notification dispatch, payment confirmation)
celery -A homecuras worker -l info

# Redis (broker + channel layer) — must be running
redis-server
```

### Stripe webhook (local testing)
```bash
stripe listen --forward-to localhost:8000/api/payments/webhook/
```

---

## 🇵🇰 Using Safepay instead (Pakistani gateway)

[Safepay](https://getsafepay.com) is a Pakistan-based payments provider — unlike Stripe, it can
actually settle to a Pakistani bank account. This project ships a full Safepay
integration behind the same `Payment`/`Transaction` models, built directly from
Safepay's official Node.js SDK source (no official Python SDK exists).

1. Sign up for a **free sandbox account** at getsafepay.com and grab your
   `merchant_api_key` and `secret_key` (Developers → API Keys).
2. Set in `.env`:
   ```env
   PAYMENT_PROVIDER=safepay
   SITE_URL=https://your-public-domain.example      # must be a real HTTPS URL Safepay can redirect to
   SAFEPAY_ENVIRONMENT=sandbox
   SAFEPAY_API_KEY=pk_sandbox_...
   SAFEPAY_SECRET_KEY=sk_sandbox_...
   SAFEPAY_WEBHOOK_SECRET=...                        # from Developers > Endpoints > View shared secret
   CURRENCY=PKR
   ```
3. In your **Sandbox Dashboard → Developers → Endpoints**, add a webhook pointing to:
   `https://your-public-domain.example/api/payments/webhook/safepay/`
   and subscribe to `payment.succeeded`, `payment.failed`, `payment.refunded`.
4. Checkout now shows a **"Pay with Safepay"** button that sends the patient to
   Safepay's hosted checkout page, then back to `/payments/safepay/return/<id>/`.

**How the money actually moves:** Safepay's Express Checkout captures the full
amount immediately — there's no Stripe-style "authorize now, capture later"
hold. So the escrow (holding 85% until the visit is marked complete) is
enforced by HomeCuras itself: the payout `Transaction` row — and any real bank
transfer to the carer's IBAN — is only created once the receiver clicks
**Mark Care Completed**, even though Safepay already settled the charge to
HomeCuras's own account. Disbursing that 85% to the carer's IBAN is a manual
bank transfer (or a batch payout job you build later) — Safepay doesn't
auto-split payments to third-party accounts.

> ⚠️ A couple of Safepay's request/response field names (e.g. exact `refund`/`void`
> payloads) were reconstructed from their public SDK source rather than a live
> sandbox call. Test the full flow in sandbox before going live, and check
> `payments/safepay_client.py` against your dashboard if anything 400s.

---

## 🐳 Docker

```bash
docker compose up --build
docker compose exec web python manage.py migrate
docker compose exec web python seed_data.py
```
Brings up `web` (Daphne), `celery`, `db` (Postgres), `redis`.

---

## 🚀 Deploying (Render or Railway — not Vercel)

WebSockets (chat, live tracking, real-time quotes) need a real long-lived
process — this app **cannot** run on serverless platforms like Vercel, which
kill connections between requests and use a read-only filesystem (breaks
SQLite writes entirely). Render and Railway both run Daphne as a persistent
process via this repo's `Dockerfile`, so everything works as built.

### Option A — Render

Render's free Postgres/Redis don't auto-inject connection strings the way
Railway's do — you copy-paste them once, which only takes an extra minute.

1. **Push this repo to GitHub**, then in Render: **New + → Web Service** →
   connect the repo. Render auto-detects the `Dockerfile`.
2. **New + → PostgreSQL** (free tier is fine). Once created, copy its
   **Internal Database URL**.
3. **New + → Key Value** (Render's Redis-compatible store — it's no longer
   called "Redis" in their dashboard). Copy its **Internal Connection String**.
4. Back on the web service, set these environment variables:
   ```env
   SECRET_KEY=<generate a real random value>
   DEBUG=False
   ALLOWED_HOSTS=<your-app>.onrender.com
   CSRF_TRUSTED_ORIGINS=https://<your-app>.onrender.com
   DATABASE_URL=<paste the Postgres Internal Database URL>
   REDIS_URL=<paste the Key Value Internal Connection String>
   USE_REDIS=True
   PAYMENT_PROVIDER=mock   # or stripe / safepay with real keys
   ```
   (No `PORT` variable needed — the Dockerfile already defaults to Render's
   expected port, 10000.)
5. Deploy. On every start the container automatically runs
   `python manage.py migrate` before launching Daphne, and static files are
   served via WhiteNoise — both work correctly with `DEBUG=False`.
6. (Optional) add a second **Background Worker** service from the same repo
   for Celery, with start command: `celery -A homecuras worker -l info`.

> ⚠️ Render's **free** web services spin down after 15 minutes of inactivity
> and cold-start on the next request — any open WebSocket connections (chat,
> live tracking) drop when that happens. Fine for testing; upgrade to a paid
> instance before relying on real-time features in production.

### Option B — Railway

Railway's Postgres/Redis plugins auto-inject `DATABASE_URL`/`REDIS_URL` (no
manual copy-paste), and it auto-injects `PORT` too:

1. **New Project → Deploy from GitHub repo** — auto-detects the `Dockerfile`.
2. **Add a Postgres plugin** and a **Redis plugin** (New → Database, twice).
3. Set the same env vars as above, minus `DATABASE_URL`/`REDIS_URL`/`PORT`
   (Railway injects those automatically).
4. Deploy.

> This exact flow — fresh Postgres, `DATABASE_URL`, migrate-on-start,
> WhiteNoise static files — was verified locally in Docker end-to-end,
> including successfully registering a new user (the failure mode this
> section exists to fix).

---

## 🔌 Key API endpoints

| Method | Endpoint | Purpose |
|--------|----------|---------|
| POST | `/api/accounts/register/` | Register |
| POST | `/api/accounts/login/` | JWT login |
| GET  | `/api/care/carers/` | List/search carers (`?category=&availability=&search=`) |
| GET/POST | `/api/care/requests/` | Care requests |
| GET | `/api/care/requests/{id}/matched-carers/` | Matched carers (rating-sorted) |
| GET/POST | `/api/care/bookings/` | Bookings |
| POST | `/api/payments/create-intent/` | Create Stripe PaymentIntent |
| POST | `/api/payments/webhook/` | Stripe webhook |
| GET/POST | `/api/chat/rooms/{id}/messages/` | Chat messages |
| WS | `ws://host/ws/chat/{room_id}/` | Real-time chat socket |
| GET | `/api/notifications/` | Notifications |

---

## 🔐 Security
JWT-protected APIs · DRF throttling (anon/user) · CSRF on HTML forms ·
secrets via environment variables · Stripe signature-verified webhook ·
WebSocket auth + participant authorization · `AllowedHostsOriginValidator`.
