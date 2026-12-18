"""The Budget leftovers of 2026-12-03, on made-up records only. It checks:
  - update 44: a budget line whose payment was deleted before update 43 (its link emptied, no mark) is marked Payment
    removed and no longer counts, with a History note; a line never linked, one unlinked by hand from a payment that still
    exists, one linked again since, and one in a month marked as filed are left as they were. The records file is made at
    update 42 and brought up to date the way the app does at its start;
  - a new payment in a month marked as filed is refused, whichever way it comes (by hand, a recurring payment's Add to
    month, a bank line, an SQL voucher, alone or in an import of many), and added once the month is reopened;
  - a payment whose amount is only what its bank lines add up to, under its budget line's, offers the Confirm tick
    (line_rest), and confirming ends the rest of the line;
  - a line paid under its budget with its amount settled says "Settled RM 100.00 under", not "Under by".

Run: .venv\\Scripts\\python -m synthetic_tests.budget_leftovers_test
"""
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-leftovers-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8765}), encoding="utf-8")  # never the live app's port

from hrp import budget, config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QLO", "name": "Quillmoor Loom Sdn Bhd", "accounts": [{"label": "Loom daily", "bank": "Sample Bank", "number": "000-791"}]},
    {"code": "QLF", "name": "Quillmoor Felt Sdn Bhd", "accounts": [{"label": "Felt daily", "bank": "Sample Bank", "number": "000-792"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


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
    ids = [con.execute(sql, args).lastrowid for sql, args in statements]
    con.commit()
    con.disarm()
    con.close()
    return ids


M = db.current_cycle()
F = db.shift_month(M, -1)  # a month to be filed

# ---------- 1. update 44, on a records file made at update 42 ----------
full = list(db.MIGRATIONS)
db.MIGRATIONS[:] = full[:42]
db.init()
check("the records file starts at update 42, with no payment_removed mark yet",
      q("PRAGMA user_version")[0]["user_version"] == 42 and "payment_removed" not in {r["name"] for r in q("PRAGMA table_info(budget_lines)")})
E = {r["code"]: r["id"] for r in q("SELECT id, code FROM entities")}
ACC = {r["entity_id"]: r["id"] for r in q("SELECT id, entity_id FROM accounts")}
QLO = E["QLO"]


def old_pay(month, desc, amount):
    return write("a payment", ("INSERT INTO payments (entity_id, month, account_id, category, description, amount, currency, due_date, "
                               "direction, created_at) VALUES (?, ?, ?, 'utility', ?, ?, 'MYR', ?, 'out', ?)",
                               (QLO, month, ACC[QLO], desc, amount, f"{month}-20", db.now())))[0]


def old_line(month, desc, amount, pid, sort):
    return write("a budget line", ("INSERT INTO budget_lines (entity_id, month, description, amount, currency, payment_id, sort) "
                                   "VALUES (?, ?, ?, ?, 'MYR', ?, ?)", (QLO, month, desc, amount, pid, sort)))[0]


write("the months and budgets",
      ("INSERT INTO months (entity_id, month, generated_at) VALUES (?, ?, ?)", (QLO, M, db.now())),
      ("INSERT INTO months (entity_id, month, generated_at) VALUES (?, ?, ?)", (QLO, F, db.now())),
      ("INSERT INTO budgets (entity_id, month, set_up_at) VALUES (?, ?, ?)", (QLO, M, db.now())),
      ("INSERT INTO budgets (entity_id, month, set_up_at) VALUES (?, ?, ?)", (QLO, F, db.now())))
p_gone, p_kept, p_again, p_new, p_filed = (old_pay(M, "Water - sample", 200), old_pay(M, "Power - sample", 300),
                                           old_pay(M, "Gas - sample", 50), old_pay(M, "Gas bottle - sample", 55),
                                           old_pay(F, "Phone - sample", 70))
l_gone = old_line(M, "Water - sample", 200, p_gone, 1)
l_typed = old_line(M, "Cleaning - sample", 90, None, 2)
l_hand = old_line(M, "Power - sample", 300, p_kept, 3)
l_again = old_line(M, "Gas - sample", 50, p_again, 4)
l_filed = old_line(F, "Phone - sample", 70, p_filed, 1)
# As the app did before update 43: deleting a payment emptied its line's link (ON DELETE SET NULL) and left no mark.
write("old deletions", ("DELETE FROM payments WHERE id = ?", (p_gone,)), ("DELETE FROM payments WHERE id = ?", (p_again,)),
      ("DELETE FROM payments WHERE id = ?", (p_filed,)))
write("unlinked by hand", ("UPDATE budget_lines SET payment_id = NULL WHERE id = ?", (l_hand,)))
write("linked again", ("UPDATE budget_lines SET payment_id = ? WHERE id = ?", (p_new, l_again)))
write("the month filed", ("UPDATE months SET closed_at = ? WHERE entity_id = ? AND month = ?", (db.now(), QLO, F)))
# Unlinked by hand, its payment deleted afterwards (a duplicate): the line was typed then, so it stays counted.
p_dup = old_pay(M, "Paper twice - sample", 20)
old_pay(F, "Spacer - sample", 1)  # so the duplicate's id is not the newest, and no later payment takes it
l_dup = old_line(M, "Paper - sample", 20, p_dup, 5)
write("unlinked by hand", ("UPDATE budget_lines SET payment_id = NULL WHERE id = ?", (l_dup,)))
write("the duplicate deleted", ("DELETE FROM payments WHERE id = ?", (p_dup,)))
# A payment deleted whose id a newer payment then takes (no AUTOINCREMENT): its line is still one whose payment went.
p_ink = old_pay(M, "Ink - sample", 30)
l_ink = old_line(M, "Ink - sample", 30, p_ink, 6)
write("old deletion", ("DELETE FROM payments WHERE id = ?", (p_ink,)))
p_refill = old_pay(M, "Ink refill - sample", 31)
# A line that lost its payment, then deleted, its id taken by a new line never linked: the new line is not marked.
p_wax = old_pay(M, "Wax - sample", 40)
l_wax = old_line(M, "Wax - sample", 40, p_wax, 7)
write("old deletion", ("DELETE FROM payments WHERE id = ?", (p_wax,)))
write("the line deleted", ("DELETE FROM budget_lines WHERE id = ?", (l_wax,)))
l_brush = old_line(M, "Brushes - sample", 45, None, 7)
check("(the records reuse ids as the test means: a payment's and a line's)", p_refill == p_ink and l_brush == l_wax, (p_refill, p_ink, l_brush, l_wax))
n_log = q("SELECT COUNT(*) AS n FROM activity")[0]["n"]

db.MIGRATIONS[:] = full
db.init()  # the app's start: updates 43 and 44
check("the app's start brings it up to date", q("PRAGMA user_version")[0]["user_version"] == len(full))
mark = {r["id"]: r["payment_removed"] for r in q("SELECT id, payment_removed FROM budget_lines")}
check("a line whose payment was deleted before update 43 is marked Payment removed, as at the deletion",
      bool(mark[l_gone]) and mark[l_gone][:10] == db.now()[:10], mark)
check("...a line never linked, one unlinked by hand, one linked again and one in a filed month are left as they were",
      mark[l_typed] is None and mark[l_hand] is None and mark[l_again] is None and mark[l_filed] is None, mark)
check("...so is one unlinked by hand whose payment was deleted only afterwards", mark[l_dup] is None, mark)
check("...a line whose payment's id a newer payment took is marked all the same", bool(mark[l_ink]), mark)
check("...and a new line on the id of a deleted one is not", mark[l_brush] is None, mark)
said = [r["what"] for r in q("SELECT what FROM activity ORDER BY id")[n_log:]]
check("...and History notes them, per budget", any(s.startswith(f"Budget {db.month_label(M)} for QLO: 2 lines whose payment was deleted")
                                                   and "(Water - sample, Ink - sample)" in s for s in said), said)

client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def j(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:600])
    return r.get_json()


v = j("get", f"/api/budget?entity={QLO}&month={M}")
gone = next(x for x in v["lines"] if x["id"] == l_gone)
check("...so it counts nothing and says why; the typed and hand-unlinked lines still count",
      gone["status"]["code"] == "payment_removed" and v["totals"].get("MYR") == 90 + 300 + 50 + 300 + 20 + 31 + 45, (gone["status"], v["totals"]))
# (90 typed, 300 the hand-unlinked line, 50 the line linked again, 300 the Power payment itself, now on no line, 20 the
# Paper line, 31 the Ink refill payment on no line, 45 the Brushes line; not the Water or Ink lines)
with db.connect() as con:
    step = getattr(db, "old_removed_lines", None)  # (none before update 44)
    check("running the step again finds nothing more", step is not None and step(con) == [])

# ---------- 2. no new payment in a filed month ----------
QLF = E["QLF"]
AF = ACC[QLF]
for m in (F, M):
    j("post", "/api/months/open", json={"entity_id": QLF, "month": m})
write("the month filed", ("UPDATE months SET closed_at = ? WHERE entity_id = ? AND month = ?", (db.now(), QLF, F)))
n_pay = q("SELECT COUNT(*) AS n FROM payments WHERE entity_id = ? AND month = ?", (QLF, F))[0]["n"]
r = client.post(BASE + "/api/payments", headers=H, json={"entity_id": QLF, "month": F, "description": "Late bill - sample",
                                                         "category": "utility", "amount": 10, "account_id": AF, "due_date": f"{F}-20"})
check("a payment added by hand to a filed month is refused, saying how to reopen it",
      r.status_code == 400 and "is filed for QLF" in r.get_json()["error"] and "Monthly checklist" in r.get_json()["error"], r.data[:300])
rid = j("post", "/api/payees", json={"entity_id": QLF, "name": "Ink Supply - sample", "category": "utility", "amount": 40, "due_day": 20,
                                     "account_id": AF})["id"]
r = client.post(BASE + f"/api/payees/{rid}/add-to-month", headers=H, json={"month": F})
check("...so is a recurring payment's Add to month", r.status_code == 400 and "is filed for QLF" in r.get_json()["error"], r.data[:300])
sid, = write("a bank statement", ("INSERT INTO statements (account_id, month, imported_at) VALUES (?, ?, ?)", (AF, F, db.now())))
bl, = write("a bank line", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status) "
                            "VALUES (?, 1, ?, 'Transfer - sample', -25, 0, 'unmatched')", (sid, f"{F}-12")))
r = client.post(BASE + f"/api/statement-lines/{bl}", headers=H, json={"create_payment": {"description": "Courier - sample", "month": F}})
check("...so is a payment made from a bank line", r.status_code == 400 and "is filed for QLF" in r.get_json()["error"], r.data[:300])
imp, = write("an SQL import", ("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'sample.xlsx', ?, 2, 0)",
                               (QLF, db.now())))
s1, s2 = write("SQL vouchers", *[("INSERT INTO sql_entries (import_id, entity_id, doc_no, doc_date, description, payee, amount, direction, "
                                  "doc_type, kind, status) VALUES (?, ?, ?, ?, ?, '', ?, 'out', 'PV', 'payment', 'unlinked')",
                                  (imp, QLF, no, f"{F}-15", text, amt)) for no, text, amt in (("PV-901", "TAPE", 15.0), ("PV-902", "GLUE", 16.0))])
r = client.post(BASE + f"/api/sql/entries/{s1}", headers=H, json={"create_payment": {"category": "utility"}})
check("...so is one made from an SQL voucher", r.status_code == 400 and "is filed for QLF" in r.get_json()["error"], r.data[:300])
ca = j("post", "/api/sql/entries/create-all", json={"entity_id": QLF})
check("...and an import of many skips those vouchers and names the filed month (batch 7 A3)",
      ca["created"] == 0 and not ca.get("held") and [(x["month"], x["count"]) for x in ca.get("filed", [])] == [(F, 2)]
      and f"in filed {db.month_label(F)}" in ca["filed"][0]["text"], ca)
check("...nothing was added to the filed month", q("SELECT COUNT(*) AS n FROM payments WHERE entity_id = ? AND month = ?", (QLF, F))[0]["n"] == n_pay)
write("the month reopened", ("UPDATE months SET closed_at = NULL WHERE entity_id = ? AND month = ?", (QLF, F)))
j("post", "/api/payments", json={"entity_id": QLF, "month": F, "description": "Late bill - sample", "category": "utility", "amount": 10,
                                 "account_id": AF, "due_date": f"{F}-20"})
check("once the month is reopened the payment is added", q("SELECT COUNT(*) AS n FROM payments WHERE entity_id = ? AND month = ?", (QLF, F))[0]["n"] == n_pay + 1)

# ---------- 3. the Confirm tick for an amount filled in from bank lines; 4. Settled under ----------
sid, = write("a bank statement", ("INSERT INTO statements (account_id, month, imported_at) VALUES (?, ?, ?)", (AF, M, db.now())))
bl, = write("a bank line", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status) "
                            "VALUES (?, 1, ?, 'Transfer - sample', -900, 0, 'unmatched')", (sid, f"{M}-05")))
j("post", f"/api/statement-lines/{bl}", json={"create_payment": {"description": "Thread - sample", "month": M}})
pid = q("SELECT payment_id FROM statement_lines WHERE id = ?", (bl,))[0]["payment_id"]
# An estimate of 500 the bank line covers in full (its amount is then the line's, still not settled), on a line of 600.
est = j("post", "/api/payments", json={"entity_id": QLF, "month": M, "description": "Dye - sample", "category": "utility", "amount": 500,
                                       "account_id": AF, "due_date": f"{M}-20"})["id"]
write("an estimate", ("UPDATE payments SET amount_is_estimate = 1 WHERE id = ?", (est,)))
bl2, = write("a bank line", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status) "
                             "VALUES (?, 2, ?, 'Transfer - sample', -500, 0, 'unmatched')", (sid, f"{M}-06")))
j("post", f"/api/statement-lines/{bl2}", json={"payment_id": est})
j("post", "/api/budget/setup", json={"entity_id": QLF, "month": M})
ln = next(x for x in j("get", f"/api/budget?entity={QLF}&month={M}")["lines"] if x["payment_id"] == pid)
j("patch", f"/api/budget/lines/{ln['id']}", json={"amount": 1000})
ln_est = next(x for x in j("get", f"/api/budget?entity={QLF}&month={M}")["lines"] if x["payment_id"] == est)
j("patch", f"/api/budget/lines/{ln_est['id']}", json={"amount": 600})
est_row = next(p for p in j("get", f"/api/month?entity={QLF}&month={M}")["payments"] if p["id"] == est)
check("an estimate the bank lines cover in full, on a larger line, offers the tick too",
      est_row.get("line_rest") == 100 and est_row["planned_is_estimate"] == 1 and not est_row["amount_is_estimate"],
      {k: est_row.get(k) for k in ("line_rest", "planned_is_estimate", "amount_is_estimate", "amount")})


def pay_row():
    return next(p for p in j("get", f"/api/month?entity={QLF}&month={M}")["payments"] if p["id"] == pid)


def line_row():
    return next(x for x in j("get", f"/api/budget?entity={QLF}&month={M}")["lines"] if x["id"] == ln["id"])


check("a payment made from a bank line of 900, on a line of 1,000, offers to end the other 100", pay_row().get("line_rest") == 100, pay_row().get("line_rest"))
check("...while the line still counts the 100, Under by", line_row()["to_pay"] == 100 and line_row()["status"]["text"] == "Under by RM 100.00",
      line_row())
j("patch", f"/api/payments/{pid}", json={"amount_confirmed": True})
check("confirming it ends the rest: nothing left, and the tick is not offered again", line_row()["to_pay"] == 0 and pay_row().get("line_rest") is None,
      (line_row(), pay_row().get("line_rest")))
check("...and the line says it was settled under its budget", line_row()["status"]["text"] == "Settled RM 100.00 under"
      and line_row()["status"]["tone"] == "ok", line_row()["status"])

print()
print("budget_leftovers_test: " + ("all passed" if not failures else f"{len(failures)} failed"))
raise SystemExit(1 if failures else 0)
