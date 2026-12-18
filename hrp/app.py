"""Local web app. Listens on 127.0.0.1 only, so nothing outside this PC can reach it."""
import calendar
import functools
import io
import json
import logging
import math
import os
import re
import secrets
import shutil
import sqlite3
import threading
import zipfile
from datetime import date, datetime
from pathlib import Path, PureWindowsPath
from urllib.parse import quote

import pyzipper
from flask import Flask, abort, g, jsonify, make_response, request, send_file

from . import (appsettings, audit, auditpack, auditread, books, booksexcel, budgetexcel, checklistbook, config, budget as stored, db, finstatements, invoicepdf, ledger, masters, nextup, pages, recon, reports,
               monthly, myinvois, packcheck, partybook, payrollcheck, receivables, restore, rulebook, rules, setupfile, sqlfetch,
               sqlimport, statements, statutory, stmtremove, bankrecpdf, formcode)
from . import einvoicebook
from . import events
from . import undo
from . import vouchers
from . import acctlines
from . import search as finder
from . import overview as ovcards
from .config import BACKUP_DIR, DATA_DIR, DB_PATH, EXPORTS_DIR, PACKS_DIR, SETTINGS, PROGRAM_DIR
from .docstore import path_of, store, verify

app = Flask(__name__, static_folder=str(PROGRAM_DIR / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 40 * 1024 * 1024
app.json.sort_keys = False  # lists such as the payment types keep the order in rules.py

ALLOWED_HOSTS = {f"127.0.0.1:{SETTINGS['port']}", f"localhost:{SETTINGS['port']}"}

# The app answers more than one request at a time (review R16): pages and reports, which only read, run side by side, each
# with its own query_only connection (con()), so a long report never holds up another page. Every request that can change
# the records, or anything kept beside them, runs one at a time behind WRITES, from before its first read to after its
# connection is closed: undo.py's offer and its check-then-mark, the audit trail's "exactly one more entry" (undo.reply),
# the voucher numbers given and the files written beside records.db (the head file, the voucher note, settings.json,
# backups, packs) rely on that.
THREADED = True
WRITES = threading.RLock()


def writes(environ):
    """Whether a request can change the records or anything beside them, so it runs behind WRITES: every request other
    than a GET or HEAD, and a GET that notes in the audit trail that a file was handed over (audited_read, log_read).
    Every other GET only reads: its connection is query_only and it writes no file, setting or record."""
    if environ.get("REQUEST_METHOD", "GET").upper() not in ("GET", "HEAD"):
        return True
    try:
        endpoint, _args = app.url_map.bind_to_environ(environ).match(method="GET")
    except Exception:  # no such page (404), or a redirect: nothing is read or written
        return False
    return bool(getattr(app.view_functions.get(endpoint), "audited_read", None))


class _OneWriter:
    """WSGI wrapper round the app: a request that writes waits for WRITES and holds it until Flask has run its
    after_request and teardown steps (log_read's entry, the connection closed)."""

    def __init__(self, inner):
        self.inner = inner

    def __call__(self, environ, start_response):
        if not writes(environ):
            return self.inner(environ, start_response)
        with WRITES:
            return self.inner(environ, start_response)


app.wsgi_app = _OneWriter(app.wsgi_app)


@app.before_request
def guard():
    # Blocks other websites open in the same browser from reaching this app (DNS rebinding / cross-site posts).
    if request.host not in ALLOWED_HOSTS:
        abort(403)
    if request.method not in ("GET", "HEAD") and request.headers.get("X-HRP") != "1":
        abort(403)


@app.after_request
def headers(resp):
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    # A document shown in the payment dialog's viewer (a PDF, only ever inline for a PDF or an image) may be framed by the
    # app's own page; nothing else may be framed at all.
    framed = "'self'" if request.endpoint == "doc_file" else "'none'"
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                               f"frame-src 'self'; object-src 'self'; frame-ancestors {framed}")
    return resp


class _QuietSearch(logging.Filter):
    """The console's request line for /api/search (slice 10) and /api/entry/suggest is written without what was typed: the
    words typed never go into a log, an address the app writes, the trail or any store."""
    def filter(self, record):
        record.msg = quiet_search(record.msg)
        if record.args:
            record.args = tuple(quiet_search(a) for a in record.args) if isinstance(record.args, tuple) else record.args
        return True


QUIET_PATHS = ("/api/search", "/api/entry/suggest")  # what is typed into them (a person's name, a pay figure) is never logged


def quiet_search(s):
    """A request line with the query of /api/search or /api/entry/suggest (Add payment's account lines, asked as the
    description and amount are typed) taken out: everything from its ? to the HTTP version."""
    if not isinstance(s, str):
        return s
    for path in QUIET_PATHS:
        if path + "?" in s:
            i, j = s.find(path + "?"), s.rfind(" HTTP/")
            return s[:i] + path + (s[j:] if j > i else "")
    return s


logging.getLogger("werkzeug").addFilter(_QuietSearch())


def audited_read(kind):
    """Marks a GET route that hands over a file (a document, an audit pack, an export): when it succeeds, an 'opened'
    event goes into the audit trail. Only for requests the browser says come from this app itself (Sec-Fetch-Site
    same-origin, or none for a link typed or opened from a bookmark), so another website can't fill the trail."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            g.read_kind = kind
            return fn(*a, **kw)
        wrapper.audited_read = kind
        return wrapper
    return deco


@app.after_request
def log_read(resp):
    kind = g.pop("read_kind", None)
    if kind and 200 <= resp.status_code < 300 and request.headers.get("Sec-Fetch-Site", "none") in ("same-origin", "none"):
        try:
            c = db.connect()
            try:
                eid = request.args.get("entity_id", type=int)
                c.arm("user", f"Opened {kind}", route=request.url_rule.rule if request.url_rule else None, entity_id=eid)
                name = resp.headers.get("Content-Disposition", "")
                audit.event(c, "read", kind, {"path": request.full_path.rstrip("?"), "file": name.split("filename=")[-1].strip('"') if "filename=" in name else None},
                            entity_id=eid)
                c.commit()
            finally:
                c.close()
        except sqlite3.Error:
            pass  # a busy records.db never stops a download; the read just isn't noted
    return resp


def con():
    # One connection per request, closed afterwards; an open connection keeps records.db locked on Windows.
    if "con" not in g:
        g.con = db.connect()
        if request.method in ("GET", "HEAD"):
            # Looking at a page never changes the records, so another website can't make it do so through a link.
            g.con.execute("PRAGMA query_only = ON")
        else:
            # The lock's backstop reads the records as last committed through a second connection, so this one keeps
            # its changes in memory until the commit (a spill would lock records.db against that read). Set before the
            # first write: arm() below starts the transaction.
            g.con.execute("PRAGMA cache_spill = OFF")
            # The last entry before this request: an Undo is offered only when the request seals exactly one more (undo.reply).
            g.con.undo_base = g.con.execute("SELECT COALESCE(MAX(id), 0) FROM audit_tx").fetchone()[0] if g.con.audited() else None
            g.con.arm(**_trail_context())
            # Whatever this request writes, a signed-off month's figures stay as they were, or the commit is refused
            # and undone (recon.GUARD).
            g.con.guard = recon.GUARD
    return g.con


IMPORTS = ("/api/statements", "/api/sql/apply", "/api/setup/import")  # requests whose changes the trail shows as an import


def _trail_context():
    """Who, how and why for the audit trail, for a request that may change the records: the Windows user (audit.who),
    the source (an automatic set-up the page asks for, an import, else the user), the route, the company and the reason
    the page sent. Only those keys are read from the body (a backup's password is never touched)."""
    b = request.get_json(silent=True) if request.is_json else None
    b = b if isinstance(b, dict) else {}
    source = "import" if request.path in IMPORTS else "auto" if b.get("auto") is True else "user"
    try:
        eid = int(b.get("entity_id") if b.get("entity_id") is not None else request.form.get("entity_id"))
    except (TypeError, ValueError):
        eid = None
    reason = b.get("reason") if isinstance(b.get("reason"), str) and b.get("reason").strip() else None
    return {"source": source, "action": f"{request.method} {request.path}",
            "route": request.url_rule.rule if request.url_rule else None, "entity_id": eid,
            "reason": reason.strip()[:500] if reason else None}


@app.teardown_appcontext
def close_con(_exc):
    c = g.pop("con", None)
    if c is not None:
        c.close()


def rows(cur):
    return [dict(r) for r in cur]


def err(msg, code=400):
    return jsonify({"error": msg}), code


MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])", re.ASCII)


def month_from(value):
    """A month taken from a request, e.g. 2026-10; anything else is refused before it reaches the records."""
    if not isinstance(value, str) or not MONTH.fullmatch(value):
        abort(make_response(*err("That isn't a month. Months are written like 2026-10.")))
    return value


DAY = re.compile(r"[2-9]\d{3}-\d{2}-\d{2}", re.ASCII)  # from the year 2000 on, as the Budget page's date box allows


def iso_day(value):
    """value when it is a date written like 2026-10-20, else None."""
    try:
        return date.fromisoformat(value).isoformat() if isinstance(value, str) and DAY.fullmatch(value) else None
    except ValueError:
        return None


def day_from(value):
    """A date taken from a request, e.g. 2026-10-20, or today when none is given; anything else is refused."""
    if not value:
        return date.today().isoformat()
    return iso_day(value) or abort(make_response(*err("That isn't a date. Dates are written like 2026-10-20.")))


def id_from(value):
    """An id taken from a request; anything else is refused before it reaches the records."""
    try:
        return int(value)
    except ValueError:
        abort(make_response(*err("That isn't a company.")))


def entity(c, eid):
    e = c.execute("SELECT * FROM entities WHERE id = ?", (eid,)).fetchone()
    if not e:
        abort(404)
    return e


@app.get("/")
def index():
    return send_file(PROGRAM_DIR / "static" / "index.html")


@app.get("/api/meta")
def meta():
    c = con()
    ents = rows(c.execute("SELECT * FROM entities ORDER BY sort, id"))
    R = rulebook.get(c)
    for e in ents:
        e["accounts"] = rows(c.execute("SELECT * FROM accounts WHERE entity_id = ? ORDER BY sort, id", (e["id"],)))
        e["kind"] = pages.kind_of(e["uses_sql"])
        e["kind_label"] = pages.KINDS[e["kind"]]
        e["pages"] = pages.pages_for(e["kind"])
    return jsonify({
        "entities": ents, "doc_types": R.doc_types, "categories": R.categories,
        "category_info": {k: {"active": t["active"], "direction": t["direction"], "system": t["system"]} for k, t in R.types.items()},
        "doc_info": {k: {"active": d["active"], "from_sql": d["from_sql"], "system": d["system"]} for k, d in R.docs.items()},
        "required": {k: (R.set_for(k) or R.set_for("other") or {"docs": []})["docs"] for k in R.types}, "sql_only": sorted(R.sql_only),
        "data_dir": str(DATA_DIR), "backup_dir": SETTINGS.get("backup_dir") or "", "settings": appsettings.values(),
        "sql_exports_dir": sqlfetch.folder_of(SETTINGS), "sql_exports_default": not (SETTINGS.get("sql_exports_dir") or "").strip(),
        **_meta_monthly(c),
        "parties": rows(c.execute("""SELECT id, entity_id, kind, name, short_name, sql_code, active FROM parties
                                     ORDER BY name COLLATE NOCASE, id""")) if partybook.ready(c) else [],
    })


def _meta_monthly(c):
    """The joiner and leaver reminders (for the recurring payment drawer's note) and every checklist code in use with
    its latest title and companies (for Setup's filing words)."""
    B = checklistbook.get(c)
    people = []
    for p in B.people():
        t = B.people_term(p["key"], "9999-12")
        people.append({"key": p["key"], "kind": p["kind"], "short_name": p.get("short_name"),
                       "title": t["title"] if t else None, "active": bool(t)})
    codes = {}
    if B.from_tables:
        names = {r["id"]: r["code"] for r in c.execute("SELECT id, code FROM entities")}
        for (eid, code), it in sorted(B.items.items(), key=lambda kv: kv[1]["id"]):
            codes.setdefault(code, [it["name"] or code, []])[1].append(names.get(eid, "?"))
    return {"people_tasks": people, "checklist_codes": {k: f"{n} ({', '.join(cs)})" for k, (n, cs) in codes.items()}}


def docs_for(c, field, ident):
    out = rows(c.execute(f"""SELECT * FROM documents WHERE {field} = ? AND replaced_by IS NULL AND removed_at IS NULL
                             ORDER BY uploaded_at""", (ident,)))
    for d in out:
        d["label"] = rulebook.get(c).doc_label(d["doc_type"])
    return out


@app.get("/api/month")
def month_view():
    eid, month = int(request.args["entity"]), month_from(request.args.get("month"))
    c = con()
    e = entity(c, eid)
    today = date.today().isoformat()
    tasks = rows(c.execute("SELECT * FROM tasks WHERE entity_id = ? AND month = ? ORDER BY due_date, sort", (eid, month)))
    checks, replaced = _payroll_checks(c, eid, month), _replaced(c, eid, month)
    for t in tasks:
        t["evidence"] = db.evidence(c, task=t)
        t.update(db.task_status(c, e, t, t["evidence"]))
        t["required_docs"] = json.loads(t["required_docs"])
        t["documents"] = docs_for(c, "task_id", t["id"])
        for d in t["documents"]:  # the workbook the Payroll check filed, and the earlier ones it replaced (the checklist shows them)
            d["from_check"] = d["id"] in checks
            d["earlier"] = _earlier(d, replaced, checks)
        t["sql_docs"] = _taken_back(c, rows(c.execute(
            """SELECT id, entity_id, doc_no, doc_type, amount, einvoice, einvoice_status, einvoice_link FROM sql_entries
               WHERE task_id = ? ORDER BY doc_date""", (t["id"],))))
        t["not_counted"] = db.not_counted(c, task=t)
        t["flag"] = db.task_flag(c, e, t, today, t["done"])
    pays = rows(c.execute(
        """SELECT p.*, a.label AS account_label, py.bank_details, py.reference AS payee_ref
           FROM payments p LEFT JOIN accounts a ON a.id = p.account_id LEFT JOIN payees py ON py.id = p.payee_id
           WHERE p.entity_id = ? AND p.month = ? ORDER BY p.due_date, p.id""", (eid, month)))
    for p in pays:  # our own voucher number (vouchers.py), shown as Our no. beside SQL's
        p["voucher_no"] = vouchers.number_of(c, p["id"])
    # its account lines (acctlines.py), for the payment dialog: a company kept in SQL Account only
    chart = acctlines.chart(c, eid) if e["uses_sql"] and acctlines.ready(c) else None
    for p in pays:
        p["entry"] = acctlines.view(c, p, chart) if chart is not None else None
    for p in pays:
        p["evidence"] = db.evidence(c, pay=p)
        p["status"], p["missing"] = db.payment_status(c, p, e["uses_sql"], p["evidence"])
        p["not_counted"] = db.not_counted(c, pay=p)
        p["flag"] = db.payment_flag(c, e, p, today)
        p["documents"] = docs_for(c, "payment_id", p["id"])
        p["required"] = rulebook.get(c).required_docs(p["category"], e["uses_sql"], p["month"], p["entity_id"])
        # (a line paying several payments shows the part of it this payment is)
        p["bank_lines"] = rows(c.execute(f"""SELECT l.id, l.txn_date, k.amount, l.description FROM {db.line_links(c)} k
                                            JOIN statement_lines l ON l.id = k.line_id WHERE k.payment_id = ?""", (p["id"],)))
        p["bank_total"] = db.linked_total(c, p)
        p["line_rest"] = stored.line_rest(c, p)  # what its budget line keeps that the payment's Confirm tick would end
        p["sql_entries"] = rows(c.execute(
            "SELECT id, doc_no, doc_date, amount, direction, kind FROM sql_entries WHERE payment_id = ? ORDER BY doc_date, id", (p["id"],)))
        journals = [x for x in p["sql_entries"] if x["kind"] == "journal"] if partybook.ready(c) else []
        for x in journals:  # a journal is shown for what it moves on the bank, as a voucher for its amount
            x["dockey"] = c.execute("SELECT dockey FROM sql_entries WHERE id = ?", (x["id"],)).fetchone()[0]
        _journal_moves(c, p["entity_id"], journals, as_amount=True)
        for x in journals:
            del x["dockey"]
        p["not_in_sql"] = db.not_in_sql(e, p)
        p["sql_difference"] = _sql_difference(c, p) if e["uses_sql"] else None
        p["sql_changed"] = []
    # A linked SQL voucher edited in SQL since it was linked (its newer entry waits on the SQL import page for the link to be
    # moved): the payment dialog says so, in the SQL import page's words.
    if e["uses_sql"] and pays:
        by_id = {p["id"]: p for p in pays}
        for x in sqlimport.changed_linked(c, eid):
            if x["payment"]["id"] in by_id:
                by_id[x["payment"]["id"]]["sql_changed"].append(
                    {"doc_no": x["doc_no"], "words": x["words"], "version": (x["ledger"] or {}).get("version")})
    latest = payrollcheck.latest(c, eid, month) if payrollcheck.ready(c) else None
    return jsonify({"entity": dict(e), "month": month, "label": db.month_label(month), "tasks": tasks, "payments": pays,
                    "set_up": _set_up(c, eid, month), "before_first": db.before_tracking(e, month),
                    "closed_at": db.closed_at(c, eid, month),
                    # The month's latest payroll workbook check, for the salary rows of the Payments register (no report, no names).
                    "payroll_check": {k: latest[k] for k in ("id", "checked_at", "to_fix", "to_check", "notes")} if latest else None})


def _sql_difference(c, p):
    """Why the SQL vouchers linked to payment p don't add up to its amount, as one sentence for the register and the
    payment dialog, or None. p: as /api/month gives it, a journal shown for what it moves on the bank. A voucher on
    several rows counts them all, one changed in SQL and linked twice only its latest, and money coming back is taken
    off. Nothing is said when it can't be told: no amount yet, a payment in another currency (SQL's figures here are its
    ringgit ones), or a journal whose move on the bank isn't known. A customer invoice is not a voucher. It only informs.
    Only the month's own reply carries it: it names amounts, so nothing that hides a person's pay or zakat reads it."""
    shown = {x["id"]: x for x in p["sql_entries"] if x["kind"] != "invoice"}
    if p["amount"] is None or (p["currency"] or "MYR") != "MYR" or not shown:
        return None
    if any(x["kind"] == "journal" and x.get("bank_move") is None for x in shown.values()):
        return None
    rows_of = {}
    for r in c.execute("SELECT id, import_id, doc_no, doc_type, kind FROM sql_entries WHERE payment_id = ? ORDER BY doc_date, id",
                       (p["id"],)):
        if r["id"] in shown:
            rows_of.setdefault((r["kind"] or "payment", r["doc_type"] or "", r["doc_no"].strip().upper()), []).append(r)
    total, names = 0, []
    for rs in rows_of.values():
        last = max(r["import_id"] for r in rs)
        for x in (shown[r["id"]] for r in rs if r["import_id"] == last):
            sen = round(x["amount"] * 100)
            total += -sen if x["direction"] and x["direction"] != p["direction"] else sen
        names.append(rs[-1]["doc_no"])
    entered = round(p["amount"] * 100)
    if total == entered:
        return None
    rm = lambda sen: f"{'-' if sen < 0 else ''}RM {abs(sen) / 100:,.2f}"
    one = len(names) == 1
    verb = ("receives" if one else "receive") if p["direction"] == "in" else ("pays" if one else "pay")
    named = names[0] if one else f"{', '.join(names[:-1])} and {names[-1]}"
    return (f"Entered here {rm(entered)}, but SQL {named} {verb} {rm(total)}{'' if one else ' together'}: "
            f"{rm(abs(total - entered))} {'less' if total < entered else 'more'} in SQL.")


def _payroll_checks(c, eid, month):
    """The month's payroll workbook checks by the document each filed: {document id: {checked_at, to_fix, to_check, notes}}."""
    if not payrollcheck.ready(c):
        return {}
    return {r["document_id"]: {k: r[k] for k in ("checked_at", "to_fix", "to_check", "notes")} for r in c.execute(
        "SELECT document_id, checked_at, to_fix, to_check, notes FROM payroll_checks WHERE entity_id = ? AND month = ?",
        (eid, month)) if r["document_id"] is not None}


def _replaced(c, eid, month):
    """The month's checklist documents that a later one replaced, in one read: {id of the one that replaced it: [rows]}, newest
    first."""
    out = {}
    for r in c.execute("""SELECT id, original_name, uploaded_at, replaced_by FROM documents
                          WHERE replaced_by IS NOT NULL AND task_id IN (SELECT id FROM tasks WHERE entity_id = ? AND month = ?)
                          ORDER BY uploaded_at DESC, id DESC""", (eid, month)):
        out.setdefault(r["replaced_by"], []).append(r)
    return out


def _earlier(d, replaced, checks):
    """The documents a current document replaced, every branch (one check can retire several), newest first: {name, uploaded_at,
    replaced_at, check (what the Payroll check found in it, or None)}. Names only: the files stay in the records and the audit trail."""
    out, todo, seen = [], [(d["id"], d["uploaded_at"])], set()
    while todo:
        cur, at = todo.pop(0)
        for old in replaced.get(cur, []):
            if old["id"] in seen:  # damaged records: never loop
                continue
            seen.add(old["id"])
            out.append({"name": old["original_name"], "uploaded_at": old["uploaded_at"], "replaced_at": at, "check": checks.get(old["id"])})
            todo.append((old["id"], old["uploaded_at"]))
    return sorted(out, key=lambda x: x["uploaded_at"] or "", reverse=True)


def _taken_back(c, docs):
    """Marks each SQL document whose e-Invoice a refund or credit note takes back (db.taken_back_by), so no screen
    calls that e-Invoice validated."""
    for x in docs:
        x["taken_back_by"] = db.taken_back_by(c, x)
    return docs


def _set_up(c, eid, month):
    return bool(c.execute("SELECT 1 FROM months WHERE entity_id = ? AND month = ?", (eid, month)).fetchone())


def _budget(c, eid, month, as_at):
    """A month's payments out with no stored budget, split at the balance date (budget.worked_out)."""
    return stored.worked_out(c, eid, month, as_at)


@app.get("/api/budget")
def budget():
    """The month's stored budget when it has one (as at the date asked for, else the one kept with it; budget.view: its
    lines and the payments with no line), else the list worked out from its payments (budget.worked_out), which can be set
    up (POST /api/budget/setup). The ringgit bank balance is read only from the stored budget (balance: None while none
    is entered, and always for a month not set up); funds_to_request is what is still to pay in ringgit less that
    balance, None while there is no balance (never worked out from a blank as 0). requisition: the buffer, the typed fund
    requisition, the suggestion and the figure used (budget.fund_requisition). already_paid: what was actually paid by the
    balance date, per currency. bank: the company's own account the balance is for, from Setup (budget.bank_account),
    which names the bank on the page. closed_at: when the month was marked as filed, else None; its budget is then read only
    (budget.filed)."""
    eid, month = int(request.args["entity"]), month_from(request.args.get("month"))
    c = con()
    e = entity(c, eid)
    hdr = stored.header(c, eid, month)
    as_at = day_from(request.args["as_at"]) if request.args.get("as_at") else stored.default_as_at(hdr)
    balance = stored.balance_of(hdr)
    out = {"entity": dict(e), "month": month, "label": db.month_label(month), "set_up": _set_up(c, eid, month), "as_at": as_at,
           "stored": bool(hdr), "balance": balance, "bank": stored.bank_account(c, eid), "today": date.today().isoformat(),
           "closed_at": stored.filed(c, eid, month)}
    if hdr:
        v = stored.view(c, eid, month, as_at)
        # Funds to request only when the balance is for this date: a balance kept for another date is never set against
        # what is still to pay now (None, and the page says which date the balance is for).
        return jsonify({**out, "saved_as_at": hdr["as_at"], **v,
                        "funds_to_request": stored.funds_to_request(v["totals"], stored.balance_for(hdr, as_at)),
                        "requisition": stored.fund_requisition(hdr, v["totals"], as_at)})
    to_pay, paid, totals = _budget(c, eid, month, as_at)
    return jsonify({**out, "saved_as_at": None, "to_pay": to_pay, "paid": paid, "totals": totals, "funds_to_request": None,
                    "requisition": stored.fund_requisition(None, totals, as_at),
                    "already_paid": stored.already_paid(to_pay + paid), "section_names": stored.SECTIONS,
                    "previous": bool(stored.header(c, eid, db.shift_month(month, -1)))})


def _budget_totals(c, eid, month, as_at):
    """What is still to pay as at a date per currency, from the stored budget when the month has one (as the Budget page
    has it), else from the payments."""
    if stored.header(c, eid, month):
        return stored.view(c, eid, month, as_at)["totals"]
    return _budget(c, eid, month, as_at)[2]


def _budget_call(fn, offer=None):
    """Runs a change to a stored budget; what it refuses comes back as a plain message. offer(c, out): offers its Undo once
    it is made (a budget line saved, batch 7 C2), given back with the reply."""
    c = con()
    try:
        out = fn(c)
        if offer:
            offer(c, out)
    except LookupError as x:
        c.rollback()
        undo.forget(c)
        return err(str(x), 404)
    except ValueError as x:
        c.rollback()
        undo.forget(c)
        return err(str(x))
    c.commit()
    return jsonify({"ok": True, "result": out, **_undo_key(c)})


def _offer_lines(lids, name=None):
    """The Undo of a budget line save (batch 7 C2): every row it wrote put back (undo.py, budget.line). lids: the lines saved,
    or a function of the change's result giving them."""
    def offer(c, out):
        ids = lids(out) if callable(lids) else lids
        rows_ = [c.execute("SELECT id, entity_id, description FROM budget_lines WHERE id = ?", (i,)).fetchone() for i in ids or []]
        eid = next((r["entity_id"] for r in rows_ if r), None)
        one = [r for r in rows_ if r]
        label = name or (f"The budget line {one[0]['description']}" if len(ids or []) == 1 and one and one[0]["description"]
                         else "The budget line" if len(ids or []) == 1 else "The budget lines")
        undo.offer(c, "budget.line", [{"tbl": "budget_lines", "key": i, "entity_id": eid, "name": label} for i in ids or []], eid)
    return offer


def _body():
    b = request.get_json(silent=True)
    return b if isinstance(b, dict) else {}


def _budget_key(b):
    c = con()
    return entity(c, int(b["entity_id"]))["id"], month_from(b.get("month"))


@app.post("/api/budget/setup")
def budget_setup():
    b = _body()
    eid, month = _budget_key(b)
    return _budget_call(lambda c: stored.set_up(c, eid, month))


@app.post("/api/budget/header")
def budget_header():
    b = _body()
    eid, month = _budget_key(b)
    if b.get("as_at") and not iso_day(b["as_at"]):
        return err("That isn't a date. Dates are written like 2026-10-20.")
    return _budget_call(lambda c: stored.update_header(c, eid, month, b))


@app.post("/api/budget/delete")
def budget_delete():
    """Deletes the month's stored budget (budget.delete_budget); lines: how many lines the page asking showed."""
    b = _body()
    eid, month = _budget_key(b)
    seen = b.get("lines")
    if seen is not None and (not isinstance(seen, int) or isinstance(seen, bool)):
        return err("Read the budget again, then delete it.")
    return _budget_call(lambda c: stored.delete_budget(c, eid, month, seen))


@app.post("/api/budget/lines")
def budget_add_line():
    b = _body()
    eid, month = _budget_key(b)
    return _budget_call(lambda c: stored.add_line(c, eid, month, b), _offer_lines(lambda lid: [lid]))


@app.post("/api/budget/lines/delete")
def budget_delete_lines():
    ids = _body().get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        return err("Choose the lines to delete.")
    return _budget_call(lambda c: stored.delete_lines(c, ids), _deleted_lines(ids))


def _deleted_lines(ids):
    """The Undo of budget lines deleted (batch 7 C2): named before they go, offered once they are gone."""
    def offer(c, out):
        n = len(ids)
        _offer_lines(ids, "The budget line" if n == 1 else f"The {n} budget lines")(c, out)
    return offer


@app.patch("/api/budget/lines/<int:lid>")
def budget_update_line(lid):
    return _budget_call(lambda c: stored.update_line(c, lid, _body()), _offer_lines([lid]))


@app.delete("/api/budget/lines/<int:lid>")
def budget_delete_line(lid):
    return _budget_call(lambda c: stored.delete_lines(c, [lid]), _deleted_lines([lid]))


@app.get("/api/overview")
def overview():
    """Each company's budget is as at the date of the bank balance kept with its stored budget (default today).
    as_at_<company id> still asks for another date (the page no longer sends one since slice 8; tests do); one that can't
    be read is taken as that default, so a bad date can't hide the whole page. A month marked as filed
    (closed_at) is done with: what is past due, missing or left to explain in it isn't counted."""
    month = month_from(request.args.get("month"))
    c = con()
    out = []
    today = date.today().isoformat()
    for e in c.execute("SELECT * FROM entities WHERE active = 1 ORDER BY sort, id").fetchall():
        as_at = iso_day(request.args.get(f"as_at_{e['id']}")) or stored.default_as_at(stored.header(c, e["id"], month))
        pays = c.execute("SELECT * FROM payments WHERE entity_id = ? AND month = ?", (e["id"], month)).fetchall()
        st = [db.payment_status(c, p, e["uses_sql"]) for p in pays]
        flags = [db.payment_flag(c, e, p, today) for p in pays]
        tasks = c.execute("SELECT * FROM tasks WHERE entity_id = ? AND month = ?", (e["id"], month)).fetchall()
        sts = [db.task_status(c, e, t) for t in tasks]
        task_flags = [f["code"] for f in (db.task_flag(c, e, t, today, s["done"]) for t, s in zip(tasks, sts)) if f]
        counted = [s for s in sts if not s["waiting"]]  # a reminder waiting for its own month isn't counted here
        todo = {
            # Money out; money received is counted apart in receipts (below).
            "paid_missing": sum(1 for (s, _), p in zip(st, pays) if s == "paid" and p["direction"] != "in"),
            "part_paid": sum(1 for (s, _), p in zip(st, pays) if s == "part_paid" and p["direction"] != "in"),
            "payment_flags": _flag_counts(zip(flags, pays)),
            "overdue_tasks": task_flags.count("overdue"), "due_today_tasks": task_flags.count("due_today"),
            "not_in_sql": sum(1 for p in pays if db.not_in_sql(e, p)),
            # On the month's own statements, as Before you print counts them.
            "unmatched_lines": sum(a["to_explain"] for a in db.month_statements(c, e, month)),
        }
        if db.before_tracking(e, month):
            # Bank reconciliation still covers a month before the first month tracked, until its statement is
            # explained or signed off as Reconciled before tracking (which leaves its lines as they are).
            todo["unmatched_lines"] = c.execute(
                """SELECT COUNT(*) FROM statement_lines l JOIN statements s ON s.id = l.statement_id JOIN accounts a ON a.id = s.account_id
                   WHERE a.entity_id = ? AND s.month = ? AND l.status = 'unmatched' AND s.reconciled_at IS NULL""",
                (e["id"], month)).fetchone()[0]
        filed = db.closed_at(c, e["id"], month)
        if filed:
            todo = {k: [] if isinstance(v, list) else 0 for k, v in todo.items()}
        out.append({
            "entity": dict(e), "set_up": _set_up(c, e["id"], month), "before_first": db.before_tracking(e, month),
            "closed_at": filed, "payments": len(pays),
            "planned": sum(1 for s, _ in st if s == "planned"),
            # Money received, counted apart (the figures above hold payments out and money in together).
            "receipts": {"payments": sum(1 for p in pays if p["direction"] == "in"),
                         "planned": sum(1 for (s, _), p in zip(st, pays) if p["direction"] == "in" and s == "planned"),
                         "complete": sum(1 for (s, _), p in zip(st, pays) if p["direction"] == "in" and s == "complete"),
                         "paid_missing": sum(1 for (s, _), p in zip(st, pays) if p["direction"] == "in" and s == "paid"),
                         "part_paid": sum(1 for (s, _), p in zip(st, pays) if p["direction"] == "in" and s == "part_paid")},
            "complete": sum(1 for s, _ in st if s == "complete"),
            "tasks": len(counted), "tasks_done": sum(s["done"] for s in counted),
            "budget": _budget_totals(c, e["id"], month, as_at), "budget_as_at": as_at,
            **todo,
        })
    return jsonify({"month": month, "label": db.month_label(month), "entities": out})


def _overview_scope(c):
    """The company the Overview's switcher chose (entity_id), or None for all companies."""
    return entity(c, id_from(request.args["entity_id"]))["id"] if request.args.get("entity_id") else None


@app.get("/api/overview/rollover")
def overview_rollover():
    """The rollover banner: the month after the one on show and the companies in view that have it set up."""
    c = con()
    return jsonify(ovcards.rollover(c, month_from(request.args.get("month")), _overview_scope(c)))


@app.get("/api/overview/activity")
def overview_activity():
    """The newest changes from the audit trail, in words with no figure or name. The Overview page no longer draws them
    (the redesign of 8 December took its Recent activity panel out); the route stays."""
    c = con()
    return jsonify({"items": ovcards.activity(c, _overview_scope(c))})


@app.get("/api/overview/<card>")
def overview_card(card):
    """One Overview card (hrp/overview.py) for the month on show and the companies in view (entity_id: one company).
    Each card is its own request, so one that fails says so on its own card and the others still show."""
    if card not in ovcards.CARDS:
        return err("There is no such card.", 404)
    c = con()
    month, scope = month_from(request.args.get("month")), _overview_scope(c)
    try:
        return jsonify(ovcards.card(c, card, month, scope))
    except Exception as x:  # noqa: BLE001 - the card says it could not load; the page and the other cards carry on
        app.logger.exception("Overview card %s failed", card)
        return err(f"This card could not be worked out: {x}", 500)


@app.get("/api/search")
def search_records():
    """Search (Ctrl K, slice 10): every word of q in payments, bank lines, SQL documents, documents, checklist items,
    Recurring and Setup records, for the company (entity_id, or all) and month (YYYY-MM, or all) given, grouped by kind,
    best first (hrp/search.py). With no words, only what the palette's actions say (lines to explain, the last backup).
    Reads only: the connection is query_only, nothing is armed, logged or kept, and the console line leaves the query out."""
    return jsonify(finder.search(con(), request.args.get("q", ""), request.args.get("entity_id"), request.args.get("month")))


@app.get("/api/next")
def next_up():
    """What to do next (nextup.items) on today's date, for the Overview, or with entity_id for one company's month page,
    the older months still open, and the next thing that falls due (next_due) for a list with nothing in it."""
    c = con()
    today = date.today()
    eid = entity(c, id_from(request.args["entity_id"]))["id"] if request.args.get("entity_id") else None
    found = nextup.items(c, today, eid)
    return jsonify({"today": today.isoformat(), "items": found, "older_open_months": nextup.older_open(c, today, eid),
                    "next_due": None if found else nextup.upcoming(c, today, eid)})


def _flag_counts(flags):
    """How many payments show each word (db.payment_flag), the overdue ones first, money in apart from money out (way:
    in or out). Not paid is left out, as the count of payments not paid yet holds those. flags: (flag, payment) pairs."""
    out = {}
    for f, p in flags:
        if f and f["code"] != "not_paid":
            way = p["direction"]
            out.setdefault((f["code"], f["text"], way), {"code": f["code"], "text": f["text"], "tone": f["tone"], "way": way,
                                                         "n": 0})["n"] += 1
    return sorted(out.values(), key=lambda x: x["tone"] != "bad")


@app.post("/api/months/open")
def open_month():
    """Sets up a month: its checklist and recurring payments. The page asks for the current cycle and the month
    before when it loads (auto), which leaves out months before the first month tracked."""
    b = request.get_json()
    c = con()
    e = entity(c, int(b["entity_id"]))
    month = month_from(b.get("month"))
    opened = db.auto_open(c, e["id"], month) if b.get("auto") else db.ensure_month(c, e["id"], month)
    c.commit()
    return jsonify({"opened": opened})


@app.post("/api/months/close")
def close_month():
    """Marks a month as filed (closed: true) or reopens it (false). Filing ticks the audit pack item, and the log keeps
    what was still open then, if anything (auditpack.readiness still_open): a month filed outside the app (on paper)
    can be marked too. Reopening leaves the tick, for unticking by hand. pack_ticked: the audit pack item is ticked."""
    b = request.get_json()
    c = con()
    e = entity(c, int(b["entity_id"]))
    month = month_from(b.get("month"))
    label = f"{e['code']} {db.month_label(month)}"
    if not _set_up(c, e["id"], month):
        return err(f"{db.month_label(month)} isn't set up for {e['code']}, so there is nothing to mark as filed.")
    was = db.closed_at(c, e["id"], month)
    if b.get("closed") and not was:
        still = auditpack.readiness(c, e, month)["still_open"]
        at = db.now()
        c.execute("UPDATE months SET closed_at = ? WHERE entity_id = ? AND month = ?", (at, e["id"], month))
        c.execute("UPDATE tasks SET done_at = ? WHERE entity_id = ? AND month = ? AND code = ? AND done_at IS NULL",
                  (at, e["id"], month, rules.TASK_PACK))
        db.log(c, f"Marked {label} as filed" + (f", although: {'; '.join(still)}" if still else ""))
    ticked = bool(c.execute("SELECT 1 FROM tasks WHERE entity_id = ? AND month = ? AND code = ? AND done_at IS NOT NULL",
                            (e["id"], month, rules.TASK_PACK)).fetchone())
    if not b.get("closed") and was:
        c.execute("UPDATE months SET closed_at = NULL WHERE entity_id = ? AND month = ?", (e["id"], month))
        db.log(c, f"Reopened {label} (filed {db.day_label(was[:10])})" + ("; the audit pack item stays ticked" if ticked else ""))
        # The payments whose bank line waited while the month was filed get it now (batch 7 A4).
        made = acctlines.fill_reopened(c, e["id"], month)
        if made:
            db.log(c, f"Made the bank's account line of {made} payment{'s' if made > 1 else ''} of {label}, left waiting while it was filed")
    c.commit()
    return jsonify({"closed_at": db.closed_at(c, e["id"], month), "pack_ticked": ticked})


@app.post("/api/entities/<int:eid>/first-month")
def set_first_month(eid):
    c = con()
    e = entity(c, eid)
    month = request.get_json().get("month") or None
    if month:
        month_from(month)
    before = recon.signed_figures(c)
    c.execute("UPDATE entities SET first_month = ? WHERE id = ?", (month, eid))
    # Months before tracking count SQL's cash book by listing amounts, and may be signed off the before-tracking way: a
    # change that alters a signed-off month's book figures is refused (the month is locked; _recon_refused undoes it).
    recon.refuse_figures_changed(c, before, "the first month tracked can't change in a way that alters its book figures")
    db.log(c, f"First month tracked for {e['code']}: {db.month_label(month) if month else 'none (no limit)'}")
    c.commit()
    return jsonify({"ok": True})


def _untracked(c, e):
    """What the months before the first month tracked hold that nothing was ever recorded on: payments with no paid
    date, document, SQL voucher or bank line, and checklist items not ticked with no document."""
    filed = "AND month NOT IN (SELECT month FROM months m WHERE m.entity_id = ? AND m.closed_at IS NOT NULL)"  # never a filed month
    pays = [p["id"] for p in c.execute(f"SELECT * FROM payments WHERE entity_id = ? AND month < ? {filed}", (e["id"], e["first_month"], e["id"]))
            if not db.recorded(c, p)]
    tasks = [t["id"] for t in c.execute(
        f"""SELECT id FROM tasks t WHERE entity_id = ? AND month < ? AND done_at IS NULL {filed}
           AND NOT EXISTS (SELECT 1 FROM documents d WHERE d.task_id = t.id)
           AND NOT EXISTS (SELECT 1 FROM sql_entries s WHERE s.task_id = t.id)""", (e["id"], e["first_month"], e["id"]))]
    return pays, tasks


@app.get("/api/months/tidy")
def tidy_count():
    c = con()
    e = entity(c, int(request.args["entity"]))
    if not e["first_month"]:
        return err("Set the first month tracked in this app first.")
    pays, tasks = _untracked(c, e)
    return jsonify({"payments": len(pays), "tasks": len(tasks), "before": e["first_month"]})


@app.post("/api/months/tidy")
def tidy_months():
    b = _body()
    if not isinstance(b.get("reason"), str) or not b["reason"].strip():
        return err("Say why you're making this change.")
    c = con()
    e = entity(c, id_from(str(b.get("entity_id"))))
    if not e["first_month"]:
        return err("Set the first month tracked in this app first.")
    pays, tasks = _untracked(c, e)
    stored.delete_payments(c, pays, f"Tidied up: nothing was recorded on it before the first month tracked ({db.month_label(e['first_month'])})")
    c.executemany("DELETE FROM tasks WHERE id = ?", [(i,) for i in tasks])
    db.log(c, f"Tidied up the months before {db.month_label(e['first_month'])} for {e['code']}: removed {len(pays)} payments "
              f"and {len(tasks)} checklist items nothing was recorded on")
    undo.offer(c, "months.tidied", [{"tbl": "payments", "key": 0, "entity_id": e["id"], "name": f"What Tidy up removed for {e['code']}"}], e["id"])
    c.commit()
    return jsonify({"payments": len(pays), "tasks": len(tasks), **_undo_key(c)})


@app.post("/api/tasks/<int:tid>")
def update_task(tid):
    body = request.get_json()
    c = con()
    t = c.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone() or abort(404)
    if "done" in body:
        # The page asks 'Tick anyway?' first; the log keeps what was missing then.
        lacking = db.task_status(c, entity(c, t["entity_id"]), t)["lacking"] if body["done"] else []
        c.execute("UPDATE tasks SET done_at = ? WHERE id = ?", (db.now() if body["done"] else None, tid))
        db.log(c, f"{'Ticked' if body['done'] else 'Unticked'} task: {t['title']} ({t['month']})"
                  + (f", although: {'; '.join(lacking)}" if lacking else ""))
    if "note" in body:
        c.execute("UPDATE tasks SET note = ? WHERE id = ?", (body["note"], tid))
    c.commit()
    return jsonify({"ok": True})


PAY_FIELDS = ("description", "amount", "paid_date", "due_date", "bank_ref", "sql_ref", "einvoice_ref", "notes", "category", "account_id",
              "difference_note")
# How each of them is named in the activity log.
PAY_FIELD_NAMES = {"description": "description", "amount": "amount", "paid_date": "paid date", "due_date": "due date",
                   "bank_ref": "bank reference", "sql_ref": "SQL voucher no.", "einvoice_ref": "e-Invoice UIN", "notes": "notes",
                   "category": "type", "account_id": "bank account", "difference_note": "reason for the difference"}


def own_account(c, e, account_id):
    """The bank account chosen, refused unless it is one of the company's own; None when none is chosen."""
    if not account_id:
        return None
    acct = c.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if not acct or acct["entity_id"] != e["id"]:
        abort(make_response(*err(f"That bank account isn't one of {e['name']}'s accounts. Choose one of {e['code']}'s own accounts.")))
    return acct


def valid_cat(c, cat, direction):
    """The payment type to store for a payment made from a bank line or an SQL voucher: the one chosen when it is in
    use and of the payment's direction, else Money received (money in) or Other payment (money out)."""
    R = rulebook.get(c)
    if cat and R.active_type(cat) and R.direction(cat) == direction:
        return cat
    return "receipt" if direction == "in" else "other"


def refuse_filed(c, eid, month):
    """A new payment in a month marked as filed is refused (recon.Locked, so the request's changes are undone and the
    sentence is the reply, and an SQL import holds just that voucher), whichever way it is added: by hand, a recurring
    payment's Add to month, from a bank line or from SQL. Its payments are read only until it is reopened."""
    if db.closed_at(c, eid, month):
        code = c.execute("SELECT code FROM entities WHERE id = ?", (eid,)).fetchone()
        raise recon.Locked(f"{db.month_label(month)} is filed for {code[0] if code else 'this company'}, so no payment can be "
                           "added to it. Reopen it on the Monthly checklist first.")


def refuse_filed_payment(c, p, what):
    """A payment of a month marked as filed is read only until the month is reopened, for a company kept in SQL Account:
    refused (recon.Locked, as refuse_filed refuses a new one) when a person would change or remove it (what: "changed"
    or "removed"). p: the payment as it was."""
    e = c.execute("SELECT code, uses_sql FROM entities WHERE id = ?", (p["entity_id"],)).fetchone()
    if e and e["uses_sql"] and db.closed_at(c, p["entity_id"], p["month"]):
        raise recon.Locked(f"{db.month_label(p['month'])} is filed for {e['code']}, so {p['description']} can't be {what}. "
                           "Reopen it on the Monthly checklist first.")


def _filed_pays(c):
    """The payments of the filed months of companies kept in SQL Account as they are now, {id: row}: taken before a
    person links, unlinks or explains something, for _refuse_filed_changes after it."""
    return {r["id"]: dict(r) for r in c.execute(
        """SELECT p.* FROM payments p JOIN months m ON m.entity_id = p.entity_id AND m.month = p.month
           JOIN entities e ON e.id = p.entity_id WHERE m.closed_at IS NOT NULL AND e.uses_sql""")}


def _refuse_filed_changes(c, was):
    """Refuses (recon.Locked, the caller rolls back) when what a person just did changed or removed a payment in was
    (_filed_pays, taken before). A link that leaves the payment itself as it was goes through, as a document does."""
    for pid, p in was.items():
        now_ = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
        if now_ is None:
            refuse_filed_payment(c, p, "removed")
        elif {**dict(now_), "amount_from_sql": p["amount_from_sql"]} != p:  # the app's own note of where the amount is from
            refuse_filed_payment(c, p, "changed")


def _filed_month_of(c, e, pid):
    """The month of payment pid when it is marked as filed for e, a company kept in SQL Account (the payment is read
    only until it is reopened, as refuse_filed_payment says), else None."""
    p = c.execute("SELECT month FROM payments WHERE id = ?", (pid,)).fetchone() if pid else None
    return p["month"] if p and e["uses_sql"] and db.closed_at(c, e["id"], p["month"]) else None


def _filed_said(per, words):
    """What an import or Create payments says of what it left in filed months (batch 7 A2, A3): per, {month: set of what
    it left there}; words(n, month label): the sentence for one month. A list of {month, count, text}, oldest month first."""
    return [{"month": m, "count": len(per[m]), "text": words(len(per[m]), db.month_label(m))} for m in sorted(per)]


def pay_amount(v):
    """A payment's amount as sent (review R20): None for empty; else a finite number within the app's usual cap
    (rules.MOST_BUDGET_FIGURE either way). Anything else is refused (masters.Refused) in plain words, so text such as "abc",
    "nan" or a slip of extra zeros is never stored."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        n = math.nan if isinstance(v, bool) else float(v.strip() if isinstance(v, str) else v)
    except (TypeError, ValueError, OverflowError):
        n = math.nan
    if not math.isfinite(n):
        raise masters.Refused("Write the amount as a number, like 1250.00.")
    if abs(n) > rules.MOST_BUDGET_FIGURE:
        raise masters.Refused(f"That amount is too large: write an amount of up to {rules.MOST_BUDGET_FIGURE:,.0f}.")
    return n + 0.0  # -0 is 0


def real_day(v):
    """v when it is a real calendar date written YYYY-MM-DD (any year), else None."""
    try:
        return date.fromisoformat(v).isoformat() if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v, re.ASCII) else None
    except ValueError:
        return None


def pay_day(v, words):
    """A payment's date as sent (review R20): None for empty; else a real calendar date written YYYY-MM-DD (real_day).
    Anything else ("hello", 31 February) is refused (masters.Refused) with words."""
    if v is None or v == "":
        return None
    day = real_day(v)
    if not day:
        raise masters.Refused(words)
    return day


def _new_payment_dates(c, e, month, vdate, b):
    """Add payment's dates (review R5): a paid date in a month marked as filed is refused, and so is, for a company kept
    in SQL Account, the date its voucher number is counted in (the voucher date typed, else the paid date, else the due
    date) when that month is filed: the number would join the filed month's series and change its Voucher numbers sheet.
    A voucher date more than one month from the payment's month is asked about first (409, ask 'far_date'), and taken
    when the page sends far_date_ok. Returns the reply to give, or None."""
    def day(v):
        return (real_day(v) or False) if v else None  # a real date written YYYY-MM-DD only (review R20)
    paid, due = day(b.get("paid_date")), day(b.get("due_date"))
    if paid is False:
        return err("Write the paid date in full, or leave it empty.")
    if due is False:
        return err("Write the due date in full, or leave it empty.")
    code = e["code"]
    if paid and db.closed_at(c, e["id"], paid[:7]):
        return err(f"The paid date, {db.day_label(paid)}, is in {db.month_label(paid[:7])}, which is filed for {code}, so the payment "
                   "can't be added with it. Reopen that month on the Monthly checklist first, or change the date.")
    if not (e["uses_sql"] and vouchers.ready(c)):
        return None
    vday = vdate or paid or due or date.today().isoformat()
    if db.closed_at(c, e["id"], vday[:7]):
        what = "voucher date" if vdate else "paid date" if paid else "due date"
        return err(f"The {what}, {db.day_label(vday)}, is in {db.month_label(vday[:7])}, which is filed for {code}, so no voucher "
                   "number can be given in it. Reopen that month on the Monthly checklist first, or change the date.")
    gap = abs((int(vday[:4]) * 12 + int(vday[5:7])) - (int(month[:4]) * 12 + int(month[5:7])))
    if vdate and gap > 1 and b.get("far_date_ok") is not True:
        return jsonify({"error": f"The voucher date, {db.day_label(vdate)}, is {gap} months from {db.month_label(month)}, the payment's "
                                 f"month, so its number would be counted in {db.month_label(vdate[:7])}. If that is the right date, "
                                 "press Add payment again; else change the voucher date.", "ask": "far_date"}), 409
    return None


@app.post("/api/payments")
def create_payment():
    b = request.get_json()
    c = con()
    e = entity(c, int(b["entity_id"]))
    month = month_from(b.get("month"))
    refuse_filed(c, e["id"], month)
    acct = own_account(c, e, b.get("account_id"))
    if not b.get("description"):
        return err("Give the payment a description.")
    cat = b.get("category", "other")
    if not rulebook.get(c).active_type(cat):
        return err("Choose one of the payment types in use.")
    # Money in or out as posted (the page sends its type's, older callers may pair them freely); else the type's.
    way = b.get("direction") if b.get("direction") in ("in", "out") else rulebook.get(c).direction(cat)
    # The voucher date its number (vouchers.py) is counted in, when one is typed: a company kept in SQL Account only.
    vdate = b.get("voucher_date") if e["uses_sql"] else None
    if vdate:
        vdate = real_day(vdate)
        if not vdate:
            return err("Write the voucher date in full, or leave it empty.")
    try:
        amount = pay_amount(b.get("amount"))  # checked here too, not only on the page (review R20)
    except masters.Refused as ex:
        return err(str(ex))
    refused = _new_payment_dates(c, e, month, vdate, b)
    if refused:
        return refused
    if b.get("paid_date"):
        # A payment paid in a signed-off month would change its books, which are locked until the month is reopened.
        try:
            recon.payment_lock(c, None, {"entity_id": e["id"], "account_id": acct["id"] if acct else None, "paid_date": b.get("paid_date"),
                                         "currency": acct["currency"] if acct else "MYR", "amount": amount, "direction": way,
                                         "description": b["description"]},
                               f"a payment paid in it can't be added")
        except recon.ReconError as ex:
            return err(str(ex))
    # Account lines chosen or typed in Add payment (acctlines.py; a company kept in SQL Account): checked before anything is
    # written. Sent none, the payment's lines fill themselves as any new payment's do, when the save is committed.
    entry = None
    if e["uses_sql"] and acctlines.ready(c) and b.get("entry") is not None:
        try:
            entry = acctlines.build(c, {"entity_id": e["id"], "amount": amount, "direction": way,
                                        "account_id": acct["id"] if acct else None, "currency": acct["currency"] if acct else "MYR"},
                                    b.get("entry"))
        except acctlines.Refused as ex:
            return err(str(ex))
    vd = vouchers.ready(c)  # (records older than update 50 have no voucher date)
    cur = c.execute(
        f"""INSERT INTO payments (entity_id, month, account_id, category, description, amount, currency, due_date, paid_date,
           paid_source, direction, notes, created_at, amount_from_sql{", voucher_date" if vd else ""})
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0{", ?" if vd else ""})""",
        (e["id"], month, acct["id"] if acct else None, cat, b["description"],
         amount, acct["currency"] if acct else "MYR", b.get("due_date") or b.get("paid_date") or date.today().isoformat(),
         b.get("paid_date") or None, "manual" if b.get("paid_date") else None, way, b.get("notes"), db.now(), *([vdate or None] if vd else [])))
    db.log(c, f"Added payment: {b['description']} ({month})")
    if entry is not None:
        acctlines.write(c, {"id": cur.lastrowid, "entity_id": e["id"]}, entry)
        acctlines.mark_done(c, cur.lastrowid)
    line = stored.link_payment(c, cur.lastrowid)  # the one budget line it matches, if that is on no payment
    undo.offer(c, "payment.added", [{"tbl": "payments", "key": cur.lastrowid, "entity_id": e["id"], "name": b["description"]}], e["id"])
    c.commit()
    no = vouchers.number_of(c, cur.lastrowid)
    return jsonify({"id": cur.lastrowid, **({"budget_line": line} if line is not None else {}), **({"voucher_no": no} if no else {}),
                    **_undo_key(c)})


@app.get("/api/vouchers/next")
def voucher_next():
    """The voucher number Add payment would likely give now ({number}; None for a company kept here): only a guess, as
    the number is given when the payment is saved. ?entity=&direction=in|out&date=YYYY-MM-DD (else today)."""
    c = con()
    e = entity(c, id_from(request.args.get("entity") or ""))
    try:
        day = date.fromisoformat(request.args.get("date") or date.today().isoformat()).isoformat()
    except ValueError:
        return err("Write the voucher date in full.")
    way = "in" if request.args.get("direction") == "in" else "out"
    return jsonify({"number": vouchers.likely_next(c, e["id"], way, day) if e["uses_sql"] else None, "date": day})


@app.get("/api/entry/chart")
def entry_chart():
    """For the Account lines of Add payment and the payment dialog (a company kept in SQL Account): the accounts of its
    chart in use, {accounts: [{code, name}]}, each bank account's account code, {banks: {id: code or null}}, and those
    codes the chart doesn't have, {off_chart: [code]} (review R15)."""
    c = con()
    e = entity(c, id_from(request.args.get("entity") or ""))
    if not e["uses_sql"] or not acctlines.ready(c):
        return jsonify({"accounts": [], "banks": {}, "off_chart": []})
    ch = acctlines.chart(c, e["id"])
    banks = {str(r["id"]): acctlines.norm(r["gl_code"]) or None
             for r in c.execute("SELECT id, gl_code FROM accounts WHERE entity_id = ?", (e["id"],))}
    return jsonify({"accounts": [{"code": k, "name": v["name"]} for k, v in ch.items() if v["active"]], "banks": banks,
                    "off_chart": sorted({x for x in banks.values() if x and acctlines.off_chart(ch, x)})})


@app.get("/api/entry/suggest")
def entry_suggest():
    """The account lines Add payment would fill for a payment like this one (acctlines.find), shown before it is saved:
    {mode, account, description, lines, source, source_note, bank} (mode 'none' when nothing fills them).
    ?entity=&category=&direction=&description=&account_id=&due_date=&amount="""
    c = con()
    e = entity(c, id_from(request.args.get("entity") or ""))
    a = request.args
    acct = None
    if a.get("account_id"):
        acct = c.execute("SELECT * FROM accounts WHERE id = ? AND entity_id = ?", (id_from(a["account_id"]), e["id"])).fetchone()
    try:
        amount = float(a["amount"]) if a.get("amount") not in (None, "") else None
    except ValueError:
        amount = None
    way = "in" if a.get("direction") == "in" else "out"
    p = {"entity_id": e["id"], "account_id": acct["id"] if acct else None, "currency": acct["currency"] if acct else "MYR"}
    bank = acctlines.bank_of(c, p) if e["uses_sql"] and acctlines.ready(c) else None
    got, came = None, {}
    due = iso_day(a.get("due_date")) or date.today().isoformat()
    if e["uses_sql"] and acctlines.ready(c):
        got = acctlines.suggest(c, e["id"], a.get("category") or "other", way, a.get("description") or "", p["account_id"], p["currency"],
                                due, amount, came)
    if not got:
        return jsonify({"mode": "none", "lines": [], "bank": bank})
    src, note, rows = got
    mode = acctlines.mode_of(rows)
    booked = next((r for r in rows if r["role"] == "booked"), None)
    # An earlier pay or zakat payment's figures, or a one-person company's EPF, SOCSO or PCB (budget.hides_amount), never show here: Add payment opens from the Overview too, which never shows a
    # pay or zakat amount. The accounts and where they came from are shown; the amounts are copied when the payment is saved.
    like = {"id": None, "entity_id": e["id"], "category": a.get("category") or "other", "month": due[:7],
            "description": a.get("description") or "", "payee_id": None}
    R = rulebook.get(c)
    hide = stored.is_pay_payment(c, R, like) or stored.hides_amount(c, like)
    if not hide and came.get("payment_id"):
        x = c.execute("SELECT * FROM payments WHERE id = ?", (came["payment_id"],)).fetchone()
        hide = bool(x and (stored.is_pay_payment(c, R, x) or stored.hides_amount(c, x)))
    return jsonify({"mode": mode, "account": booked["account_code"] if booked else None, "description": booked["description"] if booked else None,
                    "lines": [{"code": r["account_code"], "description": r["description"], "debit": None if hide else r["debit"],
                               "credit": None if hide else r["credit"], "role": r["role"]} for r in rows],
                    "source": src, "source_note": note, "bank": bank, "amounts_hidden": bool(hide),
                    "notes": acctlines.bank_notes(c, {**p, "id": None}, rows)})


def _undo_key(c):
    """The JSON key that gives the page its Undo, when the server offers one for the change just committed."""
    u = undo.reply(c)
    return {"undo": u} if u else {}


# The fields of a payment whose change nothing else follows from: its Undo (payment.details) sets them back through the dialog's
# own Save. The paid date counts when it was typed in by hand or was empty before. A change of amount, estimate, type, bank
# account or another figure moves bank lines, figures and budget lines with it: its Undo (payment.changed, batch 7 C2) puts back
# every row the Save wrote.
PLAIN_FIELDS = ("bank_ref", "sql_ref", "einvoice_ref", "notes", "difference_note")


@app.patch("/api/payments/<int:pid>")
def update_payment(pid):
    b = request.get_json()
    c = con()
    p = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone() or abort(404)
    try:
        sets = _update_payment(c, pid, b)
        lined = _save_lines(c, pid, b["entry"]) if "entry" in b else False
    except masters.Refused as ex:
        c.rollback()
        return err(str(ex), ex.status)
    except recon.ReconError as ex:
        c.rollback()
        return err(str(ex))
    plain = set(PLAIN_FIELDS) | ({"paid_date"} if p["paid_source"] == "manual" and p["paid_date"] or not p["paid_date"] and not p["paid_source"] else set())
    ref = [{"tbl": "payments", "key": pid, "entity_id": p["entity_id"], "name": p["description"]}]
    if sets and not lined and not b.get("amount_confirmed") and set(sets) - {"paid_source"} <= plain:
        undo.offer(c, "payment.details", ref, p["entity_id"])
    elif lined and not sets:
        undo.offer(c, "lines.saved", ref, p["entity_id"])
    elif sets or lined:  # its amount, estimate, bank account, type or another figure (batch 7 C2): put back row by row
        undo.offer(c, "payment.changed", ref, p["entity_id"])
    c.commit()
    return jsonify({"ok": True, **_undo_key(c)})


def _update_payment(c, pid, b):
    """Changes the fields of payment pid that b gives (PAY_FIELDS; "" empties one), by the rules of the payment dialog's
    Save: a type in use going the payment's way, one of the company's own accounts, a figure typed in confirmed, the
    paid date's source, a signed-off month's lock, a bank account move. Logs it. Returns the fields set; raises
    masters.Refused (a value refused) or recon.ReconError (the lock), and the caller rolls back. Used by the dialog's
    Save and by the Undo of one (undo.py)."""
    p = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
    if not p:
        raise masters.Refused("This payment has been removed.", 404)
    refuse_filed_payment(c, p, "changed")
    sets = {k: (v if v != "" else None) for k, v in b.items() if k in PAY_FIELDS}
    # Description, due date and type can be put right in the dialog's Details (review R29); the voucher number stays as
    # given (voucher_fixed), even when the due date moves to another month.
    if "description" in sets:
        sets["description"] = str(sets["description"] or "").strip()
        if not sets["description"]:
            raise masters.Refused("Give the payment a description.")
    if "due_date" in sets:
        sets["due_date"] = pay_day(sets["due_date"], "Give the due date in full.")
        if not sets["due_date"]:
            raise masters.Refused("Give the due date in full.")
    # Every amount and date is checked here, whatever sent it: the dialog, the bulk bar or an Undo (review R20).
    if "amount" in sets:
        sets["amount"] = pay_amount(sets["amount"])
    if "paid_date" in sets:
        sets["paid_date"] = pay_day(sets["paid_date"], "Write the paid date in full, like 2026-10-20, or leave it empty.")
    if "category" in sets and sets["category"] != p["category"]:
        if not rulebook.get(c).active_type(sets["category"]):
            raise masters.Refused("Choose one of the payment types in use.")
        if rulebook.get(c).direction(sets["category"]) != p["direction"]:
            raise masters.Refused(f"This payment is money {p['direction']}, so choose a payment type for money {p['direction']}.")
    if "account_id" in sets:
        acct = own_account(c, entity(c, p["entity_id"]), sets["account_id"])
        sets["account_id"] = acct["id"] if acct else None   # 0 or blank takes it off its bank account
        # Any of the company's accounts may be chosen, in another currency too (a ringgit bill paid from a foreign
        # currency account); the payment keeps its own currency, as before.
    if b.get("amount_confirmed") or ("amount" in sets and _amount_changed(p["amount"], sets["amount"])):
        # A figure typed in is confirmed: SQL and the bank no longer replace it, and undoing a link keeps it.
        sets.update(amount_is_estimate=0, planned_amount=None, planned_is_estimate=None, undo_link=None, amount_from_sql=0)
    if "paid_date" in sets and sets["paid_date"] != p["paid_date"]:
        sets["paid_source"] = "manual" if sets["paid_date"] else None
    if sets:
        # A signed-off month is locked: its payments' bank fields (account, paid date, amount) don't change until the
        # month is reopened (recon.payment_lock). Refused before anything is written.
        after = dict(p)
        after.update({k: v for k, v in sets.items() if k in recon.BANK_FIELDS})
        recon.payment_lock(c, p, after)
        c.execute(f"UPDATE payments SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), pid))
        if "category" in sets:
            stored.keep_pay_type(c, pid)  # retyped to pay: its budget line is pay too, whatever happens to the payment
        if "account_id" in sets and sets["account_id"] != p["account_id"]:
            _account_moved(c, p, sets["account_id"])
            # the move may have found a line that gives it another paid date: checked as it ends up
            recon.payment_lock(c, p, c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone())
        named = [PAY_FIELD_NAMES[k] for k in sets if k in PAY_FIELD_NAMES] + (["amount confirmed"] if b.get("amount_confirmed") else [])
        db.log(c, f"Updated payment: {p['description']} ({', '.join(named)})")
    return sets


def _save_lines(c, pid, entry):
    """The payment dialog's account lines (acctlines.build: Booked to one account, a split, or none), saved on payment pid
    after its other fields (so a two-line entry is made for the amount just saved). A company kept in SQL Account only; a
    filed month refuses it, as any change (refuse_filed_payment). Raises masters.Refused. Returns True when they changed."""
    p = c.execute("SELECT p.*, e.uses_sql FROM payments p JOIN entities e ON e.id = p.entity_id WHERE p.id = ?", (pid,)).fetchone()
    if not p:
        raise masters.Refused("This payment has been removed.", 404)
    if not p["uses_sql"] or not acctlines.ready(c):
        raise masters.Refused("Account lines are kept for companies whose books are in SQL Account.")
    refuse_filed_payment(c, p, "changed")
    old = acctlines.lines_of(c, pid)
    try:
        rows = acctlines.build(c, dict(p), entry, old)
    except acctlines.Refused as ex:
        raise masters.Refused(str(ex))
    if not acctlines.write(c, dict(p), rows):
        return False
    db.log(c, f"Updated payment: {p['description']} (account lines)")
    return True


def _restore_lines(c, pid, images):
    """The Undo of a save of account lines (undo.py): put back as they were, refused as the save would be."""
    p = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
    if not p:
        raise masters.Refused("This payment has been removed.", 404)
    refuse_filed_payment(c, p, "changed")
    acctlines.put_back(c, pid, images)
    db.log(c, f"Updated payment: {p['description']} (account lines put back)")


def _account_moved(c, p, new_id):
    """The payment p (as it was) is now on the bank account new_id, or (None) taken off its bank account. Moved, its bank
    lines on any other account's statements are taken off it; taken off, only its lines on the old account's statements
    are (a line elsewhere stays as it is). Freed lines are left to explain, but not marked as undone by a person, so
    putting the payment back finds them again. Moved, the new account's statements are looked at for its line (a line
    once undone from it there may be matched again: moving it there is the person's say; a signed-off statement is
    locked and not looked at). The months the payment's paid date falls in, before and after, on the old and the new
    side, must not be signed off: a signed-off month is locked, so the move is refused (recon.payment_lock refuses it
    before the payment is changed; recon.recheck and recon.line_changed refuse it here too, and the caller rolls back).
    A side with no account is the company's one account in the payment's currency, by the books' rule (none when it
    has several)."""
    pid = p["id"]
    sole = lambda: recon.sole_account(c, p["entity_id"], p["currency"] or "MYR")
    if not new_id and p["account_id"] and sole() == p["account_id"]:
        # Taken off the company's only account in its currency: the books still count it on that account, so its bank
        # lines there stay linked and nothing needs checking again.
        return
    on_line = f"""SELECT l.line_id AS id FROM {db.line_links(c)} l JOIN statements s ON s.id = l.statement_id
                 WHERE l.payment_id = ? AND s.account_id {{}} ?"""
    freed = ([r["id"] for r in c.execute(on_line.format("<>"), (pid, new_id))] if new_id
             else [r["id"] for r in c.execute(on_line.format("="), (pid, p["account_id"]))] if p["account_id"] else [])
    if freed:
        recon.refuse_locked_lines(c, freed, f"{p['description']} can't move off its bank lines there")
        unlink_payment(c, pid, freed)
        recon.line_changed(c, freed)
        _after_unlink(c, pid)
    if new_id:
        had = {r["id"] for r in c.execute(on_line.format("="), (pid, new_id))}
        c.execute("""UPDATE statement_lines SET undone_payment_id = NULL WHERE undone_payment_id = ? AND payment_id IS NULL
                     AND statement_id IN (SELECT id FROM statements WHERE account_id = ? AND reconciled_at IS NULL)""", (pid, new_id))
        for s in c.execute("SELECT id FROM statements WHERE account_id = ?", (new_id,)).fetchall():
            statements.auto_match(c, s["id"], {pid})
        recon.line_changed(c, [r["id"] for r in c.execute(on_line.format("="), (pid, new_id)) if r["id"] not in had])
    # A payment with no account is in the books of the company's one account in its currency, when it has just one
    # (as the accounts are now); with several, no book counts it. The books of both sides were checked against the lock
    # before the move and after it (recon.payment_lock in update_payment, which leaves a payment with no amount, or one
    # put on the account that already counts it, alone); the guard at the commit holds anything else.


def unlink_payment(c, pid, line_ids):
    """Takes the payment off these bank lines: a line it alone stands for (or whose own payment it is) is left to explain;
    a line paying several payments keeps the others (the next one becomes the line's own payment). Lines are not marked
    as undone by a person. The caller clears their confirmations (recon.line_changed)."""
    for lid in line_ids:
        l = c.execute("SELECT payment_id FROM statement_lines WHERE id = ?", (lid,)).fetchone()
        rest = [r[0] for r in c.execute("SELECT payment_id FROM statement_line_payments WHERE line_id = ? AND payment_id <> ? ORDER BY payment_id",
                                        (lid, pid))] if db.has_line_links(c) else []
        if not rest:
            c.execute("UPDATE statement_lines SET payment_id = NULL, status = 'unmatched' WHERE id = ?", (lid,))
            continue
        c.execute("DELETE FROM statement_line_payments WHERE line_id = ? AND payment_id = ?", (lid, pid))
        if l["payment_id"] == pid:
            c.execute("UPDATE statement_lines SET payment_id = ? WHERE id = ?", (rest[0], lid))


def _amount_changed(old, new):
    if old is None or new is None:
        return (old is None) != (new is None)
    return round(float(old), 2) != round(float(new), 2)


@app.delete("/api/payments/<int:pid>")
def delete_payment(pid):
    c = con()
    try:
        out = _delete_payment(c, pid)
        c.commit()
    except masters.Refused as ex:
        c.rollback()
        return err(str(ex), ex.status)
    except recon.ReconError as ex:
        c.rollback()
        return err(str(ex))
    except sqlite3.Error:
        c.rollback()
        return err("This payment couldn't be removed, so nothing was changed. Try again, or set its amount to 0 and add a note.")
    return jsonify({"ok": True, **out})


def _delete_payment(c, pid, why="Removed: Remove this payment"):
    """Removes payment pid as Remove this payment does (the caller commits): refused (masters.Refused) when it is gone or
    has documents on it, and (recon.ReconError) when a signed-off month's lock holds it or its month is marked as filed,
    for every company, paid or not (batch 7 A6, review R17). Returns {unlinked, before_tracking,
    lines, cancelled: the voucher number of ours it had, now cancelled for good, or None}. Used by the route and by the
    Undo of a payment added (undo.py). why: what its cancelled voucher number says."""
    p = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
    if not p:
        raise masters.Refused("This payment has already been removed.", 404)
    refuse_filed_payment(c, p, "removed")
    if db.closed_at(c, p["entity_id"], p["month"]):  # a company kept here too: the filed month's budget and pack stay as filed
        raise recon.Locked(f"{db.month_label(p['month'])} is filed: reopen it on the Monthly checklist first.")
    if c.execute("SELECT 1 FROM documents WHERE payment_id = ? AND replaced_by IS NULL AND removed_at IS NULL", (pid,)).fetchone():
        raise masters.Refused("This payment has documents attached, so it can't be removed. If it was added by mistake, remove its "
                              "documents first; the files are kept on this PC.")
    on_it = c.execute("SELECT doc_no, description, doc_date, kind FROM sql_entries WHERE payment_id = ? ORDER BY doc_no", (pid,)).fetchall()
    sql_docs = [r["doc_no"] for r in on_it]
    # The vouchers that go back under Before tracking on the SQL page, not under SQL entries not linked (the toast says so).
    ent = entity(c, p["entity_id"])
    before = [r["doc_no"] for r in on_it if r["kind"] not in ("invoice", "journal")
              and db.entry_before_tracking(ent, r["description"], r["doc_date"])]
    # A signed-off month is locked: a payment on one of its lines, or counted in its books, isn't removed.
    recon.payment_lock(c, p, None, f"{p['description']} can't be removed")
    # Its bank lines go back to the lines waiting to be explained, marked so matching again doesn't give them to
    # another payment, and its SQL vouchers back under 'not linked'. Documents taken off it or replaced stay on
    # record, noting the payment they were filed on. A line paying several payments keeps the others.
    ours = vouchers.number_of(c, pid)  # our voucher number, cancelled for good with it (named in the reply: review R44)
    freed = [r[0] for r in c.execute(f"SELECT line_id FROM {db.line_links(c)} WHERE payment_id = ?", (pid,))]
    shared = [lid for lid in freed if db.has_line_links(c) and c.execute(
        "SELECT COUNT(*) FROM statement_line_payments WHERE line_id = ?", (lid,)).fetchone()[0] > 1]
    if shared:
        unlink_payment(c, pid, shared)
    lines = c.execute("UPDATE statement_lines SET payment_id = NULL, status = 'unmatched', undone_payment_id = ? "
                      "WHERE payment_id = ?", (pid, pid)).rowcount
    recon.line_changed(c, freed)
    # (A customer invoice or journal keeps its status: only the link goes.)
    c.execute("UPDATE sql_entries SET payment_id = NULL, status = CASE WHEN kind IN ('invoice', 'journal') THEN status "
              "ELSE 'unlinked' END WHERE payment_id = ?", (pid,))
    kept = c.execute("UPDATE documents SET payment_id = NULL, note = COALESCE(note || '; ', '') || ? WHERE payment_id = ?",
                     (f"Filed on payment {p['description']} ({p['month']}), removed {db.now()[:10]}", pid)).rowcount
    stored.delete_payments(c, [pid], why)
    db.log(c, f"Removed payment: {p['description']} ({p['month']})"
              + (f"; SQL {', '.join(sql_docs)} now not linked" if sql_docs else "")
              + (f"; {lines} bank line{'s' if lines > 1 else ''} back to explain" if lines else "")
              + (f"; the {kept} document{'s' if kept > 1 else ''} taken off it kept on record" if kept else ""))
    return {"unlinked": sql_docs, "before_tracking": before, "lines": lines, "cancelled": ours}


@app.post("/api/upload")
def upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return err("Choose a file to upload.")
    doc_type = request.form.get("doc_type", "other")
    c = con()
    R = rulebook.get(c)
    if doc_type not in R.docs:
        return err("Unknown document type.")
    if not R.docs[doc_type]["active"]:
        return err(f"{R.doc_label(doc_type)} is a document type no longer in use. Choose another.")
    pid, tid = request.form.get("payment_id"), request.form.get("task_id")
    if pid:
        owner = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone() or abort(404)
        folder = f"{owner['due_date']} {owner['description']} #{owner['id']}"
    elif tid:
        owner = c.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone() or abort(404)
        folder = f"_Checklist - {owner['title']}"
    else:
        return err("Upload has no payment or task.")
    e = entity(c, owner["entity_id"])
    # A replacement may only retire a document still on this same payment or checklist item: never another payment's,
    # another company's, or one already replaced or taken off. Checked before anything is stored.
    replaces = request.form.get("replaces")
    if replaces:
        old = c.execute("SELECT * FROM documents WHERE id = ?", (replaces,)).fetchone()
        same = old is not None and (str(old["payment_id"]) == str(pid) if pid else str(old["task_id"]) == str(tid))
        if not same or old["replaced_by"] is not None or old["removed_at"] is not None:
            return err("The document to replace isn't a current document of this payment or checklist item, so nothing "
                       "was uploaded. Close this and try again from the document's own row.")
        # Replacing takes the old document off as Remove does, so it is refused in a filed month as Remove is (batch 7 A5).
        if db.closed_at(c, owner["entity_id"], owner["month"]):
            return err(f"{db.month_label(owner['month'])} is filed: reopen it on the Monthly checklist to replace this "
                       "document. Nothing was uploaded.", 409)
    try:
        did = store(c, entity=e, month=owner["month"], folder=folder, doc_type=doc_type, filename=f.filename, data=f.read(),
                    payment_id=pid, task_id=tid, note=request.form.get("note"))
    except ValueError as ex:
        return err(str(ex))
    if replaces:
        c.execute("UPDATE documents SET replaced_by = ? WHERE id = ?", (did, replaces))
    db.log(c, f"Uploaded {R.doc_label(doc_type)} '{f.filename}' to {folder}")
    _upload_event(c, R, e, owner, bool(pid))
    c.commit()
    return jsonify({"id": did})


def _upload_event(c, R, e, owner, on_payment):
    """The notification of a document uploaded: what it went to (a person's pay or zakat by its type and month only), never
    the file's name or its document type (a type of its own could name a medical detail), and no name of who uploaded it yet."""
    where = f"{'Payment' if on_payment else 'Checklist item'} for {db.month_label(owner['month'])}"
    go = ({"view": "entity", "entity_id": e["id"], "month": owner["month"], "payment_id": owner["id"]} if on_payment
          else {"view": "checklist", "entity_id": e["id"], "month": owner["month"], "task_id": owner["id"]})
    events.raise_(c, "upload", e["id"], go=go, what="Document", owner=events.payment_name(c, R, owner) if on_payment else owner["title"],
                  code=e["code"], where=where)


@app.get("/api/documents/<int:did>/file")
@audited_read("document")
def doc_file(did):
    c = con()
    d = c.execute("SELECT * FROM documents WHERE id = ?", (did,)).fetchone() or abort(404)
    p = path_of(d)
    if not p.exists():
        abort(404)
    # Only a PDF or an image is shown in the browser; any other file (a spreadsheet, an email, a text or XML file) is
    # only ever a download, even when it is asked for inline, so nothing uploaded can run as a page of the app.
    shown = INLINE_TYPES.get(Path(d["original_name"] or "").suffix.lower())
    return send_file(p, mimetype=shown, as_attachment=not shown or request.args.get("download") == "1", download_name=d["original_name"])


# The file types the document viewer shows inline, with the type they are served as.
INLINE_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


@app.post("/api/documents/<int:did>/remove")
def remove_document(did):
    """Takes a document off its payment or checklist item: it leaves the lists, the counts and the audit pack. The file
    stays on disk, read-only, and its record stays, so what was filed can still be traced. Refused while the month of its
    payment or checklist item is marked as filed, for every company (batch 7 A5): its audit pack is filed with it."""
    c = con()
    d = c.execute("SELECT * FROM documents WHERE id = ?", (did,)).fetchone() or abort(404)
    if not (d["payment_id"] or d["task_id"]):
        return err("Only a document uploaded to a payment or a checklist item can be removed.")
    if d["removed_at"] or d["replaced_by"]:
        return err("This document has already been removed or replaced.")
    owner = (c.execute("SELECT description AS name, month, entity_id FROM payments WHERE id = ?", (d["payment_id"],)) if d["payment_id"]
             else c.execute("SELECT title AS name, month, entity_id FROM tasks WHERE id = ?", (d["task_id"],))).fetchone()
    if owner and db.closed_at(c, owner["entity_id"], owner["month"]):
        return err(f"{db.month_label(owner['month'])} is filed: reopen it on the Monthly checklist to remove this document.", 409)
    c.execute("UPDATE documents SET removed_at = ? WHERE id = ?", (db.now(), did))
    db.log(c, f"Removed {rulebook.get(c).doc_label(d['doc_type'])} '{d['original_name']}' from {owner['name']} "
              f"({owner['month']}); the file is kept")
    c.commit()
    return jsonify({"ok": True})


@app.get("/api/documents/<int:did>/history")
def doc_history(did):
    c = con()
    out, cur = [], did
    while cur:
        d = c.execute("SELECT * FROM documents WHERE replaced_by = ?", (cur,)).fetchone()
        if not d:
            break
        out.append(dict(d))
        cur = d["id"]
    return jsonify(out)


# ---------- payees ----------

@app.get("/api/payees")
def payees():
    c = con()
    month = month_from(request.args["month"]) if request.args.get("month") else None
    out = rows(c.execute(
        """SELECT py.*, COALESCE(a.currency, 'MYR') AS currency FROM payees py LEFT JOIN accounts a ON a.id = py.account_id
           WHERE py.entity_id = ? ORDER BY py.active DESC, py.sort, py.name""", (request.args["entity"],)))
    for p in out:
        p["advances"] = rows(c.execute("SELECT * FROM advances WHERE payee_id = ?", (p["id"],)))
        if month:
            p["in_month"] = bool(c.execute("SELECT 1 FROM payments WHERE payee_id = ? AND month = ?", (p["id"], month)).fetchone())
            p["employed"] = db.employed_in(p, month)
    return jsonify(out)


PAYEE_FIELDS = ("name", "category", "desc_template", "amount", "amount_varies", "month_offset", "due_day", "bank_details",
                "reference", "match_words", "active", "notes", "account_id", "start_date", "end_date", "direction", "party_id",
                "gross", "allowance", "zakat")


@app.post("/api/payees")
def save_payee():
    """Saves a recurring payment, and brings the change into the months already set up (db.sync_payee). Every field is
    checked (masters.payee_check). Stopping and using again have routes of their own that ask why; active is still
    taken here for older callers."""
    b = _body()
    c = con()
    vals = {k: b.get(k) for k in PAYEE_FIELDS if k in b and (k != "party_id" or partybook.ready(c))
            and (k not in ("gross", "allowance") or stored.ready(c))}
    if not isinstance(vals.get("name"), str) or not vals["name"].strip():
        return err("Give the payee a name.")
    vals.setdefault("desc_template", vals["name"].strip() + " - {M}")
    if not vals.get("desc_template"):
        vals["desc_template"] = vals["name"].strip() + " - {M}"
    # Money in takes a money-in payment type (Money received unless another is chosen) and a money-in type is money
    # in; money out takes a money-out type (Other payment instead of a money-in one).
    R = rulebook.get(c)
    is_in = lambda cat: cat in R.categories and R.direction(cat) == "in"
    way = vals.get("direction") or ("in" if is_in(vals.get("category")) else None)
    if way not in (None, "in", "out"):
        return err("Choose Money in or Money out.")
    if way == "in":
        vals["direction"] = "in"
        if not is_in(vals.get("category")):
            vals["category"] = "receipt"
    elif way == "out":
        vals["direction"] = "out"
        if is_in(vals.get("category")):
            vals["category"] = "other"
    old = c.execute("SELECT * FROM payees WHERE id = ?", (b["id"],)).fetchone() if b.get("id") else None
    if b.get("id") and not old:
        return err("This recurring payment has been removed.", 404)
    e = entity(c, old["entity_id"] if old else id_from(str(b.get("entity_id"))))
    if not old:
        d = appsettings.values()
        vals.setdefault("category", "receipt" if vals.get("direction") == "in" else valid_cat(c, d["payee_default_category"], "out"))
        vals.setdefault("due_day", d["payee_default_due_day"])
        vals.setdefault("month_offset", d["payee_default_month_offset"])
        if not vals.get("account_id"):
            acct = masters.first_active_account(c, e["id"])
            vals["account_id"] = acct["id"] if acct else None
    try:
        vals = masters.payee_check(c, e, vals, old)
    except masters.Refused as x:
        return err(str(x), x.status)
    if old:
        c.execute(f"UPDATE payees SET {', '.join(k + ' = ?' for k in vals)} WHERE id = ?", (*vals.values(), old["id"]))
        db.log(c, f"Updated recurring payment: {vals['name']}")
        pid = old["id"]
    else:
        vals["entity_id"] = e["id"]
        pid = c.execute(f"INSERT INTO payees ({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})", tuple(vals.values())).lastrowid
        db.log(c, f"Added recurring payment: {vals['name']}")
    new = c.execute("SELECT * FROM payees WHERE id = ?", (pid,)).fetchone()
    changes, kept = db.sync_payee(c, old, new)
    changes += db.sync_reminders(c, new)
    changes += stored.fill_from_payee(c, old, new)  # gross and allowance onto its budget lines that have neither
    _offer_payee(c, new)
    c.commit()
    return jsonify({"ok": True, "id": pid, "changes": changes, "kept": kept, **_undo_key(c)})


def _offer_payee(c, p):
    """The Undo of a recurring payment saved, stopped, used again or deleted, or of its salary advance (batch 7 C2): every row
    the save wrote put back (undo.py, payee.saved), the months' payments it brought into line with it."""
    undo.offer(c, "payee.saved", [{"tbl": "payees", "key": p["id"], "entity_id": p["entity_id"], "name": p["name"]}], p["entity_id"])


def _payee(c, pid):
    p = c.execute("SELECT * FROM payees WHERE id = ?", (pid,)).fetchone()
    if not p:
        abort(make_response(*err("This recurring payment has been removed.", 404)))
    return p


def _reason():
    r = _body().get("reason")
    if not isinstance(r, str) or not r.strip():
        abort(make_response(*err("Say why you're making this change.")))
    return r.strip()


@app.get("/api/payees/<int:pid>/usage")
def payee_usage(pid):
    c = con()
    _payee(c, pid)
    used = masters.payee_usage(c, pid)
    return jsonify({"used_by": used, "used_total": sum(n for _, n in used), "can_delete": not used})


def _payee_active(pid, active):
    _reason()
    c = con()
    old = _payee(c, pid)
    if bool(old["active"]) == active:
        return jsonify({"changes": [], "kept": []})
    c.execute("UPDATE payees SET active = ? WHERE id = ?", (int(active), pid))
    db.log(c, f"{'Using again' if active else 'Stopped'} recurring payment: {old['name']}")
    new = _payee(c, pid)
    changes, kept = db.sync_payee(c, old, new)
    changes += db.sync_reminders(c, new)
    _offer_payee(c, new)
    c.commit()
    return jsonify({"changes": changes, "kept": kept, **_undo_key(c)})


@app.post("/api/payees/<int:pid>/stop")
def payee_stop(pid):
    """Stops a recurring payment (with the reason given): new months don't add it, and the months already set up lose
    its payments nobody has touched, from the current cycle on."""
    return _payee_active(pid, False)


@app.post("/api/payees/<int:pid>/use")
def payee_use(pid):
    return _payee_active(pid, True)


@app.delete("/api/payees/<int:pid>")
def payee_delete(pid):
    """Deletes a recurring payment nothing uses yet (no payments, salary advances, budget lines or reminders); one in
    use is stopped instead. The whole row stays in the audit trail."""
    _reason()
    c = con()
    p = _payee(c, pid)
    used = masters.payee_usage(c, pid)
    if used:
        return err(f"Used by {masters._words(used)}, so it can't be deleted. Stop using it instead.", 409)
    c.execute("DELETE FROM payees WHERE id = ?", (pid,))
    db.log(c, f"Deleted recurring payment: {p['name']}")
    _offer_payee(c, p)
    c.commit()
    return jsonify({"ok": True, **_undo_key(c)})


def _advance_change(pid, write):
    """Runs a change to a payee's salary advances and brings it into the months already set up. The plans are taken
    before the change (db.plans), as the payee's own row doesn't show its advances (the bug the review found: taken
    after, they already held the change, and nothing was updated)."""
    c = con()
    p = _payee(c, pid)
    was = db.plans(c, p)
    try:
        out = write(c, p)
    except masters.Refused as x:
        return err(str(x), x.status)
    changes, kept = db.sync_payee(c, p, p, was_plans=was)
    changes += db.sync_reminders(c, p)
    _offer_payee(c, p)
    c.commit()
    return jsonify({**(out or {}), "changes": changes, "kept": kept, **_undo_key(c)})


def _advance_text(a):
    return f"{a['monthly_deduction']:,.2f} a month, {a['start_month']} to {a['end_month']}"


@app.post("/api/payees/<int:pid>/advances")
def advance_add(pid):
    b = _body()

    def write(c, p):
        if p["category"] not in ("salary", "director"):
            raise masters.Refused("Salary advances are recovered from a salary or director's fee only.")
        v = masters.advance_check(c, b)
        aid = c.execute("INSERT INTO advances (payee_id, monthly_deduction, start_month, end_month, note) VALUES (?, ?, ?, ?, ?)",
                        (pid, v["monthly_deduction"], v["start_month"], v["end_month"], v.get("note"))).lastrowid
        db.log(c, f"Added a salary advance recovery for {p['name']}: {_advance_text(v)}")
        return {"advance": dict(c.execute("SELECT * FROM advances WHERE id = ?", (aid,)).fetchone())}
    return _advance_change(pid, write)


def _advance(c, aid):
    a = c.execute("SELECT * FROM advances WHERE id = ?", (aid,)).fetchone()
    if not a:
        abort(make_response(*err("This salary advance has been removed.", 404)))
    return a


@app.patch("/api/advances/<int:aid>")
def advance_update(aid):
    b = _body()
    c0 = con()
    a = _advance(c0, aid)

    def write(c, p):
        v = masters.advance_check(c, {k: b[k] for k in ("monthly_deduction", "start_month", "end_month", "note") if k in b}, old=a)
        if v:
            c.execute(f"UPDATE advances SET {', '.join(k + ' = ?' for k in v)} WHERE id = ?", (*v.values(), aid))
            db.log(c, f"Changed the salary advance recovery for {p['name']}: {_advance_text({**dict(a), **v})}")
        return {"advance": dict(c.execute("SELECT * FROM advances WHERE id = ?", (aid,)).fetchone())}
    return _advance_change(a["payee_id"], write)


@app.delete("/api/advances/<int:aid>")
def advance_delete(aid):
    _reason()
    c0 = con()
    a = _advance(c0, aid)

    def write(c, p):
        c.execute("DELETE FROM advances WHERE id = ?", (aid,))
        db.log(c, f"Removed the salary advance recovery for {p['name']}: {_advance_text(a)}")
    return _advance_change(a["payee_id"], write)


@app.post("/api/payees/<int:pid>/add-to-month")
def payee_to_month(pid):
    c = con()
    p = c.execute("SELECT * FROM payees WHERE id = ?", (pid,)).fetchone() or abort(404)
    month = month_from(request.get_json().get("month"))
    label = db.month_label(month)
    if not db.employed_in(p, month):
        return err(f"{p['name']} isn't employed in {label}"
                   + (f" (starts {db.day_label(p['start_date'])})." if p["start_date"] and p["start_date"][:7] > month
                      else f" (last day {db.day_label(p['end_date'])})."))
    refuse_filed(c, p["entity_id"], month)
    # Setting the month up first, so it can't add the payee a second time later.
    opened = db.ensure_month(c, p["entity_id"], month)
    if c.execute("SELECT 1 FROM payments WHERE payee_id = ? AND month = ?", (pid, month)).fetchone():
        if not opened:
            return err(f"{p['name']} already has a payment in {label}.")
    elif db.create_payment_from_payee(c, p, month) is None:
        return err(f"There is nothing to pay {p['name']} in {label}: no days worked, or the amount after advances is zero.")
    else:
        db.log(c, f"Added {p['name']} to {label}")
    stored.link_new(c, p["entity_id"], month)
    made = c.execute("SELECT id, description FROM payments WHERE payee_id = ? AND month = ? ORDER BY id DESC LIMIT 1", (pid, month)).fetchone()
    if made and not opened:  # a month set up by it, or a budget line linked to it, can't be put back by removing the payment
        undo.offer(c, "payee.to_month", [{"tbl": "payments", "key": made["id"], "entity_id": p["entity_id"], "name": made["description"]}],
                   p["entity_id"])
    c.commit()
    return jsonify({"ok": True, "opened": opened, **_undo_key(c)})


# ---------- bank statements ----------

@app.post("/api/statements")
def import_statement():
    f = request.files.get("file")
    acct_id = request.form.get("account_id")
    if not f or not acct_id:
        return err("Choose the account and the statement PDF.")
    data = f.read()
    try:
        info = statements.parse_maybank(data)
    except statements.StatementError as ex:
        return err(str(ex))
    except Exception:
        return err("This PDF couldn't be read as a Maybank statement.")
    c = con()
    acct = c.execute("SELECT * FROM accounts WHERE id = ?", (acct_id,)).fetchone() or abort(404)
    # Digits only on both sides: Setup may keep the number as "5140-1234-5678" or "5140 1234 5678" (review R9).
    if acct["number"] and info["account_number"] and re.sub(r"\D", "", acct["number"]) != re.sub(r"\D", "", info["account_number"]):
        return err(f"This statement is for account {info['account_number']}, not {acct['label']} ({acct['number']}).")
    # A statement in another currency is refused (review R22): its lines would be counted in the account's currency. One
    # that shows no currency is taken as the account's.
    have = acct["currency"] or "MYR"
    if (info.get("currency") or have) != have:
        return err(f"This is a {info['currency']} statement; {acct['label']} is in {have}.")
    if not acct["number"] and info["account_number"]:
        c.execute("UPDATE accounts SET number = ? WHERE id = ?", (info["account_number"], acct["id"]))
    month = info["statement_date"][:7]
    if c.execute("SELECT 1 FROM statements WHERE account_id = ? AND month = ?", (acct["id"], month)).fetchone():
        return err(f"A statement for {acct['label']} {db.month_label(month)} is already imported.")
    e = entity(c, acct["entity_id"])
    cur = c.execute(
        """INSERT INTO statements (account_id, month, statement_date, opening, closing, total_debits, total_credits, imported_at, check_ok)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (acct["id"], month, info["statement_date"], info["opening"], info["closing"], info["total_debits"],
         info["total_credits"], db.now(), 1 if info["check_ok"] else 0))
    sid = cur.lastrowid
    did = store(c, entity=e, month=month, folder=f"_Bank statements", doc_type="statement",
                filename=f"{acct['label']} {month} - {f.filename}", data=data, statement_id=sid)
    c.execute("UPDATE statements SET document_id = ? WHERE id = ?", (did, sid))
    for n, l in enumerate(info["lines"], 1):
        c.execute("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance) VALUES (?, ?, ?, ?, ?, ?)",
                  (sid, n, l["date"], l["description"], l["amount"], l["balance"]))
    # A month's statement holds that payroll month's payments and the previous cycle's (statutory on the 6th)
    for m in (db.shift_month(month, -1), month):
        db.auto_open(c, e["id"], m)
    matched = statements.auto_match(c, sid)
    # Every statement of the company is looked at again (a transfer marked before this account's statement came gets its
    # other side), but the message counts only the lines of the statement just imported (review R51).
    no_docs = 0
    for s in c.execute("SELECT s.id FROM statements s JOIN accounts a ON a.id = s.account_id WHERE a.entity_id = ?",
                       (e["id"],)).fetchall():
        marked = statements.classify(c, s["id"])
        no_docs += marked if s["id"] == sid else 0
    db.log(c, f"Imported statement {acct['label']} {month}: {len(info['lines'])} lines, {matched} matched automatically, "
              f"{no_docs} bank charges or own transfers")
    events.raise_(c, "statement" if info["check_ok"] else "statement_unchecked", e["id"],
                  go={"view": "bank", "entity_id": e["id"], "month": month, "account_id": acct["id"]}, month=db.month_label(month),
                  code=e["code"], account=acct["label"], lines=events.counted(len(info["lines"]), "line"), matched=f"{matched:,}")
    # Undo straight after (review R31): takes the whole import back, as Remove statement would (undo.py, statement.imported).
    # Not offered when the import changed a filed month's payment (an earlier month's bill its line paid): that Undo would
    # be refused at once.
    if not undo.touches_filed(c):
        undo.offer(c, "statement.imported", [{"tbl": "statements", "key": sid, "entity_id": e["id"],
                                              "name": f"{acct['label']} {db.month_label(month)}"}], e["id"])
    c.commit()
    return jsonify({"id": sid, "lines": len(info["lines"]), "matched": matched, "no_docs": no_docs, "month": month,
                    "check_ok": info["check_ok"], **_undo_key(c)})


@app.post("/api/statements/<int:sid>/remove")
def remove_statement(sid):
    """Remove statement (review R31, stmtremove.py): {entity_id, preview?}. With preview, nothing is kept: the reply is the
    question naming what would go ({question}), or the refusal. Else the statement is removed, in one entry of the audit
    trail whose reason says what went, and an Undo is offered."""
    b = _body()
    c = con()
    st = stmtremove.find(c, sid)
    try:
        eid = int(b.get("entity_id"))
    except (TypeError, ValueError):
        return err("Say which company the statement is for.")
    if not st or st["entity_id"] != eid:
        return err("This statement is no longer in the records: reload the page.", 404)
    preview = b.get("preview") is True
    try:
        c.arm("user", f"POST /api/statements/{sid}/remove", route="/api/statements/<int:sid>/remove", entity_id=eid,
              reason=f"Statement removed: {st['label']}, {db.month_label(st['month'])}")
        out = stmtremove.remove(c, st)
        if preview:
            if c.guard is not None:  # what the commit's lock would refuse is said now, not after the question
                c.guard.check(c)
            c.rollback()
            return jsonify({"question": stmtremove.question(out), "lines": out["lines"]})
        c.ctx["reason"] = stmtremove.reason(out)  # the History's words, with the count of lines
        undo.offer(c, "statement.removed", [{"tbl": "statements", "key": sid, "entity_id": eid, "name": out["name"]}], eid)
        c.commit()
    except recon.ReconError as ex:
        c.rollback()
        undo.forget(c)
        return err(str(ex), 409)
    return jsonify({"ok": True, "words": stmtremove.words(out), "month": out["month"], **_undo_key(c)})


@app.get("/api/statements")
def list_statements():
    c = con()
    sts = rows(c.execute(
        """SELECT s.*, a.label AS account_label, a.currency FROM statements s JOIN accounts a ON a.id = s.account_id
           WHERE a.entity_id = ? ORDER BY s.month DESC, a.id""", (request.args["entity"],)))
    for s in sts:
        s["lines"] = rows(c.execute(
            """SELECT l.*, p.description AS payment_desc, p.month AS payment_month FROM statement_lines l
               LEFT JOIN payments p ON p.id = l.payment_id WHERE l.statement_id = ? ORDER BY l.line_no""", (s["id"],)))
    return jsonify(sts)


@app.post("/api/statement-lines/<int:lid>")
def update_line(lid):
    b = request.get_json()
    c = con()
    l = _line(c, lid) or abort(404)
    # Waiting to be explained before: its Undo (undo.py, line.explained) puts it back there, as today's Undo of a line does.
    waiting = (l["payment_id"] is None and l["status"] == "unmatched"
               and not (db.has_line_links(c) and c.execute("SELECT 1 FROM statement_line_payments WHERE line_id = ?", (lid,)).fetchone()))
    filed = _filed_pays(c)
    try:
        removed = change_line(c, l, b)
        _refuse_filed_changes(c, filed)
    except recon.ReconError as ex:
        c.rollback()
        return err(str(ex))
    now_ = c.execute("SELECT payment_id, status FROM statement_lines WHERE id = ?", (lid,)).fetchone()
    explained = now_["payment_id"] is not None or now_["status"] != "unmatched"
    if waiting and explained:
        undo.offer(c, "line.explained", [{"tbl": "statement_lines", "key": lid, "entity_id": l["entity_id"], "name": "The bank line"}],
                   l["entity_id"])
    elif explained:  # explained again (batch 7 C2): put back as it was explained before, row by row. Taken off to wait is the page's own Undo
        undo.offer(c, "line.reexplained", [{"tbl": "statement_lines", "key": lid, "entity_id": l["entity_id"], "name": "The bank line"}],
                   l["entity_id"])
    c.commit()
    return jsonify({"ok": True, "removed": removed, **_undo_key(c)})


def _line(c, lid):
    """A bank line with its statement's month and account and the account's company, or None."""
    return c.execute(
        """SELECT l.*, s.month, s.account_id, a.entity_id FROM statement_lines l JOIN statements s ON s.id = l.statement_id
           JOIN accounts a ON a.id = s.account_id WHERE l.id = ?""", (lid,)).fetchone()


def _link_several(c, l, ids):
    """Links one bank line to several payments of its account (a bulk transfer that paid them all): each stands for its
    own amount of the line, and takes the line's date as its paid date (a date typed in stays). Their amounts may come
    to more or less than the line: the line then shows as matched, but the amounts differ, until it is linked again."""
    try:
        ids = list(dict.fromkeys(int(x) for x in ids))
    except (TypeError, ValueError):
        raise recon.ReconError("The payments chosen couldn't be read.")
    pays = []
    for pid in ids:
        p = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
        if not p or p["entity_id"] != l["entity_id"] or p["account_id"] not in (None, l["account_id"]):
            raise recon.ReconError("A payment chosen isn't one of this account's payments, so nothing was linked.")
        if p["amount"] is None:
            raise recon.ReconError(f"{p['description']} has no amount yet, so its part of the line can't be told. Give it an amount first.")
        pays.append(p)
    sign = 1 if l["amount"] > 0 else -1
    c.execute("DELETE FROM statement_line_payments WHERE line_id = ?", (l["id"],))
    c.execute("UPDATE statement_lines SET payment_id = NULL WHERE id = ?", (l["id"],))
    c.execute("UPDATE statement_lines SET payment_id = ?, status = 'matched', note = CASE WHEN status = 'no_docs' THEN NULL ELSE note END "
              "WHERE id = ?", (pays[0]["id"], l["id"]))
    for p in pays:
        c.execute("""INSERT INTO statement_line_payments (line_id, payment_id, amount) VALUES (?, ?, ?)
                     ON CONFLICT (line_id, payment_id) DO UPDATE SET amount = excluded.amount""", (l["id"], p["id"], sign * abs(p["amount"])))
        c.execute("""UPDATE payments SET paid_date = ?, paid_source = 'bank'
                     WHERE id = ? AND (paid_date IS NULL OR paid_source IN ('bank', 'sql'))""", (l["txn_date"], p["id"]))
    total = round(sum(abs(p["amount"]) for p in pays), 2)
    db.log(c, f"Linked bank line {db.short_day(l['txn_date'])} {l['amount']:,.2f} to {len(pays)} payments together "
              f"({total:,.2f}): " + "; ".join(p["description"] for p in pays))


def _refuse_other_payment(c, l, pid):
    """Refuses (recon.ReconError, nothing changed) linking bank line l to payment pid unless the payment is the same
    company's and paid from the line's statement's bank account, or from none (review R21): a page left open across a
    company switch must never mark another company's payment paid."""
    p = c.execute("SELECT entity_id, account_id FROM payments WHERE id = ?", (pid,)).fetchone()
    if not p:
        raise recon.ReconError("That payment has been removed: reload the page.")
    if p["entity_id"] != l["entity_id"]:
        raise recon.ReconError("That payment belongs to another company: reload the page.")
    if p["account_id"] not in (None, l["account_id"]):
        raise recon.ReconError("That payment is paid from another bank account, so it can't be linked to this bank line: "
                               "reload the page.")


def change_line(c, l, b):
    """Link a bank line to a payment (or to several: payment_ids), create a payment for it, undo it, or mark it as
    needing no documents (what the body b says), logging it. A change to the line's link or explanation clears its
    confirmation; a line of a signed-off month is locked, so the change is refused (recon.Locked, the caller rolls
    back). Returns the description of a payment removed because nothing is linked to it now, else None. The caller
    commits."""
    lid = l["id"]
    recon.refuse_locked_lines(c, [lid])
    before = [r[0] for r in c.execute(f"SELECT payment_id FROM {db.line_links(c)} WHERE line_id = ?", (lid,))]
    ids = b.get("payment_ids")
    if isinstance(ids, list) and len(ids) == 1:
        b = {"payment_id": ids[0]}
    if len(before) > 1 and (b.get("create_payment") or "status" in b):
        raise recon.ReconError(f"The line of {db.short_day(l['txn_date'])} ({l['amount']:,.2f}) is linked to {len(before)} payments: "
                               "undo that first to explain it another way.")
    # Every payment the change can touch, as it is now: linking or undoing rewrites their paid dates and amounts, which
    # must not change a signed-off month's books (checked at the end, so the whole change rolls back).
    touched = set(before)
    for x in ([b.get("payment_id")] if b.get("payment_id") else []) + (ids if isinstance(ids, list) else []):
        try:
            touched.add(int(x))
        except (TypeError, ValueError):
            pass
    snap = {r["id"]: dict(r) for pid in touched for r in [c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()] if r}
    if isinstance(ids, list) and len(ids) > 1:
        _link_several(c, l, ids)
    elif b.get("create_payment"):
        cp = b["create_payment"]
        if cp.get("month"):
            month_from(cp["month"])
        refuse_filed(c, l["entity_id"], cp.get("month") or l["month"])
        # Planned as a blank amount, so the lines linked later make up its amount, and undoing them all blanks it again.
        cur = c.execute(
            """INSERT INTO payments (entity_id, month, account_id, category, description, amount, currency, due_date, paid_date,
               paid_source, planned_is_estimate, direction, created_at)
               VALUES (?, ?, ?, ?, ?, ?, (SELECT currency FROM accounts WHERE id = ?), ?, ?, 'bank', 0, ?, ?)""",
            (l["entity_id"], cp.get("month") or l["month"], l["account_id"],
             valid_cat(c, cp.get("category", "other"), "in" if l["amount"] > 0 else "out"), cp["description"],
             abs(l["amount"]), l["account_id"], l["txn_date"], l["txn_date"], "in" if l["amount"] > 0 else "out", db.now()))
        c.execute("UPDATE statement_lines SET payment_id = ?, status = 'matched' WHERE id = ?", (cur.lastrowid, lid))
        snap.setdefault(cur.lastrowid, None)  # a new payment: checked against the lock as one added (its month carried on?)
        db.log(c, f"Created payment from bank line {l['txn_date']} {l['amount']:,.2f}: {cp['description']}")
        stored.link_payment(c, cur.lastrowid)  # the one budget line it matches, if that is on no payment
    elif "payment_id" in b:
        if b["payment_id"]:
            pid = int(b["payment_id"])
            _refuse_other_payment(c, l, pid)
            c.execute("UPDATE statement_lines SET payment_id = ?, status = 'matched' WHERE id = ?", (pid, lid))
            if len(before) > 1:  # a line that paid several payments now stands for this one alone, in whole
                c.execute("DELETE FROM statement_line_payments WHERE line_id = ? AND payment_id <> ?", (lid, pid))
                c.execute("UPDATE statement_line_payments SET amount = NULL WHERE line_id = ?", (lid,))
            # The latest date of the lines that paid it, as matching gives; it wins over an SQL voucher's, and a date
            # typed in stays.
            paid = statements.paying_dates(c, pid)
            if paid:
                c.execute("""UPDATE payments SET paid_date = ?, paid_source = 'bank'
                             WHERE id = ? AND (paid_date IS NULL OR paid_source IN ('bank', 'sql'))""", (max(paid), pid))
            statements.take_line_total(c, pid)
            if l["payment_id"] != pid:
                desc = c.execute("SELECT description FROM payments WHERE id = ?", (pid,)).fetchone()[0]
                db.log(c, f"Linked bank line {db.short_day(l['txn_date'])} {l['amount']:,.2f} to payment: {desc}")
        else:
            # Remembered (0 for a line undone from 'No documents needed'), so matching again neither links it back nor
            # marks it again; it can still be linked by hand.
            c.execute("""UPDATE statement_lines SET payment_id = NULL, status = 'unmatched', note = NULL,
                         undone_payment_id = COALESCE(?, undone_payment_id, 0) WHERE id = ?""", (l["payment_id"], lid))
            if l["payment_id"]:
                desc = c.execute("SELECT description FROM payments WHERE id = ?", (l["payment_id"],)).fetchone()[0]
                db.log(c, f"Undid bank line {l['txn_date']} {l['amount']:,.2f} from payment: {desc}")
            elif l["status"] == "no_docs":
                db.log(c, f"Undid bank line {db.short_day(l['txn_date'])} {l['amount']:,.2f} as needing no documents")
    elif "status" in b:
        c.execute("UPDATE statement_lines SET status = ?, note = ? WHERE id = ?", (b["status"], b.get("note"), lid))
        if b["status"] == "no_docs" and (l["status"], l["note"]) != ("no_docs", b.get("note")):
            db.log(c, f"Marked bank line {db.short_day(l['txn_date'])} {l['amount']:,.2f} as needing no documents"
                   + (f": {b['note']}" if b.get("note") else ""))
    now_ = c.execute("SELECT payment_id, status FROM statement_lines WHERE id = ?", (lid,)).fetchone()
    after = [r[0] for r in c.execute(f"SELECT payment_id FROM {db.line_links(c)} WHERE line_id = ?", (lid,))]
    if (now_["payment_id"], now_["status"]) != (l["payment_id"], l["status"]) or sorted(after) != sorted(before):
        recon.line_changed(c, [lid])
    removed = None
    for old in [x for x in before if x not in after]:
        p = c.execute("SELECT * FROM payments WHERE id = ?", (old,)).fetchone()
        if not p:
            continue
        if len(before) == 1 and _made_from_lines(c, p, l):
            # Left with no line, it would only be a blank payment past due.
            stored.delete_payments(c, [p["id"]], "Removed: the bank line it was made from was undone")
            db.log(c, f"Removed the payment made from bank lines, as none is linked to it now: {p['description']} ({p['month']})")
            removed = p["description"]
        else:
            _after_unlink(c, p["id"])
    for pid, was in snap.items():
        now_row = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
        if was is not None or now_row is not None:
            recon.payment_lock(c, was, now_row)
    # A line explained without documents counts in the books of an account kept here: marking or unmarking it in an
    # open month changes the opening of a signed-off later month that carries on from it.
    if (l["status"] == "no_docs" and not l["payment_id"]) != (now_["status"] == "no_docs" and not now_["payment_id"]):
        a = c.execute("SELECT * FROM accounts WHERE id = ?", (l["account_id"],)).fetchone()
        if recon.book_source(c, entity(c, a["entity_id"]), a) == "payments":
            # the books count the line in the month of its own date, which may not be its statement's month
            recon.refuse_locked(c, recon.book_month_locked(c, a["id"], l["txn_date"][:7]),
                                f"the line of {db.short_day(l['txn_date'])} can't be marked or unmarked as needing no documents "
                                f"(the books of {db.month_label(l['txn_date'][:7])} count it)")
    return removed


def _made_from_lines(c, p, l):
    """True when the payment is just what 'Create payment and link' made and no bank line is linked to it now (l: the
    line just taken off): no payee, planned at a blank amount, paid from the bank, due the day of a line it was made
    from, nothing typed in since, and no SQL voucher or document."""
    made = (p["payee_id"] is None and p["planned_is_estimate"] == 0 and p["planned_amount"] is None and p["paid_source"] == "bank"
            and not (p["notes"] or p["bank_ref"] or p["sql_ref"] or p["einvoice_ref"] or p["difference_note"])
            and (p["due_date"] == l["txn_date"] or c.execute(
                "SELECT 1 FROM statement_lines WHERE undone_payment_id = ? AND txn_date = ?", (p["id"], p["due_date"])).fetchone()))
    return made and not any(c.execute(f"SELECT 1 FROM {t} WHERE payment_id = ?", (p["id"],)).fetchone()
                            for t in (db.line_links(c), "sql_entries", "documents"))


@app.get("/api/statement-suggestions")
def statement_suggestions():
    """For the lines still to explain: up to 3 open payments each might be (statements.suggest). Nothing is linked."""
    try:
        eid = int(request.args.get("entity", ""))
    except ValueError:
        return err("Say which company (entity) the suggestions are for.")
    return jsonify(statements.suggest(con(), eid))


# ---------- bank reconciliation (hrp/recon.py) ----------

def _recon_account():
    """The company and account a reconciliation request is for, from entity and account in the query (or JSON body):
    the account must belong to the company."""
    src = request.args if request.method == "GET" else (request.get_json(silent=True) or {})
    try:
        eid, aid = int(src.get("entity_id", src.get("entity", ""))), int(src.get("account_id", src.get("account", "")))
    except (TypeError, ValueError):
        abort(make_response(*err("Say which company and account.")))
    c = con()
    e = c.execute("SELECT * FROM entities WHERE id = ?", (eid,)).fetchone() or abort(404)
    a = c.execute("SELECT * FROM accounts WHERE id = ? AND entity_id = ?", (aid, eid)).fetchone() or abort(404)
    return e, a


def _recon_statement():
    """The company and statement a request is for (statement_id and entity_id): the statement must be one of the company's."""
    src = request.args if request.method == "GET" else (request.get_json(silent=True) or {})
    try:
        eid, sid = int(src.get("entity_id", src.get("entity", ""))), int(src.get("statement_id", src.get("statement", "")))
    except (TypeError, ValueError):
        abort(make_response(*err("Say which company and statement.")))
    c = con()
    e = c.execute("SELECT * FROM entities WHERE id = ?", (eid,)).fetchone() or abort(404)
    st = c.execute("SELECT s.* FROM statements s JOIN accounts a ON a.id = s.account_id WHERE s.id = ? AND a.entity_id = ?",
                   (sid, eid)).fetchone() or abort(404)
    return e, st


def _recon_do(action):
    """Runs a reconciliation action as one change: nothing is kept if it stops with an error."""
    c = con()
    try:
        out = action(c)
        c.commit()
        return jsonify(dict(out or {}, ok=True, **_undo_key(c)))
    except recon.Ask as ex:  # nothing kept: the page asks the person, and sends it again with their yes
        c.rollback()
        undo.forget(c)
        return jsonify({"error": str(ex), "ask": ex.ask}), 409
    except recon.ReconError as ex:
        c.rollback()
        undo.forget(c)
        return err(str(ex))
    except sqlite3.Error:
        c.rollback()
        undo.forget(c)
        return err("That couldn't be saved, so nothing was changed. Try again.")


@app.get("/api/recon/year")
def recon_year():
    e, a = _recon_account()
    try:
        year = int(request.args.get("year") or 0) or None
    except ValueError:
        return err("Say which year.")
    return jsonify(recon.year_view(con(), e, a, year))


@app.get("/api/recon/month")
def recon_month():
    e, a = _recon_account()
    return jsonify(recon.month_summary(con(), e, a, month_from(request.args.get("month"))))


@app.get("/api/recon/review")
def recon_review():
    e, st = _recon_statement()
    return jsonify(recon.review(con(), e, st))


@app.post("/api/recon/book-opening")
def recon_book_opening():
    e, a = _recon_account()
    b = request.get_json()
    month = month_from(b.get("month"))
    return _recon_do(lambda c: recon.set_book_opening(c, e, a, month, b.get("amount"), b.get("carried_ok") is True))


@app.post("/api/recon/book-opening/remove")
def recon_book_opening_remove():
    """Remove a book opening (review R35): {entity_id, account_id, month, preview?}. With preview nothing is kept: the reply
    is the question naming the account, month and balance, or the refusal (a month it sets marked reconciled or filed).
    Else it is removed, with Undo on the message."""
    e, a = _recon_account()
    b = _body()
    month = month_from(b.get("month"))
    c = con()
    try:
        out = recon.remove_book_opening(c, e, a, month)
        if b.get("preview") is True:
            c.rollback()
            return jsonify({"question": out["question"]})
        undo.offer(c, "opening.removed", [{"tbl": "book_openings", "key": f"{a['id']}|{month}", "entity_id": e["id"],
                                           "name": f"The {a['label']} book opening"}], e["id"])
        c.commit()
    except recon.ReconError as ex:
        c.rollback()
        undo.forget(c)
        return err(str(ex), 409)
    except sqlite3.Error:
        c.rollback()
        undo.forget(c)
        return err("That couldn't be saved, so nothing was changed. Try again.")
    return jsonify({"ok": True, "words": out["words"], **_undo_key(c)})


@app.post("/api/recon/confirm")
def recon_confirm():
    e, st = _recon_statement()
    b = request.get_json()
    return _recon_do(lambda c: {"confirmed": recon.confirm_lines(c, st, b.get("line_ids") or [])})


@app.post("/api/recon/confirm-matched")
def recon_confirm_matched():
    e, st = _recon_statement()

    def go(c):
        done, skipped = recon.confirm_matched(c, st)
        return {"confirmed": done, "needs_date_tick": skipped}
    return _recon_do(go)


@app.post("/api/recon/apply")
def recon_apply():
    e, st = _recon_statement()
    b = request.get_json()

    def change(c, line, body):
        joined = c.execute(
            """SELECT l.*, s.month, s.account_id, a.entity_id FROM statement_lines l JOIN statements s ON s.id = l.statement_id
               JOIN accounts a ON a.id = s.account_id WHERE l.id = ?""", (line["id"],)).fetchone()
        change_line(c, joined, body)

    def run(c):
        filed = _filed_pays(c)
        out = recon.apply_rows(c, e, st, b.get("rows"), b.get("checked") is True, change)
        _refuse_filed_changes(c, filed)  # once all is done: a date the tick keeps is no change
        return out
    return _recon_do(run)


@app.post("/api/recon/sign-off")
def recon_sign_off():
    """Mark a month reconciled (recon.sign_off), with an optional note and the name of who prepared it (declared). The
    month is locked from then on."""
    e, st = _recon_statement()
    b = request.get_json(silent=True) or {}
    return _recon_do(lambda c: recon.sign_off(c, e, st, b.get("note"), b.get("prepared_by")))


# Reopen month replaces Undo sign-off (slice 4): the old /api/recon/undo-sign-off route is retired, not kept beside it.
@app.post("/api/recon/reopen")
def recon_reopen():
    """Reopen a signed-off month, with a reason (recon.reopen): logged, and it needs the sign-off again."""
    e, st = _recon_statement()
    b = request.get_json(silent=True) or {}
    return _recon_do(lambda c: recon.reopen(c, e, st, b.get("reason")))


@app.post("/api/recon/pair")
def recon_pair():
    """Confirm (confirmed true) or unconfirm a No money moved pair of an account's month, with its reason."""
    e, a = _recon_account()
    b = request.get_json(silent=True) or {}
    month = month_from(b.get("month"))
    key = b.get("key")
    if not isinstance(key, str) or not key:
        return err("Say which pair.")

    def run(c):
        out = recon.confirm_pair(c, e, a, month, key, b.get("reason"), b.get("confirmed") is not False)
        undo.offer(c, "recon.pair", [{"tbl": "recon_pairs", "key": key, "entity_id": e["id"], "name": f"The pair {out['title']}"}], e["id"])
        return out
    return _recon_do(run)


@app.post("/api/recon/print")
def recon_print():
    """Prepare the printed reconciliation statement of an account's month (bankrecpdf): works out its code and keyed
    check, making the key for the checks on the first form ever printed (logged), and logs the printing. Returns what
    the print preview shows and the address of the PDF."""
    e, a = _recon_account()
    b = request.get_json(silent=True) or {}
    month = month_from(b.get("month"))
    by = (b.get("printed_by") or "").strip()[:80] if isinstance(b.get("printed_by"), str) else ""

    def go(c):
        data = bankrecpdf.statement(c, e, a, month, make_key=True, printed_by=by or None)
        db.log(c, f"Printed the bank reconciliation statement {data['code']} ({a['label']}, {db.month_label(month)}), check {data['check']}"
                  + (f", by {by} (declared)" if by else ""))
        return {"preview": bankrecpdf.preview(data),
                "url": f"/api/recon/statement.pdf?entity_id={e['id']}&account_id={a['id']}&month={month}"
                       + (f"&printed_by={quote(by)}" if by else "")}
    return _recon_do(go)


@app.get("/api/recon/statement.pdf")
@audited_read("bank reconciliation statement")
def recon_statement_pdf():
    """The printed reconciliation statement of an account's month as a PDF (bankrecpdf), worked out as the month stands.
    Read-only: the key for its check is made when it is printed (POST /api/recon/print)."""
    e, a = _recon_account()
    month = month_from(request.args.get("month"))
    c = con()
    try:
        data = bankrecpdf.statement(c, e, a, month, printed_by=(request.args.get("printed_by") or "").strip()[:80] or None)
    except formcode.NoKey as ex:
        return err(str(ex) + " Press Print the reconciliation statement on Bank and reconciliation.", 409)
    pdf = bankrecpdf.render(data)
    return send_file(io.BytesIO(pdf), mimetype="application/pdf", download_name=bankrecpdf.file_name(data),
                     as_attachment=request.args.get("download") == "1")


@app.get("/api/export/recon.xlsx")
@audited_read("bank reconciliation export")
def export_recon():
    """An account's month on Bank and reconciliation as an Excel file: the lines with what explains each, the No money
    moved pairs, the two lists of outstanding items and the reopenings (reports.recon_workbook)."""
    e, a = _recon_account()
    month = month_from(request.args.get("month"))
    c = con()
    wb, name = reports.recon_workbook(c, e, a, month)
    return send_file(io.BytesIO(reports.workbook_bytes(wb)), mimetype=XLSX, as_attachment=True, download_name=name)


@app.post("/api/recon/confirm-book")
def recon_confirm_book():
    """Confirm again a month signed off before receipts and payments counted by their bank lines (recon.confirm_book_change)."""
    e, st = _recon_statement()
    return _recon_do(lambda c: recon.confirm_book_change(c, e, st))


@app.post("/api/recon/before-tracking")
def recon_before_tracking():
    e, st = _recon_statement()
    b = request.get_json()
    return _recon_do(lambda c: recon.sign_off_before_tracking(c, e, st, b.get("note"), b.get("checked") is True, b.get("prepared_by")))


@app.get("/api/open-payments")
def open_payments():
    """Payments a bank line can be linked to: same account, the statement month or the month before."""
    c = con()
    acct, month = request.args["account"], month_from(request.args.get("month"))
    return jsonify(rows(c.execute(
        """SELECT id, month, description, amount, currency, direction, due_date FROM payments
           WHERE account_id = ? AND month BETWEEN ? AND ?
           ORDER BY due_date""", (acct, db.shift_month(month, -1), month))))


# ---------- SQL Account exports ----------

_pending_sql = {}  # token -> (entity_id, filename, data); one person uses this app, so memory is enough
PASTED = "SQL listing pasted"  # how a pasted listing's file is named
MYINVOIS_PASTED = ("This is a copy of SQL's MyInvois Transaction screen: paste it into Excel, save it in the exports folder "
                   "and use Fetch from SQL exports.")
_preview_made = {}  # token -> {payment id: (payee id, month)} for payments the preview set up only for its suggestions
FETCHED = "SQL exports fetched"  # how the table put together from a folder of exported listings is named
REPORTS_FETCHED = "SQL reports fetched"  # how a fetch that read only SQL's general-ledger reports or MyInvois copies is named
_pending_fetch = {}  # token -> {review: what the fetch found, sources: [(name, data, month)] the listings it read, gl: its GL
#                        reports, myinvois: its MyInvois copies}


def _parse_sql(token, header_row=None, mapping=None):
    if token not in _pending_sql:
        raise sqlimport.SqlImportError("This upload has expired. Choose the file again.")
    eid, filename, data = _pending_sql[token]
    rows_ = sqlimport.read_rows(filename, data)
    guessed_row, guessed_map = sqlimport.guess_header(rows_) if header_row is None or mapping is None else (None, None)
    header_row = guessed_row if header_row is None else header_row
    mapping = guessed_map if mapping is None else {k: v for k, v in mapping.items() if v is not None}
    return eid, filename, data, rows_, header_row, mapping


@app.post("/api/sql/preview")
def sql_preview():
    c = con()
    pasted = fetching = False
    try:
        if request.files.get("file"):
            f = request.files["file"]
            data = f.read()
            if len(data) > sqlfetch.MAX_BYTES:
                return err(f"This file is too large to read ({len(data) / 1024 / 1024:.1f} MB; at most "
                           f"{sqlfetch.MAX_BYTES // (1024 * 1024)} MB). Export a shorter period from SQL Account.")
            token = secrets.token_hex(8)
            _pending_sql[token] = (int(request.form["entity_id"]), f.filename, data)
            hr, mp = None, None
        elif request.get_json().get("text"):
            # Rows copied straight from an SQL Account listing (Ctrl+A, Ctrl+C) and pasted into the app.
            b = request.get_json()
            pasted = True
            if b["text"].count("<DATAPACKET") > 1:
                return err("The box holds more than one SQL listing. Clear it, then paste one listing at a time.")
            if "<DATAPACKET" not in b["text"][:500] and myinvois.detect([ln.split("\t") for ln in b["text"].splitlines()]):
                return err(MYINVOIS_PASTED)
            token = secrets.token_hex(8)
            ext = "xml" if "<DATAPACKET" in b["text"][:500] else "txt"
            name = f"{PASTED} {datetime.now():%Y%m%d-%H%M}.{ext}"
            _pending_sql[token] = (int(b["entity_id"]), name, b["text"].encode("utf-8"))
            hr, mp = None, None
        elif request.get_json().get("fetch"):
            # One click: every SQL listing and general-ledger report exported to the folder, whatever the files are
            # called, put together. Listings with nothing new in them are only kept (with the reports), not read again.
            b = request.get_json()
            fetching = True
            eid = int(b["entity_id"])
            got = sqlfetch.gather(c, eid, sqlfetch.folder_of(SETTINGS))
            review = {k: got[k] for k in ("folder", "files", "other", "entries", "new", "already")}
            if not got["new"] and not got["gl"] and not got["myinvois"]:  # nothing to import: the review alone says why
                return jsonify({"entity_id": eid, "records": [], "nothing_new": True, "fetch": review})
            token = secrets.token_hex(8)
            _pending_sql[token] = (eid, f"{FETCHED} {datetime.now():%Y%m%d-%H%M}.csv", got["csv"] if got["new"] else b"")
            _pending_fetch[token] = {"review": review, "sources": got["sources"], "gl": got["gl"], "myinvois": got["myinvois"]}
            if not got["new"]:  # SQL's reports or MyInvois copies only: no entries to match, only lines and e-Invoices to keep
                return jsonify({"token": token, "entity_id": eid, "filename": _pending_sql[token][1], "records": [], "header_row": -1,
                                "headers": [], "mapping": {}, "fields": sqlimport.ALL_FIELDS, "candidates": [], "fetch": review,
                                **({"ledger": ledger.preview(c, eid, got["gl"])} if got["gl"] else {}),
                                **({"myinvois": _myinvois_preview(got["myinvois"])} if got["myinvois"] else {})})
            hr, mp = None, None
        else:
            b = request.get_json()
            token, hr, mp = b["token"], b.get("header_row"), b.get("mapping")
            pasted = _pending_sql.get(token, (None, ""))[1].startswith(PASTED)
        picks = (request.get_json(silent=True) or {}).get("picks") or {}
        lines = sqlimport.journal_lines(_pending_sql[token][2]) if token in _pending_sql else None
        text_lines = None if lines or token not in _pending_sql else sqlimport.text_journal_lines(_pending_sql[token][2])
        if text_lines:  # the lines as plain text have no document key: the person says which journal they belong to
            eid, filename = _pending_sql[token][:2]
            chosen = (request.get_json(silent=True) or {}).get("journal_id")
            return jsonify({"token": token, "entity_id": eid, "filename": filename, "records": [],
                            "journal_lines": _text_lines_preview(c, eid, text_lines, chosen)})
        if lines:  # the detail grid of a journal, not a listing: its lines are kept, not matched to payments
            eid, filename = _pending_sql[token][:2]
            return jsonify({"token": token, "entity_id": eid, "filename": filename, "records": [],
                            "journal_lines": _journal_notes(c, eid, lines)})
        eid, filename, _, rows_, header_row, mapping = _parse_sql(token, hr, mp)
        recs = sqlimport.records(rows_, header_row, mapping)
    except sqlimport.SqlImportError as ex:
        return err(str(ex))
    except Exception:
        if fetching:
            return err("The exported files couldn't be read. Copy and paste the listings instead, and report this.")
        if pasted:
            return err("The pasted rows couldn't be read. Clear the box, copy the listing in SQL again and paste it.")
        return err("This file couldn't be read. Export the SQL report as Excel (.xlsx) and try again.")
    # The months the listing needs are set up for the suggestions (checklist tasks must exist before documents can be
    # linked to them), then undone: only Import keeps anything.
    top = c.execute("SELECT COALESCE(MAX(id), 0) FROM payments").fetchone()[0]
    for m in sqlimport.months_of(recs):
        db.auto_open(c, eid, m)
    sqlimport.propose(c, eid, recs)
    made = _preview_made.get(token, {})
    for r in recs:  # links picked by hand stay with their row when the columns are read again
        if str(r["row"]) in picks and (r["kind"] == "payment" or sqlimport.receipt_invoice(r)):
            r["payment_id"], r["picked"] = _payment_now(c, eid, made, picks[str(r["row"])]), True
    linked = sqlimport.linked_vouchers(c, eid)
    for r in recs:
        r["exists"] = bool(c.execute("SELECT 1 FROM sql_entries WHERE entity_id = ? AND doc_no = ? AND doc_date = ? AND amount = ?",
                                     (eid, r["doc_no"], r["date"], r["amount"])).fetchone())
        r["label"] = sqlimport.doc_label(r["doc_type"], r["kind"])  # "Supplier invoice", "Customer invoice", "Journal"
        _note_linked(r, linked)
    if header_row >= 0:
        headers = [str(h) if h is not None else "" for h in rows_[header_row]]
    else:  # pasted without headings: label each column by an example value
        sample = next(r for r in rows_ if sum(1 for x in r if str(x or "").strip()) >= 3)
        headers = [f"Column {i + 1}: {str(v)[:25]}" for i, v in enumerate(sample)]
    cands = sqlimport.candidates(c, eid, sqlimport.months_of(recs), [r["payment_id"] for r in recs if r["payment_id"]])
    ent_now = entity(c, eid)
    # The signed-off months of the bank reconciliation a row new here falls in (said beforehand; nothing is un-signed).
    signed = ledger.listing_months(c, ent_now, recs)[1] if ent_now["uses_sql"] else []
    _preview_made[token] = {r["id"]: (r["payee_id"], r["month"]) for r in c.execute(
        "SELECT id, payee_id, month FROM payments WHERE id > ?", (top,))}
    c.rollback()
    fetched = _pending_fetch.get(token)
    return jsonify({"token": token, "entity_id": eid, "filename": filename, "header_row": header_row, "headers": headers,
                    "mapping": mapping, "fields": sqlimport.ALL_FIELDS, "records": recs, "candidates": cands,
                    "signed_off": signed, **({"fetch": fetched["review"]} if fetched else {}),
                    **({"myinvois": _myinvois_preview(fetched["myinvois"])} if fetched and fetched.get("myinvois") else {}),
                    **({"ledger": ledger.preview(c, eid, fetched["gl"], [r["doc_no"] for r in recs if r["kind"] == "journal"])}
                       if fetched and fetched["gl"] else {})})


@app.post("/api/sql/take-company")
def sql_take_company():
    """The owner's Take it for click on Fetch's list: an export whose printed company matches no company in Setup is
    this company's. The printed name is kept with the company (sqlfetch.take_for), so Fetch takes such exports from
    now on; nothing is imported until the owner fetches and imports again."""
    b = request.get_json() or {}
    c = con()
    try:
        added = sqlfetch.take_for(c, b.get("entity_id"), b.get("company"))
    except sqlfetch.FetchError as ex:
        return err(str(ex))
    c.commit()
    return jsonify({"ok": True, "added": added})


def _myinvois_preview(copies):
    """What the fetch preview says of the MyInvois copies it read, beside the review's counts for each file."""
    return {"files": [{"name": m["name"], "rows": len(m["rep"]["rows"])} for m in copies]}


def _keep_myinvois(c, e, imp, copies):
    """Keeps the MyInvois copies a fetch read, oldest saved first so the newest has the last word: each file as an SQL
    export of the company, its e-Invoices by UUID, then the links to SQL's documents. Returns {files: [{name, rows, new,
    changed, unchanged, older}], notes: [one sentence per SQL document filled in or left as it was]}."""
    files = []
    for m in sorted(copies, key=lambda m: (m["saved"], m["name"])):
        did = store(c, entity=e, month=m["month"], folder="_SQL exports", doc_type="sqlexport", filename=m["name"], data=m["data"])
        kept = myinvois.keep(c, e, imp, did, m["rep"], m["saved"])
        files.append({"name": m["name"], **kept})
        db.log(c, myinvois.log_line(e, m["name"], kept))
    notes = myinvois.link(c, e["id"])
    for n in notes:
        db.log(c, f"MyInvois for {e['code']}: {n}")
    return {"files": files, "notes": notes}


def _journal_header(c, eid, dockey):
    """The journal (its latest pasted row) that has this SQL document key, or None while its header isn't imported."""
    return ledger.journal_header(c, eid, dockey)


def _journal_text(c, mine, name, head, acct):
    """One sentence on what these lines of a journal do, in words for the person pasting: what they move on the bank
    account, and whether that counts in the bank reconciliation now or once the journal itself is pasted."""
    code = recon.bank_gl_code(c, acct) if acct else None
    net = round(sum(l["dr"] - l["cr"] for l in mine if code and l["code"] == code.strip().upper()), 2)
    if not code:
        text = f"Journal lines for {name}: Set the bank account's GL code in Setup. The lines are kept, and count once it is set."
    elif abs(net) < recon.TOL:
        on = sum(1 for l in mine if l["code"] == code.strip().upper())
        text = (f"Journal lines for {name}: none of the {len(mine)} lines is on the bank account {code}, so it moves no money. The lines are kept."
                if not on else f"Journal lines for {name}: its {on} lines on the bank account {code} net to nothing, so it moves no money. The lines are kept.")
    else:
        text = (f"Journal lines for {name}: bank account {code} {'+' if net > 0 else '-'}{abs(net):,.2f} "
                f"({'money in' if net > 0 else 'money out'}). "
                + ("Counts in the bank reconciliation once applied." if head
                   else "The journal itself isn't imported yet: the lines are kept and will count once the journal is pasted."))
    if head and head["payment_id"]:
        text += " It is linked to a payment, which keeps the amount it has: check that payment."
    return text


def _journal_notes(c, eid, lines):
    """What pasting these journal lines does, one sentence per journal."""
    acct = recon.cash_book_account(c, eid)
    notes = []
    for key in dict.fromkeys(l["dockey"] for l in lines):
        mine = [l for l in lines if l["dockey"] == key]
        head = _journal_header(c, eid, key)
        name = head["doc_no"] if head else f"journal key {key}"
        notes.append({"dockey": key, "doc_no": head["doc_no"] if head else None, "lines": len(mine),
                      "text": _journal_text(c, mine, name, head, acct)})
    return {"lines": len(lines), "notes": notes}


def _text_totals(lines):
    dr, cr = round(sum(l["dr"] for l in lines), 2), round(sum(l["cr"] for l in lines), 2)
    return dr, cr, abs(dr - cr) < 0.005


def _text_lines_preview(c, eid, lines, chosen):
    """The preview of journal lines pasted as plain text, which carry no document key. It offers the journals they could
    belong to (the latest paste of each journal that has a document key, those with the lines' total first), preselects
    the one journal with that total when there is only one, and gives the note for the journal chosen."""
    dr, cr, balanced = _text_totals(lines)
    out = {"lines": len(lines), "text_form": True, "total": dr, "balanced": balanced, "options": [], "chosen": None,
           "notes": [], "message": ""}
    if not balanced:
        out["message"] = f"These lines don't balance: debits add up to {dr:,.2f} and credits to {cr:,.2f}. They can't be kept."
        return out
    js = rows(c.execute("""SELECT id, doc_no, doc_date, amount FROM sql_entries s WHERE entity_id = ? AND kind = 'journal'
                           AND dockey IS NOT NULL AND dockey <> '' AND NOT EXISTS (SELECT 1 FROM sql_entries t
                           WHERE t.entity_id = s.entity_id AND t.kind = 'journal' AND t.doc_no = s.doc_no
                           AND (t.import_id > s.import_id OR (t.import_id = s.import_id AND t.id > s.id)))
                           ORDER BY doc_date DESC, id DESC LIMIT 300""", (eid,)))
    for j in js:
        j["match"] = abs(j["amount"] - dr) < 0.005
    out["options"] = sorted(js, key=lambda j: not j["match"])
    hits = [j for j in js if j["match"]]
    try:
        chosen = int(chosen) if chosen not in (None, "") else None
    except (TypeError, ValueError):
        chosen = None
    if chosen is None and len(hits) == 1:
        chosen = hits[0]["id"]
        out["message"] = f"Only {hits[0]['doc_no']} has a total of {dr:,.2f}, so it is chosen. Change it if these lines are from another journal."
    elif chosen is None:
        out["message"] = (f"{len(hits)} journals have a total of {dr:,.2f}: choose the one these lines are from." if hits
                          else f"No imported journal has a total of {dr:,.2f}: choose the journal these lines are from.")
    head = c.execute("SELECT * FROM sql_entries WHERE id = ? AND entity_id = ?", (chosen, eid)).fetchone() if chosen else None
    if head:
        out["chosen"] = head["id"]
        text = _journal_text(c, lines, head["doc_no"], head, recon.cash_book_account(c, eid))
        if abs(head["amount"] - dr) >= 0.005:
            text += f" These lines add up to {dr:,.2f}, but {head['doc_no']} is {head['amount']:,.2f}: choose the journal they come from."
        out["notes"] = [{"dockey": head["dockey"], "doc_no": head["doc_no"], "lines": len(lines), "text": text}]
    return out


def _apply_journal_lines(c, eid, filename, data, lines):
    """Keeps the pasted journal lines: the file as a document, as a listing is, and the lines by the journal's document
    key. Lines pasted again for a journal replace its earlier ones. The import's entries are the lines kept. From update
    26 each journal whose header is imported is also kept in the ledger (a 'grid' read of this import): a journal the
    ledger already has with the same lines is only noted as seen, one with other lines becomes its next version. Lines
    whose journal isn't imported yet stay in sql_journal_lines only, and are copied once it is (ledger.copy_pasted)."""
    e = entity(c, eid)
    head = next(filter(None, (_journal_header(c, eid, l["dockey"]) for l in lines)), None)
    did = store(c, entity=e, month=head["doc_date"][:7] if head else f"{datetime.now():%Y-%m}", folder="_SQL exports",
                doc_type="sqlexport", filename=filename, data=data)
    imp = c.execute("INSERT INTO sql_imports (entity_id, filename, document_id, imported_at, entries, linked) VALUES (?, ?, ?, ?, ?, 0)",
                    (eid, filename, did, db.now(), len(lines))).lastrowid
    keys = list(dict.fromkeys(l["dockey"] for l in lines))
    for key in keys:
        c.execute("DELETE FROM sql_journal_lines WHERE entity_id = ? AND dockey = ?", (eid, key))
    for l in lines:
        c.execute("""INSERT INTO sql_journal_lines (entity_id, dockey, import_id, dtlkey, seq, code, description, project, dr, cr)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                  (eid, l["dockey"], imp, l["dtlkey"], l["seq"], l["code"], l["description"], l["project"], l["dr"], l["cr"]))
    if ledger.ready(c):
        batch = None
        for key in keys:
            jh = ledger.current_header(c, eid, key)  # not under a key the latest listing of its number no longer has
            if not jh:
                continue
            if batch is None:
                batch = ledger.new_batch(c, eid, origin="sql", report="grid", sql_import_id=imp, document_id=did, file_name=filename)
            mine = sorted((l for l in lines if l["dockey"] == key), key=lambda l: (l["seq"] is None, l["seq"] or 0))
            ledger.put_document(c, eid, batch, {
                "doc_no": jh["doc_no"], "doc_date": jh["doc_date"], "book": "general", "book_label": None,
                "lines": [{"code": l["code"], "description": l["description"], "project": l["project"],
                           "dr_sen": ledger.sen(l["dr"]), "cr_sen": ledger.sen(l["cr"])} for l in mine]})
    names = ", ".join((_journal_header(c, eid, k) or {"doc_no": f"key {k}"})["doc_no"] for k in keys)
    db.log(c, f"Imported SQL journal lines '{filename}' for {e['code']}: {len(lines)} lines kept for {names}")
    c.commit()
    return len(lines)


def _payment_now(c, eid, made, pid):
    """The payment a link picked in a preview means now. One the preview set up only for its suggestions (made: id ->
    payee and month) is found again by payee and month, as setting the month up again may number it differently;
    one removed since is no longer linked."""
    if pid and int(pid) in made:
        hit = c.execute("SELECT id FROM payments WHERE payee_id = ? AND month = ? ORDER BY id", made[int(pid)]).fetchone()
    else:
        hit = c.execute("SELECT id FROM payments WHERE id = ? AND entity_id = ?", (pid, eid)).fetchone() if pid else None
    return hit["id"] if hit else None


def _note_linked(r, linked):
    """Notes the payment that already holds this voucher number with other details: the voucher was changed in SQL."""
    other = linked.get(r["doc_no"].upper())
    if other and not r.get("exists"):
        r["linked_to"], r["linked_amount"] = other["description"], other["amount"]


@app.post("/api/sql/apply")
def sql_apply():
    b = request.get_json()
    c = con()
    pending = _pending_sql.get(b["token"])
    lines = sqlimport.journal_lines(pending[2]) if pending else None
    text_lines = None if lines or not pending else sqlimport.text_journal_lines(pending[2])
    if text_lines:
        dr, cr, balanced = _text_totals(text_lines)
        if not balanced:
            return err(f"These lines don't balance: debits add up to {dr:,.2f} and credits to {cr:,.2f}. They can't be kept.")
        try:
            jid = int(b.get("journal_id"))
        except (TypeError, ValueError):
            return err("Choose the journal these lines are from.")
        head = c.execute("SELECT * FROM sql_entries WHERE id = ? AND kind = 'journal'", (jid,)).fetchone()
        if not head or head["entity_id"] != pending[0]:
            return err("That isn't one of this company's journals. Choose the journal these lines are from.")
        if not head["dockey"]:
            return err("Paste the journal list again so its document key is recorded, then paste the lines.")
        if abs(head["amount"] - dr) >= 0.005:
            return err(f"These lines add up to {dr:,.2f}, but {head['doc_no']} is {head['amount']:,.2f}: choose the journal they come from.")
        kept = _apply_journal_lines(c, pending[0], pending[1], pending[2], [{**l, "dockey": head["dockey"]} for l in text_lines])
        _pending_sql.pop(b["token"], None)
        return jsonify({"added": kept, "linked": 0, "skipped": 0, "bank_lines_matched": 0, "journal_lines": kept})
    if lines:
        kept = _apply_journal_lines(c, pending[0], pending[1], pending[2], lines)
        _pending_sql.pop(b["token"], None)
        return jsonify({"added": kept, "linked": 0, "skipped": 0, "bank_lines_matched": 0, "journal_lines": kept})
    fetched = _pending_fetch.get(b["token"])
    gl = (fetched or {}).get("gl") or []
    mi = (fetched or {}).get("myinvois") or []
    if gl and pending and not entity(c, pending[0])["uses_sql"]:
        return err(ledger.NOT_SQL)
    if (gl or mi) and pending and pending[2] == b"":
        # SQL's reports or MyInvois copies only: there is no listing to read, so the import holds no entries, only the
        # reports' account lines and the e-Invoices. It is named after the files read (each kept as a file of its own),
        # not after a table of entries never made.
        eid = pending[0]
        filename = f"{REPORTS_FETCHED} {datetime.now():%Y%m%d-%H%M}: " + ", ".join(g["name"] for g in gl + mi)
        e, recs = entity(c, eid), []
        imp = c.execute("INSERT INTO sql_imports (entity_id, filename, document_id, imported_at, entries, linked) VALUES (?, ?, NULL, ?, 0, 0)",
                        (eid, filename, db.now())).lastrowid
    else:
        try:
            eid, filename, data, rows_, header_row, mapping = _parse_sql(b["token"], b["header_row"], b["mapping"])
            recs = sqlimport.records(rows_, header_row, mapping)
        except sqlimport.SqlImportError as ex:
            return err(str(ex))
        e = entity(c, eid)
        month = max(r["date"] for r in recs)[:7]
        did = store(c, entity=e, month=month, folder="_SQL exports", doc_type="sqlexport", filename=filename, data=data)
        imp = c.execute("INSERT INTO sql_imports (entity_id, filename, document_id, imported_at, entries, linked) VALUES (?, ?, ?, ?, 0, 0)",
                        (eid, filename, did, db.now())).lastrowid
    # The bank reconciliation of signed-off months is worked out before any listing row is added and after the whole
    # import (listings and SQL's reports), so a month a listing moves is reported as one a journal moves is. Nothing is
    # ever un-signed: the change is only said, in the result and the activity log.
    snap = None
    if e["uses_sql"]:
        months = ledger.listing_months(c, e, recs)[0] | (ledger.fetch_months(c, eid, gl) if gl else set())
        snap = ledger.recon_snapshot(c, e, months)
    for m in sqlimport.months_of(recs):
        db.auto_open(c, eid, m)
    made = _preview_made.get(b["token"], {})
    links = {int(k): _payment_now(c, eid, made, v) for k, v in (b.get("links") or {}).items()}
    # A customer invoice links only to money in: the receipt it is for. Its checklist item (task_id) is kept as well.
    money_in = {x[0] for x in c.execute("SELECT id FROM payments WHERE entity_id = ? AND direction = 'in'", (eid,))}
    sqlimport.propose(c, eid, recs)  # for the checklist task of journals and invoices
    added = linked = skipped = revived = 0
    touched, held = set(), []  # held: entries a lock kept from linking to their payment
    filed = {}  # {month: payments of that filed month a voucher wasn't linked to} (batch 7 A2)
    einv_ready = myinvois.ready(c)
    can_supersede = sqlimport.supersede_ready(c)
    for r in recs:
        pid = links.get(r["row"]) if r["kind"] == "payment" else None
        if sqlimport.receipt_invoice(r) and links.get(r["row"]) in money_in:
            pid = links[r["row"]]
        status = r["kind"] if r["kind"] != "payment" else ("linked" if pid else "unlinked")
        cur = c.execute(
            """INSERT OR IGNORE INTO sql_entries (import_id, entity_id, doc_no, doc_date, description, payee, amount, direction,
               einvoice, doc_type, kind, einvoice_status, einvoice_link, task_id, payment_id, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (imp, eid, r["doc_no"], r["date"], r["description"], r["payee"], r["amount"], r.get("direction"),
             r.get("einvoice") or None, r["doc_type"], r["kind"], r.get("einvoice_status") or None,
             r.get("einvoice_link") or None, r.get("task_id"), pid, status))
        einv_was = None if cur.rowcount or not einv_ready else c.execute(
            "SELECT einvoice, einvoice_status FROM sql_entries WHERE entity_id = ? AND doc_no = ? AND doc_date = ? AND amount = ?",
            (eid, r["doc_no"], r["date"], r["amount"])).fetchone()
        if not cur.rowcount:
            # Already imported from another listing (e.g. the cash book and the PV listing both hold PV2601-001):
            # fill in anything the earlier listing lacked, and an e-Invoice validated since.
            # A document first read without its type (e.g. a customer invoice) is reclassified while still unlinked.
            st = r.get("einvoice_status") or None
            if einv_ready and r.get("einvoice"):
                # A UUID MyInvois filled in that SQL's grid now gives differently: SQL's UUID is taken with its own status,
                # so a status is never put on a UUID it wasn't given for.
                c.execute("""UPDATE sql_entries SET einvoice = ?, einvoice_status = ?
                             WHERE entity_id = ? AND doc_no = ? AND doc_date = ? AND amount = ?
                               AND einvoice_from = 'myinvois' AND einvoice IS NOT NULL AND einvoice <> ?""",
                          (r["einvoice"], st, eid, r["doc_no"], r["date"], r["amount"], r["einvoice"]))
            c.execute(
                """UPDATE sql_entries SET einvoice = COALESCE(einvoice, ?),
                   einvoice_status = CASE WHEN ? LIKE 'Validated%' THEN ? ELSE COALESCE(einvoice_status, ?) END,
                   einvoice_link = COALESCE(einvoice_link, ?), task_id = COALESCE(task_id, ?),
                   doc_type = CASE WHEN status = 'unlinked' THEN ? ELSE doc_type END,
                   kind = CASE WHEN status = 'unlinked' THEN ? ELSE kind END,
                   status = CASE WHEN status = 'unlinked' AND ? != 'payment' THEN ? ELSE status END
                   WHERE entity_id = ? AND doc_no = ? AND doc_date = ? AND amount = ?""",
                (r.get("einvoice") or None, st, st, st, r.get("einvoice_link") or None,
                 r.get("task_id"), r["doc_type"], r["kind"], r["kind"], r["kind"], eid, r["doc_no"], r["date"], r["amount"]))
        if einv_ready and (r.get("einvoice") or r.get("einvoice_status")):
            # From update 33: when SQL said what this e-Invoice is, so an older MyInvois copy doesn't overwrite it.
            if cur.rowcount:
                c.execute("UPDATE sql_entries SET einvoice_as_at = ? WHERE id = ?", (db.now(), cur.lastrowid))
            elif einv_was is not None:
                now_ = c.execute("SELECT einvoice, einvoice_status FROM sql_entries WHERE entity_id = ? AND doc_no = ? AND doc_date = ? AND amount = ?",
                                 (eid, r["doc_no"], r["date"], r["amount"])).fetchone()
                if tuple(now_) != tuple(einv_was):
                    c.execute("""UPDATE sql_entries SET einvoice_as_at = ?, einvoice_from = NULL
                                 WHERE entity_id = ? AND doc_no = ? AND doc_date = ? AND amount = ?""",
                              (db.now(), eid, r["doc_no"], r["date"], r["amount"]))
        extra = {f: r.get(f) or None for f in partybook.SQL_EXTRA}
        if any(extra.values()) and partybook.ready(c):  # kept from update 22; a later listing fills what an earlier lacked
            c.execute(f"""UPDATE sql_entries SET {', '.join(f'{f} = COALESCE({f}, ?)' for f in extra)}
                          WHERE entity_id = ? AND doc_no = ? AND doc_date = ? AND amount = ?""",
                      (*extra.values(), eid, r["doc_no"], r["date"], r["amount"]))
        if not cur.rowcount and pid and sqlimport.receipt_invoice(r):
            # An invoice imported before, linked to its receipt now (only while it isn't linked to one).
            hit = c.execute("""UPDATE sql_entries SET payment_id = ? WHERE entity_id = ? AND doc_no = ? AND doc_date = ? AND amount = ?
                               AND payment_id IS NULL""", (pid, eid, r["doc_no"], r["date"], r["amount"]))
            linked += hit.rowcount
            if hit.rowcount:
                db.log(c, f"Linked SQL invoice {r['doc_no']} to receipt: "
                          f"{c.execute('SELECT description FROM payments WHERE id = ?', (pid,)).fetchone()[0]}")
        if not cur.rowcount and r["kind"] == "payment" and can_supersede and sqlimport.revive(c, eid, imp, r, recs):
            revived += 1  # edited back in SQL to a figure it had before: that entry is SQL's again
        if not cur.rowcount:
            skipped += 1
            continue
        added += 1
        if pid and r["kind"] == "invoice":
            linked += 1  # the invoice is the receipt's sales invoice; nothing is added to its SQL ref (that is the OR's)
        elif pid:
            # A payment of a month marked as filed is read only (batch 7 A2): SQL's entry is imported, not linked to it, so
            # its paid date, SQL ref and amount stay as filed; the import says how many per month.
            closed = _filed_month_of(c, e, pid)
            if closed:
                c.execute("UPDATE sql_entries SET payment_id = NULL, status = 'unlinked' WHERE id = ?", (cur.lastrowid,))
                filed.setdefault(closed, set()).add(int(pid))
                db.log(c, f"Imported SQL entry {r['doc_no']} not linked: {db.month_label(closed)} is filed for {e['code']}")
                continue
            # A link that would change a signed-off month's books (the lock) isn't made: the entry is imported not
            # linked, for a person to link once the month is reopened, and the import says so.
            _, why = _held_by_lock(c, lambda: _add_sql_ref(c, pid, r["doc_no"], r["amount"], r.get("einvoice"), r["date"], cur.lastrowid), [pid])
            if why:
                c.execute("UPDATE sql_entries SET payment_id = NULL, status = 'unlinked' WHERE id = ?", (cur.lastrowid,))
                held.append({"doc_no": r["doc_no"], "why": why})
                db.log(c, f"Imported SQL entry {r['doc_no']} not linked: {why}")
                continue
            linked += 1
            touched.add(int(pid))
    c.execute("UPDATE sql_imports SET entries = ?, linked = ? WHERE id = ?", (added, linked, imp))
    # A voucher edited in SQL comes back as a new entry: one whose earlier entry is linked to nothing replaces it (kept,
    # marked superseded); one whose earlier entry is linked waits on the SQL page for the owner to move the link.
    replaced = sqlimport.supersede_unlinked(c, eid) if (added or revived) and can_supersede else []
    # A fetch keeps the listings it read as well as the table made from them: they are the evidence, and their
    # fingerprints are how the next fetch knows these files are done.
    for name, source, source_month in (fetched or {}).get("sources", []):
        store(c, entity=e, month=source_month, folder="_SQL exports", doc_type="sqlexport", filename=name, data=source)
    # SQL's general-ledger reports: their account lines kept and their checks stored, in the same transaction. Journal
    # lines pasted before their journal's header was imported are copied in, now that it may be.
    kept = None
    if gl:
        try:
            kept = ledger.apply_fetch(c, e, imp, gl, before=snap)
        except ledger.LedgerError as ex:
            c.rollback()
            return err(str(ex))
    elif ledger.ready(c):
        ledger.copy_pasted(c, eid)
    # MyInvois copies: their e-Invoices kept and linked. Any other import links again, so a document imported after the
    # copy was read takes its e-Invoice now.
    einv = _keep_myinvois(c, e, imp, mi) if mi else None
    if not mi and myinvois.ready(c):
        for n in myinvois.link(c, eid):
            if "filled in from MyInvois" in n:
                db.log(c, f"MyInvois for {e['code']}: {n}")
    matched = _match_payments(c, eid, touched)
    if recs or not (gl or mi):
        db.log(c, f"Imported SQL export '{filename}' for {e['code']}: {added} entries, {linked} linked, {skipped} already imported, "
                  f"{matched} bank lines matched"
                  + (f" (read from {len(fetched['sources'])} exported files in {fetched['review']['folder']})" if fetched else ""))
    for f in (kept or {}).get("files", []):
        db.log(c, ledger.log_line(e, f))
    changed = (kept or {}).get("recon_changed")
    if changed is None and snap is not None:  # no journal read: the listings alone may have moved a signed-off month
        changed = ledger.recon_changed(snap, ledger.recon_snapshot(c, e, snap))
        if changed:
            db.log(c, f"Imported SQL export '{filename}' for {e['code']}: bank reconciliation changed for signed-off "
                      + ", ".join(x["month"] for x in changed) + " (still signed off; check again)")
    changed_now = sqlimport.changed_linked(c, eid) if (added or revived) and can_supersede else []
    waiting = len(changed_now)
    _sql_events(c, e, recs, added, linked, changed_now)
    c.commit()
    _pending_fetch.pop(b["token"], None)
    _pending_sql.pop(b["token"], None)
    _preview_made.pop(b["token"], None)
    filed = _filed_said(filed, lambda n, m: f"{n} payment{'s' if n > 1 else ''} in filed {m} not linked: reopen the month, then link "
                                            f"{'them' if n > 1 else 'it'} with Link on the SQL page")
    return jsonify({"added": added, "linked": linked, "skipped": skipped, "bank_lines_matched": matched,
                    "recon_changed": changed or [], **({"replaced": replaced} if replaced else {}), **({"held": held} if held else {}),
                    **({"filed": filed} if filed else {}),
                    **({"changed_linked": waiting} if waiting else {}), **({"ledger": kept} if kept else {}), **({"myinvois": einv} if einv else {})})


def _sql_events(c, e, recs, added, linked, changed_now):
    """The notifications of an SQL import: the listing imported, with its counts only (not for SQL's reports or MyInvois
    copies read alone); and each voucher changed in SQL whose earlier entry is linked to a payment, once for its new entry
    however many fetches see it again. No figure of any payment or voucher is in them, and a person's pay or zakat is named by
    its type and month only (events.payment_name)."""
    if recs:
        events.raise_(c, "sql_listing", e["id"], go={"view": "sql", "entity_id": e["id"], "month": max(r["date"] for r in recs)[:7]},
                      code=e["code"], added=events.counted(added, "entry", "entries"), linked=f"{linked:,}")
    if not changed_now:
        return
    R = rulebook.get(c)
    for x in changed_now:
        p = c.execute("SELECT * FROM payments WHERE id = ?", (x["payment"]["id"],)).fetchone()
        if not p:
            continue
        amount = p["amount"] is None or round(p["amount"], 2) != round(x["new"]["amount"], 2)
        events.raise_(c, "sql_amount" if amount else "sql_changed", e["id"], dedupe=f"sqlchg:{x['new']['id']}",
                      go={"view": "sql", "entity_id": e["id"], "month": (x["new"]["doc_date"] or p["month"])[:7]},
                      payment=events.payment_name(c, R, p), code=e["code"], doc_no=x["doc_no"])


# What an SQL voucher's link replaced on a payment, kept (undo_link) so unlinking it can put exactly that back.
LINK_REPLACES = ("amount", "amount_is_estimate", "planned_amount", "planned_is_estimate", "amount_from_sql")


def _made_from_sql(c, p, leave_out=None):
    """For a payment from before amount_from_sql was kept (it is NULL): True when its amount is still SQL's, as Create
    payment gave it. No recurring payment, the description and date of a voucher linked to it (leaving out the entry
    whose id is leave_out), and the amount the linked vouchers add up to. Or, recurring or not, the total of two or more
    vouchers linked to it: until update 49 a second voucher always replaced the amount with the vouchers' total (SOCSO
    and EIS paid on two vouchers), so an amount equal to such a total is SQL's, or SQL's figure in any case."""
    if p["amount_from_sql"] is not None or p["planned_is_estimate"] is not None:
        return False
    n, total = _voucher_total(c, p["id"], p["direction"], leave_out)
    if total is None or not db.same_amount(p["amount"], total):
        return False
    if n > 1:
        return True
    if p["payee_id"] is not None:
        return False
    return any(p["description"] == (s["description"] or s["payee"] or s["doc_no"]) and p["due_date"] == s["doc_date"]
               for s in c.execute("""SELECT description, payee, doc_no, doc_date FROM sql_entries WHERE payment_id = ?
                                     AND COALESCE(kind, 'payment') = 'payment' AND id IS NOT ?""", (p["id"], leave_out)))


def _sql_may_fill(p):
    """True while SQL's figures may replace payment p's amount: it is blank or an estimate, a link to a voucher or bank
    line put it there (planned_is_estimate), or SQL did (amount_from_sql). A figure a person typed, or one planned as
    fixed, is none of these and is never replaced."""
    return bool(p["amount"] is None or p["amount_is_estimate"] or p["planned_is_estimate"] is not None or p["amount_from_sql"])


def _add_sql_ref(c, pid, doc_no, amount=None, einvoice=None, doc_date=None, entry_id=None):
    p = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
    if _made_from_sql(c, p, leave_out=entry_id):
        c.execute("UPDATE payments SET amount_from_sql = 1 WHERE id = ?", (pid,))
        p = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
    if doc_date and not p["paid_date"]:
        # A payment or receipt voucher is dated the day the money moved; the bank statement can confirm it later.
        c.execute("UPDATE payments SET paid_date = ?, paid_source = 'sql' WHERE id = ?", (doc_date, pid))
    refs = [x.strip() for x in (p["sql_ref"] or "").split(",") if x.strip()]
    if doc_no.upper() not in sqlimport.refs_of(p["sql_ref"]):  # the number may already be typed in the SQL ref box
        refs.append(doc_no)
    c.execute("UPDATE payments SET sql_ref = ? WHERE id = ?", (", ".join(refs), pid))
    # SQL holds the real figure: a blank or estimated amount becomes the total of the vouchers recording it, and so does
    # an amount a link or SQL put there once several vouchers pay it (SOCSO and SKBBK separately). A figure typed in or
    # planned as fixed is never replaced (_sql_may_fill); the payment says when the vouchers don't add up to it
    # (_sql_difference). The figures planned before are kept, so unlinking can put them back, and so is what this voucher
    # replaced, for unlinking it while it is the last voucher to change the amount. An amount that is SQL's already, or
    # just the other vouchers' total, isn't a plan, so what was planned stays unknown.
    n, total = _voucher_total(c, pid, p["direction"])
    total = amount if total is None else total
    if amount is not None and _sql_may_fill(p) and (p["amount"] is None or p["amount_is_estimate"] or n > 1) and total > 0:
        undo = json.dumps({"entry": entry_id, **{k: p[k] for k in LINK_REPLACES}})
        others = _voucher_total(c, pid, p["direction"], leave_out=entry_id)[1]
        plan = int(not p["amount_from_sql"] and (others is None or not db.same_amount(p["amount"], others)))
        c.execute(
            """UPDATE payments SET planned_amount = CASE WHEN planned_is_estimate IS NULL AND ? THEN amount ELSE planned_amount END,
               planned_is_estimate = CASE WHEN planned_is_estimate IS NULL AND ? THEN amount_is_estimate ELSE planned_is_estimate END,
               amount = ?, amount_is_estimate = 0, amount_from_sql = 1, undo_link = ? WHERE id = ?""", (plan, plan, total, undo, pid))
    if einvoice and not p["einvoice_ref"]:
        c.execute("UPDATE payments SET einvoice_ref = ? WHERE id = ?", (einvoice, pid))


def _voucher_total(c, pid, direction, leave_out=None):
    """(how many SQL payment vouchers are linked, what they add up to), leaving out the entry whose id is leave_out. A
    voucher changed in SQL counts once, at its latest figure, and money coming back (a refund receipt) is taken off."""
    n, total = c.execute(
        """SELECT (SELECT COUNT(*) FROM sql_entries WHERE payment_id = ? AND COALESCE(kind, 'payment') = 'payment' AND id IS NOT ?),
                  SUM(CASE WHEN direction IS NOT NULL AND direction != ? THEN -amount ELSE amount END)
           FROM sql_entries WHERE id IN (SELECT MAX(id) FROM sql_entries WHERE payment_id = ? AND COALESCE(kind, 'payment') = 'payment'
                                         AND id IS NOT ? GROUP BY doc_no)""", (pid, leave_out, direction, pid, leave_out)).fetchone()
    return n, (None if total is None else round(total, 2))


def _after_unlink(c, pid, entry=None):
    """A bank line, or an SQL voucher (entry, its id), was taken off the payment. When that voucher was the last one to
    change the amount, the amount goes back to exactly what it replaced. Otherwise it goes back to the vouchers still
    linked, or else to the figure planned before links replaced it (when known) and any bank lines left; the same rule
    as linking applies: one voucher alone doesn't replace a firm amount, and a figure typed in or planned as fixed is
    never replaced (_sql_may_fill). A paid date that came from the bank or SQL
    stays only while a linked line or voucher still shows it; one typed in stays."""
    p = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
    n, total = _voucher_total(c, pid, p["direction"])
    voucher = entry is not None
    undo = json.loads(p["undo_link"] or "{}")
    if voucher:  # what the last voucher replaced no longer holds once any voucher is unlinked
        c.execute("UPDATE payments SET undo_link = NULL WHERE id = ?", (pid,))
    firm = p["planned_is_estimate"] == 0 and p["planned_amount"] is not None  # replaced only because of a 2nd voucher
    if voucher and undo.get("entry") == entry:
        kept = [k for k in LINK_REPLACES if k in undo]  # (a link made before amount_from_sql was kept has no word of it)
        c.execute(f"UPDATE payments SET {', '.join(k + ' = ?' for k in kept)} WHERE id = ?", (*(undo[k] for k in kept), pid))
        if not n:
            statements.take_line_total(c, pid)
    elif voucher and _sql_may_fill(p) and (n > 1 or (n == 1 and not firm)) and total and total > 0:
        c.execute("UPDATE payments SET amount = ?, amount_is_estimate = 0, amount_from_sql = 1 WHERE id = ?", (total, pid))
    elif not n or (voucher and n == 1):
        if p["planned_is_estimate"] is not None:
            c.execute("""UPDATE payments SET amount = planned_amount, amount_is_estimate = planned_is_estimate,
                         planned_amount = NULL, planned_is_estimate = NULL, amount_from_sql = 0 WHERE id = ?""", (pid,))
        statements.take_line_total(c, pid)
    if p["paid_source"] not in ("bank", "sql"):
        return
    lines = statements.paying_dates(c, pid)
    vouchers = [r[0] for r in c.execute(
        "SELECT doc_date FROM sql_entries WHERE payment_id = ? AND COALESCE(kind, 'payment') IN ('payment', 'journal')", (pid,))]
    if p["paid_date"] in (lines if p["paid_source"] == "bank" else vouchers):
        return
    paid, source = (max(lines), "bank") if lines else (min(vouchers), "sql") if vouchers else (None, None)
    c.execute("UPDATE payments SET paid_date = ?, paid_source = ? WHERE id = ?", (paid, source, pid))


def _guess_category(text, c=None):
    """The payment type an SQL voucher's description suggests: the first of Setup's guesses (checklistbook; the code's
    own without a connection) with a word anywhere in it, in capitals (checklistbook's guess_match); else other."""
    book = checklistbook.get(c) if c is not None else checklistbook.FROZEN
    found = book.guess_match(text)
    return book.guess[found[0]][1] if found else "other"


def _voucher_type(c, description, chosen=None):
    """The payment type a money-out SQL voucher is added with: the one chosen, else the guess from its description; kept
    only while that type is in use and money out, else Other payment (valid_cat)."""
    return valid_cat(c, chosen or _guess_category(description, c), "out")


SQL_LINKED_SHOWN, SQL_DOCS_SHOWN = 300, 200  # the newest linked entries and journals/invoices the SQL page shows at first
SQL_SHOW_MAX = 100000


def _shown(name, default):
    """How many rows a list of the SQL page asks for (Show more raises it), at least the default."""
    try:
        return max(default, min(int(request.args.get(name) or default), SQL_SHOW_MAX))
    except ValueError:
        return default


def _sql_linked(c, eid, limit=None):
    """The SQL entries linked to payments, newest first (at most limit), each with its payment's description and month."""
    return rows(c.execute(
        """SELECT s.*, p.description AS payment_desc, p.month AS payment_month FROM sql_entries s JOIN payments p ON p.id = s.payment_id
           WHERE s.entity_id = ? ORDER BY s.doc_date DESC, s.id DESC""" + (" LIMIT ?" if limit else ""), (eid, limit) if limit else (eid,)))


def _sql_text(x):
    """The words the SQL page's search finds an entry by (its sqlText, the same pieces), in lower case."""
    a = x.get("amount")
    amt = ""
    if a is not None:
        v = abs(float(a))
        amt = f"{v:.2f} {v:,.2f}" + (f" -{v:.2f} -{v:,.2f} \u2212{v:.2f} \u2212{v:,.2f}" if a < 0 else f" +{v:.2f} +{v:,.2f}" if a > 0 else "")
    d = x.get("doc_date") or ""
    nice = f"{int(d[8:10])} {calendar.month_abbr[int(d[5:7])]} {d[:4]}" if len(d) >= 10 else ""
    parts = [x.get("doc_no"), nice, d, x.get("description"), x.get("payee"), x.get("code"), x.get("cheque_no"), x.get("payment_method"),
             amt, "money in" if x.get("direction") == "in" else "", x.get("payment_desc"),
             db.month_label(x["payment_month"]) if x.get("payment_month") else "", "e-invoice" if x.get("einvoice") else ""]
    return " ".join(str(p) for p in parts if p not in (None, "")).lower()


@app.get("/api/sql/entries/find")
def sql_entries_find():
    """The SQL page's search over every entry linked to a payment, not only the newest shown (review R10): each word typed
    must be in the entry's words, in any order. At most SQL_LINKED_SHOWN rows, newest first, with how many were found
    and their account lines. Reads only."""
    c = con()
    eid = request.args["entity"]
    words = (request.args.get("q") or "").lower().split()
    if not words:
        return jsonify({"q": "", "linked": [], "found": 0, "lines": {}})
    every = _sql_linked(c, eid)
    _journal_moves(c, eid, every, as_amount=True)
    hits = [x for x in every if all(w in _sql_text(x) for w in words)]
    out = hits[:SQL_LINKED_SHOWN]
    return jsonify({"q": request.args.get("q"), "linked": out, "found": len(hits),
                    "lines": ledger.entry_lines(c, int(eid), out)})


@app.get("/api/sql/entries")
def sql_entries():
    c = con()
    eid = request.args["entity"]
    show_linked, show_docs = _shown("show_linked", SQL_LINKED_SHOWN), _shown("show_docs", SQL_DOCS_SHOWN)
    imports = rows(c.execute("SELECT * FROM sql_imports WHERE entity_id = ? ORDER BY id DESC LIMIT 20", (eid,)))
    e = entity(c, eid)
    # Entries of months before the first month tracked are kept in the books mirror but not asked about: they are
    # listed apart (before_tracking), read-only, and nothing offers to link them or counts them as to do.
    unlinked, before = [], []
    for u in rows(c.execute("SELECT * FROM sql_entries WHERE entity_id = ? AND status = 'unlinked' ORDER BY doc_date", (eid,))):
        (before if db.entry_before_tracking(e, u["description"], u["doc_date"]) else unlinked).append(u)
    linked, corrections = sqlimport.linked_vouchers(c, eid), sqlimport.corrections(c, eid)
    for u in unlinked:
        _note_linked(u, linked)
        u["correction"] = u["id"] in corrections
    other = _taken_back(c, rows(c.execute(
        """SELECT s.*, t.title AS task_title, t.month AS task_month, p.description AS payment_desc
           FROM sql_entries s LEFT JOIN tasks t ON t.id = s.task_id LEFT JOIN payments p ON p.id = s.payment_id
           WHERE s.entity_id = ? AND s.kind IN ('journal', 'invoice') AND s.status <> 'ignored'
           ORDER BY s.doc_date DESC LIMIT ?""", (eid, show_docs))))
    on_payments = _sql_linked(c, eid, show_linked)
    # Only the newest are listed (review R10): the page says how many of how many, and its search asks the server
    # (/api/sql/entries/find) for the linked ones not shown.
    totals = {"linked": c.execute("SELECT COUNT(*) FROM sql_entries s JOIN payments p ON p.id = s.payment_id WHERE s.entity_id = ?",
                                  (eid,)).fetchone()[0],
              "documents": c.execute("""SELECT COUNT(*) FROM sql_entries WHERE entity_id = ? AND kind IN ('journal', 'invoice')
                                        AND status <> 'ignored'""", (eid,)).fetchone()[0]}
    for x in other:  # a journal pasted again after a change in SQL is a new row: say when its number is already linked
        x["before_tracking"] = db.entry_before_tracking(e, x["description"], x["doc_date"])
        x["label"] = sqlimport.doc_label(x["doc_type"], x["kind"])  # a supplier's invoice named as one
        if x["kind"] == "journal" and not x["payment_id"]:
            _note_linked(x, linked)
    _journal_moves(c, eid, other)
    _journal_moves(c, eid, on_payments, as_amount=True)
    # A journal that moves the bank is linked like a voucher, so the months of its payments are offered as well (not
    # for one before the first month tracked, which is offered nothing).
    months = sorted({u["doc_date"][:7] for u in unlinked} | {x["doc_date"][:7] for x in other
                                                            if x["kind"] == "journal" and x["bank_move"] and not x["payment_id"]
                                                            and not x["before_tracking"]})
    cands = sqlimport.candidates(c, eid, sqlimport.months_of([{"date": m + "-01"} for m in months])) if months else []
    einv = _taken_back(c, rows(c.execute(
        """SELECT id, entity_id, doc_no, doc_date, description, payee, amount, einvoice, einvoice_status, einvoice_link, kind,
           payment_id, doc_type, direction FROM sql_entries WHERE entity_id = ? AND (einvoice IS NOT NULL OR einvoice_status IS NOT NULL)
           ORDER BY doc_date DESC LIMIT 200""", (eid,))))
    mi = myinvois.view(c, e)  # what LHDN says of each e-Invoice, from the MyInvois copies read (None below update 33)
    for x in einv:
        x["myinvois"] = (mi or {}).get("by_entry", {}).get(x["id"])
    # Which documents have an invoice to print (a customer invoice, or a voucher with a self-billed e-Invoice)
    printing = invoicepdf.ready(c)
    for x in other + einv:
        x["print_kind"] = invoicepdf.kind_of(c, x) if printing and x.get("kind") in ("invoice", "payment", None) else None
    if mi and printing:
        for r in mi["rows"]:
            r["print_entry"] = r["entry_id"] if r["direction"] == "self_billed" and r["entry_id"] else None
    ignored = rows(c.execute("SELECT * FROM sql_entries WHERE entity_id = ? AND status = 'ignored' ORDER BY doc_date DESC", (eid,)))
    # The account lines SQL's journals gave for each entry, checked now against the chart and the listing.
    me = int(eid)
    lines = ledger.entry_lines(c, me, list({x["id"]: x for x in unlinked + before + other + on_payments + ignored}.values()))
    counts = ledger.import_lines(c, me)
    for i in imports:
        i["lines"] = counts.get(i["id"], 0)
    # Documents and entries dated before the first month tracked are never asked about: only counted, in one line.
    since = f"{e['first_month']}-01" if e["first_month"] else None
    orphans = ledger.orphans(c, me, since) if ledger.ready(c) else {"no_listing": [], "own_lines": [], "not_in_journal": [],
                                                                    "before_tracking": 0}
    # Vouchers edited in SQL whose earlier entry is linked: for the owner to move the link (never done on its own). The
    # entries a later one replaced are listed apart, read-only.
    changed = sqlimport.changed_linked(c, me)
    for x in changed:
        x["payment"]["month_label"] = db.month_label(x["payment"]["month"]) if x["payment"]["month"] else ""
    replaced = rows(c.execute(
        """SELECT o.*, n.amount AS new_amount, n.doc_date AS new_date FROM sql_entries o JOIN sql_entries n ON n.id = o.superseded_by
           WHERE o.entity_id = ? AND o.status = 'superseded' ORDER BY o.superseded_at DESC, o.id DESC LIMIT 200""", (me,))) \
        if sqlimport.supersede_ready(c) else []
    # The trial balance's stored differences say "possibly out of date" when a journal read after it changed documents in
    # its dates, as the Books page does (books.read_stale).
    reads = ledger.latest_reads(c, me)
    if reads.get("trial_balance"):
        reads["trial_balance"]["stale"] = books.read_stale(c, me, reads["trial_balance"]["id"])
    return jsonify({"imports": imports, "unlinked": unlinked, "before_tracking": before, "first_month": e["first_month"],
                    "changed": changed, "superseded": replaced,
                    "candidates": cands, "documents": other, "einvoices": einv,
                    "myinvois": {k: v for k, v in mi.items() if k != "by_entry"} if mi else None,
                    "linked": on_payments, "ignored": ignored, "lines": lines, "totals": totals,
                    "ledger": {"reads": reads, "orphans": orphans},
                    "invoice_print": {"missing": invoicepdf.missing_settings(c, e), "months": invoicepdf.print_months(c, me),
                                      "fonts": invoicepdf.font_notes(), "too_long": invoicepdf.setup_cuts(c, e)}
                    if printing else None})


@app.get("/api/ledger/doc")
def ledger_doc():
    """One SQL document's account lines, every version kept, with the checks on the current one. Read-only."""
    c = con()
    if not ledger.ready(c):
        return err("The records need update 26 to show account lines. Restart the app.")
    eid = int(request.args["entity"])
    view = ledger.doc_view(c, eid, request.args.get("doc_no") or "")
    if not view["versions"]:
        return err("SQL's Journal of Transaction hasn't given the lines of this document yet.", 404)
    return jsonify({**view, "bank_codes": sorted(ledger.bank_codes(c, eid))})  # so the page can mark the bank's lines


BOOKS_YEARS = (1900, 2999)  # the years a Books date may be in; far earlier or later dates can't be worked with


def _books_year_ok(d):
    return BOOKS_YEARS[0] <= int(d[:4]) <= BOOKS_YEARS[1]


def _books_period(c, eid, tb=False):
    """(from, to) of a Books request: the dates given, else the current financial year to date (tb: the trial balance,
    from the first opening kept when that is later, books.tb_default_from). Raises ValueError with a sentence when a date
    given can't be read."""
    out = []
    for k in ("from", "to"):
        v = (request.args.get(k) or "").strip()
        if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ValueError(f"The {k} date isn't a date (use YYYY-MM-DD).")
        try:
            out.append(date.fromisoformat(v).isoformat() if v else None)
        except ValueError:
            raise ValueError(f"The {k} date isn't a date (use YYYY-MM-DD).") from None
        if v and not _books_year_ok(v):
            raise ValueError(f"The {k} date is out of range: use a date from {BOOKS_YEARS[0]} to {BOOKS_YEARS[1]}.")
    d_from, d_to = out
    d_to = d_to or books.default_to(c, eid)  # the last day SQL's reports kept reach, never after today
    d_from = d_from or (books.tb_default_from if tb else books.year_start)(c, eid, d_to)
    if d_from > d_to:
        raise ValueError("The From date is after the To date.")
    return d_from, d_to


@app.get("/api/books/ledger")
def books_ledger():
    """The general ledger of one account (account=) or every account, for a period, from the openings SQL printed and
    the account lines kept. Read-only."""
    c = con()
    eid = entity(c, id_from(request.args.get("entity") or ""))["id"]
    try:
        d_from, d_to = _books_period(c, eid)
    except ValueError as ex:
        return err(str(ex))
    account = (request.args.get("account") or "").strip().upper() or None
    return jsonify({**books.ledger_report(c, eid, account, d_from, d_to), "account": account,
                    "choices": books.account_choices(c, eid), "has_books": books.has_books(c, eid)})


@app.get("/api/books/trial-balance")
def books_trial_balance():
    """The trial balance for a period, with its check against SQL's own trial balance as at the same day. Read-only."""
    c = con()
    eid = entity(c, id_from(request.args.get("entity") or ""))["id"]
    try:
        d_from, d_to = _books_period(c, eid, tb=True)
    except ValueError as ex:
        return err(str(ex))
    rollup = (request.args.get("rollup") or "") in ("1", "true", "yes")
    return jsonify({**books.trial_balance(c, eid, d_from, d_to, rollup=rollup),
                    "check": books.check_against_sql(c, eid, d_from, d_to), "has_books": books.has_books(c, eid)})


@app.get("/api/books/profit-and-loss")
def books_profit_and_loss():
    """The profit and loss account for a period (default: this financial year to date), one column or one per month
    (columns=month), with the same period a year before when the books cover it. Read-only."""
    c = con()
    eid = entity(c, id_from(request.args.get("entity") or ""))["id"]
    try:
        d_from, d_to = _books_period(c, eid)
        return jsonify({**finstatements.profit_and_loss(c, eid, d_from, d_to, (request.args.get("columns") or "total").strip()),
                        "has_books": books.has_books(c, eid)})
    except ValueError as ex:
        return err(str(ex))


@app.get("/api/books/balance-sheet")
def books_balance_sheet():
    """The balance sheet as at a day (as_at=, default today), with the end of the previous financial year when the books
    cover it. Read-only."""
    c = con()
    eid = entity(c, id_from(request.args.get("entity") or ""))["id"]
    try:
        as_at = _books_as_at(c, eid)
    except ValueError as ex:
        return err(str(ex))
    return jsonify({**finstatements.balance_sheet(c, eid, as_at), "has_books": books.has_books(c, eid)})


def _books_as_at(c, eid):
    """The balance sheet's as-at day from the request (as_at=), default the last day SQL's reports kept reach; a
    ValueError in a sentence when it can't be read or is out of range."""
    v = (request.args.get("as_at") or "").strip()
    try:
        if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ValueError
        as_at = date.fromisoformat(v).isoformat() if v else books.default_to(c, eid)
    except ValueError:
        raise ValueError("The as-at date isn't a date (use YYYY-MM-DD).") from None
    if not _books_year_ok(as_at):
        raise ValueError(f"The as-at date is out of range: use a date from {BOOKS_YEARS[0]} to {BOOKS_YEARS[1]}.")
    return as_at


@app.get("/api/books/parties")
def books_parties():
    """Customers and suppliers: who owes what for a period (default: this financial year to date), side=customers or
    suppliers (both when empty), with the ageing at the To date and the totals checked against the control accounts in
    the trial balance. view=overdue (side customers: the Overview's Customers overdue) or view=due (side suppliers: its
    Suppliers due) adds what that card counts per code (receivables.view) as at the To date given, else as at today, as the
    card counts (the period's To, with no date given, stays the last day SQL's reports reach). Read-only."""
    c = con()
    eid = entity(c, id_from(request.args.get("entity") or ""))["id"]
    side, which = request.args.get("side"), (request.args.get("view") or "").strip()
    if which and (which, side) not in (("overdue", "customers"), ("due", "suppliers")):
        return err("The overdue view is of customers, the due view of suppliers.")
    try:
        d_from, d_to = _books_period(c, eid)
        # The view is as at the To date given, else today: what the Overview's card counts as at, while the period's To
        # stays the last day SQL's reports reach. Its rows are aged at that same day (review R52), so a row never reads
        # Current where the card counts it older than 30 days.
        as_at = (d_to if (request.args.get("to") or "").strip() else date.today().isoformat()) if which else None
        out = receivables.balances(c, eid, d_from, d_to, side, age_at=as_at)
        out["has_books"] = books.has_books(c, eid)
        if which:
            out["view"] = receivables.view(c, eid, side, as_at, ovcards.SUPPLIERS_AHEAD)
        return jsonify(out)
    except ValueError as ex:
        return err(str(ex))


@app.get("/api/books/party")
def books_party():
    """One customer's or supplier's statement (code=) for a period: every line with its running balance, and the
    invoices still open at the To date with their age. Read-only."""
    c = con()
    eid = entity(c, id_from(request.args.get("entity") or ""))["id"]
    try:
        d_from, d_to = _books_period(c, eid)
        return jsonify(receivables.statement(c, eid, (request.args.get("code") or "").strip(), d_from, d_to))
    except ValueError as ex:
        return err(str(ex))


@app.get("/api/statutory")
def statutory_check():
    """The statutory payables check for a range of payroll months (from= and to=, written 2026-10, or a day in the
    month; default this financial year to date), with the accounts the chart suggests. Read-only."""
    c = con()
    eid = entity(c, id_from(request.args.get("entity") or ""))["id"]
    months = []
    for k in ("from", "to"):
        v = (request.args.get(k) or "").strip()[:7]
        if v and not MONTH.fullmatch(v):
            return err(f"The {k} month isn't a month. Months are written like 2026-10.")
        months.append(v or None)
    if not statutory.ready(c):
        return err("The records need update 29 for the statutory check. Restart the app.")
    return jsonify(statutory.report(c, eid, *months))


# ---------- the payroll workbook check ----------

@app.get("/api/payroll-check")
def payroll_check():
    """The Payroll check page for a company (entity_id=) and payroll month (month=): the month's checks, newest first,
    and the report of one (check=, default the latest). IC numbers are masked in every report. Read-only."""
    c = con()
    e = _entity_arg(c)
    month = month_from(request.args.get("month"))
    chosen = request.args.get("check", type=int)
    out = payrollcheck.view(c, e, month, chosen)
    if not out["ready"]:
        return err("The records need update 38 for the payroll check. Restart the app.")
    if chosen and (not out["chosen"] or out["chosen"]["id"] != chosen):
        return err("There is no such check for this company and month.", 404)
    return jsonify(out)


@app.post("/api/payroll-check")
def payroll_check_upload():
    """Checks the month's payroll workbook (file=, entity_id=, month=) and keeps it: the workbook is filed as the
    month's payroll document (replacing the one an earlier check filed) and the report is kept with the earlier ones.
    A file that can't be checked is refused and nothing is kept; so is a workbook for another month than the page's,
    and any workbook while the month is filed (its payroll document is never replaced then; review R3)."""
    f = request.files.get("file")
    if not f or not f.filename:
        return err("Choose the month's payroll workbook (.xlsx) to check.")
    c = con()
    e = entity(c, id_from(request.form.get("entity_id") or ""))
    month = month_from(request.form.get("month"))
    if not payrollcheck.ready(c):
        return err("The records need update 38 for the payroll check. Restart the app.")
    if db.closed_at(c, e["id"], month):
        return err(f"{db.month_label(month)} is filed for {e['code']}, so its payroll workbook can't be checked again or "
                   "replaced. Reopen it on the Monthly checklist first.")
    data = f.read(payrollcheck.MAX_BYTES + 1)
    try:
        report = payrollcheck.check(data, month, f.filename, payrollcheck.foreign_keys(c, e["id"]),
                                    payrollcheck.allowance_settings(c, e["id"]))
        wb = report.get("workbook_month")
        if wb and wb != month:
            raise payrollcheck.Refused(f"This workbook is for {db.month_label(wb)}, but this is the check for "
                                       f"{db.month_label(month)}, so it wasn't checked or kept. Upload "
                                       f"{db.month_label(month)}'s workbook, or choose {db.month_label(wb)} at the top of the page.")
        cid = payrollcheck.save(c, e, month, f.filename, data, report)
    except ValueError as ex:  # payrollcheck.Refused, or a file type docstore doesn't take
        c.rollback()
        return err(str(ex))
    # The bell's "document uploaded", as for every other upload (review R41): the company, the month and the kind of
    # document only, never the file's name or a pay figure.
    events.raise_(c, "upload", e["id"], go={"view": "payroll", "entity_id": e["id"], "month": month}, what="Payroll workbook",
                  owner=f"Payroll check, {db.month_label(month)}", code=e["code"], where=f"Payroll check for {db.month_label(month)}")
    c.commit()
    out = payrollcheck.view(c, e, month, cid)
    return jsonify(out)


@app.post("/api/payroll-check/foreign")
def payroll_check_foreign():
    """Marks a person on the month's payroll check a foreign worker, or not (entity_id, month, person: the group's person
    key in the latest check, foreign: true or false; review R40). The setting is the company's, for every month checked
    from now on. The month's latest workbook is then checked again with it, as filed (a newer check of the same file),
    unless the month is filed: its check stays as it was."""
    b = _body()
    c = con()
    e = entity(c, id_from(str(b.get("entity_id"))))
    month = month_from(b.get("month"))
    if not payrollcheck.ready(c) or not payrollcheck.staff_ready(c):
        return err("The records need update 53 for the foreign worker setting. Restart the app.")
    last = payrollcheck.latest(c, e["id"], month)
    person = str(b.get("person") or "")
    group = next((g for g in json.loads(last["report"])["groups"] if person and g.get("person") == person), None) if last else None
    if not group:
        return err("That person isn't on the latest payroll check of this month. Show the latest check and try again.")
    on = b.get("foreign") is True
    name = group.get("name") or group["title"]
    if not payrollcheck.set_foreign(c, e, person, name, on):
        c.rollback()
        out = payrollcheck.view(c, e, month)
        out["message"] = f"{name} {'is already' if on else 'is not'} marked a foreign worker. Nothing was changed."
        return jsonify(out)
    said = f"{name} {'marked' if on else 'no longer marked'} a foreign worker for {e['code']}."
    if db.closed_at(c, e["id"], month):
        cid, again = None, f" {db.month_label(month)} is filed, so its check stays as it was; months checked from now on use it."
    else:
        try:
            cid = payrollcheck.recheck(c, e, month)
        except ValueError as ex:  # payrollcheck.Refused: the filed workbook can't be read now
            c.rollback()
            return err(f"{ex} Nothing was changed.")
        again = (" The workbook was checked again with it." if cid else
                 " The workbook filed for this month couldn't be read again, so upload it to check it with this.")
    c.commit()
    out = payrollcheck.view(c, e, month, cid)
    out["message"] = said + again
    return jsonify(out)


@app.post("/api/payroll-check/allowance")
def payroll_check_allowance():
    """Whether an allowance counts as wages for the company (review R14): {entity_id, month, heading: the heading's key
    as the page lists it, wages: "epf" (EPF wages) or "socso" (SOCSO, EIS and SKBBK wages), on: true or false}. The
    setting is the company's, kept by heading, for every month checked from now on; Undo is on the message. The month's
    latest workbook is then checked again with it, as filed, unless the month is filed: its check stays as it was."""
    b = _body()
    c = con()
    e = entity(c, id_from(str(b.get("entity_id"))))
    month = month_from(b.get("month"))
    if not payrollcheck.ready(c) or not payrollcheck.allowances_ready(c):
        return err("The records need update 54 for the allowance setting. Restart the app.")
    which = b.get("wages")
    if which not in payrollcheck.WAGES:
        return err("Say which wages: EPF, or SOCSO, EIS and SKBBK.")
    key = str(b.get("heading") or "")
    a = next((x for x in payrollcheck.allowance_list(c, e["id"]) if key and x["key"] == key), None)
    if not a:
        return err(f"That allowance isn't on {e['code']}'s payroll workbooks. Show the page again and try again.")
    on = b.get("on") is True
    try:
        rid, said = payrollcheck.set_allowance(c, e, a, which, on)
        if not rid:
            c.rollback()
            out = payrollcheck.view(c, e, month)
            out["message"] = (f"{a['heading']} {'already counts' if on else 'does not count'} as "
                              f"{payrollcheck.WAGES[which]}. Nothing was changed.")
            return jsonify(out)
        cid, again = None, ""
        if db.closed_at(c, e["id"], month):
            again = f" {db.month_label(month)} is filed, so its check stays as it was; months checked from now on use it."
        elif payrollcheck.latest(c, e["id"], month):
            cid = payrollcheck.recheck(c, e, month, "which allowances count as wages")
            again = (" The workbook was checked again with it." if cid else
                     " The workbook filed for this month couldn't be read again, so upload it to check it with this.")
        undo.offer(c, "payroll.allowance", [{"tbl": "payroll_allowances", "key": rid, "entity_id": e["id"],
                                             "name": f"The {a['heading']} setting"}], e["id"])
        c.commit()
    except ValueError as ex:  # payrollcheck.Refused: the filed workbook can't be read now
        c.rollback()
        undo.forget(c)
        return err(f"{ex} Nothing was changed.")
    out = payrollcheck.view(c, e, month, cid)
    out["message"] = f"{said} for {e['code']}.{again}"
    out.update(_undo_key(c))
    return jsonify(out)


@app.get("/api/payroll-check/export.xlsx")
@audited_read("payroll check export")
def payroll_check_export():
    """A check's report as an Excel file (check=, default the month's latest): the findings and the amounts to pay,
    IC numbers masked. Read-only."""
    c = con()
    e = _entity_arg(c)
    month = month_from(request.args.get("month"))
    out = payrollcheck.view(c, e, month, request.args.get("check", type=int))
    if not out.get("ready") or not out.get("chosen"):
        return err(f"There is no payroll check for {db.month_label(month)} to export.", 404)
    data = reports.workbook_bytes(payrollcheck.workbook(e, month, out["chosen"]))
    return send_file(io.BytesIO(data), mimetype=XLSX, as_attachment=True, download_name=payrollcheck.export_name(e, month))


@app.post("/api/statutory/use-suggested")
def statutory_use_suggested():
    """Use these accounts: the accounts the chart suggests become the company's statutory accounts, as if each were
    added in Setup (so each has its history). With kind and payable_code, Use this account: only that suggestion."""
    b = _body()
    eid = b.get("entity_id")
    if not isinstance(eid, int) or isinstance(eid, bool):
        return err("Choose a company.")
    kind, code = b.get("kind"), b.get("payable_code")
    if (kind is None) != (code is None) or (kind is not None and not (isinstance(kind, str) and isinstance(code, str))):
        return err("Say which suggested account to use: its kind and its payable account.")

    def run(c):
        if not c.execute("SELECT 1 FROM entities WHERE id = ?", (eid,)).fetchone():
            raise masters.Refused("There is no such company.", 404)
        found = statutory.suggest(c, eid)
        if kind is not None:
            found = [x for x in found if x["kind"] == kind and x["payable_code"] == code.strip().upper()]
            if not found:
                raise masters.Refused("That account isn't suggested any more: it may have been added already. Nothing was added.", 409)
        if not found:
            raise masters.Refused("The chart of accounts suggests no statutory account that isn't added already.")
        ids = [masters.create(c, "statutory_accounts", {k: x[k] for k in ("kind", "label", "payable_code", "employer_code", "due_day")
                                                        if x[k] is not None}, entity_id=eid) for x in found]
        undo.offer(c, "statutory.added", [_setup_ref(c, "statutory_accounts", i) for i in ids], eid)  # one Undo for them all
        return {"added": len(ids), "ids": ids}
    return _setup_call(run)


@app.get("/api/statutory/applies")
def statutory_applies():
    """Which statutory kinds apply to a company (statutory.applies): HRDF and zakat, each applying or not, with its
    accounts in use (which keep it from being marked). Setup › Statutory accounts shows it. Read-only."""
    c = con()
    eid = entity(c, id_from(request.args.get("entity") or ""))["id"]
    return jsonify({"entity_id": eid, "kinds": statutory.applies(c, eid)})


@app.post("/api/statutory/applies")
def statutory_applies_set():
    """Marks which of HRDF and zakat don't apply to a company ({entity_id, not_applying: ["hrdf"], reason}): the whole
    list, so what isn't in it applies. Refused for a kind with an account in use (stop it first). Kept with the company's
    record, so the change and its reason are in the audit trail as any change in Setup."""
    b = _body()
    eid = b.get("entity_id")
    if not isinstance(eid, int) or isinstance(eid, bool):
        return err("Choose a company.")

    def run(c):
        try:
            changed = statutory.set_not_applying(c, eid, b.get("not_applying"))
        except LookupError as x:
            raise masters.Refused(str(x), 404)
        except ValueError as x:
            raise masters.Refused(str(x), 409 if isinstance(x, statutory.InUse) else 400)
        if changed:
            code = c.execute("SELECT code FROM entities WHERE id = ?", (eid,)).fetchone()[0]
            undo.offer(c, "statutory.applies", [{"tbl": "entities", "key": eid, "entity_id": eid,
                                                 "name": f"What applies to {code}"}], eid)
        return {"changed": changed, "kinds": statutory.applies(c, eid)}
    return _setup_call(run)


def _journal_moves(c, eid, entries, as_amount=False):
    """Gives each journal in the rows bank_move: what its lines (from SQL's Journal of Transaction, else pasted) move on the
    bank account (money in above 0), or None when it moves nothing there. With as_amount (the rows are linked ones), a
    journal shows that as its amount and direction, as a voucher does. Rows are matched by doc no.; the document key, when
    a row has one, finds its pasted lines."""
    if not any(x["kind"] == "journal" for x in entries):
        return
    acct = recon.cash_book_account(c, eid)
    moves = recon.journal_moves(c, eid, [(x["doc_no"], x.get("dockey")) for x in entries if x["kind"] == "journal"],
                                recon.bank_gl_code(c, acct) if acct else None)
    for x in entries:
        if x["kind"] == "journal":
            x["bank_move"] = moves.get((x["doc_no"] or "").strip().upper())
            if as_amount and x["bank_move"] is not None:
                x["amount"], x["direction"] = abs(x["bank_move"]), "in" if x["bank_move"] > 0 else "out"


def _payment_from_entry(c, s, category=None):
    """Adds an SQL voucher that isn't in the tracker (a claim, an advance, a one-off bill) as a paid payment."""
    acct = masters.first_active_account(c, s["entity_id"])  # the cash book account, as SQL's cash book listing is for it
    direction = s["direction"] or "out"
    category = "receipt" if direction == "in" else _voucher_type(c, s["description"], category)
    # Its month as the SQL page and Next up count it (db.entry_month): one dated 30 September for October's rent goes
    # in October, never in a month before the first month tracked.
    ent = c.execute("SELECT * FROM entities WHERE id = ?", (s["entity_id"],)).fetchone()
    month = db.entry_month(ent, s["description"], s["doc_date"]) if ent else s["doc_date"][:7]
    refuse_filed(c, s["entity_id"], month)  # held, and said, by an import of many; refused alone
    pid = c.execute(
        """INSERT INTO payments (entity_id, month, account_id, category, description, amount, currency, due_date, paid_date,
           paid_source, sql_ref, einvoice_ref, direction, created_at, amount_from_sql)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'sql', ?, ?, ?, ?, 1)""",
        (s["entity_id"], month, acct["id"] if acct else None, category,
         s["description"] or s["payee"] or s["doc_no"], s["amount"], acct["currency"] if acct else "MYR",
         s["doc_date"], s["doc_date"], s["doc_no"], s["einvoice"], direction, db.now())).lastrowid
    # (a journal keeps its status, as an invoice does: it is still a journal, only linked)
    c.execute("UPDATE sql_entries SET payment_id = ?, status = CASE WHEN kind = 'journal' THEN status ELSE 'linked' END WHERE id = ?",
              (pid, s["id"]))
    db.log(c, f"Created payment from SQL entry {s['doc_no']}")
    stored.link_payment(c, pid)  # the one budget line it matches, if that is on no payment
    return pid


def _as_voucher(c, s, strict=True):
    """The SQL entry as the payment it records: a voucher as it is; a journal that moves the bank (its lines on the bank
    account's GL code, from SQL's Journal of Transaction or pasted) as a voucher for what it moves there, in the direction
    of its sign, not for its total. A journal that moves nothing there is refused (strict), or taken as it is."""
    if s["kind"] != "journal":
        return s
    move = recon.journal_move(c, s["entity_id"], s["doc_no"], s["dockey"] if "dockey" in s.keys() else None)
    if move is None:
        if strict:
            raise sqlimport.SqlImportError(f"{s['doc_no']} has no lines on the bank account, so it moves no money and can't be linked to a "
                                           "payment. Fetch SQL's GL Journal of Transaction (or paste its lines), and set the bank "
                                           "account's GL code in Setup.")
        return s
    return {**dict(s), "amount": round(abs(move), 2), "direction": "in" if move > 0 else "out"}


def _pays_now(c, pids):
    """The payments with these ids as they are now: {id: row as a dict} (ids of none are left out)."""
    out = {}
    for pid in pids:
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            continue
        r = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
        if r:
            out[pid] = dict(r)
    return out


def _lock_pays(c, snap, new=()):
    """Refuses (recon.Locked) when a payment in snap (as it was), or one made since (new: their ids), now has a paid
    date, amount or account that changes a signed-off month's books (recon.payment_lock). The caller rolls back."""
    for pid, was in snap.items():
        recon.payment_lock(c, was, c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone())
    for pid in new:
        if pid and pid not in snap:
            recon.payment_lock(c, None, c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone())


def _held_by_lock(c, run, pids):
    """Runs run() (which returns the ids of payments it made, or None) inside a savepoint, and undoes just that part
    when it would change a signed-off month's books: returns (its result, None), or (None, the lock's sentence)."""
    if not c.in_transaction:
        c.execute("BEGIN")
    c.execute("SAVEPOINT held_by_lock")
    snap = _pays_now(c, pids)
    try:
        made = run()
        _lock_pays(c, snap, made or ())
        if not recon.guard_ok(c):  # the central guard's own test, so one item is held, not the whole request
            raise recon.Locked("It would change the figures of a month that is marked reconciled and locked. "
                               "Reopen that month on Bank and reconciliation first.")
    except recon.Locked as ex:
        c.execute("ROLLBACK TO held_by_lock")
        recon.guard_reset(c)
        c.execute("RELEASE held_by_lock")
        return None, str(ex)
    c.execute("RELEASE held_by_lock")
    return made, None


@app.errorhandler(recon.ReconError)
def _recon_refused(ex):
    """A change the bank reconciliation refuses (a signed-off month is locked) that a route didn't catch itself: what
    the request changed is undone, and the sentence says why."""
    if "con" in g:
        g.con.rollback()
    return err(str(ex))


def _link_entry(c, s, pid):
    if s["kind"] == "invoice":  # a customer invoice stays an invoice; it is the receipt's sales invoice, not a voucher
        c.execute("UPDATE sql_entries SET payment_id = ? WHERE id = ?", (pid, s["id"]))
        return
    if s["kind"] == "journal":  # a journal that moves the bank is linked like a voucher, for what it moves there
        v = _as_voucher(c, s)
        c.execute("UPDATE sql_entries SET payment_id = ? WHERE id = ?", (pid, s["id"]))
        _add_sql_ref(c, pid, s["doc_no"], v["amount"], None, s["doc_date"], s["id"])
        return
    c.execute("UPDATE sql_entries SET payment_id = ?, status = 'linked' WHERE id = ?", (pid, s["id"]))
    _add_sql_ref(c, pid, s["doc_no"], s["amount"], s["einvoice"], s["doc_date"] if s["kind"] == "payment" else None, s["id"])


@app.post("/api/sql/entries/create-all")
def sql_create_all():
    c = con()
    eid = request.get_json()["entity_id"]
    # Only real bank vouchers (PV, OR...); anything of unknown type stays for a person to decide.
    # Not those of months before the first month tracked: they are kept in the books mirror only.
    e = entity(c, eid)
    unlinked = [s for s in c.execute("SELECT * FROM sql_entries WHERE entity_id = ? AND status = 'unlinked' AND COALESCE(kind, 'payment') = 'payment'"
                                     " AND direction IS NOT NULL", (eid,)).fetchall()
                if not db.entry_before_tracking(e, s["description"], s["doc_date"])]
    by_ref, done = sqlimport.payments_by_ref(c, eid), set(sqlimport.linked_vouchers(c, eid))
    corrections = sqlimport.corrections(c, eid)
    # The import preview's own matching, on the vouchers this would add: one that matches exactly one payment already in
    # the tracker is linked to it, never added again; one more than one payment could be is left for a person (R2).
    matches = sqlimport.match_entries(c, eid, [s for s in unlinked if s["doc_no"].upper() not in done
                                               and (s["doc_no"].upper() in by_ref or s["id"] not in corrections)])
    created = linked = left = 0
    skipped, held, choose = [], [], []
    filed = _filed_pays(c)  # a payment of a filed month is read only: its link is held, as Link by hand refuses it
    closed = {}  # {filed month: the entries left in it, not added or linked} (batch 7 A3)

    def in_filed(s, pid=None):
        """The filed month the entry would go into (its payment's, or the month a new payment from it is in), else None."""
        m = _filed_month_of(c, e, pid) if pid else db.entry_month(e, s["description"], s["doc_date"])
        if m and (pid or db.closed_at(c, eid, m)):
            closed.setdefault(m, []).append(s["doc_no"])
            return True
        return False

    def link(s, pid):
        def run():
            _link_entry(c, s, pid)
            _refuse_filed_changes(c, {pid: filed[pid]} if pid in filed else {})
        return _held_by_lock(c, run, [pid])

    for s in unlinked:
        no = s["doc_no"].upper()
        if no in done:
            left += 1  # its number is already linked: changed in SQL since, for a person to check
            continue
        # A voucher already named on a payment (its number typed in the SQL ref box) is linked, not added again. One
        # whose link or new payment would change a signed-off month's books is left for a person (the lock), and said.
        if no in by_ref:
            if in_filed(s, by_ref[no]["id"]):
                continue
            _, why = link(s, by_ref[no]["id"])
            if why:
                held.append({"doc_no": s["doc_no"], "why": why})
                continue
            linked += 1
        elif s["id"] in corrections:
            skipped.append(s["doc_no"])  # probably a correction (no money moved): for a person to ignore
            continue
        elif s["id"] in matches and matches[s["id"]][0] is None:
            choose.append({"doc_no": s["doc_no"], "payments": matches[s["id"]][1],
                           "why": "more than one payment, or more than one voucher, could be this one: choose its payment with Link"})
            continue
        elif s["id"] in matches:
            pid = matches[s["id"]][0]
            if in_filed(s, pid):
                continue
            _, why = link(s, pid)
            if why:
                held.append({"doc_no": s["doc_no"], "why": why})
                continue
            linked += 1
        else:
            if in_filed(s):
                continue
            _, why = _held_by_lock(c, lambda: [_payment_from_entry(c, s)], [])
            if why:
                held.append({"doc_no": s["doc_no"], "why": why})
                continue
            created += 1
        done.add(no)
    for h in held:
        db.log(c, f"Left SQL entry {h['doc_no']} not linked: {h['why']}")
    for m, nos in sorted(closed.items()):
        db.log(c, f"Left SQL entries in filed {db.month_label(m)} of {e['code']} not added or linked: {', '.join(nos)}")
    if choose:
        db.log(c, f"Left SQL entries for a person to choose their payment: {', '.join(x['doc_no'] for x in choose)}")
    matched = _rematch(c, eid)  # the new payments can now explain bank lines imported earlier
    c.commit()
    closed = _filed_said(closed, lambda n, m: f"{n} SQL entr{'ies' if n > 1 else 'y'} in filed {m} not added or linked: reopen the "
                                              "month, then Create payments again")
    return jsonify({"created": created, "linked": linked, "left": left, "corrections": skipped, "bank_lines_matched": matched,
                    "choose": choose, **({"held": held} if held else {}), **({"filed": closed} if closed else {})})


@app.post("/api/sql/entries/ignore")
def sql_ignore_all():
    """Ignores the entries listed (Ignore all, for the probable corrections) that are still not linked."""
    ids = [int(i) for i in request.get_json().get("ids") or []]
    c = con()
    q = ",".join("?" * len(ids))
    nos = [r["doc_no"] for r in c.execute(f"SELECT doc_no FROM sql_entries WHERE status = 'unlinked' AND id IN ({q})", ids)] if ids else []
    if nos:
        c.execute(f"UPDATE sql_entries SET status = 'ignored' WHERE status = 'unlinked' AND id IN ({q})", ids)
        db.log(c, f"Ignored SQL entries: {', '.join(nos)}")
    c.commit()
    return jsonify({"ignored": len(nos)})


@app.post("/api/sql/entries/deleted")
def sql_deleted_in_sql():
    """Confirms listing entries as deleted in SQL: a voucher, journal or invoice SQL's Journal of Transaction no longer
    has (marked no longer in SQL by a later read, or missing from a read covering its date and section), linked to no
    payment. Its rows are kept (the audit trail and the SQL page's Ignored list still show them) but marked ignored, so
    the checks and the SQL books item leave them out. Un-ignore puts them back as they were (a journal or invoice keeps
    its own kind). Anything else among the ids is refused, nothing changed."""
    ids = [int(i) for i in request.get_json().get("ids") or []]
    c = con()
    if not ids or not ledger.ready(c):
        return err("Choose the entries SQL no longer has.")
    q = ",".join("?" * len(ids))
    got = c.execute(f"SELECT * FROM sql_entries WHERE id IN ({q})", ids).fetchall()
    eids = {r["entity_id"] for r in got}
    if len(got) != len(set(ids)) or len(eids) != 1:
        return err("Those entries aren't all of one company's SQL listings.")
    eid = eids.pop()
    part = ledger.deleted_in_sql_part(c, eid, ids)
    if part:
        return err(f"{', '.join(sorted(part))} is listed on several rows: confirm all of its rows as deleted in SQL "
                   "together (reload the SQL page and use its Deleted in SQL button).")
    nos = ledger.deleted_in_sql(c, eid, ids)
    mine = {r["doc_no"] for r in got}
    if not nos or set(nos) != mine:
        return err(f"{', '.join(sorted(mine - set(nos)) or sorted(mine))} can't be confirmed as deleted in SQL: only an entry "
                   "SQL's GL Journal of Transaction no longer has, linked to no payment, can (unlink it first if it is linked).")
    # A confirmed voucher leaves the bank reconciliation (SQL's cash book no longer has it): a signed-off month it moves
    # is said, as an import says it. Nothing is un-signed.
    e = entity(c, eid)
    snap = ledger.recon_snapshot(c, e, {r["doc_date"][:7] for r in got if r["doc_date"]})
    c.execute(f"UPDATE sql_entries SET status = 'ignored', deleted_in_sql = ? WHERE id IN ({q})", (db.now(), *ids))
    db.log(c, f"Confirmed as deleted in SQL (kept, listed under Ignored): {', '.join(sorted(mine))}")
    changed = ledger.recon_changed(snap, ledger.recon_snapshot(c, e, snap))
    if changed:
        db.log(c, f"Confirmed {', '.join(sorted(mine))} as deleted in SQL for {e['code']}: bank reconciliation changed for "
                  "signed-off " + ", ".join(x["month"] for x in changed) + " (still signed off; check again)")
    c.commit()
    return jsonify({"ignored": len(ids), "doc_nos": sorted(mine), "recon_changed": changed})


def _rematch(c, entity_id, with_counts=False):
    """Matches every statement of the company again, then marks bank charges and own-account transfers."""
    sts = c.execute("SELECT s.id FROM statements s JOIN accounts a ON a.id = s.account_id WHERE a.entity_id = ?",
                    (entity_id,)).fetchall()
    matched = sum(statements.auto_match(c, s["id"]) for s in sts)
    no_docs = sum(statements.classify(c, s["id"]) for s in sts)
    return (matched, no_docs) if with_counts else matched


def _match_payments(c, entity_id, payment_ids):
    """Looks for the bank lines of just these payments, now that SQL has given them an amount or a paid date.
    Other lines waiting to be explained are left alone (one may have been undone by hand)."""
    if not payment_ids:
        return 0
    sts = c.execute("SELECT s.id FROM statements s JOIN accounts a ON a.id = s.account_id WHERE a.entity_id = ?",
                    (entity_id,)).fetchall()
    return sum(statements.auto_match(c, s["id"], set(payment_ids)) for s in sts)


@app.post("/api/statements/rematch")
def statements_rematch():
    c = con()
    matched, no_docs = _rematch(c, request.get_json()["entity_id"], with_counts=True)
    c.commit()
    return jsonify({"matched": matched, "no_docs": no_docs})


@app.post("/api/sql/entries/<int:sid>")
def sql_entry_update(sid):
    b = request.get_json()
    c = con()
    s = c.execute("SELECT * FROM sql_entries WHERE id = ?", (sid,)).fetchone() or abort(404)
    matched = 0
    # A link that gives a payment of an account kept here a paid date or amount in a signed-off month is refused (the
    # lock), with everything this request did undone (_recon_refused).
    snap, made = _pays_now(c, [b.get("payment_id"), s["payment_id"]]), []
    filed = _filed_pays(c)
    if b.get("payment_id"):
        # Only a payment of the same company (review R21): a page left open across a company switch can send another's.
        try:
            want = c.execute("SELECT entity_id FROM payments WHERE id = ?", (int(b["payment_id"]),)).fetchone()
        except (TypeError, ValueError):
            want = None
        if not want:
            return err("That payment has been removed: reload the page.")
        if want["entity_id"] != s["entity_id"]:
            return err("That payment belongs to another company: reload the page.")
    if s["kind"] == "journal" and (b.get("payment_id") or "create_payment" in b):
        try:
            _as_voucher(c, s)
        except sqlimport.SqlImportError as ex:
            return err(str(ex))
    if b.get("payment_id"):
        if s["kind"] == "journal":
            v = _as_voucher(c, s)
            pay = c.execute("SELECT direction FROM payments WHERE id = ? AND entity_id = ?", (b["payment_id"], s["entity_id"])).fetchone()
            if pay and (pay["direction"] or "out") != v["direction"]:
                return err(f"{s['doc_no']} moves money {'in' if v['direction'] == 'in' else 'out'} on the bank account, "
                           "so it can't be linked to a payment going the other way.")
        if s["kind"] == "invoice" and not c.execute("SELECT 1 FROM payments WHERE id = ? AND entity_id = ? AND direction = 'in'",
                                                    (b["payment_id"], s["entity_id"])).fetchone():
            return err("A customer invoice can only be linked to money received by the same company.")
        if s["payment_id"] and s["payment_id"] != int(b["payment_id"]):
            _unlink_entry(c, s)
        _link_entry(c, s, b["payment_id"])
        desc = c.execute("SELECT description FROM payments WHERE id = ?", (b["payment_id"],)).fetchone()[0]
        db.log(c, f"Linked SQL entry {s['doc_no']} to payment: {desc}")
        matched = _match_payments(c, s["entity_id"], {int(b["payment_id"])})
    elif "create_payment" in b:
        # Sent twice (a second click while the page reads the list again), it would add the same payment again and leave
        # the first one on no entry. The link says so, not the status: a linked journal or invoice keeps its own.
        has = s["payment_id"] and c.execute("SELECT description FROM payments WHERE id = ?", (s["payment_id"],)).fetchone()
        if has:
            return err(f"{s['doc_no']} is already linked to a payment ({has['description']}), so no new one was created. "
                       "Unlink it first to create another.")
        pid = _payment_from_entry(c, _as_voucher(c, s), b["create_payment"].get("category"))
        made.append(pid)
        matched = _match_payments(c, s["entity_id"], {pid})
    elif b.get("status") == "ignored":
        if s["status"] != "unlinked":
            # A linked voucher would show as linked and ignored at once, and a journal or invoice would come back as
            # an unlinked voucher: only an entry not linked to anything can be ignored.
            what = {"linked": "it is linked to a payment: unlink it first", "journal": "it is a journal",
                    "invoice": "it is an invoice", "ignored": "it is ignored already"}.get(s["status"], "it isn't an unlinked voucher")
            return err(f"{s['doc_no']} can't be ignored: {what}.")
        c.execute("UPDATE sql_entries SET status = 'ignored' WHERE id = ?", (sid,))
        db.log(c, f"Ignored SQL entry {s['doc_no']}")
    _refuse_filed_changes(c, filed)
    _lock_pays(c, snap, made)
    c.commit()
    return jsonify({"ok": True, "bank_lines_matched": matched})


@app.post("/api/sql/entries/<int:sid>/move-link")
def sql_entry_move_link(sid):
    """Moves a payment's link from a voucher's earlier entry to the entry SQL gives for it now, after the voucher was
    edited in SQL (another amount or date). Only when the owner clicks it on the SQL page, and only for the pair the
    SQL page shows (to: the newer entry's id). The earlier entry is kept, marked superseded by the newer one. The
    payment's amount changes to the new voucher's only when asked (update_amount), and only while it is still the old
    voucher's amount; a paid date taken from the old voucher follows the new one. SQL's books are not touched: the
    voucher's account lines are SQL's, fetched from its Journal of Transaction."""
    b = request.get_json() or {}
    c = con()
    if not sqlimport.supersede_ready(c):
        return err("The records need update 36 to move a link to a voucher changed in SQL. Restart the app.")
    s = c.execute("SELECT * FROM sql_entries WHERE id = ?", (sid,)).fetchone() or abort(404)
    pair = next(((o, n) for o, n in sqlimport.edited(c, s["entity_id"]) if o["id"] == sid and o["payment_id"]), None)
    if not pair or str(pair[1]["id"]) != str(b.get("to")):
        return err(f"{s['doc_no']} has no later entry from SQL to move its link to, or it changed since. Reload the SQL page.")
    o, n = pair
    pid = o["payment_id"]
    p = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
    snap = _pays_now(c, [pid])  # checked against the lock before the commit (_recon_refused undoes it all)
    filed = _filed_pays(c)
    follow = bool(b.get("update_amount"))
    if follow and not db.same_amount(p["amount"], o["amount"]):
        return err(f"The payment's amount ({(p['amount'] or 0):,.2f}) isn't {o['doc_no']}'s old amount ({o['amount']:,.2f}), "
                   "so it can't be changed with the link. Move the link alone, then change the payment's amount yourself if needed.")
    if _made_from_sql(c, p):
        c.execute("UPDATE payments SET amount_from_sql = 1 WHERE id = ?", (pid,))
    c.execute("UPDATE sql_entries SET payment_id = ?, status = 'linked' WHERE id = ?", (pid, n["id"]))
    c.execute("UPDATE sql_entries SET payment_id = NULL, status = 'superseded', superseded_by = ?, superseded_at = ? WHERE id = ?",
              (n["id"], db.now(), o["id"]))
    undo = json.loads(p["undo_link"] or "{}")
    if undo.get("entry") == o["id"]:  # unlinking the new entry later puts back what the old one replaced
        c.execute("UPDATE payments SET undo_link = ? WHERE id = ?", (json.dumps({**undo, "entry": n["id"]}), pid))
    if p["paid_source"] == "sql" and p["paid_date"] == o["doc_date"] and n["doc_date"] != o["doc_date"]:
        c.execute("UPDATE payments SET paid_date = ? WHERE id = ?", (n["doc_date"], pid))
    if o["einvoice"] and n["einvoice"] and p["einvoice_ref"] == o["einvoice"] and n["einvoice"] != o["einvoice"]:
        c.execute("UPDATE payments SET einvoice_ref = ? WHERE id = ?", (n["einvoice"], pid))
    words = sqlimport.changed_words(o, n)
    db.log(c, f"Moved the link of payment '{p['description']}' from {o['doc_no']}'s earlier entry to the one SQL gives now "
              f"(changed in SQL {words}); the earlier entry is kept, marked replaced")
    amount_changed = follow and not db.same_amount(o["amount"], n["amount"])
    if amount_changed:
        c.execute("UPDATE payments SET amount = ?, amount_is_estimate = 0 WHERE id = ?", (n["amount"], pid))
        db.log(c, f"Changed the amount of payment '{p['description']}' from {o['amount']:,.2f} to {n['amount']:,.2f}, "
                  f"as {o['doc_no']} was changed in SQL")
    matched = _match_payments(c, s["entity_id"], {pid})
    _refuse_filed_changes(c, filed)
    _lock_pays(c, snap)
    c.commit()
    return jsonify({"ok": True, "doc_no": n["doc_no"], "payment": p["description"], "amount_changed": amount_changed,
                    "bank_lines_matched": matched})


@app.post("/api/sql/entries/<int:sid>/unlink")
def sql_entry_unlink(sid):
    c = con()
    s = c.execute("SELECT * FROM sql_entries WHERE id = ?", (sid,)).fetchone() or abort(404)
    if not s["payment_id"]:
        return err(f"{s['doc_no']} isn't linked to a payment.")
    snap, filed = _pays_now(c, [s["payment_id"]]), _filed_pays(c)
    desc, removed = _unlink_entry(c, s)
    _refuse_filed_changes(c, filed)
    _lock_pays(c, snap)  # its paid date or amount going back must not change a signed-off month's books
    c.commit()
    # Whether it goes back under Before tracking on the SQL page rather than SQL entries not linked (the toast says so).
    before = s["kind"] not in ("invoice", "journal") and db.entry_before_tracking(entity(c, s["entity_id"]), s["description"], s["doc_date"])
    return jsonify({"ok": True, "doc_no": s["doc_no"], "kind": s["kind"], "payment": desc, "removed": removed,
                    "before_tracking": before})


@app.post("/api/sql/entries/<int:sid>/unignore")
def sql_entry_unignore(sid):
    c = con()
    s = c.execute("SELECT * FROM sql_entries WHERE id = ?", (sid,)).fetchone() or abort(404)
    changed = []
    if s["status"] == "ignored":
        # One confirmed as deleted in SQL comes back into the bank reconciliation: a signed-off month it moves is said.
        gone = "deleted_in_sql" in s.keys() and s["deleted_in_sql"]
        e = entity(c, s["entity_id"])
        snap = ledger.recon_snapshot(c, e, {s["doc_date"][:7]}) if gone and e["uses_sql"] and s["doc_date"] else {}
        # Back to what it was: a journal or an invoice keeps its own kind, a voucher still on a payment is linked.
        c.execute(f"""UPDATE sql_entries SET status = CASE WHEN kind IN ('journal', 'invoice') THEN kind
                      WHEN payment_id IS NOT NULL THEN 'linked' ELSE 'unlinked' END{', deleted_in_sql = NULL' if gone else ''}
                      WHERE id = ?""", (sid,))
        db.log(c, f"SQL entry {s['doc_no']} no longer ignored")
        changed = ledger.recon_changed(snap, ledger.recon_snapshot(c, e, snap)) if snap else []
        if changed:
            db.log(c, f"SQL entry {s['doc_no']} of {e['code']} no longer ignored: bank reconciliation changed for signed-off "
                      + ", ".join(x["month"] for x in changed) + " (still signed off; check again)")
    c.commit()
    return jsonify({"ok": True, "doc_no": s["doc_no"], "kind": s["kind"], "recon_changed": changed,
                    "before_tracking": not s["payment_id"] and s["kind"] not in ("invoice", "journal")
                    and db.entry_before_tracking(entity(c, s["entity_id"]), s["description"], s["doc_date"])})


def _unlink_entry(c, s):
    """Takes an SQL voucher off its payment and puts it back under 'not linked'. The payment's SQL ref and e-Invoice
    go back to the vouchers still linked (other numbers typed in the box stay), then its amount and paid date.
    A payment made from this voucher (Create payment) with nothing added since is removed. Returns (the payment's
    description, whether it was removed)."""
    pid = s["payment_id"]
    p = c.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
    if s["kind"] == "invoice":  # only the link goes: the receipt's amount, SQL ref and dates were never taken from it
        c.execute("UPDATE sql_entries SET payment_id = NULL WHERE id = ?", (s["id"],))
        db.log(c, f"Unlinked SQL invoice {s['doc_no']} from receipt: {p['description']}")
        return p["description"], False
    from_sql = _made_from_sql(c, p)  # asked while the voucher is still on it
    c.execute("UPDATE sql_entries SET payment_id = NULL, status = CASE WHEN kind = 'journal' THEN status ELSE 'unlinked' END WHERE id = ?",
              (s["id"],))
    v = _as_voucher(c, s, strict=False)
    if s["kind"] == "journal":  # its lines may have been pasted again since: the payment keeps the amount it was made with
        v = {**dict(v), "amount": p["amount"]}
    if _made_from(c, p, v):
        stored.delete_payments(c, [pid], f"Removed: the SQL entry it was made from ({s['doc_no']}) was unlinked")
        db.log(c, f"Unlinked SQL entry {s['doc_no']} and removed the payment made from it: {p['description']}")
        return p["description"], True
    left = c.execute("SELECT doc_no, einvoice FROM sql_entries WHERE payment_id = ? ORDER BY id", (pid,)).fetchall()
    ref = p["sql_ref"]
    if s["doc_no"].upper() not in {r["doc_no"].upper() for r in left}:  # the same number may still be linked (changed in SQL)
        ref = re.sub(rf"(?<![\w-]){re.escape(s['doc_no'])}(?![\w-])", "", ref or "", flags=re.I)
        ref = re.sub(r"\s*[,;](\s*[,;])+\s*", ", ", ref).strip(" ,;") or None
    for r in left:
        if r["doc_no"].upper() not in sqlimport.refs_of(ref):
            ref = f"{ref}, {r['doc_no']}" if ref else r["doc_no"]
    einv = p["einvoice_ref"]
    if s["einvoice"] and einv == s["einvoice"]:
        einv = next((r["einvoice"] for r in left if r["einvoice"]), None)
    c.execute("UPDATE payments SET sql_ref = ?, einvoice_ref = ? WHERE id = ?", (ref, einv, pid))
    if from_sql:
        c.execute("UPDATE payments SET amount_from_sql = 1 WHERE id = ?", (pid,))
    _after_unlink(c, pid, entry=s["id"])
    db.log(c, f"Unlinked SQL entry {s['doc_no']} from payment: {p['description']}")
    return p["description"], False


def _made_from(c, p, s):
    """True when the payment is just what _payment_from_entry made from this voucher: no payee, the voucher's details,
    nothing typed in since, and no other voucher, bank line or document."""
    made = (p["payee_id"] is None and p["paid_source"] == "sql" and p["description"] == (s["description"] or s["payee"] or s["doc_no"])
            and (p["amount"], p["due_date"], p["einvoice_ref"]) == (s["amount"], s["doc_date"], s["einvoice"])
            and (p["sql_ref"] or "").upper() == s["doc_no"].upper() and not (p["notes"] or p["bank_ref"] or p["difference_note"]))
    return made and not any(c.execute(f"SELECT 1 FROM {t} WHERE payment_id = ?", (p["id"],)).fetchone()
                            for t in ("sql_entries", "statement_lines", "documents"))


# ---------- audit pack, backup, activity ----------

@app.post("/api/audit-pack")
def audit_pack():
    b = request.get_json()
    c = con()
    e = entity(c, int(b["entity_id"]))
    built = {}
    try:
        path = auditpack.build(c, e, month_from(b.get("month")), built)
    except auditpack.PackError as ex:
        return _pack_err(ex)
    db.log(c, f"Built audit pack {path.name}")
    _pack_event(c, e, b.get("month"), path, built)
    c.commit()
    return jsonify({"name": path.name, "url": _pack_url(path)})


def _pack_event(c, e, month, path, built, **more):
    """The pack built, in the audit trail: the file and its fingerprint, and what built it (auditpack.build's built:
    the program, the day the statuses were worked out on, and the Generated line, trail entry and check code printed
    on its cover), so Check this pack can say what changed since and the same pack can be built again exactly."""
    audit.event(c, "pack", path.name, {"company": e["code"], "month": month, "file": path.name, **more,
                                       "sha256": audit.file_sha256(path), "size": path.stat().st_size, **built},
                entity_id=e["id"])


def _pack_url(path):
    return f"/api/audit-pack/file?name={path.parent.name}/{path.name}"


def _pack_err(ex):
    """A pack that wasn't built: its words, and where the file that stopped it is fixed (PackError.where) for the page's
    Open link."""
    return jsonify({"error": str(ex), **(ex.where or {})}), 400


@app.get("/api/audit-pack/check")
def audit_pack_check():
    """Check this pack (packcheck.check): the file against the fingerprint recorded when it was built, and what changed
    since in what it reads. By the pack's trail row (event), or by company, month and file name. Reads only."""
    c = con()
    if request.args.get("event"):
        v = request.args["event"]
        if not (v.isascii() and v.isdigit() and len(v) <= 18):  # ASCII digits only, small enough for a SQLite INTEGER
            return err("No such audit pack.", 404)
        r = packcheck.check(c, event=int(request.args["event"]))
    else:
        r = packcheck.check(c, ent=entity(c, id_from(request.args.get("entity") or "")), month=month_from(request.args.get("month")),
                            name=request.args.get("file") or "")
    return jsonify(r) if r else err("No such audit pack.", 404)


@app.get("/api/audit-readiness")
def audit_readiness():
    """Before you print (auditpack.readiness): what a month still needs for a clean audit pack."""
    c = con()
    e = entity(c, int(request.args.get("entity_id") or request.args["entity"]))
    month = month_from(request.args.get("month"))
    r = auditpack.readiness(c, e, month)
    if r["pack"]:
        r["pack"]["url"] = _pack_url(PACKS_DIR / e["code"] / r["pack"]["name"])
    held = c.execute("SELECT COUNT(*) FROM payments WHERE entity_id = ? AND month = ?", (e["id"], month)).fetchone()[0]
    closed = db.closed_at(c, e["id"], month)
    # Filed and no backup made since (either kind: any backup counts, as on the Backup page and in Next up, owner 4 December):
    # the page's Next step offers one. The newest backup after the trail row that filed this company's month
    # (auditread.last_backup, the one source of the three); closed_at is to the second, so a time alone can't order the two
    # within one second. With no such row (filed before the trail recorded it), a backup counts only from the second after
    # the filing: both are compared to the second, and one made in the same second is not taken as after.
    after = enc_after = None
    if closed:
        filed = c.execute("""SELECT MAX(id) FROM audit_row WHERE tbl = 'months' AND op = 'update'
                             AND json_extract(after, '$.entity_id') = ? AND json_extract(after, '$.month') = ?
                             AND json_extract(after, '$.closed_at') = ?""", (e["id"], month, closed)).fetchone()[0]
        since = {"after_row": filed} if filed else {"after_second": closed}
        after = auditread.last_backup(c, **since)
        # one from the activity log (encrypted None: not known) isn't said to be on this PC only
        enc_after = (after if after and after["encrypted"] is not False
                     else auditread.last_backup(c, encrypted=True, **since) if after else None)
    # backup_after_filed_encrypted: whether an encrypted one is among them (else the page says the backup since is on this PC only)
    return jsonify({"entity": dict(e), "month": month, "label": db.month_label(month), "set_up": _set_up(c, e["id"], month),
                    "payments": held, "closed_at": closed, "backup_after_filed": after is not None,
                    "backup_after_filed_encrypted": enc_after is not None, **r})


@app.get("/api/audit-pack/books")
def audit_pack_books():
    """What the pack's three books pages would say if the pack were built now (auditpack.books_checks), for the Audit
    pack page's books panel. Reads only."""
    c = con()
    e = entity(c, id_from(request.args.get("entity_id") or request.args.get("entity") or ""))
    month = month_from(request.args.get("month"))
    chk = auditpack.books_checks(c, e, month)
    return jsonify({"entity": e["code"], "month": month, "label": db.month_label(month), "kept_here": not e["uses_sql"],
                    "pages": list(auditpack.BOOKS_PAGES), **chk})


@app.get("/api/audit-pack/file")
@audited_read("audit pack")
def audit_pack_file():
    p = (PACKS_DIR / request.args["name"]).resolve()
    if PACKS_DIR.resolve() not in p.parents or not p.exists():
        abort(404)
    return send_file(p)


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _entity_arg(c):
    return entity(c, id_from(request.args.get("entity_id") or request.args.get("entity") or ""))


@app.get("/api/export/month.xlsx")
@audited_read("month export")
def export_month():
    """The month report as an Excel file, built in memory (reports.month_workbook)."""
    c = con()
    e = _entity_arg(c)
    month = month_from(request.args.get("month"))
    data = reports.workbook_bytes(reports.month_workbook(c, e, month))
    return send_file(io.BytesIO(data), mimetype=XLSX, as_attachment=True, download_name=reports.month_report_name(e, month))


@app.get("/api/export/budget.xlsx")
@audited_read("budget export")
def export_budget():
    """The month's budget as an Excel file: the stored budget, or the list worked out from the payments while none is set
    up, laid out as the approval sheet (budgetexcel.budget_workbook)."""
    c = con()
    e = _entity_arg(c)
    month = month_from(request.args.get("month"))
    as_at = day_from(request.args["as_at"]) if request.args.get("as_at") else None
    try:
        wb = budgetexcel.budget_workbook(c, e, month, as_at)
    except LookupError as ex:
        return err(str(ex), 404)
    return send_file(io.BytesIO(reports.workbook_bytes(wb)), mimetype=XLSX, as_attachment=True,
                     download_name=reports.budget_report_name(e, month))


@app.get("/api/export/recurring.xlsx")
@audited_read("recurring payments export")
def export_recurring():
    """The company's recurring payments as an Excel file (reports.recurring_workbook)."""
    c = con()
    e = _entity_arg(c)
    return send_file(io.BytesIO(reports.workbook_bytes(reports.recurring_workbook(c, e))), mimetype=XLSX, as_attachment=True,
                     download_name=reports.recurring_report_name(e))


@app.get("/api/export/books/<report>.xlsx")
@audited_read("books export")
def export_books(report):
    """A report of the Books page as an Excel file (booksexcel), for the same period and options as on the screen:
    trial-balance (rollup=), ledger (account=), profit-and-loss (columns=), balance-sheet (as_at=),
    customers-and-suppliers (side=, and view=overdue or due: the page's filter, with as_at=) or statutory-payables
    (from= and to= payroll months, or days in them, as /api/statutory takes them). Read-only."""
    if report not in booksexcel.REPORTS:
        return err("There is no such report.", 404)
    c = con()
    e = _entity_arg(c)
    a = request.args
    try:
        if report == "statutory-payables":
            months = []
            for k in ("from", "to"):
                v = (a.get(k) or "").strip()[:7]
                if v and not MONTH.fullmatch(v):
                    return err(f"The {k} month isn't a month. Months are written like 2026-10.")
                months.append(v or None)
            if not statutory.ready(c):
                return err("The records need update 29 for the statutory check. Restart the app.")
            wb, name = booksexcel.statutory_payables(c, e, *months)
        elif report == "balance-sheet":
            wb, name = booksexcel.balance_sheet(c, e, _books_as_at(c, e["id"]))
        else:
            d_from, d_to = _books_period(c, e["id"], tb=report == "trial-balance")
            if report == "trial-balance":
                wb, name = booksexcel.trial_balance(c, e, d_from, d_to, rollup=(a.get("rollup") or "") in ("1", "true", "yes"))
            elif report == "ledger":
                wb, name = booksexcel.ledger(c, e, (a.get("account") or "").strip().upper() or None, d_from, d_to)
            elif report == "profit-and-loss":
                wb, name = booksexcel.profit_and_loss(c, e, d_from, d_to, (a.get("columns") or "total").strip())
            else:
                # view=overdue or due: the filter on the page, as at the day the page's view was worked out at (as_at=,
                # which the page's link carries), else as books_parties: the To date given, else today
                which = (a.get("view") or "").strip() or None
                if which and (which, a.get("side")) not in (("overdue", "customers"), ("due", "suppliers")):
                    return err("The overdue view is of customers, the due view of suppliers.")
                as_at = (_books_as_at(c, e["id"]) if (a.get("as_at") or "").strip()
                         else d_to if (a.get("to") or "").strip() else date.today().isoformat())
                wb, name = booksexcel.parties(c, e, d_from, d_to, a.get("side"), which, as_at)
    except ValueError as ex:
        return err(str(ex))
    return send_file(io.BytesIO(reports.workbook_bytes(wb)), mimetype=XLSX, as_attachment=True, download_name=name)


@app.post("/api/auditor-export")
def auditor_export():
    """Builds a fresh audit pack and a zip for the auditor (reports.auditor_package) and logs it."""
    b = _body()
    c = con()
    e = entity(c, id_from(str(b.get("entity_id"))))
    month = month_from(b.get("month"))
    built = {}
    try:
        path, n, left_out = reports.auditor_package(c, e, month, built)
    except auditpack.PackError as ex:
        return _pack_err(ex)
    db.log(c, f"Built auditor package {path.name} ({n} files{f', {left_out} left out' if left_out else ''}), with a fresh audit pack")
    pack = built.pop("pack_path")  # the fresh audit pack the package was built with, also kept in audit-packs
    left_names = built.pop("left_out_files", [])  # the files left out, for the page: not part of the pack event
    _pack_event(c, e, month, pack, built, via="auditor package")
    audit.event(c, "export", path.name, {"kind": "auditor package", "company": e["code"], "month": month, "file": path.name,
                                         "files": n, "left_out": left_out, "sha256": audit.file_sha256(path),
                                         "size": path.stat().st_size}, entity_id=e["id"])
    c.commit()
    return jsonify({"name": path.name, "url": f"/api/auditor-export/file?name={path.parent.name}/{path.name}", "files": n,
                    "left_out": left_out, "left_out_files": left_names, "pack": pack.name, "pack_url": _pack_url(pack)})


@app.get("/api/auditor-export/file")
@audited_read("auditor package")
def auditor_export_file():
    p = (EXPORTS_DIR / request.args["name"]).resolve()
    if EXPORTS_DIR.resolve() not in p.parents or p.suffix != ".zip" or not p.exists():
        abort(404)
    return send_file(p, as_attachment=True)


@app.get("/api/audit-packs")
def list_packs():
    """The packs built, newest first: for one company and month (entity, month), else the 30 latest of all. For one
    month, each pack also names its trail row (event: None for one built before the trail recorded packs) for Check
    this pack, and a pack the trail recorded whose file has gone is listed too (missing, no url)."""
    if request.args.get("entity"):
        c = con()
        out = packcheck.packs(c, entity(c, int(request.args["entity"])), month_from(request.args.get("month")))
        return jsonify([{**{k: v for k, v in p.items() if k != "path"}, "url": _pack_url(p["path"]) if p["path"] else None}
                        for p in out])
    else:
        found = sorted(PACKS_DIR.glob("*/*.pdf"), key=lambda x: x.stat().st_mtime, reverse=True)[:30]
    return jsonify([{"name": p.name, "url": _pack_url(p), "at": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes")}
                    for p in found])


MIN_PASSWORD = 12


BACKUP_FOLDERS = ("documents", "company-assets", PACKS_DIR.name, EXPORTS_DIR.name)  # put back beside records.db on a restore


def _write_backup(zf, snap):
    zf.write(snap, "records.db")
    # manifest.json: the audit trail's last entry and the snapshot's fingerprint, so a records.db or a trail rebuilt
    # later can be checked against what this backup holds.
    s = sqlite3.connect(snap)
    try:
        last = s.execute("SELECT id, hash, at FROM audit_tx ORDER BY id DESC LIMIT 1").fetchone() if audit.present(s) else None
        note = vouchers.backup_note(s)
    finally:
        s.close()
    # the highest voucher number of each series (review R6): put back beside records.db, start-up counts on from it
    zf.writestr(vouchers.BACKUP_NAME, note)
    zf.writestr("manifest.json", json.dumps({"made": datetime.now().isoformat(timespec="seconds"), "records_sha256": audit.file_sha256(snap),
                                             "audit_trail": {"last_entry": last[0], "hash": last[1], "at": last[2]} if last else None}, indent=2))
    # the documents, the logos and signatures printed on invoices (company-assets), the audit packs built and the auditor
    # packages (exports), at their places in the records folder (review R30: a restore keeps every filed audit pack)
    for folder in BACKUP_FOLDERS:
        for p in (DATA_DIR / folder).rglob("*"):
            if p.is_file():
                zf.write(p, str(p.relative_to(DATA_DIR)))


def _encrypted_zip(target, snap, password):
    """Writes the backup as an AES-256 zip (7-Zip opens it) under a temporary name, reopens it with the password and
    tests every entry, and only then gives it its name. A file that fails is deleted. The password is passed in bytes
    and not kept."""
    part = target.with_name(target.name + ".part")
    try:
        with pyzipper.AESZipFile(part, "w", compression=zipfile.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as z:
            z.setpassword(password)
            _write_backup(z, snap)
        with pyzipper.AESZipFile(part) as z:
            z.setpassword(password)
            if z.testzip() is not None or "records.db" not in z.namelist():
                raise ValueError("the finished file did not pass its check")
        os.replace(part, target)
    except Exception:
        part.unlink(missing_ok=True)
        raise


@app.post("/api/backup")
def backup():
    """A backup zip in the backups folder: with {"password": ...} (at least MIN_PASSWORD characters, typed each time,
    never stored or logged) an AES-256 encrypted one, which is also the only kind copied to backup_dir; without, a
    plain one that stays on this PC."""
    b = request.get_json(silent=True)
    password = b.get("password") if isinstance(b, dict) else None
    if password is not None and (not isinstance(password, str) or len(password) < MIN_PASSWORD):
        return err(f"The password needs at least {MIN_PASSWORD} characters.")
    encrypted = password is not None
    pw = password.encode("utf-8") if encrypted else None
    del password, b
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    target = BACKUP_DIR / f"HR-Records backup {stamp}{' (encrypted)' if encrypted else ''}.zip"
    n = 1  # a second backup in the same minute keeps the first (the trail records each by fingerprint)
    while target.exists():
        n += 1
        target = BACKUP_DIR / f"HR-Records backup {datetime.now():%Y%m%d-%H%M%S}{f'-{n}' if n > 2 else ''}{' (encrypted)' if encrypted else ''}.zip"
    snap = BACKUP_DIR / "records-snapshot.db"
    try:
        src = db.connect()
        dst = sqlite3.connect(snap)
        src.backup(dst)  # consistent copy even while the app is running
        dst.close()
        src.close()
        if encrypted:
            _encrypted_zip(target, snap, pw)
        else:
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
                _write_backup(z, snap)
    except Exception as ex:
        if not encrypted:
            target.unlink(missing_ok=True)
        # Not a 5xx: no backup is left, and the page says only these words. For a 5xx it would add that it isn't known whether it was
        # made (api(), static/js/core/base.js).
        return err(f"The backup was not made: {ex if isinstance(ex, OSError) else 'something went wrong writing the file'}.", 409)
    finally:
        snap.unlink(missing_ok=True)  # the unencrypted snapshot never stays on disk
        pw = None
    copied = failed = not_copied = None
    folder = SETTINGS.get("backup_dir")
    if folder and not encrypted:
        not_copied = f"Saved on this PC only. It was not copied to {folder} because it is not encrypted."
    elif folder:
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            copied = str(shutil.copy2(target, folder))
        except OSError as ex:
            failed = ex
    # Logged either way: the backup is made on this PC even when the copy fails. The trail's event, written for both kinds, is
    # what Next up, the Backup page and the Audit pack's Next step read (auditread.last_backup).
    c = con()
    db.log(c, nextup.BACKED_UP + target.name + (f" (copy to {folder} failed)" if failed else "")
           + (" (not copied: not encrypted)" if not_copied else ""))
    audit.event(c, "backup", target.name, {"file": target.name, "encrypted": encrypted, "sha256": audit.file_sha256(target),
                                           "size": target.stat().st_size, "copied_to": folder if copied else None,
                                           "copy_failed": str(failed) if failed else None})
    # the notification names the backup folder by its last part only, never a path
    events.raise_(c, "backup_plain" if not encrypted else "backup_copied" if copied else "backup_copy_failed" if failed else "backup_here",
                  None, go={"view": "settings"}, folder=_folder_name(folder))
    c.commit()
    made = {"file": str(target), "name": target.name, "size": target.stat().st_size, "encrypted": encrypted}  # name, size: the page says them
    if failed:
        return jsonify({**made, "warning": f"Backup saved on this PC, but copying to {folder} failed: {failed}"})
    return jsonify({**made, "copied": copied, "not_copied": not_copied})


def _folder_name(folder):
    """A folder's last part ('Backups' for D:\\OneDrive\\Backups), its drive for a drive alone: never the whole path."""
    if not folder:
        return ""
    w = PureWindowsPath(str(folder))
    return w.name or w.drive or "chosen"


def _backup_on_pc(name):
    """Whether a backup's file is still in the backups folder on this PC (a name alone, never a path)."""
    name = name or ""
    return bool(name) and Path(name).name == name and (BACKUP_DIR / name).is_file()


@app.get("/api/backup/status")
def backup_status():
    """The Backup page's extras (slice 9b), read from the audit trail's backup events (auditread.backups): the recent backups,
    newest first, each with whether its file is still in the backups folder; the newest backup of either kind (last, with
    whether it was encrypted: any backup counts, as Next up has it, owner 4 December) and the newest encrypted one; how many
    days old the newest is, and state: never, today, recent or stale (as many days old as the reminder in Setup's general
    settings, or more), or gone: the newest backup's file is no longer in the backups folder on this PC and it was never
    copied to a backup folder (last_gone; review R28), so "You are backed up" shows only while a backup file is there; the
    records and backup folders; how many documents the document check reads; and the copies made before program updates
    (before_update, review R42). Reads only."""
    c = con()
    b = auditread.backups(c)
    every = appsettings.get("backup_reminder_days")
    last = b["last"]
    days = (date.today() - date.fromisoformat(last["at"][:10])).days if last else None
    for x in b["recent"]:
        x["exists"] = _backup_on_pc(x["file"])
    # a backup known only from the activity log (no trail entry: made before the trail recorded backups) isn't judged; an
    # empty file counts as gone, as Next up has it (auditread.backup_missing, the one rule of the two)
    gone = auditread.backup_missing(last)
    state = "never" if last is None else "gone" if gone else "today" if days <= 0 else "stale" if days >= every else "recent"
    return jsonify({**b, "state": state, "days": days, "every": every, "last_gone": gone, "data_dir": str(DATA_DIR),
                    "backup_dir": SETTINGS.get("backup_dir") or "", "voucher_note": vouchers.BACKUP_NAME,
                    "voucher_note_missing": vouchers.missing_note(c),
                    "documents": c.execute("SELECT COUNT(*) FROM documents").fetchone()[0], "before_update": _before_update_copies()})


# The copies db.copy_before_update makes in the backups folder before a program update changes the records (review R42):
# full, unencrypted copies of records.db, named by when they were made. Listed on the Backup page, removed only there, one
# at a time, by the person; nothing removes them automatically.
BEFORE_UPDATE = re.compile(r"records-before-update-(\d{8})-(\d{6})\.db")


def _copy_version(path):
    """How many updates had run on a copy (PRAGMA user_version), read without changing it; None when it can't be read."""
    try:
        s = sqlite3.connect(str(path))  # the plain path, as db.records_version; query_only keeps it from writing anything
        try:
            s.execute("PRAGMA query_only = ON")
            return s.execute("PRAGMA user_version").fetchone()[0]
        finally:
            s.close()
    except sqlite3.Error:
        return None


def _before_update_copies():
    """The copies made before program updates, newest first: {copies: [{name, at, size, version, newest}], count, size}.
    A copy's time is the one in its name; version is how many updates had run on the records it holds."""
    copies = []
    for p in BACKUP_DIR.glob("records-before-update-*.db"):
        m = BEFORE_UPDATE.fullmatch(p.name)
        if not m or not p.is_file():
            continue
        d, t = m.groups()
        try:
            at = datetime.strptime(d + t, "%Y%m%d%H%M%S").isoformat()
        except ValueError:
            continue
        copies.append({"name": p.name, "at": at, "size": p.stat().st_size, "version": _copy_version(p), "newest": False})
    copies.sort(key=lambda x: x["at"], reverse=True)
    if copies:
        copies[0]["newest"] = True
    return {"copies": copies, "count": len(copies), "size": sum(x["size"] for x in copies)}


@app.post("/api/backup/before-update/remove")
def remove_before_update_copy():
    """Deletes one copy made before a program update ({name}: its file name alone, never a path), for good: the page asks
    first. The newest is removed only this way too; nothing is ever removed automatically (review R42)."""
    b = _body()
    name = b.get("name") if isinstance(b.get("name"), str) else ""
    if not name or Path(name).name != name or not BEFORE_UPDATE.fullmatch(name):
        return err("That isn't a copy made before an update.")
    target = BACKUP_DIR / name
    if not target.is_file():
        return err("That copy is no longer in the backups folder. Show the Backup page again.", 404)
    size = target.stat().st_size
    c = con()
    db.log(c, f"Removed the copy of the records made before an update: backups\\{name}")
    audit.event(c, "backup_removed", name, {"file": name, "size": size})
    try:
        target.unlink()
    except OSError as ex:  # still there (open in another program): nothing noted
        c.rollback()
        return err(f"The copy wasn't removed: {ex}", 409)
    c.commit()
    return jsonify({"removed": name, "before_update": _before_update_copies()})


@app.post("/api/settings/backup-dir")
def set_backup_dir():
    """Where encrypted backups are also copied (empty: nowhere). An absolute Windows path outside the records folder,
    made if it doesn't exist. Saved in settings.json with the other keys kept."""
    b = request.get_json(silent=True)
    path = b.get("backup_dir") if isinstance(b, dict) else None
    path = path.strip().strip('"') if isinstance(path, str) else None
    if path is None:
        return err("Give the folder as text.")
    if path:
        w = PureWindowsPath(path)
        if not (w.drive and w.root):
            return err("Give the full path of the folder, starting with the drive letter, for example D: and then the folders.")
        here, there = os.path.normcase(os.path.realpath(DATA_DIR)), os.path.normcase(os.path.realpath(path))  # junctions followed
        if there == here or there.startswith(here + os.sep):
            return err("Choose a folder outside the records folder, so a backup is not kept beside what it protects.")
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
        except OSError as ex:
            return err(f"That folder can't be used: {ex}")
    saved = json.loads(config.SETTINGS_FILE.read_text(encoding="utf-8")) if config.SETTINGS_FILE.exists() else {}
    before = SETTINGS.get("backup_dir") or ""
    saved["backup_dir"] = path
    config.save_settings(saved)
    SETTINGS["backup_dir"] = path
    c = con()
    db.log(c, f"Backup folder set to {path}" if path else "Backup folder cleared")
    if path:  # the voucher numbers' note is kept there too, and a newer one found there is counted on from (review R6)
        raised = vouchers.folder_set(c)
        if raised:
            db.log(c, f"Voucher numbers: {len(raised)} series count on from the note in the backup folder, so no number is given twice")
    audit.event(c, "settings", "backup_dir", {"before": before, "after": path})
    c.commit()
    return jsonify({"backup_dir": path})


@app.post("/api/settings/sql-exports-dir")
def set_sql_exports_dir():
    """The folder Fetch from SQL exports reads (empty: the Downloads folder of whoever runs the app). It must exist;
    nothing in it is ever changed. Saved in settings.json with the other keys kept."""
    b = request.get_json(silent=True)
    path = b.get("sql_exports_dir") if isinstance(b, dict) else None
    path = path.strip().strip('"') if isinstance(path, str) else None
    if path is None:
        return err("Give the folder as text.")
    if path:
        w = PureWindowsPath(path)
        if not (w.drive and w.root):
            return err("Give the full path of the folder, starting with the drive letter, for example C: and then the folders.")
        if not Path(path).is_dir():
            return err("That folder can't be found. Check the path, or leave it empty to use your Downloads folder.")
    saved = json.loads(config.SETTINGS_FILE.read_text(encoding="utf-8")) if config.SETTINGS_FILE.exists() else {}
    before = SETTINGS.get("sql_exports_dir") or ""
    saved["sql_exports_dir"] = path
    config.save_settings(saved)
    SETTINGS["sql_exports_dir"] = path
    c = con()
    db.log(c, f"SQL exports folder set to {path}" if path else "SQL exports folder set back to the Downloads folder")
    audit.event(c, "settings", "sql_exports_dir", {"before": before, "after": path})
    c.commit()
    return jsonify({"sql_exports_dir": sqlfetch.folder_of(SETTINGS), "default": not path})


def _setup_call(fn, preview=None, books=False, after=None):
    """Runs a Setup change; a refusal comes back as its plain sentence. preview: the change is made, what it did is
    returned, and it is all undone. books: the change may alter which bank account's books count a payment (bank
    accounts added, put back, their currency or the cash book changed): it is refused when a signed-off month's book
    figures would change (recon.refuse_figures_changed), as such a month is locked. An Undo the change offered
    (undo.offer) goes back as the reply's undo key once it is kept; a preview or a refusal carries none. after(c, out):
    what the reply says once the change is kept (the undo's own entry)."""
    c = con()
    try:
        if books:
            before = recon.signed_figures(c)
            sole, ids = recon.sole_map(c), [r[0] for r in c.execute("SELECT id FROM accounts")]
        out = fn(c)
        if books and recon.signed_figures(c) != before:
            # A new account in a currency (added, put back, switched to it) stops the company's one account there from
            # counting the payments with no account: they are set to that account, which their books already counted
            # them in, so nothing signed off moves. What still moves (an account with signed-off months stopped,
            # deleted or switched to another currency, the cash book changed) is refused.
            recon.pin_no_account(c, sole, ids)
            recon.refuse_figures_changed(c, before, "a change in Setup that alters its book figures (which account counts a "
                                                    "payment with none of its own, which is the cash book, whether the company is kept "
                                                    "in SQL Account, or its first month tracked) can't be saved")
    except recon.ReconError as x:
        c.rollback()
        rulebook.forget(c)
        checklistbook.forget(c)
        undo.forget(c)
        return err(str(x), 409)
    except masters.Refused as x:
        c.rollback()
        rulebook.forget(c)
        checklistbook.forget(c)
        undo.forget(c)
        entry = getattr(x, "entry", None)  # an Undo refused for a later change: which entry it is
        return (jsonify({"error": str(x), "entry": entry}), x.status) if entry else err(str(x), x.status)
    except sqlite3.IntegrityError as x:  # a check the records make that Setup's own missed: refused, never a 500
        c.rollback()
        rulebook.forget(c)
        checklistbook.forget(c)
        undo.forget(c)
        return err(f"The records refuse this change ({x}), so nothing was saved.", 409)
    except Exception:  # anything else is still a 500, but what it half-made is undone first, so caches reload from kept rows
        c.rollback()
        rulebook.forget(c)
        checklistbook.forget(c)
        undo.forget(c)
        raise
    if preview:
        c.rollback()
        rulebook.forget(c)
        checklistbook.forget(c)
        undo.forget(c)
        return jsonify({**out, "preview": True})
    c.commit()
    if after:
        out = after(c, out)
    u = undo.reply(c)
    if u:
        out = {**out, "undo": u}
    return jsonify(out if preview is None else {**out, "preview": False})


def _out_types(c):
    """The money-out payment types in use: what a new recurring payment may default to."""
    R = rulebook.get(c)
    return {k: t["label"] for k, t in R.types.items() if t["active"] and t["direction"] == "out"}


@app.get("/api/setup/required")
def setup_required():
    eid = request.args.get("entity", type=int)
    month = request.args.get("month") or None  # the payroll month the grid is asked for (default: the one a change starts from)
    return _setup_call(lambda c: masters.required_view(c, eid, month))


@app.post("/api/setup/required")
def setup_required_save():
    """One payment type ({payment_type, entity_id, docs, from_month}), or several at once ({entity_id, from_month,
    changes, preview}: masters.required_save_many; preview makes the change, says what it would do and undoes it). Either
    is one change of the audit trail, with the reason sent."""
    b = _body()

    def offered(c, out, eid):  # one Undo for the save (batch 7 C1)
        undo.offer(c, "required.saved", [{"tbl": "required_sets", "key": 0, "entity_id": eid, "name": "Required documents"}], eid)
        return out
    if "changes" in b:
        # Which company must be said as it is: a value read as none would change every company's documents.
        eid = b.get("entity_id")
        if "entity_id" not in b or not (eid is None or type(eid) is int):
            return err("Say which company the change is for, or every company.")
        return _setup_call(lambda c: offered(c, {"ok": True, "affected": masters.required_save_many(c, eid, b.get("from_month"), b.get("changes"))}, eid),
                           preview=b.get("preview") is True)
    eid = b.get("entity_id") if isinstance(b.get("entity_id"), int) and not isinstance(b.get("entity_id"), bool) else None
    return _setup_call(lambda c: offered(c, {"ok": True, "affected": masters.required_save(
        c, b.get("payment_type"), eid, b.get("docs"), b.get("from_month"))}, eid))


@app.get("/api/setup/checklist")
def setup_checklist():
    eid = request.args.get("entity", type=int)
    return _setup_call(lambda c: monthly.checklist_view(c, eid))


@app.post("/api/setup/checklist")
def setup_checklist_save():
    b = _body()
    if b.get("action") in ("stop", "use", "delete"):
        _reason()

    def run(c):
        it = c.execute("SELECT * FROM checklist_items WHERE id = ?", (b.get("item_id"),)).fetchone() if b.get("action") == "delete" and type(b.get("item_id")) is int else None
        out = monthly.checklist_save(c, b)
        if it:  # an item deleted: its Undo puts it back (restore.put_back), as Show deleted does
            undo.offer(c, "setup.deleted", [{"tbl": "checklist_items", "key": it["id"], "entity_id": it["entity_id"], "name": f"Checklist item {it['name']}"}],
                       it["entity_id"])
        elif b.get("action") != "delete":  # added, changed, stopped, used again, copied or started (batch 7 C1)
            eid = b.get("entity_id")
            now = c.execute("SELECT name FROM checklist_items WHERE id = ?", (out["item_id"],)).fetchone() if out.get("item_id") else None
            code = c.execute("SELECT code FROM entities WHERE id = ?", (eid,)).fetchone()
            undo.offer(c, "checklist.saved", [{"tbl": "checklist_items", "key": out.get("item_id") or 0, "entity_id": eid,
                                               "name": f"Checklist item {now[0]}" if now else f"The checklist of {code[0] if code else 'the company'}"}], eid)
        return out
    return _setup_call(run, preview=b.get("preview") is True)


@app.get("/api/setup/reminders")
def setup_reminders():
    return _setup_call(monthly.reminders_view)


@app.post("/api/setup/reminders")
def setup_reminders_save():
    b = _body()
    if b.get("action") in ("stop", "use", "delete"):
        _reason()

    def run(c):
        p = c.execute("SELECT * FROM people_tasks WHERE id = ?", (b.get("id"),)).fetchone() if b.get("action") == "delete" and type(b.get("id")) is int else None
        out = monthly.reminders_save(c, b)
        if p:  # a reminder deleted: its Undo puts it back (restore.put_back)
            undo.offer(c, "setup.deleted", [{"tbl": "people_tasks", "key": p["id"], "entity_id": None, "name": f"Reminder {p['key']}"}])
        elif b.get("action") != "delete" and out.get("id"):  # added, changed, stopped or used again (batch 7 C1)
            now = c.execute("SELECT key FROM people_tasks WHERE id = ?", (out["id"],)).fetchone()
            undo.offer(c, "reminders.saved", [{"tbl": "people_tasks", "key": out["id"], "entity_id": None,
                                               "name": f"Reminder {now[0]}" if now else "The reminder"}])
        return out
    return _setup_call(run, preview=b.get("preview") is True)


@app.post("/api/undo")
def undo_change():
    """The Undo of a change's message ({offers: [ids]}): the change put back as it was, in one new entry of the audit
    trail, or refused with nothing changed (undo.apply). The body carries no values."""
    b = _body()
    ids = b.get("offers")
    c = con()
    books = False
    try:
        books = any(r["tbl"] in ("accounts", "entities") for o in undo.load(c, ids) for r in o["refs"])
    except masters.Refused:
        pass  # said by the apply below, as a refusal

    def after(c, out):
        n = c.execute("SELECT t.id FROM audit_row r JOIN audit_tx t ON t.token = r.token WHERE r.tbl = 'undo' AND r.op = 'event' "
                      "AND r.row_key = (SELECT token FROM undo_offers WHERE id = ?)", (ids[0],)).fetchone()
        entry = n[0] if n else None
        return {"ok": True, "entry": entry, "words": undo.words(out, entry), "gone": out["kind"] in undo.TAKEN_OFF or bool(out.get("taken_off")),
                **({"removed": out["removed"]} if out.get("removed") else {})}
    try:
        return _setup_call(lambda c: undo.apply(c, ids), books=books, after=after)
    finally:
        appsettings.load(con())  # General settings put back, or a refusal after they were written: the cache follows the records


@app.post("/api/setup/guess_words/try")
def setup_guess_try():
    """Setup's "Try a voucher description": the first guess that matches the text typed and the type a money-out SQL voucher
    with that description would be added with, by the same matching as adding one (_guess_category, _voucher_type). The
    guess is named by its place among all of them in order, stopped ones counted, as the list numbers them. It only reads;
    the text travels in the body, so a voucher's words stay out of addresses."""
    text = _body().get("text")
    if not isinstance(text, str):
        return err("Type a voucher description.")
    c = con()
    book, R = checklistbook.get(c), rulebook.get(c)
    added = _voucher_type(c, text)
    out = {"rule_id": None, "payment_type": added, "label": R.label(added)}
    found = book.guess_match(text)
    if found:
        i, words = found
        rid, cat = book.guess_ids[i], book.guess[i][1]
        order = [r[0] for r in c.execute("SELECT id FROM guess_words ORDER BY sort, id")]
        name = c.execute("SELECT label FROM guess_words WHERE id = ?", (rid,)).fetchone()[0]
        out.update(rule_id=rid, rule_name=name, position=order.index(rid) + 1, words=words, rule_type=cat, rule_type_label=R.label(cat))
    return jsonify(out)


@app.post("/api/setup/<kind>/order")
def setup_order(kind):
    """The Move grip of a list of matching words: the new order of all its rules ({ids, was, moved}), saved as their Order
    field (masters.reorder). No reason is asked, as editing the Order field asks none."""
    b = _body()

    def run(c):
        out = masters.reorder(c, kind, b.get("ids"), b.get("was"), b.get("moved"))
        moved = b.get("moved") if type(b.get("moved")) is int else None
        s = masters.spec(kind)
        undo.offer(c, "setup.order", [{"tbl": s["table"], "key": moved or 0, "entity_id": None, "name": f"The order of the {s['plural']}"}])
        return out
    return _setup_call(run)


@app.post("/api/setup/<kind>/paste")
def setup_paste(kind):
    b = _body()

    def run(c):
        out = partybook.paste(c, kind, b)
        if kind in partybook.HEADINGS:  # one Undo for the whole list (batch 7 C1): what it added deleted, what it changed saved back
            s = masters.spec(kind)
            eid = None if kind == "parties" and b.get("scope") == "all" else b.get("entity_id")
            undo.offer(c, "setup.pasted", [{"tbl": s["table"], "key": 0, "entity_id": eid, "name": f"The pasted {s['plural']}"}], eid)
        return out
    return _setup_call(run, preview=b.get("preview") is True)


@app.get("/api/setup/types")
def setup_types():
    return jsonify(masters.types())


@app.get("/api/setup/settings")
def setup_settings():
    return jsonify({"values": appsettings.values(), "fields": appsettings.fields(_out_types(con()))})


@app.patch("/api/setup/settings")
def setup_settings_save():
    b = _body()

    def run(c):
        try:
            v = appsettings.check(b.get("values") if isinstance(b.get("values"), dict) else {}, _out_types(c))
        except ValueError as x:
            raise masters.Refused(str(x))
        v = {k: x for k, x in v.items() if x != appsettings.get(k)}
        if "cycle_rollover_day" in v:  # filed months never change: a new day that would move what is in one is refused
            moves = db.cycle_day_moves_filed(c, v["cycle_rollover_day"])
            if moves:
                raise masters.Refused(
                    "Payroll month runs until: months already filed would change, so nothing was saved. With the new day "
                    + "; ".join(moves[:3]) + (f"; and {len(moves) - 3} more" if len(moves) > 3 else "")
                    + ". Reopen those months first if it really must change.", 409)
        if v:
            appsettings.save(c, v)
            db.log(c, "Changed general settings: " + ", ".join(appsettings.SPEC[k][1].lower() for k in v))
            undo.offer(c, "settings.saved", [{"tbl": "app_settings", "key": k, "entity_id": None, "name": "General settings"} for k in v])
        return {"values": appsettings.values()}
    try:
        return _setup_call(run)  # values are checked before anything is saved
    finally:
        appsettings.load(con())  # the cache follows what was kept, also when the save was refused after it was written


@app.get("/api/setup/export")
@audited_read("setup export")
def setup_export():
    """setup.json (setupfile.export): ?what=template (the rules, with the starter checklist of ?entity= or the one new
    companies get) or ?what=full (everything; &payees=1 adds the recurring payments). Opening it is kept in the trail."""
    what = request.args.get("what", "template")
    try:
        data = setupfile.export(con(), what, payees=request.args.get("payees") == "1",
                                entity_id=request.args.get("entity", type=int) if what == "template" else None)
    except masters.Refused as x:
        return err(str(x), x.status)
    body = json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
    name = f"Setup {'template' if what == 'template' else 'everything'} {date.today():%Y-%m-%d}.json"
    return send_file(io.BytesIO(body), mimetype="application/json", as_attachment=True, download_name=name)


@app.get("/api/setup/import")
def setup_import_state():
    """Whether a setup file can be imported: only into records holding no company data yet (setupfile.holding)."""
    held = setupfile.holding(con())
    return jsonify({"empty": not held, "holding": held})


@app.post("/api/setup/import")
def setup_import():
    """Imports setup.json ({setup, preview, reason}) into new records, all or nothing; a preview makes the import and
    undoes it to show what it would add. The trail shows it as an import, with the reason."""
    b = _body()
    preview = b.get("preview") is True
    if not preview:
        _reason()
    try:
        return _setup_call(lambda c: setupfile.load(c, b.get("setup"), preview=preview), preview=preview)
    finally:
        appsettings.load(con())  # the settings the import saved went into the cache: it follows what was kept


@app.get("/api/setup/restore")
def setup_deleted():
    """The records of a Setup section (?kind=, ?entity= for one kept per company) deleted in this app and not put back,
    each with why it can't be put back now, if it can't (restore.deleted)."""
    return _setup_call(lambda c: restore.deleted(c, request.args.get("kind"), request.args.get("entity", type=int)))


@app.post("/api/setup/restore/<int:row_id>")
def setup_restore(row_id):
    """Puts back the record the trail's delete row row_id removed ({preview, reason}): a preview makes the change and
    undoes it, to show what it would do; otherwise a reason is asked. Refused with a plain reason (restore.put_back)."""
    b = _body()
    preview = b.get("preview") is True
    if not preview:
        _reason()
    def run(c):
        out = restore.put_back(c, row_id)
        if out["table"] in undo.SETUP_TABLES and out["table"] != "payees":
            row = c.execute(f"SELECT * FROM {out['table']} WHERE id = ?", (out["id"],)).fetchone()
            eid = out["id"] if out["table"] == "entities" else (row["entity_id"] if row and "entity_id" in row.keys() else None)
            undo.offer(c, "setup.put_back", [{"tbl": out["table"], "key": out["id"], "entity_id": eid, "name": f"{out['label']} {out['name']}"}], eid)
        return out
    return _setup_call(run, preview=preview, books=True)


@app.get("/api/setup/<kind>")
def setup_list(kind):
    eid = request.args.get("entity", type=int)
    return _setup_call(lambda c: masters.listing(c, kind, eid))


@app.get("/api/setup/<kind>/<int:rid>")
def setup_record(kind, rid):
    return _setup_call(lambda c: masters.record(c, kind, rid))


@app.post("/api/setup/<kind>")
def setup_create(kind):
    b = _body()

    def run(c):
        rid = masters.create(c, kind, b.get("fields"), entity_id=b.get("entity_id") if isinstance(b.get("entity_id"), int) else None)
        _offer_setup(c, "setup.added", kind, rid)
        return {"id": rid, **masters.record(c, kind, rid)}
    return _setup_call(run, books=kind in ("accounts", "entities"))


def _setup_ref(c, kind, rid):
    """A Setup record as an Undo names it: its table, id, company and name (masters.KINDS)."""
    s = masters.spec(kind)
    r = c.execute(f"SELECT * FROM {s['table']} WHERE id = ?", (rid,)).fetchone()
    cols = r.keys() if r else []
    eid = rid if kind == "entities" else (r["entity_id"] if r and "entity_id" in cols else None)
    return {"tbl": s["table"], "key": rid, "entity_id": eid,
            "name": f"{s['label']} {r[s['name_field']]}" if r and r[s["name_field"]] else s["label"]}


def _offer_setup(c, undo_kind, kind, rid):
    ref = _setup_ref(c, kind, rid)
    undo.offer(c, undo_kind, [ref], ref["entity_id"])


@app.patch("/api/setup/<kind>/<int:rid>")
def setup_update(kind, rid):
    b = _body()

    def run(c):
        cash = c.execute("SELECT cash_book FROM accounts WHERE id = ?", (rid,)).fetchone() if kind == "accounts" else None
        notes = masters.update(c, kind, rid, b.get("fields"))
        moved = cash is not None and c.execute("SELECT cash_book FROM accounts WHERE id = ?", (rid,)).fetchone()[0] != cash[0]
        if not moved:  # the cash book moved: making the other account it again is how it goes back
            _offer_setup(c, "setup.saved", kind, rid)
        return {**masters.record(c, kind, rid), "notes": notes}
    return _setup_call(run, books=kind in ("accounts", "entities"))


@app.post("/api/setup/<kind>/<int:rid>/<act>")
def setup_active(kind, rid, act):
    if act not in ("stop", "use"):
        return err("There is no such action.", 404)
    _reason()

    def run(c):
        masters.set_active(c, kind, rid, act == "use")
        _offer_setup(c, "setup.used" if act == "use" else "setup.stopped", kind, rid)
        return masters.record(c, kind, rid)
    return _setup_call(run, books=kind in ("accounts", "entities"))


@app.delete("/api/setup/<kind>/<int:rid>")
def setup_delete(kind, rid):
    _reason()

    def run(c):
        ref = _setup_ref(c, kind, rid)
        masters.delete(c, kind, rid)
        undo.offer(c, "setup.deleted", [ref], ref["entity_id"])
        return {"ok": True}
    return _setup_call(run, books=kind in ("accounts", "entities"))


# ---------- printed invoices (invoicepdf) ----------

def _refused_page(message, status):
    """A refusal shown in the tab the PDF or zip was opened in: the sentence, as a small page."""
    from html import escape
    body = (f"<!doctype html><meta charset='utf-8'><title>Not printed</title><body style='font-family:sans-serif;margin:2em'>"
            f"<p>{escape(message)}</p></body>")
    return make_response(body, status, {"Content-Type": "text/html; charset=utf-8"})


@app.get("/api/invoices/<int:sid>/check")
def invoice_check(sid):
    """Whether an SQL document's invoice can be printed: its file name, what it notes (with any line too long to print
    in full) and the settings missing."""
    c = con()
    try:
        doc = invoicepdf.document(c, sid)
        cuts = []
        invoicepdf.render(doc, cut=cuts)
    except invoicepdf.InvoiceError as x:
        return err(str(x), x.status)
    notes = doc["notes"] + invoicepdf.cut_notes(cuts, doc["entity_code"])
    return jsonify({"ok": True, "kind": doc["kind"], "file": invoicepdf.file_name(doc), "notes": notes, "missing": doc["missing"],
                    "fonts": invoicepdf.font_notes()})


@app.get("/api/invoices/<int:sid>.pdf")
@audited_read("invoice")
def invoice_pdf(sid):
    """One customer invoice, debit note or credit note, or self-billed e-Invoice, as PDF, shown in the browser (?download=1 saves it)."""
    c = con()
    try:
        doc = invoicepdf.document(c, sid)
        data = invoicepdf.render(doc)
    except invoicepdf.InvoiceError as x:
        return _refused_page(str(x), x.status)
    return send_file(io.BytesIO(data), mimetype="application/pdf", download_name=invoicepdf.file_name(doc),
                     as_attachment=request.args.get("download") == "1")


@app.get("/api/invoices/month.zip")
@audited_read("invoices")
def invoices_zip():
    """Every customer invoice, debit note and credit note (kind=customer) or self-billed e-Invoice (kind=self_billed) of a
    company's month, zipped (each file named by its doc no., so they sort by it),
    with a list of those that couldn't be printed and why."""
    c = con()
    e = entity(c, id_from(request.args.get("entity") or request.args.get("entity_id") or ""))
    month = month_from(request.args.get("month"))
    kind = request.args.get("kind", "customer")
    try:
        data, _printed, _skipped = invoicepdf.month_zip(c, e, month, kind)
    except invoicepdf.InvoiceError as x:
        return _refused_page(str(x), x.status)
    what = "Invoices" if kind == "customer" else "Self-billed invoices"
    return send_file(io.BytesIO(data), mimetype="application/zip", as_attachment=True,
                     download_name=f"{e['code']} {what} {month}.zip")


@app.get("/api/einvoices")
def einvoices():
    """Accounting › e-Invoices: a company's e-Invoices issued, received and self-billed, the valid ones received that SQL's
    books don't have, the copies of MyInvois read, and what its printed invoices lack (einvoicebook.lists). Read-only."""
    c = con()
    e = entity(c, id_from(request.args.get("entity") or request.args.get("entity_id") or ""))
    out = einvoicebook.lists(c, e)
    months = invoicepdf.print_months(c, e["id"]) if out["printing"] else {}
    # How many documents each month's zip holds, as the zip itself counts them (invoicepdf.month_documents).
    counts = {k: {m: len(invoicepdf.month_documents(c, e["id"], m, k)) for m in months.get(k, [])} for k in invoicepdf.KINDS}
    out["print"] = ({"missing": invoicepdf.missing_settings(c, e), "months": months, "counts": counts,
                     "fonts": invoicepdf.font_notes(), "too_long": invoicepdf.setup_cuts(c, e)} if out["printing"] else None)
    return jsonify(out)


@app.get("/api/export/einvoices.xlsx")
@audited_read("e-Invoices export")
def export_einvoices():
    """The e-Invoices page's lists as an Excel file, for a month (month=YYYY-MM) or every month (no month)."""
    c = con()
    e = _entity_arg(c)
    month = month_from(request.args["month"]) if request.args.get("month") else None
    return send_file(io.BytesIO(reports.workbook_bytes(einvoicebook.workbook(c, e, month))), mimetype=XLSX, as_attachment=True,
                     download_name=einvoicebook.report_name(e, month))


def _print_settings(c, e):
    e = dict(e)
    return {"logo": e.get("logo_sha256"), "signature": e.get("signature_sha256"), "missing": invoicepdf.missing_settings(c, e),
            "fonts": invoicepdf.font_notes(), "too_long": invoicepdf.setup_cuts(c, e)}


@app.get("/api/setup/entities/<int:rid>/print")
def setup_print(rid):
    """What a company's printed invoices have and lack: its logo and signature (their fingerprints) and the settings
    missing, in words."""
    c = con()
    return jsonify(_print_settings(c, entity(c, rid)))


@app.get("/api/setup/entities/<int:rid>/image/<which>")
def setup_image_file(rid, which):
    c = con()
    p = invoicepdf.image_path(entity(c, rid), which) if which in invoicepdf.IMAGES else None
    if not p:
        abort(404)
    return send_file(p)


@app.post("/api/setup/entities/<int:rid>/image/<which>")
def setup_image(rid, which):
    """Uploads the company's logo or signature for its invoices (PNG or JPEG, at most 2 MB)."""
    f = request.files.get("file")
    if not f or not f.filename:
        return err("Choose an image to upload.")
    c = con()
    e = entity(c, rid)
    try:
        invoicepdf.store_image(c, e, which, f.filename, f.read())
        _offer_image(c, e, which)
    except invoicepdf.InvoiceError as x:
        c.rollback()
        undo.forget(c)
        return err(str(x), x.status)
    c.commit()
    return jsonify({**_print_settings(c, entity(c, rid)), **_undo_key(c)})


def _offer_image(c, e, which):
    """The Undo of a logo or signature uploaded or taken off (batch 7 C1): the company's image as it was (the files stay)."""
    undo.offer(c, "image.saved", [{"tbl": "entities", "key": e["id"], "entity_id": e["id"],
                                   "name": f"The {which} on {e['code']}'s invoices"}], e["id"])


@app.delete("/api/setup/entities/<int:rid>/image/<which>")
def setup_image_remove(rid, which):
    """Takes the logo or signature off the company's invoices; the file stays in the records folder."""
    c = con()
    e = entity(c, rid)
    try:
        invoicepdf.clear_image(c, e, which)
        _offer_image(c, e, which)
    except invoicepdf.InvoiceError as x:
        c.rollback()
        undo.forget(c)
        return err(str(x), x.status)
    c.commit()
    return jsonify({**_print_settings(c, entity(c, rid)), **_undo_key(c)})


@app.get("/api/setup/entities/<int:rid>/sql-names")
def setup_sql_names(rid):
    """The company names SQL prints on its exports that the owner confirmed as this company's (Take it for on the SQL
    page), each with when and by whom (sqlfetch.names_of)."""
    c = con()
    entity(c, rid)
    return jsonify({"ready": sqlfetch.names_ready(c), "names": sqlfetch.names_of(c, rid)})


@app.delete("/api/setup/entities/<int:rid>/sql-names/<int:nid>")
def setup_sql_name_remove(rid, nid):
    """Removes one of them (sqlfetch.forget): the next Fetch holds files printing that name again, until the owner
    takes them for a company again. Nothing already imported changes."""
    c = con()
    entity(c, rid)
    try:
        name = sqlfetch.forget(c, rid, nid)
        undo.offer(c, "names.removed", [{"tbl": "sql_company_names", "key": nid, "entity_id": rid, "name": f"The printed company name \"{name}\""}], rid)
    except sqlfetch.FetchError as ex:
        c.rollback()
        undo.forget(c)
        return err(str(ex))
    c.commit()
    return jsonify({"removed": name, "ready": sqlfetch.names_ready(c), "names": sqlfetch.names_of(c, rid), **_undo_key(c)})


@app.get("/api/audit/status")
def audit_status():
    """The audit trail's state: entries, changes made outside the app waiting to be accepted and the head-file check;
    with ?quick=1 (the Overview) only those, else also a check of the last 200 entries."""
    c = con()
    st = audit.status(c)
    if request.args.get("quick"):
        return jsonify(st)
    last = c.execute("SELECT after, at FROM audit_row WHERE tbl = 'audit' AND row_key = 'check' ORDER BY id DESC LIMIT 1").fetchone()
    # the last full check, with when it was run (the page says "last checked 11 Nov")
    return jsonify({**st, "check": audit.verify(c, last=200),
                    "last_full_check": {**json.loads(last[0]), "at": last[1]} if last else None})


def _trail_filters():
    a = request.args
    f = {"q": (a.get("q") or "").strip()[:200], "source": a.get("source") or None, "tbl": a.get("tbl") or None,
         "rec": a.get("rec") or None, "before_id": a.get("before_id", type=int)}
    for k in ("from", "to"):
        f[k] = iso_day(a.get(k)) if a.get(k) else None
    eid = a.get("entity_id", type=int)
    f["entity_id"] = eid
    if f["source"] and f["source"] not in auditread.SOURCES:
        abort(make_response(*err("That isn't a source of changes.")))
    if f["tbl"] and f["tbl"] not in auditread.TABLE_LABELS:
        abort(make_response(*err("That isn't a kind of record.")))
    if f["rec"] and f["rec"] not in auditread.RECORD_GROUPS:
        abort(make_response(*err("That isn't a kind of record.")))
    return f


@app.get("/api/audit")
def audit_entries():
    """Audit trail entries, newest first: filters from, to, entity_id, tbl (one table), rec (a kind of record of the page's
    Record filter), source, q; before_id for the next page. labels.records: the Record filter's kinds, in its order."""
    labels = {"tables": {k: v[0] for k, v in auditread.TABLE_LABELS.items()}, "sources": auditread.SOURCES,
              "records": [[k, v[0]] for k, v in auditread.RECORD_GROUPS.items()]}
    return jsonify({**auditread.entries(con(), _trail_filters()), "labels": labels})


@app.get("/api/audit/tx/<int:tid>")
def audit_entry(tid):
    out = auditread.entry(con(), tid, show=bool(request.args.get("show")))
    if out:
        restore.mark(con(), out["changes"])  # a deleted Setup record can be put back from here
    return jsonify(out) if out else err("There is no such entry.", 404)


@app.get("/api/audit/record/<tbl>/<key>")
def audit_record(tbl, key):
    """One record's history (a payment, a recurring payment, a budget line...)."""
    if tbl not in auditread.TABLE_LABELS or len(key) > 100:
        return err("That isn't a record.", 404)
    out = auditread.history(con(), tbl, key, show=bool(request.args.get("show")))
    restore.mark(con(), out["changes"])
    return jsonify(out)


@app.get("/api/audit/outside")
def audit_outside():
    return jsonify(auditread.outside(con(), show=bool(request.args.get("show"))))


@app.post("/api/audit/check")
def audit_check():
    """The full check: every entry's fingerprint, the triggers, the head file, and each record against the trail.
    Recorded in the trail."""
    c = con()
    out = auditread.check(c)
    db.log(c, "Checked the audit trail: " + ("every entry checks out and every record matches it" if out["ok"] else
           f"{len(out['problems']) + out['replay']['count']} problem(s) found"))
    entries = events.counted(out["checked"], "entry", "entries")
    if out["ok"]:
        events.raise_(c, "audit_check", None, go={"view": "trail"}, entries=entries)
    else:
        events.raise_(c, "audit_check_bad", None, go={"view": "trail"}, entries=entries,
                      problems=events.counted(len(out["problems"]) + out["replay"]["count"], "problem"))
    c.commit()
    return jsonify(out)


@app.get("/api/audit/export.xlsx")
@audited_read("audit trail export")
def audit_export():
    """The entries the filters find, as an Excel file: one row per field changed. Bank details and account numbers are
    left masked unless show=1."""
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font
    c = con()
    rows, cut = auditread.export_rows(c, _trail_filters(), show=bool(request.args.get("show")))
    wb = Workbook()
    ws = wb.active
    ws.title = "Audit trail"
    ws.append(auditread.EXPORT_HEAD)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for r in rows:
        ws.append([ILLEGAL_CHARACTERS_RE.sub("�", v) if isinstance(v, str) else v for v in r])  # control characters
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str) and cell.value[:1] in ("=", "+", "-", "@"):
                cell.data_type = "s"  # text as it is, never a formula (as the month report does)
    if cut:
        ws.append(["Only the newest 5,000 entries are in this file. Choose earlier dates to export the rest."])
    ws.freeze_panes = "A2"
    for col, width in zip("ABCDEFGHIJKLMN", (19, 14, 12, 9, 50, 30, 7, 10, 18, 30, 10, 22, 24, 24)):
        ws.column_dimensions[col].width = width
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"Audit trail {date.today():%Y-%m-%d}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/api/audit/accept-outside")
def audit_accept_outside():
    """Seals the changes made to records.db outside this app into the trail, with the reason typed (required)."""
    b = _body()
    reason, upto = b.get("reason"), b.get("upto_id")
    if not isinstance(reason, str) or not reason.strip():
        return err("Say why these changes were made outside the app.")
    if not isinstance(upto, int) or isinstance(upto, bool):
        return err("Say which changes were checked: open the audit trail again and accept from there.")
    c = con()
    n = audit.accept_outside(c, reason.strip()[:500], upto=upto)
    c.commit()
    return jsonify({"accepted": n})


# ---------- notifications (slice 10, hrp/events.py) ----------

@app.get("/api/events")
def events_list():
    """A page of notifications, newest first (before: the last id shown, for the next 50), each with its company's code and
    whether it is unread; the computed rows on top of the first page. {rows, unread, more, total}. Reads only."""
    limit = request.args.get("limit", default=events.PAGE_SIZE, type=int) or events.PAGE_SIZE
    return jsonify(events.listing(con(), request.args.get("before", type=int), max(1, min(limit, 200))))


@app.get("/api/events/count")
def events_count():
    """How many notifications are unread: the bell's number. Reads only."""
    return jsonify({"unread": events.unread(con())})


@app.post("/api/events/read")
def events_read():
    """Marks notifications read for this person: {ids: [event ids, or a computed row's key]}; {all: true} marks every one and
    gives {was, now} back for Undo; {restore: was, if_now: now} puts the marks back, refused when they moved since. The read
    marker is kept out of the audit trail, so this writes no trail entry and no activity line."""
    b, c = _body(), con()
    if b.get("all") is True:
        out = events.mark_all(c)
        c.commit()
        return jsonify({**out, "unread": events.unread(c)})
    if "restore" in b:
        done = events.restore(c, b.get("restore"), b.get("if_now"))
        if done is None:
            return err("Those read marks can't be put back.")
        if not done:
            c.rollback()
            return err("Something was marked read since, so the read marks were left as they are.", 409)
        c.commit()
        return jsonify({"restored": True, "unread": events.unread(c)})
    ids = b.get("ids")
    if not isinstance(ids, list) or not ids or len(ids) > 500 or not all(
            isinstance(i, int) and not isinstance(i, bool) or isinstance(i, str) and len(i) < 100 for i in ids):
        return err("Say which notifications to mark as read.")
    events.mark(c, ids)
    c.commit()
    return jsonify({"unread": events.unread(c)})


@app.get("/api/activity")
def activity():
    """The activity log's last 200 lines, newest first, each with who: the person of the audit trail entry that added the line
    (None for a line from before the trail, or one added outside the app and not accepted yet)."""
    c = con()
    return jsonify(rows(c.execute("""SELECT a.*, (SELECT t.actor FROM audit_row r JOIN audit_tx t ON t.token = r.token
                                       WHERE r.tbl = 'activity' AND r.row_key = CAST(a.id AS TEXT) AND r.op = 'insert'
                                       ORDER BY r.id LIMIT 1) AS who
                                     FROM activity a ORDER BY a.id DESC LIMIT 200""")))


@app.get("/api/integrity")
def integrity():
    """Re-checks every stored document against its upload fingerprint."""
    c = con()
    # each problem says which it is: the file gone from its place, or there and changed since it was uploaded
    bad = [{**dict(d), "why": "changed since it was uploaded" if path_of(d).exists() else "missing"}
           for d in c.execute("SELECT * FROM documents") if not verify(d)]
    return jsonify({"checked": c.execute("SELECT COUNT(*) FROM documents").fetchone()[0], "problems": bad,
                    "at": datetime.now().isoformat(timespec="minutes")})


def audit_warnings(trail):
    """What start-up found in the audit trail that the user should know, in plain words (printed in the app window).
    Each is also recorded in the trail itself."""
    if not trail:
        return []
    out = []
    if trail["outside"]:
        out.append(f"{trail['outside']} change(s) to records.db were made outside this app. Accept them with a reason:\n"
                   '  .venv\\Scripts\\python -m hrp.trail accept "why they were made"')
    head = trail.get("head") or {}
    if head.get("kind") == "behind":
        out.append("records.db is older than the last entry recorded beside it. That is expected after restoring a backup;\n"
                   "  otherwise entries may have been removed.")
    if head.get("kind") == "rewritten":
        out.append("the last entry recorded beside records.db has a different fingerprint inside it: the trail may have been rebuilt.")
    if trail.get("triggers_repaired"):
        out.append(f"{len(trail['triggers_repaired'])} audit trigger(s) were missing or changed and have been put back. Unless the app\n"
                   "  was just updated, records.db was edited outside the app, and changes made meanwhile were not recorded.")
    if trail.get("late_sealed"):
        out.append(f"{trail['late_sealed']} change(s) left unsealed by an unexpected stop were sealed now.")
    return out


def already_running(port):
    """True when another copy of the app holds the port. On Windows two servers can otherwise share a port,
    and an old copy would keep answering some requests with outdated code."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        s.bind(("127.0.0.1", port))
        return False
    except OSError:
        return True
    finally:
        s.close()


def main():
    if already_running(SETTINGS["port"]):
        print(f"\n  HR Payments is already running at http://127.0.0.1:{SETTINGS['port']}.\n"
              "  Close the other HR Payments window first if you want to restart it.\n")
        return
    try:
        trail = db.init()
    except db.NewerRecords as ex:  # records saved by a newer program: nothing is opened or changed (review R32)
        print(f"\n  {ex}\n  Records folder: {DATA_DIR}\n")
        return
    for line in audit_warnings(trail):
        print("\n  Audit trail: " + line)
    print(f"\n  HR Payments is running at http://127.0.0.1:{SETTINGS['port']}\n  Records folder: {DATA_DIR}\n  Close this window to stop it.\n")
    app.run(host="127.0.0.1", port=SETTINGS["port"], debug=False, threaded=THREADED)


if __name__ == "__main__":
    main()
