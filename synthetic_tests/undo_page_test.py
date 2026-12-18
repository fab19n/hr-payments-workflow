"""Undo in a message (slice 10): the page's side of it (undoOffer in static/js/core/saved.js and the messages that use it). Made-up
words and ids only. The page script runs in Node against the same small stand-in for the page as states_test (the real toast stack,
api() and afterSaved(); fetch answered by the probe, the page's draw and closeDrawer recorded).

Checks: no Undo unless the change's reply carries the server's offer; Undo sends only the offer's ids to POST /api/undo, once, even when
clicked twice; done: the shared Undone message (brand, 4 seconds, no Undo of its own, the server's words), then the page on show now read
again as a change with no dialog of its own (a dialog opened since stays, nothing closed), or the part the caller names, asked for when
Undo is clicked; refused: the server's words, with Open in the audit trail on the entry changed since when the server names one, and
nothing read again; no clear answer or a broken connection: it says it isn't known whether it was undone and reads the page again,
never "nothing was changed"; then every message the design lists passes the server's offer (Payment added, Details saved, the pair,
Line explained, Added to a month, Setup's added, saved, stopped, in use again, deleted, the order, put back, the statutory accounts
added, What applies and General settings saved, a checklist item and a reminder deleted, Recurring's saves and salary advances and the
Budget's line saves, batch 7 C2), the page works out no Undo of its own any
more, and only the SQL page's own Undos (Linked, Created, Ignored) are left outside it; the audit trail's entry marks (Undone in
entry M, Undid entry N); and the README lists this test.

Run: .venv\\Scripts\\python -m synthetic_tests.undo_page_test
"""
import json
import re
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
tmp = Path(tempfile.mkdtemp(prefix="hrp-undo-page-test-"))
bundle = app_bundle(tmp / "app.js")

PROBE = r"""const fs = require("fs"), vm = require("vm");
const appPath = process.argv[2];

// ---- a small stand-in for the page ----
const sleep = ms => new Promise(r => setTimeout(r, ms));
const tick = () => sleep(5);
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
const listeners = new Map();   // target -> [{type, fn, capture}]
const addL = (t, type, fn, o) => { const l = listeners.get(t) || []; l.push({ type, fn, capture: o === true || !!(o && o.capture) }); listeners.set(t, l); };
const delL = (t, type, fn, o) => { const c = o === true || !!(o && o.capture); listeners.set(t, (listeners.get(t) || []).filter(x => !(x.type === type && x.fn === fn && x.capture === c))); };
class Node {
  constructor(tag) { this.tagName = tag; this.attrs = {}; this.children = []; this.parent = null; this.hidden = false; this.inert = false; this._html = ""; this.dataset = {}; }
  get id() { return this.attrs.id || ""; } set id(v) { this.attrs.id = v; }
  get className() { return this.attrs.class || ""; } set className(v) { this.attrs.class = v; }
  get classList() {
    const n = this, get = () => n.className.split(/\s+/).filter(Boolean);
    return { add: (...c) => { n.className = [...new Set([...get(), ...c])].join(" "); }, remove: (...c) => { n.className = get().filter(x => !c.includes(x)).join(" "); }, contains: c => get().includes(c) };
  }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k.startsWith("data-")) this.dataset[k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  hasAttribute(k) { return k in this.attrs; }
  removeAttribute(k) { delete this.attrs[k]; }
  set tabIndex(v) { this.attrs.tabindex = String(v); }
  appendChild(c) { if (c.parent) c.remove(); c.parent = this; this.children.push(c); return c; }
  remove() { if (this.parent) { this.parent.children = this.parent.children.filter(x => x !== this); this.parent = null; } }
  get firstElementChild() { return this.children[0] || null; }
  get parentNode() { return this.parent; }
  get isConnected() { let n = this; while (n.parent) n = n.parent; return n === body; }
  contains(o) { for (let n = o; n; n = n.parent) if (n === this) return true; return false; }
  closest(sel) { for (let n = this; n; n = n.parent) if (matches(n, sel)) return n; return null; }
  querySelectorAll(sel) { const out = []; const walk = n => { for (const c of n.children) { if (matches(c, sel)) out.push(c); walk(c); } }; walk(this); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  get textContent() { return (this.text || "") + this.children.map(c => c.textContent).join(""); } set textContent(v) { this.text = String(v); this.children = []; }
  get innerHTML() { return this._html; }
  set innerHTML(h) { this._html = h; this.children = []; parseInto(this, h); }
  focus() {
    for (let n = this; n; n = n.parent) if (n.inert) return;
    document.activeElement = this;
  }
  addEventListener(type, fn, o) { addL(this, type, fn, o); }
  removeEventListener(type, fn, o) { delL(this, type, fn, o); }
  click() { dispatch(this, { type: "click" }); }
}
function parseInto(root, html) {
  const stack = [root]; const tok = /<(\/?)([a-zA-Z0-9]+)((?:[^>"']|"[^"]*"|'[^']*')*?)(\/?)>|([^<]+)/g; let m;
  const VOID = new Set(["use", "input", "br", "img"]);
  while ((m = tok.exec(html))) {
    const top = stack[stack.length - 1];
    if (m[5] !== undefined) { top.text = (top.text || "") + m[5].replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&"); continue; }
    const [, close, tag, attrs, selfClose] = m;
    if (close) { stack.pop(); continue; }
    const n = new Node(tag.toLowerCase());
    for (const [, k, v] of attrs.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) {
      n.setAttribute(k, v === undefined ? "" : v);
      if (k === "hidden") n.hidden = true;
    }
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
  for (const t of [...path].reverse()) { if (ev.stopped) return ev; if (t !== target) call(t, true); }   // capture, outermost first
  for (const t of path) { if (ev.stopped) return ev; call(t, false); }                                  // the target (all its listeners once), then bubbling
  return ev;
}

const body = new Node("body");
const main = new Node("main"); main.id = "main";
const nav = new Node("nav"); nav.id = "nav";
const monthLabel = new Node("span"); monthLabel.id = "monthLabel";
const side = new Node("aside"); side.className = "side";
const content = new Node("div"); content.className = "content";
const drawer = new Node("aside"); drawer.id = "drawer"; drawer.className = "drawer"; drawer.hidden = true;
const box = new Node("div"); box.id = "toast"; box.className = "toast-stack";
for (const n of [side, content, drawer, box, main, nav, monthLabel]) body.appendChild(n);
let calm = true;
const document = {
  body, activeElement: body,
  querySelector: sel => body.querySelector(sel), querySelectorAll: sel => body.querySelectorAll(sel),
  getElementById: id => body.querySelector("#" + id),
  createElement: tag => new Node(tag),
  addEventListener(type, fn, o) { addL(document, type, fn, o); }, removeEventListener(type, fn, o) { delL(document, type, fn, o); },
};
let fetchCalls = 0, fetchImpl = () => new Promise(() => {});   // the page's first request never answers: nothing else runs
const fetch = (...a) => { fetchCalls++; return fetchImpl(...a); };
const ctx = vm.createContext({ document, fetch, console, setTimeout, clearTimeout, FormData: class {},
  localStorage: { getItem: () => null, setItem() {} }, window: { open() {}, print() {}, matchMedia: () => ({ matches: calm }) } });
const run = code => vm.runInContext(code, ctx);
vm.runInContext(fs.readFileSync(appPath, "utf8"), ctx);
const results = [], ok = (name, v, detail) => results.push([name, !!v, detail === undefined ? "" : String(detail)]);
const toasts = () => box.children.filter(c => c.className.split(/\s+/).includes("toast"));
const texts = () => toasts().map(t => t.textContent);

const last = () => toasts()[toasts().length - 1];
const ID1 = "0123456789abcdef0123456789abcdef", ID2 = "fedcba9876543210fedcba9876543210";
let sent = [], answer = () => new Promise(() => {});
fetchImpl = (path, init) => { sent.push([path, init.method, init.body]); return answer(path, init); };
const reply = (status, data) => () => Promise.resolve({ ok: status < 400, status, json: async () => { if (data === undefined) throw new SyntaxError("not JSON"); return data; } });
// the page's draw and closing a dialog, recorded; afterSaved is the real one, watched for what it is given
run(`globalThis.__drawn = []; globalThis.__after = []; globalThis.__closed = 0;
  render = o => { __drawn.push(o || null); return true; };
  closeDrawer = () => { __closed++; drawerHide(); };
  const __realAfter = afterSaved;
  afterSaved = (...a) => { __after.push({ n: a.length, page: a[0] === render }); return __realAfter(...a); };`);
const reset = () => { sent = []; run(`__drawn.length = 0; __after.length = 0; __closed = 0`); for (const t of [...toasts()]) t.remove(); run(`TOASTS.list.length = 0`); };
globalThis.drawerHide = () => { drawer.hidden = true; };
run(`globalThis.drawerHide = () => {}`);
const click = async el => { el.click(); await sleep(30); };

(async () => {
  // ---- no offer, no Undo ----
  const none = ["{}", "{ undo: null }", "{ undo: { offers: [] } }", "null", "{ undo: { offers: 'x' } }"].map(r => JSON.stringify(run(`undoOffer(${r})`)));
  ok("no Undo is offered unless the reply carries the server's offer", none.every(x => x === "{}"), none);
  run(`toast("Payment removed", false, undoOffer({ unlinked: [] }))`);
  ok("...so a message for a change with no offer has no Undo button", toasts().length === 1 && !last().querySelector('[data-toast-act="undo"]'));
  reset();

  // ---- done ----
  run(`toast("Payment added", false, undoOffer({ id: 5, undo: { offers: ["${ID1}", "${ID2}"], until: "later" } }))`);
  const ub = last().querySelector('[data-toast-act="undo"]');
  ok("a reply with an offer: the message has Undo, and shows for 8 seconds", !!ub && run(`TOASTS.list[TOASTS.list.length - 1].ms`) === 8000);
  drawer.hidden = false;  // a dialog opened since the change: Undo has no dialog of its own
  answer = reply(200, { ok: true, entry: 9, words: "Sample parcel is taken off again. The undo is entry 9 in the audit trail." });
  await click(ub);
  ok("Undo sends only the offer's ids, to POST /api/undo", sent.length === 1 && sent[0][0] === "/api/undo" && sent[0][1] === "POST"
     && sent[0][2] === JSON.stringify({ offers: [ID1, ID2] }), JSON.stringify(sent));
  const done = last();
  ok("done: the shared Undone message with the server's words, in the brand colour, as a status",
     done && done.classList.contains("brand") && done.getAttribute("role") === "status" && done.textContent.includes("Undone")
     && done.textContent.includes("Sample parcel is taken off again. The undo is entry 9 in the audit trail."), done && done.textContent);
  ok("...for 4 seconds, with no Undo of its own", run(`TOASTS.list[TOASTS.list.length - 1].ms`) === 4000 && !done.querySelector('[data-toast-act="undo"]'));
  const A = run(`JSON.stringify(__after)`), D = run(`JSON.stringify(__drawn)`);
  ok("...then the page on show now is read again, as a change with no dialog of its own", A === JSON.stringify([{ n: 1, page: true }]) && D === JSON.stringify([{ saved: true }]), A + " " + D);
  ok("...and the dialog opened since is left open: nothing is closed", run(`__closed`) === 0 && drawer.hidden === false);
  drawer.hidden = true;
  reset();

  // ---- once ----
  answer = reply(200, { ok: true, entry: 10, words: "Back." });
  run(`globalThis.__u = undoOffer({ undo: { offers: ["${ID1}"] } }).undo; __u(); __u();`); await sleep(30);
  ok("Undo is sent once: a second click while it goes sends nothing", sent.length === 1, sent.length);
  reset();

  // ---- the part the caller names, asked for when Undo is clicked ----
  run(`globalThis.__asked = 0; globalThis.__u = undoOffer({ undo: { offers: ["${ID1}"] } }, () => { __asked++; return o => { __drawn.push("part"); return true; }; }).undo`);
  const before = run(`__asked`);
  answer = reply(200, { ok: true, entry: 11, words: "Back." });
  run(`__u()`); await sleep(30);
  ok("a caller's own reading back is asked for when Undo is clicked, and used instead of the page's draw",
     before === 0 && run(`__asked`) === 1 && run(`JSON.stringify(__drawn)`) === JSON.stringify(["part"]) && run(`__after[0].page`) === false);
  reset();

  // ---- refused, with the entry changed since ----
  const why = "Sample parcel was changed again since, in entry 12, so Undo would overwrite that. Change it back by hand. Nothing was changed.";
  run(`toast("Details saved", false, undoOffer({ ok: true, undo: { offers: ["${ID1}"] } }))`);
  answer = reply(409, { error: why, entry: 12 });
  await click(last().querySelector('[data-toast-act="undo"]'));
  let t = last(), a = t && t.querySelector('a[data-toast-act="action"]');
  ok("refused: the server's words, as an alert", t && t.classList.contains("bad") && t.getAttribute("role") === "alert" && t.textContent.includes(why), t && t.textContent);
  ok("...with Open in the audit trail on the entry changed since", a && a.textContent === "Open in the audit trail" && a.getAttribute("href") === "#/admin/audit-trail?entry=12", a && a.getAttribute("href"));
  ok("...and nothing is read again", run(`__after.length`) === 0 && run(`__drawn.length`) === 0);
  reset();
  run(`toast("Saved", false, undoOffer({ undo: { offers: ["${ID1}"] } }))`);
  answer = reply(409, { error: "Too late to undo here: Undo lasts 2 minutes after a change. Change it back by hand. Nothing was changed." });
  await click(last().querySelector('[data-toast-act="undo"]'));
  t = last();
  ok("refused with no entry named: the words alone, no way to the trail", t && t.textContent.includes("Too late to undo here") && !t.querySelector('[data-toast-act="action"]'), t && t.textContent);
  reset();

  // ---- no clear answer ----
  run(`toast("Saved", false, undoOffer({ undo: { offers: ["${ID1}"] } }))`);
  answer = reply(500);
  await click(last().querySelector('[data-toast-act="undo"]'));
  t = last();
  ok("a server failure: it isn't known whether it was undone, and the page is read again",
     t && t.classList.contains("bad") && t.textContent.includes("It isn't known whether it was undone: the page is read again.") && !/Nothing was changed/.test(t.textContent)
     && run(`JSON.stringify(__after)`) === JSON.stringify([{ n: 1, page: true }]), t && t.textContent);
  reset();
  run(`toast("Saved", false, undoOffer({ undo: { offers: ["${ID1}"] } }))`);
  answer = () => Promise.reject(new TypeError("Failed to fetch"));
  await click(last().querySelector('[data-toast-act="undo"]'));
  t = last();
  ok("the connection broke: the same, said once, with the page read again",
     toasts().length === 1 && t.textContent.includes("The connection to HR Payments broke.") && t.textContent.includes("It isn't known whether it was undone")
     && run(`__after.length`) === 1, toasts().map(x => x.textContent));

  // ---- Setup's record dialog left on show by the change: opened again after the undo (or closed when the record is gone) ----
  reset();
  run(`globalThis.__opened = []; openSetup = async (k, id, o) => { __opened.push([k, id, !!(o && o.force), typeof (o && o.keep)]); };`);
  const suCase = async (onShow, recordId, res, between) => {
    reset(); run(`__opened.length = 0`);
    drawer.hidden = !onShow;
    run(`state.setup.drawer = ${onShow ? JSON.stringify({ kind: "statutory_accounts", id: onShow }) : "null"}`);
    run(`toast("Saved", false, undoOffer({ undo: { offers: ["${ID1}"] } }, suUndoAgain("statutory_accounts", ${JSON.stringify(recordId)})))`);
    let release;
    answer = () => new Promise(r => { release = () => r({ ok: true, status: 200, json: async () => res }); });
    last().querySelector('[data-toast-act="undo"]').click(); await sleep(10);
    if (between) run(between);
    release(); await sleep(40);
    return { opened: run(`JSON.stringify(__opened)`), closed: run(`__closed`), drawn: run(`__drawn.length`) };
  };
  let su = await suCase(7, 7, { ok: true, entry: 20, words: "Back.", gone: false });
  ok("Setup: the record's dialog the change left on show is opened again once the undo is kept (forced, what is typed kept), after the page is read",
     su.opened === JSON.stringify([["statutory_accounts", 7, true, "function"]]) && su.closed === 0 && su.drawn === 1, JSON.stringify(su));
  su = await suCase(7, 7, { ok: true, entry: 21, words: "It is taken off again.", gone: true });
  ok("...closed instead when the undo took the record off again (nothing typed in it), never opened on a record that is gone",
     su.opened === "[]" && su.closed === 1, JSON.stringify(su));
  su = await suCase(8, 7, { ok: true, entry: 22, words: "Back.", gone: false });
  ok("...another record's dialog on show when Undo is clicked is left alone", su.opened === "[]" && su.closed === 0, JSON.stringify(su));
  su = await suCase(7, 7, { ok: true, entry: 23, words: "Back.", gone: false }, "DLG.closed++; state.setup.drawer = null");
  ok("...and so is one closed while the undo was on its way", su.opened === "[]" && su.closed === 0, JSON.stringify(su));
  drawer.hidden = true; run(`state.setup.drawer = null`);
  reset();

  // ---- the audit trail marks both entries ----
  const head = run(`entryHead({ headline: "Added Sample parcel", source: "user", source_label: "In the app", actor: "Sample user", at: "2026-12-01T10:00:00", undone_in: 14 })`);
  const headU = run(`entryHead({ headline: "Undid a change", source: "user", source_label: "In the app", actor: "Sample user", at: "2026-12-01T10:01:00", undid: [13] })`);
  ok("the audit trail marks an entry undone 'Undone in entry M', and the undo 'Undid entry N'",
     head.includes("Undone in entry 14") && !head.includes("Undid entry") && headU.includes("Undid entry 13") && !headU.includes("Undone in entry"), head + " | " + headU);

  console.log(JSON.stringify(results));
  process.exit(0);
})().catch(e => { console.log(JSON.stringify([["the probe ran to the end", false, String(e && e.stack || e)]])); process.exit(0); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
out = subprocess.run(["node", str(probe), bundle], capture_output=True, text=True, encoding="utf-8", timeout=120)
try:
    results = json.loads(out.stdout.strip().splitlines()[-1])
except Exception:
    results = [["the probe printed its results", False, (out.stdout + out.stderr)[:800]]]
for name, ok_, detail in results:
    check(name, ok_, detail)

# ---------- every message the design lists passes the server's offer ----------
JS = ROOT / "static" / "js"
src = {p.relative_to(JS).as_posix(): p.read_text(encoding="utf-8") for p in JS.rglob("*.js")}
OFFERED = {  # file: the messages that pass undoOffer
    "pages/payment.js": ['"Details saved", false, undoOffer(r)', '"Payment added") + onLine, false, undoOffer(r)'],
    "pages/bank.js": ["`Pair no longer confirmed: ${title}.`, false, undoOffer(r, () => bankAgain(false))", '"Line explained", false, undoOffer(r)',
                      "toast(r.words, false, undoOffer(r, () => bankAgain()))",  # Remove statement (review R31)
                      "toast(r.words, false, undoOffer(r, () => bankAgain()))"],  # Remove book opening (review R35), the same words
    "core/events.js": ["`Added to ${monthName(month)}`, false, undoOffer(r)",
                       'check the PDF." : ""}`, false, undoOffer(r)'],  # a bank statement imported (review R31; R51 adds the closing balance sentence)
    "pages/setup.js": ["`${spec.label} added`, false, undoOffer(r, suUndoAgain(D.kind, r.id))", 'toast("Saved", false, undoOffer(r, suUndoAgain(D.kind, D.id)))',
                       "`${spec.label} deleted`, false, undoOffer(r, suUndoAgain(D.kind, D.id))", '"In use again", false, undoOffer(r, suUndoAgain(D.kind, D.id))',
                       'toast("Saved", false, undoOffer(r));',
                       # batch 7 C1: a printed company name removed, a logo or signature uploaded or taken off, Tidy up
                       "until Take it for is clicked again.`, false,\n    undoOffer(r, () => async () => { if (String(state.setup.drawer?.id) === String(id)) await drawSqlNames(id); }));",
                       "`${name} uploaded`, false,\n    undoOffer(r, () => async () => { if (String(state.setup.id) === String(id)) await drawPrintSettings(id); }));",
                       'checklist items from ${e?.code || "the company"}`, false, undoOffer(r, () => o => render(o)));'],
    "pages/setup-words.js": ["const u = undoOffer(r);", "toast(`The new order is saved. ${words}`, false, u)"],
    "pages/statutory.js": ['statutory account")} added`, false, undoOffer(r)'],
    "pages/trail.js": ['` as #${r.id}`}`, false, undoOffer(r, () => again)'],
    "pages/setup-paste.js": ['toast("Saved", false, undoOffer(r, () => {',
                             "toast(pasteCounts(r.counts), false, undoOffer(r, "],  # a pasted list (batch 7 C1)
    "pages/setup-checklist.js": ['toast("Item deleted", false, undoOffer(r, ',
                                 'effectText(r.affected, "checklist item")}`, false, undoOffer(r, '],  # added, saved, stopped, in use again (batch 7 C1)
    "pages/setup-reminders.js": ['toast("Reminder deleted", false, undoOffer(r, ',
                                 'effectText(r.affected, "reminder")}`, false, undoOffer(r, '],  # added, saved, stopped, in use again (batch 7 C1)
    "pages/setup-required.js": ['said.replace(/^Saved\\. /, "")}`, false, undoOffer(r));', "toast(`Saved from ${monthName(month)}`, false, undoOffer(r));"],  # batch 7 C1
    "pages/payroll.js": ['toast(out.message || "Saved", false, undoOffer(out, () => savedPagePart(pageHere(), () => viewPayroll(main))))'],  # an allowance tick (review R14)
    # batch 7 C2: a recurring payment added, saved, stopped, in use again, deleted, and its salary advance added, saved, removed
    "pages/recurring.js": ['`${body.name} added` : "Saved", false, undoOffer(r, payeeUndoAgain(', '"In use again", false, undoOffer(r, payeeUndoAgain(pid))',
                           'toast("Recurring payment deleted", false, undoOffer(r))', 'toast("Advance added", false, undoOffer(r, payeeUndoAgain(pid)))',
                           'toast("Advance saved", false, undoOffer(r, payeeUndoAgain(pid)))', 'toast("Advance removed", false, undoOffer(r, payeeUndoAgain(pid)))'],
    # batch 7 C2: a budget line saved, added, linked, cleared or deleted, each message through lineSaved (one undoOffer)
    "pages/budget.js": ["const lineUndo = r => undoOffer(r, () => savedPart(shown, async () => { await refresh(); }));",
                        'toast(words || "Line saved", false, u)', "r => lineSaved(null, r)", 'r => lineSaved("Line added. Describe it and set its amount.", r)',
                        'lineSaved(ids.length === 1 ? "Line deleted" : `${ids.length} lines deleted`, r)'],
}
for f, wants in OFFERED.items():
    missing = [w for w in wants if w not in src.get(f, "")]
    check(f"{f}: its messages pass the server's offer", not missing, missing)
uses = {f: s.count("undoOffer(") for f, s in src.items() if "undoOffer(" in s}
NOT_CALLS = {"pages/setup-words.js": 1, "pages/budget.js": 4}  # the strings listed that name no undoOffer( call of their own
want_uses = {**{f: len(w) - NOT_CALLS.get(f, 0) for f, w in OFFERED.items()}, "core/saved.js": 2}  # its own, and the one its note names
check("no other message passes it (a removal, filing, or an import other than a bank statement's never does)", uses == want_uses, (uses, want_uses))
own = {f: len(re.findall(r"\{\s*undo\s*:", s)) for f, s in src.items() if re.search(r"\{\s*undo\s*:", s)}
check("the page works out no Undo of its own: only the SQL page's Linked, Created and Ignored keep theirs", own == {"pages/sql.js": 3, "core/saved.js": 1}, own)
check("...the payment dialog no longer picks the fields to send back, nor removes the payment itself",
      "const plain = [" not in src["pages/payment.js"] and "The payment is taken off again" not in src["pages/payment.js"])
check("...the bank review no longer sends the pair or the line back itself", "send(!on" not in src["pages/bank.js"] and 'json: { payment_id: null } }); toast("Undone.' not in src["pages/bank.js"])

# ---------- the README lists this test ----------
readme = (ROOT / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "undo_page_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
