"""Removing a document in a filed month is refused (owner's decision, batch 7 A5), on made-up records only.

A document on a payment or a checklist item of a month marked as filed could still be removed, taking it out of the
audit pack filed for that month. Now, for every company (kept in SQL Account or kept here):
1. Removing a payment's document, or a checklist item's, in a filed month is refused: "<Month YYYY> is filed: reopen it
   on the Monthly checklist to remove this document." Nothing changes.
2. Adding a document there still works.
3. Once the month is reopened it can be removed as before.
4. A document of an open month is removed as before.
5. Replacing a document in a filed month (Upload with replaces, which takes the old one off as Remove does) is refused
   too: "<Month YYYY> is filed: reopen it on the Monthly checklist to replace this document. Nothing was uploaded."
   Nothing is stored and the old document stays; once reopened it can be replaced as before (review F2).

Run: .venv\\Scripts\\python -m synthetic_tests.filed_document_remove_test
"""
import io
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-filed-document-remove-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXR", "name": "Example Removal Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-661"}]},
    {"code": "EXT", "name": "Example Kept Here Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-662"}]},
]}), encoding="utf-8")


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    print(f"PASS {name}")


def q(sql, args=()):
    with sqlite3.connect(config.DB_PATH) as r:
        r.row_factory = sqlite3.Row
        return [dict(x) for x in r.execute(sql, args)]


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
PDF = b"%PDF-1.4\n% made-up test file "


def call(method, path, **kw):
    r = getattr(c, method)(BASE + path, headers=H, **kw)
    return r.status_code, r.get_json(silent=True) or {}


def upload(name, **owner):
    s, j = send(name, **owner)
    assert s == 200, (s, j)
    return j["id"]


def send(name, **owner):
    return call("post", "/api/upload", data={"file": (io.BytesIO(PDF + name.encode() + b"\n%%EOF\n"), name), "doc_type": "other",
                                             **{k: str(v) for k, v in owner.items()}}, content_type="multipart/form-data")


def removed(did):
    return q("SELECT removed_at FROM documents WHERE id = ?", (did,))[0]["removed_at"] is not None


for code in ("EXR", "EXT"):
    eid = q("SELECT id FROM entities WHERE code = ?", (code,))[0]["id"]
    for m in ("2026-10", "2026-11"):
        assert call("post", "/api/months/open", json={"entity_id": eid, "month": m})[0] == 200
    s, j = call("post", "/api/payments", json={"entity_id": eid, "month": "2026-10", "description": "Made-up stationery", "amount": 40,
                                               "due_date": "2026-10-14", "category": "other"})
    pid = j["id"]
    nov = call("post", "/api/payments", json={"entity_id": eid, "month": "2026-11", "description": "Made-up courier", "amount": 25,
                                              "due_date": "2026-11-14", "category": "other"})[1]["id"]
    tid = q("SELECT id FROM tasks WHERE entity_id = ? AND month = '2026-10' ORDER BY id LIMIT 1", (eid,))[0]["id"]
    on_pay, on_task = upload("receipt.pdf", payment_id=pid), upload("checklist.pdf", task_id=tid)
    on_nov = upload("courier.pdf", payment_id=nov)
    assert call("post", "/api/months/close", json={"entity_id": eid, "month": "2026-10", "closed": True})[0] == 200

    # ---------- 1. refused in the filed month ----------
    WORDS = "October 2026 is filed: reopen it on the Monthly checklist to remove this document."
    s, j = call("post", f"/api/documents/{on_pay}/remove", json={})
    check(f"{code}: removing a payment's document in the filed month is refused", s == 409 and j.get("error") == WORDS, (s, j))
    s, j = call("post", f"/api/documents/{on_task}/remove", json={})
    check(f"{code}: ...and a checklist item's", s == 409 and j.get("error") == WORDS, (s, j))
    check(f"{code}: ...and nothing changed", not removed(on_pay) and not removed(on_task))

    # ---------- 5. replacing is refused too ----------
    count = len(q("SELECT id FROM documents"))
    s, j = send("replacement.pdf", payment_id=pid, replaces=on_pay)
    check(f"{code}: replacing a payment's document in the filed month is refused", s == 409 and j.get("error") ==
          "October 2026 is filed: reopen it on the Monthly checklist to replace this document. Nothing was uploaded.", (s, j))
    s, j = send("replacement.pdf", task_id=tid, replaces=on_task)
    check(f"{code}: ...and a checklist item's", s == 409, (s, j))
    old = q("SELECT replaced_by, removed_at FROM documents WHERE id IN (?, ?)", (on_pay, on_task))
    check(f"{code}: ...and nothing was stored or taken off", len(q("SELECT id FROM documents")) == count
          and all(r == {"replaced_by": None, "removed_at": None} for r in old), old)

    # ---------- 2. adding still works ----------
    check(f"{code}: a document can still be added in the filed month", upload("second.pdf", payment_id=pid) > 0)

    # ---------- 4. an open month ----------
    s, j = call("post", f"/api/documents/{on_nov}/remove", json={})
    check(f"{code}: a document of an open month is removed as before", s == 200 and removed(on_nov), (s, j))

    # ---------- 3. reopened ----------
    assert call("post", "/api/months/close", json={"entity_id": eid, "month": "2026-10", "closed": False})[0] == 200
    s1 = call("post", f"/api/documents/{on_pay}/remove", json={})[0]
    s2 = call("post", f"/api/documents/{on_task}/remove", json={})[0]
    check(f"{code}: once reopened, both are removed as before", s1 == s2 == 200 and removed(on_pay) and removed(on_task), (s1, s2))
    extra = upload("extra.pdf", payment_id=pid)
    s, j = send("replacement.pdf", payment_id=pid, replaces=extra)
    check(f"{code}: ...and a document can be replaced as before", s == 200
          and q("SELECT replaced_by FROM documents WHERE id = ?", (extra,))[0]["replaced_by"] == j.get("id"), (s, j))
print("All filed document removal checks passed.")
