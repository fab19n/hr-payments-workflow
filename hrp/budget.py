"""A company's stored budget for a payroll month (payments.month), kept as set up and then edited by hand: its lines,
the payment each is linked to, and what was paid against them. A budget covers the payments of its payroll month, which
includes the bills and statutory payments paid early in the month after. Changing a line never changes a payment.

What a budget counts is worked out here and nowhere else, as rows (_row): each stored line, and each payment out of the
month that no stored line is linked to (a payment with no line is counted, never left out), or for a month with no
stored budget each of its payments out. The Budget page and its prints, the Excel, the Overview and Next up all read
these rows or the rules behind them (line_left, db.still_to_pay, payment_left), so they can't disagree. A payment on a
line is counted once, through the line."""
import calendar
import json
import math
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from . import db, rulebook, rules

MATCHED = 0.01  # paid within this of the budget is 'Matched'
SHEET_SINCE = 42  # the update that added what the approval sheet needs: gross, allowance, section, buffer, requisition
MARKS_SINCE = 43  # the update that added a line's payment_removed and linked_auto marks
# The two parts of the budget a money-out row goes in: by its payment type (Setup › Payment types), or the line's own choice.
SECTIONS = rules.BUDGET_SECTIONS
# The order of the payment types inside each part of the approval sheet; every other type follows in Setup's order, and
# rows with no type come last.
TYPE_ORDER = {"top": ("director", "salary", "consultant", "claim", "claim_overseas"),
              "bottom": ("statutory", "utility", "rental", "transfer", "other")}
_NAMES = {n.lower(): i for i in range(1, 13) for n in (calendar.month_abbr[i], calendar.month_name[i])} | {"sept": 9}
# A month in a line's description that moves on when the budget is copied: one with its year beside it, never a month word
# alone (May Tan, Jan Lee, "for March" stay as typed). Named: Oct 2026, Oct 26, Oct'26, Oct-26, Oct/26, in any case, Sep
# or Sept. As numbers with a year from 2000 to 2099: 10/2026, 10-2026, 2026-10, never part of a full date (15/10/2026).
_MONTH_TEXT = re.compile(
    r"\b(?P<name>" + "|".join(sorted(_NAMES, key=len, reverse=True)) + r")(?P<sep>\s*['’]\s*|[ \-/])(?P<year>20\d{2}|\d{2})\b"
    r"|(?<![\d/.\-])(?P<mm>0?[1-9]|1[0-2])(?P<msep>[/\-])(?P<myear>20\d{2})\b(?![/.\-]\d)"
    r"|(?<![\d/.\-])(?P<ymyear>20\d{2})-(?P<ymm>0[1-9]|1[0-2])\b(?![/.\-]\d)", re.I)


def ready(con):
    """True once the records have what the approval sheet needs (update 42). Below it (a test that stops short of it)
    budgets are kept as before: nothing reads or writes the new columns."""
    return con.execute("PRAGMA user_version").fetchone()[0] >= SHEET_SINCE


def marks(con):
    """True once budget lines can hold the payment_removed and linked_auto marks (update 43)."""
    return con.execute("PRAGMA user_version").fetchone()[0] >= MARKS_SINCE


def removed(ln):
    """True for a line whose payment was deleted (the line stays, not counted, until it is linked again or deleted)."""
    return bool(_column(ln, "payment_removed"))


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


def _own_figures(con, ln, payee_id):
    """A line's gross and allowance as they go with it to a row of recurring payment payee_id. None of them when they are
    another recurring payment's: the one the line was of holds the same two, so the app carried them from it and no person
    typed them, and they would show under another's name. payee_id None (a payment added by hand, of no recurring
    payment) says of no one that they are another's, so they stay."""
    mine = figures(ln)
    another = bool(payee_id) and payee_id != ln["payee_id"]
    return (None, None) if another and mine == _payee_figures(con, ln["payee_id"]) else mine


def _line_payee(con, ln, p, held):
    """The recurring payment a line is of once it is on payment p, holding the gross and allowance held: p's. One added by
    hand has none: the line then stays its own recurring payment's while what it holds is that one's two, so a later link
    to another's payment still knows whose they are (_own_figures)."""
    if p["payee_id"] or p["id"] == ln["payment_id"]:
        return p["payee_id"] or ln["payee_id"]
    return ln["payee_id"] if held != (None, None) and held == _payee_figures(con, ln["payee_id"]) else None


def carried_from(con, ln, pay):
    """The name of the recurring payment a line's gross and allowance were carried from, when the page should say so (with
    a Clear button), else None. All of these hold: the line holds either figure and they are the two its recurring payment
    holds now (so the app carried them, and no person typed or changed them: _own_figures tells them apart the same way);
    the line still counts as that recurring payment's; and its payment (pay) has no recurring payment of its own, or it has
    no payment. The app can't know whose they should be there: a line moved from the wrong person's payment to one added by
    hand keeps them (the same path as a payment deleted and added again by hand)."""
    if not ready(con) or not ln["payee_id"] or figures(ln) == (None, None) or (pay is not None and pay["payee_id"]):
        return None
    if figures(ln) != _payee_figures(con, ln["payee_id"]):
        return None
    return con.execute("SELECT name FROM payees WHERE id = ?", (ln["payee_id"],)).fetchone()["name"]


def clear_carried(con, ln):
    """Clear, pressed beside the note carried_from asks for: empties the line's gross and allowance and takes the line off
    that recurring payment, so that neither fill_from_payee (it fills the lines of a recurring payment), next month's copy
    nor the app's own link (both take a recurring payment's figures for a line that is its) puts them back; a later link to
    a payment of a recurring payment still takes that one's, as for any line with none. Only what carried_from says is
    carried is cleared: figures a person has typed or changed since the page was read are left, with a message. Figures
    already empty: nothing to do (a second press, or another tab's). Changes no payment and no total."""
    if not ready(con) or figures(ln) == (None, None):
        return
    pay = con.execute("SELECT * FROM payments WHERE id = ?", (ln["payment_id"],)).fetchone() if ln["payment_id"] else None
    name = carried_from(con, ln, pay)
    if not name:
        raise ValueError("The gross and allowance on this line were changed since this page was read, so they were left as they are.")
    con.execute("UPDATE budget_lines SET gross = NULL, allowance = NULL, payee_id = NULL WHERE id = ?", (ln["id"],))
    db.log(con, f"Budget {db.month_label(ln['month'])}: cleared the gross and allowance on {ln['description'] or 'a line'}, "
                f"carried from {name}'s recurring payment")


def fill_from_payee(con, old, new, today=None):
    """A recurring payment's gross and allowance, saved, fill the lines of it that have both blank, in the stored budgets
    of the app's current payroll month and later (a month marked as filed never changes). A figure on a line is never
    replaced and an earlier month never touched. Only a save that changes them does this, so saving something else never
    fills again a line a person cleared. A line on a payment added by hand (_line_payee kept it this one's only for the
    figures it held then) isn't filled once those are cleared. Returns what it filled, in words."""
    gross, allowance = figures(new)
    if not ready(con) or (gross, allowance) == (None, None) or (old is not None and figures(old) == (gross, allowance)):
        return []
    found = con.execute(
        """SELECT l.id, l.month, l.description FROM budget_lines l
           JOIN budgets b ON b.entity_id = l.entity_id AND b.month = l.month
           LEFT JOIN months m ON m.entity_id = l.entity_id AND m.month = l.month
           LEFT JOIN payments p ON p.id = l.payment_id
           WHERE l.payee_id = ? AND l.gross IS NULL AND l.allowance IS NULL AND l.month >= ? AND m.closed_at IS NULL
             AND (p.id IS NULL OR p.payee_id = l.payee_id)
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
    """A description for the month after: each month with its year beside it moves on one (_MONTH_TEXT), December into
    January of the next year. 'Oct 2026' becomes 'Nov 2026', 'OCTOBER 26' 'NOVEMBER 26', "Dec'26" "Jan'27", 'Sept 2026'
    'Oct 2026', '12/2026' '01/2027', '2026-10' '2026-11'. A name is written as it was: in full or short, and in the same
    capitals. A month word with no year is left as typed (it may be a name)."""
    def on(n, y):
        return (1, y + 1) if n == 12 else (n + 1, y)

    def swap(m):
        if m["name"]:
            word = m["name"]
            was = _NAMES[word.lower()]
            n, y = on(was, int(m["year"]))
            full = len(word) > 3 and word.lower() == calendar.month_name[was].lower()
            name = calendar.month_name[n] if full else calendar.month_abbr[n]
            name = name.upper() if word.isupper() else name.lower() if word.islower() else name
            return f"{name}{m['sep']}{y % 100:02d}" if len(m["year"]) == 2 else f"{name}{m['sep']}{y}"
        if m["mm"]:
            n, y = on(int(m["mm"]), int(m["myear"]))
            return (f"{n:02d}" if len(m["mm"]) == 2 else str(n)) + m["msep"] + str(y)
        n, y = on(int(m["ymm"]), int(m["ymyear"]))
        return f"{y}-{n:02d}"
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
    bank lines linked, those dated by then are taken off the budget instead, so a payment sent in parts keeps the rest of
    its line; but nothing once the payment itself has nothing left by then, its amount confirmed at what the bank lines
    paid), else the budget. A payment paid in full at a settled amount (_paid_settled) caps its line, as at a day before
    it went out, at what it still had to pay then: a line of 1,000 whose payment went out at 900 counts 900, not 1,000
    (never more than the line). A line whose payment was deleted (removed) counts nothing. A line with a blank amount
    counts what its payment still has to pay (db.still_to_pay; review R4), so a bill whose amount wasn't known when the
    budget was set up is counted once its payment has one; None while neither has an amount (or with no payment)."""
    if line["amount"] is None:
        return db.still_to_pay(con, pay, as_at) if pay else None
    if not pay:
        return 0 if removed(line) else line["amount"]
    capped = _paid_settled(con, pay)
    if db.linked_total(con, pay) is None:
        if pay["paid_date"] and pay["paid_date"] <= as_at:
            return 0
        return min(line["amount"], pay["amount"]) if capped else line["amount"]
    if _amount_settled(con, pay) and db.still_to_pay(con, pay, as_at) == 0:
        return 0
    by_then = sum(-r[0] for r in con.execute(
        f"SELECT amount FROM {db.line_links(con)} WHERE payment_id = ? AND txn_date <= ?", (pay["id"], as_at)))
    left = round(line["amount"] - by_then, 2)
    if capped:
        left = min(left, db.still_to_pay(con, pay, as_at) or 0)
    return left if left > MATCHED else 0


def _paid_settled(con, pay):
    """True when a payment is paid in full (by its bank lines, or its paid date when it has none) at an amount that says
    what it comes to (_amount_settled, and not marked an estimate): what it paid is then known, whatever day a balance
    was taken on."""
    if pay["amount"] is None or pay["amount_is_estimate"] or not _amount_settled(con, pay):
        return False
    if db.linked_total(con, pay) is None:
        return bool(pay["paid_date"])
    return db.still_to_pay(con, pay, "9999-12-31") == 0


def _amount_settled(con, pay):
    """True when a payment's amount says what it comes to: typed or confirmed by a person, recorded by an SQL voucher, or a
    note accepts the difference. Not while it is only what the bank lines linked so far add up to (a blank amount, an
    estimate, or a payment made from a bank line, filled in by statements.take_line_total): more may still be sent, so its
    line keeps the rest (line_left)."""
    if pay["difference_note"] or pay["planned_is_estimate"] is None:
        return True
    return con.execute("SELECT 1 FROM sql_entries WHERE payment_id = ?", (pay["id"],)).fetchone() is not None


def line_rest(con, pay):
    """What a payment's budget line still keeps over what its bank lines paid, when the payment's amount is not settled
    (only what those lines add up to: a blank amount filled in by them, a payment made from a bank line, or an estimate
    the lines cover in full) and nothing more is to pay on it by that amount: its Confirm tick then ends the rest
    (line_left). None otherwise. For the payment window: the tick is offered there only when it changes something (an
    estimate the lines fall short of has its own note and tick)."""
    if _amount_settled(con, pay):
        return None
    found = db.linked_total(con, pay)
    ln = con.execute("SELECT * FROM budget_lines WHERE payment_id = ?", (pay["id"],)).fetchone()
    if found is None or not ln or ln["amount"] is None or db.still_to_pay(con, pay, "9999-12-31"):
        return None
    rest = round(ln["amount"] - found, 2)
    return rest if rest > MATCHED else None


def money_paid(con, pay, as_at):
    """What had actually been paid on a payment by as_at, by the rule line_left uses: with bank lines linked, those dated
    by then; with none, its amount once its paid date is by then, None when that amount isn't known (never made up); else
    0."""
    if not pay:
        return 0
    if db.linked_total(con, pay) is not None:
        return round(sum(-r[0] for r in con.execute(
            f"SELECT amount FROM {db.line_links(con)} WHERE payment_id = ? AND txn_date <= ?", (pay["id"], as_at))), 2) + 0.0
    return pay["amount"] if pay["paid_date"] and pay["paid_date"] <= as_at else 0


def payment_left(con, pay, as_at):
    """What of a payment is still to pay as at a date: by its budget line when the month's stored budget has one for it,
    else by the payment itself (db.still_to_pay)."""
    line = con.execute("SELECT * FROM budget_lines WHERE payment_id = ?", (pay["id"],)).fetchone()
    return line_left(con, line, pay, as_at) if line else db.still_to_pay(con, pay, as_at)


def _add(totals, cur, n):
    totals[cur] = round(totals.get(cur, 0) + (n or 0), 2)


# ---------- the rows of a budget ----------

def _row(con, R, eid, month, as_at, ln, pay):
    """One row of a budget as at a date: the stored line ln with the payment it is linked to (pay, None for a typed one),
    or with ln None a payment counted as itself (it has no line). Its keys:
      kind 'line' or 'payment'; line_id, payment_id, payee_id; description, currency;
      category (the linked payment's type, else the line's), type_label; section (the line's own choice, else its type's),
      section_override and type_section;
      gross, allowance: shown only (the line's own; a payment with no line shows its recurring payment's);
      budgeted: what the row is budgeted at (the line's amount; a payment's own budgeted amount);
      net: still to pay from a balance taken on as_at (line_left, db.still_to_pay): 0 once done, None with no amount set;
      done: nothing left to pay, and its payment has a paid date on or before as_at;
      paid_by: the money actually paid by as_at (money_paid; None when it was paid but no amount is recorded), and
      in_paid when something was paid by then;
      due_date, paid_date, and date: the paid date once done, else the due date (None for a typed line with no payment);
      unpaid_estimate: a payment with no line, not done, whose amount is still an estimate;
      payment_removed: a line whose payment was deleted, which counts nothing (line_left) until linked again;
      from_payment: a line with a blank amount counted at what its payment still has to pay (line_left);
      pay_type: a person's pay (rulebook.pay_type of its type, or of the type the line was made with, so a salary line
      that lost its link is still pay);
      order: its place among rows of its type: the stored lines as the budget orders them, then payments by due date."""
    category = pay["category"] if pay else ln["category"]
    if ln is not None:
        left, budgeted = line_left(con, ln, pay, as_at), ln["amount"]
        (gross, allowance), own = figures(ln), _column(ln, "section")
    else:
        found = db.linked_total(con, pay)
        left, budgeted = db.still_to_pay(con, pay, as_at), db.budgeted_at(con, pay, found)
        (gross, allowance), own = _payee_figures(con, pay["payee_id"]), None
    paid_date = pay["paid_date"] if pay else None
    nothing_left = left == 0 or (left is None and pay is not None and db.still_to_pay(con, pay, as_at) == 0)
    done = bool(nothing_left and paid_date and paid_date <= as_at)
    paid = money_paid(con, pay, as_at)
    due = pay["due_date"] if pay else None
    type_section = R.budget_section(category)
    return {"kind": "payment" if ln is None else "line", "line_id": None if ln is None else ln["id"],
            "payment_id": pay["id"] if pay else None, "payee_id": (pay if ln is None else ln)["payee_id"],
            "description": (pay if ln is None else ln)["description"], "currency": (pay if ln is None else ln)["currency"],
            "category": category, "type_label": R.label(category) if category else None,
            "section": own or type_section, "section_override": own, "type_section": type_section,
            "gross": gross, "allowance": allowance, "budgeted": budgeted,
            "net": 0 if done else left, "done": done, "paid_by": paid, "in_paid": paid is None or paid > 0 or done,
            "due_date": due, "paid_date": paid_date, "date": paid_date if done else due,
            "unpaid_estimate": bool(ln is None and not done and (pay["amount_is_estimate"]
                                                                 or db.open_estimate(con, pay, found) is not None)),
            "payment_removed": ln is not None and removed(ln),
            "from_payment": bool(ln is not None and ln["amount"] is None and pay is not None and pay["amount"] is not None),
            "pay_type": any(k and R.pay_type(k, month, eid) for k in (category, None if ln is None else ln["category"])),
            "order": [1, due or "", pay["id"]] if ln is None else [0, ln["sort"], ln["id"]]}


def _payment_row(con, R, eid, month, as_at, p):
    """A payment counted as itself (_row), with what the page and prints show of it besides."""
    found = db.linked_total(con, p)
    return {**_row(con, R, eid, month, as_at, None, p), "amount": p["amount"], "amount_is_estimate": p["amount_is_estimate"],
            "bank_details": p["bank_details"], "estimate": db.open_estimate(con, p, found)}


def already_paid(rows):
    """What was actually paid by the balance date, per currency: {total: the money paid (never a budget amount), count:
    the rows with something paid by then, unknown: those of them paid with no amount recorded, which the total leaves
    out}."""
    out = {}
    for r in rows:
        if r["in_paid"]:
            s = out.setdefault(r["currency"], {"total": 0, "count": 0, "unknown": 0})
            s["count"] += 1
            if r["paid_by"] is None:
                s["unknown"] += 1
            else:
                s["total"] = round(s["total"] + r["paid_by"], 2)
    return out


def likely_twice(line_rows, unlined):
    """Pairs of a line with no payment and a payment with no line that look like the same thing, which would then be
    counted twice: in the same currency, with the same description (capitals aside) or the same recurring payment. Only a
    line with an amount: one with none (or 0) counts nothing, and linking it would take the payment's money out of what is
    still to pay. Each row is in one pair at most (both signs first). Nothing is linked here: the page offers Link to
    line."""
    words = lambda r: (r["description"] or "").strip().lower()
    same_words = lambda ln, p: bool(words(ln)) and words(ln) == words(p)
    same_payee = lambda ln, p: bool(ln["payee_id"]) and ln["payee_id"] == p["payee_id"]
    tests = (("same description and recurring payment", lambda ln, p: same_words(ln, p) and same_payee(ln, p)),
             ("same description", same_words), ("same recurring payment", same_payee))
    free, taken, out = list(unlined), set(), []
    for why, test in tests:
        for ln in line_rows:
            if ln["payment_id"] or ln["payment_removed"] or ln["line_id"] in taken or not (ln["budgeted"] or 0) > 0:
                continue
            p = next((p for p in free if p["currency"] == ln["currency"] and test(ln, p)), None)
            if p:
                taken.add(ln["line_id"])
                free.remove(p)
                out.append({"line_id": ln["line_id"], "payment_id": p["payment_id"], "currency": ln["currency"],
                            "line_description": ln["description"], "payment_description": p["description"],
                            "line_amount": ln["budgeted"], "payment_amount": p["budgeted"], "why": why})
    order = {ln["line_id"]: i for i, ln in enumerate(line_rows)}
    return sorted(out, key=lambda x: order[x["line_id"]])


def worked_out(con, eid, month, as_at):
    """A month with no stored budget: its payments out as rows (_row), split at the date the bank balance was taken
    (as_at): what is still to be paid from that balance (to_pay, part paid ones with only the rest, due what that is the
    rest of, and estimate set while the lines linked so far fall short of one), with its total per currency, and what is
    done: paid by then and so already out of it. Money received is left out."""
    R = rulebook.get(con)
    to_pay, paid, totals = [], [], {}
    for p in _out_payments(con, eid, month):
        row = _payment_row(con, R, eid, month, as_at, p)
        row = {**row, "id": p["id"], "to_pay": row["net"], "due": row["budgeted"]}
        if row["done"]:
            paid.append(row)
        else:
            to_pay.append(row)
            _add(totals, p["currency"], row["net"])
    return to_pay, paid, totals


def view(con, eid, month, as_at):
    """The stored budget as at a date: each line (_row) with what was paid and how that compares; the month's payments
    with no line (unlined, counted beside the lines); what is still to pay from the balance per currency, over both; what
    was actually paid by then (already_paid), over both; the sums of the lines against what was paid (sums: lines only);
    the pairs that look counted twice (double_counts), and typed_and_unlined when there are payments with no line beside
    lines with no payment and an amount; and the month's payments for the link lists."""
    R = rulebook.get(con)
    pays = {p["id"]: p for p in _out_payments(con, eid, month)}
    out, to_pay, sums = [], {}, {}
    for ln in lines(con, eid, month):
        pay = pays.get(ln["payment_id"]) or (con.execute("SELECT * FROM payments WHERE id = ?", (ln["payment_id"],)).fetchone()
                                              if ln["payment_id"] else None)
        paid = actual(con, pay)
        st = status(ln["amount"], paid, ln["currency"])
        if paid is None and pay and pay["paid_date"]:
            st = {"code": "paid_no_amount", "text": "Paid, no amount", "tone": "grey", "diff": None}
        if not pay and removed(ln):
            st = {"code": "payment_removed", "text": "Payment removed: not counted", "tone": "grey", "diff": None}
        if st["code"] == "under" and _amount_settled(con, pay) and not db.still_to_pay(con, pay, "9999-12-31"):
            # Paid less than budgeted with its amount settled: the line has nothing left (line_left), so it isn't "under".
            st = {**st, "code": "settled_under", "text": f"Settled {db.money(-st['diff'], ln['currency'])} under", "tone": "ok"}
        row = _row(con, R, eid, month, as_at, ln, pay)
        cur = ln["currency"]
        s = sums.setdefault(cur, {"budget": 0, "paid": 0, "diff": 0, "paid_by": 0})
        if not row["payment_removed"]:  # a line not counted is not budgeted either
            _add(s, "budget", ln["amount"])
        if paid is not None:
            _add(s, "paid", paid)
            _add(s, "diff", st["diff"])
            _add(s, "paid_by", money_paid(con, pay, as_at))  # paid against the budget by the balance date (Budget vs paid)
        if not row["done"]:
            _add(to_pay, cur, row["net"])
        carried = carried_from(con, ln, pay)  # only on a line the page must note; never an amount or bank detail
        out.append({**row, **{k: ln[k] for k in ("id", "details", "amount", "payment_id")},
                    "paid": paid, "status": st, "to_pay": row["net"], "in_balance": row["done"],
                    **({"carried_from": carried} if carried else {})})
    # A payment on any stored line is counted through that line (payment_left reads the same one).
    on_a_line = {r[0] for r in con.execute(
        """SELECT l.payment_id FROM budget_lines l JOIN payments p ON p.id = l.payment_id
           WHERE p.entity_id = ? AND p.month = ?""", (eid, month))}
    unlined = [_payment_row(con, R, eid, month, as_at, p) for p in pays.values() if p["id"] not in on_a_line]
    for r in unlined:
        if not r["done"]:
            _add(to_pay, r["currency"], r["net"])
    brief = lambda p: {k: p[k] for k in ("id", "description", "amount", "currency", "due_date", "paid_date")}
    return {"lines": out, "unlined": unlined, "totals": to_pay, "already_paid": already_paid(out + unlined), "sums": sums,
            "from_payment": [x["id"] for x in out if x["from_payment"]],
            "double_counts": likely_twice(out, unlined),
            "typed_and_unlined": bool(unlined) and any(not x["payment_id"] and not x["payment_removed"] and (x["amount"] or 0) > 0
                                                       for x in out),
            "section_names": SECTIONS,
            "payments": [{**brief(p), "line_id": next((x["id"] for x in out if x["payment_id"] == p["id"]), None)} for p in pays.values()],
            "not_in_budget": [brief(pays[r["payment_id"]]) for r in unlined]}


def rows_as_at(con, eid, month, as_at):
    """Every row the budget counts as at a date, and what is still to pay per currency: the stored budget's lines and the
    payments with no line, or for a month with no stored budget its payments out."""
    if header(con, eid, month):
        v = view(con, eid, month, as_at)
        return v["lines"] + v["unlined"], v["totals"]
    to_pay, paid, totals = worked_out(con, eid, month, as_at)
    return to_pay + paid, totals


def is_pay_payment(con, R, p):
    """True when a payment (a payments row) is a person's pay for the Overview: its own type is a pay type in its own payroll
    month (rulebook.pay_type), or the stored budget line it is on was made with a pay type (a line keeps the type it was
    made with when its payment's type is edited afterwards, so a salary given another type stays pay). The one rule every
    figure on the Overview goes by: the Still to pay card (is_pay_row), Due and overdue and Next up leave out the amount and
    the name of exactly these payments, so no figure of one less a figure of another is a person's pay."""
    if R.pay_type(p["category"], p["month"], p["entity_id"]):
        return True
    ln = con.execute("SELECT category, month FROM budget_lines WHERE payment_id = ?", (p["id"],)).fetchone()
    return bool(ln and ln["category"] and R.pay_type(ln["category"], ln["month"], p["entity_id"]))


def is_pay_row(con, R, eid, r):
    """True when a row (_row) is a person's pay for the Overview: a row with a payment is pay by is_pay_payment, the rule
    Due and overdue and Next up use for the amounts they show; a row with no payment (a typed line, or a line that lost its
    payment) by the type its line was made with (_row's pay_type, so a salary line that lost its payment is pay). A typed
    line with no type counts as other: nothing kept says it is pay."""
    if not r["payment_id"]:
        return bool(r["pay_type"])
    p = con.execute("SELECT * FROM payments WHERE id = ?", (r["payment_id"],)).fetchone()
    return bool(p and is_pay_payment(con, R, p))


def _names_zakat(con, description, payee_id):
    """Whether a description, or the name of the payee, speaks of zakat (statutory.kinds_of_name: the word zakat, or a
    collector's name such as PPZ, LZS, MAIWP, Pusat Pungutan or Baitulmal), or the recurring payment is marked as zakat in
    its drawer (update 52, review R11)."""
    from . import statutory
    if "zakat" in statutory.kinds_of_name(description):
        return True
    y = payee_id and con.execute("SELECT * FROM payees WHERE id = ?", (payee_id,)).fetchone()
    if not y:
        return False
    return bool(("zakat" in y.keys() and y["zakat"]) or "zakat" in statutory.kinds_of_name(y["name"]))


def is_zakat_payment(con, p):
    """True when a payment (a payments row) is zakat paid over, by the words of its description or its payee's name
    (statutory.kinds_of_name), or by its recurring payment marked as zakat (_names_zakat): the one test every place
    that hides zakat figures goes by. Zakat is about 2.5% of pay, so one payer's amount would tell their pay (owner, 4 December):
    the Overview and Next up keep its name but never its amount, and leave it out of every total they show, as they do
    pay (is_pay_payment). PCB, EPF and SOCSO are treated so only for a company with one person on its payroll
    (is_one_person_statutory; owner, 18 December)."""
    return _names_zakat(con, p["description"], p["payee_id"])


# The statutory kinds worked out from each person's pay (statutory.kinds_of_name): EPF, SOCSO with EIS and SKBBK (PERKESO
# collects the three), PCB, and the HRDF levy (1% of wages). Where a company has one person on its payroll, each is that
# person's deductions or a share of their pay, so it tells their pay (owner, 18 December).
PERSON_KINDS = frozenset({"epf", "socso", "eis", "skbbk", "pcb", "hrdf"})


def head_count(con, eid, month):
    """How many people a company has on its payroll in a payroll month, or None when it isn't known: the people on the
    Summary of the month's latest payroll check (its report's pay list); failing that, the staff records, the recurring
    payments in use of a pay type (a salary, a director's allowance: rulebook.pay_type) that cover the month, each name
    once (one person paid a salary and an allowance is one). None when neither knows of anyone."""
    from . import payrollcheck
    if payrollcheck.ready(con):
        r = con.execute("""SELECT json_array_length(report, '$.pay.people') FROM payroll_checks
                           WHERE entity_id = ? AND month = ? ORDER BY id DESC LIMIT 1""", (eid, month)).fetchone()
        if r and r[0]:
            return r[0]
    R = rulebook.get(con)
    first, last = f"{month}-01", f"{month}-{calendar.monthrange(int(month[:4]), int(month[5:7]))[1]:02d}"
    names = {" ".join(y["name"].lower().split()) for y in con.execute(
        """SELECT name, category FROM payees WHERE entity_id = ? AND active = 1 AND direction = 'out'
           AND (start_date IS NULL OR start_date = '' OR start_date <= ?) AND (end_date IS NULL OR end_date = '' OR end_date >= ?)""",
        (eid, last, first)) if R.pay_type(y["category"], month, eid)}
    return len(names) or None


def _person_kinds(con, description, payee_id):
    """Whether a payment or line is a statutory payment worked out from pay (PERSON_KINDS), by the words of its description
    or its payee's name (statutory.kinds_of_name, as zakat is told). A statutory payment naming no kind (a levy) is not."""
    from . import statutory
    if statutory.kinds_of_name(description) & PERSON_KINDS:
        return True
    y = payee_id and con.execute("SELECT name FROM payees WHERE id = ?", (payee_id,)).fetchone()
    return bool(y and statutory.kinds_of_name(y["name"]) & PERSON_KINDS)


def one_person(con, eid, month):
    """True when a company's payroll in the month is one person's, or its head count isn't known (head_count): its
    statutory amounts are then never shown on the Overview or in Next up (is_one_person_statutory)."""
    n = head_count(con, eid, month)
    return not (n and n >= 2)


def is_one_person_statutory(con, p):
    """True when a payment (a payments row) is EPF, SOCSO, EIS, SKBBK, PCB or HRDF (PERSON_KINDS) of a company with one
    person on its payroll in the payment's month, or whose head count isn't known (one_person; owner, 18 December): its
    amount is that person's deductions, so the Overview and Next up keep its name but never its amount, and leave it out of
    every total they show, as they do pay and zakat. The Payments register and the Budget page keep the full figures."""
    return _person_kinds(con, p["description"], p["payee_id"]) and one_person(con, p["entity_id"], p["month"])


def is_one_person_row(con, eid, month, r):
    """is_one_person_statutory for a budget row (_row) of a company's month: by its payment when it has one, else by its
    own description and payee (with no month given, its head count isn't known)."""
    p = r["payment_id"] and con.execute("SELECT * FROM payments WHERE id = ?", (r["payment_id"],)).fetchone()
    if p:
        return is_one_person_statutory(con, p)
    return _person_kinds(con, r["description"], r["payee_id"]) and (not month or one_person(con, eid, month))


def hides_amount(con, p):
    """A payment whose amount the Overview and Next up never show, and leave out of every total, though they name it: zakat
    (is_zakat_payment) or a one-person company's EPF, SOCSO, EIS, SKBBK, PCB or HRDF (is_one_person_statutory). Pay
    (is_pay_payment) is hidden too, with its name: callers test it first."""
    return is_zakat_payment(con, p) or is_one_person_statutory(con, p)


def is_zakat_row(con, r):
    """is_zakat_payment for a budget row (_row): by its own description or payee (a line's), else by its payment's."""
    if _names_zakat(con, r["description"], r["payee_id"]):
        return True
    p = r["payment_id"] and con.execute("SELECT * FROM payments WHERE id = ?", (r["payment_id"],)).fetchone()
    return bool(p and is_zakat_payment(con, p))


def to_pay_without_pay(con, eid, rows, month=None):
    """What is still to pay in ringgit as at the date the rows were worked out for (_row's net), with every row that is a
    person's pay (is_pay_row) or zakat (is_zakat_row: about 2.5% of pay) left out: everything else still to pay, bills,
    statutory payments other than zakat, claims and consultant fees among it (only a payment type whose documents ask for
    a payslip is pay). The one figure of what is still to pay the Overview gives, as the total with pay or zakat, or the
    funds to request worked out from it, less the other amounts the Overview shows (Due and overdue, Next up) would be one
    person's pay (the Budget page, which a person opens on purpose, and its prints keep the full figures). A one-person company's
    EPF, SOCSO, EIS, SKBBK, PCB and HRDF (is_one_person_row, in the month given; owner, 18 December) are left out too."""
    R = rulebook.get(con)
    return round(sum(r["net"] or 0 for r in rows if r["currency"] == "MYR" and not is_pay_row(con, R, eid, r)
                     and not is_zakat_row(con, r) and not is_one_person_row(con, eid, month, r)), 2)


def in_order(R, section, rows):
    """Rows of one part of the budget in the approval sheet's order: by payment type (TYPE_ORDER, then the other types as
    Setup orders them, rows with no type last), then the stored lines as the budget orders them, then the payments with
    no line by due date."""
    first, setup = TYPE_ORDER[section], list(R.types)

    def rank(category):
        if category in first:
            return (0, first.index(category))
        if category in setup:
            return (1, setup.index(category))
        return (2, 0) if category else (3, 0)
    return sorted(rows, key=lambda r: (rank(r["category"]), r["order"]))


def sheet(con, eid, month, as_at=None):
    """The budget as at a date (None: default_as_at) laid out for the approval sheet, from the same rows as the Budget
    page (_row has their keys):
      sections: {'top': rows, 'bottom': rows}, the ringgit rows of each part in the sheet's order (in_order); their net
      adds up to section_totals, and the two together to totals['MYR'], what is still to pay in ringgit;
      other: the rows in another currency, never in a ringgit figure, by currency and then in the sheet's order (their
      totals are in totals, per currency);
      already_paid: what was actually paid by then, per currency (payments with no line that the sheet leaves out
      because they are done are in it too);
      bottom_date: the latest day among the bottom part's payments still to pay or paid (None: no date among them);
      balance: the bank balance that counts at this date (None: none entered, or the one kept is for another date),
      saved_balance and saved_as_at: the one kept with the stored budget and its date;
      funds_to_request, requisition (fund_requisition) and bank (bank_account);
      stored: whether the month has a stored budget (without one, every row is a payment)."""
    R = rulebook.get(con)
    hdr = header(con, eid, month)
    as_at = as_at or default_as_at(hdr)
    rows, totals = rows_as_at(con, eid, month, as_at)
    rows = [r for r in rows if not r["payment_removed"]]  # a line whose payment was deleted counts nothing: not on the sheet
    # Before any row is left out below: what left the bank, and the latest day among the bottom part's payments still to pay
    # or paid (the sheet's second balance date), count whether or not the sheet lists them.
    paid = already_paid(rows)
    bottom_date = max((r["date"] for r in rows if r["currency"] == "MYR" and r["section"] == "bottom" and r["date"]
                       and (r["net"] != 0 or r["in_paid"] or r["done"])), default=None)
    if hdr:  # a stored budget's sheet leaves out a payment with no line once it is paid: it asks for nothing. One with a
        # gross or an allowance stays, as those are added up on the sheet.
        rows = [r for r in rows if not (r["kind"] == "payment" and r["done"] and r["gross"] is None and r["allowance"] is None)]
    sections = {s: in_order(R, s, [r for r in rows if r["currency"] == "MYR" and r["section"] == s]) for s in SECTIONS}
    foreign = [r for r in rows if r["currency"] != "MYR"]
    other = [r for cur in sorted({r["currency"] for r in foreign}) for s in SECTIONS
             for r in in_order(R, s, [x for x in foreign if x["currency"] == cur and x["section"] == s])]
    balance = balance_for(hdr, as_at)
    return {"stored": bool(hdr), "as_at": as_at, "sections": sections,
            "section_totals": {s: round(sum(r["net"] or 0 for r in sections[s]), 2) for s in SECTIONS},
            "other": other, "totals": totals, "already_paid": paid, "bottom_date": bottom_date,
            "balance": balance, "saved_balance": balance_of(hdr), "saved_as_at": hdr["as_at"] if hdr else None,
            "funds_to_request": funds_to_request(totals, balance), "requisition": fund_requisition(hdr, totals, as_at),
            "bank": bank_account(con, eid)}


# ---------- setting up, and editing ----------

def _linked_category(con, eid, month, line_category, p):
    """The type a line has once it is on payment p (the line's own, line_category, in the month it is in): the payment's, except
    that a line made with a pay type (rulebook.pay_type) keeps it when p's own type is not pay. The line's amount is that
    person's pay whatever it is linked to afterwards, so moving the line to a bill, linking it again to its own payment after
    the payment was retyped, or copying it to a month where a bill matches it must not make it a bill's line: the Overview
    would then give the pay figure as a bill's (budget.is_pay_payment goes by the line's type too). No payment: the line's."""
    if p is None:
        return line_category
    own = p["category"]
    if line_category and line_category != own:
        R = rulebook.get(con)
        if R.pay_type(line_category, month, eid) and not (own and R.pay_type(own, p["month"], eid)):
            return line_category
    return own


def _carried_category(con, ln):
    """The type a stored line (a lines row) carries into a copy or a new link: its own, except that a line whose payment is pay
    (is_pay_payment) while its own type is not (the payment was retyped to pay after the line was made, or its month's rule
    says pay) carries the payment's type, so its amount is never copied onto a type that is not pay."""
    if not ln["payment_id"]:
        return ln["category"]
    p = con.execute("SELECT * FROM payments WHERE id = ?", (ln["payment_id"],)).fetchone()
    R = rulebook.get(con)
    if (p and p["category"] and R.pay_type(p["category"], p["month"], ln["entity_id"])
            and not (ln["category"] and R.pay_type(ln["category"], ln["month"], ln["entity_id"]))):
        return p["category"]
    return ln["category"]


def keep_pay_type(con, pid):
    """Call after payment pid was retyped, or before its line is taken off it: when its own type is a pay type and the stored
    line on it has none (the line was made while the payment was another type), the line takes the payment's type. A pay amount
    then never sits on a type that is not pay, so it stays out of the Overview's figures when the payment is removed or the
    line is copied on (budget.is_pay_row goes by the line's stored type once there is no payment). The other way round the
    line keeps its pay type (_linked_category). This is done in a filed month too (review R17 follow-up): it is for privacy
    and changes no figure of the budget."""
    p = con.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
    ln = con.execute("SELECT * FROM budget_lines WHERE payment_id = ?", (pid,)).fetchone()
    if not (p and ln and p["category"]):
        return
    R = rulebook.get(con)
    if (R.pay_type(p["category"], p["month"], p["entity_id"])
            and not (ln["category"] and R.pay_type(ln["category"], ln["month"], p["entity_id"]))):
        con.execute("UPDATE budget_lines SET category = ? WHERE id = ?", (p["category"], ln["id"]))


def delete_payments(con, pids, why=None):
    """The one way a payment is deleted (nothing else in hrp/ runs DELETE FROM payments; synthetic_tests/overview_pay_privacy_test
    reads the code to make sure). A budget line keeps no payment once its payment is gone (budget_lines.payment_id is ON DELETE SET
    NULL) and is then pay or not by its own stored type (is_pay_row), so each payment's line first takes the payment's type when that
    is pay and its own is not (keep_pay_type): a pay amount, which data made before payments were retyped this way can hold on a type
    that is not pay, never shows as a bill's once its payment is removed. In the caller's transaction: a deletion that fails or is
    undone takes the line's change with it. A payment's voucher number (vouchers.py) is cancelled, saying why (why), never
    given again. Its account lines (acctlines.py) are removed with it."""
    from . import acctlines, vouchers
    pids = list(pids)
    for pid in pids:
        keep_pay_type(con, pid)
        _mark_payment_gone(con, pid)
    vouchers.cancel(con, pids, why)
    acctlines.remove(con, pids)  # its account lines go with it
    con.executemany("DELETE FROM payments WHERE id = ?", [(i,) for i in pids])


def _mark_payment_gone(con, pid):
    """Before payment pid is deleted: its line is marked payment_removed (it stays, counting nothing, and says so), except
    a line the app linked to it by itself (linked_auto, link_payment), which goes back to how it was before: unlinked and
    counted, as the Undo of a payment added by hand expects. In a month marked as filed (review R17), for any company, every
    line is marked payment_removed, the one the app linked too, and keeps its amount, words and type: a filed budget never
    shows a payment that is gone as still to pay, so a paid line still counts nothing and its figures stay as they were."""
    if not marks(con):
        return
    ln = con.execute("SELECT * FROM budget_lines WHERE payment_id = ?", (pid,)).fetchone()
    if not ln:
        return
    if ln["linked_auto"] == pid and not filed(con, ln["entity_id"], ln["month"]):
        # Its type and recurring payment as they were before the link; but a pay type it has now stays (keep_pay_type, just
        # run, may have given it the payment's): its amount is then never shown as a bill's.
        was = json.loads(ln["linked_auto_was"] or "{}")
        R = rulebook.get(con)
        pay_now = bool(ln["category"]) and R.pay_type(ln["category"], ln["month"], ln["entity_id"])
        pay_was = bool(was.get("category")) and R.pay_type(was["category"], ln["month"], ln["entity_id"])
        category = ln["category"] if pay_now and not pay_was else was.get("category", ln["category"])
        con.execute("""UPDATE budget_lines SET linked_auto = NULL, linked_auto_was = NULL, payment_removed = NULL, category = ?,
                       payee_id = ? WHERE id = ?""", (category, was.get("payee_id", ln["payee_id"]), ln["id"]))
    else:
        con.execute("UPDATE budget_lines SET payment_removed = ?, linked_auto = NULL, linked_auto_was = NULL WHERE id = ?",
                    (db.now(), ln["id"]))


def _new_line(con, eid, month, sort, description, details, amount, currency, pay=None, payee_id=None, category=None,
              gross=None, allowance=None, section=None):
    vals = {"entity_id": eid, "month": month, "description": description, "details": details, "amount": amount,
            "currency": currency, "payment_id": pay["id"] if pay else None,
            "payee_id": payee_id or (pay["payee_id"] if pay else None), "category": _linked_category(con, eid, month, category, pay),
            "sort": sort}
    if ready(con):
        vals.update(gross=gross, allowance=allowance, section=section)
    cur = con.execute(f"INSERT INTO budget_lines ({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})", tuple(vals.values()))
    return cur.lastrowid


def _from_payment(con, eid, month, sort, p):
    gross, allowance = _payee_figures(con, p["payee_id"])
    return _new_line(con, eid, month, sort, p["description"], p["bank_details"], db.budgeted_at(con, p, db.linked_total(con, p)),
                     p["currency"], p, gross=gross, allowance=allowance)


def _match_tests(want):
    """The tests _match and link_payment pair a line and a payment by, strongest first: same payee and same description,
    then the same payee, then the same description (want(line) is the description to look for)."""
    words = lambda p: (p["description"] or "").strip().lower()
    return (lambda p, ln: ln["payee_id"] and p["payee_id"] == ln["payee_id"] and words(p) == want(ln),
            lambda p, ln: ln["payee_id"] and p["payee_id"] == ln["payee_id"],
            lambda p, ln: bool(want(ln)) and words(p) == want(ln))


def _payee_alone(ln, old, match, per_payee):
    """True when line ln may be paired by its recurring payment alone: that recurring payment has just one payment in the
    month (per_payee: how many each has) and ln is its one line not paired yet. Otherwise the payment may be another bill
    of the same supplier, so the line is left for a person to link."""
    pid = ln["payee_id"]
    return bool(pid) and per_payee.get(pid, 0) == 1         and sum(1 for o in old if o["id"] not in match and o["payee_id"] == pid) == 1


def _per_payee(pays):
    out = {}
    for p in pays:
        if p["payee_id"]:
            out[p["payee_id"]] = out.get(p["payee_id"], 0) + 1
    return out


def _match(old, free, want, month_pays=None):
    """Pairs lines with payments of the same currency: same payee and same description first, then the same payee (only
    when that is the payee's one payment of the month, month_pays, and its one line left: _payee_alone), then the same
    description (want(line) is the description to look for). Returns {line id: payment}."""
    match = {}
    same = lambda p, ln: p["currency"] == ln["currency"]
    per_payee = _per_payee(free if month_pays is None else month_pays)
    for k, test in enumerate(_match_tests(want)):
        for ln in old:
            if ln["id"] not in match and (k != 1 or _payee_alone(ln, old, match, per_payee)):
                p = next((p for p in free if same(p, ln) and test(p, ln)), None)
                if p:
                    match[ln["id"]] = p
                    free.remove(p)
    return match


def _follow_currency(old, free, match, per_payee):
    """The lines no payment of their own currency was paired with whose recurring payment now pays in another currency
    (moved to an account in it): {line id: that payment}, when it is the recurring payment's one payment of the month and
    the line its one line left (_payee_alone)."""
    out = {}
    for ln in old:
        if ln["id"] in match or not _payee_alone(ln, old, {**match, **out}, per_payee):
            continue
        p = next((p for p in free if p["payee_id"] == ln["payee_id"] and p["currency"] != ln["currency"]), None)
        if p:
            out[ln["id"]] = p
            free.remove(p)
    return out


def _copy(con, eid, month, prev):
    """The previous month's lines, with their amounts, details and order, each linked to this month's payment of the
    same payee and the same description once the month names move on (next_month_text), else to the payee's payment when
    it is the payee's only one of the month and the line its only line (_payee_alone), else to the one whose description is
    the same then; no match stays unlinked. Each takes the gross and allowance of its recurring
    payment (the matched payment's; the line's own when there is none or it was added by hand) when that has either, else
    the previous line's (_own_figures: not when they are another recurring payment's), and keeps the line's own budget
    section. A line whose recurring payment now pays in another currency follows it: in that currency, linked to it, and
    budgeted at what it is to pay (its old amount was in the other currency), as History says. A line whose payment was
    removed ("Payment removed: not counted") is left out (review R18): it counts nothing, and its warning is the month
    before's alone.
    Returns how many lines were copied."""
    every = lines(con, eid, prev)
    old = [ln for ln in every if ln["payment_id"] or not removed(ln)]
    if len(old) < len(every):
        n = len(every) - len(old)
        db.log(con, f"Budget {db.month_label(month)}: {n} line{'s' if n > 1 else ''} of {db.month_label(prev)} whose payment was "
                    f"removed {'were' if n > 1 else 'was'} not copied")
    month_pays = _out_payments(con, eid, month)
    free = list(month_pays)
    match = _match(old, free, lambda ln: next_month_text(ln["description"]).strip().lower(), month_pays)
    moved = _follow_currency(old, free, match, _per_payee(month_pays))
    for i, ln in enumerate(old):
        pay = match.get(ln["id"]) or moved.get(ln["id"])
        payee_id = (pay and pay["payee_id"]) or ln["payee_id"]
        theirs = _payee_figures(con, payee_id)
        gross, allowance = theirs if theirs != (None, None) else _own_figures(con, ln, payee_id)
        of = _line_payee(con, ln, pay, (gross, allowance)) if pay else ln["payee_id"]
        amount, currency = ln["amount"], ln["currency"]
        if ln["id"] in moved:
            amount, currency = db.budgeted_at(con, pay, db.linked_total(con, pay)), pay["currency"]
        lid = _new_line(con, eid, month, i, next_month_text(ln["description"]), ln["details"], amount, currency,
                        pay, of, _carried_category(con, ln), gross=gross, allowance=allowance, section=_column(ln, "section"))
        if ln["id"] in moved:
            db.log(con, f"Budget {db.month_label(month)}: {ln['description'] or 'a line'} follows its payment into {currency}, "
                        f"budgeted at {'no amount yet' if amount is None else db.money(amount, currency)} "
                        f"(it was {'no amount' if ln['amount'] is None else db.money(ln['amount'], ln['currency'])} in {db.month_label(prev)})")
    return len(old)


def link_new(con, eid, month):
    """Links the month's lines that have no payment to payments added since (the recurring ones when the month is opened),
    as set up does. Does nothing without a stored budget."""
    if not header(con, eid, month) or filed(con, eid, month):
        return
    month_pays = _out_payments(con, eid, month)
    free = [p for p in month_pays if not con.execute("SELECT 1 FROM budget_lines WHERE payment_id = ?", (p["id"],)).fetchone()]
    open_ = {ln["id"]: ln for ln in lines(con, eid, month) if not ln["payment_id"]}
    for lid, p in _match(list(open_.values()), free, _words, month_pays).items():
        _link(con, open_[lid], p)


def _words(ln):
    return (ln["description"] or "").strip().lower()


def _link(con, ln, p, auto=False):
    """Links stored line ln (on no payment) to payment p, as set up and month opening do; auto: the app did it by itself for
    a payment just added (link_payment), so deleting that payment puts the line back unlinked (_mark_payment_gone)."""
    sets = {"payment_id": p["id"], "payee_id": _line_payee(con, ln, p, figures(ln)),
            "category": _linked_category(con, ln["entity_id"], ln["month"], ln["category"], p), **_taken_on_link(con, ln, p)}
    if marks(con):
        was = json.dumps({"category": ln["category"], "payee_id": ln["payee_id"]}) if auto else None
        sets.update(payment_removed=None, linked_auto=p["id"] if auto else None, linked_auto_was=was)
    con.execute(f"UPDATE budget_lines SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), ln["id"]))


def link_payment(con, pid):
    """A payment out just added by hand, from a bank line or from SQL, linked to the one line of its month's stored budget it
    matches (same currency; by the tests month opening uses, strongest first: _match_tests) when that line is on no payment.
    Two or more lines matching the strongest test that finds any: none is linked (the page's Link to line stays); by its
    recurring payment alone only when it is that one's only payment of the month (_payee_alone). Returns the
    line's description ('' for a line with none) when it linked one, else None."""
    p = con.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
    if not p or p["direction"] != "out" or not header(con, p["entity_id"], p["month"]) or filed(con, p["entity_id"], p["month"]):
        return None
    if con.execute("SELECT 1 FROM budget_lines WHERE payment_id = ?", (pid,)).fetchone():
        return None
    open_ = [ln for ln in lines(con, p["entity_id"], p["month"]) if not ln["payment_id"] and ln["currency"] == p["currency"]]
    alone = p["payee_id"] and _per_payee(_out_payments(con, p["entity_id"], p["month"])).get(p["payee_id"]) == 1
    for k, test in enumerate(_match_tests(_words)):
        if k == 1 and not alone:  # by recurring payment alone only for its one payment of the month (_payee_alone)
            continue
        found = [ln for ln in open_ if test(p, ln)]
        if len(found) > 1:
            return None
        if found:
            ln = found[0]
            _link(con, ln, p, auto=True)
            db.log(con, f"Budget {db.month_label(ln['month'])}: linked {ln['description'] or 'a line'} to the payment just added "
                        f"({p['description']})")
            return ln["description"] or ""
    return None


def _taken_on_link(con, ln, p):
    """What changes on a line's gross and allowance when it becomes linked to payment p: with neither of its own, or with
    only what was carried from another recurring payment (_own_figures), it takes those of the payment's recurring
    payment, empty where that has none. A payment added by hand has none to take or to say they are another's: nothing
    changes."""
    if _own_figures(con, ln, p["payee_id"]) != (None, None):
        return {}
    theirs = _payee_figures(con, p["payee_id"])
    return {} if theirs == figures(ln) else dict(zip(("gross", "allowance"), theirs))


def filed(con, eid, month):
    """When the month is marked as filed (its date), else None: its stored budget then never changes, until the month is
    reopened (the Monthly checklist's Reopen)."""
    return db.closed_at(con, eid, month)


def _open(con, eid, month):
    """Refuses (ValueError) a change to the budget of a month marked as filed: lines, balance, date, buffer, fund
    requisition, setting it up and deleting it alike. The app's own links leave such a month alone too."""
    if filed(con, eid, month):
        raise ValueError(f"{db.month_label(month)} is filed, so its budget can't change. Reopen the month on the Monthly "
                         "checklist to change it.")


def set_up(con, eid, month):
    """Stores the month's budget: a copy of the month before's when that has one, else a line for each payment out of
    the month. Returns how many lines."""
    _open(con, eid, month)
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
    if n > rules.MOST_BUDGET_FIGURE:  # a slip of extra zeros (review R19), as the other budget figures are capped
        raise ValueError(f"That amount is too large: enter an amount of 0 or more, up to {rules.MOST_BUDGET_FIGURE:,.0f}.")
    return round(n, 2)


def _figure(v, label):
    """A line's gross or allowance from the page: None for empty, else an amount of 0 or more to the cent."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        n = math.nan if isinstance(v, bool) else float(v)
    except (TypeError, ValueError, OverflowError):
        n = math.nan
    if not 0 <= n <= rules.MOST_BUDGET_FIGURE:  # not a number fails it too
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
    _open(con, eid, month)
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
    _open(con, ln["entity_id"], ln["month"])
    if fields.get("if_unlinked") and ln["payment_id"]:  # Link to line, pressed on a page that may be behind
        if ln["payment_id"] == fields.get("payment_id"):
            return  # already as asked: nothing is written again
        raise ValueError("This line is on another payment now, so it was left as it is.")
    if fields.get("clear_carried"):  # Clear, beside the note on carried figures: only that, whatever else was sent
        return clear_carried(con, ln)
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
        if ln["payment_id"] and pid != ln["payment_id"]:
            keep_pay_type(con, ln["payment_id"])  # a pay amount stays pay when it leaves its payment
            ln = con.execute("SELECT * FROM budget_lines WHERE id = ?", (lid,)).fetchone()
        sets["payment_id"] = pid
        if marks(con) and pid != ln["payment_id"]:  # linked or unlinked by hand: neither mark holds any more
            sets.update(payment_removed=None, linked_auto=None, linked_auto_was=None)
        if pid:
            p = _linkable(con, ln, pid)
            sets.update(payee_id=_line_payee(con, ln, p, figures(ln)),
                        category=_linked_category(con, ln["entity_id"], ln["month"], ln["category"], p))
            if pid != ln["payment_id"]:
                taken = _taken_on_link(con, ln, p)
    if ready(con):
        if "gross" in fields:
            sets["gross"] = _figure(fields["gross"], "Gross")
        if "allowance" in fields:
            sets["allowance"] = _figure(fields["allowance"], "Allowance / Insurances")
        if "section" in fields:
            sets["section"] = _section(fields["section"])
        # What the same change types wins over the recurring payment's. A line with no figures then takes neither; one
        # losing another recurring payment's loses the one not typed too.
        if figures(ln) != (None, None) or not {"gross", "allowance"} & set(sets):
            for k, v in taken.items():
                sets.setdefault(k, v)
    # Only what differs is written, and History says it only when something it names changed: a line sent back as it was
    # writes nothing (review R34 follow-up).
    sets = {k: v for k, v in sets.items() if v != ln[k]}
    if sets:
        con.execute(f"UPDATE budget_lines SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), lid))
        said = _changes(con, ln, sets)
        if said:
            db.log(con, f"Budget {db.month_label(ln['month'])}: changed {ln['description'] or 'a line'}: {'; '.join(said)}")


def _line_amount(n, currency):
    return "no amount" if n is None else db.money(n, currency or "MYR")


def _changes(con, ln, sets):
    """What a change to line ln (its row before) wrote, field by field with before and after, for History (review R34):
    "amount RM 1,200.00 to RM 1,350.00", "description 'A' to 'B'". A field written with the value it had is left out, and
    so are the marks the app keeps for itself."""
    def text(v):
        return f"'{v}'" if v not in (None, "") else "none"

    def payment(pid):
        if not pid:
            return "none"
        p = con.execute("SELECT description FROM payments WHERE id = ?", (pid,)).fetchone()
        return text(p["description"]) if p else "none"

    def payee(pid):
        p = con.execute("SELECT name FROM payees WHERE id = ?", (pid,)).fetchone() if pid else None
        return text(p["name"]) if p else "none"

    R = rulebook.get(con)
    cur = ln["currency"]
    words = {"description": ("description", text), "details": ("details", text),
             "amount": ("amount", lambda v: _line_amount(v, cur)), "gross": ("gross", lambda v: _line_amount(v, cur)),
             "allowance": ("allowance / insurances", lambda v: _line_amount(v, cur)),
             "payment_id": ("payment", payment), "payee_id": ("recurring payment", payee),
             "category": ("type", lambda v: text(R.label(v)) if v else "none"),
             "section": ("part", lambda v: text(SECTIONS.get(v, v)) if v else "none")}
    out = []
    for k, (name, say) in words.items():
        if k in sets and sets[k] != ln[k] and say(sets[k]) != say(ln[k]):  # (an empty field is "none" either way)
            out.append(f"{name} {say(ln[k])} to {say(sets[k])}")
    return out


def delete_lines(con, ids):
    """Removes lines from the budget (their payments are not touched). Returns how many were removed. A line of a filed
    month among them: none is removed."""
    gone = []
    for lid in ids:
        ln = con.execute("SELECT * FROM budget_lines WHERE id = ?", (lid,)).fetchone()
        if ln:
            _open(con, ln["entity_id"], ln["month"])
            con.execute("DELETE FROM budget_lines WHERE id = ?", (lid,))
            gone.append(ln)
    if gone:
        db.log(con, removed_words(gone))
    return len(gone)


NAMED_AT_MOST = 10  # lines named one by one in History when several are removed at once; the rest are counted


def removed_words(lines):
    """History's words for budget lines removed (review R34): each one's month, description and amount, up to
    NAMED_AT_MOST of them, then "and N more"."""
    def one(ln):
        return (f"{db.month_label(ln['month'])} '{ln['description'] or 'a line with no description'}', "
                f"{_line_amount(ln['amount'], ln['currency'])}")
    named = "; ".join(one(ln) for ln in lines[:NAMED_AT_MOST])
    more = f"; and {len(lines) - NAMED_AT_MOST} more" if len(lines) > NAMED_AT_MOST else ""
    return f"Budget: removed {len(lines)} line{'s' if len(lines) > 1 else ''}: {named}{more}"


def update_header(con, eid, month, fields):
    """Saves the bank balance, its date, the buffer and the fund requisition sent (fields), and notes in History what each
    was and is now. A date is never cleared: an empty one is refused, so the balance keeps the date it is for. The balance
    is capped as the other figures are, and its date is from the start of the month before to the end of the month after
    (review R19)."""
    _open(con, eid, month)
    was = header(con, eid, month)
    if not was:
        raise ValueError("Set up this month's budget first.")
    sets = {}
    if "balance" in fields:
        sets["balance"] = None if fields["balance"] in (None, "") else _balance(fields["balance"])
    if "as_at" in fields:
        if not fields["as_at"]:
            raise ValueError("A date is needed: the balance keeps the date it is for.")
        sets["as_at"] = _balance_date(fields["as_at"], month)
    if ready(con):
        if "buffer_pct" in fields:
            sets["buffer_pct"] = _kept_as_typed(fields["buffer_pct"], 100,
                                                "Buffer: enter a percentage from 0 to 100, with at most 2 decimals, or leave it empty.")
        if "requisition" in fields:
            sets["requisition"] = _kept_as_typed(fields["requisition"], rules.MOST_BUDGET_FIGURE,
                                                 "Fund requisition: enter an amount of 0 or more, with at most 2 decimals, "
                                                 "or leave it empty to use the suggestion.")
    if sets:
        con.execute(f"UPDATE budgets SET {', '.join(k + ' = ?' for k in sets)} WHERE entity_id = ? AND month = ?",
                    (*sets.values(), eid, month))
        said = [f"{HEADER_WORDS[k][0]} {HEADER_WORDS[k][1](_column(was, k))} → {HEADER_WORDS[k][1](v)}"
                for k, v in sets.items() if _column(was, k) != v]
        if said:
            db.log(con, f"Budget {db.month_label(month)}: changed the " + "; the ".join(said))


# What History calls each figure kept with the budget, and how it writes one (None: not entered).
HEADER_WORDS = {
    "balance": ("bank balance", lambda v: "not entered" if v is None else db.money(v)),
    "as_at": ("balance date", lambda v: "none" if not v else db.day_label(v)),
    "buffer_pct": ("buffer", lambda v: "none" if v is None else f"{v:g}%"),
    "requisition": ("fund requisition", lambda v: "the suggestion" if v is None else db.money(v)),
}


def delete_budget(con, eid, month, lines_seen=None):
    """Deletes the month's stored budget: its lines, its bank balance and date, its buffer and fund requisition. The
    payments are never touched, and Set up budget can make it again. lines_seen: how many lines the page asking showed;
    when the budget has another number now (changed in another tab), nothing is deleted. A filed month's is refused.
    Returns how many lines went."""
    _open(con, eid, month)
    hdr = header(con, eid, month)
    if not hdr:
        raise ValueError("This month's budget isn't set up, so there is nothing to delete.")
    n = con.execute("SELECT COUNT(*) FROM budget_lines WHERE entity_id = ? AND month = ?", (eid, month)).fetchone()[0]
    if lines_seen is not None and lines_seen != n:
        raise ValueError(f"The budget has changed since this page was read (it now has {n} line{'' if n == 1 else 's'}), "
                         "so nothing was deleted. Look at it again first.")
    con.execute("DELETE FROM budget_lines WHERE entity_id = ? AND month = ?", (eid, month))
    con.execute("DELETE FROM budgets WHERE entity_id = ? AND month = ?", (eid, month))
    bal = "" if hdr["balance"] is None else f", with the bank balance {db.money(hdr['balance'])}" + (
        f" as at {db.day_label(hdr['as_at'])}" if hdr["as_at"] else "")
    db.log(con, f"Budget for {db.month_label(month)} deleted: {n} line{'' if n == 1 else 's'}{bal}. The payments are unchanged.")
    return n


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
    if abs(n) > rules.MOST_BUDGET_FIGURE:  # a slip of extra zeros (review R19); an overdraft, below 0, is still taken
        raise ValueError(f"That balance is too large: enter a balance of up to {rules.MOST_BUDGET_FIGURE:,.0f} "
                         "(below 0 for an overdraft).")
    return round(n, 2)


def balance_dates(month):
    """The first and last day a budget's balance date may be (review R19): from the start of the month before to the end of
    the month after, as the Budget page's date box allows."""
    after = db.shift_month(month, 1)
    y, m = int(after[:4]), int(after[5:7])
    return f"{db.shift_month(month, -1)}-01", f"{after}-{calendar.monthrange(y, m)[1]:02d}"


def _balance_date(v, month):
    """A balance date sent for the budget of month: a real date, YYYY-MM-DD, within balance_dates; else refused."""
    try:
        day = date.fromisoformat(v).isoformat() if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) else None
    except ValueError:
        day = None
    if not day:
        raise ValueError("That isn't a date. Dates are written like 2026-10-20.")
    first, last = balance_dates(month)
    if not first <= day <= last:
        raise ValueError(f"Choose a balance date between {db.day_label(first)} and {db.day_label(last)}, "
                         f"near {db.month_label(month)}.")
    return day
