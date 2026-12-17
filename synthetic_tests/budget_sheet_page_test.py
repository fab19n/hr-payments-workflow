"""The page halves of the budget's approval sheet (approved 1 December 2026), on made-up records only: the page script
runs in Node on a small stand-in page (an element per id, no browser), and every request is answered by the real server,
so what is saved is checked in the records. It checks:
  - Budget lines: under each description a Section choice (follow the payment type, naming it, or top or bottom) and
    Gross and Allowance / Insurances boxes, with no new column; each saved on its own as typed, refused on the page when
    not an amount, and changing no figure; a payment with no line shows its section and figures and has no boxes;
  - the Fund requisition card: the buffer and the person's own figure, each saved on its own and sent once (one left
    as it is not at all, so an old page writes nothing over a newer figure; one typed back still sent after a save the
    page couldn't be read after), the suggestion and the figure used as the server says them, never worked out on the page; why there is none; the plain
    note about a "Buffer" line; Saved only once the server took it, and not known said when it isn't; typing in one box
    while the other saves isn't lost; the shortfall and the fund request print stay as they were;
  - what is selected in a box stays selected when a save draws the page again, so typing replaces a figure and never
    joins it; Budget vs paid names its date and not the Overview card;
  - the Recurring form: Gross and Allowance / Insurances for money out only, saying they only show on the budget, kept
    and carried onto the budget; and Setup's payment type dialog offers the part of the budget in plain words.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_sheet_page_test
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-sheet-page-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "PQA", "name": "Pellmoor Quince Sdn Bhd", "accounts": [{"label": "Daily account", "bank": "Sample Bank", "number": "000-811"}]},
    {"code": "PQB", "name": "Pellmoor Rowan Sdn Bhd", "accounts": [{"label": "Rowan account", "bank": "Sample Bank", "number": "000-812"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def j(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:600])
    return r.get_json()


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {e["code"]: e["accounts"][0]["id"] for e in meta["entities"]}
PQA, PQB = IDS["PQA"], IDS["PQB"]
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"
AT = day(10)


def pay(eid, desc, cat, amount, due, paid=None):
    code = next(k for k, v in IDS.items() if v == eid)
    return j("post", "/api/payments", json={"entity_id": eid, "month": M, "description": desc, "category": cat, "amount": amount,
                                            "account_id": ACCT[code], "due_date": day(due), "paid_date": day(paid) if paid else None})["id"]


def payee(eid, name, cat, **more):
    code = next(k for k, v in IDS.items() if v == eid)
    return j("post", "/api/payees", json={"entity_id": eid, "name": name, "desc_template": name, "category": cat, "amount": 100,
                                          "due_day": 15, "month_offset": 0, "account_id": ACCT[code], **more})["id"]


for e in (PQA, PQB):
    j("post", "/api/months/open", json={"entity_id": e, "month": M})
p_pay = payee(PQA, "Pay Linnet - sample", "salary", gross=6200, allowance=180.25)
p_new = payee(PQA, "Water supply - sample", "utility", gross=75)
p_rent_in = j("post", "/api/payees", json={"entity_id": PQA, "name": "Sublet - sample", "direction": "in", "category": "receipt",
                                           "amount": 50, "due_day": 3, "account_id": ACCT["PQA"]})["id"]
salary = pay(PQA, "Pay Linnet - sample salary", "salary", 5000, 25)
rent = pay(PQA, "Hall rent - sample", "rental", 1500, 20, paid=6)
j("post", "/api/budget/setup", json={"entity_id": PQA, "month": M})
loose = pay(PQA, "Loose bill - sample", "utility", 90, 18)
with db.connect() as con:  # the salary line and the loose bill are of recurring payments
    con.arm("user", "test: the payments are of recurring payments")
    con.execute("UPDATE budget_lines SET payee_id = ?, gross = 6200, allowance = 180.25 WHERE payment_id = ?", (p_pay, salary))
    con.execute("UPDATE payments SET payee_id = ? WHERE id = ?", (p_new, loose))
    con.commit()
    con.disarm()
typed = j("post", "/api/budget/lines", json={"entity_id": PQA, "month": M, "description": "Typed line - sample", "amount": 40, "currency": "MYR"})["result"]
blank = j("post", "/api/budget/lines", json={"entity_id": PQA, "month": M, "description": "Water line - sample", "amount": None, "currency": "MYR"})["result"]
with db.connect() as con:
    con.arm("user", "test: a blank line of the water supply")
    con.execute("UPDATE budget_lines SET payee_id = ? WHERE id = ?", (p_new, blank))
    con.commit()
    con.disarm()
LINE = {r["description"]: r["id"] for r in q("SELECT id, description FROM budget_lines WHERE entity_id = ?", (PQA,))}
L_SAL, L_RENT = LINE["Pay Linnet - sample salary"], LINE["Hall rent - sample"]
TYPES = {r["key"]: r["id"] for r in q("SELECT id, key FROM payment_types")}

PROBE = r"""
const fs = require("fs"), vm = require("vm"), readline = require("readline");
const [appPath, fxPath] = process.argv.slice(2);
const FX = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const sleep = ms => new Promise(r => setTimeout(r, ms));

/* ---- the pipe to the real server ---- */
const waiting = new Map(); let askN = 0;
readline.createInterface({ input: process.stdin }).on("line", l => { const m = JSON.parse(l); const f = waiting.get(m.id); waiting.delete(m.id); f(m); });
const server = (method, path, body) => new Promise(res => { const id = ++askN; waiting.set(id, res); process.stdout.write("@@REQ " + JSON.stringify({ id, method, path, body }) + "\n"); });
// NET.lost: a change whose answer is lost on the way back (it was done). NET.gate: answers held until let go.
// NET.alter(path, body): changes an answer before the page sees it. NET.unread: while on, the budget can't be read.
const NET = { sent: [], lost: null, gate: null, alter: null, unread: false, busy: 0 };
async function fetch(path, init = {}) {
  const method = init.method || "GET", body = init.body ? JSON.parse(init.body) : null;
  if (method !== "GET") NET.sent.push([method, path, body]);
  NET.busy++;
  try {
    if (NET.unread && method === "GET" && path.startsWith("/api/budget?")) return { ok: false, status: 500, json: async () => ({ error: "test: the budget can't be read" }) };
    const gate = method !== "GET" ? NET.gate : null;
    const r = await server(method, path, body);
    if (gate) await gate;
    if (method !== "GET" && NET.lost && NET.lost.test(path)) { NET.lost = null; throw new TypeError("Failed to fetch"); }
    const answer = NET.alter ? NET.alter(path, r.body) : r.body;
    return { ok: r.status < 400, status: r.status, json: async () => answer };
  } finally { NET.busy--; }
}
const els = {}, docListeners = {}, marks = [], focused = [];
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, listeners: {},
  classList: { add() {}, remove() {}, contains() { return false; } }, addEventListener(t, f) { (this.listeners[t] ||= []).push(f); },
  querySelectorAll() { return []; }, querySelector() { return null; }, setAttribute() {}, removeAttribute() {}, focus() { focused.push(id); }, remove() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], getElementById: () => null,
  activeElement: null, addEventListener(t, f) { (docListeners[t] ||= []).push(f); } };
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} }, noteMark: (id, m) => { if (m) marks.push([id, m]); } });
const run = code => vm.runInContext(code, ctx);
const idle = async () => { for (let calm = 0; calm < 4;) { await sleep(15); calm = NET.busy ? 0 : calm + 1; } };
const fire = async (id, type, target, more = {}) => { const all = (el(id).listeners[type] || []).map(f => f({ target, preventDefault() {}, ...more })); await Promise.all(all); await idle(); };
const html = () => el("bud").innerHTML;
const toast = () => el("toast").textContent || "";
const clear = () => { NET.sent.length = 0; marks.length = 0; focused.length = 0; el("toast").textContent = ""; };
const box = (id, value, event = "change") => { el(id).value = value; return fire("bud", event, el(id).closest ? el(id) : Object.assign(el(id), { closest() { return null; } })); };
const lineBox = (line, f, id, value) => fire("bud", "change", { id, value, dataset: { f }, closest: s => s === "tr[data-line]" ? { dataset: { line: String(line) } } : null });
const state_ = () => ({ sent: NET.sent.slice(), html: html(), marks: marks.slice(), toast: toast() });
const unesc = s => s.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
// What a form's markup holds, put into the stand-in's elements, as a browser would hold it.
function fillFrom(markup) {
  for (const [, attrs] of markup.matchAll(/<input ([^>]*)>/g)) { const id = /\bid="([^"]+)"/.exec(attrs); if (id) el(id[1]).value = unesc((/\bvalue="([^"]*)"/.exec(attrs) || [, ""])[1]); }
  for (const [, attrs, inner] of markup.matchAll(/<select ([^>]*)>([\s\S]*?)<\/select>/g)) {
    const id = /\bid="([^"]+)"/.exec(attrs); if (!id) continue;
    const opt = /<option value="([^"]*)"[^>]*\bselected\b/.exec(inner) || /<option value="([^"]*)"/.exec(inner);
    el(id[1]).value = opt ? unesc(opt[1]) : "";
  }
  for (const [, id, hidden] of markup.matchAll(/ id="(py-[\w-]+)"( hidden)?/g)) el(id).hidden = !!hidden;
}
const out = {};
const tryit = async (name, fn) => { try { out[name] = await fn(); } catch (e) { out[name] = { error: String(e && e.stack || e).slice(0, 600) }; } };
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  run("markField = (id, m) => noteMark(id, m)");  // the stand-in has no tree for a field's message: what is marked is noted
  await idle();
  const show = async (entity, view = "budget") => {
    run(`state.view = "${view}"; state.entity = ${entity}; state.month = "${FX.month}"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} }; state.asAt = null`);
    el("bud").listeners = {}; el("bud").innerHTML = ""; document.activeElement = null; await run("render()"); await idle(); return view === "budget" ? html() : el("main").innerHTML;
  };
  await tryit("first", async () => ({ html: await show(FX.PQA) }));
  // a line's section
  await tryit("section", async () => { clear(); await lineBox(FX.L_RENT, "section", `bl-s-${FX.L_RENT}`, "top"); const top = state_();
    clear(); await lineBox(FX.L_RENT, "section", `bl-s-${FX.L_RENT}`, ""); return { top, back: state_() }; });
  // gross and allowance
  await tryit("gross", async () => { clear(); await lineBox(FX.L_TYPED, "gross", `bl-g-${FX.L_TYPED}`, "5,500"); const set = state_();
    clear(); await lineBox(FX.L_TYPED, "allowance", `bl-w-${FX.L_TYPED}`, "75.5"); const allow = state_();
    clear(); await lineBox(FX.L_TYPED, "gross", `bl-g-${FX.L_TYPED}`, ""); const empty = state_();
    clear(); await lineBox(FX.L_TYPED, "gross", `bl-g-${FX.L_TYPED}`, "abc"); const words = state_();
    clear(); await lineBox(FX.L_TYPED, "allowance", `bl-w-${FX.L_TYPED}`, "-1"); return { set, allow, empty, words, minus: state_() }; });
  // the card before a balance, with a typed figure
  await tryit("nobal", async () => { await show(FX.PQA); clear(); await box("bud-reqfig", "800"); const typed = state_();
    clear(); await box("bud-reqfig", ""); return { typed, cleared: state_() }; });
  await fire("bud", "change", Object.assign(el("bud-date"), { value: FX.at, closest() { return null; } }));
  el("bud-date").value = FX.at; await box("bud-bal", "1,000");
  await tryit("balance", async () => ({ html: await show(FX.PQA) }));
  // the buffer: typed, saved once, the suggestion read back
  await tryit("buffer", async () => { clear(); await box("bud-pct", "5"); const saved = state_();
    clear(); await box("bud-pct", "5"); const same = state_();
    clear(); el("bud-pct").value = "7";
    await fire("bud", "keydown", Object.assign(el("bud-pct"), { closest() { return null; } }), { key: "Enter" }); const enter = state_();
    clear(); el("bud-pct").value = "7.5";
    await Promise.all([fire("bud", "keydown", Object.assign(el("bud-pct"), { closest() { return null; } }), { key: "Enter" }), fire("bud", "change", el("bud-pct"))]);
    const once = state_();
    clear(); await box("bud-pct", "101"); const over = state_();
    clear(); await box("bud-pct", "five"); const words = state_();
    clear(); await box("bud-pct", "5.125"); const fine = state_();
    return { saved, same, enter, once, over, words, fine }; });
  await tryit("figure", async () => { await show(FX.PQA); clear(); await box("bud-reqfig", "12,345.67"); const saved = state_();
    clear(); await box("bud-reqfig", "-5"); const minus = state_();
    clear(); await box("bud-reqfig", "1.234"); const fine = state_();
    clear(); await box("bud-reqfig", ""); return { saved, minus, fine, cleared: state_() }; });
  // the page shows the server's suggestion and the figure used, whatever they are
  await tryit("servers", async () => { NET.alter = (p, b) => p.startsWith("/api/budget?") ? { ...b, requisition: { ...b.requisition, suggested: 31415.92, used: 27182.81, typed: null } } : b;
    const page = await show(FX.PQA); NET.alter = null; return { html: page }; });
  // no clear answer, then a refusal
  await tryit("unsure", async () => { await show(FX.PQA); clear(); NET.lost = /\/api\/budget\/header$/; await box("bud-reqfig", "900"); return state_(); });
  await tryit("refused", async () => { await show(FX.PQA); clear(); await box("bud-reqfig", "2,000,000,000,000"); return state_(); });  // over the server's limit
  // typing in the other box while one saves: its text and the focus are kept, and leaving it saves it
  await tryit("carry", async () => { await show(FX.PQA); clear();
    let go; NET.gate = new Promise(r => go = r);
    el("bud-pct").value = "6"; const saving = fire("bud", "change", Object.assign(el("bud-pct"), { closest() { return null; } }));
    await sleep(60);
    document.activeElement = { id: "bud-reqfig", value: "4,500", defaultValue: "900.00", dataset: {} };
    el("bud-reqfig").value = ""; focused.length = 0; NET.gate = null; go(); await saving; await idle();
    const drawn = { value: el("bud-reqfig").value, focus: focused.includes("bud-reqfig"), carried: run("BUD.carried"), sent: NET.sent.slice() };
    document.activeElement = null; clear(); await fire("bud", "focusout", Object.assign(el("bud-reqfig"), { value: "4,500", closest() { return null; } }));
    const left = state_(); clear(); await fire("bud", "focusout", el("bud-reqfig")); return { drawn, left, again: state_() }; });
  // the window left in the middle of a carried figure (another window or tab): the browser sends focusout with the box still
  // the one in focus. Nothing is saved until the box itself is left
  await tryit("windowleft", async () => { await show(FX.PQA); clear();
    let go; NET.gate = new Promise(r => go = r);
    el("bud-pct").value = "6.5"; const saving = fire("bud", "change", Object.assign(el("bud-pct"), { closest() { return null; } }));
    await sleep(60);
    document.activeElement = { id: "bud-reqfig", value: "1", defaultValue: "4,500.00", dataset: {} };
    NET.gate = null; go(); await saving; await idle();
    const box_ = Object.assign(el("bud-reqfig"), { closest() { return null; } });
    box_.value = "12"; document.activeElement = box_; clear(); await fire("bud", "input", box_); await fire("bud", "focusout", box_);
    const away = state_(), carried = run("BUD.carried");
    box_.value = "12,500"; await fire("bud", "input", box_); document.activeElement = null; clear(); await fire("bud", "focusout", box_);
    return { away, carried, left: state_() }; });
  await tryit("untouched", async () => { await show(FX.PQA); clear();
    document.activeElement = { id: "bud-reqfig", value: "4,500.00", defaultValue: "4,500.00", dataset: {} };
    el("bud-reqfig").value = "as the server has it"; await box("bud-pct", "8");
    const kept = { value: el("bud-reqfig").value, carried: run("BUD.carried") };
    document.activeElement = { id: "bud-pct", value: "9", defaultValue: "8", dataset: {} };
    el("bud-pct").value = "9"; clear(); await fire("bud", "change", el("bud-pct"));
    const own = { carried: run("BUD.carried"), sent: NET.sent.slice() }; document.activeElement = null; return { kept, own }; });
  // a balance kept for another date than the page's
  await tryit("other", async () => { run(`state.asAt = null`); await show(FX.PQA); run(`state.asAt = "${FX.later}"; state.view = "budget"`);
    el("bud").listeners = {}; await run("render()"); await idle(); return { html: html() }; });
  await tryit("prints", async () => { await show(FX.PQA); const btn = (ds, id = "") => ({ id, dataset: ds, closest() { return this; } });
    await fire("bud", "click", btn({ budPrint: "budget" }, "bud-print")); const budget = html();
    await fire("bud", "click", btn({}, "bud-print-back")); await fire("bud", "click", btn({ budPrint: "fund" }, "bud-fund")); return { budget, fund: html() }; });
  await tryit("notset", async () => ({ html: await show(FX.PQB) }));
  // a figure left as it is, and one typed back. elsewhere: another tab saves, not through this page.
  const elsewhere = body => server("POST", "/api/budget/header", { entity_id: FX.PQA, month: FX.month, ...body });
  const stored = async () => (await server("GET", `/api/budget?entity=${FX.PQA}&month=${FX.month}`, null)).body.requisition;
  const on = id => Object.assign(el(id), { closest() { return null; } });
  const enter = id => fire("bud", "keydown", on(id), { key: "Enter" });
  const leave = id => fire("bud", "focusout", on(id));
  const drawn = id => (new RegExp(`<input id="${id}"[^>]*\\bvalue="([^"]*)"`).exec(html()) || [, "no box"])[1];
  const press = async (id, value) => { clear(); el(id).value = value; await enter(id); const pressed = state_(); clear(); await fire("bud", "change", on(id)); return { pressed, changed: state_() }; };
  await tryit("asis", async () => { await elsewhere({ buffer_pct: 9, requisition: 700 }); await show(FX.PQA);
    const shownAs = drawn("bud-reqfig"), own = await press("bud-reqfig", shownAs);
    await elsewhere({ requisition: null }); await show(FX.PQA);
    const empty = await press("bud-reqfig", drawn("bud-reqfig"));
    await elsewhere({ requisition: 700 }); await show(FX.PQA);
    const was = drawn("bud-reqfig"); await elsewhere({ requisition: 900 });
    const old = await press("bud-reqfig", was);
    return { shownAs, own, empty, was, old, kept: (await stored()).typed }; });
  // typed back to what the server has while the other box saves: nothing to carry, so leaving it sends nothing
  await tryit("typedback", async () => { await show(FX.PQA); clear();
    document.activeElement = { id: "bud-reqfig", value: "900", defaultValue: "900.00", dataset: {} };
    el("bud-reqfig").value = "as the server has it"; await box("bud-pct", "11");
    const carried = run("BUD.carried"), value = el("bud-reqfig").value; document.activeElement = null;
    clear(); el("bud-reqfig").value = "900.00"; await leave("bud-reqfig"); return { carried, value, left: state_() }; });
  // a carried figure sent with Enter, then the box left: once, also when its answer is lost and the page can't be read
  const carry = async (buffer, figure) => { await show(FX.PQA); clear();
    let go; NET.gate = new Promise(r => go = r);
    el("bud-pct").value = buffer; const saving = fire("bud", "change", on("bud-pct"));
    await sleep(60);
    document.activeElement = { id: "bud-reqfig", value: figure, defaultValue: "as read", dataset: {} };
    NET.gate = null; go(); await saving; await idle();
    document.activeElement = null; const carried = run("BUD.carried"); clear(); el("bud-reqfig").value = figure; return carried; };
  await tryit("carryenter", async () => { const carried = await carry("10", "4,600"); await enter("bud-reqfig"); await leave("bud-reqfig");
    return { carried, after: run("BUD.carried"), ...state_() }; });
  await tryit("carrylost", async () => { const carried = await carry("12", "4,700"); NET.lost = /\/api\/budget\/header$/; NET.unread = true;
    await enter("bud-reqfig"); await leave("bud-reqfig"); NET.unread = false; return { carried, ...state_() }; });
  // the save is kept but the page can't be read again, then the figure from before is typed back
  const unread = async (id, from, to, back, lost = false) => { await elsewhere(from); await show(FX.PQA); NET.unread = true; clear();
    if (lost) NET.lost = /\/api\/budget\/header$/;
    await box(id, to); const first = state_(); NET.unread = false; clear(); await box(id, back);
    return { first, back: state_(), kept: await stored() }; };
  await tryit("unreadpct", () => unread("bud-pct", { buffer_pct: 9, requisition: null }, "12", "9"));
  await tryit("unreadfig", () => unread("bud-reqfig", { requisition: null }, "5,000", ""));
  await tryit("unreadlost", () => unread("bud-pct", { buffer_pct: 9 }, "12", "9", true));
  await tryit("unreadrefused", () => unread("bud-reqfig", { requisition: 700 }, "2,000,000,000,000", "700.00"));
  // ...and when another control then draws the page again from the old reading: the boxes show what was taken
  await tryit("redrawn", async () => { await elsewhere({ buffer_pct: 9, requisition: null }); await show(FX.PQA); NET.unread = true;
    await box("bud-pct", "12"); await box("bud-reqfig", "5,000");
    await fire("bud", "click", { id: "bud-paid-btn", dataset: { budPaid: "1" }, closest() { return this; } });
    const values = [drawn("bud-pct"), drawn("bud-reqfig")];
    const pct = await press("bud-pct", values[0]), own = await press("bud-reqfig", values[1]);
    NET.unread = false; return { values, pct, own }; });
  // the Recurring form
  const form = async id => { el("payeeForm").onsubmit = null; await run(`editPayee(${id === "new" ? '"new"' : id})`); await idle(); const m = el("drawer").innerHTML; fillFrom(m); return m; };
  const submit = async () => { await el("payeeForm").onsubmit({ preventDefault() {}, target: { querySelector: () => ({ disabled: false, isConnected: true, setAttribute() {}, removeAttribute() {} }) } }); await idle(); };
  await tryit("form", async () => { await show(FX.PQA, "payees"); const mine = await form(FX.p_pay);
    el("py-gross").value = "6,400"; el("py-allow").value = ""; clear(); await submit(); const saved = state_();
    await form(FX.p_new); el("py-gross").value = "-1"; el("py-allow").value = "2.345"; clear(); await submit(); const bad = state_();
    const into = await form(FX.p_in); const hiddenIn = ["py-gross-f", "py-allow-f", "py-figs-hint"].map(i => el(i).hidden);
    el("py-gross").value = "9"; clear(); await submit(); const sentIn = state_();
    const fresh = await form("new"); const hiddenNew = ["py-gross-f", "py-allow-f", "py-figs-hint"].map(i => el(i).hidden);
    el("py-dir").value = "in"; el("py-dir").onchange(); const toIn = ["py-gross-f", "py-allow-f", "py-figs-hint"].map(i => el(i).hidden);
    el("py-dir").value = "out"; el("py-dir").onchange(); const toOut = ["py-gross-f", "py-allow-f", "py-figs-hint"].map(i => el(i).hidden);
    await form(FX.p_new); el("py-gross").value = "1,250.50"; el("py-allow").value = "30"; clear(); await submit(); const carried = state_();
    return { mine, saved, bad, into, hiddenIn, sentIn, fresh, hiddenNew, toIn, toOut, carried }; });
  // Setup's payment type dialog
  await tryit("setup", async () => { await show(FX.PQA, "setup"); run(`state.setup.kind = "payment_types"`);
    if (!run("!!state.setup.types")) { await run(`(async () => { state.setup.types = await api("/api/setup/types"); })()`); await idle(); }
    await run(`openSetup("payment_types", ${FX.t_salary}, { force: true })`); await idle();
    const dialog = el("drawer").innerHTML;
    const value = v => run(`fieldValue(state.setup.types.kinds.payment_types.fields.find(f => f.key === "budget_section"), { value: ${JSON.stringify(v)} })`);
    return { dialog, picked: [value("top"), value("bottom"), value("")] }; });
  // What is selected in a box, when a save draws the page again under it. textBox is a text box as a browser holds one: a
  // new one focused by script has the caret at its start with nothing selected, a different value set by script puts the
  // caret at the end, and typing replaces what is selected. read: the value its markup gives it.
  const textBox = read => ({ tagName: "INPUT", _v: null, selectionStart: 0, selectionEnd: 0, selectionDirection: "none", dataset: {},
    get value() { if (this._v === null) this._v = this.defaultValue = read(); return this._v; },
    set value(v) { if (v !== this.value) { this._v = v; this.selectionStart = this.selectionEnd = v.length; } },
    focus() { void this.value; }, select() { this.setSelectionRange(0, this.value.length); },
    setSelectionRange(a, b, way) { const n = this.value.length; this.selectionStart = Math.min(a, n); this.selectionEnd = Math.min(b, n); this.selectionDirection = way || "none"; },
    type(t) { const at = this.selectionStart + t.length; this._v = this.value.slice(0, this.selectionStart) + t + this.value.slice(this.selectionEnd);
      this.selectionStart = this.selectionEnd = at; return this._v; },
    closest() { return null; } });
  const held_ = b => ({ value: b.value, from: b.selectionStart, to: b.selectionEnd });
  // The focus moved to a requisition box (held: set up how it was left) while the other box saves.
  const underReq = async (savingId, savingValue, id, was, leave_) => { await show(FX.PQA); clear();
    let go; NET.gate = new Promise(r => go = r);
    el(savingId).value = savingValue; const saving = fire("bud", "change", on(savingId));
    await sleep(60);
    const old = textBox(() => was); old.id = id; old.focus(); leave_(old); document.activeElement = old;
    els[id] = Object.assign(textBox(() => drawn(id)), { id });
    NET.gate = null; go(); await saving; await idle();
    return els[id]; };
  // ...and to a line's box while another box of the line saves.
  const underLine = async (savingF, savingValue, f, leave_) => { await show(FX.PQA); clear();
    const attr = () => unesc((new RegExp(`data-f="${f}"[^>]*\\bvalue="([^"]*)"`).exec((new RegExp(`<tr data-line="${FX.L_SAL}">[\\s\\S]*?</tr>`).exec(html()) || [""])[0]) || [, "no box"])[1]);
    const was = attr(), line = s => s === "tr[data-line]" ? { dataset: { line: String(FX.L_SAL) } } : null;
    let go; NET.gate = new Promise(r => go = r);
    const saving = lineBox(FX.L_SAL, savingF, "bl-saving", savingValue);
    await sleep(60);
    const old = Object.assign(textBox(() => was), { dataset: { f }, closest: line }); old.focus(); leave_(old); document.activeElement = old;
    const fresh = textBox(attr), real = document.querySelector;
    document.querySelector = s => s === `tr[data-line="${FX.L_SAL}"] [data-f="${f}"]` ? fresh : real(s);
    NET.gate = null; go(); await saving; await idle(); document.querySelector = real;
    return { was, fresh }; };
  const typeInto = async (b, id, text) => { const before = held_(b); document.activeElement = null; clear(); const value = b.type(text);
    await fire("bud", "change", b); delete els[id]; return { before, value, sent: NET.sent.slice() }; };
  await tryit("selline", async () => { const { was, fresh } = await underLine("gross", 7000, "allowance", b => b.select());
    const before = held_(fresh); document.activeElement = null; clear(); const value = fresh.type("200");
    await lineBox(FX.L_SAL, "allowance", "bl-w", value); return { was, before, value, sent: NET.sent.slice() }; });
  await tryit("selmid", async () => { const { fresh } = await underLine("gross", 7100, "allowance", b => { b.value = "18"; b.setSelectionRange(1, 1); });
    document.activeElement = null; return held_(fresh); });
  await tryit("selpct", async () => { await elsewhere({ buffer_pct: 5, requisition: 900 });
    const b = await underReq("bud-reqfig", "950", "bud-pct", "5", x => x.select()); return typeInto(b, "bud-pct", "7"); });
  await tryit("selfig", async () => { await elsewhere({ buffer_pct: 5, requisition: 900 });
    const b = await underReq("bud-pct", "6", "bud-reqfig", "900.00", x => x.select()); return typeInto(b, "bud-reqfig", "1200"); });
  await tryit("selcaret", async () => { await elsewhere({ buffer_pct: 5, requisition: 900 });
    const b = await underReq("bud-pct", "8", "bud-reqfig", "900.00", x => { x.value = "4,500"; x.setSelectionRange(1, 3); });
    const some = held_(b); delete els["bud-reqfig"]; document.activeElement = null; run("BUD.carried = null");
    await elsewhere({ buffer_pct: 5, requisition: 900 });
    const c = await underReq("bud-pct", "9", "bud-reqfig", "900", x => x.setSelectionRange(3, 3));
    const end = held_(c); delete els["bud-reqfig"]; document.activeElement = null; return { some, end }; });
  process.stdout.write("@@OUT " + JSON.stringify(out) + "\n");
  process.exit(0);
})().catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

before = j("get", f"/api/budget?entity={PQA}&month={M}")
fx = tmp / "fixtures.json"
fx.write_text(json.dumps({"PQA": PQA, "PQB": PQB, "month": M, "at": AT, "later": day(12), "L_RENT": L_RENT, "L_SAL": L_SAL, "L_TYPED": typed,
                          "p_pay": p_pay, "p_new": p_new, "p_in": p_rent_in, "t_salary": TYPES["salary"]}), encoding="utf-8")
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
node = shutil.which("node")
o = None
if not node:
    print("SKIPPED the page checks: Node.js isn't installed")
    raise SystemExit(0)
proc = subprocess.Popen([node, str(probe), app_bundle(tmp / "app.js"), str(fx)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, text=True, encoding="utf-8")
errors = []
reader = threading.Thread(target=lambda: errors.append(proc.stderr.read()), daemon=True)
reader.start()
watchdog = threading.Timer(240, proc.kill)
watchdog.start()
changes = []  # every change the server was sent, with the stored line, budget and recurring payments right after it
try:
    for line in proc.stdout:
        if line.startswith("@@REQ "):
            req = json.loads(line[6:])
            kw = {"headers": H}
            if req["body"] is not None:
                kw["json"] = req["body"]
            res = client.open(BASE + req["path"], method=req["method"], **kw)
            if req["method"] != "GET":
                changes.append({"method": req["method"], "path": req["path"], "body": req["body"], "status": res.status_code,
                                "lines": {r["id"]: r for r in q("SELECT * FROM budget_lines")},
                                "budget": q("SELECT * FROM budgets WHERE entity_id = ? AND month = ?", (PQA, M)),
                                "payees": {r["id"]: r for r in q("SELECT * FROM payees")},
                                "view": j("get", f"/api/budget?entity={PQA}&month={M}")})
            proc.stdin.write(json.dumps({"id": req["id"], "status": res.status_code, "body": res.get_json(silent=True) or {}}) + "\n")
            proc.stdin.flush()
        elif line.startswith("@@OUT "):
            o = json.loads(line[6:])
    proc.wait(timeout=30)
finally:
    watchdog.cancel()
    if proc.poll() is None:
        proc.kill()
reader.join(timeout=5)
check("the page script ran on the stand-in page, against the real server", o is not None, "".join(errors)[-1500:])
o = o or {}
for k, v in o.items():
    if isinstance(v, dict) and v.get("error"):
        print(f"     {k}: {v['error']}")


def get(*keys, default=""):
    v = o
    for k in keys:
        v = v.get(k) if isinstance(v, dict) else None
        if v is None:
            return default
    return v


def last_mark(*keys):
    """The last field a step marked, [id, message]; two empty words when it marked none."""
    return (get(*keys, "marks", default=[]) or [["", ""]])[-1]


def sent(*keys):
    return [(m, p, b) for m, p, b in get(*keys, "sent", default=[])]


def after(body_part, nth=0):
    """The records right after the nth change whose body is exactly body_part (the entity and month left aside)."""
    found = [c for c in changes if {k: v for k, v in (c["body"] or {}).items() if k not in ("entity_id", "month")} == body_part]
    return found[nth] if len(found) > nth else None


def row(page, line):
    m = re.search(rf'<tr data-line="{line}">[\s\S]*?</tr>', page or "")
    return m[0] if m else ""


def card(page):
    m = re.search(r'<section class="card noprint bud-req"[\s\S]*?</section>', page or "")
    return m[0] if m else ""


def tag(page, ident):
    m = re.search(rf'<input id="{ident}"[^>]*>', page or "")
    return m[0] if m else ""


def valued(page, ident):
    m = re.search(r'value="([^"]*)"', tag(page, ident))
    return m[1] if m else None


def words(markup):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", markup or "")).strip()


# ---------- Budget lines ----------
first = get("first", "html")
sal, hall, loose_row = row(first, L_SAL), row(first, L_RENT), row(first, typed)
cells = re.findall(r"<td[\s\S]*?</td>", sal)
heads = re.findall(r"<th[ >][\s\S]*?</th>", (re.search(r'<table class="bud-tbl">[\s\S]*?</thead>', first) or [""])[0])
check("each line has its Section, Gross and Allowance / Insurances under the description, and the table no new column",
      len(cells) == len(heads) == 8 and all(f'data-f="{f}"' in cells[2] for f in ("description", "section", "gross", "allowance"))
      and not any(w in "".join(heads) for w in ("Section", "Gross", "Allowance")) and ">Gross</span>" in cells[2]
      and ">Allowance / Insurances</span>" in cells[2] and 'class="bl-sheet noprint"' in cells[2], (len(cells), len(heads), cells[2:3]))
options = lambda r: re.findall(r'<option value="([^"]*)"( selected)?>([^<]*)</option>', (re.search(r'data-f="section"[\s\S]*?</select>', r) or [""])[0])
first_option = lambda r: (options(r) or [("", "", "")])[0][2]
check("Section offers following the payment type, naming the part its type gives, or either part",
      [(v, t) for v, _, t in options(sal)] == [("", "Follow the payment type (Salary and claim payments)"), ("top", "Salary and claim payments"),
                                               ("bottom", "Statutory and utility payments")]
      and first_option(hall) == "Follow the payment type (Statutory and utility payments)", (options(sal), options(hall)))
check("...a typed line with no type follows the bottom part",
      first_option(loose_row) == "Follow the payment type (Statutory and utility payments)" and not any(s for _, s, _ in options(loose_row)), options(loose_row))
check("each line's boxes show its gross and allowance, blank when none",
      re.search(r'data-f="gross"[^>]*value="6,200.00"', sal) and re.search(r'data-f="allowance"[^>]*value="180.25"', sal)
      and re.search(r'data-f="gross"[^>]*value=""', hall) and re.search(r'data-f="allowance"[^>]*value=""', hall), sal[-900:])
unlined = (re.search(r'<tr class="bud-noline"[\s\S]*?</tr>', first) or [""])[0]
check("a payment with no line shows its section and its recurring payment's gross, and is changed by adding it first",
      "Section: Statutory and utility payments · Gross 75.00. Add it to the budget to change these." in words(unlined)
      and "data-f=" not in unlined and "Add to budget" in unlined, words(unlined))
check("the lines say what the new boxes are for", "gross and allowance are only shown there and change no total" in first)
t = get("section", "top", default={})
c = after({"section": "top"})
check("choosing a part saves just that on the line, and the page shows it chosen",
      sent("section", "top") == [("PATCH", f"/api/budget/lines/{L_RENT}", {"section": "top"})] and c and c["lines"][L_RENT]["section"] == "top"
      and ("top", " selected", "Salary and claim payments") in options(row(t.get("html"), L_RENT)), (sent("section", "top"), options(row(t.get("html"), L_RENT))))
check("...with a part chosen, the follow choice still names the part the payment type gives",
      first_option(row(t.get("html"), L_RENT)) == "Follow the payment type (Statutory and utility payments)", options(row(t.get("html"), L_RENT)))
c = after({"section": ""})
check("...and following the type again saves an empty choice", sent("section", "back") == [("PATCH", f"/api/budget/lines/{L_RENT}", {"section": ""})]
      and c and c["lines"][L_RENT]["section"] is None, sent("section", "back"))
cg, ca, ce = after({"gross": 5500}), after({"allowance": 75.5}), after({"gross": None})
check("a gross typed with a comma, then an allowance, are saved as typed, and emptying a box clears it",
      sent("gross", "set") == [("PATCH", f"/api/budget/lines/{typed}", {"gross": 5500})] and cg and cg["lines"][typed]["gross"] == 5500
      and sent("gross", "allow") == [("PATCH", f"/api/budget/lines/{typed}", {"allowance": 75.5})] and ca and ca["lines"][typed]["allowance"] == 75.5
      and re.search(r'data-f="gross"[^>]*value="5,500.00"', row(get("gross", "set", "html"), typed))
      and sent("gross", "empty") == [("PATCH", f"/api/budget/lines/{typed}", {"gross": None})] and ce and ce["lines"][typed]["gross"] is None,
      (sent("gross", "set"), sent("gross", "allow"), sent("gross", "empty")))
check("...words or a minus sign are marked on the box and nothing is sent",
      sent("gross", "words") == [] and sent("gross", "minus") == [] and last_mark("gross", "words")[0] == f"bl-g-{typed}"
      and last_mark("gross", "minus")[0] == f"bl-w-{typed}", (get("gross", "words"), get("gross", "minus", "marks")))
check("...and none of it changes what is still to pay, the line being still to pay",
      cg and ca and cg["view"]["totals"] == ca["view"]["totals"] == before["totals"] and before["totals"]["MYR"] > 40, before["totals"])

# ---------- the Fund requisition card ----------
page = get("balance", "html")
k = card(page)
view = after({"balance": 1000, "as_at": AT}) or after({"balance": 1000})
view = view["view"] if view else {}
check("the Fund requisition card sits under the figures, with Buffer %, Suggested and Your figure, hinted Empty uses the suggestion",
      k and page.index('class="bud-stats') < page.index("bud-req") < page.index("bud-bvp") and 'for="bud-pct">Buffer %' in k and "Suggested" in k
      and 'for="bud-reqfig">Your figure (RM)' in k and '<span class="note" id="bud-reqfig-hint">Empty uses the suggestion</span>' in k
      and 'aria-describedby="bud-reqfig-hint"' in tag(k, "bud-reqfig"), k[:900])
check("...it says plainly that it adds the buffer, so a Buffer line would count it twice",
      "This card adds the buffer, so a separate “Buffer” line would count it twice." in words(k), words(k))
want = view.get("requisition", {}).get("suggested")
check("...with no buffer, the suggestion is the shortfall, and is the figure used",
      want == view.get("funds_to_request") is not None and f'<b id="bud-suggested">RM {want:,.2f}</b>' in k
      and f"Fund requisition on the Excel and the fund request: RM {want:,.2f} (the suggestion)" in words(k) and valued(k, "bud-pct") == "" and valued(k, "bud-reqfig") == "",
      (want, words(k)))
check("...and Funds to request still shows the exact shortfall as before",
      want is not None and f'id="bud-short">RM {want:,.2f}</b><span class="n">Fund requisition needed.' in page, want)
nb = card(get("nobal", "typed", "html"))
check("with no balance there is no suggestion, said why, and a typed figure still shows as the one used",
      '<b id="bud-suggested">Not worked out</b>' in nb and "No suggestion until a bank balance is entered" in nb
      and "Fund requisition on the Excel and the fund request: RM 800.00 (your figure)" in words(nb) and valued(nb, "bud-reqfig") == "800.00", words(nb))
check("...emptied, the figure used is not worked out", "Fund requisition on the Excel and the fund request: not worked out" in words(card(get("nobal", "cleared", "html")))
      and sent("nobal", "cleared") == [("POST", "/api/budget/header", {"entity_id": PQA, "month": M, "requisition": None})],
      words(card(get("nobal", "cleared", "html"))))
saved = get("buffer", "saved", default={})
c = after({"buffer_pct": 5})
used = c["view"]["requisition"]["used"] if c else None
check("a buffer typed is saved on its own, and the suggestion read back from the server",
      sent("buffer", "saved") == [("POST", "/api/budget/header", {"entity_id": PQA, "month": M, "buffer_pct": 5})]
      and c and c["budget"][0]["buffer_pct"] == 5 and used and used > (want or 0)
      and f'<b id="bud-suggested">RM {used:,.2f}</b>' in card(saved.get("html")) and valued(card(saved.get("html")), "bud-pct") == "5",
      (sent("buffer", "saved"), used, words(card(saved.get("html")))))
check("...Saved is shown only once the server took it", 'id="bud-tick-pct"' in saved.get("html", ""))
check("...the same figure again sends nothing", sent("buffer", "same") == [], sent("buffer", "same"))
check("Enter alone saves the box",
      sent("buffer", "enter") == [("POST", "/api/budget/header", {"entity_id": PQA, "month": M, "buffer_pct": 7})], sent("buffer", "enter"))
check("Enter, then the box's change, save it once",
      sent("buffer", "once") == [("POST", "/api/budget/header", {"entity_id": PQA, "month": M, "buffer_pct": 7.5})], sent("buffer", "once"))
check("...a buffer over 100, words or three decimals are marked and nothing is sent",
      [sent("buffer", x) for x in ("over", "words", "fine")] == [[], [], []]
      and [last_mark("buffer", x) for x in ("over", "words", "fine")]
      == [["bud-pct", "Enter a percentage from 0 to 100, with at most 2 decimals, or leave it empty"]] * 3,
      [get("buffer", x) and (sent("buffer", x), get("buffer", x, "marks")) for x in ("over", "words", "fine")])
c = after({"requisition": 12345.67})
fk = card(get("figure", "saved", "html"))
check("your own figure is saved exactly as typed, and shown as the one used beside the suggestion",
      sent("figure", "saved") == [("POST", "/api/budget/header", {"entity_id": PQA, "month": M, "requisition": 12345.67})]
      and c and c["budget"][0]["requisition"] == 12345.67 and valued(fk, "bud-reqfig") == "12,345.67"
      and "Fund requisition on the Excel and the fund request: RM 12,345.67 (your figure)" in words(fk)
      and f'<b id="bud-suggested">RM {c["view"]["requisition"]["suggested"]:,.2f}</b>' in fk and 'id="bud-tick-reqfig"' in get("figure", "saved", "html"),
      (sent("figure", "saved"), words(fk)))
check("...the shortfall above stays the shortfall, not your figure",
      c and f'id="bud-short">RM {c["view"]["funds_to_request"]:,.2f}</b>' in get("figure", "saved", "html"))
check("...your figure with a minus sign or three decimals is marked and nothing is sent",
      sent("figure", "minus") == [] and sent("figure", "fine") == [] and last_mark("figure", "fine")[0] == "bud-reqfig",
      (sent("figure", "minus"), sent("figure", "fine")))
check("...emptied, it goes back to the suggestion",
      sent("figure", "cleared") == [("POST", "/api/budget/header", {"entity_id": PQA, "month": M, "requisition": None})]
      and "(the suggestion)" in words(card(get("figure", "cleared", "html"))), words(card(get("figure", "cleared", "html"))))
sk = card(get("servers", "html"))
check("the page shows the server's suggestion and figure used, working out neither itself",
      '<b id="bud-suggested">RM 31,415.92</b>' in sk and "Fund requisition on the Excel and the fund request: RM 27,182.81 (the suggestion)" in words(sk), words(sk))
u = get("unsure", default={})
check("a save with no clear answer says it isn't known whether it was saved, shows no Saved and reads the records again",
      "It isn't known whether it was saved" in u.get("toast", "") and "bud-tick-reqfig" not in u.get("html", "")
      and "Nothing was" not in u.get("toast", "") and valued(card(u.get("html")), "bud-reqfig") == "900.00" and len(u.get("sent", [])) == 1,
      (u.get("toast"), u.get("sent")))
r_ = get("refused", default={})
check("a refused save says why, shows no Saved and keeps the figure the server has",
      r_.get("toast", "").startswith("Fund requisition: enter an amount of 0 or more") and len(r_.get("sent", [])) == 1 and "bud-tick-reqfig" not in r_.get("html", "")
      and valued(card(r_.get("html")), "bud-reqfig") == "900.00", (r_.get("toast"), valued(card(r_.get("html")), "bud-reqfig")))
drawn = get("carry", "drawn", default={})
check("a figure being typed while the buffer saves keeps its text and the focus when the page is drawn again",
      drawn.get("value") == "4,500" and drawn.get("focus") is True and drawn.get("carried") == "bud-reqfig"
      and [b.get("buffer_pct") for _, _, b in drawn.get("sent", [])] == [6], drawn)
check("...and leaving the box saves it, once",
      sent("carry", "left") == [("POST", "/api/budget/header", {"entity_id": PQA, "month": M, "requisition": 4500})]
      and sent("carry", "again") == [], (sent("carry", "left"), sent("carry", "again")))
check("the window left while a carried figure is half typed, the box still in focus: nothing is saved",
      sent("windowleft", "away") == [] and get("windowleft", "carried") == "bud-reqfig" and isinstance(get("windowleft", "away", default=None), dict),
      (sent("windowleft", "away"), get("windowleft", "carried")))
check("...and leaving the box then saves the whole figure, once",
      sent("windowleft", "left") == [("POST", "/api/budget/header", {"entity_id": PQA, "month": M, "requisition": 12500})],
      sent("windowleft", "left"))
kept = get("untouched", "kept", default={})
check("a box only focused, not typed in, shows what the server has", kept.get("value") == "as the server has it" and kept.get("carried") is None, kept)
check("...and the box whose figure is being saved isn't given its old text back",
      get("untouched", "own", "carried", default="?") in (None, "?") and get("untouched", "own", default={}).get("carried", "?") is None
      and [b.get("buffer_pct") for _, _, b in sent("untouched", "own")] == [9], get("untouched", "own"))
ok = card(get("other", "html"))
check("a balance kept for another date: no suggestion, saying which date the balance is for",
      '<b id="bud-suggested">Not worked out</b>' in ok and re.search(r"The balance is for \d+ \w+, not \d+ \w+", words(ok)), words(ok))
prints = get("prints", default={})
check("the fund request asks for a fund requisition and the budget print doesn't",
      "Fund requisition: <b>" in prints.get("fund", "") and "Fund requisition: <b>" not in prints.get("budget", ""), prints.get("fund", "")[:600])
check("the budget and fund request prints carry no section, gross or allowance, nor the requisition card",
      prints.get("budget") and prints.get("fund") and not any(w in prints["budget"] + prints["fund"] for w in
                                                            ("Follow the payment type", "Gross", "Allowance", "bud-req", "Section")),
      [w for w in ("Follow", "Gross", "Allowance", "bud-req", "Section") if w in str(prints)])
ns = get("notset", "html")
check("a month with no stored budget has no card and no line boxes", "Not set up yet" in ns and "bud-req" not in ns and "bl-sheet" not in ns
      and "Fund requisition on the Excel" not in ns)

# ---------- a figure left as it is, and one typed back ----------
def quiet(*keys):
    """Enter, then the box's change, sent nothing and showed no Saved."""
    return (isinstance(get(*keys, "pressed", default=None), dict) and sent(*keys, "pressed") == [] and sent(*keys, "changed") == []
            and "ok-tick" not in get(*keys, "pressed", "html", default="ok-tick"))


a = get("asis", default={})
check("Enter on your figure left as it is, or its change, sends nothing and says no Saved",
      a.get("shownAs") == "700.00" and quiet("asis", "own"), (a.get("shownAs"), sent("asis", "own", "pressed"), sent("asis", "own", "changed")))
check("...nor on the box left empty with no figure kept", quiet("asis", "empty"), (sent("asis", "empty", "pressed"), sent("asis", "empty", "changed")))
check("...so a page read before another tab changed the figure writes nothing over it",
      a.get("was") == "700.00" and quiet("asis", "old") and a.get("kept") == 900, (a.get("was"), sent("asis", "old", "pressed"), a.get("kept")))
tb = get("typedback", default={})
check("typed back to the server's figure while the buffer saves: nothing is carried, and leaving the box sends nothing",
      tb.get("carried", "?") is None and tb.get("value") == "as the server has it" and sent("typedback", "left") == [], tb.get("carried"))
once = lambda n: [("POST", "/api/budget/header", {"entity_id": PQA, "month": M, "requisition": n})]
ce_ = get("carryenter", default={})
check("a carried figure sent with Enter, then the box left, is sent exactly once",
      ce_.get("carried") == "bud-reqfig" and sent("carryenter") == once(4600) and ce_.get("after", "?") is None, (ce_.get("carried"), sent("carryenter")))
check("...once too when its answer is lost and the page can't be read: not sent again unasked",
      get("carrylost", "carried") == "bud-reqfig" and sent("carrylost") == once(4700), (get("carrylost", "carried"), sent("carrylost")))


def back_is(name, body):
    return sent(name, "back") == [("POST", "/api/budget/header", {"entity_id": PQA, "month": M, **body})]


NOT_READ = "It was saved, but this page could not reload"
check("the buffer saved, the page not read again: the old buffer typed back is sent, and kept",
      NOT_READ in get("unreadpct", "first", "toast") and back_is("unreadpct", {"buffer_pct": 9})
      and get("unreadpct", "kept", "buffer_pct") == 9, (get("unreadpct", "first", "toast"), sent("unreadpct", "back"), get("unreadpct", "kept")))
check("...and your figure emptied again after such a save",
      NOT_READ in get("unreadfig", "first", "toast") and back_is("unreadfig", {"requisition": None})
      and (get("unreadfig", "kept", default={}) or {}).get("typed", "?") is None, (sent("unreadfig", "back"), get("unreadfig", "kept")))
check("...and the old figure typed back after a save with no clear answer and no reading",
      "It isn't known whether it was saved" in get("unreadlost", "first", "toast") and back_is("unreadlost", {"buffer_pct": 9})
      and get("unreadlost", "kept", "buffer_pct") == 9, (get("unreadlost", "first", "toast"), sent("unreadlost", "back")))
check("...while after a refusal with no reading, the figure the server still has sends nothing",
      get("unreadrefused", "first", "toast").startswith("Fund requisition:") and sent("unreadrefused", "back") == []
      and get("unreadrefused", "kept", "typed") == 700, (get("unreadrefused", "first", "toast"), sent("unreadrefused", "back")))
check("another control drawing the page from the old reading shows what the server took, and Enter on it sends nothing",
      get("redrawn", "values") == ["12", "5,000.00"]
      and [sent("redrawn", box_, step) for box_ in ("pct", "own") for step in ("pressed", "changed")] == [[]] * 4
      and isinstance(get("redrawn", "own", "changed", default=None), dict),
      (get("redrawn", "values"), sent("redrawn", "pct", "pressed"), sent("redrawn", "own", "pressed")))

# ---------- the Recurring form ----------
fm = get("form", default={})
mine = fm.get("mine", "")
check("the Recurring form has Gross and Allowance / Insurances for money out, saying they only show on the budget",
      "<span>Gross</span>" in mine and "<span>Allowance / Insurances</span>" in mine and valued(mine, "py-gross") == "6200"
      and valued(mine, "py-allow") == "180.25" and "are optional and only show on the budget: they change no amount or total." in mine
      and "required" not in tag(mine, "py-gross") + tag(mine, "py-allow"), (tag(mine, "py-gross"), tag(mine, "py-allow")))
c = next((c for c in changes if c["path"] == "/api/payees" and (c["body"] or {}).get("id") == p_pay), None)
check("...saved as typed, an empty box saved as none",
      c and (c["body"].get("gross"), c["body"].get("allowance", "not sent")) == (6400, None) and (c["payees"][p_pay]["gross"], c["payees"][p_pay]["allowance"]) == (6400, None),
      c and c["body"])
check("...a minus sign or three decimals are marked and nothing is sent",
      sent("form", "bad") == [] and {m[0] for m in get("form", "bad", "marks", default=[])} >= {"py-gross", "py-allow"}
      and "Not saved" in get("form", "bad", "toast"), (sent("form", "bad"), get("form", "bad", "marks")))
check("money in has neither box, and sends neither",
      fm.get("hiddenIn") == [True] * 3 and re.search(r'id="py-gross-f" hidden', fm.get("into", "")) and len(sent("form", "sentIn")) == 1
      and not {"gross", "allowance"} & set((sent("form", "sentIn") or [(0, 0, {"gross": 0})])[0][2]), (fm.get("hiddenIn"), sent("form", "sentIn")))
check("...and switching a new one between money in and money out hides and shows them",
      fm.get("hiddenNew") == [False] * 3 and fm.get("toIn") == [True] * 3 and fm.get("toOut") == [False] * 3
      and valued(fm.get("fresh", ""), "py-gross") == "", (fm.get("hiddenNew"), fm.get("toIn"), fm.get("toOut")))
c = [c for c in changes if c["path"] == "/api/payees" and (c["body"] or {}).get("id") == p_new]
unl = next((r for r in (c[-1]["view"]["unlined"] if c else []) if r["payment_id"] == loose), {})
check("a gross and allowance saved there show on the budget, on the payment with no line", c and (unl.get("gross"), unl.get("allowance")) == (1250.5, 30), unl)
filled = c[-1]["lines"].get(blank, {}) if c else {}
check("...and fill the budget line of that recurring payment that had neither, the page saying so",
      (filled.get("gross"), filled.get("allowance")) == (1250.5, 30), filled)

# ---------- Setup ----------
dialog = get("setup", "dialog")
budget_group = (re.search(r"<fieldset class=\"st-group\"><legend>Budget</legend>[\s\S]*?</fieldset>", dialog) or [""])[0]
check("Setup's payment type dialog has the part of the budget, in plain words, with what it does",
      "Part of the budget" in budget_group and re.search(r'<select id="su-budget_section"', budget_group)
      and '<option value="top" selected>Salary and claim payments</option>' in budget_group
      and '<option value="bottom" >Statutory and utility payments</option>' in budget_group
      and "Which part of the budget lists payments of this type" in budget_group, words(budget_group) or dialog[:600])
check("...and what is picked is what is saved", get("setup", "picked", default=[]) == ["top", "bottom", None], get("setup", "picked"))

# ---------- what is selected in a box when a save draws the page again ----------
line_ = get("selline", default={})
check("a line's figure Tab had selected stays selected when the save before it draws the page again",
      line_.get("was") == "180.25" and line_.get("before") == {"value": "180.25", "from": 0, "to": 6}, line_)
check("...so what is typed replaces it, and that is what is saved, not the two joined",
      line_.get("value") == "200" and sent("selline") == [("PATCH", f"/api/budget/lines/{L_SAL}", {"allowance": 200})],
      (line_.get("value"), sent("selline")))
check("...a caret inside text typed in a line box stays where it was", get("selmid", default={}) == {"value": "18", "from": 1, "to": 1},
      get("selmid", default={}))
pct = get("selpct", default={})
check("the buffer selected while your figure saves stays selected, so a new one replaces it and is saved",
      pct.get("before") == {"value": "5", "from": 0, "to": 1} and pct.get("value") == "7"
      and sent("selpct") == [("POST", "/api/budget/header", {"entity_id": PQA, "month": M, "buffer_pct": 7})], (pct, sent("selpct")))
fig = get("selfig", default={})
check("...and your figure selected while the buffer saves",
      fig.get("before") == {"value": "900.00", "from": 0, "to": 6} and fig.get("value") == "1200"
      and sent("selfig") == [("POST", "/api/budget/header", {"entity_id": PQA, "month": M, "requisition": 1200})], (fig, sent("selfig")))
caret = get("selcaret", default={})
check("...part of a typed figure selected stays so, and a caret at the end goes to the end of the figure drawn",
      caret.get("some") == {"value": "4,500", "from": 1, "to": 3} and caret.get("end") == {"value": "900.00", "from": 6, "to": 6}, caret)

# ---------- Budget vs paid says nothing of the Overview card, which gives no figure while any pay is still to pay ----------
bvp = (re.search(r'<section class="card noprint bud-bvp"[\s\S]*?</section>', get("balance", "html")) or [""])[0]
check("Budget vs paid says the date its figures are as at, and no longer that they are the Overview card's",
      re.search(r'<span class="note">As at \d+ \w+</span>', bvp) and "Overview" not in bvp, words(bvp)[:300])

shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\nbudget_sheet_page_test: all passed")
