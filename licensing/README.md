# KnowledgeHub licence server

The online side of licensing, one FastAPI service:

| Part | URL | For |
| --- | --- | --- |
| Customer website | `/` | Pricing, register, pay instructions, "I have paid", download, computers, team, password |
| Admin panel | `/admin` | You: plans and prices, firms, payments, trials, computers, logins, settings, activity log |
| App API | `/api/app/v1/...` | The firm's main computer: activate, signed check-ins, renewal keys → signed office licence |

Design: [`docs/licensing-plan.md`](../docs/licensing-plan.md).

## Run it locally

```bash
cd licensing
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements-dev.txt
cp .env.example .env                       # uses the dev Postgres on :5433, database "licensing"
docker exec knowledgehub-db psql -U knowledgehub -c "CREATE DATABASE licensing"   # once
.venv/bin/alembic upgrade head
.venv/bin/python -m app.cli create-admin you@example.com "Your Name"            # asks for a password
.venv/bin/python -m app.cli generate-keys                                       # once: licence signing key
.venv/bin/uvicorn app.main:app --port 8002
```

Website: http://localhost:8002 · Admin: http://localhost:8002/admin. The same `create-admin` command resets a
forgotten admin password.

**The signing key (`keys/licence_private.pem`) is the most important secret you have.** Anyone with it can create
licences. Never commit it (it's in `.gitignore`), back it up offline, and keep the printed public key: it is
built into the app. Replacing the key means shipping an app update with the new public key.

## How a customer gets going

1. Registers on `/register` (chooses a plan) → firm is **Pending payment**; their account page shows the amount
   incl. GST, your UPI/bank details and their `KH-` reference.
2. Pays, then clicks **I have paid** with the UTR → it appears on your admin dashboard under *Customers say they've
   paid*.
3. You check the UTR in your bank app → **Check & activate** (form is pre-filled) → **Record payment and make key**.
   The page shows a **renewal key** once: send it to the firm.
4. They install the app on their office's **main computer**, sign in as the owner and enter the key. The paid period
   starts then; the main computer gets a signed licence and works offline.

Every rule (keys, time windows, refusals, blocking): **[docs/licensing-guide.md](../docs/licensing-guide.md)**.

## Daily use

| I want to… | Where |
| --- | --- |
| Change a price or computer limit | **Plans & prices → Edit**. Applies to new sales and renewals; firms keep the price they paid for |
| Stop selling a plan | Edit → untick **On sale** (existing firms keep it) |
| Private deal for one firm | New plan, untick **Show on the website pricing page** |
| Take a payment (first time or renewal) | **Firms →** firm **→ Record a payment and make key** → send the key shown |
| Lost or expired key | Firm → Renewal keys → **New key** (same payment) |
| Give a trial / goodwill days / fix a mistake | Firm page → **Start a free trial** / **Adjust end date or computers** (reason required) |
| Stop a firm or a computer | Firm page → **Block firm** / block the main computer (reason required) |
| Monthly figures for your CA | **Payments →** month **→ Download CSV** |
| UPI ID, bank details, GST %, grace days, offline limit, key validity, export window | **Settings** |
| Who changed what | **Activity log** (every sign-in, price change, payment, key, block, correction) |

## App API (contract for the main computer)

`POST /api/app/v1/activate` (owner/admin password + the computer's device key, optional renewal key),
`POST /api/app/v1/checkin` and `POST /api/app/v1/redeem` (signed by the device key), `GET /api/app/v1/public-keys`.
Bodies, signing, replies, licence claims and every refusal code: [docs/licensing-guide.md](../docs/licensing-guide.md)
section 7.

## Tests

```bash
.venv/bin/python -m pytest      # uses a separate licensing_test database
.venv/bin/ruff check .
```

## Production notes

- Serve behind HTTPS (e.g. Caddy) and keep `COOKIE_SECURE=true`. Run uvicorn with `--proxy-headers
  --forwarded-allow-ips=127.0.0.1` so the same-origin check sees `https`.
- Set `PUBLIC_URL` to your real address (used in messages such as "Renew at …").
- Use a strong, unique admin password; 5 wrong attempts lock the account for 15 minutes.
- Rate limits for sign-ups and app logins are kept in memory, so run a single worker (or move them to Redis
  before scaling out).
- Password reset by email isn't built yet: customers contact you, and you set a new password in the firm's
  *Logins* panel (this also unlocks a locked account).
- Back up the database daily: it is your record of who paid.
