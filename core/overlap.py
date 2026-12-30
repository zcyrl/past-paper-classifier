"""Questions of one test that answer each other.

Two things to keep apart when a test is picked (core/exam_rules.py pick):
  - a leak: a multiple-choice question prints what a structured question asks for. "What is the equation for aerobic
    respiration?" with the four equations as options gives away every "State the balanced equation" of Paper 4;
  - a repeat: two multiple-choice questions on the very same fact, in other words.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from itertools import permutations

from . import cut as C

_ARROW = re.compile(r"\s*(?:→|⟶|⇌|⇋|\uf0ae|\uf0be\uf0ae|->|-->|⎯→)\s*")
_ELEMENT = (r"(?:He|Li|Be|Ne|Na|Mg|Al|Si|Cl|Ar|Ca|Cr|Mn|Fe|Co|Ni|Cu|Zn|Br|Ag|Sn|Ba|Pb|Hg|Pt|Kr|Sr|Cs|Rb|Ti|"
            r"H|B|C|N|O|F|P|S|K|I|V)")
_FORMULA = rf"\d*(?:{_ELEMENT}\d*|\((?:{_ELEMENT}\d*)+\)\d*)+"
_CHEMICAL = re.compile(rf"({_FORMULA}(?:\+{_FORMULA})*)→({_FORMULA}(?:\+{_FORMULA})*)")
_WORDS = re.compile(r"([a-z][a-z ]+(?:\+ ?[a-z][a-z ]+)*)→ ?([a-z][a-z ]+(?:\+ ?[a-z][a-z ]+)*)")
_STATE = re.compile(r"\(\s*(?:aq|s|l|g|I)\s*\)")
RUN = 7                 # this many words in a row, both in a question and in another one's answer, is a leak
SAME = 0.6              # word overlap (idf cosine) from which two multiple-choice questions ask the same thing

_STOP = set("a an the of to in on at by for from and or is are was were be been which what how why when where that this "
            "these those it its as with not no row rows shows show shown describes describe correct correctly diagram "
            "statement statements question following key only both then than does do has have".split())


def _flat(text: str) -> str:
    """Formulas without spaces, one kind of arrow, no state symbols: 'C 6 H 12 O 6 (aq) →' -> 'C6H12O6→'."""
    return re.sub(r"\s+", "", _ARROW.sub("→", _STATE.sub("", text or "")))


def equations(text: str) -> set[tuple[tuple[str, ...], tuple[str, ...]]]:
    """The chemical and word equations in a text, as (left side, right side), whatever the order of the substances."""
    out = set()
    for a, b in _CHEMICAL.findall(_flat(text)):
        out.add((tuple(sorted(a.split("+"))), tuple(sorted(b.split("+")))))
    low = re.sub(r"\s+", " ", _ARROW.sub("→", (text or "").lower()))
    for a, b in _WORDS.findall(low):
        left, right = ([re.sub(r"\s+", "", x) for x in side.split("+")] for side in (a, b))
        if len(left) + len(right) >= 3:
            out.add((tuple(sorted(left)), tuple(sorted(right))))
    return out


def _prints(text: str, eq) -> bool:
    """Does this text contain the equation? (The option letters stick to the formulas, so look for it in the text
    instead of reading the equations of the text.)"""
    flat = _flat(text)
    if eq[0][0].islower():
        flat = flat.lower()
    elif len(eq[0]) + len(eq[1]) >= 4 and "→" in flat and sum(x in flat for x in eq[0] + eq[1]) >= 3:
        return True                              # "X + 6O2 → 6CO2 + Y": the options fill the gaps
    if "→" not in flat or max(len(eq[0]), len(eq[1])) > 4:
        return False
    return any("+".join(a) + "→" + "+".join(b) in flat for a in permutations(eq[0]) for b in permutations(eq[1]))


def _asked(text: str) -> set[str]:
    """What the equations a question speaks of are for: 'balanced chemical equation for aerobic respiration'."""
    low = re.sub(r"\s+", " ", (text or "").lower())
    out = set()
    for m in re.findall(r"equation (?:for|of|to show|that shows|which shows) ((?:[a-z]+ ?){1,8})", low):
        w = [x for x in m.split() if x not in _STOP and x not in ("reaction", "process", "reactions", "chemical")]
        if w:
            out.add(" ".join(w[:2]))
    return out


def _runs(text: str) -> set[tuple[str, ...]]:
    w = re.findall(r"[a-z]{2,}", (text or "").lower())
    return {tuple(w[i:i + RUN]) for i in range(len(w) - RUN + 1)}


class Answers:
    """What the structured questions of a test ask for: equations and phrases that must not be printed elsewhere."""

    def __init__(self, questions):
        self.equations, self.runs, self.asked = set(), set(), set()
        for q in questions:
            text = q.get("part_text") or q.get("text") or ""
            try:
                answer = C._clip_text(q["ms_src"], q["ms_segs"]) if q.get("ms_src") and q.get("ms_segs") else ""
            except (OSError, RuntimeError, ValueError):       # the mark scheme is not on this computer
                answer = ""
            self.equations |= equations(answer) | equations(text)
            self.runs |= _runs(answer)
            self.asked |= _asked(text)

    def leaked_by(self, q: dict) -> bool:
        text = q.get("text") or ""
        return (any(_prints(text, eq) for eq in self.equations) or bool(self.runs & _runs(text))
                or bool(self.asked & _asked(text)))


class Repeats:
    """Which multiple-choice questions of a pool ask the same thing."""

    def __init__(self, pool):
        self._vec: dict[str, dict[str, float]] = {}
        words = {q["uid"]: Counter(self._words(q.get("text") or "")) for q in pool}
        df = Counter(w for c in words.values() for w in c)
        n = len(words) or 1
        for uid, c in words.items():
            v = {w: math.log((n + 1) / (df[w] + 0.5)) for w in c}
            size = math.sqrt(sum(x * x for x in v.values())) or 1.0
            self._vec[uid] = {w: x / size for w, x in v.items()}

    @staticmethod
    def _words(text: str) -> list[str]:
        return [re.sub(r"(?:ing|ed|es|s|e)$", "", w) for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in _STOP]

    def alike(self, a: dict, b: dict) -> float:
        x, y = self._vec.get(a["uid"], {}), self._vec.get(b["uid"], {})
        if len(y) < len(x):
            x, y = y, x
        return sum(v * y.get(w, 0.0) for w, v in x.items())

    def repeated(self, q: dict, others) -> bool:
        return any(self.alike(q, o) >= SAME for o in others)
