# TaskFlow 1.5 | Team planning and meeting capture


A full-stack web application for teams to plan, assign and track work: **several workspaces**, a **live Kanban board
with your own columns and WIP limits** that **keeps working without internet**, **custom fields**, **automation rules
with several conditions and actions (also on a schedule)**, **task templates**, **saved views**, **sprints**, a
**Gantt chart**, a **REST API with personal keys, an OpenAPI file and ready clients**, **signed webhooks**, **share
links with notes and tags**, **embeddable boards**, **dynamic QR codes**, **due dates written into Google Calendar and
Outlook**, **SCIM 2.0** for company directories, **sign in with Google, Microsoft, Apple, Facebook, Yandex or GitHub**,
**Slack and Telegram messages with retries**, a **weekly administrator report**, **dark mode**, a **command palette**,
**Web Push**, a **resume builder** with server-made PDF, **7 languages** — and a **back office where the site
administrator manages everything**.

Built with **Python, Flask, PostgreSQL / SQLite, Jinja2, WebSocket (flask-sock), PostgreSQL LISTEN/NOTIFY, OpenID Connect
and OAuth 2, SCIM 2.0, OpenAPI 3, AWS Signature V4 (S3), Web Push and Fernet (cryptography), segno (QR), reportlab, Babel,
Pillow, Service Worker, HTML, CSS and JavaScript**.

**Live demo:** https://michel-taskflow.fly.dev/ ·
**My public resume made with TaskFlow:** `/r/jean-michel-mujyambere` (PDF: `/r/jean-michel-mujyambere/resume.pdf`)

> This started as a console program (HyperionDev Software Engineering Bootcamp capstone), was rebuilt as a web app
> and extended step by step. The improved console version is still in `console_version/`.
> **Demo data:** built around my real portfolio — Yo Delivery, PyBank, TaskFlow, CalcWise, my Master's studies at
> Siberian Federal University and my certifications. The teammates and companies are fictional.

## TaskFlow 1.5

![TaskFlow board with the two capture tools](screenshots/v5/board-en-1200.png)

| Where | What changed |
| --- | --- |
| Board | Scan a photo or review meeting actions in one editable preview. Repeated submissions return the original task IDs. |
| Task editor | See similar titles before saving. For a repeating task, select people in rotation order. |
| Task page | Export files as a PDF, summarize a thread after five comments and log Pomodoro sessions. |
| Reports | Compare checklist and time-based estimates with earlier methods. The weekly email includes key highlights. |

[Project report (PDF)](docs/TaskFlow_Project_Report.pdf) · [Editable report](docs/TaskFlow_Project_Report.docx) · [Schema](docs/diagrams/schema.svg)

### From a board photo to tasks

1. Open the board and choose **Scan Whiteboard / Sticky Notes**. Select a PNG, JPEG or WebP photo.
2. Choose the OCR language and set the column for each color. Preview and edit the detected titles.
3. Remove any extra rows and choose **Create tasks**. The batch saves together. Required custom fields need the full editor.

OpenCV and Tesseract run locally. OCR includes English, French and Russian. Images and microphone audio stay on the device.
Meeting preview sends **transcript text** to TaskFlow for processing. Local dictation depends on browser and language pack support.
The TXT, SRT and VTT paths work without a microphone. The limits are 40,000 characters and 30 tasks per preview.

![Two notes detected in the browser](screenshots/v5/scan-en-1200.png)

### Working on a task

The Pomodoro timer defaults to 25 minutes of work, a 5-minute break and a 15-minute break after four rounds.
The server verifies elapsed time before logging a completed block. Reopen the same task after closing a tab to finish a pending block.
Breaks and cancelled blocks add no minutes. The browser keeps the break count for the current page.

The PDF bundle has a cover, file list, image and document pages, and text or CSV output. Office and archive files are embedded.
The route limits input to 40 MB and output to 150 pages. PDF pages are rasterized. Readers may hide embedded files.

![Meeting preview](screenshots/v5/meeting-en-1200.png)

| Phone layout | Task page | Estimates |
| --- | --- | --- |
| ![Arabic meeting form](screenshots/v5/meeting-ar-390.png) | ![Focus](screenshots/v5/focus-en-390.png) | ![Model comparison](screenshots/v5/estimate-en-390.png) |

### Release checks

The demo benchmark answered 11 of 21 tasks. The new estimate had 28% mean absolute percentage error. The earlier speed-adjusted method had 25%.
Use local project results to decide how much weight to give the suggested times.

The browser checks covered 49 mobile layouts and 63 axe-core states. See [check logs](docs/checks/) for details. The route crawl checked 4,543 local requests with four access levels and seven languages.
Use `/healthz` or `/status` to check the installed version. Neither endpoint confirms that a provider is configured.

## Quick start

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows   (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python app.py
```
Open **http://127.0.0.1:5000**. On the first run the file `taskflow.db` is created with demo data.
A database of version 1.2, 1.3 or 1.4 is upgraded automatically (new tables and columns are added, nothing is lost).

| Account | Email | Password |
|---|---|---|
| Site admin (Jean) | `admin@taskflow.demo` | `Admin@1234` |
| Members | `anna@`, `david@` (workspace admin), `maria@`, `samuel@`, `elena@`, `li@`, `fatima@`, `lucas@`, `sofia@` + `taskflow.demo` | `Demo@1234` |

Demo addresses (`.demo`, `.example`) are never emailed.

## Release history | 1.4 launch

### Every limitation and future idea of the 1.4 (first part) report — done

| 1.4 report (first part) | Now |
|---|---|
| Future: write into Google Calendar and Outlook through their APIs | **Calendar push**: after the person agrees on the Google or Microsoft page (OAuth consent, offline access), every open task assigned to them with a due date becomes an **all-day event**; a changed task changes its event, a finished or deleted task removes it. Runs every hour and with **Send now**. Tokens are kept **encrypted (Fernet)** and refreshed automatically |
| Limit: rules have one condition and one action / Future: several conditions and actions, scheduled rules | **Up to 5 conditions** (priority, state, assignee, nobody assigned, label, title contains, due within N days, overdue — all must be true) and **up to 5 actions** in order. New trigger **On a schedule** (every day or one weekday) over the open tasks, once a day, with **Run now** |
| Limit: old files stay in the database / Future: a tool to move them | **Move old files to S3**: a button on Site admin → System and `python tools/move_files.py`; 50 files at a time, a file that cannot be uploaded stays where it is |
| Future: SCIM provisioning | **SCIM 2.0** at `/scim/v2` (Users: list with filter, get, create, replace, patch, delete; ServiceProviderConfig, ResourceTypes, Schemas) with **workspace directory keys**; Okta / Entra ID add, rename, switch off and remove members; the last workspace admin is never removed |
| Future: public OpenAPI description and client libraries | **`/api/openapi.json`** (OpenAPI 3.0.3, checked by a test against every real API route) and two small clients: **`taskflow_client.py`** and **`taskflow-client.js`** (retries after "429 Too many requests") |
| Limit: the estimate needs finished tasks / Future: an estimate that learns each person | **Speed of each person** = median of (logged time / estimate), used from 3 tasks. The time of every similar task is first brought back to "estimate minutes" of its own person and then turned into the time of the new assignee. Demo data: average error **33 % → 25 %**, within 25 %: **45 % → 73 %** |
| Limit: live updates need a direct PostgreSQL connection | After 3 failed LISTEN connections the app falls back to a **light poll** (one `SELECT MAX(id)` per second through the normal pool); `LIVE_MODE=poll` starts it at once |
| Limit: calendars are read every 6 hours | The interval is a **site setting** (1–24 hours) and each person has **Read now** |
| Limit: real emails need a key | Still needed, but nothing is lost: email, webhooks, **Slack and Telegram** all go through the outbox with retries |
| Future: native iPhone notifications without the Home Screen step | Not possible for a website: Apple allows Web Push only for apps added to the Home Screen. The **Install the app** page explains the steps; this is written honestly in the report |

### More things a team needs every day — now in 1.4
- **Slack and Telegram with automatic retries** (1, 5, 30, 120 minutes, 5 tries); the bot key never appears in the log.
- **Weekly administrator report** every Monday (people, workspaces, tasks created / done / overdue, hours, failed
  messages, wrong passwords, share views, QR scans, busiest workspaces) by email and, with `ADMIN_TELEGRAM_CHAT`,
  Telegram; preview and **Send now** on Site admin → Weekly report; switch in the site settings.
- **Sign in with Apple, Facebook, Yandex and GitHub** next to Google and Microsoft (`sso.py`, the same module as in my
  Yo Delivery and CalcWise projects): ID tokens checked (RS256 / ES256), PKCE, only verified emails. Apple's answer is
  a POST from its own site, so its state also travels in a signed `SameSite=None` cookie.
- **Share links with notes and tags**: a read-only link to one task or a board for people without an account; note,
  tags (filter by tag), end date, view counter, stop at any time. Visitors never see comments, files, time or emails.
- **Embeddable boards**: a share link can allow `<iframe>` on other sites (only that page gets `frame-ancestors *`).
- **Dynamic QR codes** for a board, a task, a share link, the invite link or any https address: the printed code never
  changes, the destination can; **scan counter**, switch off, download **SVG / PNG**.
- **The board works offline**: the service worker keeps the last board; moves made without internet wait in the
  browser and are sent when the connection is back. A task changed by somebody else in the meantime is **not
  overwritten** — the person is told.
- **Long browser caching**: every CSS / JS address carries a fingerprint (`?v=…`) and is cached for a year
  (`immutable`); gzip was already on.

## Version 1.4 — first part

### The "Limitations" and "Future scope" of the 1.3 report — done

| 1.3 report | 1.4 (first part) |
|---|---|
| Limit: real emails need a Brevo / SMTP key | Still needed to send — but nothing is lost any more: a failed email or webhook is **tried again after 1, 5, 30 and 120 minutes** (5 tries), the admin can press **Send again**, and messages left "waiting" after a restart are picked up |
| Limit: WebSocket lives in one process; a big site needs Redis | **PostgreSQL LISTEN / NOTIFY** is the message broker (`livebus.py`): a change sends `pg_notify` in the same transaction and every worker and machine wakes its open boards at once. The Dockerfile now runs **2 Gunicorn workers**. A database "claim" makes sure only one worker runs the background jobs |
| Limit: the calendar feed is read-only | **Calendar import** of an `.ics` file and **calendar subscriptions** (Google / Outlook secret iCal address, read every 6 hours). Events from the TaskFlow feed (UID `task-<id>@taskflow`) move the due date of their task; other events become tasks and are updated, not copied, on the next import |
| Limit: push on iPhone needs "Add to Home Screen" | Apple's rule cannot be changed, so there is an **Install the app** page with steps for iPhone/iPad, Android and computers, linked from the profile |
| Limit: the estimate uses only the title | **Estimate v2**: title 60 %, project 15 %, assignee 15 %, labels 10 %, priority 5 %. A **leave-one-out report** compares it with 1.3 on your own data (demo at that time: average error 32 % → 23 %, within 25 %: 57 % → 67 %) |
| Limit: files are stored in the database | **S3-compatible storage** (Amazon S3, Cloudflare R2, Backblaze B2, MinIO, Tigris) when `S3_BUCKET` is set; requests signed with **AWS Signature V4** written in Python (checked with the official AWS test values). Without a bucket the files stay in the database |
| Limit: Kinyarwanda needs a native speaker | People **suggest better words** for their language; the site administrator approves or rejects them (Site admin → Suggested words) |
| Future: two-way calendar sync | See calendar import and subscriptions above |
| Future: Redis broker | Not needed: LISTEN / NOTIFY above |
| Future: object storage | S3 above |
| Future: custom fields and custom board columns | **Own board columns** per workspace (rename, add, reorder, each tied to one of the 4 states so reports, sprints and Gantt keep working) with **WIP limits**; **custom fields**: text, number, date, choice, yes/no, optional "required" |
| Future: SSO with Google / Microsoft | **OpenID Connect** with authorization code + **PKCE**, state and nonce; the ID token signature (RS256, provider keys), issuer, audience and expiry are checked; only verified emails; existing accounts are linked by email |
| Future: better estimate model | Estimate v2 above |

### More that was missing — added in the first part of 1.4
- **Automation rules** — "when a task is created / moved to a state / commented → assign it, set the priority, add a
  label, move it, set a due date or tell somebody", optionally only in one project; pause, run counter; a change made by
  a rule never starts other rules (no endless loops).
- **Task templates** with checklist, labels, priority and estimate; start a new task from a template in one click.
- **Saved views** — save any filtered task list or board; they appear in the sidebar.
- **REST API** `/api/v1` (tasks, projects, comments) with **personal API keys** (read or read + write; only a SHA-256
  fingerprint is kept; 120 requests a minute).
- **Webhooks** for task and comment events, signed with **HMAC-SHA256** (`X-TaskFlow-Signature`), with retries; only
  public https addresses are allowed (the address is checked against private networks again at every call).
- **Weekly digest** email on Monday (overdue tasks and tasks of the next 7 days, in the person's language).
- **Sign-in limits**: 5 wrong passwords for one account or 20 from one address in 15 minutes → wait.
- **Security headers**: Content-Security-Policy, X-Frame-Options, Permissions-Policy, HSTS, `no-store` for private pages.
- **gzip** for pages, JSON, CSS and JS (the board page is about 8 times smaller); new **database indexes**.
- **Dark mode** (light / dark / like the device), **command palette** (Ctrl + K) and **keyboard shortcuts**.
- **Offline page** from the service worker; **/healthz** for the Fly.io health check; **Site admin → System** page.

## Release history | 1.3

### The "Future scope" and "Limitations" of the 1.2 report

| 1.2 report | 1.3 |
|---|---|
| Future: calendar sync (Google / Outlook) | Private **iCalendar link** per person (`/ical/<token>.ics`): tasks with alarms and sprints; renew the link any time |
| Future: recurring tasks, dependencies, Gantt chart | **Repeat** daily / weekly / every 2 weeks / monthly (31 Jan → 28/29 Feb). **"Waits for"** links, circles refused, a task cannot be finished while it waits. **Gantt chart** (14–120 days, per project) with arrows and today's line |
| Future: sprints, sprint burndown, velocity | **Sprints** planned → active → closed (one active at a time, max 60 days), backlog, close with "move open tasks to …", **sprint burndown** by tasks or hours, **velocity** of the last 8 sprints |
| Future: installable app with push | Web manifest + service worker; **Web Push** (RFC 8291 / 8292) to every browser a person turns on; "send a test" |
| Future: suggested estimate (simple ML) | **Nearest neighbours** on the words of the title (cosine similarity), weighted mean of the real time of the 5 closest finished tasks |
| Future: server PDF of resumes, more designs | **reportlab PDF** in 5 designs (+ **Elegant**, **Timeline**) with Arabic (shaped, right to left) and Chinese text |
| Future: Telegram / Slack messages | Per workspace: **Slack webhook** and **Telegram chat** for new tasks, finished tasks and reminders |
| Limit: emails need a key | Still needed — but every email, push, Slack and Telegram message is kept in an **outbox** with its result; test email button |
| Limit: files max 5 MB | The admin sets the size (1–20 MB) and the number of files per task (1–50) |
| Limit: PDF depends on the browser | Server PDF (above) |
| Limit: no push notifications | Web Push (above) |

### Gaps that were not listed, also solved
- **Trash**: deleted tasks can be restored (creator or admin) and are removed after the days set by the site admin.
- **Labels** with colours, on the list, the board and the task; filters by label and sprint.
- **One search** for tasks, comments, projects, people and labels.
- **Export a workspace** (JSON) and **import tasks from CSV** (new projects and labels are created, up to 500 rows).
- **Profile**: photo, phone, "about me"; a new email needs the present password; **sign out everywhere**; **download my data**.
- A password change or reset now **signs out every old session**.
- Confirmation questions ("Delete this …?") are translated too.

### Back office — the site administrator manages everything (Site admin → 8 tabs)
| Page | What he can do |
|---|---|
| **Site settings** | 17 settings checked by type: site name, logo upload, main colour, announcement bar, footer line, default language, which of the 7 languages are on, sign-up on/off, max workspaces per person, max resumes, file size, files per task, trash days, **maintenance mode** with its own message, email sender name and signature |
| **Accounts** | Search, add (straight into a workspace), open any account: name, email, phone, job, bio, language, colour, reminders, photo, new password, email a reset link, turn off 2FA, sign out everywhere, switch off, give/take the site admin right (never from the last one), add to / remove from workspaces, change roles, all data as JSON, delete (type the email) |
| **His own account** | Everything above on his own account, or on the normal profile page |
| **Workspaces** | Create; open any workspace: settings, invite link, add/remove members, roles, projects, sprints, labels, export, **open it as admin**, delete (type the name) |
| **Resumes** | Change who can see any resume, PDF, delete |
| **Translations** | Change any text of the interface in any of the 6 languages; the gaps `{0}`, `{1}` are checked; used at once |
| **Messages sent** | Outbox of email, push, Slack and Telegram with results; service status; send a test email |
| **Audit log** | Who did what on the whole site, with search |
| **Overview / Database / Maintenance** | Tables, services, read-only data viewer with CSV, backup, **restore a backup** (type RESTORE), send reminders, clear log, reset demo |

## Release history | 1.2

| Future scope item | How it works now |
|---|---|
| **Email reminders one day before a deadline** | Every assignee gets a reminder on the site (bell) and by email. Each person can choose 1, 2 or 3 days before, or no reminders. Sent once per due date (a changed due date reminds again). Runs every 10 minutes inside the app, or from an outside scheduler: `GET /cron/run?key=CRON_KEY`. Email through Brevo or SMTP |
| **File attachments on tasks** | Up to 10 files per task, 5 MB each (PDF, pictures, Office, text, CSV, ZIP …). Stored **in the database**, so they survive restarts of free cloud servers. The file type is checked by its first bytes; pictures show as thumbnails; files are served with a strict Content-Security-Policy |
| **Several workspaces for different teams** | Each workspace has its own projects, tasks, members, roles (admin/member), reports and settings. Switch in the sidebar, create new ones, invite people with a **link** (`/join/<code>`) or by email, make a new link, leave, delete. A 1.1 database is moved into one workspace automatically |
| **Real-time updates of the board (WebSockets)** | When a teammate moves, creates, comments or attaches a file, open boards refresh at once and other pages show a small message. Works across several servers (events table). If WebSocket is blocked, the page asks the server every few seconds instead |
| **Time tracking and simple burndown charts** | Start/stop timer (one per person; a forgotten timer counts at most 12 h), time typed by hand (`1.5`, `90m`, `1h 30m`, `1:30`), estimates on tasks, time report per person and project, time CSV, workload per member, **burndown chart** by number of tasks or by estimated hours with the ideal line and the scope line |

### Other features of 1.2
- **Resume builder**: every user can make up to 10 resumes — photo (cut to a square), contacts, links, summary and
  11 kinds of sections (experience, education, projects, skills, certificates, languages with level dots, achievements,
  interests, references, free sections, free text). Reorder and hide sections. 3 designs (Modern, Classic, Compact),
  any accent color, 3 fonts, headings in 7 languages (Arabic right to left). **Autosave with live preview**.
  Visibility: only me / anyone with the link / public in **Explore resumes** (search by name, skill, city).
  Share by link, QR code, LinkedIn, WhatsApp, Telegram, email; **print or save as PDF** (A4). Import from the open
  **JSON Resume** format, export to JSON, duplicate. View counter. The site admin can remove a public resume.
- **7 languages** for the whole interface, dates and emails: English, Russian, French, Spanish, Arabic (right to left),
  Chinese, Kinyarwanda. The language follows the browser, can be chosen on every page and is saved in the profile.
  Notifications and emails are written in the language of the person who receives them.
- **PostgreSQL** (Neon) online, SQLite on the laptop — the same code. Data stays after restarts and redeploys.
- **Notifications** under the bell: assigned task, @mention (`@Anna`), comment on your task, deadline reminder, added to a workspace.
- **Password reset by email** (one-time link, 30 minutes) and **two-factor login** (authenticator app, QR code).
- **Site admin** panel: sign-up on/off, service status (database, email, WebSocket, scheduler), database viewer with
  CSV for every table (secrets hidden), full **backup** as one JSON file, send reminders now, clear log, reset demo data.
- **About** page with the developer card and links to the other projects.
- Deployment files for **Fly.io** (`Dockerfile`, `fly.toml` with `min_machines_running = 0`) and **Gunicorn** instead of the Flask development server.

## Screenshots
`screenshots/launch/` (1.4 launch part): sign in with six providers, rule form with conditions and actions, scheduled
rules, share links (also in Russian), shared board and task, a board embedded in another site, QR codes, calendar push,
SCIM directory, speed of each person, OpenAPI and clients, weekly report, system page, Telegram retries, the board
offline and back online, phone pages.

| | | |
|---|---|---|
| ![Rule form](screenshots/launch/rule_form_conditions_actions.jpg) | ![Share links](screenshots/launch/share_links.jpg) | ![QR codes](screenshots/launch/qr_codes.jpg) |
| ![Board offline](screenshots/launch/board_offline.jpg) | ![Embedded board](screenshots/launch/embedded_board.jpg) | ![Calendar push](screenshots/launch/calendar_push.jpg) |
| ![Speed of each person](screenshots/launch/estimate_speed_of_each_person.jpg) | ![Weekly report](screenshots/launch/weekly_admin_report.jpg) | ![Sign in](screenshots/launch/sign_in_six_providers.jpg) |

`screenshots/v4/` (1.4 first part): board with own columns and WIP limits (light, dark, Arabic), board columns, custom fields,
automations, webhooks, templates, new task from a template, API keys, calendar import, estimate accuracy, command
palette, sign in with Google / Microsoft, suggested words, system page, automations in Russian, phone pages, offline page.
`screenshots/`: 1.3 — sprint, Gantt chart, task, labels, board, dashboard, back office, resume PDF, Arabic.

## Roles

| Role | What it can do |
|---|---|
| **Member** of a workspace | Create tasks for anyone in the workspace; edit/move tasks they created or that are assigned to them; labels, start date, repeat, "waits for"; comment, attach files, log time; restore own tasks from the trash; own profile, calendar link, push, resumes; templates, saved views, API keys, calendar import and push, weekly email, theme, translation suggestions; **share links and QR codes** |
| **Workspace admin** | Everything in that workspace: all tasks, bulk changes, sprints, labels, members and roles, invite link, Slack/Telegram, export, CSV import, delete for good, delete the workspace; **board columns, custom fields, automations (also scheduled), webhooks, SCIM directory keys** |
| **Site administrator** | The back office above: settings, every account, workspace and resume, translations, outbox, audit log, backup and restore, **weekly report, file move tool**; can open any workspace as its admin |

The server checks every rule (hidden buttons cannot be bypassed). There is always at least one site administrator.

## Security
- Passwords hashed (Werkzeug scrypt/PBKDF2); password-reset links stored only as SHA-256 hashes
- Two-factor login (TOTP, RFC 6238); session number per account — password change, reset or "sign out everywhere" ends all old sessions
- CSRF token on every form and on the JSON APIs; parameterised SQL; auto-escaped templates
- Uploaded files: allow-list of types, first bytes checked, size limits set by the admin, strict Content-Security-Policy
- Push keys are made by the app and never shown; the calendar link is a long random secret that can be renewed
- **1.4:** sign-in limits; Content-Security-Policy, X-Frame-Options, Permissions-Policy and HSTS headers; private
  pages are not cached; API keys and webhook secrets are long random values (keys kept only as SHA-256 hashes); webhooks
  and calendar addresses must be public https hosts (no localhost or private network: protection against SSRF);
  Google / Microsoft sign-in checks the token signature, issuer, audience, expiry, nonce and uses PKCE
- **1.4 launch part:** six sign-in providers with the same checks (ES256 for Apple); calendar tokens encrypted with
  Fernet; SCIM keys kept only as SHA-256 hashes; share links are long random tokens, read only, `noindex`, can end and
  be stopped; only an embed page may be framed; QR codes lead only to TaskFlow pages or https addresses; offline moves
  never overwrite newer changes; the Telegram bot key is removed from error texts
- Secrets only in environment variables / Fly secrets — **never in the code or GitHub, never paste them into a chat**

## Deploy on Fly.io + Neon (PostgreSQL)
1. Create a free PostgreSQL database on **neon.tech** and copy its connection string (keep it secret).
2. Install `flyctl`, then in this folder:
   ```bash
   fly launch --no-deploy              # keeps the existing fly.toml (choose your own app name if taken)
   fly secrets set DATABASE_URL="postgresql://...neon.tech/...?sslmode=require" \
                   SECRET_KEY="<a long random text>" APP_URL="https://michel-taskflow.fly.dev"
   fly deploy
   ```
3. Optional secrets: `BREVO_API_KEY` + `ALERT_EMAIL_FROM` (or `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`)
   for real emails; `TELEGRAM_BOT_TOKEN` for Telegram messages; `CRON_KEY` to call `/cron/run?key=…` from cron-job.org.
   Web Push needs no secret (the keys are made by the app and kept in the database). Push needs HTTPS (Fly gives it).
   **1.4 (optional):** `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` (+ `S3_ENDPOINT`, `S3_REGION`) for files in
   object storage; `GOOGLE_CLIENT_ID` + `GOOGLE_CLIENT_SECRET` and/or `MICROSOFT_CLIENT_ID` + `MICROSOFT_CLIENT_SECRET`
   (+ `MICROSOFT_TENANT`) for single sign-on — the redirect address is `https://<your app>/auth/sso/google/callback`
   (or `/microsoft/callback`). Live updates between the 2 workers use the direct Neon host automatically.
   **1.4 launch part (optional):** `APPLE_CLIENT_ID` + `APPLE_TEAM_ID` + `APPLE_KEY_ID` + `APPLE_PRIVATE_KEY`,
   `FACEBOOK_*`, `YANDEX_*`, `GITHUB_*` (`CLIENT_ID` + `CLIENT_SECRET`) for more sign-in buttons (redirect
   `https://<your app>/auth/sso/<provider>/callback`); the Google and Microsoft keys also enable the calendar push
   (redirect `https://<your app>/calendar/connect/<google|microsoft>/callback`, scopes `calendar.events` /
   `Calendars.ReadWrite`); `ADMIN_TELEGRAM_CHAT` for a copy of the weekly report; `LIVE_MODE=poll` for pooled-only
   databases.
4. The machine sleeps when nobody visits (`min_machines_running = 0`) and wakes up on the next visit.
   The demo data is created only when the database is empty, so a restart never resets your data.

> If a password or database URL was ever shown in a chat or a screenshot, reset it in Neon and set the new one with `fly secrets set`.

## Tests
```bash
python -m unittest discover -s tests -v                       # SQLite
TEST_DATABASE_URL=postgresql://user@host/test_db python -m unittest discover -s tests   # PostgreSQL (empties that database!)
```
**330 tests**, including 16 cases for version 1.5. SQLite skips one PostgreSQL-only test. PostgreSQL skips two file migration tests.

Run the additional checks from the repository root in an isolated environment.

```bash
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
npm install --prefix /tmp/taskflow-qa axe-core@4.10.2
pyflakes *.py clients tools tests console_version
bandit -q -r . -x ./tests
python tools/collect_strings.py --v5
python tools/release_check.py
AXE_JS=/tmp/taskflow-qa/node_modules/axe-core/axe.min.js python tools/a11y_check.py
QA_THEME=dark AXE_JS=/tmp/taskflow-qa/node_modules/axe-core/axe.min.js python tools/a11y_check.py
python tools/browser_check.py
```

The browser script regenerates `screenshots/v5/`. Set `CHROMIUM` to use an installed Chromium binary.
The role crawler uses a disposable seeded workspace. It checks local pages and their internal links. External sites and sign-in callbacks are excluded.

Launch part tests: rules with two conditions and three actions, old one-action rules, wrong conditions, no loops,
scheduled rules (once a day, only on their weekday, Run now); Slack / Telegram retries (second try, giving up after 5,
no bot key, the key never in the log); the weekly report (numbers, demo addresses skipped, Monday once, switch off,
Telegram copy); sign-in with GitHub (verified and unverified email), Yandex, Apple (ES256 client secret, form POST
without the session cookie); share links (safe fields only, tags, views, expiry, stop, other workspace refused, embed
headers); QR codes (scan counter, changed destination, visitor, switched off, only https, SVG / PNG); offline moves
(saved, conflict, wrong task, CSRF); calendar push to Google and Outlook with a fake API (consent, all-day events,
encrypted tokens, change, removal, token refresh, wrong state, disconnect); SCIM (key, create, filter, switch off and
on, delete, last admin, other workspaces); the OpenAPI file against every real route and the Python client against the
app; the personal estimate; the file move tool; the calendar interval; the live-update poller and its fallback;
fingerprinted static files with immutable caching; the background jobs.
Earlier tests: own columns and WIP limits, custom fields, automations, templates, saved views, the REST API, webhooks,
email retries, weekly digest, calendar import, estimate v2, S3 and AWS Signature V4, translation suggestions, sign-in
limits, Google sign-in with real RSA keys, security headers, gzip, LISTEN / NOTIFY, sprints, burndown, dependencies,
repeating tasks, Gantt, labels, search, trash, CSV, iCalendar, Web Push, outbox, back office, resumes and PDF, backup
and restore, and upgrades of real 1.2 and 1.3 databases (`tests/fixtures/`).

## Translations
The pages are written in English; `i18n.py` translates every page after it is made, using `translations/<lang>.json`
and then the site administrator's own texts (table `ui_overrides`).
`tools/collect_strings.py` finds all texts (`--missing --lang=ru` shows untranslated ones);
`tools/build_catalogs.py` builds the catalogs from `tools/tr/*.tsv` (about 1,770 texts per language).
Users suggest better words at **Suggest a translation**; the site administrator approves them.

## Project structure
```
taskflow/
├── app.py               Flask routes: pages, APIs, WebSocket, permissions, CSRF, language, maintenance mode, security headers, gzip
├── v5_store.py          capture, rotation, focus, summaries, duplicate scores and estimates
├── v5_views.py          authenticated JSON endpoints and attachment download
├── v5_pdf.py            in-memory PDF export
├── page_styles.py       nonce-protected page styles
├── launch_store.py      (1.4 launch) rules with conditions / schedules, Slack & Telegram retries, weekly report, share
│                        links, QR codes, offline moves, calendar push, SCIM, personal estimate, file move, calendar interval
├── launch_views.py      (1.4 launch) their pages, /s/ /embed/ /q/, /scim/v2, /api/openapi.json, clients, asset fingerprints
├── sso.py               (1.4 launch) sign-in with Google, Microsoft, Apple, Facebook, Yandex, GitHub (oidc.py keeps old names)
├── clients/             taskflow_client.py and taskflow-client.js for the REST API
├── v4_store.py          (1.4) columns, custom fields, automations, views, templates, API keys, webhooks, retries, digest,
│                        calendar import, estimate v2, S3 files, translation suggestions, sign-in limits, SSO accounts
├── v4_views.py          (1.4) their pages, the REST API /api/v1, Google / Microsoft sign-in, /healthz, /install, /offline
├── oidc.py              (1.4) the old Google / Microsoft names, now taken from sso.py
├── s3.py                (1.4) S3-compatible storage with AWS Signature Version 4
├── livebus.py           (1.4) PostgreSQL LISTEN / NOTIFY between workers and machines, poll fallback
├── planning.py          Labels, sprints, burndown, velocity, dependencies, repeating tasks, Gantt, estimate, search, trash, import/export
├── planning_views.py    Their pages + calendar feed, push, manifest, service worker, server PDF of resumes
├── admin_store.py       Site settings, accounts, workspaces, resumes, interface texts, audit log, backup restore
├── admin_views.py       The 10 pages of the back office (templates/admin/)
├── integrations.py      Outbox, Slack, Telegram, Web Push, iCalendar;  push.py  Web Push encryption (RFC 8291/8292)
├── resume_pdf.py        Resume PDF with reportlab (5 designs, Arabic and Chinese)
├── store.py             Database schema + rules: users, workspaces, projects, tasks, comments, activity, stats
├── files.py, timetrack.py, notices.py, resumes.py, resume_views.py   (1.2 features)
├── db.py                One database layer for SQLite and PostgreSQL
├── i18n.py, world.py    Translations and dates in 7 languages; translations/*.json
├── demo_data.py         Demo data: 2 workspaces, 7 projects, 59 tasks, 2 sprints, 8 labels, 5 board columns, 4 custom
│                        fields, 5 rules, 3 templates, 2 saved views, 2 share links, 2 QR codes, resumes
├── templates/  static/  Jinja2 pages; CSS (light and dark), JS (app.js, v4.js, launch.js, sw.js, resume-editor.js), PDF fonts (DejaVu)
├── tests/               330 automated tests (SQLite or PostgreSQL)
├── tools/               string collector, catalog builder, move_files.py
├── Dockerfile, fly.toml deployment on Fly.io
└── console_version/     improved original command-line program
```

## Database (41 tables)
`users` · `workspaces` · `memberships` · `projects` · `tasks` · `subtasks` · `comments` · `attachments` · `time_entries` ·
`notifications` · `events` · `activity` · `password_resets` · `resumes` · `settings` ·
1.3: `labels` · `task_labels` · `sprints` · `task_deps` · `outbox` · `push_subs` · `ui_overrides` ·
**1.4:** `board_columns` · `custom_fields` · `field_values` · `automations` · `saved_views` · `task_templates` ·
`api_tokens` · `webhooks` · `translation_suggestions` · `login_attempts` · `calendar_subs`
(new columns: `tasks.column_id`, `tasks.ext_uid`, `outbox.attempts`, `outbox.next_try`, `attachments.storage`,
`attachments.storage_key`, `users.theme`, `users.digest`, `users.digest_at`, `users.sso_provider`, `users.sso_subject`) ·
**1.4 launch part:** `share_links` · `qr_codes` · `calendar_links` · `calendar_events` · `scim_keys` · `scim_links`
(new columns: `automations.conditions`, `automations.actions`, `automations.last_run`)

**1.5** adds `task_imports`, `focus_sessions`, the unique active-session index and `tasks.rotate_assignees`.
Startup applies changes automatically. Back up the database and any external object storage before an upgrade.
The administrator export now includes board customization, rules, saved views, sharing records, focus sessions and import tokens.
It is a logical export. Keep a separate database backup for integration credentials, external objects and recovery.

## Limitations
- Real emails still need an email service key (Brevo or SMTP), and Telegram a bot key; without them messages wait in
  the outbox.
- Sign-in with a provider and the calendar push need the app to be registered with that provider (client id and secret).
- iPhone shows Web Push only for a site added to the Home Screen (Apple's rule for websites).
- The offline board keeps status moves only; new tasks, comments and files need the internet.
- The calendar push writes all-day events into the main calendar; it does not read changes back from it (the
  calendar import and subscriptions do that).
- SCIM manages users (not groups) of one workspace per key.

## Author
**Jean Michel Mujyambere** — Software Engineer · [github.com/Mujyambere70](https://github.com/Mujyambere70) ·
[linkedin.com/in/jeanmichel](https://linkedin.com/in/jeanmichel)
