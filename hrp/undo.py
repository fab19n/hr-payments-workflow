"""Undo (slice 10): the Undo on the message of a change, for two minutes after it.

How it works:
- An offer (undo_offers, update 48) is tied to the audit-trail entry (its token) of the change it reverses. It holds no values:
  what is put back is read from that entry's own sealed rows (their before images). The table is kept out of the trail
  (audit.SKIP); every undo is checked against the trail and is an entry of its own there.
- offer(c, kind, refs) is called by the route before its commit. It offers nothing when the change wrote a table its kind
  can't put back (OFFER_TABLES: the kind's `tables`), or a row of the record's own table other than the record (`own`).
  reply(c), after the commit, gives the page {offers, until} only when the request sealed exactly one new entry, it is the
  offer's, and that entry as sealed still fits the kind (what the request wrote after the offer counts too): a route that
  commits twice, a refusal, a rollback or a preview carries no Undo, nor does a save that changed no record. The server
  decides, never the page.
- POST /api/undo {offers: [ids]} (apply): all or nothing, in one new entry with the reason "Undo of entry N: <what>" set here.
  Refused, with nothing changed, when the offer is unknown or another person's, already used (its own mark, or the trail's
  `undo` event for the entry), the entry is missing, it is too late (WINDOW seconds after the entry, by this PC's clock), a
  month it touches is filed, a record it changed was changed again since (any later trail row on it, made here or outside),
  a Setup list it changed was changed since, or the kind's own check fails ("nothing put on this payment since"). The change
  is reversed through the same functions a person's own edit uses (masters, restore, the payment and bank line routes'
  helpers), with their own refusals (a lock, a record in use). The exact kinds are then compared with the entry's before
  images and refused when anything differs. The commit runs recon.GUARD (a signed-off month never changes).
- The undo writes an `undo` event naming the entry it reversed (auditread shows "Undone in entry M" and "Undid entry N"), and
  an activity line with no figures and no names.

A bank statement imported, and one removed (review R31, stmtremove.py), are offered too: the import is taken back as
Remove statement would take it (the months it set up stay set up), and a removal is put back row by row from the trail.
A book opening removed (review R35) is put back as it was, refused as the removal would be. A payroll allowance setting
changed (review R14) is put back as it was (a heading set for the first time goes back to its default), and the month's
workbook the change checked again is checked again with it.

The Setup saves that write dated wordings (a checklist item or reminder added, changed, stopped or used again, a checklist
copied or started, required documents), a pasted list, Tidy up, a printed company name removed and a company's logo or
signature (batch 7 C1, owner: "add undo") are put back row by row from the entry (a pasted list through Setup's own delete and
save); a save of dated wordings is refused once the month it runs from is filed (_check_dated).

Recurring saves (a recurring payment added, saved, stopped, used again or deleted, a salary advance added, saved or removed),
Budget line saves (added, changed, linked, deleted), a payment's amount, estimate, bank account, type or other figures changed
(with its account lines in the same Save), and a bank line explained again (batch 7 C2) are put back row by row from the entry,
every table it wrote watched; a payment the save made is taken off again only while nothing was put on it since (_check_made).

Not offered (see the build plan's slice 10 note): a payment removed and the other removals (all but Setup deletes, Remove
statement, and a recurring payment, salary advance or budget line deleted), filing, set-up, sign-off, imports other than a bank
statement's, backups, a budget's own figures (balance, date, buffer). SQL Linked, Created and Ignored keep their own undo routes (/unlink,
/unignore). The server answers pages side by side (app.THREADED), but every request that can change the records runs one
at a time behind app.WRITES (review R16): the undo route's check and its mark of the offer as used are not one statement, and
reply's "exactly one more entry" counts the entries sealed since this request began, so both rely on that one-at-a-time.
"""
import json
import re
import sqlite3
import uuid
from datetime import datetime, timedelta

from . import appsettings, audit, db, masters

WINDOW = 120  # seconds an Undo lasts after the change's entry was sealed
KEEP = timedelta(days=1)  # offers older than this are deleted when the next one is written
SCHEMA = """
CREATE TABLE IF NOT EXISTS undo_offers (
  id TEXT PRIMARY KEY, token TEXT NOT NULL, kind TEXT NOT NULL, refs TEXT NOT NULL CHECK (json_valid(refs)),
  entity_id INTEGER, actor TEXT NOT NULL, made_at TEXT NOT NULL, used_at TEXT, used_token TEXT
);
CREATE INDEX IF NOT EXISTS undo_offers_token ON undo_offers (token);
"""
NOTHING = "Nothing was changed."
UNKNOWN = f"This Undo is no longer known. {NOTHING}"
TOO_LATE = f"Too late to undo here: Undo lasts 2 minutes after a change. Change it back by hand. {NOTHING}"
NOT_EXACT = f"This couldn't be put back exactly as it was. {NOTHING}"
NEVER_WATCHED = ("undo", "restore", "events", "activity")


class Refused(masters.Refused):
    """An undo refused: the sentence, the HTTP status and, when a later change is the reason, its entry."""

    def __init__(self, message, status=409, entry=None):
        super().__init__(message, status)
        self.entry = entry


def install(con):
    """Update 48: the offers, empty."""
    for stmt in SCHEMA.split(";"):
        if stmt.strip():
            con.execute(stmt)


def ready(con):
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'undo_offers'").fetchone())


def _web():
    from . import app as web  # the payment and bank line helpers live beside their routes
    return web


# ---------- the kinds ----------

MASTERS_TABLES = {s["table"]: k for k, s in masters.KINDS.items()}
ENTITY_KIDS = ("checklist_items", "checklist_terms", "required_sets")


def _rows(c, token):
    rf, c.row_factory = c.row_factory, sqlite3.Row
    try:
        return c.execute("SELECT * FROM audit_row WHERE token = ? ORDER BY id", (token,)).fetchall()
    finally:
        c.row_factory = rf


def _img(text):
    return json.loads(text) if text else None


def _first_before(rows, tbl, key):
    for r in rows:
        if r["tbl"] == tbl and r["row_key"] == key and r["op"] in ("insert", "update", "delete"):
            return _img(r["before"])
    return None


def _last_after(rows, tbl, key):
    out = None
    for r in rows:
        if r["tbl"] == tbl and r["row_key"] == key and r["op"] in ("insert", "update", "delete"):
            out = _img(r["after"])
    return out


def _ref(off, tbl=None):
    for r in off["refs"]:
        if tbl is None or r["tbl"] == tbl:
            return r
    raise Refused(UNKNOWN, 404)


# reverses: (c, offer, entry rows) -> extra words or None

def _rev_payment_gone(c, off, rows):
    _web()._delete_payment(c, int(_ref(off, "payments")["key"]), "Removed: Undo of the payment added")


def _rev_payment_details(c, off, rows):
    key = _ref(off, "payments")["key"]
    before, after = _first_before(rows, "payments", key), _last_after(rows, "payments", key)
    if not before or not after:
        raise Refused(NOT_EXACT)
    web = _web()
    back = {k: before.get(k) for k in web.PAY_FIELDS if k in before and before.get(k) != after.get(k)}
    web._update_payment(c, int(key), back)


def _rev_lines(c, off, rows):
    """The account lines of a payment put back as they were before the save (acctlines.put_back), through the dialog's own
    checks (a filed month refuses it)."""
    pid = int(_ref(off, "payments")["key"])
    images = {r["row_key"]: _first_before(rows, "payment_lines", r["row_key"]) for r in rows if r["tbl"] == "payment_lines"}
    _web()._restore_lines(c, pid, images)


def _rev_line(c, off, rows):
    web = _web()
    l = web._line(c, int(_ref(off, "statement_lines")["key"]))
    if not l:
        raise Refused(f"This bank line is no longer in the records. {NOTHING}", 404)
    removed = web.change_line(c, l, {"payment_id": None})
    return {"removed": removed} if removed else None


def _rev_pair(c, off, rows):
    from . import recon
    r = next((x for x in rows if x["tbl"] == "recon_pairs" and x["op"] in ("insert", "update")), None)
    if not r:
        raise Refused(NOT_EXACT)
    before, after = _img(r["before"]), _img(r["after"])
    acct = c.execute("SELECT * FROM accounts WHERE id = ?", (after["account_id"],)).fetchone()
    ent = acct and c.execute("SELECT * FROM entities WHERE id = ?", (acct["entity_id"],)).fetchone()
    if not ent:
        raise Refused(f"This bank account is no longer in the records. {NOTHING}", 404)
    on = bool(before and before.get("confirmed_at"))
    recon.confirm_pair(c, ent, acct, after["month"], after["pair_key"], before.get("reason") if on else None, on)


def _kind_of(tbl):
    k = MASTERS_TABLES.get(tbl)
    if not k:
        raise Refused(UNKNOWN, 404)
    return k


def _rev_setup_added(c, off, rows):
    for r in off["refs"]:
        masters.delete(c, _kind_of(r["tbl"]), int(r["key"]))


def fields_from_row(kind, row, only=None):
    """The fields of a Setup record (masters.KINDS[kind]) as the page would post them to give it the values of row (a
    record's image from the trail): word lists as lists. only: just these keys."""
    out = {}
    for f in masters.spec(kind)["fields"]:
        k = f["key"]
        if k not in row or (only is not None and k not in only):
            continue
        v = row[k]
        if f["type"] == "words" and isinstance(v, str):
            v = json.loads(v)
        out[k] = v
    return out


def _rev_setup_saved(c, off, rows):
    r = off["refs"][0]
    before, after = _first_before(rows, r["tbl"], r["key"]), _last_after(rows, r["tbl"], r["key"])
    if not before or not after:
        raise Refused(NOT_EXACT)
    kind = _kind_of(r["tbl"])
    changed = {k for k in before if before.get(k) != after.get(k)}
    masters.update(c, kind, int(r["key"]), fields_from_row(kind, before, only=changed))


def _rev_setup_active(c, off, rows):
    r = off["refs"][0]
    before = _first_before(rows, r["tbl"], r["key"])
    if not before:
        raise Refused(NOT_EXACT)
    masters.set_active(c, _kind_of(r["tbl"]), int(r["key"]), bool(before["active"]))


def _rev_setup_order(c, off, rows):
    tbl = off["refs"][0]["tbl"]
    kind = _kind_of(tbl)
    keys = list(dict.fromkeys(r["row_key"] for r in rows if r["tbl"] == tbl and r["op"] == "update"))
    for key in keys:
        before = _first_before(rows, tbl, key)
        masters.update(c, kind, int(key), {"sort": before["sort"]})


def _rev_setup_deleted(c, off, rows):
    from . import restore
    r = off["refs"][0]
    d = next((x for x in rows if x["tbl"] == r["tbl"] and x["row_key"] == r["key"] and x["op"] == "delete"), None)
    if not d:
        raise Refused(NOT_EXACT)
    out = restore.put_back(c, d["id"])
    return {"id": out["id"]}


def _rev_setup_put_back(c, off, rows):
    from . import monthly
    r = off["refs"][0]
    if r["tbl"] == "checklist_items":
        monthly.checklist_save(c, {"action": "delete", "entity_id": r["entity_id"], "item_id": int(r["key"])})
    elif r["tbl"] == "people_tasks":
        monthly.reminders_save(c, {"action": "delete", "id": int(r["key"])})
    else:
        masters.delete(c, _kind_of(r["tbl"]), int(r["key"]))


def _rev_applies(c, off, rows):
    from . import statutory
    r = off["refs"][0]
    before = _first_before(rows, "entities", r["key"])
    if not before:
        raise Refused(NOT_EXACT)
    try:
        statutory.set_not_applying(c, int(r["key"]), [k for k in (before.get("statutory_off") or "").split(",") if k])
    except LookupError as x:
        raise Refused(f"{x} {NOTHING}", 404)
    except ValueError as x:
        raise Refused(str(x), 409)


def _rev_settings(c, off, rows):
    old, added = {}, []
    for key in dict.fromkeys(r["row_key"] for r in rows if r["tbl"] == "app_settings"):
        before = _first_before(rows, "app_settings", key)
        if before is None:
            added.append(key)
        elif key in appsettings.SPEC:
            old[key] = json.loads(before["value"])
    # The values put back go through the check a save of them would (a payment type stopped since is no longer a default a
    # new recurring payment may take), as do the defaults the settings saved for the first time go back to.
    try:
        appsettings.check({**{k: appsettings.DEFAULTS[k] for k in added if k in appsettings.DEFAULTS}, **old},
                          _web()._out_types(c))
    except ValueError as x:
        raise Refused(f"{x} It can't go back to what it was, so this can't be undone. {NOTHING}")
    if "cycle_rollover_day" in old and old["cycle_rollover_day"] != appsettings.get("cycle_rollover_day"):
        moves = db.cycle_day_moves_filed(c, old["cycle_rollover_day"])
        if moves:
            raise Refused("Payroll month runs until: months already filed would change, so this can't be undone. "
                          f"Reopen those months first if it really must change. {NOTHING}")
    if old:
        appsettings.save(c, old)
    for key in added:  # a setting saved for the first time: unsaved again, it reads its default
        c.execute("DELETE FROM app_settings WHERE key = ?", (key,))
    appsettings.load(c)


# checks before the reverse: (c, offer, entry rows) raises Refused

PUT_ON = f"Something was put on this payment since (a document, a bank line or an SQL voucher), so it can't be undone here. Remove it from its page. {NOTHING}"
USED_SINCE = (f"A record added since uses one this change added, so it can't be undone here. Remove that record from its page "
              f"first. {NOTHING}")


def _check_bare(c, off, rows):
    """Nothing was put on the payment since it was added: no document (removed or replaced ones too), bank line, SQL
    voucher or budget line other than the one the change itself linked, and no other record naming it."""
    pid = int(_ref(off, "payments")["key"])
    own_lines = {int(r["row_key"]) for r in rows if r["tbl"] == "budget_lines"}
    own_acct = {int(r["row_key"]) for r in rows if r["tbl"] == "payment_lines"}
    if audit._exists(c, "payment_lines") and {r[0] for r in c.execute("SELECT id FROM payment_lines WHERE payment_id = ?", (pid,))} - own_acct:
        raise Refused(f"Account lines were saved on this payment since, so it can't be undone here. Remove it from its page. {NOTHING}")
    for sql in ("SELECT 1 FROM documents WHERE payment_id = ?", "SELECT 1 FROM sql_entries WHERE payment_id = ?",
                "SELECT 1 FROM statement_lines WHERE payment_id = ? OR undone_payment_id = ?",
                f"SELECT 1 FROM {db.line_links(c)} WHERE payment_id = ?"):
        if c.execute(sql, (pid,) * sql.count("?")).fetchone():
            raise Refused(PUT_ON)
    lines = {r[0] for r in c.execute("SELECT id FROM budget_lines WHERE payment_id = ?", (pid,))}
    if lines - own_lines:
        raise Refused(PUT_ON)
    # any other record that names a payment (a backstop for references added later)
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
        if t in ("budget_lines", "payments", "payment_lines"):  # its own lines (above), removed with it
            continue
        for fk in c.execute(f"PRAGMA foreign_key_list({audit._q(t)})").fetchall():
            if fk[2] == "payments" and c.execute(f"SELECT 1 FROM {audit._q(t)} WHERE {audit._q(fk[3])} = ? LIMIT 1", (pid,)).fetchone():
                raise Refused(PUT_ON)


def _check_details(c, off, rows):
    """A paid date typed in is not blanked again on a payment a bank line or SQL voucher was put on since: the app's own
    rules always give such a payment the date of its line or voucher."""
    key = _ref(off, "payments")["key"]
    before, after = _first_before(rows, "payments", key), _last_after(rows, "payments", key)
    if before and after and not before.get("paid_date") and after.get("paid_date"):
        pid = int(key)
        for sql in ("SELECT 1 FROM sql_entries WHERE payment_id = ?", "SELECT 1 FROM statement_lines WHERE payment_id = ?",
                    f"SELECT 1 FROM {db.line_links(c)} WHERE payment_id = ?"):
            if c.execute(sql, (pid,)).fetchone():
                raise Refused(PUT_ON)


def _check_lines(c, off, rows):
    """The payment the lines are on is still there."""
    pid = int(_ref(off, "payments")["key"])
    if not c.execute("SELECT 1 FROM payments WHERE id = ?", (pid,)).fetchone():
        raise Refused(f"This payment is no longer in the records. {NOTHING}", 404)


def _statement_month(c, off, rows):
    """The statement's company month is not filed now (its row names its account, not its company)."""
    for r in rows:
        if r["tbl"] == "statements":
            img = _img(r["before"]) or _img(r["after"])
            ent = img and c.execute("SELECT a.entity_id, e.code FROM accounts a JOIN entities e ON e.id = a.entity_id WHERE a.id = ?",
                                    (img.get("account_id"),)).fetchone()
            if ent and img.get("month") and db.closed_at(c, ent[0], img["month"]):
                raise Refused(f"{db.month_label(img['month'])} is filed for {ent[1]}, so this can't be undone. "
                              f"Reopen it on the Monthly checklist first. {NOTHING}")
            return


def _not_exact():
    raise Refused(NOT_EXACT)


def _rev_import(c, off, rows):
    from . import stmtremove
    sid = int(_ref(off, "statements")["key"])

    def gone():
        raise Refused(f"This statement is no longer in the records. {NOTHING}", 404)
    stmtremove.undo_import(c, sid, rows, gone, _not_exact)


def _rev_removed(c, off, rows):
    from . import stmtremove
    # A statement of the same account and month imported since (with keys of its own, so nothing watched moved): put
    # back beside it there would be two for one month, which the import itself refuses.
    for r in rows:
        img = _img(r["before"]) if r["tbl"] == "statements" and r["op"] == "delete" else None
        if img and c.execute("SELECT 1 FROM statements WHERE account_id = ? AND month = ?", (img.get("account_id"), img.get("month"))).fetchone():
            label = c.execute("SELECT label FROM accounts WHERE id = ?", (img.get("account_id"),)).fetchone()
            raise Refused(f"A {label[0] if label else 'bank'} {db.month_label(img['month'])} statement was imported since, so this "
                          f"one can't be put back beside it. Remove that one first. {NOTHING}")
    stmtremove.put_back(c, rows, _not_exact)


def _rev_opening(c, off, rows):
    """A book opening removed (review R35) put back as it was, refused as its removal would be: a month whose books it sets
    marked reconciled or filed since."""
    from . import recon
    r = next((x for x in rows if x["tbl"] == "book_openings" and x["op"] == "delete"), None)
    img = _img(r["before"]) if r else None
    if not img:
        raise Refused(NOT_EXACT)
    acct = c.execute("SELECT * FROM accounts WHERE id = ?", (img["account_id"],)).fetchone()
    ent = acct and c.execute("SELECT * FROM entities WHERE id = ?", (acct["entity_id"],)).fetchone()
    if not ent:
        raise Refused(f"This bank account is no longer in the records. {NOTHING}", 404)
    why = recon._opening_refusal(c, ent, acct, img["month"])
    if why:
        raise Refused(f"{why} {NOTHING}", 409)
    c.execute("INSERT INTO book_openings (account_id, month, amount, set_at) VALUES (?, ?, ?, ?)",
              (img["account_id"], img["month"], img["amount"], img["set_at"]))


def _rev_allowance(c, off, rows):
    """A payroll allowance setting (review R14) put back as it was, through payrollcheck's own put back, and the month's
    latest workbook the change checked again checked again with it, so the findings shown follow the setting. A month
    filed since is refused before this (_filed: the check the change kept names its month)."""
    from . import payrollcheck
    key = _ref(off, "payroll_allowances")["key"]
    payrollcheck.put_back_allowance(c, int(key), _first_before(rows, "payroll_allowances", key))
    for r in rows:
        img = _img(r["after"]) if r["tbl"] == "payroll_checks" and r["op"] == "insert" else None
        ent = img and c.execute("SELECT * FROM entities WHERE id = ?", (img["entity_id"],)).fetchone()
        if ent:
            try:
                payrollcheck.recheck(c, ent, img["month"], "which allowances count as wages")
            except ValueError as x:  # payrollcheck.Refused: the filed workbook can't be read now
                raise Refused(f"{x} {NOTHING}")
            break


# ---------- Setup saves of dated wordings and the like (batch 7 C1) ----------
# A checklist item or reminder saved (added, changed, stopped, used again, a checklist copied or started), required documents,
# a list pasted, Tidy up, a printed company name removed, and a company's logo or signature: each save is put back row by row
# from its entry's before images (stmtremove.put_back), or for a pasted list through Setup's own delete and save of each record.

DATED = ("checklist_terms", "people_task_terms", "required_sets")


def _rev_rows(c, off, rows):
    """Every row the entry wrote put back as it was before it, newest first. A voucher number the change cancelled stays
    cancelled (a cancelled number is never given again): a payment put back is given a new one, as any payment added is.
    A payment the change added and the Undo takes off again has its number cancelled saying so ("Removed: Undo of the
    recurring payment saved"), as Remove this payment says why. A row the records refuse to put back (one added since
    uses a record the change added) refuses the Undo in plain words, nothing changed."""
    from . import checklistbook, rulebook, stmtremove, vouchers
    made = [int(r["row_key"]) for r in rows if r["tbl"] == "payments" and r["op"] == "insert"]
    made = [pid for pid in dict.fromkeys(made) if c.execute("SELECT 1 FROM payments WHERE id = ?", (pid,)).fetchone()]
    if made:
        vouchers.cancel(c, made, f"Removed: Undo of the {KINDS[off['kind']]['words']}")
    try:
        stmtremove.put_back(c, [r for r in rows if r["tbl"] not in VOUCHER_TABLES], _not_exact)
    except sqlite3.IntegrityError:
        raise Refused(USED_SINCE)
    checklistbook.forget(c)
    rulebook.forget(c)
    named = {(x["tbl"], str(x["key"])) for x in off["refs"]}
    if any(r["op"] == "insert" and (r["tbl"], r["row_key"]) in named for r in rows):  # the record was added: it is taken off again
        return {"taken_off": True}


def _rev_pasted(c, off, rows):
    """A pasted list put back through Setup's own edits: each record it changed saved back to its values before, newest
    first, then each one it added deleted again (refused when in use since). Saved back first, so no record kept still sits
    under an account the paste added; and an added account is deleted before the added account it sits under, whatever
    order the pasted rows came in (a child row may come before its parent's), as an account with one under it can't be
    deleted."""
    tbl = off["refs"][0]["tbl"]
    kind = _kind_of(tbl)
    keys = list(dict.fromkeys(r["row_key"] for r in rows if r["tbl"] == tbl and r["op"] in ("insert", "update")))
    added = {}
    for key in reversed(keys):
        before, after = _first_before(rows, tbl, key), _last_after(rows, tbl, key)
        if before is None:
            added[key] = after or {}
        elif after is not None:
            changed = {k for k in before if before.get(k) != after.get(k)}
            if changed:
                masters.update(c, kind, int(key), fields_from_row(kind, before, only=changed))
    by_code = {img.get("code"): key for key, img in added.items() if img.get("code")}

    def depth(key):
        """How many added accounts the record sits under (0 for a record with no parent among them)."""
        n, seen, img = 0, {key}, added[key]
        while img.get("parent_code") in by_code and by_code[img["parent_code"]] not in seen:
            seen.add(by_code[img["parent_code"]])
            n, img = n + 1, added[by_code[img["parent_code"]]]
        return n
    for key in sorted(added, key=depth, reverse=True):  # the deepest first; otherwise newest first, as before (a stable sort)
        masters.delete(c, kind, int(key))


def _check_dated(c, off, rows):
    """A save of dated wordings (checklist, reminders, required documents) changed them from a month on: it is undone only
    while that month is still after the last month filed (for the company, or any company for a wording every company
    shares), as the save itself was."""
    seen = []
    for r in rows:
        if r["tbl"] not in DATED or r["op"] not in ("insert", "update", "delete"):
            continue
        b, a = _img(r["before"]) or {}, _img(r["after"]) or {}
        img = a if r["op"] == "insert" else b
        if r["op"] != "update" or any(b.get(k) != a.get(k) for k in set(a) | set(b) if k not in ("to_month", "set_at")):
            m = img.get("from_month")
        else:  # only its end moved: from the earlier of the two
            m = min((x for x in (b.get("to_month"), a.get("to_month")) if x), default=None)
        if m:
            seen.append((img.get("entity_id") if "entity_id" in img else off.get("entity_id"), m))
    for eid, m in sorted(set(seen), key=lambda x: x[1]):
        last = masters._last_filed(c, eid)
        if last and m <= last:
            code = c.execute("SELECT code FROM entities WHERE id = ?", (eid,)).fetchone() if eid is not None else None
            raise Refused(f"{db.month_label(last)} is filed" + (f" for {code[0]}" if code else "") + f", and this change runs from "
                          f"{db.month_label(m)}, so it can't be undone. Reopen it on the Monthly checklist first. {NOTHING}")


def _check_name_free(c, off, rows):
    """A printed company name removed is put back only while no company has taken it since."""
    for r in rows:
        img = _img(r["before"]) if r["tbl"] == "sql_company_names" and r["op"] == "delete" else None
        if img and c.execute("SELECT 1 FROM sql_company_names WHERE name_key = ?", (img.get("name_key"),)).fetchone():
            raise Refused(f"The printed company name \"{img.get('name')}\" was taken for a company again since, so it can't be put "
                          f"back here. {NOTHING}")


# ---------- Recurring, Budget lines, a payment's figures and a bank line explained again (batch 7 C2) ----------
# Each is put back row by row from its entry (_rev_rows): every row the save wrote, in any table (the months' payments a recurring
# payment brought into line, the bank lines and account lines a payment's amount or bank account moved, the payment a bank line
# was explained with), each watched, so a record changed since refuses it. A payment the save made is removed again only while
# nothing has been put on it since (_check_made).

def _check_made(c, off, rows):
    """A payment the save added is taken off again only while no record other than the save's own names it (a document, a
    bank line, an SQL voucher, account lines or a budget line put on it since); any other record it added (a recurring
    payment) only while no record added since uses it (a payment of the recurring payment added by Add to month)."""
    own = {(r["tbl"], r["row_key"]) for r in rows if r["op"] in ("insert", "update", "delete")}
    _check_used(c, rows, own)
    made = [int(r["row_key"]) for r in rows if r["tbl"] == "payments" and r["op"] == "insert"]
    if not made:
        return
    refs = [("statement_lines", "undone_payment_id")]
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
        if t in NEVER_WATCHED or t.startswith("audit_") or t == "undo_offers":
            continue
        refs += [(t, fk[3]) for fk in c.execute(f"PRAGMA foreign_key_list({audit._q(t)})").fetchall() if fk[2] == "payments"]
    for pid in made:
        if not c.execute("SELECT 1 FROM payments WHERE id = ?", (pid,)).fetchone():
            continue
        for t, col in refs:
            key, _, _ = audit._exprs(c, t, "X")
            for (k,) in c.execute(f"SELECT {key} FROM {audit._q(t)} AS X WHERE X.{audit._q(col)} = ?", (pid,)):
                if (t, k) not in own:
                    raise Refused(PUT_ON)


def _check_used(c, rows, own):
    """Refuses (USED_SINCE) when a record not the save's own (own: its (table, key) rows) names, by a foreign key, a record
    other than a payment that the save added and that is still there: deleting it again would break that record."""
    added = {}
    for r in rows:
        if r["op"] == "insert" and r["tbl"] != "payments" and r["tbl"] not in NEVER_WATCHED:
            img = _img(r["after"])
            if isinstance(img, dict):
                added.setdefault(r["tbl"], []).append(img)
    if not added:
        return
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
        if t in NEVER_WATCHED or t.startswith("audit_") or t == "undo_offers":
            continue
        for fk in c.execute(f"PRAGMA foreign_key_list({audit._q(t)})").fetchall():
            parent, col, to = fk[2], fk[3], fk[4] or "id"
            for img in added.get(parent, []):
                if img.get(to) is None:
                    continue
                key, _, _ = audit._exprs(c, t, "X")
                for (k,) in c.execute(f"SELECT {key} FROM {audit._q(t)} AS X WHERE X.{audit._q(col)} = ?", (img[to],)):
                    if (t, k) not in own:
                        raise Refused(USED_SINCE)


def _check_payment(c, off, rows):
    _check_details(c, off, rows)
    _check_made(c, off, rows)


def _check_line_month(c, off, rows):
    """A bank line explained again: its statement's company month is not filed now (the line's row names its statement, not
    its company or month), and a payment it made is still bare."""
    for r in rows:
        img = (_img(r["before"]) or _img(r["after"])) if r["tbl"] == "statement_lines" else None
        st = img and c.execute("SELECT s.month, a.entity_id, e.code FROM statements s JOIN accounts a ON a.id = s.account_id "
                               "JOIN entities e ON e.id = a.entity_id WHERE s.id = ?", (img.get("statement_id"),)).fetchone()
        if st and db.closed_at(c, st[1], st[0]):
            raise Refused(f"{db.month_label(st[0])} is filed for {st[2]}, so this can't be undone. "
                          f"Reopen it on the Monthly checklist first. {NOTHING}")
    _check_made(c, off, rows)


def _norm_pair(img):
    """A No money moved pair not confirmed is no pair; a confirmed one counts by its reason, not its time."""
    if not img or not img.get("confirmed_at"):
        return None
    return {**img, "confirmed_at": True}


def _k(words, tables, watch, reverse, exact=True, own=False, check=None, setup=False, norm=None, fit=None, name=None):
    return {"words": words, "tables": set(tables), "watch": set(watch), "reverse": reverse, "exact": exact, "own": own,
            "check": check, "setup": setup, "norm": norm, "fit": fit, "name": name}


SETUP_TABLES = set(MASTERS_TABLES) | {"checklist_items", "people_tasks"}
VOUCHER_TABLES = ("voucher_numbers", "voucher_series")
LINE_TABLES = ("payment_lines",)
ALL = ("*",)  # a kind that may have written any table: every row it wrote is put back or watched
CHECKLIST_TABLES = ("checklist_items", "checklist_terms", "tasks")
REMINDER_TABLES = ("people_tasks", "people_task_terms", "tasks")
TIDY_TABLES = ("payments", "tasks", "budget_lines", "payment_lines")


# Every table but these ("-" + table): a payment the save made or removed takes a voucher number and moves its series, which
# the Undo never puts back (a cancelled number is never given again), so they are not watched either.
ALL_BUT_VOUCHERS = ALL + tuple("-" + t for t in VOUCHER_TABLES)


def _has(tables, tbl):
    return tbl in tables or ("*" in tables and tbl not in NEVER_WATCHED and tbl != "undo" and "-" + tbl not in tables)
KINDS = {
    # (a payment added is given its voucher number in the same save: voucher_numbers and voucher_series, which the Undo cancels, never
    # deletes, so they are not watched. Its account lines, filled or chosen in the same save, are removed with it: watched, so lines
    # changed since are never removed without a word)
    "payment.added": _k("payment added", ("payments", "budget_lines") + VOUCHER_TABLES + LINE_TABLES, ("payments", "budget_lines") + LINE_TABLES,
                        _rev_payment_gone, check=_check_bare),
    "payee.to_month": _k("payment added to the month", ("payments",) + VOUCHER_TABLES + LINE_TABLES, ("payments",) + LINE_TABLES,
                         _rev_payment_gone, check=_check_bare),
    "lines.saved": _k("account lines saved", LINE_TABLES, LINE_TABLES, _rev_lines, check=_check_lines),
    "payment.details": _k("payment details saved", ("payments",), ("payments",), _rev_payment_details, check=_check_details),
    # The payment the explaining made or linked, and the budget line it put that payment on, are watched too: a payment made
    # from the line and changed since (its description, type, notes) is never removed by the Undo without a word.
    "line.explained": _k("bank line explained", ("statement_lines", "statement_line_payments", "payments", "budget_lines") + VOUCHER_TABLES
                         + LINE_TABLES, ("statement_lines", "statement_line_payments", "payments", "budget_lines") + LINE_TABLES, _rev_line,
                         exact=False),
    "recon.pair": _k("No money moved pair", ("recon_pairs",), ("recon_pairs",), _rev_pair, norm=_norm_pair),
    "setup.added": _k("added", SETUP_TABLES | set(ENTITY_KIDS), SETUP_TABLES | set(ENTITY_KIDS), _rev_setup_added, own=True, setup=True),
    "statutory.added": _k("statutory accounts added", ("statutory_accounts",), ("statutory_accounts",), _rev_setup_added, own=True, setup=True),
    "setup.saved": _k("saved", MASTERS_TABLES, MASTERS_TABLES, _rev_setup_saved, own=True, setup=True),
    "setup.stopped": _k("stopped", MASTERS_TABLES, MASTERS_TABLES, _rev_setup_active, own=True, setup=True),
    "setup.used": _k("in use again", MASTERS_TABLES, MASTERS_TABLES, _rev_setup_active, own=True, setup=True),
    "setup.order": _k("order changed", MASTERS_TABLES, MASTERS_TABLES, _rev_setup_order, setup=True),
    "setup.deleted": _k("deleted", SETUP_TABLES | set(ENTITY_KIDS) | {"people_task_terms"}, SETUP_TABLES, _rev_setup_deleted,
                        exact=False, own=True, setup=True),
    "setup.put_back": _k("put back", SETUP_TABLES | set(ENTITY_KIDS) | {"people_task_terms"},
                         SETUP_TABLES | set(ENTITY_KIDS) | {"people_task_terms"}, _rev_setup_put_back, own=True, setup=True),
    "statutory.applies": _k("statutory kinds that apply", ("entities",), ("entities",), _rev_applies, own=True, setup=True),
    "settings.saved": _k("general settings saved", ("app_settings",), ("app_settings",), _rev_settings),
    # A bank statement imported or removed (review R31): every table it wrote ("*"), and every record it wrote watched.
    "statement.imported": _k("statement imported", ALL, ALL, _rev_import, exact=False, check=_statement_month),
    "statement.removed": _k("statement removed", ALL, ALL, _rev_removed, check=_statement_month),
    # A book opening removed (review R35): put back with the amount and the day it was typed.
    "opening.removed": _k("book opening removed", ("book_openings",), ("book_openings",), _rev_opening),
    # A payroll allowance setting changed (review R14), with the month's workbook checked again by the same save: the setting
    # is put back and watched; the newer check stays listed (a check is never removed) and the workbook is checked again.
    "payroll.allowance": _k("payroll allowance setting changed", ("payroll_allowances", "payroll_checks"), ("payroll_allowances",),
                            _rev_allowance, own=True),
    # Batch 7 C1: Setup saves of dated wordings, with the months' checklist items they brought into line, put back row by row
    # (a month filed since, or a month whose wording the save changed from filed since, refuses it).
    "checklist.saved": _k("checklist saved", CHECKLIST_TABLES, CHECKLIST_TABLES, _rev_rows, check=_check_dated, setup=True),
    "reminders.saved": _k("reminders saved", REMINDER_TABLES, REMINDER_TABLES, _rev_rows, check=_check_dated, setup=True),
    "required.saved": _k("required documents saved", ("required_sets",), ("required_sets",), _rev_rows, check=_check_dated, setup=True),
    "setup.pasted": _k("list pasted", ("parties", "gl_accounts"), ("parties", "gl_accounts"), _rev_pasted, setup=True),
    # Tidy up: the payments and checklist items it removed put back (their voucher numbers stay cancelled: see _rev_rows).
    "months.tidied": _k("months tidied up", TIDY_TABLES + VOUCHER_TABLES, TIDY_TABLES, _rev_rows),
    "names.removed": _k("printed company name removed", ("sql_company_names",), ("sql_company_names",), _rev_rows, own=True,
                        check=_check_name_free),
    "image.saved": _k("printed invoice image changed", ("entities",), ("entities",), _rev_rows, own=True),
    # Batch 7 C2 (owner: "add undo"): every row the save wrote put back and watched (a voucher number aside), a payment it made removed only while
    # bare. A month filed since refuses each (_filed; a bank line's statement month, _check_line_month).
    "payee.saved": _k("recurring payment saved", ALL, ALL_BUT_VOUCHERS, _rev_rows, check=_check_made),
    "budget.line": _k("budget line saved", ALL, ALL_BUT_VOUCHERS, _rev_rows, check=_check_made),
    "payment.changed": _k("payment changed", ALL, ALL_BUT_VOUCHERS, _rev_rows, check=_check_payment),
    "line.reexplained": _k("bank line explained again", ALL, ALL_BUT_VOUCHERS, _rev_rows, check=_check_line_month),
}


# ---------- offering ----------

def _fits(K, rows, refs):
    """Whether the entry's rows are a change the kind can put back: every row in its tables (an activity line, an event and a
    put back's own note aside), only the records named in a kind that changes its own (own), and at least one record changed
    (a save that changed nothing on the server, its activity line alone, has nothing to undo)."""
    keys = {(r["tbl"], str(r["key"])) for r in refs}
    own = {r["tbl"] for r in refs}
    changed = False
    for r in rows:
        if r["tbl"] in ("activity", "events") or (r["tbl"] == "restore" and r["op"] == "event"):  # a put back's own note
            continue
        if not _has(K["tables"], r["tbl"]) or r["op"] not in ("insert", "update", "delete"):
            return False
        if K["own"] and r["tbl"] in own and (r["tbl"], r["row_key"]) not in keys:
            return False
        changed = True
    return changed and (not K["fit"] or K["fit"](rows, refs))


def offer(c, kind, refs, entity_id=None):
    """Offers an Undo of what this request wrote so far (call it after the change, before the commit). refs: the
    record(s) changed, [{tbl, key, entity_id, name}]. Returns the offer's id, or None when no Undo can be offered."""
    K = KINDS[kind]
    if not c.ctx or not c.audited() or not ready(c):
        return None
    tok = c.ctx.get("token")
    rows = _rows(c, tok)
    refs = [{"tbl": r["tbl"], "key": str(r["key"]), "entity_id": r.get("entity_id"), "name": r.get("name")} for r in refs]
    if not rows or not refs or not _fits(K, rows, refs):
        return None
    now = datetime.now()
    c.execute("DELETE FROM undo_offers WHERE made_at < ?", ((now - KEEP).isoformat(timespec="seconds"),))
    oid = uuid.uuid4().hex
    c.execute("INSERT INTO undo_offers (id, token, kind, refs, entity_id, actor, made_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
              (oid, tok, kind, json.dumps(refs, ensure_ascii=False), entity_id, audit.who()[0], now.isoformat(timespec="seconds")))
    pend = getattr(c, "_undo", None)
    if not pend or pend["token"] != tok:
        pend = c._undo = {"token": tok, "ids": []}
    pend["ids"].append(oid)
    return oid


def forget(c):
    c._undo = None


def reply(c):
    """After the request's commit: {offers, until} for the page, when exactly one new entry was sealed since the
    connection was made (undo_base) and it is the offer's; else the offers are taken back and None is given."""
    pend, c._undo = getattr(c, "_undo", None), None
    if not pend:
        return None
    base = getattr(c, "undo_base", None)
    tx = c.execute("SELECT id, at FROM audit_tx WHERE token = ?", (pend["token"],)).fetchone()
    last = c.execute("SELECT COALESCE(MAX(id), 0) FROM audit_tx").fetchone()[0]
    keep = []
    if tx and base is not None and tx[0] == last == base + 1:
        # Checked again against the entry as it was sealed: what the request wrote after the offer (Setup's books check
        # setting payments with no account to a bank account, say) can make it a change the kind can't put back.
        rows = _rows(c, pend["token"])
        for oid in pend["ids"]:
            o = c.execute("SELECT kind, refs FROM undo_offers WHERE id = ?", (oid,)).fetchone()
            if o and o[0] in KINDS and _fits(KINDS[o[0]], rows, json.loads(o[1])):
                keep.append(oid)
    gone = [i for i in pend["ids"] if i not in keep]
    if gone:
        c.executemany("DELETE FROM undo_offers WHERE id = ?", [(i,) for i in gone])
        c.commit()
    if not keep:
        return None
    until = datetime.fromisoformat(tx[1]) + timedelta(seconds=WINDOW)
    return {"offers": keep, "until": until.isoformat(timespec="seconds")}


# ---------- undoing ----------

def _entry_of(c, row_id, token):
    if token:
        r = c.execute("SELECT id FROM audit_tx WHERE token = ?", (token,)).fetchone()
        return r[0] if r else None
    r = c.execute("SELECT tx_id FROM audit_sealed WHERE row_id = ?", (row_id,)).fetchone() if audit._exists(c, "audit_sealed") else None
    return r[0] if r else None


def _name(off):
    names = list(dict.fromkeys(r.get("name") for r in off["refs"] if r.get("name")))
    return names[0] if len(names) == 1 else None


def _now_image(c, tbl, key):
    k, _, obj = audit._exprs(c, tbl, "X")
    pk = audit._key_columns(c, tbl)
    if len(pk) == 1:
        typ = next((r[2] for r in c.execute(f"PRAGMA table_info({audit._q(tbl)})") if r[1] == pk[0]), "")
        arg = int(key) if "INT" in (typ or "").upper() and re.fullmatch(r"-?\d+", key) else key
        row = c.execute(f"SELECT {obj} FROM {audit._q(tbl)} AS X WHERE X.{audit._q(pk[0])} = ?", (arg,)).fetchone()
    else:
        row = c.execute(f"SELECT {obj} FROM {audit._q(tbl)} AS X WHERE {k} = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def _same(a, b, norm=None):
    if norm:
        a, b = norm(a), norm(b)
    if a is None or b is None:
        return a is None and b is None
    return all(a[k] == b[k] for k in set(a) & set(b))


def _filed(c, rows):
    seen = set()
    for r in rows:
        for img in (_img(r["before"]), _img(r["after"])):
            if isinstance(img, dict) and img.get("entity_id") is not None and isinstance(img.get("month"), str):
                seen.add((img["entity_id"], img["month"]))
    for eid, month in sorted(seen):
        if db.closed_at(c, eid, month):
            code = c.execute("SELECT code FROM entities WHERE id = ?", (eid,)).fetchone()
            raise Refused(f"{db.month_label(month)} is filed for {code[0] if code else 'this company'}, so this can't be undone. "
                          f"Reopen it on the Monthly checklist first. {NOTHING}")


def touches_filed(c):
    """True when what this request wrote so far touches a filed month (_filed would refuse its Undo at once)."""
    if not c.ctx or not c.audited() or not ready(c):
        return False
    try:
        _filed(c, _rows(c, c.ctx.get("token")))
    except Refused:
        return True
    return False


LIST_WORDS = {"checklist_items": "checklist", "people_tasks": "reminders", "required_sets": "required documents"}
OTHER_WORDS = {"payments": "The payment it was explained with", "budget_lines": "The budget line linked with it",
               "statement_line_payments": "The bank line", "payment_lines": "Its account lines",
               "tasks": "A month's checklist item", "checklist_terms": "Its wording", "people_task_terms": "Its wording"}


def _since(c, K, off, rows, top):
    """Refuses when a record the entry changed was changed again since (a later trail row on it), or for a Setup kind
    when its list was changed since for the same company."""
    own = {r["tbl"] for r in off["refs"]}
    for tbl, key in dict.fromkeys((r["tbl"], r["row_key"]) for r in rows if _has(K["watch"], r["tbl"]) and r["tbl"] not in NEVER_WATCHED
                                  and r["op"] in ("insert", "update", "delete")):
        later = c.execute("SELECT id, token FROM audit_row WHERE tbl = ? AND row_key = ? AND id > ? ORDER BY id LIMIT 1",
                          (tbl, key, top)).fetchone()
        if later:
            n = _entry_of(c, later[0], later[1])
            # the record named, else what the change wrote with it (the payment a bank line was explained with)
            what = (_name(off) if tbl in own else OTHER_WORDS.get(tbl)) or "This"
            raise Refused(f"{what} was changed again since" + (f", in entry {n}," if n else " outside this app,")
                          + f" so Undo would overwrite that. Change it back by hand. {NOTHING}", entry=n)
    if not K["setup"]:
        return
    for r in off["refs"]:
        kind = MASTERS_TABLES.get(r["tbl"])
        per = r["tbl"] != "entities" and r.get("entity_id") is not None
        later = c.execute("SELECT id, token FROM audit_row WHERE tbl = ? AND id > ? AND op IN ('insert', 'update', 'delete')"
                          + (" AND entity_id = ?" if per else "") + " ORDER BY id LIMIT 1",
                          (r["tbl"], top) + ((r["entity_id"],) if per else ())).fetchone()
        if later:
            n = _entry_of(c, later[0], later[1])
            label = masters.KINDS[kind]["plural"] if kind else LIST_WORDS.get(r["tbl"], "reminders")
            raise Refused(f"The {label} list was changed since" + (f", in entry {n}," if n else " outside this app,")
                          + f" so Undo could undo more than this change. Change it back by hand. {NOTHING}", entry=n)


def _exact(c, K, rows):
    for tbl, key in dict.fromkeys((r["tbl"], r["row_key"]) for r in rows if _has(K["watch"], r["tbl"])
                                  and r["op"] in ("insert", "update", "delete")):
        if not _same(_first_before(rows, tbl, key), _now_image(c, tbl, key), K["norm"]):
            raise Refused(NOT_EXACT)


def load(c, ids):
    """The offers asked for, checked as far as they can be without the records: known, this person's, not used."""
    if not ready(c):
        raise Refused(UNKNOWN, 404)
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 20
            or not all(isinstance(i, str) and re.fullmatch(r"[0-9a-f]{32}", i) for i in ids)):
        raise Refused(f"Say which change to undo. {NOTHING}", 400)
    rf, c.row_factory = c.row_factory, sqlite3.Row
    try:
        offers = [c.execute("SELECT * FROM undo_offers WHERE id = ?", (i,)).fetchone() for i in dict.fromkeys(ids)]
    finally:
        c.row_factory = rf
    if not all(offers) or any(o["actor"] != audit.who()[0] for o in offers):
        raise Refused(UNKNOWN, 404)
    return [{**dict(o), "refs": json.loads(o["refs"])} for o in offers]


def apply(c, ids, clock=None):
    """Undoes the changes of these offers, all or nothing (see the module's notes). The caller commits. Returns
    {ok, of_entries, kind, name, removed?}; raises Refused."""
    offers = load(c, ids)
    now = clock() if clock else datetime.now()
    plan = []
    for off in offers:
        K = KINDS.get(off["kind"])
        if not K:
            raise Refused(UNKNOWN, 404)
        done = c.execute("""SELECT t.id FROM audit_row r JOIN audit_tx t ON t.token = r.token
                            WHERE r.tbl = 'undo' AND r.op = 'event' AND r.row_key = ? ORDER BY r.id LIMIT 1""", (off["token"],)).fetchone()
        if off["used_at"] or done:
            raise Refused(f"This was undone already" + (f", in entry {done[0]}." if done else ".") + f" {NOTHING}", entry=done[0] if done else None)
        tx = c.execute("SELECT id, at, entity_id FROM audit_tx WHERE token = ?", (off["token"],)).fetchone()
        if not tx:
            raise Refused(f"The change this Undo is for isn't in the audit trail. {NOTHING}")
        if (now - datetime.fromisoformat(tx[1])).total_seconds() > WINDOW:
            raise Refused(TOO_LATE)
        rows = _rows(c, off["token"])
        _filed(c, rows)
        top = max(r["id"] for r in rows)
        _since(c, K, off, rows, top)
        if K["check"]:
            K["check"](c, off, rows)
        plan.append((off, K, rows, tx))
    entries = [tx[0] for *_, tx in plan]
    kinds = list(dict.fromkeys(K["words"] for _, K, _, _ in plan))
    head = f"Undo of entr{'y' if len(entries) == 1 else 'ies'} {', '.join(str(n) for n in entries)}: {', '.join(kinds)}"
    ents = {tx[2] for *_, tx in plan}
    c.arm("user", "POST /api/undo", route="/api/undo", entity_id=ents.pop() if len(ents) == 1 else None, reason=head)
    extra = {}
    from .recon import ReconError
    for off, K, rows, tx in plan:
        try:
            out = K["reverse"](c, off, rows)
        except Refused:
            raise
        except masters.Refused as x:  # the edit's own refusal (in use, the only company, the lock): its words, and that nothing changed
            raise Refused(_nothing(x), x.status)
        except ReconError as x:
            raise Refused(_nothing(x), 409)
        if out:
            extra.update(out)
        if K["exact"]:
            _exact(c, K, rows)
        audit.event(c, "undo", off["token"], {"of_entry": tx[0], "kind": off["kind"],
                                              "records": [f"{r['tbl']}:{r['key']}" for r in off["refs"]]}, entity_id=tx[2])
        db.log(c, f"Undid entry {tx[0]} ({K['words']})")
        hit = c.execute("UPDATE undo_offers SET used_at = ?, used_token = ? WHERE id = ? AND used_at IS NULL",
                        (now.isoformat(timespec="seconds"), c.ctx["token"], off["id"])).rowcount
        if hit != 1:
            raise Refused(f"This was undone already. {NOTHING}")
    names = list(dict.fromkeys(n for off, *_ in plan for n in [_name(off)] if n))
    return {"ok": True, "of_entries": entries, "kind": plan[0][0]["kind"], "name": names[0] if len(names) == 1 else None,
            "n": 1 if len(names) == 1 else sum(len(off["refs"]) for off, *_ in plan), **extra}


def _nothing(x):
    s = str(x).strip()
    return s if s.endswith(NOTHING) or s.lower().endswith("nothing was changed.") else f"{s} {NOTHING}"


# The kinds whose Undo takes the record off again (it was added): the page closes the record's dialog rather than open it again.
TAKEN_OFF = ("payment.added", "payee.to_month", "setup.added", "setup.put_back", "statutory.added")


def words(out, entry):
    """What the page says once an undo is saved (entry: its own entry in the trail)."""
    if out["kind"] == "line.explained":
        what = (f"The bank line is waiting to be explained again; {out['removed']}, made from it, was removed too"
                if out.get("removed") else "The bank line is waiting to be explained again")
    elif out["kind"] == "lines.saved":
        what = f"The account lines of {out['name'] or 'the payment'} are back as they were"
    elif out["kind"] == "statement.imported":
        what = f"The {out['name'] or 'bank'} statement is taken off again"
    elif out["kind"] == "statement.removed":
        what = f"The {out['name'] or 'bank'} statement is back, with its lines and links"
    elif out["kind"] == "setup.pasted":
        what = "The list is back as it was before the paste"
    elif out["kind"] == "budget.line" and re.fullmatch(r"The \d+ budget lines", out["name"] or ""):
        what = f"{out['name']} are back as they were"
    elif out["kind"] == "line.reexplained":
        what = "The bank line is back as it was explained before"
    elif out["kind"] == "months.tidied":
        what = "The payments and checklist items Tidy up removed are back"
    elif out.get("taken_off"):
        what = f"{out['name'] or 'It'} is taken off again"
    elif out["kind"] == "setup.deleted":
        what = f"{out['name'] or 'The record'} is back"
    elif out["kind"] == "statutory.added" and out["n"] > 1:
        what = f"The {out['n']} statutory accounts are taken off again"
    elif out["kind"] in TAKEN_OFF:
        what = f"{out['name'] or 'It'} is taken off again" if out["n"] == 1 else f"The {out['n']} records are taken off again"
    else:
        what = f"{out['name'] or 'It'} is back as it was" if out["n"] == 1 else f"The {out['n']} records are back as they were"
    return f"{what}. The undo is entry {entry} in the audit trail."
