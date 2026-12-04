"""Move setup carries the statutory kinds that don't apply to a company (update 46), on made-up records only.

A made-up company marks HRDF as not registered and zakat as not used, its zakat account stopped first; another company
marks nothing. Setup's full export (Move setup) names the marked kinds on the company as a list, and leaves the key out
for the other. A new install of its own (a child process with a fresh records folder) imports the file: the company
keeps both marks, the stopped zakat account comes in stopped (taken, not refused as if it were in use), and the other
company has every kind applying. A file marking a kind that can't be marked (EPF) is refused, and so is one that marks
zakat while its zakat account is in use. Every company and account is invented.

Run: .venv\\Scripts\\python -m synthetic_tests.statutory_off_move_test
"""
import copy
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

CHILD = len(sys.argv) > 2 and sys.argv[1] == "--import"
tmp = Path(tempfile.mkdtemp(prefix="hrp-statutory-off-move-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(method, path, **kw):
    return getattr(c, method)(BASE + path, headers=H, **kw)


def q(sql, args=()):
    with sqlite3.connect(config.DB_PATH) as r:
        r.row_factory = sqlite3.Row
        return [dict(x) for x in r.execute(sql, args)]


if CHILD:  # a new install of its own: tries the refused files as previews, imports the file, says what it holds
    db.init()
    data = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    out = {}
    for name, f in json.loads(Path(sys.argv[4]).read_text(encoding="utf-8")).items():
        r = call("post", "/api/setup/import", json={"setup": f, "preview": True})
        out[name] = {"status": r.status_code, "answer": r.get_json()}
    r = call("post", "/api/setup/import", json={"setup": data, "reason": "test: move setup"})
    out["import"] = {"status": r.status_code, "answer": r.get_json()}
    out["entities"] = q("SELECT code, statutory_off FROM entities ORDER BY code")
    out["statutory"] = q("SELECT e.code, s.kind, s.payable_code, s.active FROM statutory_accounts s JOIN entities e ON e.id = s.entity_id "
                         "ORDER BY e.code, s.kind")
    Path(sys.argv[3]).write_text(json.dumps(out), encoding="utf-8")
    raise SystemExit(0)

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QMA", "name": "Quillmoor Marigold Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-581"}]},
    {"code": "QMB", "name": "Quillmoor Myrtle Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-582"}]},
]}), encoding="utf-8")
passed = []


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    passed.append(name)
    print(f"PASS {name}")


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:800])
    return r.get_json()


db.init()
QMA, QMB = (q("SELECT id FROM entities WHERE code = ?", (x,))[0]["id"] for x in ("QMA", "QMB"))
con = db.connect()
con.arm("user", "test: the chart")
for e in (QMA, QMB):
    for code, name, typ in (("420-1001", "EPF - PAYABLE", "liability"), ("420-1006", "ZAKAT PAYABLE", "liability"),
                            ("900-E001", "EPF - EMPLOYER", "expense")):
        con.execute("INSERT INTO gl_accounts (entity_id, code, name, type) VALUES (?, ?, ?, ?)", (e, code, name, typ))
con.commit()
con.disarm()
con.close()
for e in (QMA, QMB):
    j("post", "/api/setup/statutory_accounts", json={"entity_id": e, "fields": {"kind": "epf", "label": "EPF (KWSP)", "payable_code": "420-1001",
                                                                                "employer_code": "900-E001"}})
zid = j("post", "/api/setup/statutory_accounts", json={"entity_id": QMA, "fields": {"kind": "zakat", "label": "Zakat", "payable_code": "420-1006"}})["id"]
j("post", f"/api/setup/statutory_accounts/{zid}/stop", json={"reason": "test: no zakat deducted"})
j("post", "/api/statutory/applies", json={"entity_id": QMA, "not_applying": ["hrdf", "zakat"], "reason": "test: neither applies"})

r = call("get", "/api/setup/export?what=full")
check("Move setup's file is made", r.status_code == 200, r.data[:300])
data = json.loads(r.data)
ents = {e["code"]: e for e in data["entities"]}
check("the file names the kinds that don't apply on the company, as a list", ents["QMA"].get("statutory_off") == ["zakat", "hrdf"], ents["QMA"])
check("...and leaves the key out for a company where every kind applies", "statutory_off" not in ents["QMB"], ents["QMB"])
check("...with the stopped zakat account in it, stopped",
      [(s["company"], s["kind"], s["active"]) for s in data["statutory_accounts"] if s["kind"] == "zakat"] == [("QMA", "zakat", 0)],
      data["statutory_accounts"])

bad_kind = copy.deepcopy(data)
next(e for e in bad_kind["entities"] if e["code"] == "QMB")["statutory_off"] = ["epf"]
in_use = copy.deepcopy(data)
next(s for s in in_use["statutory_accounts"] if s["kind"] == "zakat")["active"] = 1
src, out, bad = tmp / "setup.json", tmp / "held.json", tmp / "bad.json"
src.write_text(json.dumps(data), encoding="utf-8")
bad.write_text(json.dumps({"bad_kind": bad_kind, "in_use": in_use}), encoding="utf-8")
env = {k: v for k, v in os.environ.items() if k != "HRP_PORT"}
env["HRP_DATA_DIR"] = tempfile.mkdtemp(prefix="hrp-statutory-off-move-child-")
res = subprocess.run([sys.executable, "-m", "synthetic_tests.statutory_off_move_test", "--import", str(src), str(out), str(bad)],
                     cwd=str(Path(__file__).resolve().parents[1]), env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
check("a new install imports the file", res.returncode == 0 and out.exists(), res.stderr[-1500:])
held = json.loads(out.read_text(encoding="utf-8"))
check("...all of it", held["import"]["status"] == 200, held["import"])
check("the company keeps both kinds marked; the other has every kind applying",
      held["entities"] == [{"code": "QMA", "statutory_off": "zakat,hrdf"}, {"code": "QMB", "statutory_off": None}], held["entities"])
check("the stopped zakat account comes in stopped, not refused as if it were in use",
      {(s["code"], s["kind"]): s["active"] for s in held["statutory"]} == {("QMA", "epf"): 1, ("QMA", "zakat"): 0, ("QMB", "epf"): 1},
      held["statutory"])
check("a file marking a kind that can't be marked is refused, saying which",
      held["bad_kind"]["status"] == 400 and "only hrdf or zakat can be marked, not epf" in held["bad_kind"]["answer"]["error"], held["bad_kind"])
check("a file marking zakat with its zakat account in use is refused",
      held["in_use"]["status"] == 409 and "deducting no zakat" in held["in_use"]["answer"]["error"], held["in_use"])

readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "statutory_off_move_test" in readme)
print(f"\n{len(passed)} passed")
