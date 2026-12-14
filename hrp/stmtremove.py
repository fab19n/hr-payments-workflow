"""Remove statement (review R31): a bank statement imported by mistake taken away again, and the Undo of an import and of a
removal.

remove(c, st) takes away the statement, its lines, every link from its lines to payments (and so to the SQL vouchers on
those payments) and every explanation on its lines (bank charge, no documents needed), and the notes of its reopenings.
A payment a removed line paid goes back to how it would be without that line: its paid date and amount are worked out
again from what is left, as the Undo of a link does (app._after_unlink). A payment made from its lines is not removed
(the person made it): only its links go, it keeps its amount and paid date, and the question says so. Another account's
line whose note named one of its lines as the other side of an own-account transfer is set back to "other account's
statement not imported yet", as classify left it before. What the import filled in on the bank
account (its number, or anything else the import's entry in the audit trail set there) is put back as it was before that
import, when it still is what the import set and no other statement of the account is left (one imported since was
checked against it). The statement's PDF is kept as the app keeps a removed document: its record
is marked removed and the file stays on disk, so Undo can put it back. Any statement not marked reconciled whose company
month is not filed may be removed, not only the latest; the next statement's opening check simply works on what is left.
Refused (recon.Locked) for a month marked reconciled ("Un-reconcile it first") or filed, or whose lines paid a payment of
a filed month ("Reopen it on the Monthly checklist first"), and by the same locks as unlinking by hand (a payment counted in a signed-off month's books; a filed
month's payment of a company kept in SQL Account). The caller arms the request (its reason is the History's words) and
commits.

The Undo kinds are in undo.py: statement.imported (undo_import: the import taken back as Remove would, and what the
import changed elsewhere, other statements' lines it marked and payments it marked paid, put back as they were before
it) and statement.removed (put_back: every row the removal wrote put back from its before image in the trail; refused
when a statement of the same account and month was imported since, as the import itself refuses a second one).
Works for any company kind and any bank; nothing names a company, bank or account.
"""
import json

from . import audit, db, recon, statements


def _web():
    from . import app as web  # the payment helpers live beside their routes
    return web


def find(c, sid):
    """The statement with its account's label and company, or None."""
    return c.execute("""SELECT s.*, a.label, a.entity_id, e.code FROM statements s JOIN accounts a ON a.id = s.account_id
                        JOIN entities e ON e.id = a.entity_id WHERE s.id = ?""", (sid,)).fetchone()


def name(st):
    """How the statement is named in words: Main December 2026."""
    return f"{st['label']} {db.month_label(st['month'])}"


def refuse(c, st):
    """Refuses (recon.Locked) removing a statement whose month is marked reconciled or whose company month is filed, or
    one whose lines are linked to a payment of a filed month (an earlier month's bill its line paid, say): its Undo
    would be refused at once (undo._filed), so it is refused here too, for a company kept here as for one kept in SQL."""
    if st["reconciled_at"]:
        raise recon.Locked(f"{name(st)} is marked reconciled, so its statement can't be removed. Un-reconcile it first: "
                           "Reopen month, with a reason.")
    if db.closed_at(c, st["entity_id"], st["month"]):
        raise recon.Locked(f"{db.month_label(st['month'])} is filed for {st['code']}, so the {st['label']} statement can't be "
                           "removed. Reopen it on the Monthly checklist first.")
    for p in c.execute(f"""SELECT DISTINCT p.entity_id, p.month, p.description, e.code FROM {db.line_links(c)} k
                           JOIN payments p ON p.id = k.payment_id JOIN entities e ON e.id = p.entity_id
                           WHERE k.statement_id = ? ORDER BY p.month, p.id""", (st["id"],)).fetchall():
        if db.closed_at(c, p["entity_id"], p["month"]):
            raise recon.Locked(f"{db.month_label(p['month'])} is filed for {p['code']}, and a line of the {st['label']} statement "
                               f"paid {p['description']} there, so the statement can't be removed. Reopen "
                               f"{db.month_label(p['month'])} on the Monthly checklist first.")


def _img(text):
    return json.loads(text) if text else None


def import_rows(c, sid):
    """The audit-trail rows of the entry that imported statement sid (the latest insert of that id), else []."""
    if not c.audited():
        return []
    r = c.execute("SELECT token FROM audit_row WHERE tbl = 'statements' AND row_key = ? AND op = 'insert' ORDER BY id DESC LIMIT 1",
                  (str(sid),)).fetchone()
    if not r or not r[0]:
        return []
    return c.execute("SELECT * FROM audit_row WHERE token = ? ORDER BY id", (r[0],)).fetchall()


def _set_by_import(c, st):
    """{field: (as before the import, as the import set it)} for what the import changed on the bank account and that is
    still as it set it."""
    first, last = {}, {}
    for r in import_rows(c, st["id"]):
        if r["tbl"] == "accounts" and r["row_key"] == str(st["account_id"]) and r["op"] == "update":
            b, a = _img(r["before"]), _img(r["after"])
            for k in a or {}:
                first.setdefault(k, (b or {}).get(k))
                last[k] = a.get(k)
    now = c.execute("SELECT * FROM accounts WHERE id = ?", (st["account_id"],)).fetchone()
    # Another statement of the account was imported against what this one filled in (its number checked against it): kept.
    if not now or c.execute("SELECT 1 FROM statements WHERE account_id = ? AND id <> ?", (st["account_id"], st["id"])).fetchone():
        return {}
    cols = now.keys()
    return {k: (first[k], last[k]) for k in last if k in cols and k != "id" and first[k] != last[k] and now[k] == last[k]}


def made_from_lines(st, p, dates):
    """A payment Create payment and link made from one of the statement's lines: no payee, planned at a blank amount, due
    the day of one of its lines, made after the statement was imported."""
    return (p["payee_id"] is None and p["planned_is_estimate"] == 0 and p["planned_amount"] is None and p["due_date"] in dates
            and (p["created_at"] or "") >= (st["imported_at"] or ""))


def _own_transfer_notes(c, st, lines):
    """Other statements' lines whose note classify wrote naming one of these lines as the other side of an own-account
    transfer ("Own-account transfer to <this account> (MYR 250.00)") are set back to the words classify uses before the
    other account's statement is imported, while still as classify set them and their month is not marked reconciled."""
    cur = c.execute("SELECT label, currency FROM accounts WHERE id = ?", (st["account_id"],)).fetchone()
    for l in lines:
        if not statements.OWN_TRANSFER.search(l["description"]):
            continue
        for o in c.execute("""SELECT l2.id, l2.amount FROM statement_lines l2 JOIN statements s2 ON s2.id = l2.statement_id
                              JOIN accounts a ON a.id = s2.account_id
                              WHERE a.entity_id = ? AND s2.account_id <> ? AND s2.reconciled_at IS NULL AND l2.txn_date = ?
                              AND (l2.amount > 0) <> ? AND l2.status = 'no_docs' AND l2.payment_id IS NULL""",
                           (st["entity_id"], st["account_id"], l["txn_date"], l["amount"] > 0)).fetchall():
            said = (f"Own-account transfer {'from' if o['amount'] > 0 else 'to'} {cur['label']}"
                    f" ({cur['currency']} {abs(l['amount']):,.2f})")
            c.execute("UPDATE statement_lines SET note = ? WHERE id = ? AND note = ?",
                      ("Own-account transfer (other account's statement not imported yet)", o["id"], said))


def remove(c, st):
    """Removes the statement st (find) as the module's notes say. Returns {name, lines, paid_back, still_paid, made,
    explained, linked, account}: the counts the question and the message use."""
    web = _web()
    refuse(c, st)
    sid = st["id"]
    lines = c.execute("SELECT * FROM statement_lines WHERE statement_id = ? ORDER BY line_no", (sid,)).fetchall()
    links = c.execute(f"SELECT line_id, payment_id FROM {db.line_links(c)} WHERE statement_id = ?", (sid,)).fetchall()
    pids = sorted({r["payment_id"] for r in links})
    snap = {pid: dict(r) for pid in pids for r in [c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()] if r}
    filed = web._filed_pays(c)
    dates = {l["txn_date"] for l in lines}
    made = [p for p in snap.values() if made_from_lines(st, p, dates)]
    explained = sum(1 for l in lines if l["status"] == "no_docs" and not l["payment_id"])
    _own_transfer_notes(c, st, lines)
    if db.has_line_links(c):
        c.execute("DELETE FROM statement_line_payments WHERE line_id IN (SELECT id FROM statement_lines WHERE statement_id = ?)", (sid,))
    c.execute("DELETE FROM statement_lines WHERE statement_id = ?", (sid,))
    if c.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'recon_reopens'").fetchone():
        c.execute("DELETE FROM recon_reopens WHERE statement_id = ?", (sid,))
    c.execute("DELETE FROM statements WHERE id = ?", (sid,))
    # The PDF is kept as a removed document is: off the lists, the file still on disk, its record kept.
    c.execute("""UPDATE documents SET removed_at = COALESCE(removed_at, ?), statement_id = NULL,
                 note = COALESCE(note || '; ', '') || ? WHERE statement_id = ? OR id = ?""",
              (db.now(), f"Statement removed {db.now()[:10]}: {name(st)}", sid, st["document_id"]))
    made_ids = {p["id"] for p in made}
    for pid in pids:
        # A payment made from its lines stays as the person made it (its amount and paid date): only its links go.
        if pid in snap and pid not in made_ids:
            web._after_unlink(c, pid)
    for pid, was in snap.items():
        recon.payment_lock(c, was, c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone(),
                           f"{was['description']} can't go back to not paid")
    web._refuse_filed_changes(c, filed)
    account = _set_by_import(c, st)
    if account:
        c.execute(f"UPDATE accounts SET {', '.join(f'{audit._q(k)} = ?' for k in account)} WHERE id = ?",
                  (*(was for was, _ in account.values()), st["account_id"]))
    paid_back = still = 0
    for pid, was in snap.items():
        if pid in made_ids:
            continue
        now = c.execute("SELECT paid_date FROM payments WHERE id = ?", (pid,)).fetchone()
        if was["paid_date"] and now and not now["paid_date"]:
            paid_back += 1
        else:
            still += 1
    db.log(c, f"Removed statement {name(st)}: {len(lines)} line{'s' if len(lines) != 1 else ''}"
              + (f", {paid_back} payment{'s' if paid_back != 1 else ''} back to not paid" if paid_back else "")
              + (f", {len(made)} payment{'s' if len(made) != 1 else ''} made from its lines kept" if made else "")
              + ("; the account number it filled in cleared" if "number" in account else "") + "; the PDF is kept")
    return {"name": name(st), "label": st["label"], "month": st["month"], "lines": len(lines), "paid_back": paid_back,
            "still_paid": still, "made": len(made), "explained": explained, "linked": len(pids),
            "account": {k: {"was": was, "set": now} for k, (was, now) in account.items()}}


def _n(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"


def question(out):
    """The question asked before removing, naming only what applies."""
    one = out["lines"] == 1
    s = f"Remove {out['label']}'s {db.month_label(out['month'])} statement? Its {_n(out['lines'], 'line')} go{'es' if one else ''}"
    if out["paid_back"]:
        s += (f", and the {_n(out['paid_back'], 'payment')} {'it' if one else 'they'} paid go{'es' if out['paid_back'] == 1 else ''}"
              " back to not paid")
    s += "."
    if out["still_paid"]:
        s += (f" {_n(out['still_paid'], 'other payment')} linked to its lines {'is' if out['still_paid'] == 1 else 'are'} unlinked, and "
              f"{'keeps its' if out['still_paid'] == 1 else 'keep their'} paid date from another line, an SQL voucher or a date typed in.")
    if out["explained"]:
        s += (f" The explanation{'s' if out['explained'] != 1 else ''} on {_n(out['explained'], 'line')} (a bank charge or no "
              f"documents needed) go{'es' if out['explained'] == 1 else ''} too.")
    if out["made"]:
        s += (f" {_n(out['made'], 'payment')} made from its lines stay{'s' if out['made'] == 1 else ''} as "
              f"{'it is' if out['made'] == 1 else 'they are'}, with {'its' if out['made'] == 1 else 'their'} amount and paid date: remove "
              f"{'it' if out['made'] == 1 else 'them'} yourself if {'it was' if out['made'] == 1 else 'they were'} wrong.")
    acct = out["account"]
    if "number" in acct:
        s += f" The account number it filled in ({acct['number']['set']}) is cleared from {out['label']} again."
    others = [k for k in acct if k != "number"]
    if others:
        s += f" What the import set on {out['label']} ({', '.join(others)}) goes back as it was."
    return s


def words(out):
    """The message once it is removed."""
    return (f"{out['name']} statement removed: {_n(out['lines'], 'line')}"
            + (f", {_n(out['paid_back'], 'payment')} back to not paid" if out["paid_back"] else "")
            + (f"; {_n(out['made'], 'payment')} made from its lines kept" if out["made"] else "") + ". The PDF is kept.")


def reason(out):
    """The History's words for the removal (the entry's reason)."""
    return f"Statement removed: {out['label']}, {db.month_label(out['month'])}, {_n(out['lines'], 'line')}"


# ---------- the Undo of an import and of a removal (undo.py's kinds) ----------

SKIP = ("activity", "events", "undo", "restore")


def _changes(rows):
    return [r for r in rows if r["op"] in ("insert", "update", "delete") and r["tbl"] not in SKIP]


def _first_before(rows, tbl, key):
    for r in rows:
        if r["tbl"] == tbl and r["row_key"] == key and r["op"] in ("insert", "update", "delete"):
            return _img(r["before"])
    return None


def _where(c, tbl, img):
    keys = audit._key_columns(c, tbl)
    if not keys or any(k not in img for k in keys):
        return None, None
    return " AND ".join(f"{audit._q(k)} = ?" for k in keys), tuple(img[k] for k in keys)


def _set_row(c, tbl, img, where, args):
    cols = [k for k in audit._columns(c, tbl) if k in img]
    c.execute(f"UPDATE {audit._q(tbl)} SET {', '.join(f'{audit._q(k)} = ?' for k in cols)} WHERE {where}",
              (*(img[k] for k in cols), *args))


def put_back(c, rows, not_exact):
    """Puts back every row the removal's entry wrote, from the trail's before images, newest first: a row it deleted is
    inserted again with its own key, a row it changed is set back, a row it added is taken away. A key taken since (by a
    record added since) can't be put back exactly: not_exact() raises. A bank line's own link, added again by its
    trigger as the line comes back, takes its kept amount."""
    for r in reversed(_changes(rows)):
        tbl, before, after = r["tbl"], _img(r["before"]), _img(r["after"])
        img = before if r["op"] != "insert" else after
        where, args = _where(c, tbl, img or {})
        if not where:
            not_exact()
        there = c.execute(f"SELECT 1 FROM {audit._q(tbl)} WHERE {where}", args).fetchone()
        if r["op"] == "delete":
            if there:
                if tbl != "statement_line_payments":
                    not_exact()
                _set_row(c, tbl, before, where, args)
                continue
            cols = [k for k in audit._columns(c, tbl) if k in before]
            c.execute(f"INSERT INTO {audit._q(tbl)} ({', '.join(audit._q(k) for k in cols)}) VALUES ({', '.join('?' * len(cols))})",
                      tuple(before[k] for k in cols))
        elif r["op"] == "update":
            if not there:
                not_exact()
            _set_row(c, tbl, before, where, args)
        else:
            c.execute(f"DELETE FROM {audit._q(tbl)} WHERE {where}", args)


def undo_import(c, sid, rows, gone, not_exact):
    """The Undo of an import: the statement removed as Remove would (its own refusals), then what the import changed on
    other statements' lines (bank charges and own transfers it marked) and on payments (paid by its lines) set back to
    how they were before it; the months it set up stay set up. gone(): the statement is no longer there. Checked
    exactly against the trail's before images."""
    st = find(c, sid)
    if not st:
        gone()
    remove(c, st)
    put = []
    for r in _changes(rows):
        if r["tbl"] in ("statement_lines", "payments", "accounts") and r["op"] == "update" and (r["tbl"], r["row_key"]) not in put:
            put.append((r["tbl"], r["row_key"]))
    for tbl, key in put:
        img = _first_before(rows, tbl, key)
        if img is None:  # added by the import: its own lines (gone with it) or a payment of a month it set up (stays)
            continue
        where, args = _where(c, tbl, img)
        if not where or not c.execute(f"SELECT 1 FROM {audit._q(tbl)} WHERE {where}", args).fetchone():
            not_exact()
        _set_row(c, tbl, img, where, args)
    return put
