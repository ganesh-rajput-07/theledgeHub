# Offline-first licensing + vendor admin: plan

_10 Dec 2026. Status: **plan, nothing built yet.** Builds on [licensing-plan.md](licensing-plan.md) (5 Nov), which is
already built (licence server, admin panel, customer website, in-app lease check)._

**Decisions taken (10 Dec):**

| Topic | Decision |
| --- | --- |
| Renewal | **Only with a renewal key** that you generate in the admin panel. No self-service renewal on the website |
| When a key is made | **Only after you record a payment**: the key is generated from the payment record, so every key has a payment behind it |
| Key use | **Single use**: once redeemed it can never be used again, on any computer |
| Who controls it | **Only you** (admin panel). Clients can't create, extend or transfer anything themselves |
| After expiry | **No workaround**: locked for all work until a new key is entered (see 5 for what "no workaround" can and can't mean). **Exporting their data stays available for 30 days** (Excel + original files); nothing else |
| Unused renewal key | **Valid for 29 days** after you generate it, then dead. Can be entered before or after expiry; before expiry it extends from the current end date, so no days are lost |
| Admin team | **Only you.** One admin account, with 2-step sign-in |
| Office setup | **Option A** (3.8): the master PC is the office server; staff PCs are app windows onto it |
| Data security | **Highest priority** on the master: it holds all client data (3.9) |
| Master's offline limit | **2 days** without internet, then every PC locks until the master connects once |
| Grace after the end date | **2 days**, with a red banner; then locked (export-only for 30 days) |
| Staff sign-in | Staff passwords are checked **by the master** (hash kept only on the master), so sign-in works offline |
| Recovery key | **You hold it** (escrow): the master seals its backup key with **your escrow public key**; only your escrow private key, kept **offline** (not on the licence server), can open it. Automatic scheduled backups; overdue backups show in your admin panel |
| Emails | **Your own SMTP server**, sent in the background by **Celery** workers on the licence server |
| Not built | Offline activation (master connects daily anyway); stand-alone laptops |

## 1. What you asked for

> The app works perfectly **even offline**, but **nobody can use it after the licence expires**, and it works only
> **as long as we want**.

So three rules:

| Rule | Meaning |
| --- | --- |
| **Offline works** | After one online activation, the app starts and works with no internet, across restarts, for days |
| **Expiry stops it** | When the subscription (plus any grace) ends, the app stops, even with no internet |
| **You stay in control** | You can extend, block or revoke a firm or a computer from the admin panel; the app obeys at its next contact, and never later than a limit you choose |

## 2. What exists today, and why it doesn't meet these rules

| Built | How it works now | Gap |
| --- | --- | --- |
| Licence server (`licensing/`) | Firms, plans, payments, trials, computers, activity log, customer website, admin panel; 66 tests pass | Not tested in CI; no emails; admin has no 2-step login |
| Lease | Signed (Ed25519), bound to the computer, **24 hours, kept in memory only** | **Every start needs the internet.** That breaks "works offline" |
| In-app check | Every API call needs a lease (`402` otherwise) | Fine, but can be **switched off**: `LICENCE_MODE` is a normal setting, and the public key is a **file path** someone could replace with their own key |
| Users | Password checked online at every start | No offline sign-in |
| Desktop package | Not built (no installer, no compiled backend) | Without packaging, the Python code can simply be edited |

## 3. The design: a stored, signed licence with an offline limit

```mermaid
flowchart LR
    A[First start: sign in online] --> B[Licence server checks firm, plan, seats]
    B -->|signed licence file| C[(Stored on this computer)]
    C --> D{Every start, no internet needed}
    D -->|valid| E[App works]
    D -->|expired, offline limit passed,\nor clock turned back| F[Locked screen]
    E -->|internet available: every few hours| G[Silent check-in]
    G -->|renewed / changed| C
    G -->|revoked or blocked| F
```

### 3.1 The licence file
After an online sign-in, the server returns a **licence** (a signed token, like today's lease) that the app **saves
to disk**:

| Field | Purpose |
| --- | --- |
| `licence_id`, `firm`, `plan`, `computers` | Who and what |
| `mid` | This computer (hash of machine ID + install ID); useless on another PC |
| `valid_until` | Subscription end + grace days: **the hard stop** |
| `offline_until` | Issued time + the firm's **offline allowance** (e.g. 30 days): after this, connect once |
| `issued_at` | Never accept a clock earlier than this |

Signed with the server's private key; the app holds only the public key, **built into the compiled app** (not a
file), so nobody can make or edit a licence. Copying the file to another computer fails the `mid` check.

### 3.2 Every start (offline)
1. Read the licence file, check the signature and this computer.
2. Check the time: `issued_at ≤ now < min(valid_until, offline_until)`.
3. Check the clock wasn't turned back (3.3).
4. Users sign in **locally** (3.4). The app works.

### 3.3 Turning the clock back
Offline, the app can only trust the computer's clock, so it keeps a **"latest time seen"** record, updated every few
minutes, stored in two places (the database and a file), protected with a key tied to this computer. If the clock
is ever **more than 1 hour behind** that record, the app locks with *"Your computer's date and time look wrong.
Correct them, or connect to the internet."* An online check-in clears it.

### 3.4 Signing in offline
At each **online** sign-in the app stores a local password hash (Argon2) for that user. Offline, people sign in with
the same email and password against that hash. The server never sends password hashes. Staff who have never signed
in on this computer need the internet once.

### 3.5 Silent check-in (your control)
Whenever the internet is available (at start, then every 6 hours), the app calls the server in the background:

| Server says | App does |
| --- | --- |
| Renewed, plan or seats changed | Replaces the licence file; banner disappears |
| Nothing changed | Refreshes `offline_until` (another 30 days) |
| **Revoked / firm blocked / computer removed** | Deletes the licence, locks at once |
| No reply | Keeps working until `offline_until` |

**How quickly your decision reaches an offline computer** = the offline allowance. 30 days is friendly for CAs
with poor internet; 7 days gives you tighter control. It's set per firm in the admin panel.

### 3.6 When the licence ends
| Stage | App |
| --- | --- |
| 7, 3, 1 days before | Banner (and email, once emails exist) |
| Grace days (setting, today 0) | Red banner, everything works |
| After grace | **Locked for all work.** Recommended: owner can still **export their data** (Excel + original files) for 30 days (data-protection law and goodwill). Data is never deleted |

### 3.7 Renewal with a key from the admin panel

After expiry (or before, to renew early), **you** decide when the client can continue:

```mermaid
sequenceDiagram
    participant You as You (admin panel)
    participant Client as Client (locked app)
    participant Server as Licence server
    You->>Server: Generate renewal key for firm (period, computers)
    Server-->>You: KH-7Q4M-9XPA-2RTL-H8WD (shown once)
    You->>Client: Send the key (WhatsApp, email, phone)
    Client->>Server: Key + this computer's ID (internet needed once)
    Server->>Server: Check key: exists, unused, not expired, this firm's, not revoked
    Server->>Server: Mark key used, extend subscription
    Server-->>Client: New licence, signed with the server's private key
    Client->>Client: Check signature with the built-in public key, save, unlock
```

| Step | Detail |
| --- | --- |
| **Generate** (admin panel → firm → *Generate renewal key*) | You choose the period (1 month, 12 months, or an end date) and the number of computers; optionally record the payment at the same time. The key is shown **once**, then stored only as a hash (like a password), so even someone who copies the database can't use it |
| **The key** | 20 random characters (about 100 bits) in groups, e.g. `KH-7Q4M-9XPA-2RTL-H8WD`. No 0/O or 1/I mix-ups. **Single use**, tied to that firm, and unusable after e.g. 14 days if not entered |
| **Enter** | The locked app shows *"Your licence ended on … Enter a renewal key"*. Also in Settings, to renew early |
| **Server checks** | Key matches, unused, not expired, same firm as this computer, not revoked by you; computer seats free. Wrong keys are rate-limited (5 tries, then a wait) |
| **New licence** | The subscription is extended; this computer gets a new signed licence immediately. The firm's **other computers** pick up the new licence at their next check-in, with no key needed |
| **Your control** | Every key is listed in the admin panel: created by, for whom, period, used when and on which computer. Unused keys can be **revoked** |

**The two kinds of key are different things:**

| | Renewal key (what you give the client) | Licence signing keys (what protects the licence) |
| --- | --- | --- |
| What | A random one-time code, checked by looking it up on your server | A **private key** on your server that signs licences, and its **public key** built into the app |
| Who can check it | Only your server | The app, offline, with the public key |
| If leaked | One renewal for one firm; you revoke it | Private key: anyone could make licences. Kept only on your server, backed up offline |

Licences use their **own signing key pair**, separate from anything else on the server (e.g. sessions). Each
licence carries the key's ID, so the key pair can be **replaced** later: the app ships with the current and the
next public key, and old licences keep working until they're renewed. One key pair per licence or per client would
not be safer: the app would have to trust whatever public key arrives with the licence, which anyone could fake.

### 3.8 Office mode: one master computer, connected PCs (proposed 10 Dec)

One computer in the office (the **master**) holds the licence and connects to your server **daily**. The office's
other PCs (**connected PCs**) work through it on the office network and never need the internet.

**Option A: the master is the office server (recommended)**

```mermaid
flowchart LR
    S[Your licence server] <-->|daily check-in, internet| M[Master PC: app + database + licence]
    M <-->|office network| P1[Staff PC 1: app window]
    M <-->|office network| P2[Staff PC 2: app window]
    M <-->|office network| P3[Staff laptop: app window]
```

- The full app and the **one shared database** run on the master. Connected PCs install a light app (just the
  window) that opens the master's app over the office network.
- **The licence is checked in one place only.** If the master's licence expires or you revoke it, every connected
  PC stops at the same moment. There is nothing on a staff PC to crack, copy or reset.
- **Seats:** a new PC is added by **pairing**: it shows a code, the owner approves it on the master. The master
  allows only as many PCs as the plan's computer count, and reports the list to your server at each daily check-in,
  so you see every device in the admin panel and can remove one.
- **Bonus:** the whole team works on the same clients and invoices (the roles, workspaces and audit log already
  support this), and there is one place to back up.
- **Limits:** the master must be switched on for others to work, and connected PCs work only inside the office
  network (not from home).

**Option B: each PC has its own copy, the master passes licences on**

- Every PC runs the full app with **its own database**. The master fetches, at its daily check-in, a separate
  signed licence **for each connected PC** from your server and hands it over the office network.
- The master never signs anything itself (only your server can), so a hacked master can't create licences.
- Connected PCs must reach the master at least every day or two, or they lock.
- **Limits:** data is split across PCs (no shared work), every PC has the full program to attack, and 5 PCs mean
  5 databases to back up. Useful only for laptops that work away from the office.

| | Option A: master is the server | Option B: master passes licences |
| --- | --- | --- |
| Internet | Master only, daily | Master only, daily |
| Shared data across the team | Yes | No |
| Expiry or revoke stops all PCs | Immediately | At each PC's next contact (≤ 1–2 days) |
| What can be attacked | Only the master | Every PC |
| Works away from the office | No | Yes, for a day or two |
| Build effort | Lower (the app is already a web app) | Higher |

**Master's offline limit:** 1–2 days (it connects daily, as you described). If its internet is down longer, all
PCs lock until it connects once.

### 3.9 Data security on the master (decided: highest priority)

The master holds every client's invoices, GSTINs, bank details and documents, so it is the most valuable target in
the office. Protection in layers, so one failure doesn't expose the data:

| Threat | Protection |
| --- | --- |
| **Stolen or copied disk / data folder** | Documents, backups and the database files are **encrypted (AES-256)**. The data key is sealed to this Windows installation (Windows DPAPI, machine-bound), so a copied folder or a disk put in another PC can't be read. Setup also checks that **BitLocker** is on and warns if not |
| **Master PC dies** (disk failure, theft) | **Daily encrypted backup** to a folder the owner chooses (USB, OneDrive). Backups are encrypted with a **recovery key** printed once at setup (owner keeps it on paper), so a new master can restore them and nobody else can |
| **Someone on the office Wi-Fi** | The master serves the app **only on the office network**, over **HTTPS** with the master's own certificate; connected PCs pin that certificate when paired, so a fake "master" can't intercept them. The database listens **only inside the master**, never on the network |
| **Unknown device joins** | Pairing needs the **owner's approval on the master**; each paired device has its own key that can be removed at once. Unpaired devices get nothing, not even a sign-in page |
| **Staff seeing too much** | Existing roles (owner / admin / member) and per-client workspaces; every view, change, approval and export goes to the audit log. Exports of everything are owner/admin only |
| **Stolen password** | Lock-out after wrong attempts (exists); **2-step sign-in** option for the owner; sessions expire; owner can sign out all devices |
| **Exposure to the internet** | The master is never reachable from the internet; it only makes outgoing calls to your licence server (licence data only, **never client data**) and for updates |
| **Tampered update** | Updates are signed by you; the app installs only signed ones |
| **Secrets on disk** (session signing key, database password, data key) | Generated per install, sealed with DPAPI, never in plain-text settings files |

**Honest limit:** someone who has **the owner's Windows login on the master itself** can read what the owner can
read; encryption protects data at rest and in transit, not against a signed-in person at the keyboard. Strong
Windows passwords and screen lock are part of the setup checklist.

## 4. Vendor admin panel: what to add

The panel at `/admin` already has firms, plans, payments, trials, end-date adjustments, firm blocking, computers,
settings and an activity log. To add:

| Feature | Why |
| --- | --- |
| **Renewal keys** (3.7): generate (period, computers, valid-for days), list with status (unused / used / expired / revoked), revoke | How clients continue after expiry |
| **Offline allowance per firm** (default from settings) | Your control knob from 3.5 |
| **Revoke licence now** (firm or one computer), with reason | Kill switch, applied at next check-in |
| **Computers list**: last check-in, licence valid until, offline until, app version, clock-problem reports | See who is offline and for how long |
| **Overdue check-ins** on the dashboard | Computers silent longer than their allowance |
| **Offline activation** (optional): app shows a request code → you generate a licence file → customer imports it | For offices with no internet at all |
| **2-step sign-in (TOTP) for admins** + admin roles (owner / support, support can't change prices or revoke) | The admin panel is the master key to your income |
| **Signing-key backup and rotation** (app trusts current + next key) | Losing or leaking the key is the worst failure |
| **Emails**: payment received, 7/3/1-day reminders, expired, new computer | Promised in the old plan, not built |
| **Licence server in CI** (tests, lint, dependency audit) | 66 tests exist but never run automatically |

## 5. "No way to break it": what is guaranteed, and what isn't

**Every ordinary workaround is blocked by design.** None of these can extend or restore an expired licence:

| Attempt | Result |
| --- | --- |
| Change the Windows date or time | Detected (3.3): locked with "date and time look wrong" |
| Reinstall the app, or delete its data folder | No licence on the new install: needs a new key |
| Copy the licence file, or the whole install, to another PC | Wrong computer: rejected |
| Edit the licence file | Signature fails: rejected |
| Reuse an old renewal key, or another firm's key | Rejected by the server (used / wrong firm) |
| Guess a key | ~100-bit random keys, 5 tries then a wait: practically impossible |
| Block the internet to avoid a revoke | Works only until the offline limit, then locked |
| Edit a settings file to turn licensing off | Impossible: licensing is always on in the installed build, key compiled in |

**The honest limit:** an app that works **offline** runs entirely on the client's computer, so in theory a skilled
programmer could reverse-engineer the compiled program and remove the check. No offline software in the world is
immune to this (Windows, Adobe and Tally included). What we do is make that **far more expensive than paying**:

How the installed app is built to make cheating harder than paying:

| Step | Stops |
| --- | --- |
| Build with licensing **always on** (no `LICENCE_MODE` switch in the installed app) | Turning the check off in a settings file |
| Public key **compiled in**, not a file | Swapping in your own key to forge licences |
| Backend compiled to machine code (Nuitka), no `.py` files shipped | Casual editing |
| Check on every API call (already built) + at start | Skipping the sign-in screen |
| Machine binding + seat limits (built) | Copying the install to other PCs |
| Clock record (3.3) | Turning the date back |
| Licence checked in **several independent places** (start-up, API, database layer, export), not one function | Removing a single check |
| Integrity self-check of the program files, signed installer (code-signing certificate) | Patched copies spreading |
| Check-ins report the app's integrity and version; you see unusual computers in the admin panel | Cracked installs going unnoticed |

**The only absolute guarantee** would be to keep one essential step on your server (for example, every extraction
goes through it). That makes the app **online-only**, the opposite of "works offline". Recommended: offline with
the protections above, which stop everyone except a determined reverse-engineer.

The web/SaaS version (Docker) stays as it is: no licence, accounts on the server.

## 6. Phases

| Phase | Work | Size |
| --- | --- | --- |
| **A. Offline licence core** | Server: licence + check-in endpoints, `offline_until`, revoke. App: stored licence, start-up check, clock record, offline sign-in, background check-in, locked and "date wrong" screens. Tests for each rule (forged, copied, expired, offline limit, clock back, revoked) | ~1 week |
| **A2. Renewal keys** | Server: key table (hashed), generate / redeem / revoke, rate limits. App: "Enter renewal key" on the locked screen and in Settings. Tests: wrong, reused, expired, other firm's, revoked key | ~3 days |
| **B. Admin panel** | Renewal keys screen, offline allowance, revoke, computer check-in view, overdue list, 2-step admin sign-in, admin roles, licence server in CI | ~4–5 days |
| **A3. Office mode** (3.8, option A) | Master serves the app on the office network (HTTPS, office network only), pairing with owner approval, seat limit on the master, device list sent at check-in, light app for connected PCs | ~1 week |
| **A4. Data security** (3.9) | Encrypted documents and backups, DPAPI-sealed keys, recovery key, BitLocker check, HTTPS with pinned certificate on the office network, device keys, owner 2-step sign-in. Tests for each protection | ~1–1.5 weeks |
| **C. Expiry experience** | Reminder banners, grace, export-only mode, emails (needs an email provider) | ~3–4 days |
| **D. Hardening** | Licensing always on in the desktop build, key compiled in, key rotation; Nuitka build (part of the Windows installer work) | with the installer |
| **E. Optional** | Offline activation by request code | ~2 days |

Phase A first: it's what makes "works offline, stops at expiry" true.

## 7. Open questions

None: all decided on 10 Dec (see the table at the top).
