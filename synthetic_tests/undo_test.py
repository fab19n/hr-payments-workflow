"""Undo (slice 10, hrp/undo.py): every kind of Undo the server offers, made and reversed, on made-up records only.

Checks, for each kind in undo.KINDS (a payroll allowance setting, review R14, among them):
- the change offers an Undo (its reply's undo key), and the offer points at the audit-trail entry that holds the change;
- the Undo puts the records back: byte for byte (each row's json_object as the trail records it) for the exact kinds, and
  today's meaning for the kept-meaning kinds (a bank line explained is waiting to be explained again, as today's Undo of a line
  leaves it; a Setup record deleted is back, by restore's put back);
- the undo is one new entry of its own: by a person, route /api/undo, the reason "Undo of entry N: ..." set by the server, and an
  `undo` event naming entry N; the entry of the change itself is not touched; the hash chain checks out and every record agrees
  with the trail (auditread.replay);
- "N statutory accounts added" is undone as one, all of them;
- the Save of a record of every kind of Setup list (masters.KINDS) is undone, through undo.fields_from_row.

Run: .venv\\Scripts\\python -m synthetic_tests.undo_test
"""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-undo-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import audit, auditread, config, db, masters, undo  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "KOB", "name": "Kestrel Ombak Sdn Bhd", "accounts": [{"label": "Ombak current", "bank": "Sample Bank", "number": "000-118822-01"}]},
    {"code": "LTR", "name": "Lunar Teratai Sdn Bhd", "uses_sql": False,
     "accounts": [{"label": "Teratai current", "bank": "Sample Bank", "number": "000-118822-02"}]},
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
    """Changes made straight to the records, in the audit trail as a person's."""
    con = db.connect()
    con.arm("user", "test: " + why)
    out = [con.execute(sql, args).lastrowid for sql, args in statements]
    con.commit()
    con.disarm()
    con.close()
    return out


def snap(*tables):
    """The rows of these tables as the trail records them (json_object of every column), by key."""
    con = db.connect()
    try:
        out = {}
        for t in tables:
            key, _, obj = audit._exprs(con, t, "X")
            out[t] = {k: v for k, v in con.execute(f"SELECT {key}, {obj} FROM {audit._q(t)} AS X")}
        return out
    finally:
        con.close()


def last_tx():
    return q("SELECT * FROM audit_tx ORDER BY id DESC LIMIT 1")[0]


def offered(label, r, kind, table):
    """The reply offers an Undo of this kind, tied to the entry just sealed, which holds the change's rows."""
    u = r.get("undo") or {}
    off = q("SELECT * FROM undo_offers WHERE id = ?", ((u.get("offers") or [""])[0],))
    tx = last_tx()
    ok = bool(off) and off[0]["kind"] == kind and off[0]["token"] == tx["token"] and bool(
        q("SELECT 1 FROM audit_row WHERE token = ? AND tbl = ?", (tx["token"], table)))
    check(f"{label}: an Undo is offered, for the entry that holds the change", ok,
          (r, off, tx["action"], q("SELECT tbl, op, row_key FROM audit_row WHERE token = ?", (tx["token"],))))
    return u.get("offers"), tx


def undone(label, offers, tx, words=None):
    """POST /api/undo; checks the undo's own entry and the trail. Returns the reply."""
    was_hash = tx["hash"]
    r = j("post", "/api/undo", json={"offers": offers})
    u = last_tx()
    ev = q("SELECT * FROM audit_row WHERE token = ? AND tbl = 'undo' AND op = 'event'", (u["token"],))
    check(f"{label}: the undo is one new entry by a person, route /api/undo, its reason set by the server",
          u["source"] == "user" and u["route"] == "/api/undo" and u["action"] == "POST /api/undo"
          and (u["reason"] or "").startswith(f"Undo of entry {tx['id']}: ") and r["entry"] == u["id"] == tx["id"] + 1
          and f"The undo is entry {u['id']} in the audit trail." in r["words"], (r, dict(u)))
    check(f"{label}: ...with an undo event naming the entry it reversed, which itself is unchanged",
          len(ev) == 1 and json.loads(ev[0]["after"])["of_entry"] == tx["id"] and ev[0]["row_key"] == tx["token"]
          and q("SELECT hash FROM audit_tx WHERE id = ?", (tx["id"],))[0]["hash"] == was_hash, ev)
    if words:
        check(f"{label}: the words say what was put back", r["words"].startswith(words), r["words"])
    kind = q("SELECT kind FROM undo_offers WHERE id = ?", (offers[0],))[0]["kind"]
    check(f"{label}: ...and whether the record is gone again (the page then closes its dialog rather than open it again)",
          r.get("gone") is (kind in ("payment.added", "payee.to_month", "setup.added", "setup.put_back", "statutory.added")
                            or kind in ("checklist.saved", "reminders.saved", "payee.saved", "budget.line") and " is taken off again" in r["words"]), (kind, r.get("gone")))  # a checklist item or reminder added (batch 7 C1)
    return r


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
KOB, LTR = IDS["KOB"], IDS["LTR"]
ACC = {e["code"]: e["accounts"][0]["id"] for e in meta["entities"]}
M = db.current_cycle()
day = lambda d: f"{M}-{d:02d}"
j("post", "/api/months/open", json={"entity_id": KOB, "month": M})
seen = set()

# ---------- payment.added, with the budget line the app linked it to ----------
j("post", "/api/budget/setup", json={"entity_id": KOB, "month": M})
j("post", "/api/budget/lines", json={"entity_id": KOB, "month": M, "description": "Sample toner refill", "amount": 210, "currency": "MYR"})
before = snap("payments", "budget_lines", "statement_lines", "sql_entries")
r = j("post", "/api/payments", json={"entity_id": KOB, "month": M, "description": "Sample toner refill", "category": "utility", "amount": 210,
                                     "account_id": ACC["KOB"], "due_date": day(20)})
check("payment.added: the app linked the payment to the budget line", r.get("budget_line") == "Sample toner refill", r)
offers, tx = offered("payment.added", r, "payment.added", "payments")
seen.add("payment.added")
undone("payment.added", offers, tx, "Sample toner refill is taken off again")
check("payment.added: the payment is gone and the budget line is back as it was, byte for byte",
      snap("payments", "budget_lines", "statement_lines", "sql_entries") == before)

# ---------- payment.details ----------
pid = j("post", "/api/payments", json={"entity_id": KOB, "month": M, "description": "Sample courier", "category": "other", "amount": 35,
                                       "account_id": ACC["KOB"], "due_date": day(12)})["id"]
before = snap("payments")
r = j("patch", f"/api/payments/{pid}", json={"notes": "A made-up note", "bank_ref": "SAMPLE-REF-1", "paid_date": day(6)})
offers, tx = offered("payment.details", r, "payment.details", "payments")
seen.add("payment.details")
undone("payment.details", offers, tx, "Sample courier is back as it was")
check("payment.details: the references, note and paid date typed in are back as they were, byte for byte", snap("payments") == before)

# ---------- lines.saved (account lines, update 51) ----------
write("a made-up chart account", ("INSERT INTO gl_accounts (entity_id, code, name) VALUES (?, '6900-01', 'Sample sundry')", (KOB,)),
      ("INSERT INTO gl_accounts (entity_id, code, name) VALUES (?, '6900-02', 'Sample postage')", (KOB,)),
      ("INSERT INTO gl_accounts (entity_id, code, name) VALUES (?, '3100-01', 'Sample bank')", (KOB,)))
j("patch", f"/api/payments/{pid}", json={"entry": {"mode": "split", "lines": [{"account": "6900-01", "debit": 35}, {"account": "3100-01", "credit": 35}]}})
before = snap("payments", "payment_lines")
r = j("patch", f"/api/payments/{pid}", json={"entry": {"mode": "split", "lines": [{"account": "6900-02", "debit": 20}, {"account": "6900-01", "debit": 15},
                                                                                  {"account": "3100-01", "credit": 35}]}})
offers, tx = offered("lines.saved", r, "lines.saved", "payment_lines")
seen.add("lines.saved")
undone("lines.saved", offers, tx, "The account lines of Sample courier are back as they were")
check("lines.saved: the account lines are back as they were, byte for byte, and the payment untouched", snap("payments", "payment_lines") == before)

# ---------- payee.to_month ----------
pay = j("post", "/api/payees", json={"entity_id": KOB, "name": "Sample Cleaning Services", "desc_template": "Sample cleaning {month}",
                                     "category": "utility", "amount": 180, "due_day": 15, "account_id": ACC["KOB"]})
payee = pay.get("id") or q("SELECT id FROM payees WHERE name = 'Sample Cleaning Services'")[0]["id"]
for p in q("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (payee, M)):
    j("delete", f"/api/payments/{p['id']}")
before = snap("payments", "budget_lines")
r = j("post", f"/api/payees/{payee}/add-to-month", json={"month": M})
offers, tx = offered("payee.to_month", r, "payee.to_month", "payments")
seen.add("payee.to_month")
undone("payee.to_month", offers, tx)
check("payee.to_month: the payment added to the month is gone, byte for byte", snap("payments", "budget_lines") == before)

# ---------- line.explained ----------
sid, lid, lid2 = None, None, None
sid, = write("a made-up statement", ("INSERT INTO statements (account_id, month, imported_at) VALUES (?, ?, ?)", (ACC["KOB"], M, db.now())))
lid, lid2 = write("two made-up bank lines",
                  ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status) "
                   "VALUES (?, 1, ?, 'SAMPLE BANK CHARGE', -5, 0, 'unmatched')", (sid, day(3))),
                  ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status) "
                   "VALUES (?, 2, ?, 'SAMPLE COURIER', -35, 0, 'unmatched')", (sid, day(6))))
r = j("post", f"/api/statement-lines/{lid}", json={"status": "no_docs", "note": "Bank charge"})
offers, tx = offered("line.explained (no documents needed)", r, "line.explained", "statement_lines")
seen.add("line.explained")
u = undone("line.explained (no documents needed)", offers, tx, "The bank line is waiting to be explained again")
x = q("SELECT * FROM statement_lines WHERE id = ?", (lid,))[0]
check("line.explained: the line is waiting to be explained again, as today's Undo of a line leaves it (marked undone, so matching "
      "doesn't explain it again by itself)", x["status"] == "unmatched" and x["payment_id"] is None and x["note"] is None
      and x["undone_payment_id"] == 0, x)
paid_before = q("SELECT paid_date, paid_source FROM payments WHERE id = ?", (pid,))[0]
r = j("post", f"/api/statement-lines/{lid2}", json={"payment_id": pid})
offers, tx = offered("line.explained (linked to a payment)", r, "line.explained", "statement_lines")
undone("line.explained (linked to a payment)", offers, tx)
x = q("SELECT * FROM statement_lines WHERE id = ?", (lid2,))[0]
check("line.explained: a line linked to a payment is waiting again, the payment's paid date as it was",
      x["payment_id"] is None and x["status"] == "unmatched" and x["undone_payment_id"] == pid
      and q("SELECT paid_date, paid_source FROM payments WHERE id = ?", (pid,))[0] == paid_before, x)
lid3, = write("a made-up line for Create payment", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status) "
                                                     "VALUES (?, 3, ?, 'SAMPLE STAMPS', -12, 0, 'unmatched')", (sid, day(8))))
n_pay = len(q("SELECT id FROM payments"))
r = j("post", f"/api/statement-lines/{lid3}", json={"create_payment": {"description": "Sample stamps", "category": "other"}})
offers, tx = offered("line.explained (Create payment)", r, "line.explained", "statement_lines")
u = undone("line.explained (Create payment)", offers, tx)
check("line.explained: the payment made from the line is removed with the link, and said so",
      len(q("SELECT id FROM payments")) == n_pay and u.get("removed") == "Sample stamps" and "Sample stamps" in u["words"], u)

# ---------- recon.pair (a company kept here, with a refund out and back the same day) ----------
LA = ACC["LTR"]
write("a made-up refund out and back", *[("""INSERT INTO payments (entity_id, month, account_id, category, description, amount, due_date, paid_date,
                                              paid_source, direction, created_at) VALUES (?, '2026-10', ?, ?, ?, 200, '2026-10-12', '2026-10-12', 'manual', ?, ?)""",
                                          (LTR, LA, cat, desc, way, db.now()))
                                         for cat, desc, way in (("other", "Sample refund out", "out"), ("receipt", "Sample refund back", "in"))],
      ("INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok) VALUES (?, '2026-10', 1000, 1000, ?, 1)", (LA, db.now())))
key = j("get", f"/api/recon/month?entity_id={LTR}&account_id={LA}&month=2026-10")["pairs"][0]["key"]
before = snap("recon_pairs")
r = j("post", "/api/recon/pair", json={"entity_id": LTR, "account_id": LA, "month": "2026-10", "key": key, "reason": "A made-up refund"})
offers, tx = offered("recon.pair (confirmed)", r, "recon.pair", "recon_pairs")
seen.add("recon.pair")
undone("recon.pair (confirmed)", offers, tx)
check("recon.pair: the pair is no longer confirmed, as before", not q("SELECT 1 FROM recon_pairs WHERE confirmed_at IS NOT NULL"), snap("recon_pairs"))
j("post", "/api/recon/pair", json={"entity_id": LTR, "account_id": LA, "month": "2026-10", "key": key, "reason": "A made-up refund"})
before = snap("recon_pairs")
r = j("post", "/api/recon/pair", json={"entity_id": LTR, "account_id": LA, "month": "2026-10", "key": key, "confirmed": False})
offers, tx = offered("recon.pair (no longer confirmed)", r, "recon.pair", "recon_pairs")
undone("recon.pair (no longer confirmed)", offers, tx)
x = q("SELECT * FROM recon_pairs")[0]
check("recon.pair: confirmed again with the reason it had", x["confirmed_at"] and x["reason"] == "A made-up refund"
      and {k: v for k, v in json.loads(next(iter(snap("recon_pairs")["recon_pairs"].values()))).items() if k != "confirmed_at"}
      == {k: v for k, v in json.loads(next(iter(before["recon_pairs"].values()))).items() if k != "confirmed_at"}, x)

# ---------- Setup: every kind of list, added, saved, stopped, in use again, deleted, put back ----------
SETUP = ("entities", "accounts", "payment_types", "doc_types", "guess_words", "hint_words", "filing_words", "parties", "gl_accounts",
         "statutory_accounts", "checklist_items", "checklist_terms", "required_sets")
it = j("post", "/api/setup/checklist", json={"action": "add", "entity_id": KOB, "from_month": M, "fields": {
    "completion": "hand", "title": "Sample stamp duty", "detail": "", "due_offset": 1, "due_day": 9, "docs": []}})
iid = it.get("item_id") or q("SELECT id FROM checklist_items WHERE entity_id = ? ORDER BY id DESC LIMIT 1", (KOB,))[0]["id"]
code = q("SELECT code FROM checklist_items WHERE id = ?", (iid,))[0]["code"]
j("post", "/api/setup/gl_accounts", json={"entity_id": KOB, "fields": {"code": "2100-901", "name": "Sample levy payable"}})
RECORDS = {  # kind: (entity_id, fields to add, fields to save)
    "entities": (None, {"code": "MSB", "name": "Merbah Senja Sdn Bhd"}, {"short_name": "Merbah", "notes": "A made-up note"}),
    "accounts": (KOB, {"label": "Ombak dollar", "bank": "Sample Bank", "currency": "USD"}, {"bank": "Another Sample Bank", "notes": "x"}),
    "payment_types": (None, {"key": "sample_fees", "label": "Sample fees", "direction": "out"}, {"label": "Sample fees paid", "plural": "Sample fees paid"}),
    "doc_types": (None, {"key": "sample_note", "label": "Sample note"}, {"plural": "Sample notes", "pack_order": 7}),
    "guess_words": (None, {"label": "Sample guess", "payment_type": "other", "words": ["SAMPLE TONER"]}, {"words": ["SAMPLE TONER", "SAMPLE INK"]}),
    "hint_words": (None, {"label": "Sample hint", "payment_type": "salary", "words": ["SAMPLE WAGE"]}, {"label": "Sample hint 2"}),
    "filing_words": (None, {"label": "Sample filing", "doc_kind": "invoice", "direction": "out", "words": ["SAMPLE INK"], "checklist_code": code},
                     {"words": ["SAMPLE INK", "SAMPLE PAPER"]}),
    "parties": (None, {"name": "Sample Paper Supplies", "kind": "supplier"}, {"short_name": "Sample Paper", "match_words": ["SAMPLE PAPER"]}),
    "gl_accounts": (KOB, {"code": "6100-901", "name": "Sample stationery", "type": "expense"}, {"name": "Sample stationery and ink"}),
    "statutory_accounts": (KOB, {"kind": "other", "label": "Sample levy", "payable_code": "2100-901"}, {"label": "Sample levy (monthly)", "due_day": 15}),
}
for kind, (eid, add, save) in RECORDS.items():
    tables = SETUP
    before = snap(*tables)
    r = j("post", f"/api/setup/{kind}", json={"entity_id": eid, "fields": add})
    rid = r["id"]
    offers, tx = offered(f"setup.added ({kind})", r, "setup.added", masters.KINDS[kind]["table"])
    undone(f"setup.added ({kind})", offers, tx)
    check(f"setup.added ({kind}): the record is gone, and the rest as it was, byte for byte", snap(*tables) == before)
    rid = j("post", f"/api/setup/{kind}", json={"entity_id": eid, "fields": add})["id"]
    before = snap(*tables)
    r = j("patch", f"/api/setup/{kind}/{rid}", json={"fields": save})
    offers, tx = offered(f"setup.saved ({kind})", r, "setup.saved", masters.KINDS[kind]["table"])
    undone(f"setup.saved ({kind})", offers, tx, f"{masters.KINDS[kind]['label']} ")
    check(f"setup.saved ({kind}): the record is back as it was, through fields_from_row, byte for byte", snap(*tables) == before)
    before = snap(*tables)
    r = j("post", f"/api/setup/{kind}/{rid}/stop", json={"reason": "A made-up reason"})
    offers, tx = offered(f"setup.stopped ({kind})", r, "setup.stopped", masters.KINDS[kind]["table"])
    undone(f"setup.stopped ({kind})", offers, tx)
    check(f"setup.stopped ({kind}): in use again, byte for byte", snap(*tables) == before)
    j("post", f"/api/setup/{kind}/{rid}/stop", json={"reason": "A made-up reason"})
    before = snap(*tables)
    r = j("post", f"/api/setup/{kind}/{rid}/use", json={"reason": "A made-up reason"})
    offers, tx = offered(f"setup.used ({kind})", r, "setup.used", masters.KINDS[kind]["table"])
    undone(f"setup.used ({kind})", offers, tx)
    check(f"setup.used ({kind}): stopped again, byte for byte", snap(*tables) == before)
    j("post", f"/api/setup/{kind}/{rid}/use", json={"reason": "A made-up reason"})
    before = snap(*tables)
    r = j("delete", f"/api/setup/{kind}/{rid}", json={"reason": "A made-up reason"})
    offers, tx = offered(f"setup.deleted ({kind})", r, "setup.deleted", masters.KINDS[kind]["table"])
    undone(f"setup.deleted ({kind})", offers, tx)
    check(f"setup.deleted ({kind}): put back as it was (restore's put back, same id)", snap(*tables) == before)
    # deleted again and put back from Show deleted: that put back's Undo deletes it again
    j("delete", f"/api/setup/{kind}/{rid}", json={"reason": "A made-up reason"})
    row = q("SELECT id FROM audit_row WHERE tbl = ? AND row_key = ? AND op = 'delete' ORDER BY id DESC LIMIT 1", (masters.KINDS[kind]["table"], str(rid)))[0]["id"]
    before = snap(*tables)
    r = j("post", f"/api/setup/restore/{row}", json={"reason": "A made-up reason"})
    offers, tx = offered(f"setup.put_back ({kind})", r, "setup.put_back", masters.KINDS[kind]["table"])
    undone(f"setup.put_back ({kind})", offers, tx)
    check(f"setup.put_back ({kind}): deleted again, byte for byte", snap(*tables) == before)
for k in ("setup.added", "setup.saved", "setup.stopped", "setup.used", "setup.deleted", "setup.put_back"):
    seen.add(k)

# the checklist and the reminders: Item deleted and Reminder deleted, and their put backs
it = j("post", "/api/setup/checklist", json={"action": "add", "entity_id": KOB, "from_month": db.shift_month(M, 1), "fields": {
    "completion": "hand", "title": "Sample stamp tax", "detail": "", "due_offset": 1, "due_day": 9, "docs": []}})
iid = it.get("item_id") or q("SELECT id FROM checklist_items WHERE entity_id = ? ORDER BY id DESC LIMIT 1", (KOB,))[0]["id"]
before = snap("checklist_items", "checklist_terms", "tasks")
r = j("post", "/api/setup/checklist", json={"action": "delete", "entity_id": KOB, "item_id": iid, "reason": "A made-up reason"})
offers, tx = offered("setup.deleted (checklist item)", r, "setup.deleted", "checklist_items")
undone("setup.deleted (checklist item)", offers, tx)
check("setup.deleted (checklist item): put back as it was", snap("checklist_items", "checklist_terms", "tasks") == before)
rm = j("post", "/api/setup/reminders", json={"action": "add", "key": "sample_locker", "kind": "joiner", "short_name": "locker key", "from_month": M,
                                             "fields": {"days": 5, "salary_over": None, "title": "Locker key for {name}", "detail": "Hand it over by {date}.", "docs": []}})
pt = rm.get("id") or q("SELECT id FROM people_tasks WHERE key = 'sample_locker'")[0]["id"]
before = snap("people_tasks", "people_task_terms")
r = j("post", "/api/setup/reminders", json={"action": "delete", "id": pt, "reason": "A made-up reason"})
offers, tx = offered("setup.deleted (reminder)", r, "setup.deleted", "people_tasks")
undone("setup.deleted (reminder)", offers, tx)
check("setup.deleted (reminder): put back as it was", snap("people_tasks", "people_task_terms") == before)
j("post", "/api/setup/reminders", json={"action": "delete", "id": pt, "reason": "A made-up reason"})
row = q("SELECT id FROM audit_row WHERE tbl = 'people_tasks' AND row_key = ? AND op = 'delete' ORDER BY id DESC LIMIT 1", (str(pt),))[0]["id"]
before = snap("people_tasks", "people_task_terms")
r = j("post", f"/api/setup/restore/{row}", json={"reason": "A made-up reason"})
offers, tx = offered("setup.put_back (reminder)", r, "setup.put_back", "people_tasks")
undone("setup.put_back (reminder)", offers, tx)
check("setup.put_back (reminder): deleted again through the reminders' own delete", snap("people_tasks", "people_task_terms") == before)

# ---------- setup.order ----------
ids = [x["id"] for x in q("SELECT id FROM guess_words ORDER BY sort, id")]
before = snap("guess_words")
r = j("post", "/api/setup/guess_words/order", json={"ids": ids[1:] + ids[:1], "was": ids, "moved": ids[0]})
offers, tx = offered("setup.order", r, "setup.order", "guess_words")
seen.add("setup.order")
undone("setup.order", offers, tx)
check("setup.order: the rules are back in their old order, each Order as it was", snap("guess_words") == before)

# ---------- statutory.added: one Undo for every account added ----------
j("post", "/api/setup/gl_accounts", json={"entity_id": KOB, "fields": {"code": "2100-911", "name": "KWSP payable", "type": "liability"}})
j("post", "/api/setup/gl_accounts", json={"entity_id": KOB, "fields": {"code": "2100-912", "name": "SOCSO payable", "type": "liability"}})
before = snap("statutory_accounts")
r = j("post", "/api/statutory/use-suggested", json={"entity_id": KOB})
offers, tx = offered("statutory.added", r, "statutory.added", "statutory_accounts")
seen.add("statutory.added")
check("statutory.added: one offer covers every account added", r["added"] >= 2 and len(offers) == 1
      and len(json.loads(q("SELECT refs FROM undo_offers WHERE id = ?", (offers[0],))[0]["refs"])) == r["added"], r)
u = undone("statutory.added", offers, tx)
check("statutory.added: all of them are taken off again, byte for byte", snap("statutory_accounts") == before
      and u["words"].startswith(f"The {r['added']} statutory accounts are taken off again"), u)

# ---------- statutory.applies ----------
before = snap("entities")
r = j("post", "/api/statutory/applies", json={"entity_id": KOB, "not_applying": ["hrdf"], "reason": "A made-up reason"})
offers, tx = offered("statutory.applies", r, "statutory.applies", "entities")
seen.add("statutory.applies")
undone("statutory.applies", offers, tx)
check("statutory.applies: HRDF applies again, byte for byte", snap("entities") == before)

# ---------- statement.imported and statement.removed (review R31) ----------
import io  # noqa: E402
from hrp import statements  # noqa: E402

TEXT = "\n".join([": 000118822-02", "30/11/26", "BEGINNING BALANCE 500.00", "05/11 SAMPLE STATIONERY HOUSE 40.00- 460.00",
                  "ENDING BALANCE : 460.00"])
keep_reader = statements.PdfReader
statements.PdfReader = lambda f: type("R", (), {"pages": [type("P", (), {"extract_text": lambda self: TEXT})()]})()
try:
    before = snap("statements", "statement_lines", "statement_line_payments", "payments", "accounts")
    r = j("post", "/api/statements", content_type="multipart/form-data",
          data={"file": (io.BytesIO(b"%PDF-1.4 made-up"), "made-up.pdf"), "account_id": str(ACC["LTR"])})
finally:
    statements.PdfReader = keep_reader
offers, tx = offered("statement.imported", r, "statement.imported", "statements")
seen.add("statement.imported")
undone("statement.imported", offers, tx, "The Teratai current November 2026 statement is taken off again")
check("statement.imported: the statement and its lines are gone, the rest byte for byte as before",
      snap("statements", "statement_lines", "statement_line_payments", "payments", "accounts") == before)
before = snap("statements", "statement_lines", "statement_line_payments", "payments", "accounts", "documents")
r = j("post", f"/api/statements/{sid}/remove", json={"entity_id": KOB})
offers, tx = offered("statement.removed", r, "statement.removed", "statements")
seen.add("statement.removed")
undone("statement.removed", offers, tx, "The Ombak current")
check("statement.removed: the statement, its lines and their links are back, byte for byte",
      snap("statements", "statement_lines", "statement_line_payments", "payments", "accounts", "documents") == before)

# ---------- opening.removed (review R35) ----------
j("post", "/api/recon/book-opening", json={"entity_id": KOB, "account_id": ACC["KOB"], "month": "2015-01", "amount": 1234.5})
before = snap("book_openings")
r = j("post", "/api/recon/book-opening/remove", json={"entity_id": KOB, "account_id": ACC["KOB"], "month": "2015-01"})
offers, tx = offered("opening.removed", r, "opening.removed", "book_openings")
seen.add("opening.removed")
undone("opening.removed", offers, tx, "The Ombak current book opening is back as it was")
check("opening.removed: the opening is back, byte for byte", snap("book_openings") == before)

# ---------- payroll.allowance (review R14) ----------
from openpyxl import Workbook  # noqa: E402

wb = Workbook()
ws = wb.active
ws.title = "SX"
for ref, v in (("C8", "Month :"), ("D8", "March 2016"), ("C9", "Name :"), ("D9", "Staff X"), ("C13", "Basic Salary"),
               ("D13", "Employee Deductions"), ("D14", "EPF"), ("E13", "Fixed Allowance"), ("F13", "Net Pay"),
               ("C17", 1000), ("D17", 110), ("E17", 200), ("F17", 1090)):
    ws[ref] = v
sm = wb.create_sheet("Summary")
for ref, v in (("B4", "SALARY FOR THE MONTH OF MARCH 2016"), ("C6", "NAME"), ("F6", "Basic"), ("C8", "Staff X"), ("F8", 1000), ("B9", "Total")):
    sm[ref] = v
buf = io.BytesIO()
wb.save(buf)
j("post", "/api/payroll-check", data={"file": (io.BytesIO(buf.getvalue()), "Sample payroll March 2016.xlsx"), "entity_id": str(KOB),
                                      "month": "2016-03"}, content_type="multipart/form-data")
before, n_checks = snap("payroll_allowances"), len(q("SELECT id FROM payroll_checks"))
r = j("post", "/api/payroll-check/allowance", json={"entity_id": KOB, "month": "2016-03", "heading": "fixedallowance", "wages": "epf", "on": False})
offers, tx = offered("payroll.allowance", r, "payroll.allowance", "payroll_allowances")
seen.add("payroll.allowance")
undone("payroll.allowance", offers, tx, "The Fixed Allowance setting is back as it was")
check("payroll.allowance: the setting is back as it was (the default), and the month's workbook was checked again with it",
      snap("payroll_allowances") == before and len(q("SELECT id FROM payroll_checks")) == n_checks + 2)

# ---------- Setup saves of dated wordings and the like (batch 7 C1; setup_saves_undo_test checks each more closely) ----------
CHK = ("checklist_items", "checklist_terms", "tasks")
before = snap(*CHK)
r = j("post", "/api/setup/checklist", json={"action": "add", "entity_id": KOB, "from_month": M, "fields": {
    "completion": "hand", "title": "Sample fire drill", "detail": "", "due_offset": 1, "due_day": 9, "docs": []}})
offers, tx = offered("checklist.saved", r, "checklist.saved", "checklist_items")
seen.add("checklist.saved")
undone("checklist.saved", offers, tx, "Checklist item Sample fire drill is taken off again")
check("checklist.saved: the item and the month's item it brought in are gone, byte for byte", snap(*CHK) == before)
RM = ("people_tasks", "people_task_terms", "tasks")
pt = q("SELECT id FROM people_tasks ORDER BY id LIMIT 1")[0]["id"]
now = j("get", "/api/setup/reminders")["rules"]
rule = next(x for x in now if x["id"] == pt)
before = snap(*RM)
r = j("post", "/api/setup/reminders", json={"action": "change", "id": pt, "from_month": M, "short_name": rule["short_name"],
                                            "fields": {**{k: rule["now"][k] for k in ("days", "salary_over", "title", "docs")}, "detail": "A made-up detail."}})
offers, tx = offered("reminders.saved", r, "reminders.saved", "people_task_terms")
seen.add("reminders.saved")
undone("reminders.saved", offers, tx)
check("reminders.saved: the reminder's wording is back as it was, byte for byte", snap(*RM) == before)
before = snap("required_sets")
r = j("post", "/api/setup/required", json={"payment_type": "utility", "entity_id": KOB, "docs": ["invoice"], "from_month": M})
offers, tx = offered("required.saved", r, "required.saved", "required_sets")
seen.add("required.saved")
undone("required.saved", offers, tx)
check("required.saved: the sets are back as they were, byte for byte", snap("required_sets") == before)
before = snap("gl_accounts")
r = j("post", "/api/setup/gl_accounts/paste", json={"entity_id": KOB, "text": "Code\tDescription\n6100-951\tSample cleaning supplies\n"})
offers, tx = offered("setup.pasted", r, "setup.pasted", "gl_accounts")
seen.add("setup.pasted")
undone("setup.pasted", offers, tx, "The list is back as it was before the paste")
check("setup.pasted: the account it added is gone, byte for byte", snap("gl_accounts") == before)
EARLY = db.shift_month(M, -3)
j("post", "/api/months/open", json={"entity_id": LTR, "month": EARLY})
j("post", f"/api/entities/{LTR}/first-month", json={"month": db.shift_month(M, -2)})
TID = ("payments", "tasks", "budget_lines", "payment_lines")
before = snap(*TID)
r = j("post", "/api/months/tidy", json={"entity_id": LTR, "reason": "A made-up reason"})
offers, tx = offered("months.tidied", r, "months.tidied", "tasks")
seen.add("months.tidied")
undone("months.tidied", offers, tx, "The payments and checklist items Tidy up removed are back")
check("months.tidied: what Tidy up removed is back, byte for byte", snap(*TID) == before)
j("post", f"/api/entities/{LTR}/first-month", json={"month": None})
from hrp import sqlfetch  # noqa: E402
write("a confirmed printed company name", ("INSERT INTO sql_company_names (entity_id, name_key, name, confirmed_at) VALUES (?, ?, ?, ?)",
                                            (KOB, sqlfetch._key("SAMPLE OMBAK PRINTED (2026)"), "SAMPLE OMBAK PRINTED (2026)", db.now())))
nid = j("get", f"/api/setup/entities/{KOB}/sql-names")["names"][0]["id"]
before = snap("sql_company_names")
r = j("delete", f"/api/setup/entities/{KOB}/sql-names/{nid}", json={})
offers, tx = offered("names.removed", r, "names.removed", "sql_company_names")
seen.add("names.removed")
undone("names.removed", offers, tx)
check("names.removed: the name is kept for the company again, byte for byte", snap("sql_company_names") == before)
from PIL import Image  # noqa: E402

img = io.BytesIO()
Image.new("RGB", (40, 20), (30, 60, 90)).save(img, "PNG")
before = snap("entities")
r = j("post", f"/api/setup/entities/{KOB}/image/signature", data={"file": (io.BytesIO(img.getvalue()), "Sample signature.png"), "entity_id": str(KOB)},
      content_type="multipart/form-data")
offers, tx = offered("image.saved", r, "image.saved", "entities")
seen.add("image.saved")
undone("image.saved", offers, tx, "The signature on KOB's invoices is back as it was")
check("image.saved: the company has no signature again, byte for byte", snap("entities") == before)

# ---------- Recurring, Budget lines, a payment's figures, a bank line explained again (batch 7 C2; payment_saves_undo_test checks each more closely) ----------
C2 = ("payees", "advances", "payments", "budget_lines", "payment_lines", "statement_lines", "statement_line_payments")
before = snap(*C2)
r = j("post", "/api/payees", json={"entity_id": KOB, "name": "Sample Aircon Service", "desc_template": "Sample aircon {month}",
                                   "category": "utility", "amount": 75, "due_day": 11, "account_id": ACC["KOB"]})
offers, tx = offered("payee.saved", r, "payee.saved", "payees")
seen.add("payee.saved")
undone("payee.saved", offers, tx, "Sample Aircon Service is taken off again")
check("payee.saved: the recurring payment and the month's payment it brought in are gone, byte for byte", snap(*C2) == before)
bl = j("post", "/api/budget/lines", json={"entity_id": KOB, "month": M, "description": "Sample filter", "amount": 15, "currency": "MYR"})["result"]
before = snap(*C2)
r = j("patch", f"/api/budget/lines/{bl}", json={"amount": 18})
offers, tx = offered("budget.line", r, "budget.line", "budget_lines")
seen.add("budget.line")
undone("budget.line", offers, tx, "The budget line Sample filter is back as it was")
check("budget.line: the line is back as it was, byte for byte", snap(*C2) == before)
before = snap(*C2)
r = j("patch", f"/api/payments/{pid}", json={"amount": 37, "category": "utility"})
offers, tx = offered("payment.changed", r, "payment.changed", "payments")
seen.add("payment.changed")
undone("payment.changed", offers, tx, "Sample courier is back as it was")
check("payment.changed: the amount, type and the account lines that followed are back, byte for byte", snap(*C2) == before)
lid4, = write("a made-up line explained", ("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, status, note) "
                                           "VALUES (?, 4, ?, 'SAMPLE FEE', -3, 0, 'no_docs', 'A made-up fee')", (sid, day(9))))
before = snap(*C2)
r = j("post", f"/api/statement-lines/{lid4}", json={"status": "no_docs", "note": "A made-up bank charge"})
offers, tx = offered("line.reexplained", r, "line.reexplained", "statement_lines")
seen.add("line.reexplained")
undone("line.reexplained", offers, tx, "The bank line is back as it was explained before")
check("line.reexplained: the line is explained as before, byte for byte", snap(*C2) == before)

# ---------- settings.saved ----------
before = snap("app_settings")
r = j("patch", "/api/setup/settings", json={"values": {"organisation_name": "Sample Group of Companies"}})
offers, tx = offered("settings.saved", r, "settings.saved", "app_settings")
seen.add("settings.saved")
undone("settings.saved", offers, tx, "General settings is back as it was")
check("settings.saved: the setting is back as it was, byte for byte, and in use as it was",
      snap("app_settings") == before and j("get", "/api/setup/settings")["values"]["organisation_name"] == json.loads(
          json.loads(next(v for k, v in before["app_settings"].items() if k == "organisation_name"))["value"]))

last = last_tx()["id"]
items = {x["id"]: x["text"] for x in j("get", "/api/overview/activity")["items"]}
check("Recent activity on the Overview says 'Undid a change', with no figure or name", items.get(last) == "Undid a change", items.get(last))
logged = q("SELECT what FROM activity ORDER BY id DESC LIMIT 1")[0]["what"]
check("the activity log says which entry was undone, in words, with no figure or name",
      logged == f"Undid entry {tx['id']} (general settings saved)", logged)

# ---------- every kind was made and undone; the trail checks out ----------
check("every kind of Undo the server knows was made and undone here", seen == set(undo.KINDS), set(undo.KINDS) - seen)
con = db.connect()
try:
    v = audit.verify(con)
    rp = auditread.replay(con)
finally:
    con.close()
check("the hash chain checks out after all the undos", v["ok"], v["problems"])
check("...and every record agrees with the trail", rp["count"] == 0, rp["problems"][:3])
check("the README lists undo_test and describes Undo",
      "undo_test" in (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
      and "## Undo" in (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8"))

if failures:
    print(f"\n{len(failures)} FAILED")
    sys.exit(1)
print("\nAll undo checks passed.")
