// ── Message listener ──────────────────────────────────────────────────────────
let myTabId = null;

// ── Pool dedup (within-scan) ──────────────────────────────────────────────────
const jobKey = (j) => `${(j.title || "").trim().toLowerCase()}|${(j.company || "").trim().toLowerCase()}`;
function dedupJobs(arr) {
  const seen = new Set();
  const out = [];
  for (const j of arr) {
    const k = jobKey(j);
    if (seen.has(k)) continue;   // keep first occurrence
    seen.add(k);
    out.push(j);
  }
  return out;
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.action === "ping") {
    sendResponse({ ok: true });
    return true;
  }
  if (msg.action === "startScan") {
    myTabId = msg.tabId;
    const total = getJobTitleSpans().length;
    sendResponse({ ok: true, total });
    runScan(false, msg.autoPaginate === true, msg.instantRead === true);
    return true;
  }
  if (msg.action === "appendScan") {
    // Manual "Scan Next Page" is always a single page — the escape hatch.
    myTabId = msg.tabId;
    const total = getJobTitleSpans().length;
    sendResponse({ ok: true, total });
    runScan(true, false, msg.instantRead === true);
    return true;
  }
});

// ── Selector — always re-queried fresh to survive React re-renders ────────────
function getJobTitleSpans() {
  // Tier 1 (known-good): title spans inside the card container.
  const byContainer = [...document.querySelectorAll("div.mt-4 > span.font-bold")];
  if (byContainer.length > 0) return byContainer;

  // Tier 2 (known-good): line-clamped bold title spans.
  const s2 = [...document.querySelectorAll("span.font-bold.text-start.line-clamp-2")];
  const s3 = [...document.querySelectorAll("span.font-bold.text-start.line-clamp-3")];
  const clamped = [...new Set([...s2, ...s3])];
  if (clamped.length > 0) return clamped;

  // Tier 3 (resilient fallback): looser bold start-aligned spans so a single
  // Tailwind class change doesn't zero out the scan entirely.
  return [...new Set([
    ...document.querySelectorAll("span.font-bold.text-start"),
    ...document.querySelectorAll("div.mt-4 span.font-bold"),
  ])];
}

// ── Main scan — runs inside the hiring.cafe tab ───────────────────────────────
async function runScan(append = false, autoPaginate = false, instantRead = false) {
  let total = getJobTitleSpans().length;

  if (total === 0) {
    await addLog("ERROR: 0 job cards found — are you on the Saved/Tracker tab?");
    await patchStorage({ status: "scan_error", error: "0 job cards found — open hiring.cafe/myhiringcafe/tracker (the Saved/Tracker tab) with jobs visible, then scan again." });
    return;
  }

  // In append mode, preserve jobs and page count from previous scans
  let priorJobs = [];
  let priorPages = 0;
  let priorScores = [];
  if (append) {
    const stored = await new Promise(resolve => chrome.storage.local.get(["jobs", "pagesScanned", "preMatchScores"], resolve));
    priorJobs = stored.jobs || [];
    priorPages = stored.pagesScanned || 1;
    priorScores = Array.isArray(stored.preMatchScores) ? stored.preMatchScores : [];
    await addLog(`Appending to ${priorJobs.length} existing jobs (page ${priorPages + 1})`);
  }

  await patchStorage({ status: "scanning", scanProgress: 0, scanTotal: total, cancelScan: false, scanPaused: false });
  if (!append) await patchStorage({ jobs: [], pagesScanned: 0, preMatchScores: null });

  const newJobs = [];
  let modalFailures = 0;
  let pagesDone = 0;

  // Outer loop: scan the current page's cards, then — if auto-pagination is on —
  // click the pager's Next button and repeat until there are no more pages.
  while (true) {
    if (await isCancelled()) { await addLog("Scan cancelled."); return; }
    total = getJobTitleSpans().length;
    if (total === 0) { await addLog("No job cards on this page — stopping."); break; }

    const info = pagerInfo();
    const pageText = info ? info.text : null;
    await patchStorage({ scanProgress: 0, scanTotal: total, scanPage: pageText });

    // ── Fast path: read every job straight from the page's React data (no modals) ──
    // The full job objects (incl. the complete description) live in the page's memory.
    // We only fall through to the modal scrape if instant read is off, unavailable, or
    // doesn't cover every card on the page — so a posting is never silently dropped.
    if (instantRead) {
      const fast = await extractJobsViaMain();
      if (fast && Array.isArray(fast.jobs) && fast.jobs.length === total && fast.misses === 0) {
        await addLog(`Read ${fast.jobs.length} jobs instantly${pageText ? ` on ${pageText}` : ""} — no modals.`);
        for (const job of fast.jobs) newJobs.push(job);
        await patchStorage({ scanProgress: total, jobs: dedupJobs([...priorJobs, ...newJobs]) });
        pagesDone++;
        if (!autoPaginate) break;
        const advanced = await goToNextPage();
        if (!advanced) break;
        continue;
      }
      await addLog(fast && fast.jobs && fast.jobs.length
        ? `Instant read covered ${fast.jobs.length}/${total} — opening modals for this page instead.`
        : `Instant read unavailable — opening modals.`);
    }

    await addLog(`Found ${total} job cards${pageText ? ` on ${pageText}` : " on this page"} — opening each one now`);

    for (let i = 0; i < total; i++) {
      if (await isCancelled()) { await addLog("Scan cancelled."); return; }

      // Don't touch the page while it's hidden — layout/timers pause and modals
      // stack up. Wait for the foreground, then re-check cancel.
      await waitUntilVisible();
      if (await isCancelled()) { await addLog("Scan cancelled."); return; }

      const spans = getJobTitleSpans();
      const titleSpan = spans[i];

      if (!titleSpan) {
        await addLog(`  WARNING: card ${i + 1} not found in DOM — skipping`);
        continue;
      }

      const title = titleSpan.textContent.trim();
      const card  = titleSpan.closest("div.bg-white") || titleSpan.closest("div.rounded-xl");
      const cardCompany = card?.querySelector("span.line-clamp-3 span.font-bold")?.textContent.trim() || "";

      await addLog(`[${i + 1}/${total}] Opening: ${title}`);
      await patchStorage({ scanProgress: i + 1 });

      // Scroll card into view first (MAIN world also scrolls, but belt-and-suspenders)
      titleSpan.scrollIntoView({ block: "center", behavior: "instant" });
      await sleep(50);

      // Bail before opening a modal if the user cancelled during the scroll settle,
      // so cancel doesn't leave one more job flashing open and closed.
      if (await isCancelled()) { await addLog("Scan cancelled."); return; }

      // Never start a card with a modal still open: findOpenModal() would hand back
      // the stale dialog, we'd re-extract the previous job, and dedup would silently
      // drop this one (the "missing postings" bug). Force any leftover modal shut.
      await ensureModalClosed();

      // Ask background to click in the page's JS context (MAIN world). Bounded retry:
      // re-click once if the modal doesn't appear, instead of a single fixed 5s wait.
      let modal = null;
      const ATTEMPTS = 2;
      for (let attempt = 1; attempt <= ATTEMPTS && !modal; attempt++) {
        const clickResult = await clickCardViaMain(i);
        await addLog(`  Click result: ${clickResult}`);
        modal = await waitFor(() => findOpenModal(), 3000);
        if (!modal && attempt < ATTEMPTS) {
          await addLog(`  Details didn't open (attempt ${attempt}/${ATTEMPTS}) — retrying`);
          await sleep(400);
        }
      }

      if (modal) {
        await sleep(150);   // let the modal's article/prose finish rendering before we read it
        const job = extractFromModal(modal, title, cardCompany);
        newJobs.push(job);
        await addLog(`  Got: ${job.title} @ ${job.company || "?"}`);
        // Confirm the modal actually closes before the next card, so they can't stack.
        const closed = await ensureModalClosed();
        if (!closed) await addLog("  WARNING: job details didn't close — forcing it shut before the next job");
      } else {
        modalFailures++;
        await addLog(`  WARNING: could not open job details for "${title}" — saving card data only (partial)`);
        newJobs.push({ title, company: cardCompany, description: "", partial: true, source: "HiringCafe", source_url: "" });
      }

      await patchStorage({ jobs: dedupJobs([...priorJobs, ...newJobs]) });
    }

    pagesDone++;

    if (!autoPaginate) break;
    const advanced = await goToNextPage();   // clicks Next + waits for the new page; false at the last page
    if (!advanced) break;
  }

  if (modalFailures > 0 && modalFailures === newJobs.length) {
    await addLog("WARNING: couldn't open job details for any job (page layout may have changed) — saved titles/companies only.");
  }

  const allJobs = dedupJobs([...priorJobs, ...newJobs]);
  const pagesScanned = priorPages + pagesDone;
  const pageNote = pagesScanned > 1 ? ` (${allJobs.length} total across ${pagesScanned} pages)` : "";
  await addLog(`Scan complete — ${newJobs.length} jobs collected${pageNote}`);

  const finalPatch = { status: "scanned", jobs: allJobs, pagesScanned, scanPage: null, scanPaused: false };
  if (append) {
    // Preserve prior scores by job identity so appending a page doesn't re-score
    // (and re-bill) jobs already scored; only genuinely new jobs start as null/pending.
    const byKey = new Map();
    priorJobs.forEach((j, i) => { if (priorScores[i] !== undefined) byKey.set(jobKey(j), priorScores[i]); });
    finalPatch.preMatchScores = allJobs.map(j => byKey.has(jobKey(j)) ? byKey.get(jobKey(j)) : null);
  }
  await patchStorage(finalPatch);
}

// ── Click via MAIN world (background injects into page JS context) ────────────
function clickCardViaMain(cardIndex) {
  return new Promise(resolve => {
    if (!myTabId) {
      // Fallback if tabId not set: direct click
      const spans = getJobTitleSpans();
      spans[cardIndex]?.click();
      resolve("direct-fallback");
      return;
    }
    chrome.runtime.sendMessage(
      { action: "clickCard", tabId: myTabId, cardIndex },
      resp => {
        if (chrome.runtime.lastError) {
          // Background unavailable — fall back to direct click
          const spans = getJobTitleSpans();
          spans[cardIndex]?.click();
          resolve("direct-fallback-no-bg");
        } else {
          resolve(resp?.result || "bg-click-ok");
        }
      }
    );
  });
}

// ── Pagination ────────────────────────────────────────────────────────────────
// The pager at the bottom of the tracker: [First] [Prev] "Page X of Y" [Next].
// "Page X of Y" is the most stable anchor, so we locate everything relative to it.
function getPagerSpan() {
  return [...document.querySelectorAll("span")]
    .find(s => /^Page\s+\d+\s+of\s+\d+$/i.test(s.textContent.trim())) || null;
}
function pagerInfo() {
  const span = getPagerSpan();
  const m = span && span.textContent.trim().match(/Page\s+(\d+)\s+of\s+(\d+)/i);
  return m ? { current: +m[1], total: +m[2], text: span.textContent.trim() } : null;
}
function findNextPageButton() {
  const scope = getPagerSpan()?.parentElement || document;
  return [...scope.querySelectorAll("button")]
    .find(b => /^next$/i.test(b.textContent.replace(/\s+/g, " ").trim())) || null;
}

// Advance to the next page and wait for the new cards. Returns true if we moved,
// false at the last page (Next disabled / absent) or if the page never refreshed.
async function goToNextPage() {
  await waitUntilVisible();   // advancing pages needs the tab laid out, same as card clicks
  await ensureModalClosed();  // leave no modal open across a page change
  const before = pagerInfo();
  const nextBtn = findNextPageButton();
  if (!nextBtn || nextBtn.disabled) {
    await addLog(before ? `Reached the last page (${before.text}).` : "No more pages.");
    return false;
  }

  await addLog(`Advancing to the next page…${before ? ` (was ${before.text})` : ""}`);
  const result = await clickNextViaMain();
  if (result === "next-disabled" || result === "no-next-button") {
    await addLog("No further pages to scan.");
    return false;
  }

  // Wait for the pager's page number to change — the reliable "new page loaded" signal.
  const changed = await waitFor(() => {
    const now = pagerInfo();
    return (now && (!before || now.current !== before.current)) ? now : null;
  }, 6000);
  if (!changed) { await addLog("Next page didn't load in time — stopping pagination."); return false; }

  // Then wait for the new page's cards to render before scanning them.
  await waitFor(() => getJobTitleSpans().length > 0, 5000);
  await sleep(300);
  return true;
}

// Read all saved jobs on the current page straight from the page's React data,
// via the MAIN world (the __reactFiber$ props are invisible to this isolated world).
// Returns { jobs, total, misses } or null if the read couldn't run.
function extractJobsViaMain() {
  return new Promise(resolve => {
    if (!myTabId) { resolve(null); return; }
    chrome.runtime.sendMessage({ action: "extractJobs", tabId: myTabId }, resp => {
      if (chrome.runtime.lastError || !resp?.ok) { resolve(null); return; }
      resolve(resp.result || null);
    });
  });
}

// Click Next in the page's MAIN world (mirrors clickCardViaMain) so React's
// click handler fires reliably; fall back to a direct click if background is gone.
function clickNextViaMain() {
  return new Promise(resolve => {
    if (!myTabId) {
      const btn = findNextPageButton();
      if (btn && !btn.disabled) { btn.click(); resolve("direct-fallback"); }
      else resolve(btn ? "next-disabled" : "no-next-button");
      return;
    }
    chrome.runtime.sendMessage({ action: "clickNextPage", tabId: myTabId }, resp => {
      if (chrome.runtime.lastError) {
        const btn = findNextPageButton();
        if (btn && !btn.disabled) { btn.click(); resolve("direct-fallback-no-bg"); }
        else resolve(btn ? "next-disabled" : "no-next-button");
      } else {
        resolve(resp?.result || "next-clicked");
      }
    });
  });
}

// ── Extract data from open modal ──────────────────────────────────────────────
function extractFromModal(modal, fallbackTitle, fallbackCompany) {
  const title      = firstMatch(["h2.font-extrabold", "h2"], modal)?.textContent.trim() || fallbackTitle;
  const companyRaw = firstMatch(["span.text-xl.font-semibold", "span.font-semibold"], modal)?.textContent.trim() || "";
  const company    = companyRaw.replace(/^@\s*/, "") || fallbackCompany;
  const location   = firstMatch(["div.flex.space-x-2 > span", "div.flex.space-x-2 span"], modal)?.textContent.trim() || "";
  const badges     = [...modal.querySelectorAll("span.rounded.text-xs.px-3")]
    .map(b => b.textContent.trim()).filter(Boolean).join(" | ");

  let structured = "";
  modal.querySelectorAll("span.font-bold.text-gray-700").forEach(label => {
    const value = label.nextElementSibling?.textContent?.trim();
    if (value) structured += `${label.textContent.trim()} ${value}\n`;
  });

  const fullDesc = (firstMatch(["article.prose", "article", "[class*='prose']"], modal)?.innerText || "").trim();

  const parts = [
    location ? `Location: ${location}` : null,
    badges   ? `Details: ${badges}`   : null,
    structured.trim() || null,
    fullDesc           || null,
  ].filter(Boolean);

  return { title, company, description: parts.join("\n\n"), source: "HiringCafe", source_url: "" };
}

// ── Storage helpers ───────────────────────────────────────────────────────────
// chrome.storage.local.set merges at the top level, so we write the patch
// directly. The old read-all-then-write-all pattern raced with the side panel's
// status writes and could clobber a "cancelled" flag back to "scanning".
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

// The scan watches a dedicated `cancelScan` flag in addition to status. The flag
// is decoupled from the panel's status routing, so it survives the brief
// "cancelled" → "scanned" status flip the cancel handler does for navigation.
function isCancelled() {
  return new Promise(resolve => {
    chrome.storage.local.get(["status", "cancelScan"], ({ status, cancelScan }) =>
      resolve(status === "cancelled" || cancelScan === true));
  });
}

// ── DOM helpers ───────────────────────────────────────────────────────────────
function firstMatch(selectors, root = document) {
  for (const sel of selectors) {
    try { const el = root.querySelector(sel); if (el) return el; } catch (_) {}
  }
  return null;
}
function findOpenModal() {
  // Known-good first: a dialog containing the extrabold job title.
  const titled = document.querySelector('div[role="dialog"] h2.font-extrabold');
  if (titled) return titled.closest('div[role="dialog"]');
  // Fallbacks so a class tweak doesn't break modal detection.
  const dialog = document.querySelector('div[role="dialog"][aria-modal="true"]')
              || document.querySelector('div[role="dialog"]');
  if (dialog && dialog.querySelector("h2")) return dialog;
  const chakra = document.querySelector(".chakra-modal__content");
  if (chakra) return chakra;
  return null;
}
function closeModal(modal) {
  const btn = modal && (
    modal.querySelector(".chakra-modal__header > div:last-child button") ||
    modal.querySelector(".chakra-modal__close-btn") ||
    modal.querySelector('button[aria-label*="lose" i]')   // matches "Close"/"close"
  );
  if (btn) { btn.click(); return; }
  document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
}

// Block while the tab is hidden (minimized, occluded, or another tab is active).
// Chrome pauses layout and throttles timers for hidden tabs, which made modals open
// at stale positions, stack up without closing, and caused jobs to be skipped. We
// resume the moment the tab is visible again. Driven by the visibilitychange event,
// not a timer, so it stays responsive even while throttled.
function waitUntilVisible() {
  if (!document.hidden) return Promise.resolve();
  return new Promise(resolve => {
    addLog("Paused — bring the hiring.cafe tab to the foreground to keep scanning.");
    patchStorage({ scanPaused: true });
    const onVis = () => {
      if (document.hidden) return;
      document.removeEventListener("visibilitychange", onVis);
      addLog("Resumed scanning.");
      patchStorage({ scanPaused: false });
      resolve();
    };
    document.addEventListener("visibilitychange", onVis);
    if (!document.hidden) onVis();   // guard a race where it became visible already
  });
}

// Force any open job modal closed and confirm it's gone before returning. Polls on
// wall-clock time (Date.now is never throttled), so a laggy close still resolves
// correctly. Returns true once no modal is open. This is what stops modals from
// stacking and stops findOpenModal() from handing back a stale dialog.
async function ensureModalClosed(timeout = 4000) {
  if (!findOpenModal()) return true;
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const modal = findOpenModal();
    if (!modal) return true;
    closeModal(modal);
    await sleep(150);
  }
  return !findOpenModal();
}

function waitFor(condition, timeout = 5000) {
  return new Promise(resolve => {
    const start = Date.now();
    const check = () => {
      const result = condition();
      if (result)                       return resolve(result);
      if (Date.now() - start > timeout) return resolve(null);
      setTimeout(check, 50);
    };
    setTimeout(check, 50);   // start checking almost immediately (was 300ms of dead time per call)
  });
}

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
