"""Chapter groupings: how the sorted topics are put into the chapters (and units) of a booklet.

Questions are always sorted into the topics of topics.json (the fine list the classifier uses). A grouping then
decides what the booklet calls a chapter, in which order, and under which unit heading. One set of sorted
questions can so be printed in many ways without sorting anything again:

  topics     "Every topic, by unit"      the topics.json list as it is (units -> topics). Every subject has it.
  by_unit    "One chapter per unit"      each unit becomes a single chapter, no unit headings.
  <preset>   e.g. "Follow the syllabus" or a teacher's own chapter list, written in topics.json -> "groupings".
  custom     "Custom"                    your own: any chapter names, any order, optional units (Topics step).

topics.json:
  "groupings": {
     "default": "adel",                                      # used when a booklet does not pick one
     "schemes": [
        {"key": "adel", "name": "Dr. Mohamed Adel (15 chapters)", "kind": "teacher",
         "units": [{"name": "", "chapters": [{"name": "Atomic Structure",
                                               "topics": ["Atomic Structure", "Periodic Table & Trends"]}, ...]}]},
        ...]}
A unit with an empty name prints no unit heading. A topic that a grouping does not mention is never lost: it gets
its own chapter at the end. A topic listed in two chapters goes to the first one.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .classify import load_topics, is_included, topic_categories

BUILTIN = {"topics": "Every topic, by unit", "by_unit": "One chapter per unit"}
KIND_LABEL = {"topics": "topics", "by_unit": "units", "syllabus": "syllabus", "teacher": "teacher",
              "units": "units", "custom": "custom"}


@dataclass
class Grouping:
    key: str
    name: str
    kind: str
    chapters: list = field(default_factory=list)       # [(unit, chapter, [topics])] in booklet order

    @property
    def chapter_of(self) -> dict:
        out = {}
        for _, ch, ts in self.chapters:
            for t in ts:
                out.setdefault(t, ch)
        return out

    @property
    def unit_of(self) -> dict:
        return {ch: u for u, ch, _ in self.chapters}

    @property
    def names(self) -> list:
        return [ch for _, ch, _ in self.chapters]

    def topics_in(self, chapters) -> set:
        want = set(chapters)
        cof = self.chapter_of
        return {t for t, ch in cof.items() if ch in want}

    def has_units(self) -> bool:
        return any(u for u, _, _ in self.chapters)


def _identity(data) -> list:
    return [(u["name"], t["name"], [t["name"]]) for u in data["units"] for t in u["topics"]]


def _by_unit(data) -> list:
    return [("", u["name"], [t["name"] for t in u["topics"]]) for u in data["units"]]


def _from_scheme(s) -> list:
    out, seen = [], set()
    for u in s.get("units", []):
        for ch in u.get("chapters", []):
            if ch["name"] in seen:                      # same chapter name twice: merge into the first
                for i, (uu, nn, ts) in enumerate(out):
                    if nn == ch["name"]:
                        out[i] = (uu, nn, ts + [t for t in ch.get("topics", []) if t not in ts])
                continue
            seen.add(ch["name"])
            out.append((u.get("name", ""), ch["name"], list(ch.get("topics", []))))
    return out


def schemes(data=None) -> list:
    """[(key, name, kind)] every grouping this subject offers, presets first, then the built-in ones and custom."""
    data = data or load_topics()
    g = data.get("groupings", {})
    out = [(s["key"], s["name"], s.get("kind", "teacher")) for s in g.get("schemes", []) if s["key"] != "custom"]
    out += [(k, v, k) for k, v in BUILTIN.items()]
    custom = next((s for s in g.get("schemes", []) if s["key"] == "custom"), None)
    out.append(("custom", custom["name"] if custom and custom.get("name") else "Custom", "custom"))
    return out


def default_key(data=None) -> str:
    data = data or load_topics()
    k = data.get("groupings", {}).get("default")
    return k if k in {s[0] for s in schemes(data)} else "topics"


def set_default(key: str, data=None) -> dict:
    data = data or load_topics()
    data.setdefault("groupings", {}).setdefault("schemes", [])
    data["groupings"]["default"] = key
    return data


def scheme_raw(key, data=None) -> dict | None:
    data = data or load_topics()
    return next((s for s in data.get("groupings", {}).get("schemes", []) if s["key"] == key), None)


def get(key: str | None = None, data=None) -> Grouping:
    """The grouping called key (None: the subject's default). Every topic of topics.json ends up in a chapter."""
    data = data or load_topics()
    key = key or default_key(data)
    names = dict((k, n) for k, n, _ in schemes(data))
    if key == "topics" or key not in names:
        return Grouping("topics", BUILTIN["topics"], "topics", _identity(data))
    if key == "by_unit":
        return Grouping("by_unit", BUILTIN["by_unit"], "by_unit", _by_unit(data))
    raw = scheme_raw(key, data)
    chapters = _from_scheme(raw) if raw else _identity(data)
    every = [t["name"] for u in data["units"] for t in u["topics"]]
    valid = set(every)
    chapters = [(u, ch, [t for t in ts if t in valid]) for u, ch, ts in chapters]
    placed = {t for _, _, ts in chapters for t in ts}
    unit_of_topic = {t["name"]: u["name"] for u in data["units"] for t in u["topics"]}
    used = {ch for _, ch, _ in chapters}
    for t in every:                                    # never lose a topic: it gets a chapter of its own
        if t not in placed:
            ch = t if t not in used else f"{t} ({unit_of_topic[t]})"
            chapters.append(("" if not any(u for u, _, _ in chapters) else "Other", ch, [t]))
            used.add(ch)
    chapters = [c for c in chapters if c[2]]           # a chapter with no topic left has no questions
    return Grouping(key, names[key], raw.get("kind", "teacher") if raw else key, chapters)


def save_custom(chapters: list, name: str = "Custom", data=None) -> dict:
    """chapters: [(unit, chapter, [topics])] in order."""
    data = data or load_topics()
    g = data.setdefault("groupings", {})
    sch = [s for s in g.setdefault("schemes", []) if s["key"] != "custom"]
    units = []
    for u, ch, ts in chapters:
        if not units or units[-1]["name"] != u:
            units.append({"name": u, "chapters": []})
        units[-1]["chapters"].append({"name": ch, "topics": list(ts)})
    sch.append({"key": "custom", "name": name or "Custom", "kind": "custom", "units": units})
    g["schemes"] = sch
    return data


def chapters_for(category, grouping: Grouping, data=None) -> list:
    """Chapter names (booklet order) that can hold questions of this paper type and have a ticked topic."""
    data = data or load_topics()
    cats = topic_categories(data)
    on = {t["name"] for u in data["units"] for t in u["topics"] if is_included(u, t)}
    out = []
    for _, ch, ts in grouping.chapters:
        if any(t in on and (not cats.get(t) or category in cats[t]) for t in ts):
            out.append(ch)
    return out


def chapters_off(category, grouping: Grouping, data=None) -> list:
    """Chapters of this paper type whose topics are all switched off on the Topics step."""
    data = data or load_topics()
    cats = topic_categories(data)
    on = {t["name"] for u in data["units"] for t in u["topics"] if is_included(u, t)}
    return [ch for _, ch, ts in grouping.chapters
            if any(not cats.get(t) or category in cats[t] for t in ts) and not any(t in on for t in ts)]


def rename_topic(data: dict, old: str, new: str) -> dict:
    """A topic renamed or merged on the Topics step keeps its place in every grouping."""
    for s in data.get("groupings", {}).get("schemes", []):
        for u in s.get("units", []):
            for ch in u.get("chapters", []):
                ts = [new if t == old else t for t in ch.get("topics", [])]
                ch["topics"] = list(dict.fromkeys(ts))
    return data
