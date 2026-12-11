"""Excel reports and the auditor package. Everything is built from the same helpers as the screens (db.payment_status,
db.status_word, db.payment_flag, db.task_status), so a word in a report is the word on the page. The budget's Excel has a
builder of its own (budgetexcel.py)."""
import hashlib
import io
import os
import re
import zipfile
from datetime import date, datetime, timedelta

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties

from . import auditpack, auditread, budget as stored, db, rulebook, rules, vouchers
from .config import EXPORTS_DIR
from .docstore import path_of, safe
from pathlib import Path

MONEY = "#,##0.00"
DAY = "yyyy-mm-dd"
BOLD = Font(bold=True)
OUT, IN = "Money out", "Money in"


def _short(t, R):
    return R.doc_label(t).split(" (")[0].split(" /")[0]


def _day(iso):
    return date.fromisoformat(iso) if iso else None


def _put(ws, row, col, value, fmt=None, bold=False):
    c = ws.cell(row=row, column=col, value=value)
    if isinstance(value, str) and value.startswith("="):
        c.data_type = "s"  # text from the records is never a formula
    if fmt:
        c.number_format = fmt
    if bold:
        c.font = BOLD
    return c


def _formula(ws, row, col, text, bold=True):
    c = ws.cell(row=row, column=col, value=text)
    c.number_format = MONEY
    if bold:
        c.font = BOLD
    return c


def _table(ws, top, headers, rows, widths, fmts=None):
    """Writes a header row at row top and the rows under it: bold header, frozen below it, autofilter, widths, print setup.
    fmts: {column number: number format}. Returns (first data row, last data row); last is top when there are no rows."""
    for i, h in enumerate(headers, 1):
        c = _put(ws, top, i, h, bold=True)
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for r, row in enumerate(rows, top + 1):
        for i, v in enumerate(row, 1):
            c = _put(ws, r, i, v, (fmts or {}).get(i))
            if isinstance(v, str):
                c.alignment = Alignment(wrap_text=True, vertical="top")
    last = top + len(rows)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(row=top + 1, column=1)
    ws.auto_filter.ref = f"A{top}:{get_column_letter(len(headers))}{max(last, top + 1)}"
    _print_setup(ws, top)
    return top + 1, last


def _print_setup(ws, top):
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = f"{top}:{top}"


def _totals(ws, start, first, last, label_col, amount_col, groups):
    """Totals rows from row start: for each (label, {column: value}) in groups a SUMIFS over rows first to last of the
    amount column, where each group column holds that value."""
    if last < first:
        return  # no rows: nothing to add up
    a = get_column_letter(amount_col)
    for label, crit in groups:
        _put(ws, start, label_col, label, bold=True)
        tests = "".join(f',${get_column_letter(c)}${first}:${get_column_letter(c)}${last},{v}' for c, v in crit.items())
        _formula(ws, start, amount_col, f"=SUMIFS({a}{first}:{a}{last}{tests})")
        start += 1


def _quoted(v):
    return '"' + v.replace('"', '""') + '"'


def _gather(con, entity, month):
    """Everything the month report shows, worked out once."""
    today = date.today().isoformat()
    R = rulebook.get(con)
    pays = []
    for p in auditpack._payments(con, entity, month):
        ev = db.evidence(con, pay=p)
        status, missing = db.payment_status(con, p, entity["uses_sql"], ev)
        flag = db.payment_flag(con, entity, p, today)
        docs = auditpack._docs(con, "payment_id", p["id"])
        have = {d["doc_type"] for d in docs}
        entries = con.execute("SELECT doc_no FROM sql_entries WHERE payment_id = ? ORDER BY doc_date, id", (p["id"],)).fetchall()
        lines = con.execute(f"SELECT txn_date FROM {db.line_links(con)} WHERE payment_id = ? ORDER BY txn_date", (p["id"],)).fetchall()
        on_file = [_short(d["doc_type"], R) for d in sorted(docs, key=lambda d: R.order(d["doc_type"]))]
        on_file += [ev[t]["text"] for t in R.required_docs(p["category"], entity["uses_sql"], p["month"], p["entity_id"])
                    if t in ev and t not in have]
        nc = db.not_counted(con, pay=p)
        pays.append({"p": p, "status": status, "word": db.status_word(p, status), "flag": flag and flag["text"],
                     "missing": [_short(m, R) + (f" ({nc[m]['why']})" if m in nc else "") for m in missing],
                     "on_file": on_file,
                     "sql": ", ".join(dict.fromkeys(([p["sql_ref"]] if p["sql_ref"] else []) + [e["doc_no"] for e in entries])),
                     "bank": ", ".join(dict.fromkeys(l["txn_date"] for l in lines))})
    tasks = []
    for t in con.execute("SELECT * FROM tasks WHERE entity_id = ? AND month = ? ORDER BY due_date, sort", (entity["id"], month)):
        st = db.task_status(con, entity, t)
        lack = ["Missing: " + db._listed(map(R.short_doc, st["missing"]))] if st["missing"] else []
        if not st["done"] and st["why"]:
            lack.append(st["why"])
        tasks.append({"t": t, "st": st, "lack": "; ".join(lack)})
    recon = auditpack.reconciliation(con, entity, month)
    return pays, tasks, recon


def _sql_rows(con, entity, month):
    """The SQL entries linked to the month's payments or checklist items, and the ones not linked dated in the month."""
    return con.execute(
        """SELECT s.*, p.description AS pay_desc FROM sql_entries s LEFT JOIN payments p ON p.id = s.payment_id
           WHERE s.entity_id = :e AND (p.month = :m OR s.task_id IN (SELECT id FROM tasks WHERE entity_id = :e AND month = :m)
             OR (s.payment_id IS NULL AND s.task_id IS NULL AND substr(s.doc_date, 1, 7) = :m))
           ORDER BY s.doc_date, s.id""", {"e": entity["id"], "m": month}).fetchall()


def month_workbook(con, entity, month, files=None):
    """The month report as a workbook. files: rows for an extra 'Files' sheet (the auditor package), or None."""
    pays, tasks, recon = _gather(con, entity, month)
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"

    # Payments (a company kept in SQL Account: our voucher no. beside SQL's)
    ws = wb.create_sheet("Payments")
    ours = bool(entity["uses_sql"])
    rows = [(_day(x["p"]["due_date"]), x["p"]["description"], rulebook.get(con).label(x["p"]["category"]),
             IN if x["p"]["direction"] == "in" else OUT, x["p"]["currency"], x["p"]["amount"], x["word"], x["flag"] or "",
             _day(x["p"]["paid_date"]), *([vouchers.number_of(con, x["p"]["id"]) or ""] if ours else []), x["sql"], x["bank"],
             "; ".join(x["on_file"]), "; ".join(x["missing"])) for x in pays]
    first, last = _table(ws, 1, ["Due date", "Description", "Type", "Direction", "Currency", "Amount", "Status", "Note", "Paid date",
                                 *(["Our no."] if ours else []), "SQL no." if ours else "SQL voucher no.", "Bank line date(s)",
                                 "Documents on file", "Documents missing"], rows,
                         [12, 42, 24, 11, 9, 14, 12, 28, 12, *([14] if ours else []), 18, 22, 40, 40], {1: DAY, 6: MONEY, 9: DAY})
    combos = sorted({(r[3], r[4]) for r in rows}, key=lambda k: (k[0] != OUT, k[1]))
    _totals(ws, last + 2, first, last, 2, 6,
            [(f"Total {d.lower()} {cur}", {4: _quoted(d), 5: _quoted(cur)}) for d, cur in combos])

    # Checklist
    ws = wb.create_sheet("Checklist")
    _table(ws, 1, ["Item", "Due date", "Done", "What is missing"],
           [(x["t"]["title"], _day(x["t"]["due_date"]), "Done" if x["st"]["done"] else "Not done", x["lack"]) for x in tasks],
           [48, 12, 10, 70], {2: DAY})

    # Bank lines
    ws = wb.create_sheet("Bank lines")
    brows = []
    for a in recon:
        pay_of = {}
        for p in con.execute(f"""SELECT k.line_id, p.description FROM {db.line_links(con)} k JOIN payments p ON p.id = k.payment_id
                                 WHERE k.statement_id = ? ORDER BY k.line_id, p.id""", (a["statement"]["id"] if a["statement"] else 0,)):
            pay_of.setdefault(p["line_id"], []).append(p["description"])  # a line paying several payments names them all
        for l in a["lines"]:
            what = "; ".join(pay_of.get(l["id"], [])) or ("No documents needed" if l["status"] == "no_docs" else "To explain")
            brows.append((a["label"], a["currency"], _day(l["txn_date"]), l["description"], l["amount"], l["balance"], what, l["note"] or ""))
    first, last = _table(ws, 1, ["Account", "Currency", "Date", "Description", "Amount", "Balance", "Matched payment", "Note"], brows,
                         [26, 9, 12, 50, 14, 14, 42, 30], {3: DAY, 5: MONEY, 6: MONEY})
    _totals(ws, last + 2, first, last, 4, 5,
            [(f"Total {w} {cur}", {2: _quoted(cur), 5: crit}) for cur in sorted({r[1] for r in brows})
             for w, crit in (("money out", '"<0"'), ("money in", '">0"'))])

    # SQL entries
    ws = wb.create_sheet("SQL entries")
    srows = [(s["doc_no"], _day(s["doc_date"]), s["doc_type"] or "", s["description"] or "", IN if db._side(s) == "in" else OUT,
              s["amount"], s["status"], s["pay_desc"] or "") for s in _sql_rows(con, entity, month)]
    first, last = _table(ws, 1, ["Doc no", "Date", "Type", "Description", "Direction", "Amount", "Status", "Linked payment"], srows,
                         [18, 12, 8, 50, 11, 14, 12, 42], {2: DAY, 6: MONEY})
    _totals(ws, last + 2, first, last, 4, 6, [(f"Total {d.lower()}", {5: _quoted(d)}) for d in (OUT, IN)])

    # Our voucher numbers: every number of the month (of its voucher date), the cancelled ones with what they were and why
    if ours:
        ws = wb.create_sheet("Voucher numbers")
        vrows = []
        for v in vouchers.month_numbers(con, entity["id"], month):
            gone = bool(v["cancelled_at"])
            vrows.append((v["voucher_no"], _day(v["voucher_date"]), "Cancelled" if gone else "Given",
                          v["was_description"] if gone else v["description"],
                          IN if (v["was_direction"] if gone else v["direction"]) == "in" else OUT,
                          v["was_currency"] if gone else v["currency"], v["was_amount"] if gone else v["amount"],
                          _day(v["was_due_date"] if gone else v["due_date"]), _day(v["was_paid_date"] if gone else v["paid_date"]),
                          "" if gone or not v["pay_month"] else db.month_label(v["pay_month"]), _day(v["given_at"][:10]),
                          _day(v["cancelled_at"][:10]) if gone else None, v["cancel_reason"] or ""))
        _table(ws, 1, ["Our no.", "Voucher date", "Status", "Description", "Direction", "Currency", "Amount", "Due date", "Paid date",
                       "Payment's month", "Given on", "Cancelled on", "Why cancelled"], vrows,
               [14, 12, 11, 42, 11, 9, 14, 12, 12, 16, 12, 12, 46], {2: DAY, 7: MONEY, 8: DAY, 9: DAY, 11: DAY, 12: DAY})

    if files is not None:
        ws = wb.create_sheet("Files")
        _table(ws, 1, ["File in the package", "Folder", "Belongs to", "Document type", "SHA-256", "Note"],
               [(f["name"], f["folder"], f["belongs"], f["type"], f["sha256"], f["note"]) for f in files],
               [50, 36, 50, 26, 66, 34])

    # Summary
    paid = [x for x in pays if x["p"]["paid_date"]]
    lines = [l for a in recon for l in a["lines"]]
    cells = [("Company", entity["name"]), ("Month", db.month_label(month)), ("Generated", date.today().isoformat()), None,
             ("Payments", len(pays)), ("Paid", len(paid)), ("Not paid", len(pays) - len(paid)),
             ("Complete", sum(x["status"] == "complete" for x in pays)),
             ("With documents missing", sum(bool(x["missing"]) for x in pays)), None,
             ("Checklist items", len(tasks)), ("Done", sum(x["st"]["done"] for x in tasks)),
             ("Not done", sum(not x["st"]["done"] for x in tasks)), None,
             ("Bank lines", len(lines)), ("Matched", sum(bool(l["payment_id"]) for a in recon for l in a["lines"])),
             ("To explain", sum(len(a["to_explain"]) for a in recon)),
             ("Statements not imported", sum(not a["statement"] for a in recon))]
    for i, c in enumerate(cells, 1):
        if c:
            _put(summary, i, 1, c[0], bold=True)
            _put(summary, i, 2, c[1])
            summary.cell(row=i, column=2).alignment = Alignment(horizontal="left")
    r = len(cells) + 2
    _put(summary, r, 1, "Totals (all payments / paid)", bold=True)
    for d, cur in combos:
        r += 1
        mine = [x["p"]["amount"] or 0 for x in pays if (IN if x["p"]["direction"] == "in" else OUT) == d and x["p"]["currency"] == cur]
        got = [x["p"]["amount"] or 0 for x in paid if (IN if x["p"]["direction"] == "in" else OUT) == d and x["p"]["currency"] == cur]
        _put(summary, r, 1, f"{d} {cur}")
        _put(summary, r, 2, round(sum(mine), 2), MONEY)
        _put(summary, r, 3, round(sum(got), 2), MONEY)
    summary.column_dimensions["A"].width = 32
    summary.column_dimensions["B"].width = 36
    summary.column_dimensions["C"].width = 16
    _print_setup(summary, 1)
    return wb


def recon_workbook(con, entity, acct, month):
    """An account's month on Bank and reconciliation as a workbook: Summary, Lines (each statement line with what explains
    it, a line paying several payments naming them all), No money moved (the pairs), In the books not on the statement,
    On the statement not in the books, Amounts differ, and Reopened (each reopening with its reason). Returns (wb, name)."""
    from . import recon as rc
    s = rc.month_summary(con, entity, acct, month)
    cur = acct["currency"]
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    b = s["book"]
    cells = [("Company", entity["name"]), ("Account", acct["label"]), ("Currency", cur), ("Month", db.month_label(month)),
             ("Statement code", s["statement_code"]), ("Status", s["status_text"]),
             ("Locked", (f"Yes, since {s['locked_at'][:10]}" if s["locked"] else "No")),
             ("Bank closing", s["bank_closing"]), ("Book closing", b["closing"] if b["state"] == "ok" else b["note"]),
             ("Difference (bank less books)", s["difference"]), ("Not ready because", "; ".join(s["why_not"]) if not s["locked"] else ""),
             ("Prepared by (declared)", s["prepared_by"] or ""), ("Note", s["free_note"] or ""),
             ("Sign-off note", " ".join(s["sign_note"]))]
    for i, (k, v) in enumerate(cells, 1):
        _put(ws, i, 1, k, bold=True)
        _put(ws, i, 2, v, MONEY if isinstance(v, float) else None)
        ws.cell(row=i, column=2).alignment = Alignment(horizontal="left", wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 90
    _print_setup(ws, 1)

    st = s["statement"]
    lines = con.execute("SELECT * FROM statement_lines WHERE statement_id = ? ORDER BY line_no", (st["id"],)).fetchall() if st else []
    by = {}
    for r in con.execute(f"""SELECT k.line_id, k.amount, p.description FROM {db.line_links(con)} k JOIN payments p ON p.id = k.payment_id
                             WHERE k.statement_id = ? ORDER BY k.line_id, p.id""", (st["id"] if st else 0,)):
        by.setdefault(r["line_id"], []).append(r)
    rows = []
    for l in lines:
        its = by.get(l["id"], [])
        what = ("; ".join(f"{x['description']} ({abs(x['amount']):,.2f})" for x in its) if len(its) > 1 else its[0]["description"] if its
                else "No documents needed" + (f": {l['note']}" if l["note"] else "") if l["status"] == "no_docs" else "To explain")
        rows.append((_day(l["txn_date"]), l["description"].replace(" | ", " · "), l["amount"], l["balance"], what,
                     "Confirmed" if l["confirmed_at"] else "Not confirmed" if its or l["status"] == "no_docs" else "", _day(l["confirmed_at"][:10]) if l["confirmed_at"] else None))
    ws = wb.create_sheet("Lines")
    _table(ws, 1, ["Date", "Description", "Amount", "Balance", "Explained by", "Confirmed", "Confirmed on"], rows,
           [12, 50, 14, 14, 60, 14, 13], {1: DAY, 3: MONEY, 4: MONEY, 7: DAY})

    ws = wb.create_sheet("No money moved")
    prow = []
    for p in s["pairs"]:
        for d in p["docs"]:
            prow.append(("Net nil" if p["nil"] else f"Net {abs(p['net']):,.2f}, not nil", d["ref"] or "", _day(d["date"]), d["description"],
                         d["amount"] if d["amount"] > 0 else None, -d["amount"] if d["amount"] < 0 else None, p["reason"],
                         ("Confirmed " + p["confirmed_at"][:10]) if p["confirmed_at"] else "Not confirmed"))
    _table(ws, 1, ["Pair", "Document", "Date", "Description", "Money in", "Money out", "Reason", "Confirmed"], prow,
           [18, 16, 12, 40, 14, 14, 60, 22], {3: DAY, 5: MONEY, 6: MONEY})

    for title, items in (("In the books, not on stmt", s["books_only"]), ("On the stmt, not in books", s["bank_only"])):
        ws = wb.create_sheet(title)
        _table(ws, 1, ["Date", "Reference", "Description", "Amount", "Why"],
               [(_day(x["date"]), x.get("ref") or "", (x.get("description") or "").replace(" | ", " · "), x["amount"], x["why"]) for x in items],
               [12, 16, 50, 14, 60], {1: DAY, 4: MONEY})
    ws = wb.create_sheet("Amounts differ")
    _table(ws, 1, ["Payment", "Reference", "Books", "Statement", "Difference"],
           [(x["description"], x["ref"] or "", x["book"], x["bank"], x["amount"]) for x in s["differ"]],
           [50, 20, 14, 14, 14], {3: MONEY, 4: MONEY, 5: MONEY})
    ws = wb.create_sheet("Reopened")
    _table(ws, 1, ["Reopened", "Reason", "It was reconciled on", "How"],
           [(x["at"][:16].replace("T", " "), x["reason"], (x["was_at"] or "")[:10], x["was_how"] or "") for x in s["reopens"]],
           [18, 70, 20, 16])
    return wb, safe(f"{entity['code']} {acct['label']} {month} bank reconciliation", 120) + ".xlsx"


def workbook_bytes(wb):
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def month_report_name(entity, month):
    return f"{entity['code']} {month} month report.xlsx"


def budget_report_name(entity, month):
    return f"{entity['code']} {month} budget.xlsx"


def recurring_workbook(con, entity):
    """The company's recurring payments as a workbook: every field of the Recurring page's form, its type in Setup's words,
    its account, and its salary advances, in use first. Bank details are masked to the last 4 characters (auditread.mask),
    since the file leaves the app."""
    R = rulebook.get(con)
    accts = {a["id"]: a for a in con.execute("SELECT * FROM accounts WHERE entity_id = ?", (entity["id"],))}
    has_party = bool(con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'parties'").fetchone())
    parties = {p["id"]: p for p in con.execute("SELECT id, name, sql_code FROM parties")} if has_party else {}
    rows = []
    for p in con.execute("SELECT * FROM payees WHERE entity_id = ? ORDER BY active DESC, sort, name", (entity["id"],)).fetchall():
        a = accts.get(p["account_id"])
        pt = parties.get(p["party_id"]) if "party_id" in p.keys() else None
        adv = "; ".join(f"{x['monthly_deduction']:,.2f} a month, {x['start_month']} to {x['end_month']}"
                        for x in con.execute("SELECT * FROM advances WHERE payee_id = ? ORDER BY start_month, id", (p["id"],)))
        rows.append((p["name"], "Money in" if (p["direction"] or "out") == "in" else "Money out", R.categories.get(p["category"], p["category"]),
                     p["desc_template"], "The following month" if p["month_offset"] else "The payroll month", p["due_day"],
                     p["amount"], *stored.figures(p), a["currency"] if a else "MYR",
                     "Yes, estimate" if p["amount_varies"] else "No, fixed",
                     a["label"] if a else "", auditread.mask("payees", "bank_details", p["bank_details"], False) or "", p["reference"] or "", p["match_words"] or "",
                     (pt["name"] + (f" ({pt['sql_code']})" if pt["sql_code"] else "")) if pt else "",
                     _day(p["start_date"]), _day(p["end_date"]), "Active" if p["active"] else "Stopped", p["notes"] or "", adv))
    wb = Workbook()
    ws = wb.active
    ws.title = "Recurring payments"
    _put(ws, 1, 1, f"{entity['name']} - Recurring payments", bold=True)
    _put(ws, 2, 1, "Bank details are masked to the last 4 characters, as in the audit trail's export.")
    _table(ws, 3, ["Payee", "Money", "Type", "Description each month", "Paid in", "Day of month", "Usual amount", "Gross",
                   "Allowance / Insurances", "Currency", "Amount changes monthly", "Pay from / paid into", "Bank details",
                   "Account / ref no.", "Words on the bank statement", "Supplier or customer", "Start date", "Last day", "Status",
                   "Notes", "Salary advances"], rows,
           [28, 11, 22, 30, 18, 8, 14, 14, 14, 9, 14, 22, 26, 18, 24, 24, 12, 12, 10, 30, 36],
           {7: MONEY, 8: MONEY, 9: MONEY, 17: DAY, 18: DAY})
    return wb


def recurring_report_name(entity):
    return f"{entity['code']} recurring payments.xlsx"


# ---------- auditor package ----------

def _file_name(name, limit=100):
    """A safe file name cut to limit characters, keeping its extension so the file still opens."""
    ext = Path(name).suffix
    ext = "." + safe(ext[1:], 9) if len(ext) > 1 else ""
    return safe(Path(name).stem, max(limit - len(ext), 10)) + ext


def _fingerprint(path):
    """SHA-256 of a file read in chunks, or None when it can't be read."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def _unique(taken, folder, name):
    base, dot, ext = name.rpartition(".")
    base, ext = (base, "." + ext) if dot else (name, "")
    out, n = f"{folder}{name}", 2
    while out.lower() in taken:
        out = f"{folder}{base} ({n}){ext}"
        n += 1
    taken.add(out.lower())
    return out


def _folders(con, entity, month):
    """[(folder, what it belongs to, document)] for every document the package may hold."""
    out, used = [], set()

    def folder(path):
        n, f = 2, path
        while f.lower() in used:
            f = f"{path[:-1]} ({n})/"
            n += 1
        used.add(f.lower())
        return f
    for p in auditpack._payments(con, entity, month):
        docs = auditpack._docs(con, "payment_id", p["id"])
        if docs:
            f = folder(f"Payments/{safe(p['due_date'] + ' ' + p['description'], 80)} #{p['id']}/")
            out += [(f, f"Payment: {p['description']} (due {p['due_date']})", d) for d in docs]
    for t in auditpack._tasks(con, entity, month):
        docs = auditpack._docs(con, "task_id", t["id"])
        if docs:
            f = folder(f"Checklist/{safe(t['title'], 80)}/")
            out += [(f, f"Checklist: {t['title']}", d) for d in docs]
    labels = {a["id"]: a["label"] for a in con.execute("SELECT id, label FROM accounts WHERE entity_id = ?", (entity["id"],))}
    out += [("Bank statements/", f"Bank statement: {labels.get(d['account_id'], '')}", d)
            for d in auditpack._statement_docs(con, entity, month)]
    return out


def books_workbooks(con, entity, month):
    """The month's books as Excel files for the auditor package, made as the Books page's Excel buttons make them: the
    trial balance for the month (customers and suppliers added into their control accounts, as SQL prints it), the
    general ledger of every account for the month, the profit and loss account for the financial year to the month's
    end, the balance sheet at the month's end, the customers' and suppliers' balances for the month with their ageing
    at its end, and the statutory payables check for the payroll month (records from update 29). [(file name,
    bytes)]; none for records from before the books were kept (update 26)."""
    from . import booksexcel, ledger, statutory
    if not ledger.ready(con):
        return []
    y, m = map(int, month.split("-"))
    first = f"{month}-01"
    last = (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).isoformat()
    made = [booksexcel.trial_balance(con, entity, first, last, rollup=True),
            booksexcel.ledger(con, entity, None, first, last),
            booksexcel.profit_and_loss(con, entity, None, last),
            booksexcel.balance_sheet(con, entity, last),
            booksexcel.parties(con, entity, first, last)]
    if statutory.ready(con):
        made.append(booksexcel.statutory_payables(con, entity, month, month))
    return [(name, workbook_bytes(wb)) for wb, name in made]


def auditor_package(con, entity, month, built=None):
    """Builds a fresh audit pack and the zip for the auditor: the pack, the month report with a Files sheet, the month's
    books as Excel files in Books/ (books_workbooks: trial balance, general ledger, profit and loss, balance sheet,
    customers and suppliers, statutory payables), and the original files. A file whose fingerprint no longer matches is left out and listed. Returns (zip path, files in it,
    files left out). built: filled with what built the pack, as auditpack.build does, with pack_path, the pack
    file just built (for its trail event; take it out before the event is written), and with left_out_files, each file
    left out as "name (what it belongs to)", when any was (take it out too)."""
    pack = auditpack.build(con, entity, month, built)
    if built is not None:
        built["pack_path"] = pack
    pack_bytes = pack.read_bytes()
    report_name = month_report_name(entity, month)
    taken = {pack.name.lower(), report_name.lower()}
    files = [{"name": pack.name, "folder": "", "belongs": "Audit pack", "type": "Audit pack PDF",
              "sha256": hashlib.sha256(pack_bytes).hexdigest(), "note": ""},
             {"name": report_name, "folder": "", "belongs": "Month report", "type": "Excel report", "sha256": "", "note": "This file"}]
    blobs, left_out = [], 0
    for name, data in books_workbooks(con, entity, month):
        name = _unique(taken, "Books/", name)
        blobs.append((name, data))
        files.append({"name": name, "folder": "Books/", "belongs": "Books", "type": "Excel report",
                      "sha256": hashlib.sha256(data).hexdigest(), "note": ""})
    for folder, belongs, d in _folders(con, entity, month):
        label = rulebook.get(con).doc_label(d["doc_type"])
        src = path_of(d)
        if _fingerprint(src) != d["sha256"]:
            left_out += 1
            if built is not None:  # named on the page's result, as the Files sheet names it
                built.setdefault("left_out_files", []).append(f"{d['original_name']} ({belongs})")
            files.append({"name": "", "folder": folder, "belongs": belongs, "type": label, "sha256": d["sha256"],
                          "note": f"changed or missing on disk: {d['original_name']} left out"})
            continue
        name = _unique(taken, folder, _file_name(d["original_name"]))
        blobs.append((name, src))
        files.append({"name": name, "folder": folder, "belongs": belongs, "type": label, "sha256": d["sha256"], "note": ""})
    report = workbook_bytes(month_workbook(con, entity, month, files))
    target = EXPORTS_DIR / entity["code"]
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now()
    out = target / f"Auditor package {entity['code']} {month} ({stamp:%Y%m%d-%H%M}).zip"
    if out.exists():
        out = target / f"Auditor package {entity['code']} {month} ({stamp:%Y%m%d-%H%M%S}).zip"
    tmp = out.with_suffix(".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(pack.name, pack_bytes)
            z.writestr(report_name, report)
            for name, src in blobs:
                if isinstance(src, bytes):
                    z.writestr(name, src)
                else:
                    z.write(src, name)
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return out, len(blobs) + 2, left_out
