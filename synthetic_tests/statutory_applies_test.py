"""Wave 3.2 follow-ups (4 December 2026), on made-up records only: the statutory kinds that don't apply to a company
(update 46, statutory.not_applying), and zakat in Next up with no amount.

A records file made at update 45 has a made-up company kept in SQL with EPF and zakat accounts in use and a chart that
also names an HRDF payable; update 46 adds one column to the company (entities.statutory_off), empty for every company, so
every kind still applies, with the accounts and the audit trail as they were. Setup › Statutory accounts' switch
(/api/statutory/applies) then marks HRDF as not registered and zakat as not used: a kind with an account in use is refused
until that account is stopped; the change is kept with the company's record in the audit trail, with its reason. Statutory
payables shows HRDF as Not registered and zakat as Not used, with no Go to Setup and no suggestion, never as a problem;
Setup refuses an account in use of a kind marked (added, used again, its kind changed to it, put back); marked as applying
again, the card is Not set up with Go to Setup and the suggestion is back. Next up's rule 14 rows for zakat carry no amount
or currency, as net pay's don't; EPF's keep theirs. The two pages are drawn in Node from the server's own answers. Every
company, account and amount is invented.

Run: .venv\\Scripts\\python -m synthetic_tests.statutory_applies_test
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-statutory-applies-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import audit, config, db, nextup, statutory  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QSA", "name": "Quillmoor Saffron Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-481"}]},
    {"code": "QSB", "name": "Quillmoor Bramble Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-482"}]},
]}), encoding="utf-8")

TODAY = date(2026, 5, 20)
passed = []


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    passed.append(name)
    print(f"PASS {name}")


def q(sql, args=()):
    with sqlite3.connect(config.DB_PATH) as r:
        r.row_factory = sqlite3.Row
        return [dict(x) for x in r.execute(sql, args)]


def write(why, *statements):
    """Changes made as a person would, on a connection of its own; the ids made."""
    con = db.connect()
    con.arm("user", f"test: {why}")
    try:
        ids = [con.execute(sql, args).lastrowid for sql, args in statements]
        con.commit()
        return ids
    finally:
        con.disarm()
        con.close()


# ---------- 1. update 46 on records at update 45 ----------
full = list(db.MIGRATIONS)
check("update 46 is the statutory kinds that don't apply (later updates may follow)", len(full) >= 46)
db.MIGRATIONS[:] = full[:45]
db.init()
check("the records are at update 45 while they are built", q("PRAGMA user_version")[0]["user_version"] == 45)
check("(at update 45 a company has no such setting)", "statutory_off" not in {r["name"] for r in q("PRAGMA table_info(entities)")})
QSA, QSB = (q("SELECT id FROM entities WHERE code = ?", (x,))[0]["id"] for x in ("QSA", "QSB"))
CHART = [("310-1000", "BANK-EXAMPLE 0001", "asset"), ("420-1001", "EPF - PAYABLE", "liability"),
         ("420-1006", "ZAKAT PAYABLE", "liability"), ("420-1009", "HRDF PAYABLE", "liability"),
         ("420-1010", "OTHER ACCRUAL - SAMPLE", "liability"), ("900-E001", "EPF - EMPLOYER", "expense")]
write("the chart", *[("INSERT INTO gl_accounts (entity_id, code, name, type) VALUES (?, ?, ?, ?)", (e, *a)) for e in (QSA, QSB) for a in CHART])
EPF_ID, ZAKAT_ID = write("EPF and zakat confirmed as Setup would at update 45",
                         ("INSERT INTO statutory_accounts (entity_id, kind, label, payable_code, employer_code, due_day, sort) "
                          "VALUES (?, 'epf', 'EPF (KWSP)', '420-1001', '900-E001', 15, 1)", (QSA,)),
                         ("INSERT INTO statutory_accounts (entity_id, kind, label, payable_code, due_day, sort) "
                          "VALUES (?, 'zakat', 'Zakat', '420-1006', 15, 2)", (QSA,)))
before_accts = q("SELECT * FROM statutory_accounts ORDER BY id")
before_ents = q("SELECT * FROM entities ORDER BY id")
trail_ents = q("SELECT COUNT(*) AS n FROM audit_row WHERE tbl = 'entities'")[0]["n"]

db.MIGRATIONS[:] = full
trail = db.init()  # the app's start: update 46
check("the app's start brings the records up to date", q("PRAGMA user_version")[0]["user_version"] == len(full))
after_ents = q("SELECT * FROM entities ORDER BY id")
check("every company gains the setting, empty: every kind applies, as before",
      all(e["statutory_off"] is None for e in after_ents) and [{k: v for k, v in e.items() if k != "statutory_off"} for e in after_ents] == before_ents, after_ents)
check("the statutory accounts are as they were", q("SELECT * FROM statutory_accounts ORDER BY id") == before_accts)
check("update 46 wrote nothing to the companies' trail (nothing in them changed)",
      q("SELECT COUNT(*) AS n FROM audit_row WHERE tbl = 'entities'")[0]["n"] == trail_ents)
with db.connect() as r:
    v = audit.verify(r)
check("the audit trail checks out after update 46", v["ok"], v)
check("start-up repaired nothing", trail and not trail["triggers_repaired"] and not trail["late_sealed"], trail)
trig = q("SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'audit_entities%'")
check("the companies' capture triggers take the new column", trig and all("statutory_off" in t["sql"] for t in trig), [t["sql"][:200] for t in trig])

c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
routes = {}


def j(method, path, expect=200, **kw):
    r = getattr(c, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:800])
    return r.get_json()


def kinds(eid):
    return {k["kind"]: k for k in j("get", f"/api/statutory/applies?entity={eid}")["kinds"]}


# ---------- 2. the switch: every kind applies; one with an account in use can't be marked ----------
k = kinds(QSA)
check("HRDF and zakat are the kinds that may not apply, both applying, zakat with its account in use",
      list(k) == ["zakat", "hrdf"] and k["zakat"]["applies"] and k["hrdf"]["applies"] and k["zakat"]["in_use"] == [{"payable_code": "420-1006", "label": "Zakat"}]
      and k["hrdf"]["in_use"] == [] and (k["hrdf"]["off"], k["zakat"]["off"]) == ("Not registered", "Not used"), k)
d = j("get", f"/api/statutory?entity={QSA}&from=2026-01&to=2026-05")
check("(before) HRDF is Not set up with Go to Setup, and the chart suggests its payable",
      [(o["kind"], o["off"], o["applies"]) for o in d["off"] if o["kind"] == "hrdf"] == [("hrdf", "Not set up", True)]
      and ("hrdf", "420-1009") in [(x["kind"], x["payable_code"]) for x in d["suggestion"]], d["off"])
r = j("post", "/api/statutory/applies", expect=409, json={"entity_id": QSA, "not_applying": ["zakat"], "reason": "test: no zakat here"})
check("zakat with an account in use can't be marked Not used: the account is named, stop it first, nothing changed",
      "420-1006" in r["error"] and "Stop it" in r["error"] and "Nothing was changed" in r["error"]
      and q("SELECT statutory_off FROM entities WHERE id = ?", (QSA,))[0]["statutory_off"] is None, r)
r = j("post", "/api/statutory/applies", expect=400, json={"entity_id": QSA, "not_applying": ["epf"]})
check("only HRDF and zakat can be marked", "hrdf or zakat" in r["error"], r)
j("post", "/api/statutory/applies", expect=404, json={"entity_id": 999, "not_applying": []})

# ---------- 3. marked: HRDF not registered, zakat not used (its account stopped first) ----------
j("post", f"/api/setup/statutory_accounts/{ZAKAT_ID}/stop", json={"reason": "test: zakat isn't deducted through payroll"})
REASON = "test: not registered with HRD Corp, and no zakat deducted"
r = j("post", "/api/statutory/applies", json={"entity_id": QSA, "not_applying": ["hrdf", "zakat"], "reason": REASON})
check("with the zakat account stopped, both are marked", r["changed"] is True and {x["kind"]: x["applies"] for x in r["kinds"]} == {"zakat": False, "hrdf": False}, r)
check("kept as one setting on the company", q("SELECT statutory_off FROM entities WHERE id = ?", (QSA,))[0]["statutory_off"] == "zakat,hrdf"
      and q("SELECT statutory_off FROM entities WHERE id = ?", (QSB,))[0]["statutory_off"] is None)
row = q("""SELECT r.before, r.after, t.reason, t.route, t.source FROM audit_row r JOIN audit_tx t ON t.token = r.token
           WHERE r.tbl = 'entities' AND r.op = 'update' ORDER BY r.id DESC LIMIT 1""")[0]
check("the change is in the audit trail, with the company's record, its reason and where it was made",
      json.loads(row["before"])["statutory_off"] is None and json.loads(row["after"])["statutory_off"] == "zakat,hrdf"
      and row["reason"] == REASON and row["route"] == "/api/statutory/applies" and row["source"] == "user", row)
hist = j("get", f"/api/audit/record/entities/{QSA}")
fields = [f for ch in hist["changes"] for f in ch.get("fields") or []]
check("...and in the company's history, by its name, the kinds in words", any(f["label"] == "Statutory kinds that don't apply"
      and f["after"] == "Zakat, HRDF" and f["before"] is None for f in fields), fields[:4])
again = j("post", "/api/statutory/applies", json={"entity_id": QSA, "not_applying": ["zakat", "hrdf"]})
check("asked again with the same kinds: nothing changes", again["changed"] is False)
with db.connect() as r:
    v = audit.verify(r)
check("the audit trail still checks out", v["ok"], v)

d = j("get", f"/api/statutory?entity={QSA}&from=2026-01&to=2026-05")
routes["/api/statutory?entity=%d" % QSA] = d
off = {o["kind"]: o for o in d["off"]}
check("Statutory payables: HRDF reads Not registered and zakat Not used, neither applying (no Go to Setup)",
      (off["hrdf"]["off"], off["hrdf"]["applies"], off["zakat"]["off"], off["zakat"]["applies"]) == ("Not registered", False, "Not used", False)
      and "QSA is marked as not registered with HRD Corp (HRDF)" in off["hrdf"]["text"] and "no levy is owed" in off["hrdf"]["text"]
      and "deducting no zakat through payroll" in off["zakat"]["text"], off)
check("...the other kinds with no account still say Not set up", [o["kind"] for o in d["off"] if o["off"] == "Not set up"] == ["net", "socso", "eis", "skbbk", "pcb"]
      and all(o["applies"] for o in d["off"] if o["off"] == "Not set up"), d["off"])
check("...no account is suggested for them (the chart names HRDF and zakat payables)",
      not [x for x in d["suggestion"] if x["kind"] in ("hrdf", "zakat")], d["suggestion"])
check("...and neither is ever a problem", not [p for p in d["problems"] if p["kind"] in ("hrdf", "zakat")])
r = j("post", "/api/statutory/use-suggested", expect=409, json={"entity_id": QSA, "kind": "hrdf", "payable_code": "420-1009"})
check("Use this account for HRDF is refused: it isn't suggested", "isn't suggested" in r["error"], r)

# ---------- 4. Setup refuses an account in use of a kind marked ----------
r = j("post", "/api/setup/statutory_accounts", expect=409, json={"entity_id": QSA, "fields": {"kind": "hrdf", "label": "HRDF", "payable_code": "420-1009"}})
check("an HRDF account can't be added while HRDF is marked Not registered", "not registered with HRD Corp" in r["error"] and "first" in r["error"], r)
r = j("post", f"/api/setup/statutory_accounts/{ZAKAT_ID}/use", expect=409, json={"reason": "test: use it again"})
check("the stopped zakat account can't be used again while zakat is marked Not used",
      "deducting no zakat" in r["error"] and q("SELECT active FROM statutory_accounts WHERE id = ?", (ZAKAT_ID,))[0]["active"] == 0, r)
made = j("post", "/api/setup/statutory_accounts", json={"entity_id": QSA, "fields": {"kind": "other", "label": "Accrual - sample", "payable_code": "420-1010"}})
r = j("patch", f"/api/setup/statutory_accounts/{made['id']}", expect=409, json={"fields": {"kind": "zakat"}})
check("nor can another account's kind be changed to zakat", "deducting no zakat" in r["error"]
      and q("SELECT kind FROM statutory_accounts WHERE id = ?", (made["id"],))[0]["kind"] == "other", r)
j("patch", f"/api/setup/statutory_accounts/{made['id']}", json={"fields": {"label": "Accrual - sample, renamed"}})
check("an account of another kind is changed as before", q("SELECT label FROM statutory_accounts WHERE id = ?", (made["id"],))[0]["label"] == "Accrual - sample, renamed")
j("delete", f"/api/setup/statutory_accounts/{ZAKAT_ID}", json={"reason": "test: zakat account deleted"})
gone = j("get", f"/api/setup/restore?kind=statutory_accounts&entity={QSA}")["rows"]
row_id = next(x["row_id"] for x in gone if x["key"] == str(ZAKAT_ID))
j("post", f"/api/setup/restore/{row_id}", json={"reason": "test: put back"})
check("a deleted zakat account that was stopped can still be put back, stopped (it is checked on nothing)",
      q("SELECT active FROM statutory_accounts WHERE id = ?", (ZAKAT_ID,)) == [{"active": 0}])

# ---------- 5. marked as applying again ----------
r = j("post", "/api/statutory/applies", json={"entity_id": QSA, "not_applying": ["zakat"], "reason": "test: registered with HRD Corp now"})
d2 = j("get", f"/api/statutory?entity={QSA}&from=2026-01&to=2026-05")
off2 = {o["kind"]: o for o in d2["off"]}
check("HRDF applying again: Not set up with Go to Setup, and its payable suggested again; zakat still Not used",
      (off2["hrdf"]["off"], off2["hrdf"]["applies"], off2["zakat"]["off"]) == ("Not set up", True, "Not used")
      and ("hrdf", "420-1009") in [(x["kind"], x["payable_code"]) for x in d2["suggestion"]]
      and q("SELECT statutory_off FROM entities WHERE id = ?", (QSA,))[0]["statutory_off"] == "zakat", off2)
HRDF_ID = j("post", "/api/setup/statutory_accounts", json={"entity_id": QSA, "fields": {"kind": "hrdf", "label": "HRDF", "payable_code": "420-1009"}})["id"]
check("...and an HRDF account can be added again", HRDF_ID > 0)
r = j("post", "/api/statutory/applies", expect=409, json={"entity_id": QSA, "not_applying": ["zakat", "hrdf"]})
check("...after which HRDF can't be marked again until it is stopped", "420-1009" in r["error"], r)
# an account in use deleted, its kind then marked: it can't be put back in use
j("delete", f"/api/setup/statutory_accounts/{HRDF_ID}", json={"reason": "test: HRDF account deleted"})
j("post", "/api/statutory/applies", json={"entity_id": QSA, "not_applying": ["zakat", "hrdf"]})
gone = j("get", f"/api/setup/restore?kind=statutory_accounts&entity={QSA}")["rows"]
row_id = next(x["row_id"] for x in gone if x["key"] == str(HRDF_ID))
r = j("post", f"/api/setup/restore/{row_id}", expect=409, json={"reason": "test: put it back"})
check("a deleted HRDF account that was in use can't be put back while HRDF is marked Not registered",
      "not registered with HRD Corp" in r["error"] and not q("SELECT 1 FROM statutory_accounts WHERE id = ?", (HRDF_ID,)), r)
j("post", "/api/statutory/applies", json={"entity_id": QSA, "not_applying": ["zakat"]})
j("post", f"/api/setup/restore/{row_id}", json={"reason": "test: put it back"})
check("...and can once HRDF applies again", q("SELECT active FROM statutory_accounts WHERE id = ?", (HRDF_ID,)) == [{"active": 1}])
routes["/api/statutory/applies?entity=%d" % QSA] = j("get", f"/api/statutory/applies?entity={QSA}")
routes["/api/statutory/applies?entity=%d" % QSB] = j("get", f"/api/statutory/applies?entity={QSB}")

# ---------- 6. Next up: zakat's rule 14 rows carry no amount or currency ----------
FAKE = [{"kind": "zakat", "label": "Zakat", "payable_code": "420-1006", "month": "2026-03", "status": "short", "difference_sen": -2500,
         "due": "2026-04-15", "text": "Zakat for March 2026: RM 25.00 less was paid than was taken off the salaries."},
        {"kind": "zakat", "label": "Zakat (sample board)", "payable_code": "420-1006", "month": "2026-04", "status": "late", "difference_sen": -10000,
         "due": "2026-05-15", "text": "Zakat for April 2026 wasn't paid by 15 May 2026."},
        {"kind": "epf", "label": "EPF (KWSP)", "payable_code": "420-1001", "month": "2026-04", "status": "short", "difference_sen": -12345,
         "due": "2026-05-15", "text": "EPF (KWSP) for April 2026: RM 123.45 less was paid than was taken off the salaries."}]
# QSA: two people on the payroll each month (a made-up payroll check, written as seed data), so its EPF, SOCSO and PCB are
# not one person's deductions and their amounts show (a one-person company's don't: owner, 18 December,
# one_person_statutory_test)
with db.connect() as _r:
    _r.arm("seed", "test: two people on the payroll")
    for _m in [f"2026-{i:02d}" for i in range(1, 13)]:
        _r.execute("""INSERT INTO payroll_checks (entity_id, month, filename, checked_at, workbook_month, to_fix, to_check, notes,
                      to_pay_sen, report) VALUES (?, ?, 'sample.xlsx', ?, ?, 0, 0, 0, 0, ?)""",
                   (QSA, _m, db.now(), _m, json.dumps({"pay": {"people": [{"name": "One"}, {"name": "Two"}]}})))
    _r.commit()
    _r.disarm()
real_next = statutory.next_up
statutory.next_up = lambda con, eid, today: [dict(x) for x in FAKE]
try:
    with db.connect() as r:
        ent = r.execute("SELECT * FROM entities WHERE id = ?", (QSA,)).fetchone()
        rows = nextup._statutory(r, ent, TODAY, covered=set())
finally:
    statutory.next_up = real_next
by = {(x["key"].split(":")[-2], x["month"]): x for x in rows}
z3, z4, e4 = by[("zakat", "2026-03")], by[("zakat", "2026-04")], by[("epf", "2026-04")]
check("zakat paid short: 'isn't paid in full', with no amount or currency, in words or figures",
      z3["text"] == "QSA: Zakat for March 2026 isn't paid in full. Check it on Statutory payables." and z3["amount"] is None and z3["currency"] is None
      and "RM" not in z3["text"], z3)
check("zakat late: its own label, no amount", z4["text"] == "QSA: Zakat (sample board) for April 2026 wasn't paid by 15 May 2026. Check it on Statutory payables."
      and z4["amount"] is None and z4["currency"] is None, z4)
check("EPF's row is unchanged: its words and what is owed", e4["text"].startswith("QSA: EPF (KWSP) for April 2026: RM 123.45 less") and e4["amount"] == 123.45
      and e4["currency"] == "MYR", e4)

# ---------- 7. the two pages, drawn from the server's answers ----------
meta = j("get", "/api/meta")
routes["/api/meta"] = meta
routes["/api/statutory?entity=%d" % QSA] = j("get", f"/api/statutory?entity={QSA}")  # zakat Not used, HRDF with its account now
fx = tmp / "fixture.json"
fx.write_text(json.dumps({"routes": routes, "QSA": QSA, "QSB": QSB, "marked": d}), encoding="utf-8")
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, docListeners = {}, posted = [];
let boxes = [];
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: false, textContent: "", dataset: {}, listeners: {},
  classList: { add() {}, remove() {}, contains() { return false; }, toggle() {} }, addEventListener(t, f) { (this.listeners[t] ||= []).push(f); },
  querySelectorAll() { return []; }, querySelector() { return null; }, setAttribute(k, v) { this["@" + k] = v; }, getAttribute(k) { return this["@" + k] ?? null; },
  removeAttribute(k) { delete this["@" + k]; }, focus() {}, remove() {}, scrollIntoView() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: s => s === "[data-sa-kind]" ? boxes : [],
  getElementById: id => els[id] || null, addEventListener(t, f) { (docListeners[t] ||= []).push(f); }, createElement: () => el("made-" + Math.random()) };
const norm = p => p.replace(/&(from|to|as_at)=[^&]*/g, "");
async function fetch(path, init = {}) {
  if (init.method && init.method !== "GET") { posted.push({ path, body: JSON.parse(init.body || "{}") }); return { ok: true, status: 200, json: async () => ({ changed: true }) }; }
  const r = fx.routes[norm(path)];
  if (r === undefined) return { ok: false, status: 404, json: async () => ({ error: "Not stubbed: " + path }) };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(r)) };
}
const ctx = vm.createContext({ document, fetch, FormData: class { append() {} }, console, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} }, URL: { createObjectURL: () => "blob:x", revokeObjectURL() {} } });
const run = code => vm.runInContext(code, ctx);
const pause = () => new Promise(r => setTimeout(r, 30));
const out = {};
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await pause();
  run(`state.meta = ${JSON.stringify(fx.routes["/api/meta"])}`);
  // Statutory payables with HRDF and zakat marked (the answer read while both were marked)
  out.marked = run(`statutoryHtml(${JSON.stringify(fx.marked)})`);
  // the drawn page, now: zakat still marked, HRDF with an account
  run(`state.view = "statutory"; state.entity = ${fx.QSA}; render.company = ${fx.QSA}; state.month = "2026-06"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} };`);
  await run("render()"); await pause(); await pause();
  out.drawn = el("booksBody").innerHTML;
  // Setup's switch: QSA (zakat marked, HRDF with an account in use) and QSB (both applying)
  out.setupA = run(`stAppliesHtml(${JSON.stringify(fx.routes["/api/statutory/applies?entity=" + fx.QSA])}, "QSA")`);
  out.setupB = run(`stAppliesHtml(${JSON.stringify(fx.routes["/api/statutory/applies?entity=" + fx.QSB])}, "QSB")`);
  out.setupErr = run(`stAppliesHtml({ error: "The server stopped (made-up)." }, "QSB")`);
  // Save on QSB: nothing changed, then HRDF unticked with a reason
  run(`state.setup.applies = { entity: ${fx.QSB}, off: [] }`);
  boxes = [{ checked: true, dataset: { saKind: "zakat" } }, { checked: true, dataset: { saKind: "hrdf" } }];
  const mine = () => posted.filter(p => p.path === "/api/statutory/applies");
  await run("stAppliesSave()"); out.postedSame = mine().length;
  boxes[1].checked = false; el("sa-reason").value = "  test: not registered  ";
  run(`state.view = "statutory"`);
  await run("stAppliesSave()"); await pause();
  out.posted = mine();
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
node = shutil.which("node")
if not node:
    print("SKIPPED the page checks: Node.js isn't installed")
else:
    run_ = subprocess.run([node, str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True, encoding="utf-8", timeout=180)
    o = json.loads(run_.stdout) if run_.returncode == 0 and run_.stdout.strip() else None
    check("the page script ran", o is not None, run_.stderr[-1500:])
    card = lambda html, kind: (re.search(rf'<div class="card-in st-off" aria-labelledby="bsx-c-{kind}">.*?</div></div>|<div class="card-in st-off" aria-labelledby="bsx-c-{kind}">.*?(?=<div class="card-in)', html, re.S) or [""])[0]  # noqa: E731
    hr, zk = card(o["marked"], "hrdf"), card(o["marked"], "zakat")
    check("the page: HRDF Not registered and zakat Not used, each saying why, with no Go to Setup",
          '<span class="pill grey">Not registered</span>' in hr and "no levy is owed" in hr and "data-st-setup" not in hr
          and '<span class="pill grey">Not used</span>' in zk and "data-st-setup" not in zk, (hr, zk))
    check("...while a kind not set up keeps its Go to Setup", 'aria-label="Go to Setup › Statutory accounts for PCB (LHDN)"' in o["marked"]
          and 'aria-label="Go to Setup › Statutory accounts for HRDF"' not in o["marked"] and 'aria-label="Go to Setup › Statutory accounts for Zakat"' not in o["marked"])
    check("...and the legend says what Not registered and Not used mean", "Not registered, Not used" in o["marked"])
    check("drawn now: zakat still Not used, HRDF checked on its account", '<span class="pill grey">Not used</span>' in o["drawn"]
          and '<span class="pill grey">Not registered</span>' not in o["drawn"] and re.search(r'<h3 id="bsx-c-\d+">HRDF ', o["drawn"]) is not None, o["drawn"][:600])
    A, B = o["setupA"], o["setupB"]
    check("Setup's switch: What applies to the company, a tick each, ticked while it applies",
          "What applies to QSB" in B and 'id="sa-zakat"' in B and 'id="sa-hrdf"' in B and B.count(" checked") == 2 and "Registered with HRD Corp (HRDF)" in B
          and "Zakat is deducted through payroll" in B and 'id="stAppliesForm"' in B and 'id="sa-reason"' in B, B)
    check("...unticked once marked; a kind with an account in use can't be unticked and says which account",
          re.search(r'id="sa-zakat" data-sa-kind="zakat" aria-describedby', A) is not None
          and re.search(r'id="sa-hrdf" data-sa-kind="hrdf" checked disabled', A) is not None and "in use (420-1009)" in A, A)
    check("...and a switch that couldn't be read says so", "couldn't be read" in o["setupErr"] and "The server stopped (made-up)." in o["setupErr"])
    check("Save with nothing changed sends nothing", o["postedSame"] == 0, o)
    check("Save sends the kinds unticked, as the whole list, with the reason",
          o["posted"] == [{"path": "/api/statutory/applies", "body": {"entity_id": QSB, "not_applying": ["hrdf"], "reason": "test: not registered"}}], o["posted"])

events = (Path(__file__).resolve().parents[1] / "static" / "js" / "core" / "events.js").read_text(encoding="utf-8")
check("the switch's form saves through the Setup page's shared submit handler (with its reason and button lock)",
      re.search(r"SETUP_SAVES\s*=\s*\{[^}]*\bstAppliesForm:\s*stAppliesSave\b", events) is not None)
readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "statutory_applies_test" in readme)
print(f"\n{len(passed)} passed")
