"""The Payments register's account lines marker and filter (review R45), on made-up records only. It checks:
  - the server marks each payment of a company Kept in SQL Account (acctlines.flag, in the payment's entry): "none" with no
    account lines, "differs" when its debits or credits don't come to its amount, nothing when they do; a payment whose
    amount isn't known yet is marked only when it has no lines; a Booked to entry whose bank line waits for the payment's
    bank account, or for that account's code, is not marked (its bank line is made by itself once one is set), but one
    whose bank account has its code and still no bank line is; a company kept here has no account lines and no mark;
  - the page, run in Node on a small stand-in page (an element per id, no browser) against the real server: the row of a
    payment with no lines says "No account lines", one whose lines differ says "Lines differ", one whose lines come to its
    amount says neither; the Account lines to sort tab lists exactly the marked ones, with their count; a company kept here
    has no such tab and no marks; an address may name the tab.

Run: .venv\\Scripts\\python -m synthetic_tests.register_lines_marker_test
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-register-lines-marker-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8794}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QWS", "name": "Quillmoor Willow Sdn Bhd", "accounts": [{"label": "Willow daily", "bank": "Sample Bank", "number": "000-821"}]},
    {"code": "QWK", "name": "Quillmoor Willow Kept Trading", "uses_sql": False, "accounts": [{"label": "Kept daily", "bank": "Sample Bank", "number": "000-822"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900].encode("ascii", "backslashreplace").decode())


def run(sql, args=()):
    con = db.connect()
    con.arm("user", "test: made-up records")
    con.execute(sql, args)
    con.commit()
    con.close()


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def j(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:600])
    return r.get_json()


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {e["id"]: e["accounts"][0]["id"] for e in meta["entities"]}
QWS, QWK = IDS["QWS"], IDS["QWK"]
run("UPDATE accounts SET gl_code = '3100-001' WHERE id = ?", (ACCT[QWS],))
for code, name in (("3100-001", "Bank Willow"), ("6100-01", "Rent"), ("6200-01", "Cleaning"), ("2100-01", "EPF payable")):
    run("INSERT INTO gl_accounts (entity_id, code, name, active) VALUES (?, ?, ?, 1)", (QWS, code, name))
M = db.current_cycle()
for eid in (QWS, QWK):
    j("post", "/api/months/open", json={"entity_id": eid, "month": M})


con = db.connect()
con.arm("user", "test: made-up records")
SPARE = con.execute("INSERT INTO accounts (entity_id, label, bank, number) VALUES (?, 'Willow spare', 'Sample Bank', '000-829')", (QWS,)).lastrowid
con.commit()
con.close()


def add(eid, desc, amount, entry=None, account=0):
    body = {"entity_id": eid, "month": M, "description": desc, "category": "other", "amount": amount,
            "account_id": ACCT[eid] if account == 0 else account, "due_date": f"{M}-20"}
    if entry is not None:
        body["entry"] = entry
    return j("post", "/api/payments", json=body)["id"]


SPLIT = lambda *ls: {"mode": "split", "lines": [dict(zip(("account", "debit", "credit"), x)) for x in ls]}  # noqa: E731
P = {
    "none": add(QWS, "Hedge trim - sample", 300, {"mode": "none"}),
    "booked": add(QWS, "Willow rent - sample", 1200, {"mode": "booked", "account": "6100-01"}),
    "split_ok": add(QWS, "Willow wages share - sample", 900, SPLIT(("6200-01", 600), ("2100-01", 300), ("3100-001", None, 900))),
    "split_less": add(QWS, "Willow sweep - sample", 500, SPLIT(("6200-01", 450), ("3100-001", None, 450))),
    "blank_none": add(QWS, "Willow water - sample", None, {"mode": "none"}),
    "blank_lined": add(QWS, "Willow power - sample", None, {"mode": "booked", "account": "6200-01"}),
    "wait_nobank": add(QWS, "Willow fence - sample", 500, {"mode": "none"}, account=None),
    "wait_nocode": add(QWS, "Willow gate - sample", 650, {"mode": "none"}, account=None),
}
# Booked to filled with no bank account chosen (as a planned payment's lines are filled, review R37): its booked line alone,
# the bank side waiting; the second then gets a bank account with no account code, so its bank line still waits.
for k, amt in (("wait_nobank", 500), ("wait_nocode", 650)):
    run("INSERT INTO payment_lines (payment_id, entity_id, line_no, account_code, description, debit, credit, role) "
        "VALUES (?, ?, 1, '6200-01', NULL, ?, 0, 'booked')", (P[k], QWS, amt))
run("UPDATE payments SET account_id = ? WHERE id = ?", (SPARE, P["wait_nocode"]))
K = add(QWK, "Kept hedge - sample", 300)


def month(eid):
    return {p["id"]: p for p in j("get", f"/api/month?entity={eid}&month={M}")["payments"]}


got = month(QWS)
flags = {k: (got[pid].get("entry") or {}).get("flag", "missing") for k, pid in P.items()}
check("the server marks a payment with no account lines as none", flags["none"] == "none" and flags["blank_none"] == "none", flags)
check("...one whose lines come to its amount is not marked (booked to one account, or a split)", flags["booked"] is None and flags["split_ok"] is None, flags)
check("...one whose lines come to less than its amount is marked differs", flags["split_less"] == "differs", flags)
check("...one with lines and no amount yet is not marked for its lines", flags["blank_lined"] is None, flags)
check("a Booked to entry waiting for its bank line (no bank account, or one with no code) is not marked",
      flags["wait_nobank"] is None and flags["wait_nocode"] is None
      and [e["kind"] for e in got[P["wait_nobank"]]["entry"]["notes"]][:1] == ["no_bank"]
      and [e["kind"] for e in got[P["wait_nocode"]]["entry"]["notes"]][:1] == ["no_code"], (flags, got[P["wait_nobank"]].get("entry")))
from hrp import acctlines  # noqa: E402
ONE = [{"debit": 500.0, "credit": None, "role": "booked"}]
check("...but one whose bank account has its code and no bank line yet (a filed month's) still differs, as does one whose "
      "booked line isn't the amount", acctlines.flag({"amount": 500.0}, ONE, bank={"code": "3100-001"}) == "differs"
      and acctlines.flag({"amount": 500.0}, ONE, bank=None) is None
      and acctlines.flag({"amount": 600.0}, ONE, bank=None) == "differs")
check("a company kept here has no account lines and no mark", month(QWK)[K].get("entry") is None)

PROBE = r"""
const fs = require("fs"), vm = require("vm"), readline = require("readline");
const [appPath, fxPath] = process.argv.slice(2);
const FX = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const waiting = new Map(); let askN = 0;
readline.createInterface({ input: process.stdin }).on("line", l => { const m = JSON.parse(l); const f = waiting.get(m.id); waiting.delete(m.id); f(m); });
const server = (method, path, body) => new Promise(res => { const id = ++askN; waiting.set(id, res); process.stdout.write("@@REQ " + JSON.stringify({ id, method, path, body }) + "\n"); });
const NET = { busy: 0 };
async function fetch(path, init = {}) {
  const method = init.method || "GET", body = init.body ? JSON.parse(init.body) : null;
  NET.busy++;
  try { const r = await server(method, path, body); return { ok: r.status < 400, status: r.status, json: async () => r.body }; }
  finally { NET.busy--; }
}
const els = {};
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, listeners: {},
  classList: { add() {}, remove() {}, contains() { return false; } }, addEventListener(t, f) { (this.listeners[t] ||= []).push(f); },
  querySelectorAll() { return []; }, querySelector() { return null; }, setAttribute() {}, removeAttribute() {}, focus() {}, remove() {} };
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, querySelectorAll: () => [], getElementById: () => null,
  activeElement: null, addEventListener() {} };
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, CSS: { escape: s => s },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: { print() {} } });
const run = code => vm.runInContext(code, ctx);
const idle = async () => { for (let calm = 0; calm < 4;) { await sleep(15); calm = NET.busy ? 0 : calm + 1; } };
const out = {};
const tryit = async (name, fn) => { try { out[name] = await fn(); } catch (e) { out[name] = { error: String(e && e.stack || e).slice(0, 600) }; } };
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await idle();
  const show = async (entity, params) => {
    run(`state.view = "entity"; state.entity = ${entity}; state.month = "${FX.month}"; state.day = dayKey(); state.reg = null; state.addr = { all: false, id: null, params: ${JSON.stringify(params || {})} }`);
    el("main").innerHTML = ""; await run("render()"); await idle(); return el("main").innerHTML;
  };
  await tryit("all", async () => ({ html: await show(FX.QWS) }));
  await tryit("lines", async () => ({ html: await show(FX.QWS, { tab: "lines" }), tab: run("regTab(state.data)") }));
  await tryit("kept", async () => ({ html: await show(FX.QWK), tab: run("JSON.stringify(regTabs(state.data).map(t => t[0]))") }));
  await tryit("addr", async () => ({ ok: run(`PARAM_RULES.tab("lines", "entity")`), bad: run(`PARAM_RULES.tab("lines", "checklist")`) }));
  process.stdout.write("@@OUT " + JSON.stringify(out) + "\n");
  process.exit(0);
})().catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

fx = tmp / "fixtures.json"
fx.write_text(json.dumps({"QWS": QWS, "QWK": QWK, "month": M}), encoding="utf-8")
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
node = shutil.which("node")
o = None
if not node:
    print("SKIPPED the page checks: Node.js isn't installed")
    raise SystemExit(1 if failures else 0)
proc = subprocess.Popen([node, str(probe), app_bundle(tmp / "app.js"), str(fx)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, text=True, encoding="utf-8")
errors = []
reader = threading.Thread(target=lambda: errors.append(proc.stderr.read()), daemon=True)
reader.start()
watchdog = threading.Timer(240, proc.kill)
watchdog.start()
try:
    for line in proc.stdout:
        if line.startswith("@@REQ "):
            req = json.loads(line[6:])
            kw = {"headers": H}
            if req["body"] is not None:
                kw["json"] = req["body"]
            res = client.open(BASE + req["path"], method=req["method"], **kw)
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


def row(markup, pid):
    m = re.search(rf'<tr class="click[^"]*" id="pay-{pid}"[\s\S]*?</tr>', markup)
    return m[0] if m else ""


page = get("all", "html")
marks = {k: ("No account lines" in row(page, pid), "Lines differ" in row(page, pid)) for k, pid in P.items()}
check("the register marks No account lines on a payment with none", marks["none"] == (True, False) and marks["blank_none"] == (True, False), marks)
check("...Lines differ on one whose lines don't come to its amount", marks["split_less"] == (False, True), marks)
check("...and neither on one whose lines do", marks["booked"] == (False, False) and marks["split_ok"] == (False, False) and marks["blank_lined"] == (False, False), marks)
check("...nor on one whose bank line waits for its bank account or that account's code", marks["wait_nobank"] == (False, False)
      and marks["wait_nocode"] == (False, False), marks)
check("...the marker says what to do on hover and to a screen reader", 'title="This payment has no account lines yet. Open it to book it."' in row(page, P["none"])
      and '<span class="sr-only">: Its account lines don\'t come to the payment\'s amount.' in row(page, P["split_less"]).replace("&#39;", "'"), row(page, P["split_less"])[:600])
tab = re.search(r'<button type="button" role="tab" class="segtab" id="reg-tab-lines"[^>]*>([\s\S]*?)</button>', page)
check("the Account lines to sort tab is offered, with how many it lists", bool(tab) and re.sub(r"<[^>]*>", "", tab[1]).split() == ["Account", "lines", "to", "sort", "3"],
      tab[1] if tab else page[:500])
lined = get("lines", "html")
listed = sorted(int(x) for x in re.findall(r'<tr class="click[^"]*" id="pay-(\d+)"', lined))
check("the tab lists exactly the payments to sort", get("lines", "tab") == "lines" and listed == sorted([P["none"], P["blank_none"], P["split_less"]]),
      (get("lines", "tab"), listed))
check("...and says what it lists", "Account lines to sort: payments with no account lines yet" in lined)
kept = get("kept", "html")
check("a company kept here has no such tab and no marks", json.loads(get("kept", "tab") or "null") == ["all", "unpaid", "attention", "complete"]
      and "No account lines" not in kept and "reg-tab-lines" not in kept, get("kept", "tab"))
check("an address may name the tab on the register only", get("addr", "ok") is True and get("addr", "bad") is False, get("addr"))

shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\nregister_lines_marker_test: all passed")
