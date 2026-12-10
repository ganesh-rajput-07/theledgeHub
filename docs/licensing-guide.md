# Licensing guide: every rule and condition

_The reference for how KnowledgeHub licensing behaves. Updated with each part as it is built. Design and reasons:
[licensing-offline-plan.md](licensing-offline-plan.md)._

**Build status**

| Part | Status |
| --- | --- |
| Licence server: renewal keys, office licences, activation, signed check-ins, admin screens | ✅ Built (this guide, sections 1–7) |
| App on the main computer: stored licence, offline checks, clock protection, lock / export screens | ☐ Next |

> **Until the app part is built**, the product app's `LICENCE_MODE=desktop` still calls the old `/login`
> endpoint, which the licence server no longer has, so desktop mode doesn't work in between. No installer has been
> released, so no customer is affected. The web/Docker version (licensing off) is unaffected.
| Office mode: other PCs through the main computer, pairing | ☐ Planned |
| Data security: encryption, backups, recovery key held by you | ☐ Planned |
| Emails through your SMTP server (Celery) | ☐ Planned |

---

## 1. Words used here

| Word | Meaning |
| --- | --- |
| **Firm** | A customer (a CA office). Has one subscription |
| **Main computer** | The one PC in the firm's office that holds the licence, talks to your server and serves the app to the office's other PCs |
| **Office PC** | Any other computer in that office; it works through the main computer |
| **Renewal key** | A one-time code like `KH-7Q4MX-9XPA2-RTLH8-WD3KE` that you make from a payment and give the firm |
| **Licence** | A file your server signs and the main computer stores; the app checks it offline |
| **Check-in** | The main computer's short, signed call to your server |

## 2. Settings (admin panel → Settings → Licence rules)

| Setting | Default | Range | Effect |
| --- | --- | --- | --- |
| Offline limit | **2 days** | 1–30 | The main computer must check in within this; per-firm override on the firm page |
| Grace days | **2 days** | 0–30 | After the end date the app still works, with a red banner (not for trials) |
| Export-only days | **30 days** | 0–90 | After access ends, the owner can still export their data; nothing else |
| Renewal key valid for | **29 days** | 1–90 | An unused key stops working after this |
| Minimum version allowed | empty | — | Older apps are refused until updated |
| Trial length | 14 days | 1–90 | Default when you start a trial by hand |

## 3. Renewal keys

**How a key is made:** only by you, only from a payment. Firm page → **Record a payment and make key**. The key is
shown **once** on the next page (copy it and send it to the firm). Only a fingerprint (SHA-256) is stored, so nobody,
including you, can see it again; if it's lost, make a **New key** for the same payment.

| Rule | Detail |
| --- | --- |
| Single use | Once redeemed, it never works again, on any computer |
| One firm | A key works only for the firm whose payment made it; another firm's key is "not valid" |
| Expiry | Unused after 29 days → expired |
| When it can be used | Any time while valid, **before or after** the subscription ends |
| Early renewal | Before the end date: the new period starts the day after the current end date (no days lost) |
| Late renewal | After the end date, or after a trial: the new period starts the day it is redeemed |
| Computers | The key carries the number of computers paid for; redeeming sets the subscription to it |
| Price | The per-period price at the time of payment is kept with the key; later price changes don't affect it |
| Typing | Case, spaces and dashes don't matter; `O` is read as `0`, `I`/`L` as `1` |
| Wrong keys | 5 wrong tries per main computer (and per network) in 15 minutes → wait 15 minutes |
| Revoke | Firm page → Renewal keys → **Revoke** (unused keys only, reason required). It stops working at once |
| New key | **New key** on an unused, expired or revoked key: same payment, the old key stops working. Not possible after use |
| Payment record | A payment shows "Starts when its key is entered" until redeemed, then the period it covers |
| Double submit | Refreshing the payment page can't record the same payment twice |

Messages the app shows: *"This renewal key isn't valid"*, *"…has already been used. Each key works once."*,
*"…was cancelled. Please contact support."*, *"…expired on 08 Jan 2027. Please contact support for a new one."*

## 4. The main computer

| Rule | Detail |
| --- | --- |
| Setup | The firm's **owner or an admin** signs in once on the main computer (staff can't) |
| First payment | If the firm isn't active yet, the renewal key is entered during setup |
| One per firm | A second computer is refused: *"Your licence is already set up on 'X'… contact support to move it."* You move it with **Remove** on the firm page |
| Reinstall on the same PC | Allowed (owner signs in again); the old installation stops working |
| Device key | Each installation makes its own Ed25519 key pair; the private half never leaves that PC. Every check-in and key redemption is signed with it |
| Replay | Each signed request carries a counter that must increase; a recorded request is refused |
| Office PCs | The main computer reports its paired PCs at each check-in. Main + office PCs may not exceed the subscription's computers, or the check-in is refused (*"Remove a PC in Settings → Devices"*) |

## 5. The licence and its time windows

A licence is signed with your **licence signing key** (Ed25519, `keys/licence_private.pem`, used for nothing else).
The app has the public key built in and checks the signature, that the licence is for this computer, and these times:

| Window | Calculated as | After it passes |
| --- | --- | --- |
| **Offline until** | check-in time + offline limit (2 days) | The app stops until the main computer connects once |
| **Access until** | end of the last paid day + grace (2 days), at midnight India time | All work stops; export only |
| **Export until** | access until + 30 days | Fully locked; data stays on the computer, never deleted |

Each successful check-in returns a **fresh licence** (new offline window, and any renewal, plan or computer change).
Trials get no grace days.

## 6. Why a licence can be refused

| Code | When | Message in the app |
| --- | --- | --- |
| `no_subscription` | Never paid / key not entered yet | Your subscription isn't active yet. Enter the renewal key you receive after payment |
| `expired` | Past end date + grace | Your subscription ended on … Enter the renewal key you receive after payment |
| `firm_blocked` | You blocked the firm | This account is blocked. Please contact support |
| `computer_blocked` | You blocked the main computer | This computer has been blocked. Contact support |
| `device_limit` | Too many office PCs reported | Your plan allows N computer(s) including the main one… |
| `master_exists` | Setup on a second computer | Your licence is already set up on '…' |
| `not_allowed` | Staff tries to set up | Only the firm's owner or an admin can set up the main computer |
| `update_required` | App older than the minimum version | Please install the latest version |
| `invalid_credentials` / `locked` | Wrong password / 5 wrong passwords (15 min lock) | Wrong email or password / Too many wrong passwords |
| `unknown_computer` / `bad_signature` / `replayed` | Request not from the registered main computer, or reused | Sign in again as the owner |
| `key_invalid` / `key_used` / `key_revoked` / `key_expired` | Renewal key problems | See section 3 |
| `rate_limited` | Too many requests / wrong keys | Try again in 15 minutes |
| `server_not_ready` | Signing key not created on the server | Try again later |

**Blocking** (firm or computer, reason required) takes effect at the next check-in, and at the latest when the
offline limit runs out. The firm can still export its data for the export window.

## 7. App API (licence server)

All under `/api/app/v1`. Errors are `{"code": ..., "message": ...}` with the messages above.

| Endpoint | Body | Notes |
| --- | --- | --- |
| `POST /activate` | `email, password, machine_id, machine_name, app_version, device_key` (base64url, 32 bytes), optional `renewal_key` | Owner/admin only |
| `POST /checkin` | `computer_id, seq, app_version, devices[], last_backup_at, sent_at, signature` | Signed |
| `POST /redeem` | `computer_id, seq, key, signature` | Signed |
| `GET /public-keys` | — | `{"keys": [{"kid", "pem"}]}` |

**Signing:** `signature` = base64url Ed25519 signature, by the device key, of the request body **without**
`signature`, serialised as JSON with sorted keys, no spaces (`separators=(",", ":")`), UTF-8 not escaped. The server
verifies exactly the fields that were sent.

**Success reply** (all three): `licence` (the signed token), `computer_id`, `firm`, `subscription` (plan, ends_on,
status, days_left, trial, computers), `access_until`, `export_until`, `offline_until`, `server_time`,
`latest_version`.

**Licence claims:** `sub` (computer id), `mid` (computer fingerprint), `dev` (device public key), `firm`, `plan`
(code, name, max_users, invoice_limit), `computers`, `ends_on`, `trial`, `iat`, `nbf`, `exp`, `access_until`,
`export_until`, `offline_until` (Unix seconds), `jti`; header `kid` (signing key id). `aud` =
`knowledgehub-office`, `iss` = `knowledgehub-licensing`.

## 8. Your admin panel at a glance

| To… | Where |
| --- | --- |
| Take a payment and give a key | Firm → **Record a payment and make key** → copy the key shown |
| Replace a lost or expired key | Firm → Renewal keys → **New key** |
| Cancel a key | Firm → Renewal keys → **Revoke** (with reason) |
| See the main computer's last check-in, offline deadline, office PCs, last backup | Firm → **Main computer and office PCs** (overdue ones are marked) |
| Change one firm's offline limit | Same panel → Offline limit |
| Stop a computer or the whole firm | Block computer (with reason) / **Block firm** |
| Move the licence to a new main computer | Remove the old one, then the owner sets up the new one |
| Goodwill days or corrections | Firm → Adjust end date or computers (reason required) |
| Free trial | Firm → Start a free trial |

## 9. Keys you must protect

| Key | Where | If lost | If leaked |
| --- | --- | --- | --- |
| Licence signing key | Licence server `keys/licence_private.pem` (+ an offline backup) | Installed licences keep working until they need a refresh; then every firm must be moved to a new key in an app update | Anyone could make licences: replace it at once (new app version with the new public key) |
| Admin password | You | Reset with `python -m app.cli create-admin` on the server | Change it; 2-step sign-in is planned |
