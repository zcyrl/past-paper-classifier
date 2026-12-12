"""Get papers — page of the classifier app (opened from app.py's top navigation)."""
from __future__ import annotations

import json

import streamlit as st

from core import db
from core.config import (PAPERS, OUTPUT, SESSION_NAMES, SESSION_ORDER, SUBJECT, PROFILE, CATEGORIES,
                         CATEGORY_LABELS, CIE_CATEGORIES, INFO, DEFAULT_CATEGORIES)
from pathlib import Path

from core.papers import wanted_files, download, local_papers, load_sources, SOURCES_FILE, ms_name_for, estimate_download
from core.pipeline import download_and_prepare, prepare, pending
from core.classify import (load_topics, save_topics, topic_names, classify_all, find_duplicates,
                           UNCLASSIFIED, Classifier, topic_years, topic_list, topics_for, included_topics,
                           is_included, set_included)
from core.booklet import build
from core import jobs
from core.ui import render, SESS, YR_MIN, YR_MAX, keep, job_panel

st.header("Get papers")
if SUBJECT == "maths":
    st.write("Downloads 4MA1 question papers and mark schemes (Higher 1H and 2H, Foundation 1F and 2F, and the "
             "R versions) from Physics & Maths Tutor, then prepares them for booklets. Files already in the folder "
             "are skipped. You can also drop PDFs into the "
             "papers folder with any file name: each one is recognised from its first page and renamed "
             "(for example `4ma1_1h_s23_qp.pdf`).")
elif SUBJECT == "chem_edexcel":
    st.write("Downloads Edexcel IAL Chemistry (Units 1–6: WCH11–WCH16) question papers and mark schemes from "
             "Physics & Maths Tutor, then cuts out every question, matches its mark scheme and sorts it into "
             "units and topics. Files already in the folder are skipped. You can also drop PDFs into the papers "
             "folder with any file name: each one is recognised from its cover/header pages and renamed "
             "(for example `wch11_s23_qp.pdf`).")
elif SUBJECT == "chem_edexcel_linear":
    st.write("Downloads Edexcel A Level Chemistry Linear (9CH0 Papers 1–3 & AS 8CH0 Papers 1–2) question papers "
             "and mark schemes from Physics & Maths Tutor, then cuts out every question, matches its mark scheme "
             "and sorts it into Topics 1–19. Files already in the folder are skipped. You can also drop PDFs into "
             "the papers folder with any file name: each one is recognised from its cover/header pages and renamed "
             "(for example `9ch0_1_s23_qp.pdf`).")
elif SUBJECT == "chem_edexcel_igcse":
    st.write("Downloads Edexcel International GCSE Chemistry 4CH1 question papers and mark schemes (Paper 1C, "
             "Paper 2C and their R versions) from Physics & Maths Tutor, then cuts out every question, matches its "
             "mark scheme and sorts it into the specification's sub-topics. Files already in the folder are "
             "skipped. You can also drop PDFs into the papers folder with any file name: each one is recognised "
             "from its cover page and renamed (for example `4ch1_1c_s24_qp.pdf`).")
elif SUBJECT == "chem_edexcel_igcse_modular":
    st.write("Downloads Edexcel International GCSE Chemistry (Modular) 4XCH1 question papers and mark schemes "
             "(Unit 1 4WCH1 and Unit 2 4WCH2, June and November) from British Student Room, then cuts out every "
             "question, matches its mark scheme and sorts it into the specification's sub-topics. The modular "
             "qualification was first examined in June 2025, so there are almost no papers yet: 4CH1 linear "
             "papers (category 'Borrowed from 4CH1') are used as a question source for the same topics. Files "
             "already in the folder are skipped; any PDF dropped in is recognised from its cover page and "
             "renamed (for example `4wch1_s25_qp.pdf`).")
elif CIE_CATEGORIES:
    st.write("Downloads question papers and mark schemes for every variant of the papers you choose, then "
             "prepares them for booklets: every question is cut out, matched to its mark scheme and sorted into a "
             "topic. Files already in the folder are skipped. You can also drop PDFs into the papers folder; keep the "
             f"Cambridge names, for example `{PROFILE['example_name']}`.")
else:
    st.write("Downloads question papers and mark schemes for every variant, then prepares them for booklets. "
             "Files already in the folder are skipped. You can also drop PDFs into the papers folder; keep the Cambridge names, for example "
             "`0625_s17_qp_42.pdf`.")

with st.container(border=True):
    if SUBJECT == "physics":
        preset = st.segmented_control("What to download", ["Main library 2010–2020",
                                      "Recent papers for Unit 6 (2023–2026)", "Custom"],
                                      default="Main library 2010–2020", required=True, **keep("gp_preset"))
        default_years = (2023, 2026) if preset.startswith("Recent") else (2010, 2020)
        years = st.slider("Years", 2010, 2026, default_years, disabled=not preset.startswith("Custom"),
                          **keep(f"gp_years_{preset}"))
    else:
        years = st.slider("Years", YR_MIN, YR_MAX, PROFILE["years_default"], **keep("gp_years"))
    sessions = st.pills("Sessions", SESS, selection_mode="multi", default=SESS,
                        format_func=lambda s: SESSION_NAMES[s], **keep("gp_sessions"))
    if SUBJECT == "maths":
        mpapers = st.pills("Papers", ["1h", "2h", "1f", "2f"], selection_mode="multi", default=["1h", "2h"],
                           format_func=lambda p: f"Paper {p.upper()} ({'Higher' if p.endswith('h') else 'Foundation'})",
                           **keep("gp_papers"))
        files = wanted_files(range(years[0], years[1] + 1), sessions, CATEGORIES, papers=mpapers)
    else:
        cats = st.pills("Papers (every paper in the syllabus)", CATEGORIES, selection_mode="multi",
                        default=DEFAULT_CATEGORIES, format_func=CATEGORY_LABELS.get, **keep("gp_papers"))
        files = wanted_files(range(years[0], years[1] + 1), sessions, cats)
    todo, kb = estimate_download(files)
    running = any(j.name in ("papers", "download", "process") or j.label.startswith("Getting papers")
                  for j in jobs.busy())
    with st.container(horizontal=True, vertical_alignment="center"):
        go = st.button("Download and prepare", type="primary", icon=":material/download:",
                       disabled=not todo or running, help="Already working." if running else
                       "Downloads the papers, then cuts out every question, matches it to its mark scheme and "
                       "sorts it into a topic, ready for booklets.")
        if not files:
            st.caption("Pick at least one session and one paper.")
        elif not todo:
            st.caption(f"All {len(files)} files for this choice are already in the folder.")
        else:
            size = f"{kb / 1024:.0f} MB" if kb >= 1024 else f"{kb:.0f} KB"
            st.markdown(f"About **{size}** to download, {todo} files not in the folder yet"
                        + (f" ({len(files) - todo} already there)" if todo < len(files) else "") + ".")
    if files and todo:
        st.caption("Some session and variant combinations were never set; they are skipped, so the real download "
                   "is usually smaller.")

if SUBJECT == "maths":
    from core.maths_papers import unrecognised_maths
    local_papers()                       # renames any newly dropped files
    odd = unrecognised_maths(PAPERS)
    if odd:
        st.warning("These PDFs in the papers folder could not be recognised (not a 4MA1 paper?) and "
                   "are ignored: " + ", ".join(odd))
elif SUBJECT == "chem_edexcel":
    from core.edexcel_chem_papers import unrecognised_edexcel_chem
    local_papers()                       # renames any newly dropped files
    odd = unrecognised_edexcel_chem(PAPERS)
    if odd:
        st.warning("These PDFs in the papers folder could not be recognised (not a WCH11–WCH16 paper?) and "
                   "are ignored: " + ", ".join(odd))
elif SUBJECT == "chem_edexcel_linear":
    from core.edexcel_chem_linear_papers import unrecognised_edexcel_chem_linear
    local_papers()                       # renames any newly dropped files
    odd = unrecognised_edexcel_chem_linear(PAPERS)
    if odd:
        st.warning("These PDFs in the papers folder could not be recognised (not a 9CH0 / 8CH0 paper?) and "
                   "are ignored: " + ", ".join(odd))
elif SUBJECT == "chem_edexcel_igcse":
    from core.edexcel_chem_igcse_papers import unrecognised_edexcel_chem_igcse
    local_papers()                       # renames any newly dropped files
    odd = unrecognised_edexcel_chem_igcse(PAPERS)
    if odd:
        st.warning("These PDFs in the papers folder could not be recognised (not a 4CH1 paper?) and "
                   "are ignored: " + ", ".join(odd))
elif SUBJECT == "chem_edexcel_igcse_modular":
    from core.edexcel_chem_igcse_modular_papers import unrecognised_edexcel_chem_igcse_modular
    local_papers()                       # renames any newly dropped files
    odd = unrecognised_edexcel_chem_igcse_modular(PAPERS)
    if odd:
        st.warning("These PDFs in the papers folder could not be recognised (not a 4XCH1 or 4CH1 paper?) and "
                   "are ignored: " + ", ".join(odd))
busy = any(j.name in ("papers", "download", "process") or j.label.startswith("Getting papers")
                  for j in jobs.busy())
if go:
    jobs.start("papers", "Getting papers", download_and_prepare, stoppable=True, files=files)
    st.rerun()

waiting = pending()
if waiting and not busy:
    with st.container(border=True, horizontal=True, vertical_alignment="center"):
        st.markdown(f":orange[:material/pending:] **{len(waiting)}** paper{'s are' if len(waiting) != 1 else ' is'} "
                    "in the folder but not ready for booklets yet (dropped in by hand, or a download was stopped).")
        if st.button("Prepare them", type="primary", icon=":material/play_arrow:", key="prep_pending"):
            jobs.start("papers", "Preparing papers", prepare, stoppable=True)
            st.rerun()


def show_papers(res):
    job = jobs.get("papers")
    rep = res.get("prepared")
    if rep and st.session_state.get("papers_cleared") != job.started:
        render.clear()                                  # pictures of re-cut questions must be redrawn
        st.session_state["papers_cleared"] = job.started
    if res["ok"] or res["skipped"] or res["missing"]:
        done = "Download stopped" if res.get("stopped") else "Downloaded"
        st.success(f"{done}: {len(res['ok'])} new files, {len(res['skipped'])} already in the folder, "
                   f"{len(res['missing'])} not found.", icon=":material/check_circle:")
        if res["missing"]:
            with st.expander("Not found (normal for sessions and variants that were never set)"):
                st.write(", ".join(res["missing"]))
    if rep:
        msg = (f"Prepared {rep['papers']} paper{'s' if rep['papers'] != 1 else ''}: {rep['questions']} questions cut out, "
               f"matched to their mark schemes and sorted into topics.")
        (st.warning if rep.get("stopped") else st.success)(
            msg + (" Stopped before the end; press Prepare them to finish." if rep.get("stopped") else ""),
            icon=":material/content_cut:")
        if rep["warnings"]:
            st.caption(f":orange[{len(rep['warnings'])} paper(s) need a look] (see Papers with warnings below).")
    with st.container(horizontal=True, vertical_alignment="center"):
        if rep and rep["questions"]:
            st.page_link("app_pages/topics.py", label="Next: choose the topics", icon=":material/arrow_forward:")
        if st.button("Dismiss", type="tertiary", key="dl_dismiss"):
            jobs.clear("papers")
            st.rerun()


job_panel("papers", show_papers)
if jobs.get("download") and jobs.get("download").running:      # a download started by an older version of the app
    job_panel("download", show_papers)

st.subheader("Your past papers")
mine = sorted((x for x in local_papers() if x["kind"] == "qp"),
              key=lambda x: (-x["year"], SESSION_ORDER.get(x["session"], 0), x["component"]))
if not mine:
    st.info("No papers in the folder yet. Download some above, or drop PDFs into the papers folder below.",
            icon=":material/folder_open:")
else:
    by_type = {}
    for x in mine:
        by_type.setdefault(x["category"], []).append(x)
    st.caption("  \n".join(f"{CATEGORY_LABELS.get(c, c)}: **{len(v)}** paper{'s' if len(v) != 1 else ''}, {min(y['year'] for y in v)}–"
                           f"{max(y['year'] for y in v)}" for c, v in by_type.items() if c))
    with st.container(horizontal=True, vertical_alignment="bottom"):
        kinds = [c for c in CATEGORIES if c in by_type]
        ptype = st.selectbox("Paper type", kinds, format_func=CATEGORY_LABELS.get, **keep("lib_type"), width=360)
        pick = st.selectbox("Paper", by_type.get(ptype, []), format_func=lambda x: x["code"], key="lib_paper",
                            width=260)
        if pick:
            qp_path = Path(pick["path"])
            ms_path = qp_path.with_name(ms_name_for(qp_path.name))
            st.download_button("Question paper", qp_path.read_bytes, qp_path.name, "application/pdf",
                               icon=":material/download:", on_click="ignore", key="lib_qp")
            st.download_button("Mark scheme", ms_path.read_bytes if ms_path.exists() else b"", ms_path.name,
                               "application/pdf", icon=":material/download:", on_click="ignore", key="lib_ms",
                               disabled=not ms_path.exists(),
                               help=None if ms_path.exists() else "This paper's mark scheme is not in the folder.")

st.caption("Papers folder")
st.code(str(PAPERS), language=None, wrap_lines=True)
with st.expander("Download sources (edit if a site changes its links)", icon=":material/link:"):
    txt = st.text_area("sources.json", json.dumps(load_sources(), indent=2), height=220)
    if st.button("Save sources", icon=":material/save:"):
        try:
            SOURCES_FILE.write_text(json.dumps(json.loads(txt), indent=2), encoding="utf-8")
            st.success("Sources saved.")
        except Exception as e:
            st.error(f"Not saved: this is not valid JSON ({e}). Fix the text and save again.")

with db.conn() as c:
    report = [dict(r) for r in c.execute(
        "SELECT code AS paper, n_items AS questions, warning FROM papers WHERE COALESCE(warning,'') != '' "
        "ORDER BY year, session, component")]
if report:
    with st.expander(f"Papers with warnings ({len(report)})", icon=":material/warning:"):
        st.dataframe(report, width="stretch", hide_index=True, alt="Prepared papers with warnings")
        st.caption("'no match for Q5' means that question's mark scheme was not found automatically; "
                   "'could not find Q7' means a question may be missing. Check them on Review (filter by paper).")
with st.expander("Prepare every paper again", icon=":material/refresh:"):
    st.caption("Only needed after an app update that improves how questions are cut out. Topics you fixed by "
               "hand are kept.")
    if st.button("Prepare everything again", icon=":material/refresh:", disabled=busy, key="prep_all"):
        jobs.start("papers", "Preparing every paper again", prepare, stoppable=True, force=True)
        st.rerun()
