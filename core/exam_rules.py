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
from dataclasses import dataclass, field

from . import db
from . import difficulty as D
from . import thresholds as T
from .classify import load_topics, topic_years
from .config import CATEGORIES, SUBJECT, is_mcq
from .subject_algo import ScopeAnalysis, get_analyzer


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
        Paper("U1", "Unit 1 · Structure, Bonding & Intro Organic (WCH11, IAS)", "u1", marks=80, minutes=90),
        Paper("U2", "Unit 2 · Energetics, Groups 1/2/7 & Organic (WCH12, IAS)", "u2", marks=80, minutes=90),
        Paper("U3", "Unit 3 · Practical Skills in Chemistry I (WCH13, IAS)", "u3", marks=50, minutes=80),
        Paper("U4", "Unit 4 · Rates, Equilibria & Further Organic (WCH14, IA2)", "u4", marks=90, minutes=105),
        Paper("U5", "Unit 5 · Transition Metals & Organic Nitrogen (WCH15, IA2)", "u5", marks=90, minutes=105),
        Paper("U6", "Unit 6 · Practical Skills in Chemistry II (WCH16, IA2)", "u6", marks=50, minutes=80),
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
    if removed.get("all") and not q.get("removed_keep"):
        return False                        # only content that is no longer in the syllabus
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


def library(ps, years, sessions, require_ms=True) -> dict[str, list[dict]]:
    """paper key -> the usable questions of that paper (any topic), years and sessions."""
    cats = sorted({p.category for p in ps})
    if not cats:
        return {}
    own_years = {t: y for t, y in topic_years().items() if y}
    with db.conn() as c:
        rows = [dict(r) for r in c.execute(
            f"SELECT * FROM questions WHERE category IN ({','.join('?' * len(cats))})", cats)]
    for r in rows:                          # same shapes as db.all_questions (the PDF code expects them)
        r["segs"] = json.loads(r.get("segs") or "[]")
        r["ms_segs"] = json.loads(r.get("ms_segs") or "[]")
        r["also_topics"] = json.loads(r.get("also_topics") or "[]")
        r["removed"] = json.loads(r.get("removed") or "{}")
    out = {}
    for p in ps:
        out[p.key] = [q for q in rows if q["category"] == p.category
                      and (not p.component or str(q["component"] or "").upper().startswith(p.component))
                      and _usable(q, tuple(years), sessions, own_years, require_ms)]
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
             min_part_marks: int = 0, min_question_marks: int = 0, tmap: dict | None = None) -> Plan:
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
    lib = lib if lib is not None else library(ps, years, sessions, require_ms)
    examples = _manual_examples_from_db() if lib else []
    analyzer = get_analyzer(raw_data, examples=examples)
    if tmap is None:
        tmap = T.load_hardness_map() if use_thresholds else {}
    chosen_unit_names = {u["name"] for u in chosen}

    for p in ps:
        allowed = set(plan.topics[p.key])
        allowed_units = {plan.unit_of[t] for t in allowed if t in plan.unit_of} & chosen_unit_names
        raw_paper_qs = lib.get(p.key, [])

        # Decode every source paper jointly so monotonic MCQ Viterbi / 9990 P3-P4 block partitioning works!
        by_file: dict[str, list[dict]] = defaultdict(list)
        for q in raw_paper_qs:
            by_file[q.get("file") or q["uid"]].append(q)
        decoded_map: dict[str, dict] = {}
        for _, fqs in by_file.items():
            decoded_map.update(analyzer.decode_paper(fqs, category=p.category))

        kept_pool: list[dict] = []
        scope_map: dict[str, ScopeAnalysis] = {}
        rejected_list: list[tuple[dict, ScopeAnalysis]] = []
        rescued = 0
        blocked_misclassified = 0
        blocked_cross_unit = 0

        for q in raw_paper_qs:
            dec = decoded_map.get(q["uid"])
            db_in = q.get("topic") in allowed
            dec_in = bool(dec and dec["topic"] in allowed)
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
                    rejected_list.append((q, sc))
                    if sc.verified_unit not in allowed_units:
                        blocked_misclassified += 1
                    elif sc.foreign_units or sc.foreign_topics:
                        blocked_cross_unit += 1

        # Score difficulty across the verified pool (using official thresholds + structural/cognitive depth)
        diff_map = D.score_pool(
            kept_pool, subject=SUBJECT, category=p.category,
            tmap=tmap, use_thresholds=use_thresholds, threshold_boost=threshold_boost,
        )
        cov = T.coverage_stats(kept_pool or raw_paper_qs, tmap)

        plan.pool[p.key] = kept_pool
        plan.scope[p.key] = scope_map
        plan.difficulty[p.key] = diff_map
        plan.rejected[p.key] = rejected_list
        plan.threshold_stats[p.key] = cov

        if not allowed or p.key in too_early:
            continue

        # Report how our per-subject precision filter protected the test
        if blocked_misclassified or blocked_cross_unit or rescued:
            bits = []
            if blocked_misclassified:
                bits.append(f"{blocked_misclassified} misclassified out-of-chapter")
            if blocked_cross_unit:
                bits.append(f"{blocked_cross_unit} cross-unit multi-chapter")
            msg_parts = []
            if bits:
                msg_parts.append("Blocked " + " and ".join(bits) + f" question(s) in {STRICTNESS_LABELS[strictness].split(' (')[0]} mode.")
            if rescued:
                msg_parts.append(f"Rescued {rescued} question(s) verified inside your units.")
            add("info", f"{p.name} chapter filter: {len(kept_pool)} verified questions.", " ".join(msg_parts))

        # Threshold availability note when difficulty tuning is active
        if difficulty != "any" and use_thresholds and cov["total_papers"] > 0 and cov["matched_papers"] == 0:
            add("warning", f"{p.name}: no Cambridge/Edexcel grade thresholds downloaded yet.",
                "Click 'Download grade thresholds' to factor low/high exam thresholds into difficulty selection. "
                "Right now difficulty uses question marks, command words, and complexity only.")

        if not kept_pool:
            if rejected_list and strictness == "strict":
                add("error", f"No pure {p.name} questions on these units in Strict mode ({len(rejected_list)} cross-unit/ambiguous excluded).",
                    "In structured papers, many full questions span two units. Try switching Chapter precision to "
                    "'Balanced (allow minor earlier prerequisites)' or 'Broad', or download more years.")
            else:
                add("error", f"No {p.name} questions on these units in your library ({y0}–{y1}).",
                    f"Download and prepare {p.label} papers on step 1 (Get papers), or change the years / sessions. "
                    f"Questions with no mark scheme and repeated questions are not used.")
            continue

        have = {q["unit"] for q in kept_pool}
        empty = [u for u in chosen if any(t in allowed for t in (x["name"] for x in u["topics"]))
                 and u["name"] not in have]
        for u in empty:
            add("warning", f"No verified {p.name} questions on Unit {u['no']} ({u['name']}) in your library.",
                "The test is made from the other units. Try 'Balanced' precision or download more papers.")

        mode, n = (lengths or {}).get(p.key, ("questions" if p.mcq else "marks", p.marks))
        if n <= 0:
            add("error", f"Set how long {p.name} is.", "Give a number of marks or questions above 0.")
            continue
        if mode == "questions":
            if n > len(kept_pool):
                tip = (" Switch Chapter precision to 'Balanced' to include questions with minor prerequisites."
                       if strictness == "strict" and blocked_cross_unit else
                       " Add years, sessions or units, or download more papers.")
                add("warning", f"{p.name}: only {len(kept_pool)} verified questions available, not {n}.",
                    "The test will use all of them." + tip)
        else:
            total = sum(diff_map[q["uid"]].total_marks for q in kept_pool)
            smallest = min(diff_map[q["uid"]].total_marks for q in kept_pool)
            if smallest > n:
                add("error", f"{p.name}: no question is short enough for {n} marks.",
                    f"The shortest verified {p.name} question on these units is worth {smallest} marks. "
                    f"Set at least {smallest} marks, or count questions instead.")
            elif total < n:
                tip = (f" ({blocked_cross_unit} cross-unit questions were excluded in Strict mode — try 'Balanced' for more marks.)"
                       if strictness == "strict" and blocked_cross_unit else
                       " Add years, sessions or units, or download more papers.")
                add("warning", f"{p.name}: only {total} marks of verified questions available, not {n}.",
                    "The test will use all of them." + tip)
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
    return plan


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


# ---------------------------------------------------------------- picking the questions
def _text_sig(q: dict) -> str:
    """Normalized prefix signature to prevent duplicate/near-identical variants in the same test."""
    t = re.sub(r"\s+", " ", (q.get("text") or "").lower()).strip()
    t = re.sub(r"\.{2,}", " ", t)
    return t[:150]


def pick(plan: Plan, lengths: dict, seed: int = 1, order: str = "random", avoid=(), mix=False,
         difficulty: str | None = None, min_part_marks: int = 0,
         min_question_marks: int = 0) -> dict[str, list[dict]]:
    """paper key -> the chosen questions, enriched with marks, unit, purity, difficulty, and threshold metadata.

    Balances coverage across selected units while optimizing:
      - Difficulty preset fit ('any', 'easy', 'medium', 'hard', 'very_hard')
      - Cambridge/Edexcel low-threshold & >=3/4-mark subpart priority on Hard/Very Hard
      - Chapter purity (pure questions beat borderline ones)
      - Exact / near-exact mark-budget packing without stranding awkward mark remainders
      - Controlled shuffle variety via `seed`
    """
    diff_level = difficulty if difficulty is not None else plan.difficulty_level
    rng = random.Random(seed)
    all_u = units()
    unit_order = {u["name"]: u["no"] for u in all_u}
    topic_order = {t["name"]: i for i, t in enumerate(t for u in all_u for t in u["topics"])}
    avoid = set(avoid)
    out = {}

    for p in plan.papers:
        pool = plan.pool.get(p.key) or []
        if not pool:
            continue
        diff_map = plan.difficulty.get(p.key) or D.score_pool(pool, SUBJECT, p.category)
        scope_map = plan.scope.get(p.key) or {}
        mode, n = lengths.get(p.key, ("questions" if p.mcq else "marks", p.marks))

        # Enrich copies and group by verified unit (or by topic when all picked topics belong to one broad unit)
        groups: dict[str, list[dict]] = {}
        min_mark_global = 999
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
            min_mark_global = min(min_mark_global, mk)
            enriched.append(qc)

        distinct_units = {qc["unit"] for qc in enriched}
        distinct_topics = {qc["topic"] for qc in enriched}
        group_by_topic = len(distinct_units) == 1 and len(distinct_topics) > 1
        for qc in enriched:
            groups.setdefault(qc["topic"] if group_by_topic else qc["unit"], []).append(qc)

        if group_by_topic:
            names = sorted(groups, key=lambda t: topic_order.get(t, 999))
        else:
            names = sorted(groups, key=lambda u: unit_order.get(u, 99))
        # Estimate target slot count so 'medium' can shape an authentic exam-like difficulty spread
        avg_m = statistics.mean(q["marks"] for g in groups.values() for q in g) or 1
        est_slots = n if mode == "questions" else max(1, round(n / avg_m))

        chosen: list[dict] = []
        left = n if mode == "marks" else None
        seen_text: set[str] = set()
        used_in_paper: set[str] = set()

        # Temperature controls shuffle diversity vs strict rank adherence
        temp = {"very_hard": 0.11, "hard": 0.18, "easy": 0.18, "medium": 0.24, "any": 0.60}.get(diff_level, 0.25)

        def _candidate_weight(q: dict, slot_frac: float, rem_marks: int | None) -> float:
            fit = D.target_fit(q["difficulty"], diff_level, slot_frac)
            purity_w = 0.65 + 0.35 * q["purity"]

            # Sub-part & question mark depth preferences
            mk_w = 1.0
            if not p.mcq:
                if min_part_marks > 0:
                    mk_w *= 1.0 if q["max_part_mark"] >= min_part_marks else 0.06
                elif diff_level in ("hard", "very_hard"):
                    # Automatically favor >=3 and >=4-mark sub-parts on Hard / Very Hard!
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
                if min_question_marks > 0:
                    mk_w *= 1.0 if q["marks"] >= min_question_marks else 0.08

            # Avoid already-used questions unless nothing else remains
            avoid_w = 0.015 if q["uid"] in avoid else 1.0

            # Recency preference when order == 'newest'
            rec_w = 1.0
            if order == "newest":
                rec_w = 0.35 + 0.65 * ((int(q.get("year") or y_lo) - y_lo) / y_span)

            # Packing lookahead: reward exact mark hit or leaving enough marks for another question
            pack_w = 1.0
            if rem_marks is not None and rem_marks <= 24:
                after = rem_marks - q["marks"]
                if after == 0:
                    pack_w = 1.45
                elif 0 < after < min_mark_global:
                    pack_w = 0.45

            return max(1e-6, fit * purity_w * mk_w * avoid_w * rec_w * pack_w)

        def _pick_from_group(g: list[dict], slot_frac: float, rem_marks: int | None) -> dict | None:
            eligible = [
                (idx, q) for idx, q in enumerate(g)
                if (rem_marks is None or q["marks"] <= rem_marks)
                and q["uid"] not in used_in_paper
                and (_text_sig(q) not in seen_text or not _text_sig(q))
            ]
            if not eligible:
                return None
            scored = [(idx, q, _candidate_weight(q, slot_frac, rem_marks)) for idx, q in eligible]
            if order == "hardest":
                scored.sort(key=lambda x: (-x[1]["difficulty"], -x[2]))
                pick_idx = scored[0][0]
            elif order == "newest" and diff_level == "any":
                scored.sort(key=lambda x: (x[1]["uid"] in avoid, -int(x[1]["year"]), x[1]["session"], x[1]["qnum"]))
                pick_idx = scored[0][0]
            else:
                # Softmax weighted draw using seed rng (consistent with difficulty band, fresh on Shuffle!)
                if diff_level == "any" and order == "random":
                    # Prioritize unused & high-purity cleanly with random variety
                    scored.sort(key=lambda x: -x[2])
                    # Keep unused tier if any exist
                    best_w = scored[0][2]
                    top_band = [x for x in scored if x[2] >= 0.45 * best_w]
                    pick_idx = rng.choice(top_band)[0]
                else:
                    # Log-space temperature softmax so top-fit questions dominate strongly while allowing shuffle variety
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

        # Round-robin across units (starting from a rotated offset when shuffled so unit 1 isn't always favored on ties)
        unit_cycle = list(names)
        if order in ("random", "easy_to_hard") and len(unit_cycle) > 1:
            shift = seed % len(unit_cycle)
            unit_cycle = unit_cycle[shift:] + unit_cycle[:shift]

        while True:
            added = False
            for u in unit_cycle:
                g = groups[u]
                if not g:
                    continue
                slot_frac = min(1.0, len(chosen) / max(est_slots - 1, 1))
                q = _pick_from_group(g, slot_frac, left)
                if q is None:
                    continue
                sig = _text_sig(q)
                if sig:
                    seen_text.add(sig)
                used_in_paper.add(q["uid"])
                chosen.append(q)
                if left is not None:
                    left -= q["marks"]
                added = True
                if (mode == "questions" and len(chosen) >= n) or (left is not None and left <= 0):
                    break
            if not added or (mode == "questions" and len(chosen) >= n) or (left is not None and left <= 0):
                break

        # Final arrangement of picked questions
        if order == "easy_to_hard":
            chosen.sort(key=lambda q: (q["difficulty"], q["marks"], q["year"], q["qnum"]))
        elif order == "hardest":
            chosen.sort(key=lambda q: (-q["difficulty"], -q["marks"], -q["year"], q["qnum"]))
        elif mix:
            if diff_level == "medium":
                # Natural exam-like progression: easy warm-ups -> medium core -> stretch at end
                chosen.sort(key=lambda q: (q["difficulty"] + rng.uniform(-0.08, 0.08)))
            else:
                rng.shuffle(chosen)
        else:
            chosen.sort(key=lambda q: (unit_order.get(q["unit"], 99), topic_order.get(q["topic"], 999),
                                       q["year"], q["session"], q["qnum"]))
        out[p.key] = chosen
    return out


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
    return {
        "questions": sum(a for a, _ in per.values()),
        "marks": sum(b for _, b in per.values()),
        "per_paper": per,
        "avg_difficulty": avg_diff,
        "avg_difficulty_band": D.difficulty_band(avg_diff) if all_qs else "—",
        "avg_purity": avg_pur,
        "avg_threshold_hardness": avg_th,
        "heavy_3plus": heavy3,
        "heavy_4plus": heavy4,
    }
