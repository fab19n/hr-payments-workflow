"""Undo refused (slice 10, hrp/undo.py): every refusal changes nothing, on made-up records only.

Each refused POST /api/undo leaves the audit trail (no new entry), the records and the Undo offers exactly as they were, and
says why in a sentence ending "Nothing was changed.". Cases:
- too late: the server's clock more than 2 minutes after the change's entry;
- undone already (a second click, or a second tab): refused, naming the undo's entry;
- an unknown offer, a malformed one, and another person's;
- changed again since: by another route (naming that entry), by another program writing records.db with no token, and through a
  reused id (the record deleted and another put in under its id);
- a Setup list changed since for the same company (another bank account added);
- something put on a payment added since: a document, a bank line, an SQL voucher;
- a filed month;
- a signed-off bank month: the payment's lock refuses removing it;
- a record in use since (a payment type a payment now has): masters' own refusal;
- a reverse that doesn't put things back exactly (patched to write one more change): refused by the exact check;
- an offer for a change committed in two entries, or one rolled back, is never given to the page; a refused change and a
  preview leave no offer and no undo key.

Run: .venv\\Scripts\\python -m synthetic_tests.undo_refusals_test
"""
import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-undo-refusals-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import audit, config, db, undo  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "PSG", "name": "Puyuh Sagu Sdn Bhd", "uses_sql": False,
     "accounts": [{"label": "Sagu current", "bank": "Sample Bank", "number": "000-339911-01"}]},
]}), encoding="utf-8")
db.init()

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail:
            print("     " + str(detail)[:900])


client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(method, path, **kw):
    return getattr(client, method)(BASE + path, headers=H, **kw)


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:600])
    return r.get_json()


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
    out = [con.execute(sql, args).lastrowid for sql, args in statements]
    con.commit()
    con.disarm()
    con.close()
    return out


def outside(sql, args=()):
    """Another program writing records.db: no token, so the trail holds it as a change made outside the app."""
    r = sqlite3.connect(config.DB_PATH)
    try:
        r.execute(sql, args)
        r.commit()
    finally:
        r.close()


def everything():
    """The whole records.db as it stands: every table's rows (the trail and the offers too)."""
    r = sqlite3.connect(config.DB_PATH)
    try:
        return {t: r.execute(f'SELECT * FROM "{t}" ORDER BY rowid').fetchall()
                for (t,) in r.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall()}
    finally:
        r.close()


def refused(label, offers, status, words, entry=None):
    """The undo is refused with these words and status, and nothing at all in records.db changes."""
    was = everything()
    r = call("post", "/api/undo", json={"offers": offers})
    body = r.get_json() or {}
    ok = r.status_code == status and words in (body.get("error") or "") and body["error"].endswith("Nothing was changed.")
    if entry is not None:
        ok = ok and body.get("entry") == entry
    check(f"{label}: refused ({status}), saying so", ok, (r.status_code, body))
    check(f"{label}: ...and nothing in the records, the trail or the offers changed", everything() == was)
    return body


meta = j("get", "/api/meta")
PSG = meta["entities"][0]["id"]
ACC = meta["entities"][0]["accounts"][0]["id"]
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"
j("post", "/api/months/open", json={"entity_id": PSG, "month": M})


def payment(desc, amount=50, **kw):
    return j("post", "/api/payments", json={"entity_id": PSG, "month": M, "description": desc, "category": "other", "amount": amount,
                                            "account_id": ACC, "due_date": day(20), **kw})


# ---------- too late ----------
r = payment("Sample late fee")
real = undo.datetime


AHEAD = [0]


class Later(datetime):
    @classmethod
    def now(cls, tz=None):
        return real.now(tz) + timedelta(seconds=AHEAD[0])


sealed = datetime.fromisoformat(q("SELECT at FROM audit_tx ORDER BY id DESC LIMIT 1")[0]["at"])
check("the reply says until when Undo lasts: 2 minutes after the change's entry",
      datetime.fromisoformat(r["undo"]["until"]) == (sealed + timedelta(seconds=120)).replace(microsecond=0), (r["undo"].get("until"), sealed))
undo.datetime = Later
try:
    AHEAD[0] = 122  # two minutes after the entry, and a second for the clock's second
    refused("too late (the clock past 2 minutes)", r["undo"]["offers"], 409, "Too late to undo here: Undo lasts 2 minutes after a change.")
    AHEAD[0] = 118  # within the 2 minutes it works
    j("post", "/api/undo", json={"offers": r["undo"]["offers"]})
finally:
    undo.datetime = real

# ---------- undone already ----------
r = payment("Sample twice")
u = j("post", "/api/undo", json={"offers": r["undo"]["offers"]})
refused("undone already (a second click)", r["undo"]["offers"], 409, f"This was undone already, in entry {u['entry']}.", entry=u["entry"])
# a second tab whose offer mark was lost (the offers are outside the trail): the trail's own undo event still refuses it
r = payment("Sample twice again")
u = j("post", "/api/undo", json={"offers": r["undo"]["offers"]})
outside("UPDATE undo_offers SET used_at = NULL, used_token = NULL WHERE id = ?", (r["undo"]["offers"][0],))
refused("undone already, by the trail's undo event when the offer's own mark is gone", r["undo"]["offers"], 409,
        f"This was undone already, in entry {u['entry']}.")

# ---------- unknown, malformed, another person's ----------
refused("an offer the server doesn't know", ["0" * 32], 404, "This Undo is no longer known.")
refused("a body that names no offer", [], 400, "Say which change to undo.")
refused("an offer that isn't an offer's id", ["../x"], 400, "Say which change to undo.")
r = payment("Sample someone else's")
who = audit._WHO
audit._WHO = ("someone-else", who[1])
try:
    refused("another person's offer", r["undo"]["offers"], 404, "This Undo is no longer known.")
finally:
    audit._WHO = who

# ---------- changed again since ----------
pid = payment("Sample stationery")["id"]
r = j("patch", f"/api/payments/{pid}", json={"notes": "A made-up note"})
j("patch", f"/api/payments/{pid}", json={"bank_ref": "SAMPLE-2"})
later = q("SELECT id FROM audit_tx ORDER BY id DESC LIMIT 1")[0]["id"]
refused("changed again since, by another save", r["undo"]["offers"], 409,
        f"Sample stationery was changed again since, in entry {later}, so Undo would overwrite that.", entry=later)
r = j("patch", f"/api/payments/{pid}", json={"notes": "Another made-up note"})
outside("UPDATE payments SET due_date = ? WHERE id = ?", (day(21), pid))
refused("changed again since, by another program (no token)", r["undo"]["offers"], 409,
        "Sample stationery was changed again since outside this app")
con = db.connect()
con.arm("outside", "test: accepted")
audit.accept_outside(con, "A made-up reason")
con.commit()
con.close()
pid2 = payment("Sample envelopes")["id"]
r = j("patch", f"/api/payments/{pid2}", json={"notes": "A made-up note"})
row = q("SELECT * FROM payments WHERE id = ?", (pid2,))[0]
write("the payment removed and another put in under its id", ("DELETE FROM payments WHERE id = ?", (pid2,)),
      (f"INSERT INTO payments ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple({**row, "description": "Another sample"}.values())))
refused("changed again since, through a reused id", r["undo"]["offers"], 409, "was changed again since, in entry")

# ---------- a Setup list changed since ----------
r = j("post", "/api/setup/accounts", json={"entity_id": PSG, "fields": {"label": "Sagu dollar", "bank": "Sample Bank", "currency": "USD"}})
j("post", "/api/setup/accounts", json={"entity_id": PSG, "fields": {"label": "Sagu euro", "bank": "Sample Bank", "currency": "EUR"}})
later = q("SELECT id FROM audit_tx ORDER BY id DESC LIMIT 1")[0]["id"]
refused("the bank accounts list changed since for the same company", r["undo"]["offers"], 409,
        f"The bank accounts list was changed since, in entry {later},", entry=later)

# ---------- something put on a payment added since ----------
for what, sqls in (
        ("a document", lambda p: [("INSERT INTO documents (payment_id, entity_id, month, doc_type, original_name, stored_path, sha256, size, uploaded_at) "
                                   "VALUES (?, ?, ?, 'invoice', 'sample.pdf', 'x/sample.pdf', 'abc', 1, ?)", (p, PSG, M, db.now()))]),
        ("a bank line", lambda p: [("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status, payment_id) "
                                    "VALUES (?, 9, ?, 'SAMPLE', -50, 0, 'matched', ?)", (STMT, day(4), p))]),
        ("an SQL voucher", lambda p: [("INSERT INTO sql_entries (import_id, entity_id, doc_no, doc_date, amount, payment_id, status) "
                                       "VALUES (?, ?, 'PV-SAMPLE-1', ?, 50, ?, 'linked')", (IMP, PSG, day(4), p))])):
    if what == "a document":
        STMT, = write("a made-up statement", ("INSERT INTO statements (account_id, month, imported_at) VALUES (?, ?, ?)", (ACC, "2020-01", db.now())))
        IMP, = write("a made-up SQL import", ("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'sample.xlsx', ?, 0, 0)",
                                              (PSG, db.now())))
    r = payment(f"Sample with {what}")
    write(f"{what} put on the payment", *sqls(r["id"]))
    refused(f"{what} put on the payment added since", r["undo"]["offers"], 409, "Something was put on this payment since")

# ---------- a typed paid date, then a bank line or an SQL voucher put on the payment ----------
for what, sqls in (
        ("a bank line", lambda p: [("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status, payment_id) "
                                    "VALUES (?, 11, ?, 'SAMPLE', -50, 0, 'matched', ?)", (STMT, day(4), p))]),
        ("an SQL voucher", lambda p: [("INSERT INTO sql_entries (import_id, entity_id, doc_no, doc_date, amount, payment_id, status) "
                                       "VALUES (?, ?, 'PV-SAMPLE-2', ?, 50, ?, 'linked')", (IMP, PSG, day(4), p))])):
    pid = payment(f"Sample date then {what}")["id"]
    r = j("patch", f"/api/payments/{pid}", json={"paid_date": day(8)})
    check(f"a typed paid date, then {what}: the date save offers its Undo", bool(r.get("undo")), r)
    write(f"{what} put on the payment", *sqls(pid))
    refused(f"{what} put on a payment whose paid date was typed in, since", r["undo"]["offers"], 409,
            "Something was put on this payment since")
    check(f"...the typed date is still there", q("SELECT paid_date, paid_source FROM payments WHERE id = ?", (pid,))[0]
          == {"paid_date": day(8), "paid_source": "manual"})
# a date typed over an earlier typed date still goes back, a link or not (the link is shown by that earlier date)
pid = payment("Sample date moved", paid_date=day(3))["id"]
r = j("patch", f"/api/payments/{pid}", json={"paid_date": day(9)})
write("a bank line put on the payment", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status, payment_id) "
                                          "VALUES (?, 12, ?, 'SAMPLE', -50, 0, 'matched', ?)", (STMT, day(4), pid)))
j("post", "/api/undo", json={"offers": r["undo"]["offers"]})
check("a typed date moved, then a bank line: the earlier typed date comes back", q("SELECT paid_date FROM payments WHERE id = ?", (pid,))[0]["paid_date"] == day(3))

# ---------- a filed month ----------
pid3 = payment("Sample filed")["id"]
r = j("patch", f"/api/payments/{pid3}", json={"notes": "A made-up note"})
write("the month filed", ("UPDATE months SET closed_at = ? WHERE entity_id = ? AND month = ?", (db.now(), PSG, M)))
refused("a filed month", r["undo"]["offers"], 409, f"{db.month_label(M)} is filed for PSG, so this can't be undone.")
write("the month reopened", ("UPDATE months SET closed_at = NULL WHERE entity_id = ? AND month = ?", (PSG, M)))

# ---------- a signed-off bank month: the payment's lock ----------
r = payment("Sample bank fee", 7, paid_date=day(2))
write("the bank month signed off", ("INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok, reconciled_at, reconciled_how) "
                                    "VALUES (?, ?, 0, 0, ?, 1, ?, 'statement')", (ACC, M, db.now(), db.now())))
body = refused("a signed-off bank month (its lock)", r["undo"]["offers"], 409, "is marked reconciled and locked")
check("...the lock's own words say why", "locked" in body.get("error", "") or "signed off" in body.get("error", "") or "reconciled" in body.get("error", ""), body)
write("the sign-off taken away", ("UPDATE statements SET reconciled_at = NULL, reconciled_how = NULL WHERE account_id = ? AND month = ?", (ACC, M)))

# ---------- a record in use since: masters' own refusal ----------
r = j("post", "/api/setup/payment_types", json={"fields": {"key": "sample_dues", "label": "Sample dues", "direction": "out"}})
j("post", "/api/payments", json={"entity_id": PSG, "month": M, "description": "Sample dues paid", "category": "sample_dues", "amount": 5, "due_date": day(20)})
refused("a payment type in use since", r["undo"]["offers"], 409, "so it can't be deleted")

# ---------- a reverse that isn't exact ----------
r = j("post", "/api/setup/parties", json={"fields": {"name": "Sample Ink House", "kind": "supplier"}})
r = j("patch", f"/api/setup/parties/{r['id']}", json={"fields": {"short_name": "Ink House"}})
real_rev = undo.KINDS["setup.saved"]["reverse"]


def sloppy(c, off, rows):
    real_rev(c, off, rows)
    c.execute("UPDATE parties SET notes = 'one more change' WHERE id = ?", (int(off["refs"][0]["key"]),))


undo.KINDS["setup.saved"]["reverse"] = sloppy
try:
    refused("a reverse that doesn't put it back exactly", r["undo"]["offers"], 409, "couldn't be put back exactly as it was")
finally:
    undo.KINDS["setup.saved"]["reverse"] = real_rev

# ---------- offers never given for two entries, a rollback, a refusal or a preview ----------
con = db.connect()
try:
    con.undo_base = con.execute("SELECT MAX(id) FROM audit_tx").fetchone()[0]
    con.arm("user", "test: a change in two entries")
    pid4 = con.execute("INSERT INTO payments (entity_id, month, category, description, amount, due_date, direction, created_at) "
                       "VALUES (?, ?, 'other', 'Sample two entries', 1, ?, 'out', ?)", (PSG, M, day(20), db.now())).lastrowid
    oid = undo.offer(con, "payment.added", [{"tbl": "payments", "key": pid4, "entity_id": PSG, "name": "x"}], PSG)
    con.commit()
    con.execute("UPDATE payments SET notes = 'second entry' WHERE id = ?", (pid4,))
    con.commit()
    out = undo.reply(con)
    check("a change committed in two entries gives the page no Undo, and its offer is taken back",
          oid and out is None and not q("SELECT 1 FROM undo_offers WHERE id = ?", (oid,)), (oid, out))
    con.undo_base = con.execute("SELECT MAX(id) FROM audit_tx").fetchone()[0]
    con.execute("UPDATE payments SET notes = 'rolled back' WHERE id = ?", (pid4,))
    oid = undo.offer(con, "payment.details", [{"tbl": "payments", "key": pid4, "entity_id": PSG, "name": "x"}], PSG)
    con.rollback()
    check("an offer made in a change rolled back is gone with it, and gives nothing",
          oid and undo.reply(con) is None and not q("SELECT 1 FROM undo_offers WHERE id = ?", (oid,)))
finally:
    con.disarm()
    con.close()
n = len(q("SELECT * FROM undo_offers"))
r = call("post", "/api/setup/parties", json={"fields": {"name": "", "kind": "supplier"}})
check("a refused Setup change gives no undo key and leaves no offer", r.status_code == 400 and "undo" not in r.get_json()
      and len(q("SELECT * FROM undo_offers")) == n, r.get_json())
d = j("post", "/api/setup/parties", json={"fields": {"name": "Sample Twine Co", "kind": "supplier"}})
j("delete", f"/api/setup/parties/{d['id']}", json={"reason": "A made-up reason"})
row = q("SELECT id FROM audit_row WHERE tbl = 'parties' AND row_key = ? AND op = 'delete'", (str(d["id"]),))[0]["id"]
n = len(q("SELECT * FROM undo_offers"))
r = j("post", f"/api/setup/restore/{row}", json={"preview": True})
check("a preview gives no undo key and leaves no offer", r.get("preview") is True and "undo" not in r and len(q("SELECT * FROM undo_offers")) == n, r)
r = call("patch", f"/api/payments/{pid}", json={"amount": 75})
check("a payment's amount saved offers no Undo (it moves bank lines and figures)", r.status_code == 200 and "undo" not in r.get_json(), r.get_json())
n = len(q("SELECT * FROM undo_offers"))
r = j("patch", f"/api/payments/{pid}", json={"notes": q("SELECT notes FROM payments WHERE id = ?", (pid,))[0]["notes"]})
check("a Details save that changed nothing on the server (another tab saved the same) offers no Undo and leaves no offer",
      "undo" not in r and len(q("SELECT * FROM undo_offers")) == n, r)

# ---------- a payment made from a bank line, changed since: the line's Undo would remove it ----------
STM = q("SELECT id FROM statements WHERE account_id = ? AND month = ?", (ACC, M))[0]["id"]
LN, = write("a made-up bank line", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status) "
                                    "VALUES (?, 31, ?, 'SAMPLE POSTAGE', -12, 0, 'unmatched')", (STM, day(8))))
r = j("post", f"/api/statement-lines/{LN}", json={"create_payment": {"description": "Sample stamps", "category": "other"}})
pid5 = q("SELECT payment_id FROM statement_lines WHERE id = ?", (LN,))[0]["payment_id"]
j("patch", f"/api/payments/{pid5}", json={"description": "Sample postage for the mailing"})
later = q("SELECT id FROM audit_tx ORDER BY id DESC LIMIT 1")[0]["id"]
refused("a payment made from a bank line and changed since (the line's Undo would remove it)", r["undo"]["offers"], 409,
        f"The payment it was explained with was changed again since, in entry {later}, so Undo would overwrite that.", entry=later)
check("...the payment is still there, as it was edited", q("SELECT description FROM payments WHERE id = ?", (pid5,)) == [{"description": "Sample postage for the mailing"}])

# ---------- General settings put back to a payment type stopped since ----------
t = j("post", "/api/setup/payment_types", json={"fields": {"key": "sample_hire", "label": "Sample hire", "direction": "out"}})
j("patch", "/api/setup/settings", json={"values": {"payee_default_category": "sample_hire"}})
r = j("patch", "/api/setup/settings", json={"values": {"payee_default_category": "other"}})
j("post", f"/api/setup/payment_types/{t['id']}/stop", json={"reason": "A made-up reason"})
refused("General settings put back to a payment type stopped since", r["undo"]["offers"], 409,
        "New recurring payment: type: choose one of the payment types.")
check("...the default stays as saved", q("SELECT value FROM app_settings WHERE key = 'payee_default_category'") == [{"value": '"other"'}])

# ---------- a bank account added that set payments with no account to the first one: no Undo ----------
PM = db.shift_month(M, -2)
pin, _, _ = write("a payment with no bank account, paid in a signed-off month with a book opening",
             ("INSERT INTO payments (entity_id, month, category, description, amount, due_date, paid_date, paid_source, direction, created_at) "
              "VALUES (?, ?, 'other', 'Sample cash fee', 15, ?, ?, 'manual', 'out', ?)", (PSG, PM, PM + "-10", PM + "-10", db.now())),
             ("INSERT INTO book_openings (account_id, month, amount, set_at) VALUES (?, ?, 100, ?)", (ACC, PM, db.now())),
             ("INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok, reconciled_at, reconciled_how) "
              "VALUES (?, ?, 100, 85, ?, 1, ?, 'statement')", (ACC, PM, db.now(), db.now())))
n = len(q("SELECT * FROM undo_offers"))
r = j("post", "/api/setup/accounts", json={"entity_id": PSG, "fields": {"label": "Sagu second", "bank": "Sample Bank", "currency": "MYR"}})
check("a second MYR bank account added sets the payment with no account to the first one (the books check, in the same entry)",
      q("SELECT account_id FROM payments WHERE id = ?", (pin,)) == [{"account_id": ACC}])
check("...so its message offers no Undo (taking the account off would leave the payment on the first account), and no offer is kept",
      "undo" not in r and len(q("SELECT * FROM undo_offers")) == n, r.get("undo"))

if failures:
    print(f"\n{len(failures)} FAILED")
    sys.exit(1)
print("\nAll undo refusal checks passed.")
