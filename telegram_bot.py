"""Telegram front-end for Past Paper Classifier - the same app, driven from a phone.

    ~/.cache/past-paper-classifier/venv/bin/python telegram_bot.py     (or: ./Start Telegram Bot (Linux).sh)

The bot itself never imports core.config (that module is per-subject, set by CLASSIFIER_SUBJECT at import).
Browsing (subjects, counts) reads topics.json / classifier.db directly. Everything that touches the engine
(building a booklet, making a test, downloading papers) runs in telegram_worker.py, one subprocess per task
and per subject - exactly like studio_worker.py - so results are identical to the desktop Studio.

Config (environment, or a telegram.env file next to this script - never commit that file):
    TELEGRAM_BOT_TOKEN       from @BotFather (required)
    TELEGRAM_ALLOWED_IDS     comma-separated Telegram user ids allowed to use the bot
    TELEGRAM_PAIRING_CODE    if set, the teacher sends "/pair CODE" once and is added to the allow list
                             (saved in telegram_allow.json next to this script)

Nobody else can do anything: unknown users only ever see their own id and how to get paired.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("telegram_bot")

from core.subjects import SUBJECTS  # noqa: E402  (stdlib-only list, no side effects)

try:
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile, Update
    from telegram.error import NetworkError, RetryAfter, TimedOut
    from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters
except ImportError:  # pragma: no cover
    sys.stderr.write(
        "python-telegram-bot is not installed in this Python. Use the app environment:\n"
        f"  uv pip install --python {sys.executable} -r requirements.txt\n"
        "or run ./Start Telegram Bot (Linux).sh\n")
    raise

MAX_SEND_BYTES = 49 * 1024 * 1024          # Telegram bots can send files up to 50 MB
PENDING_FILE = HERE / "telegram_allow.json"
INFO_CACHE: dict[str, dict] = {}


# ------------------------------------------------------------------ config / allow list
def load_env_file():
    env_path = HERE / "telegram.env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


load_env_file()
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
PAIRING_CODE = os.environ.get("TELEGRAM_PAIRING_CODE", "").strip()


def allowed_ids() -> set[int]:
    ids: set[int] = set()
    for part in os.environ.get("TELEGRAM_ALLOWED_IDS", "").replace(";", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            ids.add(int(part))
    try:
        saved = json.loads(PENDING_FILE.read_text(encoding="utf-8")) if PENDING_FILE.exists() else []
        ids.update(int(x) for x in saved)
    except Exception:
        pass
    return ids


def pair_user(uid: int):
    saved = []
    try:
        saved = json.loads(PENDING_FILE.read_text(encoding="utf-8")) if PENDING_FILE.exists() else []
    except Exception:
        saved = []
    if uid not in saved:
        saved.append(uid)
        PENDING_FILE.write_text(json.dumps(saved), encoding="utf-8")


def is_allowed(uid) -> bool:
    return uid is not None and int(uid) in allowed_ids()


async def reject(update: Update):
    uid = update.effective_user.id if update.effective_user else None
    hint = ("Ask the owner to add this id to TELEGRAM_ALLOWED_IDS"
            + (f", or send /pair {PAIRING_CODE}" if PAIRING_CODE else "")
            + ".") if PAIRING_CODE else "Ask the owner to add this id to TELEGRAM_ALLOWED_IDS."
    text = (f"⛔ This bot is private.\n\nYour Telegram user id is:\n<code>{uid}</code>\n\n{hint}")
    if update.callback_query:
        try:
            await update.callback_query.answer("Private bot", show_alert=True)
        except Exception:
            pass
    elif update.message:
        await update.message.reply_text(text, parse_mode="HTML")


# ------------------------------------------------------------------ small helpers
def E(text) -> str:
    return html.escape(str(text if text is not None else ""))


def trunc(text, n=42) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def kb(rows) -> InlineKeyboardMarkup:
    flat = [[InlineKeyboardButton(label, callback_data=data) for label, data in row] for row in rows if row]
    return InlineKeyboardMarkup([r for r in flat if r])


def cb(screen, action="go", arg="") -> str:
    data = f"t|{screen}|{action}|{arg}"
    assert len(data.encode()) <= 64, data
    return data


def back_row(screen, label="⬅️ Back"):
    return [[(label, cb(screen))]]


def subject_folder(key: str) -> Path:
    return (HERE / SUBJECTS[key]["folder"]).resolve()


def subject_counts(key: str) -> dict:
    db_path = subject_folder(key) / "data" / "classifier.db"
    out = {"questions": 0, "papers": 0}
    if db_path.exists():
        try:
            c = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            out["questions"] = c.execute("SELECT COUNT(*) FROM questions").fetchone()[0] or 0
            out["papers"] = c.execute("SELECT COUNT(*) FROM papers").fetchone()[0] or 0
            c.close()
        except Exception:
            pass
    return out


def human_size(n) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def human_date(ts) -> str:
    try:
        return time.strftime("%d %b %Y %H:%M", time.localtime(float(ts)))
    except Exception:
        return ""


def paginate(items, page, per):
    pages = max(1, (len(items) + per - 1) // per)
    page = min(max(0, page), pages - 1)
    return items[page * per:(page + 1) * per], page, pages


def page_row(screen, page, pages, action="page"):
    if pages <= 1:
        return []
    row = []
    if page > 0:
        row.append(("⬅️ Prev", cb(screen, action, str(page - 1))))
    row.append((f"{page + 1}/{pages}", cb(screen, "noop")))
    if page < pages - 1:
        row.append(("Next ➡️", cb(screen, action, str(page + 1))))
    return [row]


# ------------------------------------------------------------------ worker subprocess
class JobCancelled(Exception):
    pass


async def run_worker(subject, action, payload, progress_cb=None, job_ref=None):
    """Run telegram_worker.py for one subject. progress_cb(frac, label) is awaited (throttled by caller)."""
    env = dict(os.environ, CLASSIFIER_SUBJECT=subject)
    result_path = Path(tempfile.gettempdir()) / f"telegram_{action}_{os.getpid()}_{time.time_ns()}.json"
    proc = await asyncio.create_subprocess_exec(
        sys.executable, str(HERE / "telegram_worker.py"), action, str(result_path),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT, env=env, cwd=str(HERE))
    if job_ref is not None:
        job_ref["proc"] = proc
    cancelled = asyncio.Event()

    async def announce(frac, label):
        if progress_cb:
            await progress_cb(frac, label)

    async def reader():
        assert proc.stdout is not None
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            text = line.decode("utf-8", "replace").rstrip()
            if job_ref is not None and job_ref.get("cancel"):
                cancelled.set()
                try:
                    proc.kill()
                except Exception:
                    pass
                break
            if text.startswith("@@PROG@@ "):
                rest = text[len("@@PROG@@ "):]
                frac_s, _, label = rest.partition(" ")
                try:
                    await announce(float(frac_s), label)
                except Exception:
                    pass

    read_task = asyncio.create_task(reader())
    try:
        proc.stdin.write((json.dumps(payload, default=str)).encode())
        await proc.stdin.drain()
        proc.stdin.close()
    except Exception:
        pass
    await proc.wait()
    await read_task
    if job_ref is not None and job_ref.get("cancel"):
        raise JobCancelled()
    if not result_path.exists():
        raise RuntimeError(f"The {action} worker ({subject}) produced no result (exit {proc.returncode}). "
                           "See the bot terminal for details.")
    data = json.loads(result_path.read_text(encoding="utf-8"))
    result_path.unlink(missing_ok=True)
    if not data.get("ok"):
        trace = (data.get("trace") or "").strip().splitlines()
        raise RuntimeError(data.get("error") or "worker failed" + (f"\n{trace[-1]}" if trace else ""))
    return data.get("result")


async def get_info(subject, ctx=None) -> dict:
    if subject in INFO_CACHE:
        return INFO_CACHE[subject]
    info = await run_worker(subject, "info", {})
    INFO_CACHE[subject] = info
    return info


# ------------------------------------------------------------------ per-user state defaults
def default_build(info):
    cats = info.get("default_categories") or info.get("categories") or []
    return {
        "category": cats[0] if cats else "", "grouping": None, "unit_sel": None,
        "picked_topics": [], "years": list(info.get("years_default") or []),
        "sessions": list(info.get("sessions") or []),
        "dups": False, "author": "", "wm": "", "op": 0.10, "newpage": True,
        "title": info.get("profile_title") or "", "per_topic": True, "show_also": True,
        "dividers": True, "qr_mode": "online", "qr_url": "", "require_ms": True,
        "drop_removed": True, "cover_style": None, "check": None,
    }


# Test step 1 picks CHAPTERS - the subject's default grouping (for 0620 that is the teacher's
# chapter list; for subjects with no scheme, one chapter per topic). A chapter covers all its
# topics; only the units that contain a picked topic go into the test (derived, never picked).
NO_TOPICS = ["__none__"]          # explicit "nothing picked" (empty list means "all chapters")


def test_chapters(info) -> list:
    return info.get("test_chapters") or []


def picked_test_chapters(info, t) -> list:
    chapters = test_chapters(info)
    sel = t.get("chapters") or []
    if sel == NO_TOPICS:
        return []
    if not sel:
        return chapters
    names = set(sel)
    return [c for c in chapters if c["name"] in names]


def sync_test(info, t) -> dict:
    """Derive the test's topics and units from the chapters picked on step 1.

    Topics the teacher excluded inside a picked chapter (the chapter's Topics drill-down,
    `excluded_topics`) stay out; re-including a switched-off chapter clears its exclusions.
    """
    picked = picked_test_chapters(info, t)
    if not picked:
        t["topics"], t["units"] = [], []
        return t
    excluded = set(t.get("excluded_topics") or [])
    t["topics"] = [tp for tp in dict.fromkeys(tp for c in picked for tp in c.get("topics") or [])
                   if tp not in excluded]
    tset = set(t["topics"])
    t["units"] = [u["name"] for u in info.get("test_units") or []
                  if any(tp["name"] in tset for tp in u.get("topics") or [])]
    return t


def test_unit_names(info, ch) -> list:
    """Syllabus unit names a test chapter's topics belong to (worker tags chapters with unit numbers)."""
    by_no = {u["no"]: u["name"] for u in info.get("test_units") or []}
    return [by_no[n] for n in ch.get("units") or [] if n in by_no]


def toggle_test_chapter(info, t, idx) -> bool:
    """Toggle chapter `idx` in the test pick. Switching a chapter back on clears its topic exclusions."""
    chapters = test_chapters(info)
    if not (0 <= idx < len(chapters)):
        return False
    ch = chapters[idx]
    sel = list(t.get("chapters") or [])
    if not sel:                     # "all" -> materialise all-but-this
        sel = [c["name"] for c in chapters]
    elif sel == NO_TOPICS:
        sel = []
    if ch["name"] in sel:
        sel.remove(ch["name"])
    else:
        sel.append(ch["name"])
        t["excluded_topics"] = [x for x in (t.get("excluded_topics") or [])
                                if x not in (ch.get("topics") or [])]
    t["chapters"] = sel or list(NO_TOPICS)
    sync_test(info, t)
    t["plan"] = None
    return True


def default_test(info):
    lengths = {}
    for p in info.get("test_papers") or []:
        lengths[p["key"]] = ["questions" if p.get("mcq") else "marks", int(p.get("marks") or 40)]
    t = {
        "chapters": [], "excluded_topics": [], "units": [], "topics": [], "papers": [], "years": list(info.get("years_default") or []),
        "sessions": list(info.get("sessions") or []), "lengths": lengths,
        "minutes": None, "title": "", "author": "", "wm": "", "op": 0.08,
        "difficulty": "any", "strictness": "strict", "use_thresholds": True,
        "order": "random", "mix": False, "avoid_used": True, "show_source": False,
        "answer_sheet": True, "instructions": "", "min_part_marks": 0,
        "min_question_marks": 0, "max_question_marks": 0,
        "seed": int(time.time()) % 100000, "plan": None,
    }
    return sync_test(info, t)


def default_get(info):
    return {"categories": list(info.get("default_categories") or []),
            "years": list(info.get("years_default") or []),
            "sessions": list(info.get("sessions") or []), "estimate": None}


def ensure_state(ud, info):
    ud.setdefault("build", default_build(info))
    if "test" not in ud:
        ud["test"] = default_test(info)
    ud["test"].setdefault("excluded_topics", [])
    sync_test(info, ud["test"])
    ud.setdefault("get", default_get(info))
    return ud


def build_settings(b):
    keys = ("category", "grouping", "unit_sel", "picked_topics", "years", "sessions", "dups", "author",
            "wm", "op", "newpage", "title", "per_topic", "show_also", "dividers", "qr_mode", "qr_url",
            "require_ms", "drop_removed", "cover_style")
    return {k: b.get(k) for k in keys}


def test_topics_effective(info, t):
    if not t.get("topics") or t.get("topics") == NO_TOPICS:
        return []
    unit_topics = [tp["name"] for u in info.get("test_units") or [] if u["name"] in (t.get("units") or [])
                   for tp in u.get("topics") or []]
    if unit_topics and all(name in t["topics"] for name in unit_topics):
        return []
    return list(t["topics"])


def test_settings(info, t):
    return {
        "units": list(t.get("units") or []), "topics": test_topics_effective(info, t),
        "papers": list(t.get("papers") or []), "years": list(t.get("years") or []),
        "sessions": list(t.get("sessions") or []),
        "lengths": {k: list(v) for k, v in (t.get("lengths") or {}).items() if k in (t.get("papers") or [])},
        "minutes": int(t.get("minutes") or (t.get("plan") or {}).get("suggested_minutes") or 60),
        "title": t.get("title") or (t.get("plan") or {}).get("default_title") or "",
        "author": t.get("author") or "", "wm": t.get("wm") or "", "op": float(t.get("op", 0.08)),
        "order": t.get("order") or "random", "mix": bool(t.get("mix")), "avoid_used": bool(t.get("avoid_used", True)),
        "show_source": bool(t.get("show_source")), "answer_sheet": bool(t.get("answer_sheet", True)),
        "instructions": t.get("instructions") or "", "seed": int(t.get("seed") or 1),
        "require_ms": True, "min_conf": 0.22,
        "difficulty": t.get("difficulty") or "any", "strictness": t.get("strictness") or "strict",
        "use_thresholds": bool(t.get("use_thresholds", True)), "min_part_marks": int(t.get("min_part_marks") or 0),
        "min_question_marks": int(t.get("min_question_marks") or 0),
        "max_question_marks": int(t.get("max_question_marks") or 0),
    }


# ------------------------------------------------------------------ doc sending (handles >50 MB by splitting)
async def _send_document_retry(context, chat_id, path: Path, caption: str, attempts: int = 4):
    """Upload one document with long timeouts and automatic retries on network/timeout errors."""
    last = None
    for attempt in range(1, attempts + 1):
        try:
            with path.open("rb") as fh:
                await context.bot.send_document(
                    chat_id=chat_id, document=InputFile(fh, filename=path.name),
                    caption=caption[:1024])
            return
        except RetryAfter as err:
            wait = float(getattr(err, "retry_after", 5) or 5)
            last = err
            await asyncio.sleep(min(60.0, wait + 1.0))
        except (TimedOut, NetworkError) as err:
            last = err
            if attempt < attempts:
                await asyncio.sleep(2.0 * attempt)
        except Exception as err:  # httpx timeouts sometimes arrive as plain RuntimeError/TimeoutException
            msg = str(err).lower()
            if ("timed out" in msg or "timeout" in msg) and attempt < attempts:
                last = err
                await asyncio.sleep(2.0 * attempt)
            else:
                raise
    raise RuntimeError(f"Telegram upload timed out for {path.name} after {attempts} tries (last error: {last})")


async def send_pdf(context, chat_id, subject, path_str, caption):
    path = Path(path_str)
    if not path.exists():
        raise RuntimeError(f"File not found: {path.name}")
    if path.stat().st_size <= MAX_SEND_BYTES:
        await _send_document_retry(context, chat_id, path, caption)
        return
    parts = (await run_worker(subject, "split", {"path": str(path), "max_mb": 45}) or {}).get("parts") or []
    if not parts:
        raise RuntimeError(f"{path.name} is {human_size(path.stat().st_size)} - over Telegram's 50 MB bot limit, "
                           "and it could not be split.")
    for i, part in enumerate(parts, 1):
        p = Path(part)
        if p.stat().st_size > MAX_SEND_BYTES:
            raise RuntimeError(f"{path.name} part {i} is still {human_size(p.stat().st_size)} (one page larger "
                               "than Telegram allows). Build a smaller booklet/test, e.g. fewer topics.")
        await _send_document_retry(context, chat_id, p, f"{caption}  (part {i}/{len(parts)})")


async def send_pair(context, chat_id, subject, result, caption_qp, caption_ms):
    await send_pdf(context, chat_id, subject, result["qp"], caption_qp)
    if result.get("ms"):
        await send_pdf(context, chat_id, subject, result["ms"], caption_ms)


# ------------------------------------------------------------------ progress editing
def make_progress_editor(context, chat_id, message_id, title):
    state = {"last": 0.0}

    async def editor(frac, label):
        now = time.monotonic()
        if now - state["last"] < 2.0 and frac < 1.0:
            return
        state["last"] = now
        text = f"⏳ <b>{E(title)}</b>  {int(float(frac) * 100)}%\n{E(trunc(label, 160))}"
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id, message_id=message_id, text=text, parse_mode="HTML",
                reply_markup=kb([[("✖ Cancel", cb("job", "cancel"))]]))
        except Exception:
            pass

    return editor


# ================================================================== screens
def screen_subjects():
    rows = []
    keys = list(SUBJECTS)
    for i in range(0, len(keys), 2):
        row = []
        for key in keys[i:i + 2]:
            s = SUBJECTS[key]
            n = subject_counts(key)["questions"]
            suffix = f" · {n:,}" if n else " · empty"
            row.append((trunc(f"{s['code']} {s['name']}", 30) + suffix, cb("subj", "open", key)))
        rows.append(row)
    text = ("📚 <b>Past Paper Classifier</b>\n\nPick a subject. Booklets, tests and downloads are exactly "
            "what the desktop app makes - from the same library on this computer.")
    return text, kb(rows)


async def screen_subject_home(ud):
    key = ud["subject"]
    info = await get_info(key)
    c = info.get("counts") or {}
    s = SUBJECTS[key]
    text = (f"<b>{E(s['code'])} {E(s['name'])}</b> · {E(s['board'])} {E(s['level'])}\n"
            f"📊 {int(c.get('questions') or 0):,} questions · {int(c.get('papers') or 0)} papers"
            + (f" · ⚠️ {c.get('unclassified')} unclassified" if c.get("unclassified") else "") + "\n\n"
            "What would you like?")
    rows = [
        [("📚 Classified booklet", cb("bld")), ("📝 Make a test", cb("tst"))],
        [("⬇️ Get papers", cb("get")), ("🗂 History", cb("hist"))],
        [("📊 Library", cb("lib"))],
        [("🔀 Change subject", cb("home"))],
    ]
    return text, kb(rows)


async def screen_library(ud):
    info = await get_info(ud["subject"])
    c = info.get("counts") or {}
    s = SUBJECTS[ud["subject"]]
    by_cat = c.get("by_category") or {}
    labels = info.get("category_labels") or {}
    lines = [f"<b>{E(s['code'])} {E(s['name'])} — library</b>", "",
             f"Questions: <b>{int(c.get('questions') or 0):,}</b>  ·  Papers cut: {c.get('papers') or 0}  ·  "
             f"Files: {c.get('files') or 0}",
             f"Checked by hand: {c.get('checked') or 0}  ·  Unclassified: {c.get('unclassified') or 0}  ·  "
             f"Waiting to be cut: {c.get('pending') or 0}  ·  Papers with warnings: {c.get('warnings') or 0}"]
    if by_cat:
        lines.append("")
        for cat in info.get("categories") or []:
            if by_cat.get(cat):
                lines.append(f"• {E(labels.get(cat, cat))}: <b>{by_cat[cat]:,}</b>")
    if info.get("years_range"):
        lines.append(f"\nDefault years: {info['years_default'][0]}–{info['years_default'][1]} "
                     f"(range {info['years_range'][0]}–{info['years_range'][1]})")
    return "\n".join(lines), kb(back_row("subj"))


def toggle_row(label, on, screen, action, arg=""):
    return [(f"{'✅' if on else '▫️'} {label}", cb(screen, action, arg))]


# ---- build screens
def build_recap(info, b):
    labels = info.get("category_labels") or {}
    picked = b.get("picked_topics") or []
    grp_label = b.get("grouping") or "subject default"
    if info.get("build_by_unit"):
        grp_line = f"Unit: {b.get('unit_sel') or '(first unit)'}"
    else:
        names = {g["key"]: g["name"] for g in info.get("build_groupings") or []}
        grp_line = f"Grouping: {names.get(grp_label, grp_label) if b.get('grouping') else 'subject default'}"
    cover = b.get("cover_style") or "auto (my picture if set)"
    return (f"Paper: <b>{E(labels.get(b.get('category'), b.get('category')))}</b>\n"
            f"Chapters: <b>{f'{len(picked)} picked' if picked else 'all'}</b>\n{grp_line}\n"
            f"Years: {b['years'][0] if b.get('years') else '?'}–{b['years'][1] if b.get('years') and len(b['years']) > 1 else '?'}  ·  "
            f"Sessions: {', '.join(b.get('sessions') or []) or 'none'}\n"
            f"QR: {b.get('qr_mode')}  ·  Cover: {cover}  ·  Duplicates: {'yes' if b.get('dups') else 'no'}")


async def screen_build_main(ud):
    info = await get_info(ud["subject"])
    ensure_state(ud, info)
    b = ud["build"]
    second = "Unit" if info.get("build_by_unit") else "Grouping"
    rows = [
        [("Paper type", cb("bld", "cat")), ("Chapters", cb("bld", "chapters"))],
        [(second, cb("bld", "grouping")), ("Years", cb("bld", "years"))],
        [("Sessions", cb("bld", "sessions")), ("Options", cb("bld", "opts"))],
        [("✔️ Review & build", cb("bld", "confirm"))],
        [("⬅️ Subject", cb("subj"))],
    ]
    return f"📚 <b>Classified booklet</b>\n\n{build_recap(info, b)}", kb(rows)


async def screen_build_cat(ud):
    info = await get_info(ud["subject"])
    b = ud["build"]
    labels = info.get("category_labels") or {}
    rows = [[(f"{'✅' if b.get('category') == c else '▫️'} {trunc(labels.get(c, c), 44)}",
              cb("bld", "setcat", c))] for c in info.get("categories") or []]
    rows.append([("⬅️ Back", cb("bld"))])
    return "📄 <b>Paper type</b>\nPick which paper type the booklet is made of:", kb(rows)


async def screen_build_grouping(ud):
    info = await get_info(ud["subject"])
    b = ud["build"]
    if info.get("build_by_unit"):
        unit_topics = {u["name"]: u.get("topics") or [] for u in info.get("build_unit_topics") or []}
        rows = [[(f"{'✅' if b.get('unit_sel') == u else '▫️'} {trunc(u, 44)}"
                  + (f" ({len(unit_topics[u])} topics)" if unit_topics.get(u) else ""),
                  cb("bld", "setunit", str(i)))] for i, u in enumerate(info.get("build_units") or [])]
        title = "Choose the unit (this subject makes one booklet per unit). Its topics:\n\n" + "\n".join(
            f"• <b>{E(u)}</b> — {E(', '.join(unit_topics.get(u) or []))}"
            for u in info.get("build_units") or [])
    else:
        rows = [[("▫️ Subject default", cb("bld", "setgrp", ""))]]
        rows += [[(f"{'✅' if b.get('grouping') == g['key'] else '▫️'} {trunc(g['name'], 44)}",
                   cb("bld", "setgrp", g["key"]))] for g in info.get("build_groupings") or []]
        title = "How topics are grouped into chapters:"
    rows.append([("⬅️ Back", cb("bld"))])
    return f"🧩 <b>{'Unit' if info.get('build_by_unit') else 'Grouping'}</b>\n{title}", kb(rows)


async def refresh_build_check(ud):
    info = await get_info(ud["subject"])
    b = ud["build"]
    check = await run_worker(ud["subject"], "build_check", {"settings": build_settings(b)})
    b["check"] = check
    return check


def toggle_picked_chapter(b, chapters, idx) -> bool:
    """Toggle chapter `idx` in a booklet pick (empty pick = all chapters)."""
    if not (0 <= idx < len(chapters)):
        return False
    name = chapters[idx]["name"]
    picked = list(b.get("picked_topics") or [])
    if not picked:
        picked = [c["name"] for c in chapters]
    if name in picked:
        picked.remove(name)
    else:
        picked.append(name)
    b["picked_topics"] = picked
    return True


async def screen_build_chapters(ud):
    """Chapter list with each chapter's topics spelled out (build_check carries them per chapter)."""
    info = await get_info(ud["subject"])
    b = ud["build"]
    page = int(ud.get("page_bld_ch") or 0)
    check = b.get("check")
    if not check:
        check = await refresh_build_check(ud)
    chapters = check.get("chapters") or []
    picked = set(b.get("picked_topics") or [])
    _chunk, page, pages = paginate(chapters, page, 8)
    rows = []
    lines = [f"📑 <b>Chapters</b> ({len(picked) if picked else 'all'} of {len(chapters)})",
             "Tap to include/exclude. “All” is the default.",
             "Tap <b>Topics ▸</b> on a chapter to see its topics.", ""]
    for idx in range(page * 8, min(len(chapters), page * 8 + 8)):
        ch = chapters[idx]
        name = ch["name"]
        on = (not picked) or (name in picked)
        rows.append([(f"{'✅' if on else '▫️'} {trunc(name, 40)}", cb("bld", "togch", str(idx))),
                     ("Topics ▸", cb("bld", "chtopics", str(idx)))])
        lines.append(f"• <b>{E(name)}</b> — {E(', '.join(ch.get('topics') or [name]))}")
    rows.append([("All chapters", cb("bld", "allch")), ("None picked", cb("bld", "noch"))])
    rows += page_row("bld", page, pages, "chpage")
    rows.append([("⬅️ Back", cb("bld"))])
    return "\n".join(lines), kb(rows)


async def screen_build_chapter_topics(ud):
    """One booklet chapter and the topics it collects (the booklet picks whole chapters)."""
    info = await get_info(ud["subject"])
    b = ud["build"]
    check = b.get("check")
    if not check:
        check = await refresh_build_check(ud)
    chapters = check.get("chapters") or []
    idx = int(ud.get("bld_ch_idx") or 0)
    if not (0 <= idx < len(chapters)):
        return await screen_build_chapters(ud)
    ch = chapters[idx]
    picked = set(b.get("picked_topics") or [])
    on = (not picked) or (ch["name"] in picked)
    topics = list(ch.get("topics") or [ch["name"]])
    lines = [f"📑 <b>{E(ch['name'])}</b>", "", "Topics in this chapter:"]
    lines += [f"• {E(tp)}" for tp in topics]
    rows = [[(f"{'✅' if on else '▫️'} {'Exclude' if on else 'Include'} this chapter",
              cb("bld", "togchstay", str(idx)))],
            [("⬅️ Chapters", cb("bld", "chapters"))]]
    return "\n".join(lines), kb(rows)


async def screen_build_years(ud):
    info = await get_info(ud["subject"])
    b = ud["build"]
    lo, hi = info.get("years_range") or [2010, 2026]
    rows = [
        [("✏️ Type years (e.g. 2019-2025)", cb("bld", "years_text"))],
        [("Use subject default", cb("bld", "years_default")), ("Full range", cb("bld", "years_full"))],
        [("⬅️ Back", cb("bld"))],
    ]
    return (f"📅 <b>Years</b>\nCurrently: <b>{b['years'][0]}–{b['years'][1]}</b>\n"
            f"Allowed: {lo}–{hi}. Questions from a chapter's own years (if the subject sets them) always win, "
            "like on desktop."), kb(rows)


async def screen_build_sessions(ud):
    info = await get_info(ud["subject"])
    b = ud["build"]
    names = info.get("session_names") or {}
    rows = [toggle_row(f"{names.get(s, s)} ({s})", s in (b.get("sessions") or []), "bld", "togsess", s)
            for s in info.get("sessions") or []]
    rows.append([("⬅️ Back", cb("bld"))])
    return "🗓 <b>Sessions</b>", kb(rows)


def opt_rows(screen, state, specs):
    rows = []
    for key, label in specs:
        rows.append(toggle_row(label, bool(state.get(key)), screen, "tog_" + key))
    return rows


QR_MODES = ("off", "online", "link", "text")


async def screen_build_opts(ud):
    info = await get_info(ud["subject"])
    b = ud["build"]
    cover_exists = bool(((info.get("covers") or {}).get(b.get("category")) or {}).get("exists"))
    rows = opt_rows("bld", b, [
        ("require_ms", "Only questions with a mark scheme"),
        ("drop_removed", "Drop removed syllabus parts"),
        ("newpage", "New page per chapter"),
        ("per_topic", "Restart numbering per chapter"),
        ("show_also", "Show “also in” chapters"),
        ("dividers", "Divider pages"),
        ("dups", "Include duplicates"),
    ])
    rows.append([(f"QR codes: {b.get('qr_mode')}", cb("bld", "qr_next"))])
    if b.get("qr_mode") == "link":
        rows.append([(f"QR web address: {trunc(b.get('qr_url') or 'not set', 26)}", cb("bld", "qrurl_text"))])
    rows.append([(f"Cover: {b.get('cover_style') or 'auto'}" + ("" if cover_exists else " (no picture saved)"),
                  cb("bld", "cover_next"))])
    rows.append([
        (f"Title: {trunc(b.get('title') or 'default', 18)}", cb("bld", "title_text")),
        (f"Author: {trunc(b.get('author') or '—', 14)}", cb("bld", "author_text")),
    ])
    rows.append([
        (f"Watermark: {trunc(b.get('wm') or '—', 14)}", cb("bld", "wm_text")),
        (f"Opacity: {b.get('op')}", cb("bld", "op_text")),
    ])
    rows.append([("⬅️ Back", cb("bld"))])
    return "⚙️ <b>Booklet options</b>\nSame switches as the desktop Build screen:", kb(rows)


async def screen_build_confirm(ud):
    info = await get_info(ud["subject"])
    b = ud["build"]
    check = await refresh_build_check(ud)
    n = check.get("n_match") or 0
    text = (f"✔️ <b>Review booklet</b>\n\n{build_recap(info, b)}\n\n"
            f"Questions that will be included: <b>{n:,}</b>  ·  Chapters: {len(check.get('chapters') or [])}\n"
            f"Unclassified in this paper type: {check.get('n_unclassified') or 0}")
    rows = []
    if int(check.get("missing_todo") or 0):
        text += (f"\n\n⬇️ {check['missing_todo']} paper file(s) are not downloaded yet "
                 f"(~{human_size((check.get('missing_kb') or 0) * 1024)}). Building will download them first, "
                 "then cut and sort them - that can take a few minutes.")
        rows.append([("⬇️ Download papers + build", cb("bld", "run"))])
    elif check.get("why_not"):
        text += f"\n\n⚠️ {E(check['why_not'])}"
    else:
        rows.append([("▶️ Build booklet", cb("bld", "run"))])
    rows.append([("⬅️ Back to settings", cb("bld"))])
    return text, kb(rows)


# ---- test screens
def test_recap(info, t):
    papers = {p["key"]: p for p in info.get("test_papers") or []}
    diff = {d["key"]: d["label"] for d in info.get("difficulty_levels") or []}
    strict = {s["key"]: s["label"].split(" (")[0] for s in info.get("strictness_modes") or []}
    eff_topics = test_topics_effective(info, t)
    lengths = ", ".join(f"{k}: {v[1]} {v[0]}" for k, v in (t.get("lengths") or {}).items() if k in (t.get("papers") or []))
    mn, mx = int(t.get("min_question_marks") or 0), int(t.get("max_question_marks") or 0)
    qrange = (f"{mn}–{mx}" if mn and mx else (f"≥ {mn}" if mn else (f"≤ {mx}" if mx else "any")))
    chapters = test_chapters(info)
    n_chosen = len(picked_test_chapters(info, t))
    first_line = (f"Chapters: <b>{n_chosen} of {len(chapters)} picked</b>"
                  + (f" · {len(t.get('units') or [])} units" if t.get("units") else "")
                  + (f" · {len(eff_topics)} topics" if eff_topics else "")
                  + (f" · {len(t.get('excluded_topics') or [])} topic(s) excluded in chapters"
                     if n_chosen and t.get("excluded_topics") else "") + "\n")
    return (first_line
            + f"Papers: <b>{', '.join(t.get('papers') or []) or 'none'}</b>\n"
            f"Years: {t['years'][0]}–{t['years'][1]}  ·  Sessions: {', '.join(t.get('sessions') or [])}\n"
            f"Length: {E(lengths) if lengths else '—'}\n"
            f"Marks per question: <b>{E(qrange)}</b> (structured; MCQs fixed 1m)\n"
            f"Difficulty: {E(diff.get(t.get('difficulty'), t.get('difficulty')))}  ·  Precision: {E(strict.get(t.get('strictness'), ''))}\n"
            f"Time: {t.get('minutes') or ((t.get('plan') or {}).get('suggested_minutes') or 'auto')} minutes")


async def screen_test_main(ud):
    info = await get_info(ud["subject"])
    ensure_state(ud, info)
    t = ud["test"]
    rows = [
        [("1 · Chapters", cb("tst", "chapters")), ("2 · Papers", cb("tst", "papers"))],
        [("Years", cb("tst", "years")), ("Sessions", cb("tst", "sessions"))],
        [("3 · Lengths", cb("tst", "lengths")), ("Options", cb("tst", "opts"))],
        [("✅ Preview & create test", cb("tst", "plan"))],
        [("⬅️ Subject", cb("subj"))],
    ]
    return f"📝 <b>Make a test (exam)</b>\n\n{test_recap(info, t)}", kb(rows)


async def screen_test_chapters(ud):
    """Step 1: all chapters (the subject's default grouping) in one flat list; units follow.

    Each chapter's topics (and syllabus units) are listed in the message text - chapter names alone
    hide them (0620: "Moles" is the topic Stoichiometry & the Mole, and its "Atomic Structure"
    chapter spans Units 1-2). Topics ▸ drills into one chapter to pick its topics individually.
    """
    info = await get_info(ud["subject"])
    t = ud["test"]
    chapters = test_chapters(info)
    picked = {c["name"] for c in picked_test_chapters(info, t)}
    excluded = set(t.get("excluded_topics") or [])
    page = int(ud.get("page_tst_ch") or 0)
    chunk, page, pages = paginate(list(range(len(chapters))), page, 8)
    rows = []
    lines = [f"📚 <b>Chapters</b> ({len(picked)} of {len(chapters)} picked)",
             "Tap a chapter to include/exclude it — units and papers follow automatically.",
             "Tap <b>Topics ▸</b> on a chapter to see and pick its individual topics.", ""]
    for i in chunk:
        ch = chapters[i]
        # Tag with the syllabus units the chapter's topics belong to, whatever the grouping heading
        # is (flat schemes like 0620's Adel list have unit "" but their chapters still span units).
        tag = ", ".join(f"U{n}" for n in ch.get("units") or [])
        label = f"{tag} · {trunc(ch['name'], 38)}" if tag else trunc(ch["name"], 40)
        on = ch["name"] in picked
        rows.append([(f"{'✅' if on else '▫️'} {label}", cb("tst", "togch", str(i))),
                     ("Topics ▸", cb("tst", "chtopics", str(i)))])
        unit_names = ", ".join(test_unit_names(info, ch))
        n_ex = sum(1 for tp in ch.get("topics") or [] if tp in excluded)
        lines.append(f"• <b>{E(ch['name'])}</b>" + (f" ({E(unit_names)})" if unit_names else "")
                     + f" — {E(', '.join(ch.get('topics') or []))}"
                     + (f" [{n_ex} excluded]" if n_ex and on else ""))
    rows.append([("All chapters", cb("tst", "allch")), ("Clear", cb("tst", "clearch"))])
    rows += page_row("tst", page, pages, "chpage")
    rows.append([("⬅️ Back", cb("tst"))])
    return "\n".join(lines), kb(rows)


async def screen_test_chapter_topics(ud):
    """Topics of one chapter, each togglable (the desktop's optional per-topic narrowing)."""
    info = await get_info(ud["subject"])
    t = ud["test"]
    chapters = test_chapters(info)
    idx = int(ud.get("tst_ch_idx") or 0)
    if not (0 <= idx < len(chapters)):
        return await screen_test_chapters(ud)
    ch = chapters[idx]
    on = ch["name"] in {c["name"] for c in picked_test_chapters(info, t)}
    excluded = set(t.get("excluded_topics") or [])
    topics = list(ch.get("topics") or [])
    unit_names = ", ".join(test_unit_names(info, ch))
    rows = [toggle_row(trunc(tp, 44), on and tp not in excluded, "tst", "togtopic", f"{idx}.{j}")
            for j, tp in enumerate(topics)]
    if topics:
        rows.append([("All topics in this chapter", cb("tst", "alltopics", str(idx)))])
    rows.append([(f"{'✅' if on else '▫️'} {'Exclude' if on else 'Include'} whole chapter",
                  cb("tst", "togchstay", str(idx)))])
    rows.append([("⬅️ Chapters", cb("tst", "chapters"))])
    text = (f"📑 <b>{E(ch['name'])}</b>" + (f"\nUnits: {E(unit_names)}" if unit_names else "")
            + "\n\nTopics in this chapter — tap to include/exclude just that topic"
            + ("" if on else "\n(this chapter is currently excluded — tapping a topic includes the chapter):"))
    return text, kb(rows)


async def screen_test_papers(ud):
    info = await get_info(ud["subject"])
    t = ud["test"]
    selected_units = set(t.get("units") or [])
    fit = set()
    for u in info.get("test_units") or []:
        if u["name"] in selected_units:
            fit.update(u.get("papers") or [])
    rows = []
    for p in info.get("test_papers") or []:
        mark = "✅" if p["key"] in (t.get("papers") or []) else "▫️"
        fits = "✓" if (not selected_units or p["key"] in fit) else "✗ not for these units"
        rows.append([(f"{mark} {trunc(p['label'], 40)}", cb("tst", "togpaper", p["key"]))]
                    + ([(fits, cb("tst", "noop"))] if fits.startswith("✗") else []))
    rows.append([("⬅️ Back", cb("tst"))])
    return "📄 <b>Papers</b>\nModel the test on these exam papers:", kb(rows)


async def screen_test_years(ud):
    info = await get_info(ud["subject"])
    t = ud["test"]
    lo, hi = info.get("years_range") or [2010, 2026]
    rows = [
        [("✏️ Type years (e.g. 2019-2025)", cb("tst", "years_text"))],
        [("Use subject default", cb("tst", "years_default")), ("Full range", cb("tst", "years_full"))],
        [("⬅️ Back", cb("tst"))],
    ]
    return (f"📅 <b>Past-paper years</b>\nCurrently: <b>{t['years'][0]}–{t['years'][1]}</b>\nAllowed: {lo}–{hi}."), kb(rows)


async def screen_test_sessions(ud):
    info = await get_info(ud["subject"])
    t = ud["test"]
    names = info.get("session_names") or {}
    rows = [toggle_row(f"{names.get(s, s)} ({s})", s in (t.get("sessions") or []), "tst", "togsess", s)
            for s in info.get("sessions") or []]
    rows.append([("⬅️ Back", cb("tst"))])
    return "🗓 <b>Sessions</b>", kb(rows)


async def screen_test_lengths(ud):
    info = await get_info(ud["subject"])
    t = ud["test"]
    papers = {p["key"]: p for p in info.get("test_papers") or []}
    if not t.get("papers"):
        return "📏 <b>Lengths</b>\nPick at least one paper first (step 2).", kb(back_row("tst"))
    rows = []
    for key in t["papers"]:
        p = papers.get(key, {})
        mode, n = (t.get("lengths") or {}).get(key, ["marks", p.get("marks", 0)])
        rows.append([(f"{E(p.get('name', key))}: {n} {mode}", cb("tst", "lenpaper", key))])
    rows.append([("⬅️ Back", cb("tst"))])
    return "📏 <b>Test length per paper</b>\nTap a paper to change how much of it the test uses:", kb(rows)


async def screen_test_lenpaper(ud, key):
    info = await get_info(ud["subject"])
    t = ud["test"]
    papers = {p["key"]: p for p in info.get("test_papers") or []}
    p = papers.get(key, {})
    mode, n = (t.get("lengths") or {}).get(key, ["marks", p.get("marks", 0)])
    rows = []
    if not p.get("mcq"):
        rows.append([(f"Count in: {mode} (tap to switch)", cb("tst", "lenmode", key))])
    full = int(p.get("marks") or 0)
    rows.append([("Full paper", cb("tst", "lenfull", key)), ("Half paper", cb("tst", "lenhalf", key))])
    rows.append([("−5", cb("tst", "lenadd", f"{key}.-5")), ("−1", cb("tst", "lenadd", f"{key}.-1")),
                 ("+1", cb("tst", "lenadd", f"{key}.+1")), ("+5", cb("tst", "lenadd", f"{key}.+5"))])
    rows.append([(f"✏️ Type exact number (now {n})", cb("tst", "lennum_text", key))])
    rows.append([("⬅️ Lengths", cb("tst", "lengths"))])
    full_txt = ""
    if full:
        full_txt = f"\nA full paper is {full} {'questions' if p.get('mcq') else 'marks'}"
        if not p.get("mcq"):
            qn = p.get("question_count")
            full_txt += f" (about {qn} questions)" if qn else ""
        full_txt += "."
    return (f"📏 <b>{E(p.get('label', key))}</b>\nCurrent: <b>{n} {mode}</b>" + full_txt), kb(rows)


async def screen_test_opts(ud):
    info = await get_info(ud["subject"])
    t = ud["test"]
    diffs = info.get("difficulty_levels") or []
    diff_label = next((d["label"] for d in diffs if d["key"] == t.get("difficulty")), t.get("difficulty"))
    stricts = info.get("strictness_modes") or []
    strict_label = next((s["label"].split(" (")[0] for s in stricts if s["key"] == t.get("strictness")), t.get("strictness"))
    mn, mx = int(t.get("min_question_marks") or 0), int(t.get("max_question_marks") or 0)
    rows = [
        [(f"Difficulty: {diff_label}", cb("tst", "diff_next"))],
        [(f"Chapter precision: {strict_label}", cb("tst", "strict_next"))],
        [
            (f"Min marks/Q: {mn or 'any'}", cb("tst", "minq_text")),
            (f"Max marks/Q: {mx or 'any'}", cb("tst", "maxq_text")),
        ],
    ]
    rows += opt_rows("tst", t, [
        ("use_thresholds", "Use grade thresholds for difficulty"),
        ("avoid_used", "Avoid questions already used in tests"),
        ("mix", "Mix topics instead of grouping"),
        ("show_source", "Print source paper on each question"),
        ("answer_sheet", "MCQ answer sheet page"),
    ])
    rows.append([
        (f"Minutes: {t.get('minutes') or 'auto'}", cb("tst", "minutes_text")),
        (f"Title: {trunc(t.get('title') or 'auto', 16)}", cb("tst", "title_text")),
    ])
    rows.append([
        (f"Author: {trunc(t.get('author') or '—', 14)}", cb("tst", "author_text")),
        (f"Watermark: {trunc(t.get('wm') or '—', 12)}", cb("tst", "wm_text")),
    ])
    rows.append([(f"Instructions: {trunc(t.get('instructions') or 'standard', 30)}…", cb("tst", "instr_text"))])
    rows.append([("⬅️ Back", cb("tst"))])
    return ("⚙️ <b>Test options</b>\nSame switches as the desktop Create-a-test screen."
            "\nMarks/Q cuts structured questions into safe standalone top-level parts; MCQs are fixed at 1 mark and excluded if outside the range.", kb(rows))


async def screen_test_plan(ud):
    info = await get_info(ud["subject"])
    t = ud["test"]
    if not t.get("units") or not t.get("papers"):
        return ("🔎 <b>Plan</b>\nPick chapters (step 1) and at least one paper (step 2) first.", kb(back_row("tst")))
    plan = await run_worker(ud["subject"], "test_plan", {"body": test_settings(info, t)})
    t["plan"] = plan
    sm = plan.get("summary") or {}
    lines = []
    errors = [i for i in plan.get("issues") or [] if i.get("level") == "error"]
    warns = [i for i in plan.get("issues") or [] if i.get("level") == "warning"]
    if plan.get("ok"):
        lines.append("✅ <b>This test can be built.</b>")
    else:
        lines.append("⛔ <b>This test cannot be built yet:</b>")
    for i in errors:
        lines.append(f"• {E(i.get('title'))} — {E(i.get('detail'))}")
    for i in warns[:8]:
        lines.append(f"⚠️ {E(i.get('title'))}" + (f" — {E(trunc(i.get('detail') or '', 120))}" if i.get('detail') else ""))
    lines.append(f"\nQuestions: <b>{sm.get('questions', 0)}</b> · Marks: <b>{sm.get('marks', 0)}</b> · "
                 f"Avg difficulty: {E(sm.get('avg_difficulty_band', '—'))} ({float(sm.get('avg_difficulty') or 0):.2f}) · "
                 f"Chapter purity: {round(float(sm.get('avg_purity') or 0) * 100)}%")
    lines.append(f"Suggested time: <b>{plan.get('suggested_minutes')} min</b> ({E(plan.get('duration_text') or '')})")
    for key, p in (plan.get("picked") or {}).items():
        lines.append(f"• {E(p.get('label', key))}: {p.get('questions')} questions, {p.get('marks')} marks")
    rej = plan.get("rejected_count") or {}
    if any(rej.values()):
        lines.append("\nRejected while checking: " + ", ".join(f"{E(k)}: {v}" for k, v in rej.items() if v))
    rows = []
    if plan.get("ok"):
        rows.append([("✅ Create test now (PDF + mark scheme)", cb("tst", "run"))])
    rows.append([("⬅️ Change settings", cb("tst"))])
    return "\n".join(lines), kb(rows)


# ---- get papers screens
def get_recap(info, g):
    labels = info.get("category_labels") or {}
    return (f"Paper types: <b>{', '.join(E(labels.get(c, c)) for c in g.get('categories') or []) or 'none'}</b>\n"
            f"Years: {g['years'][0]}–{g['years'][1]}  ·  Sessions: {', '.join(g.get('sessions') or [])}")


async def screen_get_main(ud):
    info = await get_info(ud["subject"])
    ensure_state(ud, info)
    g = ud["get"]
    rows = [
        [("Paper types", cb("get", "cats")), ("Years", cb("get", "years"))],
        [("Sessions", cb("get", "sessions"))],
        [("🔎 Check what's missing", cb("get", "confirm"))],
        [("⬅️ Subject", cb("subj"))],
    ]
    return f"⬇️ <b>Get papers</b>\n\n{get_recap(info, g)}\n\nDownloads the originals, cuts every question out, matches mark schemes and sorts them into topics - then they're in the library for booklets and tests.", kb(rows)


async def screen_get_cats(ud):
    info = await get_info(ud["subject"])
    g = ud["get"]
    labels = info.get("category_labels") or {}
    rows = [toggle_row(trunc(labels.get(c, c), 44), c in (g.get("categories") or []), "get", "togcat", c)
            for c in info.get("categories") or []]
    rows.append([("⬅️ Back", cb("get"))])
    return "⬇️ <b>Paper types to download</b>", kb(rows)


async def screen_get_years(ud):
    info = await get_info(ud["subject"])
    g = ud["get"]
    lo, hi = info.get("years_range") or [2010, 2026]
    rows = [
        [("✏️ Type years (e.g. 2019-2025)", cb("get", "years_text"))],
        [("Use subject default", cb("get", "years_default")), ("Full range", cb("get", "years_full"))],
        [("⬅️ Back", cb("get"))],
    ]
    return f"📅 <b>Years</b>\nCurrently: <b>{g['years'][0]}–{g['years'][1]}</b>\nAllowed: {lo}–{hi}.", kb(rows)


async def screen_get_sessions(ud):
    info = await get_info(ud["subject"])
    g = ud["get"]
    names = info.get("session_names") or {}
    rows = [toggle_row(f"{names.get(s, s)} ({s})", s in (g.get("sessions") or []), "get", "togsess", s)
            for s in info.get("sessions") or []]
    rows.append([("⬅️ Back", cb("get"))])
    return "🗓 <b>Sessions</b>", kb(rows)


async def screen_get_confirm(ud):
    info = await get_info(ud["subject"])
    g = ud["get"]
    est = await run_worker(ud["subject"], "papers_estimate",
                           {"years": g.get("years"), "sessions": g.get("sessions"),
                            "categories": g.get("categories")})
    g["estimate"] = est
    text = (f"⬇️ <b>Download & prepare</b>\n\n{get_recap(info, g)}\n\n"
            f"Papers in this selection: {est.get('files', 0)}\n"
            f"Not downloaded yet: <b>{est.get('todo', 0)}</b> (~{human_size((est.get('kb') or 0) * 1024)})")
    rows = [
        [("⬇️ Download + prepare", cb("get", "run"))],
        [("🔪 Prepare what's already downloaded", cb("get", "prepare"))],
        [("⬅️ Back", cb("get"))],
    ]
    return text, kb(rows)


# ---- history screens
async def load_history(ud):
    items = await run_worker(ud["subject"], "history", {})
    ud["history"] = items
    return items


async def screen_history(ud):
    items = ud.get("history")
    if items is None:
        items = await load_history(ud)
    page = int(ud.get("page_hist") or 0)
    chunk, page, pages = paginate(list(range(len(items))), page, 8)
    rows = []
    for i in chunk:
        it = items[i]
        icon = "📚" if it.get("kind") == "booklet" else "📝"
        label = f"{icon} {trunc(it.get('title') or it.get('qp'), 30)} · {human_date(it.get('made'))}"
        rows.append([(label, cb("hist", "item", str(i)))])
    rows += page_row("hist", page, pages, "page")
    rows.append([("🔄 Refresh", cb("hist", "refresh"))])
    rows.append([("⬅️ Subject", cb("subj"))])
    if not items:
        return "🗂 <b>History</b>\nNothing built yet for this subject.", kb(rows)
    return "🗂 <b>History</b>\nTap a booklet or test to resend or delete it:", kb(rows)


async def screen_history_item(ud, idx):
    items = ud.get("history") or []
    if idx < 0 or idx >= len(items):
        return "🗂 <b>History</b>\nThat item is gone - refresh the list.", kb(back_row("hist", "⬅️ History"))
    it = items[idx]
    kind = "Booklet" if it.get("kind") == "booklet" else "Test"
    extra = ""
    if it.get("questions") is not None:
        extra += f"\nQuestions: {it['questions']}"
    if it.get("marks") is not None:
        extra += f"  ·  Marks: {it['marks']}"
    text = (f"{'📚' if it.get('kind') == 'booklet' else '📝'} <b>{E(it.get('title') or it.get('qp'))}</b>\n"
            f"{kind} · {human_date(it.get('made'))} · {human_size(it.get('size'))}{extra}\n"
            f"<code>{E(it.get('qp') or '')}</code>")
    rows = [
        [("📤 Send PDFs again", cb("hist", "send", str(idx)))],
        [("🗑 Delete", cb("hist", "delask", str(idx)))],
        [("⬅️ History", cb("hist"))],
    ]
    return text, kb(rows)


# ================================================================== router
async def edit(query, text_kb):
    text, markup = text_kb
    try:
        await query.edit_message_text(text=text, reply_markup=markup, parse_mode="HTML")
    except Exception as err:
        if "message is not modified" not in str(err).lower():
            raise


async def answer(query, text="", alert=False):
    try:
        await query.answer(text=text, show_alert=alert)
    except Exception:
        pass


def parse_years(text_value, info):
    import re
    nums = [int(x) for x in re.findall(r"\d{4}", text_value or "")]
    if len(nums) < 2:
        return None
    lo, hi = sorted(nums[:2])
    rlo, rhi = info.get("years_range") or [1900, 2100]
    lo, hi = max(lo, rlo), min(hi, rhi)
    return [lo, hi] if lo <= hi else None


async def render(ud, screen, query, arg=""):
    """Render a screen onto the callback's message."""
    if screen == "home":
        await edit(query, screen_subjects())
    elif screen == "subj":
        await edit(query, await screen_subject_home(ud))
    elif screen == "lib":
        await edit(query, await screen_library(ud))
    elif screen == "bld":
        sub = arg or "main"
        if sub == "cat":
            await edit(query, await screen_build_cat(ud))
        elif sub == "grouping":
            await edit(query, await screen_build_grouping(ud))
        elif sub == "chapters":
            ud["page_bld_ch"] = ud.get("page_bld_ch") or 0
            await edit(query, await screen_build_chapters(ud))
        elif sub == "chtopics":
            await edit(query, await screen_build_chapter_topics(ud))
        elif sub == "years":
            await edit(query, await screen_build_years(ud))
        elif sub == "sessions":
            await edit(query, await screen_build_sessions(ud))
        elif sub == "opts":
            await edit(query, await screen_build_opts(ud))
        elif sub == "confirm":
            await edit(query, await screen_build_confirm(ud))
        else:
            await edit(query, await screen_build_main(ud))
    elif screen == "tst":
        sub = arg or "main"
        if sub == "chapters":
            await edit(query, await screen_test_chapters(ud))
        elif sub == "chtopics":
            await edit(query, await screen_test_chapter_topics(ud))
        elif sub == "papers":
            await edit(query, await screen_test_papers(ud))
        elif sub == "years":
            await edit(query, await screen_test_years(ud))
        elif sub == "sessions":
            await edit(query, await screen_test_sessions(ud))
        elif sub == "lengths":
            await edit(query, await screen_test_lengths(ud))
        elif sub == "lenpaper":
            await edit(query, await screen_test_lenpaper(ud, ud.get("len_key") or ""))
        elif sub == "opts":
            await edit(query, await screen_test_opts(ud))
        elif sub == "plan":
            await edit(query, await screen_test_plan(ud))
        else:
            await edit(query, await screen_test_main(ud))
    elif screen == "get":
        sub = arg or "main"
        if sub == "cats":
            await edit(query, await screen_get_cats(ud))
        elif sub == "years":
            await edit(query, await screen_get_years(ud))
        elif sub == "sessions":
            await edit(query, await screen_get_sessions(ud))
        elif sub == "confirm":
            await edit(query, await screen_get_confirm(ud))
        else:
            await edit(query, await screen_get_main(ud))
    elif screen == "hist":
        if arg == "item":
            await edit(query, await screen_history_item(ud, int(ud.get("hist_idx") or 0)))
        else:
            await edit(query, await screen_history(ud))
    else:
        await edit(query, await screen_subject_home(ud))


async def start_job(context, ud, query, title, coro_factory, done_caption):
    """Runs a long worker job in the background, editing the current message with progress."""
    chat_id = query.message.chat_id
    message_id = query.message.message_id
    job_ref = {"proc": None, "cancel": False}
    ud["job"] = job_ref
    ud["busy"] = True
    editor = make_progress_editor(context, chat_id, message_id, title)
    await editor(0.02, "Starting…")
    try:
        result = await coro_factory(editor, job_ref)
    except JobCancelled:
        ud["busy"] = False
        await context.bot.edit_message_text(
            chat_id=chat_id, message_id=message_id, text="✖️ Cancelled. Nothing was sent.",
            parse_mode="HTML", reply_markup=kb([[("⬅️ Subject", cb("subj"))]]))
        return None
    except Exception as err:
        ud["busy"] = False
        await context.bot.edit_message_text(
            chat_id=chat_id, message_id=message_id,
            text=f"⛔ <b>{E(title)} failed</b>\n\n{E(str(err))[:700]}",
            parse_mode="HTML", reply_markup=kb([[("⬅️ Subject", cb("subj"))]]))
        return None
    ud["busy"] = False
    return result


async def run_and_send(context, ud, query, subject, action, payload, title, qp_caption, ms_caption):
    async def factory(editor, job_ref):
        result = await run_worker(subject, action, payload, progress_cb=editor, job_ref=job_ref)
        try:
            await context.bot.send_message(chat_id=query.message.chat_id,
                                           text="📤 Sending PDFs…", parse_mode="HTML")
        except Exception:
            pass
        if action in ("build", "test_build"):
            try:
                await send_pair(context, query.message.chat_id, subject, result, qp_caption, ms_caption)
            except Exception as err:
                raise RuntimeError(
                    f"The PDF was built and saved, but sending it failed: {err}. "
                    "You can resend it from History, or try building again.") from err
        return result

    result = await start_job(context, ud, query, title, factory, "")
    return result


# ------------------------------------------------------------------ handlers
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    log.info("/start from %s (@%s)", update.effective_user.id,
             getattr(update.effective_user, "username", None))
    if not is_allowed(update.effective_user.id):
        await reject(update)
        return
    ud = context.user_data
    ud.pop("subject", None)
    text, markup = screen_subjects()
    await update.message.reply_text(text, reply_markup=markup, parse_mode="HTML")


async def cmd_pair(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = " ".join(context.args or [])
    uid = update.effective_user.id
    if is_allowed(uid):
        await update.message.reply_text("✅ You're already allowed to use this bot.")
        return
    if PAIRING_CODE and code.strip() == PAIRING_CODE:
        pair_user(uid)
        await update.message.reply_text("✅ Paired! Send /start to begin.")
    else:
        await reject(update)


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ud = context.user_data
    ud.pop("awaiting", None)
    job = ud.get("job") or {}
    if job:
        job["cancel"] = True
    await update.message.reply_text("Cancelled. Send /start for the menu.")


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        await reject(update)
        return
    await update.message.reply_text(
        "📚 <b>Past Paper Classifier bot</b>\n\n/start - subjects and menus\n"
        "Pick a subject, then <b>Classified booklet</b> or <b>Make a test</b>, tap through the settings "
        "(sensible defaults are pre-filled), review, and the PDFs arrive here.\n"
        "<b>Get papers</b> downloads missing originals and cuts/sorts them into the library.\n"
        "Files over Telegram's 50 MB bot limit are split into numbered parts automatically.",
        parse_mode="HTML")


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ud = context.user_data
    query = update.callback_query
    if not is_allowed(update.effective_user.id):
        await reject(update)
        return
    parts = (query.data or "").split("|")
    if len(parts) < 3:
        await answer(query)
        return
    _, screen, action, arg = (parts + ["", "", "", ""])[:4]
    log.info("callback %s/%s from %s", screen, action, update.effective_user.id)

    # Navigation buttons are built as cb(screen, sub) - the sub-screen name lands in `action`
    # (e.g. "t|tst|units|"). Normalise those to the "go" handler with the sub-screen as arg.
    _SUB_SCREENS = {
        "bld": {"cat", "grouping", "chapters", "chtopics", "years", "sessions", "opts", "confirm", "main"},
        "tst": {"chapters", "chtopics", "papers", "years", "sessions", "lengths", "opts", "plan", "main"},
        "get": {"cats", "years", "sessions", "confirm", "main"},
    }
    if screen in _SUB_SCREENS and action in _SUB_SCREENS[screen] and not arg:
        arg, action = action, "go"

    # cancel a running job
    if screen == "job" and action == "cancel":
        job = ud.get("job") or {}
        job["cancel"] = True
        await answer(query, "Cancelling…")
        return
    if ud.get("busy"):
        await answer(query, "⏳ Still working on your previous request…", alert=True)
        return
    await answer(query)

    try:
        await route(ud, context, query, screen, action, arg)
    except JobCancelled:
        ud["busy"] = False
    except Exception as err:
        log.exception("callback failed: %s %s %s", screen, action, arg)
        try:
            await query.edit_message_text(
                text=f"⛔ Something went wrong:\n\n{E(str(err))[:700]}",
                parse_mode="HTML", reply_markup=kb([[("⬅️ Start over", cb("home"))]]))
        except Exception:
            pass


async def route(ud, context, query, screen, action, arg):
    info = INFO_CACHE.get(ud.get("subject") or "")

    async def need_info():
        nonlocal info
        if info is None:
            info = await get_info(ud["subject"])
        ensure_state(ud, info)   # also after a restart, when old buttons are tapped with no state yet
        return info

    # ---- subject level
    if screen == "home":
        ud.pop("subject", None)
        await render(ud, "home", query)
        return
    if screen == "subj" and action == "open":
        ud["subject"] = arg
        ud["build"] = default_build(await get_info(arg))
        ud["test"] = default_test(await get_info(arg))
        ud["get"] = default_get(await get_info(arg))
        ud.pop("history", None)
        await render(ud, "subj", query)
        return
    if screen == "subj":
        await need_info()
        await render(ud, "subj", query)
        return
    if screen == "lib":
        await need_info()
        await render(ud, "lib", query)
        return
    if screen == "noop":
        return

    info = await need_info()
    b, t, g = ud["build"], ud["test"], ud["get"]
    subject = ud["subject"]

    # ---- build booklet
    if screen == "bld":
        if action == "go":
            await render(ud, "bld", query, arg if arg and arg != "main" else "main")
            return
        if action == "setcat":
            b["category"] = arg
            b["check"] = None
            ud["page_bld_ch"] = 0
            await render(ud, "bld", query, "cat")
            return
        if action == "setgrp":
            b["grouping"] = arg or None
            b["check"] = None
            await render(ud, "bld", query, "grouping")
            return
        if action == "setunit":
            units = info.get("build_units") or []
            idx = int(arg or 0)
            if 0 <= idx < len(units):
                b["unit_sel"] = units[idx]
            b["check"] = None
            await render(ud, "bld", query, "grouping")
            return
        if action == "togch":
            check = b.get("check") or await refresh_build_check(ud)
            chapters = check.get("chapters") or []
            if toggle_picked_chapter(b, chapters, int(arg or 0)):
                b["check"] = None
                # refresh counts for the chapters screen header without losing the page
                await refresh_build_check(ud)
            await render(ud, "bld", query, "chapters")
            return
        if action == "chtopics":
            ud["bld_ch_idx"] = int(arg or 0)
            await render(ud, "bld", query, "chtopics")
            return
        if action == "togchstay":
            check = b.get("check") or await refresh_build_check(ud)
            toggle_picked_chapter(b, check.get("chapters") or [], int(arg or 0))
            b["check"] = None
            await render(ud, "bld", query, "chtopics")
            return
        if action == "allch":
            b["picked_topics"] = []
            b["check"] = None
            await refresh_build_check(ud)
            await render(ud, "bld", query, "chapters")
            return
        if action == "noch":
            b["picked_topics"] = ["__none__"]
            b["check"] = None
            await refresh_build_check(ud)
            await render(ud, "bld", query, "chapters")
            return
        if action == "chpage":
            ud["page_bld_ch"] = int(arg or 0)
            await render(ud, "bld", query, "chapters")
            return
        if action == "years_text":
            ud["awaiting"] = ("bld_years", "bld", "years")
            await edit(query, ("✏️ Send the years like <b>2019-2025</b>", kb(back_row("bld", "years"))))
            return
        if action == "years_default":
            b["years"] = list(info.get("years_default") or [])
            b["check"] = None
            await render(ud, "bld", query, "years")
            return
        if action == "years_full":
            b["years"] = list(info.get("years_range") or [])
            b["check"] = None
            await render(ud, "bld", query, "years")
            return
        if action == "togsess":
            sessions = list(b.get("sessions") or [])
            sessions.remove(arg) if arg in sessions else sessions.append(arg)
            b["sessions"] = sessions
            b["check"] = None
            await render(ud, "bld", query, "sessions")
            return
        if action.startswith("tog_"):
            key = action[4:]
            b[key] = not bool(b.get(key))
            b["check"] = None
            await render(ud, "bld", query, "opts")
            return
        if action == "qr_next":
            modes = list(QR_MODES)
            cur = modes.index(b.get("qr_mode")) if b.get("qr_mode") in modes else 0
            b["qr_mode"] = modes[(cur + 1) % len(modes)]
            await render(ud, "bld", query, "opts")
            return
        if action == "cover_next":
            cur = b.get("cover_style")
            b["cover_style"] = "My picture" if cur != "My picture" else "None"
            await render(ud, "bld", query, "opts")
            return
        if action.endswith("_text") and action != "years_text":
            key = action[:-5]
            ud["awaiting"] = (f"bld_{key}", "bld", "opts")
            labels = {"title": "booklet title", "author": "author/prepared-by name", "wm": "watermark text",
                      "op": "watermark opacity 0 to 1 (e.g. 0.10)", "qrurl": "web address for QR mark schemes"}
            await edit(query, (f"✏️ Send the {labels.get(key, key)}.\nSend <b>-</b> alone to clear it.",
                               kb(back_row("bld", "opts"))))
            return
        if action == "confirm":
            await render(ud, "bld", query, "confirm")
            return
        if action == "run":
            check = b.get("check") or await refresh_build_check(ud)
            if check.get("why_not") and not int(check.get("missing_todo") or 0):
                await answer(query, check["why_not"], alert=True)
                return
            result = await run_and_send(
                context, ud, query, subject, "build", {"settings": build_settings(b)},
                "Building your booklet",
                "📚 Classified booklet (questions)", "📚 Classified booklet (mark scheme)")
            if result:
                stats = result.get("stats") or {}
                n_q = stats.get("questions") or "?"
                # report back on the progress message
                try:
                    await query.edit_message_text(
                        text=(f"✅ <b>Booklet ready</b> — {n_q} questions"
                              + (f", {stats['topics']} chapters" if stats.get("topics") else "")
                              + (f", {stats['ms_missing']} mark schemes not matched" if stats.get("ms_missing") else "")
                              + "\nThe two PDFs were sent above." + (" (missing papers were downloaded first)"
                                                                     if result.get("fetched_missing") else "")),
                        parse_mode="HTML",
                        reply_markup=kb([[("📚 Another booklet", cb("bld")), ("⬅️ Subject", cb("subj"))]]))
                except Exception:
                    pass
            return
        await render(ud, "bld", query, "main")
        return

    # ---- make a test
    if screen == "tst":
        if action == "go":
            await render(ud, "tst", query, arg if arg and arg != "main" else "main")
            return
        # --- step 1: chapters flat (default grouping), units + topics derived (see screen_test_chapters)
        if action == "togch":
            toggle_test_chapter(info, t, int(arg or 0))
            await render(ud, "tst", query, "chapters")
            return
        if action == "chtopics":
            ud["tst_ch_idx"] = int(arg or 0)
            await render(ud, "tst", query, "chtopics")
            return
        if action == "togchstay":
            toggle_test_chapter(info, t, int(arg or 0))
            await render(ud, "tst", query, "chtopics")
            return
        if action == "togtopic":
            ch_idx_s, _, tp_idx_s = (arg or "").partition(".")
            try:
                ch_idx, tp_idx = int(ch_idx_s), int(tp_idx_s)
                ch = test_chapters(info)[ch_idx]
                topic = (ch.get("topics") or [])[tp_idx]
            except (ValueError, IndexError):
                topic = None
            if topic is not None:
                if ch["name"] not in {c["name"] for c in picked_test_chapters(info, t)}:
                    toggle_test_chapter(info, t, ch_idx)   # tapping a topic of an excluded chapter includes it
                else:
                    excluded = list(t.get("excluded_topics") or [])
                    if topic in excluded:
                        excluded.remove(topic)
                    else:
                        excluded.append(topic)
                    t["excluded_topics"] = excluded
                    sync_test(info, t)
                    t["plan"] = None
            await render(ud, "tst", query, "chtopics")
            return
        if action == "alltopics":
            chapters = test_chapters(info)
            idx = int(arg or 0)
            if 0 <= idx < len(chapters):
                t["excluded_topics"] = [x for x in (t.get("excluded_topics") or [])
                                        if x not in (chapters[idx].get("topics") or [])]
                sync_test(info, t)
                t["plan"] = None
            await render(ud, "tst", query, "chtopics")
            return
        if action == "allch":
            t["chapters"] = []
            t["excluded_topics"] = []
            sync_test(info, t)
            t["plan"] = None
            await render(ud, "tst", query, "chapters")
            return
        if action == "clearch":
            t["chapters"] = list(NO_TOPICS)
            t["excluded_topics"] = []
            sync_test(info, t)
            t["plan"] = None
            await render(ud, "tst", query, "chapters")
            return
        if action == "chpage":
            ud["page_tst_ch"] = int(arg or 0)
            await render(ud, "tst", query, "chapters")
            return
        if action == "togpaper":
            papers = list(t.get("papers") or [])
            if arg in papers:
                papers.remove(arg)
            else:
                papers.append(arg)
            t["papers"] = papers
            t["plan"] = None
            await render(ud, "tst", query, "papers")
            return
        if action == "years_text":
            ud["awaiting"] = ("tst_years", "tst", "years")
            await edit(query, ("✏️ Send the years like <b>2019-2025</b>", kb(back_row("tst", "years"))))
            return
        if action in ("years_default", "years_full"):
            t["years"] = list(info.get("years_default") or []) if action == "years_default" else list(info.get("years_range") or [])
            t["plan"] = None
            await render(ud, "tst", query, "years")
            return
        if action == "togsess":
            sessions = list(t.get("sessions") or [])
            sessions.remove(arg) if arg in sessions else sessions.append(arg)
            t["sessions"] = sessions
            t["plan"] = None
            await render(ud, "tst", query, "sessions")
            return
        if action == "lenpaper":
            ud["len_key"] = arg
            await render(ud, "tst", query, "lenpaper")
            return
        if action == "lenmode":
            mode, n = t["lengths"].get(arg, ["marks", 0])
            new_mode = "questions" if mode == "marks" else "marks"
            paper = next((p for p in info.get("test_papers") or [] if p["key"] == arg), {})
            if new_mode == "marks" and int(paper.get("marks") or 0):
                n = int(paper["marks"])
            elif new_mode == "questions":
                n = 6
            t["lengths"][arg] = [new_mode, n]
            t["plan"] = None
            await render(ud, "tst", query, "lenpaper")
            return
        if action in ("lenfull", "lenhalf"):
            paper = next((p for p in info.get("test_papers") or [] if p["key"] == arg), {})
            full = int(paper.get("marks") or 0)
            mode = "questions" if paper.get("mcq") else (t["lengths"].get(arg) or ["marks"])[0]
            if mode == "questions":
                qfull = int(paper.get("question_count") or 0)
                if not qfull:
                    qfull = max(1, round(full / 8)) if full else 20
                n = qfull if action == "lenfull" else max(1, qfull // 2)
            else:
                n = full if action == "lenfull" else max(1, full // 2)
            t["lengths"][arg] = [mode, n]
            t["plan"] = None
            await render(ud, "tst", query, "lenpaper")
            return
        if action == "lenadd":
            key, _, delta_s = (arg or "").partition(".")
            try:
                delta = int(delta_s)
            except ValueError:
                delta = 0
            mode, n = t["lengths"].get(key, ["marks", 0])
            t["lengths"][key] = [mode, max(1, int(n) + delta)]
            t["plan"] = None
            await render(ud, "tst", query, "lenpaper")
            return
        if action == "lennum_text":
            ud["len_key"] = arg
            ud["awaiting"] = ("tst_lennum", "tst", "lenpaper")
            await edit(query, ("✏️ Send the number (questions or marks, depending on the paper).",
                               kb(back_row("tst", "lengths"))))
            return
        if action == "diff_next":
            keys = [d["key"] for d in info.get("difficulty_levels") or ["any"]]
            cur = keys.index(t.get("difficulty")) if t.get("difficulty") in keys else 0
            t["difficulty"] = keys[(cur + 1) % len(keys)]
            t["plan"] = None
            await render(ud, "tst", query, "opts")
            return
        if action == "strict_next":
            keys = [s["key"] for s in info.get("strictness_modes") or ["strict"]]
            cur = keys.index(t.get("strictness")) if t.get("strictness") in keys else 0
            t["strictness"] = keys[(cur + 1) % len(keys)]
            t["plan"] = None
            await render(ud, "tst", query, "opts")
            return
        if action.startswith("tog_"):
            key = action[4:]
            t[key] = not bool(t.get(key, key in ("use_thresholds", "avoid_used", "answer_sheet")))
            t["plan"] = None
            await render(ud, "tst", query, "opts")
            return
        if action in ("minutes_text", "title_text", "author_text", "wm_text", "instr_text",
                      "minq_text", "maxq_text"):
            key = {"minutes_text": "minutes", "title_text": "title", "author_text": "author",
                   "wm_text": "wm", "instr_text": "instructions",
                   "minq_text": "min_question_marks", "maxq_text": "max_question_marks"}[action]
            ud["awaiting"] = (f"tst_{key}", "tst", "opts")
            labels = {"minutes": "time allowed in minutes (e.g. 90)", "title": "test title",
                      "author": "author/prepared-by name", "wm": "watermark text",
                      "instructions": "extra instructions (one message)",
                      "min_question_marks": "minimum marks per structured question (e.g. 3; 0 = no minimum)",
                      "max_question_marks": "maximum marks per structured question (e.g. 6; 0 = no maximum)"}
            await edit(query, (f"✏️ Send the {labels[key]}.\nSend <b>-</b> or <b>0</b> to clear it.",
                               kb(back_row("tst", "opts"))))
            return
        if action == "plan":
            if t.get("units") and t.get("papers"):
                await edit(query, ("⏳ <b>Checking your test…</b>\nChecking chapters, difficulty, marks and question pool. "
                                   "This can take 10–20 seconds.", kb([[("⬅️ Back", cb("tst"))]])))
            await render(ud, "tst", query, "plan")
            return
        if action == "run":
            settings = test_settings(info, t)
            if not settings["title"]:
                await answer(query, "Give the test a title first (Options → Title), or preview the plan.", alert=True)
                return
            result = await run_and_send(
                context, ud, query, subject, "test_build", {"settings": settings},
                "Making your test",
                f"📝 {settings['title']} (questions)", f"📝 {settings['title']} (mark scheme)")
            if result:
                st = result.get("stats") or {}
                try:
                    await query.edit_message_text(
                        text=(f"✅ <b>Test ready</b> — {st.get('questions', '?')} questions, {st.get('marks', '?')} marks, "
                              f"{settings['minutes']} minutes.\nThe question paper and mark scheme were sent above."),
                        parse_mode="HTML",
                        reply_markup=kb([[("📝 Another test", cb("tst")), ("⬅️ Subject", cb("subj"))]]))
                except Exception:
                    pass
            return
        await render(ud, "tst", query, "main")
        return

    # ---- get papers
    if screen == "get":
        if action == "go":
            await render(ud, "get", query, arg if arg and arg != "main" else "main")
            return
        if action == "togcat":
            cats = list(g.get("categories") or [])
            cats.remove(arg) if arg in cats else cats.append(arg)
            g["categories"] = [c for c in info.get("categories") or [] if c in cats]
            g["estimate"] = None
            await render(ud, "get", query, "cats")
            return
        if action == "years_text":
            ud["awaiting"] = ("get_years", "get", "years")
            await edit(query, ("✏️ Send the years like <b>2019-2025</b>", kb(back_row("get", "years"))))
            return
        if action in ("years_default", "years_full"):
            g["years"] = list(info.get("years_default") or []) if action == "years_default" else list(info.get("years_range") or [])
            g["estimate"] = None
            await render(ud, "get", query, "years")
            return
        if action == "togsess":
            sessions = list(g.get("sessions") or [])
            sessions.remove(arg) if arg in sessions else sessions.append(arg)
            g["sessions"] = sessions
            g["estimate"] = None
            await render(ud, "get", query, "sessions")
            return
        if action == "confirm":
            await render(ud, "get", query, "confirm")
            return
        if action == "run":
            result = await start_job(
                context, ud, query, "Downloading & preparing papers",
                lambda ed, jr: run_worker(subject, "get_papers",
                                          {"years": g.get("years"), "sessions": g.get("sessions"),
                                           "categories": g.get("categories")},
                                          progress_cb=ed, job_ref=jr), "")
            if result:
                warn = "\n".join(result.get("warnings") or [])
                try:
                    await query.edit_message_text(
                        text=(f"✅ <b>Done</b>\nDownloaded: {result.get('downloaded')} new file(s) · "
                              f"Prepared: {result.get('prepared_papers')} papers ({result.get('prepared_questions')} questions)"
                              + (f"\nClassified: {result.get('classified')}" if result.get("classified") is not None else "")
                              + (f"\n⚠️ {E(warn)[:400]}" if warn else "")
                              + "\nThey are now in the library for booklets and tests."),
                        parse_mode="HTML", reply_markup=kb([[("⬅️ Subject", cb("subj"))]]))
                except Exception:
                    pass
            return
        if action == "prepare":
            result = await start_job(
                context, ud, query, "Preparing downloaded papers",
                lambda ed, jr: run_worker(subject, "prepare", {"force": False}, progress_cb=ed, job_ref=jr), "")
            if result:
                try:
                    await query.edit_message_text(
                        text=(f"✅ <b>Prepared</b> — {result.get('prepared_papers')} papers, "
                              f"{result.get('prepared_questions')} questions."),
                        parse_mode="HTML", reply_markup=kb([[("⬅️ Subject", cb("subj"))]]))
                except Exception:
                    pass
            return
        await render(ud, "get", query, "main")
        return

    # ---- history
    if screen == "hist":
        if action == "go":
            await render(ud, "hist", query)
            return
        if action == "refresh":
            ud.pop("history", None)
            ud["page_hist"] = 0
            await render(ud, "hist", query)
            return
        if action == "page":
            ud["page_hist"] = int(arg or 0)
            await render(ud, "hist", query)
            return
        if action == "item":
            ud["hist_idx"] = int(arg or 0)
            await render(ud, "hist", query, "item")
            return
        idx = int(arg or ud.get("hist_idx") or 0)
        items = ud.get("history") or await load_history(ud)
        if not (0 <= idx < len(items)):
            await render(ud, "hist", query)
            return
        it = items[idx]
        if action == "send":
            await answer(query, "Sending PDFs…")
            # send outside the message being edited: reply with a fresh progress note is overkill,
            # just send the documents, then re-render the item screen.
            try:
                async def _send(ed, jr):
                    await send_pdf(context, query.message.chat_id, subject, it["qp_path"],
                                   f"{'📚' if it.get('kind') == 'booklet' else '📝'} {it.get('title') or it.get('qp')} (questions)")
                    if it.get("ms_path"):
                        await send_pdf(context, query.message.chat_id, subject, it["ms_path"],
                                       f"{'📚' if it.get('kind') == 'booklet' else '📝'} {it.get('title') or it.get('qp')} (mark scheme)")
                    return {"ok": True}

                await start_job(context, ud, query, "Sending PDFs", _send, "")
                await render(ud, "hist", query, "item")
            except Exception as err:
                await answer(query, str(err), alert=True)
            return
        if action == "delask":
            text, _mk = await screen_history_item(ud, idx)
            text += "\n\n🗑 <b>Delete this for real?</b> The files are removed from the computer too."
            await edit(query, (text, kb([[("🗑 Yes, delete", cb("hist", "delyes", str(idx)))],
                                          [("⬅️ Keep it", cb("hist", "item", str(idx)))]])))
            return
        if action == "delyes":
            await run_worker(subject, "delete", {"kind": it.get("kind"), "qp": it.get("qp")})
            ud.pop("history", None)
            await render(ud, "hist", query)
            return
        await render(ud, "hist", query)
        return

    await render(ud, "subj", query)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ud = context.user_data
    if not is_allowed(update.effective_user.id):
        await reject(update)
        return
    # "start classifier" typed in the chat works like /start (menu shortcut for non-technical users)
    if (update.message.text or "").strip().lower() == "start classifier":
        await cmd_start(update, context)
        return
    awaiting = ud.get("awaiting")
    if not awaiting:
        await update.message.reply_text("Send /start - then tap the buttons. (Typing answers only works "
                                         "right after a ✏️ prompt.)")
        return
    if ud.get("busy"):
        await update.message.reply_text("⏳ Still working… wait for the current job to finish, then type again.")
        return
    key, screen, sub = awaiting
    raw = (update.message.text or "").strip()
    ud.pop("awaiting", None)

    async def back():
        # render the originating screen as a fresh message (the prompt was an edit)
        text, markup = await _screen_for(ud, screen, sub)
        await update.message.reply_text(text, reply_markup=markup, parse_mode="HTML")

    subject = ud.get("subject")
    if not subject:
        await update.message.reply_text("Session expired - send /start.")
        return
    info = await get_info(subject)
    ensure_state(ud, info)
    clear = raw == "-"

    try:
        if key == "bld_years":
            years = parse_years(raw, info)
            if years is None:
                raise ValueError("Send two years like 2019-2025.")
            ud["build"]["years"] = years
            ud["build"]["check"] = None
        elif key == "get_years":
            years = parse_years(raw, info)
            if years is None:
                raise ValueError("Send two years like 2019-2025.")
            ud["get"]["years"] = years
            ud["get"]["estimate"] = None
        elif key == "tst_years":
            years = parse_years(raw, info)
            if years is None:
                raise ValueError("Send two years like 2019-2025.")
            ud["test"]["years"] = years
            ud["test"]["plan"] = None
        elif key == "tst_minutes":
            ud["test"]["minutes"] = None if clear else max(5, min(600, int(float(raw))))
            ud["test"]["plan"] = None
        elif key in ("tst_min_question_marks", "tst_max_question_marks"):
            val = 0 if clear else max(0, min(60, int(float(raw))))
            ud["test"][key[4:]] = val
            ud["test"]["plan"] = None
        elif key == "tst_lennum":
            n = int(float(raw))
            lkey = ud.get("len_key") or ""
            mode, _old = ud["test"]["lengths"].get(lkey, ["marks", 0])
            ud["test"]["lengths"][lkey] = [mode, max(1, n)]
            ud["test"]["plan"] = None
        elif key.startswith("bld_"):
            field = key[4:]
            if field == "qrurl":
                ud["build"]["qr_url"] = "" if clear else raw
            elif field == "op":
                ud["build"]["op"] = max(0.0, min(1.0, float(raw.replace(",", "."))))
            else:
                ud["build"][field] = "" if clear else raw
            ud["build"]["check"] = None
        elif key.startswith("tst_"):
            field = key[4:]
            ud["test"][field] = "" if clear else raw
            ud["test"]["plan"] = None
        else:
            raise ValueError("Unknown prompt.")
    except Exception as err:
        await update.message.reply_text(f"⛔ {err}\nTry again with the ✏️ button.", parse_mode="HTML")
        return
    await back()


async def _screen_for(ud, screen, sub):
    if screen == "bld":
        if sub == "opts":
            return await screen_build_opts(ud)
        if sub == "years":
            return await screen_build_years(ud)
        return await screen_build_main(ud)
    if screen == "tst":
        if sub == "opts":
            return await screen_test_opts(ud)
        if sub == "years":
            return await screen_test_years(ud)
        if sub == "lenpaper":
            return await screen_test_lenpaper(ud, ud.get("len_key") or "")
        return await screen_test_main(ud)
    if screen == "get":
        if sub == "years":
            return await screen_get_years(ud)
        return await screen_get_main(ud)
    return await screen_subject_home(ud)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE):
    log.error("Update error: %s", context.error, exc_info=context.error)


def main():
    if not TOKEN:
        sys.stderr.write(
            "No bot token. Create one with @BotFather on Telegram, then either:\n"
            "  export TELEGRAM_BOT_TOKEN=...   (and optionally TELEGRAM_ALLOWED_IDS=123456789)\n"
            "or put the lines in telegram.env next to telegram_bot.py (see docs/TELEGRAM.md).\n")
        return 2
    if not allowed_ids() and not PAIRING_CODE:
        log.warning("No TELEGRAM_ALLOWED_IDS and no TELEGRAM_PAIRING_CODE set: nobody can use the bot yet. "
                    "Set one of them (see docs/TELEGRAM.md).")
    app = (
        Application.builder().token(TOKEN)
        # 4-10 MB PDFs take longer than PTB's 20 s media default on a slow uplink; allow 5 min + retries.
        .connect_timeout(30.0).read_timeout(60.0).write_timeout(60.0).pool_timeout(30.0)
        .media_write_timeout(300.0)
        .get_updates_connect_timeout(30.0).get_updates_read_timeout(60.0)
        .get_updates_write_timeout(60.0).get_updates_pool_timeout(30.0)
        .build()
    )
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("pair", cmd_pair))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CallbackQueryHandler(on_callback, pattern=r"^t\|"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)
    log.info("Telegram bot starting (allowed: %s, pairing: %s)", sorted(allowed_ids()), bool(PAIRING_CODE))
    app.run_polling(allowed_updates=Update.ALL_TYPES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
