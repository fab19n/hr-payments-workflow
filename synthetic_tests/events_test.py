"""Notifications (slice 10, hrp/events.py, design/canvas/Notifications.dc.html): the events written by the actions they tell of,
on made-up records only.

Checks:
- update 47 makes the events table and the read marker, both empty; events is in the audit trail with its capture trigger and the
  guards that refuse UPDATE and DELETE ("The notifications can't be changed."); the read marker has no trigger and no baseline rows;
- each action raises exactly one event, sealed in the action's own audit trail entry: a bank statement imported, an SQL listing
  imported, a document uploaded (to a payment or a checklist item), the audit trail checked (intact, or with problems), a backup made
  (plain, encrypted and kept here, copied, or its copy failed);
- a refused action, and one rolled back after its event was written, leave no event;
- an SQL voucher changed in SQL whose earlier entry is linked to a payment raises one event, once however many fetches see it, with no
  figure for any payment (PCB included) and a person's pay named by its type and month only;
- an upload's event never names the file or its document type, and names a pay or zakat payment by its type and month only;
- a backup's event names the folder by its last part only, never a path;
- the computed row "The audit trail needs attention": there while changes made outside the app wait, unread again when their number
  changes, gone once they are accepted;
- Recent activity says nothing of notifications;
- records older than update 47 (MIGRATIONS cut at 46): no event is written and the bell is empty, and nothing fails.

Run: .venv\\Scripts\\python -m synthetic_tests.events_test
"""
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-events-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

import hrp.app as hrp_app  # noqa: E402
from hrp import config, db, overview  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
assert config.BACKUP_DIR.resolve().is_relative_to(tmp.resolve()), "backups go only into this test's temp folder"
config.SETTINGS.pop("backup_dir", None)

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "VRX", "name": "Vireo Rux Sdn Bhd", "accounts": [{"label": "Main current", "bank": "Sample Bank", "number": "000-123456-77"}]},
    {"code": "VRN", "name": "Vireo Nook Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Nook current", "bank": "Sample Bank", "number": "000-654321-88"}]},
]}), encoding="utf-8")
db.init()

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail:
            print("     " + str(detail)[:700])


client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(method, path, **kw):
    return getattr(client, method)(BASE + path, headers=H, **kw)


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:400])
    return r.get_json()


def q(sql, args=()):
    with db.connect() as c:
        return [dict(r) for r in c.execute(sql, args)]


def a_pdf(text):
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "", 12)
    pdf.cell(0, 10, text)
    return bytes(pdf.output())


VRX = q("SELECT id FROM entities WHERE code = 'VRX'")[0]["id"]
VRN = q("SELECT id FROM entities WHERE code = 'VRN'")[0]["id"]
ACC = q("SELECT id FROM accounts WHERE entity_id = ?", (VRX,))[0]["id"]
MONTH = "2026-10"


def evs():
    return q("SELECT * FROM events ORDER BY id")


def entry_of(eid):
    """The audit trail entry the event's row was sealed in: its action."""
    r = q("""SELECT t.action, t.id FROM audit_row r JOIN audit_tx t ON t.token = r.token
             WHERE r.tbl = 'events' AND r.row_key = ? AND r.op = 'insert'""", (str(eid),))
    return r[0] if r else None


def new_since(n):
    return evs()[n:]


# ---------- update 47 ----------
check("the records are at the latest update", q("PRAGMA user_version")[0]["user_version"] == len(db.MIGRATIONS) >= 47)
tables = {r["name"]: r["sql"] for r in q("SELECT name, sql FROM sqlite_master WHERE type = 'table'")}
check("update 47 makes the events table and the read marker", "events" in tables and "event_reads" in tables)
check("...both empty to begin with", not evs() and not q("SELECT * FROM event_reads"))
trig = {r["name"]: r["sql"] for r in q("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'")}
check("events is captured by the audit trail (an insert trigger) and append-only (guards on UPDATE and DELETE)",
      "audit_events_i" in trig and "audit_guard_events_u" in trig and "audit_guard_events_d" in trig
      and "audit_events_u" not in trig and "audit_events_d" not in trig and "The notifications can''t be changed." in trig["audit_guard_events_u"])
check("the read marker has no trigger and no rows in the trail", not [n for n in trig if "event_reads" in n]
      and not q("SELECT 1 FROM audit_row WHERE tbl IN ('event_reads', 'events')"))
check("the other append-only guards' words are as they were",
      "The activity log can''t be changed." in trig["audit_guard_activity_u"] and "The audit trail can''t be changed." in trig["audit_guard_audit_tx_d"])
idx = {r["name"]: r["sql"] for r in q("SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name = 'events'")}
check("events has the dedupe index (unique, only where there is a key) and the company index",
      "events_dedupe" in idx and "UNIQUE" in idx["events_dedupe"] and "WHERE dedupe IS NOT NULL" in idx["events_dedupe"] and "events_entity" in idx)
check("events has no foreign key on its company (a company can still be deleted) and no AUTOINCREMENT",
      not q("PRAGMA foreign_key_list(events)") and "AUTOINCREMENT" not in tables["events"].upper())

# ---------- a document uploaded ----------
pay = lambda d, cat="other", ent=VRX: j("post", "/api/payments", json={"entity_id": ent, "month": MONTH, "description": d, "amount": 420.5,  # noqa: E731
                                                                     "category": cat})["id"]
P_RENT = pay("Studio rent for the annex")
P_SAL = pay("Salary October - Orrin Talvane", "salary")
P_ZAK = pay("Zakat for October - sample", "statutory")


def upload(name, doc_type="invoice", **owner):
    return call("post", "/api/upload", data={"file": (io.BytesIO(a_pdf(name)), name), "doc_type": doc_type, **{k: str(v) for k, v in owner.items()}},
                content_type="multipart/form-data")


n0 = len(evs())
r = upload("orrin-medical-cert-2026.pdf", payment_id=P_RENT)
got = new_since(n0)
check("an upload to a payment raises exactly one event", r.status_code == 200 and len(got) == 1, (r.status_code, got))
e = got[0]
check("...in the upload's own audit trail entry", entry_of(e["id"]) and entry_of(e["id"])["action"] == "POST /api/upload", entry_of(e["id"]))
check("...'Document uploaded to' the payment, naming its company and month",
      e["title"] == "Document uploaded to Studio rent for the annex" and e["body"] == "VRX · Payment for October 2026." and e["tone"] == "ok"
      and e["kind"] == "upload" and e["entity_id"] == VRX and e["glyph"] == "upload", e)
check("...never the file's name or its document type", "medical" not in (e["title"] + e["body"]).lower() and "orrin" not in (e["title"] + e["body"]).lower()
      and "invoice" not in (e["title"] + e["body"]).lower(), e)
check("...and it opens the payment", json.loads(e["go"]) == {"view": "entity", "entity_id": VRX, "month": MONTH, "payment_id": P_RENT}, e["go"])
n0 = len(evs())
upload("payslip.pdf", "payslip", payment_id=P_SAL)
upload("zakat-slip.pdf", payment_id=P_ZAK)
sal, zak = new_since(n0)
check("an upload to a salary payment names it by its type and month only, never the person in its description",
      sal["title"] == "Document uploaded to Salary, October 2026" and "Orrin" not in sal["title"] + sal["body"] and "Talvane" not in sal["title"] + sal["body"], sal)
check("...and a zakat payment too", zak["title"].startswith("Document uploaded to Statutory") and zak["title"].endswith(", October 2026") and "Zakat" not in zak["title"], zak)
with db.connect() as c_:  # a checklist item of the month (made-up)
    c_.arm("user", "Test: a checklist item")
    c_.execute("INSERT INTO tasks (entity_id, month, code, title, detail, due_date, required_docs, sort) VALUES (?, ?, 'test-item', ?, '', ?, '[]', 1)",
               (VRX, MONTH, "Quarterly fire drill record", "2026-10-28"))
task = q("SELECT id, title FROM tasks WHERE entity_id = ? AND month = ? ORDER BY id LIMIT 1", (VRX, MONTH))
if task:
    n0 = len(evs())
    upload("item.pdf", "other", task_id=task[0]["id"])
    t = new_since(n0)
    check("an upload to a checklist item names the item and opens it on the Monthly checklist",
          len(t) == 1 and t[0]["title"] == f"Document uploaded to {task[0]['title']}" and t[0]["body"] == "VRX · Checklist item for October 2026."
          and json.loads(t[0]["go"]) == {"view": "checklist", "entity_id": VRX, "month": MONTH, "task_id": task[0]["id"]}, t)
else:
    check("the month has a checklist item to upload to", False)
n0 = len(evs())
r = upload("x.pdf", "no-such-type", payment_id=P_RENT)
check("a refused upload raises no event", r.status_code == 400 and len(evs()) == n0, r.status_code)

# rolled back after its event was written: the request fails before its commit, and the event goes with the document
keep = hrp_app._upload_event


def failing(*a, **kw):
    keep(*a, **kw)
    raise sqlite3.OperationalError("disk I/O error (made up by the test)")


hrp_app._upload_event = failing
docs0, n0 = len(q("SELECT id FROM documents")), len(evs())
r = upload("late.pdf", payment_id=P_RENT)
hrp_app._upload_event = keep
check("an upload that fails after its event was written leaves neither the document nor the event",
      r.status_code == 500 and len(evs()) == n0 and len(q("SELECT id FROM documents")) == docs0, r.status_code)

# ---------- the events can't be changed ----------
for stmt in ("UPDATE events SET title = 'Changed' WHERE id = 1", "DELETE FROM events WHERE id = 1"):
    try:
        with sqlite3.connect(config.DB_PATH) as raw:
            raw.execute(stmt)
        refused = None
    except sqlite3.DatabaseError as ex:
        refused = str(ex)
    check(f"{stmt.split()[0]} on events is refused: the notifications can't be changed", refused == "The notifications can't be changed.", refused)

# ---------- a bank statement imported ----------
LINES = [{"date": "2026-10-03", "description": "TRF STUDIO RENT", "amount": -420.5, "balance": 9579.5},
         {"date": "2026-10-09", "description": "SERVICE CHARGE", "amount": -5.0, "balance": 9574.5},
         {"date": "2026-10-20", "description": "TRF IN", "amount": 300.0, "balance": 9874.5}]
info = {"account_number": "000-123456-77", "statement_date": "2026-10-31", "opening": 10000.0, "closing": 9874.5, "total_debits": 425.5,
        "total_credits": 300.0, "check_ok": True, "lines": LINES}
keep_parse = hrp_app.statements.parse_maybank
hrp_app.statements.parse_maybank = lambda data: json.loads(json.dumps(info))


def statement(acct):
    return call("post", "/api/statements", data={"file": (io.BytesIO(a_pdf("statement")), "stmt.pdf"), "account_id": str(acct)},
                content_type="multipart/form-data")


n0 = len(evs())
r = statement(ACC)
got = new_since(n0)
check("a statement imported raises exactly one event, in the import's entry",
      r.status_code == 200 and len(got) == 1 and entry_of(got[0]["id"])["action"] == "POST /api/statements", (r.status_code, got))
s = got[0]
check("...'<Month> statement imported', with its company, account, lines and how many matched",
      s["title"] == "October 2026 statement imported" and s["body"] == f"VRX · Main current · 3 lines, {r.get_json()['matched']} matched." and s["tone"] == "ok", s)
check("...never the account's number", "123456" not in s["title"] + s["body"], s)
check("...and it opens the account's month on Bank", json.loads(s["go"]) == {"view": "bank", "entity_id": VRX, "month": MONTH, "account_id": ACC}, s["go"])
n0 = len(evs())
r = statement(ACC)
check("a statement refused (already imported) raises none", r.status_code == 400 and len(evs()) == n0, r.status_code)
ACC_N = q("SELECT id FROM accounts WHERE entity_id = ?", (VRN,))[0]["id"]
info.update(account_number="000-654321-88", check_ok=False)
n0 = len(evs())
statement(ACC_N)
u = new_since(n0)
check("a statement whose totals don't add up says so, in warn", len(u) == 1 and u[0]["tone"] == "warn" and "totals don't add up" in u[0]["body"]
      and u[0]["body"].startswith("VRN · Nook current · 3 lines"), u)
hrp_app.statements.parse_maybank = keep_parse

# ---------- SQL ----------


def packet(rows):
    def attrs(r):
        return " ".join('%s="%s"' % (k, v) for k, v in r.items())
    return ('<?xml version="1.0" standalone="yes"?><DATAPACKET Version="2.0"><METADATA><FIELDS/><PARAMS/></METADATA><ROWDATA>'
            + "".join("<ROW %s/>" % attrs(r) for r in rows) + "</ROWDATA></DATAPACKET>")


def pv(no, key, day, amount, desc):
    return {"DOCKEY": key, "DOCNO": no, "DOCTYPE": "PV", "DOCDATE": day, "DESCRIPTION": desc, "DOCAMT": f"{amount:.2f}",
            "CANCELLED": "FALSE", "PAYMENTMETHODDESC": "BANK-EXAMPLE 0001", "DR": "0.00", "CR": f"{amount:.2f}"}


def paste(*rows):
    pre = j("post", "/api/sql/preview", json={"entity_id": VRX, "text": packet(rows)})
    return j("post", "/api/sql/apply", json={"token": pre["token"], "header_row": pre["header_row"], "mapping": pre["mapping"], "links": {}})


def entry(no, amount):
    return q("SELECT * FROM sql_entries WHERE doc_no = ? AND amount = ?", (no, amount))[0]


n0 = len(evs())
first = paste(pv("PV2610-101", "901", "20261015", 1163.20, "EXAMPLE POWER"), pv("PV2610-102", "902", "20261016", 2875.00, "SALARY OCTOBER ORRIN TALVANE"),
              pv("PV2610-103", "903", "20261017", 612.40, "PCB OCTOBER"), pv("PV2610-104", "904", "20261018", 77.00, "EXAMPLE WATER"))
got = new_since(n0)
check("an SQL listing imported raises exactly one event, in the import's entry",
      len(got) == 1 and got[0]["kind"] == "sql_listing" and entry_of(got[0]["id"])["action"] == "POST /api/sql/apply", got)
check("...'SQL listing imported' with its counts only", got[0]["title"] == "SQL listing imported" and got[0]["body"] == "VRX · 4 entries added, 0 linked."
      and json.loads(got[0]["go"]) == {"view": "sql", "entity_id": VRX, "month": MONTH}, got[0])
pids = {}
for no, amount in (("PV2610-101", 1163.20), ("PV2610-102", 2875.00), ("PV2610-103", 612.40), ("PV2610-104", 77.00)):
    j("post", f"/api/sql/entries/{entry(no, amount)['id']}", json={"create_payment": {}})
    pids[no] = entry(no, amount)["payment_id"]
j("patch", f"/api/payments/{pids['PV2610-102']}", json={"category": "salary"})
check("payments are made from the four vouchers (the salary one of a pay type)", all(pids.values())
      and q("SELECT category FROM payments WHERE id = ?", (pids["PV2610-102"],))[0]["category"] == "salary")
n0 = len(evs())
again = paste(pv("PV2610-101", "901", "20261015", 1136.20, "EXAMPLE POWER"), pv("PV2610-102", "902", "20261016", 2975.00, "SALARY OCTOBER ORRIN TALVANE"),
              pv("PV2610-103", "903", "20261017", 652.40, "PCB OCTOBER"), pv("PV2610-104", "904", "20261021", 77.00, "EXAMPLE WATER"))
got = new_since(n0)
by = {x["kind"]: [] for x in got}
for x in got:
    by[x["kind"]].append(x)
check("fetched again after edits in SQL: one listing event and one for each linked voucher changed",
      again.get("changed_linked") == 4 and len(by.get("sql_listing", [])) == 1 and len(by.get("sql_amount", [])) == 3 and len(by.get("sql_changed", [])) == 1, (again, got))
check("...each in the import's own entry", all(entry_of(x["id"])["action"] == "POST /api/sql/apply" for x in got) and len({entry_of(x["id"])["id"] for x in got}) == 1)
titles = sorted(x["title"] for x in by["sql_amount"])
check("...'SQL amount changed for' the payment, a person's pay by its type and month only",
      titles == sorted(["SQL amount changed for EXAMPLE POWER", "SQL amount changed for PCB OCTOBER", "SQL amount changed for Salary, October 2026"]), titles)
check("...a voucher changed only in its date says it was changed, not its amount",
      by["sql_changed"][0]["title"] == "SQL voucher changed for EXAMPLE WATER" and "PV2610-104 was changed in SQL" in by["sql_changed"][0]["body"], by["sql_changed"])
words = " ".join(x["title"] + " " + (x["body"] or "") for x in got)
check("...with no figure of any payment or voucher (PCB and the salary included), and never the person's name",
      not re.search(r"\d[\d,]*\.\d\d", words) and not any(a in words for a in ("1163", "1,163", "1136", "2875", "2,875", "2975", "612", "652"))
      and "ORRIN" not in words.upper() and "TALVANE" not in words.upper(), words)
check("...each opens SQL import for the voucher's month", all(json.loads(x["go"])["view"] == "sql" for x in got))
n0 = len(evs())
paste(pv("PV2610-101", "901", "20261015", 1136.20, "EXAMPLE POWER"), pv("PV2610-102", "902", "20261016", 2975.00, "SALARY OCTOBER ORRIN TALVANE"),
      pv("PV2610-103", "903", "20261017", 652.40, "PCB OCTOBER"), pv("PV2610-104", "904", "20261021", 77.00, "EXAMPLE WATER"))
paste(pv("PV2610-105", "905", "20261022", 15.00, "EXAMPLE STAMPS"))
check("fetched a third and a fourth time (the fourth adds a voucher, so the changed ones are looked at again): no change is told twice",
      [x["kind"] for x in new_since(n0)] == ["sql_listing", "sql_listing"] and len(q("SELECT 1 FROM events WHERE dedupe LIKE 'sqlchg:%'")) == 4,
      [(x["kind"], x["title"]) for x in new_since(n0)])

# ---------- the audit trail checked ----------
n0 = len(evs())
out = j("post", "/api/audit/check", json={})
got = new_since(n0)
check("the audit trail checked raises exactly one event, in the check's entry",
      len(got) == 1 and entry_of(got[0]["id"])["action"] == "POST /api/audit/check", got)
check("...'Audit trail checked', its entries, chain intact", got[0]["title"] == "Audit trail checked"
      and got[0]["body"] == f"{out['checked']:,} entries, chain intact." and got[0]["tone"] == "ok" and got[0]["entity_id"] is None
      and json.loads(got[0]["go"]) == {"view": "trail"}, got[0])

# ---------- backups ----------
PW = "sample backup phrase here"


def backup(**body):
    n = len(evs())
    r = j("post", "/api/backup", json=body)
    got = new_since(n)
    return r, got


r, got = backup()
check("a plain backup raises one event: made, not encrypted so not tested, on this PC only",
      len(got) == 1 and got[0]["title"] == "Backup made" and got[0]["body"] == "Not encrypted, so it was not tested. Kept on this PC only."
      and entry_of(got[0]["id"])["action"] == "POST /api/backup" and json.loads(got[0]["go"]) == {"view": "settings"}, got)
r, got = backup(password=PW)
check("an encrypted backup with no backup folder: made and checked, kept on this PC only",
      len(got) == 1 and got[0]["title"] == "Encrypted backup made and checked" and got[0]["body"] == "Kept on this PC only." and got[0]["tone"] == "ok", got)
offsite = tmp / "elsewhere" / "Offsite Copies"
config.SETTINGS["backup_dir"] = str(offsite)
r, got = backup(password=PW)
check("copied to the backup folder: the folder's last part only, never its path",
      len(got) == 1 and got[0]["body"] == "Copied to the Offsite Copies backup folder." and str(tmp) not in got[0]["body"] and "\\" not in got[0]["body"], got)
blocker = tmp / "a file, not a folder"
blocker.write_text("x")
config.SETTINGS["backup_dir"] = str(blocker / "Inner")
r, got = backup(password=PW)
check("a copy that failed: in warn, the folder's last part only",
      "warning" in r and len(got) == 1 and got[0]["tone"] == "warn" and got[0]["body"] == "Kept on this PC only: copying it to the Inner backup folder failed."
      and str(tmp) not in got[0]["body"], (r, got))
config.SETTINGS.pop("backup_dir", None)
n0 = len(evs())
call("post", "/api/backup", json={"password": "short"})
check("a backup refused (a short password) raises none", len(evs()) == n0)

# ---------- the computed row: the audit trail needs attention ----------
lst = j("get", "/api/events")
check("with nothing made outside the app there is no attention row", not any(x.get("computed") for x in lst["rows"]))
with sqlite3.connect(config.DB_PATH) as raw:
    raw.execute("UPDATE payments SET notes = 'edited outside' WHERE id = ?", (P_RENT,))
lst = j("get", "/api/events")
top = lst["rows"][0]
check("a change made outside the app: 'The audit trail needs attention' on top, bad, unread, opening the audit trail",
      top.get("computed") and top["title"] == "The audit trail needs attention" and top["tone"] == "bad" and top["unread"]
      and top["body"] == "1 change was made to the records outside this app." and top["go"] == {"view": "trail"} and top["id"].startswith("trail:1:"), top)
key1 = top["id"]
n_unread = lst["unread"]
check("...counted in the unread number", j("get", "/api/events/count")["unread"] == n_unread >= 1)
check("...and never stored", not q("SELECT 1 FROM events WHERE kind = 'trail'"))
n_stored = q("SELECT COUNT(*) AS n FROM events")[0]["n"]
last_id = [x["id"] for x in lst["rows"] if not x.get("computed")][-1]
later = j("get", f"/api/events?before={last_id}")
check("the total counts stored events only, with the attention row on top or not, so a later page gives the same total as the first",
      lst["total"] == n_stored and later["total"] == n_stored and not any(x.get("computed") for x in later["rows"]), (lst["total"], later["total"], n_stored))
j("post", "/api/events/read", json={"ids": [top["id"]]})
check("marked read, it stays, read", (lambda r: r["rows"][0]["id"] == key1 and not r["rows"][0]["unread"] and r["unread"] == n_unread - 1)(j("get", "/api/events")))
with sqlite3.connect(config.DB_PATH) as raw:
    raw.execute("UPDATE payments SET notes = 'edited outside again' WHERE id = ?", (P_RENT,))
lst = j("get", "/api/events")
check("...another change made outside: it says 2 and is unread again", lst["rows"][0]["id"].startswith("trail:2:") and lst["rows"][0]["unread"]
      and lst["rows"][0]["body"] == "2 changes were made to the records outside this app." and lst["unread"] == n_unread, lst["rows"][0])
upto = q("SELECT MAX(id) AS m FROM audit_row WHERE token IS NULL")[0]["m"]
j("post", "/api/audit/accept-outside", json={"reason": "Test: a made-up edit", "upto_id": upto})
lst = j("get", "/api/events")
check("...accepted with a reason, it is gone", not any(x.get("computed") for x in lst["rows"]), lst["rows"][:1])
# read, accepted, then one more change made outside: the same count as the one read before, but new, so unread again
lst = j("get", "/api/events")
n_unread = lst["unread"]
with sqlite3.connect(config.DB_PATH) as raw:
    raw.execute("UPDATE payments SET notes = 'edited outside once more' WHERE id = ?", (P_RENT,))
j("post", "/api/events/read", json={"ids": [j("get", "/api/events")["rows"][0]["id"]]})
upto = q("SELECT MAX(id) AS m FROM audit_row WHERE token IS NULL")[0]["m"]
j("post", "/api/audit/accept-outside", json={"reason": "Test: a made-up edit", "upto_id": upto})
with sqlite3.connect(config.DB_PATH) as raw:
    raw.execute("UPDATE payments SET notes = 'and edited outside again' WHERE id = ?", (P_RENT,))
lst = j("get", "/api/events")
check("a change made outside after one read and accepted: 1 change again, unread, and counted (never taken as the one read)",
      lst["rows"][0].get("computed") and lst["rows"][0]["body"] == "1 change was made to the records outside this app." and lst["rows"][0]["unread"]
      and lst["unread"] == n_unread + 1 and j("get", "/api/events/count")["unread"] == n_unread + 1, (lst["rows"][0], lst["unread"], n_unread))
upto = q("SELECT MAX(id) AS m FROM audit_row WHERE token IS NULL")[0]["m"]
j("post", "/api/audit/accept-outside", json={"reason": "Test: a made-up edit", "upto_id": upto})

# ---------- the audit check with problems ----------
with sqlite3.connect(config.DB_PATH) as raw:
    raw.execute("DROP TRIGGER audit_payments_u")
n0 = len(evs())
out = j("post", "/api/audit/check", json={})
got = new_since(n0)
check("a check that finds problems raises one event in bad: checked, problems found",
      not out["ok"] and len(got) == 1 and got[0]["tone"] == "bad" and got[0]["title"] == "Audit trail checked: problems found"
      and re.fullmatch(r"[\d,]+ entries checked, \d+ problems? found\. Open the audit trail to see them\.", got[0]["body"]), got)
with db.connect() as c_:  # the trigger back (as start-up puts it back)
    from hrp import audit as audit_
    audit_.ensure_triggers(c_)

# ---------- Recent activity ----------
with db.connect() as c_:
    act = overview.activity(c_)
check("Recent activity says nothing of notifications (an upload is told as the upload)",
      act and not any("notification" in a["text"].lower() for a in act), [a["text"] for a in act][:8])

# ---------- records older than update 47 ----------
old_dir = Path(tempfile.mkdtemp(prefix="hrp-events-old-test-"))
SCRIPT = r"""
import io, json, os, sys
from hrp import db, config
assert str(config.DATA_DIR) == os.environ["HRP_DATA_DIR"]
db.MIGRATIONS = db.MIGRATIONS[:46]
(config.DATA_DIR / "seed.json").write_text(json.dumps({"entities": [{"code": "OLQ", "name": "Old Quill Sdn Bhd", "accounts": [{"label": "Old current", "bank": "Sample Bank", "number": "000-1"}]}]}))
db.init()
from hrp.app import app
from fpdf import FPDF
c = app.test_client(); B = "http://127.0.0.1:%s" % config.SETTINGS["port"]; H = {"X-HRP": "1"}
eid = 1
pid = c.post(B + "/api/payments", headers=H, json={"entity_id": eid, "month": "2026-10", "description": "Old studio rent", "category": "other"}).get_json()["id"]
pdf = FPDF(); pdf.add_page(); pdf.set_font("Helvetica", "", 12); pdf.cell(0, 10, "x")
up = c.post(B + "/api/upload", headers=H, data={"file": (io.BytesIO(bytes(pdf.output())), "a.pdf"), "doc_type": "invoice", "payment_id": str(pid)}, content_type="multipart/form-data")
chk = c.post(B + "/api/audit/check", headers=H, json={})
out = {"version": db.connect().execute("PRAGMA user_version").fetchone()[0], "upload": up.status_code, "check": chk.status_code,
       "list": c.get(B + "/api/events", headers=H).get_json(), "count": c.get(B + "/api/events/count", headers=H).get_json(),
       "read": c.post(B + "/api/events/read", headers=H, json={"all": True}).status_code,
       "read_ids": c.post(B + "/api/events/read", headers=H, json={"ids": [1]}).status_code,
       "tables": [r[0] for r in db.connect().execute("SELECT name FROM sqlite_master WHERE name IN ('events', 'event_reads')")]}
print(json.dumps(out))
"""
env = {k: v for k, v in os.environ.items() if k != "HRP_PORT"}
env["HRP_DATA_DIR"] = str(old_dir)
res = subprocess.run([sys.executable, "-c", SCRIPT], capture_output=True, text=True, env=env, cwd=str(Path(__file__).resolve().parents[1]), timeout=300)
try:
    old = json.loads(res.stdout.strip().splitlines()[-1])
except Exception:
    old = {"error": (res.stdout + res.stderr)[-800:]}
check("records older than update 47: uploads and the check work, no event is written, and the bell is empty",
      old.get("version") == 46 and old.get("upload") == 200 and old.get("check") == 200 and old.get("tables") == []
      and old.get("list") == {"rows": [], "unread": 0, "more": False, "total": 0} and old.get("count") == {"unread": 0}
      and old.get("read") == 200 and old.get("read_ids") == 200, old)

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "events_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
