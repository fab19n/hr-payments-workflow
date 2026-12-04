"""Slice 9b's pages (Admin › filing), on made-up records: the page script runs in Node on a small tree-shaped stand-in for the
page (no browser), and every request is answered by the real server, so what the pages do is checked in the records.

Checks: the Audit pack page (Before you print grouped, the build card with the payslips switch not used, a build and its result kept
until the next one, a build that fails saying where to fix it and Try again, Check this pack and Open in the audit trail, Not yet,
the books pages panel, Mark as filed asking with what is still open, then the Next step until a backup is made); the
Backup page (am I backed up, any backup counting since 4 December with whether the last was encrypted, the password checks and strength meter, an encrypted backup and one on this PC only behind its
question, the recent backups and the activity log with who, the documents check naming what is missing or changed); the Audit trail
(never checked in full, the Record filter with Payroll checks and Months, the chips and Clear all, the export following the filters,
the check's result kept until the next check, the trail opened on one entry). Every backup and pack is made in this test's temp folder.

Run: .venv\\Scripts\\python -m synthetic_tests.filing_pages_test
"""
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-filing-pages-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import auditpack, config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from hrp.docstore import path_of  # noqa: E402
from synthetic_tests.appsource import app_files  # noqa: E402
from synthetic_tests.flags import KEEP_GOING  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
assert config.BACKUP_DIR.resolve().is_relative_to(tmp.resolve()), "backups go only into this test's temp folder"
config.SETTINGS_FILE = tmp / "settings.json"
config.SETTINGS.pop("backup_dir", None)  # no copy anywhere else

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QMF", "name": "Quillmoor Fittings Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Current", "bank": "Sample Bank", "number": "000-610"}]},
]}), encoding="utf-8")
db.init()

passed, failed = [], []


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {str(detail)[:900]}" if detail else ""))
        if not KEEP_GOING:
            sys.exit(1)
        failed.append(name)
        return
    passed.append(name)
    print(f"PASS {name}")


client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def j(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:300])
    return r.get_json()


def a_pdf(text):
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "", 12)
    pdf.cell(0, 10, text)
    return bytes(pdf.output())


def upload(pid, name):
    return j("post", "/api/upload", data={"file": (io.BytesIO(a_pdf(name)), name), "doc_type": "invoice", "payment_id": str(pid)},
             content_type="multipart/form-data")["id"]


QMF = 1
MONTH = db.shift_month(db.current_cycle(), -1)
j("post", "/api/months/open", json={"entity_id": QMF, "month": MONTH, "auto": True})
shelves = j("post", "/api/payments", json={"entity_id": QMF, "month": MONTH, "description": "Shelving - sample", "amount": 240})["id"]
shelf_doc = upload(shelves, "shelving-invoice.pdf")
taps = j("post", "/api/payments", json={"entity_id": QMF, "month": MONTH, "description": "Tap fittings - sample", "amount": 95})["id"]
tap_doc = upload(taps, "tap-quote.pdf")

PROBE = r"""
const fs = require("fs"), vm = require("vm"), readline = require("readline");
const [fxPath, ...files] = process.argv.slice(2);
const FX = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const unheard = [];
process.on("unhandledRejection", e => unheard.push(String(e && e.stack || e).slice(0, 300)));

/* ---- the pipe to the real server ---- */
const waiting = new Map(); let askN = 0;
readline.createInterface({ input: process.stdin }).on("line", l => { const m = JSON.parse(l); const f = waiting.get(m.id); waiting.delete(m.id); f(m); });
const server = (method, path, body) => new Promise(res => { const id = ++askN; waiting.set(id, res); process.stdout.write("@@REQ " + JSON.stringify({ id, method, path, body }) + "\n"); });
const NET = { sent: [] };
async function fetch(path, init = {}) {
  const method = init.method || "GET", body = init.body ? JSON.parse(init.body) : null;
  NET.sent.push([method, path, body]);
  const r = await server(method, path, body);
  return { ok: r.status < 400, status: r.status, json: async () => r.body };
}

/* ---- the stand-in page: a tree built from the markup written into it ---- */
const unesc = s => s.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
function matchOne(n, sel) {
  const m = /^([a-z0-9]*)((?:\[[^\]]+\]|\.[\w-]+|#[\w-]+)*)(?::not\(([^)]*)\))?$/.exec(sel);
  if (!m) return false;
  if (m[1] && n.tagName.toLowerCase() !== m[1]) return false;
  for (const [, part] of m[2].matchAll(/(\[[^\]]+\]|\.[\w-]+|#[\w-]+)/g)) {
    if (part[0] === ".") { if (!n.classList.contains(part.slice(1))) return false; }
    else if (part[0] === "#") { if (n.id !== part.slice(1)) return false; }
    else { const x = /^\[([\w-]+)(?:="?([^"\]]*)"?)?\]$/.exec(part); if (!x || !n.hasAttribute(x[1]) || (x[2] !== undefined && n.getAttribute(x[1]) !== x[2])) return false; }
  }
  return !(m[3] && matchOne(n, m[3]));
}
function matches(n, sel) {
  return sel.split(",").some(s => {
    const parts = s.trim().split(/\s+/);
    if (!matchOne(n, parts[parts.length - 1])) return false;
    let at = n.parent;
    for (let i = parts.length - 2; i >= 0; i--) { while (at && !matchOne(at, parts[i])) at = at.parent; if (!at) return false; at = at.parent; }
    return true;
  });
}
const listeners = new Map();
const addL = (t, type, fn, o) => { const l = listeners.get(t) || []; l.push({ type, fn, capture: o === true || !!(o && o.capture) }); listeners.set(t, l); };
class Node {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.attrs = {}; this.children = []; this.parent = null; this._html = ""; this.text = ""; this.dataset = {}; this.style = {}; this.hidden = false; this.inert = false; this.scrollTop = 0; this.value = ""; this.checked = false; this.disabled = false; this.readOnly = false; }
  get id() { return this.attrs.id || ""; } set id(v) { this.attrs.id = v; }
  get className() { return this.attrs.class || ""; } set className(v) { this.attrs.class = v; }
  get type() { return this.attrs.type || ""; } set type(v) { this.attrs.type = String(v); }
  get classList() {
    const n = this, get = () => n.className.split(/\s+/).filter(Boolean);
    return { add: (...c) => { n.className = [...new Set([...get(), ...c])].join(" "); }, remove: (...c) => { n.className = get().filter(x => !c.includes(x)).join(" "); },
      contains: c => get().includes(c), toggle: (c, on) => { const want = on ?? !get().includes(c); want ? n.classList.add(c) : n.classList.remove(c); } };
  }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k.startsWith("data-")) this.dataset[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  hasAttribute(k) { return k in this.attrs; }
  removeAttribute(k) { delete this.attrs[k]; }
  appendChild(c) { if (c.parent) c.remove(); c.parent = this; this.children.push(c); return c; }
  remove() { if (this.parent) { this.parent.children = this.parent.children.filter(x => x !== this); this.parent = null; } }
  get firstChild() { return this.children[0] || (this.text ? this : null); }
  get firstElementChild() { return this.children[0] || null; }
  get nextElementSibling() { const s = this.parent ? this.parent.children : []; return s[s.indexOf(this) + 1] || null; }
  get parentNode() { return this.parent; }
  get isConnected() { let n = this; while (n.parent) n = n.parent; return n === body; }
  contains(o) { for (let n = o; n; n = n.parent) if (n === this) return true; return false; }
  closest(sel) { for (let n = this; n; n = n.parent) if (matches(n, sel)) return n; return null; }
  querySelectorAll(sel) { const out = []; const walk = n => { for (const c of n.children) { if (matches(c, sel)) out.push(c); walk(c); } }; walk(this); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  get textContent() { return unesc(this.text) + this.children.map(c => c.textContent).join(""); }
  set textContent(v) { this.children.forEach(c => { c.parent = null; }); this.children = []; this.text = String(v).replace(/&/g, "&amp;"); this._html = this.text; }
  get innerHTML() { return this._html; }
  set innerHTML(h) { this._html = String(h); this.children.forEach(c => { c.parent = null; }); this.children = []; this.text = ""; parseInto(this, this._html); }
  insertAdjacentHTML(where, h) { parseInto(this, h); this._html += h; }
  getBoundingClientRect() { return { top: 0, height: 600 }; }
  focus() { for (let n = this; n; n = n.parent) if (n.inert) return; focused = this; }
  blur() {} scrollIntoView() {} setSelectionRange() {} after() {}
  addEventListener(type, fn, o) { addL(this, type, fn, o); } removeEventListener() {}
  click() { dispatch(this, { type: "click" }); }
}
function parseInto(root, html) {
  const stack = [root], tok = /<(\/?)([a-zA-Z0-9]+)((?:[^>"']|"[^"]*"|'[^']*')*?)(\/?)>|([^<]+)/g;
  const VOID = new Set(["use", "input", "br", "img"]), made = [];
  let m;
  while ((m = tok.exec(html))) {
    const top = stack[stack.length - 1];
    if (m[5] !== undefined) { top.text += m[5]; continue; }
    const [, close, tag, attrs, selfClose] = m;
    if (close) { if (stack.length > 1) stack.pop(); continue; }
    const n = new Node(tag);
    for (const [, k, v] of attrs.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) { n.setAttribute(k, v === undefined ? "" : unesc(v)); if (k === "value") n.value = unesc(v); if (k === "checked") n.checked = true; if (k === "hidden") n.hidden = true; if (k === "disabled") n.disabled = true; }
    top.appendChild(n); made.push(n);
    if (!selfClose && !VOID.has(tag.toLowerCase())) stack.push(n);
  }
  for (const s of made.filter(n => n.tagName === "SELECT")) { const o = s.querySelectorAll("option"); s.value = (o.find(x => x.hasAttribute("selected")) || o[0])?.value || ""; }
}
const body = new Node("body");
let focused = null;
const document = {
  body, hidden: false,
  get activeElement() { return focused && focused.isConnected ? focused : body; }, set activeElement(v) { focused = v; },
  querySelector: s => body.querySelector(s), querySelectorAll: s => body.querySelectorAll(s),
  getElementById: id => body.querySelector("#" + id), createElement: null,
  addEventListener(t, f, o) { addL(document, t, f, o); }, removeEventListener() {},
};
function dispatch(target, ev) {
  ev.target = target; ev.defaultPrevented = false; let stopped = false;
  ev.preventDefault = () => { ev.defaultPrevented = true; }; ev.stopPropagation = () => { stopped = true; };
  const path = []; for (let n = target; n; n = n.parent) path.push(n);
  path.push(document);
  const results = [];
  const run = (t, capture) => { for (const l of [...(listeners.get(t) || [])]) if (l.type === ev.type && l.capture === capture) results.push(l.fn(ev)); };
  for (const t of [...path].reverse()) { if (stopped) break; run(t, true); }
  for (const t of path) { if (stopped) break; run(t, false); }
  ev.done = Promise.all(results);
  return ev;
}
for (const [id, tag] of [["nav", "nav"], ["pageTitle", "div"], ["monthLabel", "span"], ["main", "main"], ["drawer", "aside"], ["toast", "div"]]) { const n = new Node(tag); n.id = id; body.appendChild(n); }
body.querySelector("#drawer").hidden = true;
for (const id of ["prevMonth", "nextMonth", "thisMonth"]) { const b = new Node("button"); b.id = id; body.appendChild(b); }

const location = { hash: "" };
const history = { state: null, replaceState(s, t, url) { this.state = s; location.hash = url; }, pushState(s, t, url) { this.state = s; location.hash = url; }, go() {} };
const win = { matchMedia: () => ({ matches: true }), scrollX: 0, scrollY: 0, scrollTo() {}, addEventListener() {}, print() {}, open() {}, location, history };
const sandbox = { document, fetch, FormData: class {}, console: { ...console, error() {} }, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: win, navigator: {} };
const ctx = vm.createContext(sandbox);
const run = code => vm.runInContext(code, ctx);

const $ = s => body.querySelector(s);
const out = {};
const tryit = async (name, fn) => { try { out[name] = await fn(); } catch (e) { out[name] = { error: String(e && e.stack || e).slice(0, 700) }; } };
const idle = async (ms = 60) => { await sleep(ms); for (let i = 0; i < 600; i++) { if (!waiting.size) { await sleep(25); if (!waiting.size) return; } else await sleep(20); } throw new Error("never idle"); };
const click = async el => { if (!el) throw new Error("nothing to click"); if (el.tagName === "BUTTON") el.focus(); const ev = dispatch(el, { type: "click", button: 0 }); await ev.done; await idle(); return ev; };
const typeIn = async (id, value) => { const el = $("#" + id); el.value = value; dispatch(el, { type: "input" }); await sleep(0); };
const pick = async (el, value) => { el.value = value; dispatch(el, { type: "change" }); await idle(); };
const main = () => $("#main"), words = sel => ($(sel)?.textContent || "").replace(/\s+/g, " ").trim(), all = () => words("#main");
const toasts = () => run(`__toasts.map(t => t.msg)`);
const asks = () => run(`JSON.parse(JSON.stringify(__asks))`);
const answer = (...a) => run(`__answers.push(...${JSON.stringify(a)})`);
const calm = () => { run(`__toasts.length = 0; __asks.length = 0; __answers.length = 0;`); NET.sent.length = 0; };
const writes = () => NET.sent.filter(x => x[0] !== "GET").map(x => x[0] + " " + x[1]);
const open = async (view, params = {}) => {
  await run(`navigate({ view: ${JSON.stringify(view)}, entity: ${view === "trail" || view === "settings" ? "null" : FX.QMF}, month: ${JSON.stringify(FX.month)}, sub: null, id: null, params: ${JSON.stringify(params)} }, { fresh: true })`);
  await idle(); calm(); focused = null;
};
// the Export link's address: set as a property by the page once drawn (a.href), written in the markup before
const exportHref = () => $("#trailExport").href || $("#trailExport").getAttribute("href");
const hook = what => server("POST", "/__test/" + what, {});

(async () => {
  run(files.map(f => fs.readFileSync(f, "utf8")).join("\n"));
  const meta = (await server("GET", "/api/meta", null)).body;
  run(`state.meta = ${JSON.stringify(meta)}; state.month = ${JSON.stringify(FX.month)}; state.day = dayKey(); state.entity = ${FX.QMF}; menuNextEnsure = () => {};
    globalThis.__toasts = []; { const was = toastShow; toastShow = (msg, bad, opts) => { __toasts.push({ msg: String(msg), bad: !!bad, opts }); return was(msg, bad, opts); }; }
    globalThis.__asks = []; globalThis.__answers = []; ask = (message, o) => { __asks.push({ message, title: o?.title, yes: o?.yes, no: o?.no, list: (o?.list || []).map(x => x.text) }); const a = __answers.shift(); return Promise.resolve(a ?? false); };
    for (const v of ["viewOverview"]) globalThis[v] = async main => { main.innerHTML = "<div id='ov'>Overview page</div>"; }; trailNotice = () => {};`);

  /* ======== the Audit pack page before a build ======== */
  await tryit("before", async () => {
    await open("audit");
    const rows = main().querySelectorAll("button.ap-row").map(b => ({ fix: b.dataset.fix, id: b.dataset.id, text: b.textContent.replace(/\s+/g, " ").trim() }));
    const slips = $("#apSlips");
    return { h1: words("#pg-h1"), groups: main().querySelectorAll(".ap-group h3").map(h => h.textContent.replace(/\s+/g, " ").trim()), rows,
      status: words(".ap-build [role=status]"), slips: slips && { disabled: slips.disabled, role: slips.getAttribute("role"), word: words(".ap-switch-box .sw-word") },
      excel: $("#excelReport")?.getAttribute("href"), packs: words("#ap-packs"), desk: !!main().querySelector(".desk-note"), ask: !!main().querySelector("[data-close-month]"),
      books: { expanded: main().querySelector("[data-ap-books]")?.getAttribute("aria-expanded"), hidden: $("#apBooks")?.hidden } };
  });

  /* ======== the books pages panel ======== */
  await tryit("books", async () => {
    await click(main().querySelector("[data-ap-books]"));
    const r = { expanded: main().querySelector("[data-ap-books]").getAttribute("aria-expanded"), hidden: $("#apBooks").hidden, heads: $("#apBooks").querySelectorAll("h3").map(h => h.textContent.replace(/\s+/g, " ").trim()), text: words("#apBooks"),
      read: NET.sent.filter(x => x[1].startsWith("/api/audit-pack/books")).length };
    await open("audit");  // kept open while the app is open
    r.again = { hidden: $("#apBooks").hidden, heads: $("#apBooks").querySelectorAll("h3").length };
    await click(main().querySelector("[data-ap-books]"));
    r.closed = $("#apBooks").hidden;
    return r;
  });

  /* ======== a build that fails says where to fix it; Try again builds it ======== */
  await tryit("fail", async () => {
    await open("audit"); await hook("break"); calm();
    await click($("#buildPack"));
    const r = { out: words("#packOut"), open: $("#packOut").querySelector("[data-fix]") && { fix: $("#packOut").querySelector("[data-fix]").dataset.fix, id: $("#packOut").querySelector("[data-fix]").dataset.id },
      again: !!$("#packOut").querySelector("[data-ap-again]"), alert: $("#packOut").querySelector(".ap-res")?.getAttribute("role"), button: words("#buildPack"), disabled: $("#buildPack").disabled, toasts: toasts() };
    await open("settings"); await open("audit");
    r.kept = words("#packOut");
    // the build fails while the page is being drawn again: the page's draw says it, once, and no message says it too
    calm();
    const ev = dispatch($("#buildPack"), { type: "click", button: 0 }); const drawing = run(`render()`);
    await ev.done; await drawing; await idle();
    r.redrawn = { toasts: toasts(), out: words("#packOut"), whole: run(`pageWhole()`) };
    await hook("mend"); calm();
    await click($("#packOut").querySelector("[data-ap-again]"));
    r.built = { out: words("#packOut"), writes: writes() };
    return r;
  });

  /* ======== a build, its result kept, Check this pack, Not yet ======== */
  await tryit("pack", async () => {
    await open("audit"); calm();
    await click($("#buildPack"));
    const res = $("#packOut");
    const r = { writes: writes(), out: words("#packOut"), pdf: res.querySelector("a.btn")?.getAttribute("href"), check: res.querySelector("[data-pack-check]")?.dataset.packCheck,
      status: words(".ap-build [role=status]"), recent: main().querySelectorAll("#ap-packs li").length, ask: words(".ap-ask"), toasts: toasts() };
    // the result stays with its company and month while the app is open
    await open("settings"); await open("audit");
    r.kept = words("#packOut");
    // Check this pack
    await click($("#packOut").querySelector("[data-pack-check]"));
    r.drawer = { shown: !$("#drawer").hidden, text: words("#drawer"), entry: $("#drawer").querySelector("[data-trail-entry]")?.dataset.trailEntry, title: words("#drawerTitle") };
    await run(`closeDrawer(true)`); await idle();
    // Not yet: the card gives way to a short line
    await click(main().querySelector("[data-ap-not-yet]"));
    r.notYet = { line: words(".ap-later"), card: !!main().querySelector(".ap-ask"), mark: main().querySelector(".ap-later [data-close-month]")?.dataset.closeMonth };
    return r;
  });

  /* ======== Check this pack's Open in the audit trail: the trail on that entry ======== */
  await tryit("entry", async () => {
    // filters left on the trail from before, one of which would hide the pack's entry
    run(`state.trail.f = { rec: "payment", q: "Shelving" }`);
    await open("audit");
    await click(main().querySelector("#ap-packs [data-pack-check]"));
    const id = $("#drawer").querySelector("[data-trail-entry]").dataset.trailEntry;
    await click($("#drawer").querySelector("[data-trail-entry]"));
    await idle(200);
    const first = main().querySelector(".tr-head");
    const r = { id, view: run(`state.view`), param: run(`state.addr.params.entry`), drawer: $("#drawer").hidden, first: first?.dataset.tx, open: first?.getAttribute("aria-expanded"),
      body: words(".tr-row .tr-body"), chips: words("#trailChips"), hash: location.hash, f: run(`JSON.stringify(state.trail.f)`),
      older: main().querySelectorAll(".tr-head").every(b => +b.dataset.tx <= +id) };
    // a filter picked once there stays when the page is drawn again
    await pick(main().querySelector('select[data-tf="rec"]'), "files");
    await run(`render()`); await idle();
    r.picked = { rec: main().querySelector('select[data-tf="rec"]').value, selected: main().querySelectorAll('select[data-tf="rec"] option').filter(o => o.hasAttribute("selected")).map(o => o.value), first: main().querySelector(".tr-head")?.dataset.tx, chips: words("#trailChips") };
    return r;
  });

  /* ======== Mark as filed: what is still open is asked about; then the Next step ======== */
  await tryit("filed", async () => {
    await open("audit"); calm();
    answer(true, false);  // File anyway; Not now
    await click(main().querySelector("[data-close-month]"));
    const r = { asks: asks(), writes: writes(), toasts: toasts(), banner: words(".ap-filed"), next: words(".ap-next"), go: !!main().querySelector("[data-next-backup]"),
      reopen: !!main().querySelector("[data-reopen-month]"), list: $("#ap-list")?.hidden, fold: main().querySelector("[data-ap-list]")?.getAttribute("aria-expanded"), ask: !!main().querySelector(".ap-ask, .ap-later") };
    await click(main().querySelector("[data-ap-list]"));
    r.unfolded = { fold: main().querySelector("[data-ap-list]")?.getAttribute("aria-expanded"), rows: main().querySelectorAll("button.ap-row").length };
    // Go to Backup: the Backup page, the focus on the password
    await click(main().querySelector("[data-next-backup]"));
    r.backup = { view: run(`state.view`), focus: document.activeElement.id };
    return r;
  });

  /* ======== the Backup page ======== */
  await tryit("backup", async () => {
    await open("settings");
    const r = { h1: words("#pg-h1"), status: words("#bkStatus"), tone: $("#bkStatus section")?.className, recent: words("#bkRecent"), restore: words(".bkp-restore"),
      log: main().querySelectorAll("#bkLog tr").length, who: main().querySelector("#bkLog tr td:not(.mono)") ? true : false, reason: words("#bkReason"),
      ask: $("#bkPcAsk")?.hidden, dir: words(".pg-head .eyebrow") };
    // the password: too short, then a match, then strong
    await typeIn("bkPw", "short one");
    r.short = { strength: words("#bkStrength"), len: $("#bkLen").className, reason: words("#bkReason") };
    await typeIn("bkPw", "quiet harbour lamp"); await typeIn("bkPw2", "quiet harbour lam");
    r.mismatch = { err: words("#bkPw2Err"), invalid: $("#bkPw2").getAttribute("aria-invalid"), strength: words("#bkStrength"), reason: words("#bkReason") };
    calm(); await click($("#doBackupEnc"));
    r.refused = { writes: writes(), toasts: toasts() };
    await typeIn("bkPw2", "quiet harbour lamp");
    r.match = { err: words("#bkPw2Err"), match: $("#bkMatch").className, len: $("#bkLen").className, bars: $("#bkMeter").querySelectorAll(".on").length, reason: words("#bkReason") };
    await click($("#bkShow"));
    r.shown = { type: $("#bkPw").type, pressed: $("#bkShow").getAttribute("aria-pressed") };
    await click($("#bkShow"));
    calm(); await click($("#doBackupEnc")); await idle(200);
    r.enc = { writes: writes(), body: NET.sent.find(x => x[1] === "/api/backup")?.[2], out: words("#setOut"), status: words("#bkStatus"), recent: main().querySelectorAll("#bkRecent li").length,
      recentText: words("#bkRecent"), pw: $("#bkPw").value, pw2: $("#bkPw2").value, toasts: toasts() };
    // on this PC only: behind its question
    await click($("#bkPcOpen"));
    r.pcAsk = { hidden: $("#bkPcAsk").hidden, expanded: $("#bkPcOpen").getAttribute("aria-expanded"), text: words("#bkPcAsk") };
    calm(); await click($("#doBackup")); await idle(200);
    r.pc = { writes: writes(), body: NET.sent.find(x => x[1] === "/api/backup")?.[2], out: words("#setOut"), recent: main().querySelectorAll("#bkRecent li").length, ask: $("#bkPcAsk").hidden,
      log: words("#bkLog"), status: words("#bkStatus"), tone: $("#bkStatus section")?.className };
    return r;
  });

  /* ======== the documents check ======== */
  await tryit("docs", async () => {
    await open("settings");
    calm(); await click($("#doCheck"));
    const r = { ok: words("#docOut"), toasts: toasts() };
    await hook("spoil");
    calm(); await click($("#doCheck"));
    r.bad = { out: words("#docOut"), items: $("#docOut").querySelectorAll("li").map(x => x.textContent.replace(/\s+/g, " ").trim()), alert: $("#docOut .ap-res")?.getAttribute("role"), button: words("#doCheck"), disabled: $("#doCheck").disabled };
    // with the page left before the answer, it is said in a message that stays
    calm(); const going = click($("#doCheck")); await run(`go("trail")`); await going; await idle();
    r.left = { toasts: toasts(), view: run(`state.view`) };
    return r;
  });

  /* ======== after the encrypted backup: no Next step ======== */
  await tryit("after", async () => {
    await open("audit");
    // the filed banner as the server's answer has it: only backups on this PC only since the filing, or none
    const f = { closed_at: "2026-10-31T10:00:00", month: "2026-10" };
    return { next: !!main().querySelector(".ap-next"), banner: words(".ap-filed"),
      pcOnly: run(`apFiled(${JSON.stringify({ ...f, backup_after_filed: true, backup_after_filed_encrypted: false })})`),
      none: run(`apFiled(${JSON.stringify({ ...f, backup_after_filed: false, backup_after_filed_encrypted: false })})`),
      // the Backup page with only the activity log's line (backups made before the trail recorded them)
      logged: run(`bkStatusHtml(${JSON.stringify({ state: "stale", days: 10, every: 7, recent: [], count: 0, last_encrypted: null,
        last: { at: "2026-11-01T09:30:00", file: "hrp-backup-old-sample.zip", encrypted: null, entry: null } })}) + bkRecentHtml(${JSON.stringify(
        { recent: [], count: 0, last: { at: "2026-11-01T09:30:00", encrypted: null } })})`) };
  });

  /* ======== the Audit trail ======== */
  await tryit("trail", async () => {
    run(`state.trail.f = {}`);  // the filter the entry case picked
    await open("trail");
    const rec = main().querySelector('select[data-tf="rec"]');
    const r = { status: words(".at-status"), tone: main().querySelector(".at-status")?.className, recs: rec.querySelectorAll("option").map(o => [o.value, o.textContent]),
      chips: words("#trailChips"), export: [exportHref(), words("#trailExport")], declared: words(".at-who"), count: words("#trailCount"),
      sw: { role: $("#trailShow").getAttribute("role"), word: words("#trailShowWord") } };
    const allIds = main().querySelectorAll(".tr-head").map(b => +b.dataset.tx);
    calm(); await pick(rec, "month");
    const want = (await server("GET", "/api/audit?rec=month", null)).body.entries.map(e => e.id);
    r.month = { ids: main().querySelectorAll(".tr-head").map(b => +b.dataset.tx), want, all: allIds.length, chips: words("#trailChips"), export: [exportHref(), words("#trailExport")],
      reads: NET.sent.filter(x => x[1].startsWith("/api/audit?")).map(x => x[1]), count: words("#trailCount") };
    // a filter nothing fits, then Clear all
    await pick(main().querySelector('input[data-tf="q"]'), "nothing-like-this-anywhere");
    r.none = { list: words("#trailList"), clear: !!$("#trailList").querySelector('[data-tf-clear="*"]') };
    await click($("#trailList").querySelector('[data-tf-clear="*"]'));
    r.cleared = { n: main().querySelectorAll(".tr-head").length, chips: words("#trailChips"), rec: main().querySelector('select[data-tf="rec"]').value, f: run(`JSON.stringify(state.trail.f)`) };
    // the switch says On and Off
    $("#trailShow").checked = true; dispatch($("#trailShow"), { type: "change" }); await idle();
    r.on = { word: words("#trailShowWord"), export: exportHref() };
    $("#trailShow").checked = false; dispatch($("#trailShow"), { type: "change" }); await idle();
    // the check: its result stays until the next check
    calm(); await click($("#trailCheck")); await idle(200);
    r.check = { out: words("#trailOut"), status: words(".at-status"), tone: main().querySelector(".at-status")?.className, writes: writes(), button: words("#trailCheck"), toasts: toasts() };
    await open("settings"); await open("trail");
    r.kept = words("#trailOut");
    return r;
  });

  out.unheard = unheard;
  process.stdout.write("@@OUT " + JSON.stringify(out) + "\n");
  process.exit(0);
})().catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

real_pages = auditpack._pages


def hooks(what):
    """What the probe asks the test to do to the records between its clicks."""
    if what == "break":  # every document reads, then can't be added to the PDF
        auditpack._pages = lambda d: ([object()], None)
    elif what == "mend":
        auditpack._pages = real_pages
    elif what == "spoil":  # one document's file changed, another's gone
        con = db.connect()
        docs = {d["id"]: dict(d) for d in con.execute("SELECT * FROM documents")}
        for k in (shelf_doc, tap_doc):
            os.chmod(path_of(docs[k]), stat.S_IWRITE)  # a stored file is read-only
        path_of(docs[shelf_doc]).write_bytes(a_pdf("not the shelving invoice"))
        path_of(docs[tap_doc]).unlink()
    return {"ok": True}


fx_path = tmp / "fixtures.json"
fx_path.write_text(json.dumps({"QMF": QMF, "month": MONTH}), encoding="utf-8")
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
files = [str(f) for f in app_files() if not str(f).endswith("main.js")]
proc = subprocess.Popen([shutil.which("node"), str(probe), str(fx_path), *files], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
errors = []
reader = threading.Thread(target=lambda: errors.append(proc.stderr.read()), daemon=True)
reader.start()
watchdog = threading.Timer(420, proc.kill)
watchdog.start()
o = None
try:
    for line in proc.stdout:
        if line.startswith("@@REQ "):
            req = json.loads(line[6:])
            if req["path"].startswith("/__test/"):
                status, body = 200, hooks(req["path"][8:])
            else:
                kw = {"headers": H}
                if req["body"] is not None:
                    kw["json"] = req["body"]
                res = client.open(BASE + req["path"], method=req["method"], **kw)
                status, body = res.status_code, res.get_json(silent=True) or {}
            proc.stdin.write(json.dumps({"id": req["id"], "status": status, "body": body}) + "\n")
            proc.stdin.flush()
        elif line.startswith("@@OUT "):
            o = json.loads(line[6:])
    proc.wait(timeout=30)
finally:
    watchdog.cancel()
    if proc.poll() is None:
        proc.kill()
    auditpack._pages = real_pages
reader.join(timeout=5)
check("the page script ran on the stand-in page, against the real server", o is not None, "".join(errors)[-1500:])
for k, v in (o or {}).items():
    if isinstance(v, dict) and v.get("error"):
        print(f"     {k}: {v['error']}")


class Soft(dict):
    """A probe answer that may be missing: a key not there reads as an empty answer, so every check runs (and with HRP_KEEP_GOING is listed)."""
    def __missing__(self, k):
        return Soft()


def soften(v):
    if isinstance(v, dict):
        return Soft({k: soften(x) for k, x in v.items()})
    return [soften(x) for x in v] if isinstance(v, list) else v


def has(text, *parts):
    return isinstance(text, str) and all(p in text for p in parts)


def holds(name, fn, detail=None):
    """A check whose answer may be missing or of another shape on broken code: that is its failure, never a crash of the test."""
    try:
        ok = bool(fn())
    except Exception as x:  # noqa: BLE001
        ok, detail = False, f"{type(x).__name__}: {x}"
    check(name, ok, detail)


o = soften(o or {})
LABEL = db.month_label(MONTH)
NAME = LABEL.split(" ")[0]

# ---------- the Audit pack page ----------
b = o["before"]
holds("the Audit pack page names the company and month, and offers the Excel report for them",
      lambda: b["h1"] == f"Audit pack · QMF · {LABEL}" and b["excel"] == f"/api/export/month.xlsx?entity_id={QMF}&month={MONTH}", b)
holds("Before you print groups what is still open, each line opening the screen that fixes it",
      lambda: any(g.startswith("Payments not complete") for g in b["groups"])
      and {(x["fix"], x["id"]) for x in b["rows"]} >= {("payment", str(shelves)), ("payment", str(taps))}
      and all("Open payment" in x["text"] for x in b["rows"] if x["fix"] == "payment"), b)
holds("the build card says no pack is built yet; the payslips switch is shown off and not used (no payroll is run here)",
      lambda: b["status"] == "No audit pack built yet" and b["slips"]["disabled"] is True and b["slips"]["role"] == "switch" and b["slips"]["word"] == "Not used", b)
holds("Recent packs says none is built; Printed and filed? isn't offered before a pack; the phone note is there",
      lambda: has(b["packs"], f"None built for {LABEL} yet") and b["ask"] is False and b["desk"] is True, b)
holds("the books pages panel starts closed", lambda: b["books"]["expanded"] == "false" and b["books"]["hidden"] is True, b["books"])

k = o["books"]
holds("opened, the books pages panel reads what the pack's three books pages would say now, a Kept here company's in its own words",
      lambda: k["expanded"] == "true" and k["hidden"] is False and k["read"] == 1 and len(k["heads"]) == 3 and has(k["text"], "Kept here"), k)
holds("it stays open while the app is open, and closes again", lambda: k["again"]["hidden"] is False and k["again"]["heads"] == 3 and k["closed"] is True, k)

f = o["fail"]
holds("a build that fails says so under the button, with the server's words, a way to the payment that stopped it and Try again",
      lambda: has(f["out"], "The pack wasn't built", "This stays here until the next build.") and f["open"]["fix"] == "payment"
      and f["open"]["id"] in (str(shelves), str(taps)) and f["again"] is True and f["alert"] == "alert" and f["toasts"] == [], f)
holds("the button is ready again after the failure", lambda: f["button"] == "Build audit pack PDF" and f["disabled"] is False, f)
holds("the failure stays with its company and month when the page is left and opened again", lambda: has(f["kept"], "The pack wasn't built"), f["kept"])
holds("a build that fails while the page is being drawn again is said once, by the page, with no message as well",
      lambda: has(f["redrawn"]["out"], "The pack wasn't built") and f["redrawn"]["toasts"] == [] and f["redrawn"]["whole"] is True, f["redrawn"])
holds("Try again builds it", lambda: has(f["built"]["out"], "Audit pack built") and f["built"]["writes"] == ["POST /api/audit-pack"], f["built"])

p = o["pack"]
holds("Build sends one build, and the result names the file with Open PDF and Check this pack",
      lambda: p["writes"] == ["POST /api/audit-pack"] and has(p["out"], "Audit pack built", ".pdf", "Recent packs") and str(p["pdf"]).startswith("/api/")
      and str(p["check"]).isdigit() and p["toasts"] == [], p)
holds("after the build the status says the pack is up to date, Recent packs lists it, and Printed and filed? is asked",
      lambda: has(p["status"], "is up to date") and p["recent"] >= 2 and has(p["ask"], "Printed and filed?", "Yes, mark month as filed", "Not yet"), p)
holds("the result stays with its company and month when the page is left and opened again", lambda: has(p["kept"], "Audit pack built"), p["kept"])
holds("Check this pack opens on the file: unchanged, with its trail entry",
      lambda: p["drawer"]["shown"] is True and has(p["drawer"]["text"], "File unchanged", "Since it was built", "What this check can't tell")
      and str(p["drawer"]["entry"]).isdigit() and p["drawer"]["title"].endswith(".pdf"), p["drawer"])
holds("Not yet: the card gives way to a short line that can still mark the month as filed",
      lambda: has(p["notYet"]["line"], f"{NAME} isn't marked as filed yet") and p["notYet"]["card"] is False and p["notYet"]["mark"] == "built", p["notYet"])

e = o["entry"]
holds("Open in the audit trail opens the trail on that entry: the drawer closes, the address holds it, the entry is first and opened",
      lambda: e["view"] == "trail" and e["param"] == e["id"] and e["drawer"] is True and e["first"] == e["id"] and e["open"] == "true"
      and has(e["body"], f"Entry {e['id']}") and "entry=" in e["hash"], e)
holds("and the list goes back from it, with a chip saying so", lambda: e["older"] is True and has(e["chips"], f"Entry {e['id']} and older"), e["chips"])
holds("filters left on the trail from before go when it is opened on the entry, so none hides it",
      lambda: e["f"] == "{}" and e["first"] == e["id"] and "Record:" not in e["chips"] and "Search:" not in e["chips"], (e["f"], e["first"], e["chips"]))
holds("a filter picked once there stays when the page is drawn again",
      lambda: e["picked"]["rec"] == "files" and e["picked"]["selected"] == ["files"] and e["picked"]["first"] == e["id"] and has(e["picked"]["chips"], "Record: Packs, backups and exports", f"Entry {e['id']} and older"), e["picked"])

m = o["filed"]
holds("Mark as filed asks first, naming what is still open, then offers an encrypted backup",
      lambda: len(m["asks"]) == 2 and m["asks"][0]["title"] == f"Mark {NAME} as filed?" and m["asks"][0]["yes"] == "File anyway" and len(m["asks"][0]["list"]) >= 1
      and m["asks"][1]["title"] == "Make an encrypted backup now?" and m["asks"][1]["yes"] == "Go to Backup", m["asks"])
holds("filing sends one change, and the page says Filed with Reopen", lambda: m["writes"] == ["POST /api/months/close"] and has(m["banner"], "Filed") and m["reopen"] is True
      and m["ask"] is False, m)
holds("a filed month's Before you print folds away, and opens again", lambda: m["list"] is True and m["fold"] == "false" and m["unfolded"]["fold"] == "true" and m["unfolded"]["rows"] >= 2, m)
holds("the Next step offers an encrypted backup, and Go to Backup opens Backup with the focus on the password",
      lambda: has(m["next"], "Next step", "Make an encrypted backup", f"{NAME} is filed") and m["go"] is True and m["backup"]["view"] == "settings" and m["backup"]["focus"] == "bkPw", m)

# ---------- the Backup page ----------
k = o["backup"]
holds("Backup says no backup yet, in its bad tone, asking for an encrypted one, with where the records are and how to restore",
      lambda: k["h1"] == "Backup" and has(k["status"], "No backup yet", "Make an encrypted backup below", "Change the reminder in Setup") and "bad" in k["tone"]
      and has(k["dir"], str(tmp)) and has(k["restore"], "7-Zip", "records.db") and has(k["recent"], "No backups yet") and k["ask"] is True, k)
holds("the activity log has a Who column", lambda: k["log"] >= 1 and k["who"] is True, k["log"])
holds("a short password: Too short, and why the button can't make it",
      lambda: has(k["short"]["strength"], "Too short") and "ok" not in k["short"]["len"] and has(k["short"]["reason"], "at least 12 characters"), k["short"])
holds("two passwords that differ are said under the second box, which is marked",
      lambda: has(k["mismatch"]["err"], "The two passwords are not the same") and k["mismatch"]["invalid"] == "true" and has(k["mismatch"]["reason"], "Type the same password again"), k["mismatch"])
holds("and Make encrypted backup sends nothing then", lambda: k["refused"]["writes"] == [] and len(k["refused"]["toasts"]) == 1, k["refused"])
holds("a match: both checks ticked, the meter and the words say Good (18 characters)",
      lambda: k["match"]["err"] == "" and "ok" in k["match"]["match"] and "ok" in k["match"]["len"] and k["match"]["bars"] == 3 and k["match"]["reason"] == "", k["match"])
holds("Show passwords shows them, and says it is pressed", lambda: k["shown"]["type"] == "text" and k["shown"]["pressed"] == "true", k["shown"])
holds("an encrypted backup: one sent with the password, its result in the card, the boxes emptied, the status and recent backups read again",
      lambda: k["enc"]["writes"] == ["POST /api/backup"] and k["enc"]["body"] == {"password": "quiet harbour lamp"} and has(k["enc"]["out"], "Backup made and checked", ".zip")
      and k["enc"]["pw"] == "" and k["enc"]["pw2"] == "" and has(k["enc"]["status"], "You are backed up", "Last backup today, encrypted, every file checked.")
      and k["enc"]["recent"] == 1 and has(k["enc"]["recentText"], "encrypted") and k["enc"]["toasts"] == [], k["enc"])
holds("on this PC only is behind its question", lambda: k["pcAsk"]["hidden"] is False and k["pcAsk"]["expanded"] == "true" and has(k["pcAsk"]["text"], "Save without a password?"), k["pcAsk"])
holds("a backup on this PC only says it is not encrypted, and is listed as this PC only",
      lambda: k["pc"]["writes"] == ["POST /api/backup"] and k["pc"]["body"] == {} and has(k["pc"]["out"], "Saved on this PC only") and k["pc"]["recent"] == 2 and k["pc"]["ask"] is True, k["pc"])
holds("it counts as the last backup, and the status says it isn't encrypted and when the last encrypted one was (any backup counts, 4 December)",
      lambda: has(k["pc"]["status"], "You are backed up", "Last backup today, on this PC only (not encrypted).", "Last encrypted backup", "make one below")
      and "No encrypted backup yet" not in k["pc"]["status"] and "ok" in k["pc"]["tone"], k["pc"])

d = o["docs"]
holds("the documents check says every document matches", lambda: has(d["ok"], "All 2 documents match their upload fingerprints") and d["toasts"] == [], d)
holds("with one changed and one gone, it names each and says which",
      lambda: has(d["bad"]["out"], "2 of 2 documents are missing or changed") and len(d["bad"]["items"]) == 2 and any(has(x, "shelving-invoice.pdf", "changed since it was uploaded") for x in d["bad"]["items"])
      and any(has(x, "tap-quote.pdf", "missing") and "changed" not in x for x in d["bad"]["items"])
      and d["bad"]["alert"] == "alert" and d["bad"]["button"] == "Check documents haven't changed" and d["bad"]["disabled"] is False, d["bad"])
holds("with the page left before the answer, it is said in a message", lambda: d["left"]["view"] == "trail" and any(t.startswith("Document check: 2 of 2") for t in d["left"]["toasts"]), d["left"])

holds("once an encrypted backup is made after filing, the Next step is gone", lambda: o["after"]["next"] is False and has(o["after"]["banner"], "Filed")
      and "on this PC only" not in o["after"]["banner"], o["after"])
holds("a backup on this PC only since the filing counts too: no Next step, and the banner says it isn't encrypted",
      lambda: "ap-next" not in o["after"]["pcOnly"] and "Backed up since, on this PC only (not encrypted)." in o["after"]["pcOnly"]
      and "ap-next" in o["after"]["none"] and "Make an encrypted backup" in o["after"]["none"] and "on this PC only" not in o["after"]["none"], o["after"])
holds("a backup known only from the activity log isn't called on this PC only: whether it was encrypted isn't recorded, and Recent backups says where it is known from",
      lambda: "whether it was encrypted isn&#39;t recorded" in o["after"]["logged"] and "not encrypted)" not in o["after"]["logged"]
      and "bkEncNote" not in o["after"]["logged"] and "No backups yet" not in o["after"]["logged"]
      and "known from the activity log" in o["after"]["logged"], o["after"].get("logged"))

# ---------- the Audit trail ----------
t = o["trail"]
holds("a trail never checked in full says so, with its count and the check code; the names are declared, not verified",
      lambda: has(t["status"], "The whole trail has not been checked yet", "Check code") and "brand" in t["tone"] and has(t["declared"], "Declared, not verified"), t)
holds("the Record filter lists the kinds of record, Payroll checks and Months among them",
      lambda: t["recs"][0] == ["", "All records"] and ["payroll", "Payroll checks"] in t["recs"] and ["month", "Months"] in t["recs"], t["recs"])
holds("with no filter there are no chips, and the export is of everything",
      lambda: t["chips"] == "" and t["export"][1] == "Export to Excel" and "rec=" not in t["export"][0], t)
holds("the switch is a switch, Off", lambda: t["sw"]["role"] == "switch" and t["sw"]["word"] == "Off", t["sw"])
holds("Record: Months reads the list again with rec=month and shows only those entries",
      lambda: t["month"]["ids"] == t["month"]["want"] and 0 < len(t["month"]["ids"]) < t["month"]["all"] and any("rec=month" in x for x in t["month"]["reads"]), t["month"])
holds("its chip says Record: Months, and the export follows the filter",
      lambda: has(t["month"]["chips"], "Record: Months", "Clear all") and "rec=month" in t["month"]["export"][0] and t["month"]["export"][1] == "Export filtered list to Excel", t["month"])
holds("a filter nothing fits says so, with Clear all filters", lambda: has(t["none"]["list"], "No entries match.") and t["none"]["clear"] is True, t["none"])
holds("Clear all takes every filter away", lambda: t["cleared"]["chips"] == "" and t["cleared"]["rec"] == "" and t["cleared"]["f"] == "{}" and t["cleared"]["n"] > 0, t["cleared"])
holds("the switch on says On, and the export follows it", lambda: t["on"]["word"] == "On" and "show=1" in t["on"]["export"], t["on"])
holds("Check the audit trail: everything checks out, and the status says the trail is intact",
      lambda: has(t["check"]["out"], "Everything checks out", "This stays here until the next check") and has(t["check"]["status"], "Trail intact · last checked")
      and "ok" in t["check"]["tone"] and t["check"]["writes"] == ["POST /api/audit/check"] and t["check"]["button"] == "Check the audit trail" and t["check"]["toasts"] == [], t["check"])
holds("the check's result stays until the next check", lambda: has(t["kept"], "Everything checks out"), t["kept"])

holds("no promise went unheard", lambda: o["unheard"] == [], o["unheard"])

print(f"\n{len(failed)} failed, {len(passed)} passed" if failed else f"\n{len(passed)} checks passed")
sys.exit(1 if failed else 0)
