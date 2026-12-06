"""Notifications (slice 10): the bell in the top bar and its panel (static/js/core/bell.js, design/canvas/Notifications.dc.html). Made-up
companies and events only. The page script runs in Node against the same small stand-in for the page as palette_page_test (core/bell.js,
core/router.js, core/menu.js, core/topbar.js, core/search.js and core/dialog.js really run; the pages are stubbed to record that they were
drawn), and /api/events... is answered by the probe, when it chooses.

Checks: the bell's number (read when a page is drawn, at most once a minute, again soon after a change was saved and when the tab comes
back into view, never two at once; the badge hidden at 0, '99+' above 99, the bell named 'Notifications, N unread'; a count that can't be
read leaves it as it was and says nothing; no page drawn for it); the panel (a modal dialog labelled by its heading, which has the focus;
the page behind inert; one read, and nothing marked read on opening; loading, error with Try again, rows, empty and many with Show 50 more;
unread rows bold with a dot; each row a link; the badge following the list); the All and Unread tabs with their keys; Tab staying inside
and Esc closing with the focus back; a row clicked marked read alone, then opened through goTo; Mark all with its strip, Undo (sending the
marks before and after) and the server's refusal, the strip gone after 6 seconds; an answer overtaken writes nothing; Ctrl K and the bell
close each other; Back closes it; a confirm open keeps it shut; Open Next up; the motion. Then the top bar's order in index.html (the bell
between the month and the account menu, the theme still in the account menu), the phone rule in app.css, and the README.

Run: .venv\\Scripts\\python -m synthetic_tests.bell_page_test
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
tmp = Path(tempfile.mkdtemp(prefix="hrp-bell-test-"))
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
  // /api/events... waits for the probe to answer it (with its method and body); every other request never answers (nothing else runs).
  const asks = [];
  const fetch = (url, init) => new Promise((res, rej) => { if (String(url).startsWith("/api/events")) asks.push({ url: String(url), method: (init && init.method) || "GET", body: init && init.body ? JSON.parse(init.body) : null, res, rej }); });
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

const SQLP = ["overview", "payments/register", "payments/checklist", "payments/budget", "payments/recurring", "accounting/bank", "accounting/sql", "accounting/einvoices",
  "accounting/books", "accounting/parties", "accounting/statutory", "admin/setup", "admin/audit-pack", "admin/audit-trail", "admin/backup"];
const ENTS = [{ id: 1, code: "KLM", name: "Kelmscott Test Sdn Bhd", short_name: "Kelmscott", uses_sql: 1, active: 1, accounts: [], pages: SQLP },
  { id: 2, code: "NOP", name: "Nopwell Test Ltd", short_name: "Nopwell", uses_sql: 1, active: 1, accounts: [], pages: SQLP }];
const TODAY = (() => { const t = new Date(); return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`; })();
// made-up events, as GET /api/events gives them
const EV = (id, o) => Object.assign({ id, at: `${TODAY}T09:${String(id % 60).padStart(2, "0")}:00`, kind: "sql_listing", entity_id: 1, entity: "KLM", area: "accounting", page: "accounting/sql",
  title: `SQL listing imported ${id}`, body: "KLM · 3 entries added, 1 linked.", tone: "ok", glyph: "database", go: { view: "sql", entity_id: 1, month: "2026-10" }, unread: true }, o);
const LIST = { rows: [
  { id: "trail:2:ok", kind: "trail", at: null, entity_id: null, entity: null, title: "The audit trail needs attention", body: "2 changes were made to the records outside this app.", tone: "bad", glyph: "alert", go: { view: "trail" }, computed: true, unread: true },
  EV(9, { title: "Document uploaded to Studio rent", body: "KLM · Payment for October 2026.", glyph: "upload", kind: "upload", go: { view: "entity", entity_id: 1, month: "2026-10", payment_id: 41 } }),
  EV(8, { title: "SQL amount changed for EXAMPLE POWER", tone: "warn", kind: "sql_amount", entity_id: 2, entity: "NOP", body: "NOP · The payment and SQL amounts now differ. Open SQL import to see them.", go: { view: "sql", entity_id: 2, month: "2026-10" } }),
  EV(7, { title: "Audit trail checked", body: "4,812 entries, chain intact.", glyph: "verified", entity_id: null, entity: null, unread: false, at: "2025-03-02T10:00:00", go: { view: "trail" } })],
  unread: 3, more: false, total: 3 };

(async () => {
  const E = mkEnv(""), { run, loc } = E;
  const settle = () => wait(25), visit = async h => { loc.hash = h; await settle(); };
  const mk = (tag, id, parent) => { const n = new E.Node(tag); n.id = id; (parent || E.body).appendChild(n); return n; };
  mk("div", "tbCompany", E.content);
  const prevM = mk("button", "prevMonth", E.content); mk("button", "nextMonth", E.content); const thisM = mk("button", "thisMonth", E.content); thisM.hidden = true;
  const bell = mk("button", "tb-bell", E.content); bell.setAttribute("data-bell-open", "1"); bell.setAttribute("aria-label", "Notifications");
  const badge = mk("span", "tb-bell-n", bell); badge.hidden = true;
  mk("div", "tbUser", E.content);
  run(`globalThis.__drawn = [];
    for (const v of ["Overview", "Entity", "Checklist", "Budget", "Payees", "Bank", "Sql", "Books", "Payroll", "Audit", "Trail", "Settings", "Setup", "Einvoices", "Parties", "Statutory"])
      globalThis["view" + v] = async main => { globalThis.__drawn.push(state.view + ":" + state.entity + ":" + state.month); };
    trailNotice = () => {};
    state.meta = { entities: ${JSON.stringify(ENTS)}, settings: {}, categories: {}, doc_types: {} };
    state.month = "2026-10"; state.entity = 1; state.day = dayKey();`);
  await run("routerBoot()"); await settle();
  const $ = s => E.body.querySelector(s);
  const layer = () => $("#nt-layer"), rowsHtml = () => ($("#nt-rows") || { innerHTML: "" }).innerHTML;
  const active = () => E.document.activeElement.id || E.document.activeElement.getAttribute?.("data-nt-i") || E.document.activeElement.tagName;
  const key = (el, k, extra) => E.dispatch(el, { type: "keydown", key: k, ...(extra || {}) });
  const click = el => E.dispatch(el, { type: "click", button: 0 });
  const copy = d => JSON.parse(JSON.stringify(d));  // each answer a fresh copy, as from the network: the page may change what it keeps
  const reply = (a, status, data) => { a.res({ ok: status < 400, status, json: async () => copy(data) }); return settle(); };
  const pending = (pred = () => true) => E.asks.filter(a => !a.done && pred(a));
  const take = pred => { const a = E.asks.find(x => !x.done && pred(x)); if (a) a.done = true; return a; };
  const counts = () => pending(a => a.url === "/api/events/count");
  const lists = () => pending(a => a.url.startsWith("/api/events?"));
  const titles = () => [...rowsHtml().matchAll(/class="nt-title">([^<]*)</g)].map(m => m[1]);
  const answerAll = async (pred, status, data) => { for (const a of pending(pred)) { a.done = true; a.res({ ok: status < 400, status, json: async () => copy(data) }); } await settle(); };

  // ---- the number on the bell ----
  ok("drawing a page reads the bell's number (one request)", counts().length === 1, E.asks.map(a => a.url));
  const drawn0 = run("__drawn.length"), main0 = $("#main").innerHTML;
  await answerAll(a => a.url === "/api/events/count", 200, { unread: 3 });
  ok("the badge shows 3 and the bell is named 'Notifications, 3 unread'", badge.textContent === "3" && badge.hidden === false && bell.getAttribute("aria-label") === "Notifications, 3 unread",
    [badge.textContent, badge.hidden, bell.getAttribute("aria-label")]);
  ok("...and nothing else is drawn: no page, no main", run("__drawn.length") === drawn0 && $("#main").innerHTML === main0);
  await visit("#/KLM/2026-10/payments/budget");
  ok("another page drawn within the minute: not read again", counts().length === 0, E.asks.filter(a => !a.done).map(a => a.url));
  run("state.lastWriteAt = Date.now() + 5"); await visit("#/KLM/2026-10/payments/register");
  ok("after a change was saved (api() keeps state.lastWriteAt), the next page drawn reads it again", counts().length === 1);
  await answerAll(a => a.url === "/api/events/count", 200, { unread: 0 });
  ok("0: the badge is hidden and the bell says none unread", badge.hidden === true && bell.getAttribute("aria-label") === "Notifications, none unread");
  ok("api() keeps when a change was last saved (a request other than GET), and not for a read",
    /if \(unsure && typeof state !== "undefined"\) state\.lastWriteAt = Date\.now\(\);/.test(run("api.toString()")) && /const unsure = init\.method !== "GET"/.test(run("api.toString()")));
  E.dispatch(E.document, { type: "visibilitychange" }); await settle();
  ok("the tab coming back into view reads it again at once", counts().length === 1);
  await answerAll(a => a.url === "/api/events/count", 200, { unread: 150 });
  ok("over 99: '99+' (the name says the number)", badge.textContent === "99+" && bell.getAttribute("aria-label") === "Notifications, 150 unread");
  run("bellEnsure()"); await settle();
  ok("bellEnsure within the minute and nothing saved: no read", counts().length === 0);
  run("BELL.countAt = Date.now() - 61000; bellEnsure()"); await settle();
  ok("...a minute on: read again", counts().length === 1);
  run("bellEnsure(); bellEnsure(true)"); await settle();
  ok("...never two at once", counts().length === 1);
  await answerAll(a => a.url === "/api/events/count", 500, { error: "The server could not read the records." });
  ok("a count that can't be read leaves the badge as it was, and says nothing", badge.textContent === "99+" && E.toastEl.innerHTML === "", E.toastEl.innerHTML);

  // ---- opening ----
  prevM.focus();
  click(bell); await settle();
  const dlg = () => layer().querySelector('[role="dialog"]');
  ok("the bell opens the panel: a dialog, modal, labelled by its heading, which has the focus",
    !!layer() && dlg().getAttribute("aria-modal") === "true" && dlg().getAttribute("aria-labelledby") === "nt-title" && $("#nt-title").textContent === "Notifications" && active() === "nt-title", active());
  ok("...with the line that sends to-dos to Next up", /What has happened since you last looked\. What still needs doing is in Next up\./.test(layer().innerHTML));
  ok("...the page behind inert", E.content.inert === true && E.side.inert === true);
  ok("...one read of the newest 50, and nothing marked read on opening", lists().length === 1 && lists()[0].url === "/api/events?limit=50" && !pending(a => a.method === "POST").length, E.asks.map(a => a.url));
  ok("loading: a skeleton and a hidden 'Loading notifications'", /nt-sk-row/.test(rowsHtml()) && /role="status">Loading notifications</.test(rowsHtml()));
  await answerAll(a => a.url.startsWith("/api/events?"), 500, { error: "The server could not read the records." });
  ok("a list that can't be read: 'Notifications could not load', as an alert, with Try again", /role="alert"/.test(rowsHtml()) && /Notifications could not load/.test(rowsHtml())
    && /Nothing was lost\. Things to do are still in Next up\./.test(rowsHtml()) && !!$("[data-nt-retry]"));
  $("[data-nt-retry]").focus(); click($("[data-nt-retry]")); await settle();
  ok("Try again reads it again", lists().length === 1);
  ok("...and the focus it had goes to the heading, not to the page behind (the button is drawn away)",
    $("#nt-title") === E.document.activeElement, active());
  await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  ok("the rows, newest first, the attention row on top", same(titles(), ["The audit trail needs attention", "Document uploaded to Studio rent", "SQL amount changed for EXAMPLE POWER", "Audit trail checked"]), titles());
  ok("each with its tile in its tone, its words and when", /class="nt-tile bad"/.test(rowsHtml()) && /class="nt-tile warn"/.test(rowsHtml()) && /NOP · The payment and SQL amounts now differ/.test(rowsHtml())
    && /class="nt-when">Today, 09:09</.test(rowsHtml()) && /class="nt-when">Now</.test(rowsHtml()) && /class="nt-when">2 Mar 2025</.test(rowsHtml()), rowsHtml().slice(0, 500));
  ok("unread rows are marked (bold, and a dot named Unread); a read one has neither", (rowsHtml().match(/class="nt-row unread"/g) || []).length === 3 && (rowsHtml().match(/aria-label="Unread"/g) || []).length === 3);
  ok("each row is a link to where it happened", /href="#\/KLM\/2026-10\/payments\/register\/41"/.test(rowsHtml()) || /href="#\/[^"]*41[^"]*"/.test(rowsHtml()), (rowsHtml().match(/href="[^"]*"/g) || []).join(" "));
  ok("the badge follows the list's count, and the Unread tab shows it", badge.textContent === "3" && $("#nt-unread-n").textContent === "3");
  ok("Mark all as read can be pressed", $("[data-nt-all]").getAttribute("aria-disabled") === "false");
  ok("no page was drawn for any of it", run("__drawn.length") === drawn0 + 2, run("__drawn.length") - drawn0);

  // ---- tabs ----
  const tabAll = $("#nt-tab-all"), tabUnread = $("#nt-tab-unread");
  ok("All and Unread are tabs: All chosen, in the tab order alone", tabAll.getAttribute("role") === "tab" && tabAll.getAttribute("aria-selected") === "true" && tabAll.getAttribute("tabindex") === "0"
    && tabUnread.getAttribute("tabindex") === "-1" && $("#nt-panel").getAttribute("role") === "tabpanel");
  tabAll.focus(); key(tabAll, "ArrowRight"); await settle();
  ok("ArrowRight: Unread, focused, with the unread rows only", tabUnread.getAttribute("aria-selected") === "true" && active() === "nt-tab-unread" && titles().length === 3 && !titles().includes("Audit trail checked")
    && $("#nt-panel").getAttribute("aria-labelledby") === "nt-tab-unread");
  key(tabUnread, "ArrowLeft"); await settle();
  ok("ArrowLeft back to All", tabAll.getAttribute("aria-selected") === "true" && active() === "nt-tab-all" && titles().length === 4);
  key(tabAll, "End"); await settle(); const atEnd = active(); key(tabUnread, "Home"); await settle();
  ok("End and Home", atEnd === "nt-tab-unread" && active() === "nt-tab-all");

  // ---- keys ----
  const f = layer().querySelectorAll('button:not([disabled]),a[href],[tabindex]:not([tabindex="-1"])');
  f[f.length - 1].focus(); { const ev = key(f[f.length - 1], "Tab"); ok("Tab from the last stays inside (to the first)", ev.defaultPrevented && E.document.activeElement === f[0]); }
  $("#nt-title").focus(); { const ev = key($("#nt-title"), "Tab", { shiftKey: true }); ok("Shift Tab from the heading goes to the last", ev.defaultPrevented && E.document.activeElement === f[f.length - 1]); }
  { const ev = key($("#nt-title"), "Escape"); await settle();
    ok("Esc closes it, the page reachable again, the focus back on the bell that opened it", !layer() && ev.stopped && E.content.inert === false && active() === "tb-bell", active()); }

  // ---- a row ----
  bell.focus(); click(bell); await settle();
  await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  const before = loc.hash;
  click(layer().querySelector('[data-nt-i="1"]')); await settle();
  const mark = take(a => a.method === "POST");
  ok("a row clicked is marked read: that row alone", !!mark && mark.url === "/api/events/read" && same(mark.body, { ids: [9] }), mark && JSON.stringify(mark.body));
  ok("...and is opened only once marked", !!layer() && loc.hash === before);
  await reply(mark, 200, { unread: 2 }); await settle();
  ok("...then the panel closes and the payment opens (goTo)", !layer() && loc.hash !== before && run("state.view") === "entity" && /41/.test(loc.hash), loc.hash);
  ok("...and the badge says 2", badge.textContent === "2");
  click(bell); await settle();
  ok("open, the bell's number fades out (seen); nothing is marked read by it", bell.classList.contains("seen") && !pending(a => a.method === "POST").length);
  await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  const before2 = loc.hash, drawnB = run("__drawn.length");
  click(layer().querySelector('[data-nt-i="2"]')); await settle();
  const slow = take(a => a.method === "POST");
  key($("#nt-title"), "Escape"); await settle();
  ok("closed, its number is back", !layer() && !bell.classList.contains("seen"));
  await reply(slow, 200, { unread: 1 }); await settle();
  ok("a row's mark that answers after the panel was closed opens nothing (a late answer never takes you anywhere)",
    !layer() && loc.hash === before2 && run("__drawn.length") === drawnB, loc.hash);
  click(bell); await settle(); await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  click(layer().querySelector('[data-nt-i="2"]')); await settle();
  const slow2 = take(a => a.method === "POST");
  key($("#nt-title"), "Escape"); await settle(); click(bell); await settle(); await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  await reply(slow2, 200, { unread: 1 }); await settle();
  ok("...nor after it was closed and opened again", !!layer() && loc.hash === before2, loc.hash);
  key($("#nt-title"), "Escape"); await settle();

  // ---- many ----
  click(bell); await settle();
  const many = { rows: Array.from({ length: 50 }, (_, i) => EV(200 - i, { unread: false })), unread: 0, more: true, total: 120 };
  await answerAll(a => a.url.startsWith("/api/events?"), 200, many);
  ok("many: the newest 50, 'Showing 50 of 120.' and Show 50 more", titles().length === 50 && /Showing 50 of 120\./.test(rowsHtml()) && /data-nt-more="1"[^>]*>Show 50 more</.test(rowsHtml()), rowsHtml().slice(-300));
  ok("nothing unread: Mark all as read can't be pressed", $("[data-nt-all]").getAttribute("aria-disabled") === "true");
  click($("[data-nt-more]")); await settle();
  ok("Show 50 more reads the next 50, before the last one shown", lists().length === 1 && lists()[0].url === "/api/events?limit=50&before=151", lists().map(a => a.url));
  await answerAll(a => a.url.startsWith("/api/events?"), 200, { rows: Array.from({ length: 50 }, (_, i) => EV(150 - i, { unread: false })), unread: 0, more: true, total: 120 });
  ok("...added below, the focus on the first of them, and the line says 100 of 120", titles().length === 100 && /Showing 100 of 120\./.test(rowsHtml()) && active() === "50", active());
  key(layer().querySelector(".nt-panel"), "Escape"); await settle();
  // the attention row on top: it is no stored event, so 101 stored events read 'of 101' on every page
  click(bell); await settle();
  await answerAll(a => a.url.startsWith("/api/events?"), 200, { rows: [LIST.rows[0], ...Array.from({ length: 50 }, (_, i) => EV(500 - i, { unread: false }))], unread: 1, more: true, total: 101 });
  ok("with the attention row on top: 'Showing 50 of 101.'", /Showing 50 of 101\./.test(rowsHtml()), rowsHtml().slice(-200));
  click($("[data-nt-more]")); await settle();
  await answerAll(a => a.url.startsWith("/api/events?"), 200, { rows: Array.from({ length: 50 }, (_, i) => EV(450 - i, { unread: false })), unread: 1, more: true, total: 101 });
  ok("...Show 50 more: 'Showing 100 of 101.' (not 100 of 100)", /Showing 100 of 101\./.test(rowsHtml()) && !/of 100\./.test(rowsHtml()), rowsHtml().slice(-200));
  key(layer().querySelector(".nt-panel"), "Escape"); await settle();
  click(bell); await settle();
  await answerAll(a => a.url.startsWith("/api/events?"), 200, { rows: [EV(300, { unread: true }), ...Array.from({ length: 49 }, (_, i) => EV(299 - i, { unread: false }))], unread: 1, more: true, total: 120 });
  click($("#nt-tab-unread")); await settle();
  $("[data-nt-more]").focus(); click($("[data-nt-more]")); await settle();
  ok("Show 50 more in the Unread tab: while it reads, the focus stays on it, drawn again", $("[data-nt-more]") === E.document.activeElement);
  await answerAll(a => a.url.startsWith("/api/events?"), 200, { rows: Array.from({ length: 50 }, (_, i) => EV(250 - i, { unread: false })), unread: 1, more: true, total: 120 });
  ok("...and with none of the new rows unread, on Show 50 more again: never on the page behind", $("[data-nt-more]") === E.document.activeElement,
    E.document.activeElement.tagName);
  key(layer().querySelector(".nt-panel"), "Escape"); await settle();
  // the panel hangs from the bell: under it when the top bar has wrapped lower (a narrow window), never above a bar of one row
  Object.defineProperty(E.Node.prototype, "style", { configurable: true, get() { return this._style || (this._style = { p: {}, setProperty(k, v) { this.p[k] = v; } }); } });
  bell.getBoundingClientRect = () => ({ top: 196, bottom: 236, left: 600, right: 640 });
  click(bell); await settle();
  ok("the panel opens under the bell where the bar has wrapped to (8 px below it)", layer().style.p["--nt-top"] === "244px", JSON.stringify(layer().style.p));
  key(layer().querySelector(".nt-panel"), "Escape"); await settle();
  bell.getBoundingClientRect = () => ({ top: 10, bottom: 50, left: 600, right: 640 });
  click(bell); await settle();
  ok("...and at 60 px under a bar of one row, as before", layer().style.p["--nt-top"] === "60px", JSON.stringify(layer().style.p));
  await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  key(layer().querySelector(".nt-panel"), "Escape"); await settle();
  delete bell.getBoundingClientRect;

  // ---- empty ----
  click(bell); await settle();
  await answerAll(a => a.url.startsWith("/api/events?"), 200, { rows: [], unread: 0, more: false, total: 0 });
  ok("empty: 'You're all caught up'", /You're all caught up/.test(rowsHtml()) && /New events appear here/.test(rowsHtml()));
  key($("#nt-title"), "Escape"); await settle();

  // ---- Mark all, and its Undo ----
  click(bell); await settle();
  await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  click($("[data-nt-all]")); await settle();
  const all = take(a => a.method === "POST");
  ok("Mark all as read sends {all: true}", !!all && same(all.body, { all: true }));
  const WAS = { upto: 6, ids: [8], trail_seen: null }, NOW = { upto: 9, ids: [], trail_seen: "trail:2:ok" };
  await reply(all, 200, { was: WAS, now: NOW, unread: 0 });
  ok("...every row read, the badge gone, and a strip 'All marked as read.' with Undo", !/class="nt-row unread"/.test(rowsHtml()) && badge.hidden === true
    && /role="status"><span>All marked as read\.<\/span>/.test($("#nt-strip").innerHTML) && !!$("[data-nt-undo]"), $("#nt-strip").innerHTML);
  click($("[data-nt-undo]")); await settle();
  const und = take(a => a.method === "POST");
  ok("Undo sends the marks before, and the marks as Mark all left them", !!und && same(und.body, { restore: WAS, if_now: NOW }), und && JSON.stringify(und.body));
  ok("...the strip goes and the focus goes to the heading", $("#nt-strip").innerHTML === "" && active() === "nt-title");
  await reply(und, 200, { restored: true, unread: 3 });
  ok("...then the list is read again and the badge says 3", lists().length === 1 && badge.textContent === "3");
  await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  click($("[data-nt-all]")); await settle();
  await reply(take(a => a.method === "POST"), 200, { was: WAS, now: NOW, unread: 0 });
  click($("[data-nt-undo]")); await settle();
  await reply(take(a => a.method === "POST"), 409, { error: "Something was marked read since, so the read marks were left as they are." });
  ok("an Undo the server refuses (the marks moved since) says its words, as an alert", /role="alert"><span>Something was marked read since, so the read marks were left as they are\./.test($("#nt-strip").innerHTML), $("#nt-strip").innerHTML);
  click($("[data-nt-all]")); await settle();
  ok("Mark all with nothing unread sends nothing", !pending(a => a.method === "POST").length);
  run("BELL.unread = 2"); click($("[data-nt-all]")); await settle();
  await reply(take(a => a.method === "POST"), 200, { was: WAS, now: NOW, unread: 0 });
  await wait(6100);
  ok("the strip goes by itself after 6 seconds", $("#nt-strip").innerHTML === "");
  key($("#nt-title"), "Escape"); await settle();

  // ---- an answer overtaken ----
  click(bell); await settle();
  const late = take(a => a.url.startsWith("/api/events?"));
  key($("#nt-title"), "Escape"); await settle();
  click(bell); await settle();
  await reply(late, 200, { rows: [EV(77, { title: "From before" })], unread: 9, more: false, total: 1 });
  ok("a list read before the panel was closed and opened again writes nothing", !titles().includes("From before") && /nt-sk-row/.test(rowsHtml()) && badge.textContent !== "9");
  await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  ok("...the newer one does", titles().length === 4);
  key($("#nt-title"), "Escape"); await settle();
  click(bell); await settle();
  const gone = take(a => a.url.startsWith("/api/events?"));
  key($("#nt-title"), "Escape"); await settle();
  await reply(gone, 200, LIST);
  ok("...nor once it is closed", !layer());

  // ---- with the search palette, a confirm, Back ----
  click(bell); await settle(); await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  E.dispatch($("#nt-title"), { type: "keydown", key: "k", ctrlKey: true }); await settle();
  ok("Ctrl K closes the panel first and opens search", !layer() && !!$("#cp-layer"));
  click(bell); await settle();
  ok("the bell, with search open, closes search first", !!layer() && !$("#cp-layer") || !!layer() && $("#cp-layer").classList.contains("cp-closing"));
  await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  E.back(); await settle();
  ok("Back closes it", !layer());
  run("DLG.asking = 1"); click(bell); await settle();
  ok("the bell is ignored while a confirm is open", !layer());
  run("DLG.asking = 0");

  // ---- Open Next up ----
  await visit("#/KLM/2026-10/payments/register");
  click(bell); await settle(); await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  click(layer().querySelector("[data-nt-next]")); await settle();
  ok("Open Next up closes it and opens the Overview", !layer() && run("state.view") === "overview", run("state.view"));

  // ---- motion ----
  E.media.calm = false;
  click(bell); await settle();
  ok("with motion: the panel comes in (nt-in)", layer().querySelector(".nt-panel").classList.contains("nt-in"));
  await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  key($("#nt-title"), "Escape"); await settle();
  { const L = layer();
    ok("...goes out with nt-out while clicks pass through, the focus back at once", !!L && L.classList.contains("nt-closing") && L.querySelector(".nt-panel").classList.contains("nt-out") && E.content.inert === false);
    E.dispatch(L.querySelector(".nt-panel"), { type: "animationend" }); await settle();
    ok("...and is gone when its animation ends", !layer()); }
  click(bell); await settle(); await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  E.dispatch(layer().querySelector(".nt-cover"), { type: "click", button: 0 }); await wait(450);
  ok("a click on the cover closes it (after 400 ms at most)", !layer());
  click(bell); await settle(); await answerAll(a => a.url.startsWith("/api/events?"), 200, LIST);
  click($("[data-nt-all]")); await settle();
  await reply(take(a => a.method === "POST"), 200, { was: WAS, now: NOW, unread: 0 });
  ok("with motion, Mark all fades the dots first", layer().querySelector(".nt-list").classList.contains("nt-fading") && /class="nt-row unread"/.test(rowsHtml()));
  await wait(260);
  ok("...then the rows turn read and the strip shows", !/class="nt-row unread"/.test(rowsHtml()) && /All marked as read/.test($("#nt-strip").innerHTML));

  console.log(JSON.stringify(results));
  process.exit(0);
})().catch(e => { console.log(JSON.stringify([...results, ["the probe ran to the end", false, String(e && e.stack || e)]])); process.exit(0); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
out = subprocess.run(["node", str(probe), bundle], capture_output=True, text=True, encoding="utf-8", timeout=240)
try:
    results = json.loads(out.stdout.strip().splitlines()[-1])
except Exception:
    results = [["the probe printed its results", False, (out.stdout + out.stderr)[:800]]]
for name, ok_, detail in results:
    check(name, ok_, detail)

# the top bar, as index.html has it: breadcrumb, search, company, month, the bell, the account menu; the script after core/search.js
html = ROOT.joinpath("static", "index.html").read_text(encoding="utf-8")
check("the top bar's order: breadcrumb, search, company, month, the bell, the account menu",
      0 < html.find('class="crumbs"') < html.find('id="tb-search"') < html.find('id="tbCompany"') < html.find('class="month-pick"') < html.find('id="tb-bell"') < html.find('id="tbUser"'))
bell = html[html.find('id="tb-bell"') - 40:html.find("</button>", html.find('id="tb-bell"'))]
check("...the bell is a button that opens a dialog, with the bell glyph and its number hidden until there is one",
      '<button type="button" id="tb-bell"' in html and 'aria-haspopup="dialog"' in bell and 'data-bell-open="1"' in bell and "#i-bell" in bell
      and '<span id="tb-bell-n" class="tb-bell-n" aria-hidden="true" hidden></span>' in bell, bell)
check("core/bell.js is loaded after core/search.js and before the pages",
      html.find("js/core/search.js") < html.find("js/core/bell.js") < html.find("js/pages/overview.js"))
topbar = ROOT.joinpath("static", "js", "core", "topbar.js").read_text(encoding="utf-8")
check("the theme stays in the account menu (the bar is short of width for a button of its own)", "data-theme-set" in topbar and 'id="tb-theme' not in html)

css = ROOT.joinpath("static", "app.css").read_text(encoding="utf-8")
part = css[css.find("/* Notifications (slice 10"):]
narrow = part[part.find("@media (max-width: 700px) {"):]
check("the panel is 420 px under the bell, below the search palette and above the toast",
      ".nt-panel { position: absolute; top: var(--nt-top, 60px); right: 32px; width: 420px;" in part and ".nt-layer { position: fixed; inset: 0; z-index: 35; }" in part)
check("the panel and its rows are on the board's panel colour, unread rows tinted apart from it in both themes, and the number fades while it is open",
      "overflow: hidden; background: var(--surface);" in part and ".nt-row { display: flex;" in part and "background: var(--surface); }" in part[part.find(".nt-row {"):part.find(".nt-row {") + 220]
      and ".nt-row.unread { background: light-dark(#F7F9FE, #162033); }" in part and ".tb-bell.seen .tb-bell-n { opacity: 0; }" in part and ".tb-bell-n { transition: opacity .2s ease-out; }" in part)
forced = part[part.find("@media (forced-colors: active) {"):]
forced = forced[:forced.find("\n}\n") + 3]
check("in Windows high contrast the unread dot, the numbers and the tiles are drawn in system colours and an unread row has a bar",
      ".nt-dot, .nt-count, .tb-bell-n { forced-color-adjust: none; background: Highlight; color: HighlightText; }" in forced
      and ".nt-tile { forced-color-adjust: none;" in forced and ".nt-row.unread { border-inline-start: 4px solid Highlight;" in forced, forced)
check("on a phone the panel is full width", ".nt-panel { top: 0; left: 0; right: 0; width: 100%; max-width: none;" in narrow)
check("the badge is hidden at 0", ".tb-bell-n[hidden] { display: none; }" in part)

readme = ROOT.joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "bell_page_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
