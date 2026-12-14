"""Our own PV and OR numbers in the audit pack (review R36), on made-up records only, for both kinds of company:
  - each payment's row in the pack's index says "Our no. PV2612-004" (or OR for money in), and "Our no.: no number"
    for a payment with none (every payment of a company kept here);
  - the pack has a page "Our voucher numbers" listing the month's own numbers in order, PV then OR, a cancelled number
    marked cancelled with why and what the payment was, so a gap in the count is explained; it is in the pack's outline;
  - a company kept here gets the page too, saying its payments get no number of ours.

Run: .venv\\Scripts\\python -m synthetic_tests.audit_pack_numbers_test
"""
import json
import os
import re
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-audit-pack-numbers-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8769}), encoding="utf-8")  # never the live app's port

from pypdf import PdfReader  # noqa: E402

from hrp import auditpack, config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QNS", "name": "Quillnest Sql Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-774"}]},
    {"code": "QNH", "name": "Quillnest Here Trading", "uses_sql": False, "accounts": [{"label": "Current", "bank": "Sample Bank", "number": "000-775"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:1200])


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def j(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    out = r.get_json(silent=True) or {}
    assert r.status_code == 200, (method, path, r.status_code, out)
    return out


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


meta = j("get", "/api/meta")
ENT = {e["code"]: e for e in meta["entities"]}
M = db.current_cycle()
YYMM = M[2:4] + M[5:7]


def add(code, desc, amount, direction="out"):
    e = ENT[code]
    return j("post", "/api/payments", json={"entity_id": e["id"], "month": M, "description": desc, "amount": amount,
                                            "category": "receipt" if direction == "in" else "utility", "direction": direction,
                                            "account_id": e["accounts"][0]["id"], "due_date": f"{M}-10"})["id"]


def pack(code):
    con = db.connect()
    try:
        ent = con.execute("SELECT * FROM entities WHERE code = ?", (code,)).fetchone()
        path = auditpack.build(con, ent, M)
    finally:
        con.close()
    reader = PdfReader(str(path))
    pages = [" ".join((pg.extract_text() or "").split()) for pg in reader.pages]
    return pages, [o.title for o in reader.outline if not isinstance(o, list)]


for code in ("QNS", "QNH"):
    j("post", "/api/months/open", json={"entity_id": ENT[code]["id"], "month": M})

lamp = add("QNS", "Made-up lamp oil", 120)
gone = add("QNS", "Made-up hay bales", 80)
rope = add("QNS", "Made-up rope", 45)
fee = add("QNS", "Made-up stall fee received", 300, "in")
j("delete", f"/api/payments/{gone}")
nos = {r["payment_id"]: r["voucher_no"] for r in q("SELECT payment_id, voucher_no FROM voucher_numbers WHERE cancelled_at IS NULL")}
check("the made-up payments of the company kept in SQL Account have numbers of ours",
      nos.get(lamp) == f"PV{YYMM}-001" and nos.get(rope) == f"PV{YYMM}-003" and nos.get(fee) == f"OR{YYMM}-001", nos)

pages, outline = pack("QNS")
index = " ".join(pages[:1])
check("each payment's row in the index gives its own number",
      f"Our no. PV{YYMM}-001" in index and f"Our no. PV{YYMM}-003" in index and f"Our no. OR{YYMM}-001" in index, index[:1500])
check("...next to the payment it is for", re.search(rf"Made-up lamp oil \(MYR 120\.00\) Our no\. PV{YYMM}-001", index), index[:1500])
check("the pack's outline has the page of our numbers", auditpack.NUMBERS_PAGE in outline, outline)
page = next((p for p in pages if "Our voucher numbers" in p and "Every number of ours" in p), "")
check("the page lists the month's numbers in order, PV then OR",
      0 <= page.find(f"PV{YYMM}-001") < page.find(f"PV{YYMM}-002") < page.find(f"PV{YYMM}-003") < page.find(f"OR{YYMM}-001"), page)
check("...the cancelled number marked cancelled, with what the payment was, so the gap is explained",
      re.search(rf"PV{YYMM}-002 .*?Cancelled on .*?\(was Made-up hay bales, RM 80\.00\)", page), page)
check("...the others with their payment and amount", f"Made-up lamp oil, RM 120.00" in page and "Made-up stall fee received, RM 300.00" in page, page)

add("QNH", "Made-up firewood", 60)
pages, outline = pack("QNH")
check("a payment with no number of ours (a company kept here) says 'no number' on its row",
      "Made-up firewood (MYR 60.00) Our no.: no number" in pages[0], pages[0][:1500])
page = next((p for p in pages if "Our voucher numbers" in p), "")
check("...and the page of our numbers says its payments get none", "its payments get no number of ours" in page
      and auditpack.NUMBERS_PAGE in outline, page)

print()
if failures:
    print(f"{len(failures)} FAILED")
    raise SystemExit(1)
print("All passed.")
