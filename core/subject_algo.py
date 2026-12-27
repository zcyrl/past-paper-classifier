"""Per-subject advanced syllabus analysis, classification, Viterbi paper-sequence decoding, and chapter-purity verification.

Provides a dedicated, domain-engineered analyzer for every subject in the app:
  - physics    (0625 Cambridge IGCSE Physics)         : Era-aware monotonic MCQ Viterbi (pre/post-2023 Space), physics unit/formula disambiguation
  - chem_o     (0620 Cambridge IGCSE Chemistry)       : Era-aware monotonic MCQ Viterbi (2016-22 vs 2023+ Ch12 move), formula/salt/metal/bonding disambiguation + hybrid n-gram ML
  - bio_o      (0610 Cambridge IGCSE Biology)         : Monotonic MCQ Viterbi (Units 1-21), biological ontology disambiguation (osmosis/transpiration/digestion/enzymes/insulin/antibiotics/GM)
  - chem_a     (9701 Cambridge AS & A Level Chem)     : Two-era MCQ Viterbi (2-segment <=2021 Q1-30 + Q31-40 vs 1-segment >=2022), AS/A2 separation + mechanism/reagent rules
  - bio_a      (9700 Cambridge AS & A Level Bio)      : Monotonic AS P1 MCQ Viterbi (Units 1-11), biological ontology disambiguation (ATP/vein/xerophyte/enzyme/antibiotic/alveolus/guard cell)
  - psych_a    (9990 Cambridge AS & A Level Psych)    : Negation-aware core study matcher (P1), RM/concept analyzer (P2), 4-block Specialist Option partitioning (P3/P4: Clinical/Consumer/Health/Org)
  - maths_cie  (0580 Cambridge IGCSE Maths)           : Mathematical notation/structure detectors (equations, functions, calculus, trig, bearings, vectors, sets, stats, circle theorems) + part-chain audit
  - maths      (4MA1 Edexcel IGCSE Maths A)           : 4MA1-calibrated notation/structure detectors (arithmetic series, kinematics calculus, vectors, proofs, probability, bounds) + part-chain audit

Every analyzer shares:
  1. Negation clause masking ('Do not refer to...', 'other than...', 'not an example of...')
  2. Structural zone weighting (MCQ interrogative stem >> lead context >> distractor options)
  3. Longest-match phrase subsumption + cross-topic IDF specificity weighting
  4. Hybrid Unigram+Bigram Complement-NB + TF-IDF Prototype ML when manually checked examples exist
  5. Deep part-by-part chapter decomposition & purity scoring for unit-limited test generation
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .config import SUBJECT, is_mcq

UNCLASSIFIED = "Unclassified"

_STOP = set("""the a an and or of to in on at for is are was were be been by with as that this which
what when where from it its into than then there these those their they them one two three four
five six also each other some any all can could would should will shall may might must not no
use used using show shown shows fig table figure state explain describe calculate suggest give
answer marks mark total question part below above following student students diagram value
correct statement statements row rows column columns""".split())

_NEGATION_RE = re.compile(
    r"(?:do\s+not\s+(?:refer\s+to|use|include|describe|mention|write\s+about)[^.\n]{0,120}|"
    r"other\s+than\s+[^.,;\n]{0,60}|"
    r"excluding\s+[^.,;\n]{0,60})",
    re.I,
)
_MCQ_OPT_SPLIT = re.compile(r"(?:\n\s*a\s*(?:\n|\s{2,})|\n\s*a\s+[a-z0-9])", re.I)
_QUESTION_SENT_RE = re.compile(
    r"(?:^|[.\n])\s*((?:which|what|how|why|where|when|calculate|determine|explain|state|describe|deduce|prove|show\s+that|find|solve|evaluate|design|plan|suggest|compare|outline)[^.\n?]{6,220}[.?]?)",
    re.I,
)
_PART_RE = re.compile(r"(?:^|\n)\s*\(([a-h])\)")
_SUBPART_RE = re.compile(r"(?:^|\n)\s*\((i{1,3}|iv|v)\)")
_TOTAL_MULTI_RE = re.compile(r"\[\s*Total\s*:?\s*\d{1,3}\s*\]|Total\s+for\s+Question\s+\d+\s*(?:is|=)\s*\d{1,3}", re.I)
_PART_MARK_RE = re.compile(r"(?:\[\s*(\d{1,2})\s*(?:marks?)?\s*\]|(?:^|\s)\((\d{1,2})\)\s*(?:$|\n|\r|\.\.\.|Total\b))", re.I | re.M)

_CHEM_ELEM = (
    r"(?:He|Li|Be|Ne|Na|Mg|Al|Si|Cl|Ar|Ca|Sc|Ti|Cr|Mn|Fe|Co|Ni|Cu|Zn|Br|Kr|Rb|Sr|Ag|Sn|Xe|Cs|Ba|Pt|Au|Hg|Pb"
    r"|[HBCNOFPSKVI])"
)
_CHEM_SUB_RE = re.compile(
    rf"(?<!\bSTEP)(?<!\bPART)(?<!\bUNIT)(?<!\bGROUP)(?<!\bPERIOD)(?<!\bSECTION)(?<!\bTABLE)"
    rf"({_CHEM_ELEM}|\))\s+(\d{{1,2}})"
    rf"(?!\s*(?:cm|dm|mm|nm|pm|mol|g\b|kg|kJ|kPa|Pa|atm|°C|K\b|s\b|min|hours?|marks?|moles?|grams?|"
    rf"atoms?|ions?|electrons?|protons?|neutrons?|steps?|times?|ways?|experiments?|compounds?|isomers?|"
    rf"bonds?|pairs?|groups?|and\b|or\b|only\b|to\b))",
)
_CHEM_JOIN_RE = re.compile(
    rf"((?:{_CHEM_ELEM}\d{{1,2}}|\)\d{{0,2}}))\s+((?:{_CHEM_ELEM}|\())",
)
_CHEM_MCQ_OPT_GUARD = re.compile(r"(^|\n)([ABCD])\s+(\d\b)")


def norm_chem_text(raw: str) -> str:
    """Repair PyMuPDF chemical formula kerning & symbol-font splits BEFORE lowercasing.

    Fixes real Cambridge/Edexcel PDF extraction artefacts such as:
      'SiC l 4' -> 'SiCl4', 'A l 2 O 3' -> 'Al2O3', 'CC l 3 COOH' -> 'CCl3COOH', 'SOC l 2' -> 'SOCl2',
      'S N 1' -> 'SN1', 'K p' -> 'Kp', 'K sp' -> 'Ksp', '∆ H' / ' H' -> 'δH', '1 H NMR' -> '1H NMR',
      'H 2 SO 4' -> 'H2SO4', 'CH 3 CH 2 OH' -> 'CH3CH2OH'.
    """
    t = raw or ""
    if not t:
        return ""
    # 1. Unicode spaces/hyphens + Private-use symbol font glyphs & Pearson legacy encodings
    t = re.sub(r"[\u00a0\u2000-\u200b\u202f\u205f\u3000]", " ", t)
    for ch in "‐‑‒–—−":
        t = t.replace(ch, "-")
    t = (t.replace("\uf044", "Δ").replace("\u2206", "Δ")
          .replace("\uf073", "σ").replace("\uf070", "π")
          .replace("\uf0b4", "×").replace("\uf0ae", "->").replace("®", "->")
          .replace("\uf0ab", "⇌").replace("\uf083", "⇌").replace("\uf02d", "-"))
    # Pearson PDFs sometimes encode σ as dotless-i 'ı' (\u0131), π as 'ʌ' (\u028c), and Δ as '¨' (\u00a8)
    t = re.sub(r"ı(?=\s*bonds?\b|\s*\()", "σ", t)
    t = re.sub(r"ʌ(?=\s*bonds?\b|\s*\()", "π", t)
    t = re.sub(r"¨(?=\s*(?:at|r|c|f|hyd|lat|sol|neut|tot|sys|surr)?\s*[HGS]\b)", "Δ", t)
    # 2. Repair split lowercase 'l' in Cl, Al, mol, -ol, ln and LiAlH4
    t = re.sub(r"C\s+l(?=\b|[0-9+\-–−(\)\s]|$)", "Cl", t)
    t = re.sub(r"(?<![a-z])A\s+l(?=\s*(?:[0-9+\-–−(]|Cl|O|H|Br|I|F|S|N)|[0-9+\-–−])", "Al", t)
    t = re.sub(r"(?<=[A-Za-z])A\s+l(?=[A-Z0-9\s+\-–−(])", "Al", t)
    t = re.sub(r"\bLi\s*Al\s*H\s*4\b", "LiAlH4", t)
    t = re.sub(r"\bNa\s*BH\s*4\b", "NaBH4", t)
    t = re.sub(r"\bmo\s+l\b", "mol", t)
    t = re.sub(r"([a-z0-9\-])o\s+l\b", r"\1ol", t)
    t = re.sub(r"\bl\s+n\s+(K|k|RT)\b", r"ln \1", t)
    t = re.sub(r"\bH\s+I(?=\s*\((?:g|aq|l)\))", "HI", t)
    t = re.sub(r"\bCH\s+I\s*3\b", "CHI3", t)
    # 3. Physical / organic chemistry symbols
    t = re.sub(r"Δ\s*(at|r|c|f|hyd|lat|sol|neut)\s*H\b", r"δH\1", t)
    t = re.sub(r"Δ\s*([HGS])(?:\s*([rfcna]|hyd|lat|sol|at|neut|comb|form|tot|total|sys|system|surr|surroundings))?\b", r"δ\1\2", t)
    t = re.sub(r"\bK\s+(c|p|a|w|sp|pc|stab)\b", r"K\1", t)
    t = re.sub(r"\bpK\s+([aw])\b", r"pK\1", t)
    t = re.sub(r"\bS\s+N\s*([12])\b", r"SN\1", t)
    t = re.sub(r"\bE\s*(?:[°o⊖⦵]|d\s+)?\s*cell\b", "E°cell", t)
    t = re.sub(r"\bE\s*[°o⊖⦵]\b", "E°", t)
    t = re.sub(r"\bm\s*/\s*z\b", "m/z", t)
    t = re.sub(r"\bR\s+f\b", "Rf", t)
    t = re.sub(r"\b([MA])\s+r\b", r"\1r", t)
    t = re.sub(r"\b1\s*H\s+NMR\b", "1H NMR", t)
    t = re.sub(r"\b13\s*C\s+NMR\b", "13C NMR", t)
    t = re.sub(r"\b13\s*C\b", "13C", t)
    t = re.sub(r"\bM\s*\+\s*([12])\b", r"M+\1", t)
    t = re.sub(r"\bcm\s*[–\-−]\s*1\b", "cm-1", t)
    t = re.sub(r"\bdm\s*[–\-−]\s*3\b", "dm-3", t)
    t = re.sub(r"\bmol\s*[–\-−]\s*1\b", "mol-1", t)
    t = re.sub(r"\bC\s*=\s*C\b", "C=C", t)
    t = re.sub(r"\bC\s*=\s*O\b", "C=O", t)
    t = re.sub(r"\bC\s*-\s*(Cl|Br|I|F|OH|H)\b", r"C-\1", t)
    t = re.sub(r"\bN\s*=\s*N\b", "N=N", t)
    t = re.sub(r"\b([EZ])\s*-\s*(\d)", r"\1-\2", t)
    # 4. Protect MCQ option prefixes ('B 2 ...', 'C 3 ...') during subscript merging
    t = _CHEM_MCQ_OPT_GUARD.sub(r"\1__OPT_\2__ \3", t)
    for _ in range(2):
        t = _CHEM_SUB_RE.sub(r"\1\2", t)
    for _ in range(3):
        t = _CHEM_JOIN_RE.sub(r"\1\2", t)
    t = re.sub(r"__OPT_([ABCD])__", r"\1", t)
    return t


def norm_text(text: str) -> str:
    t = (text or "")
    # Normalize non-breaking / thin Unicode spaces and common Cambridge/Edexcel Private-Use symbol glyphs
    t = re.sub(r"[\u00a0\u2000-\u200b\u202f\u205f\u3000]", " ", t)
    t = (t.replace("\uf06d", "µ").replace("\u03bc", "µ")
          .replace("\uf0ae", "->").replace("\u2192", "->")
          .replace("\uf02b", "+").replace("\uf02d", "-").replace("\uf0b4", "×"))
    t = re.sub(r"µ\s+m\b", "µm", t)
    t = t.lower()
    t = re.sub(r"\.{3,}|…+|_+", " ", t)
    t = re.sub(r"[ \t]+", " ", t)
    for ch in "‐‑‒–—−":
        t = t.replace(ch, "-")
    t = re.sub(r"\(\s*([a-z])\s*-\s*([a-z])\s*\)", r"\1-\2", t)
    t = re.sub(r"\(\s*([ivx]{1,4})\s*\)", r"(\1)", t)           # "silicon( IV )" -> "silicon(iv)"
    t = re.sub(r"(?<![a-z])([a-z])\s+-\s+([a-z])(?![a-z])", r"\1-\2", t)
    t = t.replace("\n", " \n ")
    t = re.sub(r"\b(fig\.?|table)\s*\d+\.\d+", r"\1 x", t)
    return re.sub(r"[ \t]+", " ", t)


def strip_negations(normed: str) -> str:
    """Replace negated reference clauses with spaces so excluded topics never score positive points."""
    return _NEGATION_RE.sub(lambda m: " " * len(m.group(0)), normed)


def _kw_pattern(kw: str) -> str:
    kw = kw.lower().strip()
    if not re.search(r"[a-z0-9]", kw):
        return re.escape(kw)
    if kw.endswith("!"):
        return r"(?<![a-z0-9])" + re.escape(kw[:-1]) + r"(?:s|es)?(?![a-z0-9])"
    if len(kw) <= 3:
        return r"(?<![a-z0-9])" + re.escape(kw) + r"s?(?![a-z0-9])"
    return r"(?<![a-z0-9])" + re.escape(kw)


def _kw_regex(kw: str) -> re.Pattern:
    return re.compile(_kw_pattern(kw).replace(r"\ ", r"\s+"))


def _ml_tokens(text: str, chem: bool = False) -> list[str]:
    """Rich unigram + bigram tokens preserving formulas/symbols/short domain tokens."""
    t = strip_negations(norm_text(norm_chem_text(text) if chem else text))
    # Preserve chemical/math/bio short tokens (e.g. h2so4, co2, nh3, ph, km, atp, dna, sn1, nmr, sin, cos, tan)
    words = [w for w in re.findall(r"[a-z][a-z0-9\-]{1,}|[⇌√∠°∪∩∈]", t) if w not in _STOP and len(w) >= 2]
    feats = list(words)
    for i in range(len(words) - 1):
        if len(words[i]) >= 2 and len(words[i + 1]) >= 2:
            feats.append(f"{words[i]}_{words[i + 1]}")
    return feats


def _extract_part_marks(seg: str) -> list[int]:
    vals = []
    for a, b in _PART_MARK_RE.findall(seg):
        v = int(a or b)
        if 1 <= v <= 25:
            vals.append(v)
    return vals


def split_parts_rich(text: str) -> list[tuple[str, str, int]]:
    """Split a structured question into [(label, text, marks_est)] preserving stem context on part (a)."""
    raw = text or ""
    marks_iter = [m for m in _PART_RE.finditer(raw)]
    if len(marks_iter) < 2:
        pms = _extract_part_marks(raw)
        return [("", raw, sum(pms) if pms else 1)]
    seen, starts, labels = [], [], []
    for m in marks_iter:
        lt = m.group(1)
        if lt not in seen and (not seen or lt > seen[-1]):
            seen.append(lt)
            starts.append(m.start())
            labels.append(lt)
    if not starts:
        return [("", raw, 1)]
    starts[0] = 0
    out = []
    for i, st in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(raw)
        seg = raw[st:end]
        pms = _extract_part_marks(seg)
        out.append((labels[i], seg, sum(pms) if pms else 2))
    return out


# ---------------------------------------------------------------- Scope analysis result
@dataclass
class ScopeAnalysis:
    uid: str
    verified_topic: str
    verified_unit: str
    verified_conf: float
    in_scope: bool
    purity: float                                 # 0.0 .. 1.0 (1.0 = completely pure in-scope)
    position_ok: bool = True
    position_consistency: float = 1.0
    foreign_topics: list[str] = field(default_factory=list)
    foreign_units: list[str] = field(default_factory=list)
    future_units: list[str] = field(default_factory=list)
    part_breakdown: list[tuple[str, str, str, int, bool]] = field(default_factory=list)
    merged_multi_q: bool = False
    reasons: list[str] = field(default_factory=list)
    primary_ok: bool = True                       # the main topic is one of the picked ones
    heavy_foreign_part: bool = False              # a part of 3+ marks tests something else
    is_manual: bool = False
    narrowed_topics: bool = False


# ---------------------------------------------------------------- Base Analyzer
class BaseAnalyzer:
    """Subject-generic core engine subclassed for every subject."""

    subject_key: str = "generic"
    use_chem_norm: bool = False

    def normalize(self, text: str) -> str:
        raw = norm_chem_text(text) if self.use_chem_norm else (text or "")
        return strip_negations(norm_text(raw))

    def __init__(self, topics_data: dict, examples: list[tuple[str, str]] | None = None):
        self.data = topics_data
        self.units_list: list[dict] = topics_data.get("units", [])
        self.unit_no_of_unit: dict[str, int] = {}
        self.unit_of_topic: dict[str, str] = {}
        self.unit_no_of_topic: dict[str, int] = {}
        self.topic_index: dict[str, int] = {}
        self.years: dict[str, tuple[int, int] | None] = {}
        self.cats: dict[str, list[str] | None] = {}
        self.topics_flat: list[tuple[str, str, dict]] = []

        idx = 0
        for u_no, u in enumerate(self.units_list, 1):
            uname = u["name"]
            self.unit_no_of_unit[uname] = u_no
            for t in u["topics"]:
                tname = t["name"]
                self.topics_flat.append((uname, tname, t.get("keywords", {})))
                self.unit_of_topic[tname] = uname
                self.unit_no_of_topic[tname] = u_no
                self.topic_index[tname] = idx
                idx += 1
                yr = t.get("years") or u.get("years")
                self.years[tname] = (int(yr[0]), int(yr[1])) if yr else None
                cats = t.get("categories") or u.get("categories")
                self.cats[tname] = list(cats) if cats else None

        self.all_topics: list[str] = [t for _, t, _ in self.topics_flat]
        self.topic_set: set[str] = set(self.all_topics)

        # Cross-topic keyword document frequency -> specificity IDF multiplier
        kw_df = Counter()
        for _, _, kws in self.topics_flat:
            for k in kws:
                ks = k.lower().strip()
                if ks:
                    kw_df[ks] += 1

        # Precompile regexes + store specificity multiplier + phrase flag + fast literal pre-filter needle
        self.patterns: dict[str, list[tuple[re.Pattern, float, str, bool, str]]] = {}
        self.long_patterns: list[tuple[str, re.Pattern, float, str, str]] = []
        for _, tname, kws in self.topics_flat:
            plist = []
            for k, w in kws.items():
                ks = k.lower().strip()
                if not ks:
                    continue
                rx = _kw_regex(ks)
                df = kw_df[ks]
                idf_mult = 1.0 if df == 1 else (0.74 if df == 2 else 0.48)
                eff_w = float(w) * idf_mult
                clean_k = ks[:-1] if ks.endswith("!") else ks
                is_phrase = (" " in clean_k) or ("-" in clean_k) or (len(clean_k) >= 9)
                # Necessary literal substring (longest token in phrase -> 100% exact, 0 false negatives)
                parts_k = clean_k.split()
                needle = max(parts_k, key=len) if parts_k else clean_k
                plist.append((rx, eff_w, ks, is_phrase, needle))
                if is_phrase and eff_w >= 3.0:
                    self.long_patterns.append((tname, rx, eff_w, ks, needle))
            self.patterns[tname] = plist

        # Sort long phrases longest-first for span subsumption
        self.long_patterns.sort(key=lambda x: (-len(x[3]), -x[2]))

        # Subject-specific extra regex rules (populated by subclasses)
        self.domain_rules: list[tuple[re.Pattern, str, float, tuple[str, ...] | None]] = []
        self._init_domain_rules()

        # Hybrid ML state (trained if manually verified examples are provided)
        self.idf: dict[str, float] = {}
        self.centroids: dict[str, dict[str, float]] = {}
        self.nb_log_prob: dict[str, dict[str, float]] = {}
        self.nb_default: dict[str, float] = {}
        self.nb_counts: Counter = Counter()
        if examples:
            self._train_ml(examples)

    # What the question ASKS, which beats the things it happens to mention. First match wins.
    # (pattern, topic, where it is looked for: "mcq" = stem of a multiple-choice question, "lead" = opening of any)
    # topic "A|B" means A before the 2023 syllabus and B from 2023 on. Filled in by subject subclasses.
    _ASKS: list[tuple[re.Pattern, str, str]] = []

    def apply_asks(self, stem: str, lead: str, scores: dict[str, float], year: int | None, category: str | None):
        mcq = is_mcq(category)
        for rx, topic, where in self._ASKS:
            if (where == "mcq" and not mcq) or not rx.search(stem if mcq else lead):
                continue
            old, _, new = topic.partition("|")
            t = self._resolve_topic(new if new and year and int(year) >= 2023 else old)
            if t and not self.blocked(t, year, category):
                scores[t] = max(scores.get(t, 0.0) + 6.0, 1.3 * max(scores.values(), default=0.0))
            break

    def _init_domain_rules(self):
        """Override in subject subclasses to register high-precision domain regex rules."""
        pass

    def add_rule(self, pattern: str, topic_match: str, boost: float,
                 categories: tuple[str, ...] | None = None):
        """Register a domain rule targeting a topic by exact name or unique substring."""
        target = self._resolve_topic(topic_match)
        if target:
            self.domain_rules.append((re.compile(pattern, re.I), target, float(boost), categories))

    def _resolve_topic(self, name_or_substr: str) -> str | None:
        if name_or_substr in self.topic_set:
            return name_or_substr
        low = name_or_substr.lower()
        for t in self.all_topics:
            if low == t.lower():
                return t
        hits = [t for t in self.all_topics if low in t.lower()]
        return hits[0] if len(hits) == 1 else None

    def blocked(self, topic: str, year: int | None = None, category: str | None = None) -> bool:
        yr = self.years.get(topic)
        if year and yr and not (yr[0] <= int(year) <= yr[1]):
            return True
        cats = self.cats.get(topic)
        return bool(category and cats and category not in cats)

    # ------------------------------------------------------------ Hybrid ML (TF-IDF + Complement/Multinomial NB)
    def _train_ml(self, examples: list[tuple[str, str]]):
        by_topic: dict[str, list[Counter]] = defaultdict(list)
        for text, topic in examples:
            if topic in self.topic_set and text:
                by_topic[topic].append(Counter(_ml_tokens(text, chem=self.use_chem_norm)))
        df = Counter()
        n_docs = 0
        for docs in by_topic.values():
            for d in docs:
                df.update(d.keys())
                n_docs += 1
        if n_docs < 4:
            return
        self.idf = {w: math.log((1.0 + n_docs) / (1.0 + c)) + 1.0 for w, c in df.items()}
        vocab_size = max(len(df), 1)
        alpha = 0.35

        for topic, docs in by_topic.items():
            self.nb_counts[topic] = len(docs)
            if len(docs) < 2:
                continue
            acc = Counter()
            raw_sum = Counter()
            for d in docs:
                for w, c in d.items():
                    acc[w] += (1.0 + math.log(c)) * self.idf.get(w, 1.0)
                    raw_sum[w] += min(c, 3)
            norm = math.sqrt(sum(v * v for v in acc.values())) or 1.0
            self.centroids[topic] = {w: v / norm for w, v in acc.items()}
            if len(docs) >= 3:
                denom = sum(raw_sum.values()) + alpha * vocab_size
                self.nb_log_prob[topic] = {w: math.log((c + alpha) / denom) for w, c in raw_sum.items()}
                self.nb_default[topic] = math.log(alpha / denom)

    def ml_scores(self, text: str, year: int | None = None, category: str | None = None) -> dict[str, float]:
        """Return normalized ML scores in [0, 1] combining TF-IDF prototype cosine & discriminative NB."""
        if not self.centroids:
            return {}
        toks = _ml_tokens(text, chem=self.use_chem_norm)
        if not toks:
            return {}
        d = Counter(toks)
        vec = {w: (1.0 + math.log(c)) * self.idf.get(w, 1.0) for w, c in d.items() if w in self.idf}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0

        cos_scores = {}
        for t, cen in self.centroids.items():
            if self.blocked(t, year, category):
                continue
            cos_scores[t] = sum(v * cen.get(w, 0.0) for w, v in vec.items()) / norm

        # Discriminative Multinomial NB softmax probability (when >= 3 topics trained)
        nb_probs = {}
        active_nb = [t for t in self.nb_log_prob if not self.blocked(t, year, category)]
        if len(active_nb) >= 3:
            # Cap tokens at 60 unique informative terms so long questions don't over-saturate softmax
            top_toks = sorted(d.items(), key=lambda kv: -self.idf.get(kv[0], 0.0))[:60]
            lscores = {}
            for t in active_nb:
                lp = self.nb_log_prob[t]
                df_lp = self.nb_default[t]
                s = sum(min(c, 2) * lp.get(w, df_lp) for w, c in top_toks)
                lscores[t] = s / max(sum(min(c, 2) for _, c in top_toks), 1)
            mx = max(lscores.values())
            # Temperature scaling for calibrated probabilities
            exps = {t: math.exp(max(-30.0, (v - mx) * 5.0)) for t, v in lscores.items()}
            z = sum(exps.values()) or 1.0
            nb_probs = {t: v / z for t, v in exps.items()}

        out = {}
        for t in set(cos_scores) | set(nb_probs):
            c_s = cos_scores.get(t, 0.0)
            n_s = nb_probs.get(t, 0.0)
            out[t] = 0.60 * c_s + 0.40 * n_s
        return out

    # ------------------------------------------------------------ Phrase-subsumed Keyword + Domain Scoring
    def _split_zones(self, normed: str, category: str | None) -> tuple[str, str, str]:
        """Return (focus_text, stem_text, options_text)."""
        if is_mcq(category) and self.subject_key != "maths":
            m = _MCQ_OPT_SPLIT.search(normed)
            stem, opts = (normed[:m.start()], normed[m.start():]) if m else (normed, "")
            # Identify interrogative sentence(s) inside the stem
            q_sents = " ".join(m2.group(1) for m2 in _QUESTION_SENT_RE.finditer(stem))
            focus = q_sents if len(q_sents) >= 12 else stem[:320]
            return focus, stem, opts
        # Structured question: opening lead + interrogative prompts
        q_sents = " ".join(m2.group(1) for m2 in _QUESTION_SENT_RE.finditer(normed))
        focus = (normed[:320] + " " + q_sents).strip()
        return focus, normed, ""

    def score_text(self, text: str, year: int | None = None, category: str | None = None,
                   qnum: int | None = None, explain: bool = False):
        """Compute raw topic evidence scores using negation masking, phrase subsumption, IDF, and domain rules."""
        normed = self.normalize(text)
        focus, stem, opts = self._split_zones(normed, category)

        # 1. Span subsumption: claim spans matched by high-specificity multi-word phrases
        claimed: list[tuple[int, int, str]] = []
        for tname, rx, eff_w, _, needle in self.long_patterns:
            if needle not in stem or self.blocked(tname, year, category):
                continue
            for m in rx.finditer(stem):
                claimed.append((m.start(), m.end(), tname))

        def _is_subsumed(start: int, end: int, owner_topic: str) -> bool:
            for cs, ce, ct in claimed:
                if ct != owner_topic and cs <= start and end <= ce and (ce - cs) > (end - start):
                    return True
            return False

        scores: dict[str, float] = {}
        why: dict[str, list[str]] = {}
        for tname in self.all_topics:
            if self.blocked(tname, year, category):
                scores[tname] = 0.0
                continue
            s = 0.0
            for rx, eff_w, kw, is_phrase, needle in self.patterns.get(tname, ()):
                in_stem = needle in stem
                in_opts = bool(opts) and (needle in opts)
                if not in_stem and not in_opts:
                    continue
                # Count non-subsumed hits in stem
                stem_hits = 0.0
                if in_stem:
                    for m in rx.finditer(stem):
                        if not is_phrase and claimed and _is_subsumed(m.start(), m.end(), tname):
                            stem_hits += 0.10
                        else:
                            stem_hits += 1.0
                        if stem_hits >= 3.0:
                            break
                opt_hits = min(len(rx.findall(opts)), 3) if in_opts else 0
                if stem_hits > 0 or opt_hits > 0:
                    s += eff_w * (min(stem_hits, 3.0) + 0.28 * opt_hits)
                    # Focus bonus (interrogative sentence / opening stem)
                    if needle in focus:
                        fm = rx.search(focus)
                        if fm and (is_phrase or not claimed or not _is_subsumed(fm.start(), fm.end(), tname)):
                            s += (1.15 if is_mcq(category) else 0.85) * eff_w
                    if explain:
                        why.setdefault(tname, []).append(kw)
            scores[tname] = s

        # 2. Apply registered subject domain regex rules
        for rx, target, boost, cats in self.domain_rules:
            if cats and category and category not in cats:
                continue
            if self.blocked(target, year, category):
                continue
            hits = len(rx.findall(stem))
            if hits:
                s_add = boost * min(hits, 2)
                if rx.search(focus):
                    s_add += 0.6 * boost
                scores[target] = scores.get(target, 0.0) + s_add
                if explain:
                    why.setdefault(target, []).append(f"[rule:{rx.pattern[:28]}]")
            elif opts and rx.search(opts):
                scores[target] = scores.get(target, 0.0) + 0.30 * boost

        # 3. Subject-specific disambiguation hook
        self.domain_adjust(normed, focus, stem, opts, scores, year, category, qnum)

        # Ensure blocked topics stay 0 and floor at 0
        for t in list(scores):
            if self.blocked(t, year, category) or scores[t] < 0:
                scores[t] = 0.0

        return (scores, why) if explain else scores

    def domain_adjust(self, normed: str, focus: str, stem: str, opts: str,
                      scores: dict[str, float], year: int | None, category: str | None, qnum: int | None):
        """Override in subclasses for contextual disambiguation (e.g. 'water potential' vs 'transpiration')."""
        pass

    def fused_scores(self, text: str, year: int | None = None, category: str | None = None,
                     qnum: int | None = None) -> tuple[dict[str, float], dict[str, float]]:
        """Fuse keyword/domain evidence + hybrid ML into normalized scores. Returns (fused, raw_kw)."""
        kw = self.score_text(text, year=year, category=category, qnum=qnum)
        top = max(kw.values()) if kw else 0.0
        # Soft saturation prevents a tiny 1.5-weight noise match from looking like a 1.0 normalized score!
        scale = max(top, 5.0)
        combined = {t: (s / scale if s > 0 else 0.0) for t, s in kw.items()}

        if self.centroids:
            ml = self.ml_scores(text, year=year, category=category)
            # Stronger ML weight when keyword score is modest/ambiguous; gentler when keywords are decisive
            ml_w = 1.65 if top < 14.0 else 1.15
            for t, s in ml.items():
                if not self.blocked(t, year, category):
                    combined[t] = combined.get(t, 0.0) + ml_w * s
        return combined, kw

    def predict(self, text: str, year: int | None = None, category: str | None = None,
                qnum: int | None = None) -> tuple[str, float, list[str]]:
        combined, kw = self.fused_scores(text, year=year, category=category, qnum=qnum)
        ranked = sorted(combined.items(), key=lambda kv: -kv[1])
        if not ranked or ranked[0][1] <= 0.04:
            return UNCLASSIFIED, 0.0, []
        best, b = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0.0
        # Confidence combines separation margin AND absolute evidence strength
        margin = (b - second) / b if b > 0 else 0.0
        strength = min(1.0, (kw.get(best, 0.0) / 10.0) + (0.45 if self.centroids and b > 0.6 else 0.0))
        conf = round(max(0.0, min(1.0, margin * (0.45 + 0.55 * strength))), 2)
        return best, conf, [t for t, _ in ranked[:3]]

    # ------------------------------------------------------------ Paper-level Structural Viterbi Decoding
    def syllabus_rank_map(self, year: int | None, category: str | None) -> dict[str, int] | None:
        """Return {topic: monotonic_syllabus_rank} if this paper type follows syllabus order, else None."""
        return None

    def viterbi_segments(self, questions: list[dict], year: int | None, category: str | None) -> list[list[dict]]:
        """Split a paper's sorted questions into monotonic segments (usually 1; 2 for 9701 P1 <=2021)."""
        return [questions]

    def decode_paper(self, paper_questions: list[dict], year: int | None = None,
                     category: str | None = None) -> dict[str, dict]:
        """Decode all questions of one paper jointly using paper-level structure (Viterbi / block DP).

        Returns {uid: {'topic': str, 'conf': float, 'raw_topic': str, 'pos_consistency': float,
                       'fused': dict, 'kw': dict}}.
        """
        if not paper_questions:
            return {}
        ordered = sorted(paper_questions, key=lambda q: int(q.get("qnum") or 0))
        yr = year or int(ordered[0].get("year") or 0) or None
        cat = category or ordered[0].get("category")

        # Compute per-question fused + raw scores first
        per_q: dict[str, tuple[dict[str, float], dict[str, float]]] = {}
        results: dict[str, dict] = {}
        for q in ordered:
            fused, kw = self.fused_scores(q.get("text") or "", year=yr, category=cat, qnum=q.get("qnum"))
            per_q[q["uid"]] = (fused, kw)
            ranked = sorted(fused.items(), key=lambda kv: -kv[1])
            raw_t = ranked[0][0] if ranked and ranked[0][1] > 0.04 else UNCLASSIFIED
            b = ranked[0][1] if ranked else 0.0
            s2 = ranked[1][1] if len(ranked) > 1 else 0.0
            margin = (b - s2) / b if b > 0 else 0.0
            strength = min(1.0, (kw.get(raw_t, 0.0) / 10.0) + (0.45 if self.centroids and b > 0.6 else 0.0))
            conf = round(max(0.0, min(1.0, margin * (0.45 + 0.55 * strength))), 2)
            results[q["uid"]] = {
                "topic": raw_t, "conf": conf, "raw_topic": raw_t,
                "pos_consistency": 1.0, "fused": fused, "kw": kw,
            }

        rank_map = self.syllabus_rank_map(yr, cat)
        if not rank_map or len(ordered) < 5:
            return results

        # Run monotonic Viterbi decoding on each monotonic segment
        for seg in self.viterbi_segments(ordered, yr, cat):
            if len(seg) < 4:
                continue
            self._viterbi_segment(seg, per_q, rank_map, yr, cat, results)
        return results

    def viterbi_prior(self, topic: str, r_frac: float, q_frac: float,
                      yr: int | None, cat: str | None) -> float:
        """Expected-position Gaussian prior in paper order (overridable per subject)."""
        dist = r_frac - q_frac
        return 0.55 * math.exp(-0.5 * (dist / 0.24) ** 2)

    def viterbi_transition(self, prev_topic: str, cur_topic: str,
                           rp: int, rc: int, up: int, uc: int,
                           yr: int | None, cat: str | None) -> float:
        """Log-transition score from prev_topic to cur_topic (overridable per subject)."""
        d = rc - rp
        if d == 0:
            return 0.0
        if d == 1:
            return -0.06
        if d > 1:
            return -0.14 - 0.07 * (d - 1)
        # Backward step! Mild if within same unit (adjacent sub-topics swapped), capped across units so a
        # genuine out-of-order MCQ isn't forced into a 0-keyword chapter
        ad = abs(d)
        if uc == up and ad <= 2:
            return -0.35 * ad
        return max(-2.6, -1.15 - 0.25 * ad)

    def _viterbi_segment(self, seg: list[dict], per_q: dict, rank_map: dict[str, int],
                         yr: int | None, cat: str | None, results: dict[str, dict]):
        states = [t for t in self.all_topics if t in rank_map and not self.blocked(t, yr, cat)]
        if len(states) < 2:
            return
        n_q = len(seg)
        ranks = [rank_map[t] for t in states]
        min_r, max_r = min(ranks), max(ranks)
        span_r = max(max_r - min_r, 1)
        # Group rank by unit too so jumping within the same unit is gentler than jumping across units
        unit_ranks = [self.unit_no_of_topic.get(t, 0) for t in states]

        # Build emission matrix [n_q][n_states]
        emissions: list[list[float]] = []
        for idx, q in enumerate(seg):
            fused, kw = per_q[q["uid"]]
            q_frac = idx / max(n_q - 1, 1)
            mx_f = max((fused.get(t, 0.0) for t in states), default=0.0)
            row_e = []
            for s_i, t in enumerate(states):
                # Relative content emission (0 .. 3.4): strongly rewards decisive content match
                val = fused.get(t, 0.0)
                if mx_f > 0.05:
                    rel = val / mx_f
                    # Scale amplitude by absolute certainty (decisive match has up to 3.4 emission vs weak 1.2)
                    amp = min(3.4, 1.0 + 1.8 * min(mx_f, 1.4))
                    e_content = amp * (rel ** 1.15)
                else:
                    e_content = 0.0
                r_frac = (ranks[s_i] - min_r) / span_r
                e_prior = self.viterbi_prior(t, r_frac, q_frac, yr, cat)
                # Manual anchor: if user already manually checked this question, anchor it strongly!
                e_manual = 5.0 if (q.get("topic_manual") and q.get("topic") == t) else 0.0
                row_e.append(e_content + e_prior + e_manual)
            emissions.append(row_e)

        n_s = len(states)
        dp = [[-1e9] * n_s for _ in range(n_q)]
        back = [[0] * n_s for _ in range(n_q)]
        for s_i in range(n_s):
            dp[0][s_i] = emissions[0][s_i]

        # Precompute transition matrix T[prev][cur]
        trans = [[0.0] * n_s for _ in range(n_s)]
        for p_i in range(n_s):
            rp, up = ranks[p_i], unit_ranks[p_i]
            tp = states[p_i]
            for c_i in range(n_s):
                trans[p_i][c_i] = self.viterbi_transition(
                    tp, states[c_i], rp, ranks[c_i], up, unit_ranks[c_i], yr, cat
                )

        for i in range(1, n_q):
            prev_dp = dp[i - 1]
            cur_e = emissions[i]
            cur_dp = dp[i]
            cur_bk = back[i]
            for c_i in range(n_s):
                best_v = -1e18
                best_p = 0
                ec = cur_e[c_i]
                for p_i in range(n_s):
                    v = prev_dp[p_i] + trans[p_i][c_i] + ec
                    if v > best_v:
                        best_v = v
                        best_p = p_i
                cur_dp[c_i] = best_v
                cur_bk[c_i] = best_p

        # Backtrack optimal path
        path = [0] * n_q
        path[-1] = max(range(n_s), key=lambda s_i: dp[-1][s_i])
        for i in range(n_q - 2, -1, -1):
            path[i] = back[i + 1][path[i + 1]]

        # Update decoded topic, boosted confidence, and positional consistency
        for i, q in enumerate(seg):
            uid = q["uid"]
            chosen_idx = path[i]
            chosen_t = states[chosen_idx]
            res = results[uid]
            fused, kw = res["fused"], res["kw"]

            # Neighbor consistency: does chosen_t sit monotonically between neighbors?
            r_cur = ranks[chosen_idx]
            r_prev = ranks[path[i - 1]] if i > 0 else r_cur
            r_next = ranks[path[i + 1]] if i + 1 < n_q else r_cur
            mono_ok = (r_prev <= r_cur <= r_next)

            # Check whether raw_topic agreed with Viterbi or was corrected
            raw_t = res["raw_topic"]
            if raw_t == chosen_t:
                # Agreement between text AND paper position -> boost confidence!
                new_conf = min(0.99, round(res["conf"] + (0.28 if mono_ok else 0.12), 2))
                pos_cons = 1.0 if mono_ok else 0.75
                res["topic"] = chosen_t
                res["conf"] = new_conf
                res["pos_consistency"] = pos_cons
            else:
                # Safeguard: NEVER let Viterbi bulldoze a decisive content match into a 0-evidence chapter
                # (happens when an exam paper places a single question out of strict syllabus order)
                raw_kw = kw.get(raw_t, 0.0) if raw_t != UNCLASSIFIED else 0.0
                ch_kw = kw.get(chosen_t, 0.0)
                raw_f = fused.get(raw_t, 0.0) if raw_t != UNCLASSIFIED else 0.0
                ch_f = fused.get(chosen_t, 0.0)
                if (raw_t != UNCLASSIFIED and raw_kw >= 6.0 and res["conf"] >= 0.40
                        and ch_kw < 2.5 and ch_f < 0.25 * max(raw_f, 1e-6)):
                    res["pos_consistency"] = 0.70
                    continue
                # Viterbi corrected an ambiguous / tied / diagram-only question!
                mx = max(fused.values(), default=0.0) or 1.0
                rel_sup = ch_f / mx
                new_conf = round(max(0.38, min(0.92, 0.45 + 0.45 * rel_sup)), 2)
                pos_cons = 0.92 if mono_ok else 0.65
                res["topic"] = chosen_t
                res["conf"] = new_conf
                res["pos_consistency"] = pos_cons

    # ------------------------------------------------------------ Secondary Topics & Deep Scope Purity
    def secondary_topics(self, text: str, main: str, year: int | None = None,
                         category: str | None = "theory", max_n: int = 3) -> list[str]:
        """Detect other syllabus topics genuinely required by a question (much sharper than raw keywords)."""
        found: dict[str, float] = {}

        def _ok(t: str) -> bool:
            return t != main and t != UNCLASSIFIED and not self.blocked(t, year, category)

        if is_mcq(category):
            sc = self.score_text(text, year=year, category=category)
            top = sc.get(main, 0.0) or max(sc.values(), default=0.0)
            for t, v in sorted(sc.items(), key=lambda kv: -kv[1]):
                if _ok(t) and v >= 14.0 and v >= 0.82 * top:
                    found[t] = v
        else:
            for _, ptxt, _ in split_parts_rich(text):
                sc = self.score_text(ptxt, year=year, category=category)
                ranked = [(t, v) for t, v in sorted(sc.items(), key=lambda kv: -kv[1]) if _ok(t) or t == main]
                if not ranked or ranked[0][1] < 9.0:
                    continue
                best_v = ranked[0][1]
                main_v = sc.get(main, 0.0)
                for rank_i, (t, v) in enumerate(ranked[:3]):
                    if t == main:
                        continue
                    part_winner = (rank_i == 0 and v >= 9.0 and main_v < 0.55 * v)
                    strong_co = (rank_i > 0 and v >= 14.0 and v >= 0.45 * best_v)
                    if part_winner or strong_co:
                        found[t] = max(found.get(t, 0.0), v)
        best = sorted(found, key=lambda t: -found[t])[:max_n]
        return sorted(best, key=lambda t: self.topic_index.get(t, 999))

    def analyze_scope(self, q: dict, allowed_topics: set[str], allowed_units: set[str],
                      decoded: dict | None = None, strictness: str = "strict",
                      min_conf: float = 0.22, narrowed_topics: bool = False) -> ScopeAnalysis:
        """Deeply verify whether question `q` truly stays inside the user's chosen units/topics."""
        uid = q["uid"]
        text = q.get("text") or ""
        yr = q.get("year")
        cat = q.get("category")
        is_manual = bool(q.get("topic_manual"))
        max_sel_uno = max((self.unit_no_of_unit.get(u, 0) for u in allowed_units), default=99)

        # 1. Determine verified primary topic
        if decoded is not None:
            v_topic = decoded["topic"]
            v_conf = decoded["conf"]
            pos_cons = decoded.get("pos_consistency", 1.0)
            fused = decoded["fused"]
            kw = decoded["kw"]
        else:
            # Compute fused scores once (predict() would call fused_scores a second time).
            pos_cons = 1.0
            fused, kw = self.fused_scores(text, year=yr, category=cat, qnum=q.get("qnum"))
            ranked = sorted(fused.items(), key=lambda kv: -kv[1])
            if not ranked or ranked[0][1] <= 0.04:
                v_topic, v_conf = UNCLASSIFIED, 0.0
            else:
                v_topic, b = ranked[0]
                second = ranked[1][1] if len(ranked) > 1 else 0.0
                margin = (b - second) / b if b > 0 else 0.0
                strength = min(1.0, (kw.get(v_topic, 0.0) / 10.0) + (0.45 if self.centroids and b > 0.6 else 0.0))
                v_conf = round(max(0.0, min(1.0, margin * (0.45 + 0.55 * strength))), 2)

        # Respect human-verified topic for primary assignment, while still running part-level contamination checks
        if is_manual and q.get("topic") in self.topic_set:
            eff_topic = q["topic"]
            eff_conf = max(v_conf, 0.90)
        else:
            eff_topic = v_topic
            eff_conf = v_conf

        eff_unit = self.unit_of_topic.get(eff_topic, "")
        merged_multi = (not is_mcq(cat)) and (len(_TOTAL_MULTI_RE.findall(text)) > 1)
        reasons: list[str] = []

        # Primary out-of-scope check (catches misclassified DB rows immediately!)
        primary_ok = (eff_topic in allowed_topics) and (eff_unit in allowed_units)
        if not primary_ok:
            if q.get("topic") in allowed_topics:
                reasons.append(f"re-analyzed as '{eff_topic}' ({eff_unit}), outside selected chapters")
            else:
                reasons.append(f"primary topic '{eff_topic}' is outside selected chapters")

        # 2. Check `also_topics` AND part-by-part breakdown for foreign units/topics
        foreign_topics: list[str] = []
        foreign_units: list[str] = []
        part_breakdown: list[tuple[str, str, str, int, bool]] = []
        in_scope_marks = 0
        total_part_marks = 0

        # Gather secondary topics (recomputed cleanly if not manually edited)
        if q.get("also_manual"):
            also_list = [t for t in (q.get("also_topics") or []) if t in self.topic_set]
        else:
            also_list = self.secondary_topics(text, eff_topic, year=yr, category=cat)
            # Also inspect stored also_topics ONLY if they have real keyword evidence in text
            for st in (q.get("also_topics") or []):
                if st in self.topic_set and st not in also_list and st != eff_topic:
                    if kw.get(st, 0.0) >= 12.0:
                        also_list.append(st)

        def _is_foreign(t: str) -> bool:
            if t == UNCLASSIFIED or t not in self.topic_set:
                return False
            u = self.unit_of_topic.get(t, "")
            if narrowed_topics:
                return t not in allowed_topics
            return u not in allowed_units

        for at in also_list:
            if _is_foreign(at):
                if at not in foreign_topics:
                    foreign_topics.append(at)
                au = self.unit_of_topic.get(at, "")
                if au and au not in allowed_units and au not in foreign_units:
                    foreign_units.append(au)

        # Part-by-part decomposition for structured questions
        heavy_foreign_part = False
        if not is_mcq(cat):
            parts = split_parts_rich(text)
            for label, ptxt, pmarks in parts:
                psc = self.score_text(ptxt, year=yr, category=cat)
                ranked = sorted(((t, v) for t, v in psc.items() if v > 0), key=lambda kv: -kv[1])
                if not ranked or ranked[0][1] < 5.0:
                    # Neutral/context continuation part inherits primary topic
                    pt, pu, pok = eff_topic, eff_unit, primary_ok
                else:
                    pt, pv = ranked[0]
                    pu = self.unit_of_topic.get(pt, "")
                    best_allowed_v = max((psc.get(t, 0.0) for t in allowed_topics), default=0.0)
                    # Strict verification: a part whose leading topic is outside the picked
                    # chapters/topics with real evidence (>= 6 points) is foreign. Also catch a
                    # mixed part where a foreign topic is a strong co-winner (>= 60% of top).
                    foreign_pair = None
                    if _is_foreign(pt) and pv >= 6.0 and pv >= 1.05 * max(best_allowed_v, 1.0):
                        foreign_pair = (pt, pv)
                    else:
                        for ft, fv in ranked:
                            if _is_foreign(ft) and fv >= 9.0 and pv > 0 and fv >= 0.60 * pv:
                                foreign_pair = (ft, fv)
                                break
                    if foreign_pair is not None:
                        fpt, _fv = foreign_pair
                        fpu = self.unit_of_topic.get(fpt, "")
                        pok = False
                        if fpt not in foreign_topics:
                            foreign_topics.append(fpt)
                        if fpu and fpu not in allowed_units and fpu not in foreign_units:
                            foreign_units.append(fpu)
                        if pmarks >= 3:
                            heavy_foreign_part = True
                        if _is_foreign(pt):
                            pt, pu = fpt, fpu
                        else:
                            pt, pu = eff_topic, eff_unit
                    elif _is_foreign(pt):
                        # Weak foreign noise (below threshold): keep as neutral continuation
                        pok = True
                        pt, pu = eff_topic, eff_unit
                    else:
                        pok = True
                part_breakdown.append((label or "all", pt, pu, pmarks, pok))
                total_part_marks += pmarks
                if pok:
                    in_scope_marks += pmarks
        else:
            # For MCQs: check whether a strong foreign rival dominates the question stem
            best_allowed = max((fused.get(t, 0.0) for t in allowed_topics), default=0.0)
            best_foreign_pair = max(
                ((fused.get(t, 0.0), t) for t in self.all_topics if _is_foreign(t) and not self.blocked(t, yr, cat)),
                default=(0.0, ""),
            )
            if best_foreign_pair[0] > 0 and best_foreign_pair[0] >= 1.15 * max(best_allowed, 0.05) and not is_manual:
                ft = best_foreign_pair[1]
                fu = self.unit_of_topic.get(ft, "")
                if ft not in foreign_topics:
                    foreign_topics.append(ft)
                if fu and fu not in allowed_units and fu not in foreign_units:
                    foreign_units.append(fu)
            in_scope_marks = 1 if (primary_ok and not foreign_topics) else 0
            total_part_marks = 1

        # Identify future (not-yet-taught) units
        future_units = [u for u in foreign_units if self.unit_no_of_unit.get(u, 0) > max_sel_uno]

        # 3. Compute overall purity score [0, 1]
        if not primary_ok:
            purity = 0.0
        else:
            allowed_sig = sum(v for t, v in kw.items() if t in allowed_topics)
            foreign_sig = sum(v for t, v in kw.items() if _is_foreign(t))
            sig_ratio = allowed_sig / (allowed_sig + foreign_sig) if (allowed_sig + foreign_sig) > 0 else 0.75
            part_ratio = in_scope_marks / max(total_part_marks, 1)
            purity = round(max(0.0, min(1.0, 0.55 * part_ratio + 0.30 * sig_ratio + 0.15 * pos_cons)), 3)
            if foreign_units:
                purity = min(purity, 0.78 if not heavy_foreign_part else 0.55)
            if future_units:
                purity = min(purity, 0.50)

        sc = ScopeAnalysis(
            uid=uid,
            verified_topic=eff_topic,
            verified_unit=eff_unit,
            verified_conf=eff_conf,
            in_scope=False,
            purity=purity,
            position_ok=(pos_cons >= 0.70),
            position_consistency=pos_cons,
            foreign_topics=foreign_topics,
            foreign_units=foreign_units,
            future_units=future_units,
            part_breakdown=part_breakdown,
            merged_multi_q=merged_multi,
            primary_ok=primary_ok,
            heavy_foreign_part=heavy_foreign_part,
            is_manual=is_manual,
            narrowed_topics=narrowed_topics,
        )
        # 4. Strictness gating
        sc.in_scope, why = self.gate(sc, strictness, min_conf)
        sc.reasons = reasons + why
        return sc

    @staticmethod
    def gate(sc: ScopeAnalysis, strictness: str, min_conf: float = 0.22) -> tuple[bool, list[str]]:
        """(in scope?, reasons) for a chapter precision. Uses only the finished analysis, so asking what
        another precision would allow costs nothing."""
        if sc.merged_multi_q and strictness in ("strict", "balanced"):
            return False, ["multiple questions merged in PDF extraction"]
        if not sc.primary_ok:
            return False, []
        conf, pos = sc.verified_conf, sc.position_consistency
        why = ""
        if strictness == "strict":
            if sc.foreign_units:
                why = f"also tests unselected unit(s): {', '.join(sc.foreign_units)}"
            elif sc.narrowed_topics and sc.foreign_topics:
                why = f"also tests unselected topic(s): {', '.join(sc.foreign_topics)}"
            elif conf < min_conf and not sc.is_manual and pos < 0.85:
                why = f"low classification confidence ({conf:.2f})"
        elif strictness == "balanced":
            if sc.future_units:
                why = f"tests later untaught unit(s): {', '.join(sc.future_units)}"
            elif sc.heavy_foreign_part:
                why = f"contains a >=3-mark part from {', '.join(sc.foreign_units)}"
            elif sc.purity < 0.70:
                why = f"low chapter purity ({int(sc.purity * 100)}%)"
            elif conf < max(0.12, min_conf - 0.08) and not sc.is_manual and pos < 0.80:
                why = f"ambiguous topic ({conf:.2f})"
        elif strictness == "broad":
            if conf < 0.10 and not sc.is_manual and pos < 0.70:
                why = "unverified ambiguous classification"
        return (not why), ([why] if why else [])


# ========================================================================
# 1. CAMBRIDGE AS & A LEVEL BIOLOGY (9700)
# ========================================================================
class BioAAnalyzer(BaseAnalyzer):
    subject_key = "bio_a"

    def _init_domain_rules(self):
        # Unit 1: Cell structure
        self.add_rule(r"\b(?:eyepiece\s+graticule|stage\s+micrometer|magnification|resolution|light\s+microscope|electron\s+microscope|electron\s+micrograph|actual\s+(?:maximum\s+)?(?:length|diameter|size))\b",
                      "The microscope in cell studies", 6.5)
        self.add_rule(r"\b(?:golgi|rough\s+endoplasmic|smooth\s+endoplasmic|mitochondri|chloroplast|ribosome|lysosome|centriole|plasmodesmata|tonoplast|prokaryot|eukaryot|70s|80s|peptidoglycan\s+cell\s+wall)\b",
                      "Cells as the basic units of living organisms", 5.0)
        # Unit 2: Biological molecules
        self.add_rule(r"\b(?:benedict|biuret|emulsion\s+test|iodine\s+in\s+potassium\s+iodide|reducing\s+sugar|non-reducing\s+sugar|brick-red|lilac|purple\s+colour)\b",
                      "Testing for biological molecules", 7.0)
        self.add_rule(r"\b(?:glycosidic|amylose|amylopectin|glycogen|cellulose|triglyceride|ester\s+bond|fatty\s+acid|glycerol|monosaccharide|disaccharide|polysaccharide|fructose|alpha-glucose|beta-glucose|α-glucose|β-glucose|oil\s*\(liquid\))\b",
                      "Carbohydrates and lipids", 6.5)
        self.add_rule(r"\b(?:peptide\s+bond|polypeptide|primary\s+structure|secondary\s+structure|tertiary\s+structure|quaternary\s+structure|alpha-helix|beta-pleated|disulfide|collagen\s+triple|globular\s+protein|fibrous\s+protein)\b",
                      "Proteins", 6.0)
        self.add_rule(r"\b(?:specific\s+heat\s+capacity|latent\s+heat\s+of\s+vaporisation|hydrogen\s+bond(?:s|ing)?\s+between\s+water|polar\s+solvent|cohesion\s+between\s+water)\b",
                      "Water", 7.0)
        # Unit 3: Enzymes
        self.add_rule(r"\b(?:lock-and-key|lock\s+and\s+key|induced-fit|induced\s+fit|active\s+site|enzyme-substrate|activation\s+energy|catalase|amylase|protease|lipase|sucrase|lysozyme)\b",
                      "Mode of action of enzymes", 6.5)
        self.add_rule(r"\b(?:competitive\s+inhibit|non-competitive\s+inhibit|michaelis|v\s*max|k\s*m\b|immobilised\s+enzyme|alginate\s+bead|optimum\s+(?:ph|temperature)|denatur)\b",
                      "Factors that affect enzyme action", 6.5)
        # Unit 4: Membranes
        self.add_rule(r"\b(?:fluid\s+mosaic|phospholipid\s+bilayer|bilayer|cell\s+surface\s+membrane|cholesterol|glycoprotein|glycolipid|channel\s+protein|carrier\s+protein|cell\s+signalling)\b",
                      "Fluid mosaic membranes", 6.5)
        self.add_rule(r"\b(?:osmosis|water\s+potential|plasmolys|incipient\s+plasmolysis|turgid|flaccid|crenat|haemolys|facilitated\s+diffusion|active\s+transport|endocytosis|exocytosis|phagocytosis\s+across)\b",
                      "Movement into and out of cells", 6.5)
        # Unit 5: Mitosis
        self.add_rule(r"\b(?:interphase|g1\s+phase|s\s+phase|g2\s+phase|telomer(?:e|ase)|stem\s+cell|tumour|carcinogen|mitotic\s+index|centromere|sister\s+chromatid)\b",
                      "Replication and division of nuclei and cells", 7.0)
        self.add_rule(r"\b(?:prophase|metaphase|anaphase|telophase|cytokinesis|spindle\s+fibre|metaphase\s+plate|nuclear\s+envelope\s+breaks)\b",
                      "Chromosome behaviour in mitosis", 7.0)
        # Unit 6: Nucleic acids & protein synthesis
        self.add_rule(r"\b(?:semi-conservative|dna\s+polymerase|dna\s+helicase|dna\s+ligase|okazaki|leading\s+strand|lagging\s+strand|purine|pyrimidine|phosphodiester|deoxyribose|adenine.*thymine|complementary\s+base\s+pair|structure\s+of\s+a\s+piece\s+of\s+dna)\b",
                      "Structure of nucleic acids and replication of DNA", 7.0)
        self.add_rule(r"\b(?:transcription|translation|mrna|trna|anticodon|codon|intron|exon|splicing|rna\s+polymerase|frameshift|substitution\s+mutation|triplet\s+code)\b",
                      "Protein synthesis", 7.0)
        # Unit 7: Transport in plants
        self.add_rule(r"\b(?:xylem\s+vessel|phloem\s+sieve|sieve\s+tube|companion\s+cell|plasmodesmata.*sieve|vascular\s+bundle|casparian\s+strip|endodermis|lignin|bordered\s+pit|dicotyledonous)\b",
                      "Structure of transport tissues", 7.0)
        self.add_rule(r"\b(?:transpiration|xerophyt|potometer|cohesion-tension|apoplast|symplast|mass\s+flow|translocation|source(?:s)?\s+(?:and|or)\s+sink(?:s)?|source\s+cell\s+into|transfer\s+of\s+assimilates|sucrose\s+loading|proton\s+pump.*companion|diameter\s+of\s+a\s+tree\s+trunk|rate\s+of\s+water\s+(?:absorption|loss))\b",
                      "Transport mechanisms", 7.5)
        # Unit 8: Transport in mammals
        self.add_rule(r"\b(?:artery|arteries|arteriole|vein|venule|capillary|capillaries|endothelium|tunica|tissue\s+fluid|hydrostatic\s+pressure|oncotic|lymphatic|\blymph\b|double\s+circulation|pulmonary\s+artery|aorta|vena\s+cava)\b",
                      "The circulatory system", 7.0)
        self.add_rule(r"\b(?:haemoglobin|oxyhaemoglobin|bohr\s+shift|dissociation\s+curve|carbonic\s+anhydrase|chloride\s+shift|carbaminohaemoglobin|hydrogencarbonate|fetal\s+haemoglobin|myoglobin|partial\s+pressure\s+of\s+oxygen|hbo\s*8|hhb|hco\s*3)\b",
                      "Transport of oxygen and carbon dioxide", 7.5)
        self.add_rule(r"\b(?:cardiac\s+cycle|sinoatrial|atrioventricular|purkyne|purkinje|bundle\s+of\s+his|ventricular\s+systole|atrial\s+systole|diastole|semilunar\s+valve|bicuspid|tricuspid|electrocardiogram)\b",
                      "The heart", 7.5)
        # Unit 9: Gas exchange
        self.add_rule(r"\b(?:alveol|trachea|bronch|ciliated\s+epithelium|goblet\s+cell|mucus|cartilage\s+ring|squamous\s+epithelium|surfactant|elastic\s+fibres.*alveol|spirometer|gas\s+exchange\s+surface)\b",
                      "The gas exchange system", 7.5)
        # Unit 10: Infectious diseases
        self.add_rule(r"\b(?:infectious\s+disease|cholera|vibrio|malaria|plasmodium|anopheles|tuberculosis|mycobacterium|hiv|aids|retrovirus|measles|smallpox|pathogen.*transmi)\b",
                      "Infectious diseases", 7.5)
        self.add_rule(r"\b(?:antibiotic|penicillin|mrsa|antibiotic\s+resistance|peptidoglycan.*cross-link|cell\s+wall\s+synthesis.*bacter|vertical\s+transmission.*resist|horizontal\s+transmission)\b",
                      "Antibiotics", 8.0)
        # Unit 11: Immunity
        self.add_rule(r"\b(?:phagocyte|neutrophil|macrophage|monocyte|b-lymphocyte|t-lymphocyte|t-helper|t-killer|plasma\s+cell|memory\s+cell|clonal\s+selection|clonal\s+expansion|phagosome|antigen-presenting)\b",
                      "The immune system", 7.5)
        self.add_rule(r"\b(?:antibod|immunoglobulin|monoclonal|hybridoma|vaccin|active\s+immunity|passive\s+immunity|herd\s+immunity|antigenic\s+variation|primary\s+immune\s+response|secondary\s+immune\s+response)\b",
                      "Antibodies and vaccination", 7.5)
        # A2 Units 12-19
        self.add_rule(r"\b(?:respiratory\s+quotient|\brq\b|respiratory\s+substrate|energy\s+currency)\b", "Energy", 7.0, ("a2", "pae"))
        self.add_rule(r"\b(?:glycolysis|link\s+reaction|krebs\s+cycle|oxidative\s+phosphorylation|chemiosmosis|cristae|substrate-level|pyruvate|acetyl\s+coa|lactate\s+fermentation|ethanol\s+fermentation)\b",
                      "Respiration", 7.5, ("a2", "pae"))
        self.add_rule(r"\b(?:calvin\s+cycle|rubisco|light-dependent|light-independent|photosystem|photophosphorylation|cyclic\s+photophosphorylation|thylakoid|stroma|grana|chlorophyll|dcPIP|hill\s+reaction)\b",
                      "Photosynthesis as an energy transfer process", 7.5, ("a2", "pae"))
        self.add_rule(r"\b(?:nephron|ultrafiltration|bowman|glomerulus|loop\s+of\s+henle|collecting\s+duct|\badh\b|antidiuretic|osmoregulation|islets\s+of\s+langerhans|insulin|glucagon|glycogenesis|glycogenolysis|biosensor|dipstick)\b",
                      "Homeostasis in mammals", 7.5, ("a2", "pae"))
        self.add_rule(r"\b(?:abscisic\s+acid|\baba\b|guard\s+cell.*(?:potassium|aba|stomatal\s+closure))\b",
                      "Homeostasis in plants", 7.5, ("a2", "pae"))
        self.add_rule(r"\b(?:action\s+potential|resting\s+potential|depolarisation|repolarisation|saltatory|nodes\s+of\s+ranvier|synapse|acetylcholine|cholinergic|neuromuscular|sarcomere|actin|myosin|troponin|tropomyosin|sliding\s+filament)\b",
                      "Control and coordination in mammals", 7.5, ("a2", "pae"))
        self.add_rule(r"\b(?:auxin|\biaa\b|gibberellin|venus\s+fly\s+trap|acid\s+growth|dell?a\s+protein)\b",
                      "Control and coordination in plants", 7.5, ("a2", "pae"))
        self.add_rule(r"\b(?:meiosis|crossing\s+over|chiasmata|independent\s+assortment|bivalent|gametogenesis)\b",
                      "Passage of information from parent to offspring", 7.5, ("a2", "pae"))
        self.add_rule(r"\b(?:dihybrid|epistasis|codominan|sex-linked|chi-squared|punnett|test\s+cross|autosomal\s+linkage|recombination\s+frequency|tyrosinase|le\s+allele)\b",
                      "The roles of genes in determining the phenotype", 7.5, ("a2", "pae"))
        self.add_rule(r"\b(?:lac\s+operon|repressor\s+protein|operator|promoter|transcription\s+factor|inducible\s+enzyme|structural\s+gene|regulatory\s+gene)\b",
                      "Gene control", 8.0, ("a2", "pae"))
        self.add_rule(r"\b(?:hardy-weinberg|stabilising\s+selection|directional\s+selection|disruptive\s+selection|genetic\s+drift|founder\s+effect|bottleneck|selective\s+breeding)\b",
                      "Natural and artificial selection", 7.5, ("a2", "pae"))
        self.add_rule(r"\b(?:allopatric|sympatric|speciation|reproductive\s+isolation|pre-zygotic|post-zygotic|molecular\s+clock|mitochondrial\s+dna.*evol)\b",
                      "Evolution", 7.5, ("a2", "pae"))
        self.add_rule(r"\b(?:simpson.*index|lincoln\s+index|quadrat|transect|spearman|pearson|species\s+richness|species\s+evenness)\b",
                      "Biodiversity", 7.5, ("a2", "pae"))
        self.add_rule(r"\b(?:cites|iucn|seed\s+bank|captive\s+breeding|assisted\s+reproduction|ivf|embryo\s+transfer|alien\s+species|invasive\s+species|culling)\b",
                      "Conservation", 7.5, ("a2", "pae"))
        self.add_rule(r"\b(?:polymerase\s+chain\s+reaction|\bpcr\b|gel\s+electrophoresis|restriction\s+endonuclease|reverse\s+transcriptase|recombinant\s+dna|plasmid\s+vector|microarray|bioinformatics|crispr|cas9|taq\s+polymerase)\b",
                      "Principles of genetic technology", 7.5, ("a2", "pae"))

    def domain_adjust(self, normed, focus, stem, opts, scores, year, category, qnum):
        # 1. ATP in AS papers belongs to Unit 6.1 (structure of nucleic acids/nucleotides), not Unit 1!
        if category in ("mcq", "as") and re.search(r"\batp\b", focus) and re.search(r"\b(?:adenine|ribose|phosphate|nucleotide|phosphorylat)\b", normed):
            t61 = self._resolve_topic("Structure of nucleic acids")
            if t61:
                scores[t61] = scores.get(t61, 0.0) + 12.0
        # 2. Vein/artery/capillary wall question mentioning collagen -> Unit 8.1, NOT Unit 2.3 Proteins!
        if re.search(r"\b(?:walls?\s+of\s+(?:veins?|arter(?:y|ies)|capillar)|blood\s+vessels?)\b", stem):
            t81 = self._resolve_topic("The circulatory system")
            t23 = self._resolve_topic("Proteins")
            if t81:
                scores[t81] = scores.get(t81, 0.0) + 12.0
            if t23:
                scores[t23] *= 0.30
        # 3. Transpiration / xerophyte / potometer mentioning water potential -> Unit 7.2, NOT Unit 4.2!
        if re.search(r"\b(?:transpiration|xerophyt|potometer|leaf|stomata|guard\s+cell|phloem|xylem|source.*sink)\b", stem) and category in ("mcq", "as"):
            t72 = self._resolve_topic("Transport mechanisms")
            t42 = self._resolve_topic("Movement into and out of cells")
            t23 = self._resolve_topic("Proteins")
            if t72:
                scores[t72] = scores.get(t72, 0.0) + 10.0
            if re.search(r"\b(?:transpiration|xerophyt|potometer)\b", stem) and t42:
                scores[t42] *= 0.35
            if re.search(r"\bsources?\s+(?:or|and)\s+sinks?\b", stem) and t23:
                scores[t23] *= 0.25
        # 4. Blood cell microscope identification (monocyte / neutrophil / lymphocyte) -> Unit 11.1 / 8.1, NOT Unit 1/4!
        if re.search(r"\b(?:monocyte|neutrophil|lymphocyte|phagocyte|red\s+blood\s+cell)\b", normed) and re.search(r"\b(?:human\s+blood|drop\s+of\s+blood|blood\s+smear|white\s+blood|nucleus)\b", stem):
            t11 = self._resolve_topic("The immune system")
            t42 = self._resolve_topic("Movement into and out of cells")
            if t11:
                scores[t11] = scores.get(t11, 0.0) + 12.0
            if t42:
                scores[t42] *= 0.25
        # 5. Penicillin / antibiotic question mentioning bacterial cell wall -> Unit 10.2, NOT Unit 1.2!
        if re.search(r"\b(?:penicillin|antibiotic)\b", stem):
            t102 = self._resolve_topic("Antibiotics")
            t12 = self._resolve_topic("Cells as the basic units")
            if t102:
                scores[t102] = scores.get(t102, 0.0) + 12.0
            if t12:
                scores[t12] *= 0.30
        # 6. Infectious disease stem mentioning 'cell division' in distractor -> Unit 10.1, NOT Unit 1.2!
        if re.search(r"\binfectious\s+disease\b", focus):
            t101 = self._resolve_topic("Infectious diseases")
            t12 = self._resolve_topic("Cells as the basic units")
            if t101:
                scores[t101] = scores.get(t101, 0.0) + 14.0
            if t12:
                scores[t12] *= 0.20
        # 7. Catalase / enzyme experiment producing oxygen -> Unit 3, NOT Unit 8.2!
        if re.search(r"\b(?:catalase|enzyme|hydrogen\s+peroxide|substrate)\b", stem):
            t82 = self._resolve_topic("Transport of oxygen")
            if t82 and not re.search(r"\b(?:haemoglobin|dissociation|bohr)\b", normed):
                scores[t82] *= 0.20
        # 8. Bacterial cell surface membrane / phospholipid bilayer -> Unit 4.1, NOT Unit 10.2 Antibiotics!
        if re.search(r"\b(?:bilayer|cell\s+surface\s+membrane|fluid\s+mosaic|phospholipid)\b", focus):
            t41 = self._resolve_topic("Fluid mosaic membranes")
            t102 = self._resolve_topic("Antibiotics")
            if t41:
                scores[t41] = scores.get(t41, 0.0) + 10.0
            if t102 and not re.search(r"\b(?:penicillin|antibiotic)\b", normed):
                scores[t102] *= 0.20

    def syllabus_rank_map(self, year: int | None, category: str | None) -> dict[str, int] | None:
        if category != "mcq":
            return None
        # 9700 Paper 1 MCQ strictly follows AS Units 1..11 (24 AS topics in syllabus order!)
        return {t: i for i, (_, t, _) in enumerate(self.topics_flat)
                if not self.blocked(t, year, category)}


# ========================================================================
# 1b. CAMBRIDGE IGCSE BIOLOGY (0610)
# ========================================================================
class BioOAnalyzer(BaseAnalyzer):
    subject_key = "bio_o"

    def _init_domain_rules(self):
        # Unit 1: Characteristics and classification of living organisms
        self.add_rule(r"\b(?:mrs\s+gren|characteristics\s+of\s+living|permanent\s+increase\s+in\s+size|dry\s+mass|waste\s+products\s+of\s+metabolism)\b",
                      "Characteristics of living organisms", 7.0)
        self.add_rule(r"\b(?:dichotomous\s+key|binomial\s+system|scientific\s+name|fertile\s+offspring|evolutionary\s+relationship|common\s+ancestor|recent\s+ancestor)\b",
                      "Concept and uses of classification systems", 7.5)
        self.add_rule(r"\b(?:five\s+kingdoms|vertebrate|arthropod|myriapod|arachnid|crustacean|protoctist|prokaryote|monocotyledon|dicotyledon|protein\s+coat|jointed\s+legs|exoskeleton)\b",
                      "Features of organisms", 7.0)
        # Unit 2: Organisation of the organism
        self.add_rule(r"\b(?:plant\s+cell|animal\s+cell|bacterial\s+cell|sap\s+vacuole|cellulose\s+cell\s+wall|circular\s+dna|specialised\s+cell|organ\s+system|level\s+of\s+organisation)\b",
                      "Cell structure", 6.5)
        self.add_rule(r"\b(?:magnification|image\s+size|actual\s+(?:size|length|diameter|width)|micrometre|micrometer|μm|µm|scale\s+bar)\b",
                      "Size of specimens", 7.5)
        # Unit 3: Movement into and out of cells
        self.add_rule(r"\b(?:down\s+a\s+concentration\s+gradient|rate\s+of\s+diffusion|diffusion\s+distance|agar\s+(?:jelly|block|cube)|net\s+movement\s+of\s+particles)\b",
                      "Diffusion", 7.0)
        self.add_rule(r"\b(?:osmosis|water\s+potential|partially\s+permeable|dialysis\s+tubing|visking\s+tubing|turgid|turgor|plasmolys|flaccid|potato\s+(?:cylinder|strip))\b",
                      "Osmosis", 7.5)
        self.add_rule(r"\b(?:active\s+transport|against\s+a\s+concentration\s+gradient|protein\s+carrier|carrier\s+protein|ion\s+uptake)\b",
                      "Active transport", 7.5)
        # Unit 4 & 5: Biological molecules & Enzymes
        self.add_rule(r"\b(?:benedict|biuret|ethanol\s+emulsion|emulsion\s+test|dcpip|reducing\s+sugar|brick-red|blue-black|double\s+helix|food\s+test)\b",
                      "Biological molecules", 7.5)
        self.add_rule(r"\b(?:biological\s+catalyst|active\s+site|enzyme-substrate\s+complex|complementary\s+shape|denatur|optimum\s+(?:temperature|ph)|effective\s+collision|catalase|hydrogen\s+peroxide)\b",
                      "Enzymes", 7.5)
        # Unit 6: Plant nutrition
        self.add_rule(r"\b(?:photosynthes|chlorophyll|limiting\s+factor|hydrogencarbonate\s+indicator|bicarbonate\s+indicator|destarch|variegated\s+leaf|pondweed|elodea|magnesium\s+ion|6co2)\b",
                      "Photosynthesis", 7.5)
        self.add_rule(r"\b(?:palisade\s+mesophyll|spongy\s+mesophyll|upper\s+epidermis|lower\s+epidermis|waxy\s+cuticle|cross-section\s+of\s+a\s+leaf|dicotyledonous\s+leaf)\b",
                      "Leaf structure", 7.5)
        # Unit 7: Human nutrition
        self.add_rule(r"\b(?:balanced\s+diet|scurvy|rickets|vitamin\s+d|roughage|dietary\s+fibre|deficiency\s+disease|constipation)\b",
                      "Diet", 7.5)
        self.add_rule(r"\b(?:alimentary\s+canal|digestive\s+system|ingestion|egestion|faeces|oesophagus|salivary\s+gland|gall\s+bladder|peristalsis)\b",
                      "Digestive system", 7.0)
        self.add_rule(r"\b(?:physical\s+digestion|mechanical\s+digestion|incisor|canine|premolar|molar|enamel|dentine|pulp\s+cavity|emulsif)\b",
                      "Physical digestion", 7.5)
        self.add_rule(r"\b(?:chemical\s+digestion|amylase|maltase|maltose|protease|pepsin|trypsin|lipase|gastric\s+juice|pancreatic\s+juice|hydrochloric\s+acid.*stomach)\b",
                      "Chemical digestion", 7.5)
        self.add_rule(r"\b(?:villus|villi|microvilli|lacteal|absorption\s+of\s+nutrients|intestinal\s+wall)\b",
                      "Absorption", 7.5)
        # Unit 8: Transport in plants
        self.add_rule(r"\b(?:xylem\s+vessel|lignin|lignified|no\s+cross\s+walls|cross-section\s+of\s+a\s+(?:stem|root)|dicotyledonous\s+(?:stem|root))\b",
                      "Xylem and phloem", 7.5)
        self.add_rule(r"\b(?:water\s+uptake|root\s+cortex|pathway\s+(?:taken\s+by\s+|of\s+)water|root\s+hair\s+cell.*(?:cortex|xylem|soil))\b",
                      "Water uptake", 7.5)
        self.add_rule(r"\b(?:transpiration|transpiration\s+pull|transpiration\s+stream|potometer|wilting|cobalt\s+chloride|column\s+of\s+water)\b",
                      "Transpiration", 7.5)
        self.add_rule(r"\b(?:translocation|sources?\s+(?:to|and)\s+sinks?|ringing\s+experiment|aphid|sucrose\s+and\s+amino\s+acids)\b",
                      "Translocation", 7.5)
        # Unit 9: Transport in animals
        self.add_rule(r"\b(?:single\s+circulation|double\s+circulation|pulmonary\s+circulation|systemic\s+circulation|lymphatic\s+system|passes\s+through\s+the\s+heart\s+(?:once|twice))\b",
                      "Circulatory systems", 7.5)
        self.add_rule(r"\b(?:ventricle|atrium|atria|septum|atrioventricular\s+valve|semilunar\s+valve|coronary\s+arter|coronary\s+heart\s+disease|\becg\b|electrocardiogram|pulse\s+rate|heart\s+rate)\b",
                      "Heart", 7.5)
        self.add_rule(r"\b(?:blood\s+vessel|vena\s+cava|aorta|pulmonary\s+artery|pulmonary\s+vein|renal\s+artery|renal\s+vein|hepatic\s+artery|hepatic\s+vein|hepatic\s+portal\s+vein|valves\s+in\s+veins)\b",
                      "Blood vessels", 7.5)
        self.add_rule(r"\b(?:red\s+blood\s+cell|platelet|haemoglobin|oxyhaemoglobin|biconcave|blood\s+clotting|fibrinogen|fibrin|phagocyt|components\s+of\s+blood)\b",
                      "Blood", 7.5)
        # Unit 10 & 11: Diseases and immunity & Gas exchange
        self.add_rule(r"\b(?:pathogen|transmissible\s+disease|active\s+immunity|passive\s+immunity|antigen|antibod|vaccin|memory\s+cell|cholera|oral\s+rehydration|breast-?feeding|breast\s+milk|grafted|tissue\s+rejection)\b",
                      "Diseases and immunity", 7.5)
        self.add_rule(r"\b(?:gas\s+exchange|alveol|trachea|bronch|larynx|diaphragm|intercostal|ribcage|thorax|inspired\s+air|expired\s+air|limewater|goblet\s+cell|cartilage)\b",
                      "Gas exchange in humans", 7.5)
        # Unit 12 & 13: Respiration & Excretion
        self.add_rule(r"\b(?:uses\s+of\s+energy|respirometer|respiration\s+in\s+yeast|germinating\s+seed)\b",
                      "Respiration", 7.0)
        self.add_rule(r"\b(?:aerobic\s+respiration|c6h12o6\s*\+\s*6o2|glucose\s*\+\s*oxygen)\b",
                      "Aerobic respiration", 7.5)
        self.add_rule(r"\b(?:anaerobic\s+respiration|lactic\s+acid|oxygen\s+debt|vigorous\s+exercise|2c2h5oh|alcohol\s*\+\s*carbon\s+dioxide)\b",
                      "Anaerobic respiration", 7.5)
        self.add_rule(r"\b(?:kidney|nephron|glomerulus|bowman|ureter|urethra|bladder|urine|urea|deamination|cortex\s+and\s+medulla)\b",
                      "Excretion in humans", 7.5)
        # Unit 14: Coordination and response
        self.add_rule(r"\b(?:central\s+nervous\s+system|peripheral\s+nervous\s+system|\bcns\b|\bpns\b|sensory\s+neurone|relay\s+neurone|motor\s+neurone|reflex\s+arc|reflex\s+action|synapse|synaptic\s+gap|neurotransmitter|spinal\s+cord)\b",
                      "Coordination and response", 7.5)
        self.add_rule(r"\b(?:cornea|iris|pupil\s+reflex|retina|optic\s+nerve|blind\s+spot|fovea|ciliary\s+muscle|suspensory\s+ligament|accommodation|circular\s+and\s+radial|rods\s+and\s+cones)\b",
                      "Sense organs", 7.5)
        self.add_rule(r"\b(?:endocrine|adrenal\s+gland|adrenaline|fight\s+or\s+flight|target\s+organ|nervous\s+and\s+hormonal|hormonal\s+control)\b",
                      "Hormones", 7.5)
        self.add_rule(r"\b(?:homeostasis|homeostatic|negative\s+feedback|set\s+point|blood\s+glucose|type\s+1\s+diabetes|vasodilation|vasoconstriction|sweat\s+gland|shivering|hair\s+erector|thermoregulation)\b",
                      "Homeostasis", 7.5)
        self.add_rule(r"\b(?:tropism|tropic\s+response|gravitropism|geotropism|phototropism|auxin|shoot\s+tip|coleoptile|cell\s+elongation|clinostat|unilateral\s+light|response\s+of\s+a\s+plant\s+stem\s+to\s+gravity|response\s+to\s+gravity)\b",
                      "Tropic responses", 7.5)
        # Unit 15: Drugs
        self.add_rule(r"\b(?:antibiotic|penicillin|\bmrsa\b|antibiotic\s+resistance|resistant\s+bacteria|zone\s+of\s+inhibition|do\s+not\s+affect\s+viruses)\b",
                      "Drugs", 7.5)
        # Unit 16: Reproduction
        self.add_rule(r"\b(?:asexual\s+reproduction|genetically\s+identical\s+offspring|binary\s+fission|vegetative\s+propagation)\b",
                      "Asexual reproduction", 7.5)
        self.add_rule(r"\b(?:sexual\s+reproduction|fusion\s+of\s+the\s+nuclei|gametes?\s+to\s+form\s+a\s+zygote)\b",
                      "Sexual reproduction", 7.0)
        self.add_rule(r"\b(?:pollination|self-pollination|cross-pollination|insect-pollinated|wind-pollinated|pollen\s+grain|pollen\s+tube|anther|stigma|stamen|carpel|sepal|ovule|germinat)\b",
                      "Sexual reproduction in plants", 7.5)
        self.add_rule(r"\b(?:scrotum|sperm\s+duct|prostate|oviduct|fallopian|cervix|vagina|acrosome|jelly\s+coat|amniotic\s+sac|amniotic\s+fluid|umbilical\s+cord|placenta)\b",
                      "Sexual reproduction in humans", 7.5)
        self.add_rule(r"\b(?:menstrual\s+cycle|menstruation|ovulation|oestrogen|progesterone|testosterone|\bfsh\b|\blh\b|puberty|secondary\s+sexual|corpus\s+luteum|fertility\s+treatment)\b",
                      "Sex hormones in humans", 7.5)
        self.add_rule(r"\b(?:sexually\s+transmitted|\bstis?\b|\bhiv\b|\baids\b|human\s+immunodeficiency|unprotected\s+sex)\b",
                      "Sexually transmitted infections", 8.0)
        # Unit 17: Inheritance
        self.add_rule(r"\b(?:protein\s+synthesis|\bmrna\b|messenger\s+rna|sequence\s+of\s+amino\s+acids|inheritance\s+of\s+sex|x\s+and\s+y\s+chromosome|23\s+pairs|46\s+chromosomes)\b",
                      "Chromosomes, genes and proteins", 7.5)
        self.add_rule(r"\b(?:mitosis|mitotic|stem\s+cell|unspecialised\s+cell|exact\s+replication\s+of\s+chromosomes|repair\s+of\s+damaged\s+tissues)\b",
                      "Mitosis", 7.5)
        self.add_rule(r"\b(?:meiosis|meiotic|reduction\s+division|chromosome\s+number\s+is\s+halved|diploid\s+to\s+haploid)\b",
                      "Meiosis", 7.5)
        self.add_rule(r"\b(?:monohybrid|genotype|phenotype|homozygous|heterozygous|pure-breeding|pedigree|punnett|genetic\s+diagram|test\s+cross|codominan|abo\s+blood\s+group|sex-linked|sex\s+linkage|colour\s+blindness)\b",
                      "Monohybrid inheritance", 7.5)
        # Unit 18: Variation and selection
        self.add_rule(r"\b(?:continuous\s+variation|discontinuous\s+variation|genetic\s+variation|gene\s+mutation|ionising\s+radiation|mutagen|random\s+mating|random\s+fertilisation)\b",
                      "Variation", 7.5)
        self.add_rule(r"\b(?:adaptive\s+feature|hydrophyte|xerophyte|sunken\s+stomata|rolled\s+leaves|floating\s+leaves|marram\s+grass)\b",
                      "Adaptive features", 7.5)
        self.add_rule(r"\b(?:natural\s+selection|artificial\s+selection|selective\s+breeding|struggle\s+for\s+survival|pass\s+on\s+their\s+alleles|over\s+many\s+generations)\b",
                      "Selection", 7.5)
        # Unit 19: Organisms and their environment
        self.add_rule(r"\b(?:energy\s+flow|principal\s+source\s+of\s+energy|sun\s+is\s+the\s+principal\s+source)\b",
                      "Energy flow", 7.5)
        self.add_rule(r"\b(?:food\s+chain|food\s+web|trophic\s+level|pyramid\s+of\s+(?:numbers|biomass|energy)|primary\s+consumer|secondary\s+consumer|tertiary\s+consumer|herbivore|carnivore)\b",
                      "Food chains and food webs", 7.5)
        self.add_rule(r"\b(?:carbon\s+cycle|nitrogen\s+cycle|nitrogen\s+fixation|nitrogen-fixing|nitrification|nitrifying|denitrification|denitrifying|root\s+nodule|legume)\b",
                      "Nutrient cycles", 7.5)
        self.add_rule(r"\b(?:sigmoid|lag\s+phase|exponential\s+phase|log\s+phase|stationary\s+phase|death\s+phase|population\s+growth|carrying\s+capacity|predator.*prey)\b",
                      "Populations", 7.5)
        # Unit 20: Human influences on ecosystems
        self.add_rule(r"\b(?:monoculture|intensive\s+livestock|agricultural\s+machinery|chemical\s+fertiliser|insecticide|herbicide|food\s+production|crop\s+yield)\b",
                      "Food supply", 7.5)
        self.add_rule(r"\b(?:habitat\s+destruction|deforestation|soil\s+erosion|loss\s+of\s+soil|clearing\s+forest)\b",
                      "Habitat destruction", 7.5)
        self.add_rule(r"\b(?:eutrophication|algal\s+bloom|untreated\s+sewage|sewage\s+(?:is\s+)?treated|sewage\s+treatment|non-biodegradable|enhanced\s+greenhouse\s+effect|greenhouse\s+gas|global\s+warming|dissolved\s+oxygen)\b",
                      "Pollution", 7.5)
        self.add_rule(r"\b(?:sustainable\s+resource|captive\s+breeding|seed\s+bank|fish\s+stock|closed\s+season|mesh\s+size|artificial\s+insemination|in\s+vitro\s+fertilisation|\bivf\b|endangered\s+species)\b",
                      "Conservation", 7.5)
        # Unit 21: Biotechnology and genetic modification
        self.add_rule(r"\b(?:why\s+bacteria\s+are\s+useful|rapid\s+reproduction\s+rate|few\s+ethical\s+concerns|presence\s+of\s+plasmids)\b",
                      "Biotechnology and genetic modification", 7.5)
        self.add_rule(r"\b(?:biofuel|bread-?making|pectinase|fruit\s+juice|biological\s+washing\s+powder|lactase|lactose-free|fermenter|penicillium|mycoprotein|fusarium|water\s+jacket)\b",
                      "Biotechnology", 7.5)
        self.add_rule(r"\b(?:genetic\s+modification|genetically\s+modified|genetic\s+engineering|restriction\s+enzyme|sticky\s+end|dna\s+ligase|recombinant\s+plasmid|recombinant\s+dna|golden\s+rice|gm\s+crop)\b",
                      "Genetic modification", 8.0)

    def domain_adjust(self, normed, focus, stem, opts, scores, year, category, qnum):
        # 1. Dialysis/Visking tubing or potato cylinders -> Osmosis, NOT Excretion or Transpiration
        if re.search(r"\b(?:dialysis\s+tubing|visking\s+tubing|potato\s+(?:cylinder|strip)|plasmolys|flaccid|turgid)\b", stem):
            t_osm = self._resolve_topic("Osmosis")
            if t_osm:
                scores[t_osm] = scores.get(t_osm, 0.0) + 10.0
            for other in ("Transpiration", "Excretion in humans"):
                to = self._resolve_topic(other)
                if to:
                    scores[to] *= 0.25
        # 2. Transpiration / potometer / wilting -> Transpiration, NOT Osmosis
        if re.search(r"\b(?:transpiration|potometer|wilting)\b", stem):
            t_tr = self._resolve_topic("Transpiration")
            t_osm = self._resolve_topic("Osmosis")
            if t_tr:
                scores[t_tr] = scores.get(t_tr, 0.0) + 10.0
            if t_osm and not re.search(r"\b(?:dialysis|visking|potato)\b", normed):
                scores[t_osm] *= 0.35
        # 3. Digestive enzymes in stomach/duodenum/intestine -> Chemical digestion, NOT generic Enzymes
        if re.search(r"\b(?:stomach|duodenum|ileum|small\s+intestine|alimentary\s+canal|gastric\s+juice|pancreatic\s+juice|bile)\b", stem) and \
           re.search(r"\b(?:amylase|maltase|protease|pepsin|trypsin|lipase|digestion)\b", normed):
            t_cd = self._resolve_topic("Chemical digestion")
            t_enz = self._resolve_topic("Enzymes")
            if t_cd:
                scores[t_cd] = scores.get(t_cd, 0.0) + 11.0
            if t_enz and not re.search(r"\b(?:active\s+site|denatur|lock\s+and\s+key|catalase)\b", focus):
                scores[t_enz] *= 0.35
        # 4. Insulin/glucagon/blood glucose/diabetes -> Homeostasis unless genetic modification or fermenter
        if re.search(r"\b(?:blood\s+glucose|glucagon|negative\s+feedback|type\s+1\s+diabetes|vasodilation|vasoconstriction)\b", stem):
            t_hom = self._resolve_topic("Homeostasis")
            if t_hom:
                scores[t_hom] = scores.get(t_hom, 0.0) + 10.0
        if re.search(r"\b(?:recombinant|plasmid|restriction\s+enzyme|dna\s+ligase)\b", stem) and re.search(r"\binsulin\b", normed):
            t_gm = self._resolve_topic("Genetic modification")
            t_hom = self._resolve_topic("Homeostasis")
            if t_gm:
                scores[t_gm] = scores.get(t_gm, 0.0) + 12.0
            if t_hom:
                scores[t_hom] *= 0.25
        # 5. Antibiotic resistance in natural selection vs Drugs vs Penicillin fermenter
        if re.search(r"\b(?:fermenter|penicillium|mycoprotein|water\s+jacket|paddles)\b", stem):
            t_bt = self._resolve_topic("Biotechnology")
            t_dr = self._resolve_topic("Drugs")
            if t_bt:
                scores[t_bt] = scores.get(t_bt, 0.0) + 12.0
            if t_dr:
                scores[t_dr] *= 0.25
        elif re.search(r"\b(?:natural\s+selection|pass\s+on\s+their\s+alleles|over\s+many\s+generations|evolution)\b", stem) and \
             re.search(r"\b(?:antibiotic|resistant)\b", normed):
            t_sel = self._resolve_topic("Selection")
            if t_sel:
                scores[t_sel] = scores.get(t_sel, 0.0) + 10.0
        elif re.search(r"\b(?:antibiotic|mrsa|zone\s+of\s+inhibition)\b", focus):
            t_dr = self._resolve_topic("Drugs")
            t_cell = self._resolve_topic("Cell structure")
            if t_dr:
                scores[t_dr] = scores.get(t_dr, 0.0) + 10.0
            if t_cell:
                scores[t_cell] *= 0.25
        # 6. HIV / AIDS -> Sexually transmitted infections (16.6), NOT Diseases and immunity (10.1)
        if re.search(r"\b(?:hiv|aids|sexually\s+transmitted|sti)\b", stem):
            t_sti = self._resolve_topic("Sexually transmitted infections")
            t_dis = self._resolve_topic("Diseases and immunity")
            if t_sti:
                scores[t_sti] = scores.get(t_sti, 0.0) + 12.0
            if t_dis:
                scores[t_dis] *= 0.30
        # 7. Eutrophication / algal bloom / untreated sewage -> Pollution (20.3), NOT Nutrient cycles (19.3)
        if re.search(r"\b(?:eutrophication|algal\s+bloom|untreated\s+sewage|dissolved\s+oxygen)\b", stem):
            t_pol = self._resolve_topic("Pollution")
            t_nc = self._resolve_topic("Nutrient cycles")
            if t_pol:
                scores[t_pol] = scores.get(t_pol, 0.0) + 12.0
            if t_nc:
                scores[t_nc] *= 0.30
        # 8. Yeast in biofuels / bread-making -> Biotechnology (21.2)
        if re.search(r"\b(?:biofuel|bread-?making|dough|pectinase|biological\s+washing\s+powder|lactase)\b", stem):
            t_bt = self._resolve_topic("Biotechnology")
            t_an = self._resolve_topic("Anaerobic respiration")
            if t_bt:
                scores[t_bt] = scores.get(t_bt, 0.0) + 11.0
            if t_an and not re.search(r"\b(?:lactic\s+acid|oxygen\s+debt|equation)\b", focus):
                scores[t_an] *= 0.40

    def syllabus_rank_map(self, year: int | None, category: str | None) -> dict[str, int] | None:
        if not is_mcq(category):
            return None
        # Cambridge IGCSE Biology 0610 Paper 1 & Paper 2 MCQs follow syllabus Units 1..21 in monotonic order!
        return {t: i for i, (_, t, _) in enumerate(self.topics_flat)
                if not self.blocked(t, year, category)}


# ========================================================================
# 2. CAMBRIDGE IGCSE CHEMISTRY (0620)
# ========================================================================
class ChemOAnalyzer(BaseAnalyzer):
    subject_key = "chem_o"
    use_chem_norm = True

    # Official 0620 MCQ syllabus progression for the two syllabus eras
    _ORDER_PRE2023 = [
        "States of Matter",
        "Separation & Purification",
        "Atomic Structure",
        "Bonding & Structure",
        "Stoichiometry & the Mole",
        "Electrochemistry",
        "Chemical Energetics",
        "Rate of Reaction",
        "Reversible Reactions & Equilibrium",
        "Redox",
        "Acids, Bases & Salts",
        "Tests for Ions & Gases",
        "Periodic Table & Trends",
        "Group I & Transition Elements",
        "Group VII & Noble Gases",
        "Metals",
        "Chemistry of the Environment",
        "Ammonia, Sulfuric Acid & Fertilisers",
        "Fuels & Crude Oil",
        "Alkanes & Alkenes",
        "Alcohols, Carboxylic Acids & Esters",
        "Polymers",
    ]
    _ORDER_2023PLUS = [
        "States of Matter",
        "Atomic Structure",
        "Bonding & Structure",
        "Stoichiometry & the Mole",
        "Electrochemistry",
        "Chemical Energetics",
        "Rate of Reaction",
        "Reversible Reactions & Equilibrium",
        "Redox",
        "Acids, Bases & Salts",
        "Periodic Table & Trends",
        "Group I & Transition Elements",
        "Group VII & Noble Gases",
        "Metals",
        "Chemistry of the Environment",
        "Ammonia, Sulfuric Acid & Fertilisers",
        "Fuels & Crude Oil",
        "Alkanes & Alkenes",
        "Alcohols, Carboxylic Acids & Esters",
        "Polymers",
        "Separation & Purification",
        "Tests for Ions & Gases",
    ]

    # see BaseAnalyzer._ASKS. "Reaction at the anode" is electrolysis even when the metal is aluminium.
    _ASKS = [(re.compile(rx, re.S), topic, where) for rx, topic, where in (
        (r"(?:reactions?|equations?|changes?|occurs?|happens).{0,60}\b(?:at\s+the\s+)?(?:anode|cathode|electrodes?)\b"
         r"|\b(?:anode|cathode|electrode)\s+reaction", "Electrochemistry", "mcq"),
        (r"\belectroplat", "Electrochemistry", "lead"),
        (r"(?:separat|obtain|fractional\s+distillation).{0,60}\bair\b|\bliquid\s+air\b.{0,60}fractional\s+distillation",
         "Separation & Purification", "mcq"),
        (r"(?:liquid|sample\s+of\s+water)\s+is\s+pure|about\s+pure\s+water", "Separation & Purification|Chemistry of the Environment", "mcq"),
        (r"(?:detect|test\s+for)\s+the\s+presence\s+of\s+water", "Tests for Ions & Gases", "mcq"),
        (r"\bequilibrium\s+yield|yield\b.{0,50}\bequilibrium|(?:highest|increase|maximum|percentage)\s+(?:the\s+)?yield.{0,60}"
         r"(?:pressure|temperature)|(?:pressure|temperature)\b.{0,60}\byield\b", "Reversible Reactions & Equilibrium", "mcq"),
        (r"outer[\s-]+shell\s+electrons?.{0,30}\bmolecule|combine\s+to\s+form\s+an?\s+(?:covalent|ionic)", "Bonding & Structure", "mcq"),
        (r"element\W+compound\W+(?:or\s+(?:a\s+)?)?mixture|elements,\s+compounds\s+or\s+mixtures", "Atomic Structure", "lead"),
        (r"what\s+is\s+the\s+formula\s+of\s+\w+(?:\s*\([ivx]+\))?\s+(?:nitride|oxide|sulfide|chloride|sulfate|nitrate|phosphide)"
         r"|balance\s+the\s+equation|percentage\s+by\s+mass|react\s+exactly"
         r"|(?:what\s+is\s+the|which\s+chemical)\s+equation\s+for\s+the\s+reaction", "Stoichiometry & the Mole", "mcq"),
        (r"\bbromine\b.{0,80}\b(?:ethene|propene|butene)\b|\b(?:ethene|propene|butene)\b.{0,80}\bbromine\b", "Alkanes & Alkenes", "mcq"),
        (r"\bphotochemical\s+reaction\b(?!.*(?:methane|alkane))|affected\s+by\s+(?:the\s+presence\s+of\s+)?light"
         r"|at\s+regular\s+(?:time\s+)?intervals|every\s+\d+\s+seconds|\bflour\b.{0,80}(?:explo|burn)"
         r"|rate\s+of\s+the\s+reaction\s+can\s+be", "Rate of Reaction", "mcq"),
        (r"\b(?:displaces?|displaced)\b(?!.*(?:chlorine|bromine|iodine|halogen|iodide|bromide)).{0,120}\bsolution|relative\s+reactivit",
         "Metals", "mcq"),
        (r"\border\s+of\s+reactivity\s+of\s+metals", "Metals", "lead"),
        (r"\binert\s+atmosphere\b", "Group VII & Noble Gases", "mcq"),
        (r"\buses\s+of\s+sulfur\s+dioxide", "Ammonia, Sulfuric Acid & Fertilisers", "mcq"),
        (r"\b(?:type\s+of|a\s+(?:physical|chemical))\s+change\b|describes\s+the\s+changes", "States of Matter", "mcq"),
        (r"\blime\b.{0,120}\bsoil\b|\bsoil\b.{0,120}\blime\b", "Acids, Bases & Salts", "mcq"),
        (r"temperature\s+changed?\s+when|change\s+in\s+temperature\s+to\s+test|initial\s+temperature.{0,80}final\s+temperature",
         "Chemical Energetics", "lead"),
        (r"\balcohols?\b.{0,80}(?:homologous\s+series|same\s+general\s+formula)|homologous\s+series\s+of\s+alcohols",
         "Alcohols, Carboxylic Acids & Esters", "lead"),
        (r"\b(?:weak|strong)\s+acid\s+and\b.{0,40}\b(?:weak|strong)\s+acid|reactions\s+of\s+(?:bases\s+and\s+acids|acids\s+and\s+bases)"
         r"|crystals\s+(?:are|can\s+be)\s+made\s+by|prepared?s?\s+(?:\w+\W+){1,6}crystals|make\s+a\s+pure,?\s+dry\s+sample",
         "Acids, Bases & Salts", "lead"),
    )]

    def _init_domain_rules(self):
        self.add_rule(r"\b(?:kinetic\s+particle|brownian|heating\s+curve|cooling\s+curve|sublimat|rate\s+of\s+diffusion|graham|m_?r.*diffus)\b",
                      "States of Matter", 6.0)
        self.add_rule(r"\b(?:nucleon\s+number|proton\s+number|isotop|electronic\s+configuration|electronic\s+structure|sub-?atomic)\b",
                      "Atomic Structure", 6.0)
        self.add_rule(r"\b(?:dot-and-cross|dot\s+and\s+cross|giant\s+ionic|giant\s+covalent|simple\s+molecular|metallic\s+bond|delocalised\s+electron|diamond\s+and\s+graphite|silicon\s*\(?iv\)?\s*oxide|malleable|electrostatic\s+attraction)\b",
                      "Bonding & Structure", 7.0)
        self.add_rule(r"\b(?:bonding\s+in\b|metallic\s+(?:element|bonding|bond|structure|lattice)|giant\s+metallic|ionic\s+(?:lattice|structure|compound|bonding|bond)|bond\s+type|bond\s+angle|intermolecular\s+forces?|conducts?\s+electricity\s+when\s+(?:solid|molten|liquid)|free\s+(?:moving\s+)?electrons?|sea\s+of\s+delocalised)\b",
                      "Bonding & Structure", 6.0)
        self.add_rule(r"\b(?:avogadro|empirical\s+formula|molecular\s+formula|percentage\s+yield|percentage\s+purity|limiting\s+reactant|molar\s+volume|24\s*dm|relative\s+(?:atomic|molecular|formula)\s+mass|m_?r\s+of)\b",
                      "Stoichiometry & the Mole", 7.0)
        self.add_rule(r"\b(?:electrolysis|electrolyte|electroplat|anode|cathode|fuel\s+cell|inert\s+electrode|molten\s+lead|concentrated\s+aqueous\s+sodium\s+chloride|brine)\b",
                      "Electrochemistry", 7.0)
        self.add_rule(r"\b(?:exothermic|endothermic|enthalpy|bond\s+energ|energy\s+level\s+diagram|reaction\s+pathway\s+diagram|activation\s+energy.*(?:diagram|arrow|label)|δh|kj\s*/?\s*mol)\b",
                      "Chemical Energetics", 7.0)
        self.add_rule(r"\b(?:rate\s+of\s+reaction|successful\s+collision|collision\s+frequenc|marble\s+chips|sodium\s+thiosulfate|gas\s+syringe.*rate|surface\s+area.*rate)\b",
                      "Rate of Reaction", 7.0)
        self.add_rule(r"\b(?:position\s+of\s+equilibrium|le\s+chatelier|reversible\s+reaction|dynamic\s+equilibrium|⇌|anhydrous\s+(?:cobalt|copper))\b",
                      "Reversible Reactions & Equilibrium", 7.0)
        self.add_rule(r"\b(?:oxidising\s+agent|reducing\s+agent|oxidation\s+number|oxidation\s+state|redox|potassium\s+manganate\s*\(?vii\)?|potassium\s+iodide.*(?:colour|brown|oxid))\b",
                      "Redox", 7.0)
        self.add_rule(r"\b(?:proton\s+donor|proton\s+acceptor|insoluble\s+salt|soluble\s+salt|neutralis|amphoteric\s+oxide|acidic\s+oxide|basic\s+oxide|thymolphthalein|methyl\s+orange|universal\s+indicator|excess\s+.*filter.*crystallis)\b",
                      "Acids, Bases & Salts", 7.0)
        self.add_rule(r"\b(?:period\s+[23]|across\s+(?:a|the)\s+period|metallic\s+character|position\s+in\s+the\s+periodic\s+table|elements\s+sodium\s+to\s+argon|elements\s+lithium\s+to\s+neon)\b",
                      "Periodic Table & Trends", 7.5)
        self.add_rule(r"\b(?:alkali\s+metal|group\s+(?:i|1)\b|transition\s+(?:element|metal)|coloured\s+compound|variable\s+oxidation)\b",
                      "Group I & Transition Elements", 6.5)
        self.add_rule(r"\b(?:group\s+(?:vii|7)\b|halogen|astatine|noble\s+gas|group\s+(?:viii|0)\b|monatomic|displacement.*halide)\b",
                      "Group VII & Noble Gases", 6.5)
        self.add_rule(r"\b(?:reactivity\s+series|blast\s+furnace|hematite|haematite|bauxite|cryolite|galvanis|sacrificial\s+protection|rusting|brass|stainless\s+steel|alloy|extract.*metal)\b",
                      "Metals", 7.0)
        self.add_rule(r"\b(?:haber\s+process|contact\s+process|ostwald|oleum|vanadium\s*\(?v\)?\s*oxide|fertiliser|npk)\b",
                      "Ammonia, Sulfuric Acid & Fertilisers", 7.5)
        self.add_rule(r"\b(?:greenhouse\s+gas|global\s+warming|climate\s+change|catalytic\s+converter|flue\s+gas|acid\s+rain|water\s+treatment|potable\s+water|sedimentation|chlorination|eutrophication|photosynthesis.*(?:carbon|oxygen))\b",
                      "Chemistry of the Environment", 7.0)
        self.add_rule(r"\b(?:petroleum|crude\s+oil|fractional\s+distillation\s+of\s+petroleum|refinery\s+gas|naphtha|kerosene|bitumen|diesel\s+oil|fuel\s+oil|fossil\s+fuel)\b",
                      "Fuels & Crude Oil", 7.5)
        self.add_rule(r"\b(?:alkane|alkene|cracking|homologous\s+series|structural\s+isomer|bromine\s+water|photochemical\s+substitution|saturated\s+hydrocarbon|unsaturated\s+hydrocarbon|uv\s+light.*methane)\b",
                      "Alkanes & Alkenes", 7.0)
        self.add_rule(r"\b(?:fermentation|carboxylic\s+acid|esterification|ethanoic\s+acid|ethyl\s+ethanoate|ethanol.*steam|acidified\s+potassium\s+manganate.*alcohol)\b",
                      "Alcohols, Carboxylic Acids & Esters", 7.0)
        self.add_rule(r"\b(?:addition\s+polymer|condensation\s+polymer|repeat\s+unit|monomer|poly\(ethene\)|polyethene|nylon|terylene|\bpet\b|polyamide|polyester|protein.*polymer|amino\s+acid.*polymer)\b",
                      "Polymers", 7.5)
        self.add_rule(r"\b(?:chromatograph|r_?f\s+value|chromatogram|solvent\s+front|locating\s+agent|separating\s+funnel|simple\s+distillation|filtrate\s+and\s+residue|burette.*pipette)\b",
                      "Separation & Purification", 7.0)
        self.add_rule(r"\b(?:flame\s+test|squeaky\s+pop|glowing\s+splint|damp\s+red\s+litmus|damp\s+blue\s+litmus|limewater.*milky|acidified\s+aqueous\s+silver\s+nitrate|acidified\s+aqueous\s+barium|white\s+precipitate.*excess|light\s+blue\s+precipitate|green\s+precipitate|red-brown\s+precipitate)\b",
                      "Tests for Ions & Gases", 7.5)

    def domain_adjust(self, normed, focus, stem, opts, scores, year, category, qnum):
        lead = stem[:260]
        # 1. Petroleum fractional distillation -> Fuels & Crude Oil, NOT Separation & Purification
        if re.search(r"\b(?:petroleum|crude\s+oil|fractionating\s+column)\b", lead):
            t_sep = self._resolve_topic("Separation & Purification")
            t_fuel = self._resolve_topic("Fuels & Crude Oil")
            if t_fuel:
                scores[t_fuel] = scores.get(t_fuel, 0.0) + 8.0
            if t_sep:
                scores[t_sep] *= 0.25
        # 2. Classic ammonia + HCl diffusion in glass tube / cotton wool -> States of Matter
        if re.search(r"\b(?:cotton\s+wool|white\s+(?:ring|solid|smoke).*ammonia|concentrated\s+ammonia.*hydrochloric|diffus)", normed):
            t_st = self._resolve_topic("States of Matter")
            if t_st:
                scores[t_st] = scores.get(t_st, 0.0) + 12.0
        # 3. Period 2 / Period 3 survey questions (opening lead) -> Periodic Table & Trends
        if re.search(r"\b(?:period\s+[23]\b|elements\s+(?:sodium\s+to\s+argon|lithium\s+to\s+neon))\b", lead):
            t_pt = self._resolve_topic("Periodic Table & Trends")
            if t_pt:
                scores[t_pt] = scores.get(t_pt, 0.0) + 16.0
        # 4. Opening lead explicitly about bonding / ionic compound / silicon(IV) oxide -> Bonding & Structure
        if re.search(r"\b(?:structure\s+and\s+bonding|is\s+an?\s+ionic\s+compound|silicon\(iv\)\s*oxide|macromolecular|giant\s+(?:ionic|covalent|metallic))\b", lead):
            t_bd = self._resolve_topic("Bonding & Structure")
            if t_bd:
                scores[t_bd] = scores.get(t_bd, 0.0) + 14.0
        # 5. Aluminium extraction from bauxite: Metals in pre-2023 unless half-equations focused
        if re.search(r"\b(?:bauxite|cryolite)\b", stem) and re.search(r"\bextract", stem):
            t_met = self._resolve_topic("Metals")
            t_el = self._resolve_topic("Electrochemistry")
            if (not year or int(year) <= 2022) and t_met and not re.search(r"\b(?:half-equation|ionic\s+half|anode.*cathode)\b", focus):
                scores[t_met] = scores.get(t_met, 0.0) + 8.0
                if t_el:
                    scores[t_el] *= 0.65
        # 6. Salt preparation (reacting excess metal/oxide/carbonate with acid -> filter -> crystallise) -> Acids, Bases & Salts!
        if re.search(r"\b(?:prepare\s+.*salt|making\s+.*salt|insoluble\s+salt|soluble\s+salt|neutralis|titration.*acid)\b", normed):
            t_abs = self._resolve_topic("Acids, Bases & Salts")
            t_met = self._resolve_topic("Metals")
            if t_abs:
                scores[t_abs] = scores.get(t_abs, 0.0) + 9.0
            if t_met and not re.search(r"\b(?:reactivity\s+series|blast\s+furnace|alloy|rust)\b", stem):
                scores[t_met] *= 0.40
        # 7. Proteins/amino acids as polymers -> Polymers!
        if re.search(r"\b(?:proteins?\s+are\s+polymers|natural\s+polymer|polyamide|nylon|pet\b)\b", normed):
            t_pol = self._resolve_topic("Polymers")
            if t_pol:
                scores[t_pol] = scores.get(t_pol, 0.0) + 10.0
        # 8. What the question asks outweighs what it mentions
        self.apply_asks(stem, lead, scores, year, category)

    def syllabus_rank_map(self, year: int | None, category: str | None) -> dict[str, int] | None:
        if not is_mcq(category):
            return None
        order = self._ORDER_2023PLUS if (year and int(year) >= 2023) else self._ORDER_PRE2023
        out = {}
        for idx, name in enumerate(order):
            t = self._resolve_topic(name)
            if t:
                out[t] = idx
        # Include any extra custom topics at the end
        for t in self.all_topics:
            if t not in out and not self.blocked(t, year, category):
                out[t] = len(out)
        return out


# ========================================================================
# 3. CAMBRIDGE IGCSE PHYSICS (0625)
# ========================================================================
class PhysicsAnalyzer(BaseAnalyzer):
    subject_key = "physics"

    # see BaseAnalyzer._ASKS. "What is the pressure at the base of the block?" is Pressure even when weight is given.
    _ASKS = [(re.compile(rx, re.S), topic, where) for rx, topic, where in (
        (r"\binduced\s+(?:current|e\.?m\.?f|voltage)", "Electromagnetic effects", "mcq"),
        (r"what\s+is\s+the\s+(?:\w+\s+){0,2}pressure\b(?!.{0,60}\bgas\b)|pressure\s+(?:does|exerted)"
         r"|force\s+exerted\s+on\s+the\s+base\b.{0,40}\b(?:oil|water|liquid)", "Pressure", "mcq"),
        (r"\bdefines?\s+(?:speed|velocity|acceleration)\b|\b(?:speed|velocity|distance|displacement)-time\s+graph", "Motion", "lead"),
        (r"\btruth\s+table|\blogic\s+gate", "Electric circuits", "lead"),
        (r"\bleft\s+to\s+cool\b|\bcools?\s+(?:down\s+)?(?:more\s+)?(?:quickest|quickly|fastest|faster)\b"
         r"|\b(?:copper|metal|wooden)\s+(?:rod|spoon|bar)\b.{0,200}\b(?:colder|hotter|warmer|cold)\b", "Transfer of thermal energy", "mcq"),
        (r"\bliquids?\b.{0,120}\bseparate\s+layers?\b|\b(?:floats?|sinks?)\s+in\b", "Density", "mcq"),
    )]

    def _init_domain_rules(self):
        self.add_rule(r"\b(?:micrometer|vernier|measuring\s+cylinder|scalar\s+quantit|vector\s+quantit|resultant\s+of\s+two\s+vectors)\b",
                      "Physical quantities and measurement techniques", 7.0)
        self.add_rule(r"\b(?:speed-time|velocity-time|distance-time|terminal\s+velocity|deceleration|acceleration|m\s*/\s*s\s*[²2]|m\s*s\s*-\s*2|free\s+fall)\b",
                      "Motion", 6.5)
        self.add_rule(r"\b(?:gravitational\s+field\s+strength|mass\s+and\s+weight|newton\s+meter|w\s*=\s*m\s*g)\b",
                      "Mass and weight", 7.0)
        self.add_rule(r"\b(?:density|displacement\s+can|eureka\s+can|g\s*/\s*cm\s*[³3]|kg\s*/\s*m\s*[³3]|ρ\s*=)\b",
                      "Density", 7.0)
        self.add_rule(r"\b(?:hooke|spring\s+constant|limit\s+of\s+proportionality|centre\s+of\s+(?:mass|gravity)|principle\s+of\s+moments|clockwise\s+moment|anticlockwise|pivot|centripetal|resultant\s+force|f\s*=\s*m\s*a)\b",
                      "Forces", 6.5)
        self.add_rule(r"\b(?:momentum|impulse|conservation\s+of\s+momentum|recoil|kg\s*m\s*/\s*s|n\s*s\b)\b",
                      "Momentum", 7.5)
        self.add_rule(r"\b(?:kinetic\s+energy|gravitational\s+potential\s+energy|work\s+done|efficiency|power\s+station|renewable|geothermal|hydroelectric|solar\s+panel|wind\s+turbine|nuclear\s+fission|nuclear\s+fusion)\b",
                      "Energy, work and power", 6.5)
        self.add_rule(r"\b(?:manometer|barometer|hydraulic|liquid\s+pressure|atmospheric\s+pressure|p\s*=\s*ρ\s*g\s*h|pascal|\bpa\b|n\s*/\s*m\s*[²2])\b",
                      "Pressure", 7.0)
        self.add_rule(r"\b(?:brownian\s+motion|kinetic\s+particle|boyle|p1\s*v1|absolute\s+zero|kelvin|gas\s+molecules.*collide.*wall|evaporation.*(?:energetic|cooling))\b",
                      "Kinetic particle model of matter", 7.0)
        self.add_rule(r"\b(?:specific\s+heat\s+capacity|latent\s+heat|thermal\s+expansion|bimetallic|thermometer|thermocouple|melting\s+point|boiling\s+point|j\s*/\s*\(?kg)\b",
                      "Thermal properties and temperature", 7.0)
        self.add_rule(r"\b(?:conduction|convection|infrared\s+radiation|thermal\s+radiation|matt\s+black|shiny\s+silver|vacuum\s+flask|lagging|convection\s+current)\b",
                      "Transfer of thermal energy", 7.0)
        self.add_rule(r"\b(?:wavefront|ripple\s+tank|transverse\s+wave|longitudinal\s+wave|diffraction|wavelength|amplitude|v\s*=\s*f\s*λ)\b",
                      "General properties of waves", 6.5)
        self.add_rule(r"\b(?:refractive\s+index|snell|critical\s+angle|total\s+internal\s+reflection|optical\s+fibre|converging\s+lens|diverging\s+lens|principal\s+focus|focal\s+length|real\s+image|virtual\s+image|dispersion.*prism|short-sighted|long-sighted)\b",
                      "Light", 7.5)
        self.add_rule(r"\b(?:electromagnetic\s+spectrum|radio\s+wave|microwave|ultraviolet|x-ray|gamma\s+ray.*(?:sterilis|cancer|spectrum)|3\.?0?\s*[×x]\s*10\s*8)\b",
                      "Electromagnetic spectrum", 7.0)
        self.add_rule(r"\b(?:ultrasound|echo|compression.*rarefaction|pitch.*frequency|loudness.*amplitude|20\s*hz|20\s*000\s*hz|20\s*khz|speed\s+of\s+sound)\b",
                      "Sound", 7.5)
        self.add_rule(r"\b(?:permanent\s+magnet|induced\s+magnetism|magnetic\s+field\s+line|plotting\s+compass|soft\s+iron|demagnetis)\b",
                      "Simple phenomena of magnetism", 7.0)
        self.add_rule(r"\b(?:electrostatic|coulomb|e\.?m\.?f|electromotive|potential\s+difference|ohm.*law|i-v\s+(?:graph|characteristic)|filament\s+lamp.*resistance|kilowatt-hour|kwh|q\s*=\s*i\s*t)\b",
                      "Electrical quantities", 6.5)
        self.add_rule(r"\b(?:potential\s+divider|thermistor|light-dependent\s+resistor|\bldr\b|diode|rectifier|series\s+circuit|parallel\s+circuit|combined\s+resistance|ammeter.*voltmeter)\b",
                      "Electric circuits", 7.0)
        self.add_rule(r"\b(?:fuse|earth\s+wire|live\s+wire|neutral\s+wire|circuit\s+breaker|double\s+insulat|trip\s+switch|damaged\s+insulation|overheating\s+cable)\b",
                      "Electrical safety", 7.5)
        self.add_rule(r"\b(?:electromagnetic\s+induction|induced\s+e\.?m\.?f|a\.?c\.?\s+generator|d\.?c\.?\s+motor|split-ring|slip\s+ring|fleming|transformer|step-up|step-down|primary\s+coil|secondary\s+coil|solenoid|lorentz|left-hand\s+rule|right-hand)\b",
                      "Electromagnetic effects", 7.5)
        self.add_rule(r"\b(?:alpha-particle\s+scattering|rutherford|gold\s+foil|nucleon\s+number|proton\s+number|nuclide|isotope|nuclear\s+fission|nuclear\s+fusion)\b",
                      "The nuclear model of the atom", 7.0)
        self.add_rule(r"\b(?:half-life|radioactive\s+decay|alpha\s+particle|beta\s+particle|gamma\s+emission|background\s+radiation|geiger-?m[uü]ller|count\s+rate|becquerel|\bbq\b|ionising\s+effect|carbon\s+dating)\b",
                      "Radioactivity", 7.5)
        self.add_rule(r"\b(?:orbital\s+speed|accretion\s+disc|solar\s+system|elliptical\s+orbit|phases\s+of\s+the\s+moon|asteroid|comet|day\s+and\s+night|seasons.*tilted)\b",
                      "The Earth and the Solar System", 7.5)
        self.add_rule(r"\b(?:milky\s+way|light-year|red-?shift|cosmic\s+microwave\s+background|\bcmbr\b|hubble\s+constant|big\s+bang|protostar|main\s+sequence|red\s+giant|white\s+dwarf|supernova|neutron\s+star|black\s+hole|nebula)\b",
                      "Stars and the Universe", 8.0)

    def domain_adjust(self, normed, focus, stem, opts, scores, year, category, qnum):
        # 1. Radiation: radioactive vs thermal infrared
        if re.search(r"\b(?:alpha|beta|gamma|half-life|geiger|count\s+rate|decay|isotope)\b", normed):
            t_th = self._resolve_topic("Transfer of thermal energy")
            if t_th:
                scores[t_th] *= 0.25
        elif re.search(r"\b(?:infrared|matt\s+black|shiny|emitter|absorber|thermal\s+energy)\b", normed):
            t_rad = self._resolve_topic("Radioactivity")
            if t_rad:
                scores[t_rad] *= 0.20
        # 2. Collision: momentum vs gas molecules colliding with container walls
        if re.search(r"\b(?:gas\s+molecules?|particles?.*walls?\s+of|container\s+wall|pressure\s+of\s+.*gas)\b", normed):
            t_mom = self._resolve_topic("Momentum")
            if t_mom and not re.search(r"\b(?:momentum|impulse)\b", focus):
                scores[t_mom] *= 0.25
        # 3. Refraction: Light (lens/prism/Snell/TIR) vs General waves (ripple tank/water waves)
        if re.search(r"\b(?:ripple\s+tank|water\s+waves?|wavefront)\b", stem):
            t_light = self._resolve_topic("Light")
            t_wave = self._resolve_topic("General properties of waves")
            if t_wave:
                scores[t_wave] = scores.get(t_wave, 0.0) + 8.0
            if t_light:
                scores[t_light] *= 0.30
        # 4. What the question asks outweighs what it mentions
        self.apply_asks(stem, stem[:260], scores, year, category)

    def syllabus_rank_map(self, year: int | None, category: str | None) -> dict[str, int] | None:
        if not is_mcq(category):
            return None
        return {t: i for i, (_, t, _) in enumerate(self.topics_flat)
                if not self.blocked(t, year, category)}


# ========================================================================
# 4. CAMBRIDGE AS & A LEVEL CHEMISTRY (9701)
# ========================================================================
class ChemAAnalyzer(BaseAnalyzer):
    subject_key = "chem_a"
    use_chem_norm = True

    _AS_ORGANIC_FREE = {
        "Introduction to AS Organic Chemistry",
        "Hydrocarbons",
        "Halogen Compounds",
        "Hydroxy Compounds",
        "Carbonyl Compounds",
        "Carboxylic Acids & Derivatives",
        "Nitrogen Compounds",
        "Organic Synthesis",
    }

    def _init_domain_rules(self):
        # AS Physical
        self.add_rule(r"\b(?:successive\s+ionisation|first\s+ionisation|sub-?shell|orbital|1s2|2s2|2p6|3d\d|hund|pauli|nucleon\s+number.*proton\s+number|beam\s+of\s+(?:protons|electrons|neutrons).*electric\s+field)\b",
                      "Atomic Structure", 7.5, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:isotopic\s+abundance|mass\s+spectr.*relative\s+atomic|avogadro|how\s+many\s+(?:molecules|atoms|ions)\b|number\s+of\s+molecules|pair\s+of\s+formulae|empirical\s+formula|water\s+of\s+crystallisation|back\s+titration|stoichiometr)\b",
                      "Atoms, Molecules & Stoichiometry", 7.5, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:dative|co-?ordinate\s+bond|\bvsepr\b|hybridis|sp2|sp3|sigma\s+bond|pi\s+bond|hydrogen\s+bond|instantaneous\s+dipole|id-id|pd-pd|van\s+der\s+waals|bond\s+angle|trigonal\s+pyramidal|octahedral\s+shape|incomplete\s+outer\s+shell|expanded\s+octet|order\s+of\s+(?:increasing\s+|decreasing\s+)?boiling\s+points?)\b",
                      "Chemical Bonding", 7.5, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:states\s+of\s+matter|solid,\s*liquid\s+and\s+gas|ideal\s+gas|pv\s*=\s*nrt|real\s+gas|kinetic\s+theory.*gas|giant\s+molecular|buckminsterfullerene|graphene)\b",
                      "States of Matter", 7.5, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:hess.*law|enthalpy\s+change\s+of\s+(?:combustion|formation|neutralisation|reaction|atomisation)|enthalpy\s+of\s+formation|calorimetr|q\s*=\s*m\s*c\s*δ?t|average\s+bond\s+energ|reaction\s+pathway\s+diagram)\b",
                      "Chemical Energetics", 7.5, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:disproportionation|oxidation\s+number|oxidation\s+state|half-equation|redox\s+titration|species\s+is\s+being\s+oxidised)\b",
                      "Electrochemistry (Redox)", 6.5, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:\bkc\b|\bkp\b|equilibrium\s+constant|mole\s+fraction|partial\s+pressure|le\s+chatelier|br[øo]nsted-?lowry|conjugate\s+(?:acid|base)|dynamic\s+equilibrium|sealed.*equilibrium)\b",
                      "Equilibria", 7.5, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:boltzmann\s+distribution|maxwell-?boltzmann|activation\s+energy.*catalyst|rate\s+of\s+(?:reaction|formation)|average\s+kinetic\s+energy.*molecules|homogeneous\s+catalyst|heterogeneous\s+catalyst)\b",
                      "Reaction Kinetics", 7.5, ("mcq", "as", "prac", "pae"))
        # AS Inorganic
        self.add_rule(r"\b(?:period\s+3|p4o10|sicl4|al2o3.*amphoteric|sodium\s+to\s+argon|periodicity|chlorides\s+of\s+period\s+3|oxides\s+of\s+period\s+3|sodium\s+oxide.*water|silicon\s+oxide.*water|chloride\s+of\s+(?:sodium|silicon|aluminium)|aluminium\s+chloride)\b",
                      "Chemical Periodicity (Period 3)", 8.0, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:group\s+2|strontium|barium|agricultural\s+lime|slaked\s+lime|raise\s+the\s+ph\s+of\s+the\s+soil|thermal\s+decomposition.*group\s+2)\b",
                      "Group 2", 7.5, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:group\s+17|halogen|halide\s+ion|hydrogen\s+halide|sodium\s+chlorate|cold\s+(?:dilute\s+|aqueous\s+)?(?:naoh|sodium\s+hydroxide).*chlorine|chlorine.*cold\s+(?:dilute\s+|aqueous\s+)?(?:naoh|sodium\s+hydroxide)|hot\s+concentrated.*(?:naoh|sodium\s+hydroxide).*cl2|treat\s+contaminated\s+water|silver\s+nitrate.*ammonia.*halide)\b",
                      "Group 17", 8.0, ("mcq", "as", "prac", "pae"))
        # halide + concentrated sulfuric acid is Group 17, even when a part asks why it is a Brønsted-Lowry reaction
        self.add_rule(r"\b(?:na|k)\s?(?:cl|br|i)\b.{0,60}\band\s+(?:na|k)\s?(?:br|i)\b.{0,40}\breact(?:ed)?\s+with\s+conc(?:entrated|\.)?\s+(?:h2so4|sulfuric)",
                      "Group 17", 12.0, ("mcq", "as"))
        self.add_rule(r"\b(?:peroxyacetyl|\bpan\b|photochemical\s+smog|catalytic\s+converter.*(?:no|exhaust|acid\s+rain)|oxides\s+of\s+nitrogen|ammonium\s+ion.*(?:alkali|property|base)|nitrate\s+fertiliser|acid\s+rain.*so2)\b",
                      "Nitrogen & Sulfur", 7.5, ("mcq", "as", "prac", "pae"))
        # AS Organic
        self.add_rule(r"\b(?:stereoisomer|geometrical\s+isomer|cis-trans|optical\s+isomer|chiral\s+(?:cent|carbon)|skeletal\s+formula|structural\s+isomer|homolytic|heterolytic|general\s+formula.*class\s+of\s+compound)\b",
                      "Introduction to AS Organic Chemistry", 7.0, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:free-?\s*radical\s+substitution|electrophilic\s+addition|markovnikov|carbocation|hot\s+concentrated.*(?:manganate|kmno4)|cold\s+dilute.*(?:manganate|kmno4)|cracking.*alkane|limonene|c=c\s+double\s+bond)\b",
                      "Hydrocarbons", 8.0, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:halogenoalkane|nucleophilic\s+substitution|\bsn1\b|\bsn2\b|[12]-(?:bromo|chloro|iodo)(?:ethane|propane|butane)|ethanolic\s+(?:naoh|koh|kcn)|aqueous\s+silver\s+nitrate.*(?:ethanol|bromopropane|chloropropane)|cfc|ozone\s+depletion)\b",
                      "Halogen Compounds", 8.0, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:primary\s+alcohol|secondary\s+alcohol|tertiary\s+alcohol|triiodomethane|iodoform|chi3|alkaline\s+(?:aqueous\s+)?(?:iodine|i2)|yellow\s+precipitate.*(?:i2|iodine)|dehydration.*alcohol|al2o3.*alkene|propan-1-ol.*propan-2-ol)\b",
                      "Hydroxy Compounds", 8.0, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"(?:\b(?:2,4-dnph|dinitrophenylhydrazine|tollens|fehling|silver\s+mirror|nucleophilic\s+addition|\bhcn\b|nabh4|lialh4|hydroxynitrile|aldehyde|ketone)\b|ch?\(oh\)\(cn\))",
                      "Carbonyl Compounds", 8.0, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:esterification|carboxylic\s+acid|acid\s+hydrolysis\s+of\s+ester|alkaline\s+hydrolysis\s+of\s+ester|saponification|excess\s+of\s+sodium.*excess\s+of\s+sodium\s+carbonate)\b",
                      "Carboxylic Acids & Derivatives", 7.5, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:addition\s+polymer|monomer.*polymer|repeat\s+unit.*polymer|formation\s+of\s+an\s+addition\s+polymer)\b",
                      "Polymerisation", 8.0, ("mcq", "as", "prac", "pae"))
        self.add_rule(r"\b(?:infra-?red|ir\s+spectr|wavenumber|cm-1|m\+1\s+peak|molecular\s+ion\s+peak|fragmentation\s+pattern)\b",
                      "Analytical Techniques", 7.5, ("mcq", "as", "prac", "pae"))
        # A2 Physical / Inorganic / Organic
        self.add_rule(r"\b(?:born-?haber|lattice\s+energy|entropy|δs|gibbs|δg|electron\s+affinity|enthalpy\s+change\s+of\s+(?:hydration|solution))\b",
                      "Chemical Energetics (A Level)", 8.0, ("a2", "pae"))
        self.add_rule(r"\b(?:standard\s+electrode\s+potential|standard\s+hydrogen\s+electrode|nernst|faraday|96\s*500|e°\s*cell|salt\s+bridge)\b",
                      "Electrochemistry (A Level)", 8.0, ("a2", "pae"))
        self.add_rule(r"\b(?:buffer\s+solution|\bpka\b|\bka\b|\bksp\b|\bkw\b|solubility\s+product|common\s+ion|partition\s+coefficient|\bkpc\b)\b",
                      "Equilibria (A Level)", 8.0, ("a2", "pae"))
        self.add_rule(r"\b(?:rate\s+equation|rate\s+constant|order\s+of\s+reaction|rate-?determining\s+step|first-?order|second-?order|zero-?order|half-life.*rate|arrhenius)\b",
                      "Reaction Kinetics (A Level)", 8.0, ("a2", "pae"))
        self.add_rule(r"\b(?:solubility\s+of\s+the\s+(?:sulfates|hydroxides)\s+of\s+(?:group\s+2|magnesium|calcium|strontium|barium)|thermal\s+stability\s+of\s+group\s+2|group\s+2\s+(?:carbonates|nitrates|sulfates|hydroxides))\b",
                      "Group 2 (A Level)", 11.0, ("a2", "pae"))
        self.add_rule(r"\b(?:complex\s+ion|ligand|bidentate|monodentate|polydentate|edta|cis-?platin|d-?orbital\s+splitting|kstab|stability\s+constant|transition\s+element)\b",
                      "Transition Elements", 8.0, ("a2", "pae"))
        self.add_rule(r"\b(?:arene|benzene|electrophilic\s+substitution|friedel-?crafts|nitronium|no2\+|kekul[eé]|delocalised\s+π|methylbenzene|2,4-directing|3-directing)\b",
                      "Arenes (Hydrocarbons)", 8.0, ("a2", "pae"))
        self.add_rule(r"\b(?:chlorobenzene|bromobenzene|halogenoarene|aryl\s+halide)\b",
                      "Halogen Compounds (A Level)", 8.0, ("a2", "pae"))
        self.add_rule(r"\b(?:phenol|phenoxide|2,4,6-tribromophenol)\b",
                      "Hydroxy Compounds (Phenol)", 8.0, ("a2", "pae"))
        self.add_rule(r"\b(?:acyl\s+chloride|ethanoyl\s+chloride|benzoyl\s+chloride|ethanedioyl\s+chloride|socl2|thionyl\s+chloride|trichloroethanoic|dichloroethanoic|chloroethanoic|ccl3cooh|nucleophilic\s+addition-elimination)\b",
                      "Carboxylic Acids & Derivatives (A Level)", 8.5, ("a2", "pae"))
        self.add_rule(r"\b(?:phenylamine|benzylamine|diazonium|azo\s+dye|methyl\s+red|zwitterion|isoelectric|electrophoresis|amide|relative\s+basicit|amino\s+acid.*(?:buffer|zwitterion|peptide))\b",
                      "Nitrogen Compounds (A Level)", 8.5, ("a2", "pae"))
        self.add_rule(r"\b(?:condensation\s+polymer|polyamide|polyester|kevlar|nylon|terylene|polylactic|biodegradable\s+polymer)\b",
                      "Polymerisation (A Level)", 8.0, ("a2", "pae"))
        self.add_rule(r"\b(?:\bnmr\b|1h\s+nmr|13c\s+nmr|nuclear\s+magnetic\s+resonance|chemical\s+shift|tetramethylsilane|\btms\b|cdcl3|d2o\s+shake|triplet|quartet|singlet|doublet|thin-?layer\s+chromatography|gas-?liquid\s+chromatography|retention\s+time)\b",
                      "Analytical Techniques (A Level)", 8.5, ("a2", "pae"))

    def domain_adjust(self, normed, focus, stem, opts, scores, year, category, qnum):
        lead = stem[:320]
        # 1. Rate of reaction / formation vs Stoichiometry (moles / mol dm-3 in distractors)
        if category in ("mcq", "as", "prac", "pae") and re.search(r"\b(?:rate\s+of\s+(?:formation|reaction)|boltzmann|activation\s+energy)\b", stem):
            t_kin = self._resolve_topic("Reaction Kinetics")
            t_st = self._resolve_topic("Atoms, Molecules & Stoichiometry")
            if t_kin:
                scores[t_kin] = scores.get(t_kin, 0.0) + 10.0
            if t_st and not re.search(r"\b(?:empirical\s+formula|avogadro|limiting|percentage\s+yield)\b", stem):
                scores[t_st] *= 0.35

        # 2. Sealed reaction vessel equilibrium (e.g. H2 + I2 ⇌ 2HI or Haber volume vs time)
        if category in ("mcq", "as", "prac", "pae") and re.search(r"\b(?:equilibrium\s+constant|sealed.*(?:equilibrium|maintained)|position\s+of\s+equilibrium|volume\s+of\s+ammonia\s+produced\s+against\s+time)\b", normed):
            t_eq = self._resolve_topic("Equilibria")
            t_st = self._resolve_topic("Atoms, Molecules & Stoichiometry")
            t_en = self._resolve_topic("Chemical Energetics")
            if t_eq:
                scores[t_eq] = scores.get(t_eq, 0.0) + 12.0
            if t_st and not re.search(r"\b(?:empirical\s+formula|avogadro|percentage\s+yield)\b", stem):
                scores[t_st] *= 0.40
            if t_en and re.search(r"\b(?:equilibrium\s+constant|volume\s+of\s+ammonia\s+produced\s+against\s+time)\b", lead):
                scores[t_en] *= 0.45

        # 3. Period 3 oxide/chloride comparisons (even if oxidation state or melting point appears in options)
        if category in ("mcq", "as", "prac", "pae") and (
            re.search(r"\b(?:sicl4|p4o10|sodium\s+oxide.*silicon\s+oxide|chloride\s+of\s+sodium.*chloride\s+of\s+silicon|aluminium\s+chloride.*giant\s+ionic|period\s+3)\b", normed)
            and not re.search(r"\b(?:how\s+many\s+molecules|avogadro)\b", stem)
        ):
            t_p3 = self._resolve_topic("Chemical Periodicity (Period 3)")
            t_red = self._resolve_topic("Electrochemistry (Redox)")
            if t_p3:
                scores[t_p3] = scores.get(t_p3, 0.0) + 14.0
            if t_red and not re.search(r"\b(?:disproportionation|oxidising\s+agent|reducing\s+agent|species\s+is\s+being\s+oxidised)\b", stem):
                scores[t_red] *= 0.35

        # 4. Chlorine + cold/hot aqueous NaOH -> Group 17 (NOT generic AS Redox)
        if category in ("mcq", "as") and re.search(r"\bchlorine\b", stem) and re.search(r"\b(?:cold\s+(?:aqueous|dilute)|hot\s+concentrated|sodium\s+hydroxide|naoh|water\s+treatment|contaminated\s+water)\b", stem):
            t_g17 = self._resolve_topic("Group 17")
            t_red = self._resolve_topic("Electrochemistry (Redox)")
            if t_g17:
                scores[t_g17] = scores.get(t_g17, 0.0) + 12.0
            if t_red:
                scores[t_red] *= 0.35

        # 5. Avogadro / "how many molecules in 62 g of P4" -> Stoichiometry, NOT Period 3
        if category in ("mcq", "as") and re.search(r"\b(?:how\s+many\s+(?:molecules|atoms|ions)|avogadro|pair\s+of\s+formulae)\b", focus):
            t_st = self._resolve_topic("Atoms, Molecules & Stoichiometry")
            t_p3 = self._resolve_topic("Chemical Periodicity (Period 3)")
            if t_st:
                scores[t_st] = scores.get(t_st, 0.0) + 14.0
            if t_p3:
                scores[t_p3] *= 0.20

        # 6. AS Organic: hot conc KMnO4 on hydrocarbon/alkene -> Hydrocarbons (NOT Carboxylic Acids)
        if category in ("mcq", "as") and re.search(r"\b(?:hydrocarbon|alkene|limonene|c=c)\b", stem) and re.search(r"\b(?:hot\s+concentrated|kmno4|manganate|double\s+bond|hydrogen)\b", normed):
            t_hc = self._resolve_topic("Hydrocarbons")
            t_ca = self._resolve_topic("Carboxylic Acids & Derivatives")
            if t_hc:
                scores[t_hc] = scores.get(t_hc, 0.0) + 12.0
            if t_ca and not re.search(r"\b(?:esterification|ester\b|hydrolysis\s+of\s+ester)\b", stem):
                scores[t_ca] *= 0.35

        # 7. Organic compound oxidised / Tollens / LiAlH4 / NaBH4 / CH(OH)(CN) -> Carbonyls (NOT AS Redox)
        if category in ("mcq", "as") and re.search(r"\b(?:organic\s+compound|tollens|fehling|lialh4|nabh4|2,4-dnph|ch\(oh\)\(cn\))\b", normed):
            t_red = self._resolve_topic("Electrochemistry (Redox)")
            if t_red:
                scores[t_red] *= 0.15
            if re.search(r"\b(?:tollens|fehling|lialh4|nabh4|2,4-dnph|ch\(oh\)\(cn\)|aldehyde|ketone)\b", normed):
                t_cb = self._resolve_topic("Carbonyl Compounds")
                if t_cb:
                    scores[t_cb] = scores.get(t_cb, 0.0) + 10.0

        # 8. Halogenoalkane + aqueous/ethanolic NaOH or SN1/SN2 -> Halogen Compounds (NOT Alcohols / Bonding)
        if category in ("mcq", "as") and re.search(r"\b(?:sn1|sn2|halogenoalkane|[12]-(?:bromo|chloro|iodo)(?:ethane|propane|butane)|chbrch3|nucleophilic\s+substitution)\b", normed):
            t_hal = self._resolve_topic("Halogen Compounds")
            t_oh = self._resolve_topic("Hydroxy Compounds")
            t_bd = self._resolve_topic("Chemical Bonding")
            if t_hal:
                scores[t_hal] = scores.get(t_hal, 0.0) + 13.0
            if t_oh and not re.search(r"\b(?:primary\s+alcohol|secondary\s+alcohol|tertiary\s+alcohol|dehydration|triiodomethane|iodoform)\b", stem):
                scores[t_oh] *= 0.45
            if t_bd:
                scores[t_bd] *= 0.25

        # 9. Organic compound with alkaline I2 (yellow precipitate) -> Hydroxy Compounds (NOT Redox)
        if category in ("mcq", "as") and re.search(r"\b(?:yellow\s+precipitate.*(?:i2|iodine)|alkaline\s+(?:aqueous\s+)?(?:i2|iodine)|triiodomethane|iodoform)\b", normed):
            t_oh = self._resolve_topic("Hydroxy Compounds")
            t_red = self._resolve_topic("Electrochemistry (Redox)")
            if t_oh:
                scores[t_oh] = scores.get(t_oh, 0.0) + 12.0
            if t_red:
                scores[t_red] *= 0.15

        # 10. Excess Na vs excess Na2CO3 test -> Carboxylic Acids & Derivatives (NOT Stoichiometry)
        if category in ("mcq", "as") and re.search(r"\bsodium\s+carbonate\b", stem) and re.search(r"\bexcess\s+of\s+sodium\b", stem):
            t_ca = self._resolve_topic("Carboxylic Acids & Derivatives")
            t_st = self._resolve_topic("Atoms, Molecules & Stoichiometry")
            if t_ca:
                scores[t_ca] = scores.get(t_ca, 0.0) + 14.0
            if t_st:
                scores[t_st] *= 0.30

        # 11. Addition polymerisation mentioning sigma/pi bonds -> Polymerisation (NOT Chemical Bonding)
        if category in ("mcq", "as") and re.search(r"\b(?:addition\s+polymer|polymerisation|monomer)\b", focus):
            t_pol = self._resolve_topic("Polymerisation")
            t_bd = self._resolve_topic("Chemical Bonding")
            if t_pol:
                scores[t_pol] = scores.get(t_pol, 0.0) + 12.0
            if t_bd:
                scores[t_bd] *= 0.30

        # 12. A2 Group 2 solubility/thermal stability opening lead -> Group 2 (A Level), NOT A2 Energetics!
        if category in ("a2", "pae") and re.search(r"\b(?:solubility\s+of\s+the\s+(?:sulfates|hydroxides)|group\s+2\s+(?:nitrates|carbonates|sulfates|hydroxides)|decomposes\s+on\s+heating.*group\s+2)\b", lead):
            t_g2 = self._resolve_topic("Group 2 (A Level)")
            t_en = self._resolve_topic("Chemical Energetics (A Level)")
            if t_g2:
                scores[t_g2] = scores.get(t_g2, 0.0) + 18.0
            if t_en:
                scores[t_en] *= 0.45

        # 13. A2 Carboxylic Acids (CCl3COOH relative acidity / SOCl2 / acyl chloride) -> Carboxylic Acids (A Level), NOT Analytical
        if category in ("a2", "pae") and re.search(r"\b(?:trichloroethanoic|dichloroethanoic|chloroethanoic|ccl3cooh|acyl\s+chloride|ethanoyl\s+chloride|ethanedioyl\s+chloride|socl2|thionyl\s+chloride)\b", lead):
            t_ca2 = self._resolve_topic("Carboxylic Acids & Derivatives (A Level)")
            t_an2 = self._resolve_topic("Analytical Techniques (A Level)")
            if t_ca2:
                scores[t_ca2] = scores.get(t_ca2, 0.0) + 16.0
            if t_an2 and not re.search(r"\b(?:nmr|chemical\s+shift|chromatography)\b", lead):
                scores[t_an2] *= 0.45

        # 14. A2 Azo dye / methyl red / diazonium / phenylamine synthesis -> Nitrogen Compounds (A Level), NOT Phenol!
        if category in ("a2", "pae") and re.search(r"\b(?:methyl\s+red|azo\s+dye|diazonium|phenylamine|benzylamine)\b", lead):
            t_n2 = self._resolve_topic("Nitrogen Compounds (A Level)")
            t_ph = self._resolve_topic("Hydroxy Compounds (Phenol)")
            if t_n2:
                scores[t_n2] = scores.get(t_n2, 0.0) + 16.0
            if t_ph and "phenol" not in lead:
                scores[t_ph] *= 0.25

        # 15. Paper 5 (PAE) equilibrium constant experiment -> Equilibria (NOT Energetics just for delta H mention)
        if category == "pae" and re.search(r"\bequilibrium\s+constant\b", lead):
            t_eq = self._resolve_topic("Equilibria")
            t_en = self._resolve_topic("Chemical Energetics")
            if t_eq:
                scores[t_eq] = scores.get(t_eq, 0.0) + 14.0
            if t_en:
                scores[t_en] *= 0.45

    def syllabus_rank_map(self, year: int | None, category: str | None) -> dict[str, int] | None:
        if category != "mcq":
            return None
        return {t: i for i, (_, t, _) in enumerate(self.topics_flat)
                if not self.blocked(t, year, category)}

    def viterbi_segments(self, questions: list[dict], year: int | None, category: str | None) -> list[list[dict]]:
        # Critical 9701 nuance: up to Nov 2021, Paper 1 had Section A (Q1-30) and Section B (Q31-40 "1, 2 and 3"),
        # EACH independently traversing AS Physical -> Inorganic -> Organic! From 2022, Q1-40 is one monotonic pass.
        if category == "mcq" and year and int(year) <= 2021:
            sec_a = [q for q in questions if int(q.get("qnum") or 0) <= 30]
            sec_b = [q for q in questions if int(q.get("qnum") or 0) > 30]
            return [s for s in (sec_a, sec_b) if s]
        return [questions]

    def viterbi_prior(self, topic: str, r_frac: float, q_frac: float,
                      yr: int | None, cat: str | None) -> float:
        # In 9701 Paper 1, AS Organic functional groups freely share the Q24-Q38 band (q_frac ~0.58..0.95),
        # while Polymerisation & Analytical sit near the end (~0.92..1.00).
        if topic in self._AS_ORGANIC_FREE:
            return 0.48 * math.exp(-0.5 * ((q_frac - 0.76) / 0.24) ** 2)
        if topic == "Polymerisation":
            return 0.50 * math.exp(-0.5 * ((q_frac - 0.90) / 0.16) ** 2)
        if topic == "Analytical Techniques":
            return 0.55 * math.exp(-0.5 * ((q_frac - 0.97) / 0.12) ** 2)
        return 0.55 * math.exp(-0.5 * ((r_frac - q_frac) / 0.23) ** 2)

    def viterbi_transition(self, prev_topic: str, cur_topic: str,
                           rp: int, rc: int, up: int, uc: int,
                           yr: int | None, cat: str | None) -> float:
        d = rc - rp
        if d == 0:
            return 0.0
        # Within AS Organic Chemistry (Unit 3): Cambridge freely mixes Intro/Hydrocarbons/Halogen/Alcohols/
        # Carbonyls/Carboxylic/Synthesis across Q24-Q38, so avoid penalizing intra-unit functional-group reordering!
        if up == 3 and uc == 3:
            if prev_topic in self._AS_ORGANIC_FREE and cur_topic in self._AS_ORGANIC_FREE:
                return -0.05
            if d > 0:
                return -0.06
            return -0.22
        if d == 1:
            return -0.06
        if d > 1:
            return -0.12 - 0.05 * (d - 1)
        ad = abs(d)
        if uc == up and ad <= 2:
            return -0.32 * ad
        return -1.20 - 0.30 * ad


# ========================================================================
# 5. CAMBRIDGE AS & A LEVEL PSYCHOLOGY (9990)
# ========================================================================
class PsychAAnalyzer(BaseAnalyzer):
    subject_key = "psych_a"

    # Specialist option units in fixed order on 9990 Papers 3 and 4
    _SPEC_UNITS = [
        "Clinical Psychology",
        "Consumer Psychology",
        "Health Psychology",
        "Organisational Psychology",
    ]
    _SPEC_HEADER_RE = [
        (0, re.compile(r"\b(?:clinical\s+psychology|psychology\s+and\s+abnormality)\b", re.I)),
        (1, re.compile(r"\b(?:consumer\s+psychology|psychology\s+and\s+consumer)\b", re.I)),
        (2, re.compile(r"\b(?:health\s+psychology|psychology\s+and\s+health)\b", re.I)),
        (3, re.compile(r"\b(?:organisational\s+psychology|psychology\s+and\s+organisations)\b", re.I)),
    ]

    def _init_domain_rules(self):
        # Paper 2 high-precision Research Methods & Methodological Concepts rules
        self.add_rule(r"\b(?:matched\s+pairs|random\s+allocation|allocate.*groups?|independent\s+measures|repeated\s+measures|laboratory\s+experiment|field\s+experiment|counterbalanc|order\s+effect|experimental\s+design)\b",
                      "Experiments", 7.0, ("p2",))
        self.add_rule(r"\b(?:questionnaire|interview|self-?report|likert|rating\s+scale|open\s+question|closed\s+question|filler\s+question)\b",
                      "Self-reports", 7.0, ("p2",))
        self.add_rule(r"\b(?:case\s+stud(?:y|ies)|single\s+participant|only\s+participant|using\s+one\s+participant|triangulation)\b",
                      "Case studies", 7.5, ("p2",))
        self.add_rule(r"\b(?:observational|participant\s+observation|non-?participant|covert|overt|structured\s+observation|unstructured\s+observation|behavioural\s+categor|event\s+sampling|time\s+sampling)\b",
                      "Observations", 7.5, ("p2",))
        self.add_rule(r"\b(?:correlation|co-?variable|positive\s+correlation|negative\s+correlation|scatter\s+graph.*correlation)\b",
                      "Correlations", 7.5, ("p2",))
        self.add_rule(r"\b(?:longitudinal|attrition|drop-?out|re-?contact)\b",
                      "Longitudinal studies", 7.5, ("p2",))
        self.add_rule(r"\b(?:design\s+a\s+study|plan\s+a\s+study|procedure\s+you\s+(?:have\s+)?described|do\s+not\s+(?:describe|refer\s+to)\s+(?:sample|sampling|ethics))\b",
                      "Planning studies", 14.0, ("p2",))
        self.add_rule(r"\b(?:what\s+is\s+meant\s+by\s+an?\s+['‘\"]?aim['’\"]?|write\s+an?\s+aim|directional\s+hypothesis|non-?directional\s+hypothesis|null\s+hypothesis|alternative\s+hypothesis|one-tailed|two-tailed|hypothes[ie]s)\b",
                      "Aims and hypotheses", 7.5, ("p2",))
        self.add_rule(r"\b(?:independent\s+variable|dependent\s+variable|operationalis|operationaliz|operational\s+definition|differences?\s+between\s+rem\s+sleep|using\s+the\s+categories\s+of)\b",
                      "Variables", 7.5, ("p2",))
        self.add_rule(r"\b(?:extraneous\s+variable|confounding\s+variable|uncontrolled\s+variable|participant\s+variable|situational\s+variable|standardisation|control\s+group)\b",
                      "Controlling of variables", 7.5, ("p2",))
        self.add_rule(r"\b(?:quantitative\s+data|qualitative\s+data|objective\s+data|subjective\s+data|primary\s+data|secondary\s+data)\b",
                      "Types of data", 7.5, ("p2",))
        self.add_rule(r"\b(?:opportunity\s+sampling|volunteer\s+sampling|random\s+sampling|sampling\s+technique|target\s+population|representative\s+sample|biased\s+sample|all\s+the\s+participants\s+were\s+female)\b",
                      "Sampling of participants", 7.5, ("p2",))
        self.add_rule(r"\b(?:ethical\s+(?:guideline|issue)|informed\s+consent|valid\s+consent|right\s+to\s+withdraw|debrief|deception|confidentiality|privacy|protection\s+from\s+harm|animal.*ethic|housing|species\s+and\s+strain)\b",
                      "Ethics", 7.5, ("p2",))
        self.add_rule(r"\b(?:ecological\s+validity|mundane\s+realism|demand\s+characteristics|internal\s+validity|external\s+validity|face\s+validity|concurrent\s+validity|temporal\s+validity|generalisab|social\s+desirability)\b",
                      "Validity", 7.5, ("p2",))
        self.add_rule(r"\b(?:inter-?rater|inter-?observer|test-?retest|split-?half|reliability|replicability|standardised\s+procedure.*reliab)\b",
                      "Reliability and replicability", 7.5, ("p2",))
        self.add_rule(r"\b(?:central\s+tendency|measure\s+of\s+spread|standard\s+deviation|bar\s+chart|histogram|scatter\s+graph|normal\s+distribution|skewed|median|mode\b|mean\b.*(?:score|data|calculate|range)|type\s+of\s+graph|results\s+in\s+table|table\s+x\s+shows|frequency\b.*(?:figure|number\s+of\s+participants))\b",
                      "Data analysis", 7.5, ("p2",))
        self.add_rule(r"\b(?:relationship\s+between\s+[\w\s]{2,30}\s+and\s+)\b", "Correlations", 6.5, ("p2",))
        self.add_rule(r"\b(?:severity\s+rating|rating\s+the\s+accuracy|on\s+a\s+scale\s+of|self-?report)\b", "Self-reports", 6.5, ("p2",))
        self.add_rule(r"\b(?:participant\s+panel|people\s+from\s+the\s+general\s+public|how\s+participants\s+were\s+(?:selected|recruited))\b",
                      "Sampling of participants", 6.5, ("p2",))
        self.add_rule(r"\b(?:looked\s+real|conducting\s+a\s+study\s+in\s+this\s+location|research\s+with\s+participants\s+who\s+are\s+asleep)\b",
                      "Validity", 6.5, ("p2",))
        self.add_rule(r"\b(?:term\s+['‘\"]?conclusions?['’\"]?|report\s+their\s+conclusions)\b",
                      "Aims and hypotheses", 6.0, ("p2",))
        self.add_rule(r"\b(?:why\s+an?\s+eeg\s+was\s+used|record\s+brain\s+activity|measure\s+physical\s+reaction\s+time)\b",
                      "Types of data", 6.0, ("p2",))
        self.add_rule(r"\b(?:stages?\s+to\s+the\s+training\s+process|fixed\s+length\s+of\s+time|two\s+types\s+of\s+victim|shown\s+a\s+room\s+full\s+of\s+attractive|planning\s+a\s+procedure\s+using)\b",
                      "Controlling of variables", 5.5, ("p2",))
        # Paper 3 & 4 high-precision Specialist Option rules
        self.add_rule(r"\b(?:pre-?cognitive\s+decisions?|plan\s+to\s+buy|intend\s+to\s+(?:buy|make\s+a\s+purchase)|eye-?tracking)\b",
                      "Consumer decision-making", 8.0, ("p3", "p4"))
        self.add_rule(r"\b(?:shopper\s+movement\s+patterns?|cognitive\s+maps?\s+of\s+where\s+individual\s+food)\b",
                      "The psychological environment", 8.0, ("p3", "p4"))
        self.add_rule(r"\b(?:type\s+of\s+music\s+at\s+one\s+open\s+air\s+market|playing\s+one\s+type\s+of\s+music\s+in\s+one\s+restaurant)\b",
                      "The physical environment", 8.0, ("p3", "p4"))
        self.add_rule(r"\b(?:clothing\s+their\s+doctors\s+wear|disclose\s+to\s+a\s+computer|delayed?\s+seeking\s+(?:medical\s+)?treatment|stages?\s+of\s+delay|safer\b.*medical)\b",
                      "The patient-practitioner relationship", 8.0, ("p3", "p4"))
        self.add_rule(r"\b(?:lau\s+et\s+al|beliefs?\s+about\s+health\s+change|prochaska|transtheoretical)\b",
                      "Health promotion", 8.0, ("p3", "p4"))
        self.add_rule(r"\b(?:cowpe|chip\s+pan|office\s+design|types?\s+of\s+office)\b",
                      "Organisational work conditions", 8.0, ("p3", "p4"))
        self.add_rule(r"\b(?:need\s+to\s+achieve|alderfer|erg\s+theory)\b",
                      "Motivation to work", 8.0, ("p3", "p4"))

    def domain_adjust(self, normed, focus, stem, opts, scores, year, category, qnum):
        # On Paper 1, if a question asks about an approach generally (e.g. "biological approach" without a single study),
        # softly distribute to studies of that approach only if no single core study matched
        if category == "p1" and max(scores.values(), default=0.0) < 3.0:
            for app_kw, unit_match in (("biological approach", "Biological approach"),
                                       ("cognitive approach", "Cognitive approach"),
                                       ("learning approach", "Learning approach"),
                                       ("social approach", "Social approach")):
                if app_kw in normed:
                    for t in self.all_topics:
                        if self.unit_of_topic.get(t) == unit_match:
                            scores[t] = scores.get(t, 0.0) + 4.0
                            break

    @staticmethod
    def _p34_expected_block(cat: str, yr: int, qnum: int) -> int | None:
        """Exact Cambridge 9990 Paper 3 & Paper 4 Specialist Option slot (0=Clinical, 1=Consumer, 2=Health, 3=Org).
        - Paper 3 <=2023 (8 Qs):  Q1-2 Clin, Q3-4 Cons, Q5-6 Health, Q7-8 Org
        - Paper 3 >=2024 (16 Qs): Q1-4 Clin, Q5-8 Cons, Q9-12 Health, Q13-16 Org
        - Paper 4 <=2023 (12 Qs): Sec A (Q1-4), Sec B (Q5-8), Sec C (Q9-12) each cycle Clin/Cons/Health/Org!
        - Paper 4 >=2024 (12 Qs): Sec A (Q1-2 Clin, Q3-4 Cons, Q5-6 Health, Q7-8 Org), Sec B (Q9-12 cycle 0..3)!
        """
        if qnum < 1:
            return None
        if cat == "p3":
            if yr >= 2024 and qnum <= 16:
                return (qnum - 1) // 4
            if yr and yr <= 2023 and qnum <= 8:
                return (qnum - 1) // 2
            return None
        if cat == "p4":
            if yr >= 2024 and qnum <= 12:
                return (qnum - 1) // 2 if qnum <= 8 else (qnum - 9)
            if yr and yr <= 2023 and qnum <= 12:
                return (qnum - 1) % 4
            return None
        return None

    def decode_paper(self, paper_questions: list[dict], year: int | None = None,
                     category: str | None = None) -> dict[str, dict]:
        """For 9990 Paper 3 & Paper 4, strictly partition each question into its official Specialist Option slot
        (Clinical / Consumer / Health / Organisational), respecting both pre-2024 and 2024+ section layouts!"""
        results = super().decode_paper(paper_questions, year=year, category=category)
        if not paper_questions:
            return results
        cat = category or paper_questions[0].get("category")
        if cat not in ("p3", "p4") or len(paper_questions) < 4:
            return results

        ordered = sorted(paper_questions, key=lambda q: int(q.get("qnum") or 0))
        yr = year or int(ordered[0].get("year") or 0)
        n = len(ordered)

        unit_topics = {
            b: [t for t in self.all_topics if self.unit_of_topic.get(t) == uname]
            for b, uname in enumerate(self._SPEC_UNITS)
        }

        # Score each question against the 4 specialist options from content + exact official paper slot
        block_path = []
        for idx, q in enumerate(ordered):
            qn = int(q.get("qnum") or 0)
            res = results[q["uid"]]
            kw = res["kw"]
            txt = (q.get("text") or "").lower()
            slot = self._p34_expected_block(cat, yr, qn)
            scores_b = []
            slot_top = max((kw.get(t, 0.0) for t in unit_topics[slot]), default=0.0) if slot is not None else 0.0
            for b in range(4):
                top_kw = max((kw.get(t, 0.0) for t in unit_topics[b]), default=0.0)
                sum_kw = sum(kw.get(t, 0.0) for t in unit_topics[b])
                e = min(7.0, 0.35 * top_kw + 0.08 * sum_kw)
                if self._SPEC_HEADER_RE[b][1].search(txt):
                    e += 4.5
                if slot is not None and b == slot:
                    # Strong structural lock to Cambridge's official fixed option slot, unless content
                    # decisively matches another specialist option while the slot option has zero hits
                    max_other = max((max((kw.get(t, 0.0) for t in unit_topics[ob]), default=0.0)
                                     for ob in range(4) if ob != slot), default=0.0)
                    if not (slot_top == 0.0 and max_other >= 6.5):
                        e += 5.5
                scores_b.append(e)
            block_path.append(max(range(4), key=lambda b: scores_b[b]))

        # Lock each question to the best topic INSIDE its Specialist Option block!
        for i, q in enumerate(ordered):
            uid = q["uid"]
            b = block_path[i]
            allowed_ts = unit_topics[b]
            if not allowed_ts:
                continue
            res = results[uid]
            fused, kw = res["fused"], res["kw"]
            ranked_in = sorted(((fused.get(t, 0.0), kw.get(t, 0.0), t) for t in allowed_ts), reverse=True)
            best_f, best_k, best_t = ranked_in[0]
            if best_f <= 0.02 and best_k <= 0.0:
                best_t = allowed_ts[0]
                conf = 0.42
            else:
                sec_f = ranked_in[1][0] if len(ranked_in) > 1 else 0.0
                margin = (best_f - sec_f) / best_f if best_f > 0 else 0.5
                conf = round(max(0.45, min(0.98, 0.42 + 0.56 * margin)), 2)
            res["topic"] = best_t
            res["conf"] = conf
            res["pos_consistency"] = 0.96
            for other_b in range(4):
                if other_b != b:
                    for ot in unit_topics[other_b]:
                        res["fused"][ot] = 0.0
                        res["kw"][ot] = 0.0
        return results


# ========================================================================
# 6. CAMBRIDGE IGCSE MATHEMATICS (0580)
# ========================================================================
class MathsCIEAnalyzer(BaseAnalyzer):
    subject_key = "maths_cie"

    def _init_domain_rules(self):
        # Number (Unit 1)
        self.add_rule(r"\b(?:highest\s+common\s+factor|\bhcf\b|lowest\s+common\s+multiple|\blcm\b|product\s+of\s+(?:its\s+)?prime\s+factors?|irrational\s+number|prime\s+number)\b", "Types of number", 7.0)
        self.add_rule(r"(?:\bvenn\s+diagram\b|\buniversal\s+set\b|[∪∩∈ξℰ]|\bn\s*\(\s*[a-z]['′]?\s*[∪∩])", "Sets", 7.5)
        self.add_rule(r"\b(?:recurring\s+decimal|write\s+0\.\d+.*as\s+a\s+fraction)\b", "Fractions, decimals and percentages", 7.0)
        self.add_rule(r"\b(?:in\s+order\s+of\s+size|smallest\s+first|largest\s+first)\b", "Ordering", 7.0)
        self.add_rule(r"(?:\bstandard\s+form\b|\d+(?:\.\d+)?\s*[×x]\s*10\s*[⁻\-+]?\d)", "Standard form", 7.5)
        self.add_rule(r"\b(?:upper\s+bound|lower\s+bound|correct\s+to\s+the\s+nearest\s+(?:\d|centimetre|metre|millimetre|kg|gram|whole|ten|hundred))\b", "Limits of accuracy", 7.5)
        self.add_rule(r"\b(?:divide\s+.*in\s+the\s+ratio|share\s+.*in\s+the\s+ratio|\d+\s*:\s*\d+(?:\s*:\s*\d+)?)\b", "Ratio and proportion", 6.0)
        self.add_rule(r"\b(?:reverse\s+percentage|original\s+price|percentage\s+(?:increase|decrease|profit|loss|change)|compound\s+interest|simple\s+interest)\b", "Percentages", 7.0)
        self.add_rule(r"\b(?:exchange\s+rate|currency|euros?|dollars?|pounds?.*exchange)\b", "Money", 7.0)
        self.add_rule(r"\b(?:exponential\s+(?:growth|decay)|depreciat|population\s+(?:increases|decreases|grows).*each\s+year)\b", "Exponential growth and decay", 7.0)
        self.add_rule(r"(?:\bsurds?\b|\brationalise\s+the\s+denominator\b|√\s*\d+\s*[+\-]\s*√)", "Surds", 7.5)
        # Algebra (Unit 2)
        self.add_rule(r"\b(?:factorise\s+(?:completely|fully)?|expand\s+and\s+simplify|difference\s+of\s+two\s+squares|completing\s+the\s+square)\b", "Algebraic manipulation", 7.0)
        self.add_rule(r"\b(?:algebraic\s+fraction|write\s+as\s+a\s+single\s+fraction.*x|simplify\s+fully.*(?:x2|x²))\b", "Algebraic fractions", 7.0)
        self.add_rule(r"\b(?:fractional\s+indic|negative\s+indic|simplify.*x\s*[⁻\-]?\d/\d)\b", "Indices II", 7.0)
        self.add_rule(r"\b(?:simultaneous\s+equations?|quadratic\s+(?:equation|formula)|make\s+[a-z]\s+the\s+subject|change\s+the\s+subject|solve\s+the\s+equation)\b", "Equations", 7.0)
        self.add_rule(r"\b(?:inequalit(?:y|ies)|unshaded\s+region|shaded\s+region.*satisf|satisfy.*inequalit|number\s+line.*integer)\b", "Inequalities", 7.5)
        self.add_rule(r"\b(?:nth\s+term|term-to-term|arithmetic\s+sequence|geometric\s+sequence|next\s+term\s+in\s+the\s+sequence)\b", "Sequences", 7.5)
        self.add_rule(r"\b(?:directly\s+proportional|inversely\s+proportional|varies\s+(?:directly|inversely)|proportional\s+to\s+the\s+(?:square|cube|root))\b", "Proportion", 7.5)
        self.add_rule(r"\b(?:travel\s+graph|speed-?time\s+graph|distance-?time\s+graph|conversion\s+graph|area\s+under\s+the\s+graph)\b", "Graphs in practical situations", 7.5)
        self.add_rule(r"\b(?:complete\s+the\s+table\s+of\s+values|draw\s+the\s+graph\s+of\s+y|tangent\s+to\s+the\s+curve.*estimate\s+the\s+gradient)\b", "Graphs of functions", 7.0)
        self.add_rule(r"\b(?:sketch\s+the\s+graph|asymptote)\b", "Sketching curves", 7.0)
        self.add_rule(r"\b(?:differentiate|dy\s*/\s*dx|gradient\s+function|stationary\s+point|turning\s+point.*(?:differenti|dy/dx|coordinates\s+of\s+the\s+turning))\b", "Differentiation", 8.0)
        self.add_rule(r"(?:\b(?:inverse|composite)\s+function\b|\b[fgh]\s*\(\s*x\s*\)\s*=|\b[fgh]\s*-\s*1\s*\(\s*x\s*\)|\bfg\s*\(|\bgf\s*\()", "Functions", 8.0)
        # Coordinate geometry (Unit 3)
        self.add_rule(r"\b(?:midpoint\s+of|length\s+of\s+(?:the\s+)?(?:line\s+segment\s+)?[a-z]{2}\b.*coordinates)\b", "Length and midpoint", 7.5)
        self.add_rule(r"\b(?:equation\s+of\s+(?:the\s+)?(?:straight\s+)?line|y\s*=\s*mx\s*\+\s*c|y-?intercept)\b", "Equations of linear graphs", 7.5)
        self.add_rule(r"\b(?:parallel\s+to\s+(?:the\s+line|y\s*=|l\b)|parallel\s+lines)\b", "Parallel lines", 9.0)
        self.add_rule(r"\b(?:perpendicular\s+bisector|perpendicular\s+to\s+(?:the\s+line|y\s*=|l\b)|line\s+perpendicular)\b", "Perpendicular lines", 11.0)
        # Geometry (Unit 4)
        self.add_rule(r"\b(?:bearing\s+of|three-figure\s+bearing|scale\s+drawing|scale\s+1\s*:)\b", "Scale drawings", 7.5)
        self.add_rule(r"\b(?:mathematically\s+similar|similar\s+(?:triangles?|shapes?|solids?)|area\s+scale\s+factor|volume\s+scale\s+factor)\b", "Similarity", 7.5)
        self.add_rule(r"\b(?:line\s+of\s+symmetry|rotational\s+symmetry|plane\s+of\s+symmetry)\b", "Symmetry", 7.5)
        self.add_rule(r"\b(?:interior\s+angle|exterior\s+angle|regular\s+polygon|alternate\s+angle|corresponding\s+angle|co-?interior)\b", "Angles", 7.0)
        self.add_rule(r"\b(?:cyclic\s+quadrilateral|angle\s+in\s+a\s+semicircle|angle\s+at\s+the\s+centre|angles\s+in\s+the\s+same\s+segment|tangent.*radius)\b", "Circle theorems I", 8.0)
        self.add_rule(r"\b(?:alternate\s+segment|tangents?\s+from\s+an\s+external\s+point|perpendicular\s+bisector\s+of\s+a\s+chord)\b", "Circle theorems II", 8.0)
        # Mensuration (Unit 5)
        self.add_rule(r"\b(?:arc\s+length|area\s+of\s+(?:the\s+)?sector|sector\s+of\s+a\s+circle|circumference)\b", "Circles, arcs and sectors", 7.5)
        self.add_rule(r"\b(?:volume\s+of|surface\s+area\s+of|cylinder|cone|sphere|hemisphere|prism|pyramid|cuboid)\b", "Surface area and volume", 7.0)
        self.add_rule(r"\b(?:frustum|composite\s+solid|compound\s+shape|shaded\s+area.*sector)\b", "Compound shapes and parts of shapes", 7.5)
        # Trigonometry (Unit 6)
        self.add_rule(r"\b(?:pythagoras|hypotenuse)\b", "Pythagoras’ theorem", 7.0)
        self.add_rule(r"\b(?:angle\s+of\s+elevation|angle\s+of\s+depression|\b(?:sin|cos|tan)\s*\(?\s*\d+°?)\b", "Right-angled triangles", 6.5)
        self.add_rule(r"\b(?:0°?\s*[≤<]\s*x\s*[≤<]\s*360|solve\s+the\s+equation\s+(?:sin|cos|tan))\b", "Trigonometric functions", 8.0)
        self.add_rule(r"\b(?:sine\s+rule|cosine\s+rule|1\s*/\s*2\s*ab\s*sin|area\s+of\s+triangle.*sin)\b", "Non-right-angled triangles", 8.0)
        self.add_rule(r"\b(?:three\s+dimensions|\b3d\b|angle\s+between\s+the\s+line\s+.*and\s+the\s+plane|space\s+diagonal)\b", "Pythagoras’ theorem and trigonometry", 8.0)
        # Transformations & Vectors (Unit 7)
        self.add_rule(r"\b(?:enlargement|centre\s+of\s+enlargement|scale\s+factor.*enlarg|rotation.*clockwise|reflection\s+in\s+the\s+line|translation\s+by\s+the\s+vector)\b", "Transformations", 7.5)
        self.add_rule(r"\b(?:position\s+vector|collinear|in\s+terms\s+of\s+[a-z]\s+and\s+[a-z]|o\s+is\s+the\s+origin.*vector)\b", "Vector geometry", 8.0)
        # Probability & Statistics (Units 8-9)
        self.add_rule(r"\b(?:tree\s+diagram|without\s+replacement|possibility\s+diagram|sample\s+space|at\s+least\s+one.*probab)\b", "Probability of combined events", 7.5)
        self.add_rule(r"\b(?:conditional\s+probability|given\s+that.*probab)\b", "Conditional probability", 8.0)
        self.add_rule(r"\b(?:scatter\s+diagram|line\s+of\s+best\s+fit|(?:positive|negative)\s+correlation)\b", "Scatter diagrams", 8.0)
        self.add_rule(r"\b(?:cumulative\s+frequency|box-?and-?whisker|interquartile\s+range|percentile|lower\s+quartile|upper\s+quartile)\b", "Cumulative frequency diagrams", 8.0)
        self.add_rule(r"\b(?:histogram|frequency\s+density|class\s+width)\b", "Histograms", 8.0)

    def domain_adjust(self, normed, focus, stem, opts, scores, year, category, qnum):
        # Disambiguate 'gradient': curve/dy/dx -> Differentiation vs straight line -> Coordinate geometry
        if re.search(r"\b(?:dy/dx|differentiate|curve\s+y\s*=.*x\s*[²³23])\b", normed):
            t_diff = self._resolve_topic("Differentiation")
            if t_diff:
                scores[t_diff] = scores.get(t_diff, 0.0) + 6.0
        # Disambiguate 'circle': tangent/cyclic/chord -> Circle theorems, NOT Mensuration
        if re.search(r"\b(?:cyclic\s+quadrilateral|tangent|chord|alternate\s+segment|angle\s+at\s+the\s+centre)\b", normed):
            t_circ_m = self._resolve_topic("Circles, arcs and sectors")
            if t_circ_m and not re.search(r"\b(?:arc\s+length|sector|area\s+of)\b", normed):
                scores[t_circ_m] *= 0.30
        # Two linear equations in x and y without the word 'simultaneous'
        if len(re.findall(r"\d*\s*x\s*[+\-]\s*\d*\s*y\s*=", normed)) >= 2:
            t_eq = self._resolve_topic("Equations")
            if t_eq:
                scores[t_eq] = scores.get(t_eq, 0.0) + 9.0


# ========================================================================
# 7. EDEXCEL INTERNATIONAL GCSE MATHEMATICS A (4MA1)
# ========================================================================
class MathsEdexcelAnalyzer(BaseAnalyzer):
    subject_key = "maths"

    # "Give your answer correct to 3 significant figures" is an instruction, not the topic
    _ROUNDING = re.compile(r"\bgive\s+(?:your|each|the)\s+(?:answers?|values?|solutions?)\b[^.]{0,60}?\bcorrect\s+to\s+(?:the\s+nearest\s+\w+"
                           r"|(?:\d+|one|two|three)\s+(?:significant\s+figures?|decimal\s+places?))", re.I)

    # see BaseAnalyzer._ASKS. Many maths questions name no topic at all ("Show that 3 5/7 / 1 5/8 = 2 2/7"),
    # so these go by the shape of the question.
    _ASKS = [(re.compile(rx, re.S | re.I), topic, "lead") for rx, topic in (
        (r"\b(?:upper|lower)\s+bound", "Degree of accuracy"),
        (r"\bdifferentiate\b|\bd\s*y\s*/?\s*d\s*x\b|\bd\s+d\s+y\s+x\b|\b(?:turning|stationary)\s+point", "Calculus"),
        (r"\bdisplacement\b.{0,600}\b(?:velocity|acceleration|speed)\b", "Calculus"),
        (r"->\s*=|\bmagnitude\s+of\b.{0,20}->", "Vectors"),
        (r"\bvenn\s+diagram\b", "Set language and notation"),
        (r"\bhistogram|\bcumulative\s+frequency|\bbox\s+plot", "Graphical representation of data"),
        (r"\bfrequency\b.{0,500}\bestimate\b.{0,30}\bmean\b", "Statistical measures"),
        (r"\bprobability\b", "Probability"),
        (r"\b(?:directly|inversely)\s+proportional\b", "Proportion"),
        (r"\bmathematically\s+similar|\btwo\s+similar\b|\bsimilar\s+(?:triangles?|shapes?|solids?|cylinders?|cones?|vases?|bottles?)\b"
         r"|\btriangles?\b.{0,60}\b(?:is|are)\s+similar\b", "Similarity"),
        (r"\bcongruent\b", "Geometrical reasoning"),
        (r"\b(?:rotate|reflect|enlarge|translate)\s+(?:the\s+)?(?:triangle|shape|quadrilateral|trapezium)"
         r"|\bsingle\s+transformation\b", "Transformation geometry"),
        (r"\b(?:cylinder|prism|cone|sphere|hemisphere|pyramid|cuboid)\b(?=.{0,400}\b(?:volume|surface\s+area|mass|density)\b)", "3D shapes and volume"),
        (r"\bcompound\s+interest|\bdepreciat|\bpercentage\s+(?:profit|loss|increase|decrease|change)"
         r"|\b(?:increase[sd]?|decrease[sd]?|reduced)\b[^.]{0,60}\bby\s+\d+(?:\.\d+)?\s*%|\d\s*%\s+(?:more|less|per\s+(?:year|annum))\b"
         r"|\bthis\s+(?:was|is)\s+\d+(?:\.\d+)?\s*%\s+of", "Percentages"),
        (r"\buse\s+algebra\s+to\s+show\s+that\s+(?:the\s+recurring\s+decimal\s+)?\d", "Decimals"),
        (r"\bx\s*2\b.{0,60}\b(?:in\s+the\s+form|written\s+as)\s+[a-z]\b.{0,16}\bx\s*[+\-]\s*[a-z]\s*\)?\s*2\b", "Algebraic manipulation"),
        (r"\b(?:in\s+the\s+form|written\s+as)\s+[a-e]\s*(?:[a-e]\s*)?[+\-\u2013\u2212]?\s*[a-e]?\b.{0,30}\bwhere\b.{0,25}\bintegers?\b", "Powers and roots"),
        (r"^\s*show\s+that\s+(?:\d+\s+){2,}", "Fractions"),
        (r"\b(?:find|work\s+out|write\s+down)\s+the\s+values?\s+of\s+([nmkp])\b.{0,60}\b\1\s*=\s*\(\d\)", "Powers and roots"),
        (r"\bcommon\s+to\s+both\s+circles|\bsector\b|\barc\s+(?:length|[a-z]{2,3})\b", "Mensuration of 2D shapes"),
        (r"\bin\s+terms\s+of\s+a\s+and\s+b\b.{0,200}\b(?:straight\s+lines?|simplest\s+form)\b|\boa\b.{0,20}=\s*\d*\s*a\b.{0,60}=\s*\d*\s*b\b", "Vectors"),
        (r"\baverage\s+speed\b|\bkilomet(?:re|er)s\s+per\s+hour\b.{0,60}\bmet(?:re|er)s\s+per\s+second\b", "Measures"),
        (r"\bpoints\s+on\s+(?:a|the)\s+circle\b(?=.{0,300}\bangle\b)(?!.{0,300}\b(?:cm|m)\b)|\btangents?\s+to\s+the\s+circle", "Circle properties"),
        (r"\btriangles?\b(?=.{0,300}(?:\bcm\b|\bm\b|°))(?=.{0,400}\b(?:length|size|perimeter|area|value)\s+of\b)"
         r"|\b(?:bearing|quadrilateral|cuboid)\b(?=.{0,300}(?:°|\bcm\b|\bm\b))(?=.{0,400}\b(?:length|size|value|bearing)\s+of\b)", "Trigonometry and Pythagoras"),
        (r"^\s*(?:\(a\)\s*)?solve\b[^=]{0,40}\bx\s*2\b[^=]{0,30}=\s*0", "Quadratic equations"),
        (r"^\s*solve\s+(?!the\s+(?:simultaneous|inequalit))[^<>\u2264\u2265]{0,60}=.{0,60}\bx\s*=", "Linear equations"),
    )]

    def normalize(self, text: str) -> str:
        return super().normalize(self._ROUNDING.sub(" ", re.sub(r"\.{3,}", " ", text)))

    def _init_domain_rules(self):
        # Unit 1: Numbers
        self.add_rule(r"\b(?:highest\s+common\s+factor|\bhcf\b|lowest\s+common\s+multiple|\blcm\b|product\s+of\s+(?:its\s+)?prime\s+factors?)\b", "Integers", 7.0)
        self.add_rule(r"\b(?:recurring\s+decimal|show\s+algebraically.*0\.\d+)\b", "Decimals", 7.0)
        self.add_rule(r"\b(?:surd|rationalise\s+the\s+denominator|fractional\s+indic|negative\s+indic|laws\s+of\s+indices)\b", "Powers and roots", 7.5)
        self.add_rule(r"(?:\bvenn\s+diagram\b|\buniversal\s+set\b|[∪∩∈ξℰ]|\bn\s*\(\s*[a-z]['′]?\s*[∪∩])", "Set language and notation", 7.5)
        self.add_rule(r"\b(?:compound\s+interest|depreciat|reverse\s+percentage|original\s+price|percentage\s+(?:increase|decrease|profit|loss))\b", "Percentages", 7.0)
        self.add_rule(r"\b(?:divide\s+.*in\s+the\s+ratio|share\s+.*in\s+the\s+ratio|\d+\s*:\s*\d+)\b", "Ratio and proportion", 6.0)
        self.add_rule(r"\b(?:upper\s+bound|lower\s+bound|correct\s+to\s+\d+\s+significant|correct\s+to\s+the\s+nearest)\b", "Degree of accuracy", 7.5)
        self.add_rule(r"(?:\bstandard\s+form\b|\d+(?:\.\d+)?\s*[×x]\s*10\s*[⁻\-+]?\d)", "Standard form", 7.5)
        # Unit 2: Equations, formulae and identities
        self.add_rule(r"\b(?:factorise\s+(?:fully|completely)?|expand\s+and\s+simplify|difference\s+of\s+two\s+squares|algebraic\s+fraction)\b", "Algebraic manipulation", 7.5)
        self.add_rule(r"\b(?:make\s+[a-z]\s+the\s+subject|rearrange\s+the\s+formula)\b", "Expressions and formulae", 7.5)
        self.add_rule(r"\b(?:directly\s+proportional|inversely\s+proportional|varies\s+(?:directly|inversely))\b", "Proportion", 8.0)
        self.add_rule(r"\b(?:simultaneous\s+equations?)\b", "Simultaneous linear equations", 8.0)
        self.add_rule(r"\b(?:quadratic\s+(?:equation|formula)|completing\s+the\s+square|show\s+clear\s+algebraic\s+working.*x\s*[²2])\b", "Quadratic equations", 7.5)
        self.add_rule(r"\b(?:inequalit(?:y|ies)|region\s+r\b|number\s+line.*integer)\b", "Inequalities", 7.5)
        # Unit 3: Sequences, functions & graphs
        self.add_rule(r"\b(?:arithmetic\s+series|arithmetic\s+sequence|sum\s+of\s+the\s+first\s+\d+\s+terms|common\s+difference|nth\s+term)\b", "Sequences", 8.0)
        self.add_rule(r"(?:\b(?:inverse|composite)\s+function\b|\b[fgh]\s*\(\s*x\s*\)\s*=|\b[fgh]\s*-\s*1\s*\(\s*x\s*\)|\bfg\s*\(|\bgf\s*\()", "Function notation", 8.0)
        self.add_rule(r"\b(?:equation\s+of\s+(?:the\s+)?(?:straight\s+)?line|y\s*=\s*mx\s*\+\s*c|perpendicular\s+to\s+the\s+line|parallel\s+to\s+the\s+line|midpoint|gradient\s+of\s+(?:the\s+)?line)\b", "Graphs", 7.5)
        self.add_rule(r"\b(?:differentiate|dy\s*/\s*dx|ds\s*/\s*dt|dv\s*/\s*dt|turning\s+point|stationary\s+point|maximum\s+value\s+of|minimum\s+value\s+of|kinematics.*acceleration)\b", "Calculus", 8.5)
        # Unit 4: Geometry & trigonometry
        self.add_rule(r"\b(?:regular\s+polygon|interior\s+angle|exterior\s+angle|pentagon|hexagon|octagon|decagon)\b", "Polygons", 7.5)
        self.add_rule(r"\b(?:bearing\s+of|scale\s+drawing)\b", "Measures", 7.0)
        self.add_rule(r"\b(?:cyclic\s+quadrilateral|alternate\s+segment|angle\s+in\s+a\s+semicircle|angle\s+at\s+the\s+centre|tangent.*chord|intersecting\s+chords?)\b", "Circle properties", 8.0)
        self.add_rule(r"\b(?:congruent|congruence|prove\s+that\s+triangle.*congruent)\b", "Geometrical reasoning", 7.5)
        self.add_rule(r"\b(?:pythagoras|sine\s+rule|cosine\s+rule|angle\s+of\s+elevation|angle\s+of\s+depression|three\s+dimensions|3d\b|angle\s+between\s+the\s+line.*plane)\b", "Trigonometry and Pythagoras", 7.5)
        self.add_rule(r"\b(?:arc\s+length|sector\s+of\s+a\s+circle|area\s+of\s+the\s+trapezium|perimeter\s+of)\b", "Mensuration of 2D shapes", 7.0)
        self.add_rule(r"\b(?:volume\s+of|surface\s+area\s+of|frustum|cylinder|cone|sphere|hemisphere|prism|pyramid)\b", "3D shapes and volume", 7.5)
        self.add_rule(r"\b(?:mathematically\s+similar|similar\s+(?:triangles?|shapes?|solids?)|scale\s+factor.*(?:area|volume))\b", "Similarity", 7.5)
        # Unit 5: Vectors & Transformations
        self.add_rule(r"\b(?:position\s+vector|column\s+vector|collinear|magnitude\s+of\s+the\s+vector|in\s+terms\s+of\s+[a-z]\s+and\s+[a-z])\b", "Vectors", 8.0)
        self.add_rule(r"\b(?:enlargement|centre\s+of\s+enlargement|rotation.*clockwise|reflection\s+in\s+the\s+line|translation\s+by)\b", "Transformation geometry", 8.0)
        # Unit 6: Statistics & Probability
        self.add_rule(r"\b(?:histogram|frequency\s+density|cumulative\s+frequency|box\s+plot|stem\s+and\s+leaf)\b", "Graphical representation of data", 8.0)
        self.add_rule(r"\b(?:interquartile\s+range|estimate\s+for\s+the\s+mean|modal\s+class|median\s+class)\b", "Statistical measures", 7.5)
        self.add_rule(r"\b(?:probability|tree\s+diagram|without\s+replacement|mutually\s+exclusive|conditional\s+probability|relative\s+frequency)\b", "Probability", 7.5)

    def domain_adjust(self, normed, focus, stem, opts, scores, year, category, qnum):
        # Two simultaneous equations in x, y without the word 'simultaneous'
        if len(re.findall(r"\d*\s*x\s*[+\-]\s*\d*\s*y\s*=", normed)) >= 2:
            t_sim = self._resolve_topic("Simultaneous linear equations")
            if t_sim:
                scores[t_sim] = scores.get(t_sim, 0.0) + 9.0
        # Quadratic + linear simultaneous -> Quadratic equations / Simultaneous
        if re.search(r"\b(?:dy/dx|ds/dt|dv/dt|differentiate)\b", normed):
            t_calc = self._resolve_topic("Calculus")
            if t_calc:
                scores[t_calc] = scores.get(t_calc, 0.0) + 8.0
        # What the question asks outweighs what it mentions
        self.apply_asks(stem, normed, scores, year, category)


# ========================================================================
# 4b. EDEXCEL INTERNATIONAL AS & A LEVEL CHEMISTRY (XCH11/YCH11, WCH11-WCH16)
# ========================================================================
class ChemEdexcelAnalyzer(BaseAnalyzer):
    """Dedicated modular analyzer for Pearson Edexcel IAL Chemistry (2018 spec, Units WCH11-WCH16).

    Because every Edexcel IAL unit paper (u1..u6) strictly locks to its own specification Unit via
    topics.json `categories`, cross-unit leaks are mathematically impossible; this analyzer focuses on
    razor-sharp within-unit topic disambiguation across Topics 1-20 and Unit 3/6 Practical Skills.
    """

    subject_key = "chem_edexcel"
    use_chem_norm = True

    def _init_domain_rules(self):
        # Unit 1 (WCH11): Topics 1-5
        self.add_rule(r"\b(?:avogadro|empirical\s+formula|molecular\s+formula|relative\s+formula\s+mass|balanced\s+equation|equation\s+for\s+(?:this|the)\s+(?:reaction|decomposition)|equation\s+is\s+balanced|percentage\s+yield|yield\s+(?:is|of)\s+\d|atom\s+economy|limiting\s+(?:reagent|reactant)|ideal\s+gas|pv\s*=\s*nrt|molar\s+volume|parts\s+per\s+million|\bppm\b|smallest\s+number\s+of\s+ions|water\s+of\s+crystallisation|hydrated\s+\w+|value\s+of\s+x\b|number\s+of\s+(?:ions|molecules|atoms)|how\s+many\s+(?:\w+\s+)?(?:atoms|molecules|ions)|molecules\s+of\s+h2o|maximum\s+mass\s+of|what\s+(?:is\s+the\s+)?mass\s+of|mass\s*,?\s*in\s+g\s*,?\s*of|burns\s+completely\s+in\s+oxygen|total\s+volume\s+of\s+gas|formula\s+of\s+the\s+(?:oxide|compound|carbide)|precipitation\s+reaction|displacement\s+reaction|can\s+displace|added\s+to\s+an\s+excess|best\s+name\s+for\s+this\s+type\s+of\s+reaction|react\s+to\s+form\s+a\s+precipitate|hazard\s+(?:symbols?|warning|labels?)|hazards?\s+and\s+risks?|l\s*=\s*6\.02|iron\(ii\)\s+carbonate.*ethanoic|silver\s+chloride\s+decomposes|which\s+mass\s+of\s+fertiliser|strongest\s+oxidising\s+agent)\b",
                      "Formulae, Equations and Amount of Substance", 8.0, ("u1",))
        self.add_rule(r"\b(?:mass\s+spectrom\w*|isotopic\s+abundance|relative\s+isotopic\s+mass|first\s+ionisation|second\s+ionisation|third\s+ionisation|successive\s+ionisation|ionisation\s+energ\w*|electronic\s+configuration|electron\s+configuration|electronic\s+structure|ground\s+state|sub-?shells?|orbitals?|across\s+the\s+periodic\s+table|blocks?\s+of\s+the\s+periodic\s+table|s,\s*p\s+and\s+d\s+electrons|atomic\s+number|period\s+[23]|periodicity|1s2|2s2|2p6|1s\s+2s\s+2p|order\s+of\s+increasing\s+radius|contains\s+\d+\s+electrons.*block)\b",
                      "Atomic Structure and the Periodic Table", 8.0, ("u1",))
        self.add_rule(r"\b(?:covalent\s+character|polarising\s+power|polarisable|ionic\s+radius|isoelectronic|migration\s+of\s+ions|microscope\s+slide|copper\(ii\)\s+chromate|damp\s+filter\s+paper|dc\s+power\s+supply|dative|co-?ordinate\s+bond|dot-and-cross|bond\s+angle|shapes?\s+of\s+molecules?|which\s+molecule\s+is\s+planar|electron\s+pair\s+repulsion|\bvsepr\b|which\s+molecule\s+is\s+polar|electron\s+density|deflected\s+by\s+a\s+charged\s+rod|electronegativity|electrical\s+conductivity|conducts?\s+electricity|metallic\s+bond|giant\s+covalent|giant\s+structures?|al2cl6|not\s+true\s+for\s+sodium\s+chloride|graphite|diamond|graphene|melting\s+temperature\s+of\s+(?:beryllium|magnesium|sodium|barium|aluminium))\b",
                      "Bonding and Structure", 8.0, ("u1",))
        self.add_rule(r"\b(?:alkanes?|crude\s+oil|fractional\s+distillation|cracking|cracked|reforming|biofuel|fossil\s+fuel|carbon\s+neutral|catalytic\s+converter|combustion\s+of\s+petrol|homolytic|heterolytic|bond\s+breaking|free-?\s*radical\s+substitution|initiation|propagation|termination|saturated\s+hydrocarbon|definition\s+of\s+a\s+hydrocarbon|skeletal\s+structure|skeletal\s+formula|iupac\s+name|systematic\s+name|homologous|pair\s+of\s+isomers|dichloro.*pentane|methylnonane|methyldecane)\b",
                      "Introductory Organic Chemistry and Alkanes", 8.0, ("u1",))
        self.add_rule(r"\b(?:alkenes?|c=c|σ\s*\(?sigma\)?|π\s*\(?pi\)?|sigma\s*(?:\(\s*σ\s*\))?\s*bonds?|pi\s*(?:\(\s*π\s*\))?\s*bonds?|σ\s+bonds?|π\s+bonds?|π\s+and\s+\d+\s*σ|e/z\s+isomer|e-z\s+isomer|[ez]\s*-\s*isomer|[ez]\s*-\s*[1-9]-|(?:but|pent|hex|prop|hept|oct)-[1-4]-ene|two\s+double\s+bonds?|double\s+bond\s+1|cahn-?ingold-?prelog|electrophilic\s+addition|\belectrophile\b|carbocation|markovnikov|bromine\s+water|addition\s+polymer|repeat\s+unit|monomer|cyclohexa-1,4-diene|diene|farnesene)\b",
                      "Alkenes", 8.5, ("u1",))

        # Unit 2 (WCH12): Topics 6-10
        self.add_rule(r"\b(?:hess.*law|enthalpy\s+change\s+of\s+(?:combustion|formation|neutralisation|reaction|atomisation)|mean\s+bond\s+enthalp\w*|bond\s+enthalp\w*|calorimet\w*|polystyrene\s+cup|cooling\s+curve|specific\s+heat\s+capacity|4\.18|enthalpy\s+level\s+diagram|energy\s+profile|minimum\s+energy\s+needed|complete\s+combustion\s+of|incomplete\s+combustion\s+of)\b",
                      "Energetics", 8.0, ("u2",))
        self.add_rule(r"\b(?:intermolecular\s+forces?|london\s+forces?|london\s+dispersion|instantaneous\s+dipole|permanent\s+dipole|hydrogen\s+bond\w*|density\s+of\s+ice|ice\s+floats|anomalous.*boiling|solubility\s+in\s+(?:water|hexane)|solubility\s+of\s+lithium|best\s+solvent|solvent\s+dissolves|viscosit\w*|surface\s+area\s+of\s+contact|electron-?pair\s+repulsion)\b",
                      "Intermolecular Forces", 8.5, ("u2",))
        self.add_rule(r"\b(?:oxidation\s+numbers?|oxidation\s+states?|oxidation\s+and\s+reduction|disproportionation|group\s+[127]\b|alkali\s+metal|alkaline\s+earth|halogens?|halide\s+ions?|potassium\s+halides?|potassium\s+iodide|potassium\s+chlorate|potassium\s+manganate|iodate\(v\)|dithionate|concentrated\s+(?:sulfuric\s+acid|h2so4)|flame\s+test|bunsen\s+flame|nichrome|thermal\s+(?:stability|decomposition)|sodium\s+chlorate|bleach|sodium\s+thiosulfate|iodine-?thiosulfate|ammonium\s+ions?|displacement\s+reaction|iodine\s+in\s+(?:hexane|cyclohexane)|iodine\s+dissolves\s+in\s+(?:cyclohexane|hexane)|aqueous\s+iodine|non-?polar\s+organic\s+solvent|two\s+layers|lithium\s+(?:reacts|is\s+reacted)\s+with|sr\s*\+\s*h2o|bao\s*\+\s*h2o|sodium\s+oxide\s+and\s+sodium\s+peroxide|barium|strontium|bacl2|greatest\s+mass\s+of\s+precipitate|burette|percentage\s+uncertainty|dilute\s+solutions?\s+of\s+the\s+acid|volume\s+of\s+distilled\s+water)\b",
                      "Redox Chemistry and Groups 1, 2 and 7", 8.0, ("u2",))
        self.add_rule(r"\b(?:maxwell-?boltzmann|boltzmann\s+distribution|distribution\s+of\s+molecular\s+energies|rate\s+of\s+(?:a\s+|this\s+|the\s+)?reaction|collision\s+theory|activation\s+energy|proportion\s+of\s+particles|sufficient\s+energy\s+to\s+react|dynamic\s+equilibrium|equilibrium\s+shifts|le\s+chatelier|position\s+of\s+equilibrium|equilibrium\s+yield|compromise\s+(?:temperature|pressure))\b",
                      "Introduction to Kinetics and Equilibria", 8.0, ("u2",))
        self.add_rule(r"\b(?:halogenoalkanes?|bromoalkanes?|chloroalkanes?|iodoalkanes?|chloropropane|chloroethane|chloroethene|bromobutane|chloro-.*hexane|bromo-.*chloro|nucleophilic\s+substitution|curly\s+arrow|ethanolic\s+(?:koh|naoh)|reacts?\s+with\s+ammonia|primary\s+alcohol|secondary\s+alcohol|tertiary\s+alcohol|propan-1-ol|propan-2-ol|butan-1-ol|pentane-1,3,5-triol|pcl5|phosphorus\(v\)\s+chloride|acidified\s+potassium\s+dichromate|dehydration.*alcohol|benedict|fehling|skeletal\s+formula|synthetic\s+route|organic\s+reactions?\s+can\s+be\s+classified|volatile\s+organic\s+liquid|infra-?red|ir\s+spectr\w*|wavenumber|fingerprint\s+region|mass\s+spectr\w*.*molecular\s+ion)\b",
                      "Organic Chemistry: Halogenoalkanes, Alcohols and Spectra", 8.5, ("u2",))

        # Unit 3 (WCH13): Practical Skills I
        self.add_rule(r"\b(?:flame\s+test|nichrome|ionic\s+compounds?,\s*[ab]|ammonium\s+ion|damp\s+red\s+litmus|barium\s+chloride.*sulfate|silver\s+nitrate.*halide|limewater|identify\s+two\s+liquid\s+organic|steamy\s+fumes|pcl5|bromine\s+water)\b",
                      "IAS Qualitative Inorganic & Organic Tests", 8.0, ("u3",))
        self.add_rule(r"\b(?:titration|burette|pipette|volumetric\s+flask|standard\s+solution|concordant|titre|methyl\s+orange|phenolphthalein|calorimet\w*|polystyrene\s+cup|cooling\s+curve|reflux|distillation|separating\s+funnel|drying\s+agent|anti-bumping|oxidise\s+butan-1-ol)\b",
                      "IAS Quantitative Titrations, Enthalpy & Organic Preparation", 8.0, ("u3",))
        self.add_rule(r"\b(?:percentage\s+uncertainty|measurement\s+uncertainty|systematic\s+error|random\s+error|source\s+of\s+error|risk\s+assessment|safety\s+precaution|fume\s+cupboard|gas\s+syringe.*molar\s+volume)\b",
                      "IAS Experimental Design, Errors & Uncertainties", 8.0, ("u3",))

        # Unit 4 (WCH14): Topics 11-15
        self.add_rule(r"\b(?:rate\s+equation|rate\s+constant|order\s+of\s+reaction|overall\s+order|zero\s+order|first\s+order|second\s+order|half-?life|initial\s+rate|clock\s+reaction|iodine\s+clock|colorimeter|quenching|rate-?determining\s+step|\bsn1\b|\bsn2\b|arrhenius|ln\s*k|bromoalkanes?|decomposition\s+of\s+hydrogen\s+peroxide\s+is\s+catalysed)\b",
                      "Kinetics", 8.5, ("u4",))
        self.add_rule(r"\b(?:born-?haber|born–haber|lattice\s+energy|theoretical\s+lattice|experimental\s+lattice|electron\s+affinity|enthalpy\s+(?:change\s+)?of\s+atomisation|entropy|δs\w*|total\s+entropy|thermodynamically\s+feasible|platinum\s+gauze.*explodes|enthalpy\s+change\s+of\s+(?:hydration|solution)|j\s*mol-1\s*k-1)\b",
                      "Entropy and Energetics", 8.5, ("u4",))
        self.add_rule(r"\b(?:\bkc\b|\bkp\b|homogeneous\s+equilibrium|heterogeneous\s+equilibrium|units\s+of\s+k[pc]|partial\s+pressure|mole\s+fraction|equilibrium\s+constant|equilibrium\s+yield|position\s+of\s+equilibrium)\b",
                      "Chemical Equilibria", 8.5, ("u4",))
        self.add_rule(r"\b(?:br[øo]nsted-?lowry|conjugate\s+acid-?base|conjugate\s+(?:acid|base)|\bka\b|\bpka\b|\bkw\b|ionic\s+product\s+of\s+water|buffer\s+solution|act\s+as\s+a\s+buffer|titration\s+curve|ph\s+curve|equivalence\s+point|half-?equivalence|what\s+is\s+the\s+ph\s+of|diprotic\s+acid|monoprotic\s+acid|tris\(hydroxymethyl\))\b",
                      "Acid-base Equilibria", 8.5, ("u4",))
        self.add_rule(r"(?:\b(?:chiral\w*|optical\s+isomer\w*|enantiomer\w*|racemic|plane-?polarised|polarimeter|not\s+identical\s+to\s+the\s+others|aldehydes?|ketones?|carbonyls?|propanal|ethanal|propanone|ethanoic\s+acid|propanoic\s+acid|propyl\s+ethanoate|2,4-dnph|2,4-dinitrophenylhydrazine|brady|tollens|fehling|iodoform|triiodomethane|chi3|iodine\s+in\s+the\s+presence\s+of\s+sodium\s+hydroxide|iodine\s+dissolved\s+in\s+aqueous\s+potassium\s+hydroxide|lialh4|lithium\s+tetrahydridoaluminate|hydroxynitrile|nucleophilic\s+addition|acyl\s+chloride|ethanoyl\s+chloride|hexanedioyl\s+dichloride|ch3cocl|ch3ch2cocl|ch3cooh|esterification|transesterification|hydrolysed?\s+with\s+aqueous|hydrolysis\s+of\s+ch3coo\w*|polyester|condensation\s+polymer\w*|polymerisation|polymer\s+waste|3-hydroxybutanoic|dicarboxylic\s+acid|two-?step\s+synthesis|monomer.*polymer|butanoic\s+acid|hexane-2,5-dione|ketoprofen|tertiary\s+alcohol|miscible\s+in\s+water|boiling\s+temperature|1h\s+nmr|13c\s+nmr|\bnmr\b|chemical\s+shift|\btms\b|high\s+resolution\s+mass\s+spectr\w*|mass\s+spectrum|m/z|thin-?layer\s+chromatogram|chromatogram|solvent\s+front|rf\s+value|hplc|high-?performance\s+liquid\s+chromatography|gas\s+chromatography|retention\s+time)\b|hooc|cooh|dioic\s+acid|ch3cooc\d|poly\([a-z]+\))",
                      "Organic Chemistry: Carbonyls, Carboxylic Acids and Chirality", 8.5, ("u4",))

        # Unit 5 (WCH15): Topics 16-20
        self.add_rule(r"\b(?:standard\s+electrode\s+potential|electrode\s+potential|standard\s+hydrogen\s+electrode|e°\s*cell|cell\s+potential|salt\s+bridge|half-?cell|cell\s+diagram|redox\s+titration|redox\s+reaction|oxidation\s+numbers?|reducing\s+agent|oxidising\s+agent|peroxodisulfate|persulfate.*iodide|manganate\(vii\)|iodine-?thiosulfate|fuel\s+cell|breathalyser|titre.*uncertainty|burette\s+reading)\b",
                      "Redox Equilibria", 8.5, ("u5",))
        self.add_rule(r"(?:\b(?:transition\s+(?:metal|element)|d-?orbital\s+splitting|complex\s+ion|ligand\s+exchange|bidentate|polydentate|multidentate|edta|chelate|coordination\s+number|square\s+planar|cisplatin|cancer\s+treatment|haemoglobin|deprotonation|amphoteric\s+hydroxide|metal\s+hydroxide\s+precipitate|sodium\s+hydroxide\s+and\s+with\s+ammonia|excess\s+aqueous\s+ammonia|excess\s+aqueous\s+sodium\s+hydroxide|aqueous\s+ammonia\s+is\s+added|formation\s+of\s+a\s+precipitate|colour\s+of.*(?:vo2\+|v2\+|ion)|which\s+ion\s+is\s+not\s+blue|electronic\s+configuration|\[ar\]\s*3d|3d5\s*4s1|maximum\s+oxidation\s+number|variable\s+oxidation|autocatalys\w*|catalytic\s+converter|car\s+exhaust|heterogeneous\s+catalys\w*)\b|nickel\(ii\)|pt\(nh3\)2cl2|vo2\+|v2\+|vo3-|\[zn\(oh\)4\]|\[zn\(h2o\)6\]|\[co\(h2o\)6\]|\[cr\(h2o\)6\]|\[cu\(h2o\)6\]|\[fe\(cn\)6\]|\[crcl2\(h2o\)4\])",
                      "Transition Metals and their Chemistry", 8.5, ("u5",))
        self.add_rule(r"\b(?:arenes?|benzene|kekul[eé]|enthalpy\s+of\s+hydrogenation|electrophilic\s+substitution|nitration|nitronium|friedel-?crafts|halogen\s+carrier|bromobenzene|chlorobenzene|nitrobenzene|methylbenzene|phenol|2,4,6-tribromophenol|phenoxide)\b",
                      "Organic Chemistry – Arenes", 8.5, ("u5",))
        self.add_rule(r"(?:\b(?:phenylamine|butylamine|ethylamine|methylamine|4-aminophenol|aminophenol|basicity.*amine|amides?|ethanamide|amino\s+acids?|zwitterion|isoelectric|peptide|polypeptide|protein|polyamide|nylon|kevlar|paracetamol|coniine|cocaine|benzoylecgonine|damp\s+red\s+litmus\s+paper\s+blue|h2n.*nh2)\b|(?:propan|butan|ethan|methan|croton)amide\b)",
                      "Organic Nitrogen Compounds: Amines, Amides, Amino Acids and Proteins", 8.5, ("u5",))
        self.add_rule(r"(?:\b(?:grignard|rmgbr|ch3mgbr|dry\s+ether|synthetic\s+route|multi-?step|recrystallisation|b[uü]chner|filtration\s+under\s+reduced\s+pressure|steam\s+distillation|solvent\s+extraction|combinatorial\s+chemistry|13c\s+nmr|1h\s+nmr|proton\s+nmr|nmr\s+spectrum|infrared\s+spectrum|wavenumber|high\s+resolution\s+mass\s+spectr\w*|mass\s+spectrum|m/z|complete\s+combustion|burned\s+completely|ignited\s+with\s+excess\s+oxygen|parts\s+per\s+million|\bppm\b|molecular\s+formula\s+of|cinnamon\s+oil|cuminone|isomeric\s+esters|addition\s+polymerisation|repeat\s+unit\s+of|pair\s+of\s+monomers|hydrogen\s+in\s+the\s+presence\s+of\s+a\s+nickel\s+catalyst|organic\s+compound\s*,?\s*j\s*,?\s*reacts)\b|poly\([a-z]+\))",
                      "Organic Synthesis", 8.5, ("u5",))

        # Unit 6 (WCH16): Practical Skills II
        self.add_rule(r"\b(?:excess\s+ammonia|excess\s+sodium\s+hydroxide|deep\s+blue\s+solution|pale\s+blue\s+precipitate|green\s+precipitate|red-?brown\s+precipitate|brady|2,4-dnph|tollens|fehling|iodoform|triiodomethane|three\s+organic\s+compounds|isomers\s+with\s+the\s+molecular\s+formula|sweet\s+smell)\b",
                      "IA2 Qualitative Analysis & Transition Metal / Organic Tests", 8.0, ("u6",))
        self.add_rule(r"\b(?:redox\s+titration|manganate\(vii\)|thiosulfate|starch|clock\s+reaction|iodine\s+clock|colorimeter|arrhenius|recrystallisation|b[uü]chner|aspirin|methyl\s+3-nitrobenzoate|steam\s+distillation)\b",
                      "IA2 Quantitative Kinetics, Redox Titration & Synthesis Practicals", 8.0, ("u6",))
        self.add_rule(r"\b(?:percentage\s+uncertainty|systematic\s+error|random\s+error|source\s+of\s+error|risk\s+assessment|electrochemical\s+cell|salt\s+bridge|ph\s+meter)\b",
                      "IA2 Planning, Uncertainties & Experimental Evaluation", 8.0, ("u6",))

    def domain_adjust(self, normed, focus, stem, opts, scores, year, category, qnum):
        lead = stem[:340]
        if category == "u1":
            # 1. Mass spectrometry + shapes of molecules: prioritize the opening focus
            if re.search(r"\bmass\s+spectrom", lead) and re.search(r"\b(?:isotope|relative\s+atomic\s+mass|m/z)\b", normed):
                t2 = self._resolve_topic("Atomic Structure and the Periodic Table")
                if t2:
                    scores[t2] = scores.get(t2, 0.0) + 10.0
            # 2. Ionic radius / covalent character / polarising / microscope slide ion migration / graphite -> Topic 3 Bonding
            if re.search(r"\b(?:covalent\s+character|ionic\s+radius|microscope\s+slide|filter\s+paper.*potassium\s+manganate|graphite\s+electrodes|which\s+molecule\s+is\s+polar|largest\s+bond\s+angle|melting\s+temperature\s+of\s+beryllium)\b", normed):
                t3 = self._resolve_topic("Bonding and Structure")
                t2 = self._resolve_topic("Atomic Structure and the Periodic Table")
                if t3:
                    scores[t3] = scores.get(t3, 0.0) + 14.0
                if t2 and not re.search(r"\b(?:ionisation\s+energ|electronic\s+configuration|isotope|mass\s+spectr)\b", stem):
                    scores[t2] *= 0.35
            # 3. Seawater bromide / limiting reagent / % by mass / smallest number of ions / BaCl2 prep -> Topic 1 Amount of Substance
            if re.search(r"\b(?:smallest\s+number\s+of\s+ions|contains\s+\d+\s*mg|by\s+mass|barium\s+chloride.*can\s+be\s+prepared|limiting)\b", stem) and not re.search(r"\b(?:alkene|alkane|crude\s+oil)\b", lead):
                t1 = self._resolve_topic("Formulae, Equations and Amount of Substance")
                if t1:
                    scores[t1] = scores.get(t1, 0.0) + 12.0
            # 4. E/Z isomer / cyclohexa-1,4-diene / repeat unit of a polymer -> Topic 5 Alkenes
            if re.search(r"\b(?:repeat\s+unit\s+of\s+a\s+polymer|cyclohexa-1,4-diene|e-1-bromo|z-1-bromo|e/z\s+isomer|electrophilic\s+addition)\b", normed):
                t5 = self._resolve_topic("Alkenes")
                t4 = self._resolve_topic("Introductory Organic Chemistry and Alkanes")
                if t5:
                    scores[t5] = scores.get(t5, 0.0) + 14.0
                if t4:
                    scores[t4] *= 0.30
            # 5. Crude oil / steam cracking / biofuels -> Topic 4 Intro Organic & Alkanes
            if re.search(r"\b(?:crude\s+oil|fractional\s+distillation|saturated\s+hydrocarbons|free\s+radical\s+substitution)\b", lead):
                t4 = self._resolve_topic("Introductory Organic Chemistry and Alkanes")
                if t4:
                    scores[t4] = scores.get(t4, 0.0) + 14.0

        elif category == "u4":
            # 1. Maleic acid: part (a) titration curve + part (b) IUPAC E/Z -> Acid-base Equilibria if titration curve leads
            if re.search(r"\b(?:titration\s+curve|conjugate\s+acid-?base|what\s+is\s+the\s+ph\s+of|act\s+as\s+a\s+buffer|tris\(hydroxymethyl\))\b", normed):
                t14 = self._resolve_topic("Acid-base Equilibria")
                t13 = self._resolve_topic("Chemical Equilibria")
                if t14:
                    scores[t14] = scores.get(t14, 0.0) + 14.0
                if t13 and not re.search(r"\b(?:kp|kc|partial\s+pressure|homogeneous\s+equilibrium)\b", stem):
                    scores[t13] *= 0.35
            # 2. Born-Haber cycle / ΔStotal / entropy -> Topic 12 Entropy and Energetics
            if re.search(r"\b(?:born-?haber|born–haber|lattice\s+energy|entropy|δs|thermodynamically\s+feasible)\b", normed):
                t12 = self._resolve_topic("Entropy and Energetics")
                t13 = self._resolve_topic("Chemical Equilibria")
                if t12:
                    scores[t12] = scores.get(t12, 0.0) + 12.0
                if t13 and re.search(r"\b(?:born-?haber|born–haber|lattice\s+energy)\b", lead):
                    scores[t13] *= 0.30
            # 3. Bromoalkane SN1/SN2 kinetics or H2O2 iodide catalysis -> Topic 11 Kinetics (Edexcel puts SN1/SN2 in Topic 11!)
            if re.search(r"\b(?:bromoalkanes?|sn1|sn2|rate-?determining|rate\s+equation|decomposition\s+of\s+hydrogen\s+peroxide\s+is\s+catalysed)\b", normed):
                t11 = self._resolve_topic("Kinetics")
                if t11:
                    scores[t11] = scores.get(t11, 0.0) + 14.0
            # 4. HPLC / NMR / racemic / chiral / ethanoyl chloride / polyester / dione / butanoic acid -> Topic 15
            if re.search(r"\b(?:hplc|high-?performance\s+liquid|racemic|chiral|enantiomer|metoprolol|ethanoyl\s+chloride|polyester|hydrolysis\s+of\s+the\s+molecule|butanoic\s+acid|hexane-2,5-dione|brady|2,4-dinitrophenylhydrazine)\b", normed):
                t15 = self._resolve_topic("Organic Chemistry: Carbonyls, Carboxylic Acids and Chirality")
                t14 = self._resolve_topic("Acid-base Equilibria")
                if t15:
                    scores[t15] = scores.get(t15, 0.0) + 14.0
                if t14 and not re.search(r"\b(?:buffer|titration\s+curve|ka|pka)\b", stem):
                    scores[t14] *= 0.35
            # 5. Kp / Kc homogeneous equilibrium -> Topic 13 Chemical Equilibria
            if re.search(r"\b(?:homogeneous\s+equilibrium|units\s+of\s+k[pc]|kc\s+expression|equilibrium\s+constant)\b", lead):
                t13 = self._resolve_topic("Chemical Equilibria")
                if t13:
                    scores[t13] = scores.get(t13, 0.0) + 14.0

        elif category == "u3":
            # 1. Qualitative identification of unknown compounds A/B or C/D -> 3P.1
            if re.search(r"\b(?:two\s+ionic\s+compounds|identify\s+two\s+liquid\s+organic|confirm\s+the\s+presence\s+of)\b", lead):
                t1 = self._resolve_topic("IAS Qualitative Inorganic & Organic Tests")
                if t1:
                    scores[t1] = scores.get(t1, 0.0) + 14.0
            # 2. Titration / calorimetry / organic synthesis oxidation of butan-1-ol -> 3P.2
            elif re.search(r"\b(?:oxidise\s+butan-1-ol|titration|burette|standard\s+solution|calorimet|polystyrene\s+cup)\b", normed):
                t2 = self._resolve_topic("IAS Quantitative Titrations, Enthalpy & Organic Preparation")
                if t2:
                    scores[t2] = scores.get(t2, 0.0) + 12.0


# ========================================================================
# 4c. EDEXCEL GCE A-LEVEL CHEMISTRY LINEAR (9CH0 / AS 8CH0, 2015 SPEC)
# ========================================================================
class ChemEdexcelLinearAnalyzer(BaseAnalyzer):
    """Dedicated analyzer for Pearson Edexcel Linear GCE A-Level (9CH0) & AS (8CH0) Chemistry.

    Enforces exact official 9CH0/8CH0 paper-to-topic routing via topics.json `categories`
    (Paper 1: T1-5,8,10-15; Paper 2: T2,3,5-7,9,16-19; Paper 3: synoptic T1-19; AS1/AS2: AS only)
    plus domain-specific disambiguation across all 19 official topics.
    """

    subject_key = "chem_edexcel_linear"
    use_chem_norm = True

    def _init_domain_rules(self):
        # Core AS (Paper 1 / Paper 3 / AS1 + shared T2/T3/T5 on Paper 2 / AS2)
        self.add_rule(r"\b(?:orbital|sub-?shell|electronic\s+configuration|electron\s+configuration|first\s+ionisation\s+energ|successive\s+ionisation|isotopic\s+abundance|relative\s+isotopic\s+mass|mass\s+spectrom.*isotope|d-?block\s+element|s-?block|p-?block|1s2|2s2|2p6)\b",
                      "Topic 1: Atomic Structure and the Periodic Table", 8.0, ("p1", "p3", "as1"))
        self.add_rule(r"\b(?:melting\s+temperatures?\s+of\s+.*period\s+3|covalent\s+character|polarising|polarisable|ionic\s+radius|isoelectronic|dative|co-?ordinate\s+bond|dot-and-cross|bond\s+angle|shapes?\s+of\s+molecules?|electron\s+pair\s+repulsion|\bvsepr\b|london\s+force|intermolecular\s+force|hydrogen\s+bond|giant\s+covalent|graphite|diamond|graphene)\b",
                      "Topic 2: Bonding and Structure", 8.0)
        self.add_rule(r"\b(?:oxidation\s+number|oxidation\s+state|disproportionation|oxidising\s+agent|reducing\s+agent|ionic\s+half-?equation)\b",
                      "Topic 3: Redox I", 7.0)
        self.add_rule(r"\b(?:group\s+[127]\b|elements\s+from\s+group\s+[127]|elements\s+of\s+group\s+1\s+and\s+group\s+2|alkali\s+metal|alkaline\s+earth|halogen|halide\s+ion|flame\s+test|nichrome|thermal\s+(?:stability|decomposition)|concentrated\s+sulfuric\s+acid.*halide|sodium\s+chlorate|bleach|ammonium\s+ion.*litmus)\b",
                      "Topic 4: Inorganic Chemistry and the Periodic Table", 8.5, ("p1", "p3", "as1"))
        self.add_rule(r"\b(?:avogadro|empirical\s+formula|molecular\s+formula|percentage\s+yield|atom\s+economy|limiting\s+(?:reagent|reactant)|ideal\s+gas|pv\s*=\s*nrt|molar\s+volume|water\s+of\s+crystallisation|hydrated\s+magnesium\s+sulfate|standard\s+solution|volumetric\s+flask|concordant|percentage\s+uncertainty|hardness\s+in\s+water)\b",
                      "Topic 5: Formulae, Equations and Amounts of Substance", 8.0)
        self.add_rule(r"\b(?:alkane|alkene|hydrocarbon|crude\s+oil|cracking|reforming|biofuel|free-?\s*radical\s+substitution|homolytic\s+fission|e/z\s+isomer|cahn-?ingold-?prelog|electrophilic\s+addition|carbocation|markovnikov|bromine\s+water|addition\s+polymer|halogenoalkane|nucleophilic\s+substitution|ethanolic|primary\s+alcohol|secondary\s+alcohol|tertiary\s+alcohol|dehydration|ethanol\s+can\s+be\s+dehydrated|fermentation|pcl5|skeletal\s+formula|structural\s+isomer)\b",
                      "Topic 6: Organic Chemistry I", 8.0, ("p2", "p3", "as2"))
        self.add_rule(r"\b(?:infra-?red|ir\s+spectr|wavenumber|fingerprint\s+region|mass\s+spectr.*molecular\s+ion|high\s+resolution\s+mass|molar\s+masses\s+of\s+three\s+organic)\b",
                      "Topic 7: Modern Analytical Techniques I", 8.5, ("p2", "p3", "as2"))
        self.add_rule(r"\b(?:hess.*law|enthalpy\s+change\s+of\s+(?:combustion|formation|neutralisation|reaction)|mean\s+bond\s+enthalp|bond\s+enthalp|calorimet|polystyrene\s+cup|cooling\s+curve|specific\s+heat\s+capacity|4\.18)\b",
                      "Topic 8: Energetics I", 8.0, ("p1", "p3", "as1"))
        self.add_rule(r"\b(?:maxwell-?boltzmann|boltzmann\s+distribution|collision\s+theory|activation\s+energy.*catalyst|alternative\s+pathway)\b",
                      "Topic 9: Kinetics I", 8.0, ("p2", "p3", "as2"))
        self.add_rule(r"\b(?:dynamic\s+equilibrium|le\s+chatelier|position\s+of\s+equilibrium|equilibrium\s+yield|compromise\s+(?:temperature|pressure)|dinitrogen\s+tetroxide)\b",
                      "Topic 10: Equilibrium I", 8.0, ("p1", "p3", "as1"))
        # A2 (Paper 1 / Paper 3)
        self.add_rule(r"\b(?:\bkc\b|\bkp\b|equilibrium\s+constant|homogeneous\s+equilibrium|heterogeneous\s+equilibrium|partial\s+pressure|mole\s+fraction|units\s+of\s+k[pc]|mond\s+process)\b",
                      "Topic 11: Equilibrium II", 8.5, ("p1", "p3"))
        self.add_rule(r"\b(?:br[øo]nsted-?lowry|conjugate\s+(?:acid|base)|\bka\b|\bpka\b|\bkw\b|ionic\s+product\s+of\s+water|weak\s+acid|benzoic\s+acid|buffer\s+solution|titration\s+curve|ph\s+curve|equivalence\s+point|half-?equivalence)\b",
                      "Topic 12: Acid-base Equilibria", 8.5, ("p1", "p3"))
        self.add_rule(r"\b(?:born-?haber|born–haber|lattice\s+energy|theoretical\s+lattice|experimental\s+lattice|electron\s+affinity|enthalpy\s+change\s+of\s+(?:hydration|solution)|entropy|δs|gibbs|δg|free\s+energy|thermodynamically\s+feasible)\b",
                      "Topic 13: Energetics II", 8.5, ("p1", "p3"))
        self.add_rule(r"\b(?:standard\s+electrode\s+potential|electrode\s+potential|standard\s+hydrogen\s+electrode|electrochemical\s+cell|e°\s*cell|cell\s+potential|salt\s+bridge|half-?cell|cell\s+diagram|redox\s+titration|iodine-?thiosulfate|dissolved\s+molecular\s+oxygen|winkler|fuel\s+cell)\b",
                      "Topic 14: Redox II", 8.5, ("p1", "p3"))
        self.add_rule(r"\b(?:transition\s+(?:metal|element)|d-?orbital\s+splitting|complex\s+ion|ligand\s+exchange|bidentate|polydentate|multidentate|edta|chelate|coordination\s+number|square\s+planar|cisplatin|haemoglobin|deprotonation|amphoteric\s+hydroxide|variable\s+oxidation|chromium\s+and\s+chromium\s+compounds|autocatalys|catalysts?\s+in\s+many\s+reactions)\b",
                      "Topic 15: Transition Metals", 8.5, ("p1", "p3"))
        # A2 (Paper 2 / Paper 3)
        self.add_rule(r"\b(?:rate\s+equation|rate\s+constant|order\s+of\s+reaction|overall\s+order|zero\s+order|first\s+order|second\s+order|half-?life|initial\s+rate|clock\s+reaction|iodine\s+clock|colorimeter|quenching|rate-?determining\s+step|\bsn1\b|\bsn2\b|arrhenius|ln\s*k|iodine\s+reacts\s+with\s+propanone)\b",
                      "Topic 16: Kinetics II", 8.5, ("p2", "p3"))
        self.add_rule(r"\b(?:chiral|optical\s+isomer|enantiomer|racemic|plane-?polarised|polarimeter|aldehyde|ketone|carbonyl|2,4-dnph|2,4-dinitrophenylhydrazine|brady|tollens|fehling|iodoform|triiodomethane|lialh4|hydroxynitrile|nucleophilic\s+addition|acyl\s+chloride|ethanoyl\s+chloride|esterification|polyester|condensation\s+polymer)\b",
                      "Topic 17: Organic Chemistry II", 8.5, ("p2", "p3"))
        self.add_rule(r"\b(?:arene|benzene|kekul[eé]|enthalpy\s+of\s+hydrogenation|electrophilic\s+substitution|nitration|nitronium|friedel-?crafts|halogen\s+carrier|phenol|2,4,6-tribromophenol|phenylamine|basicity.*amine|amide|amino\s+acid|zwitterion|isoelectric|peptide|protein|polyamide|nylon|kevlar|grignard|rmgbr|dry\s+ether|recrystallisation|b[uü]chner|steam\s+distillation|methyl\s+benzoate)\b",
                      "Topic 18: Organic Chemistry III", 8.5, ("p2", "p3"))
        self.add_rule(r"\b(?:1h\s+nmr|13c\s+nmr|\bnmr\b|nuclear\s+magnetic\s+resonance|chemical\s+shift|\btms\b|tetramethylsilane|cdcl3|splitting\s+pattern|triplet|quartet|doublet|singlet|d2o\s+shake|chromatography|thin-?layer|hplc|gas\s+chromatography|gc-ms|retention\s+time|rf\s+value)\b",
                      "Topic 19: Modern Analytical Techniques II", 8.5, ("p2", "p3"))

    def domain_adjust(self, normed, focus, stem, opts, scores, year, category, qnum):
        lead = stem[:340]
        # 1. Period 3 melting temperatures graph / electronegativity & bonding -> Topic 2 Bonding & Structure
        if re.search(r"\b(?:melting\s+temperatures?\s+of\s+.*period\s+3|giant\s+covalent|metallic\s+bond|electronegativity\s+and\s+its\s+influence\s+on\s+bonding)\b", lead):
            t2 = self._resolve_topic("Topic 2: Bonding and Structure")
            t1 = self._resolve_topic("Topic 1: Atomic Structure and the Periodic Table")
            t4 = self._resolve_topic("Topic 4: Inorganic Chemistry and the Periodic Table")
            if t2:
                scores[t2] = scores.get(t2, 0.0) + 16.0
            if t1:
                scores[t1] *= 0.35
            if t4 and "electronegativity" in lead:
                scores[t4] *= 0.30
        # 2. Chromium / transition metal catalysts -> Topic 15 Transition Metals (NOT Topic 1 d-block intro)
        if category in ("p1", "p3") and re.search(r"\b(?:transition\s+metals?|chromium\s+and\s+chromium|ligand|complex\s+ion|catalysts\s+in\s+many\s+reactions)\b", lead):
            t15 = self._resolve_topic("Topic 15: Transition Metals")
            t1 = self._resolve_topic("Topic 1: Atomic Structure and the Periodic Table")
            if t15:
                scores[t15] = scores.get(t15, 0.0) + 14.0
            if t1 and "orbital" not in lead:
                scores[t1] *= 0.30
        # 3. Decomposition of N2O4 equilibrium -> Topic 11 (if Kc/Kp in question) else Topic 10 (NOT Topic 13)
        if category in ("p1", "p3") and re.search(r"\bdinitrogen\s+tetroxide\b", lead):
            t_eq = self._resolve_topic("Topic 11: Equilibrium II" if re.search(r"\b(?:kc|kp|partial\s+pressure|equilibrium\s+constant)\b", normed) else "Topic 10: Equilibrium I")
            t13 = self._resolve_topic("Topic 13: Energetics II")
            if t_eq:
                scores[t_eq] = scores.get(t_eq, 0.0) + 16.0
            if t13 and not re.search(r"\b(?:born-?haber|lattice\s+energy)\b", normed):
                scores[t13] *= 0.35
        # 4. Born-Haber / silver halide theoretical vs experimental lattice energy -> Topic 13 Energetics II
        if category in ("p1", "p3") and re.search(r"\b(?:born-?haber|born–haber|lattice\s+energy|gibbs|δg)\b", normed):
            t13 = self._resolve_topic("Topic 13: Energetics II")
            if t13:
                scores[t13] = scores.get(t13, 0.0) + 13.0
        # 5. Dissolved oxygen (Winkler manganese/thiosulfate redox titration) or electrochemical cell -> Topic 14 Redox II
        if category in ("p1", "p3") and re.search(r"\b(?:dissolved\s+molecular\s+oxygen|electrochemical\s+cell|standard\s+electrode\s+potential|iodine-?thiosulfate|manganate\(vii\)\s+titration)\b", normed):
            t14 = self._resolve_topic("Topic 14: Redox II")
            if t14:
                scores[t14] = scores.get(t14, 0.0) + 14.0
        # 6. Rate equation / Arrhenius / NO + O2 or I2 + propanone kinetics -> Topic 16 Kinetics II
        if category in ("p2", "p3") and re.search(r"\b(?:arrhenius|rate\s+equation|order\s+of\s+reaction|iodine\s+reacts\s+with\s+propanone|iodine\s+clock|initial\s+rate)\b", normed):
            t16 = self._resolve_topic("Topic 16: Kinetics II")
            t9 = self._resolve_topic("Topic 9: Kinetics I")
            if t16:
                scores[t16] = scores.get(t16, 0.0) + 14.0
            if t9:
                scores[t9] *= 0.35
        # 7. Analysis of organic compounds / 1H NMR / 13C NMR / chromatography -> Topic 19 Modern Analytical II
        if category in ("p2", "p3") and re.search(r"\b(?:nmr|1h\s+nmr|13c\s+nmr|chromatography|chemical\s+shift|splitting\s+pattern|analysis\s+of\s+some\s+organic)\b", normed):
            t19 = self._resolve_topic("Topic 19: Modern Analytical Techniques II")
            t18 = self._resolve_topic("Topic 18: Organic Chemistry III")
            if t19:
                scores[t19] = scores.get(t19, 0.0) + 16.0
            if t18 and re.search(r"\banalysis\s+of\s+some\s+organic\b", lead):
                scores[t18] *= 0.35
        # 8. Paper 2 hydrocarbons empirical/combustion -> Topic 6 Organic I (NOT Topic 18 Arenes/Nitrogen)
        if category in ("p2", "as2") and re.search(r"\babout\s+some\s+hydrocarbons\b", lead) and not re.search(r"\b(?:benzene|arene|phenyl)\b", normed):
            t6 = self._resolve_topic("Topic 6: Organic Chemistry I")
            t18 = self._resolve_topic("Topic 18: Organic Chemistry III")
            if t6:
                scores[t6] = scores.get(t6, 0.0) + 14.0
            if t18:
                scores[t18] *= 0.25
        # 9. Paper 2 Q3 molar masses / mass spec / IR without NMR -> Topic 7 Modern Analytical I
        if category in ("p2", "as2") and re.search(r"\b(?:molar\s+masses\s+of\s+three\s+organic|high\s+resolution\s+mass|infrared\s+spectrum)\b", lead) and not re.search(r"\bnmr\b", normed):
            t7 = self._resolve_topic("Topic 7: Modern Analytical Techniques I")
            if t7:
                scores[t7] = scores.get(t7, 0.0) + 14.0


# ========================================================================
# 4d. EDEXCEL INTERNATIONAL GCSE CHEMISTRY (4CH1, 2017 SPEC, PAPERS 1C / 2C)
# ========================================================================
class ChemEdexcelIGCSEAnalyzer(BaseAnalyzer):
    """Analyzer for Pearson Edexcel International GCSE Chemistry (9-1) 4CH1.

    The 28 sub-topics of the specification (1a-1i, 2a-2h, 3a-3c, 4a-4h). Sub-topics made only of Chemistry-only
    'C' statements (metallic bonding, electrolysis, extraction of metals, alcohols, carboxylic acids, esters) are
    locked to Paper 2C through topics.json `categories`; everything else can appear on both papers.
    """

    subject_key = "chem_edexcel_igcse"
    use_chem_norm = True

    def _init_domain_rules(self):
        R = self.add_rule
        # 1 Principles of chemistry
        R(r"\b(?:arrangement|movement)\s+(?:and\s+\w+\s+)?of\s+(?:the\s+)?particles|\bdiffus\w+|\bsublim\w+|solubility\s+curve|g\s+per\s+100\s*g|saturated\s+solution|interconversion", "States of matter", 8.0)
        R(r"\bchromatogra\w+|\brf\s+value|solvent\s+front|simple\s+distillation|pure\s+substance|element,\s+compound\s+or\s+mixture|melts?\s+over\s+a\s+range", "Elements, compounds and mixtures", 8.0)
        R(r"\bsub-?atomic|relative\s+(?:mass|charge)\s+of|mass\s+number|\bisotopes?\b|isotopic\s+abundance|calculate\s+the\s+relative\s+atomic\s+mass", "Atomic structure", 8.0)
        R(r"electronic\s+configuration|position\s+in\s+the\s+periodic\s+table|groups?\s+and\s+periods?|noble\s+gases?\s+(?:do\s+not|are\s+unreactive)|similar\s+chemical\s+properties|acid-?base\s+character", "The Periodic Table", 7.0)
        R(r"percentage\s+yield|empirical\s+formula|molecular\s+formula|reacting\s+masses?|water\s+of\s+crystallisation|molar\s+volume|24\s*(?:000\s*cm|dm)|mol\s*/\s*dm|amount\s+of\s+substance|calculate\s+the\s+(?:mass|number\s+of\s+moles|volume)", "Chemical formulae, equations and calculations", 7.5)
        R(r"ionic\s+bond|ions\s+are\s+formed|electron\s+transfer|giant\s+ionic|ionic\s+lattice|oppositely\s+charged\s+ions", "Ionic bonding", 8.0)
        R(r"covalent\s+bond|shared\s+pairs?|simple\s+molecular|intermolecular\s+forces|giant\s+covalent|\bfullerene|\bc60\b", "Covalent bonding", 8.0)
        R(r"metallic\s+(?:bond|bonding|lattice)|delocalised\s+electrons|sea\s+of\s+electrons|\bmalleab\w+", "Metallic bonding", 9.0, ("p2",))
        R(r"\belectroly\w+|\bcathode|\banode|inert\s+electrodes?|lead\(ii\)\s+bromide|half-?equations?\s+.*electrode", "Electrolysis", 9.5, ("p2",))
        # 2 Inorganic chemistry
        R(r"\bgroup\s+1\b|alkali\s+metals?|\b(?:rubidium|caesium|francium)\b", "Group 1 (alkali metals)", 8.5)
        R(r"\bgroup\s+7\b|\bhalogens?\b|\bastatine\b|halide\s+(?:ions?|solutions?)", "Group 7 (halogens)", 8.5)
        R(r"percentage\s+(?:by\s+volume\s+)?of\s+oxygen|oxygen\s+in\s+(?:the\s+)?air|dry\s+air|greenhouse\s+gas|climate\s+change|global\s+warming|iron\s+wool|thermal\s+decomposition\s+of\s+(?:copper|metal|zinc)", "Gases in the atmosphere", 8.0)
        R(r"reactivity\s+series|order\s+of\s+reactivity|\brust(?:s|ing)?\b|\bgalvanis\w+|sacrificial|oxidising\s+agent|reducing\s+agent|\bredox\b", "Reactivity series", 8.0)
        R(r"\bextract\w*|\bores?\b|blast\s+furnace|\bbauxite|\bcryolite|\bhaematite|\balloys?\b|stainless\s+steel|mild\s+steel", "Extraction and uses of metals", 8.5, ("p2",))
        R(r"\btitrat\w+|\bburette|phenolphthalein|methyl\s+orange|universal\s+indicator|ph\s+scale", "Acids, alkalis and titrations", 8.0)
        R(r"pure,?\s+dry\s+(?:sample|crystals)|soluble\s+salt|insoluble\s+salt|proton\s+(?:donor|acceptor|transfer)|prepare\s+(?:a\s+)?(?:sample\s+of\s+)?(?:pure\s+)?(?:hydrated\s+)?(?:copper|lead|zinc|magnesium)", "Acids, bases and salt preparations", 8.5)
        R(r"flame\s+test|test\s+for\s+(?:the\s+)?(?:gas|ion|presence|chlorine|hydrogen|oxygen|ammonia|carbon\s+dioxide|water)|acidified\s+(?:silver\s+nitrate|barium\s+chloride)|damp\s+(?:red\s+)?litmus|(?:glowing|lighted)\s+splint|squeaky\s+pop|\blimewater|describe\s+(?:a\s+|the\s+)?tests?\b|tests?\s+(?:that\s+\w+\s+should\s+do\s+)?to\s+(?:confirm|identify|show|distinguish)", "Chemical tests", 8.5)
        # 3 Physical chemistry
        R(r"\bexothermic|\bendothermic|calorimet\w+|q\s*=\s*mc|molar\s+enthalpy|enthalpy\s+change|bond\s+energ\w+|energy\s+level\s+diagram|polystyrene\s+cup", "Energetics", 8.5)
        R(r"rate\s+of\s+(?:the\s+)?reaction|collision\s+theory|frequency\s+of\s+(?:successful\s+)?collisions|marble\s+chips|surface\s+area|gas\s+syringe|catalytic\s+decomposition\s+of\s+hydrogen\s+peroxide|activation\s+energy", "Rates of reaction", 8.5)
        R(r"\breversible|⇌|dynamic\s+equilibrium|position\s+of\s+(?:the\s+)?equilibrium|forward\s+(?:and\s+(?:reverse|backward)\s+)?reaction", "Reversible reactions and equilibria", 9.0)
        # 4 Organic chemistry
        R(r"homologous\s+series|functional\s+group|\bisomers?\b|\bisomerism|general\s+formula|iupac", "Introduction to organic chemistry", 6.5)
        R(r"crude\s+oil|refinery\s+gases|\bgasoline|\bkerosene|\bbitumen|\bviscosity|incomplete\s+combustion|carbon\s+monoxide|acid\s+rain|\bcracking|\bcracked", "Crude oil", 8.5)
        R(r"\balkanes?\b|ultraviolet|uv\s+(?:light|radiation)|mono-?substitution", "Alkanes", 8.0)
        R(r"\balkenes?\b|bromine\s+water|\bdibromo\w+|\bunsaturated", "Alkenes", 8.0)
        R(r"\balcohols?\b|\bethanol\b|\bfermentation|\byeast|potassium\s+dichromate|phosphoric\s+acid", "Alcohols", 8.5, ("p2",))
        R(r"carboxylic\s+acids?|ethanoic\s+acid|\bvinegar|propanoic\s+acid|butanoic\s+acid|methanoic\s+acid", "Carboxylic acids", 8.5, ("p2",))
        R(r"\besters?\b|ethyl\s+ethanoate|esterification", "Esters", 9.0, ("p2",))
        R(r"\bpolymers?\b|\bmonomers?\b|repeat\s+unit|poly\(|\bpolyesters?\b|biopolyester|\bdiol\b|dicarboxylic", "Synthetic polymers", 9.0)
        # --- added 2026-12-09 from a hand-labelled audit of all 393 4CH1 questions (tools/audit_4ch1.py) ---
        R(r"(?:piece|lump)\s+of\s+(?:lithium|sodium|potassium|rubidium|caesium)\b(?!\s+(?:chloride|permanganate|hydroxide|carbonate|nitrate|sulfate|oxide|iodide|bromide))|\b(?:lithium|sodium|potassium|caesium)\s+(?:reacts?|is\s+added)\s+(?:with|to)\s+(?:cold\s+)?water|\btrough\b", "Group 1 (alkali metals)", 9.0)
        R(r"changes?\s+in\s+(?:the\s+)?electron(?:ic)?\s+configurations?|in\s+terms\s+of\s+electrons[^.]{0,80}\bions?\b|form(?:s|ing)?\s+(?:the\s+)?ions\s+in|cations?\s+and\s+(?:the\s+)?anions?|ionic\s+compounds?", "Ionic bonding", 9.0)
        R(r"methods?\s+(?:used\s+)?(?:to|in\s+the)\s+separat\w+|separation\s+of\s+mixtures|separate\s+(?:the\s+)?mixtures?|elements?,\s+(?:mixtures?|compounds?)\s+(?:and|or)\s+(?:mixtures?|compounds?)|(?:an?\s+)?element,\s+(?:an?\s+)?(?:mixture|compound)\s+or|represents?\s+a\s+mixture|name\s+a\s+(?:mixture|compound)|give\s+the\s+name\s+of\s+a\s+(?:mixture|compound)", "Elements, compounds and mixtures", 9.0)
        R(r"(?:dry|pure)\s+crystals\s+of|prepare\s+(?:some\s+)?(?:\w+\s+){0,3}crystals|insoluble\s+salt|precipitat\w+\s+reaction", "Acids, bases and salt preparations", 8.5)
        R(r"crystal[^.]{0,60}(?:placed|added|put)[^.]{0,60}(?:water|beaker)|spreads?\s+(?:out\s+)?throughout|two\s+processes\s+that\s+cause", "States of matter", 8.0)
        R(r"organic\s+compounds?|displayed\s+formulae\s+of\s+(?:some|six|five|four|these)", "Introduction to organic chemistry", 7.0)
        R(r"nitrogen\s+monoxide|car\s+engines?|percentage\s+composition\s+by\s+volume|mixture\s+of\s+(?:three\s+)?gases|noble\s+gas(?:es)?|group\s+0", "Gases in the atmosphere", 7.0)
        R(r"hydrogen\s+peroxide[^.]{0,120}catalyst|catalyst[^.]{0,120}hydrogen\s+peroxide", "Rates of reaction", 8.0)
        R(r"use\s+the\s+periodic\s+table\s+to\s+help|positions?\s+of\s+(?:some\s+)?elements\s+in\s+(?:part\s+of\s+)?the\s+periodic\s+table", "The Periodic Table", 8.0)

    def domain_adjust(self, normed, focus, stem, opts, scores, year, category, qnum):
        lead = stem[:340]

        def boost(name, add=0.0, mul=None):
            t = self._resolve_topic(name)
            if not t:
                return
            if mul is not None and t in scores:
                scores[t] *= mul
            if add:
                scores[t] = scores.get(t, 0.0) + add

        # 1. Titration calculations: the calculation (mol/dm3) is 1e, the method (burette, indicator) 2f
        if re.search(r"\btitrat", normed) and re.search(r"mol\s*/\s*dm|concentration\s+of|calculate\s+the\s+(?:amount|number\s+of\s+moles)", normed):
            if re.search(r"\b(?:describe|explain)\s+how\s+to\s+carry\s+out|burette|indicator", lead):
                boost("Acids, alkalis and titrations", 6.0)
            else:
                boost("Chemical formulae, equations and calculations", 6.0)
        # 2. Electrolysis questions mention ions / oxidation: keep them in 1i, not 1f / 2d
        if category == "p2" and re.search(r"\belectroly", lead):
            boost("Electrolysis", 10.0)
            boost("Reactivity series", mul=0.4)
            boost("Ionic bonding", mul=0.5)
        # 3. Fractional distillation of crude oil is 4b, not the separation technique 1b
        if re.search(r"crude\s+oil|fractions?\b.*(?:refinery|gasoline|kerosene|diesel|bitumen)", normed):
            boost("Crude oil", 8.0)
            boost("Elements, compounds and mixtures", mul=0.35)
        # 4. Ethanol made from ethene + steam is 4e (Alcohols), not 4d (Alkenes)
        if category == "p2" and re.search(r"ethene\s+(?:and|with|reacts\s+with)\s+steam|hydration\s+of\s+ethene|manufacture\s+of\s+ethanol", normed):
            boost("Alcohols", 9.0)
            boost("Alkenes", mul=0.45)
        # 5. Halogen displacement is Group 7, metal displacement is the reactivity series
        if re.search(r"displace", normed):
            if re.search(r"\b(?:chlorine|bromine|iodine|halide|halogen)\b", normed) and not re.search(r"\b(?:copper|zinc|magnesium|iron)\s+(?:sulfate|nitrate|chloride|oxide)", normed):
                boost("Group 7 (halogens)", 7.0)
                boost("Reactivity series", mul=0.5)
            else:
                boost("Reactivity series", 6.0)
        # 6. Energy profile with activation energy and ΔH: Energetics; with collisions/catalyst comparison: Rates
        if re.search(r"activation\s+energy", normed):
            if re.search(r"collision|rate|faster|catalyst", normed):
                boost("Rates of reaction", 5.0)
            elif re.search(r"δh|∆h|exothermic|endothermic|enthalpy", normed):
                boost("Energetics", 5.0)
        # 7. "This question is about the reactivities of metals": 2d, even when part (b) says 'exothermic'
        if re.search(r"reactivit(?:y|ies)\s+of\s+(?:some\s+)?metals|order\s+of\s+reactivity|reactivity\s+series", lead):
            boost("Reactivity series", 12.0)
            boost("Energetics", mul=0.5)
        # 8. Nitrogen / oxygen in the atmosphere is 2c; 'oxides of nitrogen' alone must not pull it into 4b
        if re.search(r"percentage\s+(?:by\s+volume\s+)?of\s+(?:nitrogen|oxygen|argon)|in\s+the\s+atmosphere|\bdry\s+air\b", normed) \
                and not re.search(r"crude\s+oil|fractions?\b|\bcracking", normed):
            boost("Gases in the atmosphere", 12.0)
            boost("Crude oil", mul=0.3)
        # 9. Questions about alkenes / hydrocarbons that end with a polymer part stay in 4c / 4d
        if re.search(r"\balkenes?\b|about\s+hydrocarbons", lead) and not re.search(r"\bpolymer", lead):
            boost("Alkenes", 6.0)
            boost("Synthetic polymers", mul=0.6)
        # 10. Polyester from a diol + dicarboxylic acid is 4h even though it names acids / alcohols
        if re.search(r"\bpolyester|condensation\s+polymer|\bdiol\b|dicarboxylic", normed):
            boost("Synthetic polymers", 10.0)
            boost("Esters", mul=0.5)
            boost("Carboxylic acids", mul=0.5)
            boost("Alcohols", mul=0.5)
        # 11. Esters / esterification use the ⇌ sign: that makes them 4g, not 3c
        if category == "p2" and re.search(r"\besters?\b|esterification", lead):
            boost("Esters", 10.0)
            boost("Reversible reactions and equilibria", mul=0.4)
        # 12. An equilibrium question quotes ΔH: it stays 3c, not 3a
        if re.search(r"equilibrium|⇌|\breversible", lead):
            boost("Reversible reactions and equilibria", 8.0)
            boost("Energetics", mul=0.5)
        # 13. Separating mixtures is 1b even when the box lists "fractional distillation"
        if re.search(r"separat\w+\s+(?:of\s+)?mixtures?|methods?\s+(?:used\s+)?(?:to|in\s+the)\s+separat", lead) \
                and not re.search(r"crude\s+oil", lead):
            boost("Elements, compounds and mixtures", 10.0)
            boost("Crude oil", mul=0.35)
        # 14. Preparing crystals of a salt: 2g, even though the first part asks for ion formulae
        if re.search(r"crystals|pure,?\s+dry\s+sample", lead) and re.search(r"prepar\w*|make\s+(?:some\s+)?(?:dry\s+)?(?:\w+\s+)?crystals|obtain\s+(?:a\s+)?(?:pure\s+)?(?:dry\s+)?(?:sample|crystals)", lead) \
                and not re.search(r"water\s+of\s+crystallisation|value\s+of\s+x|colourless\s+liquid", lead):
            boost("Acids, bases and salt preparations", 8.0)
            boost("Chemical formulae, equations and calculations", mul=0.6)
            boost("Chemical tests", mul=0.6)
        # 15. A Group 1 metal dropped into water: 2a, not 2f (the indicator) or 3a
        if re.search(r"(?:piece|lump)\s+of\s+(?:lithium|sodium|potassium)(?!\s+(?:chloride|permanganate|hydroxide|carbonate|nitrate|sulfate|oxide))|\btrough\b", lead) or re.search(r"group\s+1|alkali\s+metals", lead):
            boost("Group 1 (alkali metals)", 10.0)
            boost("Acids, alkalis and titrations", mul=0.5)
            boost("Energetics", mul=0.5)
        # 16. Gases in air named in a box / pie chart: 2c, the 'carbon monoxide' option must not make it crude oil
        if re.search(r"gases\s+in\s+(?:the\s+)?(?:air|atmosphere)|about\s+gases|names\s+of\s+some\s+gases", lead) \
                and not re.search(r"crude\s+oil|fraction", lead):
            boost("Gases in the atmosphere", 10.0)
            boost("Crude oil", mul=0.3)
        # 18. Electron changes when atoms form ions: 1f, not 1d (the shared words are "electronic configuration")
        if re.search(r"electron(?:ic)?\s+configurations?|in\s+terms\s+of\s+electrons", normed) and \
                re.search(r"form\w*\s+(?:the\s+)?ions|ionic\s+(?:compound|bond)|lose|gain|transfer", normed):
            boost("Ionic bonding", 8.0)
            boost("The Periodic Table", mul=0.55)
        # 19. Getting salt (or water) out of a mixture is separation (1b), not salt preparation (2g) or a test (2h)
        if re.search(r"mixture\s+of\s+(?:salt|sand|rock\s+salt)|(?:salt|sand)\s+and\s+(?:sand|salt|water)\b|obtain\s+pure\s+water|simple\s+distillation|fractional\s+distillation\s+(?:of|to\s+separate)\s+(?:a\s+)?(?:mixture|ethanol|water)", normed) \
                and not re.search(r"crude\s+oil", normed):
            boost("Elements, compounds and mixtures", 9.0)
            boost("Acids, bases and salt preparations", mul=0.5)
            boost("Chemical tests", mul=0.7)
        # 17. Organic compounds shown as displayed formulae: 4a-4d, not the formula-counting topic 1e
        if re.search(r"organic\s+compounds?|displayed\s+formulae", lead):
            boost("Chemical formulae, equations and calculations", mul=0.6)
            boost("Synthetic polymers", mul=0.7)

    # ---------------------------------------------------------------- 4CH1: score by marks
    # A 4CH1 question is one theme in several parts, (a) (b) (c) ..., each with its marks printed "(2)".
    # Scoring the whole text lets a 1-mark aside in part (d) ("test for ...", "calculate the mass") outvote
    # a 6-mark part (a). So each part is scored on its own, normalised, and weighted by its marks; the lead
    # (the text before (a), usually "This question is about ...") counts as a part worth LEAD_MARKS.
    LEAD_MARKS = 4.0
    _PART_RE = re.compile(r"\(([a-h])\)(?=\s|[a-z(])")      # "(b) Calculate", "(b)calculate", "c10h16(a)", "(a)(i)"
    _MARK_RE = re.compile(r"\((\d{1,2})\)")                   # "(2)" also when answer lines follow: "(2)1 2"
    _ABOUT_RE = re.compile(r"this\s+(?:question|is\s+a\s+question)\s+is\s+about\s+([^.\n(]{3,80})")   # stop before part (a)

    def score_text(self, text, year=None, category=None, qnum=None, explain=False):
        whole = super().score_text(text, year=year, category=category, qnum=qnum, explain=explain)
        if explain:
            return whole
        normed = self.normalize(text)
        cuts, want = [], "a"                 # only (a), (b), (c) ... in order: "(g)" is also a state symbol
        for m in self._PART_RE.finditer(normed):
            if m.group(1) == want:
                cuts.append(m.start())
                want = chr(ord(want) + 1)
        if len(cuts) < 2:
            return whole
        pieces = [(normed[:cuts[0]], self.LEAD_MARKS)]
        for i, a in enumerate(cuts):
            seg = normed[a:cuts[i + 1] if i + 1 < len(cuts) else len(normed)]
            marks = sum(int(x) for x in self._MARK_RE.findall(seg)) or 1
            pieces.append((seg, float(marks)))
        vote: dict[str, float] = {}
        for i, (seg, w) in enumerate(pieces):
            if len(seg) < 25:
                continue
            sc = super().score_text(seg, year=year, category=category, qnum=qnum)
            top = max(sc.values()) if sc else 0.0
            if top < (10.0 if i == 0 else 4.0):   # a part with no real evidence doesn't vote; the lead needs a clear rule hit
                continue
            for t, v in sc.items():
                if v > 0:
                    vote[t] = vote.get(t, 0.0) + w * (v / top) ** 2
        about = self._ABOUT_RE.search(normed[:300])
        if about:
            sc = super().score_text(about.group(1), year=year, category=category, qnum=qnum)
            top = max(sc.values()) if sc else 0.0
            if top >= 8.0:                        # only when "about ..." clearly names a topic (a rule-level hit)
                for t, v in sc.items():
                    if v > 0:
                        vote[t] = vote.get(t, 0.0) + 2.0 * self.LEAD_MARKS * (v / top)
        if not vote:
            return whole
        w_top = max(whole.values()) or 1.0
        v_top = max(vote.values())
        # final = 40 % whole-text evidence + 60 % mark-weighted part vote, on the whole-text scale
        return {t: 0.4 * whole.get(t, 0.0) + 0.6 * w_top * vote.get(t, 0.0) / v_top for t in whole}


class ChemEdexcelIGCSEModularAnalyzer(ChemEdexcelIGCSEAnalyzer):
    """Analyzer for the modular 4XCH1 route: the same 182 statements as 4CH1, split into Unit 1 / Unit 2.

    The 4CH1 rules that were locked to Paper 2C are not meaningful here - each modular unit paper takes
    both the first and the second part of the four chemistry areas - so the paper locks are dropped
    rather than inventing modular equivalents.
    """

    subject_key = "chem_edexcel_igcse_modular"

    def _init_domain_rules(self):
        super()._init_domain_rules()
        self.domain_rules = [(rx, target, boost, None) for rx, target, boost, _cats in self.domain_rules]


# ---------------------------------------------------------------- Factory
ANALYZERS: dict[str, type[BaseAnalyzer]] = {
    "physics": PhysicsAnalyzer,
    "chem_o": ChemOAnalyzer,
    "bio_o": BioOAnalyzer,
    "chem_a": ChemAAnalyzer,
    "chem_edexcel": ChemEdexcelAnalyzer,
    "chem_edexcel_linear": ChemEdexcelLinearAnalyzer,
    "chem_edexcel_igcse": ChemEdexcelIGCSEAnalyzer,
    "chem_edexcel_igcse_modular": ChemEdexcelIGCSEModularAnalyzer,
    "bio_a": BioAAnalyzer,
    "psych_a": PsychAAnalyzer,
    "maths_cie": MathsCIEAnalyzer,
    "maths": MathsEdexcelAnalyzer,
}


def get_analyzer(topics_data: dict, examples: list[tuple[str, str]] | None = None,
                 subject: str | None = None) -> BaseAnalyzer:
    key = (subject or SUBJECT).strip().lower()
    cls = ANALYZERS.get(key, BaseAnalyzer)
    return cls(topics_data, examples=examples)
