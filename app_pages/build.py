"""Build booklets — page of the classifier app (opened from app.py's top navigation)."""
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
from core import grouping as grp
from core import jobs
from core.ui import render, SESS, YR_MIN, YR_MAX, paper_type_picker, keep, job_panel

# open with the settings of the last booklet you built (Review shows that booklet), until you change them
if not st.session_state.get("bd_seeded"):
    st.session_state["bd_seeded"] = True
    from core.preview import latest as _latest, load_prefs
    _s = load_prefs() or (_latest() or {}).get("settings")
    if _s:
        _seed = {"bd_years": tuple(_s["years"]), "bd_sessions": _s["sessions"], "bd_dups": _s["dups"],
                 "bd_author": _s["author"], "bd_wm": _s["wm"], "bd_op": _s["op"], "bd_newpage": _s["newpage"],
                 "bd_dividers": _s["dividers"], "bd_per_topic": _s["per_topic"], "bd_also": _s["show_also"],
                 "bd_qr": _s["qr_mode"], "bd_qr_url": _s["qr_url"], "bd_require_ms": _s["require_ms"],
                 "bd_removed": _s["drop_removed"], "bd_type": _s["category"],
                 "bd_grouping": _s.get("grouping") or grp.default_key(),
                 "bd_cover_style": "My picture" if _s.get("use_cover_image") else
                                   "Plain (title and name)" if _s["with_cover"] else "None"}
        if not _s.get("name_suffix"):
            _seed["bd_title_None"] = _s["title"]
            _g = grp.get(_s.get("grouping") or grp.default_key())
            _full = grp.chapters_for(_s["category"], _g)
            _picked = [t for t in _s.get("picked_topics", []) if t in _full]
            if _picked:                                          # you had picked only some chapters
                _seed[f"bd_topics_{_s['category']}_{_g.key}_None"] = _picked
        for _k, _v in _seed.items():
            if _k not in st.session_state and _v is not None:
                st.session_state[_k] = _v
st.header("Build booklets")
st.write("Pick what goes in, then build a question booklet and its matching mark scheme, with the same numbering.")
topics = topic_names()
unit_topics, unit_sel = None, None
tdata = load_topics()
use_topics = included_topics(tdata)           # ticked on the Topics page
G = grp.get("topics", tdata)                  # how topics become chapters (picked below)
left, right = st.columns(2, gap="medium")

with left.container(border=True, height="stretch"):
    st.subheader("What goes in")
    if PROFILE["booklet_by_unit"] or tdata.get("twins"):      # 4MA1 1H / 2H topics file
        cat = CATEGORIES[0]
        units_order = []
        for u, t_, _ in topic_list():
            if u not in units_order:
                units_order.append(u)
        unit_sel = st.segmented_control("Booklet", units_order, default=units_order[0], required=True, **keep("bd_unit"))
        unit_topics = [t_ for u, t_, _ in topic_list() if u == unit_sel]
    else:
        cat = paper_type_picker(key="bd_type")
        _gopts = grp.schemes(tdata)
        _gname = {k: n for k, n, _ in _gopts}
        _gkeys = [k for k, _, _ in _gopts]
        if st.session_state.get("bd_grouping") not in _gkeys:
            st.session_state["bd_grouping"] = grp.default_key(tdata)
        gkey = st.selectbox("Chapters", _gkeys, format_func=_gname.get, **keep("bd_grouping"),
                            help="How the sorted topics are grouped into the booklet's chapters: a preset (your own "
                                 "chapter list, the syllabus), every topic, one chapter per unit, or your Custom "
                                 "grouping. Set the default and make your own on the Topics step.")
        G = grp.get(gkey, tdata)
        topics = grp.chapters_for(cat, G, tdata)
        use_topics = topics
        if G.key != "topics":
            with st.expander(f"{len(topics)} chapters in this grouping", icon=":material/account_tree:"):
                _ch = {ch: ts for _, ch, ts in G.chapters}
                st.markdown("\n".join(f"{i}. **{ch}**" + (f" — {', '.join(_ch[ch])}" if _ch[ch] != [ch] else "")
                                       for i, ch in enumerate(topics, 1)))
    years = st.slider("Years", YR_MIN, YR_MAX, PROFILE["years_default"], **keep("bd_years"))
    sessions = st.pills("Sessions", SESS, selection_mode="multi", default=SESS, **keep("bd_sessions"),
                        format_func=lambda s: SESSION_NAMES[s])
    own = {t: y for t, y in topic_years().items() if y}
    if own:
        groups = {}
        for t, y in own.items():
            groups.setdefault(y, []).append(t)
        for y, ts in groups.items():
            st.caption(f"{', '.join(ts)} always use their own years {y[0]}–{y[1]} (set on the Topics step), "
                       "whatever years you pick here.")
    pool = unit_topics or topics
    tsel = st.multiselect("Chapters to include", [t for t in pool if t in use_topics],
                          placeholder="All ticked chapters, in chapter order",
                          **keep(f"bd_topics_{cat}_{G.key}_{unit_sel}"))
    off = [t for t in pool if t not in use_topics] if unit_topics else grp.chapters_off(cat, G, tdata)
    if off:
        st.caption(f"{len(off)} topic(s) are switched off on the Topics step and left out: {', '.join(off)}")
    with db.conn() as c:
        n_unc = c.execute("SELECT COUNT(*) FROM questions WHERE category=? AND topic=? AND excluded=0",
                          (cat, UNCLASSIFIED)).fetchone()[0]
        n_cat = c.execute("SELECT COUNT(*) FROM questions WHERE category=?", (cat,)).fetchone()[0]
    from core.pipeline import pending
    n_wait = len(pending())
    if n_wait:
        st.caption(f":orange[{n_wait} paper(s) in the folder are not prepared yet, so they are not in booklets.] "
                   "Press Prepare them on the Get papers step.")
    if n_unc:
        st.caption(f":orange[{n_unc} question(s) of this paper type are Unclassified and not in booklets yet.] "
                   "Give them a topic on the Review step (Topic: Unclassified).")
    if unit_topics and not tsel:
        tsel = [t for t in unit_topics if t in use_topics]
    dups = st.toggle("Include repeated questions", value=False, **keep("bd_dups"))
    require_ms = st.toggle("Leave out questions with no mark scheme", value=True, **keep("bd_require_ms"),
                           help="Missing mark-scheme file, or a question Cambridge discounted.")
    drop_removed = st.toggle("Handle content removed from the syllabus", value=True, **keep("bd_removed"),
                             help="Leaves out questions made only of removed content and adds 'skip part' notes.")

with right.container(border=True, height="stretch"):
    st.subheader("How the booklet looks")
    default_title = PROFILE["booklet_title"] + (f" — {unit_sel.split(' ')[0]}" if unit_sel else "")
    title = st.text_input("Booklet title", default_title, **keep(f"bd_title_{unit_sel}"))
    c1, c2 = st.columns(2)
    author = c1.text_input("Name on cover and footer", "", **keep("bd_author"))
    wm = c2.text_input("Watermark", "", **keep("bd_wm"))
    op = st.slider("Watermark strength", 0.03, 0.30, 0.10, 0.01, **keep("bd_op"))
    newpage = st.toggle("Start each topic on a new page", value=True, **keep("bd_newpage"))
    dividers = st.toggle("Add a page with only the topic name before each topic", value=True, **keep("bd_dividers"))
    per_topic = st.toggle("Restart question numbers in each topic", value=True, **keep("bd_per_topic"))
    show_also = st.toggle("Show 'Also needs' titles on multi-topic questions", value=True, **keep("bd_also"))
    st.markdown("**Cover**")
    from core.preview import cover_bytes, cover_file, save_cover, remove_cover, COVERS
    from core.cmyk import is_cmyk_jpeg, print_dpi_on_a4
    cov = cover_bytes(cat)
    paper_name = PROFILE["paper_word"].get(cat, cat)
    cover_style = st.segmented_control(
        "Cover", ["None", "Plain (title and name)", "My picture"], label_visibility="collapsed", required=True,
        default="My picture" if cov else "None", **keep("bd_cover_style"))
    if cover_style == "My picture":
        if cov:
            with st.container(horizontal=True, vertical_alignment="center"):
                st.image(cov, width=90)
                own = cover_file(cat) == COVERS / f"{cat}.jpg"
                dpi = print_dpi_on_a4(cov)
                st.caption((f"Cover for **{paper_name}** booklets" if own else
                            f"Shared cover (no {paper_name} cover of its own yet)") +
                           (" · CMYK, print-ready" if is_cmyk_jpeg(cov) else " · converted to CMYK when built") +
                           (f" · {dpi} dpi on A4" + (" (soft in print, 300 is best)" if dpi < 200 else "")
                            if dpi else ""))
                if st.button("Remove", icon=":material/delete:", type="tertiary", key="cover_rm"):
                    remove_cover(cat)
                    st.rerun()
        up = st.file_uploader(f"Upload the {paper_name} cover (PNG, JPG, WebP, TIFF or PDF; A4 portrait, "
                              "300 dpi = 2480 × 3508 px looks best). It is turned into CMYK for printing.",
                              type=["png", "jpg", "jpeg", "webp", "tif", "tiff", "bmp", "pdf"],
                              key=f"cover_up_{cat}")
        if up is not None and st.session_state.get("cover_up_done") != (cat, up.file_id):
            try:
                save_cover(cat, up.getvalue())
                st.session_state["cover_up_done"] = (cat, up.file_id)
                st.rerun()
            except ValueError as e:
                st.error(f"Could not use that file as a cover: {e}", icon=":material/error:")
    with_cover = cover_style != "None"
    use_cover_image = cover_style == "My picture" and cov is not None

with st.container(border=True):
    st.subheader("QR codes to the mark scheme")
    site = "Physics & Maths Tutor" if SUBJECT in ("maths", "chem_edexcel", "chem_edexcel_linear", "chem_edexcel_igcse") else "British Student Room" if SUBJECT == "chem_edexcel_igcse_modular" else "PapaCambridge"
    qr_opts = {"off": "No QR codes",
               "online": f"Mark scheme on {site}",
               "link": "Your own uploaded images",
               "text": "Answer inside the QR (multiple choice only, works offline)"}
    if not any(is_mcq(c) for c in CATEGORIES):
        qr_opts.pop("text")
    qr_mode = st.segmented_control("QR codes", list(qr_opts), default="online", required=True, **keep("bd_qr"),
                                   format_func=qr_opts.get, label_visibility="collapsed")
    qr_url = ""
    if qr_mode == "online":
        st.caption(f"Ready, nothing to set up. Each question's QR is made from the paper it came from (the year, "
                   f"session, paper and variant printed above it) and opens that paper's official mark scheme on "
                   f"{site}, at the page with the answer (on a few phones it opens at page 1). Needs internet.")
        from core.qr import online_ms_url
        with db.conn() as c:
            _ex = c.execute("SELECT * FROM questions WHERE category=? AND ms_file IS NOT NULL "
                            "ORDER BY year DESC, qnum LIMIT 1", (cat,)).fetchone()
        if _ex:
            _ex = dict(_ex)
            _ex["ms_segs"] = json.loads(_ex["ms_segs"]) if isinstance(_ex["ms_segs"], str) else _ex["ms_segs"]
            _u = online_ms_url(_ex)
            if _u:
                st.markdown(f"Try one: [{_ex['code']} Q{_ex['qnum']} mark scheme]({_u})")
    elif qr_mode == "link":
        qr_url = st.text_input("Web address of the folder you will upload the images to", **keep("bd_qr_url"),
                               placeholder=PROFILE["qr_placeholder"])
        st.caption("Shows only this question's answer, as a picture. After building, upload the contents of the '…_QR_markschemes' folder (or zip) to exactly this "
                   "address. Each QR opens <address>/<question id>.png. File names never change, so you can "
                   "rebuild later and only upload new files.")
    elif qr_mode == "text" and not is_mcq(cat):
        st.warning("Answer-inside-QR only works for multiple choice. Theory mark schemes are too long; use the "
                   "link option instead.")

chosen = tsel or [t for t in pool if t in use_topics]
# how many questions this choice gives (before repeats and missing mark schemes are left out)
_own = topic_years()
with db.conn() as c:
    _qs = c.execute("SELECT topic, year, session FROM questions WHERE category=? AND excluded=0", (cat,)).fetchall()
_set = G.topics_in(chosen) & set(included_topics(tdata))
n_match = sum(1 for q in _qs if q["topic"] in _set and q["session"] in sessions
              and (_own.get(q["topic"]) or years)[0] <= q["year"] <= (_own.get(q["topic"]) or years)[1])
_yrs = sorted({q["year"] for q in _qs})
why_not = (f"No {CATEGORY_LABELS.get(cat, cat)} questions yet: press Download them and build below." if not n_cat
           else "Every topic is switched off on the Topics step." if not chosen
           else "Pick at least one session." if not sessions
           else (f"No questions match these years (your {CATEGORY_LABELS.get(cat, cat)} papers are from "
                 f"{_yrs[0]}–{_yrs[-1]}). Press Download them and build below, or change the years."
                 if _yrs else "No questions match.") if not n_match
           else None)
building = bool(jobs.get("build") and jobs.get("build").running)
with st.container(horizontal=True, vertical_alignment="center"):
    go = st.button("Build booklet and mark scheme", type="primary", icon=":material/menu_book:",
                   disabled=bool(why_not) or building, help="Already building." if building else None)
    if why_not:
        st.caption(f":orange[{why_not}]")
    else:
        st.caption(f"**{n_match}** questions match"
                   + (f" (your papers of this type are from {_yrs[0]}–{_yrs[-1]})" if _yrs and
                      (_yrs[0] < years[0] or _yrs[-1] > years[1]) else "")
                   + ". Repeats and questions without a mark scheme are left out if you chose so.")
# everything the booklet is built from; Review compares it with the booklet it shows
settings = dict(category=cat, topics=list(chosen), years=list(years), sessions=list(sessions), dups=dups,
                author=author, wm=wm, op=op, newpage=newpage, title=title, with_cover=with_cover,
                use_cover_image=use_cover_image, per_topic=per_topic, show_also=show_also, dividers=dividers,
                qr_mode=qr_mode, qr_url=qr_url, require_ms=require_ms, drop_removed=drop_removed,
                name_suffix=f"_{unit_sel.split(' ')[0]}" if unit_sel else "", grouping=G.key)
st.session_state["bd_settings"] = settings if not why_not else None
from core.preview import save_prefs
save_prefs({**settings, "picked_topics": list(tsel) if tsel != [t for t in unit_topics or [] if t in use_topics] else []})
if go:
    from core.preview import run_build
    jobs.start("build", "Building the booklet", run_build, settings=settings)
    st.rerun()

# papers of this type and these years that are not downloaded yet: get them and build, without leaving this step
from core.papers import wanted_files, estimate_download
if SUBJECT == "maths":
    _want = wanted_files(range(years[0], years[1] + 1), sessions, CATEGORIES,
                         papers=["1h", "2h"] if cat == "theory" else ["1f", "2f"])
else:
    _want = wanted_files(range(years[0], years[1] + 1), sessions, [cat])
_todo, _kb = estimate_download(_want) if sessions else (0, 0)
_fetching = any(j.name in ("papers", "download") for j in jobs.busy())
if _todo and chosen and sessions:
    _size = f"{_kb / 1024:.0f} MB" if _kb >= 1024 else f"{_kb:.0f} KB"
    with st.container(border=True, horizontal=True, vertical_alignment="center"):
        st.markdown(f":material/cloud_download: **{_todo}** {CATEGORY_LABELS.get(cat, cat)} files for "
                    f"{years[0]}–{years[1]} are not downloaded yet (about **{_size}**, less in practice: some "
                    "variants were never set).", width="stretch")
        if st.button("Download them and build", type="secondary" if n_cat and n_match else "primary",
                     icon=":material/download:", disabled=building or _fetching, key="fetch_build",
                     help="Already downloading on Get papers." if _fetching else
                     "Downloads and prepares the missing papers, then builds the booklet with the settings above. "
                     "You can switch steps meanwhile; the result appears here and on Review."):
            from core.preview import fetch_and_build
            jobs.start("build", "Getting papers, then building", fetch_and_build, stoppable=True,
                       files=_want, settings=settings)
            st.rerun()


def show_build(result):
    qp, ms, stats = result
    try:
        made_with = json.loads(qp.with_name(qp.stem + ".review.json").read_text(encoding="utf-8"))["settings"]
    except Exception:
        made_with = None
    if made_with and st.session_state.get("bd_settings") and made_with != st.session_state["bd_settings"]:
        st.caption(f"Last booklet: `{qp.name}` (made with other settings). All booklets are on the History page.")
        return
    st.success(f"Built {stats['questions']} questions in {stats['topics']} topics. Saved to `{OUTPUT}`.",
               icon=":material/check_circle:")
    if stats["ms_missing"]:
        st.warning(f"{stats['ms_missing']} questions have no automatically matched mark scheme; a note with the "
                   "paper and question is printed instead.")
    st.page_link("app_pages/review.py", label="Next: look through the booklet page by page and fix anything",
                 icon=":material/arrow_forward:")
    with st.container(horizontal=True):
        st.download_button("Questions PDF", qp.read_bytes, qp.name, "application/pdf", key="dl_qp",
                           icon=":material/download:", type="primary", on_click="ignore")
        st.download_button("Mark scheme PDF", ms.read_bytes, ms.name, "application/pdf", key="dl_ms",
                           icon=":material/download:", on_click="ignore")
        if stats.get("qr_zip"):
            st.download_button("Mark-scheme images (zip)", stats["qr_zip"].read_bytes, stats["qr_zip"].name,
                               "application/zip", key="dl_zip", icon=":material/folder_zip:", on_click="ignore")
    if stats.get("qr"):
        st.info(f"QR codes added to {stats['qr']} questions.")
    if stats.get("qr_folder"):
        st.caption(f"Images folder: `{stats['qr_folder']}`")


job_panel("build", show_build)
