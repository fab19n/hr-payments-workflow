"""Search (slice 10): the top bar's search box and the Ctrl K palette (static/js/core/search.js, design/canvas/CommandPalette.dc.html).
Made-up companies and records only. The page script runs in Node against the same small stand-in for the page as topbar_test, so
core/search.js, core/router.js, core/menu.js, core/topbar.js and core/dialog.js really run; the pages are stubbed to record that they
were drawn, and /api/search is answered by the probe, when it chooses.

Checks: Ctrl K and Cmd K open it (role dialog, aria-modal, the focus in the box), Ctrl K again takes the focus back to the box, and it
is ignored while a confirm is open; with nothing typed it shows Recent, Actions and Go to, Go to following the company's pages (menuVisible)
and leaving out the pages not built yet (soon); a read only after a 150 ms pause, the skeleton as soon as it is sent and a hidden status;
the results grouped, the first match in a title bolded, the chips; an answer overtaken by later typing writes nothing; the keys (arrows
wrap, Home, End, Enter opens through goTo, Esc closes with the focus back, Tab stays inside), a hover selects without scrolling; the
error, nothing-found (widening leaves the top bar alone) and many states; This month and All months; Recent keeps no amount, sub line,
query or private row; Switch company opens the switcher; Back closes it; the words typed never reach the address; no page is drawn
again; the page behind is inert while it is open; the motion ends on animationend; the phone rules in app.css; the box in index.html.

Run: .venv\\Scripts\\python -m synthetic_tests.palette_page_test
"""
import json
import subprocess
import tempfile
from pathlib import Path

from synthetic_tests.appsource import app_bundle

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail:
            print("     " + str(detail)[:600])


ROOT = Path(__file__).resolve().parents[1]
tmp = Path(tempfile.mkdtemp(prefix="hrp-palette-test-"))
bundle = app_bundle(tmp / "app.js")

PROBE = r"""
const fs = require("fs"), vm = require("vm");
const appPath = process.argv[2];
const wait = ms => new Promise(r => setTimeout(r, ms));

function mkEnv(startHash) {
  const seen = [], hist = { e: [startHash], i: 0 }, handlers = [], pops = [];
  const fire = () => setTimeout(() => handlers.slice().forEach(f => f({ type: "hashchange" })), 0);
  const loc = {
    get hash() { return hist.e[hist.i]; },
    set hash(v) { v = String(v); if (v[0] !== "#") v = "#" + v; if (v === hist.e[hist.i]) return; hist.e.splice(hist.i + 1); hist.e.push(v); hist.i++; seen.push(v); fire(); },
    replace(v) { hist.e[hist.i] = String(v); seen.push(String(v)); },
  };
  const history = { replaceState(s, t, url) { hist.e[hist.i] = String(url); seen.push(String(url)); } };
  const parseSel = sel => sel.split(",").map(s => s.trim()).filter(Boolean);
  function matchOne(n, sel) {
    const m = /^([a-z0-9]*)((?:\[[^\]]+\]|\.[\w-]+|#[\w-]+)*)(?::not\((.*)\))?$/.exec(sel);
    if (!m) throw new Error("selector not supported: " + sel);
    if (m[1] && n.tagName !== m[1]) return false;
    for (const [, part] of m[2].matchAll(/(\[[^\]]+\]|\.[\w-]+|#[\w-]+)/g)) {
      if (part[0] === ".") { if (!n.classList.contains(part.slice(1))) return false; }
      else if (part[0] === "#") { if (n.id !== part.slice(1)) return false; }
      else {
        const [, k, v] = /^\[([\w-]+)(?:="([^"]*)")?\]$/.exec(part);
        if (!n.hasAttribute(k) || (v !== undefined && n.getAttribute(k) !== v)) return false;
      }
    }
    if (m[3] && matchOne(n, m[3])) return false;
    return true;
  }
  const matches = (n, sel) => parseSel(sel).some(s => matchOne(n, s));
  const listeners = new Map();
  const addL = (t, type, fn, o) => { const l = listeners.get(t) || []; l.push({ type, fn, capture: o === true || !!(o && o.capture) }); listeners.set(t, l); };
  const delL = (t, type, fn, o) => { const c = o === true || !!(o && o.capture); listeners.set(t, (listeners.get(t) || []).filter(x => !(x.type === type && x.fn === fn && x.capture === c))); };
  const scrolled = [];
  class Node {
    constructor(tag) { this.tagName = tag; this.attrs = {}; this.children = []; this.parent = null; this.hidden = false; this.inert = false; this._html = ""; this.dataset = {}; }
    get id() { return this.attrs.id || ""; } set id(v) { this.attrs.id = v; }
    get className() { return this.attrs.class || ""; } set className(v) { this.attrs.class = v; }
    get classList() {
      const n = this, get = () => n.className.split(/\s+/).filter(Boolean);
      return { add: (...c) => { n.className = [...new Set([...get(), ...c])].join(" "); }, remove: (...c) => { n.className = get().filter(x => !c.includes(x)).join(" "); }, contains: c => get().includes(c) };
    }
    setAttribute(k, v) { this.attrs[k] = String(v); if (k.startsWith("data-")) this.dataset[k.slice(5).replace(/-(\w)/g, (m, c) => c.toUpperCase())] = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    hasAttribute(k) { return k in this.attrs; }
    removeAttribute(k) { delete this.attrs[k]; }
    appendChild(c) { if (c.parent) c.remove(); c.parent = this; this.children.push(c); return c; }
    remove() { if (this.parent) { this.parent.children = this.parent.children.filter(x => x !== this); this.parent = null; } }
    get isConnected() { let n = this; while (n.parent) n = n.parent; return n === body; }
    contains(o) { for (let n = o; n; n = n.parent) if (n === this) return true; return false; }
    closest(sel) { for (let n = this; n; n = n.parent) if (matches(n, sel)) return n; return null; }
    querySelectorAll(sel) { const out = []; const walk = n => { for (const c of n.children) { if (matches(c, sel)) out.push(c); walk(c); } }; walk(this); return out; }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
    get innerHTML() { return this._html; }
    set innerHTML(h) { this._html = h; this.children = []; parseInto(this, h); }
    focus() { for (let n = this; n; n = n.parent) if (n.inert) return; document.activeElement = this; }
    scrollIntoView() { scrolled.push(this.id); }
    click() { dispatch(this, { type: "click", button: 0 }); }
    addEventListener(type, fn, o) { addL(this, type, fn, o); }
    removeEventListener(type, fn, o) { delL(this, type, fn, o); }
  }
  Object.defineProperty(Node.prototype, "textContent", { configurable: true,
    get() { return (this.text || "") + this.children.map(c => c.textContent).join(""); }, set(v) { this.text = String(v); this.children = []; } });
  function parseInto(root, html) {
    const stack = [root]; const tok = /<(\/?)([a-zA-Z0-9]+)((?:[^>"']|"[^"]*"|'[^']*')*?)(\/?)>|([^<]+)/g; let m;
    const VOID = new Set(["use", "input", "br", "img"]);
    while ((m = tok.exec(html))) {
      const top = stack[stack.length - 1];
      if (m[5] !== undefined) { top.text = (top.text || "") + m[5]; continue; }
      const [, close, tag, attrs, selfClose] = m;
      if (close) { stack.pop(); continue; }
      const n = new Node(tag.toLowerCase());
      for (const [, k, v] of attrs.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) { n.setAttribute(k, v === undefined ? "" : v); if (k === "hidden") n.hidden = true; }
      top.appendChild(n);
      if (!selfClose && !VOID.has(n.tagName)) stack.push(n);
    }
  }
  function dispatch(target, ev) {
    ev.target = target; ev.defaultPrevented = false; ev.stopped = false;
    ev.preventDefault = () => { ev.defaultPrevented = true; }; ev.stopPropagation = () => { ev.stopped = true; };
    const path = []; for (let n = target; n; n = n.parent) path.push(n);
    if (path[path.length - 1] === body) path.push(document);
    const call = (t, capture) => { for (const l of [...(listeners.get(t) || [])]) if (l.type === ev.type && (t === target || l.capture === capture)) { ev.currentTarget = t; l.fn(ev); } };
    for (const t of [...path].reverse()) { if (ev.stopped) return ev; if (t !== target) call(t, true); }
    for (const t of path) { if (ev.stopped) return ev; call(t, false); }
    return ev;
  }
  const body = new Node("body");
  const side = new Node("aside"); side.className = "side";
  const content = new Node("div"); content.className = "content";
  const drawer = new Node("aside"); drawer.id = "drawer"; drawer.className = "drawer"; drawer.hidden = true;
  const toastEl = new Node("div"); toastEl.id = "toast"; toastEl.hidden = true;
  for (const n of [side, content, drawer, toastEl]) body.appendChild(n);
  const media = { calm: true };
  const document = {
    body, activeElement: body,
    querySelector: sel => body.querySelector(sel), querySelectorAll: sel => body.querySelectorAll(sel),
    createElement: tag => new Node(tag),
    addEventListener(type, fn, o) { addL(document, type, fn, o); }, removeEventListener(type, fn, o) { delL(document, type, fn, o); },
  };
  // /api/search waits for the probe to answer it; every other request never answers (nothing else runs).
  const asks = [];
  const fetch = (url, init) => new Promise((res, rej) => { if (String(url).startsWith("/api/search")) asks.push({ url: String(url), res, rej }); });
  const store = {};
  const localStorage = { getItem: k => k in store ? store[k] : null, setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; } };
  const window = { open() {}, print() {}, matchMedia: q => ({ matches: /reduce/.test(q) ? media.calm : false }), scrollTo() {}, location: loc, history,
    addEventListener(t, f) { if (t === "hashchange") handlers.push(f); if (t === "popstate") pops.push(f); } };
  const ctx = vm.createContext({ document, fetch, console, setTimeout, clearTimeout, FormData: class {}, URLSearchParams, localStorage, window });
  const run = code => vm.runInContext(code, ctx);
  vm.runInContext(fs.readFileSync(appPath, "utf8"), ctx);
  for (const [id, tag] of [["nav", "nav"], ["monthLabel", "span"], ["pageTitle", "span"], ["main", "main"]]) { const n = new Node(tag); n.id = id; body.appendChild(n); }
  return { run, loc, hist, seen, asks, store, media, scrolled, body, content, side, drawer, toastEl, Node, dispatch, document,
    back: () => { if (hist.i > 0) { hist.i--; pops.forEach(f => f({ type: "popstate" })); fire(); } } };
}

const results = [];
const ok = (name, v, detail) => results.push([name, !!v, detail === undefined ? "" : String(detail)]);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const SQLP = ["overview", "hr/staff", "hr/leave", "hr/claims", "hr/payroll", "payments/approvals", "payments/to-pay", "payments/register", "payments/checklist", "payments/budget", "payments/recurring",
  "accounting/bank", "accounting/sql", "accounting/einvoices", "accounting/books", "accounting/parties", "accounting/statutory", "admin/setup", "admin/audit-pack", "admin/audit-trail", "admin/backup"];
const HEREP = SQLP.filter(p => p !== "accounting/sql");
HEREP.splice(HEREP.indexOf("accounting/statutory") + 1, 0, "accounting/sales", "accounting/purchases", "accounting/journals", "accounting/period-close");
const ENTS = [{ id: 1, code: "KLM", name: "Kelmscott Test Sdn Bhd", short_name: "Kelmscott", uses_sql: 1, active: 1, accounts: [], pages: SQLP },
  { id: 2, code: "NOP", name: "Nopwell Test Ltd", short_name: "Nopwell", uses_sql: 0, active: 1, accounts: [], pages: HEREP },
  { id: 3, code: "QRS", name: "Quarrystone Test Sdn Bhd", short_name: "Quarrystone", uses_sql: 1, active: 0, accounts: [], pages: SQLP }];
// what /api/search might answer (made-up records)
const ROW = (o) => Object.assign({ kind: "payment", id: 41, title: "Office rent for the annex", sub: "RM 1,850.00 · Rent", glyph: "payment", entity_id: 1, entity: "KLM",
  month: "2026-10", chip: "Due 3 Nov", tone: "warn", private: false, go: { view: "entity", entity_id: 1, month: "2026-10", payment_id: 41 } }, o);
const RENT = { q: "rent", scope: { entity_id: 1, month: "2026-10", label: "KLM · October 2026" }, actions: { to_explain: { n: 4, elsewhere: 3, entity_id: 1, month: "2026-10" }, last_backup: "2026-11-02T09:15:00" },
  groups: [
    { kind: "payment", label: "Payments", found: 2, more: false, rows: [ROW({}), ROW({ id: 42, title: "Parking rent, level 3", sub: "Rent", private: false, chip: "Paid", tone: "ok",
      go: { view: "entity", entity_id: 1, month: "2026-10", payment_id: 42 } })] },
    { kind: "bank_line", label: "Bank lines", found: 1, more: false, rows: [ROW({ kind: "bank_line", id: 7, title: "TRF RENT ANNEX", sub: "Main current · 29 Oct · RM 1,850.00", glyph: "bank", chip: "To explain", tone: "warn",
      go: { view: "bank", entity_id: 1, month: "2026-10", account_id: 5, filter: "to_explain" } })] },
    { kind: "setup", label: "Setup", found: 1, more: false, rows: [ROW({ kind: "setup", id: "payment_types:9", title: "Rent", sub: "Payment type", glyph: "payment", entity_id: null, entity: null, month: null, chip: null, tone: null,
      go: { view: "setup", sub: "payment_types", id: 9, entity_id: null } })] }] };

(async () => {
  const E = mkEnv(""), { run, loc } = E;
  const settle = () => wait(25), visit = async h => { loc.hash = h; await settle(); };
  const mk = (tag, id, parent) => { const n = new E.Node(tag); n.id = id; (parent || E.body).appendChild(n); return n; };
  mk("div", "tbCompany", E.content); mk("div", "tbUser", E.content);
  const prevM = mk("button", "prevMonth", E.content); mk("button", "nextMonth", E.content); const thisM = mk("button", "thisMonth", E.content); thisM.hidden = true;
  const tbSearch = mk("button", "tb-search", E.content); tbSearch.setAttribute("data-cp-open", "1");
  run(`globalThis.__drawn = []; globalThis.__added = 0;
    for (const v of ["Overview", "Entity", "Checklist", "Budget", "Payees", "Bank", "Sql", "Books", "Payroll", "Audit", "Trail", "Settings", "Setup", "Einvoices", "Parties", "Statutory"])
      globalThis["view" + v] = async main => { globalThis.__drawn.push(state.view + ":" + state.entity + ":" + state.month); };
    trailNotice = () => {};
    openSetup = async (kind, id) => { state.setup.id = id; };
    addPaymentDrawer = async () => { globalThis.__added++; };
    state.meta = { entities: ${JSON.stringify(ENTS)}, settings: {}, categories: {}, doc_types: {} };
    state.month = "2026-10"; state.entity = 1; state.day = dayKey();`);
  await run("routerBoot()"); await settle();
  const $ = s => E.body.querySelector(s);
  const layer = () => $("#cp-layer"), input = () => $("#cp-input"), resBox = () => $("#cp-results");
  const extraBox = () => $("#cp-extra");  // after the listbox: the skeleton, the error, nothing found, the many-results line
  const resHtml = () => (resBox() ? resBox().innerHTML : "") + (extraBox() ? extraBox().innerHTML : "");
  // the listbox holds only groups of options: nothing else (no button, no alert, no skeleton) is inside role=listbox
  const listboxClean = () => $("#cp-list").children.every(c => c.id === "cp-results") && resBox().children.every(g => g.getAttribute("role") === "group")
    && !$("#cp-list").querySelector("button") && !$("#cp-list").querySelector('[role="alert"]') && !$("#cp-list").querySelector(".cp-skel") && !$("#cp-list").querySelector(".cp-more");
  const status = () => ($("#cp-status") || {}).textContent;
  const active = () => E.document.activeElement.id || E.document.activeElement.tagName;
  const key = (el, k, extra) => E.dispatch(el, { type: "keydown", key: k, ...(extra || {}) });
  const ctrlK = (el, meta) => { if (el) el.focus(); return key(E.document.activeElement, "k", meta ? { metaKey: true } : { ctrlKey: true }); };
  const type = async (q, ms = 200) => { const i = input(); i.value = q; E.dispatch(i, { type: "input" }); await wait(ms); };
  const answer = (i, data) => { const a = E.asks[i]; a.res({ ok: true, status: 200, json: async () => data }); return settle(); };
  const optIds = () => resBox() ? resBox().querySelectorAll("[data-cp-i]").map(o => o.getAttribute("aria-selected")) : [];
  const selected = () => { const o = resBox().querySelector('[aria-selected="true"]'); return o ? +o.getAttribute("data-cp-i") : -1; };
  const groupLabels = () => [...resHtml().matchAll(/class="cp-glabel">([^<]*)</g)].map(m => m[1]);
  const titles = () => [...resHtml().matchAll(/class="cp-title">(.*?)<\/span>/g)].map(m => m[1].replace(/<\/?b>/g, ""));
  const params = u => Object.fromEntries(new URL("http://x" + u).searchParams);
  const close = async () => { if (layer()) { key(input(), "Escape"); await settle(); } };

  await visit("#/KLM/2026-10/payments/register");
  const drawnBefore = run("__drawn.length");

  // ---- opening ----
  prevM.focus();
  { const ev = ctrlK(); await settle();
    ok("Ctrl K opens the palette: a dialog, modal, labelled 'Search and jump', the focus in its box", !!layer() && ev.defaultPrevented && layer().querySelector('[role="dialog"]').getAttribute("aria-modal") === "true"
      && $("#cp-title").textContent === "Search and jump" && active() === "cp-input", active()); }
  ok("the box is a combobox that controls the listbox, with the placeholder of slice 10",
    input().getAttribute("role") === "combobox" && input().getAttribute("aria-controls") === "cp-list" && $("#cp-list").getAttribute("role") === "listbox"
    && input().getAttribute("placeholder") === "Search payments, bank lines, SQL docs and pages");
  ok("the page behind is inert while it is open", E.content.inert === true && E.side.inert === true);
  ok("on open one read is sent with nothing typed, for the company and month on show (the actions' numbers)",
    E.asks.length === 1 && same(params(E.asks[0].url), { q: "", entity_id: "1", month: "2026-10" }), E.asks.map(a => a.url));
  ok("the scope bar: 'Searching KLM · October 2026', This month pressed", $("#cp-scope-label").textContent === "KLM · October 2026"
    && $('[data-cp-mo="this"]').getAttribute("aria-pressed") === "true" && $('[data-cp-mo="all"]').getAttribute("aria-pressed") === "false");
  ok("with nothing typed: Actions then Go to (no Recent yet)", same(groupLabels(), ["Actions", "Go to"]), groupLabels());
  { const t = titles();
    ok("the actions for a company Kept in SQL Account", same(t.slice(0, 7), ["Add a payment", "Fetch from SQL exports", "Explain bank lines", "Import a bank statement", "Make an encrypted backup", "Build the audit pack", "Switch company"]), t);
    ok("Go to lists the company's built pages, from the menu, and leaves out those not built yet (Staff, Leave, Claims, Approvals, To pay)",
      t.includes("Payments register") && t.includes("SQL import") && t.includes("Budget") && t.includes("Backup") && t.includes("Payroll")
      && !t.includes("Staff") && !t.includes("Leave") && !t.includes("Approvals") && !t.includes("To pay") && !t.includes("Claims and advances") && !t.includes("Sales"), t); }
  await answer(0, { q: "", groups: [], actions: RENT.actions });
  ok("the read's numbers fill the actions: lines still to explain, the last backup", /4 lines still to explain/.test(resHtml()) && /Last one 2 Nov/.test(resHtml()), resHtml().slice(0, 200));
  ok("lines waiting in other companies or months are said apart from the count the click opens",
    /4 lines still to explain, and 3 more in other months or companies/.test(resHtml()), resHtml().slice(0, 300));
  ok("Switch company's line names the companies in use (a stopped one is left out)", /KLM or NOP</.test(resHtml()) && !/QRS/.test(resHtml()));
  key(input(), "Tab"); const t1 = active(); $('[data-cp-mo="all"]').focus(); ctrlK(); await settle();
  ok("Ctrl K while it is open takes the focus back to the box (nothing else opens)", active() === "cp-input" && E.body.querySelectorAll("#cp-layer").length === 1, t1 + " " + active());
  await close(); ok("Esc closed it", !layer());
  ok("Esc put the focus back on what had it before (Previous month)", active() === "prevMonth", active());
  ok("...and the page behind can be reached again", E.content.inert === false && E.side.inert === false);
  run("DLG.asking = 1"); ctrlK(); await settle();
  ok("Ctrl K is ignored while a confirm is open", !layer());
  run("DLG.asking = 0");

  // ---- typing, reading, results ----
  ctrlK(prevM, true); await settle();
  ok("Cmd K opens it too", !!layer() && active() === "cp-input");
  const n0 = E.asks.length;
  { const i = input(); i.value = "rent"; E.dispatch(i, { type: "input" }); await wait(60); }
  ok("no read while the typing has not paused 150 ms", E.asks.length === n0);
  await wait(150);
  ok("then one read with the words, the company and the month", E.asks.length === n0 + 1 && same(params(E.asks[n0].url), { q: "rent", entity_id: "1", month: "2026-10" }), E.asks.slice(n0).map(a => a.url));
  ok("the skeleton shows as soon as it is sent, with a hidden status 'Searching KLM · October 2026'", /cp-skel/.test(resHtml()) && status() === "Searching KLM · October 2026" && $("#cp-status").getAttribute("role") === "status", status());
  ok("...after the listbox, not in it", !!extraBox()?.querySelector(".cp-skel") && listboxClean());
  await answer(n0, RENT);
  ok("the results, grouped in the server's order between Actions and Go to", same(groupLabels(), ["Payments", "Bank lines", "Setup"]), groupLabels());
  ok("each row: tile, title, chip, sub line with company and month", /Office rent for the annex/.test(titles().join("|")) && /<span class="pill warn">Due 3 Nov<\/span>/.test(resHtml())
    && /RM 1,850.00 · Rent · KLM · Oct 2026/.test(resHtml()) && /<span class="pill ok">Paid<\/span>/.test(resHtml()), resHtml().slice(0, 600));
  ok("only the first match in a title is bolded", /Office <b>rent<\/b> for the annex/.test(resHtml()) && /TRF <b>RENT<\/b> ANNEX/.test(resHtml()) && (resHtml().match(/<b>/g) || []).length === 4, resHtml().match(/<b>[^<]*<\/b>/g));
  ok("the hidden status says how many, where", status() === "4 results in KLM · October 2026", status());
  ok("the first row is selected and is the box's active descendant", selected() === 0 && input().getAttribute("aria-activedescendant") === "cp-opt-0" && $("#cp-opt-0").getAttribute("role") === "option");
  ok("the results are drawn, not the page: no page was drawn again", run("__drawn.length") === drawnBefore, run("__drawn.length") - drawnBefore);
  { const rows = resBox().querySelectorAll("[data-cp-i]"), want = RENT.groups.flatMap(g => g.rows).map(r => run(`addrOf(linkPlace(${JSON.stringify(r.go)}))`));
    ok("a result is a link to the address it opens (a new tab and Copy link address work), skipped by Tab, as the bell's rows are",
      rows.length === 4 && rows.every((r, i) => r.tagName === "a" && r.getAttribute("href").replace(/&amp;/g, "&") === want[i] && r.getAttribute("role") === "option" && r.getAttribute("tabindex") === "-1")
      && want[0] === "#/KLM/2026-10/payments/register/41", rows.map(r => r.tagName + " " + r.getAttribute("href")));
    ok("...and Tab's controls leave the result links out", !layer().querySelector(".cp-panel").querySelectorAll(run("CP_FOCUSABLE")).some(n => n.tagName === "a"));
    const at = loc.hash, drawn = run("__drawn.length");
    const ctrl = E.dispatch(rows[0], { type: "click", button: 0, ctrlKey: true }), mid = E.dispatch(rows[0], { type: "click", button: 1 }), shift = E.dispatch(rows[1], { type: "click", button: 0, shiftKey: true });
    await settle();
    ok("Ctrl, Shift and middle clicks are the browser's: nothing is prevented, the palette stays and the page is not changed",
      !ctrl.defaultPrevented && !mid.defaultPrevented && !shift.defaultPrevented && !!layer() && loc.hash === at && run("__drawn.length") === drawn && !E.store["hrp.search.recent"], [at, loc.hash]); }

  // ---- keys ----
  key(input(), "ArrowDown"); const s1 = selected(); key(input(), "ArrowDown"); key(input(), "ArrowDown"); const s3 = selected(); key(input(), "ArrowDown");
  ok("ArrowDown moves down and wraps from the last row to the first", s1 === 1 && s3 === 3 && selected() === 0 && input().getAttribute("aria-activedescendant") === "cp-opt-0", [s1, s3, selected()]);
  key(input(), "ArrowUp");
  ok("ArrowUp wraps from the first row to the last", selected() === 3);
  key(input(), "Home"); const h = selected(); key(input(), "End");
  ok("Home jumps to the first, End to the last", h === 0 && selected() === 3);
  ok("a keyboard move brings the row into view", E.scrolled.length > 0 && E.scrolled[E.scrolled.length - 1] === "cp-opt-3", E.scrolled);
  E.scrolled.length = 0;
  E.dispatch($("#cp-opt-1").querySelector(".cp-title"), { type: "mousemove" });
  ok("hovering a row selects it without scrolling", selected() === 1 && E.scrolled.length === 0 && optIds().filter(x => x === "true").length === 1, [selected(), E.scrolled]);
  { const panel = layer().querySelector(".cp-panel"), focusables = () => panel.querySelectorAll('button:not([disabled]),input:not([disabled])');
    const last = focusables()[focusables().length - 1]; last.focus();
    const ev = key(last, "Tab");
    ok("Tab from the last control goes back to the box (it stays inside)", ev.defaultPrevented && active() === "cp-input", active());
    const ev2 = key(input(), "Tab", { shiftKey: true });
    ok("Shift+Tab from the box goes to the last control", ev2.defaultPrevented && E.document.activeElement === last, active()); }
  input().focus();
  key(input(), "Home");
  E.drawer.hidden = false; run("state.drawerDirty = null");
  { const ev = key(input(), "Escape"); await settle();
    ok("Esc closes the palette only: the event stops there, so the drawer under it stays open", !layer() && ev.stopped && E.drawer.hidden === false); }
  E.drawer.hidden = true; run("dlgInert()");

  // ---- a pick ----
  ctrlK(prevM); await settle();
  const n1 = E.asks.length; await type("rent"); await answer(n1, RENT);
  key(input(), "Enter"); await settle(); await settle();
  ok("Enter opens the selected row through goTo: the payment, for its company and month", !layer() && run("state.view") === "entity" && run("state.openPayment") === 41 && loc.hash === "#/KLM/2026-10/payments/register/41", loc.hash);
  { const rec = JSON.parse(E.store["hrp.search.recent"] || "[]");
    ok("the pick is kept in Recent: kind, id, title, glyph, where it opens; no sub line, no amount, no query", rec.length === 1 && rec[0].kind === "payment" && rec[0].id === 41 && rec[0].title === "Office rent for the annex"
      && same(rec[0].go, { view: "entity", entity_id: 1, month: "2026-10", payment_id: 41 }) && !("sub" in rec[0]) && !/1,850|rent"\s*,\s*"q|"q"/.test(E.store["hrp.search.recent"]), E.store["hrp.search.recent"]); }
  ok("the words typed never reach the address", E.seen.every(h => !/rent/i.test(h.replace("/register", ""))) && !/q=/.test(E.seen.join(" ")), E.seen.slice(-4));

  // ---- a private row is never kept ----
  ctrlK(prevM); await settle();
  const n2 = E.asks.length; await type("salary");
  await answer(n2, { ...RENT, q: "salary", groups: [{ kind: "payment", label: "Payments", found: 1, more: false, rows: [ROW({ id: 77, title: "October salary of a person", sub: "Salaries", chip: null, tone: null, private: true,
    go: { view: "entity", entity_id: 1, month: "2026-10", payment_id: 77 } })] }] });
  ok("a private row shows no amount (its type instead)", /Salaries · KLM · Oct 2026/.test(resHtml()) && !/RM /.test(resHtml().split("cp-opt-1")[0] || ""), resHtml().slice(0, 400));
  key(input(), "Enter"); await settle(); await settle();
  { const rec = JSON.parse(E.store["hrp.search.recent"] || "[]");
    ok("a row marked private (a person's pay or zakat) is never kept in Recent", run("state.openPayment") === 77 && rec.length === 1 && rec.every(r => r.id !== 77), E.store["hrp.search.recent"]); }

  // ---- Recent ----
  E.store["hrp.search.recent"] = JSON.stringify([
    { kind: "payment", id: 41, title: "Office rent for the annex", glyph: "payment", go: { view: "entity", entity_id: 1, month: "2026-10", payment_id: 41 }, entity_id: 1, month: "2026-10" },
    { kind: "payment", id: 51, title: "A payment of another company", glyph: "payment", go: { view: "entity", entity_id: 2, month: "2026-10", payment_id: 51 }, entity_id: 2, month: "2026-10" },
    { kind: "payment", id: 52, title: "A payment of a stopped company", glyph: "payment", go: { view: "entity", entity_id: 3, month: "2026-10", payment_id: 52 }, entity_id: 3, month: "2026-10" },
    { kind: "payment", id: 53, title: "A payment of another month", glyph: "payment", go: { view: "entity", entity_id: 1, month: "2026-08", payment_id: 53 }, entity_id: 1, month: "2026-08" },
    { kind: "page", id: "payments/budget", title: "Budget", glyph: "budget" },
    { kind: "action", id: "sql-fetch", title: "Fetch from SQL exports", glyph: "database" },
    { kind: "page", id: "hr/staff", title: "Staff", glyph: "staff" }]);
  ctrlK(prevM); await settle();
  { const t = titles();
    ok("Recent shows at most 3 picks in scope (this company and month), newest first, before Actions and Go to",
      same(groupLabels(), ["Recent", "Actions", "Go to"]) && same(t.slice(0, 3), ["Office rent for the annex", "Budget", "Fetch from SQL exports"]) && !t.includes("A payment of another company")
      && !t.includes("A payment of a stopped company") && !t.includes("A payment of another month"), t.slice(0, 4)); }
  $('[data-cp-mo="all"]').click(); await settle();
  ok("All months: pressed, the label follows, a read with month=all", $('[data-cp-mo="all"]').getAttribute("aria-pressed") === "true" && $("#cp-scope-label").textContent === "KLM · all months"
    && params(E.asks[E.asks.length - 1].url).month === "all", E.asks[E.asks.length - 1].url);
  ok("...and Recent then holds the other month's pick too", titles().includes("A payment of another month"), titles().slice(0, 4));
  await close();

  // ---- the states: error, nothing found, many, late answers ----
  ctrlK(prevM); await settle();
  let n = E.asks.length; await type("rent");
  E.asks[n].rej(new TypeError("Failed to fetch")); await settle();
  ok("error: role alert, 'Search could not read the records', 'Nothing was changed', Try again", /role="alert"/.test(resHtml()) && /Search could not read the records/.test(resHtml())
    && /Nothing was changed\. Try again, or open a page from the menu\./.test(resHtml()) && /data-cp-retry/.test(resHtml()) && status() === "Search could not read the records", resHtml());
  ok("...the error and its button after the listbox, not in it (a listbox holds only options)", !!extraBox()?.querySelector("[data-cp-retry]") && listboxClean());
  $("[data-cp-retry]").focus(); $("[data-cp-retry]").click(); await settle();
  ok("Try again reads again", E.asks.length === n + 2 && params(E.asks[n + 1].url).q === "rent");
  ok("...and the focus it had goes back to the box (the button is drawn away), so Esc still closes the palette", active() === "cp-input", active());
  await answer(n + 1, RENT);
  ok("...and shows the results", same(groupLabels(), ["Payments", "Bank lines", "Setup"]));

  n = E.asks.length; await type("zzqx");
  await answer(n, { ...RENT, q: "zzqx", groups: [] });
  ok("nothing found: 'Nothing matches “zzqx”', where it searched and what to try, no person or request words",
    /Nothing matches “zzqx”/.test(resHtml()) && /Searched KLM · October 2026\. Try a payee, an amount, a PV number, a file name or a page name\./.test(resHtml()) && !/person|request/.test(resHtml()) && status() === "No results in KLM · October 2026", resHtml());
  const hashWas = loc.hash, entWas = run("state.entity"), monthWas = run("state.month");
  ok("...nothing found and its button after the listbox, not in it", !!extraBox()?.querySelector("[data-cp-widen]") && listboxClean());
  $("[data-cp-widen]").click(); await settle();
  ok("'Search all months and companies' widens the palette's scope: a read for all, the label follows",
    same(params(E.asks[E.asks.length - 1].url), { q: "zzqx", entity_id: "all", month: "all" }) && $("#cp-scope-label").textContent === "all companies · all months", E.asks[E.asks.length - 1].url);
  ok("...and leaves the top bar alone: the same company, month and address", loc.hash === hashWas && run("state.entity") === entWas && run("state.month") === monthWas, loc.hash);
  await answer(E.asks.length - 1, { ...RENT, q: "zzqx", groups: [] });
  ok("widened and still nothing: no widen button", /Nothing matches/.test(resHtml()) && !/data-cp-widen/.test(resHtml()));
  await close();

  ctrlK(prevM); await settle();
  n = E.asks.length; await type("an");
  const many = k => ({ kind: k, label: k, found: 12, more: k === "payment", rows: Array.from({ length: 12 }, (_, i) => ROW({ kind: k, id: i + 1, title: `${k} row ${i + 1} an`, chip: null })) });
  await answer(n, { ...RENT, q: "an", groups: ["payment", "bank_line", "sql", "document", "task"].map(many) });
  { const c = resBox().querySelectorAll("[data-cp-i]").length;
    ok("many: at most 3 of each kind and 12 in all, in group order", c === 12 && same(groupLabels(), ["Actions", "payment", "bank_line", "sql"]) && resHtml().split('class="cp-group"').slice(1).every(g => (g.match(/data-cp-i=/g) || []).length === 3), [c, groupLabels()]);
    ok("...with the line that says so (the more mark when there are over 200)", /Showing 12 of \d+\+ results, at most 3 of each kind\. Type more to narrow them, or choose one month or one company\./.test(resHtml()), resHtml().slice(-300));
    ok("...after the listbox, which holds the groups only", !!extraBox()?.querySelector(".cp-more") && listboxClean()); }

  n = E.asks.length; await type("ann"); await type("anne");
  ok("each pause sends its own read", E.asks.length === n + 2);
  await answer(n + 1, { ...RENT, q: "anne", groups: [{ kind: "payment", label: "Payments", found: 1, more: false, rows: [ROW({ title: "The later answer, anne" })] }] });
  await answer(n, { ...RENT, q: "ann", groups: [{ kind: "payment", label: "Payments", found: 1, more: false, rows: [ROW({ title: "The earlier answer, ann" })] }] });
  ok("an answer overtaken by later typing writes nothing", /The later answer/.test(resHtml()) && !/The earlier answer/.test(resHtml()), titles());
  n = E.asks.length; await type("annex"); await close();
  await answer(n, RENT);
  ok("nor does an answer that comes after the palette closed", !layer() && !$("#cp-results"));

  // ---- actions ----
  ctrlK(prevM); await settle();
  n = E.asks.length; await type("switch"); await answer(n, { ...RENT, q: "switch", groups: [] });
  ok("Actions are matched here, by their words (the server found nothing)", titles()[0] === "Switch company" && titles().length === 1, titles());
  key(input(), "Enter"); await settle();
  ok("Switch company closes the palette and opens the company switcher, with the focus in it", !layer() && run("TB.open") === "company" && /^tb-mi-company-/.test(active()), active());
  run("tbClose(false)"); await settle();
  E.drawer.hidden = false; run("dlgInert()");
  ctrlK(prevM); await settle();
  n = E.asks.length; await type("switch"); await answer(n, { ...RENT, q: "switch", groups: [] });
  ok("with a dialog open, Switch company is not offered (the top bar is behind the dialog, so its menu couldn't be reached)", !titles().includes("Switch company"), titles());
  key(input(), "Escape"); await settle();
  E.drawer.hidden = true; run("dlgInert()");
  ctrlK(prevM); await settle();
  const hashBefore = loc.hash, drawnBeforeAdd = run("__drawn.length");
  n = E.asks.length; await type("add a pay", 20); key(input(), "Enter"); await settle();
  ok("Enter before the answer to what was typed opens nothing yet (never a row of before), and sends the read at once",
    !!layer() && loc.hash === hashBefore && run("__drawn.length") === drawnBeforeAdd && E.asks.length === n + 1, loc.hash);
  await answer(n, { ...RENT, q: "add a pay", groups: [] }); await settle();
  ok("...the answer's first row then opens: Add a payment, on the company's register", !layer() && run("state.view") === "entity" && loc.hash === "#/KLM/2026-10/payments/register", loc.hash);
  // In a filed month the register draws no Add a payment button: the action says why nothing opened, not nothing.
  run("globalThis.__toasts = []; toast = (m, bad) => { globalThis.__toasts.push(m); };");
  const filedBanner = mk("div", "filedBanner", E.content); filedBanner.className = "banner ok filed";
  ctrlK(prevM); await settle();
  n = E.asks.length; await type("add a pay", 20); key(input(), "Enter"); await settle(); await answer(n, { ...RENT, q: "add a pay", groups: [] }); await settle();
  ok("Add a payment in a filed month opens the register and says why no form opened", !layer() && run("__toasts.length") === 1
    && /is filed, so no payment can be added/.test(run("__toasts[0]")) && run("__added") === 0, run("__toasts"));
  filedBanner.remove(); run("__toasts = []");
  ctrlK(prevM); await settle();
  n = E.asks.length; await type("add a pay", 20); key(input(), "Enter"); await settle(); await answer(n, { ...RENT, q: "add a pay", groups: [] }); await settle();
  ok("...and says nothing in a month that isn't filed", run("__toasts.length") === 0, run("__toasts"));
  ctrlK(prevM); await settle();
  n = E.asks.length; await type("budget"); await answer(n, { ...RENT, q: "budget", groups: [] });
  ok("Go to rows are matched by their words too", titles().includes("Budget"), titles());
  const bi = titles().indexOf("Budget"); for (let i = 0; i < bi; i++) key(input(), "ArrowDown");
  key(input(), "Enter"); await settle(); await settle();
  ok("a Go to row opens the page for the company in scope", run("state.view") === "budget" && loc.hash === "#/KLM/2026-10/payments/budget", loc.hash);

  // ---- a company Kept here, and all companies ----
  await visit("#/NOP/2026-10/payments/register");
  ctrlK(prevM); await settle();
  { const t = titles();
    ok("for a company Kept here: no Fetch from SQL exports and no SQL import; its Kept here pages not built yet are left out", !t.includes("Fetch from SQL exports") && !t.includes("SQL import") && !t.includes("Sales") && !t.includes("Period close") && t.includes("Payments register"), t);
    ok("...and the read is for that company", params(E.asks[E.asks.length - 1].url).entity_id === "2"); }
  await close();
  await visit("#/all/2026-10/overview");
  ctrlK(prevM); await settle();
  ok("on the Overview of all companies it searches all companies", $("#cp-scope-label").textContent === "all companies · October 2026" && params(E.asks[E.asks.length - 1].url).entity_id === "all");
  ok("...with the SQL action, as one company in use is Kept in SQL Account", titles().includes("Fetch from SQL exports") && titles().includes("SQL import"));
  n = E.asks.length; await type("rent"); await answer(n, RENT);
  const si = titles().indexOf("Rent"); for (let i = 0; i < si; i++) key(input(), "ArrowDown");
  key(input(), "Enter"); await settle(); await settle();
  ok("a Setup record opens its section with its dialog (linkPlace's setup branch)", run("state.view") === "setup" && run("state.setup.kind") === "payment_types" && loc.hash === "#/admin/setup/payment_types/9", loc.hash);

  // ---- the search box, Back, motion ----
  tbSearch.focus(); E.dispatch(tbSearch, { type: "click", button: 0 }); await settle();
  ok("the search box in the top bar opens it", !!layer() && active() === "cp-input");
  E.back(); await settle();
  ok("Back closes it", !layer());
  await visit("#/KLM/2026-10/payments/register");
  E.media.calm = false;
  ctrlK(prevM); await settle();
  ok("with motion: it comes in with the board's classes", layer().querySelector(".cp-dim").classList.contains("cp-in") && layer().querySelector(".cp-panel").classList.contains("cp-in"));
  key(input(), "Escape"); await settle();
  { const L = layer();
    ok("...goes out with cp-out, the page reachable and the focus back at once, while it lets clicks through", !!L && L.classList.contains("cp-closing") && L.querySelector(".cp-panel").classList.contains("cp-out") && E.content.inert === false && active() === "prevMonth", active());
    const p = L.querySelector(".cp-panel"); E.dispatch(p, { type: "animationend" }); await settle();
    ok("...and is gone when its animation ends", !layer()); }
  ctrlK(prevM); await settle(); key(input(), "Escape"); await wait(450);
  ok("...or after 400 ms if animationend never comes", !layer());
  E.dispatch(prevM, { type: "keydown", key: "k", ctrlKey: true }); await settle();
  E.dispatch(layer().querySelector(".cp-dim"), { type: "click", button: 0 }); await wait(450);
  ok("a click on the dim closes it", !layer());

  console.log(JSON.stringify(results));
  process.exit(0);
})().catch(e => { console.log(JSON.stringify([...results, ["the probe ran to the end", false, String(e && e.stack || e)]])); process.exit(0); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
out = subprocess.run(["node", str(probe), bundle], capture_output=True, text=True, encoding="utf-8", timeout=180)
try:
    results = json.loads(out.stdout.strip().splitlines()[-1])
except Exception:
    results = [["the probe printed its results", False, (out.stdout + out.stderr)[:800]]]
for name, ok_, detail in results:
    check(name, ok_, detail)

# the box in the top bar, as index.html has it: after the breadcrumb, before the company switcher; the script after core/next.js
html = ROOT.joinpath("static", "index.html").read_text(encoding="utf-8")
box = html[html.find('id="tb-search"') - 40:html.find("</button>", html.find('id="tb-search"'))]
check("the top bar has the search box after the breadcrumb and before the company switcher",
      0 < html.find('class="crumbs"') < html.find('id="tb-search"') < html.find('id="tbCompany"') < html.find('id="tbUser"'))
check("...a button that opens a dialog, says its keys (Ctrl K, Cmd K) and is named Search",
      '<button type="button" id="tb-search"' in html and 'aria-haspopup="dialog"' in box and 'aria-keyshortcuts="Control+K Meta+K"' in box and 'aria-label="Search"' in box
      and "<kbd" in box and "Ctrl K" in box and "Search payments, bank lines, SQL docs and pages" in box and 'data-cp-open="1"' in box, box)
check("core/search.js is loaded after core/next.js and before the pages",
      html.find("js/core/next.js") < html.find("js/core/search.js") < html.find("js/pages/overview.js"))

css = ROOT.joinpath("static", "app.css").read_text(encoding="utf-8")
phone = css[css.find("/* Search (slice 10"):]
narrow = phone[phone.find("@media (max-width: 700px) {"):]
check("on a phone the search box is a 40 by 40 icon button (its words and keys hidden)",
      ".tb-search { flex: none; width: 40px; min-width: 40px; max-width: 40px; padding: 0; justify-content: center; }" in narrow
      and ".tb-search .tb-search-text, .tb-search kbd { display: none; }" in narrow and ".tb-search { flex: 3 1 0; min-width: 170px; max-width: 380px; box-sizing: border-box; height: 40px;" in phone)
check("on a phone the palette fills the screen and its list scrolls",
      ".cp-layer { padding: 0; }" in narrow and ".cp-panel { width: 100%; height: 100vh; height: 100dvh; max-height: none; border-radius: 0; border: 0; }" in narrow
      and ".cp-list { flex: 1 1 auto; min-height: 0; max-height: 420px; overflow-y: auto;" in phone)
check("the box stays at 17 px (iOS does not zoom), and the key hints are hidden on a touch screen",
      "#cp-input { font-size: 17px; }" in narrow and "font: 400 17px" in phone and "@media (pointer: coarse) { .cp-keys { display: none; } }" in phone)
check("the palette is 640 px wide on a wide screen, above the toast and below a confirm",
      ".cp-panel { position: relative; width: 640px; max-width: 100%;" in phone and ".cp-layer { position: fixed; inset: 0; z-index: 36;" in phone)
check("the matched words in a title are bold in the accent colour, as the board draws them", ".cp-title b { font-weight: 700; color: var(--accent); }" in phone)
forced = phone[phone.find("@media (forced-colors: active) {"):]
forced = forced[:forced.find("\n}\n") + 3]
check("in Windows high contrast the selected row's sub line, bold match, tile, chip and Enter key are all in system colours on Highlight",
      '.cp-opt[aria-selected="true"] { forced-color-adjust: none; background: Highlight; color: HighlightText; }' in forced
      and '.cp-opt[aria-selected="true"] .cp-sub, .cp-opt[aria-selected="true"] .cp-title b { color: HighlightText; }' in forced
      and '.cp-opt[aria-selected="true"] .cp-tile, .cp-opt[aria-selected="true"] .pill, .cp-opt[aria-selected="true"] .cp-kbd { background: Highlight; color: HighlightText;' in forced, forced)
check("the palette is on the board's panel colour, and the selected row on the accent wash (both apart from the panel in both themes)",
      "background: var(--surface); border: 1px solid var(--line); border-radius: 16px; box-shadow: 0 24px 64px var(--shadow); }" in phone
      and '.cp-opt[aria-selected="true"] { background: var(--accent-soft);' in phone)

readme = ROOT.joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "palette_page_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
