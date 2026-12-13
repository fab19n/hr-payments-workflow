"""A payment's bank line left on an old account code is put right by Save (review R23), on made-up records only.

After a bank account's code is changed in Setup, a payment booked earlier keeps its bank line on the old code; Save said
"Nothing has changed", as the dialog only compared what was typed. Now:
1. the payment dialog says the bank account's code has changed and that Save makes the bank's line again on the new one;
2. Save sends the account lines though nothing was typed (the page script run in Node on the real routes' replies);
3. the server, sent them, makes the bank's line again on the new code;
4. a payment whose bank line is on its bank account's code sends nothing for its lines, as before;
5. choosing another bank account in the dialog (whose code differs) is not said as a changed code: the dialog says the
   bank's line moves to that account's code when saved, and the lines aren't sent for it (review R23 follow-up).

Run: .venv\\Scripts\\python -m synthetic_tests.bank_code_resave_test
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-bank-code-resave-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8772}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QBR", "name": "Quillbank Rowan Sdn Bhd", "uses_sql": True, "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-791"},
                                                                                {"label": "Spare", "bank": "Sample Bank", "number": "000-792"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:1200].encode("ascii", "backslashreplace").decode())


def run(sql, args=()):
    con = db.connect()
    con.arm("user", "test: made-up records")
    con.execute(sql, args)
    con.commit()
    con.close()


def q(sql, args=()):
    con = db.connect()
    got = [dict(r) for r in con.execute(sql, args)]
    con.close()
    return got


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def j(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == 200, (method, path, r.status_code, r.data[:600])
    return r.get_json()


EID = q("SELECT id FROM entities WHERE code = 'QBR'")[0]["id"]
MAIN = q("SELECT id FROM accounts WHERE entity_id = ? AND label = 'Main'", (EID,))[0]["id"]
SPARE = q("SELECT id FROM accounts WHERE entity_id = ? AND label = 'Spare'", (EID,))[0]["id"]
for code, name in (("B100", "Made-up Bank old"), ("B200", "Made-up Bank new"), ("B300", "Made-up Bank spare"), ("E100", "Made-up Hall hire")):
    run("INSERT INTO gl_accounts (entity_id, code, name, active) VALUES (?, ?, ?, 1)", (EID, code, name))
run("UPDATE accounts SET gl_code = 'B100' WHERE id = ?", (MAIN,))
run("UPDATE accounts SET gl_code = 'B300' WHERE id = ?", (SPARE,))
M = db.current_cycle()
j("post", "/api/months/open", json={"entity_id": EID, "month": M})
BOOKED = {"mode": "booked", "account": "E100", "description": None}
pid = j("post", "/api/payments", json={"entity_id": EID, "month": M, "description": "Made-up hall hire", "category": "other", "direction": "out",
                                       "due_date": f"{M}-20", "amount": 640, "account_id": MAIN, "entry": BOOKED})["id"]
same = j("post", "/api/payments", json={"entity_id": EID, "month": M, "description": "Made-up hall cleaning", "category": "other", "direction": "out",
                                        "due_date": f"{M}-21", "amount": 90, "account_id": MAIN, "entry": BOOKED})["id"]
codes = lambda p: [r["account_code"] for r in q("SELECT account_code FROM payment_lines WHERE payment_id = ? ORDER BY line_no", (p,))]  # noqa: E731
check("the payment is booked to E100 against the bank's B100", codes(pid) == ["E100", "B100"], codes(pid))
j("patch", f"/api/setup/accounts/{MAIN}", json={"fields": {"gl_code": "B200"}})
check("the bank account's code is changed to B200 in Setup; the payment's bank line stays on B100", codes(pid) == ["E100", "B100"], codes(pid))
# the second payment booked again on the new code by hand, so its lines are as its bank account's code now
j("patch", f"/api/payments/{same}", json={"entry": BOOKED})
check("(a payment saved again since is on B200)", codes(same) == ["E100", "B200"], codes(same))

# ---------- the page, in Node on the real routes' replies ----------
fx = tmp / "fixture.json"
fx.write_text(json.dumps({"eid": EID, "month": M, "pay": pid, "same": same, "spare": SPARE, "routes": {
    "/api/meta": j("get", "/api/meta"), f"/api/month?entity={EID}&month={M}": j("get", f"/api/month?entity={EID}&month={M}"),
    f"/api/next?entity_id={EID}": j("get", f"/api/next?entity_id={EID}"), f"/api/entry/chart?entity={EID}": j("get", f"/api/entry/chart?entity={EID}")}}),
    encoding="utf-8")
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const els = {}, posts = [];
const el = id => els[id] ||= { id, innerHTML: "", value: "", checked: false, hidden: id === "drawer", textContent: "", dataset: {}, classList: { add() {}, remove() {}, toggle() {} },
  setAttribute() {}, getAttribute() { return null; }, focus() {}, scrollIntoView() {}, remove() { delete els[id]; }, querySelectorAll() { return []; },
  querySelector() { return null; }, addEventListener() {}, contains() { return false; }, validity: { valid: true } };
const listeners = {};
const document = { querySelector: s => /^#[\w-]+$/.test(s) ? el(s.slice(1)) : null, addEventListener(k, f) { (listeners[k] ||= []).push(f); }, activeElement: null,
  getElementById: id => els[id] || null };
async function fetch(path, init = {}) {
  if (init.method && init.method !== "GET") { posts.push([path, JSON.parse(init.body)]); return { ok: true, status: 200, json: async () => ({ ok: true }) }; }
  const r = fx.routes[path];
  if (r === undefined) return { ok: false, status: 404, json: async () => ({ error: "not stubbed: " + path }) };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(r)) };
}
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, Date,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: {} });
const run = code => vm.runInContext(code, ctx);
const pause = () => new Promise(r => setTimeout(r, 400));
const out = {};
const month = fx.routes[`/api/month?entity=${fx.eid}&month=${fx.month}`];
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await pause();
  run(`state.view = "entity"; state.entity = ${fx.eid}; state.month = "${fx.month}"; state.day = dayKey(); state.addr = { all: false, id: null, params: {} }; state.reg = null`);
  await run("render()");
  for (const [k, id] of [["stale", fx.pay], ["same", fx.same]]) {
    run(`openPayment(${id})`); await pause();
    out[k + "En"] = el("pd-en").innerHTML; out[k + "Dirty"] = run("enDirty()"); out[k + "Stale"] = run("typeof enBankStale === \"function\" ? enBankStale() : false");
    el("pf-amount").value = String(month.payments.find(p => p.id === id).amount);
    await run("paySave()");
    out[k + "Sent"] = posts.filter(p => p[0] === `/api/payments/${id}`).map(p => p[1]);
    await run("closeDrawer(true)");
  }
  // 5. another bank account chosen in the dialog: a switch, not a changed code
  for (const [k, id] of [["switchStale", fx.pay], ["switchSame", fx.same]]) {
    run(`openPayment(${id})`); await pause();
    const sel = el("pf-acct"); sel.tagName = "SELECT"; sel.value = String(fx.spare);
    out[k + "Sum"] = run(`enSum(enCtx("pd"))`); out[k + "Stale"] = run("enBankStale()");
    delete sel.tagName; sel.value = "";
    await run("closeDrawer(true)");
  }
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
node = shutil.which("node")
check("Node.js is there to run the page", node is not None)
res = subprocess.run([node, str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True, encoding="utf-8", timeout=120)
o = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
check("the page script ran", o is not None, res.stderr[-1200:])
if o:
    check("1. the dialog shows the bank's line on the new code B200", "B200 · Made-up Bank new" in o["staleEn"], o["staleEn"][:1500])
    check("...and says the code changed and Save makes the bank's line again on it",
          "Main&#39;s account code has changed to B200 · Made-up Bank new" in o["staleEn"].replace("'", "&#39;")
          and "Save makes the bank&#39;s line again on the new code" in o["staleEn"].replace("'", "&#39;"), o["staleEn"][-1500:])
    check("...though nothing was typed (no change of its own)", o["staleDirty"] is False and o["staleStale"] is True)
    check("2. Save sends the account lines, Booked to E100", len(o["staleSent"]) == 1 and o["staleSent"][0].get("entry", {}).get("mode") == "booked"
          and o["staleSent"][0]["entry"].get("account") == "E100", o["staleSent"])
    check("4. a payment whose bank line is on its bank's code says nothing of it and sends no lines",
          "has changed to" not in o["sameEn"] and o["sameStale"] is False and not any("entry" in x for x in o["sameSent"]), (o["sameSent"], o["sameEn"][-600:]))
    for k, was in (("switchStale", "B100 · Made-up Bank old"), ("switchSame", "B200 · Made-up Bank new")):
        txt = o[k + "Sum"].replace("&#39;", "'")
        check(f"5. ({k}) another bank account chosen is not said to have had its code changed",
              "has changed to" not in txt and o[k + "Stale"] is False, txt[-1200:])
        check(f"...the dialog says the bank's line moves from {was.split(' ')[0]} to the chosen account's code when saved",
              f"The bank's line is on {was} and will move to B300 · Made-up Bank spare (Spare's code) when you save." in txt, txt[-1200:])
    if o["staleSent"]:
        j("patch", f"/api/payments/{pid}", json=o["staleSent"][0])
        check("3. the server, sent them, makes the bank's line again on B200", codes(pid) == ["E100", "B200"], codes(pid))

j("patch", f"/api/payments/{same}", json={"account_id": SPARE})
check("5. ...and saving the other bank account does move the bank's line to its code, as the dialog says", codes(same) == ["E100", "B300"], codes(same))

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "bank_code_resave_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
