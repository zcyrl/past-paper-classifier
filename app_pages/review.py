"""Review & fix — page of the classifier app (opened from app.py's top navigation)."""
from __future__ import annotations

import json

import streamlit as st

from core import db
from core.config import (PAPERS, OUTPUT, SESSION_NAMES, SESSION_ORDER, SUBJECT, PROFILE, CATEGORIES,
                         CATEGORY_LABELS, CIE_CATEGORIES, INFO, DEFAULT_CATEGORIES, is_mcq)
from core.papers import wanted_files, download, local_papers, load_sources, SOURCES_FILE
from core.pipeline import process
from core.classify import (load_topics, save_topics, topic_names, classify_all, find_duplicates,
                           UNCLASSIFIED, Classifier, topic_years, topic_list, topics_for, included_topics,
                           is_included, set_included)
from core.booklet import build
from core.ui import render, SESS, YR_MIN, YR_MAX, paper_type_picker, keep

from core import preview
from core import jobs
from core.ui import job_panel

def save(uid, field, key):
    val = st.session_state[key]
    with db.conn() as c:
        if field == "topic":
            db.set_fields(c, uid, topic=val, topic_manual=1)
        else:
            db.set_fields(c, uid, **{field: int(val)})


def save_also(uid, key):
    with db.conn() as c:
        db.set_also(c, uid, st.session_state[key], manual=True)



def check_questions():
    """Every question one by one (or as a grid), with filters: the classic topic check."""
    with db.conn() as c:
        rows = db.all_questions(c)
    if not rows:
        st.info("No questions yet. Download some papers first (they are prepared automatically), then come back "
                "to check their topics.", icon=":material/info:")
        st.page_link("app_pages/get_papers.py", label="Go to Get papers", icon=":material/arrow_forward:")
        return
    from core import jobs
    _busy = bool(jobs.get("papers") and jobs.get("papers").running)
    with st.expander("Re-sort topics and find repeats", icon=":material/tune:"):
        with st.container(horizontal=True, vertical_alignment="center"):
            if st.button("Re-sort unchecked questions", icon=":material/label:", disabled=_busy,
                         help="Wait until the papers finish preparing." if _busy else None):
                with db.conn() as c:
                    n, ex = classify_all(c)
                st.session_state["rv_msg"] = f"Re-sorted {n} questions, learning from {ex} you ticked as Checked."
            st.caption("Sorts every question you have not ticked as Checked again, learning from the ones you have. "
                       "Use it after checking a batch of questions.")
        st.divider()
        has_mcq = any(is_mcq(c) for c in CATEGORIES)
        with st.container(horizontal=True, vertical_alignment="bottom", gap="medium"):
            th_t = st.slider("Repeat strictness" + (" for theory" if has_mcq else ""), 0.6, 0.98, 0.80, 0.01,
                             width=260, **keep("pr_th_t"),
                             help="Higher means two questions must be more alike to count as a repeat.")
            th_m = (st.slider("Repeat strictness for multiple choice", 0.6, 0.98, 0.85, 0.01, width=260,
                              **keep("pr_th_m")) if has_mcq else 0.85)
            if st.button("Find repeated questions", icon=":material/content_copy:", disabled=_busy):
                with db.conn() as c:
                    g = find_duplicates(c, th_t, th_m)
                st.session_state["rv_msg"] = f"Found {g} groups of repeated questions."
        if "rv_msg" in st.session_state:
            st.success(st.session_state.pop("rv_msg"), icon=":material/check_circle:")
        with db.conn() as c:
            rows = db.all_questions(c)
    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="bottom", gap="large"):
            cat = paper_type_picker(key="rv_type")
            layout = st.segmented_control("Layout", ["Detailed", "Grid (chapter check)"], default="Detailed",
                                          required=True, **keep("rv_layout"),
                                          help="Grid: small pictures, many per screen. Pick one chapter in Topic and look "
                                               "for the odd one out, fix it, then mark the rest as checked with one button.")
        topics = topics_for(cat)          # only the chapters this paper type can go to
        papers = sorted({r["code"] for r in rows if r["category"] == cat})
        f1, f2, f3, f4 = st.columns([1.6, 1, 1.3, 1.6])
        tsel = f1.selectbox("Topic", ["(all)"] + topics + [UNCLASSIFIED], **keep(f"rv_topic_{cat}"))
        psel = f2.selectbox("Paper", ["(all)"] + papers, **keep(f"rv_paper_{cat}"))
        show = f3.selectbox("Show", ["All", "Suspicious first (not yet checked)", "Low confidence (<0.3)",
                                     "Not yet checked", "Multi-topic only",
                                     "Removed from syllabus",
                                     "Duplicates only", "Excluded only", "Hide duplicates"], **keep("rv_show"))
        search = f4.text_input("Search text", "", icon=":material/search:", **keep("rv_search"))
    grid = layout.startswith("Grid")
    sel = [r for r in rows if r["category"] == cat]
    if tsel != "(all)":
        sel = [r for r in sel if r["topic"] == tsel]
    if psel != "(all)":
        sel = [r for r in sel if r["code"] == psel]
    if show.startswith("Low"):
        sel = [r for r in sel if (r["confidence"] or 0) < 0.3 and not r["topic_manual"]]
    elif show == "Not yet checked":
        sel = [r for r in sel if not r["topic_manual"]]
    elif show == "Removed from syllabus":
        sel = [r for r in sel if r["removed"]]
    elif show == "Multi-topic only":
        sel = [r for r in sel if r["also_topics"]]
    elif show == "Duplicates only":
        sel = [r for r in sel if r["dup_of"]]
    elif show == "Excluded only":
        sel = [r for r in sel if r["excluded"]]
    elif show == "Hide duplicates":
        sel = [r for r in sel if not r["dup_of"]]
    if search:
        sel = [r for r in sel if search.lower() in (r["text"] or "").lower()]
    sel.sort(key=lambda r: (r["year"], SESSION_ORDER[r["session"]], r["variant"], r["qnum"]))
    why = {}
    if show.startswith("Suspicious"):
        from core.classify import Classifier, suspicion, twin_groups
        _clf, _tw = Classifier(), twin_groups()
        scored = []
        for r in sel:
            if r["topic_manual"]:
                continue
            sc, rs = suspicion(_clf, r, _tw)
            if sc >= 0.3:
                scored.append((sc, r))
                why[r["uid"]] = rs
        scored.sort(key=lambda x: -x[0])
        sel = [r for _, r in scored]
    per = 36 if grid else 10
    pages_n = max(1, (len(sel) + per - 1) // per)
    if st.session_state.get("rv_page", 1) > pages_n:      # the filters now give fewer pages than before
        st.session_state["rv_page"] = 1
    with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
        pg = st.number_input(f"Page (of {pages_n})", 1, pages_n, 1, width=150, **keep("rv_page"))
        st.caption(f"{len(sel)} questions match. Changes save instantly. Ticking **Checked** confirms a topic, "
                   "and confirmed questions teach the classifier.")
    uid_code = {r["uid"]: f"{r['code']} Q{r['qnum']}" for r in rows}

    page_rows = sel[(pg - 1) * per: pg * per]
    if grid and page_rows:
        if st.button(f"Mark all {len(page_rows)} on this page as checked", icon=":material/done_all:",
                     help="Keeps their current topic."):
            with db.conn() as c:
                for r in page_rows:
                    db.set_fields(c, r["uid"], topic_manual=1)
            st.rerun()
        cols = st.columns(3)
        for i, r in enumerate(page_rows):
            with cols[i % 3].container(border=True):
                st.markdown(f"**:primary[{r['code']} · Q{r['qnum']}]**"
                            f"{' :green[:material/check:]' if r['topic_manual'] else ''}")
                if r["segs"]:
                    st.image(render(r["src"], tuple(r["segs"][0]), 0.9), width="stretch")
                    if len(r["segs"]) > 1:
                        st.caption(f"+ {len(r['segs']) - 1} more page(s)")
                if why.get(r["uid"]):
                    st.caption("⚠ " + "; ".join(why[r["uid"]]))
                opts = topics + ([r["topic"]] if r["topic"] not in topics else [])
                st.selectbox("Topic", opts, index=opts.index(r["topic"]) if r["topic"] in opts else 0,
                             key=f"t_{r['uid']}", on_change=save, args=(r["uid"], "topic", f"t_{r['uid']}"),
                             label_visibility="collapsed")
        return
    for r in page_rows:
        with st.container(border=True):
            a, b = st.columns([3, 1.25])
            with b:
                st.markdown(f"**:primary[{r['code']} · Q{r['qnum']}]**")
                opts = topics + ([r["topic"]] if r["topic"] not in topics else [])
                st.selectbox("Topic", opts, index=opts.index(r["topic"]) if r["topic"] in opts else 0,
                             key=f"t_{r['uid']}", on_change=save, args=(r["uid"], "topic", f"t_{r['uid']}"))
                st.caption(f"Suggested: {r['topic_auto']} (confidence {r['confidence'] or 0:.2f})")
                if why.get(r["uid"]):
                    st.warning("Why it may be wrong: " + "; ".join(why[r["uid"]]))
                also_opts = [t for t in topics if t != r["topic"]]
                st.multiselect("Also needs (shown as a small title above the question)", also_opts,
                               default=[t for t in r["also_topics"] if t in also_opts], key=f"a_{r['uid']}",
                               on_change=save_also, args=(r["uid"], f"a_{r['uid']}"))
                st.checkbox("Checked", value=bool(r["topic_manual"]), key=f"m_{r['uid']}",
                            on_change=save, args=(r["uid"], "topic_manual", f"m_{r['uid']}"))
                st.checkbox("Exclude from booklets", value=bool(r["excluded"]), key=f"x_{r['uid']}",
                            on_change=save, args=(r["uid"], "excluded", f"x_{r['uid']}"))
                rm = r["removed"]
                if rm:
                    if rm.get("all"):
                        st.error(f"Not in current syllabus ({', '.join(rm['names'])}) — left out of booklets")
                        lbl = "Keep it anyway"
                    else:
                        st.warning(f"Part {', '.join('(' + x + ')' for x in rm['parts'])} not in current syllabus "
                                   f"({', '.join(rm['names'])}) — students are told to skip it")
                        lbl = "It's fine — no skip note"
                    st.checkbox(lbl, value=bool(r["removed_keep"]), key=f"r_{r['uid']}",
                                on_change=save, args=(r["uid"], "removed_keep", f"r_{r['uid']}"))
                if r["dup_of"]:
                    st.warning(f"Repeat of {uid_code.get(r['dup_of'], r['dup_of'])}")
                    st.checkbox("Keep anyway", value=bool(r["dup_keep"]), key=f"k_{r['uid']}",
                                on_change=save, args=(r["uid"], "dup_keep", f"k_{r['uid']}"))
                if r["also_in"]:
                    st.caption(f"Also appears in: {r['also_in']}")
                if is_mcq(r["category"]):
                    st.markdown(f"**Answer:** {r['ms_answer'] or '—'}")
            with a:
                for s in r["segs"]:
                    st.image(render(r["src"], tuple(s)), width="stretch")
                if not is_mcq(r["category"]):
                    with st.expander("Mark scheme"):
                        if r["ms_segs"]:
                            for s in r["ms_segs"]:
                                st.image(render(r["ms_src"], tuple(s)), width="stretch")
                        else:
                            st.write("Not matched automatically.")


LABELS = {"category": "paper type", "topics": "topics", "years": "years", "sessions": "sessions",
          "dups": "repeated questions", "author": "name", "wm": "watermark", "op": "watermark strength",
          "newpage": "new page per topic", "title": "title", "with_cover": "cover", "use_cover_image": "cover picture",
          "per_topic": "numbering", "show_also": "'Also needs' titles", "dividers": "topic pages",
          "qr_mode": "QR codes", "qr_url": "QR address", "require_ms": "missing mark schemes",
          "drop_removed": "removed content", "name_suffix": "booklet", "grouping": "chapter grouping"}


def booklet_preview():
    """The real booklet, page by page, exactly as built; fix a question next to the page it is on."""
    job_panel("build", lambda r: None)
    building = bool(jobs.get("build") and jobs.get("build").running)
    picked = st.session_state.get("pv_booklet")
    last = preview.latest(picked)
    newest = preview.latest()
    if picked and last and newest and last["qp"] == newest["qp"]:
        picked = None
    if not last:
        st.info("No booklet yet. Choose what goes in on the Build step and press Build: the booklet then shows "
                "here page by page, with its contents page, page numbers and QR codes.", icon=":material/info:")
        st.page_link("app_pages/build.py", label="Go to Build", icon=":material/arrow_forward:")
        return
    used, now = last["settings"], st.session_state.get("bd_settings")
    changed = [] if picked else [LABELS.get(k, k) for k in used if now and now.get(k) != used.get(k)]
    if picked:
        with st.container(horizontal=True, vertical_alignment="center"):
            st.info(f"Showing an older booklet from History: **{last['qp']}**", icon=":material/history:",
                    width="stretch")
            if st.button("Show the newest", key="pv_newest"):
                st.session_state.pop("pv_booklet", None)
                st.rerun()
    with st.container(horizontal=True, vertical_alignment="center"):
        if changed:
            st.warning(f"You changed the Build settings since this booklet was made ({', '.join(changed)}).",
                       icon=":material/sync_problem:", width="stretch")
            if st.button("Rebuild with the new settings", type="primary", icon=":material/refresh:", disabled=building):
                st.session_state.pop("pv_booklet", None)
                jobs.start("build", "Rebuilding the booklet", preview.run_build, settings=now)
                st.rerun()
        else:
            st.caption(f"**{last['qp']}** · {last['questions']} questions in {last['topics']} topics. Fixes you make "
                       "here (topic, exclude) show in the booklet after you rebuild.", width="stretch")
            if st.button("Rebuild with my fixes", icon=":material/refresh:", disabled=building):
                st.session_state.pop("pv_booklet", None)
                jobs.start("build", "Rebuilding the booklet", preview.run_build, settings=used)
                st.rerun()
        with st.popover("Download", icon=":material/download:"):
            st.download_button("Questions PDF", last["qp_path"].read_bytes, last["qp"], "application/pdf",
                               icon=":material/download:", on_click="ignore", key="pv_dl_qp")
            st.download_button("Mark scheme PDF", last["ms_path"].read_bytes, last["ms"], "application/pdf",
                               icon=":material/download:", on_click="ignore", key="pv_dl_ms")

    which = st.segmented_control("Booklet", ["Questions", "Mark scheme"], default="Questions", required=True,
                                 label_visibility="collapsed", **keep("pv_which"))
    path = last["qp_path"] if which == "Questions" else last["ms_path"]
    pmap = last["pages"] if which == "Questions" else last["ms_pages"]
    n_pages = preview.page_count(path)
    with db.conn() as c:
        qrows = {r["uid"]: r for r in db.all_questions(c) if r["uid"] in pmap}
    # jump to a topic: the first page of its first question
    from core import grouping as grp
    _cof = grp.get((last.get("settings") or {}).get("grouping") or "topics").chapter_of
    first_page = {}                                   # chapter of the booklet's grouping -> first page
    for uid, (a, b) in sorted(pmap.items(), key=lambda kv: kv[1][0]):
        t = _cof.get(qrows[uid]["topic"]) if uid in qrows else None
        if t and t not in first_page:
            first_page[t] = a
    key = f"pv_page_{which}"
    st.session_state.setdefault(key, 1)
    st.session_state[key] = min(max(1, st.session_state[key]), n_pages)

    def go(delta=None, topic_key=None):
        if topic_key:
            t = st.session_state[topic_key]
            if t in first_page:
                st.session_state[key] = max(1, first_page[t])      # the topic page before it (divider/heading)
        else:
            st.session_state[key] = min(max(1, st.session_state[key] + delta), n_pages)

    with st.container(horizontal=True, vertical_alignment="bottom", gap="small"):
        st.button("", icon=":material/chevron_left:", on_click=go, args=(-1,), key="pv_prev",
                  disabled=st.session_state[key] <= 1, help="Previous page")
        st.number_input(f"Page (of {n_pages})", 1, n_pages, key=key, width=130)
        st.button("", icon=":material/chevron_right:", on_click=go, args=(1,), key="pv_next",
                  disabled=st.session_state[key] >= n_pages, help="Next page")
        st.space("small")
        st.selectbox("Jump to chapter", list(first_page), index=None, placeholder="Jump to a chapter",
                     key=f"pv_topic_{which}", on_change=go, kwargs={"topic_key": f"pv_topic_{which}"}, width=360)
    pno = st.session_state[key] - 1
    on_page = [u for u, (a, b) in sorted(pmap.items(), key=lambda kv: (kv[1][0], kv[0])) if a <= pno <= b]
    left, right = st.columns([3, 2] if which == "Questions" else [4, 2], gap="medium")
    with left.container(border=True):
        st.image(preview.page_png(str(path), pno, path.stat().st_mtime), width="stretch")
    with right:
        if not on_page:
            st.caption("No question starts or ends on this page (cover, contents, a topic page, or the middle of "
                       "a long question).")
        for uid in on_page:
            r = qrows.get(uid)
            if not r:
                continue
            with st.container(border=True):
                st.markdown(f"**:primary[{r['code']} · Q{r['qnum']}]**"
                            f"{' :green[:material/check:]' if r['topic_manual'] else ''}")
                opts = topics_for(r["category"])
                opts = opts + ([r["topic"]] if r["topic"] not in opts else [])
                st.selectbox("Topic", opts, index=opts.index(r["topic"]), key=f"pv_t_{uid}",
                             on_change=save, args=(uid, "topic", f"pv_t_{uid}"))
                with st.container(horizontal=True):
                    st.checkbox("Checked", value=bool(r["topic_manual"]), key=f"pv_m_{uid}",
                                on_change=save, args=(uid, "topic_manual", f"pv_m_{uid}"))
                    st.checkbox("Leave out", value=bool(r["excluded"]), key=f"pv_x_{uid}",
                                on_change=save, args=(uid, "excluded", f"pv_x_{uid}"))
                if r["dup_of"]:
                    st.caption("Repeat of an earlier question.")


st.header("Review")
tab_book, tab_check = st.tabs(["Booklet preview", "Check questions one by one"], key="rv_tabs")
with tab_book:
    booklet_preview()
with tab_check:
    check_questions()
