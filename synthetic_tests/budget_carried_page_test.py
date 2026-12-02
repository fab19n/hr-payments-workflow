"""The page half of the note on a budget line's carried gross and allowance (budget follow-up 1), on made-up records only. The
page script runs in Node on a small stand-in page (an element per id, no browser), and every request is answered by the
real server, so what a press saves is checked in the records. It checks:
  - a line the server says carries figures (GET /api/budget gives it carried_from) has, under its Gross and Allowance
    boxes, a short note saying they came from <that recurring payment's name>'s recurring payment with a Clear button, the
    name escaped; every other line (on its own recurring payment's payment, typed, figures typed over) has neither, and the
    note is left out of the print;
  - Clear is one press: no confirmation box, one PATCH with clear_carried, and then the page is read again through the
    page's own way (afterSaved), so the note, the figures and the recurring payment's hold are gone from what is on show
    and in the records, while every figure and total on the page is the same;
  - the note goes when either figure is typed, and when the line is linked to a payment of a recurring payment;
  - a Clear the server refuses (the figures were typed since) says why, and is never "nothing was changed" when it isn't
    known; one whose answer is lost says it isn't known whether it was saved; one saved when the page can't be read says
    it was saved, and the records show it;
  - a second company has its own names.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_carried_page_test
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

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-carried-page-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "ZPA", "name": "Zephyrine Page Sdn Bhd", "accounts": [{"label": "Page daily", "bank": "Sample Bank", "number": "000-721"}]},
    {"code": "ZPB", "name": "Zephyrine Leaf Sdn Bhd", "accounts": [{"label": "Leaf daily", "bank": "Sample Bank", "number": "000-722"}]},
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


def write(why, *statements):
    con = db.connect()
    con.arm("user", "test: " + why)
    for sql, args in statements:
        con.execute(sql, args)
    con.commit()
    con.disarm()
    con.close()


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {e["code"]: e["accounts"][0]["id"] for e in meta["entities"]}
ZPA, ZPB = IDS["ZPA"], IDS["ZPB"]
CODE = {ZPA: "ZPA", ZPB: "ZPB"}
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"
TRICKY = 'Pay <i>Wrenna</i> & "Co" - sample'  # a name the page must escape


def payee(eid, name, **more):
    return j("post", "/api/payees", json={"entity_id": eid, "name": name, "desc_template": name, "category": "salary", "amount": 100,
                                          "due_day": 15, "month_offset": 0, "account_id": ACCT[CODE[eid]], **more})["id"]


def hand(eid, desc, payee_id=None):
    pid = j("post", "/api/payments", json={"entity_id": eid, "month": M, "description": desc, "category": "salary", "amount": 100,
                                           "account_id": ACCT[CODE[eid]], "due_date": day(20)})["id"]
    if payee_id:
        write("the payment is of a recurring payment", ("UPDATE payments SET payee_id = ? WHERE id = ?", (payee_id, pid)))
    return pid


R_W = payee(ZPA, TRICKY, gross=4200, allowance=130)
R_V = payee(ZPA, "Pay Verity Oake - sample", gross=6100, allowance=140)
R_Z = payee(ZPB, "Pay Wrenna Leaf - sample", gross=900, allowance=15)
j("post", "/api/months/open", json={"entity_id": ZPA, "month": M})
j("post", "/api/months/open", json={"entity_id": ZPB, "month": M})
j("post", "/api/budget/setup", json={"entity_id": ZPA, "month": M})
j("post", "/api/budget/setup", json={"entity_id": ZPB, "month": M})


def new_line(eid, desc, **more):
    return j("post", "/api/budget/lines", json={"entity_id": eid, "month": M, "description": desc, "amount": 250, "currency": "MYR", **more})["result"]


def patch(lid, **f):
    r = client.patch(BASE + f"/api/budget/lines/{lid}", headers=H, json=f)
    assert r.status_code == 200, (f, r.data[:300])


def carried_line(eid, desc, payee_id):
    """A typed line linked to a payment of a recurring payment (so it takes its figures), then moved to one added by hand."""
    lid = new_line(eid, desc)
    patch(lid, payment_id=hand(eid, "Of the recurring payment for " + desc, payee_id))
    patch(lid, payment_id=hand(eid, "Added by hand for " + desc))
    return lid


own_line = next(x["id"] for x in j("get", f"/api/budget?entity={ZPA}&month={M}")["lines"] if x["payee_id"] == R_V)
typed_line = new_line(ZPA, "Typed figures line - sample")
patch(typed_line, gross=300, allowance=20)
L_CLEAR, L_TYPE, L_LINK = (carried_line(ZPA, f"Carried line {n} - sample", R_W) for n in ("one", "two", "three"))
L_STALE, L_LOST, L_UNREAD, L_UNSURE = (carried_line(ZPA, f"Carried line {n} - sample", R_W) for n in ("four", "five", "six", "seven"))
L_OTHER = carried_line(ZPB, "Carried line other company - sample", R_Z)
FREE_V = hand(ZPA, "Free payment of Verity - sample", R_V)  # a payment of a recurring payment on no line, to link to

PROBE = r"""
const fs = require("fs"), vm = require("vm"), readline = require("readline");
const [appPath, fxPath] = process.argv.slice(2);
const FX = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const waiting = new Map(); let askN = 0;
readline.createInterface({ input: process.stdin }).on("line", l => { const m = JSON.parse(l); const f = waiting.get(m.id); waiting.delete(m.id); f(m); });
const server = (method, path, body) => new Promise(res => { const id = ++askN; waiting.set(id, res); process.stdout.write("@@REQ " + JSON.stringify({ id, method, path, body }) + "\n"); });
// NET.lost: a change whose answer is lost on the way back (it was done). NET.unread: while on, the budget can't be read.
const NET = { sent: [], lost: null, unread: false, busy: 0, asked: 0 };
async function fetch(path, init = {}) {
  const method = init.method || "GET", body = init.body ? JSON.parse(init.body) : null;
  if (method !== "GET") NET.sent.push([method, path, body]);
  NET.busy++;
  try {
    if (NET.unread && method === "GET" && path.startsWith("/api/budget?")) return { ok: false, status: 500, json: async () => ({ error: "test: the budget can't be read" }) };
    const r = await server(method, path, body);
    if (method !== "GET" && NET.lost && NET.lost.test(path)) { NET.lost = null; throw new TypeError("Failed to fetch"); }
    return { ok: r.status < 400, status: r.status, json: async () => r.body };
  } finally { NET.busy--; }
}
const els = {}, docListeners = {}, marks = [], FOCUS = [];  // FOCUS: the ids of the elements the page gave the focus to
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, listeners: {},
  classList: { add() {}, remove() {}, contains() { return false; } }, addEventListener(t, f) { (this.listeners[t] ||= []).push(f); },
  querySelectorAll() { return []; }, querySelector() { return null; }, setAttribute() {}, removeAttribute() {}, focus() { FOCUS.push(id); }, remove() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], getElementById: () => null,
  activeElement: null, addEventListener(t, f) { (docListeners[t] ||= []).push(f); } };
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} }, noteMark: (id, m) => { if (m) marks.push([id, m]); }, noteAsk: () => { NET.asked++; } });
const run = code => vm.runInContext(code, ctx);
const idle = async () => { for (let calm = 0; calm < 4;) { await sleep(15); calm = NET.busy ? 0 : calm + 1; } };
const fire = async (id, type, target, more = {}) => { const all = (el(id).listeners[type] || []).map(f => f({ target, preventDefault() {}, ...more })); await Promise.all(all); await idle(); };
const html = () => el("bud").innerHTML;
const toast = () => el("toast").textContent || "";
const clear = () => { NET.sent.length = 0; marks.length = 0; FOCUS.length = 0; NET.asked = 0; el("toast").textContent = ""; };
const lineBox = (line, f, id, value) => fire("bud", "change", { id, value, dataset: { f }, closest: s => s === "tr[data-line]" ? { dataset: { line: String(line) } } : null });
const press = (ds, id = "") => fire("bud", "click", { id, dataset: ds, closest() { return this; }, isConnected: false });  // the button is no longer on the page by the time its answer is in
const state_ = () => ({ sent: NET.sent.slice(), html: html(), toast: toast(), asked: NET.asked, focus: FOCUS.slice() });
const out = {};
const tryit = async (name, fn) => { try { out[name] = await fn(); } catch (e) { out[name] = { error: String(e && e.stack || e).slice(0, 600) }; } };
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  run("markField = (id, m) => noteMark(id, m)");
  run("ask = async () => { noteAsk(); return true; }");  // a confirmation box, if one were asked for
  await idle();
  const show = async entity => {
    run(`state.view = "budget"; state.entity = ${entity}; state.month = "${FX.month}"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} }; state.asAt = null`);
    el("bud").listeners = {}; el("bud").innerHTML = ""; document.activeElement = null; await run("render()"); await idle(); return html();
  };
  const elsewhere = (lid, body) => server("PATCH", `/api/budget/lines/${lid}`, body);
  await tryit("first", async () => ({ html: await show(FX.ZPA) }));
  // one press of Clear
  await tryit("clear", async () => { clear(); await press({ clearCarried: String(FX.L_CLEAR) }, "x"); return state_(); });
  // typing in either box
  await tryit("typed", async () => { await show(FX.ZPA); clear(); await lineBox(FX.L_TYPE, "gross", `bl-g-${FX.L_TYPE}`, "4,300"); return state_(); });
  // linking to a payment of a recurring payment
  await tryit("linked", async () => { await show(FX.ZPA); clear(); await lineBox(FX.L_LINK, "payment_id", "pay", String(FX.FREE_V)); return state_(); });
  // the figures were typed in another tab since this page was read
  await tryit("stale", async () => { await show(FX.ZPA); await elsewhere(FX.L_STALE, { gross: 4999 }); clear(); await press({ clearCarried: String(FX.L_STALE) }, "x"); return state_(); });
  // the answer is lost: done, but not known
  await tryit("lost", async () => { await show(FX.ZPA); clear(); NET.lost = /\/api\/budget\/lines\/\d+$/; await press({ clearCarried: String(FX.L_LOST) }, "x"); return state_(); });
  // done, but the page can't be read again
  await tryit("unread", async () => { await show(FX.ZPA); clear(); NET.unread = true; await press({ clearCarried: String(FX.L_UNREAD) }, "x"); NET.unread = false; return state_(); });
  // the other company
  await tryit("other", async () => ({ html: await show(FX.ZPB) }));
  await tryit("otherclear", async () => { clear(); await press({ clearCarried: String(FX.L_OTHER) }, "x"); return state_(); });
  process.stdout.write("@@OUT " + JSON.stringify(out) + "\n");
  process.exit(0);
})().catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

fx = tmp / "fixtures.json"
fx.write_text(json.dumps({"ZPA": ZPA, "ZPB": ZPB, "month": M, "L_CLEAR": L_CLEAR, "L_TYPE": L_TYPE, "L_LINK": L_LINK, "L_STALE": L_STALE,
                          "L_LOST": L_LOST, "L_UNREAD": L_UNREAD, "L_OTHER": L_OTHER, "FREE_V": FREE_V}), encoding="utf-8")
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
after = {}  # the records right after each change the page sent: {(method, path, body json): stored line}
try:
    for line in proc.stdout:
        if line.startswith("@@REQ "):
            req = json.loads(line[6:])
            kw = {"headers": H}
            if req["body"] is not None:
                kw["json"] = req["body"]
            res = client.open(BASE + req["path"], method=req["method"], **kw)
            if req["method"] != "GET":
                after[(req["method"], req["path"], json.dumps(req["body"], sort_keys=True))] = {r["id"]: r for r in q("SELECT * FROM budget_lines")}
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


def row(page, line):
    m = re.search(rf'<tr data-line="{line}">[\s\S]*?</tr>', page or "")
    return m[0] if m else ""


def note(page, line):
    m = re.search(r'<div class="note noprint bl-carried"[\s\S]*?</div>', row(page, line))
    return m[0] if m else ""


def words(markup):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", markup or "")).strip()


def sent(*keys):
    return [(m, p, b) for m, p, b in get(*keys, "sent", default=[])]


def box(page, line, f):
    m = re.search(rf'data-f="{f}"[^>]*value="([^"]*)"', row(page, line))
    return m[1] if m else None


def stored(lid):
    return q("SELECT * FROM budget_lines WHERE id = ?", (lid,))[0]


def figs(lid):
    return (stored(lid)["gross"], stored(lid)["allowance"])


first = get("first", "html")
n = note(first, L_CLEAR)
check("a line that carries figures has a note under its boxes saying whose recurring payment they came from, with a Clear button",
      "Gross and Allowance came from" in words(n) and "recurring payment." in words(n) and f'data-clear-carried="{L_CLEAR}"' in n and ">Clear</button>" in n
      and first.index(f'data-f="allowance"', first.index(f'<tr data-line="{L_CLEAR}">')) < first.index('bl-carried', first.index(f'<tr data-line="{L_CLEAR}">')), n)
check("...the name is escaped, so no markup of it reaches the page",
      "Pay &lt;i&gt;Wrenna&lt;/i&gt; &amp; &quot;Co&quot; - sample's recurring payment" in n and "<i>Wrenna" not in first, n)
check("...it is left out of the print", 'class="note noprint bl-carried"' in n)
check("every line that carries figures has one, and no other line",
      sorted(int(x) for x in re.findall(r'data-clear-carried="(\d+)"', first)) == sorted([L_CLEAR, L_TYPE, L_LINK, L_STALE, L_LOST, L_UNREAD, L_UNSURE]),
      re.findall(r'data-clear-carried="(\d+)"', first))
check("a line on its own recurring payment's payment, and one with figures typed, have no note (their boxes still show the figures)",
      note(first, own_line) == "" and note(first, typed_line) == "" and box(first, own_line, "gross") == "6,100.00" and box(first, typed_line, "gross") == "300.00",
      (box(first, own_line, "gross"), box(first, typed_line, "gross")))
check("a carried line's boxes show the figures, which the note says are carried", box(first, L_CLEAR, "gross") == "4,200.00" and box(first, L_CLEAR, "allowance") == "130.00")

# ---------- one press of Clear ----------
c = get("clear", default={})
check("Clear is one press: one PATCH with clear_carried, no confirmation box asked for",
      sent("clear") == [("PATCH", f"/api/budget/lines/{L_CLEAR}", {"clear_carried": True})] and c.get("asked") == 0, (sent("clear"), c.get("asked")))
check("...the page is drawn again from the server: no note, empty boxes, the other notes still there",
      note(c.get("html"), L_CLEAR) == "" and box(c.get("html"), L_CLEAR, "gross") == "" and box(c.get("html"), L_CLEAR, "allowance") == ""
      and note(c.get("html"), L_TYPE) != "" and "Nothing was changed" not in c.get("toast", ""), (c.get("toast"), box(c.get("html"), L_CLEAR, "gross")))
done = after.get(("PATCH", f"/api/budget/lines/{L_CLEAR}", json.dumps({"clear_carried": True}, sort_keys=True)), {})
check("...and in the records the two figures are empty and the line is no longer that recurring payment's",
      figs(L_CLEAR) == (None, None) and stored(L_CLEAR)["payee_id"] is None and done.get(L_CLEAR, {}).get("gross") is None, stored(L_CLEAR))


check("after a saved Clear the focus goes to that line's Gross box, the button it was on being gone (a keyboard user keeps their place)",
      c.get("focus") == [f"bl-g-{L_CLEAR}"] and f'data-clear-carried="{L_CLEAR}"' not in c.get("html", ""), c.get("focus"))


def figures_on_page(page):
    """Every figure the page gives outside the lines' own Gross and Allowance boxes (the cards, Budget vs paid, the totals)."""
    cut = re.sub(r'<div class="bl-sheet noprint">[\s\S]*?</div>(<div class="note noprint bl-carried"[\s\S]*?</div>)?', "", page or "")
    cut = re.sub(r'<div class="note noprint bl-carried"[\s\S]*?</div>', "", cut)
    return words(cut)


check("a Clear changes no figure or total on the page, only the two boxes and the note",
      figures_on_page(first) != "" and figures_on_page(first) == figures_on_page(c.get("html")), (figures_on_page(first)[:200], figures_on_page(c.get("html"))[:200]))

# ---------- typing, or linking, ends the note ----------
t = get("typed", default={})
check("typing in Gross sends just that and the note goes", sent("typed") == [("PATCH", f"/api/budget/lines/{L_TYPE}", {"gross": 4300})]
      and note(t.get("html"), L_TYPE) == "" and box(t.get("html"), L_TYPE, "gross") == "4,300.00", (sent("typed"), note(t.get("html"), L_TYPE)))
lk = get("linked", default={})
check("linking the line to a payment of a recurring payment takes that one's figures, and the note goes",
      figs(L_LINK) == (6100, 140) and stored(L_LINK)["payee_id"] == R_V and note(lk.get("html"), L_LINK) == ""
      and box(lk.get("html"), L_LINK, "gross") == "6,100.00" and f'data-clear-carried="{L_LINK}"' not in lk.get("html", ""), (stored(L_LINK), note(lk.get("html"), L_LINK)))

# ---------- a Clear that isn't taken ----------
s = get("stale", default={})
check("a Clear the server refuses (the figures were typed since) says why, changes nothing and shows what is there now",
      "changed since this page was read" in s.get("toast", "") and figs(L_STALE) == (4999, 130) and stored(L_STALE)["payee_id"] == R_W
      and len(s.get("sent", [])) == 1 and box(s.get("html"), L_STALE, "gross") == "4,999.00" and note(s.get("html"), L_STALE) == "", (s.get("toast"), s.get("sent")))
check("...and after a Clear the server refuses the same, as the page was drawn again without that button",
      s.get("focus") == [f"bl-g-{L_STALE}"], s.get("focus"))
lo = get("lost", default={})
check("a Clear whose answer is lost says it isn't known whether it was saved, never that nothing was changed, and the page reads again",
      "It isn't known whether it was saved" in lo.get("toast", "") and "Nothing was changed" not in lo.get("toast", "") and len(lo.get("sent", [])) == 1
      and figs(L_LOST) == (None, None) and note(lo.get("html"), L_LOST) == "", (lo.get("toast"), lo.get("sent")))
check("...and after one whose answer is lost, which the page reads again",
      lo.get("focus") == [f"bl-g-{L_LOST}"], lo.get("focus"))
un = get("unread", default={})
check("a Clear saved while the page can't be read leaves the focus alone: the page is not drawn again, so the button is still there",
      un.get("focus") == [] and f'data-clear-carried="{L_UNREAD}"' in un.get("html", ""), (un.get("focus"), un.get("toast")))
check("a Clear saved while the page can't be read says it was saved, and the records show it",
      "It was saved, but this page could not reload" in un.get("toast", "") + un.get("html", "") and figs(L_UNREAD) == (None, None)
      and stored(L_UNREAD)["payee_id"] is None, (un.get("toast"), stored(L_UNREAD)))

# ---------- two companies ----------
ot = get("other", "html")
check("another company's page names its own recurring payment and none of the first's",
      "came from Pay Wrenna Leaf - sample's recurring payment" in words(note(ot, L_OTHER)) and f'data-clear-carried="{L_OTHER}"' in ot
      and "Wrenna&lt;" not in ot and f'data-line="{L_CLEAR}"' not in ot, note(ot, L_OTHER))
oc = get("otherclear", default={})
check("...and clearing there leaves the first company's lines alone",
      figs(L_OTHER) == (None, None) and note(oc.get("html"), L_OTHER) == "" and figs(L_LINK) == (6100, 140) and figs(L_STALE) == (4999, 130)
      and stored(L_UNSURE)["payee_id"] == R_W, oc.get("toast"))

shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\nbudget_carried_page_test: all passed")
