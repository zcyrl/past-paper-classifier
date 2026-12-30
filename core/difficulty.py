"""Multi-dimensional, subject- and paper-type-aware question difficulty analyzer.

Combines official Cambridge / Edexcel grade thresholds (core/thresholds.py) with deep structural and
cognitive analysis of each question:
  0. Ratings                : a question somebody read and rated (subjects/<subject>/difficulty_ratings.json) gets the
                              level of its rating. The formula below is only for the others.
  1. Threshold hardness     : low-threshold components -> historically harder papers; high -> easier. Next to nothing in
                              the sciences: a threshold belongs to a paper, not to one of its questions.
  2. Mark depth             : total marks, maximum individual sub-part mark (e.g. >=3 / >=4 / >=6 marks),
                              and share of marks coming from extended sub-parts vs 1-mark recall blanks.
  3. Cognitive demand       : Cambridge/Edexcel command words (AO3 evaluate/deduce/prove/design/suggest vs
                              AO2 explain/calculate/determine vs AO1 state/define/name/tick), weighted by
                              the marks attached to each sub-part.
  4. Paper-specific signals :
       - Cambridge MCQs (0625, 0620, 9701, 9700): multi-statement combinations ('1, 2 and 3'), matrix
         tables, multi-step calculations, negative logic ('NOT' / 'incorrect'), data/graph interpretation.
       - Structured Theory (P3/P4/P2/AS/A2): prompt length (excluding dotted answer lines), sub-part depth,
         data/graph/calculation density, chained reasoning ('hence', 'use your answer'). In the subjects of
         scored_by_demand also, and mostly, what each part asks for, weighted by its marks (theory_demand), so a long
         question full of "state the name" is not hard.
       - Practical / ATP / PAE (P3/P5/P6): investigation planning/design, experimental error/uncertainty,
         statistical tests (t-test, chi-squared, SD, error bars), validity/reliability evaluation.
       - Mathematics (0580, 4MA1): progressive exam paper position (Q1 easiest -> last Q hardest!),
         unstructured high-mark questions, proof/'show that'/'hence'/'exact'/3D/vectors/calculus signals.
       - Psychology (9990 P1-P4): 8-12 mark essays ('Evaluate', 'Discuss', 'To what extent'), full study
         design ('Design a study'), issues/debates/methodological evaluation.

Presets for test generation:
  - 'any'       : no difficulty bias (standard random/newest pick)
  - 'easy'      : short recall/scaffolded questions (target ~0.18)
  - 'medium'    : realistic exam-like bell curve (easy warm-ups + core medium + stretch, target ~0.50)
  - 'hard'      : questions that ask to explain, work out and reason, AO2/AO3 demand (target ~0.82)
  - 'very_hard' : A* / Grade 9 challenge — the hardest extended questions (target ~0.95)
"""
from __future__ import annotations

import json
import math
import re
import statistics
from dataclasses import dataclass, field
from functools import lru_cache

from .config import BASE, SUBJECT, is_mcq
from . import thresholds as T

DIFFICULTY_LEVELS = ("any", "easy", "medium", "hard", "very_hard")
DIFFICULTY_LABELS = {
    "any": "Any (mixed)",
    "easy": "Easy",
    "medium": "Medium (exam-like)",
    "hard": "Hard",
    "very_hard": "Very Hard (A* challenge)",
}
DIFFICULTY_HELP = {
    "any": "No difficulty preference — picks purely by unit balance and order.",
    "easy": "Only picks Easy-band questions (the easiest ~30% of this subject's paper pool): short recall parts and accessible MCQs.",
    "medium": "Only picks Medium-band questions (the middle ~40% of this subject's paper pool): core exam-level questions.",
    "hard": "Only picks Hard-band questions (the harder ~20% of this subject's paper pool): parts to explain, work out or reason through, and demanding MCQs.",
    "very_hard": "Only picks Very Hard questions (the toughest ~10% of this subject's paper pool): the highest-demand questions.",
}

# A chosen difficulty is a strict filter, not a soft hint: every picked question must be in the
# requested band (or provide the exact warning that the library has too few marks at that level).
BAND_ORDER = ("Easy", "Medium", "Hard", "Very Hard")
LEVEL_BANDS = {
    "any": None,
    "easy": {"Easy"},
    "medium": {"Medium"},
    "hard": {"Hard"},
    "very_hard": {"Very Hard"},
}


def band_set(level: str | None) -> set[str] | None:
    """Allowed difficulty bands for a preset ('any' / None = all bands)."""
    return LEVEL_BANDS.get((level or "any").lower())


def band_for_rank(pct: float) -> str:
    """Map a within-subject percentile rank (0 = easiest, 1 = hardest) to a band.

    30% Easy, 40% Medium, 20% Hard, top 10% Very Hard. Calibrating against the full
    paper-category pool keeps a question's band stable no matter which chapters are picked.
    """
    if pct >= 0.90:
        return "Very Hard"
    if pct >= 0.70:
        return "Hard"
    if pct >= 0.30:
        return "Medium"
    return "Easy"

# ---------------------------------------------------------------- Mark structure extraction
_TOTAL_CIE = re.compile(r"\[\s*Total\s*:?\s*(\d{1,3})\s*\]", re.I)
_TOTAL_EDX = re.compile(r"Total\s+for\s+Question\s+\d+\s*(?:is|=)\s*(\d{1,3})\s*marks?", re.I)
_PART_CIE = re.compile(r"\[\s*(\d{1,2})\s*(?:marks?)?\s*\]", re.I)
_PART_EDX = re.compile(r"(?:^|\s)\((\d{1,2})\)\s*(?:$|\n|\r|\.\.\.|Total\b)", re.M)
_EDX_QWC_STAR = re.compile(r"(?:^|\n)\s*\*\s*(?:\([a-h]\)|\([ivx]{1,4}\)|\d{1,2}\b|[A-Z])", re.M)
_DOTTED = re.compile(r"\.{3,}|_{3,}|…+")
_PART_SPLIT = re.compile(r"(?:^|\n)\s*\(([a-h]|[ivx]{1,4})\)")


def clean_prompt_text(text: str) -> str:
    """Strip dotted answer lines and boilerplate so length & word counts measure real content."""
    t = _DOTTED.sub(" ", text or "")
    t = re.sub(r"\[\s*Total\s*:?\s*\d{1,3}\s*\]", " ", t, flags=re.I)
    t = re.sub(r"Total\s+for\s+Question\s+\d+\s*(?:is|=)\s*\d{1,3}\s*marks?", " ", t, flags=re.I)
    t = re.sub(r"\[Turn\s+over\]|BLANK\s+PAGE|DO\s+NOT\s+WRITE\s+IN\s+THIS\s+AREA", " ", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip()


def _is_edexcel_inline_mcq(text: str, total: int, subject: str, category: str) -> bool:
    """Edexcel IAL Chemistry Units 1, 2, 4, 5 put 1-mark MCQs in Section A (Q1-20) inside hybrid papers."""
    if subject != "chem_edexcel" or category not in ("u1", "u2", "u4", "u5"):
        return False
    return total == 1 and bool(re.search(r"Total\s+for\s+Question\s+\d+\s*=\s*1\s+mark\b", text or "", re.I))


def parse_mark_structure(q: dict, default_marks: int = 8) -> dict:
    """Extract total marks, per-part marks, max single-part mark, and counts of >=3 / >=4 mark parts."""
    cat = q.get("category")
    if is_mcq(cat):
        return {
            "total": 1, "parts": [1], "max_part": 1,
            "n_parts": 1, "ge3": 0, "ge4": 0, "heavy_sum": 0, "heavy_ratio": 0.0,
            "printed": True, "merged_multi_q": False, "qwc_star": False,
        }
    if q.get("_cut_total") is not None:
        total = max(1, int(q["_cut_total"]))
        raw_parts = [int(x) for x in (q.get("_cut_parts") or []) if int(x) > 0] or [total]
        max_part = max(raw_parts)
        ge3 = sum(1 for x in raw_parts if x >= 3)
        ge4 = sum(1 for x in raw_parts if x >= 4)
        heavy_sum = sum(x for x in raw_parts if x >= 3)
        text = q.get("text") or ""
        qwc_star = (SUBJECT in ("chem_edexcel", "chem_edexcel_linear")) and bool(_EDX_QWC_STAR.search(text)) and max_part >= 5
        return {
            "total": total, "parts": raw_parts, "max_part": max_part,
            "n_parts": len(raw_parts), "ge3": ge3, "ge4": ge4,
            "heavy_sum": heavy_sum, "heavy_ratio": round(heavy_sum / max(total, 1), 3),
            "printed": True, "merged_multi_q": False, "qwc_star": qwc_star,
        }
    text = q.get("text") or ""
    all_totals = _TOTAL_CIE.findall(text) or _TOTAL_EDX.findall(text)
    merged_multi_q = len(all_totals) > 1
    m_tot = _TOTAL_CIE.search(text) or _TOTAL_EDX.search(text)
    total_printed = int(all_totals[-1]) if merged_multi_q else (int(m_tot.group(1)) if m_tot else None)
    # If extraction accidentally merged multiple questions, sum all printed totals for honest total mark
    if merged_multi_q:
        total_printed = sum(int(x) for x in all_totals)

    if SUBJECT in ("maths", "chem_edexcel", "chem_edexcel_linear", "chem_edexcel_igcse",
                   "chem_edexcel_igcse_modular"):
        raw_parts = [int(x) for x in _PART_EDX.findall(text) if 1 <= int(x) <= 20]
        if not raw_parts:
            raw_parts = [int(x) for x in _PART_CIE.findall(text) if 1 <= int(x) <= 20]
    else:
        raw_parts = [int(x) for x in _PART_CIE.findall(text) if 1 <= int(x) <= 25]

    # Sanity filter: if sum of extracted part marks greatly exceeds printed total, drop stray bracket numbers
    if total_printed and raw_parts and sum(raw_parts) > total_printed * 1.4:
        raw_parts = [p for p in raw_parts if p <= total_printed]

    if total_printed is not None:
        total = total_printed
        printed = True
    elif raw_parts and sum(raw_parts) <= 60:
        total = sum(raw_parts)
        printed = True
    else:
        total = default_marks
        printed = False

    if not raw_parts:
        # Single unstructured question (e.g. a 6-mark maths proof, 10-mark psych essay, or 1-mark Edexcel MCQ)
        if total == 1:
            raw_parts = [1]
        else:
            n_sub = max(1, len(_PART_SPLIT.findall(text)))
            if n_sub == 1:
                raw_parts = [total]
            else:
                avg = max(1, round(total / n_sub))
                raw_parts = [avg] * n_sub

    max_part = max(raw_parts) if raw_parts else total
    ge3 = sum(1 for x in raw_parts if x >= 3)
    ge4 = sum(1 for x in raw_parts if x >= 4)
    heavy_sum = sum(x for x in raw_parts if x >= 3)
    qwc_star = (SUBJECT in ("chem_edexcel", "chem_edexcel_linear")) and bool(_EDX_QWC_STAR.search(text)) and max_part >= 5
    return {
        "total": total,
        "parts": raw_parts,
        "max_part": max_part,
        "n_parts": len(raw_parts),
        "ge3": ge3,
        "ge4": ge4,
        "heavy_sum": heavy_sum,
        "heavy_ratio": round(heavy_sum / max(total, 1), 3),
        "printed": printed,
        "merged_multi_q": merged_multi_q,
        "qwc_star": qwc_star,
    }


# ---------------------------------------------------------------- Cognitive / Command-Word Patterns
_AO3_PATS = [
    (re.compile(r"\b(?:evaluate|to\s+what\s+extent|critically|assess|discuss\s+whether|discuss\s+the)\b", re.I), 3.0),
    (re.compile(r"\b(?:prove\s+that|show\s+that|derive|deduce|justify|account\s+for)\b", re.I), 2.8),
    (re.compile(r"\b(?:plan\s+an?\s+(?:investigation|experiment)|design\s+a\s+study|design\s+an?\s+experiment)\b", re.I), 3.2),
    (re.compile(r"\b(?:suggest\s+(?:why|how|an?\s+explanation|reasons?)|predict\s+and\s+explain)\b", re.I), 2.5),
    (re.compile(r"\b(?:compare\s+and\s+contrast|explain\s+why|explain\s+how|explain\s+in\s+detail|explain\s+fully)\b", re.I), 2.2),
    (re.compile(r"\b(?:hence|use\s+your\s+answer|using\s+(?:the\s+)?(?:graph|data|table|fig|information)\b.*\bexplain)\b", re.I), 2.0),
    (re.compile(r"\b(?:source(?:s)?\s+of\s+error|systematic\s+error|percentage\s+uncertainty|limitation|reliability|validity|anomalous|modif(?:y|ication))\b", re.I), 2.2),
    (re.compile(r"\b(?:in\s+terms\s+of|exact\s+value|give\s+reasons?\s+for\s+each\s+stage|show\s+clear\s+algebraic\s+working)\b", re.I), 2.3),
]

_AO2_PATS = [
    (re.compile(r"\b(?:explain|calculate|determine|estimate|sketch|construct|plot|rearrange|differentiate|integrate|factorise|solve)\b", re.I), 1.3),
    (re.compile(r"\b(?:describe\s+and\s+explain|describe\s+how|describe\s+the\s+effect|suggest|predict|compare|balance\s+the\s+equation)\b", re.I), 1.4),
    (re.compile(r"\b(?:draw\s+a\s+(?:dot-and-cross|graph|circuit|ray|diagram|born-haber|energy)|write\s+(?:an?\s+)?(?:ionic|half|balanced)\s+equation)\b", re.I), 1.5),
]

_AO1_PATS = [
    (re.compile(r"\b(?:state\s+(?:the|one|two|what)|define\b|name\s+(?:the|one|two)|give\s+(?:the\s+name|one\s+example|one\s+use)|identify\s+(?:the|one))\b", re.I), 1.4),
    (re.compile(r"\b(?:what\s+is\s+meant\s+by|complete\s+the\s+(?:table|sentence|diagram)|tick\s+\(|circle\s+the|label\s+the|write\s+down\s+the)\b", re.I), 1.2),
]

_PRACTICAL_HARD_PATS = [
    (re.compile(r"\b(?:plan\s+an?\s+(?:investigation|experiment)|describe\s+an?\s+(?:investigation|experiment)|independent\s+variable|dependent\s+variable|control\s+variable|standardised\s+variable)\b", re.I), 2.6),
    (re.compile(r"\b(?:percentage\s+(?:error|uncertainty)|uncertainty|error\s+bar|standard\s+deviation|t-test|chi-squared|spearman|pearson|null\s+hypothesis|degrees\s+of\s+freedom)\b", re.I), 2.8),
    (re.compile(r"\b(?:systematic\s+error|random\s+error|source(?:s)?\s+of\s+error|limitation|reliability|validity|improve\s+the\s+(?:accuracy|reliability)|precaution|anomalous)\b", re.I), 2.2),
    (re.compile(r"\b(?:gradient|tangent|extrapolat|line\s+of\s+best\s+fit|rate\s+of)\b", re.I), 1.7),
]

_MATHS_HARD_PATS = [
    (re.compile(r"\b(?:show\s+that|prove\s+that|prove\s+algebraically|hence\s+(?:solve|find|show))\b", re.I), 2.8),
    (re.compile(r"\b(?:three\s+dimensions|3d\b|angle\s+between\s+the\s+line\s+and\s+the\s+plane|frustum|compound\s+solid)\b", re.I), 2.5),
    (re.compile(r"\b(?:differentiate|dy/dx|turning\s+point|stationary\s+point|maximum\s+value|minimum\s+value|kinematics)\b", re.I), 2.4),
    (re.compile(r"\b(?:collinear|position\s+vector|in\s+terms\s+of\s+[a-z]\s+and\s+[a-z]|conditional\s+probability|without\s+replacement)\b", re.I), 2.5),
    (re.compile(r"\b(?:upper\s+bound|lower\s+bound|completing\s+the\s+square|exact\s+value|surd|rationalise|inverse\s+function|composite\s+function)\b", re.I), 2.2),
    (re.compile(r"\b(?:sine\s+rule|cosine\s+rule|alternate\s+segment|arithmetic\s+series|sum\s+of\s+the\s+first|histograms?|frequency\s+density)\b", re.I), 2.0),
    (re.compile(r"\b(?:give\s+reasons?\s+for\s+each\s+stage|show\s+clear\s+algebraic\s+working|correct\s+to\s+3\s+significant\s+figures)\b", re.I), 1.8),
]

_PSYCH_HARD_PATS = [
    (re.compile(r"\b(?:evaluate\s+(?:the\s+study|what\s+psychologists|this)|to\s+what\s+extent|discuss\s+the\s+extent)\b", re.I), 3.0),
    (re.compile(r"\b(?:design\s+a\s+study|procedure\s+you\s+(?:have\s+)?described|explain\s+the\s+psychological\s+and\s+methodological\s+reasons)\b", re.I), 3.0),
    (re.compile(r"\b(?:nature[–-]nurture|individual\s+and\s+situational|reductionis|holis|determinis|idiographic|nomothetic|cultural\s+bias|ethnocentrism)\b", re.I), 2.4),
    (re.compile(r"\b(?:ecological\s+validity|generalisability|demand\s+characteristics|mundane\s+realism|inter-rater|test-retest|confounding|extraneous)\b", re.I), 2.0),
]

_CHEM_ALEVEL_HARD_PATS = [
    (re.compile(r"\b(?:born-?haber|lattice\s+(?:energy|enthalpy)|gibbs|Δ\s*G|δg|Δ\s*S|δs|entropy\s+change|feasib(?:le|ility))\b", re.I), 2.5),
    (re.compile(r"\b(?:nernst|standard\s+electrode\s+potential|e[°o]\s*cell|faraday|96\s*500|back\s+titration|redox\s+titration)\b", re.I), 2.4),
    (re.compile(r"\b(?:buffer\s+solution|\bpk_?a\b|\bk_?sp\b|solubility\s+product|partition\s+coefficient|\bk_?p\b.*partial\s+pressure|henderson)\b", re.I), 2.4),
    (re.compile(r"\b(?:rate\s+equation|rate-?determining\s+step|arrhenius|ln\s*k|activation\s+energy.*gradient|order\s+of\s+reaction)\b", re.I), 2.5),
    (re.compile(r"\b(?:curly\s+arrows?|mechanism|dipoles?\s+and\s+lone\s+pairs?|carbocation|transition\s+state|nucleophilic\s+addition-elimination|electrophilic\s+substitution)\b", re.I), 2.3),
    (re.compile(r"\b(?:deduce\s+the\s+structure|multi-?step|synthetic\s+route|reagents\s+and\s+conditions|splitting\s+pattern|chemical\s+shift|1\s*h\s+nmr|13\s*c\s+nmr)\b", re.I), 2.6),
    (re.compile(r"\b(?:percentage\s+uncertainty|cooling\s+curve|extrapolat|concordant|volumetric\s+flask|standard\s+solution|risk\s+assessment|systematic\s+error)\b", re.I), 2.2),
]

# MCQ complexity signals (crucial because all MCQs are 1 mark!)
_MCQ_MULTI_STMT = re.compile(
    r"(?:1\s*,\s*2\s+and\s+3|1\s*,\s*2\s*,\s*3\s+and\s+4|which\s+statements\s|"
    r"which\s+(?:two|three)\s+statements|1\s+and\s+2\s+only|2\s+and\s+3\s+only)", re.I
)
_MCQ_MATRIX = re.compile(
    r"(?:key\s*=|=\s*present|=\s*correct|increases\s+decreases|decreases\s+increases|stays\s+the\s+same|"
    r"which\s+row\b)", re.I
)
_MCQ_NUMBERED = re.compile(r"\n\s*1\s+\S.*\n(?:.*\n)*?\s*2\s+\S.*\n(?:.*\n)*?\s*3\s+\S")      # statements 1, 2, 3 to judge
_MCQ_NEGATIVE = re.compile(r"\b(?:not\s+correct|incorrect|not\s+true|except|cannot\s+be|which\s+.*\s+not\b)", re.I)
_MCQ_CALC = re.compile(
    r"(?:×\s*10|10\s*[⁻\-]\d|calculate|ratio\s+of|half-life|"
    r"how\s+many\s+(?:moles|isomers|atoms|electrons|molecules|grams|times))", re.I
)
_MCQ_QUANTITY = re.compile(
    r"\d+(?:\.\d+)?\s*(?:mol|dm|cm|mm|μm|µm|nm|[μµ]\s?m|km|kg|mg|g\b|m\b|m/s|s\b|min|hours?|kj|j\b|hz|k?pa\b|n\b|w\b|v\b|a\b|"
    r"ω|ohm|°\s*c|k\b|%)", re.I)
_MCQ_SCALE = re.compile(r"\b(?:magnif\w+|actual\s+(?:size|length|width|diameter))\b", re.I)
_MCQ_WORK = re.compile(r"\b(?:graph|results?|investigat\w*|experiment|apparatus|pedigree|chromatogram|spectrum|curve|data)\b",
                       re.I)
# "What is the function / name / formula of ...": knowing it is enough.
_MCQ_RECALL = re.compile(
    r"^\W*(?:\d+\s+)?(?:what|which)\s+(?:is|are|was|does|do|\w+(?:\s+\w+)?\s+(?:is|are|has|have|does|shows?|describes?|"
    r"contains?|causes?|produces?|carr(?:y|ies)))\b", re.I)
_MCQ_DATA = re.compile(r"\b(?:graph|fig\.?|table|diagram|curve|chromatogram|spectrum|circuit|micrograph|equation|formula)\b", re.I)


def _sat(x: float, half: float) -> float:
    """Smooth saturating curve x / (x + half) in [0, 1)."""
    return 0.0 if x <= 0 else x / (x + half)


def cognitive_score(text: str, marks_info: dict, subject: str, category: str) -> tuple[float, list[str]]:
    """Compute cognitive demand in [0, 1] + short explanatory tags."""
    clean = clean_prompt_text(text)
    ao3 = sum(w * min(len(rx.findall(clean)), 3) for rx, w in _AO3_PATS)
    ao2 = sum(w * min(len(rx.findall(clean)), 4) for rx, w in _AO2_PATS)
    ao1 = sum(w * min(len(rx.findall(clean)), 4) for rx, w in _AO1_PATS)

    extra = 0.0
    tags = []
    if category in ("atp", "practical", "prac", "pae", "u3", "u6"):
        extra = sum(w * min(len(rx.findall(clean)), 3) for rx, w in _PRACTICAL_HARD_PATS)
        if subject in ("chem_a", "chem_edexcel", "chem_edexcel_linear"):
            extra += 0.65 * sum(w * min(len(rx.findall(clean)), 2) for rx, w in _CHEM_ALEVEL_HARD_PATS)
        if extra >= 4.0:
            tags.append("Planning/evaluation")
    elif subject in ("chem_a", "chem_edexcel", "chem_edexcel_linear"):
        extra = sum(w * min(len(rx.findall(clean)), 2) for rx, w in _CHEM_ALEVEL_HARD_PATS)
        if category == "p3" and subject == "chem_edexcel_linear":
            extra += 0.55 * sum(w * min(len(rx.findall(clean)), 2) for rx, w in _PRACTICAL_HARD_PATS)
        if marks_info.get("qwc_star"):
            extra += 3.5
            tags.append("6-mark extended (*)")
        elif extra >= 3.5:
            tags.append("A-Level synthesis/calc")
    elif subject in ("maths_cie", "maths"):
        extra = sum(w * min(len(rx.findall(clean)), 3) for rx, w in _MATHS_HARD_PATS)
        if extra >= 2.5:
            tags.append("Proof/higher reasoning")
    elif subject == "psych_a":
        extra = sum(w * min(len(rx.findall(clean)), 3) for rx, w in _PSYCH_HARD_PATS)
        if extra >= 3.0:
            tags.append("Extended evaluation/design")

    # Mark-coupled AO3 bonus: high-order command words inside >=3/4-mark sub-parts are true hard questions
    mark_coupled = 0.0
    if not is_mcq(category) and not _is_edexcel_inline_mcq(text, marks_info["total"], subject, category):
        pat_chunk = (
            r"([^\(\)\[\]]{10,240})(?:\[\s*(\d{1,2})\s*\]|\(\s*(\d{1,2})\s*\)(?=\s*(?:\n|\r|\.\.\.|Total\b|$)))"
            if subject in ("maths", "chem_edexcel", "chem_edexcel_linear", "chem_edexcel_igcse")
            else r"([^\[\]]{10,220})\[\s*(\d{1,2})\s*\]()"
        )
        for m in re.finditer(pat_chunk, text or ""):
            chunk = m.group(1)
            mk = int(m.group(2) or m.group(3))
            if mk >= 3:
                if any(rx.search(chunk) for rx, _ in _AO3_PATS):
                    mark_coupled += 1.5 * min(mk, 8) / 4.0
                elif any(rx.search(chunk) for rx, _ in _AO2_PATS):
                    mark_coupled += 0.8 * min(mk, 8) / 4.0

    high_sig = ao3 + 0.45 * ao2 + 0.85 * extra + mark_coupled
    low_sig = ao1
    if high_sig + low_sig < 0.5:
        score = 0.45
    else:
        ratio = high_sig / (high_sig + 0.85 * low_sig + 1.2)
        mag = _sat(high_sig, 5.5)
        score = 0.55 * ratio + 0.45 * mag

    if ao3 >= 2.5 or mark_coupled >= 1.5:
        tags.append("AO3 Evaluate/Explain")
    elif ao1 >= 3.0 and ao3 < 1.0:
        tags.append("AO1 Recall")
    return round(max(0.0, min(1.0, score)), 4), tags


def mcq_complexity(text: str) -> tuple[float, list[str]]:
    """How much work a 1-mark multiple-choice question takes, [0, 1]: the steps it asks for, not the words it uses
    ("What is the formula for magnification?" is recall, not a calculation)."""
    text = text or ""
    m_opt = re.search(r"\n\s*A\b", text)
    stem = clean_prompt_text(text[:m_opt.start()] if m_opt else text)
    options = clean_prompt_text(text[m_opt.start():]) if m_opt else ""
    stem_words, opt_words = len(stem.split()), len(options.split())
    score, tags = 0.0, []

    multi = bool(_MCQ_MULTI_STMT.search(text) or _MCQ_NUMBERED.search(stem))
    matrix = bool(_MCQ_MATRIX.search(text))
    work = bool(_MCQ_WORK.search(stem))
    amounts = len(_MCQ_QUANTITY.findall(stem))
    calc = bool(_MCQ_CALC.search(stem)) or amounts >= 2 or (
        amounts == 1 and bool(_MCQ_SCALE.search(text)))
    if multi:
        score += 0.28
        tags.append("Multi-statement MCQ")
    if matrix:
        score += 0.16
        tags.append("Matrix table MCQ")
    if calc:
        score += 0.24 + min(0.10, 0.03 * amounts)
        tags.append("Calculation MCQ")
    if _MCQ_NEGATIVE.search(stem):
        score += 0.10
        tags.append("Negative logic")
    if work:
        score += 0.16
        tags.append("Data or experiment")
    score += 0.26 * _sat(max(0, stem_words - 12), 30.0)
    score += 0.18 * _sat(max(0, opt_words - 16), 30.0)            # four sentences to weigh, not four words
    if stem_words <= 16 and not (multi or matrix or work or calc) and _MCQ_RECALL.search(stem):
        score *= 0.5
        tags.append("Recall")
    return round(max(0.0, min(1.0, score)), 4), tags


# Ideas that need a chain of steps, whatever the wording around them. Only counted in the sciences.
_HARD_IDEAS = [
    (re.compile(r"\b(?:oxidation\s+(?:state|number)|oxidis\w+\s+agent|reduc\w+\s+agent|redox|half-equations?|"
                r"\w*\s*(?:is|are)\s+(?:oxidised|reduced))\b|\be\s?[–−-](?=\s|$)", re.I), 0.16),
    (re.compile(r"\b(?:equilibrium|reversible|yield)\b", re.I), 0.18),
    (re.compile(r"\b(?:moles?|limiting\s+reactant|empirical|molecular\s+formula|concentration\s+of\s+\d)\b|mol\s*/\s*dm", re.I), 0.14),
    (re.compile(r"\b(?:electrolys\w+|electrolyte|electrodes?|anode|cathode)\b", re.I), 0.12),
    (re.compile(r"\b(?:dissociat\w+|strong\w*\s+acid|weak\w*\s+acid|proton\s+(?:donor|acceptor)|acting\s+as\s+an?\s+(?:acid|base)|precipitate)\b", re.I), 0.14),
    (re.compile(r"\b(?:monomers?|repeat\s+unit|condensation\s+polymer\w*|isomers?)\b", re.I), 0.14),
    (re.compile(r"\b(?:rate\s+of\s+(?:the\s+)?reaction|activation\s+energy|bond\s+energ\w+|enthalpy|endothermic|exothermic)\b", re.I), 0.10),
    (re.compile(r"\b(?:hydrogencarbonate|limiting\s+factor|water\s+potential|negative\s+feedback|homeostasis|eutrophication|"
                r"radioactive|soda\s+lime|respirometer|potometer)\b", re.I), 0.18),
    (re.compile(r"\b(?:genotypes?|heterozygous|homozygous|pedigree|probability|sex-linked|codominan\w+|diploid\s+number)\b", re.I), 0.14),
]


def hard_ideas(text: str) -> float:
    """How many many-step ideas a science question rests on, [0, 1]."""
    return min(1.0, sum(w for rx, w in _HARD_IDEAS if rx.search(text or "")) / 0.34)


# ---- What each part of a theory question asks for, 0 (remember one word) .. 1 (weigh evidence)
_PART_DEMAND = [
    (re.compile(r"\b(?:evaluate|to\s+what\s+extent|discuss|assess|justify|for\s+and\s+against|plan\s+an?|design\s+an?)\b", re.I), 1.00),
    (re.compile(r"\b(?:deduce|suggest\s+(?:why|how|an?\s+(?:reason|explanation)|reasons?)|predict|account\s+for|show\s+that|prove)\b", re.I), 0.80),
    (re.compile(r"\b(?:explain|calculate|determine)\b", re.I), 0.72),
    (re.compile(r"\b(?:in\s+terms\s+of|give\s+a\s+reason|why)\b", re.I), 0.70),
    (re.compile(r"\b(?:(?:chemical|symbol|ionic|balanced|half-?)[\s-]*(?:half-?)?equations?|balance\s+the|write\s+an?\s+(?:\w+\s+)?equation)\b", re.I), 0.66),
    (re.compile(r"\b(?:compare|suggest|sketch|complete\s+the\s+genetic|punnett|estimate|draw\s+the\s+(?:graph|structures?)|"
                r"structures?\s+of|displayed\s+formula|repeat\s+units?)\b", re.I), 0.58),
    (re.compile(r"\b(?:describe|outline|draw|dot-and-cross|convert|plot|how)\b", re.I), 0.42),
    (re.compile(r"\b(?:complete|identify|give\s+the\s+formula|write\s+the\s+formula)\b", re.I), 0.28),
    (re.compile(r"\b(?:state|name|define|list|label|tick|circle|what\s+is\s+meant|give|which|what)\b", re.I), 0.14),
]
_PART_END = re.compile(r"\[\s*(\d{1,2})\s*\]")
_PART_END_EDX = re.compile(r"\(\s*(\d{1,2})\s*\)[ \t]*(?=\n|$)")
_SENTENCE = re.compile(r"(?<=[.?!:])\s+|\n(?=\s*\([a-z]{1,4}\))")


def part_demands(text: str) -> list[tuple[int, float]]:
    """[(marks, demand)] of every part with its marks printed. The strongest thing asked for in the last sentences
    before the marks decides, so the introduction to a part does not count."""
    text = _DOTTED.sub(" ", text or "")
    ends = list(_PART_END.finditer(text)) or list(_PART_END_EDX.finditer(text))
    out, at = [], 0
    for m in ends:
        chunk, at, marks = text[at:m.start()], m.end(), int(m.group(1))
        if not 1 <= marks <= 25:
            continue
        # only the innermost part: "(a) ... (ii) ..." starts again at the last bracketed letter
        starts = list(re.finditer(r"\((?:[a-h]|[ivx]{1,4})\)\s", chunk))
        if starts:
            chunk = chunk[starts[-1].end():]
        chunk = re.sub(r"\s+", " ", " ".join(_SENTENCE.split(chunk)))[-900:]
        demand = next((v for rx, v in _PART_DEMAND if rx.search(chunk)), 0.30)
        if marks >= 4 and demand >= 0.42:                 # a chain of points to find, not one
            demand += 0.10
        elif marks == 1 and demand >= 0.58:               # one point, however it is worded
            demand -= 0.12
        elif marks >= 3 and demand <= 0.28:               # a list or table: more to remember, still remembering
            demand += 0.08
        out.append((marks, min(1.0, demand)))
    return out


def theory_demand(text: str) -> tuple[float, list[str]]:
    """What a mark of this theory question asks for on average, [0, 1]."""
    parts = part_demands(text)
    if not parts:
        return 0.45, []
    total = sum(m for m, _ in parts)
    mean = sum(m * d for m, d in parts) / total
    tags = []
    recall = sum(m for m, d in parts if d <= 0.36) / total
    if recall >= 0.5:
        tags.append("Mostly recall")
    elif mean >= 0.60:
        tags.append("Explain and reason")
    return round(min(1.0, mean), 4), tags


def theory_score(demand: float, ideas: float, complexity: float) -> float:
    """One score for a written science question, [0, 1]. The weights were fitted (ridge regression) to 78 questions of
    0610 and 0620 that were read and rated 1-5: docs/updates/2026-12-30-difficulty-by-demand.md."""
    return round(max(0.0, min(1.0, 0.72 * demand + 0.13 * ideas + 0.70 * complexity - 0.23)), 4)


def structured_complexity(text: str, marks_info: dict, subject: str, category: str,
                          qnum: int, paper_max_q: int) -> tuple[float, list[str]]:
    """Complexity score [0, 1] for structured / theory / practical / maths / psychology questions."""
    clean = clean_prompt_text(text)
    words = len(clean.split())
    tags = []

    # Length + data density + subpart count
    len_s = _sat(max(0, words - 25), 140.0)
    data_hits = len(_MCQ_DATA.findall(clean)) + len(_MCQ_CALC.findall(clean))
    data_s = _sat(data_hits, 5.0)
    sub_s = _sat(max(0, marks_info["n_parts"] - 1), 4.0)

    if subject in ("maths_cie", "maths"):
        # Unstructured high-mark maths questions (e.g. a single 5-6 mark question with no (a)/(b)) are toughest
        unstruct = 1.0 if (marks_info["n_parts"] <= 1 and marks_info["total"] >= 4) else (
            0.7 if marks_info["max_part"] >= 4 else 0.3
        )
        pos = min(1.0, max(0.0, (qnum - 1) / max(paper_max_q - 1, 1))) if paper_max_q > 1 else 0.5
        pos_s = pos ** 1.3
        if pos >= 0.72:
            tags.append(f"Late paper Q{qnum}")
        if marks_info["max_part"] >= 4 and marks_info["n_parts"] <= 2:
            tags.append(f"Unstructured {marks_info['max_part']}-mark")
        score = 0.45 * pos_s + 0.25 * unstruct + 0.18 * data_s + 0.12 * len_s
        return round(max(0.0, min(1.0, score)), 4), tags

    if subject == "psych_a":
        # Long essays / scenario designs
        essay_s = 1.0 if marks_info["max_part"] >= 10 else (0.75 if marks_info["max_part"] >= 6 else 0.3)
        score = 0.50 * essay_s + 0.30 * len_s + 0.20 * sub_s
        return round(max(0.0, min(1.0, score)), 4), tags

    # Sciences (Theory, AS, A2, Practical, ATP, PAE)
    # Slightly prefer later questions in structured papers too (often synthesis/planning Q5/Q6)
    pos = min(1.0, max(0.0, (qnum - 1) / max(paper_max_q - 1, 1))) if paper_max_q > 2 else 0.5
    score = 0.38 * len_s + 0.28 * data_s + 0.20 * sub_s + 0.14 * pos
    if words >= 160 and marks_info["total"] >= 8:
        tags.append("Long structured")
    return round(max(0.0, min(1.0, score)), 4), tags


def mark_depth_score(marks_info: dict, subject: str, category: str) -> tuple[float, list[str]]:
    """Score [0, 1] reflecting total marks AND presence of heavy >=3 / >=4-mark sub-parts."""
    if is_mcq(category):
        return 0.5, []
    tot = marks_info["total"]
    mp = marks_info["max_part"]
    ge3 = marks_info["ge3"]
    ge4 = marks_info["ge4"]
    hratio = marks_info["heavy_ratio"]
    tags = []

    if subject in ("maths_cie", "maths"):
        # Maths questions range ~1..12 marks; >=4 marks is substantial, >=6 is heavy
        tot_s = _sat(max(0, tot - 1), 4.5)
        part_s = _sat(max(0, mp - 1), 3.0)
        score = 0.45 * tot_s + 0.35 * part_s + 0.20 * hratio
    elif subject == "psych_a":
        # Psychology ranges 1..12 marks (or up to 16); 6-12 mark essays/designs are hardest
        tot_s = _sat(max(0, tot - 1), 6.5)
        part_s = _sat(max(0, mp - 1), 5.0)
        score = 0.45 * tot_s + 0.40 * part_s + 0.15 * hratio
    else:
        # Science theory / AS / A2 / ATP / PAE: questions ~4..20 marks; subparts >=3 and >=4 marks are key!
        tot_s = _sat(max(0, tot - 3), 8.5)
        part_s = _sat(max(0, mp - 1), 2.8)
        heavy_cnt_s = _sat(ge3 + 0.8 * ge4, 2.5)
        score = 0.32 * tot_s + 0.34 * part_s + 0.20 * heavy_cnt_s + 0.14 * hratio

    if mp >= 4:
        tags.append(f"{mp}-mark part")
    elif mp >= 3:
        tags.append("3-mark part")
    elif tot <= 4 and not is_mcq(category):
        tags.append("Short question")
    return round(max(0.0, min(1.0, score)), 4), tags


# ---------------------------------------------------------------- Paper-family weighting
def _weights_for(subject: str, category: str) -> dict[str, float]:
    if is_mcq(category):
        # A grade threshold belongs to a whole 40-question paper: it says little about one question of it.
        return {"threshold": 0.10, "marks": 0.0, "cognitive": 0.10, "complexity": 0.80}
    if scored_by_demand(subject, category):
        # The same goes for a written paper. The rest is one fitted score (theory_score): nothing left to weigh here.
        return {"threshold": 0.05, "marks": 0.0, "cognitive": 0.0, "complexity": 0.95}
    if subject in ("maths_cie", "maths"):
        return {"threshold": 0.26, "marks": 0.26, "cognitive": 0.20, "complexity": 0.28}
    if subject == "psych_a":
        return {"threshold": 0.25, "marks": 0.30, "cognitive": 0.28, "complexity": 0.17}
    if category in ("atp", "practical", "prac", "pae", "u3", "u6"):
        return {"threshold": 0.28, "marks": 0.28, "cognitive": 0.28, "complexity": 0.16}
    return {"threshold": 0.30, "marks": 0.30, "cognitive": 0.22, "complexity": 0.18}


def scored_by_demand(subject: str, category: str) -> bool:
    """Written papers scored part by part (theory_demand). Only the subjects where that followed questions rated by
    hand better than the older formula did: 9701 was tried and did worse, Edexcel was never tried."""
    return subject in ("bio_o", "chem_o", "physics", "bio_a") and category in ("theory", "as", "a2")


def difficulty_band(score: float) -> str:
    if score >= 0.78:
        return "Very Hard"
    if score >= 0.58:
        return "Hard"
    if score >= 0.36:
        return "Medium"
    return "Easy"


@dataclass
class DifficultyProfile:
    score: float                         # 0.0 (easiest) .. 1.0 (hardest)
    band: str                            # Easy / Medium / Hard / Very Hard
    threshold_hardness: float | None     # 0..1 from Cambridge/Edexcel GT, None if not loaded
    threshold_label: str                 # e.g. "A: 32/60 (53%)" or "—"
    total_marks: int
    part_marks: list[int] = field(default_factory=list)
    max_part_mark: int = 1
    heavy_3plus: int = 0
    heavy_4plus: int = 0
    cognitive: float = 0.5
    complexity: float = 0.5
    mark_depth: float = 0.5
    merged_multi_q: bool = False
    tags: list[str] = field(default_factory=list)
    raw_score: float = 0.0


def _typical_max_q(subject: str, cat: str) -> int:
    return (
        40 if is_mcq(cat) else
        (24 if subject == "chem_edexcel" and cat in ("u1", "u2", "u4", "u5") else
         (22 if subject in ("maths_cie", "maths") else 10))
    )


def _analyze_one_raw(q: dict, subject: str, cat: str, tmap: dict, use_thresholds: bool,
                     threshold_boost: float, max_q_by_file: dict, ref_max_q: int,
                     default_m: int, base_w: dict):
    """Raw (uncalibrated) difficulty analysis for one question dict."""
    mi = parse_mark_structure(q, default_marks=default_m)
    text = q.get("text") or ""
    cog, ctags = cognitive_score(text, mi, subject, cat)
    mdep, mtags = mark_depth_score(mi, subject, cat)
    if is_mcq(cat) or _is_edexcel_inline_mcq(text, mi["total"], subject, cat):
        comp, xtags = mcq_complexity(text)
        if not is_mcq(cat):
            mtags = ["Section A MCQ (1m)"]
    else:
        if scored_by_demand(subject, cat):
            cog, ctags = theory_demand(text)
        pmax = max(max_q_by_file.get(q.get("file") or "", 0), ref_max_q)
        comp, xtags = structured_complexity(text, mi, subject, cat, int(q.get("qnum") or 1), pmax)
        if scored_by_demand(subject, cat):
            comp = theory_score(cog, hard_ideas(text), comp)

    th_info = T.lookup_threshold(tmap, q) if use_thresholds else None
    th_h = th_info["hardness"] if th_info else None
    # Papers without a stored threshold count as average ones, or they would be ranked on another scale.
    th_used = 0.5 if (th_h is None and use_thresholds and tmap and is_mcq(cat)) else th_h
    th_lab = th_info["short_label"] if th_info else "—"

    tags = []
    if th_info:
        if th_h >= 0.72:
            tags.append(f"Low threshold ({th_lab})")
        elif th_h <= 0.28:
            tags.append(f"High threshold ({th_lab})")
    tags += mtags + ctags + xtags
    uniq_tags = list(dict.fromkeys(tags))[:3]

    w_th = (base_w["threshold"] * max(0.0, min(2.0, threshold_boost))) if th_used is not None else 0.0
    w_m = base_w["marks"]
    w_c = base_w["cognitive"]
    w_x = base_w["complexity"]
    w_sum = w_th + w_m + w_c + w_x
    if w_sum <= 0:
        raw_score = 0.5
    else:
        raw_score = (w_th * (th_used or 0.0) + w_m * mdep + w_c * cog + w_x * comp) / w_sum
    return raw_score, th_h, th_lab, mi, cog, comp, mdep, uniq_tags


RATINGS_FILE = BASE / "difficulty_ratings.json"


def load_ratings() -> dict:
    """{uid: how many of the paper's questions (0..1) are easier}, from the ratings kept next to topics.json."""
    try:
        return _read_ratings(RATINGS_FILE.stat().st_mtime_ns)
    except FileNotFoundError:
        return {}


@lru_cache(maxsize=1)
def _read_ratings(_changed: int) -> dict:
    data = json.loads(RATINGS_FILE.read_text(encoding="utf-8"))
    share = {cat: {float(k): float(v) for k, v in t.items()} for cat, t in data["easier_than"].items()}
    return {uid: share[cat][float(r)] for cat, rs in data["ratings"].items() for uid, r in rs.items()}


def score_pool(pool: list[dict], subject: str | None = None, category: str | None = None,
               tmap: dict | None = None, use_thresholds: bool = True,
               threshold_boost: float = 1.0) -> dict[str, DifficultyProfile]:
    """Analyze and score difficulty for every question in a paper pool.

    Returns {uid: DifficultyProfile}. Performs smooth within-pool calibration alongside absolute metrics
    so Easy/Medium/Hard/Very Hard cleanly separate questions even within a narrow set of units.
    """
    subject = subject or SUBJECT
    if not pool:
        return {}
    cat = category or pool[0].get("category") or ""
    tmap = tmap if (tmap is not None) else (T.load_hardness_map() if use_thresholds else {})

    # Estimate paper max question number per source paper (critical for Maths progressive position!)
    max_q_by_file: dict[str, int] = {}
    for q in pool:
        f = q.get("file") or ""
        qn = int(q.get("qnum") or 1)
        if qn > max_q_by_file.get(f, 0):
            max_q_by_file[f] = qn
    global_max_q = max(max_q_by_file.values(), default=10)
    ref_max_q = max(global_max_q, _typical_max_q(subject, cat))

    # Typical marks fallback for unprinted questions
    known_m = []
    for q in pool:
        mi = parse_mark_structure(q)
        if mi["printed"]:
            known_m.append(mi["total"])
    default_m = int(statistics.median(known_m)) if known_m else (1 if is_mcq(cat) else 8)

    base_w = _weights_for(subject, cat)
    raw_items = []
    for q in pool:
        raw_score, th_h, th_lab, mi, cog, comp, mdep, uniq_tags = _analyze_one_raw(
            q, subject, cat, tmap, use_thresholds, threshold_boost,
            max_q_by_file, ref_max_q, default_m, base_w)
        raw_items.append((q["uid"], raw_score, th_h, th_lab, mi, cog, comp, mdep, uniq_tags))

    # Smooth calibration: 65% absolute score + 35% within-pool percentile rank.
    # Bands are assigned by percentile rank within the full paper-category reference pool
    # (Easy 30% / Medium 40% / Hard 20% / Very Hard 10%) so every paper has all four levels and a
    # question keeps the same band regardless of which chapters are selected for a test.
    all_raw = sorted(x[1] for x in raw_items)
    n = len(all_raw)
    profiles: dict[str, DifficultyProfile] = {}
    rated = load_ratings() if subject == SUBJECT else {}
    for uid, rscore, th_h, th_lab, mi, cog, comp, mdep, tags in raw_items:
        if n > 4 and uid in rated:                        # read by somebody: that beats the formula
            pct = rated[uid]
            rscore = all_raw[min(n - 1, int(pct * n))]
            final = max(0.02, min(0.99, 0.65 * rscore + 0.35 * pct))
            band = band_for_rank(pct)
            tags = ["Rated by reading"] + tags[:2]
        elif n > 4:
            below = sum(1 for v in all_raw if v < rscore)
            eq = sum(1 for v in all_raw if v == rscore)
            pct = (below + 0.5 * eq) / n
            final = max(0.02, min(0.99, 0.65 * rscore + 0.35 * pct))
            band = band_for_rank(pct)
        else:
            final = max(0.02, min(0.99, rscore))
            band = difficulty_band(final)
        final = round(final, 3)
        profiles[uid] = DifficultyProfile(
            score=final,
            band=band,
            threshold_hardness=th_h,
            threshold_label=th_lab,
            total_marks=mi["total"],
            part_marks=mi["parts"],
            max_part_mark=mi["max_part"],
            heavy_3plus=mi["ge3"],
            heavy_4plus=mi["ge4"],
            cognitive=cog,
            complexity=comp,
            mark_depth=mdep,
            merged_multi_q=bool(mi.get("merged_multi_q")),
            tags=tags,
            raw_score=round(rscore, 6),
        )
    return profiles


def score_cut_question(q: dict, reference_raw: list[float], subject: str | None = None,
                       category: str | None = None, tmap: dict | None = None,
                       use_thresholds: bool = True,
                       threshold_boost: float = 1.0) -> DifficultyProfile:
    """Score one cut sub-question on the same calibrated percentile scale as `reference_raw`."""
    import bisect
    subject = subject or SUBJECT
    cat = category or q.get("category") or ""
    tmap = tmap if (tmap is not None) else (T.load_hardness_map() if use_thresholds else {})
    max_q_by_file = {q.get("file") or "": int(q.get("qnum") or 1)}
    ref_max_q = max(max(max_q_by_file.values()), _typical_max_q(subject, cat))
    mi0 = parse_mark_structure(q)
    default_m = int(mi0["total"]) if mi0.get("printed") else (1 if is_mcq(cat) else 8)
    base_w = _weights_for(subject, cat)
    rscore, th_h, th_lab, mi, cog, comp, mdep, tags = _analyze_one_raw(
        q, subject, cat, tmap, use_thresholds, threshold_boost,
        max_q_by_file, ref_max_q, default_m, base_w)
    ref = sorted(reference_raw or [])
    n = len(ref)
    if n > 4:
        below = bisect.bisect_left(ref, rscore)
        eq = bisect.bisect_right(ref, rscore) - below
        pct = (below + 0.5 * eq) / n
        final = max(0.02, min(0.99, 0.65 * rscore + 0.35 * pct))
        band = band_for_rank(pct)
    else:
        final = max(0.02, min(0.99, rscore))
        band = difficulty_band(final)
    return DifficultyProfile(
        score=round(final, 3), band=band,
        threshold_hardness=th_h, threshold_label=th_lab,
        total_marks=mi["total"], part_marks=mi["parts"],
        max_part_mark=mi["max_part"], heavy_3plus=mi["ge3"], heavy_4plus=mi["ge4"],
        cognitive=cog, complexity=comp, mark_depth=mdep,
        merged_multi_q=bool(mi.get("merged_multi_q")), tags=tags,
        raw_score=round(rscore, 6),
    )


def target_fit(score: float, level: str, slot_frac: float = 0.5,
               lo: float | None = None, hi: float | None = None) -> float:
    """How well a question's difficulty score fits the requested preset.

    When `lo`/`hi` (the score range of the chosen band in this paper) are given, the fit is
    computed inside that band: Easy prefers the lower end, Medium the middle, Hard the upper end
    and Very Hard the very top. `slot_frac` only nudges the target a little for variety.
    Returns fit in [0.0, 1.0] (1.0 = ideal match).
    """
    if level == "any":
        return 1.0
    if lo is not None and hi is not None and hi > lo + 1e-9:
        t = max(0.0, min(1.0, (score - lo) / (hi - lo)))
        targets = {
            "easy": 0.20 + 0.15 * slot_frac,
            "medium": 0.42 + 0.16 * slot_frac,
            "hard": 0.62 + 0.25 * slot_frac,
            "very_hard": 0.72 + 0.25 * slot_frac,
        }
        target = targets.get(level, 0.5)
        return max(0.02, math.exp(-2.2 * abs(t - target)))
    if level == "easy":
        target = 0.28 + 0.10 * slot_frac
        return max(0.01, math.exp(-3.2 * abs(score - target)))
    if level == "medium":
        target = 0.44 + 0.12 * slot_frac
        return max(0.05, math.exp(-3.5 * abs(score - target)))
    if level == "hard":
        target = 0.68 + 0.10 * slot_frac
        if score >= target:
            return 1.0
        return max(0.01, math.exp(-4.0 * (target - score)))
    if level == "very_hard":
        return max(0.005, math.exp(-6.0 * max(0.0, 0.86 - score)))
    return 1.0
