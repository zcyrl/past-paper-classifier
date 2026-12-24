"""How big each chapter of a classified booklet is, and which questions fill it.

Without this a booklet prints every question that matches, so a chapter is as long as the library happens to be
(1 question next to 70). A sizing plan gives every chapter a number of pages first, then picks questions to fill it:

  all       every matching question (the old behaviour)
  balance   pages shared out by how much each chapter is asked in the installed papers (exam_weights)
  equal     every chapter the same number of pages
  custom    your own number of pages for each chapter (0 leaves the chapter out)

A chapter that is hardly ever examined can lack the questions for its minimum. "thin" says what happens then:
keep it short, merge it with its neighbour in the same unit, or drop it.

Pages are counted with the booklet's own layout rules (booklet.seg_fit, booklet.label_heights) but without drawing
anything, so a plan takes a fraction of a second and the finished PDF has the pages the plan promised.
"""
from __future__ import annotations

import bisect
import json
import random
import re

from . import booklet as B
from . import db
from . import grouping as grp
from .classify import load_topics, topic_years
from .config import OUTPUT, SESSION_ORDER, SUBJECT, is_mcq

MODES = ("all", "balance", "equal", "custom")
PREFER = ("mix", "newest", "hardest")
THIN = ("keep", "merge", "drop")
DEFAULTS = {"mode": "all", "total": 0, "min_pages": 2, "per_chapter": 5, "pages": {}, "prefer": "mix",
            "avoid_used": False, "seed": 1, "thin": "keep"}
PAGES_PER_CHAPTER = 5                      # Balance with no total typed in: this many pages a chapter on average
MAX_PAGES = 3000


def normalize(s) -> dict:
    """Settings from the screen (or an old booklet without any) -> a complete, safe sizing dict."""
    s = s if isinstance(s, dict) else {}

    def num(v, lo, hi, dflt):
        try:
            return min(hi, max(lo, int(float(v))))
        except (TypeError, ValueError, OverflowError):
            return dflt
    pages = s.get("pages") if isinstance(s.get("pages"), dict) else {}
    return {
        "mode": s.get("mode") if s.get("mode") in MODES else "all",
        "total": num(s.get("total"), 0, MAX_PAGES, 0),
        "min_pages": num(s.get("min_pages"), 1, 200, DEFAULTS["min_pages"]),
        "per_chapter": num(s.get("per_chapter"), 1, 500, DEFAULTS["per_chapter"]),
        "pages": {str(k): num(v, 0, 500, 0) for k, v in pages.items() if v not in (None, "")},
        "prefer": s.get("prefer") if s.get("prefer") in PREFER else "mix",
        "avoid_used": bool(s.get("avoid_used", False)),
        "thin": s.get("thin") if s.get("thin") in THIN else "keep",
        "seed": num(s.get("seed"), 0, 10**9, 1),
    }


# ---------------------------------------------------------------- counting pages without drawing
class Measure:
    """Where each question would land in the question booklet."""

    def __init__(self, category, qr_mode="off", show_also=True, drop_removed=True):
        self.keep = is_mcq(category)
        self.mcq = is_mcq(category)
        self.qr_mode, self.show_also, self.drop_removed = qr_mode, show_also, drop_removed
        ml, self.top, mr, mb = B.MARGIN
        self.width = B.A4.width - ml - mr
        self.max_h = B.A4.height - self.top - mb
        self.bottom = B.A4.height - mb
        self._items = {}

    def _has_qr(self, q) -> bool:
        if self.qr_mode == "online":
            from .qr import online_ms_url
            return bool(online_ms_url(q))
        if self.qr_mode == "link":
            return B.has_ms(q)
        return self.qr_mode == "text" and self.mcq and bool(q["ms_answer"])

    def item(self, q):
        it = self._items.get(q["uid"])
        if it is None:
            also = bool(self.show_also and q.get("also_chapters"))
            skip = bool(self.drop_removed and B.skip_note(q))
            reserve, real = B.label_heights(also, self._has_qr(q), bool(q.get("also_in")), skip)
            it = self._items[q["uid"]] = (reserve, real, [(x1 - x0, y1 - y0) for _, x0, y0, x1, y1 in q["segs"]])
        return it

    def add(self, page, y, q):
        """(page, y) after printing q; the same steps as booklet.place_segments."""
        reserve, real, segs = self.item(q)
        if self.keep and len(segs) > 1:
            total = reserve + sum(h * min(1.0, self.width / w) + 4 for w, h in segs)
            if self.bottom - y < total <= self.max_h:
                page, y = page + 1, self.top
        for i, (w, h) in enumerate(segs):
            new, _, drawn = B.seg_fit(self.bottom - y, True, self.max_h, self.width, w, h, reserve if i == 0 else 0)
            if new:
                page, y = page + 1, self.top
            y += (real if i == 0 else 0) + drawn + 4
        return page, y + 8

    def pages(self, qs) -> int:
        """Pages one chapter takes (its heading included, its divider page not)."""
        page, y = 1, self.top + B.HEADING_H
        last = 1
        for q in qs:
            page, y = self.add(page, y, q)
            last = page
        return last if qs else 0


# ---------------------------------------------------------------- what the exams ask
_WEIGHTS: dict = {}


def _db_sig():
    try:
        st = db.DB_PATH.stat()
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def exam_weights(category, grouping=None, rows=None) -> dict:
    """Reads every installed paper of this type and measures how much each chapter is asked.

    {"papers": n, "sessions": n, "years": [first, last],
     "chapters": {name: {"share": part of the marks (all chapters sum to 1), "asked_in": papers it appears in,
                         "papers": papers it could have appeared in, "recent": share in the last 3 exam years}}}

    share: marks of the chapter / marks of the paper, averaged over the variants of an exam session, then over the
    sessions, so a June with three variants does not count three times against a March with one. Repeats between
    variants count (they were asked); questions left out by hand and content no longer taught do not.
    A question counts for its main topic only, because that is the chapter it is printed in.
    """
    from . import difficulty as D
    g = grouping if isinstance(grouping, grp.Grouping) else grp.get(grouping or "topics")
    key = (SUBJECT, category, g.key, json.dumps(g.chapters), _db_sig())
    if rows is None and key in _WEIGHTS:
        return _WEIGHTS[key]
    cached = rows is None
    if rows is None:
        with db.conn() as c:
            rows = db.all_questions(c, category)
    cof = g.chapter_of
    own = {t: y for t, y in topic_years().items() if y} if cached else {}
    mcq = is_mcq(category)
    papers: dict = {}                                    # (year, session) -> paper -> topic -> marks
    for r in rows:
        if r["excluded"] or r["topic"] not in cof or ((r.get("removed") or {}).get("all") and not r["removed_keep"]):
            continue
        m = 1 if mcq else max(1, D.parse_mark_structure(r)["total"] or 1)
        d = papers.setdefault((r["year"], r["session"]), {}).setdefault(r["code"], {})
        d[r["topic"]] = d.get(r["topic"], 0) + m
    years = sorted({y for y, _ in papers})
    recent_from = years[-1] - 2 if years else 0
    share = {ch: 0.0 for ch in g.names}
    recent = {ch: 0.0 for ch in g.names}
    asked = {ch: 0 for ch in g.names}
    could = {ch: 0 for ch in g.names}

    def mean_share(t, sessions):
        vals = [sum(d.get(t, 0) / sum(d.values()) for d in papers[s].values()) / len(papers[s]) for s in sessions]
        return sum(vals) / len(vals) if vals else 0.0
    for t, ch in cof.items():
        lo, hi = own.get(t) or (0, 9999)                 # a topic only taught since 2023 is judged from 2023 on
        ses = [s for s in papers if lo <= s[0] <= hi]
        share[ch] += mean_share(t, ses)
        recent[ch] += mean_share(t, [s for s in ses if s[0] >= recent_from])
    for ch in g.names:
        ts = [t for t, c_ in cof.items() if c_ == ch]
        for (y, _), ps in papers.items():
            if any((own.get(t) or (0, 9999))[0] <= y <= (own.get(t) or (0, 9999))[1] for t in ts):
                could[ch] += len(ps)
                asked[ch] += sum(1 for d in ps.values() if any(t in d for t in ts))
    tot, rtot = sum(share.values()) or 1, sum(recent.values()) or 1
    out = {"papers": sum(len(p) for p in papers.values()), "sessions": len(papers),
           "years": [years[0], years[-1]] if years else None,
           "chapters": {ch: {"share": share[ch] / tot, "recent": recent[ch] / rtot,
                             "asked_in": asked[ch], "papers": could[ch]} for ch in g.names}}
    if cached:
        if len(_WEIGHTS) > 40:
            _WEIGHTS.clear()
        _WEIGHTS[key] = out
    return out


# ---------------------------------------------------------------- sharing out pages
def allocate(weights, caps, total, floor=1) -> list[int]:
    """Pages for each chapter: `floor` first (or everything a small chapter has), then one page at a time to the
    chapter furthest below its fair share. A chapter never gets more than its library can fill (caps); what it
    cannot use goes to the others."""
    out = [min(c, max(1, floor)) for c in caps]
    w = [max(x, 1e-6) for x in weights]
    left = total - sum(out)
    while left > 0:
        open_ = [i for i in range(len(caps)) if out[i] < caps[i]]
        if not open_:
            break
        i = max(open_, key=lambda k: (w[k] / (out[k] + 0.5), -k))
        out[i] += 1
        left -= 1
    return out


def joined(names) -> str:
    """One title for merged chapters. A tag they share is said once: "Polymerisation + Organic Synthesis (A Level)"."""
    tag = re.search(r" \([^()]*\)$", names[-1])
    if tag:
        names = [n[:-len(tag[0])] if n.endswith(tag[0]) else n for n in names[:-1]] + [names[-1]]
    return " + ".join(names)


def merge_thin(chapters, pages_of, least) -> list:
    """chapters: [(unit, name, [topics])] in booklet order. Joins every chapter shorter than `least` pages to a
    neighbour until all are long enough (or one is left): first inside each unit, to the shorter neighbour; a unit
    that is still too short as a whole then joins the chapter before it."""
    chs = [(u, [n], list(ts)) for u, n, ts in chapters]
    size = [pages_of(ts) for _, _, ts in chs]

    def join(a, b, unit):
        chs[a:b + 1] = [(unit, chs[a][1] + chs[b][1], chs[a][2] + chs[b][2])]
        size[a:b + 1] = [pages_of(chs[a][2])]
    while True:
        todo = []
        for i, (u, _, _) in enumerate(chs):
            near = [k for k in (i - 1, i + 1) if 0 <= k < len(chs) and chs[k][0] == u]
            if size[i] < least and near:
                todo.append((size[i], i, min(near, key=lambda k: size[k])))
        if not todo:
            break
        _, i, k = min(todo)
        join(min(i, k), max(i, k), chs[i][0])
    while len(chs) > 1 and min(size) < least:
        i = min(range(len(chs)), key=lambda k: size[k])
        k = i - 1 if i else 1
        join(min(i, k), max(i, k), chs[k][0])
    units = [u for u, _, _ in chs]
    out = []
    for u, ns, ts in chs:
        whole = len(ns) > 3 and u and units.count(u) == 1    # the whole unit in one chapter: use the unit's name
        out.append(("" if whole else u, u if whole else joined(ns), ts))
    return out


def grouping_of(settings: dict) -> grp.Grouping:
    """The chapters a booklet was really printed with (its grouping, with thin chapters merged)."""
    g = grp.get(settings.get("grouping") or "topics")
    if settings.get("merged_chapters"):
        return grp.Grouping(g.key, g.name, g.kind, [(u, ch, list(ts)) for u, ch, ts in settings["merged_chapters"]])
    return g


# ---------------------------------------------------------------- choosing the questions of one chapter
def rank(qs, prefer="mix", seed=1, used=(), hardness=None) -> list[dict]:
    """The order questions are offered to a chapter. Any first part of the list is a fair sample: every topic of
    the chapter in proportion, and inside a topic the years take turns. Questions used before come last."""
    rng = random.Random(f"{seed}")
    by_topic: dict = {}
    for q in sorted(qs, key=lambda q: q["uid"]):
        by_topic.setdefault(q["topic"], []).append(q)
    keyed = []
    for t, group in by_topic.items():
        rng.shuffle(group)
        if prefer == "newest":
            group.sort(key=lambda q: (-q["year"], -SESSION_ORDER.get(q["session"], 0)))
        elif prefer == "hardest" and hardness:
            group.sort(key=lambda q: -hardness.get(q["uid"], 0.5))
        else:
            by_year: dict = {}
            for q in group:
                by_year.setdefault(q["year"], []).append(q)
            turns = list(by_year)
            rng.shuffle(turns)
            order = {y: i for i, y in enumerate(turns)}
            group = [q for _, _, q in sorted(((i, order[y], q) for y, l in by_year.items() for i, q in enumerate(l)),
                                             key=lambda x: x[:2])]
        for i, q in enumerate(group):
            keyed.append((q["uid"] in used, (i + 0.5) / len(group), t, i, q))
    keyed.sort(key=lambda k: k[:4])
    return [k[4] for k in keyed]


def fill(ranked, order, target, m: Measure) -> list[dict]:
    """Questions (in booklet order) that take exactly `target` pages, or as close as the questions allow.
    ranked: preference order; order: uid -> position in the booklet."""
    if target <= 0 or not ranked:
        return []
    sel, pos = [], []

    def with_(q, qs, ps):
        i = bisect.bisect(ps, order[q["uid"]])
        return qs[:i] + [q] + qs[i:], ps[:i] + [order[q["uid"]]] + ps[i:]
    rest = []
    for q in ranked:
        s2, p2 = with_(q, sel, pos)
        if m.pages(s2) <= target:
            sel, pos = s2, p2
        else:
            rest.append(q)
    got = m.pages(sel)
    if got >= target or not rest:
        return sel
    if not sel:                                           # even one question is longer than the target
        return [min(rest, key=lambda q: m.pages([q]))]
    # one page or more short: swap one question for a longer one that ends exactly on the target
    best, best_pages = sel, got
    for q in rest[:60]:
        for drop in range(len(sel) - 1, max(-1, len(sel) - 40), -1):
            s2, _ = with_(q, sel[:drop] + sel[drop + 1:], pos[:drop] + pos[drop + 1:])
            n = m.pages(s2)
            if best_pages < n <= target:
                best, best_pages = s2, n
                if n == target:
                    return best
    return best


# ---------------------------------------------------------------- the plan
def used_before(category) -> set:
    """Questions in earlier sized booklets of this paper type (their settings keep the picked list)."""
    out = set()
    for f in OUTPUT.glob("*.review.json"):
        try:
            s = json.loads(f.read_text(encoding="utf-8")).get("settings") or {}
        except (OSError, ValueError):
            continue
        if s.get("category") == category and s.get("only"):
            out.update(s["only"])
    return out


def plan(settings: dict, sizing=None, rows=None) -> dict:
    """settings: the Build step's normalized settings (category, topics, years ...). rows: booklet.select() result
    when the caller already has it. Returns the pages and questions of every chapter, and the picked question ids."""
    s = normalize(sizing if sizing is not None else settings.get("sizing"))
    cat = settings["category"]
    data = load_topics()
    g = grp.get(settings.get("grouping") or "topics", data)
    if rows is None:
        rows = B.select(cat, settings.get("topics"), tuple(settings["years"]), settings.get("sessions"),
                        settings.get("dups", False), require_ms=settings.get("require_ms", True),
                        drop_removed=settings.get("drop_removed", True), grouping=g,
                        chapter_years=settings.get("chapter_years"))
    m = Measure(cat, settings.get("qr_mode", "off"), settings.get("show_also", True),
                settings.get("drop_removed", True))
    order = {q["uid"]: i for i, q in enumerate(rows)}
    by_ch: dict = {}
    for q in rows:
        by_ch.setdefault(q["chapter"], []).append(q)
    names = [ch for ch in g.names if ch in by_ch]
    notes = []
    merged = None
    least = {"balance": s["min_pages"], "equal": s["per_chapter"]}.get(s["mode"], 0)
    if s["thin"] != "keep" and least and names:
        def pages_of(ts):
            return m.pages([q for q in rows if q["topic"] in ts])
        thin = [ch for ch in names if m.pages(by_ch[ch]) < least]
        if thin and s["thin"] == "drop":
            names = [ch for ch in names if ch not in thin]
            notes.append(f"Left out, under {least} pages of questions: " + ", ".join(thin) + ".")
        elif thin:
            merged = merge_thin([(u, ch, ts) for u, ch, ts in g.chapters if ch in by_ch], pages_of, least)
            g = grp.Grouping(g.key, g.name, g.kind, merged)
            joined = [ch for _, ch, _ in merged if ch not in by_ch]
            notes.append(f"Merged so every chapter reaches {least} pages: " + "; ".join(joined) + ".")
            cof = g.chapter_of
            rows = [{**q, "chapter": cof[q["topic"]],
                     "also_chapters": [x for x in dict.fromkeys(cof.get(t) for t in q.get("also_topics", []))
                                       if x and x != cof[q["topic"]]]} for q in rows]
            before = {t for _, _, ts in merged for t in ts}
            empty_of = [ch for ch in (settings.get("topics") or []) if ch not in by_ch and ch not in before]
            by_ch = {}
            for q in rows:
                by_ch.setdefault(q["chapter"], []).append(q)
            names = [ch for ch in g.names if ch in by_ch]
            m._items.clear()
    empty = empty_of if merged else [ch for ch in (settings.get("topics") or []) if ch not in by_ch]
    exam = exam_weights(cat, g)
    caps = [m.pages(by_ch[ch]) for ch in names]
    weights = [exam["chapters"][ch]["share"] for ch in names]
    unit_of = g.unit_of

    def extra_pages(chs):                                 # cover, contents, divider pages, Periodic Table
        n = len(B.contents_chunks([[unit_of[c], c, 0, 0] for c in chs], B.A4.height)) if chs else 0
        return (n + bool(settings.get("with_cover") or settings.get("use_cover_image"))
                + (len(chs) if settings.get("dividers", True) else 0) + bool(settings.get("periodic") and B.PERIODIC_FILE))
    mode = s["mode"]
    goal = 0
    if mode == "all":
        target = list(caps)
    elif mode == "equal":
        target = [min(s["per_chapter"], c) for c in caps]
    else:
        goal = (s["total"] - extra_pages(names)) if s["total"] else PAGES_PER_CHAPTER * len(names)
        floors = sum(min(c, s["min_pages"]) for c in caps)
        if s["total"] and goal < floors and mode == "balance":
            notes.append(f"{s['total']} pages is too few for {len(names)} chapters of at least {s['min_pages']} "
                         f"pages; the booklet needs {floors + extra_pages(names)}.")
        target = allocate(weights, caps, goal, s["min_pages"])
        if mode == "custom":
            target = [min(s["pages"].get(ch, t), c) for ch, t, c in zip(names, target, caps)]
    if mode == "all":
        picked = {ch: by_ch[ch] for ch in names}
        got = list(caps)
    else:
        used = used_before(cat) if s["avoid_used"] else set()
        hard = None
        if s["prefer"] == "hardest":
            from . import difficulty as D
            hard = {u: p.score for u, p in D.score_pool(rows, SUBJECT, cat).items()}
        ranked = {ch: rank(by_ch[ch], s["prefer"], s["seed"], used, hard) for ch in names}
        picked = {ch: by_ch[ch] if t >= c else fill(ranked[ch], order, t, m)
                  for ch, t, c in zip(names, target, caps)}
        got = [m.pages(picked[ch]) for ch in names]
        if mode == "balance":
            # long questions leave some chapters a page short: hand those pages to chapters that can use them
            for _ in range(4):
                short = goal - sum(got)
                room = [i for i in range(len(names)) if got[i] >= target[i] and target[i] < caps[i]]
                if short <= 0 or not room:
                    break
                sub = allocate([weights[i] for i in room], [caps[i] - target[i] + 1 for i in room],
                               short + len(room), 1)
                for i, n in zip(room, sub):
                    if n > 1:
                        target[i] += n - 1
                        picked[names[i]] = (by_ch[names[i]] if target[i] >= caps[i]
                                            else fill(ranked[names[i]], order, target[i], m))
                        got[i] = m.pages(picked[names[i]])
    out = []
    for i, ch in enumerate(names):
        e = exam["chapters"][ch]
        want = {"equal": s["per_chapter"], "balance": s["min_pages"],
                "custom": s["pages"].get(ch, 0)}.get(mode, 0)
        out.append({"name": ch, "unit": unit_of[ch], "share": round(e["share"], 4), "recent": round(e["recent"], 4),
                    "asked_in": e["asked_in"], "papers": e["papers"], "library_questions": len(by_ch[ch]),
                    "library_pages": caps[i], "pages": got[i], "questions": len(picked[ch]),
                    "short": max(0, want - got[i]) if got[i] >= caps[i] else 0})
    kept = [c for c in out if c["questions"]]
    lack = [c for c in out if c["short"]]
    if lack:
        notes.append("Not enough questions installed for: "
                     + ", ".join(f"{c['name']} (all {c['pages']} page{'s' if c['pages'] != 1 else ''} used)" for c in lack)
                     + ". Add more years or papers to fill them.")
    if mode == "balance" and s["total"] and sum(got) < goal:
        most = sum(caps) + extra_pages(names)
        if most < s["total"]:
            notes.append(f"The library can only fill {most} pages, not {s['total']}.")
    if empty:
        notes.append("No questions at all for: " + ", ".join(empty) + ".")
    return {"mode": mode, "sizing": s, "merged_chapters": merged, "chapters": out, "notes": notes,
            "uids": [q["uid"] for ch in names for q in picked[ch]],
            "questions": sum(c["questions"] for c in out), "question_pages": sum(got),
            "total_pages": sum(got) + extra_pages([c["name"] for c in kept]),
            "library_questions": len(rows), "library_pages": sum(caps) + extra_pages(names),
            "smallest": min(caps) if caps else 0,
            "exam": {k: exam[k] for k in ("papers", "sessions", "years")}}
