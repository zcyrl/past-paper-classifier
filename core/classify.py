"""Topic classification (keywords + learning from your corrections) and duplicate detection."""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict

from .config import is_mcq, TOPICS_FILE, SESSION_ORDER, SUBJECT

UNCLASSIFIED = "Unclassified"

STOP = set("""the a an and or of to in on at for is are was were be been by with as that this which
what when where from it its into than then there these those their they them one two three four
five six also each other some any all can could would should will shall may might must not no
use used using show shown shows fig table figure state explain describe calculate suggest give
answer marks mark total question part below above following student students diagram value""".split())


# ---------------------------------------------------------------- topics file
def load_topics() -> dict:
    return json.loads(TOPICS_FILE.read_text(encoding="utf-8"))


def save_topics(data: dict):
    TOPICS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def topic_list(data=None):
    """[(unit, topic, keywords)] in booklet order."""
    data = data or load_topics()
    return [(u["name"], t["name"], t.get("keywords", {})) for u in data["units"] for t in u["topics"]]


def is_included(unit: dict, topic: dict | None = None) -> bool:
    """Ticked on the Topics page. A unit that is off switches off all its topics; no flag means included."""
    if unit.get("include", True) is False:
        return False
    return topic is None or topic.get("include", True) is not False


def included_topics(data=None) -> list:
    """Topic names (booklet order) that are ticked to go into booklets."""
    data = data or load_topics()
    return [t["name"] for u in data["units"] for t in u["topics"] if is_included(u, t)]


def set_included(data: dict, unit_name: str, topic_name: str | None, on: bool) -> dict:
    """Tick / untick a unit (topic_name None) or one topic. Keeps the file clean: 'include' is only written when off."""
    for u in data["units"]:
        if u["name"] != unit_name:
            continue
        target = u if topic_name is None else next((t for t in u["topics"] if t["name"] == topic_name), None)
        if target is not None:
            if on:
                target.pop("include", None)
            else:
                target["include"] = False
    return data


def topic_years(data=None) -> dict:
    """topic -> (from, to) if the topic or its unit has its own year range, else None."""
    data = data or load_topics()
    out = {}
    for u in data["units"]:
        for t in u["topics"]:
            y = t.get("years") or u.get("years")
            out[t["name"]] = (int(y[0]), int(y[1])) if y else None
    return out


def topic_categories(data=None) -> dict:
    """topic -> list of paper types it may take questions from (None = any).
    Set on a unit (or topic) in topics.json, e.g. "categories": ["a2"] for the A Level chapters of 9701."""
    data = data or load_topics()
    out = {}
    for u in data["units"]:
        for t in u["topics"]:
            cats = t.get("categories") or u.get("categories")
            out[t["name"]] = list(cats) if cats else None
    return out


def topics_for(category, data=None):
    """Topic names (booklet order) that can hold questions of this paper type."""
    cats = topic_categories(data)
    return [t for t in topic_names(data) if not cats.get(t) or category in cats[t]]


def topic_aliases(data=None) -> dict:
    """old (merged) topic name -> current name"""
    data = data or load_topics()
    return {a: t["name"] for u in data["units"] for t in u["topics"] for a in t.get("aliases", [])}


def apply_aliases(c):
    from .db import rename_topic
    for old, new in topic_aliases().items():
        rename_topic(c, old, new)
    # questions whose topic itself contains its own "also needs" entry
    for uid, topic, also in c.execute("SELECT uid, topic, also_topics FROM questions").fetchall():
        lst = json.loads(also or "[]")
        if topic in lst:
            lst.remove(topic)
            c.execute("UPDATE questions SET also_topics=? WHERE uid=?", (json.dumps(lst), uid))


def twin_groups(data=None) -> dict:
    """topic -> {paper: [topics]} for chapters that exist in more than one booklet (maths 1H / 2H)."""
    data = data or load_topics()
    out = {}
    for g in data.get("twins", []):
        for names in g.values():
            for n in names:
                out[n] = g
    return out


def apply_twin(topic, paper, clf, text, twins):
    """A question goes to the twin chapter of the booklet its own paper belongs to."""
    g = twins.get(topic)
    if not g or not paper:
        return topic
    allowed = g.get(paper)
    if not allowed or topic in allowed:
        return topic
    if len(allowed) == 1:
        return allowed[0]
    sc = clf.kw_scores(text)
    return max(allowed, key=lambda t: sc.get(t, 0))


def paper_of(r) -> str:
    comp = (r["component"] or "").upper()
    return comp[:2] if SUBJECT == "maths" else ""


def topic_names(data=None):
    return [t for _, t, _ in topic_list(data)]


def _kw_regex(kw: str):
    return re.compile(_kw_pattern(kw).replace(r"\ ", r"\s+"))


def _kw_pattern(kw: str):
    kw = kw.lower().strip()
    if not re.search(r"[a-z0-9]", kw):       # symbols only: %, ∩, √ ...
        return re.escape(kw)
    if kw.endswith("!"):                      # exact word (plural allowed): "moment!" != momentum
        return r"(?<![a-z0-9])" + re.escape(kw[:-1]) + r"(?:s|es)?(?![a-z0-9])"
    if len(kw) <= 3:
        return r"(?<![a-z0-9])" + re.escape(kw) + r"s?(?![a-z0-9])"
    return r"(?<![a-z0-9])" + re.escape(kw)


class Classifier:
    def __init__(self, topics_data=None, examples=None):
        from .subject_algo import get_analyzer
        self._data = topics_data or load_topics()
        self.topics = topic_list(self._data)
        self.years = topic_years(self._data)
        self.cats = topic_categories(self._data)
        self.analyzer = get_analyzer(self._data, examples=examples)
        self.patterns = [(t, [(_kw_regex(k), float(w), k) for k, w in kws.items() if k.strip()])
                         for _, t, kws in self.topics]
        self.centroids = self.analyzer.centroids
        self.idf = self.analyzer.idf

    # -- keyword + subject-domain score
    def kw_scores(self, text: str, explain=False, year: int | None = None, category: str | None = None) -> dict:
        return self.analyzer.score_text(text, year=year, category=category, explain=explain)

    def blocked(self, t, year=None, category=None) -> bool:
        """True if topic t can't take a question of this year / paper type."""
        return self.analyzer.blocked(t, year, category)

    def predict(self, text: str, year: int | None = None, category: str | None = None, qnum: int | None = None):
        return self.analyzer.predict(text, year=year, category=category, qnum=qnum)

    def decode_paper(self, paper_questions: list[dict], year: int | None = None, category: str | None = None):
        return self.analyzer.decode_paper(paper_questions, year=year, category=category)


PART_RE = re.compile(r"(?:^|\n)\s*\(([a-h])\)")


def split_parts(text: str):
    """Split a structured question into its (a), (b), (c) ... parts (stem stays with part (a))."""
    marks = [m for m in PART_RE.finditer(text or "")]
    if len(marks) < 2:
        return [text or ""]
    parts, seen = [], []
    starts = []
    for m in marks:                        # keep only the first occurrence of each letter, in order
        if m.group(1) not in seen and (not seen or m.group(1) > seen[-1]):
            seen.append(m.group(1))
            starts.append(m.start())
    starts[0] = 0
    for i, st in enumerate(starts):
        parts.append(text[st: starts[i + 1] if i + 1 < len(starts) else len(text)])
    return parts


def split_parts_labeled(text: str):
    """[(letter, text)] for each (a), (b), ... part; [("", text)] if the question has no parts."""
    parts = split_parts(text)
    if len(parts) == 1:
        return [("", parts[0])]
    out = []
    for i, p in enumerate(parts):
        m = PART_RE.search(p) if i else None
        letter = m.group(1) if m else ("a" if i == 0 else "?")
        if i == 0:
            m0 = re.search(r"(?:^|\n)\s*\(([a-h])\)", p)
            letter = m0.group(1) if m0 else "a"
        out.append((letter, p))
    return out


UNCHECKED = "not checked: no removed-content list for papers before"


def load_removed(data=None):
    data = data or load_topics()
    return [(g["name"], [(_kw_regex(k), float(w)) for k, w in g.get("keywords", {}).items() if k.strip()])
            for g in data.get("removed_content", [])]


def syllabus_from(data=None) -> int | None:
    """First exam year of the current syllabus ("syllabus_from" in topics.json). Papers from that year on were set
    under it, so they are in the syllabus by definition; only older papers have to be checked.
    None: the syllabus never changed over the years the app covers (the Edexcel subjects)."""
    y = (data or load_topics()).get("syllabus_from")
    return int(y) if y else None


def removed_in(text, groups, threshold=5.0):
    """Names of removed-content groups this text is about (empty list = fine)."""
    t = re.sub(r"\s+", " ", _norm(text))          # a phrase may be broken over two lines of the PDF
    hits = []
    for name, pats in groups:
        sc = sum(w for rx, w in pats if rx.search(t))
        if sc >= threshold:
            hits.append(name)
    return hits


def detect_removed(text, category, groups, clf=None, year=None, since=None):
    """{'all': bool, 'parts': [letters], 'names': [...]} - which parts use content no longer taught.
    year: of the paper, since: syllabus_from(). An older paper of a subject whose removed content has not been
    listed yet cannot be checked, so it counts as removed (0620 had an empty list and nobody noticed)."""
    if since and year and int(year) >= since:
        return {}
    if not groups:
        return {"all": True, "parts": [], "names": [f"{UNCHECKED} {since}"]} if since and year else {}
    if is_mcq(category):
        names = removed_in(text, groups)
        return {"all": True, "parts": [], "names": names} if names else {}
    parts = split_parts_labeled(text)
    flagged, names = [], []
    for letter, ptxt in parts:
        hit = removed_in(ptxt, groups)
        if hit:
            flagged.append(letter)
            names += [n for n in hit if n not in names]
    if not flagged:
        return {}
    if clf is not None:
        # a part with no topic of its own (e.g. "(c) complete this truth table") goes with the rest
        neutral = [l for l, ptxt in parts if l not in flagged and max(
            (v for t, v in clf.kw_scores(ptxt).items() if not clf.blocked(t, category=category)), default=0) < 6]
        if len(flagged) + len(neutral) == len(parts):
            flagged = [l for l, _ in parts]
    return {"all": len(flagged) == len(parts), "parts": [x for x in flagged if x], "names": names}


def refresh_removed(c) -> int:
    """Bring the saved 'removed' column in line with topics.json, for Review and the booklets; topics are not touched.
    (classify_all does this too, but also re-sorts every question.) Returns how many questions changed."""
    from .db import all_questions, set_fields
    rows = all_questions(c)
    clf = Classifier(examples=[(r["text"], r["topic"]) for r in rows if r["topic_manual"] and r["topic"]])
    groups, since = load_removed(), syllabus_from()
    n = 0
    for r in rows:
        new = detect_removed(r["text"], r["category"], groups, clf, r["year"], since)
        if new != r["removed"]:
            set_fields(c, r["uid"], removed=json.dumps(new))
            n += 1
    return n


def kept_text(text, removed):
    """Question text without the parts that are no longer taught (used for classification)."""
    if not removed or removed.get("all") or not removed.get("parts"):
        return text
    keep = [p for letter, p in split_parts_labeled(text) if letter not in removed["parts"]]
    return "\n".join(keep) or text


def secondary_topics(clf, text, main, year=None, category="theory", max_n=3):
    """Other chapters a question also needs: the main topic of one of its parts, or a strong runner-up."""
    return clf.analyzer.secondary_topics(text, main, year=year, category=category, max_n=max_n)


def _norm(text: str) -> str:
    t = (text or "").lower()
    t = re.sub(r"\.{3,}|…+", " ", t)
    t = re.sub(r"[ \t]+", " ", t)
    for ch in "‐‑‒–—−":
        t = t.replace(ch, "-")
    t = re.sub(r"\(\s*([a-z])\s*-\s*([a-z])\s*\)", r"\1-\2", t)   # "( I - V )" -> "i-v"
    t = re.sub(r"(?<![a-z])([a-z])\s+-\s+([a-z])(?![a-z])", r"\1-\2", t)
    t = t.replace("\n", " \n ")
    t = re.sub(r"\b(fig\.?|table)\s*\d+\.\d+", r"\1 x", t)
    return re.sub(r"[ \t]+", " ", t)


def _tokens(text):
    return [w for w in re.findall(r"[a-z][a-z\-]{2,}", _norm(text)) if w not in STOP]


def classify_all(c, force=False):
    """(Re)classify every question you haven't fixed by hand using the per-subject advanced algorithm
    (including paper-level Viterbi / block decoding across each paper's questions)."""
    from .db import all_questions, set_fields
    apply_aliases(c)
    rows = all_questions(c)
    examples = [(r["text"], r["topic"]) for r in rows if r["topic_manual"] and r["topic"]]
    clf = Classifier(examples=examples)
    n = 0
    valid = set(topic_names())
    groups, since = load_removed(), syllabus_from()
    twins = twin_groups()

    # Pre-detect removed content and group rows by source paper for joint paper-level decoding
    removed_by_uid = {}
    kept_rows_by_file: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        rm = detect_removed(r["text"], r["category"], groups, clf, r["year"], since)
        removed_by_uid[r["uid"]] = rm
        r_clean = dict(r)
        r_clean["text"] = kept_text(r["text"], rm)
        kept_rows_by_file[r["file"] or r["uid"]].append(r_clean)

    decoded_by_uid: dict[str, dict] = {}
    for _, paper_qs in kept_rows_by_file.items():
        decoded_by_uid.update(clf.decode_paper(paper_qs))

    for r in rows:
        removed = removed_by_uid[r["uid"]]
        text = kept_text(r["text"], removed)
        dec = decoded_by_uid.get(r["uid"])
        if dec:
            topic, conf = dec["topic"], dec["conf"]
        else:
            topic, conf, _ = clf.predict(text, r["year"], r["category"], qnum=r.get("qnum"))
        topic = apply_twin(topic, paper_of(r), clf, text, twins)
        fields = {"topic_auto": topic, "confidence": conf, "removed": json.dumps(removed)}
        if not r["topic_manual"] or r["topic"] not in valid:
            fields["topic"] = topic
            if r["topic"] not in valid:
                fields["topic_manual"] = 0
            n += 1
        if not r.get("also_manual"):
            main = fields.get("topic", r["topic"])
            also = []
            for a in secondary_topics(clf, text, main, r["year"], r["category"]):
                a = apply_twin(a, paper_of(r), clf, text, twins)
                if a != main and a not in also:
                    also.append(a)
            fields["also_topics"] = json.dumps(also)
        set_fields(c, r["uid"], **fields)
    return n, len(examples)


# ---------------------------------------------------------------- duplicates
def _shingles(text, k=3):
    words = re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", _norm(text))
    if len(words) < k:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i:i + k]) for i in range(len(words) - k + 1)}


def _numbers(text):
    return tuple(sorted(re.findall(r"\d+(?:\.\d+)?", _norm(text))))


def _ham(a, b):
    if not a or not b:
        return 999
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def sort_key(r):
    return (r["year"], SESSION_ORDER.get(r["session"], 9), r["variant"], r["qnum"])


def find_duplicates(c, theory_threshold=0.80, mcq_threshold=0.85):
    """Group repeated questions (same question re-used across variants/years).
    The earliest appearance is kept; the others point to it via dup_of."""
    from .db import all_questions, set_fields
    rows = all_questions(c)
    c.execute("UPDATE questions SET dup_of=NULL, also_in=NULL")
    groups_total = 0
    for cat in sorted({r["category"] for r in rows if r["category"]}):
        qs = sorted([r for r in rows if r["category"] == cat], key=sort_key)
        sh = [_shingles(r["text"]) for r in qs]
        nums = [_numbers(r["text"]) for r in qs]
        # the same letters in the same order, however the PDF spaced them ("0 0" and "00" on the axes of a graph)
        plain = [re.sub(r"\W+", "", _norm(r["text"])) for r in qs]
        index = defaultdict(list)
        for i, s in enumerate(sh):
            for g in s:
                index[g].append(i)
        parent = list(range(len(qs)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        thr = mcq_threshold if is_mcq(cat) else theory_threshold
        for i, s in enumerate(sh):
            if not s:
                continue
            shared = Counter()
            for g in s:
                post = index[g]
                if len(post) > 60:
                    continue
                for j in post:
                    if j > i:
                        shared[j] += 1
            for j in shared:
                # common word groups (in 60+ questions) only skip the candidate search; the score uses the
                # whole text, else the more papers there are, the more real repeats would be missed
                k = len(s & sh[j])
                jac = k / (len(s) + len(sh[j]) - k)
                if len(plain[i]) > 60 and plain[i] == plain[j] and qs[i]["ms_answer"] == qs[j]["ms_answer"]:
                    parent[find(j)] = find(i)
                    continue
                if jac < thr:
                    continue
                if is_mcq(cat) and nums[i] != nums[j]:
                    continue
                if len(s) < 8 and (jac < 0.999 or _ham(qs[i]["ahash"], qs[j]["ahash"]) > 30):
                    continue          # short text: also require the picture to match
                parent[find(j)] = find(i)
        clusters = defaultdict(list)
        for i in range(len(qs)):
            clusters[find(i)].append(i)
        for members in clusters.values():
            if len(members) < 2:
                continue
            groups_total += 1
            members.sort(key=lambda i: sort_key(qs[i]))
            rep = qs[members[0]]
            others = [qs[i] for i in members[1:]]
            set_fields(c, rep["uid"], also_in=", ".join(f"{o['code']} Q{o['qnum']}" for o in others))
            for o in others:
                set_fields(c, o["uid"], dup_of=rep["uid"])
    return groups_total


def suspicion(clf, r, twins=None):
    """How doubtful the current topic of a question is: (score 0..1, reasons).
    High when the chapter won only on weak hints, when none of its keywords appear, or when another
    chapter scores almost the same."""
    text = r["text"] or ""
    topic = r["topic"]
    if not text.strip() or topic == UNCLASSIFIED:
        return 0.0, []
    rm = r.get("removed")
    if isinstance(rm, dict) and rm.get("all"):
        return 0.0, []
    yr, cat = r.get("year"), r.get("category")
    kw, why = clf.kw_scores(text, explain=True, year=yr, category=cat)
    twins = twins or {}
    same = set(n for names in twins.get(topic, {}).values() for n in names) | {topic}
    pats = dict(clf.patterns)
    # a chapter that exists in both booklets counts its twin's keywords too
    s_top = max(kw.get(x, 0.0) for x in same)
    raw_hits = [h for x in same for h in why.get(x, [])]
    has_rule = any(h.startswith("[rule:") for h in raw_hits)
    hits = [h for h in raw_hits if not h.startswith("[rule:")]
    strong = max(([w for x in same for _, w, k in pats.get(x, []) if k in why.get(x, [])]
                  + ([8.0] if has_rule else [])), default=0.0)
    rivals = sorted(((v, t) for t, v in kw.items()
                     if t not in same and not clf.blocked(t, yr, cat)), reverse=True)
    score, reasons = 0.0, []
    conf = r["confidence"] or 0.0
    ml_strong = False
    if clf.centroids and conf >= 0.50:
        fused, _ = clf.analyzer.fused_scores(text, year=yr, category=cat, qnum=r.get("qnum"))
        f_top = max(fused.get(x, 0.0) for x in same)
        f_riv = max((v for t, v in fused.items() if t not in same and not clf.blocked(t, yr, cat)), default=0.0)
        if f_top > 0.25 and f_top >= 1.15 * f_riv:
            ml_strong = True
    if s_top == 0:
        if ml_strong:
            pass
        elif is_mcq(cat or "") and conf >= 0.45 and not (rivals and rivals[0][0] >= 5.0):
            score += 0.20
            reasons.append("assigned by paper order (diagram/short text)")
        else:
            score += 0.6
            reasons.append("none of this chapter's keywords appear")
    elif strong < 4 and not ml_strong:
        score += 0.4
        reasons.append("only weak hints: " + ", ".join(f"'{h}'" for h in hits[:3]))
    if rivals and rivals[0][0] >= 3.0 and rivals[0][0] >= 0.85 * s_top and not ml_strong:
        # Don't false-flag when the assigned topic has decisive confidence & strong ML/rule/position agreement
        if not (conf >= 0.55 and s_top >= 8.0 and rivals[0][0] <= s_top):
            score += 0.3
            reasons.append(f"'{rivals[0][1]}' scores {'higher' if rivals[0][0] > s_top else 'almost the same'}")
    if conf < 0.3:
        score += 0.2
        reasons.append("low confidence")
    return min(score, 1.0), reasons
