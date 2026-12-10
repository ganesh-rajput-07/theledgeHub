# Licensing guide: every rule and condition

_The reference for how KnowledgeHub licensing behaves. Updated with each part as it is built. Design and reasons:
[licensing-offline-plan.md](licensing-offline-plan.md)._

**Build status**

| Part | Status |
| --- | --- |
| Licence server: renewal keys, office licences, activation, signed check-ins, admin screens | ✅ Built (this guide, sections 1–7) |
| App on the main computer: stored licence, offline checks, clock protection, lock / export screens | ✅ Built (section 10) |

## Before releasing an installer (must do)

| # | Task | Why | Status |
| --- | --- | --- | --- |
| 1 | On the **production** licence server run `python -m app.cli generate-keys`, back up `keys/licence_private.pem` offline, and paste the printed public key into `backend/app/licensing/keys.py` → `TRUSTED_KEYS`, under its key id (`GET /api/app/v1/public-keys` shows the id) | In production the app trusts **only** keys built into the program; without this, the installed app accepts no licence at all (every computer stays on "Set up") | ☐ |
| 2 | Test the Windows-only parts **on a real Windows PC** (list below) | They can't run on the Linux development machine, so they have no automated test yet | ☐ |
| 3 | Build with `LICENCE_MODE=desktop`, `APP_ENV=production` and the frontend with `NEXT_PUBLIC_LICENCE_MODE=desktop`, and make these fixed in the installed build (not editable settings) | Otherwise the licence check could be switched off in a settings file (plan section 5) | ☐ with the installer |

**Windows checks for task 2** (on a Windows 10/11 PC, app installed as it will be shipped):

1. **Sealed device key**: set up the app; `…\storage\licence\device.key` exists and starts with `KHS1` (Windows-sealed,
   not readable as plain text).
2. **Copy to another PC fails**: copy the whole data folder to a second Windows PC and start the app there: it must
   show **Set up** (the copied key and licence are useless on that machine).
3. **Reinstall on the same PC**: reinstall; the owner sets it up again; the old installation's check-ins are refused.
4. **Clock turned back**: use the app, then set the Windows date one day back: the app shows "date and time look
   wrong" and allows nothing; set the date right: it works again.
5. **Clock copies**: both `…\storage\licence\clock` and `%USERPROFILE%\.knowledgehub\clock` exist; delete or replace
   one with an older copy and turn the clock back: still detected (the other copy counts).
6. **Offline**: disconnect the internet: the app keeps working; after the offline limit (set it to 1 day on the
   firm to test faster) it switches to view and export only; reconnect: back to normal within 15 minutes or with
   **Check now**.
7. **Machine ID**: `HKLM\SOFTWARE\Microsoft\Cryptography\MachineGuid` is read (the computer appears once in your
   admin panel with its Windows computer name).
8. **Sleep / hibernate** for longer than the offline limit, wake up: the offline limit is applied correctly.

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

## 10. The app on the main computer

### 10.1 Setting up
1. Install, open the app: it shows **Set up this main computer**.
2. The owner (or an admin) enters their website email and password, and the **renewal key** if the firm isn't
   active yet. Internet is needed for these few seconds.
3. The app creates its own **device key** (sealed to this Windows installation), the server registers it and returns
   the licence, which the app stores. The owner's **local account** is created with the same password, so signing
   in works offline from then on.

### 10.2 What the app allows, at every request (no internet needed)

| State | When | Allowed |
| --- | --- | --- |
| `setup` | Not set up, or the stored licence isn't genuine / for this computer / for this installation | Only set-up and the licence screen |
| `active` | Paid, checked in within the offline limit | Everything |
| `grace` | Past the paid end date, within grace days | Everything, red banner: *enter a renewal key* |
| `offline` | No check-in for longer than the offline limit (2 days) | View and export only, until it connects |
| `refused` | The last check-in was refused (blocked, expired, not paid, too many PCs, update needed) | View and export only, until a check-in or key succeeds |
| `expired` | Past end date + grace | View and export only, for 30 days |
| `locked` | Past the export window | Nothing; data stays on the computer |
| `clock_wrong` | The computer's clock is more than 1 hour behind the latest time the app has seen, or before the licence was issued | Nothing, until the clock is corrected |

"View and export" = every reading request (documents, review data, Excel/CSV/JSON export, file downloads); any
change (upload, edit, approve, AI questions) is refused with the reason. Sign-in, sign-out and the licence screen
always work. Banners warn 24 hours before the offline limit and 7 days before the end date.

### 10.3 Check-ins
- Automatically **10 seconds after start**, then **every 6 hours**; every **15 minutes** if the last one failed or
  less than 24 hours of offline time remain. **Check now** on the licence screen does it at once.
- Each is signed by the device key with a counter that always increases (the stored one + 1, or the time in
  milliseconds if higher, so a restored older state file still works).
- Replies: new licence → stored, any refusal cleared · blocked / expired / not paid / too many PCs / update needed →
  stored as `refused` · computer unknown (you removed it) or device key not accepted → licence removed, owner sets
  up again · counter already used → moved past and sent once more · no answer → nothing changes.

### 10.4 Renewal keys in the app
Licence screen → **Renewal key** → **Renew** (owner or admin, signed in). Works in any state except `clock_wrong`;
the new licence applies immediately.

### 10.5 Clock protection
The app records the latest time it has seen (at most once a minute while in use, and the server's time at each
check-in) in **two sealed, tamper-evident copies**: `<storage>/licence/clock` and `LICENCE_CLOCK_MIRROR` (default
`~/.knowledgehub/clock`). It trusts the later one; an edited copy counts as missing.

### 10.6 Files on the main computer (`<storage>/licence/`)

| File | Content | Protection |
| --- | --- | --- |
| `device.key` | This installation's private key | Sealed with Windows DPAPI (machine scope): useless on another PC |
| `state.json` | The signed licence, computer id, counter, last refusal | The licence is signed by your server; editing it breaks the signature |
| `clock` | Latest time seen | Sealed + HMAC with the device key |

### 10.7 Trusted keys
The licence server's public key is **built into the program** (`backend/app/licensing/keys.py`, `TRUSTED_KEYS`).
`LICENCE_PUBLIC_KEY_FILE` works only outside production (development, tests). Before building the installer:
run `python -m app.cli generate-keys` on the real licence server and paste the public key there, under its key id
(`GET /api/app/v1/public-keys` shows it).

### 10.8 Tested
Backend tests (`tests/integration/test_desktop_licence.py`, with a fake server that checks signatures exactly like
the real one) cover every state above, sign-in offline, block and unblock, removed computer, reused counter,
renewal keys, forged / other-computer / other-installation licences, clock turned back, an edited clock copy, and
production ignoring key files. Also run end to end against the real licence server (10 Dec 2026): set-up with a
key, key reuse refused, local sign-in, signed check-in, firm blocked → view-only, unblocked, renewed with a new key.
