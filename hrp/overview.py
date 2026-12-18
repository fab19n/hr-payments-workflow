"""The Overview's cards (slice 1, build plan section 4.4): one function per card, each read on its own route
(GET /api/overview/<card>), so a card that fails never hides the others. Pure reads: nothing here writes anything.

Every card gives, per company in view (all companies in use, or the one the switcher chose), its figures or the
sentence it shows when there is nothing: {entity_id, code, kind ('sql' or 'here'), kind_label, ...}. The page adds the
companies up where they agree (core of pages/overview.js). The figures are counts and totals only: never a person's pay,
an IC or passport number, a bank account number, an address, a tax or EPF number, a leave type, a medical detail, one
person's claim, or an age (the "Never on the Overview" list); a bank account is named by its label alone.

The cards: Needs attention, Checklist, Due and overdue, Still to pay excluding pay (route funds), Paid without approval on file (hidden until
slice 11 builds approvals), Bank, Profit or loss, Customers overdue, Suppliers due, On leave, Dates coming up, Headcount
(the HR cards: "Add your staff to see this" until slices 12 and 13), Requests waiting ("Nothing waiting" until
slice 11) and the Accounting section's two charts (route charts). Cards follow the month on show unless they say "today" (Due and overdue, the customers and suppliers, HR)."""
import calendar
from datetime import date, timedelta

from . import auditread, bookcharts, books, budget, db, finstatements, pages, receivables, rulebook

STALE_DAYS = 3  # SQL's data or a statement that stops more than this many days before today is shown as out of date
DUE_AHEAD = 7  # Due and overdue: what falls due within this many days of today
SUPPLIERS_AHEAD = 14  # Suppliers due: bills due within this many days of today
ACTIVITY_SHOWN = 6
NO_CHECKLIST = "No checklist for this month yet"
NO_STAFF = "Add your staff to see this"
NO_SQL = "Nothing fetched from SQL yet"
NO_BOOKS_HERE = "No books kept here"  # Customers overdue and Suppliers due of a Kept here company with no books (review R43)


def _first(month):
    return f"{month}-01"


def _last(month):
    y, m = map(int, month.split("-"))
    return date(y, m, calendar.monthrange(y, m)[1]).isoformat()


def _set_up(con, eid, month):
    return bool(con.execute("SELECT 1 FROM months WHERE entity_id = ? AND month = ?", (eid, month)).fetchone())


def _sen(x):
    return None if x is None else int(round(x * 100))


def sql_runs_to(con, eid):
    """The last day SQL's data kept for the company runs to (the latest trial balance's as-at day, or the end of the latest
    GL Journal of Transaction or GL Ledger fetched), or None when nothing is fetched yet."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'ledger_batches'").fetchone():
        return None
    return con.execute("""SELECT MAX(period_to) FROM ledger_batches WHERE entity_id = ? AND period_to IS NOT NULL
                          AND report IN ('trial_balance', 'journal', 'gl_ledger')""", (eid,)).fetchone()[0]


def _stale(day, today):
    return bool(day) and (today - date.fromisoformat(day)).days > STALE_DAYS


# ---------- Payments ----------

def _past_due(con, e, p, iso):
    """Whether a payment not paid yet is past due on the day iso: past its due date (waiting for a statement or for SQL's
    record too, review R12), or with a red word (past the legal deadline)."""
    if p["paid_date"]:
        return False
    if p["due_date"] and p["due_date"] < iso:
        return True
    f = db.payment_flag(con, e, p, iso)
    return bool(f and f["tone"] == "bad")


def _past_due_elsewhere(con, e, month, iso):
    """The payments not paid yet and past their due date in the company's other open months (not filed, not before the
    first month tracked): (how many, the oldest such month). Needs attention counts them too, so it never says Nothing
    needs attention while Due and overdue shows one overdue (review R12)."""
    n, first = 0, None
    for p in con.execute("""SELECT * FROM payments WHERE entity_id = ? AND month <> ? AND paid_date IS NULL AND due_date < ?
                            ORDER BY month, due_date, id""", (e["id"], month, iso)).fetchall():
        if db.before_tracking(e, p["month"]) or db.closed_at(con, e["id"], p["month"]):
            continue
        n += 1
        first = first or p["month"]
    return n, first


def attention(con, e, month, today):
    """Needs attention for the month: payments past due (every payment not paid yet past its due date, whatever its word:
    waiting for a statement or SQL's record, not on the statement imported, past the legal deadline; review R12), part
    paid, checklist items whose documents are missing, statement lines left to explain, and payments paid but not
    recorded in SQL (Kept in SQL Account only, else None). A month filed counts nothing of its own; a month before the
    first month tracked counts only the lines to explain (bank reconciliation still covers it). Past due in other months
    (past_due_other, with the oldest of those months, past_due_other_month) counts the other open months' payments past
    due, whatever month is on show. Counts only, never an amount."""
    iso, eid = today.isoformat(), e["id"]
    filed_at = db.closed_at(con, eid, month)
    other, other_month = _past_due_elsewhere(con, e, month, iso)
    out = {"filed": bool(filed_at), "filed_at": filed_at, "before_tracking": db.before_tracking(e, month),
           "past_due": 0, "part_paid": 0, "docs_missing": 0, "to_explain": 0, "not_in_sql": 0 if e["uses_sql"] else None,
           "past_due_other": other, "past_due_other_month": other_month}
    if out["filed"]:
        return out
    if out["before_tracking"]:
        out["to_explain"] = con.execute(
            """SELECT COUNT(*) FROM statement_lines l JOIN statements s ON s.id = l.statement_id JOIN accounts a ON a.id = s.account_id
               WHERE a.entity_id = ? AND s.month = ? AND l.status = 'unmatched' AND s.reconciled_at IS NULL""", (eid, month)).fetchone()[0]
        return out
    for p in con.execute("SELECT * FROM payments WHERE entity_id = ? AND month = ?", (eid, month)).fetchall():
        status, _ = db.payment_status(con, p, e["uses_sql"])
        if status == "part_paid":
            out["part_paid"] += 1
        if _past_due(con, e, p, iso):
            out["past_due"] += 1
        if e["uses_sql"] and db.not_in_sql(e, p):
            out["not_in_sql"] += 1
    for t in con.execute("SELECT * FROM tasks WHERE entity_id = ? AND month = ?", (eid, month)).fetchall():
        st = db.task_status(con, e, t)
        if st["missing"] and not st["waiting"]:
            out["docs_missing"] += 1
    out["to_explain"] = sum(a["to_explain"] for a in db.month_statements(con, e, month))
    return out


def checklist(con, e, month, today):
    """The month's checklist: items done of the total (a reminder waiting for its own month isn't counted), when the
    month was filed, and the first month tracked for a month before it."""
    done = total = 0
    for t in con.execute("SELECT * FROM tasks WHERE entity_id = ? AND month = ?", (e["id"], month)).fetchall():
        st = db.task_status(con, e, t)
        if not st["waiting"]:
            total += 1
            done += bool(st["done"])
    out = {"done": done, "total": total, "filed_at": db.closed_at(con, e["id"], month)}
    if not total:
        out["empty"] = NO_CHECKLIST
        if db.before_tracking(e, month):
            out["tracked_from"] = e["first_month"]
    return out


def due(con, e, month, today):
    """Due and overdue, from today (not the month on show): payments out not paid yet that are overdue, and those that
    fall due in the next 7 days, each counted with what is still to pay per currency (as the Budget page has it as at
    today). Every open month counts (not filed, not before tracking). link_month: the month of the oldest of them, which
    the card's link opens (the register's Not paid tab until To pay comes with slice 11). months: every month the card
    counts, oldest first, each with how many it counts there ([{month, n}]), so the card links to each (the register
    shows one month at a time; review R57). A payment of a pay type (a salary, a
    director's allowance: budget.is_pay_payment, by its own type or its budget line's) is counted but never added to the amounts (pay_n), so no amount shown can be one
    person's pay. Nor is zakat (budget.is_zakat_payment, about 2.5% of pay, owner 4 December): counted apart (zakat_n),
    never in the amounts, or the amounts less the bills Next up names would give it back. Nor is EPF, SOCSO, EIS, SKBBK, PCB
    or HRDF of a company with one person on its payroll that month, or whose head count isn't known
    (budget.is_one_person_statutory; owner, 18 December): counted apart (person_n), never in the amounts."""
    iso, ahead = today.isoformat(), (today + timedelta(days=DUE_AHEAD)).isoformat()
    R = rulebook.get(con)
    over = {"n": 0, "sums": {}, "pay_n": 0, "zakat_n": 0, "person_n": 0}
    soon = {"n": 0, "sums": {}, "pay_n": 0, "zakat_n": 0, "person_n": 0}
    months = {}
    for p in con.execute("""SELECT * FROM payments WHERE entity_id = ? AND direction = 'out' AND paid_date IS NULL
                            AND due_date <= ? ORDER BY due_date, id""", (e["id"], ahead)).fetchall():
        if db.before_tracking(e, p["month"]) or db.closed_at(con, e["id"], p["month"]):
            continue
        box = over if p["due_date"] < iso else soon
        box["n"] += 1
        months[p["month"]] = months.get(p["month"], 0) + 1
        if budget.is_pay_payment(con, R, p):
            box["pay_n"] += 1
            continue
        if budget.is_zakat_payment(con, p):
            box["zakat_n"] += 1
            continue
        if budget.is_one_person_statutory(con, p):
            box["person_n"] += 1
            continue
        left = budget.payment_left(con, p, iso)
        if left is not None:
            box["sums"][p["currency"]] = round(box["sums"].get(p["currency"], 0) + left, 2)
    # the oldest month counted, the first of months (not the month of the first payment by due date: a later month's
    # bill may fall due before an older month's, review R57 follow-up)
    return {"overdue": over, "soon": soon, "link_month": min(months) if months else None, "days": DUE_AHEAD,
            "months": [{"month": m, "n": months[m]} for m in sorted(months)]}


def funds(con, e, month, today):
    """Still to pay for the month, excluding pay: what is still to pay in ringgit as the Budget counts it (budget.rows_as_at,
    its lines and the payments with no line), on the budget's balance date (else today), less every row that is a person's
    pay (budget.to_pay_without_pay: a payment that is pay by budget.is_pay_payment, the rule Due and overdue and Next up use too, and a
    salary line that lost its payment), less zakat (budget.is_zakat_row: about 2.5% of pay, owner 4 December), and less a
    one-person company's EPF, SOCSO, EIS, SKBBK, PCB and HRDF (budget.is_one_person_row, owner 18 December), so
    bills_to_pay is everything still to pay except pay and zakat: bills and the other statutory payments (PCB, EPF and
    SOCSO among them), and claims and consultant fees too, as only a type whose documents ask for a payslip is pay. Always given for a month
    that is set up, whatever pay is
    still to pay. Nothing worked out with pay is here (no total, no funds to request or shortfall, no bank balance): any
    of them less the other bills Due and overdue and Next up show would give that pay. The Budget page has the full
    figures. A month not set up says so, in a sentence of its own naming the month and where to set it up (review R55)."""
    eid = e["id"]
    if not _set_up(con, eid, month):
        return {"empty": f"{db.month_label(month)} isn't set up yet: set it up on the Monthly checklist to see what is still to pay",
                "set_up": False}
    hdr = budget.header(con, eid, month)
    as_at = budget.default_as_at(hdr)
    rows, _ = budget.rows_as_at(con, eid, month, as_at)
    return {"set_up": True, "stored": bool(hdr), "as_at": as_at, "bills_to_pay": budget.to_pay_without_pay(con, eid, rows, month)}


def unapproved(con, e, month, today):
    """Paid without approval on file: hidden until approvals are built (slice 11)."""
    return {"hidden": True}


# ---------- Accounting ----------

def bank(con, e, month, today):
    """The month's statements: each account's balance at its latest statement line, with that line's date, and the
    month's money in and out per currency. runs_to: the day the statements reach (their statement date, else their
    last line); stale when that is before the month's end and more than a few days before today. Accounts are named by
    their label alone."""
    accts, totals, runs = [], {}, []
    for s in con.execute("""SELECT s.id, s.statement_date, s.closing, a.label, a.currency FROM statements s
                            JOIN accounts a ON a.id = s.account_id WHERE a.entity_id = ? AND s.month = ? ORDER BY a.id""",
                         (e["id"], month)).fetchall():
        last = con.execute("SELECT txn_date, balance FROM statement_lines WHERE statement_id = ? ORDER BY txn_date DESC, line_no DESC LIMIT 1",
                           (s["id"],)).fetchone()
        moved = con.execute("""SELECT COALESCE(SUM(CASE WHEN amount > 0 THEN amount END), 0),
                               COALESCE(SUM(CASE WHEN amount < 0 THEN -amount END), 0) FROM statement_lines WHERE statement_id = ?""",
                            (s["id"],)).fetchone()
        cur = s["currency"] or "MYR"
        bal = last["balance"] if last else s["closing"]
        day = last["txn_date"] if last else s["statement_date"]
        accts.append({"label": s["label"], "currency": cur, "balance": bal, "date": day})
        t = totals.setdefault(cur, {"balance": 0, "in": 0, "out": 0})
        t["balance"] = round(t["balance"] + (bal or 0), 2)
        t["in"] = round(t["in"] + moved[0], 2)
        t["out"] = round(t["out"] + moved[1], 2)
        runs.append(max(x for x in (s["statement_date"], day) if x) if (s["statement_date"] or day) else None)
    if not accts:
        return {"empty": f"No statement imported for {db.month_label(month)}"}
    runs_to = min((r for r in runs if r), default=None)
    return {"accounts": accts, "totals": totals, "runs_to": runs_to,
            "stale": bool(runs_to) and runs_to < _last(month) and _stale(runs_to, today)}


def _books_state(con, e, today):
    """(None, runs_to) when the company's books can be read, else (the empty sentence, None)."""
    if not e["uses_sql"]:
        return "No books yet", None
    to = sql_runs_to(con, e["id"])
    return (NO_SQL, None) if not to else (None, to)


def pl(con, e, month, today):
    """Profit or loss for the month and the financial year to its end, from SQL's books (finstatements), up to the day
    SQL's data runs to. month_sen None when SQL's data stops before the month starts. Profit above 0. left_out: the
    accounts not in the chart of accounts that moved, which the figures leave out."""
    empty, to = _books_state(con, e, today)
    if empty:
        return {"empty": empty}
    eid, first, last = e["id"], _first(month), _last(month)
    upto = min(last, to)
    left_out = set()
    B = books._Books(con, eid)  # read once for both figures (review R16)

    def fig(a, b):
        got = finstatements.profit_and_loss(con, eid, a, b, B=B)
        left_out.update(got["check"]["left_out"])
        return got["figures"]["after_tax"][0]
    month_sen = fig(first, upto) if upto >= first else None
    fy = books.year_start(con, eid, upto)
    ytd_sen = fig(fy, upto)
    # left_out: accounts that moved but are not in the chart of accounts, so the figures leave them out (review R1)
    return {"month_sen": month_sen, "ytd_sen": ytd_sen, "fy_start": fy, "upto": upto, "sql_to": to,
            "stale": _stale(to, today) and to < last, "left_out": sorted(left_out)}


def _no_books_here(con, e):
    """A Kept here company with nothing in its books (books.has_books: no opening, no document): its customers and
    suppliers are not known, so the cards say No books kept here rather than None, and leave it out of a total (review
    R43)."""
    return not e["uses_sql"] and not books.has_books(con, e["id"])


def customers(con, e, month, today):
    """Customers overdue, as at today: balances older than 30 days inside the tracked period, and apart from them the
    balances brought forward from before tracking (receivables.customers_overdue). A Kept here company with no books:
    No books kept here."""
    empty, to = _books_state(con, e, today)
    if empty == NO_SQL:
        return {"empty": empty}
    if _no_books_here(con, e):
        return {"empty": NO_BOOKS_HERE}
    r = receivables.customers_overdue(con, e["id"], today.isoformat())
    out = {k: r[k] for k in ("overdue_sen", "overdue_count", "before_tracking_sen", "before_tracking_count", "count")}
    out.update({"sql_to": to, "stale": _stale(to, today)})
    if not r["count"]:
        out["empty"] = "No balances"
    return out


def suppliers(con, e, month, today):
    """Suppliers due, as at today: bills overdue and bills due in the next 14 days (receivables.suppliers_due), with the
    balances brought forward from before tracking apart. A Kept here company with no books: No books kept here."""
    empty, to = _books_state(con, e, today)
    if empty == NO_SQL:
        return {"empty": empty}
    if _no_books_here(con, e):
        return {"empty": NO_BOOKS_HERE}
    r = receivables.suppliers_due(con, e["id"], today.isoformat(), SUPPLIERS_AHEAD)
    out = {k: r[k] for k in ("overdue_sen", "overdue_count", "due_sen", "due_count", "before_tracking_sen", "before_tracking_count", "count")}
    out.update({"sql_to": to, "stale": _stale(to, today), "days": SUPPLIERS_AHEAD})
    if not r["count"]:
        out["empty"] = "No balances"
    return out


def charts(con, e, month, today):
    """The cash position and income and expenses by month (bookcharts), for the financial year that holds the month on
    show, up to the latest data. A company with no books, or nothing kept in that year, says so instead. The figures are
    the books' totals, and a bank account is named by its label alone."""
    empty, _ = _books_state(con, e, today)
    if empty:
        return {"empty": empty}
    d = bookcharts.charts(con, e["id"], month, today)
    if not d["upto"]:
        return {"empty": f"Nothing kept for the financial year from {db.month_label(d['from'][:7])}"}
    return d


# ---------- HR (slices 11 to 14 fill these) ----------

def _no_staff(con, e, month, today):
    return {"empty": NO_STAFF}


def requests(con, e, month, today):
    return {"empty": "Nothing waiting"}


CARDS = {"attention": attention, "checklist": checklist, "due": due, "funds": funds, "unapproved": unapproved,
         "bank": bank, "pl": pl, "customers": customers, "suppliers": suppliers, "charts": charts,
         "leave": _no_staff, "dates": _no_staff, "headcount": _no_staff, "requests": requests}


def companies(con, entity_id=None):
    return [e for e in con.execute("SELECT * FROM entities WHERE active = 1 ORDER BY sort, id").fetchall()
            if entity_id in (None, e["id"])]


def card(con, name, month, entity_id=None, today=None):
    """One card for the companies in view: {card, month, label, today, companies: [{entity_id, code, kind, kind_label,
    ...the card's own figures}]}. Raises KeyError for a card that doesn't exist."""
    fn = CARDS[name]
    today = today or date.today()
    out = []
    for e in companies(con, entity_id):
        kind = pages.kind_of(e["uses_sql"])
        out.append({"entity_id": e["id"], "code": e["code"], "kind": kind, "kind_label": pages.KINDS[kind], **fn(con, e, month, today)})
    return {"card": name, "month": month, "label": db.month_label(month), "today": today.isoformat(), "companies": out}


# ---------- the rollover banner, and Recent activity (no longer on the page) ----------

def rollover(con, month, entity_id=None):
    """The month after the one on show, and the companies in view that have it set up already (the rollover banner)."""
    nxt = db.shift_month(month, 1)
    return {"month": month, "next_month": nxt, "next_label": db.month_label(nxt),
            "set_up": [e["id"] for e in companies(con, entity_id) if _set_up(con, e["id"], nxt)]}


# What a change did, in words with no figure or name in them: by the route that made it, else by what it changed.
ROUTE_WORDS = {"/api/statements": "Imported a bank statement", "/api/sql/apply": "Imported from SQL",
               "/api/sql/preview": None, "/api/backup": "Made a backup", "/api/months/open": "Set up a month",
               "/api/months/close": "Marked a month as filed, or reopened it", "/api/audit-pack": "Built an audit pack",
               "/api/upload": "Uploaded a document", "/api/recon/sign-off": "Signed off a bank reconciliation",
               "/api/recon/reopen": "Reopened a bank reconciliation", "/api/payments": "Added a payment",
               "/api/payroll-check": "Checked a payroll workbook", "/api/budget/setup": "Set up a budget",
               "/api/payroll-check/allowance": "Changed which allowances count as wages",
               "/api/setup/import": "Imported a setup file", "/api/auditor-export": "Built an auditor package",
               "/api/undo": "Undid a change"}


def _words(tx):
    path = (tx["action"] or "").split(" ", 1)[-1]
    if path in ROUTE_WORDS:
        return ROUTE_WORDS[path]
    parts = []
    for tbl, ops in (tx["counts"] or {}).items():
        if tbl in ("read", "audit", "events", "undo"):  # a notification is told of by the change it comes with, not as a change of its own
            continue
        for op, n in ops.items():
            if op in auditread.OPS and op not in ("baseline", "event"):
                parts.append(f"{auditread.OPS[op].lower()} {n} {auditread._label(tbl, n).lower()}")
    text = ", ".join(parts)
    return text[:1].upper() + text[1:] if text else None


def activity(con, entity_id=None):
    """Recent activity from the audit trail, newest first: what was done in words with no figure or name in it (the route
    it came from, else what it changed: Changed 2 payments), who, which company and when. Opening a file and the trail's
    own checks are left out. The Overview page no longer draws this (the redesign of 8 December took the panel out);
    GET /api/overview/activity still answers with it."""
    out = []
    before = None
    for _ in range(5):  # a few pages of the trail at most, for the newest few changes
        f = {"entity_id": entity_id, "before_id": before}
        got = auditread.entries(con, f, limit=50)
        for tx in got["entries"]:
            if tx["source"] in ("migration", "seed"):
                continue
            words = _words(tx)
            if words:
                out.append({"id": tx["id"], "at": tx["at"], "who": tx["actor"], "source": tx["source_label"],
                            "company": tx["company"], "text": words})
            if len(out) >= ACTIVITY_SHOWN:
                return out
        if not got["more"] or not got["entries"]:
            break
        before = got["entries"][-1]["id"]
    return out
