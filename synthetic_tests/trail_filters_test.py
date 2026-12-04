"""Slice 9b, on made-up records only: the audit trail page's new server side. The Record filter's kinds (rec), each a
group of tables and logged reads, Payroll checks and Months among them; the names of those kinds for the page; when the
last full check was run; and who added each activity log line.

Run: .venv\\Scripts\\python -m synthetic_tests.trail_filters_test
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-trail-filters-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import auditread, config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QMH", "name": "Quillmoor Holdings Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-310"}]},
    {"code": "QMT", "name": "Quillmoor Trading Sdn Bhd", "accounts": [{"label": "Current", "bank": "Sample Bank", "number": "000-320"}]},
]}), encoding="utf-8")
db.init()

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


client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def j(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:300])
    return r.get_json()


def ids(rec, **more):
    args = "&".join([f"rec={rec}"] + [f"{k}={v}" for k, v in more.items()])
    return j("get", f"/api/audit?{args}")["entries"]


# ---------- some made-up work ----------
j("post", "/api/months/open", json={"entity_id": 1, "month": "2026-10", "auto": True})
pid = j("post", "/api/payments", json={"entity_id": 1, "month": "2026-10", "description": "Desk lamps - sample", "amount": 80})["id"]
j("patch", f"/api/payments/{pid}", json={"notes": "Two lamps"})
j("post", "/api/months/close", json={"entity_id": 1, "month": "2026-10", "closed": True})

# ---------- the Record filter's kinds ----------
page = j("get", "/api/audit")
recs = page["labels"]["records"]
check("the page gets the Record filter's kinds in order, with Payroll checks and Months among them",
      [k for k, _ in recs] == list(auditread.RECORD_GROUPS) and ["payroll", "Payroll checks"] in recs and ["month", "Months"] in recs,
      recs)
pays = ids("payment")
check("Payments finds the entries that changed a payment, and only those",
      pays and all("payments" in e["counts"] for e in pays), [e["counts"] for e in pays])
months = ids("month")
check("Months finds the month opened and the month filed", len(months) >= 2 and all("months" in e["counts"] for e in months)
      and any("filed" in e["headline"].lower() or "closed" in e["headline"].lower() for e in months),
      [e["headline"] for e in months])
check("a kind takes in every table of its group: Bank lines and Setup", ids("setup") and all(
    set(e["counts"]) & set(auditread.RECORD_GROUPS[k][1]) for k in ("bank", "setup") for e in ids(k)))
mixed = ids("payment", entity_id=2)
check("the Record filter combines with the others (no payment entry for the second company)", mixed == [], mixed)
r = client.get(BASE + "/api/audit?rec=nonsense", headers=H)
check("an unknown kind is refused in words", r.status_code == 400 and "kind of record" in r.get_json()["error"])
xr = client.get(BASE + "/api/audit/export.xlsx?rec=payment", headers=H)
check("the Excel export takes the Record filter", xr.status_code == 200 and xr.data[:2] == b"PK", xr.status_code)
read = ids("audit")
check("Audit trail finds the export of the trail, a logged read", any(e["counts"].get("read") for e in read),
      [e["headline"] for e in read])
check("a logged read is found only under its own kind: not under Payroll checks or Payments",
      not any(e["counts"].get("read") for e in ids("payroll") + ids("payment")))
check("Packs, backups and exports finds no payment entry", all("payments" not in e["counts"] for e in ids("files")))

# ---------- when the last full check ran ----------
st = j("get", "/api/audit/status")
check("no full check yet", st["last_full_check"] is None, st.get("last_full_check"))
j("post", "/api/audit/check")
st = j("get", "/api/audit/status")
check("after a full check the status says when it ran", st["last_full_check"] and st["last_full_check"]["at"][:2] == "20"
      and "T" in st["last_full_check"]["at"], st["last_full_check"])

# ---------- who added each activity line ----------
act = j("get", "/api/activity")
actor = q("SELECT actor FROM audit_tx ORDER BY id DESC LIMIT 1")[0]["actor"]
check("each activity line says who added it, as the trail entry that added it names them",
      act and all("who" in a for a in act) and any(a["who"] == actor for a in act), act[:3])

# ---------- the trail opened on an entry: the Excel export starts there, as the list does ----------
import io  # noqa: E402

from openpyxl import load_workbook  # noqa: E402

for _ in range(3):
    j("post", "/api/audit/check")
every = [e["id"] for e in j("get", "/api/audit")["entries"]]
at = every[2]
listed = [e["id"] for e in j("get", f"/api/audit?before_id={at + 1}")["entries"]]
xr = client.get(BASE + f"/api/audit/export.xlsx?before_id={at + 1}", headers=H)
sheet = load_workbook(io.BytesIO(xr.data)).active
head = [c.value for c in next(sheet.iter_rows(min_row=1, max_row=1))]
col = next(i for i, v in enumerate(head) if v and "entry" in str(v).lower())
exported = sorted({r[col] for r in sheet.iter_rows(min_row=2, values_only=True) if isinstance(r[col], int)}, reverse=True)
check("opened on an entry, the export holds that entry and older ones, the same as the list, never a newer one",
      listed and listed[0] == at and exported == sorted(listed, reverse=True) and max(exported) == at, (at, listed[:5], exported[:5], head))

print(f"\n{len(passed)} passed")
