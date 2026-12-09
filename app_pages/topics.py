"""Topics — page of the classifier app (opened from app.py's top navigation)."""
from __future__ import annotations

import json

import streamlit as st

from core import db
from core.config import (PAPERS, OUTPUT, SESSION_NAMES, SESSION_ORDER, SUBJECT, PROFILE, CATEGORIES,
                         CATEGORY_LABELS, CIE_CATEGORIES, INFO)
from core.papers import wanted_files, download, local_papers, load_sources, SOURCES_FILE
from core.pipeline import process
from core.classify import (load_topics, save_topics, topic_names, classify_all, find_duplicates,
                           UNCLASSIFIED, Classifier, topic_years, topic_list, topics_for, included_topics,
                           is_included, set_included)
from core.booklet import build
from core.ui import render, SESS, YR_MIN, YR_MAX

st.header("Topics")
tdata = load_topics()
if tdata.get("syllabus"):
    st.caption(f"Topic list from the official syllabus: `{tdata['syllabus']}`")

tab_group, tab_in, tab_names, tab_years, tab_removed, tab_edit, tab_test = st.tabs(
    ["Chapter grouping", "In booklets", "Rename or merge", "Years per unit", "Removed content",
     "Keywords (advanced)", "Test the sorting"], key="tp_tabs")
with tab_group:
    from core import grouping as grp
    st.caption("Questions are sorted into the topics of this subject. A grouping decides how those topics become "
               "the chapters of a booklet: their names, their order and the unit headings. Changing it never sorts "
               "a question again, so you can print the same questions in different ways. Each booklet can pick "
               "its own grouping on the Build step; the default is used when you open Build.")
    gdata = load_topics()
    gopts = grp.schemes(gdata)
    gname = {k: n for k, n, _ in gopts}
    gkind = {k: kd for k, _, kd in gopts}
    kind_note = {"teacher": "your chapter list", "syllabus": "official syllabus", "units": "units",
                 "topics": "built in", "by_unit": "built in", "custom": "editable"}
    gkeys = [k for k, _, _ in gopts]
    dflt = grp.default_key(gdata)

    def set_default_grouping():
        save_topics(grp.set_default(st.session_state["grp_default"], load_topics()))
        st.session_state.pop("bd_grouping", None)          # Build opens with the new default

    with st.container(horizontal=True, vertical_alignment="bottom"):
        st.selectbox("Default grouping", gkeys, index=gkeys.index(dflt), key="grp_default",
                     format_func=lambda k: f"{gname[k]}  ·  {kind_note.get(gkind[k], gkind[k])}",
                     on_change=set_default_grouping, width=480)
    look = st.segmented_control("Look at", gkeys, default=dflt, format_func=gname.get, required=True,
                                key="grp_look")
    G = grp.get(look, gdata)
    with db.conn() as c:
        n_by_topic = dict(c.execute("SELECT topic, COUNT(*) FROM questions WHERE dup_of IS NULL AND excluded=0 "
                                    "GROUP BY topic").fetchall())
    rows_v, last_u = [], None
    for i, (u, ch, ts) in enumerate(G.chapters, 1):
        rows_v.append({"Unit": u if u != last_u else "", "No.": i, "Chapter": ch,
                       "Topics it takes": ", ".join(ts), "Questions": sum(n_by_topic.get(t, 0) for t in ts)})
        last_u = u
    st.dataframe(rows_v, hide_index=True, width="stretch",
                 column_config={"Topics it takes": st.column_config.TextColumn(width="large"),
                                "No.": st.column_config.NumberColumn(width="small")})
    st.caption(f"{len(G.chapters)} chapters" + (" in " + str(len({u for u, _, _ in G.chapters})) + " units"
                                                 if G.has_units() else ", no unit headings")
               + ". Questions: not counting repeats.")

    st.subheader("Custom grouping")
    st.caption("Give every topic a chapter (and, if you want, a unit). Topics with the same chapter name are "
               "printed together; the row order is the booklet order. Leave Unit empty for no unit headings. "
               "A topic you leave without a chapter gets a chapter of its own at the end.")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        start = st.selectbox("Start from", gkeys, index=gkeys.index("custom" if grp.scheme_raw("custom", gdata)
                                                                     else dflt),
                             format_func=gname.get, key="grp_start", width=360)
        cname = st.text_input("Name", (grp.scheme_raw("custom", gdata) or {}).get("name", "Custom"),
                              key="grp_cname", width=260)
    SG = grp.get(start, gdata)
    crow = [{"Topic": t, "Chapter": ch, "Unit": u} for u, ch, ts in SG.chapters for t in ts]
    cedit = st.data_editor(crow, width="stretch", hide_index=True, num_rows="fixed", key=f"grp_editor_{start}",
                           column_config={"Topic": st.column_config.TextColumn(disabled=True),
                                          "Chapter": st.column_config.TextColumn(width="medium"),
                                          "Unit": st.column_config.TextColumn(width="medium")})
    st.caption("To change the order of chapters, start from a grouping in the order you want, or rename chapters "
               "so that the first row of each chapter is where you want it: chapters follow the order of their "
               "first row.")
    if st.button("Save as my Custom grouping", icon=":material/save:", type="primary"):
        chapters, idx = [], {}
        for r in cedit:
            ch = (r.get("Chapter") or "").strip() or r["Topic"]
            u = (r.get("Unit") or "").strip()
            if ch not in idx:
                idx[ch] = len(chapters)
                chapters.append((u, ch, []))
            chapters[idx[ch]][2].append(r["Topic"])
        # keep units together: chapters of a unit follow the unit's first chapter
        order_u = list(dict.fromkeys(u for u, _, _ in chapters))
        chapters.sort(key=lambda c: order_u.index(c[0]))
        save_topics(grp.save_custom(chapters, cname.strip() or "Custom", load_topics()))
        st.success(f"Saved '{cname or 'Custom'}' with {len(chapters)} chapters. Pick it on Build, or make it the "
                   "default above.")
with tab_in:
    st.caption("Untick a unit or a topic to leave it out of your booklets (step 3, Build). Its questions are still "
               "sorted into it, so they never land in the wrong chapter. Saved as soon as you click.")

    def toggle_include(unit, topic, key):
        save_topics(set_included(load_topics(), unit, topic, st.session_state[key]))

    n_on, n_all = len(included_topics(tdata)), len(topic_names(tdata))
    st.markdown(f"**{n_on}** of **{n_all}** topics included")
    cat_word = {c: CATEGORY_LABELS.get(c, c) for c in CATEGORIES}
    ucols = st.columns(2)
    for i, u in enumerate(tdata["units"]):
        with ucols[i % 2].container(border=True):
            uk = f"inc_u_{u['name']}"
            unit_on = st.checkbox(f"**{u['name']}**", value=is_included(u), key=uk,
                                  on_change=toggle_include, args=(u["name"], None, uk))
            on = sum(1 for t in u["topics"] if is_included(u, t))
            note = f" · {', '.join(cat_word[c].split(' (')[0] for c in u['categories'])}" if u.get("categories") else ""
            with st.expander(f"{on} of {len(u['topics'])} topics{note}"):
                for t in u["topics"]:
                    tk = f"inc_t_{u['name']}_{t['name']}"
                    ref = t.get("syllabus_ref")
                    st.checkbox(f"{ref} · {t['name']}" if ref else t["name"], value=t.get("include", True) is not False,
                                key=tk, disabled=not unit_on, on_change=toggle_include, args=(u["name"], t["name"], tk))
with tab_edit:
    st.info("You normally don't need this. The app sorts each question into a topic by looking for these "
            "words in it. Edit them only if questions keep landing in the wrong topic (seen on Review): add a "
            "word that is typical of the right topic. Saving sorts every question you haven't checked again.",
            icon=":material/lightbulb:")
    st.write("The order of rows is the order of chapters in your booklets. You can also add, remove or move "
             "topics here. Keywords: `word:weight` separated by `;` (weight 1 = weak hint, "
             "5 = decisive). A keyword matches the start of words, so `evaporat` matches *evaporates*.")
    data = load_topics()
    rows = []
    for u in data["units"]:
        for t in u["topics"]:
            rows.append({"Unit": u["name"], "Topic": t["name"],
                         "Keywords": "; ".join(f"{k}:{v:g}" for k, v in t.get("keywords", {}).items())})
    edited = st.data_editor(rows, num_rows="dynamic", width="stretch", hide_index=False,
                            column_config={"Keywords": st.column_config.TextColumn(width="large")},
                            key="topics_editor")
    st.caption("To move a topic, change its Unit or cut/paste rows; new rows are added at the end of their unit.")
    old_names = [r["Topic"] for r in rows]
    if st.button("Save topics", type="primary", icon=":material/save:"):
        units, order = {}, []
        old_topic = {t["name"]: t for u in data["units"] for t in u["topics"]}
        for r in edited:
            if not r.get("Topic") or not r.get("Unit"):
                continue
            kws = {}
            for part in (r.get("Keywords") or "").split(";"):
                if ":" in part:
                    k, v = part.rsplit(":", 1)
                    try:
                        kws[k.strip().lower()] = float(v)
                    except ValueError:
                        kws[k.strip().lower()] = 2.0
                elif part.strip():
                    kws[part.strip().lower()] = 2.0
            if r["Unit"] not in units:
                units[r["Unit"]] = []
                order.append(r["Unit"])
            extra = {k: v for k, v in old_topic.get(r["Topic"].strip(), {}).items() if k not in ("name", "keywords")}
            units[r["Unit"]].append({"name": r["Topic"].strip(), "keywords": kws, **extra})
        old_unit = {u["name"]: {k: v for k, v in u.items() if k not in ("name", "topics")} for u in data["units"]}
        data["units"] = [{"name": u, "topics": units[u], **old_unit.get(u, {})} for u in order]
        from core.grouping import rename_topic as _gr
        for i, r in enumerate(edited[:len(old_names)]):
            if r.get("Topic") and r["Topic"] != old_names[i]:
                _gr(data, old_names[i], r["Topic"])
        save_topics(data)
        # positional renames: same row index, different name
        with db.conn() as c:
            for i, r in enumerate(edited[:len(old_names)]):
                if r.get("Topic") and r["Topic"] != old_names[i]:
                    db.rename_topic(c, old_names[i], r["Topic"])
            n, _ = classify_all(c)
        st.success(f"Saved, and {n} questions you have not checked were sorted again with the new list.")
with tab_years:
    st.caption("Leave blank to use the years you choose when building. Set e.g. 2023–2026 for a unit that "
               "only exists in recent syllabuses: its questions then come only from those papers, and older "
               "papers can never be classified into it.")
    data = load_topics()
    cols = st.columns(3)
    new_years = {}
    for i, u in enumerate(data["units"]):
        y = u.get("years") or []
        new_years[u["name"]] = cols[i % 3].text_input(u["name"], f"{y[0]}-{y[1]}" if y else "",
                                                     placeholder="e.g. 2023-2026", key=f"uy_{u['name']}")
    if st.button("Save unit years", icon=":material/save:"):
        ok = True
        for u in data["units"]:
            v = new_years[u["name"]].replace("–", "-").strip()
            if not v:
                u.pop("years", None)
                continue
            try:
                a, b = [int(x) for x in v.split("-")]
                u["years"] = [min(a, b), max(a, b)]
            except ValueError:
                st.error(f"{u['name']}: write years like 2023-2026")
                ok = False
        if ok:
            save_topics(data)
            with db.conn() as c:
                classify_all(c)
            st.success("Saved and re-classified.")
with tab_names:
    def do_rename():
        old, new = st.session_state["rename_old"], st.session_state["rename_new"].strip()
        data = load_topics()
        for u in data["units"]:
            for t in u["topics"]:
                if t["name"] == old:
                    t["name"] = new
        from core.grouping import rename_topic as _gr
        save_topics(_gr(data, old, new))
        with db.conn() as c:
            db.rename_topic(c, old, new)
        st.session_state["rename_new"] = ""
        st.session_state["rename_old"] = new          # the old name is no longer in the list
        st.session_state["names_msg"] = f"Renamed '{old}' to '{new}'. Its questions moved too."

    def do_merge():
        to_merge, name = st.session_state["merge_sel"], st.session_state["merge_name"].strip()
        data = load_topics()
        kws, aliases, placed = {}, [], False
        for u in data["units"]:
            new_topics = []
            for t in u["topics"]:
                if t["name"] in to_merge:
                    for k, v in t.get("keywords", {}).items():
                        kws[k] = max(kws.get(k, 0), v)
                    aliases += [t["name"]] + t.get("aliases", [])
                    if not placed:
                        new_topics.append({"name": name, "keywords": kws, "aliases": aliases})
                        placed = True
                else:
                    new_topics.append(t)
            u["topics"] = new_topics
        from core.grouping import rename_topic as _gr
        for old in to_merge:
            _gr(data, old, name)
        save_topics(data)
        with db.conn() as c:
            for old in to_merge:
                if old != name:
                    db.rename_topic(c, old, name)
        st.session_state["merge_sel"], st.session_state["merge_name"] = [], ""
        st.session_state["names_msg"] = f"Merged {len(to_merge)} topics into '{name}'."

    if "names_msg" in st.session_state:
        st.success(st.session_state.pop("names_msg"))
    st.subheader("Rename a topic")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        old = st.selectbox("Topic", topic_names(), key="rename_old")
        new = st.text_input("New name", key="rename_new").strip()
        rn_clash = new in topic_names() and new != old
        st.button("Rename", key="rename_btn", icon=":material/edit:", on_click=do_rename,
                  disabled=not new or rn_clash or new == old)
    if rn_clash:
        st.error("A topic with this name already exists. Choose another name.")
    st.divider()
    st.subheader("Merge topics")
    st.caption("Combine chapters that always come together (for example Work, Energy, Power and Efficiency). "
               "Questions move to the merged chapter, keywords are combined and the old names are remembered.")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        to_merge = st.multiselect("Topics to merge", topic_names(), key="merge_sel")
        merged_name = st.text_input("Name of merged chapter", key="merge_name").strip()
        clash = merged_name in topic_names() and merged_name not in to_merge
        st.button("Merge", icon=":material/merge:", on_click=do_merge,
                  disabled=len(to_merge) < 2 or not merged_name or clash,
                  help="Pick at least two topics and a name." if len(to_merge) < 2 or not merged_name else None)
    if clash:
        st.error("A topic with this name already exists. Choose another name.")
with tab_removed:
    st.caption("Questions (or question parts) about these are detected automatically. A question made only of "
               "removed content is left out; a question with one such part keeps a red 'Skip part (b)' note. "
               "Keywords: `word:weight; ...` — a part is flagged when its weights add up to 5 or more.")
    data = load_topics()
    rrows = [{"Removed content": g["name"],
              "Keywords": "; ".join(f"{k}:{v:g}" for k, v in g.get("keywords", {}).items())}
             for g in data.get("removed_content", [])]
    redit = st.data_editor(rrows, num_rows="dynamic", width="stretch", key="removed_editor",
                           column_config={"Keywords": st.column_config.TextColumn(width="large")})
    if st.button("Save removed content", icon=":material/save:"):
        groups = []
        for r in redit:
            if not r.get("Removed content"):
                continue
            kws = {}
            for part in (r.get("Keywords") or "").split(";"):
                if ":" in part:
                    k, v = part.rsplit(":", 1)
                    try:
                        kws[k.strip().lower()] = float(v)
                    except ValueError:
                        kws[k.strip().lower()] = 5.0
                elif part.strip():
                    kws[part.strip().lower()] = 5.0
            groups.append({"name": r["Removed content"].strip(), "keywords": kws})
        data["removed_content"] = groups
        save_topics(data)
        with db.conn() as c:
            classify_all(c)
        st.success("Saved and re-checked every question.")
with tab_test:
    sample = st.text_area("Paste a question", PROFILE["classify_sample"])
    if sample:
        t, conf, top3 = Classifier().predict(sample)
        st.markdown(f"Best match: **{t}** (confidence {conf:.2f}). Runners-up: {', '.join(top3[1:])}")
