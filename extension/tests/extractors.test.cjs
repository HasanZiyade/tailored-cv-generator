// Offline jsdom tests for the site adapters. We set global.document/location to
// a jsdom window so each adapter's self-contained extract() runs exactly as it
// would when injected into the page. The extractors use textContent-based
// htmlToText (NOT innerText), so jsdom — which doesn't implement innerText —
// exercises the real code path.
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");
const { SITE_ADAPTERS, findAdapter } = require("../page-extractors.js");

function runExtract(adapterId, fixtureFile, url) {
  const adapter = SITE_ADAPTERS.find((a) => a.id === adapterId);
  const html = fs.readFileSync(path.join(__dirname, "fixtures", fixtureFile), "utf8");
  const dom = new JSDOM(html, { url });
  global.document = dom.window.document;
  global.location = dom.window.location;
  try { return { result: adapter.extract() }; }
  finally { delete global.document; delete global.location; }
}

let failures = 0;
function test(name, fn) {
  try { fn(); console.log("ok -", name); }
  catch (e) { failures++; console.error("FAIL -", name, "\n   ", e.message); }
}

test("findAdapter matches LinkedIn job-view URLs", () => {
  assert.strictEqual(findAdapter("https://www.linkedin.com/jobs/view/4426596030/").id, "linkedin");
});
test("findAdapter matches Job Bank posting URLs", () => {
  assert.strictEqual(findAdapter("https://www.jobbank.gc.ca/jobsearch/jobposting/49683083").id, "jobbank");
  // reached from the favourites list — has an extra /favourites/ path segment
  assert.strictEqual(findAdapter("https://www.jobbank.gc.ca/jobsearch/favourites/jobposting/49683083").id, "jobbank");
});
test("findAdapter returns null for unsupported URLs", () => {
  assert.strictEqual(findAdapter("https://example.com/careers"), null);
  assert.strictEqual(findAdapter("https://hiring.cafe/myhiringcafe/tracker"), null);
});

test("LinkedIn extractor pulls title, company, full description", () => {
  const { result } = runExtract("linkedin", "linkedin-jobview.html",
    "https://www.linkedin.com/jobs/view/4426596030/");
  assert.strictEqual(result.title, "Electrical Engineering New Graduate (Ontario)");
  assert.match(result.company, /AtkinsR/);                       // accent-encoding tolerant
  assert.match(result.description, /Odyssey/);                   // start of the JD
  assert.match(result.description, /By submitting your personal information/); // end of the JD (full section, not just the clamped intro span)
  assert.match(result.description.trim(), /Privacy Notice\.?$/);  // the "… more" toggle button was stripped, not slurped in
  assert.ok(!/About the job/i.test(result.description), "the section heading must be stripped from the description");
  assert.match(result.url, /linkedin\.com\/jobs\/view\/4426596030/);
});

test("Job Bank extractor pulls title, company, description", () => {
  const { result } = runExtract("jobbank", "jobbank-posting.html",
    "https://www.jobbank.gc.ca/jobsearch/jobposting/49683083");
  assert.strictEqual(result.title, "office administrative assistant");
  assert.strictEqual(result.company, "Bridgewater Hotel");
  assert.match(result.description, /Education:/);
  assert.match(result.description, /Tasks:/);
  assert.match(result.description, /Location: On site/);            // work-location fold-in
  assert.match(result.description, /Salary: 26\.00 hourly/);        // salary fold-in, hidden $/HOUR spans stripped
  assert.match(result.url, /jobbank\.gc\.ca\/jobsearch\/jobposting\/49683083/);
});

if (failures) { console.error(`\n${failures} test(s) failed`); process.exit(1); }
console.log("\nAll extractor tests passed");
