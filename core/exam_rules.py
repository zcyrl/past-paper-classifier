"""Create a test: the exam papers of each subject, syllabus rules, per-subject chapter purity verification,
Cambridge/Edexcel grade-threshold difficulty scoring, and smart question picking.

The PDF is made by core/exam_pdf.py, the page is app_pages/test.py.

How a test is made
  1. You pick units (and, if you like, only some of their topics).
  2. You pick the paper(s) the test is modelled on: Paper 1 / 2 / 3 / 4 / 5 / 6 (4MA1: 1F, 2F, 1H, 2H).
  3. You choose difficulty ('Any', 'Easy', 'Medium', 'Hard', 'Very Hard') and chapter precision ('Strict',
     'Balanced', 'Broad').
  4. validate() checks syllabus & library rules, runs the subject's advanced algorithm (core/subject_algo.py)
     to verify every candidate's primary chapter, paper-sequence consistency, and part-by-part purity (blocking
     misclassified or cross-unit out-of-chapter questions), and scores every candidate's difficulty using
     official Cambridge/Edexcel grade thresholds (core/thresholds.py) + mark/cognitive/complexity depth
     (core/difficulty.py).
  5. pick() chooses questions fairly across the selected units, optimizing difficulty fit, threshold priority,
     sub-part mark depth, chapter purity, and mark-budget packing.
"""
from __future__ import annotations

import json
import math
import random
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field, replace

from . import classify as K
from . import cut as C
from . import db
from . import difficulty as D
from . import overlap as O
from . import thresholds as T
from .classify import load_topics, topic_years
from .config import CATEGORIES, DB_PATH, SUBJECT, TOPICS_FILE, is_mcq
from .subject_algo import BaseAnalyzer, ScopeAnalysis, get_analyzer

# Small in-process caches: a plan preview is recomputed on every option change, and training the
# hybrid analyzer / decoding every paper / scoring the full paper pool takes seconds. Caches are
# keyed by DB + topics file mtime so they invalidate automatically after any edit.
_ANALYZER_CACHE: dict = {}
_DECODE_CACHE: dict = {}
_DIFF_CACHE: dict = {}
_TRIM_CACHE: dict = {}
_REMOVED_CACHE: dict = {}


def _cache_sig() -> tuple[int, int, int]:
    def mt(p):
        try:
            return p.stat().st_mtime_ns
        except OSError:
            return 0
    return (mt(DB_PATH), mt(TOPICS_FILE), mt(D.RATINGS_FILE))


# ---------------------------------------------------------------- the papers of each subject
@dataclass(frozen=True)
class Paper:
    key: str                     # "P4", "1H"
    title: str                   # "Theory (Extended)"
    category: str                # paper type in the library (core/config.py CATEGORIES)
    tier: str | None = None      # "core" / "extended" / "foundation" / "higher"; None = not tiered
    alt: str | None = None       # papers with the same alt group are alternatives (Paper 5 or Paper 6)
    first_year: int | None = None
    component: str | None = None # 4MA1: only components starting with this ("1H" also takes "1HR")
    marks: int = 80              # usual length: total marks (multiple choice: number of questions)
    minutes: int = 75            # usual time allowed

    @property
    def name(self) -> str:
        if self.key.startswith("U"):
            return f"Unit {self.key[1:]}"
        if self.key.startswith("AS"):
            return f"AS Paper {self.key[2:]}"
        return f"Paper {self.key[1:]}" if self.key.startswith("P") else f"Paper {self.key}"

    @property
    def label(self) -> str:
        return f"{self.name} · {self.title}"

    @property
    def mcq(self) -> bool:
        return is_mcq(self.category)


_IGCSE_SCIENCE = [
    Paper("P1", "Multiple choice (Core)", "mcq_core", "core", first_year=2016, marks=40, minutes=45),
    Paper("P2", "Multiple choice (Extended)", "mcq", "extended", marks=40, minutes=45),
    Paper("P3", "Theory (Core)", "theory_core", "core", marks=80, minutes=75),
    Paper("P4", "Theory (Extended)", "theory", "extended", marks=80, minutes=75),
    Paper("P5", "Practical test", "practical", alt="practical", marks=40, minutes=75),
    Paper("P6", "Alternative to practical", "atp", alt="practical", marks=40, minutes=60),
]
_A_LEVEL_SCIENCE = [
    Paper("P1", "Multiple choice (AS)", "mcq", marks=40, minutes=75),
    Paper("P2", "AS structured questions", "as", marks=60, minutes=75),
    Paper("P3", "Advanced practical skills (AS)", "prac", marks=40, minutes=120),
    Paper("P4", "A Level structured questions", "a2", marks=100, minutes=120),
    Paper("P5", "Planning, analysis and evaluation", "pae", marks=30, minutes=75),
]
PAPERS: dict[str, list[Paper]] = {
    "physics": _IGCSE_SCIENCE,
    "chem_o": _IGCSE_SCIENCE,
    "bio_o": _IGCSE_SCIENCE,
    "chem_a": _A_LEVEL_SCIENCE,
    "chem_edexcel": [
        # Titles must NOT repeat the "Unit N" that Paper.name adds in the label ("Unit 4 · Unit 4 · ..." bug).
        Paper("U1", "Structure, Bonding & Intro Organic (WCH11, IAS)", "u1", marks=80, minutes=90),
        Paper("U2", "Energetics, Groups 1/2/7 & Organic (WCH12, IAS)", "u2", marks=80, minutes=90),
        Paper("U3", "Practical Skills in Chemistry I (WCH13, IAS)", "u3", marks=50, minutes=80),
        Paper("U4", "Rates, Equilibria & Further Organic (WCH14, IA2)", "u4", marks=90, minutes=105),
        Paper("U5", "Transition Metals & Organic Nitrogen (WCH15, IA2)", "u5", marks=90, minutes=105),
        Paper("U6", "Practical Skills in Chemistry II (WCH16, IA2)", "u6", marks=50, minutes=80),
    ],
    "chem_edexcel_igcse_modular": [
        Paper("U1", "Principles, Inorganic, Physical & Organic - Part 1 (4WCH1/1C)", "u1",
              first_year=2025, marks=90, minutes=90),
        Paper("U2", "Principles, Inorganic, Physical & Organic - Part 2 (4WCH2/1C)", "u2",
              first_year=2025, marks=90, minutes=90),
    ],
    "chem_edexcel_linear": [
        Paper("P1", "Advanced Inorganic & Physical (9CH0/01)", "p1", first_year=2017, marks=90, minutes=105),
        Paper("P2", "Advanced Organic & Physical (9CH0/02)", "p2", first_year=2017, marks=90, minutes=105),
        Paper("P3", "General & Practical Principles (9CH0/03)", "p3", first_year=2017, marks=120, minutes=150),
        Paper("AS1", "Core Inorganic & Physical (8CH0/01)", "as1", first_year=2016, marks=80, minutes=90),
        Paper("AS2", "Core Organic & Physical (8CH0/02)", "as2", first_year=2016, marks=80, minutes=90),
    ],
    "chem_edexcel_igcse": [
        Paper("1C", "Core content (4CH1/1C)", "p1", first_year=2019, marks=110, minutes=120),
        Paper("2C", "All content incl. Chemistry-only (4CH1/2C)", "p2", first_year=2019, marks=70, minutes=75),
    ],
    "bio_a": _A_LEVEL_SCIENCE,
    "psych_a": [
        Paper("P1", "Approaches, issues and debates (AS)", "p1", marks=60, minutes=90),
        Paper("P2", "Research methods (AS)", "p2", marks=60, minutes=90),
        Paper("P3", "Specialist options: approaches, issues and debates (A Level)", "p3", marks=60, minutes=90),
        Paper("P4", "Specialist options: application and research methods (A Level)", "p4", marks=60, minutes=90),
    ],
    "maths_cie": [
        Paper("P1", "Core, non-calculator", "p1", "core", marks=80, minutes=90),
        Paper("P2", "Extended, non-calculator", "p2", "extended", marks=100, minutes=120),
        Paper("P3", "Core, calculator", "p3", "core", marks=80, minutes=90),
        Paper("P4", "Extended, calculator", "p4", "extended", marks=100, minutes=120),
    ],
    "maths": [
        Paper("1F", "Foundation", "foundation", "foundation", component="1F", marks=100, minutes=120),
        Paper("2F", "Foundation", "foundation", "foundation", component="2F", marks=100, minutes=120),
        Paper("1H", "Higher", "theory", "higher", component="1H", marks=100, minutes=120),
        Paper("2H", "Higher", "theory", "higher", component="2H", marks=100, minutes=120),
    ],
}

TIER_NAMES = {"core": "Core", "extended": "Extended", "foundation": "Foundation", "higher": "Higher"}
LOWER_TIER = {"core", "foundation"}

# Topics only in the upper tier, by syllabus reference (from the syllabuses in syllabuses/):
#   0610: the Core column is empty (Supplement only) for these sub-topics
#   0580: the Core column says "Extended content only" for these sub-topics
#   4MA1: the Foundation tier content says "Higher Tier only" for these
UPPER_ONLY = {
    "bio_o": {"8.4", "17.2", "17.3"},
    "maths_cie": {"E1.17", "E1.18", "E2.3", "E2.8", "E2.12", "E2.13", "E3.4", "E3.7", "E4.8", "E6.3", "E6.4",
                  "E6.5", "E6.6", "E7.2", "E7.3", "E7.4", "E8.4", "E9.6", "E9.7"},
    "maths": {"2.5", "3.2", "3.4", "5.1"},
}

STRICTNESS_MODES = ("strict", "balanced", "broad")
STRICTNESS_LABELS = {
    "strict": "Strict (selected chapters only)",
    "balanced": "Balanced (allow minor earlier prerequisites)",
    "broad": "Broad (allow synoptic multi-chapter)",
}


def papers() -> list[Paper]:
    """This subject's papers (only those whose paper type the app knows)."""
    return [p for p in PAPERS.get(SUBJECT, []) if p.category in CATEGORIES]


def paper(key: str) -> Paper:
    return next(p for p in papers() if p.key == key)


def join(words) -> str:
    words = list(words)
    if not words:
        return ""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def paper_names(ps) -> str:
    """'Papers 1, 2 and 3' / 'Paper 4' / 'Units 1 and 2'."""
    ps = list(ps)
    if not ps:
        return "no paper"
    if all(p.key.startswith("U") for p in ps):
        keys = [p.key[1:] for p in ps]
        return ("Unit " if len(keys) == 1 else "Units ") + join(keys)
    if any(p.key.startswith("AS") for p in ps):
        return join(p.name for p in ps)
    keys = [p.key[1:] if p.key.startswith("P") else p.key for p in ps]
    return ("Paper " if len(keys) == 1 else "Papers ") + join(keys)


# ---------------------------------------------------------------- units and topics
def units(data=None) -> list[dict]:
    """[{"no": 1, "name", "topics": [{"name", "ref"}], "categories", "years"}] in syllabus order."""
    data = data or load_topics()
    out = []
    for i, u in enumerate(data["units"], 1):
        out.append({"no": i, "name": u["name"], "categories": u.get("categories"), "years": u.get("years"),
                    "topics": [{"name": t["name"], "ref": t.get("syllabus_ref"),
                                "categories": t.get("categories") or u.get("categories"),
                                "years": t.get("years") or u.get("years")} for t in u["topics"]]})
    return out


def unit_label(u: dict) -> str:
    return f"{u['no']} · {u['name']}"


def topic_fits(t: dict, p: Paper) -> tuple[bool, str]:
    """Can this topic be examined on this paper? (yes/no, reason when no)"""
    cats = t.get("categories")
    if cats and p.category not in cats:
        return False, "category"
    if p.tier in LOWER_TIER and t.get("ref") in UPPER_ONLY.get(SUBJECT, set()):
        return False, "tier"
    return True, ""


def unit_papers(u: dict, ps) -> list[Paper]:
    """The papers (of ps) that examine at least one topic of this unit."""
    return [p for p in ps if any(topic_fits(t, p)[0] for t in u["topics"])]


# ---------------------------------------------------------------- marks of a question
_TOTAL = re.compile(r"\[\s*Total\s*:?\s*(\d{1,3})\s*\]", re.I)
_EDEXCEL = re.compile(r"Total\s+for\s+Question\s+\d+\s*(?:is|=)\s*(\d{1,3})\s*marks?", re.I)
_PART = re.compile(r"[\[(]\s*(\d{1,2})\s*(?:marks?)?\s*[\])]")


def marks_of(q: dict) -> int | None:
    """Marks printed on the question: multiple choice 1, else [Total: n] / 'Total for Question 3 is 5 marks' /
    the sum of the part marks [n]. None when nothing is printed (the test then uses a typical value)."""
    if is_mcq(q.get("category")):
        return 1
    mi = D.parse_mark_structure(q)
    return mi["total"] if mi["printed"] else None


# ---------------------------------------------------------------- the library
def _usable(q: dict, years, sessions, own_years, require_ms=True) -> bool:
    if q["excluded"]:
        return False
    if q["dup_of"] and not q["dup_keep"]:
        return False                        # a repeat of another question
    removed = json.loads(q.get("removed") or "{}") if isinstance(q.get("removed"), str) else (q.get("removed") or {})
    if removed and not q.get("removed_keep"):
        return False                        # content (all or some parts) no longer in the current syllabus
    yr = own_years.get(q["topic"]) or years
    if not (yr[0] <= q["year"] <= yr[1]):
        return False
    if q["session"] not in sessions:
        return False
    if require_ms:
        if is_mcq(q["category"]):
            if q.get("ms_answer") not in ("A", "B", "C", "D"):
                return False
        elif not (q.get("ms_src") and q.get("ms_segs") and q.get("ms_segs") != "[]"):
            return False
    return True


def check_syllabus(rows) -> None:
    """Set 'removed' of every row from today's topics.json. The column in the database is only as new as the last
    Topics run, so a test never relies on it: a rule added later has to count for questions already in the library."""
    data = K.load_topics()
    groups, since = K.load_removed(data), K.syllabus_from(data)
    key = (SUBJECT, _cache_sig()[1])
    if key not in _REMOVED_CACHE:
        _REMOVED_CACHE.clear()
        _REMOVED_CACHE[key] = {}
    seen = _REMOVED_CACHE[key]
    for r in rows:
        k = (r["category"], r["year"], r["text"])
        if k not in seen:
            seen[k] = K.detect_removed(r["text"] or "", r["category"], groups, None, r["year"], since)
        r["removed"] = seen[k]


def library(ps, years, sessions, require_ms=True, off_syllabus: set | None = None) -> dict[str, list[dict]]:
    """paper key -> the usable questions of that paper (any topic), years and sessions.
    off_syllabus: collects the uids that were left out only because they are not in the current syllabus."""
    cats = sorted({p.category for p in ps})
    if not cats:
        return {}
    # Edexcel IAL / Modular: linear 9CH0/8CH0 or 4CH1 questions borrowed with category "lin"
    # are valid sources for the modular unit papers too (their topics carry the unit category).
    uses_lin = (SUBJECT in ("chem_edexcel", "chem_edexcel_igcse_modular")
                and any(c.startswith("u") and c[1:].isdigit() for c in cats))
    qcats = sorted(set(cats) | ({"lin"} if uses_lin else set()))
    own_years = {t: y for t, y in topic_years().items() if y}
    with db.conn() as c:
        rows = [dict(r) for r in c.execute(
            f"SELECT * FROM questions WHERE category IN ({','.join('?' * len(qcats))})", qcats)]
    for r in rows:                          # same shapes as db.all_questions (the PDF code expects them)
        r["segs"] = json.loads(r.get("segs") or "[]")
        r["ms_segs"] = json.loads(r.get("ms_segs") or "[]")
        r["also_topics"] = json.loads(r.get("also_topics") or "[]")
    check_syllabus(rows)
    out = {}
    for p in ps:
        allowed_cats = {p.category}
        if uses_lin and p.category.startswith("u") and p.category[1:].isdigit():
            allowed_cats.add("lin")
        mine = [q for q in rows if q["category"] in allowed_cats
                and (not p.component or str(q["component"] or "").upper().startswith(p.component))]
        out[p.key] = [q for q in mine if _usable(q, tuple(years), sessions, own_years, require_ms)]
        if off_syllabus is not None:
            off_syllabus.update(q["uid"] for q in mine if q["removed"] and not q["removed_keep"] and
                                _usable({**q, "removed": {}}, tuple(years), sessions, own_years, require_ms))
    return out


def _manual_examples_from_db() -> list[tuple[str, str]]:
    """Fetch manually verified (text, topic) pairs to train the subject analyzer's hybrid ML component."""
    try:
        with db.conn() as c:
            rows = c.execute("SELECT text, topic FROM questions WHERE topic_manual=1 AND COALESCE(topic,'') != ''").fetchall()
        return [(r[0], r[1]) for r in rows if r[0] and r[1]]
    except Exception:
        return []


# ---------------------------------------------------------------- the rules
@dataclass
class Issue:
    level: str          # "error" (cannot build) / "warning" (builds, but read this) / "info"
    title: str
    detail: str = ""


@dataclass
class Plan:
    """What validate() worked out: for each paper, allowed topics, purity-verified pool, difficulty profiles,
    rejected out-of-chapter audit trail, and threshold coverage."""
    papers: list[Paper] = field(default_factory=list)
    topics: dict[str, list[str]] = field(default_factory=dict)          # paper key -> topic names (syllabus order)
    unit_of: dict[str, str] = field(default_factory=dict)             # topic -> unit name
    pool: dict[str, list[dict]] = field(default_factory=dict)         # paper key -> purity-verified candidate questions
    scope: dict[str, dict[str, ScopeAnalysis]] = field(default_factory=dict)
    difficulty: dict[str, dict[str, D.DifficultyProfile]] = field(default_factory=dict)
    rejected: dict[str, list[tuple[dict, ScopeAnalysis]]] = field(default_factory=dict)
    threshold_stats: dict[str, dict] = field(default_factory=dict)
    strictness: str = "strict"
    difficulty_level: str = "any"
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(i.level == "error" for i in self.issues)

    def errors(self):
        return [i for i in self.issues if i.level == "error"]


def validate(unit_names, paper_keys, years, sessions, lengths=None, topic_names=None, require_ms=True,
             data=None, lib=None, strictness: str = "strict", min_conf: float = 0.22,
             difficulty: str = "any", use_thresholds: bool = True, threshold_boost: float = 1.0,
             min_part_marks: int = 0, min_question_marks: int = 0, max_question_marks: int = 0,
             tmap: dict | None = None) -> Plan:
    """Check a test before it is built, run per-subject chapter purity verification, and score difficulty."""
    plan = Plan(strictness=strictness, difficulty_level=difficulty)
    add = lambda level, title, detail="": plan.issues.append(Issue(level, title, detail))
    raw_data = data or load_topics()
    all_units = units(raw_data)
    by_name = {u["name"]: u for u in all_units}
    chosen = [by_name[n] for n in unit_names if n in by_name]
    ps = [p for p in papers() if p.key in set(paper_keys)]
    plan.papers = ps
    for u in all_units:
        for t in u["topics"]:
            plan.unit_of[t["name"]] = u["name"]

    # ---- 1. something picked
    if not chosen:
        add("error", "Pick at least one unit.", "Start with the units the test covers, then pick the paper(s).")
    if not ps:
        add("error", "Pick at least one paper.", "The paper decides the kind of questions: multiple choice, "
                                                 "theory, practical ...")
    if not sessions:
        add("error", "Pick at least one exam session.")
    if not chosen or not ps:
        return plan

    # ---- 2. papers that cannot go together
    tiers = {}
    for p in ps:
        if p.tier:
            tiers.setdefault(p.tier, []).append(p)
    if len(tiers) > 1:
        (t1, _), (t2, _) = list(tiers.items())[:2]
        low, high = (t1, t2) if t1 in LOWER_TIER else (t2, t1)
        all_low = [p for p in papers() if p.tier == low]
        all_high = [p for p in papers() if p.tier == high]
        add("error", f"{paper_names(tiers[low])} ({TIER_NAMES[low]}) and {paper_names(tiers[high])} "
                     f"({TIER_NAMES[high]}) can't be in the same test.",
            f"A candidate is entered for one tier only: {TIER_NAMES[low]} ({paper_names(all_low)}) or "
            f"{TIER_NAMES[high]} ({paper_names(all_high)}). Keep the papers of one tier, or make two tests.")
    alts = {}
    for p in ps:
        if p.alt:
            alts.setdefault(p.alt, []).append(p)
    for group in alts.values():
        if len(group) > 1:
            add("error", f"{join(p.label for p in group)} can't be in the same test.",
                "They are alternatives: a candidate takes either the practical test (Paper 5) or the "
                "Alternative to practical (Paper 6), never both. Keep one of them.")

    # ---- 3. which topics each paper may use
    narrowed = set(topic_names) if topic_names else None
    for p in ps:
        plan.topics[p.key] = []
    for u in chosen:
        topics = [t for t in u["topics"] if narrowed is None or t["name"] in narrowed]
        if narrowed is not None and not topics:
            add("error", f"Unit {u['no']} ({u['name']}) is picked but none of its topics are.",
                "Pick at least one of its topics, or take the unit off the list.")
            continue
        fits = {p.key: [t for t in topics if topic_fits(t, p)[0]] for p in ps}
        taking = [p for p in ps if fits[p.key]]
        examined_on = unit_papers({**u, "topics": topics}, papers())
        if not taking:
            reason = next((topic_fits(t, ps[0])[1] for t in topics), "")
            if reason == "tier":
                add("error", f"Unit {u['no']} ({u['name']}) can't go on {paper_names(ps)}.",
                    f"Everything picked in this unit is {TIER_NAMES[_upper(ps)]} content only, and "
                    f"{paper_names(ps)} {'is a' if len(ps) == 1 else 'are'} {TIER_NAMES[ps[0].tier]} paper"
                    f"{'' if len(ps) == 1 else 's'}. It is examined on {paper_names(examined_on)}.")
            else:
                add("error", f"Unit {u['no']} ({u['name']}) is not examined on {paper_names(ps)}.",
                    (_unit_kind(u) or f"It is examined on {paper_names(examined_on)}.") +
                    f" Add {'that paper' if len(examined_on) == 1 else 'one of those papers'} or take this unit "
                    f"off the test.")
            continue
        for p in ps:
            if not fits[p.key]:
                add("info", f"Unit {u['no']} ({u['name']}) goes only on {paper_names(taking)}.",
                    _unit_kind(u) or f"{p.label} does not examine it.")
            else:
                left = [t["name"] for t in topics if t not in fits[p.key]]
                if left:
                    add("warning", f"{len(left)} topic(s) of Unit {u['no']} are left out of {p.name}.",
                        f"{join(left)}: {TIER_NAMES[_upper([p]) or 'extended']} content only, never set on "
                        f"{p.label}.")
                plan.topics[p.key] += [t["name"] for t in fits[p.key]]
    routed = any(plan.topics.values())
    for p in ps:
        if routed and not plan.topics[p.key]:
            add("error", f"{p.label} has no unit to take questions from.",
                f"None of the picked units is examined on {p.name}. Add a unit it examines, or take {p.name} off.")

    # ---- 4. years
    y0, y1 = years
    too_early = set()
    for p in ps:
        if p.first_year and y1 < p.first_year:
            too_early.add(p.key)
            add("error", f"{p.label} did not exist in {y0}–{y1}.",
                f"It was first set in {p.first_year}. Change the years to include {p.first_year} or later.")
        elif p.first_year and y0 < p.first_year:
            add("info", f"{p.name} questions come from {p.first_year}–{y1} only.",
                f"{p.label} was first set in {p.first_year}.")
    for u in chosen:
        ty = [t for t in u["topics"] if t.get("years") and (narrowed is None or t["name"] in narrowed)]
        if not ty:
            continue
        a, b = ty[0]["years"]
        if b < y0 or a > y1:
            add("warning", f"Unit {u['no']} ({u['name']}) was not in the syllabus in {y0}–{y1}.",
                f"It is set on {a}–{b} papers only, so its questions come from {a}–{b} papers, outside the years "
                f"you picked (the same rule as your booklets; set on the Topics step).")
        else:
            add("info", f"Unit {u['no']} ({u['name']}) questions come from {a}–{b} papers only.",
                "It is only set on those papers (the same rule as your booklets; set on the Topics step).")

    # ---- 5. Per-subject deep scope verification + Cambridge/Edexcel threshold difficulty scoring
    custom_lib = lib is not None
    off_syllabus: set = set()
    lib = lib if lib is not None else library(ps, years, sessions, require_ms, off_syllabus)
    since = K.syllabus_from(raw_data)
    if off_syllabus and not raw_data.get("removed_content"):
        add("warning", f"Papers before {since} are not used.",
            f"The syllabus changed in {since} and this subject has no list of removed content yet, so "
            f"{len(off_syllabus)} older question(s) cannot be checked. Add the list on the Topics step to use them.")
    elif off_syllabus:
        add("info", f"{len(off_syllabus)} question(s) left out: not in the current syllabus.",
            f"Papers from {since} on were set on this syllabus; every older question is checked against the "
            f"content that was removed." if since else "They use content on this subject's removed-content list.")
    examples = _manual_examples_from_db() if lib else []
    sig = _cache_sig()
    custom_data = data is not None
    akey = (SUBJECT, sig, len(examples), id(raw_data) if custom_data else None)
    analyzer = _ANALYZER_CACHE.get(akey)
    if analyzer is None:
        analyzer = get_analyzer(raw_data, examples=examples)
        if len(_ANALYZER_CACHE) > 16:
            _ANALYZER_CACHE.clear()
        _ANALYZER_CACHE[akey] = analyzer
    if tmap is None:
        tmap = T.load_hardness_map() if use_thresholds else {}
    chosen_unit_names = {u["name"] for u in chosen}
    tmap_sig = (len(tmap), round(sum(float(v.get("hardness") or 0) for v in tmap.values()), 4)) if tmap else (0, 0)
    sess_key = tuple(sorted(sessions))

    covers: dict[str, list[str]] = defaultdict(list)     # unit -> the papers of this test that have questions on it
    empties = []                                         # (paper, units it has nothing on, how to explain that)
    for p in ps:
        allowed = set(plan.topics[p.key])
        allowed_units = {plan.unit_of[t] for t in allowed if t in plan.unit_of} & chosen_unit_names
        raw_paper_qs = lib.get(p.key, [])

        # Decode every source paper jointly so monotonic MCQ Viterbi / 9990 P3-P4 block partitioning works.
        # Structured papers without paper-sequence decoding do not need a full-pool pass: each picked
        # candidate is verified directly inside analyze_scope (much faster for one-shot bot plan calls).
        own_decode = type(analyzer).decode_paper is not BaseAnalyzer.decode_paper
        if own_decode:
            viterbi_needed = True
        else:
            years_in = {int(q.get("year") or 0) for q in raw_paper_qs} or {y0, y1}
            viterbi_needed = any(analyzer.syllabus_rank_map(yr, p.category) is not None for yr in years_in)
        if viterbi_needed:
            dkey = (SUBJECT, sig, p.key, p.category, y0, y1, sess_key, bool(require_ms),
                    id(raw_data) if custom_data else None, id(lib) if custom_lib else None)
            decoded_map = _DECODE_CACHE.get(dkey)
            if decoded_map is None:
                by_file: dict[str, list[dict]] = defaultdict(list)
                for q in raw_paper_qs:
                    by_file[q.get("file") or q["uid"]].append(q)
                decoded_map = {}
                for _, fqs in by_file.items():
                    decoded_map.update(analyzer.decode_paper(fqs, category=p.category))
                if len(_DECODE_CACHE) > 24:
                    _DECODE_CACHE.clear()
                _DECODE_CACHE[dkey] = decoded_map
        else:
            decoded_map = {}

        kept_pool: list[dict] = []
        scope_map: dict[str, ScopeAnalysis] = {}
        rejected_list: list[tuple[dict, ScopeAnalysis]] = []
        rescued = 0
        blocked_misclassified = 0
        blocked_cross_unit = 0
        minq = max(0, int(min_question_marks or 0))
        maxq = max(0, int(max_question_marks or 0))
        trimmed: list[tuple[dict, ScopeAnalysis]] = []       # mixed questions used without their off-topic end
        trim_cuts: list[dict] = []

        for q in raw_paper_qs:
            dec = decoded_map.get(q["uid"]) if viterbi_needed else None
            db_in = q.get("topic") in allowed
            dec_in = bool(viterbi_needed and dec and dec["topic"] in allowed)
            if not db_in and not dec_in:
                continue
            sc = analyzer.analyze_scope(
                q, allowed_topics=allowed, allowed_units=allowed_units,
                decoded=dec, strictness=strictness, min_conf=min_conf,
                narrowed_topics=bool(narrowed),
            )
            scope_map[q["uid"]] = sc
            if sc.in_scope:
                q_copy = dict(q)
                q_copy["topic"] = sc.verified_topic
                q_copy["unit"] = sc.verified_unit
                q_copy["purity"] = sc.purity
                kept_pool.append(q_copy)
                if not db_in and dec_in:
                    rescued += 1
            else:
                if db_in:
                    cuts = []
                    if not p.mcq and strictness in ("strict", "balanced"):
                        tkey = None if (custom_lib or custom_data) else (
                            SUBJECT, sig, len(examples), q["uid"], frozenset(allowed), bool(narrowed), min_conf, minq, maxq)
                        cuts = _TRIM_CACHE.get(tkey) if tkey else None
                        if cuts is None:
                            cuts = _on_topic_cuts(q, sc, analyzer, allowed, allowed_units, min_conf,
                                                  bool(narrowed), minq, maxq)
                            if tkey:
                                if len(_TRIM_CACHE) > 4000:
                                    _TRIM_CACHE.clear()
                                _TRIM_CACHE[tkey] = cuts
                    if cuts:
                        trimmed.append((q, sc))
                        for cq, csc in cuts:
                            trim_cuts.append(cq)
                            scope_map[cq["uid"]] = csc
                        continue
                    rejected_list.append((q, sc))
                    if sc.verified_unit not in allowed_units:
                        blocked_misclassified += 1
                    elif sc.foreign_units or sc.foreign_topics:
                        blocked_cross_unit += 1

        # Score difficulty over the FULL usable paper-category pool first, so percentiles and
        # bands stay stable whatever chapters the test picks (then keep only the requested band).
        fkey = (SUBJECT, sig, p.key, p.category, y0, y1, sess_key, bool(require_ms),
                bool(use_thresholds), round(float(threshold_boost), 3), tmap_sig,
                id(lib) if custom_lib else None)
        all_diff = _DIFF_CACHE.get(fkey)
        if all_diff is None:
            all_diff = D.score_pool(
                raw_paper_qs, subject=SUBJECT, category=p.category,
                tmap=tmap, use_thresholds=use_thresholds, threshold_boost=threshold_boost,
            )
            if len(_DIFF_CACHE) > 24:
                _DIFF_CACHE.clear()
            _DIFF_CACHE[fkey] = all_diff
        allowed_bands = D.band_set(difficulty)
        bounds_active = minq > 0 or maxq > 0
        if bounds_active and maxq and minq > maxq:
            add("error", f"Minimum marks per question ({minq}) is higher than the maximum ({maxq}).",
                "Set min <= max, or 0 for no limit on that side.")
            plan.pool[p.key] = []
            plan.scope[p.key] = scope_map
            plan.difficulty[p.key] = {}
            plan.rejected[p.key] = rejected_list
            plan.threshold_stats[p.key] = T.coverage_stats(raw_paper_qs, tmap)
            continue

        scope_verified_pool = kept_pool
        range_lbl = (f"{minq}–{maxq}" if minq and maxq else
                     (f"at least {minq}" if minq else f"at most {maxq}"))
        ref_raw = [pr.raw_score for pr in all_diff.values()]
        if bounds_active:
            effective = []
            cut_parents = set()
            cut_count = 0
            for q in scope_verified_pool:
                prof = all_diff.get(q["uid"])
                mk = prof.total_marks if prof else _marks(q, raw_paper_qs)
                in_min = (minq <= 0) or (mk >= minq)
                in_max = (maxq <= 0) or (mk <= maxq)
                if in_min and in_max:
                    effective.append((q, prof))
                    continue
                if p.mcq or mk < minq:
                    continue                    # MCQs are fixed at 1 mark and never altered; too-short Qs can't split
                if maxq and mk > maxq:
                    for cq in C.part_bundles(q, minq, maxq):
                        cq["topic"] = q["topic"]
                        cq["unit"] = q["unit"]
                        cq["purity"] = q.get("purity", 1.0)
                        cprof = D.score_cut_question(
                            cq, ref_raw, subject=SUBJECT, category=p.category, tmap=tmap,
                            use_thresholds=use_thresholds, threshold_boost=threshold_boost)
                        parent_sc = scope_map.get(q["uid"])
                        if parent_sc is not None:
                            scope_map[cq["uid"]] = replace(parent_sc, uid=cq["uid"])
                        effective.append((cq, cprof))
                        cut_parents.add(q["uid"])
                        cut_count += 1
            verified_pool = [q for q, _ in effective]
            prof_map = {q["uid"]: pr for q, pr in effective if pr is not None}
            if cut_count:
                add("info", f"{p.name} marks range ({range_lbl}): cut {cut_count} standalone part question(s) from "
                            f"{len(cut_parents)} original question(s).",
                    "Only consecutive top-level parts (with the shared question stem) were used; parts that depend "
                    "on skipped earlier parts were left out.")
        else:
            verified_pool = scope_verified_pool
            prof_map = {q["uid"]: all_diff[q["uid"]] for q in verified_pool if q["uid"] in all_diff}
            cut_count = 0

        for cq in trim_cuts:                # already on topic, and inside the marks range
            verified_pool = verified_pool + [cq]
            prof_map[cq["uid"]] = D.score_cut_question(
                cq, ref_raw, subject=SUBJECT, category=p.category, tmap=tmap,
                use_thresholds=use_thresholds, threshold_boost=threshold_boost)
        scope_verified_pool = scope_verified_pool + trim_cuts

        if allowed_bands is not None:
            kept_pool = [q for q in verified_pool
                         if q["uid"] in prof_map and prof_map[q["uid"]].band in allowed_bands]
        else:
            kept_pool = list(verified_pool)
        diff_map = {q["uid"]: prof_map[q["uid"]] for q in kept_pool if q["uid"] in prof_map}
        cov = T.coverage_stats(kept_pool or raw_paper_qs, tmap)

        plan.pool[p.key] = kept_pool
        plan.scope[p.key] = scope_map
        plan.difficulty[p.key] = diff_map
        plan.rejected[p.key] = rejected_list
        plan.threshold_stats[p.key] = cov

        if not allowed or p.key in too_early:
            continue

        mode, n = (lengths or {}).get(p.key, ("questions" if p.mcq else "marks", p.marks))
        band_lbl = D.DIFFICULTY_LABELS.get(difficulty, difficulty)
        prec_lbl = STRICTNESS_LABELS[strictness].split(" (")[0]

        # What another setting would really give, so the messages below never suggest one that changes nothing.
        def supply(pool, profs) -> dict[str, tuple[str, int]]:
            """original question -> (unit, most marks it can give)"""
            got: dict[str, tuple[str, int]] = {}
            for q in pool:
                key = q.get("parent_uid") or q["uid"]
                mk = int(profs[q["uid"]].total_marks) if q["uid"] in profs else _marks(q, raw_paper_qs)
                if mk > got.get(key, ("", 0))[1]:
                    got[key] = (q["unit"], mk)
            return got

        def at_precision(level: str) -> dict[str, tuple[str, int]]:
            """The supply at a wider chapter precision, same difficulty and marks range."""
            # A question let in whole replaces its trimmed version (and may be of another difficulty). Broad never trims.
            whole = {q["uid"] for q, sc in trimmed if level == "broad" or analyzer.gate(sc, level, min_conf)[0]}
            cut_uids = {cq["uid"] for cq in trim_cuts if cq["parent_uid"] in whole}
            got = supply([q for q in kept_pool if q["uid"] not in cut_uids], diff_map)
            for q, sc in rejected_list + trimmed:
                prof = all_diff.get(q["uid"])
                if prof is None or not analyzer.gate(sc, level, min_conf)[0]:
                    continue
                mk = int(prof.total_marks)
                if (allowed_bands is None or prof.band in allowed_bands) and mk >= minq and (not maxq or mk <= maxq):
                    if mk > got.get(q["uid"], ("", 0))[1]:
                        got[q["uid"]] = (sc.verified_unit, mk)
            return got

        def size(got: dict) -> int:
            return len(got) if mode == "questions" else sum(m for _, m in got.values())

        now = supply(kept_pool, diff_map)
        wider = {lvl: at_precision(lvl) for lvl in STRICTNESS_MODES[STRICTNESS_MODES.index(strictness) + 1:]}
        any_level = supply(verified_pool, prof_map) if allowed_bands is not None else {}

        def ways_out() -> str:
            word = "questions" if mode == "questions" else "marks"
            opts = []
            if size(any_level) > size(now):
                opts.append(f"Difficulty 'Any' ({size(any_level)} {word})")
            best = size(now)
            for lvl, got in wider.items():
                if size(got) > best:
                    best = size(got)
                    opts.append(f"Chapter precision '{STRICTNESS_LABELS[lvl].split(' (')[0]}' ({best} {word})")
            if not opts:
                return "Add units, years or sessions, or download more papers."
            return f"What would give more: {'; '.join(opts)}. Or add units, years or sessions."

        # Report how our per-subject precision filter protected the test
        if blocked_misclassified or blocked_cross_unit or rescued or trimmed:
            bits = []
            if blocked_misclassified:
                bits.append(f"{blocked_misclassified} misclassified out-of-chapter")
            if blocked_cross_unit:
                bits.append(f"{blocked_cross_unit} cross-unit multi-chapter")
            msg_parts = []
            if bits:
                msg_parts.append("Blocked " + " and ".join(bits) + f" question(s) in {prec_lbl} mode.")
            if trimmed:
                msg_parts.append(f"Kept only the on-topic opening parts of {len(trimmed)} mixed question(s).")
            if rescued:
                msg_parts.append(f"Rescued {rescued} question(s) verified inside your units.")
            add("info", f"{p.name} chapter filter: {len(scope_verified_pool)} verified questions.", " ".join(msg_parts))
        if allowed_bands is not None and len(verified_pool) != len(kept_pool):
            add("info", f"{p.name} difficulty filter ({band_lbl}): "
                        f"{len(kept_pool)} of {len(verified_pool)} verified questions are in this band.",
                "Every picked question will be in the requested difficulty band (not a mix).")

        # Threshold availability note when difficulty tuning is active
        if (difficulty != "any" and use_thresholds and cov["total_papers"] > 0 and cov["matched_papers"] == 0
                and SUBJECT not in ("chem_edexcel_igcse", "chem_edexcel_igcse_modular")):
            add("warning", f"{p.name}: no Cambridge/Edexcel grade thresholds downloaded yet.",
                "Click 'Download grade thresholds' to factor low/high exam thresholds into difficulty selection. "
                "Right now difficulty uses question marks, command words, and complexity only.")

        if not kept_pool:
            if rejected_list and strictness == "strict" and not scope_verified_pool:
                add("error", f"No pure {p.name} questions on these units in Strict mode ({len(rejected_list)} cross-unit/ambiguous excluded).",
                    ("Many full questions span two units. " if not p.mcq else "") + ways_out())
            elif bounds_active and not verified_pool:
                if p.mcq:
                    add("error", f"No {p.name} questions within {range_lbl} marks on these units.",
                        "Multiple-choice questions are fixed at 1 mark and cannot be cut. Widen the marks range, "
                        "or take this multiple-choice paper off the test.")
                else:
                    add("error", f"No {p.name} questions within {range_lbl} marks on these units.",
                        f"{len(scope_verified_pool)} verified question(s) were outside this range, or could not be split "
                        f"safely into standalone top-level parts (parts that depend on earlier parts are never cut). "
                        f"Widen the min/max range, add years/sessions/units, or switch Chapter precision.")
            elif allowed_bands is not None and verified_pool:
                add("error", f"No {band_lbl} {p.name} questions on these units "
                             f"({len(verified_pool)} verified questions were outside the {difficulty.replace('_', ' ').title()} band).",
                    ways_out())
            elif bounds_active:
                add("error", f"No {p.name} questions within {range_lbl} marks on these units.",
                    "Widen the min/max range, add years/sessions/units, or switch Chapter precision.")
            else:
                add("error", f"No {p.name} questions on these units in your library ({y0}–{y1}).",
                    f"Download and prepare {p.label} papers on step 1 (Get papers), or change the years / sessions. "
                    f"Questions with no mark scheme and repeated questions are not used.")
            continue

        # Units that will have no question, one message per real reason.
        have = {q["unit"] for q in kept_pool}
        for name in have:
            covers[name].append(p.name)
        in_range = defaultdict(list)
        for q in verified_pool:
            in_range[q["unit"]].append(q)
        on_topic = {q["unit"] for q in scope_verified_pool}
        left_out = defaultdict(int)
        for _, sc in rejected_list:
            left_out[sc.verified_unit] += 1
        why_empty: dict[str, list[dict]] = defaultdict(list)
        for u in chosen:
            if u["name"] in have or not any(t["name"] in allowed for t in u["topics"]):
                continue
            why_empty["level" if u["name"] in in_range else "range" if u["name"] in on_topic else
                      "mixed" if left_out[u["name"]] else "none"].append(u)

        def precision_tip(us, wider=wider) -> str:
            """The first wider precision that brings a question back for some of these units."""
            for lvl, got in wider.items():
                back = [u for u in us if any(name == u["name"] for name, _ in got.values())]
                if back:
                    return (f" Chapter precision '{STRICTNESS_LABELS[lvl].split(' (')[0]}' would bring back "
                            f"{join('Unit ' + str(u['no']) for u in back)}.")
            return ""

        # Written after the last paper (another paper may cover the unit), so it keeps this paper's values.
        def explain(reason, us, p=p, in_range=in_range, prof_map=prof_map, left_out=left_out,
                    tip=precision_tip) -> tuple[str, str]:
            it = "it" if len(us) == 1 else "them"
            if reason == "level":
                counts = []
                for u in us:
                    bands = defaultdict(int)
                    for q in in_range[u["name"]]:
                        if q["uid"] in prof_map:
                            bands[prof_map[q["uid"]].band] += 1
                    counts.append(f"Unit {u['no']}: " + ", ".join(
                        f"{bands[b]} {b}" for b in ("Easy", "Medium", "Hard", "Very Hard") if bands[b]))
                return (f"No {band_lbl} {p.name} questions on {unit_list(us)}.",
                        f"Your library has them at other levels ({'; '.join(counts)}). {{rest}} "
                        f"Pick another Difficulty to include {it}." + tip(us))
            if reason == "range":
                return (f"No {p.name} questions within {range_lbl} marks on {unit_list(us)}.",
                        f"{{rest}} Widen the marks range to include {it}.")
            if reason == "mixed":
                k = sum(left_out[u["name"]] for u in us)
                return (f"No {p.name} questions only on {unit_list(us)}.",
                        f"{k} question(s) were left out in {prec_lbl} mode: they also test units you didn't pick, or "
                        f"their topic is not certain. {{rest}}" + tip(us))
            return (f"No {p.name} questions on {unit_list(us)} in your library ({y0}–{y1}).",
                    "{rest} Add years or sessions, or download more papers.")

        empties += [(reason, us, explain) for reason, us in why_empty.items()]

        if n <= 0:
            add("error", f"Set how long {p.name} is.", "Give a number of marks or questions above 0.")
            continue
        marks_by_parent = _marks_by_parent(kept_pool, diff_map)
        avail_q = len(marks_by_parent)
        if mode == "questions":
            if n > avail_q:
                tip = " " + ways_out()
                if bounds_active:
                    tip = f" Widen the marks range ({range_lbl})." + tip
                    add("error", f"{p.name}: only {avail_q} standalone question(s) within {range_lbl} marks available, not {n}.",
                        "This test cannot be built until there are enough questions in the selected range." + tip)
                else:
                    add("warning", f"{p.name}: only {avail_q} verified questions available, not {n}.",
                        tip.strip() + " As it is, the test will use all of them.")
        else:
            total = sum(max(ms) for ms in marks_by_parent.values())
            smallest = min(diff_map[q["uid"]].total_marks for q in kept_pool)
            if smallest > n:
                add("error", f"{p.name}: no question is short enough for {n} marks.",
                    f"The shortest verified {p.name} question on these units is worth {smallest} marks. "
                    f"Set at least {smallest} marks, or count questions instead.")
            elif total < n:
                tip = " " + ways_out()
                if bounds_active:
                    tip = f" Widen the marks range ({range_lbl})." + tip
                    add("error", f"{p.name}: only {total} marks of standalone questions within {range_lbl} marks available, not {n}.",
                        "This test cannot be built until the requested marks can be filled inside the marks range." + tip)
                else:
                    add("warning", f"{p.name}: only {total} marks of verified questions available, not {n}.",
                        tip.strip() + " As it is, the test will use all of them.")
            else:
                best = _achievable_marks_grouped(kept_pool, diff_map, n)
                if best < n:
                    if bounds_active:
                        add("error", f"{p.name}: cannot make exactly {n} marks from standalone questions within {range_lbl} marks.",
                            f"The closest exact total is {best} marks. Change the length, widen the marks range, "
                            f"or add years/sessions so every mark can be filled exactly.")
                    else:
                        add("warning", f"{p.name}: cannot make exactly {n} marks from the available questions.",
                            f"The closest exact total is {best} marks. Add a question count, change the length, "
                            f"or add years/sessions so all marks can be filled exactly.")
        if not p.mcq and min_part_marks >= 3:
            qual = [q for q in kept_pool if diff_map[q["uid"]].max_part_mark >= min_part_marks]
            qual_m = sum(diff_map[q["uid"]].total_marks for q in qual)
            if not qual:
                add("warning", f"{p.name}: no questions have a {min_part_marks}+ mark sub-part.",
                    "Relaxing the minimum sub-part mark filter automatically so the test can still be built.")
            elif mode == "marks" and qual_m < n:
                add("info", f"{p.name}: {len(qual)} questions ({qual_m} marks) have {min_part_marks}+ mark sub-parts.",
                    "These are prioritised first; remaining marks are topped up with the hardest available questions.")
        if len(chosen) > 1 and mode == "questions" and n < len(have):
            add("warning", f"{p.name}: {n} question(s) can't cover {len(have)} units.",
                "Some units will have no question in this test.")

    # A unit one paper has nothing on is only worth a warning when no other paper of this test has it either.
    for reason, us, explain in empties:
        for level, some in (("warning", [u for u in us if u["name"] not in covers]),
                            ("info", [u for u in us if u["name"] in covers])):
            if not some:
                continue
            title, detail = explain(reason, some)
            if level == "warning":
                rest = "The test is made from the other units."
            else:
                other = join(sorted({name for u in some for name in covers[u["name"]]}))
                rest = f"{other} can still cover {'it' if len(some) == 1 else 'them'} in this test."
            add(level, title, detail.replace("{rest}", rest))
    return plan


def unit_list(us) -> str:
    return join(f"Unit {u['no']} ({u['name']})" for u in us)


MIN_TRIM_MARKS = 3          # a shorter leftover ("name part A [1]") is not worth a place in a test


def _on_topic_cuts(q: dict, sc: ScopeAnalysis, analyzer, allowed: set, allowed_units: set, min_conf: float,
                   narrowed: bool, minq: int = 0, maxq: int = 0) -> list[tuple[dict, ScopeAnalysis]]:
    """The opening parts (a), (b) ... of a mixed question that stay inside the picked units.

    Only the parts before the first off-topic one, so nothing they rely on is missing (the rule of core/cut.py).
    Each cut is verified again on its own, always as in Strict. Without a marks range: the longest one only."""
    if not sc.primary_ok or sc.merged_multi_q:
        return []
    lead = 0
    for i, (label, _, _, _, ok) in enumerate(sc.part_breakdown):
        if not ok or label != chr(ord("a") + i):
            break
        lead += 1
    if not lead:
        return []
    try:
        cuts = C.part_bundles(q, minq or MIN_TRIM_MARKS, maxq)
    except (OSError, RuntimeError, ValueError):        # the PDF is not on this computer, or cannot be read
        return []
    out = []
    for cq in sorted(cuts, key=lambda c: -c["_cut_total"]):
        if len(cq["_cut_parts"]) > lead:
            continue
        # The tags of the whole question also describe the parts that were cut off.
        own = {**cq, "topic_manual": 0, "also_manual": 0, "also_topics": []}
        csc = analyzer.analyze_scope(own, allowed_topics=allowed, allowed_units=allowed_units,
                                     strictness="strict", min_conf=min_conf, narrowed_topics=narrowed)
        if not csc.in_scope:
            continue
        cq.update(topic=csc.verified_topic, unit=csc.verified_unit, purity=csc.purity)
        out.append((cq, csc))
        if not (minq or maxq):
            break
    return out


def _upper(ps) -> str:
    """The upper tier name of these papers' subject ('extended' / 'higher')."""
    for p in papers():
        if p.tier and p.tier not in LOWER_TIER:
            return p.tier
    return ""


def _unit_kind(u: dict) -> str:
    """'It is A Level content (Papers 4 and 5 only).' for units limited to some paper types."""
    cats = u.get("categories")
    if not cats:
        return ""
    ps = [p for p in papers() if p.category in cats]
    if set(cats) <= {"a2", "pae"}:
        return f"It is A Level content, examined on {paper_names(ps)} only."
    a2_ps = [p for p in papers() if p.category == "a2"]
    if a2_ps and "a2" not in cats:
        return f"It is AS Level content; {paper_names(a2_ps)} only examines the A Level units."
    if SUBJECT == "psych_a":
        if set(cats) <= {"p3", "p4"}:
            return f"It is A Level content, examined on {paper_names(ps)} only."
        if set(cats) <= {"p1", "p2"}:
            return f"It is AS Level content, examined on {paper_names(ps)} only."
    if SUBJECT == "chem_edexcel":
        lvl = "IAS" if set(cats) <= {"u1", "u2", "u3"} else ("IA2" if set(cats) <= {"u4", "u5", "u6"} else "IAL")
        return f"It is {lvl} modular content, examined on {paper_names(ps)} only."
    if SUBJECT == "chem_edexcel_igcse" and set(cats) == {"p2"}:
        return f"It is Chemistry-only ('C') content, examined on {paper_names(ps)} only."
    if SUBJECT == "chem_edexcel_igcse_modular":
        lvl = ("Unit 1 (4WCH1)" if set(cats) <= {"u1"}
               else "Unit 2 (4WCH2)" if set(cats) <= {"u2"} else "modular")
        return f"It is {lvl} content, examined on {paper_names(ps)} only."
    if SUBJECT == "chem_edexcel_linear":
        lvl = "A Level (9CH0)" if not (set(cats) & {"as1", "as2"}) else "AS / A Level"
        return f"It is {lvl} linear content, examined on {paper_names(ps)} only."
    return f"It is examined on {paper_names(ps)} only."


def _marks(q: dict, pool) -> int:
    """Marks of a question; a typical value of the pool when the paper does not print them."""
    m = marks_of(q)
    if m is not None:
        return m
    known = [x for x in (marks_of(r) for r in pool) if x]
    return int(statistics.median(known)) if known else 8


def _achievable_marks(marks, target: int) -> int:
    """Highest subset total <= target from the given integer marks (0-1 knapsack bitset)."""
    if target <= 0:
        return 0
    mask = (1 << (target + 1)) - 1
    bits = 1
    for m in marks:
        if 0 < m <= target:
            bits = (bits | (bits << m)) & mask
    return bits.bit_length() - 1


def _marks_by_parent(pool: list[dict], diff_map: dict) -> dict[str, list[int]]:
    """parent question uid -> marks of each usable candidate unit (at most one per parent may be picked)."""
    out: dict[str, list[int]] = {}
    for q in pool:
        prof = diff_map.get(q["uid"])
        mk = prof.total_marks if prof else int(q.get("_cut_total") or _marks(q, pool))
        key = q.get("parent_uid") or q["uid"]
        out.setdefault(key, []).append(int(mk))
    return out


def _achievable_marks_grouped(pool: list[dict], diff_map: dict, target: int) -> int:
    """Highest subset total <= target when each original question / parent contributes at most one unit."""
    if target <= 0:
        return 0
    mask = (1 << (target + 1)) - 1
    bits = 1
    for marks in _marks_by_parent(pool, diff_map).values():
        new_bits = bits
        for m in set(marks):
            if 0 < m <= target:
                new_bits |= (bits << m)
        bits = new_bits & mask
    return bits.bit_length() - 1


# ---------------------------------------------------------------- picking the questions
BALANCE_WEIGHT = 6.0        # marks mode: cost of a unit getting double (or none) of its fair share of the marks


def _fair_shares(supply, target: int) -> list[float]:
    """Equal shares of `target`, except that nobody is asked for more than they have."""
    share = [0.0] * len(supply)
    open_ = [i for i, s in enumerate(supply) if s > 0]
    left = float(target)
    while open_:
        each = left / len(open_)
        small = [i for i in open_ if supply[i] <= each]
        if not small:
            for i in open_:
                share[i] = each
            break
        for i in small:
            share[i] = float(supply[i])
            left -= supply[i]
        open_ = [i for i in open_ if i not in small]
    return share


def _text_sig(q: dict) -> str:
    """Normalized prefix signature to prevent duplicate/near-identical variants in the same test."""
    if q.get("_cut_total") is not None:
        body = q.get("part_text") or q.get("text") or ""
        t = re.sub(r"\s+", " ", body.lower()).strip()
        t = re.sub(r"\.{2,}", " ", t)
        return f"{q.get('parent_uid', '')}|{q.get('part_label', '')}|{t[:120]}"
    t = re.sub(r"\s+", " ", (q.get("text") or "").lower()).strip()
    t = re.sub(r"\.{2,}", " ", t)
    return t[:150]


def _spread_answers(chosen: list[dict]) -> None:
    """Never the same letter three times in a row on a multiple-choice answer key (or as rarely as the letters allow):
    a question that would make three swaps places with the nearest later one that does not."""
    letter = [(q.get("ms_answer") or "").strip() for q in chosen]

    def run(i):
        return i >= 2 and bool(letter[i]) and letter[i] == letter[i - 1] == letter[i - 2]

    for _ in range(3):
        for i in range(len(chosen)):
            if not run(i):
                continue
            for j in [*range(i + 1, len(chosen)), *range(i - 3, -1, -1)]:
                if letter[j] == letter[i]:
                    continue
                before = sum(map(run, range(len(chosen))))
                letter[i], letter[j] = letter[j], letter[i]
                if sum(map(run, range(len(chosen)))) < before:
                    chosen[i], chosen[j] = chosen[j], chosen[i]
                    break
                letter[i], letter[j] = letter[j], letter[i]
        if not any(map(run, range(len(chosen)))):
            return


def pick(plan: Plan, lengths: dict, seed: int = 1, order: str = "random", avoid=(), mix=False,
         difficulty: str | None = None, min_part_marks: int = 0,
         min_question_marks: int = 0, max_question_marks: int = 0) -> dict[str, list[dict]]:
    """paper key -> the chosen questions, enriched with marks, unit, purity, difficulty, and threshold metadata.

    Balances coverage across selected units while optimizing:
      - Difficulty preset fit ('any', 'easy', 'medium', 'hard', 'very_hard')
      - Cambridge/Edexcel low-threshold & >=3/4-mark subpart priority on Hard/Very Hard
      - Chapter purity (pure questions beat borderline ones)
      - Exact / near-exact mark-budget packing without stranding awkward mark remainders
      - Controlled shuffle variety via `seed`

    Multiple choice is picked last, so that it neither prints an answer of the structured questions nor asks the
    same thing twice (core/overlap.py). Only when nothing else is left does such a question get in.
    """
    diff_level = difficulty if difficulty is not None else plan.difficulty_level
    rng = random.Random(seed)
    all_u = units()
    unit_order = {u["name"]: u["no"] for u in all_u}
    topic_order = {t["name"]: i for i, t in enumerate(t for u in all_u for t in u["topics"])}
    avoid = set(avoid)
    out = {}

    for p in sorted(plan.papers, key=lambda x: x.mcq):
        pool = plan.pool.get(p.key) or []
        if not pool:
            continue
        diff_map = plan.difficulty.get(p.key) or D.score_pool(pool, SUBJECT, p.category)
        scope_map = plan.scope.get(p.key) or {}
        mode, n = lengths.get(p.key, ("questions" if p.mcq else "marks", p.marks))
        req_bands = D.band_set(diff_level)

        all_years = [int(q.get("year") or 2020) for q in pool]
        y_lo, y_hi = min(all_years), max(all_years)
        y_span = max(y_hi - y_lo, 1)

        enriched: list[dict] = []
        for q in pool:
            qc = dict(q)
            dp = diff_map.get(q["uid"])
            sc = scope_map.get(q["uid"])
            mk = dp.total_marks if dp else _marks(q, pool)
            qc["marks"] = mk
            qc["unit"] = sc.verified_unit if sc else (q.get("unit") or plan.unit_of.get(q["topic"], ""))
            qc["topic"] = sc.verified_topic if sc else q["topic"]
            qc["purity"] = sc.purity if sc else 1.0
            qc["difficulty"] = dp.score if dp else 0.5
            qc["difficulty_band"] = dp.band if dp else "Medium"
            qc["threshold_label"] = dp.threshold_label if dp else "—"
            qc["threshold_hardness"] = dp.threshold_hardness if dp else None
            qc["max_part_mark"] = dp.max_part_mark if dp else mk
            qc["heavy_3plus"] = dp.heavy_3plus if dp else 0
            qc["heavy_4plus"] = dp.heavy_4plus if dp else 0
            qc["difficulty_tags"] = list(dp.tags) if dp else []
            enriched.append(qc)

        # Strict difficulty filter: never mix an easier/harder band into the requested level.
        if req_bands is not None:
            enriched = [qc for qc in enriched if qc["difficulty_band"] in req_bands]
        lo_q = max(0, int(min_question_marks or 0))
        hi_q = max(0, int(max_question_marks or 0))
        if lo_q or hi_q:
            enriched = [qc for qc in enriched
                        if (lo_q <= 0 or qc["marks"] >= lo_q) and (hi_q <= 0 or qc["marks"] <= hi_q)]
        if not enriched:
            out[p.key] = []
            continue

        min_mark_global = min(qc["marks"] for qc in enriched)
        d_lo = min(qc["difficulty"] for qc in enriched)
        d_hi = max(qc["difficulty"] for qc in enriched)

        # Group by verified unit (or by topic when all picked topics belong to one broad unit)
        distinct_units = {qc["unit"] for qc in enriched}
        distinct_topics = {qc["topic"] for qc in enriched}
        group_by_topic = len(distinct_units) == 1 and len(distinct_topics) > 1
        groups: dict[str, list[dict]] = {}
        for qc in enriched:
            groups.setdefault(qc["topic"] if group_by_topic else qc["unit"], []).append(qc)
        for g in groups.values():
            g.sort(key=lambda q: q["uid"])
        if group_by_topic:
            names = sorted(groups, key=lambda t: topic_order.get(t, 999))
        else:
            names = sorted(groups, key=lambda u: unit_order.get(u, 99))

        avg_m = statistics.mean(q["marks"] for g in groups.values() for q in g) or 1
        est_slots = n if mode == "questions" else max(1, round(n / avg_m))

        # Temperature controls shuffle diversity vs strict rank adherence
        temp = {"very_hard": 0.13, "hard": 0.20, "easy": 0.20, "medium": 0.26, "any": 0.60}.get(diff_level, 0.25)

        def _candidate_weight(q: dict, slot_frac: float, rem_marks: int | None) -> float:
            if order == "hardest":
                fit = max(0.01, (q["difficulty"] - d_lo + 0.05) / (d_hi - d_lo + 0.05))
            elif req_bands is not None:
                fit = D.target_fit(q["difficulty"], diff_level, slot_frac, lo=d_lo, hi=d_hi)
            else:
                fit = D.target_fit(q["difficulty"], diff_level, slot_frac)
            purity_w = 0.65 + 0.35 * q["purity"]

            # Sub-part & question mark depth preferences
            mk_w = 1.0
            if not p.mcq:
                if min_part_marks > 0:
                    mk_w *= 1.0 if q["max_part_mark"] >= min_part_marks else 0.06
                elif diff_level in ("hard", "very_hard"):
                    if q["max_part_mark"] >= 4:
                        mk_w *= 1.30
                    elif q["max_part_mark"] >= 3:
                        mk_w *= 1.12
                    elif q["max_part_mark"] <= 1:
                        mk_w *= 0.45
                elif diff_level == "easy":
                    if q["max_part_mark"] <= 2:
                        mk_w *= 1.20
                    elif q["max_part_mark"] >= 5:
                        mk_w *= 0.55

            # Avoid already-used questions (and original parents of cut parts) unless nothing else remains
            used_before = (q["uid"] in avoid
                           or (q.get("parent_uid") and q["parent_uid"] in avoid))
            avoid_w = 0.015 if used_before else 1.0

            # Recency preference when order == 'newest'
            rec_w = 1.0
            if order == "newest":
                rec_w = 0.35 + 0.65 * ((int(q.get("year") or y_lo) - y_lo) / y_span)

            # Packing lookahead (questions mode); marks mode uses exact subset-sum packing below.
            pack_w = 1.0
            if rem_marks is not None and rem_marks <= 24:
                after = rem_marks - q["marks"]
                if after == 0:
                    pack_w = 1.45
                elif 0 < after < min_mark_global:
                    pack_w = 0.45

            return max(1e-6, fit * purity_w * mk_w * avoid_w * rec_w * pack_w)

        chosen: list[dict] = []

        if mode == "questions":
            left = None
            seen_text: set[str] = set()
            used_in_paper: set[str] = set()
            used_parents: set[str] = set()

            answers = O.Answers([q for qs in out.values() for q in qs]) if p.mcq and out else None
            repeats = O.Repeats([q for g in groups.values() for q in g]) if p.mcq else None
            clash: dict[str, bool] = {}                   # uid -> it gives an answer away (does not change)
            strict_clash = True

            def _parent(q: dict) -> str:
                return q.get("parent_uid") or q["uid"]

            def _clashes(q: dict) -> bool:
                if answers and q["uid"] not in clash:
                    clash[q["uid"]] = answers.leaked_by(q)
                return clash.get(q["uid"], False) or bool(repeats and repeats.repeated(q, chosen))

            def _pick_from_group(g: list[dict], slot_frac: float) -> dict | None:
                eligible = [
                    (idx, q) for idx, q in enumerate(g)
                    if q["uid"] not in used_in_paper
                    and _parent(q) not in used_parents
                    and (_text_sig(q) not in seen_text or not _text_sig(q))
                    and not (strict_clash and _clashes(q))
                ]
                if not eligible:
                    return None
                scored = [(idx, q, _candidate_weight(q, slot_frac, None)) for idx, q in eligible]
                if order == "hardest":
                    scored.sort(key=lambda x: (-x[1]["difficulty"], -x[2]))
                    pick_idx = scored[0][0]
                elif order == "newest" and diff_level == "any":
                    scored.sort(key=lambda x: (x[1]["uid"] in avoid or bool(x[1].get("parent_uid") in avoid),
                                               -int(x[1]["year"]), x[1]["session"], x[1]["qnum"]))
                    pick_idx = scored[0][0]
                else:
                    if diff_level == "any" and order == "random":
                        scored.sort(key=lambda x: -x[2])
                        best_w = scored[0][2]
                        top_band = [x for x in scored if x[2] >= 0.45 * best_w]
                        pick_idx = rng.choice(top_band)[0]
                    else:
                        mx_log = max(math.log(w) for _, _, w in scored)
                        weights = [math.exp((math.log(w) - mx_log) / temp) for _, _, w in scored]
                        tot_w = sum(weights)
                        r = rng.random() * tot_w
                        acc = 0.0
                        pick_idx = scored[0][0]
                        for (idx, _, _), w in zip(scored, weights):
                            acc += w
                            if acc >= r:
                                pick_idx = idx
                                break
                return g.pop(pick_idx)

            unit_cycle = list(names)
            if order in ("random", "easy_to_hard") and len(unit_cycle) > 1:
                shift = seed % len(unit_cycle)
                unit_cycle = unit_cycle[shift:] + unit_cycle[:shift]

            while len(chosen) < n:
                added = False
                for u in unit_cycle:
                    if len(chosen) >= n:
                        break
                    g = groups[u]
                    if not g:
                        continue
                    slot_frac = min(1.0, len(chosen) / max(est_slots - 1, 1))
                    q = _pick_from_group(g, slot_frac)
                    if q is None:
                        continue
                    sig = _text_sig(q)
                    if sig:
                        seen_text.add(sig)
                    used_in_paper.add(q["uid"])
                    used_parents.add(_parent(q))
                    chosen.append(q)
                    added = True
                if not added:
                    if not strict_clash:
                        break
                    strict_clash = False                 # a repeated idea beats a missing question
        else:
            # Marks mode: exact 0/1 subset-sum packing so a 60-mark request really totals 60,
            # never 59 from an unlucky greedy remainder. Groups are balanced with a coverage bonus.
            target = max(0, int(n))
            base_items: list[tuple[dict, float]] = []
            for g in groups.values():
                for qc in g:
                    w = _candidate_weight(qc, 0.5, None) * rng.uniform(0.88, 1.12)
                    base_items.append((qc, math.log(max(w, 1e-9))))

            # Remove near-duplicate variants (same normalized prefix) before packing.
            best_by_sig: dict[str, tuple[dict, float]] = {}
            unique_items: list[tuple[dict, float]] = []
            for qc, val in base_items:
                sig = _text_sig(qc)
                if not sig:
                    unique_items.append((qc, val))
                elif sig not in best_by_sig or val > best_by_sig[sig][1]:
                    best_by_sig[sig] = (qc, val)
            unique_items.extend(best_by_sig.values())

            # Each parent question is one "block" of alternatives: at most one cut span from a
            # parent may enter the test (never two parts of the same original question).
            group_blocks: list[list[list[tuple[dict, float]]]] = []
            for gname in names:
                gset = {id(qc) for qc in groups[gname]}
                items = [(qc, val) for qc, val in unique_items if id(qc) in gset and 0 < qc["marks"] <= target]
                blocks_map: dict[str, list[tuple[dict, float]]] = {}
                for qc, val in items:
                    pk = qc.get("parent_uid") or qc["uid"]
                    blocks_map.setdefault(pk, []).append((qc, val))
                group_blocks.append(list(blocks_map.values()))

            NEG = -1e18

            def _local_dp(blocks: list[list[tuple[dict, float]]], cap: int):
                m = len(blocks)
                dp = [[NEG] * (cap + 1) for _ in range(m + 1)]
                dp[0][0] = 0.0
                for i, alts in enumerate(blocks, 1):
                    prev, cur = dp[i - 1], dp[i]
                    cur[:] = prev[:]                  # skip this parent question
                    for qc, val in alts:
                        mk = qc["marks"]
                        if not (0 < mk <= cap):
                            continue
                        for s in range(mk, cap + 1):
                            if prev[s - mk] > NEG / 2:
                                nv = prev[s - mk] + val
                                if nv > cur[s]:
                                    cur[s] = nv
                return dp

            def _local_reconstruct(blocks: list[list[tuple[dict, float]]], dp, target_s: int) -> list[dict]:
                res: list[dict] = []
                s = target_s
                for i in range(len(blocks), 0, -1):
                    if s < 0:
                        break
                    if abs(dp[i][s] - dp[i - 1][s]) < 1e-12:
                        continue
                    for qc, val in blocks[i - 1]:
                        mk = qc["marks"]
                        if (mk <= s and dp[i - 1][s - mk] > NEG / 2
                                and abs(dp[i - 1][s - mk] + val - dp[i][s]) < 1e-8):
                            res.append(qc)
                            s -= mk
                            break
                return res

            if target <= 0 or not unique_items:
                chosen = []
            else:
                # Each unit's fair part of the marks (a unit without that many gives what it has, the others share
                # the rest). Straying from it costs score, so no unit swallows the test just to reach the total.
                supply = [sum(max(qc["marks"] for qc, _ in alts) for alts in blocks) for blocks in group_blocks]
                quota = _fair_shares(supply, target)

                def _uneven(gi: int, marks: int) -> float:
                    return BALANCE_WEIGHT * ((marks - quota[gi]) / quota[gi]) ** 2 if quota[gi] else 0.0

                global_dp = [NEG] * (target + 1)
                global_dp[0] = 0.0
                back: list[list[tuple[int, int]]] = []
                local_dps = []
                for gi, blocks in enumerate(group_blocks):
                    ldp = _local_dp(blocks, target)
                    local_dps.append(ldp)
                    local_row = ldp[-1] if ldp else [NEG] * (target + 1)
                    local_opts = [(s, v) for s, v in enumerate(local_row) if v > NEG / 2 and s > 0]
                    new_dp = [NEG] * (target + 1)
                    new_back: list[tuple[int, int]] = [(-1, 0)] * (target + 1)

                    def pick_best(dest: int, val: float, prev_s: int, gsum: int):
                        if val > new_dp[dest]:
                            new_dp[dest] = val
                            new_back[dest] = (prev_s, gsum)

                    for ps, pv in enumerate(global_dp):
                        if pv <= NEG / 2:
                            continue
                        pick_best(ps, pv - _uneven(gi, 0), ps, 0)              # skip this group
                        room = target - ps
                        for ls, lv in local_opts:
                            if ls > room:
                                break
                            pick_best(ps + ls, pv + lv + 0.90 - _uneven(gi, ls), ps, ls)   # + coverage bonus
                    global_dp = new_dp
                    back.append(new_back)

                if global_dp[target] > NEG / 2:
                    best_sum = target
                else:
                    best_sum = max(s for s in range(target + 1) if global_dp[s] > NEG / 2)

                group_sums = [0] * len(group_blocks)
                s = best_sum
                for gi in range(len(group_blocks) - 1, -1, -1):
                    prev_s, gsum = back[gi][s]
                    group_sums[gi] = gsum
                    s = prev_s
                for gi, gsum in enumerate(group_sums):
                    if gsum > 0:
                        chosen.extend(_local_reconstruct(group_blocks[gi], local_dps[gi], gsum))

        # Final arrangement of picked questions
        if order == "easy_to_hard":
            chosen.sort(key=lambda q: (q["difficulty"], q["marks"], q["year"], q["qnum"]))
        elif order == "hardest":
            chosen.sort(key=lambda q: (-q["difficulty"], -q["marks"], -q["year"], q["qnum"]))
        elif mix:
            if diff_level == "medium":
                chosen.sort(key=lambda q: (q["difficulty"] + rng.uniform(-0.08, 0.08)))
            else:
                rng.shuffle(chosen)
        else:
            chosen.sort(key=lambda q: (unit_order.get(q["unit"], 99), topic_order.get(q["topic"], 999),
                                       q["year"], q["session"], q["qnum"]))
        if order not in ("easy_to_hard", "hardest") and mix and is_mcq(p.category):
            _spread_answers(chosen)
        out[p.key] = chosen
    return {p.key: out[p.key] for p in plan.papers if p.key in out}


def suggested_minutes(chosen, lengths, plan: Plan | None = None) -> int:
    """Suggested time allowed for the picked paper lengths (marks or question counts)."""
    chosen = list(chosen)
    if not chosen:
        return 60
    usual = sum(p.minutes for p in chosen)
    full = sum(p.marks for p in chosen)
    asked = 0.0
    for p in chosen:
        mode, n = (lengths or {}).get(p.key, ("questions" if p.mcq else "marks", p.marks))
        if p.mcq or mode == "marks":
            asked += min(float(n), float(p.marks))
        else:
            dp = (plan.difficulty or {}).get(p.key) if plan else None
            pool = (plan.pool.get(p.key) or []) if plan else []
            marks = [dp[q["uid"]].total_marks for q in pool if dp and q.get("uid") in dp]
            per_q = statistics.median(marks) if marks else (p.marks / 10.0)
            asked += min(float(p.marks), float(n) * per_q)
    if not full or not asked:
        return usual or 60
    return max(10, round(usual * min(asked, full) / full / 5) * 5)


def summary(picked: dict[str, list[dict]]) -> dict:
    """Summary stats for picked test: questions, marks, per_paper, avg_difficulty, avg_purity, heavy_3plus, heavy_4plus."""
    per = {k: (len(v), sum(q["marks"] for q in v)) for k, v in picked.items()}
    all_qs = [q for qs in picked.values() for q in qs]
    avg_diff = round(statistics.mean(q.get("difficulty", 0.5) for q in all_qs), 3) if all_qs else 0.0
    avg_pur = round(statistics.mean(q.get("purity", 1.0) for q in all_qs), 3) if all_qs else 1.0
    th_vals = [q["threshold_hardness"] for q in all_qs if q.get("threshold_hardness") is not None]
    avg_th = round(statistics.mean(th_vals), 3) if th_vals else None
    heavy3 = sum(q.get("heavy_3plus", 0) for q in all_qs)
    heavy4 = sum(q.get("heavy_4plus", 0) for q in all_qs)
    # Strict level tests pick one band -> report that band (even if its average score sits near a
    # cutoff). Mixed 'Any' tests report the band of the average score.
    bands = [q.get("difficulty_band") for q in all_qs if q.get("difficulty_band")]
    if bands and len(set(bands)) == 1:
        avg_band = bands[0]
    elif all_qs:
        avg_band = D.difficulty_band(avg_diff)
    else:
        avg_band = "—"
    return {
        "questions": sum(a for a, _ in per.values()),
        "marks": sum(b for _, b in per.values()),
        "per_paper": per,
        "avg_difficulty": avg_diff,
        "avg_difficulty_band": avg_band,
        "avg_purity": avg_pur,
        "avg_threshold_hardness": avg_th,
        "heavy_3plus": heavy3,
        "heavy_4plus": heavy4,
    }
