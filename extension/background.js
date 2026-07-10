const API = "http://127.0.0.1:8000";

// ── Keep service worker alive while the side panel is open ────────────────────
chrome.runtime.onConnect.addListener(port => {
  if (port.name === "keepalive") port.onDisconnect.addListener(() => {});
});

// Open the side panel when the toolbar icon is clicked.
try {
  chrome.sidePanel?.setPanelBehavior?.({ openPanelOnActionClick: true })
    .catch((e) => console.warn("setPanelBehavior failed:", e));
} catch (e) { console.warn("sidePanel API unavailable:", e); }

// ── Alarm-based keepalive (survives the side panel closing) ───────────────────
// Chrome may terminate the SW after 30s of inactivity. Alarms wake it back up.
// We reschedule every 20s while status is grouping/generating.
function scheduleKeepalive() {
  chrome.alarms.create("sw-keepalive", { delayInMinutes: 20 / 60 });
}
chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm.name !== "sw-keepalive") return;
  chrome.storage.local.get(["status"], ({ status }) => {
    if (status === "generating" || status === "grouping") scheduleKeepalive();
  });
});

// ── Detect orphaned generation from a previous (terminated) run ───────────────
chrome.storage.local.get(["status"], ({ status }) => {
  if (status === "generating" || status === "grouping") {
    addLog("Background was restarted mid-generation — please start over.");
    patchStorage({ status: "error", error: "Generation was interrupted (background restarted). Please start over." });
  }
});

// ── Abort any in-flight fetch the moment the user hits Cancel ─────────────────
let currentController = null;
chrome.storage.onChanged.addListener((changes) => {
  const newStatus = changes.status?.newValue;
  if (newStatus === "cancelled") {
    if (currentController) { currentController.abort(); currentController = null; }
    scoreAbort?.abort();
  } else if (newStatus === "scanning") {
    // A new or appended scan supersedes any in-flight scoring.
    scoreAbort?.abort();
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.action === "generateAll") {
    runGenerationAll(msg.batches || []);
    sendResponse({ ok: true });
  }
  if (msg.action === "scoreJobs") {
    runScoring(Date.now().toString(), msg.indices || null);
    sendResponse({ ok: true });
  }
  if (msg.action === "clearState") {
    scoreAbort?.abort();
    chrome.storage.local.clear();
    sendResponse({ ok: true });
  }
  if (msg.action === "clickCard") {
    // Run click in the page's MAIN JS world so React's event system fires correctly
    chrome.scripting.executeScript({
      target: { tabId: msg.tabId },
      world: "MAIN",
      func: clickCardInPage,
      args: [msg.cardIndex],
    }).then(results => {
      sendResponse({ ok: true, result: results[0]?.result ?? "no-result" });
    }).catch(err => {
      sendResponse({ ok: false, error: err.message });
    });
    return true; // Keep channel open for async response
  }
  if (msg.action === "clickNextPage") {
    // Click the pager's Next button in the MAIN world, same reasoning as clickCard.
    chrome.scripting.executeScript({
      target: { tabId: msg.tabId },
      world: "MAIN",
      func: clickNextPageInPage,
    }).then(results => {
      sendResponse({ ok: true, result: results[0]?.result ?? "no-result" });
    }).catch(err => {
      sendResponse({ ok: false, error: err.message });
    });
    return true; // Keep channel open for async response
  }
  if (msg.action === "extractJobs") {
    // Read saved jobs from the page's React data in the MAIN world (the __reactFiber$
    // props that hold the full job objects are only reachable from the page context).
    chrome.scripting.executeScript({
      target: { tabId: msg.tabId },
      world: "MAIN",
      func: readSavedJobsFromPage,
    }).then(results => {
      sendResponse({ ok: true, result: results[0]?.result ?? null });
    }).catch(err => {
      sendResponse({ ok: false, error: err.message });
    });
    return true; // Keep channel open for async response
  }
  return true;
});

// ── Click logic injected into page's MAIN world ───────────────────────────────
// HiringCafe cards have TWO states:
//   Normal: just card content
//   Hovered: React adds a <div class="absolute ... cursor-zoom-in"> overlay that
//            IS the modal trigger — it covers the card and has the React onClick.
//
// Strategy:
//   1. Dispatch hover events → React renders the cursor-zoom-in overlay
//   2. Wait (async) for that overlay to appear in the DOM
//   3. Click the dark-bg child of the overlay (safe, no buttons there)
async function clickCardInPage(cardIndex) {
  function getSpans() {
    const byContainer = [...document.querySelectorAll("div.mt-4 > span.font-bold")];
    if (byContainer.length > 0) return byContainer;
    const s2 = [...document.querySelectorAll("span.font-bold.text-start.line-clamp-2")];
    const s3 = [...document.querySelectorAll("span.font-bold.text-start.line-clamp-3")];
    return [...new Set([...s2, ...s3])];
  }

  const span = getSpans()[cardIndex];
  if (!span) return "span-not-found";

  // The inner container with overflow-hidden is what React watches for hover
  const inner = span.closest("div[class*='overflow-hidden']") || span.closest("div.bg-white") || span;

  inner.scrollIntoView({ block: "center", behavior: "instant" });
  // Let scroll settle before reading coordinates
  await new Promise(r => setTimeout(r, 80));

  const rect = inner.getBoundingClientRect();
  const cx = rect.left + rect.width  / 2;
  const cy = rect.top  + rect.height / 2;

  const mk = (type, extra = {}) => new MouseEvent(type, {
    bubbles: true, cancelable: true, view: window,
    clientX: cx, clientY: cy,
    screenX: cx + window.screenX, screenY: cy + window.screenY,
    ...extra,
  });

  // Step 1 — trigger hover state
  inner.dispatchEvent(mk("pointerover"));
  inner.dispatchEvent(mk("pointerenter", { bubbles: false }));
  inner.dispatchEvent(mk("mouseover"));
  inner.dispatchEvent(mk("mouseenter",   { bubbles: false }));
  inner.dispatchEvent(mk("pointermove"));
  inner.dispatchEvent(mk("mousemove"));

  // Step 2 — wait for React to render the cursor-zoom-in overlay (up to 2s)
  const overlay = await new Promise(resolve => {
    const deadline = Date.now() + 2000;
    const tick = () => {
      const el = inner.querySelector('[class*="cursor-zoom-in"]');
      if (el) return resolve(el);
      if (Date.now() > deadline) return resolve(null);
      setTimeout(tick, 40);
    };
    setTimeout(tick, 30); // first check after 30ms (one React batch)
  });

  if (!overlay) {
    // Overlay never appeared — fall back to clicking the inner container
    inner.dispatchEvent(mk("pointerdown", { button: 0, buttons: 1 }));
    inner.dispatchEvent(mk("mousedown",   { button: 0, buttons: 1 }));
    inner.dispatchEvent(mk("pointerup",   { button: 0, buttons: 0 }));
    inner.dispatchEvent(mk("mouseup",     { button: 0, buttons: 0 }));
    inner.dispatchEvent(mk("click",       { button: 0, buttons: 0 }));
    return "no-overlay-fallback";
  }

  // Step 3 — click the dark-bg child of the overlay.
  // The overlay contains: (a) a full-card dark bg div, (b) action buttons at top-left
  // and bottom. The dark bg div is safe to click — no buttons overlap it in the center.
  const darkBg = overlay.querySelector('[class*="bg-black"]') || overlay;

  const oRect = darkBg.getBoundingClientRect();
  const ox = oRect.left + oRect.width  / 2;
  const oy = oRect.top  + oRect.height / 2;

  const mk2 = (type, extra = {}) => new MouseEvent(type, {
    bubbles: true, cancelable: true, view: window,
    clientX: ox, clientY: oy,
    screenX: ox + window.screenX, screenY: oy + window.screenY,
    ...extra,
  });

  darkBg.dispatchEvent(mk2("pointerdown", { button: 0, buttons: 1 }));
  darkBg.dispatchEvent(mk2("mousedown",   { button: 0, buttons: 1 }));
  darkBg.dispatchEvent(mk2("pointerup",   { button: 0, buttons: 0 }));
  darkBg.dispatchEvent(mk2("mouseup",     { button: 0, buttons: 0 }));
  darkBg.dispatchEvent(mk2("click",       { button: 0, buttons: 0 }));

  return `overlay-click@(${Math.round(ox)},${Math.round(oy)})`;
}

// ── Click the pager's "Next" button, injected into the page's MAIN world ──────
function clickNextPageInPage() {
  const span = [...document.querySelectorAll("span")]
    .find(s => /^Page\s+\d+\s+of\s+\d+$/i.test(s.textContent.trim()));
  const scope = span ? span.parentElement : document;
  const btn = [...scope.querySelectorAll("button")]
    .find(b => /^next$/i.test(b.textContent.replace(/\s+/g, " ").trim()));
  if (!btn) return "no-next-button";
  if (btn.disabled) return "next-disabled";
  btn.scrollIntoView({ block: "center", behavior: "instant" });
  btn.click();
  return "next-clicked";
}

// ── Read saved jobs from the page's React data, injected into the MAIN world ──
// hiring.cafe (Next.js) keeps the full saved-job objects in React memory: each job
// card's component has a `jobs` prop holding objects with `job_information`
// (title + full HTML description), `v5_processed_job_data` (company, location,
// comp, seniority, tools…) and `enriched_company_data`. We read them directly —
// no modal opening, no network — and map to the same { title, company, description }
// shape the modal scrape produces. Returns { jobs, total, misses }.
function readSavedJobsFromPage() {
  function getSpans() {
    const byContainer = [...document.querySelectorAll("div.mt-4 > span.font-bold")];
    if (byContainer.length > 0) return byContainer;
    const s2 = [...document.querySelectorAll("span.font-bold.text-start.line-clamp-2")];
    const s3 = [...document.querySelectorAll("span.font-bold.text-start.line-clamp-3")];
    return [...new Set([...s2, ...s3])];
  }
  function fiberOf(el) {
    if (!el) return null;
    const k = Object.keys(el).find(k => k.startsWith("__reactFiber$") || k.startsWith("__reactInternalInstance$"));
    return k ? el[k] : null;
  }
  function isJobObj(o) {
    return o && typeof o === "object" && !Array.isArray(o)
      && ("v5_processed_job_data" in o || "job_information" in o) && "objectID" in o;
  }
  function findJob(span) {
    let n = fiberOf(span.closest("div.bg-white") || span.closest("div") || span), hop = 0;
    while (n && hop < 40) {
      const p = n.memoizedProps;
      if (p && typeof p === "object") {
        for (const v of Object.values(p)) {
          if (Array.isArray(v) && v.length && isJobObj(v[0])) return v[0];
          if (isJobObj(v)) return v;
        }
      }
      n = n.return; hop++;
    }
    return null;
  }
  function htmlToText(html) {
    if (!html) return "";
    const div = document.createElement("div");
    div.innerHTML = html;
    div.querySelectorAll("br").forEach(br => br.replaceWith("\n"));
    div.querySelectorAll("li").forEach(li => { li.prepend("• "); li.append("\n"); });
    div.querySelectorAll("p,div,section,h1,h2,h3,h4,h5,h6,tr,ul,ol").forEach(el => el.append("\n"));
    return (div.textContent || "").replace(/\n{3,}/g, "\n\n").replace(/[ \t]+\n/g, "\n").trim();
  }
  function mapJob(j) {
    const v = j.v5_processed_job_data || {};
    const ji = j.job_information || {};
    const ec = j.enriched_company_data || {};
    const title = ji.title || v.core_job_title || ji.job_title_raw || "";
    const company = (ec && ec.name) || v.company_name || "";
    const location = v.formatted_workplace_location || "";
    const fullDesc = htmlToText(ji.description || "");
    const parts = [];
    if (location) parts.push("Location: " + location);
    const details = [];
    if (v.workplace_type) details.push(v.workplace_type);
    if (Array.isArray(v.commitment) && v.commitment.length) details.push(v.commitment.join("/"));
    if (v.seniority_level) details.push(v.seniority_level);
    if (v.role_type) details.push(v.role_type);
    if (v.job_category) details.push(v.job_category);
    const cur = v.listed_compensation_currency || "";
    const lo = v.yearly_min_compensation, hi = v.yearly_max_compensation;
    if (lo || hi) details.push((cur + " " + (lo || "") + (hi ? ("-" + hi) : "") + "/yr").trim());
    if (details.length) parts.push("Details: " + details.join(" | "));
    if (v.requirements_summary) parts.push("Requirements: " + v.requirements_summary);
    if (Array.isArray(v.technical_tools) && v.technical_tools.length) parts.push("Tools: " + v.technical_tools.join(", "));
    if (fullDesc) parts.push(fullDesc);
    const source_url = (ji && ji.apply_url) || j.apply_url || v.apply_url || "";
    return { title, company, description: parts.filter(Boolean).join("\n\n"), source: "HiringCafe", source_url };
  }
  try {
    const spans = getSpans();
    const jobs = [];
    let misses = 0;
    for (const s of spans) {
      const j = findJob(s);
      if (j && (j.job_information?.description || j.v5_processed_job_data)) jobs.push(mapJob(j));
      else misses++;
    }
    return { jobs, total: spans.length, misses };
  } catch (e) {
    return { jobs: [], total: 0, misses: -1, error: String((e && e.message) || e) };
  }
}

// ── Generation (API calls — fast enough that service worker survives) ─────────
const GEN_CONCURRENCY = 2;   // heavy gpt-5.1 calls — a couple of batches at a time

async function mapPool(items, limit, fn) {
  const out = []; let i = 0;
  async function worker() { while (i < items.length) { const k = i++; out[k] = await fn(items[k], k); } }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return out;
}

// batches: [{ name, jobs:[...], settings:{...incl. comments} }]
async function runGenerationAll(batches) {
  const genToken = Date.now().toString();
  scheduleKeepalive();
  await patchStorage({ status: "grouping", results: null, error: null, genToken });
  await addLog(`Generation started — ${batches.length} batch(es)`);

  function isStale() {
    return new Promise(resolve => {
      chrome.storage.local.get(["status", "genToken"], ({ status, genToken: stored }) => {
        resolve(status === "cancelled" || stored !== genToken);
      });
    });
  }

  let doneCount = 0, failedCount = 0;
  try {
    await patchStorage({ status: "generating", currentGroupName: "Starting…" });
    const nested = await mapPool(batches, GEN_CONCURRENCY, async (bp) => {
      if (await isStale()) return [];
      let groups;
      if (bp.settings && bp.settings.individual_cvs) {
        groups = bp.jobs.map((j, i) => ({ name: j.title, job_indices: [i] }));
        await addLog(`[${bp.name}] individual mode — ${groups.length} CV(s)`);
      } else if (bp.jobs.length <= 1) {
        // Nothing to cluster — skip /group (which can hallucinate extra/empty groups for 1 job).
        groups = bp.jobs.map((j, i) => ({ name: j.title, job_indices: [i] }));
        await addLog(`[${bp.name}] single job — no grouping needed`);
      } else {
        await addLog(`[${bp.name}] grouping ${bp.jobs.length} job(s)…`);
        const g = await post("/group", { jobs: bp.jobs, max_group_size: bp.settings?.max_group_size ?? 7 });
        groups = g.groups;
        await addLog(`[${bp.name}] ${groups.length} group(s)`);
      }
      const out = [];
      for (const group of groups) {
        if (await isStale()) break;
        const groupJobs = group.job_indices.map(i => bp.jobs[i]).filter(Boolean);
        if (!groupJobs.length) { await addLog(`[${bp.name}] skipping empty group "${group.name}"`); continue; }
        await addLog(`[${bp.name}] generating "${group.name}" (${groupJobs.length} job(s))…`);
        // Resilience: one group failing (server 4xx/5xx, malformed JSON, or a
        // timeout) must NOT discard the whole run's progress — log it and move on,
        // mirroring the scoring path's error sentinel. A genuine user cancel or a
        // newer run supersede (isStale) still re-throws to abort cleanly.
        try {
          const { cv_url, cl_url, justification, match_scores, cv_data } = await post("/generate", { jobs: groupJobs, settings: bp.settings });
          out.push({ batch: bp.name, name: group.name, jobs: groupJobs, cv_url, cl_url, justification, match_scores, cv_data, settings: bp.settings, job_cl_urls: [] });
          doneCount++;
          await patchStorage({ currentGroupName: `${doneCount} CV(s) generated…` });
          await addLog(`  CV ready → ${cv_url}`);
        } catch (err) {
          if (await isStale()) throw err;   // user cancelled / superseded -> abort the run
          failedCount++;
          await addLog(`  ✗ "${group.name}" failed (${err.message}) — skipped; batch continues`);
        }
      }
      return out;
    });
    if (await isStale()) { await addLog("Generation superseded — discarding."); return; }
    const results = nested.flat();
    await patchStorage({ status: "done", results });
    await addLog(`All done! ${results.length} CV(s) across ${batches.length} batch(es).`
      + (failedCount ? ` ${failedCount} group(s) failed and were skipped — see log above.` : ""));
  } catch (err) {
    if (err.message === "__CANCELLED__" || await isStale()) return;
    await addLog("ERROR: " + err.message);
    await patchStorage({ status: "error", error: err.message });
  } finally {
    chrome.alarms.clear("sw-keepalive");
  }
}

// ── JD-coverage scoring (SW-owned, cancellable, throttled, resumable) ─────────
// Fixes the "score never appears" bug: scoring lives here, not in the panel, so
// closing the panel never orphans it. preMatchScores[] is index-aligned to jobs[]:
//   null = pending, {error:true} = failed (retry-able), else the /match result.
let scoreAbort = null;            // AbortController for in-flight /match calls
const SCORE_CONCURRENCY = 3;      // a few at a time, don't hammer the local server
const SCORE_RETRIES = 2;          // per-job network retries before the error sentinel

async function scoreOneJob(job, signal) {
  for (let attempt = 0; attempt <= SCORE_RETRIES; attempt++) {
    try {
      const r = await fetch(`${API}/match`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job }),
        signal,
      });
      if (r.ok) return await r.json();
    } catch (e) {
      if (signal.aborted) throw e;   // aborted -> stop retrying, bubble up
    }
  }
  return { error: true };            // sentinel -> renders "—" + retry
}

async function runScoring(scoreToken, indices = null) {
  const data = await chrome.storage.local.get(["jobs", "preMatchScores"]);
  const jobs = data.jobs || [];
  if (!jobs.length) return;

  scoreAbort?.abort();
  scoreAbort = new AbortController();
  const signal = scoreAbort.signal;

  const scores = (Array.isArray(data.preMatchScores) && data.preMatchScores.length === jobs.length)
    ? data.preMatchScores.slice()
    : new Array(jobs.length).fill(null);
  await chrome.storage.local.set({ preMatchScores: scores, scoreToken });

  // Scope: given indices (subset) or all jobs; only (re)score pending/errored in scope.
  const scope = Array.isArray(indices) && indices.length
    ? indices.filter(i => i >= 0 && i < jobs.length)
    : jobs.map((_, i) => i);
  const todo = scope.filter(i => { const s = scores[i]; return s === null || (s && s.error); });
  if (!todo.length) return;

  let next = 0;
  async function worker() {
    while (next < todo.length) {
      const i = todo[next++];
      if (signal.aborted) return;
      const result = await scoreOneJob(jobs[i], signal).catch(() => ({ error: true }));
      if (signal.aborted) return;
      const cur = await chrome.storage.local.get("scoreToken");
      if (cur.scoreToken !== scoreToken) return;
      scores[i] = result;
      await chrome.storage.local.set({ preMatchScores: scores });
    }
  }
  await Promise.all(Array.from({ length: Math.min(SCORE_CONCURRENCY, todo.length) }, worker));
}

// ── Helpers ───────────────────────────────────────────────────────────────────
// set() merges top-level keys, so write the patch directly. The old
// read-all-then-write-all pattern raced with concurrent writers (the panel and
// parallel generation workers) and could silently clobber each other's keys.
function patchStorage(patch) {
  return new Promise(resolve => chrome.storage.local.set(patch, resolve));
}

function addLog(message) {
  const ts = new Date().toLocaleTimeString();
  return new Promise(resolve => {
    chrome.storage.local.get(["logs"], ({ logs }) => {
      const updated = [...(logs || []), { ts, message }].slice(-200);
      chrome.storage.local.set({ logs: updated }, resolve);
    });
  });
}

function isCancelled() {
  return new Promise(resolve => {
    chrome.storage.local.get(["status"], ({ status }) => resolve(status === "cancelled"));
  });
}

async function post(path, body, timeoutMs = 300000) {
  currentController = new AbortController();
  const timer = setTimeout(() => currentController.abort(), timeoutMs);
  try {
    const r = await fetch(API + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: currentController.signal,
    });
    if (!r.ok) {
      const text = await r.text();
      throw new Error(`Server ${r.status}: ${text.slice(0, 300)}`);
    }
    return r.json();
  } catch (err) {
    if (err.name === "AbortError") throw new Error("__CANCELLED__");
    throw err;
  } finally {
    clearTimeout(timer);
    currentController = null;
  }
}
