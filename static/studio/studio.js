/* ==========================================================================
   Past Paper Classifier Studio — Client Application
   Paper Sync theme (warm cream light + espresso dark)
   ========================================================================== */

const S = {
  hub: null,
  subject: null,       // current subject key or null (Hub)
  page: "hub",         // hub | papers | topics | build | review | test | history
  overview: null,      // /api/s/<key>/overview
  jobs: {},            // jobName -> job object
  pollTimer: null,
  theme: localStorage.getItem("ppc_theme") || "system",

  // Per-page local UI state (kept in memory across page switches)
  papers: {
    data: null,
    preset: "Main library 2010–2020",
    years: null,
    sessions: null,
    categories: null,
    mpapers: ["1h", "2h"],
    estimate: null,
    libType: null,
    libPaper: null,
  },
  topics: {
    data: null,
    tab: "include",    // include | grouping | rename | advanced
    advTab: "removed", // removed | keywords | test
    lookGroup: null,
    customStart: null,
    customName: "Custom",
    customRows: null,
    yearInputs: {},
    renameOld: "",
    renameNew: "",
    mergeSel: [],
    mergeName: "",
    removedRows: null,
    kwRows: null,
    testText: "",
    testRes: null,
  },
  build: {
    data: null,
    settings: null,
    check: null,
    previewPage: "question", // cover | contents | question
    coverVersion: 0,
    checkTimer: null,
  },
  review: {
    tab: "booklet",    // booklet | questions
    bookletName: null,
    which: "Questions",
    bookletPage: 1,
    bookletData: null,
    layout: "triage",  // triage | grid
    qFilter: { category: null, topic: "(all)", paper: "(all)", show: "All", search: "", page: 1, per: 24 },
    qData: null,
    selectedUid: null,
    showMs: true,
    thTheory: 0.80,
    thMcq: 0.85,
  },
  test: {
    data: null,
    units: [],
    topics: [],
    papers: [],
    years: null,
    sessions: null,
    lengths: {},
    minutes: 60,
    minutesTouched: false,
    difficulty: "any",
    strictness: "strict",
    use_thresholds: true,
    min_part_marks: 0,
    title: "",
    titleTouched: false,
    author: "",
    wm: "",
    op: 0.08,
    order: "random",
    mix: false,
    avoid_used: true,
    show_source: false,
    answer_sheet: true,
    instructions: "",
    seed: Math.floor(Date.now() / 1000) % 100000,
    plan: null,
    planLoading: false,
  },
  history: {
    data: null,
    tab: "booklets",   // booklets | tests | downloads | processes | storage
    confirmDelete: null,
    confirmDeleteTest: null,
    dlFilter: "all",   // all | prepared | pending | warning
    dlSearch: "",
  },
};

// ------------------------------------------------------------------ Helpers
const $ = (id) => document.getElementById(id);

function esc(str) {
  return String(str ?? "").replace(/[&<>"']/g, (m) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[m]));
}

function jsArg(val) {
  return esc(JSON.stringify(val));
}

function fmtSize(bytes) {
  if (!bytes) return "0 KB";
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function fmtTime(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  return d.toLocaleDateString(undefined, { day: "2-digit", month: "short", year: "numeric" }) +
    ", " + d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });
}

function fmtElapsed(sec) {
  const m = Math.floor(sec / 60);
  const s = String(sec % 60).padStart(2, "0");
  return `${m}:${s}`;
}

function toast(msg, isErr = false) {
  const root = $("toast-root");
  const el = document.createElement("div");
  el.className = "toast" + (isErr ? " err" : "");
  el.textContent = msg;
  root.appendChild(el);
  setTimeout(() => el.remove(), isErr ? 5000 : 3200);
}

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const ctype = res.headers.get("Content-Type") || "";
  const data = ctype.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok) {
    throw new Error((data && data.error) || `Request failed (${res.status})`);
  }
  return data;
}

function sapi(subpath, opts = {}) {
  return api(`/api/s/${S.subject}/${subpath}`, opts);
}

function postJson(subpath, body) {
  return sapi(subpath, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function icon(name, size = 15) {
  const p = {
    grid: '<rect width="7" height="7" x="3" y="3" rx="1"/><rect width="7" height="7" x="14" y="3" rx="1"/><rect width="7" height="7" x="14" y="14" rx="1"/><rect width="7" height="7" x="3" y="14" rx="1"/>',
    download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/>',
    tree: '<path d="M9 5H4v5h5V5Z"/><path d="M20 5h-5v5h5V5Z"/><path d="M20 14h-5v5h5v-5Z"/><path d="M9 7.5h6"/><path d="M12 7.5v9h3"/>',
    book: '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>',
    eye: '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/>',
    quiz: '<path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
    history: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
    external: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    file: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M16 13H8M16 17H8M10 9H8"/>',
    check: '<path d="M20 6 9 17l-5-5"/>',
    refresh: '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M3 21v-5h5"/>',
    trash: '<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>',
    shuffle: '<polyline points="16 3 21 3 21 8"/><line x1="4" x2="21" y1="20" y2="3"/><polyline points="21 16 21 21 16 21"/><line x1="15" x2="21" y1="15" y2="21"/><line x1="4" x2="9" y1="4" y2="9"/>',
    stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    chevL: '<path d="m15 18-6-6 6-6"/>',
    chevR: '<path d="m9 18 6-6-6-6"/>',
    copy: '<rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
    play: '<polygon points="6 3 20 12 6 21 6 3"/>',
  };
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0">${p[name] || ""}</svg>`;
}

function qrSvg(size = 44) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 25 25" fill="#111827" style="flex-shrink:0;border:1px solid #e2e8f0;padding:2px;background:#fff">
    <rect x="1" y="1" width="7" height="7" fill="none" stroke="#111827" stroke-width="2"/><rect x="3" y="3" width="3" height="3"/>
    <rect x="17" y="1" width="7" height="7" fill="none" stroke="#111827" stroke-width="2"/><rect x="19" y="3" width="3" height="3"/>
    <rect x="1" y="17" width="7" height="7" fill="none" stroke="#111827" stroke-width="2"/><rect x="3" y="19" width="3" height="3"/>
    <rect x="10" y="2" width="2" height="2"/><rect x="13" y="4" width="2" height="2"/><rect x="10" y="7" width="4" height="2"/>
    <rect x="2" y="10" width="3" height="2"/><rect x="7" y="10" width="2" height="4"/><rect x="11" y="11" width="3" height="3"/>
    <rect x="16" y="10" width="2" height="3"/><rect x="20" y="11" width="3" height="2"/><rect x="10" y="16" width="2" height="3"/>
    <rect x="14" y="16" width="3" height="2"/><rect x="19" y="16" width="4" height="2"/><rect x="12" y="20" width="3" height="3"/>
    <rect x="17" y="20" width="2" height="3"/><rect x="21" y="20" width="2" height="2"/>
  </svg>`;
}

// ------------------------------------------------------------------ Theme
function setTheme(mode) {
  S.theme = mode;
  localStorage.setItem("ppc_theme", mode);
  document.documentElement.setAttribute("data-theme", mode);
  document.querySelectorAll("[data-theme-btn]").forEach((b) => {
    b.classList.toggle("active", b.getAttribute("data-theme-btn") === mode);
  });
}

// ------------------------------------------------------------------ Routing & Lifecycle
function resetSubjectLocalState() {
  S.papers = { data: null, preset: "Main library 2010–2020", years: null, sessions: null, categories: null, mpapers: ["1h", "2h"], estimate: null, libType: null, libPaper: null };
  S.topics = { data: null, tab: "include", advTab: "removed", lookGroup: null, customStart: null, customName: "Custom", customRows: null, yearInputs: {}, renameOld: "", renameNew: "", mergeSel: [], mergeName: "", removedRows: null, kwRows: null, testText: "", testRes: null };
  S.build = { data: null, settings: null, check: null, previewPage: "question", coverVersion: 0, checkTimer: null };
  S.review = { tab: "booklet", bookletName: null, which: "Questions", bookletPage: 1, bookletData: null, layout: "triage", qFilter: { category: null, topic: "(all)", paper: "(all)", show: "All", search: "", page: 1, per: 24 }, qData: null, selectedUid: null, showMs: true, thTheory: 0.80, thMcq: 0.85 };
  S.test = { data: null, units: [], topics: [], topicFilter: "", papers: [], years: null, sessions: null, lengths: {}, minutes: 60, minutesTouched: false, difficulty: "any", strictness: "strict", use_thresholds: true, min_part_marks: 0, min_question_marks: 0, max_question_marks: 0, title: "", titleTouched: false, author: "", wm: "", op: 0.08, order: "random", mix: false, avoid_used: true, show_source: false, answer_sheet: true, instructions: "", seed: Math.floor(Date.now() / 1000) % 100000, plan: null, planLoading: false };
  S.history = { data: null, tab: "booklets", confirmDelete: null, confirmDeleteTest: null, dlFilter: "all", dlSearch: "" };
  S.jobs = {};
}

function goHub() {
  location.hash = "#/";
}

function goSubject(key, page = "papers", extra = null) {
  if (extra && page === "review") {
    S._pendingReview = extra;
  }
  location.hash = `#/${key}/${page}`;
}

async function handleRoute() {
  const raw = (location.hash || "#/").replace(/^#\/?/, "");
  const parts = raw.split("/").filter(Boolean);
  if (!S.hub) await refreshHub();

  if (parts.length === 0) {
    S.subject = null;
    S.page = "hub";
    S.overview = null;
    document.title = "Past Paper Classifier";
    await refreshHub();
    renderShell();
    renderHub();
    return;
  }

  if (parts[0] === "tools") {
    S.subject = null;
    S.overview = null;
    S.page = "extract";
    document.title = "PDF extractor";
    renderShell();
    await loadExtract();
    if (parts[2] && S.extract.view !== decodeURIComponent(parts[2])) await viewExtract(decodeURIComponent(parts[2]));
    return;
  }

  const key = parts[0];
  const validPages = ["papers", "topics", "build", "review", "test", "history"];
  const page = validPages.includes(parts[1]) ? parts[1] : "papers";

  const switchingSubject = S.subject !== key;
  if (switchingSubject) {
    S.subject = key;
    resetSubjectLocalState();
    S.overview = null;
  }
  S.page = page;

  if (S._pendingReview && page === "review") {
    const ex = S._pendingReview;
    S._pendingReview = null;
    if (ex.tab) S.review.tab = ex.tab;
    if (ex.topic) S.review.qFilter.topic = ex.topic;
    if (ex.paper) S.review.qFilter.paper = ex.paper;
    if (ex.bookletName !== undefined) S.review.bookletName = ex.bookletName;
  }

  renderShell();
  if (!S.overview) {
    $("view").innerHTML = `<div class="view-inner"><div class="card row" style="padding:28px"><div class="spinner"></div><div><strong>Opening ${esc(key)}</strong><div class="muted" style="font-size:12.5px">Starting isolated subject library…</div></div></div></div>`;
    try {
      await refreshOverview();
    } catch (e) {
      $("view").innerHTML = `<div class="view-inner"><div class="alert alert-danger"><div><strong>Could not open subject</strong><div style="margin-top:4px">${esc(e.message)}</div></div><button class="btn" onclick="goHub()">Back to all subjects</button></div></div>`;
      return;
    }
  } else {
    refreshOverview().catch(() => {});
  }

  const inf = S.overview.info;
  document.title = `${inf.code} ${inf.name}`;
  renderShell();
  await loadAndRenderPage();
}

async function refreshHub() {
  S.hub = await api("/api/hub");
}

async function refreshOverview() {
  if (!S.subject) return;
  S.overview = await sapi("overview");
  S.jobs = {};
  for (const j of S.overview.jobs || []) S.jobs[j.name] = j;
  ensureJobPolling();
  renderShell();
}

function ensureJobPolling() {
  const anyRunning = Object.values(S.jobs).some((j) => j.running);
  if (anyRunning && !S.pollTimer) {
    S.pollTimer = setInterval(pollJobs, 1100);
  } else if (!anyRunning && S.pollTimer) {
    clearInterval(S.pollTimer);
    S.pollTimer = null;
  }
  renderJobBanner();
}

async function pollJobs() {
  if (!S.subject) {
    clearInterval(S.pollTimer);
    S.pollTimer = null;
    return;
  }
  try {
    const prevRunning = new Set(Object.values(S.jobs).filter((j) => j.running).map((j) => j.name));
    const res = await sapi("jobs");
    S.jobs = {};
    for (const j of res.jobs || []) S.jobs[j.name] = j;
    const finishedNow = [...prevRunning].filter((n) => S.jobs[n] && !S.jobs[n].running);
    renderJobBanner();
    updateInlineJobPanels();
    if (finishedNow.length > 0) {
      await refreshHub();
      await refreshOverview();
      await loadAndRenderPage();
    }
    ensureJobPolling();
  } catch {
    // ignore transient poll errors
  }
}

async function cancelJob(name) {
  await postJson("jobs/cancel", { name });
  toast("Stopping after the current file…");
  await pollJobs();
}

async function clearJob(name) {
  await postJson("jobs/clear", { name });
  delete S.jobs[name];
  renderJobBanner();
  updateInlineJobPanels();
  if (S.page === "papers") renderPapers();
  else if (S.page === "build") renderBuild();
  else if (S.page === "test") renderTest();
}

// ------------------------------------------------------------------ Shell (Left Rail + Topbar)
function renderShell() {
  const subjects = (S.hub && S.hub.subjects) || [];
  $("rail-sub-count").textContent = `${subjects.length} subjects`;

  const activeSubs = subjects.filter((x) => x.questions > 0 || x.papers > 0);
  const otherSubs = subjects.filter((x) => x.questions === 0 && x.papers === 0);

  $("rail-active-subjects").innerHTML = activeSubs.map((s) => {
    const isCur = S.subject === s.key;
    return `
      <button class="rail-item ${isCur ? "active" : ""}" onclick="goSubject('${s.key}', '${S.subject ? S.page : "build"}')">
        <span class="rail-code">${esc(s.code)}</span>
        <span class="rail-item-body">
          <span class="rail-item-title">${esc(s.name)}</span>
          <span class="rail-item-sub tabular">${s.questions.toLocaleString()} questions</span>
        </span>
        ${s.unclassified > 0 ? `<span class="rail-badge warn" title="${s.unclassified} questions need a topic">${s.unclassified}</span>` : ""}
      </button>`;
  }).join("") || `<div class="muted" style="font-size:12px;padding:4px 8px">No libraries populated yet</div>`;

  $("rail-other-subjects").innerHTML = otherSubs.map((s) => {
    const isCur = S.subject === s.key;
    return `
      <button class="rail-item ${isCur ? "active" : ""}" onclick="goSubject('${s.key}', 'papers')">
        <span class="rail-code">${esc(s.code)}</span>
        <span class="rail-item-body">
          <span class="rail-item-title">${esc(s.name)}</span>
          <span class="rail-item-sub">No papers yet</span>
        </span>
      </button>`;
  }).join("");

  // Tools (not tied to a subject)
  const tools = $("rail-tools");
  if (tools) {
    tools.innerHTML = `
      <button class="rail-item ${S.page === "extract" ? "active-solid" : ""}" onclick="goExtract()">
        ${icon("file", 15)}
        <span class="rail-item-body"><span class="rail-item-title">PDF extractor</span>
          <span class="rail-item-sub">PDF to Markdown + pictures</span></span>
      </button>`;
  }

  // Workflow section when inside a subject
  const wfSec = $("rail-workflow-section");
  if (S.subject && S.overview) {
    wfSec.style.display = "flex";
    const c = S.overview.counts;
    $("rail-workflow-heading").textContent = `${S.overview.info.code} workflow`;
    const steps = [
      ["papers", "1  Get papers", "download", c.pending > 0 ? c.pending : null],
      ["topics", "2  Topics", "tree", null],
      ["build", "3  Build booklet", "book", null],
      ["review", "4  Review & fix", "eye", c.unclassified > 0 ? c.unclassified : null],
      ["test", "Create a test", "quiz", null],
      ["history", "History & storage", "history", null],
    ];
    $("rail-workflow-nav").innerHTML = steps.map(([id, lbl, ic, badge]) => `
      <button class="rail-item ${S.page === id ? "active-solid" : ""}" onclick="goSubject('${S.subject}', '${id}')">
        ${icon(ic, 15)}
        <span class="rail-item-body"><span class="rail-item-title">${lbl}</span></span>
        ${badge ? `<span class="rail-badge ${S.page === id ? "" : "warn"}">${badge}</span>` : ""}
      </button>`).join("");
  } else {
    wfSec.style.display = "none";
  }

  // Topbar
  const tb = $("topbar");
  if (!S.subject || !S.overview) {
    const t = (S.hub && S.hub.totals) || { questions: 0, papers: 0, active: 0 };
    // the home screen carries its own heading, so the top bar stays out of the way
    tb.style.display = "none";
    tb.innerHTML = "";
  } else {
    tb.style.display = "";
    const inf = S.overview.info;
    const c = S.overview.counts;
    const papaLbl = inf.papacambridge.includes("papafy")
      ? "Past papers on papafy"
      : inf.papacambridge.includes("physicsandmathstutor")
      ? "Past papers on PMT"
      : "Past papers on PapaCambridge";
    tb.innerHTML = `
      <div class="topbar-left">
        <button class="btn btn-ghost btn-sm" onclick="goHub()">All subjects</button>
        <h1 class="topbar-title">${esc(inf.code)} ${esc(inf.name)}</h1>
        <span class="tag">${esc(inf.board)} ${esc(inf.level)}</span>
        <span class="muted tabular" style="font-size:12.5px">
          <strong>${c.files}</strong> files, <strong>${c.papers}</strong> prepared, <strong>${c.questions.toLocaleString()}</strong> questions
        </span>
      </div>
      <div class="topbar-right">
        <a class="btn btn-sm" href="${esc(inf.papacambridge)}" target="_blank" rel="noopener">${icon("external", 13)} ${papaLbl}</a>
        ${S.overview.has_syllabus_pdf ? `<a class="btn btn-sm" href="/syllabus/${S.subject}" target="_blank">${icon("file", 13)} Syllabus ${esc(inf.syllabus_years)}</a>` : ""}
      </div>`;
  }

  renderJobBanner();
}

function renderJobBanner() {
  const running = Object.values(S.jobs).filter((j) => j.running);
  const b = $("job-banner");
  const railJobs = $("rail-running-jobs");
  if (!running.length) {
    b.classList.add("hidden");
    railJobs.innerHTML = "";
    return;
  }
  b.classList.remove("hidden");
  b.innerHTML = `
    <div class="row">${running.map((j) => `<span>${esc(j.label)}: ${Math.round(j.progress * 100)}% (${fmtElapsed(j.elapsed)}) ${j.text ? "— " + esc(j.text) : ""}</span>`).join(" &nbsp;|&nbsp; ")}</div>
    <span class="muted" style="font-size:12px">Runs in background while you switch steps</span>`;

  railJobs.innerHTML = running.map((j) => `
    <div class="rail-job-pill" onclick="goSubject('${S.subject}', '${j.name === "papers" ? "papers" : j.name === "build" ? "build" : "test"}')">
      <div class="row-between"><span>${esc(j.label)}</span><span class="mono">${Math.round(j.progress * 100)}%</span></div>
      <div class="rail-job-bar"><div style="width:${Math.round(j.progress * 100)}%"></div></div>
    </div>`).join("");
}

function renderJobPanelHtml(name) {
  const j = S.jobs[name];
  if (!j) return "";
  if (j.running) {
    return `
      <div class="card stack-sm" data-job-panel="${name}">
        <div class="row-between">
          <strong>${esc(j.label)} — ${Math.round(j.progress * 100)}%</strong>
          <span class="mono muted" style="font-size:12px">${fmtElapsed(j.elapsed)}</span>
        </div>
        <div class="progress-track"><div class="progress-fill" style="width:${Math.round(j.progress * 100)}%"></div></div>
        <div class="muted" style="font-size:12.5px">${esc(j.text || "Working…")}</div>
        ${j.lines.length ? `<pre class="code-box" style="max-height:170px;overflow:auto">${esc(j.lines.slice(-10).join("\n"))}</pre>` : ""}
        <div class="row-between">
          <span class="muted" style="font-size:12px">You can switch to another step; this keeps running in the background.</span>
          ${j.stoppable && !j.cancelled ? `<button class="btn btn-sm btn-danger" onclick="cancelJob('${name}')">${icon("stop", 13)} Stop</button>` : ""}
        </div>
      </div>`;
  }
  if (j.error) {
    return `
      <div class="alert alert-danger" data-job-panel="${name}">
        <div class="stack-sm" style="flex:1">
          <strong>${esc(j.label)} stopped: ${esc(j.error)}</strong>
          ${j.lines.length ? `<details class="fold"><summary>Details</summary><div class="fold-body"><pre class="code-box">${esc(j.lines.join("\n"))}</pre></div></details>` : ""}
        </div>
        <button class="btn btn-sm" onclick="clearJob('${name}')">Dismiss</button>
      </div>`;
  }
  const r = j.result;
  if (!r) return "";
  if (r.kind === "papers") {
    const rep = r.prepared;
    return `
      <div class="card stack-sm" data-job-panel="${name}">
        ${(r.ok || r.skipped || r.missing.length) ? `
          <div class="alert alert-ok">
            <span>${r.stopped ? "Download stopped" : "Downloaded"}: <strong>${r.ok}</strong> new files, <strong>${r.skipped}</strong> already in folder, <strong>${r.missing.length}</strong> not found.</span>
          </div>` : ""}
        ${r.missing.length ? `<details class="fold"><summary>Not found (${r.missing.length} — normal for variants never set)</summary><div class="fold-body muted" style="font-size:12.5px">${esc(r.missing.join(", "))}</div></details>` : ""}
        ${rep ? `
          <div class="alert ${rep.stopped ? "alert-warn" : "alert-ok"}">
            <span>Prepared <strong>${rep.papers}</strong> paper${rep.papers === 1 ? "" : "s"}: <strong>${rep.questions}</strong> questions cut out, matched to mark schemes and sorted into topics.${rep.stopped ? " Stopped early — press Prepare them to finish." : ""}</span>
          </div>
          ${rep.warnings.length ? `<div class="muted" style="font-size:12.5px">${rep.warnings.length} paper(s) have warnings (see Papers with warnings below).</div>` : ""}
        ` : ""}
        <div class="row">
          ${rep && rep.questions ? `<button class="btn btn-primary btn-sm" onclick="goSubject('${S.subject}','topics')">Next: choose topics</button>` : ""}
          <button class="btn btn-sm" onclick="clearJob('${name}')">Dismiss</button>
        </div>
      </div>`;
  }
  if (r.kind === "build") {
    return `
      <div class="card stack-sm" data-job-panel="${name}">
        <div class="alert alert-ok">
          <span>Built <strong>${r.questions}</strong> questions in <strong>${r.topics}</strong> topics. Saved to <span class="mono">${esc(r.output_dir)}</span>.</span>
        </div>
        ${r.ms_missing ? `<div class="alert alert-warn"><span>${r.ms_missing} questions had no automatically matched mark scheme; a paper reference note was printed instead.</span></div>` : ""}
        <div class="row">
          <button class="btn btn-primary btn-sm" onclick="goSubject('${S.subject}','review',{tab:'booklet',bookletName:null})">${icon("eye", 14)} Open in Review</button>
          <a class="btn btn-sm" href="/api/s/${S.subject}/history/download?file=${encodeURIComponent(r.qp)}">${icon("download", 13)} Questions PDF</a>
          <a class="btn btn-sm" href="/api/s/${S.subject}/history/download?file=${encodeURIComponent(r.ms)}">${icon("download", 13)} Mark scheme PDF</a>
          ${r.qr_zip ? `<a class="btn btn-sm" href="/api/s/${S.subject}/history/download?file=${encodeURIComponent(r.qr_zip)}">${icon("download", 13)} Mark-scheme images (zip)</a>` : ""}
          <button class="btn btn-ghost btn-sm" onclick="clearJob('${name}')">Dismiss</button>
        </div>
        ${r.qr ? `<div class="muted" style="font-size:12.5px">QR codes added to ${r.qr} questions.${r.qr_folder ? ` Images folder: ${esc(r.qr_folder)}` : ""}</div>` : ""}
      </div>`;
  }
  if (r.kind === "test") {
    return `
      <div class="card stack-sm" data-job-panel="${name}">
        <div class="alert alert-ok">
          <span>Created a test of <strong>${r.questions}</strong> questions, <strong>${r.marks}</strong> marks. Saved to <span class="mono">${esc(r.output_dir)}</span>.</span>
        </div>
        <div class="row">
          <a class="btn btn-primary btn-sm" href="/api/s/${S.subject}/test/download?file=${encodeURIComponent(r.qp)}">${icon("download", 13)} Test PDF</a>
          <a class="btn btn-sm" href="/api/s/${S.subject}/test/download?file=${encodeURIComponent(r.ms)}">${icon("download", 13)} Mark scheme PDF</a>
          <button class="btn btn-ghost btn-sm" onclick="clearJob('${name}')">Dismiss</button>
        </div>
      </div>`;
  }
  if (r.kind === "thresholds") {
    return `
      <div class="alert alert-ok" data-job-panel="${name}">
        <span>Grade thresholds updated (${r.parsed || r.downloaded || 0} components synced).</span>
        <button class="btn btn-sm" onclick="clearJob('${name}')">Dismiss</button>
      </div>`;
  }
  return "";
}

function updateInlineJobPanels() {
  document.querySelectorAll("[data-job-slot]").forEach((slot) => {
    slot.innerHTML = renderJobPanelHtml(slot.getAttribute("data-job-slot"));
  });
}

// ------------------------------------------------------------------ VIEW 0: SUBJECT HUB
function renderHub() {
  // Home screen: one rounded panel per board + level, a row per subject (Paper Sync style).
  const subjects = (S.hub && S.hub.subjects) || [];
  const t = (S.hub && S.hub.totals) || { questions: 0, papers: 0, active: 0 };
  const groupOf = (s) => `${s.board} ${/IGCSE|International GCSE/.test(s.level) ? "IGCSE" : "AS & A Level"}`;
  const groups = [];
  for (const s of subjects) {
    const g = groupOf(s);
    let entry = groups.find((x) => x.name === g);
    if (!entry) groups.push((entry = { name: g, items: [] }));
    entry.items.push(s);
  }

  const row = (s) => {
    const has = s.questions > 0 || s.papers > 0;
    const pct = s.questions ? Math.round((s.checked / s.questions) * 100) : 0;
    const job = s.running_jobs.length ? s.running_jobs[0] : null;
    const openPage = has ? "build" : "papers";
    const meta = has
      ? `<span><strong>${s.papers}</strong> papers</span>
         <span><strong>${pct}%</strong> checked</span>
         <span><strong>${s.included}</strong> of ${s.topics} topics in booklets</span>
         ${s.unclassified > 0 ? `<span class="attn">${s.unclassified} need a topic</span>` : ""}
         ${job ? `<span class="tag tag-accent">${esc(job.label)} ${Math.round(job.progress * 100)}%</span>` : ""}`
      : `<span>${s.topics} syllabus topics in ${s.units} units</span><span>No papers downloaded yet</span>
         ${s.pair ? `<span>Edexcel equivalent of ${esc(s.pair.code)}</span>` : ""}`;
    return `
      <div class="q-row ${has ? "" : "empty"}">
        <div class="q-code">${esc(s.code)}</div>
        <div class="q-body">
          <h3 class="q-name"><button onclick="goSubject('${s.key}','${openPage}')">${esc(s.name)}</button></h3>
          <div class="q-meta">${meta}</div>
          <div class="q-links">
            <span class="muted">${esc(s.level)}, syllabus ${esc(s.syllabus_short)}</span>
            ${s.latest_booklet ? `<span class="muted">Last booklet: ${esc(s.latest_booklet.title)}</span>` : ""}
            ${s.has_syllabus ? `<a href="/syllabus/${s.key}" target="_blank">${icon("file", 12)} Syllabus PDF</a>` : ""}
            <a href="${esc(s.papacambridge)}" target="_blank" rel="noopener">${icon("external", 12)} ${esc(s.papa_name)}</a>
          </div>
        </div>
        <div class="q-actions">
          ${s.unclassified > 0 ? `<button class="btn btn-sm" onclick="goSubject('${s.key}','review',{tab:'questions',topic:'Unclassified'})">Sort ${s.unclassified}</button>` : ""}
          <button class="btn btn-sm ${has ? "btn-primary" : ""}" onclick="goSubject('${s.key}','${openPage}')">${has ? "Build booklet" : "Get papers"}</button>
        </div>
        <div class="q-marks" title="Questions in the library">${s.questions.toLocaleString()}<small>questions</small></div>
      </div>`;
  };

  $("view").innerHTML = `
    <div class="view-inner">
      <div class="index-intro">
        <div class="stack-sm">
          <h2 class="index-title">Subjects</h2>
          <p class="page-lead">Pick a subject to download its past papers, sort every question into a syllabus topic and print topic booklets or tests.</p>
        </div>
        <div class="index-totals"><strong>${t.questions.toLocaleString()}</strong> questions from <strong>${t.papers}</strong> papers</div>
      </div>
      <section class="paper">
        ${groups.map((g) => `
          <div class="stack-sm">
            <div class="paper-group-head"><h2>${esc(g.name)}<span>${g.items.length} ${g.items.length === 1 ? "subject" : "subjects"}</span></h2></div>
            <div class="paper-group">${g.items.map(row).join("")}</div>
          </div>`).join("")}
      </section>
    </div>`;
}

// ------------------------------------------------------------------ PAGE DISPATCHER
async function loadAndRenderPage() {
  if (S.page === "papers") await loadPapers();
  else if (S.page === "topics") await loadTopics();
  else if (S.page === "build") await loadBuild();
  else if (S.page === "review") await loadReview();
  else if (S.page === "test") await loadTest();
  else if (S.page === "history") await loadHistory();
}

// ------------------------------------------------------------------ VIEW 1: GET PAPERS
async function loadPapers() {
  const ov = S.overview;
  S.papers.data = await sapi("papers/state");
  if (!S.papers.years) S.papers.years = [...ov.profile.years_default];
  if (!S.papers.sessions) S.papers.sessions = [...ov.sessions];
  if (!S.papers.categories) S.papers.categories = [...ov.default_categories];
  const types = ov.categories.filter((c) => S.papers.data.by_type[c]?.length);
  if (!S.papers.libType || !types.includes(S.papers.libType)) S.papers.libType = types[0] || null;
  await updatePapersEstimate();
  renderPapers();
}

async function updatePapersEstimate() {
  const p = S.papers;
  p.estimate = await postJson("papers/estimate", {
    years: p.years,
    sessions: p.sessions,
    categories: p.categories,
    mpapers: p.mpapers,
  });
}

function renderPapers() {
  const ov = S.overview;
  const p = S.papers;
  const d = p.data;
  const est = p.estimate || { total: 0, todo: 0, already: 0, kb: 0 };
  const busy = S.jobs.papers && S.jobs.papers.running;
  const isPhysics = ov.subject === "physics";
  const isMaths = ov.subject === "maths";
  const isEdexcelChem = ov.subject === "chem_edexcel";
  const isEdexcelChemLinear = ov.subject === "chem_edexcel_linear";
  const isEdexcelChemIgcse = ov.subject === "chem_edexcel_igcse";

  const intro = isMaths
    ? `Downloads 4MA1 question papers and mark schemes (Higher 1H/2H, Foundation 1F/2F, and R versions) from Physics & Maths Tutor, then prepares them for booklets. Drop PDFs into the folder with any name — each is recognised from its first page and renamed (e.g. 4ma1_1h_s23_qp.pdf).`
    : isEdexcelChem
    ? `Downloads Edexcel IAL Chemistry (WCH11–WCH16) question papers and mark schemes from Physics & Maths Tutor, then cuts out every question, matches its mark scheme, and sorts it into units/topics. Drop PDFs into the folder with any name — each is recognised automatically (e.g. wch11_s23_qp.pdf).`
    : isEdexcelChemLinear
    ? `Downloads Edexcel A Level Chemistry Linear (9CH0 Papers 1–3 & AS 8CH0 Papers 1–2) question papers and mark schemes from Physics & Maths Tutor, then cuts out every question, matches its mark scheme, and sorts it into Topics 1–19. Drop PDFs into the folder with any name — each is recognised automatically (e.g. 9ch0_1_s23_qp.pdf).`
    : isEdexcelChemIgcse
    ? `Downloads Edexcel International GCSE Chemistry 4CH1 question papers and mark schemes (Paper 1C, Paper 2C and their R versions) from Physics & Maths Tutor, then cuts out every question, matches its mark scheme, and sorts it into the specification's sub-topics. Drop PDFs into the folder with any name — each is recognised automatically (e.g. 4ch1_1c_s24_qp.pdf).`
    : `Downloads question papers and mark schemes for every variant of the papers you choose, then cuts out every question, matches its mark scheme, and sorts it into topics. Files already in the folder are skipped. Keep Cambridge names such as ${ov.profile.example_name}.`;

  const typesWithPapers = ov.categories.filter((c) => d.by_type[c]?.length);
  const libList = p.libType ? (d.by_type[p.libType] || []) : [];
  if (!p.libPaper || !libList.some((x) => x.file === p.libPaper)) p.libPaper = libList[0]?.file || null;
  const curPaper = libList.find((x) => x.file === p.libPaper);

  $("view").innerHTML = `
    <div class="view-inner">
      <div class="stack-sm">
        <h2 class="serif" style="margin:0;font-size:22px">Get papers</h2>
        <p class="page-lead">${esc(intro)}</p>
      </div>

      ${d.pending.length && !busy ? `
        <div class="alert alert-warn">
          <span><strong>${d.pending.length}</strong> paper${d.pending.length === 1 ? " is" : "s are"} in the folder but not prepared for booklets yet (dropped in by hand or stopped early).</span>
          <button class="btn btn-primary btn-sm" onclick="startPrepare(false)">${icon("play", 13)} Prepare them</button>
        </div>` : ""}

      ${d.unrecognised_maths?.length ? `
        <div class="alert alert-warn">
          <span>Unrecognised PDFs in folder (ignored): ${esc(d.unrecognised_maths.join(", "))}</span>
        </div>` : ""}

      <div data-job-slot="papers">${renderJobPanelHtml("papers")}</div>

      <!-- Download & Prepare Card -->
      <section class="card stack">
        ${isPhysics ? `
          <div class="field">
            <span class="field-label">Preset</span>
            <div class="seg">
              ${["Main library 2010–2020", "Recent papers for Unit 6 (2023–2026)", "Custom"].map((pr) => `
                <button class="${p.preset === pr ? "active" : ""}" onclick="setPhysicsPreset('${pr}')">${pr}</button>`).join("")}
            </div>
          </div>` : ""}

        <div class="grid-2">
          <div class="field">
            <span class="field-label">Years (${ov.yr_min}–${ov.yr_max})</span>
            <div class="row">
              <input class="input mono" style="width:96px" type="number" min="${ov.yr_min}" max="${ov.yr_max}" value="${p.years[0]}"
                ${isPhysics && p.preset !== "Custom" ? "disabled" : ""}
                onchange="setPaperYear(0, this.value)" />
              <span class="muted">to</span>
              <input class="input mono" style="width:96px" type="number" min="${ov.yr_min}" max="${ov.yr_max}" value="${p.years[1]}"
                ${isPhysics && p.preset !== "Custom" ? "disabled" : ""}
                onchange="setPaperYear(1, this.value)" />
            </div>
          </div>
          <div class="field">
            <span class="field-label">Sessions</span>
            <div class="pills">
              ${ov.sessions.map((s) => `
                <button class="pill ${p.sessions.includes(s) ? "selected" : ""}" onclick="togglePaperSession('${s}')">${esc(ov.session_names[s])}</button>`).join("")}
            </div>
          </div>
        </div>

        <div class="field">
          <span class="field-label">Papers</span>
          <div class="pills">
            ${isMaths
              ? ["1h", "2h", "1f", "2f"].map((mp) => `
                  <button class="pill ${p.mpapers.includes(mp) ? "selected" : ""}" onclick="toggleMathsPaper('${mp}')">
                    Paper ${mp.toUpperCase()} (${mp.endsWith("h") ? "Higher" : "Foundation"})
                  </button>`).join("")
              : ov.categories.map((c) => `
                  <button class="pill ${p.categories.includes(c) ? "selected" : ""}" onclick="togglePaperCat('${c}')">
                    ${esc(ov.category_labels[c] || c)}
                  </button>`).join("")}
          </div>
        </div>

        <div class="row-between" style="padding-top:10px;border-top:1px solid var(--border)">
          <div class="row">
            <button class="btn btn-primary" ${!est.todo || busy ? "disabled" : ""} onclick="startDownload()">
              ${icon("download", 14)} Download and prepare
            </button>
            <span class="muted" style="font-size:13px">
              ${!est.total ? "Pick at least one session and one paper."
                : !est.todo ? `All ${est.total} files for this choice are already in the folder.`
                : `About <strong>${est.kb >= 1024 ? Math.round(est.kb / 1024) + " MB" : Math.round(est.kb) + " KB"}</strong> (${est.todo} new files${est.already ? `, ${est.already} already there` : ""}).`}
            </span>
          </div>
        </div>
      </section>

      <!-- Your past papers -->
      <section class="card stack">
        <div class="card-head" style="margin-bottom:0">
          <h3 class="card-title">Your past papers</h3>
          <span class="muted" style="font-size:12.5px">Save any original question paper or mark scheme PDF</span>
        </div>
        ${!typesWithPapers.length ? `
          <div class="alert alert-info">No papers in the folder yet. Download some above or drop PDFs into the papers folder below.</div>
        ` : `
          <div class="pills">
            ${typesWithPapers.map((c) => {
              const arr = d.by_type[c];
              const yrs = arr.map((x) => x.year);
              return `<span class="tag">${esc(ov.category_labels[c] || c)}: <strong style="color:var(--ink)">${arr.length}</strong> (${Math.min(...yrs)}–${Math.max(...yrs)})</span>`;
            }).join("")}
          </div>
          <div class="row" style="align-items:flex-end">
            <div class="field" style="min-width:260px;flex:1">
              <span class="field-label">Paper type</span>
              <select class="select" onchange="S.papers.libType=this.value;S.papers.libPaper=null;renderPapers()">
                ${typesWithPapers.map((c) => `<option value="${c}" ${p.libType === c ? "selected" : ""}>${esc(ov.category_labels[c] || c)}</option>`).join("")}
              </select>
            </div>
            <div class="field" style="min-width:220px">
              <span class="field-label">Paper</span>
              <select class="select mono" onchange="S.papers.libPaper=this.value;renderPapers()">
                ${libList.map((x) => `<option value="${esc(x.file)}" ${p.libPaper === x.file ? "selected" : ""}>${esc(x.code)}</option>`).join("")}
              </select>
            </div>
            ${curPaper ? `
              <a class="btn" href="/api/s/${S.subject}/papers/file?file=${encodeURIComponent(curPaper.file)}">${icon("download", 13)} Question paper</a>
              ${curPaper.has_ms
                ? `<a class="btn" href="/api/s/${S.subject}/papers/file?file=${encodeURIComponent(curPaper.ms_file)}">${icon("download", 13)} Mark scheme</a>`
                : `<button class="btn" disabled title="Mark scheme not in folder">Mark scheme missing</button>`}
            ` : ""}
          </div>
        `}

        <div class="row-between" style="padding-top:10px;border-top:1px solid var(--border)">
          <div class="stack-sm" style="flex:1;min-width:0">
            <span class="field-label">Papers folder</span>
            <code class="code-box">${esc(d.papers_folder)}</code>
          </div>
          <button class="btn btn-sm" onclick="navigator.clipboard?.writeText(${jsArg(d.papers_folder)});toast('Folder path copied')">${icon("copy", 13)} Copy path</button>
        </div>
      </section>

      ${d.warnings.length ? `
        <details class="fold">
          <summary>Papers with warnings (${d.warnings.length}) <span class="tag tag-warn">${d.warnings.length}</span></summary>
          <div class="fold-body stack-sm">
            <div class="table-wrap">
              <table class="data-table">
                <thead><tr><th>Paper</th><th>Questions</th><th>Warning</th><th></th></tr></thead>
                <tbody>
                  ${d.warnings.map((w) => `
                    <tr>
                      <td class="mono">${esc(w.paper)}</td>
                      <td class="mono">${w.questions}</td>
                      <td>${esc(w.warning)}</td>
                      <td><button class="btn btn-sm" onclick="goSubject('${S.subject}','review',{tab:'questions',paper:'${esc(w.paper)}'})">Check</button></td>
                    </tr>`).join("")}
                </tbody>
              </table>
            </div>
          </div>
        </details>` : ""}

      <details class="fold">
        <summary>Download sources (edit if a site changes its links)</summary>
        <div class="fold-body stack-sm">
          <textarea id="sources-editor" class="textarea mono" rows="9">${esc(JSON.stringify(d.sources, null, 2))}</textarea>
          <div><button class="btn btn-sm btn-primary" onclick="saveSources()">Save sources</button></div>
        </div>
      </details>

      <details class="fold">
        <summary>Prepare every paper again</summary>
        <div class="fold-body row-between">
          <span class="muted" style="font-size:13px">Only needed after an extraction update. Topics you fixed by hand are kept.</span>
          <button class="btn btn-sm" ${busy ? "disabled" : ""} onclick="startPrepare(true)">${icon("refresh", 13)} Prepare everything again</button>
        </div>
      </details>
    </div>`;
}

async function setPhysicsPreset(pr) {
  S.papers.preset = pr;
  if (pr.startsWith("Main")) S.papers.years = [2010, 2020];
  else if (pr.startsWith("Recent")) S.papers.years = [2023, 2026];
  await updatePapersEstimate();
  renderPapers();
}
async function setPaperYear(idx, val) {
  const n = Math.min(S.overview.yr_max, Math.max(S.overview.yr_min, parseInt(val, 10) || S.overview.yr_min));
  S.papers.years[idx] = n;
  if (S.papers.years[0] > S.papers.years[1]) S.papers.years = [Math.min(...S.papers.years), Math.max(...S.papers.years)];
  await updatePapersEstimate();
  renderPapers();
}
async function togglePaperSession(s) {
  const arr = S.papers.sessions;
  const i = arr.indexOf(s);
  if (i >= 0) arr.splice(i, 1); else arr.push(s);
  await updatePapersEstimate();
  renderPapers();
}
async function togglePaperCat(c) {
  const arr = S.papers.categories;
  const i = arr.indexOf(c);
  if (i >= 0) arr.splice(i, 1); else arr.push(c);
  await updatePapersEstimate();
  renderPapers();
}
async function toggleMathsPaper(mp) {
  const arr = S.papers.mpapers;
  const i = arr.indexOf(mp);
  if (i >= 0) arr.splice(i, 1); else arr.push(mp);
  await updatePapersEstimate();
  renderPapers();
}
async function startDownload() {
  const res = await postJson("papers/download", {
    years: S.papers.years,
    sessions: S.papers.sessions,
    categories: S.papers.categories,
    mpapers: S.papers.mpapers,
  });
  S.jobs.papers = res.job;
  ensureJobPolling();
  renderPapers();
}
async function startPrepare(force) {
  const res = await postJson("papers/prepare", { force });
  S.jobs.papers = res.job;
  ensureJobPolling();
  renderPapers();
}
async function saveSources() {
  try {
    await postJson("papers/sources", { text: $("sources-editor").value });
    toast("Download sources saved");
    await loadPapers();
  } catch (e) {
    toast(e.message, true);
  }
}

// ------------------------------------------------------------------ VIEW 2: TOPICS (Consolidated from 7 tabs to 4 clean workspaces!)
async function loadTopics() {
  const d = await sapi("topics/state");
  S.topics.data = d;
  if (!S.topics.lookGroup || !d.groupings[S.topics.lookGroup]) S.topics.lookGroup = d.default_grouping;
  if (!S.topics.customStart || !d.groupings[S.topics.customStart]) S.topics.customStart = d.has_custom ? "custom" : d.default_grouping;
  S.topics.customName = d.custom_name || "Custom";
  if (!S.topics.customRows) initCustomGroupRows();
  S.topics.yearInputs = {};
  for (const u of d.units) {
    const y = u.years;
    S.topics.yearInputs[u.name] = y && y.length === 2 ? `${y[0]}-${y[1]}` : "";
  }
  const allNames = d.units.flatMap((u) => u.topics.map((t) => t.name));
  if (!S.topics.renameOld || !allNames.includes(S.topics.renameOld)) S.topics.renameOld = allNames[0] || "";
  S.topics.removedRows = d.removed_content.map((g) => ({
    name: g.name,
    keywords: Object.entries(g.keywords || {}).map(([k, v]) => `${k}:${v}`).join("; "),
  }));
  S.topics.kwRows = d.units.flatMap((u) => u.topics.map((t) => ({
    Unit: u.name,
    Topic: t.name,
    Keywords: Object.entries(t.keywords || {}).map(([k, v]) => `${k}:${v}`).join("; "),
  })));
  if (!S.topics.testText) S.topics.testText = d.classify_sample || "";
  renderTopics();
}

function initCustomGroupRows() {
  const d = S.topics.data;
  const g = d.groupings[S.topics.customStart] || Object.values(d.groupings)[0];
  S.topics.customRows = [];
  for (const ch of g.chapters) {
    for (const t of ch.topics) {
      S.topics.customRows.push({ Topic: t, Chapter: ch.chapter, Unit: ch.unit || "" });
    }
  }
}

function renderTopics() {
  const d = S.topics.data;
  const tp = S.topics;
  const ov = S.overview;
  const allNames = d.units.flatMap((u) => u.topics.map((t) => t.name));

  let tabBody = "";

  if (tp.tab === "include") {
    tabBody = `
      <div class="row-between">
        <span class="muted" style="font-size:13px">Untick a unit or topic to leave it out of booklets. Its questions stay sorted cleanly inside it.</span>
        <span class="tag tag-accent tabular"><strong>${d.included_count}</strong> of ${d.total_topics} topics included</span>
      </div>
      <div class="grid-2">
        ${d.units.map((u, ui) => {
          const uOn = u.include !== false;
          const onCount = u.topics.filter((t) => uOn && t.include !== false).length;
          const catNote = u.categories?.length ? " · " + u.categories.map((c) => (ov.category_labels[c] || c).split(" (")[0]).join(", ") : "";
          const totalQ = u.topics.reduce((acc, t) => acc + (d.counts_by_topic[t.name] || 0), 0);
          return `
            <div class="card card-tight stack-sm">
              <div class="row-between">
                <label class="check-row" style="font-weight:600">
                  <input type="checkbox" ${uOn ? "checked" : ""} onchange="toggleTopicInclude(${jsArg(u.name)}, null, this.checked)" />
                  <span>${esc(u.name)}</span>
                </label>
                <span class="mono muted" style="font-size:12px">${totalQ} Qs</span>
              </div>
              <div class="row-between" style="font-size:12.5px">
                <span class="muted">${onCount} of ${u.topics.length} topics${esc(catNote)}</span>
                <label class="row" style="gap:6px">
                  <span class="muted" style="font-size:12px">Years:</span>
                  <input class="input mono" style="width:112px;padding:3px 7px;font-size:12px" placeholder="all years"
                    value="${esc(tp.yearInputs[u.name] || "")}"
                    oninput="S.topics.yearInputs[${jsArg(u.name)}]=this.value" />
                </label>
              </div>
              <details class="fold" ${ui < 2 ? "open" : ""}>
                <summary style="padding:7px 10px;font-size:12.5px;font-weight:500">Show ${u.topics.length} chapters</summary>
                <div class="fold-body stack-sm" style="padding:10px">
                  ${u.topics.map((t) => `
                    <div class="row-between">
                      <label class="check-row" style="font-size:12.5px;${!uOn ? "opacity:.5" : ""}">
                        <input type="checkbox" ${t.include !== false ? "checked" : ""} ${!uOn ? "disabled" : ""}
                          onchange="toggleTopicInclude(${jsArg(u.name)}, ${jsArg(t.name)}, this.checked)" />
                        <span>${t.syllabus_ref ? `<span class="mono muted">${esc(t.syllabus_ref)}</span> ` : ""}${esc(t.name)}</span>
                      </label>
                      <span class="mono muted" style="font-size:12px">${d.counts_by_topic[t.name] || 0}</span>
                    </div>`).join("")}
                </div>
              </details>
            </div>`;
        }).join("")}
      </div>
      <div class="row-between card card-tight">
        <span class="muted" style="font-size:12.5px">Unit years (e.g. 2023-2026 for recent syllabus units) restrict older papers from matching into that unit.</span>
        <button class="btn btn-primary btn-sm" onclick="saveUnitYears()">Save unit years</button>
      </div>`;
  } else if (tp.tab === "grouping") {
    const g = d.groupings[tp.lookGroup] || Object.values(d.groupings)[0];
    let lastU = null;
    tabBody = `
      <div class="card stack">
        <p class="page-lead">A grouping decides how sorted topics become chapters in a booklet (names, order, and unit headings) without re-sorting any question.</p>
        <div class="row" style="align-items:flex-end">
          <div class="field" style="min-width:320px">
            <span class="field-label">Default grouping for Build</span>
            <select class="select" onchange="setDefaultGrouping(this.value)">
              ${d.schemes.map((s) => `<option value="${s.key}" ${d.default_grouping === s.key ? "selected" : ""}>${esc(s.name)} (${esc(s.kind)})</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <span class="field-label">Inspect grouping</span>
            <div class="seg">
              ${d.schemes.map((s) => `<button class="${tp.lookGroup === s.key ? "active" : ""}" onclick="S.topics.lookGroup='${s.key}';renderTopics()">${esc(s.name)}</button>`).join("")}
            </div>
          </div>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>Unit</th><th>No.</th><th>Chapter</th><th>Topics included</th><th style="text-align:right">Questions</th></tr></thead>
            <tbody>
              ${g.chapters.map((ch, idx) => {
                const showU = ch.unit !== lastU ? ch.unit : "";
                lastU = ch.unit;
                return `<tr>
                  <td class="muted">${esc(showU)}</td>
                  <td class="mono muted">${idx + 1}</td>
                  <td><strong>${esc(ch.chapter)}</strong></td>
                  <td class="muted">${esc(ch.topics.join(", "))}</td>
                  <td class="mono" style="text-align:right">${ch.questions}</td>
                </tr>`;
              }).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card stack">
        <div class="card-head" style="margin-bottom:0">
          <h3 class="card-title">Custom grouping</h3>
          <button class="btn btn-primary btn-sm" onclick="saveCustomGrouping()">Save custom grouping</button>
        </div>
        <p class="page-lead">Topics with the same Chapter name print together; chapter order follows the first row of each chapter. Leave Unit empty for no unit headings.</p>
        <div class="row">
          <div class="field" style="min-width:260px">
            <span class="field-label">Start from</span>
            <select class="select" onchange="S.topics.customStart=this.value;initCustomGroupRows();renderTopics()">
              ${d.schemes.map((s) => `<option value="${s.key}" ${tp.customStart === s.key ? "selected" : ""}>${esc(s.name)}</option>`).join("")}
            </select>
          </div>
          <div class="field" style="min-width:220px">
            <span class="field-label">Custom name</span>
            <input class="input" value="${esc(tp.customName)}" oninput="S.topics.customName=this.value" />
          </div>
        </div>
        <div class="table-wrap" style="max-height:360px;overflow:auto">
          <table class="data-table">
            <thead><tr><th>Topic (fixed)</th><th>Chapter name</th><th>Unit heading (optional)</th></tr></thead>
            <tbody>
              ${(tp.customRows || []).map((r, i) => `
                <tr>
                  <td>${esc(r.Topic)}</td>
                  <td><input class="input" value="${esc(r.Chapter)}" oninput="S.topics.customRows[${i}].Chapter=this.value" /></td>
                  <td><input class="input" value="${esc(r.Unit)}" oninput="S.topics.customRows[${i}].Unit=this.value" /></td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>`;
  } else if (tp.tab === "rename") {
    tabBody = `
      <div class="grid-2">
        <div class="card stack">
          <h3 class="card-title">Rename a topic</h3>
          <p class="page-lead">Updates the topic list, every chapter grouping, and all questions already in that topic.</p>
          <div class="field">
            <span class="field-label">Existing topic</span>
            <select class="select" onchange="S.topics.renameOld=this.value">
              ${allNames.map((n) => `<option value="${esc(n)}" ${tp.renameOld === n ? "selected" : ""}>${esc(n)}</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <span class="field-label">New name</span>
            <input class="input" value="${esc(tp.renameNew)}" oninput="S.topics.renameNew=this.value" placeholder="Enter new topic name" />
          </div>
          <div><button class="btn btn-primary" onclick="doRenameTopic()">Rename topic</button></div>
        </div>

        <div class="card stack">
          <h3 class="card-title">Merge topics</h3>
          <p class="page-lead">Combine two or more topics that you teach together. Keywords and old aliases are preserved.</p>
          <div class="field">
            <span class="field-label">Select at least two topics</span>
            <div class="pills" style="max-height:200px;overflow:auto;padding:4px;border:1px solid var(--border);border-radius:8px">
              ${allNames.map((n) => `
                <button class="pill ${tp.mergeSel.includes(n) ? "selected" : ""}" onclick="toggleMergeTopic(${jsArg(n)})">${esc(n)}</button>`).join("")}
            </div>
          </div>
          <div class="field">
            <span class="field-label">Merged chapter name</span>
            <input class="input" value="${esc(tp.mergeName)}" oninput="S.topics.mergeName=this.value" placeholder="e.g. Work, Energy & Power" />
          </div>
          <div><button class="btn btn-primary" onclick="doMergeTopics()">Merge selected (${tp.mergeSel.length})</button></div>
        </div>
      </div>`;
  } else {
    // Advanced rules (Removed content, Keywords, Test sorting)
    tabBody = `
      <div class="row-between">
        <div class="seg">
          <button class="${tp.advTab === "removed" ? "active" : ""}" onclick="S.topics.advTab='removed';renderTopics()">Removed syllabus content</button>
          <button class="${tp.advTab === "keywords" ? "active" : ""}" onclick="S.topics.advTab='keywords';renderTopics()">Keywords &amp; chapter order</button>
          <button class="${tp.advTab === "test" ? "active" : ""}" onclick="S.topics.advTab='test';renderTopics()">Test the sorting</button>
        </div>
      </div>
      ${tp.advTab === "removed" ? `
        <div class="card stack">
          <p class="page-lead">Questions or sub-parts matching weights ≥ 5 are flagged automatically (whole removed questions are excluded; single removed parts get a red "Skip part" notice). Format: <code>word:weight; ...</code></p>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th style="width:240px">Removed content group</th><th>Keywords (word:weight; …)</th><th style="width:50px"></th></tr></thead>
              <tbody>
                ${tp.removedRows.map((r, i) => `
                  <tr>
                    <td><input class="input" value="${esc(r.name)}" oninput="S.topics.removedRows[${i}].name=this.value" /></td>
                    <td><input class="input mono" value="${esc(r.keywords)}" oninput="S.topics.removedRows[${i}].keywords=this.value" /></td>
                    <td><button class="btn btn-ghost btn-sm" onclick="S.topics.removedRows.splice(${i},1);renderTopics()">${icon("trash", 13)}</button></td>
                  </tr>`).join("")}
              </tbody>
            </table>
          </div>
          <div class="row">
            <button class="btn btn-sm" onclick="S.topics.removedRows.push({name:'',keywords:''});renderTopics()">Add group</button>
            <button class="btn btn-primary btn-sm" onclick="saveRemoved()">Save removed content</button>
          </div>
        </div>` : tp.advTab === "keywords" ? `
        <div class="card stack">
          <p class="page-lead">Edit topic keywords (<code>word:weight</code> separated by <code>;</code>, weight 1 = hint, 5 = decisive). Saving re-sorts all unchecked questions.</p>
          <div class="table-wrap" style="max-height:420px;overflow:auto">
            <table class="data-table">
              <thead><tr><th style="width:180px">Unit</th><th style="width:210px">Topic</th><th>Keywords</th><th style="width:50px"></th></tr></thead>
              <tbody>
                ${tp.kwRows.map((r, i) => `
                  <tr>
                    <td><input class="input" value="${esc(r.Unit)}" oninput="S.topics.kwRows[${i}].Unit=this.value" /></td>
                    <td><input class="input" value="${esc(r.Topic)}" oninput="S.topics.kwRows[${i}].Topic=this.value" /></td>
                    <td><input class="input mono" value="${esc(r.Keywords)}" oninput="S.topics.kwRows[${i}].Keywords=this.value" /></td>
                    <td><button class="btn btn-ghost btn-sm" onclick="S.topics.kwRows.splice(${i},1);renderTopics()">${icon("trash", 13)}</button></td>
                  </tr>`).join("")}
              </tbody>
            </table>
          </div>
          <div class="row">
            <button class="btn btn-sm" onclick="S.topics.kwRows.push({Unit:S.topics.data.units[0]?.name||'',Topic:'',Keywords:''});renderTopics()">Add topic row</button>
            <button class="btn btn-primary btn-sm" onclick="saveKeywords()">Save topics &amp; re-sort</button>
          </div>
        </div>` : `
        <div class="card stack">
          <p class="page-lead">Paste any exam question to test how the classifier scores it against your current topics and keywords.</p>
          <textarea class="textarea" rows="4" oninput="S.topics.testText=this.value">${esc(tp.testText)}</textarea>
          <div class="row">
            <button class="btn btn-primary btn-sm" onclick="runTestSort()">Test classification</button>
            ${tp.testRes && tp.testRes.topic ? `
              <span class="tag tag-accent">Best match: <strong>${esc(tp.testRes.topic)}</strong> (${Math.round(tp.testRes.confidence * 100)}%)</span>
              ${tp.testRes.top3.length > 1 ? `<span class="muted" style="font-size:12.5px">Runners-up: ${esc(tp.testRes.top3.slice(1).join(", "))}</span>` : ""}
            ` : ""}
          </div>
        </div>`}`;
  }

  $("view").innerHTML = `
    <div class="view-inner">
      <div class="row-between">
        <div>
          <h2 class="serif" style="margin:0;font-size:22px">Topics &amp; syllabus chapters</h2>
          ${d.syllabus ? `<div class="muted mono" style="font-size:12px;margin-top:2px">Official syllabus: ${esc(d.syllabus)}</div>` : ""}
        </div>
      </div>

      <div class="tabs">
        ${[
          ["include", "In booklets & years"],
          ["grouping", "Chapter grouping"],
          ["rename", "Rename & merge"],
          ["advanced", "Advanced rules"],
        ].map(([id, lbl]) => `<button class="tab-btn ${tp.tab === id ? "active" : ""}" onclick="S.topics.tab='${id}';renderTopics()">${lbl}</button>`).join("")}
      </div>

      ${tabBody}
    </div>`;
}

async function toggleTopicInclude(unit, topic, on) {
  await postJson("topics/include", { unit, topic, on });
  await loadTopics();
  await refreshHub();
}
async function setDefaultGrouping(key) {
  await postJson("topics/grouping/default", { key });
  toast("Default chapter grouping updated");
  await loadTopics();
}
async function saveCustomGrouping() {
  try {
    const res = await postJson("topics/grouping/custom", { name: S.topics.customName, rows: S.topics.customRows });
    toast(`Saved '${res.name}' (${res.chapters} chapters)`);
    await loadTopics();
  } catch (e) { toast(e.message, true); }
}
async function saveUnitYears() {
  try {
    const res = await postJson("topics/years", { years: S.topics.yearInputs });
    toast(res.message);
    await loadTopics();
  } catch (e) { toast(e.message, true); }
}
async function doRenameTopic() {
  try {
    const res = await postJson("topics/rename", { old: S.topics.renameOld, new: S.topics.renameNew });
    S.topics.renameNew = "";
    toast(res.message);
    await loadTopics();
  } catch (e) { toast(e.message, true); }
}
function toggleMergeTopic(n) {
  const i = S.topics.mergeSel.indexOf(n);
  if (i >= 0) S.topics.mergeSel.splice(i, 1); else S.topics.mergeSel.push(n);
  renderTopics();
}
async function doMergeTopics() {
  try {
    const res = await postJson("topics/merge", { topics: S.topics.mergeSel, name: S.topics.mergeName });
    S.topics.mergeSel = [];
    S.topics.mergeName = "";
    toast(res.message);
    await loadTopics();
  } catch (e) { toast(e.message, true); }
}
async function saveRemoved() {
  try {
    const res = await postJson("topics/removed", { groups: S.topics.removedRows });
    toast(res.message);
    await loadTopics();
  } catch (e) { toast(e.message, true); }
}
async function saveKeywords() {
  try {
    const res = await postJson("topics/keywords", { rows: S.topics.kwRows });
    toast(res.message);
    await loadTopics();
  } catch (e) { toast(e.message, true); }
}
async function runTestSort() {
  S.topics.testRes = await postJson("topics/test_sort", { text: S.topics.testText });
  renderTopics();
}

// ------------------------------------------------------------------ VIEW 3: BUILD BOOKLET + LIVE A4 PROOF BENCH
async function loadBuild() {
  const res = await sapi("build/state");
  S.build.data = res;
  if (!S.build.settings) S.build.settings = res.settings;
  S.build.check = res.check;
  renderBuild();
}

function scheduleBuildCheck(immediate = false) {
  clearTimeout(S.build.checkTimer);
  const run = async () => {
    try {
      S.build.check = await postJson("build/check", { ...S.build.settings, persist: true });
      updateBuildSummaryDom();
    } catch (e) {
      toast(e.message, true);
    }
  };
  if (immediate) run(); else S.build.checkTimer = setTimeout(run, 180);
}

function setBuild(key, val, rerenderFull = false) {
  S.build.settings[key] = val;
  if (rerenderFull) {
    renderBuild();
    scheduleBuildCheck(true);
  } else {
    updateLiveA4Dom();
    scheduleBuildCheck(false);
  }
}

function renderA4SheetHtml() {
  const s = S.build.settings;
  const ck = S.build.check || {};
  const ov = S.overview;
  const accent = "#8a6242";
  const wmOp = Math.max(0, Math.min(0.35, Number(s.op || 0))).toFixed(2);
  const pg = S.build.previewPage;
  // the plan's chapters (sized, merged) with the page each one starts on
  const plan = ck.size_plan;
  let nextPage = plan ? plan.total_pages - plan.question_pages + 1 : 1;
  if (plan && s.dividers) nextPage -= plan.chapters.filter((c) => c.questions).length;
  if (plan && s.periodic && S.build.data.has_periodic) nextPage -= 1;
  const planned = (plan?.chapters || []).filter((c) => c.questions).map((c) => {
    const at = nextPage;
    nextPage += c.pages + (s.dividers ? 1 : 0);
    return { name: c.name, page: at };
  });
  const chapters = (planned.length ? planned : ck.chapters || []).slice(0, 6);
  const paperWord = ov.profile.paper_word?.[s.category] || s.category;
  const coverUrl = `/api/s/${S.subject}/build/cover_img?category=${encodeURIComponent(s.category)}&v=${S.build.coverVersion}`;

  if (pg === "cover") {
    if (s.cover_style === "None") {
      return `
        <div style="padding:36px 24px;flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;background:#f8fafc">
          <div style="font-size:15px;font-weight:600;color:#1e293b">Cover disabled</div>
          <p style="font-size:12.5px;color:#64748b;max-width:250px;margin:6px 0 0">Booklet opens directly on the Contents page. Pick Plain or My picture to include a front cover.</p>
        </div>`;
    }
    if (s.cover_style === "My picture" && ck.cover?.exists) {
      return `
        <div style="flex:1;display:flex;align-items:center;justify-content:center;background:#0f172a;position:relative">
          <img src="${coverUrl}" alt="Uploaded cover" style="width:100%;height:455px;object-fit:cover;display:block" />
          <div style="position:absolute;bottom:10px;right:10px;background:rgba(15,23,42,.82);color:#fff;padding:4px 9px;border-radius:6px;font-size:12px">
            ${ck.cover.cmyk ? "CMYK" : "RGB → CMYK"}${ck.cover.dpi ? ` · ${ck.cover.dpi} dpi` : ""}
          </div>
        </div>`;
    }
    return `
      <div style="padding:28px;flex:1;display:flex;flex-direction:column;justify-content:space-between">
        <div style="display:flex;justify-content:space-between;padding-bottom:12px;border-bottom:2px solid ${accent};font-size:12px">
          <span class="mono" style="font-weight:600;color:${accent}">${esc(ov.info.board.toUpperCase())} ${esc(ov.info.code)}</span>
          <span style="color:#64748b">${s.years[0]}–${s.years[1]}</span>
        </div>
        <div style="margin:auto 0;padding:24px 0">
          <div style="font-size:12px;color:#64748b;margin-bottom:6px">${esc(paperWord)} Classified Booklet</div>
          <div class="serif" style="font-size:23px;font-weight:600;color:#0f172a;line-height:1.25">${esc(s.title)}</div>
          <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:16px;font-size:12px">
            <span style="padding:3px 8px;border-radius:6px;background:#f1f5f9;color:#334155">${plan?.questions ?? ck.n_match ?? 0} questions</span>
            <span style="padding:3px 8px;border-radius:6px;background:#f1f5f9;color:#334155">${planned.length || (ck.chapters || []).length} chapters</span>
            ${s.qr_mode !== "off" ? `<span style="padding:3px 8px;border-radius:6px;background:#f1f5f9;color:#334155">Mark scheme QR</span>` : ""}
          </div>
        </div>
        <div style="display:flex;justify-content:space-between;padding-top:12px;border-top:1px solid #e2e8f0;font-size:12px;color:#475569">
          <strong style="color:#0f172a">${esc(s.author)}</strong>
          <span>Matching mark scheme included</span>
        </div>
      </div>`;
  }

  if (pg === "contents") {
    return `
      ${s.wm && Number(s.op) > 0 ? `<div class="watermark-layer"><span class="watermark-text" style="opacity:${wmOp}">${esc(s.wm)}</span></div>` : ""}
      <div style="padding:26px;position:relative;z-index:3;flex:1;display:flex;flex-direction:column;justify-content:space-between">
        <div>
          <div style="display:flex;justify-content:space-between;align-items:baseline;padding-bottom:10px;border-bottom:1px solid #e2e8f0;margin-bottom:14px">
            <span class="serif" style="font-size:18px;font-weight:600;color:#0f172a">Contents</span>
            <span class="mono" style="font-size:12px;color:#64748b">${s.years[0]}–${s.years[1]}</span>
          </div>
          <div style="display:flex;flex-direction:column;gap:9px;font-size:12.5px;color:#334155">
            ${(chapters.length ? chapters : [{ name: "Chapter 1" }]).map((ch, idx) => `
              <div style="display:flex;align-items:baseline;gap:8px">
                <span style="font-weight:500;color:#0f172a">${idx + 1}. ${esc(ch.name)}</span>
                <span style="flex:1;border-bottom:1px dotted #cbd5e1"></span>
                <span class="mono" style="color:#64748b">${ch.page ? `p. ${ch.page}` : ""}</span>
              </div>`).join("")}
          </div>
          <div style="margin-top:18px;padding:8px 11px;border-radius:7px;background:#f8fafc;border:1px solid #e2e8f0;font-size:12px;color:#475569">
            ${s.dividers ? "Chapter divider page printed before each topic." : "No chapter divider pages (compact layout)."}
            ${s.newpage ? " Each topic starts on a fresh page." : ""}
          </div>
        </div>
        <div style="display:flex;justify-content:space-between;padding-top:10px;border-top:1px solid #e2e8f0;font-size:12px;color:#64748b">
          <span>${esc(s.author)}</span><span class="mono">Page 2</span>
        </div>
      </div>`;
  }

  // Question page proof
  const firstChapter = chapters[0]?.name || "Chapter 1";
  return `
    ${s.wm && Number(s.op) > 0 ? `<div class="watermark-layer"><span class="watermark-text" style="opacity:${wmOp}">${esc(s.wm)}</span></div>` : ""}
    <div style="padding:24px;position:relative;z-index:3;flex:1;display:flex;flex-direction:column;justify-content:space-between;gap:14px">
      <div style="display:flex;flex-direction:column;gap:12px">
        <div style="display:flex;justify-content:space-between;padding-bottom:8px;border-bottom:1.5px solid ${accent};font-size:12px">
          <span style="font-weight:600;color:${accent}">${esc(firstChapter)}</span>
          <span class="mono" style="color:#64748b">${esc(ov.info.code)} ${esc(paperWord)}</span>
        </div>
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px">
          <div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <span style="padding:2px 8px;border-radius:5px;background:${accent};color:#fff;font-size:12px;font-weight:600">${s.per_topic ? "Q1" : "Q48"}</span>
              <span class="mono" style="font-size:12px;color:#475569">${esc(ov.info.code)}/42/M/J/${String(s.years[1]).slice(2)} · Q3</span>
            </div>
            ${s.show_also ? `<div style="font-size:12px;color:#64748b;font-style:italic;margin-top:4px">Also needs: Related prerequisite topic</div>` : ""}
          </div>
          ${s.qr_mode !== "off" ? `
            <div style="display:flex;flex-direction:column;align-items:center">
              ${qrSvg(42)}
              <span style="font-size:12px;color:#64748b;margin-top:2px">${s.qr_mode === "online" ? "MS online" : s.qr_mode === "text" ? "MCQ key" : "MS image"}</span>
            </div>` : ""}
        </div>
        <div style="font-size:12.5px;color:#1e293b;line-height:1.55">
          <p style="margin:0 0 10px">Sample question layout preview showing your live title, running header, numbering, watermark opacity (${Math.round(Number(s.op) * 100)}%), and QR code position.</p>
          <div style="display:flex;justify-content:space-between;gap:10px;margin-bottom:8px">
            <span><strong>(a)</strong> State the key principle illustrated by the source question.</span>
            <span class="mono" style="color:#64748b">[2]</span>
          </div>
          <div style="border-bottom:1px dotted #94a3b8;height:14px;margin-bottom:8px"></div>
          <div style="display:flex;justify-content:space-between;gap:10px;margin-bottom:8px">
            <span><strong>(b)</strong> Explain how the result changes under the stated conditions.</span>
            <span class="mono" style="color:#64748b">[3]</span>
          </div>
          <div style="border-bottom:1px dotted #94a3b8;height:14px;margin-bottom:8px"></div>
          <div style="border-bottom:1px dotted #94a3b8;height:14px"></div>
        </div>
      </div>
      <div style="display:flex;justify-content:space-between;padding-top:10px;border-top:1px solid #e2e8f0;font-size:12px;color:#64748b">
        <span>${esc(s.author)}</span><span class="mono">Page 5</span>
      </div>
    </div>`;
}

function updateLiveA4Dom() {
  const el = $("live-a4-sheet");
  if (el) el.innerHTML = renderA4SheetHtml();
  const opEl = $("wm-op-val");
  if (opEl) opEl.textContent = `${Math.round(Number(S.build.settings.op) * 100)}%`;
}

// ---- Chapter sizes: how many pages each chapter gets, and what the installed papers ask
const SIZE_MODES = [
  ["balance", "Balance", "Chapters the exams ask more get more pages. Worked out from every installed paper of this type."],
  ["equal", "Equalize all", "Every chapter gets the same number of pages."],
  ["custom", "My own pages", "Type the pages you want for each chapter. 0 leaves a chapter out."],
  ["all", "Everything", "Every matching question. Chapters are as long as your library happens to be, so sizes can be very uneven."],
];

function setSizing(patch) {
  const s = S.build.settings;
  s.sizing = { ...s.sizing, ...patch };
  setTimeout(updateSizeDom, 0);       // after Tab has moved on, so the redraw can put the cursor back
  scheduleBuildCheck(false);
}
function setSizeMode(mode) {
  const s = S.build.settings;
  const patch = { mode };
  if (mode === "custom" && !Object.keys(s.sizing.pages || {}).length) patch.pages = planPages();
  setSizing(patch);
}
function planPages() {
  const out = {};
  for (const c of S.build.check?.size_plan?.chapters || []) out[c.name] = c.pages;
  return out;
}
function setChapterPages(name, val) {
  const pages = { ...S.build.settings.sizing.pages };
  if (String(val).trim() === "") delete pages[name]; else pages[name] = Math.max(0, parseInt(val, 10) || 0);
  setSizing({ pages });
}

function updateSizeDom() {
  const el = $("size-card");
  if (!el) return;
  const key = el.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  el.innerHTML = renderSizeCardHtml();
  if (!key) return;
  const again = [...el.querySelectorAll("[data-key]")].find((x) => x.dataset.key === key);
  again?.focus();
  if (again?.type === "number") again.select();
}

function renderSizeCardHtml() {
  const z = S.build.settings.sizing;
  const p = S.build.check?.size_plan;
  const chapters = p?.chapters || [];
  const top = Math.max(0.0001, ...chapters.map((c) => c.share));
  const pct = (x) => (x > 0 && x < 0.01 ? "<1%" : `${Math.round(x * 100)}%`);
  const num = (key, label, value, on, attrs = "") => `
    <div class="field">
      <label class="field-label" for="size-${key}">${label}</label>
      <input id="size-${key}" data-key="${key}" class="input mono" style="width:120px" type="number" ${attrs} value="${value}" onchange="${on}" />
    </div>`;
  const pick = (key, label, value, options, on) => `
    <div class="field">
      <label class="field-label" for="size-${key}">${label}</label>
      <select id="size-${key}" data-key="${key}" class="select" onchange="${on}">
        ${options.map(([v, l]) => `<option value="${v}" ${value === v ? "selected" : ""}>${l}</option>`).join("")}
      </select>
    </div>`;
  const thin = pick("thin", "If a chapter can't reach that", z.thin,
    [["keep", "Keep it short"], ["merge", "Merge it with its neighbour"], ["drop", "Leave it out"]], "setSizing({thin:this.value})");

  return `
    <div class="row-between">
      <h3 class="card-title">Chapter sizes</h3>
      ${p ? `<span class="tag tag-accent tabular">${p.total_pages} pages · ${p.questions} questions</span>` : ""}
    </div>
    <div class="seg" role="group" aria-label="Chapter sizes">
      ${SIZE_MODES.map(([m, l]) => `<button data-key="mode-${m}" aria-pressed="${z.mode === m}" class="${z.mode === m ? "active" : ""}" onclick="setSizeMode('${m}')">${l}</button>`).join("")}
    </div>
    <div class="muted" style="font-size:12.5px">${SIZE_MODES.find(([m]) => m === z.mode)[2]}</div>

    ${z.mode === "balance" ? `
      <div class="row size-controls">
        ${num("total", "Whole booklet, pages", z.total || "", "setSizing({total:parseInt(this.value,10)||0})", 'min="0" max="3000" placeholder="Automatic"')}
        ${num("min", "Minimum per chapter", z.min_pages, "setSizing({min_pages:parseInt(this.value,10)||1})", 'min="1" max="200"')}
        ${thin}
      </div>` : ""}
    ${z.mode === "equal" ? `
      <div class="row size-controls">
        ${num("each", "Pages per chapter", z.per_chapter, "setSizing({per_chapter:parseInt(this.value,10)||1})", 'min="1" max="500"')}
        ${thin}
        ${p && z.thin === "keep" && p.smallest < z.per_chapter ? `<button class="btn btn-sm" onclick="setSizing({per_chapter:${p.smallest}})">Use ${p.smallest}, the most every chapter can reach</button>` : ""}
      </div>` : ""}
    ${z.mode === "custom" ? `
      <div class="row">
        <button class="btn btn-sm" onclick="setSizing({pages:{}})">Fill in from exam balance</button>
      </div>` : ""}

    ${z.mode !== "all" ? `
      <div class="row size-controls">
        ${pick("prefer", "Which questions first", z.prefer, [["mix", "Even mix of years"], ["newest", "Newest papers"], ["hardest", "Hardest questions"]], "setSizing({prefer:this.value})")}
        <button class="btn btn-sm" data-key="shuffle" onclick="setSizing({seed:${z.seed + 1}})">${icon("shuffle", 13)} Pick different questions</button>
      </div>
      <label class="check-row"><input data-key="avoid" type="checkbox" ${z.avoid_used ? "checked" : ""} onchange="setSizing({avoid_used:this.checked})" /> Use questions from my earlier sized booklets last</label>` : ""}

    ${chapters.length ? `
      <div class="table-wrap size-table">
        <table class="data-table">
          <thead><tr><th>Chapter</th><th>Asked in the exams</th><th class="num">Installed</th><th class="num">This booklet</th></tr></thead>
          <tbody>
            ${chapters.map((c) => {
              const trend = c.share > 0.01 && c.recent / c.share >= 1.35 ? "more lately" : c.share > 0.02 && c.recent / c.share <= 0.65 ? "less lately" : "";
              return `
              <tr>
                <td>${esc(c.name)}</td>
                <td title="${pct(c.share)} of the marks; in ${c.asked_in} of ${c.papers} papers">
                  <div class="size-bar"><span style="width:${Math.max(2, Math.round((c.share / top) * 100))}%"></span></div>
                  <span class="mono">${pct(c.share)}</span> <span class="muted">${c.asked_in} of ${c.papers} papers${trend ? `, ${trend}` : ""}</span>
                </td>
                <td class="num mono muted">${c.library_pages} p</td>
                <td class="num mono">
                  ${z.mode === "custom"
                    ? `<input class="input mono size-input" data-key="ch-${esc(c.name)}" aria-label="Pages for ${esc(c.name)}" type="number" min="0" max="500" value="${z.pages[c.name] ?? c.pages}" onchange="setChapterPages(${jsArg(c.name)},this.value)" /><div class="muted">${c.pages} p, ${c.questions} Q</div>`
                    : `<strong>${c.pages} p</strong> <span class="muted">${c.questions} Q</span>`}
                </td>
              </tr>`;
            }).join("")}
          </tbody>
        </table>
      </div>
      ${p.notes.map((n) => `<div style="font-size:12.5px;color:var(--warn)">${esc(n)}</div>`).join("")}
      <div class="muted" style="font-size:12px">Read ${p.exam.papers} installed papers from ${p.exam.sessions} exam sessions${p.exam.years ? ` (${p.exam.years[0]}–${p.exam.years[1]})` : ""}. The percentage is the chapter's part of the marks.</div>` : ""}`;
}

function updateBuildSummaryDom() {
  const ck = S.build.check;
  if (!ck) return;
  const el = $("build-action-bar");
  if (el) el.innerHTML = renderBuildActionBarHtml();
  updateSizeDom();
  updateLiveA4Dom();
}

function renderBuildActionBarHtml() {
  const ck = S.build.check || {};
  const s = S.build.settings;
  const ov = S.overview;
  const building = S.jobs.build && S.jobs.build.running;
  const fetching = S.jobs.papers && S.jobs.papers.running;
  const missSize = ck.missing_kb >= 1024 ? `${Math.round(ck.missing_kb / 1024)} MB` : `${Math.round(ck.missing_kb || 0)} KB`;

  return `
    <div class="stack-sm">
      <div class="row-between">
        <div class="row">
          <button class="btn btn-primary" ${ck.why_not || building ? "disabled" : ""} onclick="runBuildJob(false)">
            ${icon("book", 14)} Build booklet and mark scheme
          </button>
          ${ck.why_not
            ? `<span style="color:var(--warn);font-size:13px">${esc(ck.why_not)}</span>`
            : `<span class="muted" style="font-size:13px"><strong style="color:var(--ink)">${ck.n_match}</strong> questions match${ck.lib_years && (ck.lib_years[0] < s.years[0] || ck.lib_years[1] > s.years[1]) ? ` (library has ${ck.lib_years[0]}–${ck.lib_years[1]})` : ""}.</span>`}
        </div>
      </div>
      ${ck.missing_todo > 0 ? `
        <div class="alert alert-info">
          <span><strong>${ck.missing_todo}</strong> ${esc(ov.category_labels[s.category] || s.category)} files for ${s.years[0]}–${s.years[1]} are not downloaded yet (about <strong>${missSize}</strong>).</span>
          <button class="btn btn-sm ${!ck.n_cat || !ck.n_match ? "btn-primary" : ""}" ${building || fetching ? "disabled" : ""} onclick="runBuildJob(true)">
            ${icon("download", 13)} Download them and build
          </button>
        </div>` : ""}
    </div>`;
}

function renderBuild() {
  const ov = S.overview;
  const bd = S.build.data;
  const s = S.build.settings;
  const ck = S.build.check || {};
  const paperWord = ov.profile.paper_word?.[s.category] || s.category;
  const isMcqCat = ov.mcq_categories.includes(s.category);

  $("view").innerHTML = `
    <div class="view-wide">
      <div class="row-between">
        <div>
          <h2 class="serif" style="margin:0;font-size:22px">Build booklets</h2>
          <p class="page-lead">Configure content and print typography on the left; your A4 specimen updates live on the right.</p>
        </div>
        <div class="row">
          <span class="tag tag-accent tabular">${ck.n_match ?? 0} questions match</span>
          <button class="btn btn-primary btn-sm" ${ck.why_not || (S.jobs.build && S.jobs.build.running) ? "disabled" : ""} onclick="runBuildJob(false)">
            ${icon("book", 13)} Build booklet
          </button>
        </div>
      </div>

      <div data-job-slot="build">${renderJobPanelHtml("build")}</div>

      <div class="split-build">
        <!-- Left Column: Content, Look, Cover & QR Controls -->
        <div class="stack">
          <!-- Content & Scope -->
          <section class="card stack">
            <h3 class="card-title">What goes in</h3>
            ${bd.by_unit ? `
              <div class="field">
                <span class="field-label">Booklet</span>
                <div class="seg">
                  ${bd.units_order.map((u) => `<button class="${s.unit_sel === u ? "active" : ""}" onclick="setBuild('unit_sel',${jsArg(u)},true)">${esc(u)}</button>`).join("")}
                </div>
              </div>` : `
              <div class="field">
                <span class="field-label">Paper type</span>
                <div class="pills">
                  ${ov.categories.map((c) => `
                    <button class="pill ${s.category === c ? "selected" : ""}" onclick="setBuild('category','${c}',true)">
                      ${esc(ov.category_labels[c] || c)} <span class="mono muted">(${bd.cat_counts[c] || 0})</span>
                    </button>`).join("")}
                </div>
              </div>
              <div class="grid-2">
                <div class="field">
                  <span class="field-label">Chapters grouping</span>
                  <select class="select" onchange="setBuild('grouping',this.value,true)">
                    ${bd.schemes.map((g) => `<option value="${g.key}" ${s.grouping === g.key ? "selected" : ""}>${esc(g.name)}</option>`).join("")}
                  </select>
                </div>
                <div class="field">
                  <span class="field-label">Years (${ov.yr_min}–${ov.yr_max})</span>
                  <div class="row">
                    <input class="input mono" style="width:92px" type="number" min="${ov.yr_min}" max="${ov.yr_max}" value="${s.years[0]}" onchange="setBuildYear(0,this.value)" />
                    <span class="muted">to</span>
                    <input class="input mono" style="width:92px" type="number" min="${ov.yr_min}" max="${ov.yr_max}" value="${s.years[1]}" onchange="setBuildYear(1,this.value)" />
                  </div>
                </div>
              </div>`}

            <div class="field">
              <span class="field-label">Sessions</span>
              <div class="pills">
                ${ov.sessions.map((ss) => `<button class="pill ${s.sessions.includes(ss) ? "selected" : ""}" onclick="toggleBuildSession('${ss}')">${esc(ov.session_names[ss])}</button>`).join("")}
              </div>
            </div>

            ${(ck.chapters || []).length ? `
              <details class="fold">
                <summary>Pick specific chapters (${s.picked_topics.length ? `${s.picked_topics.length} picked` : `All ${ck.chapters.length} chapters`})</summary>
                <div class="fold-body stack-sm">
                  <div class="row-between">
                    <span class="muted" style="font-size:12px">Leave empty to include all chapters in order.</span>
                    ${s.picked_topics.length ? `<button class="btn btn-ghost btn-sm" onclick="setBuild('picked_topics',[],true)">Use all chapters</button>` : ""}
                  </div>
                  <div class="pills">
                    ${ck.chapters.map((ch) => `
                      <button class="pill ${s.picked_topics.includes(ch.name) ? "selected" : ""}" onclick="toggleBuildTopic(${jsArg(ch.name)})">${esc(ch.name)}</button>`).join("")}
                  </div>
                </div>
              </details>` : ""}

            ${ck.chapters_off?.length ? `<div class="muted" style="font-size:12px">${ck.chapters_off.length} topic(s) switched off on Topics: ${esc(ck.chapters_off.join(", "))}</div>` : ""}
            ${ck.n_pending ? `<div style="font-size:12.5px;color:var(--warn)">${ck.n_pending} paper(s) not prepared yet — <a href="#/${S.subject}/papers" style="color:inherit;font-weight:600">prepare on Get papers</a>.</div>` : ""}
            ${ck.n_unclassified ? `<div style="font-size:12.5px;color:var(--warn)">${ck.n_unclassified} unclassified question(s) — <a href="javascript:void(0)" onclick="goSubject('${S.subject}','review',{tab:'questions',topic:'Unclassified'})" style="color:inherit;font-weight:600">fix on Review</a>.</div>` : ""}

            <div class="stack-sm" style="padding-top:6px;border-top:1px solid var(--border)">
              <label class="check-row"><input type="checkbox" ${s.dups ? "checked" : ""} onchange="setBuild('dups',this.checked,false)" /> Include repeated questions</label>
              <label class="check-row"><input type="checkbox" ${s.require_ms ? "checked" : ""} onchange="setBuild('require_ms',this.checked,false)" /> Leave out questions with no mark scheme</label>
              <label class="check-row"><input type="checkbox" ${s.drop_removed ? "checked" : ""} onchange="setBuild('drop_removed',this.checked,false)" /> Handle content removed from the syllabus</label>
            </div>
          </section>

          <section id="size-card" class="card stack">${renderSizeCardHtml()}</section>

          <!-- Look, Cover & QR -->
          <section class="card stack">
            <h3 class="card-title">How the booklet looks</h3>
            <div class="field">
              <span class="field-label">Booklet title</span>
              <input class="input" value="${esc(s.title)}" oninput="setBuild('title',this.value,false)" />
            </div>
            <div class="grid-2">
              <div class="field">
                <span class="field-label">Name on cover and footer</span>
                <input class="input" value="${esc(s.author)}" placeholder="Leave empty for no name" oninput="setBuild('author',this.value,false)" />
              </div>
              <div class="field">
                <span class="field-label">Watermark text</span>
                <input class="input" value="${esc(s.wm)}" placeholder="Leave empty for no watermark" oninput="setBuild('wm',this.value,false)" />
              </div>
            </div>
            <div class="field">
              <div class="row-between">
                <span class="field-label">Watermark strength</span>
                <span id="wm-op-val" class="mono" style="font-size:12.5px">${Math.round(Number(s.op) * 100)}%</span>
              </div>
              <input type="range" min="0.03" max="0.30" step="0.01" value="${s.op}" oninput="setBuild('op',parseFloat(this.value),false)" />
            </div>
            <div class="grid-2">
              <label class="check-row"><input type="checkbox" ${s.newpage ? "checked" : ""} onchange="setBuild('newpage',this.checked,false)" /> Start each topic on a new page</label>
              <label class="check-row"><input type="checkbox" ${s.dividers ? "checked" : ""} onchange="setBuild('dividers',this.checked,false)" /> Topic divider pages</label>
              <label class="check-row"><input type="checkbox" ${s.per_topic ? "checked" : ""} onchange="setBuild('per_topic',this.checked,false)" /> Restart numbering per topic</label>
              <label class="check-row"><input type="checkbox" ${s.show_also ? "checked" : ""} onchange="setBuild('show_also',this.checked,false)" /> Show "Also needs" titles</label>
              ${bd.has_periodic ? `<label class="check-row"><input type="checkbox" ${s.periodic ? "checked" : ""} onchange="setBuild('periodic',this.checked,false)" /> Periodic Table on the last page</label>` : ""}
            </div>

            <div class="field" style="padding-top:8px;border-top:1px solid var(--border)">
              <span class="field-label">Cover</span>
              <div class="seg">
                ${["None", "Plain (title and name)", "My picture"].map((cs) => `
                  <button class="${s.cover_style === cs ? "active" : ""}" onclick="S.build.previewPage='cover';setBuild('cover_style',${jsArg(cs)},true)">${cs}</button>`).join("")}
              </div>
              ${s.cover_style === "My picture" ? `
                <div class="card card-tight stack-sm" style="margin-top:8px;background:var(--surface-2)">
                  ${ck.cover?.exists ? `
                    <div class="row-between">
                      <span style="font-size:12.5px">
                        <strong>${ck.cover.own ? `Cover for ${esc(paperWord)}` : "Shared cover"}</strong> · ${ck.cover.cmyk ? "CMYK print-ready" : "Converts to CMYK"}${ck.cover.dpi ? ` · ${ck.cover.dpi} dpi on A4` : ""}
                      </span>
                      <button class="btn btn-sm btn-danger" onclick="removeCover()">${icon("trash", 12)} Remove</button>
                    </div>` : `<span class="muted" style="font-size:12.5px">Upload PNG, JPG, WebP, TIFF or PDF (A4 portrait, 300 dpi = 2480 × 3508 px).</span>`}
                  <input type="file" accept=".png,.jpg,.jpeg,.webp,.tif,.tiff,.bmp,.pdf" onchange="uploadCover(this)" />
                </div>` : ""}
            </div>

            <div class="field" style="padding-top:8px;border-top:1px solid var(--border)">
              <span class="field-label">QR codes to mark scheme</span>
              <div class="seg">
                ${[
                  ["off", "No QR"],
                  ["online", `Mark scheme on ${bd.site}`],
                  ["link", "Your uploaded images"],
                  ...(ov.has_mcq ? [["text", "Answer inside QR (MCQ offline)"]] : []),
                ].map(([v, lbl]) => `
                  <button class="${s.qr_mode === v ? "active" : ""}" onclick="S.build.previewPage='question';setBuild('qr_mode','${v}',true)">${esc(lbl)}</button>`).join("")}
              </div>
              ${s.qr_mode === "online" && ck.sample_qr ? `<div class="muted" style="font-size:12.5px;margin-top:4px">Try one: <a href="${esc(ck.sample_qr.url)}" target="_blank" rel="noopener" style="color:var(--accent)">${esc(ck.sample_qr.label)}</a></div>` : ""}
              ${s.qr_mode === "link" ? `
                <input class="input" style="margin-top:6px" placeholder="${esc(ov.profile.qr_placeholder)}" value="${esc(s.qr_url)}" oninput="setBuild('qr_url',this.value,false)" />
                <div class="muted" style="font-size:12px">Upload the generated <code>…_QR_markschemes</code> folder to this URL.</div>` : ""}
              ${s.qr_mode === "text" && !isMcqCat ? `<div style="color:var(--warn);font-size:12.5px;margin-top:4px">Answer-inside-QR only works for multiple choice papers.</div>` : ""}
            </div>
          </section>

          <section id="build-action-bar" class="card card-tight">${renderBuildActionBarHtml()}</section>
        </div>

        <!-- Right Column: Sticky Live A4 Booklet Proof Bench -->
        <aside class="proof-bench">
          <div class="row-between" style="margin-bottom:12px">
            <div class="seg">
              ${[["cover", "Cover"], ["contents", "Contents"], ["question", "Question page"]].map(([p, lbl]) => `
                <button class="${S.build.previewPage === p ? "active" : ""}" onclick="S.build.previewPage='${p}';renderBuild()">${lbl}</button>`).join("")}
            </div>
            <span class="mono muted" style="font-size:12px">Live A4 proof</span>
          </div>
          <div id="live-a4-sheet" class="a4-sheet">${renderA4SheetHtml()}</div>
        </aside>
      </div>
    </div>`;
}

function setBuildYear(idx, val) {
  const n = Math.min(S.overview.yr_max, Math.max(S.overview.yr_min, parseInt(val, 10) || S.overview.yr_min));
  S.build.settings.years[idx] = n;
  if (S.build.settings.years[0] > S.build.settings.years[1]) S.build.settings.years.sort((a, b) => a - b);
  scheduleBuildCheck(true);
}
function toggleBuildSession(ss) {
  const arr = S.build.settings.sessions;
  const i = arr.indexOf(ss);
  if (i >= 0) arr.splice(i, 1); else arr.push(ss);
  renderBuild();
  scheduleBuildCheck(true);
}
function toggleBuildTopic(ch) {
  const arr = S.build.settings.picked_topics;
  const i = arr.indexOf(ch);
  if (i >= 0) arr.splice(i, 1); else arr.push(ch);
  renderBuild();
  scheduleBuildCheck(true);
}
async function uploadCover(input) {
  const f = input.files?.[0];
  if (!f) return;
  try {
    const buf = await f.arrayBuffer();
    const res = await fetch(`/api/s/${S.subject}/build/cover?category=${encodeURIComponent(S.build.settings.category)}`, {
      method: "POST",
      body: buf,
    });
    const j = await res.json();
    if (!res.ok) throw new Error(j.error || "Upload failed");
    S.build.coverVersion += 1;
    S.build.previewPage = "cover";
    toast("Cover converted to print-ready CMYK");
    await scheduleBuildCheck(true);
    renderBuild();
  } catch (e) {
    toast(e.message, true);
  }
}
async function removeCover() {
  await sapi(`build/cover?category=${encodeURIComponent(S.build.settings.category)}`, { method: "DELETE" });
  S.build.coverVersion += 1;
  toast("Cover removed");
  await scheduleBuildCheck(true);
  renderBuild();
}
async function runBuildJob(fetchMissing) {
  try {
    const res = await postJson("build/run", { settings: S.build.settings, fetch_missing: fetchMissing });
    S.jobs.build = res.job;
    ensureJobPolling();
    renderBuild();
  } catch (e) {
    toast(e.message, true);
  }
}

// ------------------------------------------------------------------ VIEW 4: REVIEW (Booklet Preview + Keyboard Rapid Triage + Grid)
async function loadReview() {
  if (S.review.tab === "booklet") {
    const q = new URLSearchParams({ which: S.review.which, page: String(S.review.bookletPage) });
    if (S.review.bookletName) q.set("name", S.review.bookletName);
    S.review.bookletData = await sapi(`review/booklet?${q}`);
    if (!S.review.bookletData.empty) S.review.bookletPage = S.review.bookletData.page;
  } else {
    const f = S.review.qFilter;
    const q = new URLSearchParams({
      topic: f.topic, paper: f.paper, show: f.show, search: f.search,
      page: String(f.page), per: String(S.review.layout === "grid" ? 36 : 20),
    });
    if (f.category) q.set("category", f.category);
    S.review.qData = await sapi(`review/questions?${q}`);
    if (!S.review.qData.empty) {
      f.category = S.review.qData.category;
      f.page = S.review.qData.page;
      const items = S.review.qData.items;
      if (!items.some((x) => x.uid === S.review.selectedUid)) {
        S.review.selectedUid = items[0]?.uid || null;
      }
    }
  }
  renderReview();
}

function renderReview() {
  const rv = S.review;
  const ov = S.overview;
  let body = "";

  if (rv.tab === "booklet") {
    const bd = rv.bookletData;
    const building = S.jobs.build && S.jobs.build.running;
    if (!bd || bd.empty) {
      body = `
        <div class="card stack-sm">
          <div class="alert alert-info">No booklet built yet. Configure and build one on step 3 to inspect it page by page here.</div>
          <div><button class="btn btn-primary btn-sm" onclick="goSubject('${S.subject}','build')">Go to Build</button></div>
        </div>`;
    } else {
      const imgUrl = `/api/s/${S.subject}/review/booklet_page.png?file=${encodeURIComponent(bd.file)}&page=${bd.page - 1}&mtime=${bd.mtime}`;
      body = `
        <div data-job-slot="build">${renderJobPanelHtml("build")}</div>
        ${bd.is_older ? `
          <div class="alert alert-info">
            <span>Showing an older booklet from History: <strong>${esc(bd.qp)}</strong></span>
            <button class="btn btn-sm" onclick="S.review.bookletName=null;S.review.bookletPage=1;loadReview()">Show the newest</button>
          </div>` : ""}
        ${bd.changed?.length ? `
          <div class="alert alert-warn">
            <span>Build settings changed since this booklet was made (${esc(bd.changed.join(", "))}).</span>
            <div class="row">
              <button class="btn btn-primary btn-sm" ${building ? "disabled" : ""} onclick="rebuildFromReview(true)">${icon("refresh", 13)} Rebuild with new settings</button>
              <a class="btn btn-sm" href="/api/s/${S.subject}/history/download?file=${encodeURIComponent(bd.qp)}">${icon("download", 13)} Questions</a>
              <a class="btn btn-sm" href="/api/s/${S.subject}/history/download?file=${encodeURIComponent(bd.ms)}">${icon("download", 13)} Mark scheme</a>
            </div>
          </div>` : `
          <div class="card card-tight row-between">
            <span style="font-size:13px"><strong>${esc(bd.qp)}</strong> — ${bd.questions} questions in ${bd.topics_count} topics. Fixes appear after you rebuild.</span>
            <div class="row">
              <button class="btn btn-sm" ${building ? "disabled" : ""} onclick="rebuildFromReview(false)">${icon("refresh", 13)} Rebuild with my fixes</button>
              <a class="btn btn-sm" href="/api/s/${S.subject}/history/download?file=${encodeURIComponent(bd.qp)}">${icon("download", 13)} Questions</a>
              <a class="btn btn-sm" href="/api/s/${S.subject}/history/download?file=${encodeURIComponent(bd.ms)}">${icon("download", 13)} Mark scheme</a>
            </div>
          </div>`}

        <div class="row-between">
          <div class="row">
            <div class="seg">
              ${["Questions", "Mark scheme"].map((w) => `<button class="${rv.which === w ? "active" : ""}" onclick="S.review.which='${w}';S.review.bookletPage=1;loadReview()">${w}</button>`).join("")}
            </div>
            <button class="btn btn-sm" ${bd.page <= 1 ? "disabled" : ""} onclick="S.review.bookletPage=${bd.page - 1};loadReview()">${icon("chevL", 14)}</button>
            <input class="input mono" style="width:76px;text-align:center" type="number" min="1" max="${bd.n_pages}" value="${bd.page}"
              onchange="S.review.bookletPage=Math.max(1,Math.min(${bd.n_pages},parseInt(this.value,10)||1));loadReview()" />
            <span class="muted mono" style="font-size:12.5px">/ ${bd.n_pages}</span>
            <button class="btn btn-sm" ${bd.page >= bd.n_pages ? "disabled" : ""} onclick="S.review.bookletPage=${bd.page + 1};loadReview()">${icon("chevR", 14)}</button>
          </div>
          <select class="select" style="width:280px" onchange="if(this.value){S.review.bookletPage=parseInt(this.value,10);loadReview()}">
            <option value="">Jump to a chapter…</option>
            ${bd.chapters.map((ch) => `<option value="${ch.page}">${esc(ch.name)} (p. ${ch.page})</option>`).join("")}
          </select>
        </div>

        <div class="split-preview">
          <div class="pdf-stage">
            <img class="pdf-img" src="${imgUrl}" alt="Booklet page ${bd.page}" />
          </div>
          <div class="stack">
            ${!bd.on_page.length
              ? `<div class="card card-tight muted" style="font-size:13px">No question starts or ends on this page (cover, contents, divider page, or continuation).</div>`
              : bd.on_page.map((q) => `
                <div class="card card-tight stack-sm">
                  <div class="row-between">
                    <strong class="mono" style="color:var(--accent)">${esc(q.code)} · Q${q.qnum}</strong>
                    ${q.topic_manual ? `<span class="tag tag-ok">Checked</span>` : ""}
                  </div>
                  <select class="select" onchange="updateQuestion('${q.uid}',{topic:this.value})">
                    ${q.topics.map((t) => `<option value="${esc(t)}" ${q.topic === t ? "selected" : ""}>${esc(t)}</option>`).join("")}
                  </select>
                  <div class="row">
                    <label class="check-row"><input type="checkbox" ${q.topic_manual ? "checked" : ""} onchange="updateQuestion('${q.uid}',{topic_manual:this.checked})" /> Checked</label>
                    <label class="check-row"><input type="checkbox" ${q.excluded ? "checked" : ""} onchange="updateQuestion('${q.uid}',{excluded:this.checked})" /> Leave out</label>
                  </div>
                  ${q.dup_of ? `<div class="muted" style="font-size:12px">Repeat of an earlier question.</div>` : ""}
                </div>`).join("")}
          </div>
        </div>`;
    }
  } else {
    // Question Triage Workbench (3-pane keyboard) OR Grid (chapter check)
    const qd = rv.qData;
    const f = rv.qFilter;
    if (!qd || qd.empty) {
      body = `
        <div class="card stack-sm">
          <div class="alert alert-info">No questions in this subject yet. Download and prepare papers first.</div>
          <div><button class="btn btn-primary btn-sm" onclick="goSubject('${S.subject}','papers')">Go to Get papers</button></div>
        </div>`;
    } else {
      const items = qd.items;
      const cur = items.find((x) => x.uid === rv.selectedUid) || items[0] || null;
      const showOpts = [
        "All", "Suspicious first (not yet checked)", "Low confidence (<0.3)", "Not yet checked",
        "Multi-topic only", "Removed from syllabus", "Duplicates only", "Excluded only", "Hide duplicates",
      ];

      body = `
        <!-- Re-sort & Duplicate Tools Fold -->
        <details class="fold">
          <summary>Re-sort unchecked questions &amp; find repeats</summary>
          <div class="fold-body stack">
            <div class="row-between">
              <span class="muted" style="font-size:13px">Re-sorts all unchecked questions using the ones you marked as Checked as examples.</span>
              <button class="btn btn-sm btn-primary" onclick="runResort()">Re-sort unchecked questions</button>
            </div>
            <div class="row" style="padding-top:10px;border-top:1px solid var(--border);align-items:flex-end">
              <div class="field" style="width:210px">
                <span class="field-label">Repeat strictness (theory): <span class="mono">${rv.thTheory.toFixed(2)}</span></span>
                <input type="range" min="0.60" max="0.98" step="0.01" value="${rv.thTheory}" oninput="S.review.thTheory=parseFloat(this.value);renderReview()" />
              </div>
              ${ov.has_mcq ? `
                <div class="field" style="width:210px">
                  <span class="field-label">Repeat strictness (MCQ): <span class="mono">${rv.thMcq.toFixed(2)}</span></span>
                  <input type="range" min="0.60" max="0.98" step="0.01" value="${rv.thMcq}" oninput="S.review.thMcq=parseFloat(this.value);renderReview()" />
                </div>` : ""}
              <button class="btn btn-sm" onclick="runDuplicates()">Find repeated questions</button>
            </div>
          </div>
        </details>

        <!-- Filter & Layout Bar -->
        <div class="card card-tight stack-sm">
          <div class="row-between">
            <div class="pills">
              ${ov.categories.filter((c) => qd.cat_counts[c]).map((c) => `
                <button class="pill ${f.category === c ? "selected" : ""}" onclick="S.review.qFilter.category='${c}';S.review.qFilter.topic='(all)';S.review.qFilter.paper='(all)';S.review.qFilter.page=1;loadReview()">
                  ${esc((ov.category_labels[c] || c).split(" (")[0])} <span class="mono muted">${qd.cat_counts[c]}</span>
                </button>`).join("")}
            </div>
            <div class="seg">
              <button class="${rv.layout === "triage" ? "active" : ""}" onclick="S.review.layout='triage';S.review.qFilter.page=1;loadReview()">Triage desk</button>
              <button class="${rv.layout === "grid" ? "active" : ""}" onclick="S.review.layout='grid';S.review.qFilter.page=1;loadReview()">Grid (chapter check)</button>
            </div>
          </div>
          <div class="grid-4">
            <select class="select" onchange="S.review.qFilter.topic=this.value;S.review.qFilter.page=1;loadReview()">
              <option value="(all)" ${f.topic === "(all)" ? "selected" : ""}>All topics</option>
              ${qd.topics.map((t) => `<option value="${esc(t)}" ${f.topic === t ? "selected" : ""}>${esc(t)}</option>`).join("")}
              <option value="${esc(qd.unclassified_label)}" ${f.topic === qd.unclassified_label ? "selected" : ""}>${esc(qd.unclassified_label)}</option>
            </select>
            <select class="select mono" onchange="S.review.qFilter.paper=this.value;S.review.qFilter.page=1;loadReview()">
              <option value="(all)" ${f.paper === "(all)" ? "selected" : ""}>All papers</option>
              ${qd.papers.map((p) => `<option value="${esc(p)}" ${f.paper === p ? "selected" : ""}>${esc(p)}</option>`).join("")}
            </select>
            <select class="select" onchange="S.review.qFilter.show=this.value;S.review.qFilter.page=1;loadReview()">
              ${showOpts.map((o) => `<option value="${esc(o)}" ${f.show === o ? "selected" : ""}>${esc(o)}</option>`).join("")}
            </select>
            <input class="input" placeholder="Search question text…" value="${esc(f.search)}"
              onchange="S.review.qFilter.search=this.value;S.review.qFilter.page=1;loadReview()" />
          </div>
          <div class="row-between" style="font-size:12.5px">
            <span class="muted tabular"><strong>${qd.total}</strong> questions match (${qd.cat_checked} / ${qd.cat_total} checked in this paper type)</span>
            <div class="row">
              <button class="btn btn-sm" ${qd.page <= 1 ? "disabled" : ""} onclick="S.review.qFilter.page=${qd.page - 1};loadReview()">${icon("chevL", 13)}</button>
              <span class="mono">Page ${qd.page} / ${qd.pages_n}</span>
              <button class="btn btn-sm" ${qd.page >= qd.pages_n ? "disabled" : ""} onclick="S.review.qFilter.page=${qd.page + 1};loadReview()">${icon("chevR", 13)}</button>
            </div>
          </div>
        </div>

        ${rv.layout === "grid" ? `
          ${items.length ? `
            <div class="row-between">
              <span class="muted" style="font-size:12.5px">Scan a chapter for the odd question out, fix it, then confirm the rest in one click.</span>
              <button class="btn btn-primary btn-sm" onclick="markPageChecked()">${icon("check", 13)} Mark all ${items.length} on this page as checked</button>
            </div>
            <div class="grid-3">
              ${items.map((r) => {
                const opts = qd.topics.includes(r.topic) ? qd.topics : [...qd.topics, r.topic];
                const seg = r.segs[0];
                const crop = seg ? `/api/s/${S.subject}/review/crop.png?src=${encodeURIComponent(r.src)}&pno=${seg[0]}&x0=${seg[1]}&y0=${seg[2]}&x1=${seg[3]}&y1=${seg[4]}&zoom=0.95` : "";
                return `
                  <div class="card card-tight stack-sm">
                    <div class="row-between">
                      <strong class="mono" style="color:var(--accent);font-size:12.5px">${esc(r.code)} · Q${r.qnum}</strong>
                      ${r.topic_manual ? `<span class="tag tag-ok">Checked</span>` : `<span class="mono muted" style="font-size:12px">${Math.round(r.confidence * 100)}%</span>`}
                    </div>
                    ${crop ? `<div class="crop-frame" style="padding:6px"><img src="${crop}" loading="lazy" alt="${esc(r.code)} Q${r.qnum}" /></div>` : ""}
                    ${r.segs.length > 1 ? `<div class="muted" style="font-size:12px">+ ${r.segs.length - 1} more page(s)</div>` : ""}
                    ${r.why.length ? `<div style="color:var(--warn);font-size:12px">${esc(r.why.join("; "))}</div>` : ""}
                    <select class="select" onchange="updateQuestion('${r.uid}',{topic:this.value})">
                      ${opts.map((t) => `<option value="${esc(t)}" ${r.topic === t ? "selected" : ""}>${esc(t)}</option>`).join("")}
                    </select>
                  </div>`;
              }).join("")}
            </div>` : `<div class="card muted">No questions match the current filters.</div>`}
        ` : `
          <!-- 3-Pane Keyboard Triage Workbench -->
          ${!cur ? `<div class="card muted">No questions match the current filters.</div>` : (() => {
            const opts = qd.topics.includes(cur.topic) ? qd.topics : [...qd.topics, cur.topic];
            const alsoOpts = qd.topics.filter((t) => t !== cur.topic);
            return `
            <div class="split-triage">
              <!-- Pane 1: Queue -->
              <div class="triage-queue">
                <div class="row-between" style="padding:10px 12px;border-bottom:1px solid var(--border);background:var(--surface-2)">
                  <span style="font-size:12.5px;font-weight:600">Queue (${items.length})</span>
                  <span class="muted" style="font-size:12px"><span class="kbd">J</span> <span class="kbd">K</span></span>
                </div>
                <div class="triage-list">
                  ${items.map((it) => `
                    <button class="triage-row ${it.uid === cur.uid ? "active" : ""}" onclick="S.review.selectedUid='${it.uid}';renderReview()">
                      <div class="row-between" style="width:100%">
                        <span class="mono" style="font-weight:600;font-size:12.5px">${esc(it.code)} Q${it.qnum}</span>
                        ${it.topic_manual
                          ? `<span style="color:var(--ok);font-size:12px;font-weight:600">Checked</span>`
                          : `<span class="mono" style="font-size:12px;color:${it.confidence < 0.3 ? "var(--warn)" : "var(--muted)"}">${Math.round(it.confidence * 100)}%</span>`}
                      </div>
                      <span class="muted" style="font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;width:100%">${esc(it.topic)}</span>
                    </button>`).join("")}
                </div>
              </div>

              <!-- Pane 2: Question + Mark Scheme Proof -->
              <div class="pdf-stage" style="align-items:stretch">
                <div class="row-between">
                  <div class="row">
                    <span class="tag mono" style="color:var(--ink)">${esc(cur.code)} · Q${cur.qnum}</span>
                    ${cur.is_mcq ? `<span class="tag tag-accent">Answer: <strong>${esc(cur.ms_answer || "—")}</strong></span>` : ""}
                    ${cur.excluded ? `<span class="tag tag-danger">Excluded</span>` : ""}
                  </div>
                  ${!cur.is_mcq ? `<button class="btn btn-sm" onclick="S.review.showMs=!S.review.showMs;renderReview()">${rv.showMs ? "Hide mark scheme" : "Show mark scheme"} <span class="kbd">M</span></button>` : ""}
                </div>

                ${cur.why.length ? `<div class="alert alert-warn"><span>Suspicious: ${esc(cur.why.join("; "))}</span></div>` : ""}
                ${cur.removed && Object.keys(cur.removed).length ? `
                  <div class="alert ${cur.removed.all ? "alert-danger" : "alert-warn"}">
                    <span>${cur.removed.all
                      ? `Not in current syllabus (${esc((cur.removed.names || []).join(", "))}) — left out of booklets`
                      : `Part ${esc((cur.removed.parts || []).map((x) => "(" + x + ")").join(", "))} not in current syllabus (${esc((cur.removed.names || []).join(", "))})`}</span>
                    <label class="check-row" style="white-space:nowrap">
                      <input type="checkbox" ${cur.removed_keep ? "checked" : ""} onchange="updateQuestion('${cur.uid}',{removed_keep:this.checked})" />
                      ${cur.removed.all ? "Keep anyway" : "No skip note"}
                    </label>
                  </div>` : ""}
                ${cur.dup_of ? `
                  <div class="alert alert-warn">
                    <span>Repeat of <strong>${esc(cur.dup_of_label)}</strong></span>
                    <label class="check-row"><input type="checkbox" ${cur.dup_keep ? "checked" : ""} onchange="updateQuestion('${cur.uid}',{dup_keep:this.checked})" /> Keep anyway</label>
                  </div>` : ""}

                <div class="crop-frame">
                  ${cur.segs.map((sg) => `<img src="/api/s/${S.subject}/review/crop.png?src=${encodeURIComponent(cur.src)}&pno=${sg[0]}&x0=${sg[1]}&y0=${sg[2]}&x1=${sg[3]}&y1=${sg[4]}&zoom=1.5" alt="Question crop" />`).join("")}
                </div>

                ${!cur.is_mcq && rv.showMs ? `
                  <div class="card card-tight stack-sm">
                    <strong style="font-size:12.5px">Matched mark scheme</strong>
                    ${cur.ms_segs?.length
                      ? `<div class="crop-frame">${cur.ms_segs.map((sg) => `<img src="/api/s/${S.subject}/review/crop.png?src=${encodeURIComponent(cur.ms_src)}&pno=${sg[0]}&x0=${sg[1]}&y0=${sg[2]}&x1=${sg[3]}&y1=${sg[4]}&zoom=1.45" alt="Mark scheme" />`).join("")}</div>`
                      : `<span class="muted" style="font-size:12.5px">Not matched automatically.</span>`}
                  </div>` : ""}
              </div>

              <!-- Pane 3: Inspector & Quick Topic Assigner -->
              <div class="card card-tight stack">
                <div class="row-between">
                  <strong style="font-size:13.5px">Classification</strong>
                  <span class="tag ${cur.confidence < 0.3 ? "tag-warn" : "tag-ok"} mono">${Math.round(cur.confidence * 100)}%</span>
                </div>
                <div class="muted" style="font-size:12px">Auto-suggested: ${esc(cur.topic_auto || "—")}</div>

                <div class="field">
                  <span class="field-label">Topic</span>
                  <select class="select" onchange="updateQuestion('${cur.uid}',{topic:this.value})">
                    ${opts.map((t) => `<option value="${esc(t)}" ${cur.topic === t ? "selected" : ""}>${esc(t)}</option>`).join("")}
                  </select>
                </div>

                <div class="field">
                  <span class="field-label">Quick assign (keys 1–8)</span>
                  <div class="stack-sm" style="gap:4px">
                    ${qd.topics.slice(0, 8).map((t, i) => `
                      <button class="btn btn-sm ${cur.topic === t ? "btn-primary" : ""}" style="justify-content:space-between" onclick="updateQuestion('${cur.uid}',{topic:${jsArg(t)}})">
                        <span style="overflow:hidden;text-overflow:ellipsis">${esc(t)}</span>
                        <span class="mono" style="opacity:.75">${i + 1}</span>
                      </button>`).join("")}
                  </div>
                </div>

                <details class="fold">
                  <summary style="padding:7px 10px;font-size:12.5px">Also needs (${cur.also_topics.length})</summary>
                  <div class="fold-body pills" style="padding:8px;max-height:150px;overflow:auto">
                    ${alsoOpts.map((t) => `
                      <button class="pill ${cur.also_topics.includes(t) ? "selected" : ""}" style="padding:3px 7px;font-size:12px"
                        onclick="toggleAlsoTopic('${cur.uid}', ${jsArg(t)})">${esc(t)}</button>`).join("")}
                  </div>
                </details>

                ${cur.also_in ? `<div class="muted" style="font-size:12px">Also appears in: ${esc(cur.also_in)}</div>` : ""}

                <div class="stack-sm" style="padding-top:8px;border-top:1px solid var(--border)">
                  <button class="btn ${cur.topic_manual ? "btn-ok" : "btn-primary"}" onclick="confirmAndNext('${cur.uid}')">
                    ${icon("check", 14)} ${cur.topic_manual ? "Verified (next)" : "Confirm & next"} <span class="kbd" style="background:rgba(0,0,0,.18);color:inherit;border-color:transparent">C</span>
                  </button>
                  <button class="btn btn-sm ${cur.excluded ? "btn-danger" : ""}" onclick="updateQuestion('${cur.uid}',{excluded:${!cur.excluded}})">
                    ${cur.excluded ? "Restore to booklets" : "Exclude from booklets"} <span class="kbd">X</span>
                  </button>
                </div>
              </div>
            </div>`;
          })()}
        `}`;
    }
  }

  $("view").innerHTML = `
    <div class="view-wide">
      <div class="row-between">
        <h2 class="serif" style="margin:0;font-size:22px">Review &amp; fix</h2>
        <div class="seg">
          <button class="${rv.tab === "booklet" ? "active" : ""}" onclick="S.review.tab='booklet';loadReview()">Booklet preview</button>
          <button class="${rv.tab === "questions" ? "active" : ""}" onclick="S.review.tab='questions';loadReview()">Check questions one by one</button>
        </div>
      </div>
      ${body}
    </div>`;
}

async function rebuildFromReview(useNew) {
  const bd = S.review.bookletData;
  const settings = useNew ? bd.now_settings : bd.used_settings;
  S.review.bookletName = null;
  const res = await postJson("build/run", { rebuild_settings: settings });
  S.jobs.build = res.job;
  ensureJobPolling();
  renderReview();
}

async function updateQuestion(uid, patch) {
  await postJson("review/update", { uid, ...patch });
  await loadReview();
  await refreshOverview();
}

async function confirmAndNext(uid) {
  const items = S.review.qData?.items || [];
  const idx = items.findIndex((x) => x.uid === uid);
  const cur = items[idx];
  const nextVal = !(cur && cur.topic_manual);
  await postJson("review/update", { uid, topic_manual: nextVal });
  if (nextVal && idx >= 0 && idx + 1 < items.length) {
    S.review.selectedUid = items[idx + 1].uid;
  }
  await loadReview();
  await refreshOverview();
}

async function toggleAlsoTopic(uid, topic) {
  const cur = S.review.qData?.items?.find((x) => x.uid === uid);
  if (!cur) return;
  const set = new Set(cur.also_topics || []);
  if (set.has(topic)) set.delete(topic); else set.add(topic);
  await updateQuestion(uid, { also_topics: [...set] });
}

async function markPageChecked() {
  const uids = (S.review.qData?.items || []).map((x) => x.uid);
  if (!uids.length) return;
  await postJson("review/mark_checked_batch", { uids });
  toast(`Marked ${uids.length} questions as checked`);
  await loadReview();
  await refreshOverview();
}

async function runResort() {
  const res = await postJson("review/resort", {});
  toast(res.message);
  await loadReview();
  await refreshOverview();
}

async function runDuplicates() {
  const res = await postJson("review/duplicates", { th_theory: S.review.thTheory, th_mcq: S.review.thMcq });
  toast(res.message);
  await loadReview();
}

// ------------------------------------------------------------------ VIEW 5: CREATE A TEST (Full Syllabus + Difficulty + Thresholds Engine!)
async function loadTest() {
  const d = await sapi("test/state");
  S.test.data = d;
  if (!S.test.years) S.test.years = [...d.years_default];
  if (!S.test.sessions) S.test.sessions = [...S.overview.sessions];
  for (const p of d.papers) {
    if (!S.test.lengths[p.key]) S.test.lengths[p.key] = [p.mcq ? "questions" : "marks", p.marks];
  }
  if (S.test.units.length && S.test.papers.length) {
    await refreshTestPlan();
  } else {
    S.test.plan = null;
    renderTest();
  }
}

async function refreshTestPlan() {
  const t = S.test;
  if (!t.units.length || !t.papers.length) {
    t.plan = null;
    renderTest();
    return;
  }
  t.planLoading = true;
  renderTest();
  try {
    const res = await postJson("test/plan", {
      units: t.units,
      topics: effectiveTestTopics(),
      papers: t.papers,
      years: t.years,
      sessions: t.sessions,
      lengths: t.lengths,
      minutes: t.minutesTouched ? t.minutes : null,
      difficulty: t.difficulty,
      strictness: t.strictness,
      use_thresholds: t.use_thresholds,
      min_part_marks: t.min_part_marks,
      min_question_marks: t.min_question_marks,
      max_question_marks: t.max_question_marks,
      order: t.order,
      mix: t.mix,
      avoid_used: t.avoid_used,
      seed: t.seed,
    });
    t.plan = res;
    if (!t.minutesTouched && res.suggested_minutes) t.minutes = res.suggested_minutes;
    if (!t.titleTouched && res.default_title) t.title = res.default_title;
  } catch (e) {
    toast(e.message, true);
  } finally {
    t.planLoading = false;
    renderTest();
  }
}

function renderTest() {
  const d = S.test.data;
  const t = S.test;
  const ov = S.overview;
  if (!d || !d.papers.length) {
    $("view").innerHTML = `<div class="view-inner"><div class="alert alert-danger">This subject has no paper list for tests yet.</div></div>`;
    return;
  }
  const chosenPapers = d.papers.filter((p) => t.papers.includes(p.key));
  const totalTopics = d.units.reduce((acc, u) => acc + u.topics.length, 0);
  const plan = t.plan;
  const errors = (plan?.issues || []).filter((i) => i.level === "error");
  const warns = (plan?.issues || []).filter((i) => i.level === "warning");
  const infos = (plan?.issues || []).filter((i) => i.level === "info");
  const busy = S.jobs.test && S.jobs.test.running;
  const thBusy = S.jobs.thresholds && S.jobs.thresholds.running;
  const diffMeta = d.difficulty_levels.find((x) => x.key === t.difficulty);

  $("view").innerHTML = `
    <div class="view-inner">
      <div class="stack-sm">
        <h2 class="serif" style="margin:0;font-size:22px">Create a test</h2>
        <p class="page-lead">Pick the topics and modelled exam papers. Every choice is checked against official syllabus rules, chapter purity, and Cambridge/Edexcel grade thresholds.</p>
      </div>

      <div data-job-slot="thresholds">${renderJobPanelHtml("thresholds")}</div>
      <div data-job-slot="test">${renderJobPanelHtml("test")}</div>

      <!-- Step 1 & Step 2 -->
      <div class="grid-2">
        <section class="card stack">
          <div class="row-between">
            <div class="row" style="gap:8px">
              <h3 class="card-title">1  Topics</h3>
              ${t.topics.length ? `<span class="tag tag-accent tabular">${t.topics.length} selected</span>` : ""}
            </div>
            <div class="row" style="gap:4px">
              <button class="btn btn-ghost btn-sm" onclick="selectAllTestTopics()">All topics</button>
              <button class="btn btn-ghost btn-sm" onclick="clearTestTopics()">Clear</button>
            </div>
          </div>
          ${totalTopics > 24 ? `<input class="input" style="padding:6px 10px;font-size:12.5px" placeholder="Filter topics…" value="${esc(t.topicFilter || "")}" oninput="filterTestTopics(this.value)" />` : ""}
          <div class="topic-groups" id="test-topic-groups">
            ${d.units.map((u) => {
              const uTopics = u.topics.map((x) => x.name);
              const selCount = uTopics.filter((tn) => t.topics.includes(tn)).length;
              const allIn = uTopics.length > 0 && selCount === uTopics.length;
              const q = (t.topicFilter || "").trim().toLowerCase();
              const uMatch = !q || u.name.toLowerCase().includes(q);
              const visibleTopics = uMatch ? uTopics : uTopics.filter((tn) => tn.toLowerCase().includes(q));
              const hideGroup = q && !visibleTopics.length;
              return `
                <div class="topic-group" data-unit="${esc(u.name.toLowerCase())}" style="${hideGroup ? "display:none" : ""}">
                  <div class="topic-group-head">
                    <span class="topic-group-title">${esc(u.label)}</span>
                    <button class="topic-group-toggle ${allIn ? "active" : ""}" onclick="toggleTestUnit(${jsArg(u.name)})">${allIn ? "Clear" : (selCount ? `${selCount}/${uTopics.length} · All` : "All")}</button>
                  </div>
                  <div class="pills">
                    ${uTopics.map((tn) => {
                      const hidePill = q && !uMatch && !tn.toLowerCase().includes(q);
                      return `<button class="pill topic-pill ${t.topics.includes(tn) ? "selected" : ""}" data-topic="${esc(tn.toLowerCase())}" style="${hidePill ? "display:none" : ""}" onclick="toggleTestTopic(${jsArg(tn)})">${esc(tn)}</button>`;
                    }).join("")}
                  </div>
                </div>`;
            }).join("")}
          </div>
        </section>

        <section class="card stack">
          <h3 class="card-title">2  Papers &amp; years</h3>
          <div class="pills">
            ${d.papers.map((p) => `
              <button class="pill ${t.papers.includes(p.key) ? "selected-solid" : ""}" ${!t.units.length ? "disabled" : ""} onclick="toggleTestPaper('${p.key}')">${esc(p.label)}</button>`).join("")}
          </div>
          ${!t.units.length
            ? `<span class="muted" style="font-size:12.5px">Pick your topics first to see which papers examine them.</span>`
            : `<div class="stack-sm" style="gap:3px;font-size:12px">
                ${d.papers.map((p) => {
                  const fitNos = d.units.filter((u) => t.units.includes(u.name) && u.papers.includes(p.key)).map((u) => u.no);
                  return `<div class="muted"><strong style="color:var(--ink)">${esc(p.name)}</strong> examines ${fitNos.length ? "unit(s) " + fitNos.join(", ") : `<span style="color:var(--danger)">none of your picked units</span>`}</div>`;
                }).join("")}
              </div>`}

          <div class="grid-2" style="padding-top:6px;border-top:1px solid var(--border)">
            <div class="field">
              <span class="field-label">Past paper years</span>
              <div class="row">
                <input class="input mono" style="width:88px" type="number" min="${d.years_range[0]}" max="${d.years_range[1]}" value="${t.years[0]}" onchange="setTestYear(0,this.value)" />
                <span class="muted">–</span>
                <input class="input mono" style="width:88px" type="number" min="${d.years_range[0]}" max="${d.years_range[1]}" value="${t.years[1]}" onchange="setTestYear(1,this.value)" />
              </div>
            </div>
            <div class="field">
              <span class="field-label">Sessions</span>
              <div class="pills">
                ${ov.sessions.map((ss) => `<button class="pill ${t.sessions.includes(ss) ? "selected" : ""}" style="padding:4px 8px;font-size:12px" onclick="toggleTestSession('${ss}')">${esc(ov.session_names[ss])}</button>`).join("")}
              </div>
            </div>
          </div>
        </section>
      </div>

      <!-- Step 3: Length & Calibration (Difficulty, Precision, Grade Thresholds) -->
      ${chosenPapers.length ? `
        <section class="card stack">
          <h3 class="card-title">3  Length, difficulty &amp; chapter precision</h3>
          <div class="row" style="align-items:flex-end;gap:16px">
            ${chosenPapers.map((p) => {
              const [mode, n] = t.lengths[p.key] || [p.mcq ? "questions" : "marks", p.marks];
              return `
                <div class="field" style="min-width:190px">
                  <span class="field-label">${esc(p.name)} (${p.mcq ? "MCQ" : "Structured"})</span>
                  <div class="row" style="gap:6px">
                    ${!p.mcq ? `
                      <select class="select" style="width:110px" onchange="setTestLenMode('${p.key}',this.value)">
                        <option value="marks" ${mode === "marks" ? "selected" : ""}>Marks</option>
                        <option value="questions" ${mode === "questions" ? "selected" : ""}>Questions</option>
                      </select>` : `<span class="tag">Questions</span>`}
                    <input class="input mono" style="width:80px" type="number" min="1" max="300" value="${n}" onchange="setTestLenVal('${p.key}',this.value)" />
                  </div>
                </div>`;
            }).join("")}
            <div class="field" style="width:160px">
              <span class="field-label">Time allowed (min)</span>
              <input class="input mono" type="number" min="5" max="600" value="${t.minutes}" oninput="S.test.minutes=parseInt(this.value,10)||45;S.test.minutesTouched=true" />
            </div>
            <div class="field" style="width:130px">
              <span class="field-label">Min marks / Q</span>
              <input class="input mono" type="number" min="0" max="60" value="${t.min_question_marks || 0}" title="0 = any. Structured questions outside the range are cut into standalone top-level parts; MCQs are never altered and are excluded if outside."
                onchange="S.test.min_question_marks=Math.max(0,parseInt(this.value,10)||0);refreshTestPlan()" />
            </div>
            <div class="field" style="width:130px">
              <span class="field-label">Max marks / Q</span>
              <input class="input mono" type="number" min="0" max="60" value="${t.max_question_marks || 0}" title="0 = no maximum. Structured questions above the max are cut into safe standalone parts; MCQs stay 1 mark."
                onchange="S.test.max_question_marks=Math.max(0,parseInt(this.value,10)||0);refreshTestPlan()" />
            </div>
          </div>
          <span class="muted" style="font-size:12px">Marks per question applies to structured questions: questions outside the range are cut into consecutive top-level parts (with the shared stem); parts that depend on skipped earlier parts are never used. MCQs are fixed at 1 mark and excluded when outside the range.</span>

          <div class="grid-3" style="padding-top:12px;border-top:1px solid var(--border)">
            <div class="field">
              <span class="field-label">Difficulty target</span>
              <select class="select" onchange="S.test.difficulty=this.value;refreshTestPlan()">
                ${d.difficulty_levels.map((dl) => `<option value="${dl.key}" ${t.difficulty === dl.key ? "selected" : ""}>${esc(dl.label)}</option>`).join("")}
              </select>
              ${diffMeta ? `<span class="muted" style="font-size:12px">${esc(diffMeta.help)}</span>` : ""}
            </div>
            <div class="field">
              <span class="field-label">Chapter precision</span>
              <select class="select" onchange="S.test.strictness=this.value;refreshTestPlan()">
                ${d.strictness_modes.map((sm) => `<option value="${sm.key}" ${t.strictness === sm.key ? "selected" : ""}>${esc(sm.label)}</option>`).join("")}
              </select>
            </div>
            <div class="field">
              <span class="field-label">Grade thresholds (${d.thresholds_stored} stored)</span>
              <div class="row" style="gap:8px">
                <label class="check-row"><input type="checkbox" ${t.use_thresholds ? "checked" : ""} onchange="S.test.use_thresholds=this.checked;refreshTestPlan()" /> Use thresholds</label>
                <button class="btn btn-sm" ${thBusy ? "disabled" : ""} onclick="downloadThresholds()">${icon("download", 12)} Sync thresholds</button>
              </div>
              <label class="row" style="gap:6px;margin-top:4px;font-size:12px">
                <span class="muted">Min sub-part marks:</span>
                <select class="select" style="width:92px;padding:3px 6px" onchange="S.test.min_part_marks=parseInt(this.value,10);refreshTestPlan()">
                  ${[0, 3, 4, 5, 6].map((m) => `<option value="${m}" ${t.min_part_marks === m ? "selected" : ""}>${m === 0 ? "Any" : m + "+ marks"}</option>`).join("")}
                </select>
              </label>
            </div>
          </div>
        </section>` : ""}

      <!-- Validation Results -->
      ${!t.units.length || !chosenPapers.length ? `
        <div class="alert alert-info">Pick at least one topic and one paper above to check syllabus rules and preview the picked questions.</div>
      ` : t.planLoading && !plan ? `
        <div class="card row"><div class="spinner"></div><span>Checking syllabus rules, chapter purity, and difficulty…</span></div>
      ` : plan ? `
        ${errors.map((i) => `<div class="alert alert-danger"><div><strong>${esc(i.title)}</strong><div style="margin-top:3px">${esc(i.detail)}</div></div></div>`).join("")}
        ${warns.map((i) => `<div class="alert alert-warn"><div><strong>${esc(i.title)}</strong><div style="margin-top:3px">${esc(i.detail)}</div></div></div>`).join("")}
        ${infos.length ? `
          <details class="fold" ${!errors.length ? "open" : ""}>
            <summary>Syllabus routing &amp; chapter filter notes (${infos.length})</summary>
            <div class="fold-body stack-sm" style="font-size:12.5px">
              ${infos.map((i) => `<div><strong>${esc(i.title)}</strong> <span class="muted">${esc(i.detail)}</span></div>`).join("")}
            </div>
          </details>` : ""}

        ${plan.ok ? `
          <!-- Step 4: Look & Options -->
          <section class="card stack">
            <h3 class="card-title">4  Look and options</h3>
            <div class="grid-3">
              <div class="field"><span class="field-label">Test title</span><input class="input" value="${esc(t.title)}" oninput="S.test.title=this.value;S.test.titleTouched=true" /></div>
              <div class="field"><span class="field-label">Name on paper</span><input class="input" value="${esc(t.author)}" placeholder="Leave empty for no name" oninput="S.test.author=this.value" /></div>
              <div class="field"><span class="field-label">Watermark</span><input class="input" value="${esc(t.wm)}" placeholder="Leave empty for no watermark" oninput="S.test.wm=this.value" /></div>
            </div>
            <div class="grid-3">
              <div class="field">
                <span class="field-label">Question selection order</span>
                <select class="select" onchange="S.test.order=this.value;refreshTestPlan()">
                  <option value="random" ${t.order === "random" ? "selected" : ""}>Random</option>
                  <option value="newest" ${t.order === "newest" ? "selected" : ""}>Newest papers first</option>
                  <option value="easy_to_hard" ${t.order === "easy_to_hard" ? "selected" : ""}>Easy to hard</option>
                  <option value="hardest" ${t.order === "hardest" ? "selected" : ""}>Hardest first</option>
                </select>
              </div>
              <div class="field">
                <span class="field-label">Watermark strength: <span class="mono">${Math.round(t.op * 100)}%</span></span>
                <input type="range" min="0" max="0.30" step="0.01" value="${t.op}" oninput="S.test.op=parseFloat(this.value)" />
              </div>
              <div class="field">
                <span class="field-label">Front-page extra instructions (optional)</span>
                <input class="input" placeholder="e.g. You may use a calculator." value="${esc(t.instructions)}" oninput="S.test.instructions=this.value" />
              </div>
            </div>
            <div class="row" style="gap:18px">
              <label class="check-row"><input type="checkbox" ${t.mix ? "checked" : ""} onchange="S.test.mix=this.checked;refreshTestPlan()" /> Mix the units (like a real exam)</label>
              <label class="check-row"><input type="checkbox" ${t.avoid_used ? "checked" : ""} onchange="S.test.avoid_used=this.checked;refreshTestPlan()" /> Avoid questions from earlier tests</label>
              <label class="check-row"><input type="checkbox" ${t.show_source ? "checked" : ""} onchange="S.test.show_source=this.checked" /> Print past paper code on each question</label>
              ${chosenPapers.some((p) => p.mcq) ? `<label class="check-row"><input type="checkbox" ${t.answer_sheet ? "checked" : ""} onchange="S.test.answer_sheet=this.checked" /> Include MCQ answer sheet</label>` : ""}
            </div>
          </section>

          <!-- Step 5: Picked Preview -->
          <section class="card stack">
            <div class="row-between">
              <div class="row">
                <h3 class="card-title">5  Picked test preview</h3>
                <span class="tag tag-ok">Syllabus valid</span>
                <span class="tag mono">${plan.summary.questions} Qs · ${plan.summary.marks} marks · ${esc(plan.duration_text)}</span>
                <span class="tag">Difficulty: ${esc(plan.summary.avg_difficulty_band)} · Purity: ${Math.round(plan.summary.avg_purity * 100)}%</span>
              </div>
              <div class="row">
                <button class="btn btn-sm" onclick="S.test.seed+=1;refreshTestPlan()">${icon("shuffle", 13)} Shuffle</button>
                <button class="btn btn-primary" ${busy || !plan.summary.questions ? "disabled" : ""} onclick="runBuildTest()">${icon("quiz", 14)} Make test &amp; mark scheme</button>
              </div>
            </div>

            ${chosenPapers.map((p) => {
              const pk = plan.picked[p.key];
              if (!pk) return "";
              return `
                <div class="stack-sm">
                  <div class="row-between">
                    <strong>${esc(pk.label)} — ${pk.questions} questions, ${pk.marks} marks</strong>
                    <div class="pills">
                      ${pk.per_unit.map((u) => `<span class="tag">${esc(u.unit)}: <strong style="color:var(--ink)">${u.marks}m</strong></span>`).join("")}
                    </div>
                  </div>
                  <div class="table-wrap" style="max-height:310px;overflow:auto">
                    <table class="data-table">
                      <thead><tr><th>Q</th><th>Unit</th><th>Topic</th><th>Past paper</th><th>Level / paper's A grade</th><th style="text-align:right">Marks</th></tr></thead>
                      <tbody>
                        ${pk.rows.map((r) => `
                          <tr>
                            <td class="mono muted">${r.num}</td>
                            <td class="muted">${esc(r.unit)}</td>
                            <td><strong>${esc(r.topic)}</strong></td>
                            <td class="mono muted">${esc(r.source)}</td>
                            <td class="muted">${esc(r.difficulty_band)}${r.threshold_label && r.threshold_label !== "—" ? ` · ${esc(r.threshold_label)}` : ""}</td>
                            <td class="mono" style="text-align:right"><strong>${r.marks}</strong></td>
                          </tr>`).join("")}
                      </tbody>
                    </table>
                  </div>
                </div>`;
            }).join("")}
          </section>` : ""}
      ` : ""}

      <!-- Saved Tests History -->
      ${d.tests.length ? `
        <section class="stack">
          <h3 class="section-title">Your tests (${d.tests.length})</h3>
          ${d.tests.map((mt) => `
            <div class="card card-tight row-between">
              <div>
                <strong>${esc(mt.title)}</strong>
                <div class="muted" style="font-size:12.5px">
                  ${fmtTime(mt.made)} · ${mt.questions} questions · ${mt.marks} marks${mt.units_str ? ` · units ${esc(mt.units_str)}` : ""}${mt.years.length === 2 ? ` · ${mt.years[0]}–${mt.years[1]}` : ""} · ${esc(mt.difficulty)}
                </div>
              </div>
              <div class="row">
                <a class="btn btn-sm" href="/api/s/${S.subject}/test/download?file=${encodeURIComponent(mt.qp)}">${icon("download", 13)} Test</a>
                ${mt.ms ? `<a class="btn btn-sm" href="/api/s/${S.subject}/test/download?file=${encodeURIComponent(mt.ms)}">${icon("download", 13)} Mark scheme</a>` : ""}
                <button class="btn btn-sm btn-danger" onclick="deleteSavedTest(${jsArg(mt.qp)})">${icon("trash", 13)}</button>
              </div>
            </div>`).join("")}
        </section>` : ""}
    </div>`;
}

function syncTestUnitsFromTopics() {
  const d = S.test.data;
  if (!d) return;
  const sel = new Set(S.test.topics);
  S.test.units = d.units
    .filter((u) => u.topics.some((x) => sel.has(x.name)))
    .map((u) => u.name);
}
function effectiveTestTopics() {
  const d = S.test.data;
  if (!d || !S.test.topics.length) return [];
  const sel = new Set(S.test.topics);
  const unitTopics = d.units
    .filter((u) => S.test.units.includes(u.name))
    .flatMap((u) => u.topics.map((x) => x.name));
  if (unitTopics.length && unitTopics.every((tn) => sel.has(tn))) return [];
  return S.test.topics;
}
function toggleTestUnit(uName) {
  const d = S.test.data;
  if (!d) return;
  const u = d.units.find((x) => x.name === uName);
  if (!u) return;
  const uTopics = u.topics.map((x) => x.name);
  const allSelected = uTopics.length > 0 && uTopics.every((tn) => S.test.topics.includes(tn));
  if (allSelected) {
    S.test.topics = S.test.topics.filter((tn) => !uTopics.includes(tn));
  } else {
    for (const tn of uTopics) {
      if (!S.test.topics.includes(tn)) S.test.topics.push(tn);
    }
  }
  syncTestUnitsFromTopics();
  refreshTestPlan();
}
function toggleTestTopic(tn) {
  const i = S.test.topics.indexOf(tn);
  if (i >= 0) S.test.topics.splice(i, 1); else S.test.topics.push(tn);
  syncTestUnitsFromTopics();
  refreshTestPlan();
}
function selectAllTestTopics() {
  const d = S.test.data;
  if (!d) return;
  S.test.topics = d.units.flatMap((u) => u.topics.map((x) => x.name));
  syncTestUnitsFromTopics();
  refreshTestPlan();
}
function clearTestTopics() {
  S.test.topics = [];
  S.test.units = [];
  refreshTestPlan();
}
function filterTestTopics(val) {
  S.test.topicFilter = val;
  const q = val.trim().toLowerCase();
  const root = $("test-topic-groups");
  if (!root) return;
  for (const grp of root.querySelectorAll(".topic-group")) {
    const uMatch = !q || (grp.dataset.unit || "").includes(q);
    let anyVis = false;
    for (const pill of grp.querySelectorAll(".topic-pill")) {
      const show = !q || uMatch || (pill.dataset.topic || "").includes(q);
      pill.style.display = show ? "" : "none";
      if (show) anyVis = true;
    }
    grp.style.display = anyVis ? "" : "none";
  }
}
function toggleTestPaper(pk) {
  const i = S.test.papers.indexOf(pk);
  if (i >= 0) S.test.papers.splice(i, 1); else S.test.papers.push(pk);
  S.test.minutesTouched = false;
  S.test.titleTouched = false;
  refreshTestPlan();
}
function setTestYear(idx, val) {
  S.test.years[idx] = parseInt(val, 10) || S.test.years[idx];
  if (S.test.years[0] > S.test.years[1]) S.test.years.sort((a, b) => a - b);
  refreshTestPlan();
}
function toggleTestSession(ss) {
  const i = S.test.sessions.indexOf(ss);
  if (i >= 0) S.test.sessions.splice(i, 1); else S.test.sessions.push(ss);
  refreshTestPlan();
}
function setTestLenMode(pk, mode) {
  const p = S.test.data.papers.find((x) => x.key === pk);
  S.test.lengths[pk] = [mode, mode === "marks" ? p.marks : 6];
  S.test.minutesTouched = false;
  refreshTestPlan();
}
function setTestLenVal(pk, val) {
  S.test.lengths[pk][1] = Math.max(1, parseInt(val, 10) || 1);
  S.test.minutesTouched = false;
  refreshTestPlan();
}
async function downloadThresholds() {
  const res = await postJson("test/thresholds/download", { years: S.test.years, sessions: S.test.sessions });
  S.jobs.thresholds = res.job;
  ensureJobPolling();
  renderTest();
}
async function runBuildTest() {
  const t = S.test;
  const res = await postJson("test/build", {
    settings: {
      units: t.units, topics: effectiveTestTopics(), papers: t.papers, years: t.years, sessions: t.sessions,
      lengths: t.lengths, minutes: t.minutes, title: t.title, author: t.author, wm: t.wm, op: t.op,
      order: t.order, mix: t.mix, avoid_used: t.avoid_used, show_source: t.show_source,
      answer_sheet: t.answer_sheet, instructions: t.instructions, seed: t.seed, require_ms: true,
      difficulty: t.difficulty, strictness: t.strictness, use_thresholds: t.use_thresholds,
      min_part_marks: t.min_part_marks,
      min_question_marks: t.min_question_marks, max_question_marks: t.max_question_marks,
    },
  });
  S.jobs.test = res.job;
  ensureJobPolling();
  renderTest();
}
async function deleteSavedTest(qp) {
  await sapi(`test/delete?qp=${encodeURIComponent(qp)}`, { method: "DELETE" });
  toast("Test deleted");
  await loadTest();
}

// ------------------------------------------------------------------ VIEW 6: HISTORY & STORAGE
async function loadHistory() {
  S.history.data = await sapi("history/state");
  renderHistory();
}

function renderHistory() {
  const d = S.history.data;
  const h = S.history;
  const qrLabels = { online: "QR to PapaCambridge", link: "QR to your images", text: "QR with answer" };
  const tests = d.tests || [];
  const downloads = d.downloads || [];
  const processes = d.processes || [];
  const runningCount = processes.filter((p) => p.status === "running").length;

  let tabBody = "";

  if (h.tab === "booklets") {
    tabBody = !d.booklets.length ? `
      <div class="card stack-sm">
        <div class="alert alert-info">No booklets built yet. Every booklet you create on Build appears here newest first.</div>
        <div><button class="btn btn-primary btn-sm" onclick="goSubject('${S.subject}','build')">Go to Build</button></div>
      </div>` : `
      <div class="stack">
        ${d.booklets.map((b, idx) => {
          const bits = [fmtTime(b.made)];
          if (b.questions) bits.push(`${b.questions} questions in ${b.topics_count} topics`);
          if (b.years) bits.push(`${b.years[0]}–${b.years[1]}`);
          if (b.sessions.length && !b.all_sessions) bits.push(b.sessions.join(", "));
          if (b.qr_mode && b.qr_mode !== "off") bits.push(qrLabels[b.qr_mode] || "QR codes");
          bits.push(fmtSize(b.size));
          const confirming = h.confirmDelete === b.qp;
          return `
            <div class="card card-tight row-between">
              <div class="stack-sm" style="gap:4px">
                <div><strong>${esc(b.title)}</strong>${b.kind ? ` <span class="muted">· ${esc(b.kind)}</span>` : ""}</div>
                <div class="muted" style="font-size:12.5px">${esc(bits.join(" · "))}</div>
                ${b.topics.length ? `<div class="muted" style="font-size:12px">Topics: ${esc(b.topics.join(", "))}</div>` : ""}
              </div>
              <div class="row">
                ${b.previewable ? `<button class="btn btn-sm ${idx === 0 ? "btn-primary" : ""}" onclick="goSubject('${S.subject}','review',{tab:'booklet',bookletName:${jsArg(b.qp)}})">${icon("eye", 13)} Open in Review</button>` : ""}
                <a class="btn btn-sm" href="/api/s/${S.subject}/history/download?file=${encodeURIComponent(b.qp)}">${icon("download", 13)} Questions</a>
                ${b.ms ? `<a class="btn btn-sm" href="/api/s/${S.subject}/history/download?file=${encodeURIComponent(b.ms)}">${icon("download", 13)} Mark scheme</a>` : ""}
                ${b.qr_zip ? `<a class="btn btn-sm" href="/api/s/${S.subject}/history/download?file=${encodeURIComponent(b.qr_zip)}">${icon("download", 13)} QR zip</a>` : ""}
                ${confirming ? `
                  <button class="btn btn-sm btn-danger" onclick="deleteBooklet(${jsArg(b.qp)})">Confirm delete</button>
                  <button class="btn btn-sm btn-ghost" onclick="S.history.confirmDelete=null;renderHistory()">Cancel</button>
                ` : `<button class="btn btn-sm btn-ghost" title="Delete booklet" onclick="S.history.confirmDelete=${jsArg(b.qp)};renderHistory()">${icon("trash", 13)}</button>`}
              </div>
            </div>`;
        }).join("")}
      </div>`;
  } else if (h.tab === "tests") {
    tabBody = !tests.length ? `
      <div class="card stack-sm">
        <div class="alert alert-info">No tests created yet. Every exam test you make on Create a test appears here newest first.</div>
        <div><button class="btn btn-primary btn-sm" onclick="goSubject('${S.subject}','test')">Go to Create a test</button></div>
      </div>` : `
      <div class="stack">
        ${tests.map((mt) => {
          const bits = [fmtTime(mt.made), `${mt.questions} questions`, `${mt.marks} marks`];
          if (mt.units_str) bits.push(`units ${mt.units_str}`);
          if (mt.years?.length === 2) bits.push(`${mt.years[0]}–${mt.years[1]}`);
          bits.push(fmtSize(mt.size));
          const confirming = h.confirmDeleteTest === mt.qp;
          return `
            <div class="card card-tight row-between">
              <div class="stack-sm" style="gap:5px">
                <div class="row" style="gap:8px">
                  <strong>${esc(mt.title)}</strong>
                  <span class="tag">${esc(mt.difficulty)}</span>
                  <span class="tag">${esc(mt.strictness)}</span>
                </div>
                <div class="muted" style="font-size:12.5px">${esc(bits.join(" · "))}</div>
              </div>
              <div class="row">
                <a class="btn btn-sm btn-primary" href="/api/s/${S.subject}/test/download?file=${encodeURIComponent(mt.qp)}">${icon("download", 13)} Test PDF</a>
                ${mt.ms ? `<a class="btn btn-sm" href="/api/s/${S.subject}/test/download?file=${encodeURIComponent(mt.ms)}">${icon("download", 13)} Mark scheme</a>` : ""}
                ${confirming ? `
                  <button class="btn btn-sm btn-danger" onclick="deleteHistoryTest(${jsArg(mt.qp)})">Confirm delete</button>
                  <button class="btn btn-sm btn-ghost" onclick="S.history.confirmDeleteTest=null;renderHistory()">Cancel</button>
                ` : `<button class="btn btn-sm btn-ghost" title="Delete test" onclick="S.history.confirmDeleteTest=${jsArg(mt.qp)};renderHistory()">${icon("trash", 13)}</button>`}
              </div>
            </div>`;
        }).join("")}
      </div>`;
  } else if (h.tab === "downloads") {
    const nPrep = downloads.filter((x) => x.status === "prepared").length;
    const nPend = downloads.filter((x) => x.status === "pending").length;
    const nWarn = downloads.filter((x) => x.status === "warning" || x.status === "error").length;
    const q = (h.dlSearch || "").trim().toLowerCase();
    const filtered = downloads.filter((x) => {
      if (h.dlFilter === "prepared" && x.status !== "prepared") return false;
      if (h.dlFilter === "pending" && x.status !== "pending") return false;
      if (h.dlFilter === "warning" && x.status !== "warning" && x.status !== "error") return false;
      if (q && !x.code.toLowerCase().includes(q) && !x.file.toLowerCase().includes(q) && !x.category_label.toLowerCase().includes(q)) return false;
      return true;
    });
    tabBody = !downloads.length ? `
      <div class="card stack-sm">
        <div class="alert alert-info">No past papers downloaded yet.</div>
        <div><button class="btn btn-primary btn-sm" onclick="goSubject('${S.subject}','papers')">Go to Get papers</button></div>
      </div>` : `
      <div class="card card-tight row-between">
        <div class="seg">
          <button class="${h.dlFilter === "all" ? "active" : ""}" onclick="S.history.dlFilter='all';renderHistory()">All (${downloads.length})</button>
          <button class="${h.dlFilter === "prepared" ? "active" : ""}" onclick="S.history.dlFilter='prepared';renderHistory()">Prepared (${nPrep})</button>
          <button class="${h.dlFilter === "pending" ? "active" : ""}" onclick="S.history.dlFilter='pending';renderHistory()">Pending (${nPend})</button>
          <button class="${h.dlFilter === "warning" ? "active" : ""}" onclick="S.history.dlFilter='warning';renderHistory()">Warnings (${nWarn})</button>
        </div>
        <input class="input" style="width:240px" placeholder="Filter by code, year or paper…" value="${esc(h.dlSearch)}"
          oninput="S.history.dlSearch=this.value;renderHistory()" />
      </div>
      <div class="table-wrap" style="max-height:540px;overflow:auto">
        <table class="data-table">
          <thead><tr><th>Paper</th><th>Type</th><th>Session</th><th>Status</th><th style="text-align:right">Qs</th><th style="text-align:right">Size</th><th>Downloaded</th><th style="text-align:right">Files</th></tr></thead>
          <tbody>
            ${filtered.slice(0, 150).map((x) => {
              const stTag = x.status === "prepared"
                ? `<span class="tag tag-ok">Prepared</span>`
                : x.status === "pending"
                ? `<span class="tag tag-accent">Pending</span>`
                : `<span class="tag tag-warn" title="${esc(x.warning)}">Warning</span>`;
              return `
                <tr>
                  <td class="mono"><strong>${esc(x.code)}</strong></td>
                  <td class="muted">${esc(x.category_label)}</td>
                  <td class="muted">${esc(x.session)} ${x.year}</td>
                  <td>${stTag}${x.warning ? `<div class="muted" style="font-size:12px;max-width:260px">${esc(x.warning)}</div>` : ""}</td>
                  <td class="mono" style="text-align:right">${x.questions || "—"}</td>
                  <td class="mono" style="text-align:right">${fmtSize(x.size)}</td>
                  <td class="muted" style="white-space:nowrap">${fmtTime(x.mtime)}</td>
                  <td style="text-align:right;white-space:nowrap">
                    <a class="btn btn-sm" href="/api/s/${S.subject}/papers/file?file=${encodeURIComponent(x.file)}">QP</a>
                    ${x.has_ms ? `<a class="btn btn-sm" href="/api/s/${S.subject}/papers/file?file=${encodeURIComponent(x.ms_file)}">MS</a>` : ""}
                    ${x.warning ? `<button class="btn btn-sm btn-ghost" onclick="goSubject('${S.subject}','review',{tab:'questions',paper:${jsArg(x.code)}})">Check</button>` : ""}
                  </td>
                </tr>`;
            }).join("")}
          </tbody>
        </table>
      </div>
      ${filtered.length > 150 ? `<div class="muted" style="font-size:12px">Showing newest 150 of ${filtered.length} papers — use the filter box to narrow down.</div>` : ""}`;
  } else if (h.tab === "processes") {
    tabBody = `
      <div class="row-between">
        <span class="muted" style="font-size:13px">Live background jobs and recorded downloads, preparations, booklet builds, test builds, threshold syncs, and classifier runs.</span>
        <div class="row">
          <button class="btn btn-sm" onclick="loadHistory()">${icon("refresh", 13)} Refresh</button>
          ${d.has_activity_log ? `<button class="btn btn-sm btn-ghost" onclick="clearActivityLog()">Clear log</button>` : ""}
        </div>
      </div>
      ${!processes.length ? `
        <div class="card muted">No processes recorded yet. Downloads, builds, tests, and re-sorts will appear here automatically.</div>
      ` : `
        <div class="stack">
          ${processes.map((pr) => {
            const badge = pr.status === "running"
              ? `<span class="tag tag-accent">Running ${Math.round((pr.progress || 0) * 100)}%</span>`
              : pr.status === "completed"
              ? `<span class="tag tag-ok">Completed</span>`
              : pr.status === "stopped"
              ? `<span class="tag tag-warn">Stopped</span>`
              : `<span class="tag tag-danger">Failed</span>`;
            return `
              <div class="card card-tight stack-sm">
                <div class="row-between">
                  <div class="row" style="gap:8px">
                    ${badge}
                    <strong>${esc(pr.label)}</strong>
                  </div>
                  <div class="row" style="gap:10px;font-size:12px">
                    ${pr.elapsed ? `<span class="mono muted">${fmtElapsed(pr.elapsed)}</span>` : ""}
                    <span class="muted">${fmtTime(pr.finished || pr.started)}</span>
                    ${pr.status === "running" && pr.stoppable ? `<button class="btn btn-sm btn-danger" onclick="cancelJob(${jsArg(pr.kind)})">${icon("stop", 12)} Stop</button>` : ""}
                  </div>
                </div>
                ${pr.status === "running" ? `<div class="progress-track"><div class="progress-fill" style="width:${Math.round((pr.progress || 0) * 100)}%"></div></div>` : ""}
                ${pr.summary ? `<div class="muted" style="font-size:12.5px">${esc(pr.summary)}</div>` : ""}
                ${pr.lines?.length ? `
                  <details class="fold">
                    <summary style="padding:6px 10px;font-size:12px;font-weight:500">Process output (${pr.lines.length} lines)</summary>
                    <div class="fold-body" style="padding:8px"><pre class="code-box" style="max-height:180px;overflow:auto">${esc(pr.lines.join("\n"))}</pre></div>
                  </details>` : ""}
              </div>`;
          }).join("")}
        </div>`}`;
  } else {
    tabBody = `
      <div class="card stack">
        <div class="row-between">
          <div>
            <div class="muted" style="font-size:12.5px">Space this subject uses</div>
            <div class="serif mono" style="font-size:26px;font-weight:600">${fmtSize(d.storage.total)}</div>
          </div>
          <code class="code-box">${esc(d.storage.folder)}</code>
        </div>

        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>Storage area</th><th style="text-align:right">Files</th><th style="text-align:right">Size</th><th>Notes</th></tr></thead>
            <tbody>
              ${d.storage.rows.map((r) => `
                <tr>
                  <td><strong>${esc(r.what)}</strong></td>
                  <td class="mono" style="text-align:right">${r.files}</td>
                  <td class="mono" style="text-align:right">${fmtSize(r.bytes)}</td>
                  <td class="muted">${esc(r.notes)}</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>

        <div class="row" style="padding-top:8px;border-top:1px solid var(--border)">
          <button class="btn btn-sm" ${!d.storage.clean_files ? "disabled" : ""} onclick="clearCleanCopies()">
            Clear cleaned copies (${fmtSize(d.storage.clean_bytes)})
          </button>
          <button class="btn btn-sm" onclick="clearPictureCache()">Clear picture cache</button>
          ${d.storage.old_count ? `
            <button class="btn btn-sm btn-danger" onclick="deleteOldBooklets()">
              Delete ${d.storage.old_count} old booklet(s) without preview (${fmtSize(d.storage.old_bytes)})
            </button>` : ""}
        </div>
      </div>`;
  }

  $("view").innerHTML = `
    <div class="view-inner">
      <div class="row-between">
        <h2 class="serif" style="margin:0;font-size:22px">History &amp; storage</h2>
        <div class="seg">
          <button class="${h.tab === "booklets" ? "active" : ""}" onclick="S.history.tab='booklets';renderHistory()">Booklets (${d.booklets.length})</button>
          <button class="${h.tab === "tests" ? "active" : ""}" onclick="S.history.tab='tests';renderHistory()">Tests (${tests.length})</button>
          <button class="${h.tab === "downloads" ? "active" : ""}" onclick="S.history.tab='downloads';renderHistory()">Downloads (${downloads.length})</button>
          <button class="${h.tab === "processes" ? "active" : ""}" onclick="S.history.tab='processes';renderHistory()">Processes (${processes.length})${runningCount ? " ●" : ""}</button>
          <button class="${h.tab === "storage" ? "active" : ""}" onclick="S.history.tab='storage';renderHistory()">Storage (${fmtSize(d.storage.total)})</button>
        </div>
      </div>
      ${tabBody}
    </div>`;
}

async function deleteHistoryTest(qp) {
  await sapi(`test/delete?qp=${encodeURIComponent(qp)}`, { method: "DELETE" });
  S.history.confirmDeleteTest = null;
  toast("Test deleted");
  await loadHistory();
}
async function clearActivityLog() {
  await postJson("history/clear_activity", {});
  toast("Process log cleared");
  await loadHistory();
}

async function deleteBooklet(qp) {
  await postJson("history/delete", { qp });
  S.history.confirmDelete = null;
  toast("Booklet deleted");
  await loadHistory();
  await refreshHub();
}
async function deleteOldBooklets() {
  const res = await postJson("history/delete_old", {});
  toast(`Deleted ${res.deleted} old booklet(s)`);
  await loadHistory();
}
async function clearCleanCopies() {
  await postJson("history/clear_clean", {});
  toast("Cleaned copies removed");
  await loadHistory();
}
async function clearPictureCache() {
  await postJson("history/clear_cache", {});
  toast("Picture cache cleared");
}

// ------------------------------------------------------------------ Global Keyboard Shortcuts (Review Triage!)
document.addEventListener("keydown", (e) => {
  if (["INPUT", "SELECT", "TEXTAREA"].includes(e.target?.tagName)) return;
  if (S.page !== "review" || S.review.tab !== "questions" || S.review.layout !== "triage") return;
  const qd = S.review.qData;
  const items = qd?.items || [];
  if (!items.length) return;
  const idx = items.findIndex((x) => x.uid === S.review.selectedUid);
  const cur = items[idx] || items[0];
  const k = e.key.toLowerCase();

  if (k === "j" && idx < items.length - 1) {
    S.review.selectedUid = items[idx + 1].uid;
    renderReview();
  } else if (k === "k" && idx > 0) {
    S.review.selectedUid = items[idx - 1].uid;
    renderReview();
  } else if (k === "c") {
    confirmAndNext(cur.uid);
  } else if (k === "x") {
    updateQuestion(cur.uid, { excluded: !cur.excluded });
  } else if (k === "m" && !cur.is_mcq) {
    S.review.showMs = !S.review.showMs;
    renderReview();
  } else if (k >= "1" && k <= "8") {
    const t = qd.topics[Number(k) - 1];
    if (t) updateQuestion(cur.uid, { topic: t });
  }
});

// ------------------------------------------------------------------ PDF EXTRACTOR (Tools)
// Upload PDFs, watch them being extracted (core/extract_service.py runs tools/pdf_extract.py), then view the
// Markdown with its pictures, download it as a .zip or open its folder.
S.extract = { data: null, ocr: "auto", keepRepeats: false, pageImages: false, uploading: [], view: null, viewMd: "", timer: null };

function goExtract() {
  location.hash = "#/tools/extract";
}

async function loadExtract() {
  try {
    S.extract.data = await api("/api/extract");
  } catch (e) {
    S.extract.data = { jobs: [], extractions: [], folder: "", error: e.message };
  }
  renderExtract();
  scheduleExtractPoll();
}

function scheduleExtractPoll() {
  const active = (S.extract.data?.jobs || []).some((j) => j.status === "queued" || j.status === "running");
  if (active && !S.extract.timer && S.page === "extract") {
    S.extract.timer = setInterval(pollExtract, 1500);
  } else if ((!active || S.page !== "extract") && S.extract.timer) {
    clearInterval(S.extract.timer);
    S.extract.timer = null;
  }
}

async function pollExtract() {
  if (S.page !== "extract") return scheduleExtractPoll();
  const before = (S.extract.data?.extractions || []).length;
  try {
    S.extract.data = await api("/api/extract");
  } catch {
    return;
  }
  const after = S.extract.data.extractions.length;
  if (after > before) toast("Extraction finished");
  updateExtractJobs();
  if (after !== before) renderExtract();
  scheduleExtractPoll();
}

function extractSummaryHtml(s) {
  if (!s) return "";
  const bits = [
    [s.pages, "pages"], [s.headings, "headings"], [s.list_items, "list items"], [s.tables, "tables"],
    [s.images, "pictures"], [s.figures, "diagrams"],
  ].filter(([n]) => n).map(([n, l]) => `<span><strong>${Number(n).toLocaleString()}</strong> ${l}</span>`);
  if (s.ocr_pages) bits.push(`<span class="tag tag-accent">OCR on ${s.ocr_pages} pages</span>`);
  return bits.join("");
}

function extractJobsHtml() {
  const jobs = S.extract.data?.jobs || [];
  const up = S.extract.uploading;
  if (!jobs.length && !up.length) return "";
  const row = (j) => {
    const pct = j.total ? Math.round((j.done / j.total) * 100) : 0;
    let state, actions = "";
    if (j.status === "queued") {
      state = `<span class="muted">Waiting for the extraction before it to finish</span>`;
      actions = `<button class="btn btn-sm btn-danger" onclick="cancelExtract('${j.id}')">Cancel</button>`;
    } else if (j.status === "running") {
      state = j.total ? `Page <strong>${j.done}</strong> of ${j.total}` : `<span class="muted">Opening the PDF…</span>`;
      actions = `<button class="btn btn-sm btn-danger" onclick="cancelExtract('${j.id}')">${icon("stop", 13)} Stop</button>`;
    } else {
      state = j.status === "cancelled" ? `<span class="muted">Stopped</span>` : `<span class="attn">Failed: ${esc(j.error || "unknown error")}</span>`;
      actions = `<button class="btn btn-sm" onclick="dismissExtract('${j.id}')">Dismiss</button>`;
    }
    return `
      <div class="xp-job" data-xp-job="${j.id}">
        <div class="row-between">
          <strong class="xp-name">${esc(j.file)}</strong>
          <span class="xp-actions">${actions}</span>
        </div>
        ${j.status === "running" || j.status === "queued" ? `<div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>` : ""}
        <div class="muted xp-state">${state}</div>
      </div>`;
  };
  return `
    <section class="card stack-sm" id="xp-jobs">
      <div class="card-head"><h3 class="card-title">In progress</h3></div>
      ${up.map((n) => `<div class="xp-job"><div class="row-between"><strong class="xp-name">${esc(n)}</strong><span class="spinner"></span></div><div class="muted xp-state">Uploading…</div></div>`).join("")}
      ${jobs.map(row).join("")}
    </section>`;
}

function updateExtractJobs() {
  const box = $("xp-jobs");
  const html = extractJobsHtml();
  if (box && html) box.outerHTML = html;
  else renderExtract();
}

function renderExtract() {
  const d = S.extract.data || { jobs: [], extractions: [] };
  const x = S.extract;
  const done = d.extractions || [];
  const list = done.map((e) => `
    <div class="q-row xp-row">
      <div class="q-body">
        <h3 class="q-name"><button onclick="viewExtract(${jsArg(e.folder)})">${esc(e.folder)}</button></h3>
        <div class="q-meta">${extractSummaryHtml(e.summary)}</div>
        <div class="q-links">
          <span class="muted">From ${esc(e.file)}, ${fmtTime(e.finished)}, ${fmtSize(e.size)}</span>
          ${e.warnings?.length ? `<span class="attn" title="${esc(e.warnings.join("\n"))}">${e.warnings.length} ${e.warnings.length === 1 ? "warning" : "warnings"}</span>` : ""}
        </div>
      </div>
      <div class="q-actions">
        <button class="btn btn-sm btn-primary" onclick="viewExtract(${jsArg(e.folder)})">${icon("eye", 13)} View</button>
        <a class="btn btn-sm" href="/api/extract/zip/${encodeURIComponent(e.folder)}" download>${icon("download", 13)} Download .zip</a>
        <button class="btn btn-sm" onclick="openExtractFolder(${jsArg(e.folder)})">Open folder</button>
        <button class="btn btn-sm btn-ghost btn-danger" title="Delete this extraction" onclick="deleteExtract(${jsArg(e.folder)})">${icon("trash", 13)}</button>
      </div>
    </div>`).join("");

  $("view").innerHTML = `
    <div class="view-inner">
      <div class="index-intro">
        <div class="stack-sm">
          <h2 class="index-title">PDF extractor</h2>
          <p class="page-lead">Turns a PDF into Markdown you can read, search and copy: every heading, paragraph, list, table and formula, with its pictures and diagrams saved next to it. Scanned pages, and notes printed from a phone, are read with OCR.</p>
        </div>
      </div>
      ${d.error ? `<div class="alert alert-danger"><div>${esc(d.error)}</div></div>` : ""}
      <section class="card stack">
        <label class="xp-drop" id="xp-drop" ondragover="event.preventDefault();this.classList.add('over')" ondragleave="this.classList.remove('over')" ondrop="dropExtractFiles(event)">
          <input type="file" accept="application/pdf,.pdf" multiple onchange="uploadExtractFiles(this.files); this.value=''" hidden>
          ${icon("file", 22)}
          <strong>Drop PDFs here, or click to choose</strong>
          <span class="muted">Several at once is fine: they are extracted one after another.</span>
        </label>
        <div class="xp-options">
          <label class="field" style="max-width:260px">
            <span class="field-label">Read text with OCR</span>
            <select onchange="S.extract.ocr=this.value">
              <option value="auto" ${x.ocr === "auto" ? "selected" : ""}>Only where needed (scans, phone prints)</option>
              <option value="always" ${x.ocr === "always" ? "selected" : ""}>On every page</option>
              <option value="never" ${x.ocr === "never" ? "selected" : ""}>Never</option>
            </select>
          </label>
          <label class="check-row"><input type="checkbox" ${x.keepRepeats ? "checked" : ""} onchange="S.extract.keepRepeats=this.checked"> Keep headers and footers</label>
          <label class="check-row"><input type="checkbox" ${x.pageImages ? "checked" : ""} onchange="S.extract.pageImages=this.checked"> Also save a picture of every page</label>
        </div>
      </section>
      ${extractJobsHtml()}
      ${x.view ? extractPreviewHtml() : ""}
      <section class="paper">
        <div class="stack-sm">
          <div class="paper-group-head xp-head"><h2>Extractions<span>${done.length}</span></h2>
            ${d.folder ? `<button class="btn btn-sm btn-ghost" onclick="openExtractFolder('')">Open the extractions folder</button>` : ""}</div>
          <div class="paper-group">${list || `<div class="q-row empty"><div class="q-body"><span class="muted">Nothing extracted yet.</span></div></div>`}</div>
        </div>
      </section>
    </div>`;
}

function dropExtractFiles(ev) {
  ev.preventDefault();
  $("xp-drop")?.classList.remove("over");
  uploadExtractFiles(ev.dataTransfer.files);
}

async function uploadExtractFiles(fileList) {
  const files = [...(fileList || [])].filter((f) => /\.pdf$/i.test(f.name));
  if (!files.length) return toast("Choose PDF files", true);
  const x = S.extract;
  for (const f of files) {
    x.uploading.push(f.name);
    updateExtractJobs();
    try {
      const q = new URLSearchParams({ name: f.name, ocr: x.ocr, keep_repeats: x.keepRepeats ? "1" : "0", page_images: x.pageImages ? "1" : "0" });
      await api(`/api/extract/upload?${q}`, { method: "POST", body: f });
    } catch (e) {
      toast(`${f.name}: ${e.message}`, true);
    }
    x.uploading.splice(x.uploading.indexOf(f.name), 1);
    S.extract.data = await api("/api/extract");
    updateExtractJobs();
  }
  scheduleExtractPoll();
}

async function cancelExtract(id) {
  await api(`/api/extract/cancel/${id}`, { method: "POST" });
  await loadExtract();
}
async function dismissExtract(id) {
  await api(`/api/extract/dismiss/${id}`, { method: "POST" });
  await loadExtract();
}
async function openExtractFolder(folder) {
  try {
    await api(`/api/extract/open${folder ? "/" + encodeURIComponent(folder) : ""}`, { method: "POST" });
  } catch (e) {
    toast(e.message, true);
  }
}
async function deleteExtract(folder) {
  if (!confirm(`Delete the extraction "${folder}"? The Markdown and its pictures are removed; the original PDF is not touched.`)) return;
  await api(`/api/extract/${encodeURIComponent(folder)}`, { method: "DELETE" });
  if (S.extract.view === folder) S.extract.view = null;
  toast("Extraction deleted");
  await loadExtract();
}

async function viewExtract(folder) {
  try {
    S.extract.viewMd = await api(`/api/extract/file/${encodeURIComponent(folder)}/${encodeURIComponent(folder)}.md`);
    S.extract.view = folder;
    renderExtract();
    $("xp-preview")?.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) {
    toast(e.message, true);
  }
}
function closeExtractView() {
  S.extract.view = null;
  S.extract.viewMd = "";
  renderExtract();
}

function extractPreviewHtml() {
  const f = S.extract.view;
  return `
    <section class="card stack-sm" id="xp-preview">
      <div class="card-head row-between">
        <h3 class="card-title">${esc(f)}</h3>
        <span class="row" style="gap:8px">
          <a class="btn btn-sm" href="/api/extract/file/${encodeURIComponent(f)}/${encodeURIComponent(f)}.md" target="_blank">${icon("file", 13)} Raw Markdown</a>
          <button class="btn btn-sm" onclick="copyExtractMd()">${icon("copy", 13)} Copy text</button>
          <button class="btn btn-sm btn-ghost" onclick="closeExtractView()">Close</button>
        </span>
      </div>
      <div class="xp-md">${mdToHtml(S.extract.viewMd, `/api/extract/file/${encodeURIComponent(f)}/`)}</div>
    </section>`;
}

async function copyExtractMd() {
  try {
    await navigator.clipboard.writeText(S.extract.viewMd);
    toast("Markdown copied");
  } catch {
    toast("Could not copy: use Raw Markdown instead", true);
  }
}

// A small Markdown renderer for the extractor's own output (headings, paragraphs, nested lists, tables,
// quotes, pictures, bold/italic and <sub>/<sup>). Everything else is shown as text, never as HTML.
function mdInline(s, base) {
  const keep = [];
  const hold = (html) => `\u0001${keep.push(html) - 1}\u0002`;
  s = s.replace(/\\([\\*_`|<>#\[\]])/g, (m, c) => hold(esc(c)));
  s = s.replace(/<(\/?)(sub|sup)>/g, (m, sl, t) => hold(`<${sl}${t}>`));
  s = s.replace(/&(lt|gt|amp);/g, (m, e) => hold(`&${e};`));
  s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (m, alt, src) =>
    hold(`<img src="${esc(/^images\//.test(src) ? base + src.split("/").map(encodeURIComponent).join("/") : "")}" alt="${esc(alt)}" loading="lazy">`));
  s = s.replace(/\[([^\]]+)\]\(#page-(\d+)\)/g, (m, txt, n) => hold(`<a href="javascript:void(0)" onclick="document.getElementById('xp-page-${n}')?.scrollIntoView({behavior:'smooth'})">`) + txt + hold("</a>"));
  s = esc(s);
  s = s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/(^|[^*])\*([^*]+?)\*/g, "$1<em>$2</em>");
  return s.replace(/\u0001(\d+)\u0002/g, (m, i) => keep[Number(i)]);
}

function mdToHtml(md, base) {
  const lines = md.replace(/<!--[\s\S]*?-->/g, "").split("\n");
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    let m;
    if (!line.trim()) { i++; continue; }
    if ((m = line.match(/^<a id="page-(\d+)"><\/a>$/))) {
      out.push(`<div class="xp-page" id="xp-page-${m[1]}">Page ${m[1]}</div>`);
      i++;
    } else if ((m = line.match(/^(#{1,6})\s+(.*)$/))) {
      const lv = Math.min(m[1].length + 1, 6);
      out.push(`<h${lv}>${mdInline(m[2], base)}</h${lv}>`);
      i++;
    } else if (line.startsWith(">")) {
      const block = [];
      while (i < lines.length && lines[i].startsWith(">")) block.push(lines[i++].replace(/^> ?/, ""));
      out.push(`<blockquote>${mdToHtml(block.join("\n"), base)}</blockquote>`);
    } else if (/^\|.*\|\s*$/.test(line)) {
      const rows = [];
      while (i < lines.length && /^\|.*\|\s*$/.test(lines[i])) rows.push(lines[i++]);
      const cells = (r) => r.trim().slice(1, -1).split(/(?<!\\)\|/).map((c) => mdInline(c.trim(), base));
      const body = rows.filter((r, k) => !(k === 1 && /^\|[\s\-:|]+\|$/.test(r.trim())));
      const [head, ...rest] = body.map(cells);
      out.push(`<div class="xp-table"><table><thead><tr>${head.map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>${rest.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`);
    } else if (/^\s*- /.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*- /.test(lines[i])) {
        const mm = lines[i++].match(/^(\s*)- (.*)$/);
        items.push(`<li style="margin-left:${(mm[1].length / 2) * 1.4}em">${mdInline(mm[2], base)}</li>`);
      }
      out.push(`<ul>${items.join("")}</ul>`);
    } else {
      const para = [];
      while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|>|\||\s*- |<a id=)/.test(lines[i])) para.push(lines[i++]);
      if (!para.length) { out.push(`<p>${mdInline(lines[i++], base)}</p>`); continue; }
      out.push(`<p>${mdInline(para.join(" "), base)}</p>`);
    }
  }
  return out.join("\n");
}

// ------------------------------------------------------------------ Boot
// ------------------------------------------------------------------ KEEP SCROLL POSITION ON REDRAW
// Every screen redraws itself by replacing #view's HTML (e.g. Create a test redraws twice per topic click:
// "checking..." then the result). Replacing the HTML creates new scroll boxes that start at the top, and the
// short "checking..." version can also pull the page itself up. This wraps #view's innerHTML once so that,
// while you stay on the same screen (same #hash), the page and every inner scroll box (topic lists, tables,
// triage queue) come back where they were. Opening another screen still starts at the top.
function scrollKeyedBoxes(root, visit) {
  const seen = {};
  for (const el of root.querySelectorAll("*")) {
    if (el.scrollHeight <= el.clientHeight && el.scrollWidth <= el.clientWidth) continue;
    const base = el.id ? `#${el.id}` : `${el.tagName}.${el.className}`;
    const n = (seen[base] = (seen[base] || 0) + 1);
    visit(el, `${base}|${n}`);
  }
}
function snapshotScroll(root) {
  const snap = { screen: location.hash, top: root.scrollTop, boxes: {} };
  scrollKeyedBoxes(root, (el, key) => {
    if (el.scrollTop || el.scrollLeft) snap.boxes[key] = [el.scrollTop, el.scrollLeft];
  });
  return snap;
}
function restoreScroll(root, snap) {
  if (!snap || snap.screen !== location.hash) return;
  const apply = () => {
    root.scrollTop = snap.top;
    scrollKeyedBoxes(root, (el, key) => {
      const pos = snap.boxes[key];
      if (pos) [el.scrollTop, el.scrollLeft] = pos;
    });
  };
  apply();
  requestAnimationFrame(apply);            // again after pictures and fonts have taken their space
}
(function keepScrollOnRedraw() {
  const view = $("view");
  const native = Object.getOwnPropertyDescriptor(Element.prototype, "innerHTML");
  let last = null;                          // the screen we last drew, to tell "redraw" from "new screen"
  Object.defineProperty(view, "innerHTML", {
    configurable: true,
    get() { return native.get.call(view); },
    set(html) {
      const snap = last === location.hash ? snapshotScroll(view) : null;
      native.set.call(view, html);
      last = location.hash;
      restoreScroll(view, snap);
    },
  });
})();

window.addEventListener("hashchange", handleRoute);
setTheme(S.theme);
handleRoute();
