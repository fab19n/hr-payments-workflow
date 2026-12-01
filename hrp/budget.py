"""A company's stored budget for a payroll month (payments.month), kept as set up and then edited by hand: its lines,
the payment each is linked to, and what was paid against them. A budget covers the payments of its payroll month, which
includes the bills and statutory payments paid early in the month after. Changing a line never changes a payment."""
import calendar
import math
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from . import db, rules

MATCHED = 0.01  # paid within this of the budget is 'Matched'
SHEET_SINCE = 42  # the update that added what the approval sheet needs: gross, allowance, section, buffer, requisition
# The two parts of the budget a money-out row goes in: by its payment type (Setup › Payment types), or the line's own choice.
SECTIONS = rules.BUDGET_SECTIONS
_NAMES = {n: i for i in range(1, 13) for n in (calendar.month_abbr[i], calendar.month_name[i])}
_MONTH_TEXT = re.compile(r"\b(" + "|".join(sorted(_NAMES, key=len, reverse=True)) + r")\b(?: (\d{4}))?")


def ready(con):
    """True once the records have what the approval sheet needs (update 42). Below it (a test that stops short of it)
    budgets are kept as before: nothing reads or writes the new columns."""
    return con.execute("PRAGMA user_version").fetchone()[0] >= SHEET_SINCE


def _column(row, name):
    """A column a later update added, None on records below it."""
    return row[name] if row is not None and name in row.keys() else None


def figures(row):
    """(gross, allowance/insurances) kept on a recurring payment or a budget line. They are shown on the budget only: no
    total, balance, funds figure or status is ever worked out from them."""
    return (_column(row, "gross"), _column(row, "allowance"))


def _payee_figures(con, payee_id):
    if not payee_id or not ready(con):
        return (None, None)
    return figures(con.execute("SELECT * FROM payees WHERE id = ?", (payee_id,)).fetchone())


def fill_from_payee(con, old, new, today=None):
    """A recurring payment's gross and allowance, saved, fill the lines of it that have both blank, in the stored budgets
    of the app's current payroll month and later (a month marked as filed never changes). A figure on a line is never
    replaced and an earlier month never touched. Only a save that changes them does this, so saving something else never
    fills again a line a person cleared. Returns what it filled, in words."""
    gross, allowance = figures(new)
    if not ready(con) or (gross, allowance) == (None, None) or (old is not None and figures(old) == (gross, allowance)):
        return []
    found = con.execute(
        """SELECT l.id, l.month, l.description FROM budget_lines l
           JOIN budgets b ON b.entity_id = l.entity_id AND b.month = l.month
           LEFT JOIN months m ON m.entity_id = l.entity_id AND m.month = l.month
           WHERE l.payee_id = ? AND l.gross IS NULL AND l.allowance IS NULL AND l.month >= ? AND m.closed_at IS NULL
           ORDER BY l.month, l.sort, l.id""", (new["id"], db.current_cycle(today))).fetchall()
    out = []
    for ln in found:
        con.execute("UPDATE budget_lines SET gross = ?, allowance = ? WHERE id = ?", (gross, allowance, ln["id"]))
        out.append(f"{db.month_label(ln['month'])} budget: gross and allowance filled in on {ln['description'] or 'a line'}")
    for text in out:
        db.log(con, f"Recurring payment {new['name']}: {text}")
    return out


def header(con, eid, month):
    return con.execute("SELECT * FROM budgets WHERE entity_id = ? AND month = ?", (eid, month)).fetchone()


def default_as_at(hdr):
    """The date of the bank balance kept with the budget, else today."""
    return hdr["as_at"] if hdr and hdr["as_at"] else date.today().isoformat()


def balance_of(hdr):
    """The ringgit bank balance the budget is worked out from: the one kept with the stored budget, else None (not
    entered). A month with no stored budget has none: the stored budget is the one place the balance is kept."""
    return hdr["balance"] if hdr and hdr["balance"] is not None else None


def balance_for(hdr, as_at):
    """The stored balance when it is for the date the budget is worked out at (its own date, or it has none yet, so it
    is taken as at the page's date); None otherwise, so a balance is never set against what is still to pay at another
    date."""
    bal = balance_of(hdr)
    if bal is None or (hdr["as_at"] and hdr["as_at"] != as_at):
        return None
    return bal


def funds_to_request(totals, balance):
    """What is still to pay in ringgit less the bank balance, at least 0; None while no balance is entered (the funds
    to request can't be worked out then, and a blank balance is never taken as 0). Callers pass balance_for(), so a
    balance kept for another date gives None too."""
    if balance is None:
        return None
    return max(0.0, round((totals.get("MYR") or 0) - balance, 2))


def suggested_requisition(totals, balance, buffer_pct):
    """The fund requisition the budget suggests: what is still to pay in ringgit less the bank balance, plus the buffer
    percentage of what is still to pay (empty: 0%), at least 0, to the cent (half a cent away from 0, as Excel's ROUND
    does, so the sheet's formula gives the same figure). None while no balance counts (funds_to_request)."""
    if balance is None:
        return None
    to_pay = Decimal(str(totals.get("MYR") or 0))
    raw = to_pay - Decimal(str(balance)) + to_pay * Decimal(str(buffer_pct or 0)) / 100
    return max(0.0, float((raw * 100).to_integral_value(rounding=ROUND_HALF_UP) / 100))


def fund_requisition(hdr, totals, as_at):
    """The budget's fund requisition as at a date: the buffer percentage kept with it, the figure a person typed (never
    rounded or changed), the suggestion (None without a balance for that date) and the figure used: the typed one when
    there is one, else the suggestion."""
    pct, typed = _column(hdr, "buffer_pct"), _column(hdr, "requisition")
    suggested = suggested_requisition(totals, balance_for(hdr, as_at), pct)
    return {"buffer_pct": pct, "typed": typed, "suggested": suggested, "used": typed if typed is not None else suggested}


def bank_account(con, eid):
    """The company's own account the ringgit balance is for (Setup › Bank accounts): its cash book account when that is
    in ringgit, else its first ringgit account in use; with the company's other accounts in use (another currency). Its
    label names the bank on the Budget page and its print: nothing about a bank is fixed in the app."""
    accts = con.execute("SELECT * FROM accounts WHERE entity_id = ? ORDER BY active DESC, cash_book DESC, sort, id", (eid,)).fetchall()
    live = [a for a in accts if a["active"] is None or a["active"]]
    myr = next((a for a in live if (a["currency"] or "MYR") == "MYR"), None)
    live_ids = {a["id"] for a in live}
    stopped = None if myr else next((a for a in accts if a["id"] not in live_ids and (a["currency"] or "MYR") == "MYR"), None)
    pick = lambda a: {k: a[k] for k in ("id", "label", "bank", "number", "currency")}
    return {"account": pick(myr) if myr else None, "stopped": pick(stopped) if stopped else None,
            "others": [pick(a) for a in live if (a["currency"] or "MYR") != "MYR"]}


def lines(con, eid, month):
    return con.execute("SELECT * FROM budget_lines WHERE entity_id = ? AND month = ? ORDER BY sort, id", (eid, month)).fetchall()


def _out_payments(con, eid, month):
    return con.execute(
        """SELECT p.*, py.bank_details FROM payments p LEFT JOIN payees py ON py.id = p.payee_id
           WHERE p.entity_id = ? AND p.month = ? AND p.direction = 'out' ORDER BY p.due_date, p.id""", (eid, month)).fetchall()


def next_month_text(text):
    """A description for the month after: 'Oct 2026' becomes 'Nov 2026', 'October' becomes 'November'."""
    def swap(m):
        n = _NAMES[m[1]]
        year = int(m[2]) if m[2] else None
        if n == 12:
            n, year = 1, year + 1 if year else None
        else:
            n += 1
        name = calendar.month_name[n] if len(m[1]) > 3 else calendar.month_abbr[n]
        return f"{name} {year}" if year else name
    return _MONTH_TEXT.sub(swap, text or "")


# ---------- what was paid against a line ----------

def actual(con, pay):
    """What was paid on a linked payment: its bank lines' total, else its amount once it is paid, else None."""
    if not pay:
        return None
    found = db.linked_total(con, pay)
    if found is not None:
        return found
    return pay["amount"] if pay["paid_date"] else None


def status(budget, paid, currency):
    """How what was paid compares with the line's budget: {code, text, tone, diff}."""
    if paid is None:
        return {"code": "not_paid", "text": "Not paid yet", "tone": "grey", "diff": None}
    if budget is None:
        return {"code": "no_budget", "text": "No budget set", "tone": "grey", "diff": None}
    diff = round(paid - budget, 2)
    if abs(diff) <= MATCHED:
        return {"code": "matched", "text": "Matched", "tone": "ok", "diff": diff}
    if diff < 0:
        return {"code": "under", "text": f"Under by {db.money(-diff, currency)}", "tone": "warn", "diff": diff}
    return {"code": "over", "text": f"Over by {db.money(diff, currency)}", "tone": "bad", "diff": diff}


def line_left(con, line, pay, as_at):
    """What of a line is still to pay from a bank balance taken on as_at: nothing once its payment was paid by then (with
    bank lines linked, those dated by then are taken off the budget instead), else the budget. None for a blank amount."""
    if line["amount"] is None:
        return None
    if not pay:
        return line["amount"]
    if db.linked_total(con, pay) is None:
        return 0 if pay["paid_date"] and pay["paid_date"] <= as_at else line["amount"]
    by_then = sum(-r[0] for r in con.execute(
        f"SELECT amount FROM {db.line_links(con)} WHERE payment_id = ? AND txn_date <= ?", (pay["id"], as_at)))
    left = round(line["amount"] - by_then, 2)
    return left if left > MATCHED else 0


def paid_by(con, pay, paid, as_at):
    """What of a linked payment was paid by as_at, by the rule line_left uses: with bank lines linked, those dated by
    then; without, all of it once its paid date is by then, else nothing."""
    if not pay or paid is None:
        return 0
    if db.linked_total(con, pay) is not None:
        return round(sum(-r[0] for r in con.execute(
            f"SELECT amount FROM {db.line_links(con)} WHERE payment_id = ? AND txn_date <= ?", (pay["id"], as_at))), 2)
    return paid if pay["paid_date"] and pay["paid_date"] <= as_at else 0


def payment_left(con, pay, as_at):
    """What of a payment is still to pay as at a date: by its budget line when the month's stored budget has one for it,
    else by the payment itself (db.still_to_pay)."""
    line = con.execute("SELECT * FROM budget_lines WHERE payment_id = ?", (pay["id"],)).fetchone()
    return line_left(con, line, pay, as_at) if line else db.still_to_pay(con, pay, as_at)


def _add(totals, cur, n):
    totals[cur] = round(totals.get(cur, 0) + (n or 0), 2)


def worked_out(con, eid, month, as_at):
    """A month with no stored budget: its payments out, split at the date the bank balance was taken (as_at): what is
    still to be paid from that balance (to_pay, part paid ones with only the rest, due what that is the rest of, and
    estimate set while the lines linked so far fall short of one), with its total per currency, and what was paid by
    then and so is already out of it. Money received is left out."""
    to_pay, paid, totals = [], [], {}
    for p in _out_payments(con, eid, month):
        left = db.still_to_pay(con, p, as_at)
        row = {k: p[k] for k in ("id", "description", "amount", "currency", "amount_is_estimate", "due_date", "paid_date",
                                 "bank_details")}
        if left == 0 and p["paid_date"]:
            paid.append(row)
        else:
            found = db.linked_total(con, p)
            to_pay.append({**row, "to_pay": left, "due": db.budgeted_at(con, p, found), "estimate": db.open_estimate(con, p, found)})
            _add(totals, p["currency"], left)
    return to_pay, paid, totals


def view(con, eid, month, as_at):
    """The stored budget as at a date: each line with what was paid and how that compares, what is still to pay from the
    balance and what is already out of it (per currency), the month's payments for the link lists, and those not on any
    line."""
    pays = {p["id"]: p for p in _out_payments(con, eid, month)}
    out, to_pay, in_balance, sums = [], {}, {}, {}
    for ln in lines(con, eid, month):
        pay = pays.get(ln["payment_id"]) or (con.execute("SELECT * FROM payments WHERE id = ?", (ln["payment_id"],)).fetchone()
                                              if ln["payment_id"] else None)
        paid = actual(con, pay)
        st = status(ln["amount"], paid, ln["currency"])
        if paid is None and pay and pay["paid_date"]:
            st = {"code": "paid_no_amount", "text": "Paid, no amount", "tone": "grey", "diff": None}
        left = line_left(con, ln, pay, as_at)
        done = left == 0 and bool(pay and pay["paid_date"])
        cur = ln["currency"]
        s = sums.setdefault(cur, {"budget": 0, "paid": 0, "diff": 0, "paid_by": 0})
        _add(s, "budget", ln["amount"])
        if paid is not None:
            _add(s, "paid", paid)
            _add(s, "diff", st["diff"])
            _add(s, "paid_by", paid_by(con, pay, paid, as_at))  # paid against the budget by the balance date (Budget vs paid)
        _add(in_balance if done else to_pay, cur, ln["amount"] if done else left)
        out.append({**{k: ln[k] for k in ("id", "description", "details", "amount", "currency", "payment_id")},
                    "paid": paid, "status": st, "to_pay": left, "in_balance": done,
                    "due_date": pay["due_date"] if pay else None, "paid_date": pay["paid_date"] if pay else None})
    linked = {ln["payment_id"] for ln in out if ln["payment_id"]}
    row = lambda p: {k: p[k] for k in ("id", "description", "amount", "currency", "due_date", "paid_date")}
    return {"lines": out, "totals": to_pay, "in_balance": in_balance, "sums": sums,
            "payments": [{**row(p), "line_id": next((x["id"] for x in out if x["payment_id"] == p["id"]), None)} for p in pays.values()],
            "not_in_budget": [row(p) for p in pays.values() if p["id"] not in linked]}


# ---------- setting up, and editing ----------

def _new_line(con, eid, month, sort, description, details, amount, currency, pay=None, payee_id=None, category=None,
              gross=None, allowance=None, section=None):
    vals = {"entity_id": eid, "month": month, "description": description, "details": details, "amount": amount,
            "currency": currency, "payment_id": pay["id"] if pay else None,
            "payee_id": pay["payee_id"] if pay else payee_id, "category": pay["category"] if pay else category, "sort": sort}
    if ready(con):
        vals.update(gross=gross, allowance=allowance, section=section)
    cur = con.execute(f"INSERT INTO budget_lines ({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})", tuple(vals.values()))
    return cur.lastrowid


def _from_payment(con, eid, month, sort, p):
    gross, allowance = _payee_figures(con, p["payee_id"])
    return _new_line(con, eid, month, sort, p["description"], p["bank_details"], db.budgeted_at(con, p, db.linked_total(con, p)),
                     p["currency"], p, gross=gross, allowance=allowance)


def _match(old, free, want):
    """Pairs lines with payments of the same currency: same payee and same description first, then the same payee, then
    the same description (want(line) is the description to look for). Returns {line id: payment}."""
    match = {}
    same = lambda p, ln: p["currency"] == ln["currency"]
    tests = (lambda p, ln: ln["payee_id"] and p["payee_id"] == ln["payee_id"] and p["description"].strip().lower() == want(ln),
             lambda p, ln: ln["payee_id"] and p["payee_id"] == ln["payee_id"],
             lambda p, ln: p["description"].strip().lower() == want(ln))
    for test in tests:
        for ln in old:
            if ln["id"] not in match:
                p = next((p for p in free if same(p, ln) and test(p, ln)), None)
                if p:
                    match[ln["id"]] = p
                    free.remove(p)
    return match


def _copy(con, eid, month, prev):
    """The previous month's lines, with their amounts, details and order, each linked to this month's payment of the
    same payee (the one with the same description once the month names move on, if the payee has several), else to the
    one whose description is the same then; no match stays unlinked. Each takes the gross and allowance of its recurring
    payment when that has either, else the previous line's, and keeps the line's own budget section."""
    old = lines(con, eid, prev)
    match = _match(old, _out_payments(con, eid, month), lambda ln: next_month_text(ln["description"]).strip().lower())
    for i, ln in enumerate(old):
        pay = match.get(ln["id"])
        own = _payee_figures(con, pay["payee_id"] if pay else ln["payee_id"])
        gross, allowance = own if own != (None, None) else figures(ln)
        _new_line(con, eid, month, i, next_month_text(ln["description"]), ln["details"], ln["amount"], ln["currency"],
                  pay, ln["payee_id"], ln["category"], gross=gross, allowance=allowance, section=_column(ln, "section"))
    return len(old)


def link_new(con, eid, month):
    """Links the month's lines that have no payment to payments added since (the recurring ones when the month is opened),
    as set up does. Does nothing without a stored budget."""
    if not header(con, eid, month):
        return
    free = [p for p in _out_payments(con, eid, month)
            if not con.execute("SELECT 1 FROM budget_lines WHERE payment_id = ?", (p["id"],)).fetchone()]
    open_ = {ln["id"]: ln for ln in lines(con, eid, month) if not ln["payment_id"]}
    for lid, p in _match(list(open_.values()), free, lambda ln: ln["description"].strip().lower()).items():
        sets = {"payment_id": p["id"], "payee_id": p["payee_id"], "category": p["category"], **_taken_on_link(con, open_[lid], p)}
        con.execute(f"UPDATE budget_lines SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), lid))


def _taken_on_link(con, ln, p):
    """What a line takes when it becomes linked to payment p: with neither gross nor allowance of its own, those of the
    payment's recurring payment."""
    if figures(ln) != (None, None):
        return {}
    gross, allowance = _payee_figures(con, p["payee_id"])
    return {} if (gross, allowance) == (None, None) else {"gross": gross, "allowance": allowance}


def set_up(con, eid, month):
    """Stores the month's budget: a copy of the month before's when that has one, else a line for each payment out of
    the month. Returns how many lines."""
    if header(con, eid, month):
        raise ValueError("This month's budget is already set up.")
    con.execute("INSERT INTO budgets (entity_id, month, set_up_at) VALUES (?, ?, ?)", (eid, month, db.now()))
    prev = db.shift_month(month, -1)
    before = header(con, eid, prev)
    if before:
        if _column(before, "buffer_pct") is not None:  # the buffer carries on; the fund requisition is chosen each month
            con.execute("UPDATE budgets SET buffer_pct = ? WHERE entity_id = ? AND month = ?", (before["buffer_pct"], eid, month))
        n, how = _copy(con, eid, month, prev), f"copied from {db.month_label(prev)}"
    else:
        for i, p in enumerate(_out_payments(con, eid, month)):
            _from_payment(con, eid, month, i, p)
        n, how = len(lines(con, eid, month)), "made from its payments"
    db.log(con, f"Budget set up for {db.month_label(month)}: {n} lines {how}")
    return n


def _amount(v):
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise ValueError("That amount isn't a number.")
    if not math.isfinite(n) or n < 0:
        raise ValueError("Enter an amount of 0 or more.")
    return round(n, 2)


def _figure(v, label):
    """A line's gross or allowance from the page: None for empty, else an amount of 0 or more to the cent."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        n = math.nan if isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        n = math.nan
    if not math.isfinite(n) or n < 0:
        raise ValueError(f"{label}: enter an amount of 0 or more, or leave it empty.")
    return round(n, 2) + 0.0


def _section(v):
    """A line's own budget section: None (follow its payment type), 'top' or 'bottom'."""
    if v in (None, ""):
        return None
    if not isinstance(v, str) or v not in SECTIONS:
        raise ValueError("Section: follow the payment type, or choose " + " or ".join(SECTIONS.values()) + ".")
    return v


def _linkable(con, ln, pid):
    p = con.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
    if not p or p["entity_id"] != ln["entity_id"] or p["month"] != ln["month"] or p["direction"] != "out":
        raise ValueError("Choose one of this month's payments out.")
    if p["currency"] != ln["currency"]:
        raise ValueError(f"That payment is in {p['currency']}, this line in {ln['currency']}.")
    other = con.execute("SELECT 1 FROM budget_lines WHERE payment_id = ? AND id != ?", (pid, ln["id"])).fetchone()
    if other:
        raise ValueError("That payment is already on another line.")
    return p


def add_line(con, eid, month, fields):
    """A new line at the end: blank, or made from one of the month's payments (payment_id) not on a line yet."""
    if not header(con, eid, month):
        raise ValueError("Set up this month's budget first.")
    top = con.execute("SELECT COALESCE(MAX(sort), -1) FROM budget_lines WHERE entity_id = ? AND month = ?", (eid, month)).fetchone()[0]
    if fields.get("payment_id"):
        p = con.execute("SELECT p.*, py.bank_details FROM payments p LEFT JOIN payees py ON py.id = p.payee_id WHERE p.id = ?",
                        (fields["payment_id"],)).fetchone()
        if not p or p["entity_id"] != eid or p["month"] != month or p["direction"] != "out":
            raise ValueError("Choose one of this month's payments out.")
        if con.execute("SELECT 1 FROM budget_lines WHERE payment_id = ?", (p["id"],)).fetchone():
            raise ValueError("That payment is already on a line.")
        lid = _from_payment(con, eid, month, top + 1, p)
    else:
        currency = fields.get("currency") or "MYR"
        if currency not in {r[0] for r in con.execute("SELECT currency FROM accounts WHERE entity_id = ?", (eid,))} | {"MYR"}:
            raise ValueError("This company has no account in that currency.")
        lid = _new_line(con, eid, month, top + 1, (fields.get("description") or "").strip(), None, _amount(fields.get("amount")), currency)
    db.log(con, f"Budget {db.month_label(month)}: added a line")
    return lid


def update_line(con, lid, fields):
    ln = con.execute("SELECT * FROM budget_lines WHERE id = ?", (lid,)).fetchone()
    if not ln:
        raise LookupError("This line has already been removed.")
    sets = {}
    if "description" in fields:
        sets["description"] = (fields["description"] or "").strip()
    if "details" in fields:
        sets["details"] = (fields["details"] or "").strip() or None
    if "amount" in fields:
        sets["amount"] = _amount(fields["amount"])
    taken = {}
    if "payment_id" in fields:
        pid = fields["payment_id"] or None
        sets["payment_id"] = pid
        if pid:
            p = _linkable(con, ln, pid)
            sets.update(payee_id=p["payee_id"], category=p["category"])
            if pid != ln["payment_id"]:
                taken = _taken_on_link(con, ln, p)
    if ready(con):
        if "gross" in fields:
            sets["gross"] = _figure(fields["gross"], "Gross")
        if "allowance" in fields:
            sets["allowance"] = _figure(fields["allowance"], "Allowance / Insurances")
        if "section" in fields:
            sets["section"] = _section(fields["section"])
        if "gross" not in sets and "allowance" not in sets:  # what the same change types wins over the recurring payment's
            sets.update(taken)
    if sets:
        con.execute(f"UPDATE budget_lines SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), lid))
        db.log(con, f"Budget {db.month_label(ln['month'])}: changed {ln['description'] or 'a line'} "
                    f"({', '.join(k.replace('_id', '') for k in sets)})")


def delete_lines(con, ids):
    """Removes lines from the budget (their payments are not touched). Returns how many were removed."""
    n = 0
    for lid in ids:
        ln = con.execute("SELECT * FROM budget_lines WHERE id = ?", (lid,)).fetchone()
        if ln:
            con.execute("DELETE FROM budget_lines WHERE id = ?", (lid,))
            n += 1
    if n:
        db.log(con, f"Budget: removed {n} line{'s' if n > 1 else ''}")
    return n


def update_header(con, eid, month, fields):
    if not header(con, eid, month):
        raise ValueError("Set up this month's budget first.")
    sets = {}
    if "balance" in fields:
        sets["balance"] = None if fields["balance"] in (None, "") else _balance(fields["balance"])
    if "as_at" in fields:
        sets["as_at"] = fields["as_at"] or None
    if ready(con):
        if "buffer_pct" in fields:
            sets["buffer_pct"] = _kept_as_typed(fields["buffer_pct"], 100,
                                                "Buffer: enter a percentage from 0 to 100, with at most 2 decimals, or leave it empty.")
        if "requisition" in fields:
            sets["requisition"] = _kept_as_typed(fields["requisition"], 1e12,
                                                 "Fund requisition: enter an amount of 0 or more, with at most 2 decimals, "
                                                 "or leave it empty to use the suggestion.")
    if sets:
        con.execute(f"UPDATE budgets SET {', '.join(k + ' = ?' for k in sets)} WHERE entity_id = ? AND month = ?",
                    (*sets.values(), eid, month))


def _kept_as_typed(v, most, refusal):
    """A figure the app keeps exactly as typed: None for empty; else 0 to most with at most 2 decimals. One it would have
    to round or change is refused instead."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        n = math.nan if isinstance(v, bool) else float(v)
    except (TypeError, ValueError, OverflowError):
        n = math.nan
    if not math.isfinite(n) or not 0 <= n <= most or round(n, 2) != n:
        raise ValueError(refusal)
    return n + 0.0  # -0 is 0


def _balance(v):
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise ValueError("That balance isn't a number.")
    if not math.isfinite(n):
        raise ValueError("That balance isn't a number.")
    return round(n, 2)
