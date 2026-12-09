"""History — every booklet you built, and how much space the subject uses (opened from app.py's top navigation)."""
from __future__ import annotations

import datetime as dt

import streamlit as st

from core import preview
from core.config import CATEGORY_LABELS, DATA, OUTPUT, PAPERS, SESSION_NAMES
from core.extract import CLEAN
from core.ui import render


def size(b: int) -> str:
    return f"{b / 1024 / 1024:.1f} MB" if b >= 1024 * 1024 else f"{b / 1024:.0f} KB"


st.header("History")
books = preview.history()
tab_books, tab_space = st.tabs([f"Booklets ({len(books)})", "Storage"], key="hi_tabs")

with tab_books:
    if not books:
        st.info("No booklets yet. Every booklet you build on the Build step is listed here, newest first.",
                icon=":material/info:")
        st.page_link("app_pages/build.py", label="Go to Build", icon=":material/arrow_forward:")
    for i, d in enumerate(books):
        s = d.get("settings") or {}
        when = dt.datetime.fromtimestamp(d["made"])
        with st.container(border=True):
            top, btns = st.columns([3, 2], vertical_alignment="center")
            with top:
                title = s.get("title") or d["qp"].rsplit("_classified", 1)[0].replace("_", " ")
                kind = CATEGORY_LABELS.get(s.get("category"), "") if s else ""
                st.markdown(f"**{title}**" + (f" · {kind}" if kind else ""))
                bits = [f"{when:%d %b %Y, %H:%M}"]
                if d.get("questions"):
                    bits.append(f"{d['questions']} questions in {d['topics']} topics")
                if s.get("years"):
                    bits.append(f"{s['years'][0]}–{s['years'][1]}")
                if s.get("sessions") and len(s["sessions"]) < len(SESSION_NAMES):
                    bits.append(", ".join(SESSION_NAMES[x] for x in s["sessions"]))
                if s.get("qr_mode") and s["qr_mode"] != "off":
                    bits.append({"online": "QR to PapaCambridge", "link": "QR to your images",
                                 "text": "QR with the answer"}.get(s["qr_mode"], "QR codes"))
                bits.append(size(d["size"]))
                st.caption(" · ".join(bits))
                if s.get("topics") and len(s["topics"]) <= 6:
                    st.caption("Topics: " + ", ".join(s["topics"]))
            with btns.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center"):
                if d["previewable"]:
                    if st.button("Open in Review", icon=":material/visibility:", key=f"hi_open_{i}",
                                 type="primary" if i == 0 else "secondary"):
                        st.session_state["pv_booklet"] = d["qp"]
                        st.switch_page("app_pages/review.py")
                st.download_button("Questions", d["qp_path"].read_bytes, d["qp"], "application/pdf",
                                   icon=":material/download:", on_click="ignore", key=f"hi_qp_{i}")
                if d["ms_path"]:
                    st.download_button("Mark scheme", d["ms_path"].read_bytes, d["ms"], "application/pdf",
                                       icon=":material/download:", on_click="ignore", key=f"hi_ms_{i}")
                with st.popover("", icon=":material/delete:", help="Delete this booklet"):
                    st.write("Delete this booklet and its mark scheme? This can't be undone, but you can "
                             "always build it again.")
                    if st.button("Delete", type="primary", key=f"hi_del_{i}", icon=":material/delete:"):
                        preview.delete_booklet(d)
                        if st.session_state.get("pv_booklet") == d["qp"]:
                            st.session_state.pop("pv_booklet", None)
                        st.rerun()
            if not d["previewable"]:
                st.caption("Built before the page preview existed: download it, or build it again to see it on "
                           "Review.")

with tab_space:
    from core import db
    n_pp, b_pp = preview.folder_size(PAPERS)
    n_cl, b_cl = preview.folder_size(CLEAN)
    n_out, b_out = preview.folder_size(OUTPUT)
    b_db = (DATA / "classifier.db").stat().st_size if (DATA / "classifier.db").exists() else 0
    with db.conn() as c:
        n_papers = c.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
        n_q = c.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
        n_checked = c.execute("SELECT COUNT(*) FROM questions WHERE topic_manual=1").fetchone()[0]
    total = b_pp + b_cl + b_out + b_db
    st.metric("Space this subject uses", size(total), border=True, width=260)
    rows = [
        {"What": "Past papers (question papers and mark schemes)", "Files": n_pp, "Size": size(b_pp),
         "Notes": "What you downloaded or dropped in. Needed to build booklets."},
        {"What": "Cleaned copies of the papers", "Files": n_cl, "Size": size(b_cl),
         "Notes": "Papers with the download sites' stamps removed. Made again automatically when needed."},
        {"What": "Booklets", "Files": n_out, "Size": size(b_out),
         "Notes": f"{len(books)} booklets with their mark schemes (and QR images, if any)."},
        {"What": "Question library", "Files": 1 if b_db else 0, "Size": size(b_db),
         "Notes": f"{n_papers} papers prepared, {n_q} questions, {n_checked} checked by you. Back this up."},
    ]
    st.dataframe(rows, hide_index=True, width="stretch", alt="Disk space used by this subject")
    st.caption(f"Folder: `{DATA.parent}`")

    st.subheader("Free up space")
    with st.container(horizontal=True, vertical_alignment="center"):
        if st.button(f"Clear cleaned copies ({size(b_cl)})", icon=":material/cleaning_services:",
                     disabled=not n_cl, help="Safe: they are made again from the papers when a question is shown or "
                                             "a booklet is built (a little slower the first time)."):
            for f in CLEAN.glob("*"):
                if f.is_file():
                    f.unlink()
            render.clear()
            preview.page_png.clear()
            st.rerun()
        if st.button("Clear picture cache", icon=":material/image:",
                     help="Pictures of questions and booklet pages kept in memory for speed."):
            render.clear()
            preview.page_png.clear()
            st.toast("Picture cache cleared.")
    old = [d for d in books[1:] if not d["previewable"]]
    if old:
        with st.popover(f"Delete {len(old)} old booklet(s) without a preview "
                        f"({size(sum(d['size'] for d in old))})", icon=":material/delete_sweep:"):
            st.write("Deletes the booklets built before the page preview existed. This can't be undone.")
            if st.button("Delete them", type="primary", key="hi_del_old"):
                for d in old:
                    preview.delete_booklet(d)
                st.rerun()
