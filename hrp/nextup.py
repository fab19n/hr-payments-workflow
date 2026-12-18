"""What to do next: the list at the top of the Overview (and of a company's month page), worked out from the records on
the day given. Nothing is stored: a row goes as soon as the records show what it asked for."""
import calendar
from collections import Counter
from datetime import date, timedelta

from . import appsettings, auditpack, auditread, budget, checklistbook, db, payrollcheck, rulebook, rules, statutory

# Days (General settings): a row due within SOON is 'soon'; payments and checklist items show from AHEAD days before;
# a backup is asked for after BACKUP days without one.
def _soon():
    return appsettings.get("soon_days")


def _ahead():
    return appsettings.get("ahead_days")
P1, P2, P3 = 1, 2, 3
STATES = ("overdue", "today", "soon", "later")  # most urgent first

# Which checklist items are deadlines outside the office (rule 1, shown from SOON days before; those submitted under a
# name, due the same day, are one row: KWSP, PERKESO and e-PCB) and what each joiner or leaver reminder is called when a
# person's are listed together come from Setup (checklistbook).
# Checklist items another row stands for: the statement (import it, rule 6) and the audit pack (rule 12).
COVERED = ("statement", rules.TASK_PACK)
# The code's own deadline items, submitted names and reminder names, as they were until update 21.
DEADLINES, SUBMIT, PEOPLE = checklistbook.DEADLINES, checklistbook.SUBMIT, checklistbook.PEOPLE_NAMES
# When the statement is due (rule 6) and the month is to be closed (rules 7, 9, 11): as the company's statement and
# audit pack items are due that month; these for a company without them.
STATEMENT_DUE, CLOSE_DUE = (1, 5), (1, 10)
BACKED_UP = auditread.BACKED_UP  # how a backup is logged in the activity log (app.backup); rule 13 reads auditread.last_backup
# The menu item each rule's rows belong to (what the row asks the person to do), for the menu's badges: PAGE is the page key
# (hrp/pages.py) and AREA the menu area it is in. Rule 1, 2 and 10 are the monthly checklist's items (joiner and leaver filings
# are on it, as design/canvas/Sidebar.dc.html counts them), 3, 4, 5 and 8 payments (the register), 15 the payroll check (HR),
# 6 and 9 the bank, 7 the SQL import, 14 the statutory payables (Accounting), 11 and 12 the audit pack, 13 the backup (Admin).
# A row whose Go opens another page than its rule's counts on that page's item instead (_page): rule 5's rows of payments to
# pay by a day open the Budget, so they count on the Budget (review R58).
AREAS = ("hr", "payments", "accounting", "admin")
PAGE = {1: "payments/checklist", 2: "payments/checklist", 3: "payments/register", 4: "payments/register", 5: "payments/register",
        6: "accounting/bank", 7: "accounting/sql", 8: "payments/register", 9: "accounting/bank", 10: "payments/checklist",
        11: "admin/audit-pack", 12: "admin/audit-pack", 13: "admin/backup", 14: "accounting/statutory", 15: "hr/payroll"}
AREA = {rule: page.split("/")[0] for rule, page in PAGE.items()}


def window(con, today):
    """The months the list goes through on the day given: per company, the months set up that aren't marked as filed
    and aren't before the first month tracked, from the month before the current cycle on (a later one only for what
    falls due within AHEAD days). Returns ([(company, month)], the older ones still open [(company, month)])."""
    start = db.shift_month(db.current_cycle(today), -1)
    shown, older = [], []
    for e in con.execute("SELECT * FROM entities WHERE active = 1 ORDER BY sort, id").fetchall():  # companies in use
        for r in con.execute("SELECT month, closed_at FROM months WHERE entity_id = ? ORDER BY month", (e["id"],)).fetchall():
            if not r["closed_at"] and not db.before_tracking(e, r["month"]):
                (older if r["month"] < start else shown).append((e, r["month"]))
    return shown, older


def older_open(con, today, entity_id=None):
    """The months still open before the window, for one muted line: Older months still open: August 2026 (one company
    with entity_id). What they hold that costs money or risks a penalty is in the list all the same (items)."""
    return [{"entity_id": e["id"], "month": m, "label": db.month_label(m)} for e, m in window(con, today)[1]
            if entity_id in (None, e["id"])]


def items(con, today, entity_id=None):
    """The list for the day given (a date), for one company with entity_id: one row per thing to do, {key, rule (1-15),
    area (hr, payments, accounting or admin: the menu area it belongs to), page (its menu item, a key of hrp/pages.py), entity_id, entity, month, text (one sentence), due (a date, or None), state (overdue, today, soon: within SOON
    days, or later), priority (1-3), amount, currency, go: where it is done {view, entity_id, month, and payment_id
    (payment_ids for a row of several), task_id (task_ids for a row of several), account_id or filter, as_at for the
    Budget page}}. Most urgent first: by priority, then overdue before today before soon before later, then by due
    date. The older months still open (window) give only the rows for payments not found (3 and 4), part paid (8) and
    lines to explain (9), and what falls due soon (5)."""
    shown, older = window(con, today)
    out = []
    for e in con.execute("SELECT * FROM entities WHERE active = 1 ORDER BY sort, id").fetchall():  # companies in use
        months, past = ([m for x, m in found if x["id"] == e["id"]] for found in (shown, older))
        if entity_id in (None, e["id"]) and (months or past):
            out += _company(con, e, months, past, today)
            out += _payroll(con, e, months)
        if entity_id in (None, e["id"]):
            out += _statutory(con, e, today)
    if entity_id is None:
        out += _backup(con, today)
    iso, soon = today.isoformat(), (today + timedelta(days=_soon())).isoformat()
    for r in out:
        d = r["due"]
        r["state"] = ("later" if not d else "overdue" if d < iso else "today" if d == iso else "soon" if d <= soon else "later")
    return sorted(out, key=lambda r: (r["priority"], STATES.index(r["state"]), r["due"] or "9999"))


def upcoming(con, today, entity_id=None):
    """When there is nothing to do: the next thing that falls due after the day given, as {text, due}, or None. It is the
    soonest checklist item not done or payment out not paid in the months the list goes through (one company with
    entity_id)."""
    iso, found = today.isoformat(), []
    for e, m in window(con, today)[0]:
        if entity_id not in (None, e["id"]):
            continue
        for t in con.execute("SELECT * FROM tasks WHERE entity_id = ? AND month = ? AND due_date > ? AND done_at IS NULL "
                             "ORDER BY due_date, sort", (e["id"], m, iso)):
            if not db.task_status(con, e, t)["done"]:
                found.append((t["due_date"], f"{_mon(m)} {e['code']}: {t['title']}"))
                break
        p = con.execute("SELECT * FROM payments WHERE entity_id = ? AND month = ? AND direction = 'out' AND paid_date IS NULL "
                        "AND due_date > ? ORDER BY due_date, id LIMIT 1", (e["id"], m, iso)).fetchone()
        if p:
            found.append((p["due_date"], f"Pay {_said(con, [p], [p], rulebook.get(con))} from {e['code']}"))
    return dict(zip(("due", "text"), min(found))) if found else None


def _is_pay(con, R, p):
    """A payment of a pay type (a salary, a director's allowance), by its own type or the type its budget line was made with
    (budget.is_pay_payment, the one rule the Overview's cards go by): its amount is one person's pay and its description names
    the person, so Next up (on the Overview) shows neither (the "Never on the Overview" list)."""
    return budget.is_pay_payment(con, R, p)


def _is_zakat(con, p):
    """A zakat payment (budget.is_zakat_payment, by its description or payee's name): about 2.5% of pay, so one payer's
    amount would tell their pay (owner, 4 December). Rules 3, 4, 5 and 8 keep its name but show no amount, and leave it
    out of any total, as they do pay (_is_pay)."""
    return budget.is_zakat_payment(con, p)


def _no_amount(con, p):
    """A payment named with no amount, and in no total: zakat (_is_zakat), or EPF, SOCSO, EIS, SKBBK, PCB or HRDF of a
    company with one person on its payroll, or whose head count isn't known (budget.is_one_person_statutory; owner, 18
    December): that person's deductions would tell their pay."""
    return budget.hides_amount(con, p)


def _pay_words(ps, R):
    """Pay-type payments counted by their type, with no name or amount: 1 salary payment, 2 director allowance payments."""
    n = Counter(p["category"] for p in ps)
    return db._listed(f"{k} {R.label(c).lower()} payment{_s(k)}" for c, k in n.items())


def _said(con, ps, among, R):
    """What a group of payments is called in a sentence: the others by their descriptions (db._names), the pay-type ones
    only counted (_pay_words)."""
    pay = [p for p in ps if _is_pay(con, R, p)]
    rest = [p for p in ps if not _is_pay(con, R, p)]
    parts = ([db._names(rest, [p for p in among if not _is_pay(con, R, p)])] if rest else []) + ([_pay_words(pay, R)] if pay else [])
    return db._listed(parts)


# The menu item of the page a row's Go opens, where it isn't its rule's (PAGE).
GO_PAGE = {"budget": "payments/budget"}


def _page(rule, go):
    return GO_PAGE.get(go.get("view")) or PAGE[rule]


def _row(rule, e, month, text, due, priority, go, key, amount=None, currency=None):
    page = _page(rule, go)
    return {"key": f"{rule}:{e['id'] if e else '-'}:{month or '-'}:{key}", "rule": rule, "area": page.split("/")[0], "page": page, "entity_id": e and e["id"],
            "entity": e and e["code"], "month": month, "text": text, "due": due, "priority": priority,
            "amount": amount, "currency": currency if amount is not None else None,
            "go": dict(go, entity_id=e and e["id"], month=month)}


def _mon(month):
    return calendar.month_abbr[int(month[5:7])]


def _s(n, many="s", one=""):
    return one if n == 1 else many


def _company(con, e, months, past, today):
    """The rows of one company, from its months in the window and the older ones still open (past)."""
    iso, cur = today.isoformat(), db.current_cycle(today)
    R = rulebook.get(con)
    ahead, soon = ((today + timedelta(days=n)).isoformat() for n in (_ahead(), _soon()))
    worked = [m for m in months if m <= cur]  # a later month only gives what falls due soon
    pays = []
    for m in months + past:
        for p in con.execute("SELECT * FROM payments WHERE entity_id = ? AND month = ? ORDER BY due_date, id", (e["id"], m)):
            ev = db.evidence(con, pay=p)
            status, missing = db.payment_status(con, p, e["uses_sql"], ev)
            pays.append({"p": p, "ev": ev, "status": status, "missing": missing,
                         "flag": None if p["paid_date"] else db.payment_flag(con, e, p, iso)})
    tasks = []
    for t in con.execute("SELECT * FROM tasks WHERE entity_id = ? AND due_date <= ? AND done_at IS NULL ORDER BY due_date, sort",
                         (e["id"], ahead)):
        if t["month"] in months and not db.task_status(con, e, t)["done"]:
            tasks.append(t)
    B = checklistbook.get(con)
    rows = _deadlines(e, tasks, today, R, B) + _people(con, e, tasks, iso, B)
    # The one-row rule (19 November): each statutory payment not paid yet has one row of its own, before and after its due
    # date, and rules 3, 4 and 5 leave it out (rule 14 leaves out its kind and month, _statutory).
    stat, own = _statutory_pays(con, e, pays, iso, ahead, worked + past, R)
    rows += stat
    rest = [x for x in pays if x["p"]["id"] not in own]
    rows += _not_found(con, e, [x for x in rest if x["p"]["month"] in worked + past], iso, soon, R)
    rows += _to_pay(con, e, rest, iso, ahead)
    for m in worked + past:
        mine = [x for x in pays if x["p"]["month"] == m]
        accts = db.month_statements(con, e, m)
        if m in worked:
            rows += _statements(e, m, accts, pays, today, B)
        rows += _explain(con, e, m, accts) + _part_paid(con, e, mine)
        if m in worked:
            rows += _documents(con, e, m, mine) + _ready(con, e, m, accts, mine)
    rows += _in_sql(con, e, worked, pays, cur)
    for m in months:
        rows += _checklist(e, m, [t for t in tasks if t["month"] == m], B)
    return rows


def _task_go(ts):
    """Go to the month page, to the checklist item (the first one, for a row that stands for several, which are all in
    task_ids). The bank reconciliation item goes to the Bank statements page, where it is done."""
    if len(ts) == 1 and ts[0]["code"] == "recon":
        return {"view": "bank"}
    go = {"view": "entity", "task_id": ts[0]["id"]}
    return dict(go, task_ids=[t["id"] for t in ts]) if len(ts) > 1 else go


def _pay_go(group):
    """Go to the payment's drawer, or to the month page with the payments the row counts for several."""
    if len(group) == 1:
        return {"view": "entity", "payment_id": group[0]["id"]}
    return {"view": "entity", "payment_ids": [p["id"] for p in group]}


def _closing(B, e, m):
    return B.due_of(e["id"], rules.TASK_PACK, m, CLOSE_DUE)


def _deadlines(e, tasks, today, R, B=checklistbook.FROZEN):
    """Rule 1: the checklist's deadlines outside the office (KWSP, PERKESO and e-PCB to submit, e-Invoices to issue, the
    budget), from SOON days before they're due."""
    soon = (today + timedelta(days=_soon())).isoformat()
    rows, submit = [], {}
    for t in tasks:
        if (checklistbook.is_reminder(t["code"]) or t["code"] in COVERED or not B.deadline(e["id"], t["code"], t["month"])
                or t["due_date"] > soon):
            continue
        if B.submit_as(e["id"], t["code"], t["month"]):
            # KWSP, PERKESO and e-PCB share the statutory legal deadline; items of a company's own are submitted apart
            submit.setdefault((t["month"], t["due_date"], t["code"] in checklistbook.SUBMIT), []).append(t)
        else:
            rows.append(_row(1, e, t["month"], f"{_mon(t['month'])} {e['code']}: {t['title']}", t["due_date"], P1, _task_go([t]), t["code"]))
    for (m, d, statutory), ts in submit.items():
        names = list(dict.fromkeys(B.submit_as(e["id"], t["code"], m)
                                   for t in sorted(ts, key=lambda t: B.order(e["id"], t["code"], m))))
        legal = statutory and R.legal_due("statutory") and db.due(m, *R.legal_due("statutory"))
        rows.append(_row(1, e, m, f"Submit {_mon(m)} {db._listed(names)}" + (f" (legal deadline {db.short_day(legal)})" if legal else ""),
                         d, P1, _task_go(ts), f"submit-{d}" if statutory else f"submit-{d}-own"))
    return rows


def _people(con, e, tasks, iso, B=checklistbook.FROZEN):
    """Rule 2: a joiner's or leaver's filings due within AHEAD days, one row per person and due date. P1, but for a
    leaver who has gone already (a CP22A due before the last day can't be on time any more): P2."""
    groups = {}
    for t in tasks:
        if t["code"].startswith(("joiner-", "leaver-")):
            kind, key, pid = t["code"].split("-", 2)
            groups.setdefault((pid, kind, t["due_date"], t["month"]), []).append((key, t))
    rows = []
    for (pid, kind, d, m), found in groups.items():
        p = con.execute("SELECT name, start_date, end_date FROM payees WHERE id = ?", (int(pid),)).fetchone()
        day = p and (p["start_date"] if kind == "joiner" else p["end_date"])
        if day:
            verb = ("joined" if day <= iso else "joins") if kind == "joiner" else ("left" if day < iso else "leaves")
            text = f"{db.short_name(p['name'])} {verb} {db.short_day(day)}: {db._listed(B.people_name(k) or t['title'] for k, t in found)}"
        else:
            text = db._listed(t["title"] for _, t in found)
        gone = kind == "leaver" and day and day < iso
        rows.append(_row(2, e, m, text, d, P2 if gone else P1, _task_go([t for _, t in found]), f"{kind}-{pid}-{d}"))
    return rows


def _code(x, iso, soon, R):
    """What a payment not paid yet is in rules 3 and 4: not_on_statement, past_legal, or legal_soon (its legal deadline
    today or within SOON days, and no word of it yet: it is past due, or due after the deadline; rule 5 asks for one
    that falls due before it), else None."""
    f, p = x["flag"], x["p"]
    if f and f["code"] in ("not_on_statement", "past_legal"):
        return f["code"]
    legal = db.legal_due(p, R)
    return "legal_soon" if f and legal and iso <= legal <= soon and (p["due_date"] < iso or p["due_date"] > legal) else None


def _not_found(con, e, pays, iso, soon, R):
    """Rules 3 and 4, one row per company, month and direction: payments past due that aren't on a statement already
    imported (Not on <Mon> statement), and statutory payments not paid by the legal deadline (Past legal deadline), or
    past due with the deadline a few days away. Up to 3 are named, more are counted by type."""
    groups = {}
    for x in pays:
        code = _code(x, iso, soon, R)
        if code:
            groups.setdefault((code, x["p"]["month"], x["p"]["direction"]), []).append(x["p"])
    rows = []
    for (code, m, way), ps in groups.items():
        n, one = len(ps), len(ps) == 1
        same = len({p["currency"] for p in ps}) == 1 and all(p["amount"] is not None for p in ps)
        # a group holding pay (a salary...), zakat or a one-person company's statutory payment (_no_amount) gives no total:
        # it would show that pay (the "Never on the Overview" list)
        total = (round(sum(p["amount"] for p in ps), 2)
                 if same and not any(_is_pay(con, R, p) or _no_amount(con, p) for p in ps) else None)
        if code != "not_on_statement":
            legal = db.legal_due(ps[0], R)
            what = (f"{n} {e['code']} statutory payments are" if n > 3
                    else f"{_said(con, ps, ps, R)} for {e['code']} {'is' if one else 'are'}")
            text = (f"{what} past the legal deadline of {db.short_day(legal)}: pay now or record the payment{_s(n)} (penalty risk)"
                    if code == "past_legal" else
                    f"{what} not recorded as paid, and the legal deadline is {db.short_day(legal)}: pay or record the "
                    f"payment{_s(n)} before then")
            rows.append(_row(4, e, m, text, legal, P1, _pay_go(ps), code, total, ps[0]["currency"]))
        else:
            mons = list(dict.fromkeys(_mon(p["due_date"]) for p in ps))
            what = f"{n} {_kinds(ps, R)} are" if n > 3 else f"{_said(con, ps, ps, R)} {'is' if one else 'are'}"
            other = (f"enter the date{_s(n)} received" if way == "in" else f"enter the paid date{_s(n)}")
            text = (f"{what} not on the {e['code']} {db._listed(mons)} statement{_s(len(mons))}: link "
                    f"{'its bank line' if one else 'their bank lines'} or {other}")
            rows.append(_row(3, e, m, text, min(p["due_date"] for p in ps), P1, _pay_go(ps),
                             code if way == "out" else f"{code}-in", total, ps[0]["currency"]))
    return rows


def _kinds(ps, R=None):
    R = R or rulebook.FROZEN
    """What several payments are called in a sentence, by their types' words (Pay 8 AISB bills and statutory)."""
    return db._listed(R.plural(p["category"]) for p in ps)


def _to_pay(con, e, pays, iso, ahead):
    """Rule 5: payments out not paid yet that fall due within AHEAD days, one row per month, due date and currency
    with what is still to pay (as the Budget page has it as at today, which Go opens; a stored budget counts its lines, and a payment with no line
    counts as it is), how many are estimates and how many have no amount yet. A date shared by two months says which month each row is for.
    Statutory payments are not given here: each has a row of its own (_statutory_pays). Pay-type payments (a salary, a
    director's allowance) are one row per month, counted, with no name or amount: "Pay salaries for October (3 payments)".
    A zakat payment, or a one-person company's EPF, SOCSO, EIS, SKBBK, PCB or HRDF (_no_amount), is a row of its own, named,
    with no amount, and in no other row's total."""
    groups, pay, rows = {}, {}, []
    R = rulebook.get(con)
    for x in pays:
        p = x["p"]
        if p["direction"] == "out" and not p["paid_date"] and iso <= p["due_date"] <= ahead:
            if _is_pay(con, R, p):
                pay.setdefault(p["month"], []).append(p)
            elif _no_amount(con, p):
                rows.append(_row(5, e, p["month"], f"Pay {db._names([p], [p])} from {e['code']} by {db.short_day(p['due_date'])}",
                                 p["due_date"], P1 if p["due_date"] == iso else P2, _pay_go([p]), f"zakat-{p['id']}"))
            else:
                groups.setdefault((p["due_date"], p["currency"], p["month"]), []).append(p)
    for m, ps in sorted(pay.items()):
        d = min(p["due_date"] for p in ps)
        text = f"Pay {_kinds(ps, R)} for {calendar.month_name[int(m[5:7])]} ({len(ps)} payment{_s(len(ps))})"
        rows.append(_row(5, e, m, text, d, P1 if d == iso else P2, _pay_go(ps), f"pay-{m}"))
    shared = Counter(key[:2] for key in groups)
    for (d, cur, m), ps in sorted(groups.items()):
        left = [budget.payment_left(con, p, iso) for p in ps]
        known = [v for v in left if v is not None]
        total = round(sum(known), 2) if known else None
        one, blank = len(ps) == 1, left.count(None)
        est = sum(1 for p, v in zip(ps, left) if p["amount_is_estimate"] and v is not None)
        notes = ([("estimate" if one else f"{est} estimate{_s(est)}")] if est else []) + (
            [f"no amount{_s(len(ps))} yet"] if not known else [f"{blank} without an amount"] if blank else [])
        what = f"{db._names(ps, ps)} from {e['code']}" if one else f"{len(ps)} {e['code']} {_kinds(ps, R)}"
        month = f" for {_mon(m)}" if shared[d, cur] > 1 else ""
        text = (f"Pay {what}{month} by {db.short_day(d)}" + (f": {db.money(total, cur)}" if known else "")
                + (f" ({', '.join(notes)})" if notes else ""))
        rows.append(_row(5, e, m, text, d, P1 if d == iso else P2, {"view": "budget", "as_at": iso}, f"{d}-{cur}", total, cur))
    return rows


def _statutory_pays(con, e, pays, iso, ahead, open_months, R):
    """The one-row rule (owner, 19 November): one row per statutory payment (a payment type with a legal deadline) not paid
    yet, "Pay KWSP for October", from AHEAD days before its due date (rule 5) and on after it, overdue (rule 4), for as
    long as it is not paid, in the months the list goes through (an overdue one in a month worked or older still open, as
    rules 3 and 4 had it). What is still to pay follows (as the Budget page has it as at today), and once past due why it
    still shows: past the legal deadline (penalty risk), not on the statement imported, or the legal deadline coming. The
    row opens the payment. A pay-type payment (a salary... given a legal deadline: _is_pay) shows no name and no amount:
    those of a month with one due date and the same thing to say are one row, counted as rule 5 counts pay ("Pay salaries
    for November (1 payment; legal deadline 7 Dec)"). Returns (rows, the payment ids they stand for), which rules 3, 4
    and 5 then leave out."""
    rows, ids, pay = [], set(), {}
    for x in pays:
        p = x["p"]
        if p["direction"] != "out" or p["paid_date"] or not db.legal_due(p, R):
            continue
        late = p["due_date"] < iso
        if (late and p["month"] not in open_months) or (not late and p["due_date"] > ahead):
            continue
        ids.add(p["id"])
        legal, f = db.legal_due(p, R), x["flag"] or {}
        why, unseen = None, False
        if f.get("code") == "past_legal":
            why = f"past the legal deadline of {db.short_day(legal)}: penalty risk"
        elif late and f.get("code") == "not_on_statement":
            why, unseen = f"not on the {_mon(p['due_date'])} statement", True
        elif legal != p["due_date"]:
            why = f"legal deadline {db.short_day(legal)}"
        if _is_pay(con, R, p):
            pay.setdefault((p["month"], p["due_date"], why, unseen), []).append(p)
            continue
        if _no_amount(con, p):  # named, with no amount (zakat: about 2.5% of pay; a one-person company's deductions)
            text = (f"Pay {db._names([p], [p])} for {calendar.month_name[int(p['month'][5:7])]}"
                    + (f" ({why}{': link its bank line or enter the paid date' if unseen else ''})" if why else ""))
            rows.append(_row(4 if late else 5, e, p["month"], text, p["due_date"], P1, _pay_go([p]), f"stat-{p['id']}"))
            continue
        left = budget.payment_left(con, p, iso)
        notes = (["no amount yet"] if left is None else ["estimate"] if p["amount_is_estimate"] else [])
        if why:
            notes.append(why + (": link its bank line or enter the paid date" if unseen else ""))
        text = (f"Pay {db._names([p], [p])} for {calendar.month_name[int(p['month'][5:7])]}"
                + (f": {db.money(left, p['currency'])}" if left is not None else "") + (f" ({'; '.join(notes)})" if notes else ""))
        rows.append(_row(4 if late else 5, e, p["month"], text, p["due_date"], P1, _pay_go([p]), f"stat-{p['id']}", left, p["currency"]))
    for (m, d, why, unseen), ps in pay.items():
        n = len(ps)
        if unseen:
            why += f": link {'its bank line' if n == 1 else 'their bank lines'} or enter the paid date{_s(n)}"
        text = (f"Pay {_kinds(ps, R)} for {calendar.month_name[int(m[5:7])]} ({n} payment{_s(n)}"
                + (f"; {why}" if why else "") + ")")
        rows.append(_row(4 if d < iso else 5, e, m, text, d, P1, _pay_go(ps), f"stat-{ps[0]['id']}"))
    return rows, ids


# The kinds of statutory payable a payment to an authority pays: by the words of its name (statutory.kinds_of_name), and
# PERKESO collects EIS and SKBBK with SOCSO, so a payment named for SOCSO or PERKESO stands for all three.
_COLLECTED_WITH = {"socso": ("socso", "eis", "skbbk")}


def _unpaid_statutory(con, e):
    """{(kind, payroll month)} of the company's statutory payments entered and not paid yet, in months open (not filed, not
    before tracking): rule 14 says nothing about these, as their own payment row stands for them (the one-row rule). A
    payment whose name names no kind stands for none, so rule 14 still shows. An unpaid payment of a pay type (a salary,
    which has no legal due day of its own) stands for its month's net pay (Net salaries payable). A payment that is zakat
    by the shared test (budget.is_zakat_payment: its recurring payment marked as zakat too) stands for zakat."""
    R, out = rulebook.get(con), set()
    for p in con.execute("""SELECT p.*, y.name AS payee_name FROM payments p LEFT JOIN payees y ON y.id = p.payee_id
                            WHERE p.entity_id = ? AND p.direction = 'out' AND p.paid_date IS NULL""", (e["id"],)):
        if db.before_tracking(e, p["month"]) or db.closed_at(con, e["id"], p["month"]):
            continue
        if _is_pay(con, R, p):
            out.add(("net", p["month"]))
        if not db.legal_due(p, R):
            continue
        kinds = set(statutory.kinds_of_name(p["description"]) or statutory.kinds_of_name(p["payee_name"]))
        if _is_zakat(con, p):  # the shared test: a recurring payment marked as zakat stands for it whatever its name (review R11)
            kinds.add("zakat")
        for kind in kinds:  # every kind the name speaks of ("SOCSO & EIS", "KWSP & PERKESO")
            for k in _COLLECTED_WITH.get(kind, (kind,)):
                out.add((k, p["month"]))
    return out


def _statements(e, m, accts, pays, today, B=checklistbook.FROZEN):
    """Rule 6: the month's statements not imported once the month is over, with how many payments wait for them."""
    absent = [a for a in accts if not a["statement"]]
    if not absent or m >= today.isoformat()[:7]:
        return []
    waiting = [x["p"] for x in pays if x["flag"] and x["flag"]["code"] == "waiting_statement" and x["p"]["due_date"][:7] == m]
    n, k = (sum(1 for p in waiting if p["direction"] == way) for way in ("out", "in"))  # payments out, apart from money in
    counted = " and ".join(([f"{n} payment{_s(n)}"] if n else []) + ([f"{k} receipt{_s(k)}"] if k else []))
    text = (f"Import the {_mon(m)} statement{_s(len(absent))} for {db._listed(a['label'] for a in absent)}"
            + (f": {counted} waiting" if counted else ""))
    return [_row(6, e, m, text, db.due(m, *B.due_of(e["id"], "statement", m, STATEMENT_DUE)), P2, {"view": "bank", "account_id": absent[0]["id"]}, "import")]


def _explain(con, e, m, accts):
    """Rule 9: the lines on the month's statements left to explain, with the receipts among them."""
    lines = [a for a in accts if a["to_explain"]]
    if not lines:
        return []
    n = sum(a["to_explain"] for a in lines)
    receipts = con.execute(
        """SELECT a.currency, COUNT(*) AS n FROM statement_lines l JOIN statements s ON s.id = l.statement_id
           JOIN accounts a ON a.id = s.account_id WHERE a.entity_id = ? AND s.month = ? AND l.status = 'unmatched'
           AND l.amount > 0 GROUP BY a.currency ORDER BY a.currency""", (e["id"], m)).fetchall()
    got = ", ".join(f"{r['n']} {'RM' if r['currency'] == 'MYR' else r['currency']} receipt{_s(r['n'])}" for r in receipts)
    text = f"Explain {n} line{_s(n)} on the {e['code']} {_mon(m)} statement{_s(len(lines))}" + (f" ({got})" if got else "")
    return [_row(9, e, m, text, db.due(m, *_closing(checklistbook.get(con), e, m)), P2, {"view": "bank", "account_id": lines[0]["id"], "filter": "to_explain"}, "explain")]


def _entry_cycle(e, s):
    """The payroll month a tracked SQL entry not linked yet is asked about in: its payroll cycle, as for a payment made
    early the month after, unless that is before the first month tracked (one dated 30 September for October's rent),
    when it is the month its payment would be created in (db.entry_month), so the SQL page's list and this count agree."""
    m = db.current_cycle(date.fromisoformat(s["doc_date"]))
    return db.entry_month(e, s["description"], s["doc_date"]) if db.before_tracking(e, m) else m


def _in_sql(con, e, worked, pays, cur):
    """Rule 7, for a company kept in SQL: the payments of these months not recorded there yet, paid (as the Overview
    counts them, db.not_in_sql) or past due and waiting for their SQL voucher (Waiting for SQL record), and the SQL
    entries of these months not linked to a payment yet (the month of an entry is its payroll cycle, as for a payment
    made early the month after). An entry of a month before the first month tracked (db.entry_before_tracking) is only
    kept in the books mirror, so it is never asked for. A voucher changed in SQL whose earlier entry is linked to a
    payment (sqlimport.changed_linked) isn't counted as not linked: its new entry waits on the SQL page's Changed in
    SQL card, and is named here as changed in SQL, as the SQL page lists it."""
    from . import sqlimport
    if not e["uses_sql"]:
        return []
    unrecorded = [x["p"] for x in pays if x["p"]["month"] in worked
                  and (db.not_in_sql(e, x["p"]) or x["flag"] and x["flag"]["code"] == "waiting_sql")]
    changed_ids = {x["new"]["id"] for x in sqlimport.changed_linked(con, e["id"])}
    asked = lambda m: m in worked or m > cur and not db.before_tracking(e, m)  # noqa: E731
    loose, changed = [], []
    for s in con.execute("SELECT id, doc_date, description FROM sql_entries WHERE entity_id = ? AND status = 'unlinked' "
                         "ORDER BY doc_date", (e["id"],)):
        if db.entry_before_tracking(e, s["description"], s["doc_date"]):
            continue
        m = _entry_cycle(e, s)
        if asked(m):
            (changed if s["id"] in changed_ids else loose).append(m)
    if not unrecorded and not loose and not changed:
        return []
    k, ch = len(loose), len(changed)
    unlinked = f"{k} SQL entr{_s(k, 'ies', 'y')} not linked yet"
    moved = f"{ch} voucher{_s(ch)} changed in SQL (move the link on the SQL page)"
    if unrecorded:
        n = len(unrecorded)
        mons = list(dict.fromkeys(_mon(d) for d in sorted(p["paid_date"] or p["due_date"] for p in unrecorded)))
        kinds = list(dict.fromkeys("Official Receipt" if p["direction"] == "in" else "Payment Voucher" for p in unrecorded))
        what = _said(con, unrecorded, unrecorded, rulebook.get(con)) if n == 1 else f"{n} {_kinds(unrecorded, rulebook.get(con))}"
        text = (f"Fetch SQL's {db._listed(mons)} {db._listed(kinds)} listing{_s(len(mons) * len(kinds))} on the SQL import page: "
                f"{what} not recorded"
                + (f"; {unlinked}" if k else "") + (f"; {moved}" if ch else ""))
    elif k:
        text = f"Link or ignore {unlinked}" + (f"; check {moved}" if ch else "")
    else:
        text = f"Check {moved}"
    m = min([p["month"] for p in unrecorded] + loose + changed)
    return [_row(7, e, m, text, db.due(m, *_closing(checklistbook.get(con), e, m)), P2, {"view": "sql"}, "sql")]


def _part_paid(con, e, mine):
    """Rule 8: paid with bank lines that add up to less than the amount, and no note accepting the difference. A pay-type
    payment (a salary...) says so with no name and no amount."""
    rows, R = [], rulebook.get(con)
    for x in mine:
        if x["status"] == "part_paid":
            p = x["p"]
            if _is_pay(con, R, p):
                rows.append(_row(8, e, p["month"], f"A {_pay_words([p], R)[2:]} is part paid: not all of it is found on the "
                                 f"{e['code']} statements", None, P2, _pay_go([p]), f"part-{p['id']}"))
                continue
            if _no_amount(con, p):  # named, with no amount (zakat: about 2.5% of pay; a one-person company's deductions)
                rows.append(_row(8, e, p["month"], f"{db._names([p], [p])} is part paid: not all of it is found on the "
                                 f"{e['code']} statements", None, P2, _pay_go([p]), f"part-{p['id']}"))
                continue
            found = db.linked_total(con, p)
            text = (f"{db._names([p], [p])} is part paid: {db.money(found, p['currency'])} of {db.money(p['amount'], p['currency'])} "
                    f"found on the {e['code']} statements")
            rows.append(_row(8, e, p["month"], text, None, P2, _pay_go([p]), f"part-{p['id']}",
                             round(p["amount"] - found, 2), p["currency"]))
    return rows


def _documents(con, e, m, mine):
    """Rule 11: the documents still missing on the month's paid payments, part paid ones too (what SQL or the bank
    shows counts), counted by type, and the SQL vouchers that stand for an upload, to print from SQL for the pack (the
    Audit page names them too)."""
    paid = [x for x in mine if x["missing"] and x["status"] in ("paid", "part_paid")]
    if not paid:
        return []
    nos = auditpack.sql_to_print(con, e, [(x["p"], x["ev"]) for x in mine])
    R = rulebook.get(con)
    text = f"{_mon(m)} {e['code']}: {_missed(paid, R)} missing on {len(paid)} paid payment{_s(len(paid))}" + (
        f"; print {auditpack.to_print(nos, R)} from SQL" if nos else "")
    return [_row(11, e, m, text, db.due(m, *_closing(checklistbook.get(con), e, m)), P3, {"view": "audit"}, "documents")]


def _missed(paid, R=None):
    R = R or rulebook.FROZEN
    """The documents missing on paid payments, counted by type, most missed first, and past 5 types the 4 most missed
    and the rest together: 9 bank receipts, 8 approvals, 8 claim forms, 7 invoices and 7 other documents."""
    counted = sorted(Counter(t for x in paid for t in x["missing"]).items(), key=lambda kv: (-kv[1], R.order(kv[0])))
    named = [f"{n} {R.counted(t, n)}" for t, n in counted]
    if len(named) > 5:
        rest = sum(n for _, n in counted[4:])
        named = named[:4] + [f"{rest} other document{_s(rest)}"]
    return db._listed(named)


def _ready(con, e, m, accts, mine):
    """Rule 12: Before you print is clear and no pack is built since the month's documents last changed (build and
    print it, naming the SQL vouchers to print); or a pack is built and the month isn't marked as filed (print and
    file it, then mark the month as filed). Before you print reads every document (kept for the files that haven't
    changed), so only once what is cheaper to check is clear: the month's payments complete and in SQL, its statements
    explained and its checklist done (as Before you print checks them)."""
    pack = db.latest_pack(con, e, m)
    if pack and not pack["changed"]:
        return [_row(12, e, m, f"{_mon(m)} {e['code']}: pack built {pack['when']}; mark the month as filed once it is printed",
                     None, P3, {"view": "audit"}, "filed")]
    if any(x["status"] != "complete" or db.not_in_sql(e, x["p"]) for x in mine) \
            or any(not a["statement"] or a["to_explain"] for a in accts):
        return []
    if any(st["missing"] or not st["done"] for st in (db.task_status(con, e, t) for t in auditpack._tasks(con, e, m))):
        return []
    r = auditpack.readiness(con, e, m, cached=True)
    if not r["ready"] or not r["pack_open"]:
        return []
    n = r["pack"] and r["pack"]["changed"]
    what = (f"build the pack again ({n} document{_s(n)} added or removed since {r['pack']['when']})" if n
            else "build and print the pack") + (f"; print {r['to_print']} from SQL" if r["to_print"] else "")
    return [_row(12, e, m, f"{_mon(m)} {e['code']} is ready: {what}", None, P3, {"view": "audit"}, "pack")]


def _checklist(e, m, tasks, B=checklistbook.FROZEN):
    """Rule 10: the month's other checklist items not done that are due within AHEAD days, as one row."""
    ts = [t for t in tasks if t["code"] not in COVERED and not checklistbook.is_reminder(t["code"])
          and not B.deadline(e["id"], t["code"], m)]
    if not ts:
        return []
    names = [t["title"] for t in ts]
    if len(ts) == 1:
        text = f"{_mon(m)} {e['code']}: {names[0]}"
    else:
        plain = len(ts) == 2 and not any(" and " in n or "," in n for n in names)  # else 'A and B and C' reads as more
        listed = db._listed(names) if plain else f"{names[0]} and {len(ts) - 1} more"
        text = f"Finish {len(ts)} {_mon(m)} {e['code']} checklist items: {listed}"
    return [_row(10, e, m, text, ts[0]["due_date"], P3, _task_go(ts), "checklist")]


def _statutory(con, e, today, covered=None):
    """Rule 14: a statutory payable not paid by its due day, or paid short, in a month tracked (Accounting › Statutory
    payables, statutory.next_up): one row per account and month, "...Check it on Statutory payables." Nothing until the
    company's statutory accounts are confirmed in Setup. Each row opens Statutory payables on its own month to today's,
    so the month it names is listed there whatever period the page showed last (its default, this financial year, may
    start after it). The one-row rule (19 November): a kind and month with a statutory payment entered and not paid yet
    (covered, _unpaid_statutory) has no row here, as that payment's own row stands for it; the row shows when there is
    no payment to point at (paid short, or never entered). Net salaries payable is pay: its row says only whether the
    month's net pay was paid by its due day or in full, with no amount (the "Never on the Overview" list). So is zakat
    (owner, 4 December): about 2.5% of pay, one payer's amount would tell their pay, so its row has no amount or
    currency and its words none either (Statutory payables still shows the amounts), and so are EPF, SOCSO, EIS, SKBBK, PCB
    and HRDF of a company with one person on its payroll that month, or whose head count isn't known (owner, 18 December)."""
    if not statutory.ready(con):
        return []
    rows = []
    found = statutory.next_up(con, e["id"], today)
    covered = _unpaid_statutory(con, e) if covered is None and found else covered or set()
    for p in found:
        if (p["kind"], p["month"]) in covered:
            continue
        go = {"view": "statutory", "from": f"{p['month']}-01", "to": today.isoformat()}
        if p["kind"] == "net":
            words = (f"Net pay for {db.month_label(p['month'])} wasn't paid by {statutory.day_words(p['due'])}."
                     if p["status"] == "late" else f"Net pay for {db.month_label(p['month'])} isn't paid in full.")
            rows.append(_row(14, e, p["month"], f"{e['code']}: {words} Check it on Statutory payables.", p["due"], P1, go,
                             f"{p['kind']}:{p['payable_code']}"))
            continue
        # zakat (about 2.5% of pay), and a one-person company's EPF, SOCSO, EIS, SKBBK, PCB or HRDF (budget.one_person;
        # owner, 18 December): one person's amount would tell their pay, so no amount here either
        if p["kind"] == "zakat" or (p["kind"] in budget.PERSON_KINDS and budget.one_person(con, e["id"], p["month"])):
            words = (f"{p['label']} for {db.month_label(p['month'])} wasn't paid by {statutory.day_words(p['due'])}."
                     if p["status"] == "late" else f"{p['label']} for {db.month_label(p['month'])} isn't paid in full.")
            rows.append(_row(14, e, p["month"], f"{e['code']}: {words} Check it on Statutory payables.", p["due"], P1, go,
                             f"{p['kind']}:{p['payable_code']}"))
            continue
        rows.append(_row(14, e, p["month"], f"{e['code']}: {p['text']} Check it on Statutory payables.", p["due"], P1, go,
                         f"{p['kind']}:{p['payable_code']}",
                         amount=-p["difference_sen"] / 100, currency="MYR"))
    return rows


def _payroll(con, e, months):
    """Rule 15: the month's latest payroll workbook check (Payroll check page) found things to fix before paying: one
    line, with no name or amount in it, to the page."""
    if not payrollcheck.ready(con):
        return []
    rows = []
    for m in months:
        last = payrollcheck.latest(con, e["id"], m)
        if last and last["to_fix"]:
            n = last["to_fix"]
            rows.append(_row(15, e, m, f"{_mon(m)} {e['code']}: the payroll check found {n} thing{_s(n)} to fix before "
                                       "paying", None, P1, {"view": "payroll"}, "payroll"))
    return rows


def _backup(con, today):
    """Rule 13: no backup made in the last AHEAD days, or statements or SQL listings imported since the last one (up to the
    day given). Any backup counts, encrypted or on this PC only (owner, 4 December), read from the audit trail's backup
    events (auditread.last_backup, which falls back to the activity log when the trail holds no backup at all), the one
    source the Backup page's status and the Audit pack's Next step read too. A backup known not to be encrypted says
    "on this PC only". A backup whose file is gone (auditread.backup_missing: no longer in the backups folder on this PC, or
    empty there, and never copied to a backup folder; review R28, owner 18 December) counts as no backup: the row always
    shows and says the last backup file is missing."""
    end = f"{today.isoformat()}T23:59:59"
    newest = auditread.last_backup(con, upto=end)
    if auditread.backup_missing(newest):
        return [_row(13, None, None, f"Last backup file is missing (made {db.short_day(newest['at'][:10])}): make a new backup",
                     None, P3, {"view": "settings"}, "backup")]
    last = newest["at"][:19] if newest else None
    if not last:
        return [_row(13, None, None, "Last backup: never", None, P3, {"view": "settings"}, "backup")]
    pc_only = ", on this PC only" if newest["encrypted"] is False else ""
    days = (today - date.fromisoformat(last[:10])).days
    since = sum(con.execute(f"SELECT COUNT(*) FROM {t} WHERE imported_at > ? AND imported_at <= ?", (last, end)).fetchone()[0]
                for t in ("statements", "sql_imports"))
    every = appsettings.get("backup_reminder_days")
    if days < every and not since:
        return []
    text = (f"Last backup: {db.short_day(last[:10])}{pc_only}" + (f", {days} days ago" if days >= every else "")
            + (f"; {since} import{_s(since)} since" if since else ""))
    return [_row(13, None, None, text, None, P3, {"view": "settings"}, "backup")]
