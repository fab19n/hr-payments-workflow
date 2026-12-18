"""Undo of the Setup saves that had none (batch 7 C1, owner: "add undo"), on made-up records only.

Checks, through the app's own routes:
- a checklist item added, changed, stopped (with the months' checklist items it brought into line), a reminder added and
  changed, required documents saved (one type, and the grid's several), a pasted list, Tidy up, a printed company name
  removed, and a company's logo uploaded and taken off each offer an Undo (hrp/undo.py's kinds checklist.saved,
  reminders.saved, required.saved, setup.pasted, months.tidied, names.removed, image.saved), and the Undo puts the records
  back as they were, byte for byte (each row's json_object as the audit trail records it);
- a preview carries no Undo;
- the Undo is refused, with nothing changed, once the month the change runs from is filed since (and works again once it is
  reopened, within the 2 minutes), once the record was changed again since, and for a printed name once a company took it since;
- a chart of accounts pasted with a child row before its parent's, or an account already there put under a new parent,
  is undone (each account deleted before the one it sits under);
- a payment Tidy up removed comes back with a new voucher number: the one cancelled stays cancelled, never given again;
- the hash chain checks out and every record agrees with the trail (auditread.replay).

Run: .venv\\Scripts\\python -m synthetic_tests.setup_saves_undo_test
"""
import io
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-setup-saves-undo-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from PIL import Image  # noqa: E402

from hrp import audit, auditread, config, db, sqlfetch  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "KOB", "name": "Kestrel Ombak Sdn Bhd", "accounts": [{"label": "Ombak current", "bank": "Sample Bank", "number": "000-118822-01"}]},
    {"code": "LTR", "name": "Lunar Teratai Sdn Bhd", "uses_sql": False,
     "accounts": [{"label": "Teratai current", "bank": "Sample Bank", "number": "000-118822-02"}]},
    {"code": "MSR", "name": "Merbah Senja Sdn Bhd", "accounts": [{"label": "Senja current", "bank": "Sample Bank", "number": "000-118822-03"}]},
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


def j(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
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


def snap(*tables):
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


def offered(label, r, kind):
    u = (r or {}).get("undo") or {}
    off = q("SELECT * FROM undo_offers WHERE id = ?", ((u.get("offers") or [""])[0],))
    ok = bool(off) and off[0]["kind"] == kind and off[0]["token"] == last_tx()["token"]
    check(f"{label}: an Undo is offered ({kind}), for the entry that holds the change", ok,
          (r, off, q("SELECT tbl, op, row_key FROM audit_row WHERE token = ?", (last_tx()["token"],))))
    return u.get("offers") or []


def undo_ok(label, offers, words=None):
    r = j("post", "/api/undo", json={"offers": offers})
    u = last_tx()
    check(f"{label}: undone as an entry of its own, by the undo route", u["route"] == "/api/undo" and r["entry"] == u["id"], (r, dict(u)))
    if words:
        check(f"{label}: the words say what was put back", r["words"].startswith(words), r["words"])
    return r


def undo_refused(label, offers, says):
    r = client.post(BASE + "/api/undo", headers=H, json={"offers": offers})
    body = r.get_json() or {}
    check(f"{label}: the Undo is refused, saying why, and nothing was changed",
          r.status_code >= 400 and says in body.get("error", "") and body["error"].endswith("Nothing was changed."), (r.status_code, body))


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
KOB, LTR = IDS["KOB"], IDS["LTR"]
ACC = {e["code"]: e["accounts"][0]["id"] for e in meta["entities"]}
M = db.current_cycle()
NXT = db.shift_month(M, 1)
j("post", "/api/months/open", json={"entity_id": KOB, "month": M})
CHK = ("checklist_items", "checklist_terms", "tasks")

# ---------- checklist.saved: an item added, with the month's checklist item it brought in ----------
before = snap(*CHK)
body = {"action": "add", "entity_id": KOB, "from_month": M,
        "fields": {"completion": "hand", "title": "Sample stamp duty", "detail": "", "due_offset": 1, "due_day": 9, "docs": []}}
r = j("post", "/api/setup/checklist", json={**body, "preview": True})
check("a checklist preview carries no Undo", r.get("preview") is True and "undo" not in r, r)
r = j("post", "/api/setup/checklist", json=body)
iid = r["item_id"]
check("checklist.saved: the item added brought the month set up into line (a checklist item of its own)",
      q("SELECT 1 FROM tasks t JOIN checklist_items i ON i.code = t.code AND i.entity_id = t.entity_id WHERE i.id = ? AND t.month = ?", (iid, M)) != [])
offers = offered("checklist.saved (added)", r, "checklist.saved")
u = undo_ok("checklist.saved (added)", offers, "Checklist item Sample stamp duty is taken off again")
check("checklist.saved (added): the item, its wording and the month's item are gone, the rest byte for byte", snap(*CHK) == before)
check("...and the page is told the record is gone", u.get("gone") is True, u)

# changed: its wording from this month, the month's item following it
iid = j("post", "/api/setup/checklist", json=body)["item_id"]
before = snap(*CHK)
r = j("post", "/api/setup/checklist", json={"action": "change", "entity_id": KOB, "item_id": iid, "from_month": M,
                                            "fields": {"title": "Sample stamp duty paid", "detail": "A made-up detail", "due_offset": 1, "due_day": 12, "docs": []}})
offers = offered("checklist.saved (changed)", r, "checklist.saved")
undo_ok("checklist.saved (changed)", offers, "Checklist item Sample stamp duty paid is back as it was")
check("checklist.saved (changed): the wording and the month's item are back as they were, byte for byte", snap(*CHK) == before)

# stopped from next month: refused once next month is filed, undone once it is reopened
CODE = q("SELECT code FROM checklist_items WHERE id = ?", (iid,))[0]["code"]
j("post", "/api/months/open", json={"entity_id": KOB, "month": NXT})
before = snap(*CHK)
r = j("post", "/api/setup/checklist", json={"action": "stop", "entity_id": KOB, "item_id": iid, "from_month": NXT, "reason": "A made-up reason"})
offers = offered("checklist.saved (stopped)", r, "checklist.saved")
j("post", "/api/months/close", json={"entity_id": KOB, "month": NXT, "closed": True})
undo_refused("checklist.saved (stopped), its month filed since", offers, "is filed for KOB")
check("...the item stays stopped from then", snap(*CHK) != before)
j("post", "/api/months/close", json={"entity_id": KOB, "month": NXT, "closed": False})
undo_ok("checklist.saved (stopped), its month reopened", offers)
now = snap(*CHK)
own = lambda snp: {k: v for k, v in snp["tasks"].items() if json.loads(v)["code"] == CODE}  # filing ticks the month's own "file" item
check("checklist.saved (stopped): in use again from then (the item, its wording and the months' items), byte for byte",
      now["checklist_items"] == before["checklist_items"] and now["checklist_terms"] == before["checklist_terms"] and own(now) == own(before)
      and own(now), (own(before), own(now)))

# changed again since: refused
r = j("post", "/api/setup/checklist", json={"action": "change", "entity_id": KOB, "item_id": iid, "from_month": M,
                                            "fields": {"title": "Sample stamp duty A", "detail": "", "due_offset": 1, "due_day": 12, "docs": []}})
first = offered("checklist.saved (changed twice, first)", r, "checklist.saved")
j("post", "/api/setup/checklist", json={"action": "change", "entity_id": KOB, "item_id": iid, "from_month": M,
                                        "fields": {"title": "Sample stamp duty B", "detail": "", "due_offset": 1, "due_day": 12, "docs": []}})
undo_refused("checklist.saved, the item changed again since", first, "changed again since")

# ---------- reminders.saved ----------
RM = ("people_tasks", "people_task_terms", "tasks")
before = snap(*RM)
r = j("post", "/api/setup/reminders", json={"action": "add", "key": "sample_locker", "kind": "joiner", "short_name": "locker key", "from_month": M,
                                            "fields": {"days": 5, "salary_over": None, "title": "Locker key for {name}", "detail": "Hand it over by {date}.", "docs": []}})
pt = r["id"]
offers = offered("reminders.saved (added)", r, "reminders.saved")
undo_ok("reminders.saved (added)", offers, "Reminder sample_locker is taken off again")
check("reminders.saved (added): the reminder and its wording are gone, byte for byte", snap(*RM) == before)
pt = j("post", "/api/setup/reminders", json={"action": "add", "key": "sample_locker", "kind": "joiner", "short_name": "locker key", "from_month": M,
                                             "fields": {"days": 5, "salary_over": None, "title": "Locker key for {name}", "detail": "Hand it over by {date}.", "docs": []}})["id"]
before = snap(*RM)
r = j("post", "/api/setup/reminders", json={"action": "change", "id": pt, "from_month": M, "short_name": "locker",
                                            "fields": {"days": 7, "salary_over": None, "title": "Locker key for {name}", "detail": "By {date}.", "docs": []}})
offers = offered("reminders.saved (changed)", r, "reminders.saved")
undo_ok("reminders.saved (changed)", offers, "Reminder sample_locker is back as it was")
check("reminders.saved (changed): its wording and short name are back, byte for byte", snap(*RM) == before)

# ---------- required.saved ----------
before = snap("required_sets")
r = j("post", "/api/setup/required", json={"payment_type": "utility", "entity_id": KOB, "docs": ["invoice"], "from_month": M})
offers = offered("required.saved (one type)", r, "required.saved")
undo_ok("required.saved (one type)", offers, "Required documents is back as it was")
check("required.saved (one type): the sets are back as they were, byte for byte", snap("required_sets") == before)
view = j("get", f"/api/setup/required?entity={KOB}&month={M}")
rows = {t["key"]: t for t in view["types"]} if "types" in view else {}
if rows:
    changes = [{"payment_type": k, "docs": ["invoice"], "was": rows[k]["at"]} for k in ("utility", "other") if k in rows]
    r = j("post", "/api/setup/required", json={"entity_id": KOB, "from_month": M, "changes": changes, "preview": True})
    check("a required documents preview carries no Undo", "undo" not in r, r)
    r = j("post", "/api/setup/required", json={"entity_id": KOB, "from_month": M, "changes": changes})
    offers = offered("required.saved (the grid's several)", r, "required.saved")
    undo_ok("required.saved (the grid's several)", offers)
    check("required.saved (the grid's several): back as they were, byte for byte", snap("required_sets") == before)
else:
    check("the required documents grid lists its types", False, list(view))

# ---------- setup.pasted ----------
j("post", "/api/setup/parties", json={"entity_id": None, "fields": {"name": "Sample Paper Supplies", "kind": "supplier", "sql_code": "400-S9001"}})
before = snap("parties")
paste = "Code\tCompany Name\n400-S9001\tSample Paper Supplies Sdn Bhd\n400-S9002\tSample Ink House\n"
r = j("post", "/api/setup/parties/paste", json={"entity_id": KOB, "text": paste, "kind": "supplier", "scope": "all", "preview": True})
check("a paste preview carries no Undo", "undo" not in r, r)
r = j("post", "/api/setup/parties/paste", json={"entity_id": KOB, "text": paste, "kind": "supplier", "scope": "all"})
check("the paste added one and changed one", r["counts"]["add"] == 1 and r["counts"]["update"] == 1, r["counts"])
offers = offered("setup.pasted", r, "setup.pasted")
undo_ok("setup.pasted", offers, "The list is back as it was before the paste")
check("setup.pasted: the record it added is gone and the one it changed is back, byte for byte", snap("parties") == before)

# A chart of accounts pasted with a child row before its parent's (review C1): the parent is added second, so it was deleted
# first while the child still sat under it, and the whole Undo was refused ("Used by 1 account under it").
before = snap("gl_accounts")
paste = "Code\tDescription\tType\tParent\n9100-01\tSample child\texpense\t9100-00\n9100-00\tSample parent\texpense\t\n"
r = j("post", "/api/setup/gl_accounts/paste", json={"entity_id": KOB, "text": paste})
check("a chart pasted child first adds both accounts", r["counts"]["add"] == 2, r["counts"])
offers = offered("setup.pasted (a chart, child first)", r, "setup.pasted")
undo_ok("setup.pasted (a chart, child first)", offers, "The list is back as it was before the paste")
check("setup.pasted (a chart, child first): both accounts are gone, the chart as it was, byte for byte", snap("gl_accounts") == before)
# An account already there listed before a new parent it is put under (a changed field too): its parent is put back before
# the new parent is deleted.
j("post", "/api/setup/gl_accounts/paste", json={"entity_id": KOB, "text": "Code\tDescription\tType\n9200-05\tSample kept account\texpense\n"})
before = snap("gl_accounts")
paste = ("Code\tDescription\tType\tParent\n9200-05\tSample kept account renamed\texpense\t9200-00\n"
         "9200-00\tSample new parent\texpense\t\n")
r = j("post", "/api/setup/gl_accounts/paste", json={"entity_id": KOB, "text": paste})
check("the second chart paste adds the parent and changes the account under it", r["counts"]["add"] == 1 and r["counts"]["update"] == 1, r["counts"])
offers = offered("setup.pasted (a kept account under a new parent)", r, "setup.pasted")
undo_ok("setup.pasted (a kept account under a new parent)", offers, "The list is back as it was before the paste")
check("setup.pasted (a kept account under a new parent): the parent is gone and the account is back, byte for byte",
      snap("gl_accounts") == before)

# ---------- months.tidied ----------
EARLY = db.shift_month(M, -2)
pay = j("post", "/api/payees", json={"entity_id": KOB, "name": "Sample Cleaning Services", "desc_template": "Sample cleaning {month}",
                                     "category": "utility", "amount": 180, "due_day": 15, "account_id": ACC["KOB"]})
j("post", "/api/months/open", json={"entity_id": KOB, "month": EARLY})
j("post", "/api/entities/%d/first-month" % KOB, json={"month": db.shift_month(M, -1)})
TID = ("payments", "tasks", "budget_lines", "payment_lines")
before = snap(*TID)
gone = q("SELECT id FROM payments WHERE entity_id = ? AND month = ?", (KOB, EARLY))
numbers = {p["id"]: q("SELECT voucher_no FROM voucher_numbers WHERE payment_id = ? AND cancelled_at IS NULL", (p["id"],)) for p in gone}
r = j("post", "/api/months/tidy", json={"entity_id": KOB, "reason": "A made-up reason"})
check("Tidy up removed the early month's payments and checklist items", r["payments"] >= 1 and r["tasks"] >= 1, r)
offers = offered("months.tidied", r, "months.tidied")
undo_ok("months.tidied", offers, "The payments and checklist items Tidy up removed are back")
check("months.tidied: the payments, their budget lines and account lines and the checklist items are back, byte for byte",
      snap(*TID) == before)
for pid, was in numbers.items():
    now = q("SELECT voucher_no FROM voucher_numbers WHERE payment_id = ? AND cancelled_at IS NULL", (pid,))
    old = q("SELECT cancelled_at FROM voucher_numbers WHERE voucher_no = ?", (was[0]["voucher_no"],)) if was else []
    check("months.tidied: a payment put back has a new voucher number; the one Tidy up cancelled stays cancelled",
          not was or (now and now[0]["voucher_no"] != was[0]["voucher_no"] and old and old[0]["cancelled_at"]), (was, now, old))

# ---------- image.saved: a logo uploaded, and taken off ----------
buf = io.BytesIO()
Image.new("RGB", (40, 30), (20, 90, 30)).save(buf, "PNG")
before = snap("entities")
r = j("post", f"/api/setup/entities/{KOB}/image/logo", data={"file": (io.BytesIO(buf.getvalue()), "Sample logo.png"), "entity_id": str(KOB)},
      content_type="multipart/form-data")
offers = offered("image.saved (uploaded)", r, "image.saved")
undo_ok("image.saved (uploaded)", offers, "The logo on KOB's invoices is back as it was")
check("image.saved (uploaded): the company has no logo again, byte for byte", snap("entities") == before)
j("post", f"/api/setup/entities/{KOB}/image/logo", data={"file": (io.BytesIO(buf.getvalue()), "Sample logo.png"), "entity_id": str(KOB)},
  content_type="multipart/form-data")
before = snap("entities")
r = j("delete", f"/api/setup/entities/{KOB}/image/logo", json={})
offers = offered("image.saved (taken off)", r, "image.saved")
undo_ok("image.saved (taken off)", offers)
check("image.saved (taken off): the logo is back on the invoices, byte for byte", snap("entities") == before
      and j("get", f"/api/setup/entities/{KOB}/print")["logo"])

# ---------- names.removed ----------
NAME = "SAMPLE PRINTED NAME BHD (2026)"
write("a confirmed printed company name", ("INSERT INTO sql_company_names (entity_id, name_key, name, confirmed_at) VALUES (?, ?, ?, ?)",
                                            (KOB, sqlfetch._key(NAME), NAME, db.now())))
nid = j("get", f"/api/setup/entities/{KOB}/sql-names")["names"][0]["id"]
before = snap("sql_company_names")
r = j("delete", f"/api/setup/entities/{KOB}/sql-names/{nid}", json={})
offers = offered("names.removed", r, "names.removed")
undo_ok("names.removed", offers, f"The printed company name \"{NAME}\" is back as it was")
check("names.removed: the name is kept for the company again, byte for byte", snap("sql_company_names") == before)
r = j("delete", f"/api/setup/entities/{KOB}/sql-names/{nid}", json={})
offers = offered("names.removed (again)", r, "names.removed")
j("post", "/api/sql/take-company", json={"entity_id": IDS["MSR"], "company": NAME})
# (the row taken again may reuse the removed row's id, which the trail then shows as changed since: refused either way)
undo_refused("names.removed, the name taken for another company since", offers, "since")
check("...the name stays with the company that took it", q("SELECT entity_id FROM sql_company_names WHERE name_key = ?", (sqlfetch._key(NAME),))
      == [{"entity_id": IDS["MSR"]}])

# ---------- the trail ----------
con = db.connect()
try:
    v = audit.verify(con)
    rp = auditread.replay(con)
finally:
    con.close()
check("the hash chain checks out after all the undos", v["ok"], v["problems"])
check("...and every record agrees with the trail", rp["count"] == 0, rp["problems"][:3])
check("the README lists this test", "setup_saves_undo_test" in (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8"))

if failures:
    print(f"\n{len(failures)} FAILED")
    sys.exit(1)
print("\nAll setup saves undo checks passed.")
