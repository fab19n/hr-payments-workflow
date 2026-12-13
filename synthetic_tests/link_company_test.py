"""A bank line or an SQL voucher is linked only to a payment of the same company (review R21), on made-up records only,
through the real routes. A page left open across a company switch could send another company's payment:
  - linking a bank line to another company's payment is refused ("That payment belongs to another company: reload the
    page."), and so is a payment of the same company paid from another bank account; the line and the payment are as
    they were; one of the same account, or with no account, is still linked;
  - linking an SQL voucher to another company's payment is refused the same way, and nothing changes; the same company's
    is still linked.

Run: .venv\\Scripts\\python -m synthetic_tests.link_company_test
"""
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-link-company-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8770}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QLA", "name": "Quilllink Alder Sdn Bhd", "uses_sql": False, "accounts": [
        {"label": "Alder daily", "bank": "Sample Bank", "number": "000-781"}, {"label": "Alder spare", "bank": "Sample Bank", "number": "000-782"}]},
    {"code": "QLB", "name": "Quilllink Birch Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Birch daily", "bank": "Sample Bank", "number": "000-783"}]},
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
assert config.SETTINGS["port"] != 8626


def call(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    return r.status_code, (r.get_json(silent=True) or {})


def j(method, path, **kw):
    code, out = call(method, path, **kw)
    assert code == 200, (method, path, code, out)
    return out


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


meta = j("get", "/api/meta")
E = {e["code"]: e for e in meta["entities"]}
A, B = E["QLA"]["id"], E["QLB"]["id"]
A_MAIN, A_SPARE = E["QLA"]["accounts"][0]["id"], E["QLA"]["accounts"][1]["id"]
B_MAIN = E["QLB"]["accounts"][0]["id"]
M = db.current_cycle()
for eid in (A, B):
    j("post", "/api/months/open", json={"entity_id": eid, "month": M})


def write(fn):
    con = db.connect()
    con.arm("user", "test: made-up bank and SQL records")
    out = fn(con)
    con.commit()
    con.close()
    return out


def add(eid, acct, desc, amount):
    return j("post", "/api/payments", json={"entity_id": eid, "month": M, "description": desc, "category": "utility", "amount": amount,
                                            "account_id": acct, "due_date": f"{M}-20"})["id"]


def pay(pid):
    return q("SELECT entity_id, account_id, paid_date, paid_source, sql_ref, amount FROM payments WHERE id = ?", (pid,))[0]


def bank_line(con):
    sid = con.execute("INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok) VALUES (?, ?, 1000, 700, ?, 1)",
                      (A_MAIN, M, db.now())).lastrowid
    return [con.execute("""INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance)
                           VALUES (?, ?, ?, ?, ?, ?)""", (sid, n, f"{M}-11", f"Made-up transfer {n}", -100, 1000 - 100 * n)).lastrowid
            for n in (1, 2, 3)]


def line(lid):
    return q("SELECT payment_id, status, note, undone_payment_id FROM statement_lines WHERE id = ?", (lid,))[0]


L1, L2, L3 = write(bank_line)
theirs = add(B, B_MAIN, "Made-up Birch bill", 100)
spare = add(A, A_SPARE, "Made-up Alder bill on the spare account", 100)
ours = add(A, A_MAIN, "Made-up Alder bill", 100)
none_ = add(A, None, "Made-up Alder bill on no account", 100)

# ---------- a bank line ----------
before_line, before_pay = line(L1), pay(theirs)
code, out = call("post", f"/api/statement-lines/{L1}", json={"payment_id": theirs})
check("linking a bank line to another company's payment is refused", code == 400, (code, out))
check("...saying so in plain words", out.get("error") == "That payment belongs to another company: reload the page.", out)
check("...and neither the line nor the payment changes", line(L1) == before_line and pay(theirs) == before_pay, (line(L1), pay(theirs)))
code, out = call("post", f"/api/statement-lines/{L1}", json={"payment_ids": [theirs]})
check("...also when sent as a list of one", code == 400 and "another company" in out.get("error", "") and line(L1) == before_line, (code, out))
before_pay = pay(spare)
code, out = call("post", f"/api/statement-lines/{L1}", json={"payment_id": spare})
check("a payment of the same company paid from another bank account is refused too",
      code == 400 and "another bank account" in out.get("error", "") and line(L1) == before_line and pay(spare) == before_pay, (code, out))
code, out = call("post", f"/api/statement-lines/{L1}", json={"payment_id": ours})
check("a payment of the line's own account is still linked", code == 200 and line(L1)["payment_id"] == ours and pay(ours)["paid_date"] == f"{M}-11",
      (code, out, line(L1)))
code, out = call("post", f"/api/statement-lines/{L2}", json={"payment_id": none_})
check("...and one of the same company with no bank account", code == 200 and line(L2)["payment_id"] == none_, (code, out))
code, out = call("post", f"/api/statement-lines/{L3}", json={"payment_id": 999999})
check("a payment no longer there is refused", code == 400 and "removed" in out.get("error", "") and line(L3)["payment_id"] is None, (code, out))

# ---------- an SQL voucher ----------
def entry(con):
    imp = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'made-up.xlsx', ?, 1, 0)",
                      (A, db.now())).lastrowid
    return con.execute("""INSERT INTO sql_entries (import_id, entity_id, doc_no, doc_date, description, payee, amount, direction, doc_type,
                          kind, status) VALUES (?, ?, 'PV-MADEUP-1', ?, 'Made-up Alder voucher', 'Made-up payee', 100, 'out', 'PV',
                          'payment', 'unlinked')""", (imp, A, f"{M}-12")).lastrowid


S1 = write(entry)
ent = lambda: q("SELECT payment_id, status FROM sql_entries WHERE id = ?", (S1,))[0]  # noqa: E731
other = add(B, B_MAIN, "Made-up second Birch bill", 100)
before_ent, before_pay = ent(), pay(other)
code, out = call("post", f"/api/sql/entries/{S1}", json={"payment_id": other})
check("linking an SQL voucher to another company's payment is refused", code == 400, (code, out))
check("...saying so in plain words", out.get("error") == "That payment belongs to another company: reload the page.", out)
check("...and neither the voucher nor the payment changes", ent() == before_ent and pay(other) == before_pay, (ent(), pay(other)))
mine = add(A, A_MAIN, "Made-up Alder voucher", 100)
code, out = call("post", f"/api/sql/entries/{S1}", json={"payment_id": mine})
check("the same company's payment is still linked", code == 200 and ent()["payment_id"] == mine and pay(mine)["sql_ref"] == "PV-MADEUP-1",
      (code, out, ent(), pay(mine)))

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "link_company_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
