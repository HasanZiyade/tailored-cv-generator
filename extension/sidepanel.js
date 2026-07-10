const API = "http://127.0.0.1:8000";

// ── DOM refs ──────────────────────────────────────────────────────────────────
const steps = {
  scan:     document.getElementById("step-scan"),
  jobs:     document.getElementById("step-jobs"),
  progress: document.getElementById("step-progress"),
  results:  document.getElementById("step-results"),
};
const serverDot    = document.getElementById("server-status");
const scanError    = document.getElementById("scan-error");
const genError     = document.getElementById("gen-error");
const clError      = document.getElementById("cl-error");
const modalWarn    = document.getElementById("modal-warn");
const resultList   = document.getElementById("results-list");
const progressMsg  = document.getElementById("progress-msg");
let scoreRequested = false;   // ensures we ask the SW to score at most once per scan session
const expandedRows = new Set();   // original job indices whose matched/missing list is expanded
let selection = new Set();   // selected ORIGINAL job indices
function saveSelection() { chrome.storage.session.set({ selection: [...selection] }); }
async function loadSelection() {
  const { selection: s } = await chrome.storage.session.get("selection");
  selection = new Set(Array.isArray(s) ? s : []);
}

// ── Scan-page helpers (module scope) ─────────────────────────────────────────
// Carries the source for whatever the manual dialog is about to save (set by the
// pre-filled open path; reset to Manual on a plain open / form clear).
let mjSource = "Manual";
let mjSourceUrl = "";

function hostnameOf(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; }
}

// Append one activity-log line from the panel (mirrors the inline pattern used
// by cancelGeneration); the background/content scripts use their own addLog.
async function logLine(message) {
  const ts = new Date().toLocaleTimeString();
  const { logs } = await chrome.storage.local.get(["logs"]);
  const updated = [...(logs || []), { ts, message }].slice(-200);
  await chrome.storage.local.set({ logs: updated });
}

// Open the manual-add dialog, optionally pre-filled (used as the fallback when a
// page isn't a supported site or auto-extraction comes up empty).
function openManualDialogPrefilled(opts = {}) {
  const { title = "", company = "", location = "", desc = "",
          source = "Manual", source_url = "", hint = "" } = opts;
  document.getElementById("mj-title").value = title;
  document.getElementById("mj-company").value = company;
  document.getElementById("mj-location").value = location;
  document.getElementById("mj-desc").value = desc;
  mjSource = source || "Manual";
  mjSourceUrl = source_url || "";
  const srcLine = document.getElementById("mj-source-line");
  if (mjSource && mjSource !== "Manual") { srcLine.textContent = `Source: ${mjSource}`; srcLine.classList.remove("hidden"); }
  else { srcLine.classList.add("hidden"); }
  const hintEl = document.getElementById("mj-hint");
  if (hint) { hintEl.textContent = hint; hintEl.classList.remove("hidden"); }
  else { hintEl.classList.add("hidden"); }
  document.getElementById("mj-error").classList.add("hidden");
  document.getElementById("manual-job-dialog").showModal();
  document.getElementById("mj-title").focus();
}

// Import the single posting on the active tab (LinkedIn / Job Bank). Unsupported
// site or empty extraction -> pre-filled manual dialog. Mirrors onScan's tab handling.
async function onScanPage() {
  hideError(scanError);
  hideError(genError);

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id) { openManualDialogPrefilled({ hint: "Couldn't find the active tab — paste the posting below." }); return; }

  const adapter = findAdapter(tab.url || "");   // from page-extractors.js
  if (!adapter) {
    const onHiringCafe = /:\/\/(www\.)?hiring\.cafe/.test(tab.url || "");
    openManualDialogPrefilled({
      source: hostnameOf(tab.url) || "Manual",
      source_url: tab.url || "",
      hint: onHiringCafe
        ? "This is hiring.cafe — use “Scan Saved Jobs” for the tracker, or paste a single posting below."
        : "This site isn't auto-supported yet — paste the posting below (we saved where it's from).",
    });
    return;
  }

  let result = null;
  let injectError = false;
  try {
    const [inj] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: adapter.extract });
    result = inj?.result || null;
  } catch (e) {
    injectError = true;
    await logLine(`Scan this page: couldn't access the page (${e.message}).`);
  }

  const gotTitle = (result?.title || "").trim();
  const gotDesc = (result?.description || "").trim();
  if (!gotTitle && !gotDesc) {
    openManualDialogPrefilled({
      title: result?.title || "",
      source: adapter.label,
      source_url: (result && result.url) || tab.url || "",
      hint: injectError
        ? `Couldn't access this ${adapter.label} page (it may be restricted or still loading) — paste the posting below.`
        : `Couldn't read this ${adapter.label} page automatically — paste the posting below.`,
    });
    return;
  }

  await addManualJob({
    title: gotTitle,
    company: (result.company || "").trim(),
    description: gotDesc,
    source: adapter.label,
    source_url: result.url || tab.url || "",
  });
  await logLine(`Imported "${gotTitle}" from ${adapter.label}.`);
  showStep("jobs");
}

// ── Batch helpers ─────────────────────────────────────────────────────────────
async function getBatches() { return (await chrome.storage.local.get("batches")).batches || []; }
async function setBatches(batches) { await chrome.storage.local.set({ batches }); }

// Append a manually-entered job to the pool, in the same shape as scraped jobs.
// Carries source/source_url so foreign-page imports are traceable.
async function addManualJob(job) {
  const { jobs = [], preMatchScores } = await chrome.storage.local.get(["jobs", "preMatchScores"]);
  const entry = {
    title: job.title,
    company: job.company || "",
    description: job.description || "",
    source: job.source || "Manual",
    source_url: job.source_url || "",
  };
  const patch = { jobs: [...jobs, entry], status: "scanned" };
  if (Array.isArray(preMatchScores)) patch.preMatchScores = [...preMatchScores, null]; // keep index-aligned
  await chrome.storage.local.set(patch);
  await ensureDefaultBatch();   // fold the new job's index into "All jobs"
}

// ── Per-batch settings model ───────────────────────────────────────────────────
const DEFAULT_SETTINGS = {
  linkedin: true, github: true, certifications: true, courses: false, projects: false,
  cover_letter: true, post_match: true, individual_cvs: false, bullets: null,
  keyword_level: 2, twist_level: 2, pages: "1", references_line: false, max_group_size: 7,
};
const KW_LABELS = ["Conservative", "Balanced", "Aggressive"];
const TW_LABELS = ["None", "Light", "Cap", "Level 3"];
const openOptions = new Set();   // batch ids whose options panel is open (survives re-render)

function effectiveSettings(batch) { return { ...DEFAULT_SETTINGS, ...((batch && batch.settings) || {}) }; }

function renderBatchOptions(b, globalMax) {
  const s = effectiveSettings(b);
  const id = b.id, esic = esc(id);
  const ck = v => v ? "checked" : "";
  // Universal override: when a global Max jobs per group is set, show the batch's
  // own value disabled (preserved, not overwritten) plus the effective global value.
  const gmaxOn = globalMax !== "" && globalMax != null;
  const gmax = gmaxOn ? Math.max(1, Math.min(10, Math.round(+globalMax) || 7)) : null;
  return `
    <div class="opt-grid">
      <label><input type="checkbox" data-f="linkedin"       data-batch="${esic}" ${ck(s.linkedin)}> LinkedIn</label>
      <label><input type="checkbox" data-f="github"         data-batch="${esic}" ${ck(s.github)}> GitHub</label>
      <label><input type="checkbox" data-f="certifications" data-batch="${esic}" ${ck(s.certifications)}> Certifications</label>
      <label><input type="checkbox" data-f="courses"        data-batch="${esic}" ${ck(s.courses)}> Courses</label>
      <label><input type="checkbox" data-f="projects"       data-batch="${esic}" ${ck(s.projects)}> Projects</label>
      <label><input type="checkbox" data-f="cover_letter"   data-batch="${esic}" ${ck(s.cover_letter)}> Cover letter</label>
      <label><input type="checkbox" data-f="post_match"     data-batch="${esic}" ${ck(s.post_match)}> Post-match README</label>
      <label><input type="checkbox" data-f="individual_cvs" data-batch="${esic}" ${ck(s.individual_cvs)}> One CV per job</label>
      <label><input type="checkbox" data-f="pages2"         data-batch="${esic}" ${ck(s.pages === "2")}> Allow 2 pages</label>
      <label><input type="checkbox" data-f="references_line" data-batch="${esic}" ${ck(s.references_line)}> References line</label>
    </div>
    <div class="opt-num">
      <label>Max jobs per group:
        <input type="number" data-f="max_group_size" data-batch="${esic}" min="1" max="10" value="${s.max_group_size}"${gmaxOn ? " disabled" : ""}>
      </label>
      ${gmaxOn ? `<span class="hint" style="margin-left:6px;">global override active → using ${gmax}</span>` : ""}
    </div>
    <div class="opt-slider">
      <label>Keyword / ATS: <strong class="kw-lab" data-batch="${esic}">${KW_LABELS[s.keyword_level]}</strong></label>
      <input type="range" data-f="keyword_level" data-batch="${esic}" min="0" max="2" value="${s.keyword_level}">
    </div>
    <div class="opt-slider">
      <label>Experience emphasis: <strong class="tw-lab" data-batch="${esic}">${TW_LABELS[s.twist_level]}</strong></label>
      <input type="range" data-f="twist_level" data-batch="${esic}" min="0" max="${s.twist_level >= 3 ? 3 : 2}" value="${s.twist_level}">
      <label class="l3"><input type="checkbox" data-f="twist_l3" data-batch="${esic}" ${ck(s.twist_level >= 3)}> Allow level 3 (stronger reframing — higher scrutiny risk)</label>
    </div>
    <label class="opt-comment">Notes for this batch:
      <textarea data-f="comment" data-batch="${esic}" class="comment-box" rows="2" placeholder="e.g. stress my SQL + dashboards for this group">${esc(b.comment || "")}</textarea>
    </label>`;
}

function readBatchSettings(id) {
  const sec = document.querySelector(`.batch-section[data-batch="${CSS.escape(id)}"]`);
  if (!sec) return null;
  const f = (name) => sec.querySelector(`[data-f="${name}"]`);
  const cb = (name) => !!(f(name) && f(name).checked);
  return {
    linkedin: cb("linkedin"), github: cb("github"), certifications: cb("certifications"),
    courses: cb("courses"), projects: cb("projects"), cover_letter: cb("cover_letter"),
    post_match: cb("post_match"), individual_cvs: cb("individual_cvs"),
    pages: cb("pages2") ? "2" : "1", references_line: cb("references_line"),
    keyword_level: +(f("keyword_level")?.value ?? 2),
    twist_level: +(f("twist_level")?.value ?? 2),
    max_group_size: Math.max(1, Math.min(10, +(f("max_group_size")?.value ?? 7))),
    bullets: null,
  };
}

async function persistBatchSettings(id) {
  const s = readBatchSettings(id);
  if (!s) return;
  const batches = await getBatches();
  const b = batches.find(x => x.id === id);
  if (!b) return;
  b.settings = s;
  await setBatches(batches);
}

async function ensureDefaultBatch() {
  const { jobs = [], batches = [] } = await chrome.storage.local.get(["jobs", "batches"]);
  if (!jobs.length) return;
  const before = JSON.stringify(batches);
  const list = batches.slice();
  let def = list.find(b => b.isDefault);
  if (!def) { def = { id: "all", name: "All jobs", jobIndices: [], comment: "", settings: null, isDefault: true }; list.unshift(def); }
  for (const b of list) b.jobIndices = b.jobIndices.filter(i => i >= 0 && i < jobs.length);
  const assigned = new Set(list.flatMap(b => b.jobIndices));
  const missing = jobs.map((_, i) => i).filter(i => !assigned.has(i));
  if (missing.length) def.jobIndices.push(...missing);
  if (JSON.stringify(list) !== before) await chrome.storage.local.set({ batches: list });
}

async function moveSelectionToNewBatch(name) {
  if (!selection.size) return;
  const { batches = [] } = await chrome.storage.local.get("batches");
  for (const b of batches) b.jobIndices = b.jobIndices.filter(i => !selection.has(i));
  const seq = ((await chrome.storage.local.get("batchSeq")).batchSeq || 0) + 1;
  await chrome.storage.local.set({ batchSeq: seq });
  const def = batches.find(b => b.isDefault);
  batches.push({ id: `b${seq}`, name: name || `Batch ${seq}`, jobIndices: [...selection],
                 comment: "", settings: (def && def.settings) ? { ...def.settings } : null, isDefault: false });
  await chrome.storage.local.set({ batches: batches.filter(b => b.isDefault || b.jobIndices.length) });
  selection.clear(); saveSelection();
}

// Move all selected jobs to an existing destination batch (by id). destId "all"
// is the default "All jobs" batch (the "move back" path). New-batch creation goes
// through moveSelectionToNewBatch. A non-default batch emptied by the move is pruned;
// ensureDefaultBatch keeps the single-membership invariant.
async function moveSelectionToBatch(destId) {
  if (!selection.size) return;
  const { batches = [] } = await chrome.storage.local.get("batches");
  for (const b of batches) b.jobIndices = b.jobIndices.filter(i => !selection.has(i));
  const dest = batches.find(b => b.id === destId);
  if (dest) dest.jobIndices.push(...selection);
  await chrome.storage.local.set({ batches: batches.filter(b => b.isDefault || b.jobIndices.length) });
  await ensureDefaultBatch();
  selection.clear(); saveSelection();
}

async function removeBatch(id) {
  const { batches = [] } = await chrome.storage.local.get("batches");
  const b = batches.find(x => x.id === id);
  if (!b || b.isDefault) return;
  const def = batches.find(x => x.isDefault);
  if (def) def.jobIndices.push(...b.jobIndices);
  await chrome.storage.local.set({ batches: batches.filter(x => x.id !== id) });
}

// Apply the universal "Max jobs per group" override (blank = off) to a settings
// object, so a single global value can override every batch's own max_group_size.
function withGlobalMax(settings, globalMaxGroupSize) {
  if (globalMaxGroupSize === "" || globalMaxGroupSize == null) return settings;
  return { ...settings, max_group_size: Math.max(1, Math.min(10, Math.round(+globalMaxGroupSize) || 7)) };
}

async function generateBatch(id) {
  const { batches = [], jobs = [], globalComment = "", globalMaxGroupSize = "" } = await chrome.storage.local.get(["batches", "jobs", "globalComment", "globalMaxGroupSize"]);
  const b = batches.find(x => x.id === id);
  if (!b || !b.jobIndices.length) { showError(genError, "That batch has no jobs."); return; }
  const batchJobs = b.jobIndices.map(i => jobs[i]).filter(Boolean);
  const comments = [globalComment, b.comment].map(s => (s || "").trim()).filter(Boolean).join("\n\n");
  setProgress(`Generating "${b.name}"…`); showStep("progress");
  chrome.runtime.sendMessage({ action: "generateAll", batches: [{ name: b.name, jobs: batchJobs, settings: withGlobalMax({ ...effectiveSettings(b), comments }, globalMaxGroupSize) }] });
}

async function onGenerateAll() {
  hideError(genError);
  const { batches = [], jobs = [], globalComment = "", globalMaxGroupSize = "" } = await chrome.storage.local.get(["batches", "jobs", "globalComment", "globalMaxGroupSize"]);
  const payloads = batches.map(b => {
    const batchJobs = b.jobIndices.map(i => jobs[i]).filter(Boolean);
    const comments = [globalComment, b.comment].map(s => (s || "").trim()).filter(Boolean).join("\n\n");
    return { name: b.name, jobs: batchJobs, settings: withGlobalMax({ ...effectiveSettings(b), comments }, globalMaxGroupSize) };
  }).filter(p => p.jobs.length);
  if (!payloads.length) { showError(genError, "No batches with jobs to generate."); return; }
  setProgress("Generating all batches…"); showStep("progress");
  chrome.runtime.sendMessage({ action: "generateAll", batches: payloads });
}

// ── Init ──────────────────────────────────────────────────────────────────────
(async () => {
  // Keep background service worker alive while the side panel is open
  chrome.runtime.connect({ name: "keepalive" });

  // Restore the auto-score preference before the first render (default OFF).
  const { autoScore } = await chrome.storage.local.get("autoScore");
  document.getElementById("opt-pre-match").checked = !!autoScore;

  // Restore the auto-pagination preference (default ON when never set).
  const { allPages } = await chrome.storage.local.get("allPages");
  document.getElementById("opt-all-pages").checked = allPages !== false;

  // Restore the instant-read preference (default ON when never set).
  const { instantRead } = await chrome.storage.local.get("instantRead");
  document.getElementById("opt-instant-read").checked = instantRead !== false;

  pingServer();

  const gc = document.getElementById("global-comment");
  chrome.storage.local.get("globalComment").then(({ globalComment }) => { if (globalComment) gc.value = globalComment; });
  gc.addEventListener("input", () => chrome.storage.local.set({ globalComment: gc.value }));

  // Universal "Max jobs per group" — when set, overrides every batch's own value.
  // Blank = off (each batch uses its own). Stored like globalComment; the storage
  // write re-renders the workspace so each batch's Options reflects the override.
  const gm = document.getElementById("global-max-group");
  chrome.storage.local.get("globalMaxGroupSize").then(({ globalMaxGroupSize }) => {
    if (globalMaxGroupSize !== "" && globalMaxGroupSize != null) gm.value = globalMaxGroupSize;
  });
  gm.addEventListener("input", () => {
    const v = gm.value.trim();
    chrome.storage.local.set({
      globalMaxGroupSize: v === "" ? "" : Math.max(1, Math.min(10, Math.round(+v) || 7)),
    });
  });
  gm.addEventListener("change", () => {            // normalize the field to the clamped value on blur
    chrome.storage.local.get("globalMaxGroupSize").then(({ globalMaxGroupSize }) => {
      gm.value = (globalMaxGroupSize === "" || globalMaxGroupSize == null) ? "" : globalMaxGroupSize;
    });
  });

  document.getElementById("btn-scan").addEventListener("click", onScan);
  document.getElementById("btn-add-more").addEventListener("click", onAddMore);
  document.getElementById("btn-scan-page").addEventListener("click", onScanPage);
  document.getElementById("btn-scan-page-2").addEventListener("click", onScanPage);

  // Persist the auto-score preference so it survives panel reopen.
  document.getElementById("opt-pre-match").addEventListener("change", function () {
    chrome.storage.local.set({ autoScore: this.checked });
  });

  // Persist the auto-pagination preference so it survives panel reopen.
  document.getElementById("opt-all-pages").addEventListener("change", function () {
    chrome.storage.local.set({ allPages: this.checked });
  });

  // Persist the instant-read preference so it survives panel reopen.
  document.getElementById("opt-instant-read").addEventListener("change", function () {
    chrome.storage.local.set({ instantRead: this.checked });
  });

  // Manual scoping: Score all / Score selected.
  document.getElementById("btn-score-all").addEventListener("click", () =>
    chrome.runtime.sendMessage({ action: "scoreJobs" }));                  // no indices = all
  document.getElementById("btn-score-selected").addEventListener("click", () => {
    if (!selection.size) { showError(genError, "Select jobs first (checkboxes)."); return; }
    chrome.runtime.sendMessage({ action: "scoreJobs", indices: [...selection] });
  });
  document.getElementById("btn-restart").addEventListener("click", restart);
  document.getElementById("btn-cancel").addEventListener("click", cancelGeneration);
  document.getElementById("btn-rescan").addEventListener("click", restart);
  document.getElementById("btn-back-to-jobs").addEventListener("click", goToWorkspace);
  document.getElementById("btn-view-results").addEventListener("click", () =>
    chrome.storage.local.set({ status: "done" }));
  document.getElementById("btn-generate-all").addEventListener("click", onGenerateAll);

  // On-demand cover letter for a single already-generated CV (results page).
  resultList.addEventListener("click", (e) => {
    const mk = e.target.closest(".btn-make-cl");
    if (mk) { createCoverLetter(mk.dataset.cv, mk); return; }
    const mkj = e.target.closest(".btn-make-cl-job, .btn-regen-cl-job");
    if (mkj) { createCoverLetterForJob(mkj.dataset.cv, +mkj.dataset.job, mkj); }
  });

  // ── Manual job add (shared dialog) ──────────────────────────────────────────
  const mjDialog = document.getElementById("manual-job-dialog");
  const clearManualForm = () => {
    ["mj-title", "mj-company", "mj-location", "mj-desc"].forEach(id => { document.getElementById(id).value = ""; });
    document.getElementById("mj-error").classList.add("hidden");
    document.getElementById("mj-hint").classList.add("hidden");
    document.getElementById("mj-source-line").classList.add("hidden");
    mjSource = "Manual";
    mjSourceUrl = "";
  };
  const openManualDialog = () => openManualDialogPrefilled();
  document.getElementById("manual-job-form").addEventListener("submit", e => e.preventDefault());
  mjDialog.addEventListener("close", clearManualForm);
  document.getElementById("btn-manual-scan").addEventListener("click", openManualDialog);
  document.getElementById("btn-manual-jobs").addEventListener("click", openManualDialog);
  document.getElementById("mj-cancel").addEventListener("click", () => mjDialog.close());
  document.getElementById("mj-add").addEventListener("click", async () => {
    const title    = document.getElementById("mj-title").value.trim();
    const company  = document.getElementById("mj-company").value.trim();
    const location = document.getElementById("mj-location").value.trim();
    const desc     = document.getElementById("mj-desc").value.trim();
    if (!title || !desc) {
      const err = document.getElementById("mj-error");
      err.textContent = "Title and the job posting / description are both required.";
      err.classList.remove("hidden");
      return;
    }
    const description = location ? `Location: ${location}\n\n${desc}` : desc;
    await addManualJob({ title, company, description, source: mjSource, source_url: mjSourceUrl });
    mjDialog.close();   // the close handler clears the form
  });

  document.getElementById("move-dest").addEventListener("change", async function () {
    const dest = this.value;
    if (!dest) return;
    if (!selection.size) { showError(genError, "Select at least one job first (checkboxes)."); this.value = ""; return; }
    if (dest === "__new__") {
      const name = prompt("New batch name:", "Batch");
      if (name !== null) await moveSelectionToNewBatch(name.trim() || undefined);
    } else {
      await moveSelectionToBatch(dest);
    }
    this.value = "";   // reset to placeholder (storage.onChanged re-renders the list)
  });

  document.getElementById("workspace").addEventListener("click", async (e) => {
    const ob = e.target.closest(".btn-batch-options");
    if (ob) {
      const id = ob.dataset.batch;
      const panel = document.getElementById(`batch-options-${id}`);
      if (openOptions.has(id)) { openOptions.delete(id); if (panel) panel.hidden = true; }
      else { openOptions.add(id); if (panel) panel.hidden = false; }
      return;
    }
    const cb = e.target.closest(".job-select");
    if (cb) { const i = +cb.dataset.i; if (cb.checked) selection.add(i); else selection.delete(i); saveSelection(); return; }
    const cp = e.target.closest(".job-copy");
    if (cp) { copyJobDescription(+cp.dataset.i, cp); return; }
    const rm = e.target.closest(".job-remove");
    if (rm) { removeJob(+rm.dataset.index); return; }
    const rt = e.target.closest(".retry");
    if (rt) { retryScore(+rt.dataset.i); return; }
    const sb = e.target.closest(".btn-score-batch");
    if (sb) { const b = (await getBatches()).find(x => x.id === sb.dataset.batch); if (b && b.jobIndices.length) chrome.runtime.sendMessage({ action: "scoreJobs", indices: b.jobIndices }); return; }
    const gb = e.target.closest(".btn-generate-batch");
    if (gb) { generateBatch(gb.dataset.batch); return; }
    const rn = e.target.closest(".btn-batch-rename");
    if (rn) { const batches = await getBatches(); const b = batches.find(x => x.id === rn.dataset.batch); if (!b) return; const n = prompt("Rename batch:", b.name); if (n === null) return; b.name = n.trim() || b.name; await setBatches(batches); return; }
    const rb = e.target.closest(".btn-batch-remove");
    if (rb) { await removeBatch(rb.dataset.batch); return; }
    const tog = e.target.closest(".badge-toggle, .badge.cov, .mm");
    if (tog) { const item = e.target.closest(".job-item"); if (item) { const i = +item.dataset.i; if (expandedRows.has(i)) expandedRows.delete(i); else expandedRows.add(i); item.classList.toggle("expanded"); } return; }
  });

  // Live slider labels (no persist on input)
  document.getElementById("workspace").addEventListener("input", (e) => {
    const t = e.target;
    if (t.dataset?.f === "keyword_level") {
      const lab = document.querySelector(`.kw-lab[data-batch="${CSS.escape(t.dataset.batch)}"]`);
      if (lab) lab.textContent = KW_LABELS[+t.value];
    } else if (t.dataset?.f === "twist_level") {
      const lab = document.querySelector(`.tw-lab[data-batch="${CSS.escape(t.dataset.batch)}"]`);
      if (lab) lab.textContent = TW_LABELS[+t.value];
    }
  });

  // Persist settings on change (and gate L3)
  document.getElementById("workspace").addEventListener("change", async (e) => {
    const t = e.target;
    const id = t.dataset?.batch;
    if (!id || !t.dataset.f) return;
    if (t.dataset.f === "twist_l3") {
      // toggle the twist slider's max between 2 and 3; clamp if needed
      const slider = document.querySelector(`[data-f="twist_level"][data-batch="${CSS.escape(id)}"]`);
      const lab = document.querySelector(`.tw-lab[data-batch="${CSS.escape(id)}"]`);
      if (slider) {
        slider.max = t.checked ? 3 : 2;
        if (!t.checked && +slider.value > 2) slider.value = 2;
        if (lab) lab.textContent = TW_LABELS[+slider.value];
      }
    }
    if (t.dataset.f === "comment") {
      const batches = await getBatches();
      const b = batches.find(x => x.id === id);
      if (b) { b.comment = t.value; await setBatches(batches); }
      return;
    }
    await persistBatchSettings(id);
  });

  // Restore UI from whatever state the background left
  await loadSelection();
  const state = await getState();
  restoreUI(state);

  // Keep UI and log in sync while the side panel is open
  chrome.storage.onChanged.addListener(() => {
    chrome.storage.local.get(null, state => {
      restoreUI(state);
      renderLog(state.logs);
    });
  });

  document.getElementById("btn-clear-log").addEventListener("click", () => {
    chrome.storage.local.set({ logs: [] });
  });

  document.getElementById("btn-export-data").addEventListener("click", () => {
    // Dump the entire chrome.storage.local (jobs, batches, results+cv_data, …) to a
    // scan_dump.json download — the offline audit/edit data source. Same payload as
    // the old DevTools console snippet, now one click.
    chrome.storage.local.get(null, (all) => {
      const blob = new Blob([JSON.stringify(all)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "scan_dump.json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      logLine(`Exported ${(all.jobs || []).length} job(s) + ${(all.results || []).length} result(s) → scan_dump.json`);
    });
  });

  document.getElementById("pool-sort").addEventListener("change", rerenderPool);

  function rerenderPool() {
    chrome.storage.local.get(["jobs", "preMatchScores", "batches", "pagesScanned", "globalMaxGroupSize"], s => {
      renderWorkspace({ jobs: s.jobs, preMatchScores: s.preMatchScores, batches: s.batches, pagesScanned: s.pagesScanned, globalMaxGroupSize: s.globalMaxGroupSize });
    });
  }

  ["filter-score-min","filter-score-max","filter-location","filter-keyword"].forEach(id =>
    document.getElementById(id).addEventListener("input", rerenderPool)
  );

  document.getElementById("select-all").addEventListener("change", function () {
    chrome.storage.local.get(["jobs","preMatchScores"], ({ jobs = [], preMatchScores }) => {
      const visible = jobs.map((j,i)=>i).filter(i => jobPassesFilters(jobs[i], i, preMatchScores));
      if (this.checked) visible.forEach(i => selection.add(i));
      else visible.forEach(i => selection.delete(i));
      saveSelection(); rerenderPool();
    });
  });

  // Render any existing logs on open
  chrome.storage.local.get(["logs"], ({ logs }) => renderLog(logs));
})();

// ── Restore UI from storage ───────────────────────────────────────────────────
function restoreUI(state) {
  if (!state?.status) return;

  switch (state.status) {

    case "scanning": {
      const done  = state.scanProgress || 0;
      const total = state.scanTotal    || "?";
      const page  = state.scanPage ? `${state.scanPage} · ` : "";
      if (state.scanPaused) {
        setProgress(`Paused at ${page}job ${done}/${total} — bring the hiring.cafe tab to the foreground to continue`);
      } else {
        setProgress(`Scanning ${page}job ${done}/${total} — keep the hiring.cafe tab open`);
      }
      showStep("progress");
      break;
    }

    case "scan_error":
      showStep("scan");
      showError(scanError, state.error || "Scan failed.");
      break;

    case "scanned": {
      const ps = state.preMatchScores;
      ensureDefaultBatch();   // fire-and-forget: the resulting storage write re-renders via the observer
      renderWorkspace(state);
      updateViewResultsButton(state);   // forward link to already-generated CVs
      showStep("jobs");
      // Auto-score: ask the SW to score (resumable) at most once per scan session.
      const autoScore = document.getElementById("opt-pre-match")?.checked;
      const aligned = Array.isArray(ps) && ps.length === (state.jobs?.length || 0);
      const hasPendingWork = !aligned || ps.some(s => s === null || (s && s.error));
      if (autoScore && state.jobs?.length && !scoreRequested && hasPendingWork) {
        scoreRequested = true;
        chrome.runtime.sendMessage({ action: "scoreJobs" });
      }
      break;
    }

    case "grouping":
      setProgress("Grouping jobs…");
      showStep("progress");
      break;

    case "generating":
      setProgress(state.currentGroupName || "Generating…");
      showStep("progress");
      break;

    case "done":
      renderResults(state.results);
      showStep("results");
      break;

    case "error":
      renderWorkspace(state);
      updateViewResultsButton(state);
      showStep("jobs");
      showError(genError, state.error || "Generation failed.");
      break;
  }
}

// Show/hide the Workspace "View generated CVs (N) →" link based on whether
// results currently exist in storage (preserved until the next generation nulls them).
function updateViewResultsButton(state) {
  const viewBtn = document.getElementById("btn-view-results");
  if (!viewBtn) return;
  const n = Array.isArray(state?.results) ? state.results.length : 0;
  if (n) { viewBtn.textContent = `View generated CVs (${n}) →`; viewBtn.classList.remove("hidden"); }
  else { viewBtn.classList.add("hidden"); }
}

// ── Server health ─────────────────────────────────────────────────────────────
async function pingServer() {
  try {
    const r = await fetch(`${API}/docs`, { method: "HEAD" });
    serverDot.className = r.ok ? "dot dot-on" : "dot dot-off";
    serverDot.title     = r.ok ? "Server running" : "Server error";
  } catch {
    serverDot.className = "dot dot-off";
    serverDot.title     = "Server not running — start it first";
  }
}

// ── Scan (runs inside content script — survives the side panel closing) ───────
async function onScan() {
  scoreRequested = false;
  expandedRows.clear();
  selection.clear(); saveSelection();
  chrome.storage.local.set({ batches: [] });
  hideError(scanError);

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.url?.includes("hiring.cafe")) {
    showError(scanError, "Please navigate to hiring.cafe/myhiringcafe/tracker first.");
    return;
  }

  // Inject content script if needed
  try {
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
  } catch { /* already injected */ }

  // Show progress immediately
  setProgress("Scanning job 0/? — keep the hiring.cafe tab open");
  showStep("progress");

  const autoPaginate = document.getElementById("opt-all-pages")?.checked === true;
  const instantRead  = document.getElementById("opt-instant-read")?.checked === true;

  // Tell content script to start — it saves progress to storage after every card
  chrome.tabs.sendMessage(tab.id, { action: "startScan", tabId: tab.id, autoPaginate, instantRead }, resp => {
    if (chrome.runtime.lastError || !resp?.ok) {
      showStep("scan");
      showError(scanError, "Could not reach the page. Try refreshing hiring.cafe.");
    }
    // Otherwise content script is now scanning — the side panel just watches storage
  });
}

// ── Add More (append scan from next page) ────────────────────────────────────
async function onAddMore() {
  scoreRequested = false;
  hideError(genError);

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.url?.includes("hiring.cafe")) {
    showError(genError, "Please navigate to the next page on hiring.cafe/myhiringcafe/tracker first.");
    return;
  }

  try {
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
  } catch { /* already injected */ }

  setProgress("Scanning next page — keep the hiring.cafe tab open");
  showStep("progress");

  const instantRead = document.getElementById("opt-instant-read")?.checked === true;
  chrome.tabs.sendMessage(tab.id, { action: "appendScan", tabId: tab.id, instantRead }, resp => {
    if (chrome.runtime.lastError || !resp?.ok) {
      showStep("jobs");
      showError(genError, "Could not reach the page. Try refreshing hiring.cafe.");
    }
  });
}

// ── Filter predicate ──────────────────────────────────────────────────────────
function jobPassesFilters(job, idx, scores) {
  const sc = Array.isArray(scores) ? scores[idx] : undefined;
  const min = parseInt(document.getElementById("filter-score-min")?.value, 10);
  const max = parseInt(document.getElementById("filter-score-max")?.value, 10);
  if (!Number.isNaN(min) || !Number.isNaN(max)) {
    const n = (sc && typeof sc.score === "number") ? sc.score : -1;
    if (!Number.isNaN(min) && n < min) return false;
    if (!Number.isNaN(max) && n > max) return false;
  }
  const loc = (document.getElementById("filter-location")?.value || "").trim().toLowerCase();
  const kw  = (document.getElementById("filter-keyword")?.value  || "").trim().toLowerCase();
  const hay = `${job.title||""} ${job.company||""} ${job.description||""}`.toLowerCase();
  if (loc && !hay.includes(loc)) return false;
  if (kw  && !hay.includes(kw))  return false;
  return true;
}

// ── Render helpers ─────────────────────────────────────────────────────────────

// Muted provenance chip: links to the posting when we have a safe http(s) URL.
// source_url can come from third-party data (e.g. HiringCafe apply_url), so only
// http(s) becomes a real link — never javascript:/data:/etc.
function sourceChip(job) {
  if (!job || !job.source) return "";
  const label = `· ${esc(job.source)}`;
  const url = job.source_url || "";
  return /^https?:\/\//i.test(url)
    ? `<a class="job-source" href="${esc(url)}" target="_blank" rel="noopener">${label}</a>`
    : `<span class="job-source">${label}</span>`;
}

function renderRow(job, idx, scores) {
  const hasScoring = Array.isArray(scores);
  const sc = hasScoring ? scores[idx] : undefined;
  const badge = hasScoring ? renderBadge(sc, idx) : "";
  const expand = hasScoring ? renderExpand(sc) : "";
  const expandClass = expandedRows.has(idx) ? " expanded" : "";
  return `<div class="job-item${expandClass}" data-i="${idx}">
      <input type="checkbox" class="job-select" data-i="${idx}" ${selection.has(idx) ? "checked" : ""}>
      <div class="job-item-info">
        <div class="job-title">${esc(job.title)} ${badge}</div>
        ${job.company
          ? `<div class="job-company">${esc(job.company)} ${sourceChip(job)}</div>`
          : (job.source ? `<div class="job-company">${sourceChip(job)}</div>` : "")}
        ${expand}
      </div>
      ${job.description ? `<button class="job-copy" data-i="${idx}" title="Copy the full job description to the clipboard">Copy JD</button>` : ""}
      <button class="job-remove" data-index="${idx}" title="Remove">&#215;</button>
    </div>`;
}

// Copy a scanned job's full description (exactly the text used for generation) to
// the clipboard, with a brief inline confirmation on the button.
async function copyJobDescription(idx, btn) {
  const { jobs } = await chrome.storage.local.get("jobs");
  const text = (jobs && jobs[idx] && jobs[idx].description) || "";
  if (!text) { flashCopyBtn(btn, "no JD"); return; }
  let ok = false;
  try { await navigator.clipboard.writeText(text); ok = true; }
  catch { ok = fallbackCopyText(text); }
  flashCopyBtn(btn, ok ? "Copied ✓" : "Copy failed");
}

function flashCopyBtn(btn, msg) {
  btn.textContent = msg;
  btn.classList.add("copied");
  clearTimeout(btn._copyTimer);
  btn._copyTimer = setTimeout(() => { btn.textContent = "Copy JD"; btn.classList.remove("copied"); }, 1200);
}

function fallbackCopyText(text) {
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus(); ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch { return false; }
}

// Populate the "Move selected to…" dropdown: + New batch…, All jobs, then each
// user batch. Skipped while the dropdown is focused so it never redraws mid-open.
function renderMoveDest(batches) {
  const sel = document.getElementById("move-dest");
  if (!sel || document.activeElement === sel) return;
  const opts = ['<option value="" disabled selected>Move selected to…</option>',
                '<option value="__new__">+ New batch…</option>'];
  for (const b of (batches || [])) {
    const text = b.isDefault ? "All jobs" : `→ ${b.name}`;
    opts.push(`<option value="${esc(b.id)}">${esc(text)}</option>`);
  }
  sel.innerHTML = opts.join("");
  sel.value = "";
}

function renderWorkspace(state) {
  const jobs = state.jobs || [];
  const scores = state.preMatchScores || null;
  const batches = state.batches || [];
  const host = document.getElementById("workspace");
  if (!host) return;
  if (host.contains(document.activeElement) && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName || "")) return;

  // job-count header (total)
  const countEl = document.getElementById("job-count");
  if (countEl) countEl.textContent = `${jobs.length} job${jobs.length !== 1 ? "s" : ""}`;

  // modal-warn (jobs with no description) — keep B1 behavior
  const empty = jobs.filter(j => !j.description).length;
  if (empty > 0) {
    modalWarn.textContent = `⚠ ${empty}/${jobs.length} job modals failed to open — descriptions will be missing.`;
    modalWarn.classList.remove("hidden");
  } else { modalWarn.classList.add("hidden"); }

  const sortMode = document.getElementById("pool-sort")?.value || "scan";
  host.innerHTML = batches.map(b => {
    let idxs = b.jobIndices.filter(i => i >= 0 && i < jobs.length);
    if (b.isDefault) idxs = idxs.filter(i => jobPassesFilters(jobs[i], i, scores));   // filters: default batch only
    if (sortMode === "coverage") {
      idxs = [...idxs].sort((a, c) => {
        const sa = scores?.[a]?.score, scv = scores?.[c]?.score;
        return ((typeof scv === "number") ? scv : -1) - ((typeof sa === "number") ? sa : -1);
      });
    }
    const rowsHtml = idxs.map(i => renderRow(jobs[i], i, scores)).join("") || `<div class="batch-empty">No jobs.</div>`;
    const extra = b.isDefault ? "" :
      `<button class="btn-batch-rename" data-batch="${esc(b.id)}">rename</button>` +
      `<button class="btn-batch-remove" data-batch="${esc(b.id)}">remove</button>`;
    return `<div class="batch-section" data-batch="${esc(b.id)}">
      <div class="batch-head">
        <span class="batch-name">${esc(b.name)}</span>
        <span class="batch-count">${b.jobIndices.length}</span>
        <span class="batch-buttons">
          <button class="btn-batch-options" data-batch="${esc(b.id)}">Options</button>
          <button class="btn-score-batch" data-batch="${esc(b.id)}">Score</button>
          <button class="btn-generate-batch" data-batch="${esc(b.id)}">Generate</button>
          ${extra}
        </span>
      </div>
      <div class="batch-options" id="batch-options-${esc(b.id)}" ${openOptions.has(b.id) ? "" : "hidden"}>${renderBatchOptions(b, state.globalMaxGroupSize)}</div>
      <div class="batch-list">${rowsHtml}</div>
    </div>`;
  }).join("");
  renderMoveDest(batches);
}

function renderBadge(sc, idx) {
  if (sc == null) return `<span class="badge pending" title="Scoring…">…</span>`;
  if (sc.error)  return `<span class="badge err" title="Scoring failed — click retry">—</span><button class="retry" data-i="${idx}" title="Retry scoring">retry</button>`;
  const score = (typeof sc.score === "number") ? sc.score : 0;
  const cls = score >= 75 ? "high" : score >= 50 ? "mid" : "low";
  const m = (sc.matched || []).length, x = (sc.missing || []).length;
  const gate = (sc.disqualifiers_unmet || []).length
    ? `<span class="badge gate" title="A disqualifier is unmet">gate unmet</span>` : "";
  return `<span class="badge cov score-${cls}">${score}%</span><span class="mm">${m}✓ / ${x}✗</span>${gate}<span class="badge-toggle" title="Show matched / missing">▾</span>`;
}

function renderExpand(sc) {
  if (!sc || sc.error) return "";
  const join = (arr) => (arr && arr.length) ? arr.map(esc).join(", ") : "—";
  const dq = sc.disqualifiers_unmet || [];
  const dqLine = dq.length
    ? `<div class="mm-row"><span class="mm-label gate">Gate unmet:</span> ${join(dq)}</div>` : "";
  return `<div class="job-expand">
    <div class="mm-row"><span class="mm-label ok">Matched:</span> ${join(sc.matched)}</div>
    <div class="mm-row"><span class="mm-label no">Missing:</span> ${join(sc.missing)}</div>
    ${dqLine}
  </div>`;
}

function retryScore(idx) {
  chrome.storage.local.get(["preMatchScores"], ({ preMatchScores }) => {
    if (Array.isArray(preMatchScores)) {
      preMatchScores[idx] = null;                       // show pending immediately
      chrome.storage.local.set({ preMatchScores });
    }
    chrome.runtime.sendMessage({ action: "scoreJobs" }); // resumable: rescore null/error entries
  });
}

function renderResults(results) {
  const list = results || [];
  const byBatch = {};
  list.forEach(r => { (byBatch[r.batch || "Results"] = byBatch[r.batch || "Results"] || []).push(r); });
  resultList.innerHTML = Object.entries(byBatch).map(([batch, items]) => `
    <div class="result-batch">
      <div class="result-batch-name">${esc(batch)}</div>
      ${items.map(r => `
        <div class="result-group">
          <div class="result-group-name">${esc(r.name)}</div>
          <div class="result-job-list">${r.jobs.map((j, ji) => {
            const jcl = (r.job_cl_urls || [])[ji];
            const ctrl = jcl
              ? `<a class="dl-btn cl sm" href="${API}${jcl}" download>Cover letter</a>` +
                `<button class="link-btn btn-regen-cl-job" data-cv="${esc(r.cv_url)}" data-job="${ji}">regenerate</button>`
              : `<button class="dl-btn sm btn-make-cl-job" data-cv="${esc(r.cv_url)}" data-job="${ji}">+ Cover letter</button>`;
            return `<div class="result-job">` +
              `<span class="result-job-title">${esc(j.title)}` +
              `${j.source ? ` <span class="job-source">(${esc(j.source)})</span>` : ""}</span>` +
              `${ctrl}</div>`;
          }).join("")}</div>
          <div class="result-dl">
            <a class="dl-btn" href="${API}${r.cv_url}" download>CV</a>
            ${r.cl_url
              ? `<a class="dl-btn cl" href="${API}${r.cl_url}" download>Cover letter</a>`
              : `<button class="dl-btn btn-make-cl" data-cv="${esc(r.cv_url)}">+ Create cover letter</button>`}
          </div>
        </div>`).join("")}
    </div>`).join("") +
    `<button id="btn-download-zip" class="btn-primary" style="margin-top:12px;width:100%;">Download ZIP</button>`;
  document.getElementById("btn-download-zip").addEventListener("click", () => downloadZip(list));
}

async function downloadZip(results) {
  const btn = document.getElementById("btn-download-zip");
  btn.disabled = true;
  btn.textContent = "Preparing ZIP…";
  try {
    const r   = await fetch(`${API}/bundle`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ results }),
    });
    if (!r.ok) throw new Error(`Server ${r.status}`);
    const { zip_url } = await r.json();
    const a = document.createElement("a");
    a.href     = `${API}${zip_url}`;
    a.download = "cv_bundle.zip";
    a.click();
    btn.textContent = "Download ZIP";
  } catch (e) {
    btn.textContent = "Download failed — retry";
  }
  btn.disabled = false;
}

// Generate a cover letter on demand for one already-generated CV. Writes from the
// exact CV that produced cvUrl (its cv_data + that group's jobs/settings, stored at
// generation time), so the letter matches the CV the user has. On success we write
// cl_url back into the stored result; storage.onChanged re-renders the row into a
// Cover letter download link. The CV PDF is never touched.
async function createCoverLetter(cvUrl, btn) {
  hideError(clError);
  const { results = [] } = await chrome.storage.local.get("results");
  const r = (results || []).find(x => x.cv_url === cvUrl);
  if (!r) return;
  if (!r.cv_data) { showError(clError, "Re-generate this batch to enable cover letters."); return; }
  btn.disabled = true; btn.textContent = "Writing…";
  try {
    const resp = await fetch(`${API}/cover-letter`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cv_data: r.cv_data, jobs: r.jobs, settings: r.settings || {} }),
    });
    if (!resp.ok) throw new Error(`Server ${resp.status}`);
    const { cl_url } = await resp.json();
    const fresh = (await chrome.storage.local.get("results")).results || [];
    const target = fresh.find(x => x.cv_url === cvUrl);
    if (!target) throw new Error("result no longer present");
    target.cl_url = cl_url;
    await chrome.storage.local.set({ results: fresh });
    // No manual button reset — the storage write re-renders the row as a download link.
  } catch (e) {
    btn.disabled = false; btn.textContent = "+ Create cover letter";
    showError(clError, "Couldn't create the cover letter — is the server running?");
  }
}

// Generate a cover letter tailored to ONE job in a group. Sends only that job to
// /cover-letter (so the letter is written for that JD alone) and stores the result
// in the index-aligned job_cl_urls slot on the matching result. Each job owns its
// own slot/button, so creating one never clears another — and any can be regenerated.
async function createCoverLetterForJob(cvUrl, jobIdx, btn) {
  hideError(clError);
  const { results = [] } = await chrome.storage.local.get("results");
  const r = (results || []).find(x => x.cv_url === cvUrl);
  if (!r) return;
  if (!r.cv_data) { showError(clError, "Re-generate this batch to enable cover letters."); return; }
  const job = (r.jobs || [])[jobIdx];
  if (!job) return;
  const orig = btn.textContent;
  btn.disabled = true; btn.textContent = "Writing…";
  try {
    const resp = await fetch(`${API}/cover-letter`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cv_data: r.cv_data, jobs: [job], settings: r.settings || {} }),
    });
    if (!resp.ok) throw new Error(`Server ${resp.status}`);
    const { cl_url } = await resp.json();
    const fresh = (await chrome.storage.local.get("results")).results || [];
    const target = fresh.find(x => x.cv_url === cvUrl);
    if (!target) throw new Error("result no longer present");
    if (!Array.isArray(target.job_cl_urls)) target.job_cl_urls = [];
    target.job_cl_urls[jobIdx] = cl_url;
    await chrome.storage.local.set({ results: fresh });
    // No manual button reset — the storage write re-renders the row as a download link.
  } catch (e) {
    btn.disabled = false; btn.textContent = orig;
    showError(clError, "Couldn't create the cover letter — is the server running?");
  }
}

// ── Utilities ─────────────────────────────────────────────────────────────────
function showStep(name) {
  Object.entries(steps).forEach(([k, el]) => {
    el.className = "step" + (k === name ? " active" : " hidden");
  });
}
function setProgress(msg) { progressMsg.textContent = msg; }
function showError(el, msg) { el.textContent = msg; el.classList.remove("hidden"); }
function hideError(el)      { el.classList.add("hidden"); }

function removeJob(index) {
  chrome.storage.local.get(["jobs", "preMatchScores", "batches"], ({ jobs, preMatchScores, batches }) => {
    const patch = { jobs: (jobs || []).filter((_, i) => i !== index) };
    if (Array.isArray(preMatchScores)) patch.preMatchScores = preMatchScores.filter((_, i) => i !== index);
    if (Array.isArray(batches)) {
      patch.batches = batches.map(b => ({
        ...b,
        jobIndices: b.jobIndices.filter(i => i !== index).map(i => (i > index ? i - 1 : i)),
      })).filter(b => b.isDefault || b.jobIndices.length);
    }
    const ns = new Set();
    selection.forEach(i => { if (i !== index) ns.add(i > index ? i - 1 : i); });
    selection = ns; saveSelection();
    expandedRows.clear(); scoreRequested = false;
    chrome.storage.local.set(patch);
  });
}

function getState() {
  return new Promise(resolve => chrome.storage.local.get(null, resolve));
}

// Non-destructive: return to the Workspace WITHOUT wiping jobs/batches/scores.
// The status flip is what makes the back-navigation stick across storage.onChanged.
function goToWorkspace() {
  chrome.storage.local.set({ status: "scanned" });
}

// Abort the in-flight generation, then return to the Workspace WITHOUT wiping.
// status:"cancelled" makes background.js abort the current fetch; the changed
// genToken makes runGenerationAll's isStale() checks discard the run (so it never
// flips status to "done"). After a short beat we land back on the Workspace.
function cancelGeneration() {
  setProgress("Cancelling…");
  const ts = new Date().toLocaleTimeString();
  chrome.storage.local.get(["logs"], ({ logs }) => {
    const updated = [...(logs || []), { ts, message: "Generation cancelled — back to your jobs." }].slice(-200);
    chrome.storage.local.set({ logs: updated });
  });
  // cancelScan is the durable stop signal the content-script scan watches; it is
  // NOT reverted by the status flip below, so an in-progress scan actually stops.
  chrome.storage.local.set({ status: "cancelled", genToken: "cancel-" + Date.now(), cancelScan: true });
  setTimeout(() => chrome.storage.local.set({ status: "scanned" }), 300);
}

async function restart() {
  // 1. Signal cancel and log it immediately from the side panel (reliable regardless of SW state)
  const ts = new Date().toLocaleTimeString();
  scoreRequested = false;
  expandedRows.clear();
  selection.clear(); saveSelection();
  chrome.storage.local.set({ batches: [] });
  await chrome.storage.local.set({ status: "cancelled", cancelScan: true });
  chrome.storage.local.get(["logs"], ({ logs }) => {
    const updated = [...(logs || []), { ts, message: "Cancelled by user — nothing is running in the background." }].slice(-200);
    chrome.storage.local.set({ logs: updated });
  });

  // 2. Reset UI immediately
  resultList.innerHTML = "";
  const ws = document.getElementById("workspace");
  if (ws) ws.innerHTML = "";
  hideError(scanError);
  hideError(genError);
  modalWarn.classList.add("hidden");
  showStep("scan");
  pingServer();

  // 3. After content script has had time to see the flag and stop (~2s), wipe storage
  //    Keep logs so the user can see what happened
  setTimeout(async () => {
    const { logs } = await new Promise(r => chrome.storage.local.get(["logs"], r));
    await chrome.storage.local.clear();
    if (logs?.length) chrome.storage.local.set({ logs });
  }, 2000);
}

function renderLog(logs) {
  const el = document.getElementById("log-list");
  if (!logs?.length) { el.innerHTML = '<span class="log-empty">No activity yet.</span>'; return; }
  el.innerHTML = logs.map(l =>
    `<div class="log-line"><span class="log-ts">${esc(l.ts)}</span> ${esc(l.message)}</div>`
  ).join("");
  el.scrollTop = el.scrollHeight;
}

function esc(str) {
  return String(str).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
}
