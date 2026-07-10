// ── External job-site adapters ────────────────────────────────────────────────
// One block per site: how to RECOGNISE its URL (`match`) and how to EXTRACT the
// single posting on the page (`extract`). `extract` is injected into the page via
// chrome.scripting.executeScript({func}); it is therefore SELF-CONTAINED — it
// closes over nothing in this module and uses only page globals (document,
// location). That injection constraint is why htmlToText is inlined per adapter
// rather than shared. Each extract returns { title, company, description, url };
// fields are "" when not found, so the caller can fall back to the manual dialog.
//
// Dual-mode: in Chrome this defines SITE_ADAPTERS/findAdapter as side-panel
// globals (loaded via <script> in sidepanel.html); under Node (tests) it also
// exports them via module.exports.

const SITE_ADAPTERS = [
  {
    id: "linkedin",
    label: "LinkedIn",
    match: (url) => /:\/\/(www\.)?linkedin\.com\/jobs\/view\//.test(url || ""),
    extract: () => {
      function htmlToText(el) {
        if (!el) return "";
        const div = el.cloneNode(true);
        div.querySelectorAll("button,script,style,noscript").forEach((n) => n.remove()); // drop the "… more" toggle etc.
        div.querySelectorAll("br").forEach((br) => br.replaceWith("\n"));
        div.querySelectorAll("li").forEach((li) => { li.prepend("• "); li.append("\n"); });
        div.querySelectorAll("p,div,section,h1,h2,h3,h4,h5,h6,tr,ul,ol").forEach((n) => n.append("\n"));
        return (div.textContent || "").replace(/\n{3,}/g, "\n\n").replace(/[ \t]+\n/g, "\n").trim();
      }
      // Title + company from document.title: "Title | Company | LinkedIn".
      // The on-page heading uses obfuscated classes, so document.title is the
      // stable source. Robust to a title that itself contains " | ".
      let title = "", company = "";
      const raw = (document.title || "").trim();
      const parts = raw.split(" | ").map((s) => s.trim()).filter(Boolean);
      if (parts.length >= 3) {
        company = parts[parts.length - 2];
        title = parts.slice(0, parts.length - 2).join(" | ");
      } else if (parts.length === 2) {
        title = parts[0];
      } else {
        title = raw;
      }
      // Description: the "About the job" section. The expandable-text-box span is
      // line-clamped to the intro, and a spec-compliant parser (Chrome included)
      // floats the rest of the posting into sibling nodes — so reading the span
      // alone truncates it. Read the smallest ancestor holding BOTH the box and the
      // "About the job" heading, then drop the heading (htmlToText drops the toggle).
      const box = document.querySelector('[data-testid="expandable-text-box"]');
      const heading = [...document.querySelectorAll("h2,h3")].find((n) => /about the job/i.test(n.textContent || ""));
      let container = box;
      if (box && heading) { let el = box; while (el && !el.contains(heading)) el = el.parentElement; container = el || box; }
      container = container || (heading && heading.parentElement) || null;
      let description = "";
      if (container) {
        const clone = container.cloneNode(true);
        clone.querySelectorAll("h1,h2,h3").forEach((n) => { if (/about the job/i.test(n.textContent || "")) n.remove(); });
        description = htmlToText(clone);
      }
      return { title, company, description, url: location.href };
    },
  },
  {
    id: "jobbank",
    label: "Job Bank",
    // Any jobbank.gc.ca path that contains a "jobposting/<id>" — covers the direct
    // /jobsearch/jobposting/… route and the /jobsearch/favourites/jobposting/… route
    // you land on from the favourites list (and any other entry path).
    match: (url) => /:\/\/(www\.)?jobbank\.gc\.ca\/.*jobposting\/\d/.test(url || ""),
    extract: () => {
      function htmlToText(el) {
        if (!el) return "";
        const div = el.cloneNode(true);
        div.querySelectorAll("button,script,style,noscript").forEach((n) => n.remove()); // drop the "… more" toggle etc.
        div.querySelectorAll("br").forEach((br) => br.replaceWith("\n"));
        div.querySelectorAll("li").forEach((li) => { li.prepend("• "); li.append("\n"); });
        div.querySelectorAll("p,div,section,h1,h2,h3,h4,h5,h6,tr,ul,ol").forEach((n) => n.append("\n"));
        return (div.textContent || "").replace(/\n{3,}/g, "\n\n").replace(/[ \t]+\n/g, "\n").trim();
      }
      const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
      const title = clean((document.querySelector("h1") || {}).textContent);
      const company = clean((document.querySelector('[property="hiringOrganization"] [property="name"]') || {}).textContent);
      const desc = htmlToText(document.querySelector('[property="description"]'));
      // Best-effort visible location + salary, folded into the existing convention.
      let location_ = "", salary = "";
      const sal = document.querySelector('[property="baseSalary"]');
      if (sal) {
        const c = sal.cloneNode(true);
        c.querySelectorAll(".hidden,[hidden]").forEach((n) => n.remove()); // drop hidden currency/unit machine-text
        salary = clean(c.textContent);
      }
      const locLi = [...document.querySelectorAll("li")].find((li) => /work location/i.test(li.textContent || ""));
      if (locLi) location_ = clean(locLi.textContent).replace(/^.*work location/i, "").trim();
      const parts = [];
      if (location_) parts.push("Location: " + location_);
      if (salary) parts.push("Salary: " + salary);
      if (desc) parts.push(desc);
      return { title, company, description: parts.filter(Boolean).join("\n\n"), url: location.href };
    },
  },
];

function findAdapter(url) {
  return SITE_ADAPTERS.find((a) => a.match(url)) || null;
}

// Node test export (no-op in the browser, where `module` is undefined).
if (typeof module !== "undefined" && module.exports) {
  module.exports = { SITE_ADAPTERS, findAdapter };
}
