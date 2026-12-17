"""Create a test — page of the classifier app (opened from app.py's top navigation).

1. Pick the units (and optional specific topics).
2. Pick the paper(s) the test is modelled on, years, and sessions.
3. Set paper lengths and time allowed.
4. Configure Difficulty (Any / Easy / Medium / Hard / Very Hard), Cambridge/Edexcel Grade Thresholds, and
   per-subject Chapter Precision (Strict / Balanced / Broad + advanced sub-part mark and confidence filters).
5. Preview every picked question with its verified chapter purity, difficulty rating, and official paper
   threshold, shuffle or adjust options, and generate the exam PDF + mark scheme (core/exam_pdf.py).
"""
from __future__ import annotations

import datetime as dt
import os

import streamlit as st

from core import db
from core import difficulty as D
from core import exam_rules as R
from core import jobs
from core import thresholds as T
from core.classify import classify_all
from core.config import DB_PATH, INFO, PROFILE, SESSION_CODES, SESSION_NAMES, SUBJECT, TOPICS_FILE
from core.ui import SESS, YR_MAX, YR_MIN, job_panel, keep

st.header("Create a test")
st.write("Pick the units, paper(s), and difficulty level. Every candidate question is verified by this subject's "
         "chapter-purity analyzer (blocking misclassified and cross-chapter questions) and ranked using official "
         f"{INFO['board']} grade thresholds, mark depth, and cognitive demand.")

UNITS = R.units()
PAPERS = R.papers()
by_name = {u["name"]: u for u in UNITS}
if not PAPERS:
    st.error("This subject has no paper list for tests yet (core/exam_rules.py, PAPERS).", icon=":material/error:")
    st.stop()


def _set(key, value):
    st.session_state[key] = value


def _file_sig() -> tuple[float, float]:
    db_m = os.path.getmtime(DB_PATH) if DB_PATH.exists() else 0.0
    tp_m = os.path.getmtime(TOPICS_FILE) if TOPICS_FILE.exists() else 0.0
    return (db_m, tp_m)


@st.cache_data(show_spinner=False, max_entries=16)
def _cached_validate(sig, unit_names, paper_keys, years, sessions, lengths_items, topic_names,
                     strictness, min_conf, difficulty, use_thresholds, threshold_boost,
                     min_part_marks, min_question_marks, max_question_marks):
    lengths_d = {k: tuple(v) for k, v in lengths_items}
    return R.validate(
        list(unit_names), list(paper_keys), tuple(years), list(sessions), lengths_d,
        list(topic_names) if topic_names else None,
        strictness=strictness, min_conf=min_conf, difficulty=difficulty,
        use_thresholds=use_thresholds, threshold_boost=threshold_boost,
        min_part_marks=min_part_marks, min_question_marks=min_question_marks,
        max_question_marks=max_question_marks,
    )


def _run_reanalyze(log=print, progress=None):
    prog = progress or (lambda f, t="": None)
    prog(0.15, "running per-subject chapter & Viterbi analyzer across library")
    with db.conn() as c:
        n, ex = classify_all(c)
    prog(1.0, "done")
    log(f"Re-analyzed {n} unchecked question(s) (learning from {ex} manually checked).")
    return {"reclassified": n, "examples": ex}


# ---------------------------------------------------------------- 1. Units & 2. Papers
left, right = st.columns(2, gap="medium")
with left.container(border=True, height="stretch"):
    st.subheader("1  Units")
    unit_sel = st.pills("Units in the test", [u["name"] for u in UNITS], selection_mode="multi",
                        format_func=lambda n: R.unit_label(by_name[n]), **keep("ts_units"),
                        label_visibility="collapsed")
    with st.container(horizontal=True):
        st.button("All units", type="tertiary", icon=":material/select_all:", key="ts_all",
                  on_click=_set, args=("ts_units", [u["name"] for u in UNITS]))
        st.button("Clear", type="tertiary", icon=":material/deselect:", key="ts_none",
                  on_click=_set, args=("ts_units", []))
    topic_sel = []
    if unit_sel:
        pool = [t["name"] for n in unit_sel for t in by_name[n]["topics"]]
        with st.expander("Only some topics of these units (optional)", icon=":material/filter_list:"):
            topic_sel = st.multiselect("Topics", pool, placeholder="All topics of the picked units",
                                       label_visibility="collapsed",
                                       default=[t for t in st.session_state.get("ts_topics_v", []) if t in pool],
                                       key=f"ts_topics_{'|'.join(unit_sel)}")
            st.session_state["ts_topics_v"] = topic_sel

with right.container(border=True, height="stretch"):
    st.subheader("2  Papers")
    paper_sel = st.pills("Papers the test is modelled on", [p.key for p in PAPERS], selection_mode="multi",
                         format_func=lambda k: R.paper(k).label, **keep("ts_papers"), label_visibility="collapsed",
                         disabled=not unit_sel)
    if not unit_sel:
        st.caption("Pick the units first.")
    else:
        fits = {p.key: [u["no"] for u in UNITS if u["name"] in unit_sel and R.unit_papers(u, [p])] for p in PAPERS}
        st.caption("  \n".join(f"**{p.name}** examines " + (f"unit{'s' if len(fits[p.key]) != 1 else ''} "
                               f"{R.join(str(n) for n in fits[p.key])} of your picks" if fits[p.key]
                               else ":red[none of the picked units]") for p in PAPERS))
    years = st.slider("Years of the past papers", YR_MIN, YR_MAX, PROFILE["years_default"], **keep("ts_years"))
    sessions = st.pills("Sessions", SESS, selection_mode="multi", default=SESS, **keep("ts_sessions"),
                        format_func=lambda s: SESSION_NAMES[s])

chosen_papers = [p for p in PAPERS if p.key in (paper_sel or [])]

# ---------------------------------------------------------------- 3. Length of each paper
lengths = {}
minutes = 60
if chosen_papers:
    with st.container(border=True):
        st.subheader("3  Length")
        cols = st.columns(len(chosen_papers) + 1)
        for col, p in zip(cols, chosen_papers):
            with col:
                st.markdown(f"**{p.label}**")
                mode = st.segmented_control("Count", ["marks", "questions"], required=True,
                                            default="questions" if p.mcq else "marks",
                                            format_func=str.capitalize, key=f"ts_mode_{p.key}",
                                            label_visibility="collapsed", disabled=p.mcq)
                mode = "questions" if p.mcq else mode
                n = st.number_input("Marks" if mode == "marks" else "Questions", 1, 300,
                                    p.marks if mode == "marks" or p.mcq else 6, key=f"ts_n_{p.key}_{mode}",
                                    help=f"A full {p.name} is usually {p.marks} "
                                         f"{'questions' if p.mcq else 'marks'} in {p.minutes} minutes.")
                lengths[p.key] = (mode, int(n))
        with cols[-1]:
            usual = sum(p.minutes for p in chosen_papers)
            full = sum(p.marks for p in chosen_papers)
            asked = sum(n if m == "marks" or R.paper(k).mcq else 0 for k, (m, n) in lengths.items())
            default_min = max(10, round(usual * min(asked, full) / full / 5) * 5) if full and asked else usual
            minutes = st.number_input("Time allowed (minutes)", 5, 600, default_min,
                                      key=f"ts_min_{'-'.join(lengths)}_{asked}",
                                      help="Worked out from the papers' usual time for the marks you asked for.")

# ---------------------------------------------------------------- 4. Difficulty, Thresholds & Chapter Precision
with st.container(border=True):
    st.subheader("4  Difficulty, grade thresholds & chapter precision")
    dcol, scol = st.columns([1.25, 1], gap="medium")
    with dcol:
        difficulty = st.segmented_control(
            "Test difficulty", list(D.DIFFICULTY_LEVELS), default="medium", required=True,
            format_func=D.DIFFICULTY_LABELS.get, **keep("ts_difficulty"),
        )
        st.caption(D.DIFFICULTY_HELP.get(difficulty, ""))
    with scol:
        strictness = st.segmented_control(
            "Chapter precision", list(R.STRICTNESS_MODES), default="strict", required=True,
            format_func=lambda m: R.STRICTNESS_LABELS[m].split(" (")[0], **keep("ts_strictness"),
            help="Strict: guarantees no out-of-chapter or multi-unit questions slip in. "
                 "Balanced: blocks later untaught units but allows minor earlier prerequisites. "
                 "Broad: allows synoptic multi-unit questions while still blocking misclassifications.",
        )
        st.caption(R.STRICTNESS_LABELS[strictness])

    # Grade thresholds status + one-click downloader + library re-analyzer
    tmap = T.load_hardness_map()
    th_busy = bool(jobs.get("thresholds") and jobs.get("thresholds").running)
    re_busy = bool(jobs.get("reanalyze") and jobs.get("reanalyze").running)
    board_word = "Edexcel" if SUBJECT in ("maths", "chem_edexcel", "chem_edexcel_linear", "chem_edexcel_igcse",
                                          "chem_edexcel_igcse_modular") else "Cambridge"

    with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
        btn_label = ("Load official Edexcel 4MA1 boundaries" if SUBJECT == "maths"
                     else f"Download Edexcel IAL grade boundaries ({years[0]}–{years[1]})" if SUBJECT == "chem_edexcel"
                     else f"Download Edexcel 9CH0 grade boundaries ({years[0]}–{years[1]})" if SUBJECT == "chem_edexcel_linear"
                     else "Edexcel 4CH1 grade boundaries (not per paper)" if SUBJECT == "chem_edexcel_igcse"
                     else "Edexcel 4XCH1 grade boundaries (not per paper)" if SUBJECT == "chem_edexcel_igcse_modular"
                     else f"Download {board_word} grade thresholds ({years[0]}–{years[1]})")
        if st.button(btn_label, icon=":material/analytics:", disabled=th_busy, key="ts_dl_gt",
                     help="Downloads official grade threshold PDFs for every exam series in your year range so "
                          "Hard / Very Hard tests automatically target low-threshold papers."):
            _cached_validate.clear()
            jobs.start("thresholds", f"Downloading {board_word} grade thresholds", T.download_thresholds,
                       stoppable=True, years=list(range(years[0], years[1] + 1)),
                       sessions=list(sessions or SESS))
            st.rerun()
        if st.button("Re-analyze library", icon=":material/auto_fix_high:", type="tertiary",
                     disabled=re_busy, key="ts_reanalyze",
                     help="Updates unchecked questions in the database using this subject's advanced chapter & "
                          "paper-sequence algorithm. Manually checked topics are never overwritten."):
            _cached_validate.clear()
            jobs.start("reanalyze", "Re-analyzing library topics", _run_reanalyze)
            st.rerun()
        if tmap:
            n_series = len({(v["year"], v["session"]) for v in tmap.values()})
            st.caption(f":green[:material/check_circle:] **{len(tmap)}** component thresholds cached "
                       f"across **{n_series}** exam series.")
        else:
            st.caption(f":orange[:material/info:] No {board_word} grade thresholds cached yet — click the button "
                       "to factor low-threshold hard papers into test difficulty.")

    def _show_th_done(res):
        _cached_validate.clear()
        dl, ca, ms = len(res.get("downloaded", [])), len(res.get("cached", [])), len(res.get("missing", []))
        st.success(f"Grade thresholds ready: {dl} downloaded, {ca} already cached"
                   + (f", {ms} not published (e.g. June 2020)" if ms else "") + ".",
                   icon=":material/check_circle:")
        if st.button("Dismiss", type="tertiary", key="ts_gt_dismiss"):
            jobs.clear("thresholds")
            st.rerun()

    def _show_re_done(res):
        _cached_validate.clear()
        st.success(f"Re-analyzed {res['reclassified']} unchecked question(s) using the advanced per-subject algorithm.",
                   icon=":material/check_circle:")
        if st.button("Dismiss", type="tertiary", key="ts_re_dismiss"):
            jobs.clear("reanalyze")
            st.rerun()

    job_panel("thresholds", _show_th_done)
    job_panel("reanalyze", _show_re_done)

    has_non_mcq = any(not p.mcq for p in chosen_papers) if chosen_papers else True
    with st.expander("Advanced chapter & difficulty configuration", icon=":material/tune:"):
        ac1, ac2, ac3 = st.columns(3)
        use_thresholds = ac1.toggle(
            f"Use {board_word} grade thresholds", value=True, **keep("ts_use_th"),
            help="When on, Hard/Very Hard tests target papers with historically low grade thresholds, and Easy "
                 "tests target high-threshold papers.",
        )
        threshold_boost = ac2.slider(
            "Threshold weight", 0.0, 2.0, 1.0, 0.1, disabled=not use_thresholds, **keep("ts_th_boost"),
            help="Higher = low/high Cambridge thresholds play an even bigger role in difficulty ranking.",
        )
        min_conf = ac3.slider(
            "Min. chapter confidence", 0.0, 0.60, 0.22, 0.02, **keep("ts_min_conf"),
            help="Rejects uncertain auto-classified questions below this score (manually checked questions and "
                 "Viterbi paper-verified MCQs are always kept).",
        )
        bc1, bc2, bc3 = st.columns(3)
        min_part_marks = bc1.segmented_control(
            "Minimum sub-part mark (structured / theory papers)",
            [0, 3, 4, 5, 6], default=0, required=True, disabled=not has_non_mcq,
            format_func=lambda x: "Auto" if x == 0 else f"≥ {x} marks",
            **keep("ts_min_part"),
            help="On Hard / Very Hard, 'Auto' already favours questions with 3–4+ mark sub-parts. Pick a specific "
                 "floor (e.g. ≥ 4 marks) to strictly prioritise extended multi-mark parts.",
        )
        min_question_marks = bc2.number_input(
            "Min marks per question (0 = any)", 0, 60, 0,
            disabled=not has_non_mcq, **keep("ts_min_qmk"),
            help="Structured questions below this are dropped; questions above the max are cut into consecutive "
                 "standalone top-level parts where safe. MCQs stay 1 mark and are excluded if outside the range.",
        )
        max_question_marks = bc3.number_input(
            "Max marks per question (0 = no max)", 0, 60, 0,
            disabled=not has_non_mcq, **keep("ts_max_qmk"),
            help="Questions above this are cut into standalone top-level parts (shared stem included; parts that "
                 "depend on skipped earlier parts are rejected). Tests that cannot be filled inside the range are blocked.",
        )

    if tmap and chosen_papers:
        cats_now = {p.category for p in chosen_papers}
        th_rows = [
            v for v in tmap.values()
            if v.get("category") in cats_now and years[0] <= int(v["year"]) <= years[1]
            and v["session"] in (sessions or SESS)
        ]
        if th_rows:
            th_rows.sort(key=lambda v: -v["hardness"])
            with st.expander(f"Inspect {board_word} paper thresholds ({len(th_rows)} components, hardest → easiest)",
                             icon=":material/leaderboard:"):
                st.dataframe(
                    [{
                        "Year": v["year"],
                        "Session": SESSION_CODES.get(v["session"], v["session"]),
                        "Comp": v["component"],
                        "Threshold": v["short_label"],
                        "Hardness": f"{round(v['hardness'] * 100)}%",
                        "Rating": v["tier"],
                    } for v in th_rows],
                    hide_index=True, height=min(38 + 35 * len(th_rows), 280),
                )

# ---------------------------------------------------------------- Validation + Scope Audit
if not unit_sel or not chosen_papers:
    st.info("Pick the units, then at least one paper. The test is checked as soon as both are picked.",
            icon=":material/info:")
    st.stop()

plan = _cached_validate(
    _file_sig(),
    tuple(unit_sel or ()),
    tuple(p.key for p in chosen_papers),
    tuple(years),
    tuple(sessions or ()),
    tuple((k, tuple(v)) for k, v in sorted(lengths.items())),
    tuple(topic_sel) if topic_sel else (),
    strictness,
    float(min_conf),
    difficulty,
    bool(use_thresholds),
    float(threshold_boost),
    int(min_part_marks),
    int(min_question_marks),
    int(max_question_marks),
)

errors = [i for i in plan.issues if i.level == "error"]
warns = [i for i in plan.issues if i.level == "warning"]
infos = [i for i in plan.issues if i.level == "info"]
for i in errors:
    st.error(f"**{i.title}**  \n{i.detail}", icon=":material/block:")
for i in warns:
    st.warning(f"**{i.title}**  \n{i.detail}", icon=":material/warning:")
if infos:
    with st.expander(f"Chapter verification & syllabus notes ({len(infos)})",
                     icon=":material/verified:", expanded=not errors):
        for i in infos:
            st.markdown(f"- **{i.title}** {i.detail}")

total_blocked = sum(len(v) for v in plan.rejected.values())
if total_blocked:
    with st.expander(f"Blocked out-of-chapter / cross-unit questions ({total_blocked} kept out of your test)",
                     icon=":material/shield:"):
        blk_rows = []
        for p in chosen_papers:
            for q, sc in plan.rejected.get(p.key, [])[:80]:
                blk_rows.append({
                    "Paper": p.name,
                    "Past paper": f"{SESSION_CODES.get(q['session'], q['session'])} {q['year']} "
                                  f"{q.get('component') or ''} Q{q['qnum']}",
                    "DB topic": q.get("topic") or "",
                    "Verified chapter": f"{sc.verified_unit} — {sc.verified_topic}",
                    "Why blocked": "; ".join(sc.reasons),
                })
        st.dataframe(blk_rows, hide_index=True, height=min(38 + 35 * len(blk_rows), 260))

if errors:
    st.caption(":red[Fix the problems above to make the test.]")
    st.stop()

# ---------------------------------------------------------------- 5. Look & options
from core.exam_pdf import delete_test, duration, run_test, tests, used_uids

with st.container(border=True):
    st.subheader("5  Look and options")
    c1, c2, c3 = st.columns([2, 1, 1])
    diff_tag = "" if difficulty == "any" else f" ({D.DIFFICULTY_LABELS[difficulty].split(' (')[0]})"
    default_title = f"{INFO['code']} {INFO['name']} — {R.paper_names(chosen_papers)}{diff_tag} test"
    title = c1.text_input("Test title", default_title, key=f"ts_title_{'-'.join(lengths)}_{difficulty}")
    author = c2.text_input("Name on the paper", "", **keep("ts_author"))
    wm = c3.text_input("Watermark", "", **keep("ts_wm"))
    c1, c2, c3 = st.columns([1.4, 1, 1])
    order = c1.segmented_control(
        "Question order", ["random", "easy_to_hard", "hardest", "newest"], default="random", required=True,
        format_func={
            "random": "Random",
            "easy_to_hard": "Easy → Hard",
            "hardest": "Hardest first",
            "newest": "Newest papers",
        }.get,
        **keep("ts_order"),
    )
    mix = c2.toggle("Mix the units (like a real paper)", value=False, **keep("ts_mix"),
                    disabled=order in ("easy_to_hard", "hardest"),
                    help="Off: questions follow syllabus order, unit by unit.")
    avoid = c3.toggle("Avoid questions used in earlier tests", value=True, **keep("ts_avoid"),
                      help="Earlier questions are only reused when nothing else is left.")
    c1, c2, c3 = st.columns(3)
    show_source = c1.toggle("Print the past paper on each question", value=False, **keep("ts_source"),
                            help="Off for a real test (students could look the answer up). The mark scheme always "
                                 "shows it.")
    answer_sheet = c2.toggle("Answer sheet for multiple choice", value=True, **keep("ts_sheet"),
                             disabled=not any(p.mcq for p in chosen_papers))
    op = c3.slider("Watermark strength", 0.0, 0.30, 0.08, 0.01, **keep("ts_op"))
    instructions = st.text_area("Extra instructions on the front page (optional, one per line)",
                                **keep("ts_instr"), height=68,
                                placeholder="e.g. You may use a calculator.")

seed = st.session_state.setdefault("ts_seed", int(dt.datetime.now().timestamp()) % 100000)
picked = R.pick(
    plan, lengths, seed=seed, order=order,
    avoid=used_uids() if avoid else (), mix=mix,
    difficulty=difficulty, min_part_marks=int(min_part_marks),
    min_question_marks=int(min_question_marks), max_question_marks=int(max_question_marks),
)
sm = R.summary(picked)

# ---------------------------------------------------------------- 6. Test preview
with st.container(border=True):
    with st.container(horizontal=True, vertical_alignment="center"):
        st.markdown("### 6  The test", width="content")
        st.space("stretch")
        st.caption(
            f"**{sm['questions']}** questions · **{sm['marks']}** marks · {duration(minutes)} · "
            f"Avg difficulty **{sm['avg_difficulty_band']} ({round(sm['avg_difficulty'] * 100)}%)** · "
            f"Purity **{round(sm['avg_purity'] * 100)}%**"
            + (f" · **{sm['heavy_3plus']}** parts ≥3m ({sm['heavy_4plus']} ≥4m)" if sm["heavy_3plus"] else ""),
            width="content",
        )
        if order in ("random", "easy_to_hard"):
            st.button("Shuffle", icon=":material/shuffle:", key="ts_shuffle",
                      on_click=_set, args=("ts_seed", seed + 1),
                      help="Pick a fresh set of questions matching your units and difficulty.")
    for p in chosen_papers:
        qs = picked.get(p.key, [])
        mode, n = lengths[p.key]
        got = len(qs) if mode == "questions" else sum(q["marks"] for q in qs)
        cov = plan.threshold_stats.get(p.key) or {}
        cov_txt = (f" · thresholds {cov['matched_papers']}/{cov['total_papers']} papers"
                   if cov.get("total_papers") and use_thresholds else "")
        st.markdown(f"**{p.label}** — {len(qs)} questions, {sum(q['marks'] for q in qs)} marks{cov_txt}"
                    + (f" :orange[(asked for {n} {mode})]" if got < n else ""))
        rows = []
        for i, q in enumerate(qs, 1):
            row = {
                "Q": i,
                "Unit": q["unit"],
                "Topic": q["topic"],
                "Past paper": f"{SESSION_CODES.get(q['session'], q['session'])} {q['year']} · "
                              f"{q.get('component') or ''} · Q{q['qnum']}"
                              + (f" ({q['part_label']})" if q.get("part_label") else ""),
                "Marks": q["marks"],
            }
            if not p.mcq:
                row["Max part"] = q.get("max_part_mark", q["marks"])
            row["Difficulty"] = f"{q.get('difficulty_band', 'Medium')} ({round(q.get('difficulty', 0.5) * 100)}%)"
            row["Threshold"] = q.get("threshold_label", "—")
            row["Purity"] = f"{round(q.get('purity', 1.0) * 100)}%"
            row["Signals"] = ", ".join(q.get("difficulty_tags") or ())
            rows.append(row)
        col_cfg = {
            "Q": st.column_config.NumberColumn(width="small"),
            "Marks": st.column_config.NumberColumn(width="small"),
            "Max part": st.column_config.NumberColumn(width="small"),
            "Purity": st.column_config.TextColumn(width="small"),
        }
        st.dataframe(rows, hide_index=True, height=min(38 + 35 * len(rows), 340), column_config=col_cfg)
        per_unit = {}
        for q in qs:
            per_unit[q["unit"]] = per_unit.get(q["unit"], 0) + q["marks"]
        st.caption(" · ".join(f"{u}: {m} marks" for u, m in per_unit.items()))

settings = dict(
    units=list(unit_sel), topics=list(topic_sel), papers=[p.key for p in chosen_papers],
    years=list(years), sessions=list(sessions), lengths={k: list(v) for k, v in lengths.items()},
    minutes=int(minutes), title=title, author=author, wm=wm, op=op, order=order, mix=mix,
    avoid_used=avoid, show_source=show_source, answer_sheet=answer_sheet, instructions=instructions,
    seed=seed, require_ms=True,
    strictness=strictness, min_conf=float(min_conf), difficulty=difficulty,
    use_thresholds=bool(use_thresholds), threshold_boost=float(threshold_boost),
    min_part_marks=int(min_part_marks), min_question_marks=int(min_question_marks),
    max_question_marks=int(max_question_marks),
)
busy = bool(jobs.get("test") and jobs.get("test").running)
if st.button("Make the test and mark scheme", type="primary", icon=":material/quiz:", disabled=busy or not sm["questions"]):
    jobs.start("test", "Making the test", run_test, settings=settings)
    st.rerun()


def show_test(result):
    qp, ms, stats = result
    st.success(f"Made a test of {stats['questions']} questions, {stats['marks']} marks. Saved to `{qp.parent}`.",
               icon=":material/check_circle:")
    if stats["ms_missing"]:
        st.warning(f"{stats['ms_missing']} question(s) have no automatically matched mark scheme; a note with the "
                   "paper and question is printed instead.")
    with st.container(horizontal=True):
        st.download_button("Test PDF", qp.read_bytes, qp.name, "application/pdf", icon=":material/download:",
                           type="primary", on_click="ignore", key="ts_dl_qp")
        st.download_button("Mark scheme PDF", ms.read_bytes, ms.name, "application/pdf",
                           icon=":material/download:", on_click="ignore", key="ts_dl_ms")


job_panel("test", show_test)

# ---------------------------------------------------------------- tests made so far
made = tests()
if made:
    st.subheader(f"Your tests ({len(made)})")
    for i, d in enumerate(made[:30]):
        s = d.get("settings") or {}
        with st.container(border=True, horizontal=True, vertical_alignment="center"):
            when = dt.datetime.fromtimestamp(d["made"])
            names = [by_name[u]["no"] for u in s.get("units", []) if u in by_name]
            d_lbl = D.DIFFICULTY_LABELS.get(s.get("difficulty", "any"), "").split(" (")[0]
            st_lbl = R.STRICTNESS_LABELS.get(s.get("strictness", "strict"), "").split(" (")[0]
            extra = (f" · {d_lbl}" if s.get("difficulty") else "") + (f" · {st_lbl}" if s.get("strictness") else "")
            st.markdown(f"**{s.get('title', d['qp'])}**  \n"
                        f":gray[{when:%d %b %Y, %H:%M} · {d['questions']} questions · {d['marks']} marks{extra} · "
                        f"units {R.join(str(n) for n in names)} · {s.get('years', ['?', '?'])[0]}–"
                        f"{s.get('years', ['?', '?'])[1]}]", width="stretch")
            st.download_button("Test", d["qp_path"].read_bytes, d["qp"], "application/pdf",
                               icon=":material/download:", on_click="ignore", key=f"ts_h_qp_{i}")
            if d["ms_path"]:
                st.download_button("Mark scheme", d["ms_path"].read_bytes, d["ms"], "application/pdf",
                                   icon=":material/download:", on_click="ignore", key=f"ts_h_ms_{i}")
            if st.button("Delete", icon=":material/delete:", type="tertiary", key=f"ts_h_del_{i}"):
                delete_test(d)
                st.rerun()
