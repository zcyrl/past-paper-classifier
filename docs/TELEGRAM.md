# Telegram bot (teacher's phone front-end)

`telegram_bot.py` is the Past Paper Classifier driven from Telegram. Your teacher opens the bot on his
phone, taps through the same settings as the desktop Studio (subject → paper type → chapters → years →
build, or units → papers → lengths → build a test), and receives the finished PDFs in the chat.
Nothing is re-implemented: every build/test/download runs the exact same `core/` code as the desktop app,
in a per-subject subprocess (`telegram_worker.py`), mirroring `studio_worker.py`.

## Does it still need the paper database? (the short answer: yes - and that's a good thing)

Telegram is only the pipe between his phone and your computer. Three different things are involved:

| Thing | Where it lives | What it is |
|---|---|---|
| Original past papers (QP + MS PDFs) | your computer, `subjects/<key>/data/papers/` (~3.5 GB today) | the source PDFs questions are cut from |
| **The database (`classifier.db`, 2–8 MB per subject)** | **your computer, `subjects/<key>/data/`** | the index: for every question, which topic it belongs to, the exact page/rectangle of the question and of its mark scheme *inside* the paper PDFs, its marks, your hand-fixes |
| Finished booklets/tests | your computer, `subjects/<key>/output/` | what the bot sends him as documents |

- **"Fetch them directly from the internet each time"** would mean: download the paper, cut the questions,
  match every mark scheme, classify into topics, *then* build — per request. That's minutes per booklet,
  depends on PapaCambridge/BSR being up, re-downloads the same papers over and over, and re-classifying can
  give slightly different topic assignments than the hand-checked ones already in your database.
  The bot does fetch online, but only the *missing* papers (same as the desktop "build" button):
  if a booklet asks for years you haven't downloaded yet, it downloads + cuts + sorts them first,
  once, and they're in the library forever after.
- **"Save them to Telegram; Telegram keeps them"** — Telegram does store every file the bot sends, and a
  bot can re-send a file it uploaded before. But it's a bad library: bots can only send files up to
  **50 MB** (your largest booklet so far is 39 MB — close), retrieving thousands of papers from a chat
  history via `file_id`s is slow and fragile, and you'd still need the local PDFs to render cut-out
  questions. Keep the library on this computer; use Telegram only to deliver results.
  (One nice property: once the bot has sent him a PDF, it stays in *his* chat history on his phone
  even if your PC is off.)
- **Your computer must be on, online, with the bot running** while he uses it. The bot is a remote control
  for this machine, not a cloud service. If you want it always-on, run it from a `systemd` user service
  or a small VPS — but then the papers + databases (gigabytes) have to live there too.

## Setup (10 minutes, once)

1. **Create the bot.** On Telegram, message **@BotFather** → `/newbot` → pick a name and a username
   ending in `bot` (e.g. `pastpaper_classifier_bot`). BotFather replies with a token like
   `123456789:AAE…`. **Treat it like a password** — anyone with it controls the bot.
   (Useful BotFather commands: `/setdescription`, `/setuserpic`, `/revoke` if the token ever leaks.)
2. **Tell those who need it where it is.** The teacher just opens Telegram, searches the bot's
   username, and taps Start. He installs nothing else.
3. **Configure the bot on this computer.** Copy `telegram.env.example` to `telegram.env` and fill in:
   - `TELEGRAM_BOT_TOKEN=…` — the BotFather token.
   - Pick *one* way to let people in:
     - `TELEGRAM_ALLOWED_IDS=123456789` — simplest if you already know his numeric id
       (he can get it: have him message the bot once; an unlisted user is replied to with their id), or
     - `TELEGRAM_PAIRING_CODE=<long random phrase>` — he sends `/pair <phrase>` to the bot once
       from his phone and is added permanently (`telegram_allow.json`, git-ignored).
       Change the code afterwards if you like; once paired he stays paired.
   Nobody else can use the bot: unknown users only ever see their own id and the pairing hint.
4. **Start it.**
   ```sh
   start classifier                       # quick start (script in ~/.local/bin, on this PC):
                                          # launches the bot detached; safe to re-run ("already running")
   ./Start Telegram Bot (Linux).sh        # sets up the environment, then runs the bot in the terminal
   # or directly:
   ~/.cache/past-paper-classifier/venv/bin/python telegram_bot.py
   ```
   Detached (`start classifier`) keeps running after the terminal closes; the foreground script stops
   with Ctrl+C. Only one copy of the bot may run at a time — Telegram only delivers each message to one
   polling bot, so a second copy causes chaos. Log: `/tmp/opencode/telegram_bot.log`.
   Inside Telegram, typing `start classifier` in the chat also opens the menu (same as `/start`).
5. **Teacher pairs (if using a pairing code):** he opens the bot, sends `/pair <your code>`, gets
   “✅ Paired!”, then `/start`. Done — tell him to pin the chat.

### Run it always-on (optional, Linux user service)

On this PC it is installed and enabled as `ppclassifier-bot.service` (the unit below, with the
quoted `ExecStart` paths because the repo path contains a space) — the bot died silently whenever
its terminal closed until this was added on 2026-12-16. `start classifier` now just reports
"already running". Manage it with `systemctl --user status|restart|stop ppclassifier-bot.service`;
incoming `/start`s and button taps are logged there (`journalctl --user -u ppclassifier-bot.service`).

```ini
# ~/.config/systemd/user/pastpaper-telegram.service
[Unit]
Description=Past Paper Classifier Telegram bot
After=network-online.target

[Service]
ExecStart=/home/you/.cache/past-paper-classifier/venv/bin/python telegram_bot.py
WorkingDirectory=/home/you/Projects/Classified app/past-paper-classifier
Restart=on-failure

[Install]
WantedBy=default.target
```
```sh
systemctl --user daemon-reload && systemctl --user enable --now pastpaper-telegram.service
loginctl enable-linger $USER   # keeps it running after logout
```

## What he can do (mirrors the Studio)

- **📚 Classified booklet** — paper type, chapters (the grouping schemes incl. teacher schemes), unit
  booklets for twin subjects, years, sessions, and all the desktop switches (duplicates, require mark
  scheme, drop removed parts, numbering, dividers, QR mode/text, cover picture, title/author/watermark).
  Review screen shows the exact question count and warns if papers still need downloading
  (“Download papers + build” does the fetching for him, like the desktop build button). The chapter list
  spells out each chapter's topics, with a **Topics ▸** drill-down per chapter.
- **📝 Make a test** — step 1 lists **every chapter** of the subject's default grouping (the teacher's
  chapter list, e.g. Dr. Mohamed Adel's 15 chapters for 0620 — one flat list, tagged `U<n>` for the
  syllabus units its topics belong to, with each chapter's topics spelled out in the list), ticked by
  default; **Topics ▸** on a chapter drills into its individual topics so a test can be narrowed to
  single topics inside a chapter; the test's topics and units follow from the chapter picks,
  then papers, years, sessions, per-paper
  length (full/half/custom, marks or questions), difficulty, chapter precision, thresholds toggle,
  avoid-used, mix, source lines, MCQ answer sheet, title/author/watermark/instructions, time allowed.
  **Preview plan** runs the real validation/picking first and shows any syllabus errors before he commits.
- **⬇️ Get papers** — pick paper types/years/sessions, see what's missing (~MB), download + cut + classify;
  or just “prepare” what's already on disk.
- **🗂 History** — recent booklets/tests for the subject; resend the PDFs or delete them.
- **📊 Library** — question/paper counts per paper type, unclassified & pending counts.

Deliberately *not* on the phone: the Review & topic-fixing screens and the PDF extractor.
Tapping through hundreds of questions to fix topics is desktop work; the bot covers the two things
teachers actually ask for on the move — *“make me an exam”* and *“make me the classified booklet”* —
plus keeping the library fed. Booklets/tests built from the phone land in the same `output/` folders
and show up in the desktop History.

## Limits & behaviour to know

- **50 MB per Telegram file (bot limit).** Booklets under it arrive as one PDF. Over it, the bot splits
  the PDF at page boundaries into numbered ≤45 MB parts and sends them all. A single page larger than
  50 MB (very unlikely) errors with a “build a smaller booklet” message.
- **Slow jobs show progress** and have a ✖ Cancel button (kills the worker; anything already downloaded
  is kept). While a job runs, his other taps just get a “still working” reply.
- **The same computer files are used.** A booklet built from the phone can be reopened in desktop Review;
  topics he fixes on desktop affect the next phone build immediately. Two builds at once (phone + desktop
  on the same subject) share the SQLite file safely enough for reads, but don't build the *same* subject
  in both places simultaneously.
- Empty subjects (0625 Physics, 0580, 4MA1 currently have no questions) are listed greyed as “empty” —
  use ⬇️ Get papers in the bot (or desktop) to fill them.
- **Security:** the allow-list is the only gate. Never paste the token in chat/email/commits
  (`telegram.env` and `telegram_allow.json` are git-ignored). If the token leaks: BotFather `/revoke`
  gives a new one; update `telegram.env` and restart.

## Files

| File | What it is |
|---|---|
| `telegram_bot.py` | the bot: menus, per-user flow state, auth/pairing, worker runner, document sending |
| `telegram_worker.py` | per-subject subprocess (env `CLASSIFIER_SUBJECT`): `info`, `build_check`, `build`, `test_plan`, `test_build`, `thresholds`, `papers_estimate`, `get_papers`, `prepare`, `history`, `delete`, `split` |
| `telegram.env.example` | copy to `telegram.env` and fill in (git-ignored) |
| `Start Telegram Bot (Linux).sh` | setup + start |
| `tests/test_telegram_bot.py` | smoke tests (compile, worker `info`, screen rendering) |
