// One-time fixture builder. Reads the raw page snapshots at the repo root and
// writes small, sanitized fixtures (real DOM subtrees only) for the jsdom tests.
// Re-run when a site's markup changes and you re-capture a snapshot.
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");

const ROOT = path.join(__dirname, "..", "..");
const OUT = path.join(__dirname, "fixtures");
fs.mkdirSync(OUT, { recursive: true });

function docFrom(file) {
  const p = path.join(ROOT, file);
  if (!fs.existsSync(p)) throw new Error(`Missing raw snapshot: ${file} (keep it at the repo root to (re)build fixtures)`);
  return new JSDOM(fs.readFileSync(p, "utf8")).window.document;
}
function outer(doc, sel) {
  const el = doc.querySelector(sel);
  if (!el) throw new Error(`Selector not found while building fixture: ${sel}`);
  return el.outerHTML;
}

// LinkedIn: title (carries "Title | Company | LinkedIn") + the "About the job"
// section. The inner expandable-text-box span is line-clamped to the intro, and a
// spec-compliant parser (jsdom AND Chrome) floats the rest of the posting out of
// the span into sibling nodes — so we capture the ancestor that holds BOTH the
// span and the "About the job" heading (the whole section), not just the span.
// Heading-anchored (not content-anchored) so it works for any re-captured posting.
const li = docFrom("LinkedInNo.txt");
const liSpan = li.querySelector('[data-testid="expandable-text-box"]');
if (!liSpan) throw new Error('Selector not found while building fixture: [data-testid="expandable-text-box"]');
const liHeading = [...li.querySelectorAll("h2,h3")].find((n) => /about the job/i.test(n.textContent || ""));
let liContainer = liSpan;
while (liContainer.parentElement && liHeading && !liContainer.contains(liHeading)) liContainer = liContainer.parentElement;
fs.writeFileSync(path.join(OUT, "linkedin-jobview.html"),
  `<!doctype html><html><head><meta charset="utf-8"><title>${li.title}</title></head>` +
  `<body><main>${liContainer.outerHTML}</main></body></html>`);

// Job Bank: h1 + hiringOrganization + the details list (location/salary) + description.
const jb = docFrom("JobBank.txt");
const h1 = outer(jb, "h1");
const org = outer(jb, '[property="hiringOrganization"]');
const desc = outer(jb, '[property="description"]');
const salEl = jb.querySelector('[property="baseSalary"]');
const detailsUl = salEl && salEl.closest("ul");
const details = detailsUl ? detailsUl.outerHTML : "";
fs.writeFileSync(path.join(OUT, "jobbank-posting.html"),
  `<!doctype html><html><head><meta charset="utf-8"><title>${jb.title}</title></head>` +
  `<body>${h1}${org}${details}<div>${desc}</div></body></html>`);

console.log("Fixtures written to", OUT);
