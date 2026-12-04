"""Slice 9b, on made-up records only: the Audit pack page's new server side. Before you print counts the document files
a pack would hold (for the build's progress line); a pack that can't be built says which payment holds the file that
stopped it (the result's Open link) and leaves no pack event; the auditor package names each file it left out; the books
pages panel reads what the three books pages would say now, a company kept here worded as every screen words it.

Run: .venv\\Scripts\\python -m synthetic_tests.audit_pack_extras_test
"""
import io
import json
import os
import sqlite3
import stat
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-audit-pack-extras-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import auditpack, config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from hrp.docstore import path_of  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QMH", "name": "Quillmoor Holdings Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-510"}]},
    {"code": "QMK", "name": "Quillmoor Kitchens Sdn Bhd", "uses_sql": False,
     "accounts": [{"label": "Current", "bank": "Sample Bank", "number": "000-520"}]},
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


def call(method, path, **kw):
    return getattr(client, method)(BASE + path, headers=H, **kw)


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:300])
    return r.get_json()


def a_pdf(text):
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "", 12)
    pdf.cell(0, 10, text)
    return bytes(pdf.output())


def upload(pid, name):
    return j("post", "/api/upload", data={"file": (io.BytesIO(a_pdf(name)), name), "doc_type": "invoice", "payment_id": str(pid)},
             content_type="multipart/form-data")["id"]


for e in (1, 2):
    j("post", "/api/months/open", json={"entity_id": e, "month": "2026-10", "auto": True})
lamps = j("post", "/api/payments", json={"entity_id": 1, "month": "2026-10", "description": "Desk lamps - sample", "amount": 80})["id"]
chairs = j("post", "/api/payments", json={"entity_id": 1, "month": "2026-10", "description": "Chairs - sample", "amount": 300})["id"]
upload(lamps, "lamp-invoice.pdf")
upload(lamps, "lamp-receipt.pdf")
broken = upload(chairs, "chair-invoice.pdf")

# ---------- how many document files a pack would hold ----------
r = j("get", "/api/audit-readiness?entity_id=1&month=2026-10")
check("Before you print counts the document files a pack built now would hold", r["documents"] == 3, r["documents"])

# ---------- a pack that can't be built says where to fix it ----------
real_pages = auditpack._pages


def one_fails(d):
    if d["id"] == broken:
        return [object()], None  # reads, then can't be added to the PDF
    return real_pages(d)


auditpack._pages = one_fails
events = len(q("SELECT id FROM audit_row WHERE tbl = 'pack'"))
r = call("post", "/api/audit-pack", json={"entity_id": 1, "month": "2026-10"})
body = r.get_json()
check("a pack that can't be built is refused in words that name the file",
      r.status_code == 400 and "'chair-invoice.pdf'" in body["error"], body)
check("and says where it is fixed: the payment that holds the file, by id and title",
      body.get("fix") == "payment" and body.get("id") == chairs and body.get("title") == "Chairs - sample", body)
check("and records no pack in the audit trail", len(q("SELECT id FROM audit_row WHERE tbl = 'pack'")) == events)
r = call("post", "/api/auditor-export", json={"entity_id": 1, "month": "2026-10"})
check("the auditor package says the same when its fresh pack can't be built",
      r.status_code == 400 and r.get_json().get("id") == chairs, r.get_json())
auditpack._pages = real_pages

# ---------- the auditor package names each file it left out ----------
d = q("SELECT * FROM documents WHERE id = ?", (broken,))[0]
os.chmod(path_of(d), stat.S_IWRITE)  # a stored file is read-only
path_of(d).unlink()
out = j("post", "/api/auditor-export", json={"entity_id": 1, "month": "2026-10"})
check("the auditor package counts and names the file it left out, with what it belongs to",
      out["left_out"] == 1 and len(out["left_out_files"]) == 1
      and out["left_out_files"][0].startswith("chair-invoice.pdf (Payment: Chairs - sample"), out)
check("and names the fresh pack it built", out["pack"].startswith("Audit pack QMH 2026-10") and out["pack_url"], out)
ev = json.loads(q("SELECT after FROM audit_row WHERE tbl = 'pack' ORDER BY id DESC LIMIT 1")[0]["after"])
check("the names stay out of the pack's trail event", "left_out_files" not in ev and "pack_path" not in ev, sorted(ev))

# ---------- the books pages panel ----------
b = j("get", "/api/audit-pack/books?entity_id=1&month=2026-10")
check("the books panel reads the three books pages in the pack's order",
      b["pages"] == list(auditpack.BOOKS_PAGES) and {"sql_books", "statutory", "trial_balance"} <= set(b) and b["kept_here"] is False, b)
check("for a company in SQL, no trial balance fetched yet says what to fetch",
      b["trial_balance"]["outcome"] == "skipped" and "Fetch SQL's Trial Balance" in b["trial_balance"]["text"], b["trial_balance"])
k = j("get", "/api/audit-pack/books?entity_id=2&month=2026-10")
check("a company kept here is named as every screen names it, Kept here",
      k["kept_here"] is True and "Kept here, not in SQL Account" in k["sql_books"]["text"]
      and "Kept here, not in SQL Account" in k["trial_balance"]["text"], k)
writes = len(q("SELECT id FROM audit_tx"))
j("get", "/api/audit-pack/books?entity_id=2&month=2026-10")
check("reading the books panel writes nothing", len(q("SELECT id FROM audit_tx")) == writes)

print(f"\n{len(passed)} passed")
