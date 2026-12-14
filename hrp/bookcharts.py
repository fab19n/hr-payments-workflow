"""The figures of the Overview's two charts (the Accounting section): the cash position (each bank account's book balance at each month end) and the
income and expenses of each month. Pure reads: nothing here writes anything, and nothing is worked out a second way.
Income and expenses are the columns of the profit and loss account by month (finstatements.profit_and_loss), so each
month and the period come to its net profit or loss after tax; a bank balance is the closing the trial balance and the
balance sheet use (books._Books.closing).

Income is sales and other income; expenses are cost of sales, expenses and taxation. Appropriation is below the net
profit and is in neither.

The period is the financial year that holds the Overview's month, up to the latest data kept: months after it are left
off.

A month's figure is never made up. Each month, and each month end, has a state:
  ok          the figure, drawn;
  incomplete  a figure from the lines kept, but SQL's GL Journal of Transaction hasn't been read for all of its dates;
  unknown     it can't be worked out (an opening balance is missing);
  missing     nothing is kept for it (the journal not read and no line, or before the first thing posted here).
Only 'ok' and 'incomplete' carry a figure; the rest say why in words. Amounts are whole sen.
"""
from datetime import date, timedelta

from . import books, finstatements, recon
from .ledger import _exists, _key

INCOME = ("sales", "other_income")
EXPENSES = ("cost_of_sales", "expenses", "taxation")


def _day(d):
    return date.fromisoformat(d)


def _month_end(d):
    x = _day(d)
    return date(x.year, x.month, finstatements._last_day(x.year, x.month)).isoformat()


def _dmy(d):
    return f"{_day(d):%d/%m/%Y}"


def _reads(B):
    """[(from or None, to)] of the company's GL Journal of Transaction reads, each ended no later than the day it was read:
    a journal printed to the year's end says nothing of the days after it was fetched."""
    if not _exists(B.con, "ledger_batches"):
        return []
    return [(r["period_from"], min(r["period_to"], (r["read_at"] or r["period_to"])[:10])) for r in B.con.execute(
        "SELECT period_from, period_to, read_at FROM ledger_batches WHERE entity_id = ? AND report = 'journal' AND period_to IS NOT NULL",
        (B.eid,))]


def _read_cover(reads):
    """The dates those reads cover, touching spans joined: [(from, to)]."""
    out = []
    for a, b in sorted((a, b) for a, b in reads if a and a <= b):
        if out and a <= books._next(out[-1][1]):
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _data_to(B, reads, today):
    """The last day the books kept say anything about, never after today; None when nothing is kept. In SQL: the latest
    line, the day before the latest opening, or the end of a journal read (_reads). Kept here: the end of the month of the
    latest entry, as a month with nothing more posted is complete as far as this app knows."""
    lines = [x["doc_date"] for v in B.lines.values() for x in v]
    opens = [(_day(o["as_of"]) - timedelta(days=1)).isoformat() for v in B.opens.values() for o in v]
    if B.uses_sql:
        days = lines + opens + [b for _, b in reads]
    else:
        days = [_month_end(d) for d in lines] + opens
    return min(max(days), today) if days else None


def _first_kept(B):
    """The first day anything is kept for books kept here: a line, or an opening."""
    days = [x["doc_date"] for v in B.lines.values() for x in v] + [o["as_of"] for v in B.opens.values() for o in v]
    return min(days) if days else None


def _covered(cover, a, b):
    return any(x <= a and b <= y for x, y in cover)


def _columns(d_from, upto, today):
    """One entry per calendar month from the year's start to the latest data (upto). part says how much of the last month
    it is when it isn't all of it."""
    out = []
    for a, b in finstatements._months(d_from, upto):
        last = _month_end(a)
        part = "to date" if a <= today <= last and b >= today else f"to {_day(b).day} {_day(b):%b}" if b < last else None
        out.append({"from": a, "to": b, "month": a[:7], "label": f"{_day(a):%b %Y}", "part": part, "state": "ok", "why": None})
    return out


# ---------- income and expenses ----------

def _sum(figures, keys, i):
    got = [figures[k][i] for k in keys]
    return None if None in got else sum(got)


def _pl_lines_in(B, a, b):
    return any(a <= x["doc_date"] <= b for c, v in B.lines.items() if B.kind(c) == "pl" for x in v)


def _income_expenses(con, eid, B, cover, months, d_from, upto):
    """(months with their figures, totals, whether any income or expense account moved, whether the profit and loss
    account reconciles to the trial balance)."""
    shown = [dict(m, income_sen=None, expense_sen=None, net_sen=None) for m in months]
    pl = finstatements.profit_and_loss(con, eid, d_from, upto, "month", B=B)
    cols, figures = pl["columns"], pl["figures"]
    at = {c["from"]: i for i, c in enumerate(cols) if c["role"] == "month"}
    moved = any(b["kind"] == "section" and b["key"] in INCOME + EXPENSES for b in pl["blocks"])
    first = None if B.uses_sql else _first_kept(B)
    for m in shown:
        i = at[m["from"]]
        income, expense = _sum(figures, INCOME, i), _sum(figures, EXPENSES, i)
        net = figures["after_tax"][i]
        if not B.uses_sql and (first is None or m["to"] < first):
            m["state"], m["why"] = "missing", "Nothing is posted yet in this month."
            continue
        if B.uses_sql and not _covered(cover, m["from"], m["to"]):
            if not _pl_lines_in(B, m["from"], m["to"]):
                m["state"] = "missing"
                m["why"] = "SQL's GL Journal of Transaction has not been read for these dates."
                continue
            m["state"], m["why"] = "incomplete", "SQL's GL Journal of Transaction has not been read for all of these dates."
        if income is None or expense is None or net is None:
            m["state"], m["why"] = "unknown", "Can't be worked out: an opening balance is missing."
            continue
        m.update(income_sen=income, expense_sen=expense, net_sen=net)
    t = next(i for i, c in enumerate(cols) if c["role"] == "total")
    totals = {"income_sen": _sum(figures, INCOME, t), "expense_sen": _sum(figures, EXPENSES, t),
              "net_sen": figures["after_tax"][t]}
    if not any(m["income_sen"] is not None for m in shown):
        totals = dict.fromkeys(totals)  # no month can be drawn: a total of nothing would read as nothing earned or spent
    return shown, totals, moved, pl["check"]["reconciles"]


# ---------- the cash position ----------

def _bank_accounts(con, eid, B):
    """([{code, labels, currency}] of the company's bank G/L codes, [labels of bank accounts with no G/L code]).
    The codes are those of the bank accounts in Setup (the cash book account's found as the bank reconciliation finds it
    when Setup has none), and any other account the chart marks as a bank that has something kept. A stopped bank
    account counts only while its code has something kept."""
    cash_book = recon.cash_book_account(con, eid)
    found, no_code = {}, []

    def kept(code):
        group = [code] + [c for c in B.codes() if B.control(c) == code]
        return any(B.lines.get(c) or any(o["net"] for o in B.opens.get(c, [])) for c in group)

    for a in con.execute("SELECT * FROM accounts WHERE entity_id = ? ORDER BY active DESC, cash_book DESC, sort, id", (eid,)):
        code = (a["gl_code"] or "").strip()
        if not code and ((cash_book and a["id"] == cash_book["id"]) or (a["sql_payment_method"] or "").strip()):
            code = recon.bank_gl_code(con, a) or ""
        code = _key(code)
        if not code:
            if a["active"]:
                no_code.append(a["label"])
            continue
        if not a["active"] and code not in found and not kept(code):
            continue
        got = found.setdefault(code, {"code": code, "labels": [], "currency": a["currency"] or "MYR"})
        got["labels"].append(a["label"])
        if (a["currency"] or "MYR") != "MYR":
            got["currency"] = a["currency"]
    for r in con.execute("SELECT code FROM gl_accounts WHERE entity_id = ? AND special = 'bank' ORDER BY code", (eid,)):
        code = _key(r["code"])
        if code not in found and kept(code):
            found[code] = {"code": code, "labels": [], "currency": "MYR"}
    return list(found.values()), no_code


def _point(B, cover, code, m, first):
    """The book balance of one bank code at the end of a month (cut to the latest data), debit (money in the bank)
    above 0, with its state."""
    d = m["to"]
    out = {"as_at": d, "sen": None, "state": "ok", "why": None}
    group = [code] + sorted(c for c in B.codes() if c != code and B.control(c) == code)
    # With nothing of its own kept, an account of the chart holds nothing where the books say so (not on SQL's trial
    # balance, or books kept here from the start), as the balance sheet takes it. Otherwise it can't be said.
    if not any(c in B.opens or c in B.lines for c in group) and (code not in B.ch.accounts or B.base(code, books._next(d)) is None):
        out.update(state="missing", why=f"No opening balance or account line is kept for {code}.")
        return out
    if not B.uses_sql and (first is None or d < first):
        out.update(state="missing", why="Nothing is posted yet at this date.")
        return out
    got = [B.closing(c, d) for c in group]
    if None in got:
        out.update(state="unknown", why=f"No opening balance of {code} is kept for this date.")
        return out
    sen = sum(got)
    if B.uses_sql:
        # Complete when SQL printed the balance at the next day, or the journal is read from the opening it starts at.
        after = books._next(d)
        base = B.base(code, after)
        since = base and base["as_of"]
        if since != after and not (since and _covered(cover, since, d)):
            # The same words for each month end after a gap, so the page lists those months together.
            why = (f"SQL's GL Journal of Transaction has not been read for all dates since {_dmy(since)}." if since
                   else "SQL's GL Journal of Transaction has not been read up to this date.")
            if not sen:
                out.update(state="missing", why=why)
                return out
            out.update(state="incomplete", why=why)
    out["sen"] = sen
    return out


def _cash(con, eid, B, cover, months):
    """The series of the cash position: one per bank G/L code, and their total only when it is the company's cash: every
    bank account has a G/L code and all are in ringgit."""
    accounts, no_code = _bank_accounts(con, eid, B)
    first = None if B.uses_sql else _first_kept(B)
    for a in accounts:
        a["points"] = [_point(B, cover, a["code"], m, first) for m in months]
    foreign = [a for a in accounts if a["currency"] != "MYR"]
    total, total_why = None, None
    if len(accounts) > 1:
        if no_code:
            total_why = (f"No total of the bank accounts is shown: {', '.join(no_code)} "
                         f"{'has' if len(no_code) == 1 else 'have'} no G/L code, so a total would leave money out.")
        elif foreign:
            total_why = ("No total of the bank accounts is shown: "
                         + ", ".join(f"{', '.join(a['labels']) or a['code']} is a {a['currency']} account" for a in foreign)
                         + ", and different currencies are not added together.")
        else:
            total = []
            for i in range(len(months)):
                pts = [a["points"][i] for a in accounts]
                bad = next((p for p in pts if p["sen"] is None), None)
                if bad:
                    total.append(dict(bad, sen=None))
                    continue
                half = next((p for p in pts if p["state"] == "incomplete"), None)
                total.append({"as_at": pts[0]["as_at"], "sen": sum(p["sen"] for p in pts),
                              "state": "incomplete" if half else "ok", "why": half and half["why"]})
    return {"accounts": accounts, "no_code": no_code, "total": total, "total_why": total_why,
            "foreign": [{"code": a["code"], "currency": a["currency"]} for a in foreign]}


# ---------- the answer ----------

def charts(con, eid, month, today=None):
    """Both charts for the financial year that holds month (YYYY-MM), up to the latest data kept. Returns {from, upto,
    year_to, data_to, fy_start, fy_set, months, totals, moved, reconciles, cash}. upto: the last day drawn, None when
    nothing is kept in that year (then there are no months); reconciles: the profit and loss account's own check against
    the trial balance (None when it can't be made)."""
    today = (today or date.today()).isoformat()
    B = books._Books(con, eid)
    d_from = B.year_start(f"{month}-01")
    start = _day(d_from)
    year_to = (start.replace(year=start.year + 1) - timedelta(days=1)).isoformat()
    reads = _reads(B) if B.uses_sql else []
    cover = _read_cover(reads)
    data_to = _data_to(B, reads, today)
    upto = None if data_to is None or data_to < d_from else min(year_to, data_to)
    months, totals, moved, reconciles, cash = [], {"income_sen": None, "expense_sen": None, "net_sen": None}, False, None, None
    if upto:
        columns = _columns(d_from, upto, today)
        months, totals, moved, reconciles = _income_expenses(con, eid, B, cover, columns, d_from, upto)
        cash = _cash(con, eid, B, cover, columns)
    return {"from": d_from, "upto": upto, "year_to": year_to, "data_to": data_to, "fy_start": B.fy,
            "fy_set": B.fy_setting is not None, "months": months, "totals": totals, "moved": moved,
            "reconciles": reconciles, "cash": cash}
