"""Reads Maybank statement PDFs and matches lines to payments.

Two layouts are handled:
- Maybank (Labuan current account, Master FCA): date line, description lines, then "amount+/- balance" on its own line.
- Maybank Islamic (AISB SME First Account-i): "date description amount+/- balance" on one line, with the rest of
  the description on indented lines below it, sometimes continuing after a page break.
Statements downloaded from Maybank2u Biz are encrypted without a password; pypdf opens them with `cryptography`.
"""
import io
import re

from pypdf import PdfReader

DATE_LINE = re.compile(r"^(\d{2})/(\d{2})\s+(.*)$")
AMOUNT_LINE = re.compile(r"^([\d,]+\.\d{2})([+-])\s+([\d,]+\.\d{2})(DR)?$")
INLINE_AMOUNT = re.compile(r"^(.*?)\s+([\d,]+\.\d{2})([+-])\s+([\d,]+\.\d{2})(DR)?$")
BEGIN = re.compile(r"BEGINNING BALANCE(?:\s+([A-Z]{3}))?\s*([\d,]+\.\d{2})?")
STMT_DATE = re.compile(r"^:?\s*(\d{2})/(\d{2})/(\d{2,4})\s*:?$")
ACCOUNT_NO = re.compile(r"^:?\s*(\d{12})$")
TOTAL = re.compile(r"^TOTAL (DEBITS?|CREDITS?)\s*:?(?:\s*([\d,]+\.\d{2}))?$")
ENDING = re.compile(r"^ENDING BALANCE\s*:?(?:\s*([\d,]+\.\d{2}))?$")
MONEY = re.compile(r"^[\d,]+\.\d{2}$")


def num(s):
    return float(s.replace(",", ""))


class StatementError(ValueError):
    pass


def parse_maybank(data):
    text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)
    raw = [l for l in text.splitlines() if l.strip()]
    lines = [l.strip() for l in raw]
    indented = [l[:1].isspace() for l in raw]
    # currency: None when the statement shows none, so the import takes it as the account's (review R22)
    info = {"account_number": None, "statement_date": None, "currency": None, "opening": None,
            "closing": None, "total_debits": None, "total_credits": None, "lines": []}

    # A labelled number (": 123456789012") wins over a bare 12-digit one, which may be a biller's reference.
    labelled = [m.group(1) for l in lines if l.startswith(":") and (m := ACCOUNT_NO.match(l))]
    bare = [m.group(1) for l in lines if (m := ACCOUNT_NO.match(l))]
    info["account_number"] = (labelled or bare or [None])[0]
    for l in lines:
        if not info["statement_date"] and (m := STMT_DATE.search(l)):
            d, mo, y = m.groups()
            info["statement_date"] = f"{(2000 + int(y)) if len(y) == 2 else int(y):04d}-{mo}-{d}"
    if not info["statement_date"]:
        raise StatementError("Couldn't find the statement date. Is this a Maybank statement PDF?")
    year = int(info["statement_date"][:4])
    stmt_month = int(info["statement_date"][5:7])

    i, current, last = 0, None, None
    while i < len(lines):
        l = lines[i]
        if last is not None and indented[i] and not DATE_LINE.match(l):
            # Islamic layout: indented lines continue the previous transaction's description
            last["description"] += " | " + l
            i += 1
            continue
        if info["opening"] is None and (m := BEGIN.search(l)):
            if m.group(1):
                info["currency"] = m.group(1)
            if m.group(2):
                info["opening"] = num(m.group(2))
            elif i + 1 < len(lines) and re.match(r"^[\d,]+\.\d{2}$", lines[i + 1]):
                info["opening"] = num(lines[i + 1])
                i += 1
        elif (m := TOTAL.match(l)):
            # The figure sits on the same line in some layouts and on the next line in others.
            v = m.group(2) or (lines[i + 1] if i + 1 < len(lines) and MONEY.match(lines[i + 1]) else None)
            if v:
                info["total_debits" if m.group(1).startswith("DEBIT") else "total_credits"] = num(v)
        elif (m := ENDING.match(l)):
            v = m.group(1) or (lines[i + 1] if i + 1 < len(lines) and MONEY.match(lines[i + 1]) else None)
            if v:
                info["closing"] = num(v)
            last = None
        elif (m := DATE_LINE.match(l)) and info["opening"] is not None:
            d, mo, rest = m.groups()
            y = year - 1 if int(mo) > stmt_month else year  # January statements can carry December lines
            when = f"{y:04d}-{mo}-{d}"
            if (a := INLINE_AMOUNT.match(rest)):
                desc, amt, sign, bal, dr = a.groups()
                last = {"date": when, "description": desc, "amount": num(amt) * (1 if sign == "+" else -1),
                        "balance": num(bal) * (-1 if dr else 1)}
                info["lines"].append(last)
                current = None
            else:
                current, last = {"date": when, "desc": [rest]}, None
        elif current and (m := AMOUNT_LINE.match(l)):
            amt, sign, bal, dr = m.groups()
            current["amount"] = num(amt) * (1 if sign == "+" else -1)
            current["balance"] = num(bal) * (-1 if dr else 1)
            current["description"] = " | ".join(current.pop("desc"))
            info["lines"].append(current)
            current = None
        elif current:
            current["desc"].append(l)
        i += 1

    if info["opening"] is None or not info["lines"]:
        raise StatementError("Couldn't read any transactions from this statement.")
    # Every line must carry the balance forward exactly; this catches any misread line.
    bal = info["opening"]
    for n, ln in enumerate(info["lines"], 1):
        bal = round(bal + ln["amount"], 2)
        if abs(bal - ln["balance"]) > 0.005:
            raise StatementError(f"Line {n} ({ln['date']}) doesn't add up to the printed balance. Nothing was imported.")
    info["check_ok"] = info["closing"] is None or abs(bal - info["closing"]) < 0.005
    return info


BANK_NOISE = {"DUITNOW", "PAYPRX", "TRANSFER", "PAYMENT", "M2UBIZ", "PYMT", "ELECTRONIC", "REMITTANCE", "GIR", "MBB"}


def words(s):
    from .sqlimport import NOISE
    return {w for w in re.findall(r"[A-Z]{3,}", (s or "").upper()) if w not in NOISE and w not in BANK_NOISE}


def overlaps(a, b):
    """Shared word, allowing the bank's truncation and longer legal names (ROBIN ~ ROBINSON, DANIEL ~ DANIELS)."""
    return any(x == y or (min(len(x), len(y)) >= 5 and (x.startswith(y) or y.startswith(x))) for x in a for y in b)


def auto_match(con, statement_id, only=None):
    """Link statement lines to payments of the same account (or only to the payments whose ids are in only).

    Lines are first narrowed to the payee's name. Then the lines that make up the payment are found: one line with
    the exact amount, or several adding up to it (Maybank splits large DuitNow transfers: 25,000 = 5,000 + 10,000
    + 10,000). The same person can appear on several lines (claim, salary), so only the right combination is taken.
    An estimated bill (electricity, PCB) matches a single named line within ±50% and takes the bank's figure (take_line_total).
    A payment whose SQL receipt or payment posted to the bank in several lines (recon.bank_parts: a receipt of 58,585.50
    the bank took 36.25 from) is matched either way the statement shows it: one named line (or a split transfer) equal
    to its net movement on the bank (58,549.25), or its lines one for one (the named line of 58,585.50 and a line of
    36.25 out, dated within FEE_DAYS of it, worded as the bank's charge or marked so by classify, and not confirmed: see
    _by_bank_lines); never both, and never a fee line on its own. When neither is there it is matched by its amount, as before.
    The bank's date replaces a paid date that came from an SQL voucher, but never one typed in. A line undone by hand,
    or freed by removing its payment, is left for a person to explain. A payment of a month marked as filed, for a
    company kept in SQL Account, is never linked (it is read only until the month is reopened, as Link by hand refuses
    it): it still takes the lines it matches best, as before, so no other payment gets them, but they stay to explain
    and the review says so (filed_matches).
    """
    from . import recon
    st = con.execute("SELECT * FROM statements WHERE id = ?", (statement_id,)).fetchone()
    if st["reconciled_at"]:
        return 0  # a signed-off month is locked: nothing on it is matched until it is reopened
    acct, lines, fees, pays, parts, closed = _candidates(con, st, only)
    # whether the account's books are the payments recorded here (they count a line needing no documents by its date)
    payments_book = bool(acct) and recon.book_source(con, con.execute("SELECT * FROM entities WHERE id = ?", (acct["entity_id"],)).fetchone(),
                                                     con.execute("SELECT * FROM accounts WHERE id = ?", (st["account_id"],)).fetchone()) == "payments"
    taken, matched, remaining = set(), 0, list(pays)
    # Repeatedly settle the payment whose lines sit closest to its due date, so a September transfer goes to
    # September's consultant fee and not to August's identical one.
    while remaining:
        best = _best(remaining, lines, fees, parts, taken)
        if not best:
            break
        _, p, chosen = best
        remaining.remove(p)
        if p["month"] in closed:
            # A filed month's payment still takes the lines it matches best, so no open month's payment gets them, but
            # they are not linked: they stay to explain until the month is reopened (filed_matches names it).
            taken.update(l["id"] for l in chosen)
            continue
        # A payment whose paid date or amount the match would change in a signed-off month's books (or one carrying on
        # from them) is left alone: the month is locked. Tried inside a savepoint, so a refusal undoes only this match.
        if not con.in_transaction:
            con.execute("BEGIN")
        con.execute("SAVEPOINT auto_match_one")
        for l in chosen:
            # A fee line classify had marked as a bank charge is the document's own line now: its note goes.
            con.execute("""UPDATE statement_lines SET payment_id = ?, status = 'matched',
                           note = CASE WHEN status = 'no_docs' THEN NULL ELSE note END WHERE id = ?""", (p["id"], l["id"]))
        if not p["paid_date"] or p["paid_source"] == "sql":
            paying = [l for l in chosen if (l["amount"] < 0) == (p["direction"] == "out")] or chosen  # not a fee the other way
            con.execute("UPDATE payments SET paid_date = ?, paid_source = 'bank' WHERE id = ?",
                        (max(l["txn_date"] for l in paying), p["id"]))
        take_line_total(con, p["id"])
        try:
            recon.payment_lock(con, p, con.execute("SELECT * FROM payments WHERE id = ?", (p["id"],)).fetchone())
            # A bank charge line taken as the payment's fee line leaves the books it was counted in (by its date).
            for l in chosen:
                if l["status"] == "no_docs" and payments_book:
                    recon.refuse_locked(con, recon.book_month_locked(con, st["account_id"], l["txn_date"][:7]))
            if not recon.guard_ok(con):
                raise recon.Locked("a signed-off month's figures would change")
        except recon.Locked:
            con.execute("ROLLBACK TO auto_match_one")
            recon.guard_reset(con)
            con.execute("RELEASE auto_match_one")
            continue
        con.execute("RELEASE auto_match_one")
        taken.update(l["id"] for l in chosen)
        matched += len(chosen)
    return matched


def _filed_months(con, entity_id):
    """The months marked as filed of a company kept in SQL Account (their payments are read only until reopened), else
    none: a company kept here has its payments matched in any month, as a person may still link them."""
    e = con.execute("SELECT uses_sql FROM entities WHERE id = ?", (entity_id,)).fetchone()
    if not e or not e["uses_sql"]:
        return set()
    return {m for (m,) in con.execute("SELECT month FROM months WHERE entity_id = ? AND closed_at IS NOT NULL", (entity_id,))}


def _candidates(con, st, only=None):
    """What auto_match works on for statement st: (its account's company row, the lines still to explain, the bank charge
    lines a document's fee may be, the payments of the account in the statement's month and the month before with an
    amount and no bank line yet, recon.bank_parts of those, the filed months (_filed_months)). A filed month's payments
    are among them, so they still compete for their lines as before: auto_match takes those lines without linking them."""
    from . import recon
    from .db import line_links
    lines = con.execute("""SELECT * FROM statement_lines WHERE statement_id = ? AND payment_id IS NULL AND status = 'unmatched'
                           AND undone_payment_id IS NULL""", (st["id"],)).fetchall()
    # Lines classify marked as the bank's own charges, not confirmed yet: one may be the fee of a document's other line.
    fees = con.execute("""SELECT * FROM statement_lines WHERE statement_id = ? AND payment_id IS NULL AND status = 'no_docs'
                          AND note = 'Bank charge' AND confirmed_at IS NULL AND undone_payment_id IS NULL""", (st["id"],)).fetchall()
    pays = con.execute(
        f"""SELECT p.*, py.match_words, py.name AS payee_name FROM payments p LEFT JOIN payees py ON py.id = p.payee_id
           WHERE p.account_id = ? AND p.month BETWEEN ? AND ? AND p.amount IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM {line_links(con)} s WHERE s.payment_id = p.id)
           ORDER BY p.amount_is_estimate, p.due_date""",  # firm amounts first, so estimates can't take their lines
        (st["account_id"], shift(st["month"], -1), st["month"])).fetchall()
    if only is not None:
        pays = [p for p in pays if p["id"] in only]
    acct = con.execute("SELECT entity_id FROM accounts WHERE id = ?", (st["account_id"],)).fetchone()
    closed = _filed_months(con, acct["entity_id"]) if acct else set()
    parts = recon.bank_parts(con, acct["entity_id"], [p["id"] for p in pays]) if acct and pays else {}
    return acct, lines, fees, pays, parts, closed


def _gap(p, chosen):
    from datetime import date as _d
    due = _d.fromisoformat(p["paid_date"] or p["due_date"])
    return max(abs((_d.fromisoformat(l["txn_date"]) - due).days) for l in chosen)


def _best(remaining, lines, fees, parts, taken):
    """auto_match's next pick: (days from its date, the payment, its lines) for the payment among remaining whose lines,
    not yet taken, sit closest to its paid or due date (within 45 days), else None."""
    best = None
    for p in remaining:
        key = words(p["match_words"] or p["payee_name"] or p["description"])
        if not key:
            continue
        others = [words(o["match_words"] or o["payee_name"] or o["description"]) for o in remaining if o is not p]
        chosen = _by_bank_lines(parts.get(p["id"]), key, lines, fees, taken, others)
        cands = [l for l in lines if l["id"] not in taken and overlaps(key, words(l["description"]))
                 and (l["amount"] < 0) == (p["direction"] == "out")]
        chosen = chosen or _combination(cands, p["amount"])
        if not chosen and p["amount_is_estimate"] and len(cands) == 1 and p["amount"] \
                and 0.5 <= abs(cands[0]["amount"]) / p["amount"] <= 1.5:
            chosen = cands
        if chosen and _gap(p, chosen) <= 45 and (best is None or _gap(p, chosen) < best[0]):
            best = (_gap(p, chosen), p, chosen)
    return best


def filed_matches(con, statement_id):
    """{line id: the month} for each line of the statement still to explain that auto_match would have linked to a
    payment of a month marked as filed (a company kept in SQL Account), had the month been open: the review says "Matches
    a payment in <month>, which is filed. Reopen it to link." Reads only; a line a person undid is left out, as
    auto_match leaves it."""
    st = con.execute("SELECT * FROM statements WHERE id = ?", (statement_id,)).fetchone()
    if not st or st["reconciled_at"]:
        return {}
    _, lines, fees, pays, parts, closed = _candidates(con, st)
    if not closed or not any(p["month"] in closed for p in pays):
        return {}
    # auto_match's own picks, every payment competing as it does, so a line counts here only when a filed month's
    # payment wins it, not when an open month's payment would take it first.
    out, taken, remaining = {}, set(), list(pays)
    open_ids = {l["id"] for l in lines}
    while remaining and lines:
        best = _best(remaining, lines, fees, parts, taken)
        if not best:
            break
        _, p, chosen = best
        remaining.remove(p)
        if p["month"] in closed:
            for l in chosen:
                if l["id"] in open_ids:
                    out[l["id"]] = p["month"]
        taken.update(l["id"] for l in chosen)
    return out


def take_line_total(con, payment_id):
    """An estimate, a blank amount, or an amount that came from bank lines becomes what the linked lines add up to:
    a payment made as 2,500 + 10,000 is 12,500. The figures planned before are kept (planned_amount), so undoing the
    links can put them back. An amount recorded by an SQL voucher stays, and so does one typed in, and lines in
    another currency than the payment's, or lines that take off as much as they add, leave it alone."""
    from .db import linked_total
    p = con.execute("SELECT * FROM payments WHERE id = ?", (payment_id,)).fetchone()
    total = linked_total(con, p)
    in_sql = con.execute("SELECT 1 FROM sql_entries WHERE payment_id = ? AND COALESCE(kind, 'payment') IN ('payment', 'journal')",
                         (payment_id,)).fetchone()
    from_lines = p["amount"] is None or p["amount_is_estimate"] or p["planned_is_estimate"] is not None
    if total and total > 0 and from_lines and not in_sql:
        con.execute(
            """UPDATE payments SET planned_amount = CASE WHEN planned_is_estimate IS NULL THEN amount ELSE planned_amount END,
               planned_is_estimate = COALESCE(planned_is_estimate, amount_is_estimate), amount = ?, amount_is_estimate = 0
               WHERE id = ?""", (total, payment_id))


def paying_dates(con, payment_id):
    """The dates of the bank lines linked that paid the payment: money going its way, not a refund or a charge."""
    from .db import line_links
    return [r[0] for r in con.execute(
        f"""SELECT l.txn_date FROM {line_links(con)} l JOIN payments p ON p.id = l.payment_id
           WHERE p.id = ? AND (l.amount < 0) = (p.direction = 'out')""", (payment_id,))]


BANK_CHARGE = re.compile(r"^(FCA CHARGES|BANK CHARGES?|SERVICE CHARGES?|COMMISSION|CHEQUE BOOK|STAMP DUTY)\b|\bTT CHARGES?\b")
OWN_TRANSFER = re.compile(r"FUND XFER (FROM|TO) FCA|OWN ACCOUNT TRANSFER", re.I)


def classify(con, statement_id):
    """Marks lines that need no supporting documents: the bank's own charges, and money moved between two of the
    same company's accounts (FCA <-> current account). A line undone by hand, or freed by removing its payment, is
    left for a person to explain. Returns how many lines were marked."""
    st = con.execute("""SELECT s.*, a.entity_id, a.label FROM statements s JOIN accounts a ON a.id = s.account_id
                        WHERE s.id = ?""", (statement_id,)).fetchone()
    marked = 0
    if st["reconciled_at"]:
        return marked  # a signed-off month is locked: its lines stay as they are until it is reopened
    from . import recon
    acct = con.execute("SELECT * FROM accounts WHERE id = ?", (st["account_id"],)).fetchone()
    ent = con.execute("SELECT * FROM entities WHERE id = ?", (st["entity_id"],)).fetchone()
    # A line explained without documents counts in the books of an account kept here (recon.movements, by its date).
    payments_book = recon.book_source(con, ent, acct) == "payments"
    # Also revisits transfers marked before the other account's statement arrived, to fill in the other side.
    for l in con.execute("""SELECT * FROM statement_lines WHERE statement_id = ? AND payment_id IS NULL AND undone_payment_id IS NULL
                            AND (status = 'unmatched' OR note LIKE '%not imported yet%')""", (statement_id,)).fetchall():
        desc = l["description"].upper()
        if BANK_CHARGE.search(desc) and l["amount"] < 0:
            note = "Bank charge"
        elif OWN_TRANSFER.search(desc):
            # The other side sits in another of this company's accounts on the same day, money moving the other way.
            other = con.execute(
                """SELECT l2.*, a.label, a.currency FROM statement_lines l2 JOIN statements s2 ON s2.id = l2.statement_id
                   JOIN accounts a ON a.id = s2.account_id
                   WHERE a.entity_id = ? AND s2.account_id != ? AND l2.txn_date = ? AND (l2.amount > 0) != ?""",
                (st["entity_id"], st["account_id"], l["txn_date"], l["amount"] > 0)).fetchall()
            other = next((o for o in other if OWN_TRANSFER.search(o["description"])), None)
            note = (f"Own-account transfer {'from' if l['amount'] > 0 else 'to'} {other['label']}"
                    f" ({other['currency']} {abs(other['amount']):,.2f})" if other
                    else "Own-account transfer (other account's statement not imported yet)")
        else:
            continue
        if payments_book and recon.book_month_locked(con, st["account_id"], l["txn_date"][:7]):
            continue  # it would enter the books of a signed-off month (or one carrying on from this): left to explain
        con.execute("UPDATE statement_lines SET status = 'no_docs', note = ? WHERE id = ?", (note, l["id"]))
        marked += 1
    return marked


FEE_DAYS = 3  # a fee line is dated within this many days of the line it was taken from
CHARGE_SHARE = 10  # a fee is under a tenth of the line it was taken from (ledger.CHARGE_SHARE, SQL's own check)


def _cents(n):
    return int(round(float(n) * 100))


def _by_bank_lines(bp, key, lines, fees, taken, others=()):
    """The statement lines of a document SQL posted to the bank in several lines (bp, from recon.bank_parts), or None:
    (a) lines named like the payee, going its way, adding up to its net movement on the bank (one net line, or a split
    transfer); else (b) its bank lines one for one, for a payment settled by one document only: the largest on a line
    named like the payee, each other one (the fee) on a line of the same amount and sign that looks like the bank's charge
    (BANK_CHARGE, or marked as a bank charge by classify: fees), within FEE_DAYS of it. A fee is a small line (under a
    CHARGE_SHARE-th of the largest, as SQL's own check has it): a line as large as that is money of its own, not a charge.
    When SQL posted the amount and the charge as one bank line (a payment of 3,000 and its charge of 5 as 3,005 out),
    (c) a line named like the payee and one bank charge line (BANK_CHARGE, or marked so) within FEE_DAYS that add up to
    it. Only one of these is ever taken, a fee line never on its own, and never a line named like another payment still
    to match (others: their match words), which is that payment's own line."""
    if not bp:
        return None
    from datetime import date as _d
    named = [l for l in lines if l["id"] not in taken and overlaps(key, words(l["description"]))]
    chosen = _combination([l for l in named if (l["amount"] > 0) == (bp["net"] > 0)], abs(bp["net"]))
    if chosen:
        return chosen
    fee_ids = {l["id"] for l in fees}
    # A fee is the bank's own charge line: marked so, or worded so, and not named like another payment still to match.
    pool = [l for l in list(lines) + list(fees) if l["id"] not in taken
            and (l["id"] in fee_ids or BANK_CHARGE.search(l["description"].upper()))
            and not any(overlaps(o, words(l["description"])) for o in others if o)]

    def days(a, b):
        return abs((_d.fromisoformat(a["txn_date"]) - _d.fromisoformat(b["txn_date"])).days)
    if len(bp["lines"]) > 1:
        if len(bp.get("docs") or []) != 1:
            return None  # lines merged from several documents are not an amount and its fee
        rest = sorted(bp["lines"], key=lambda x: -abs(x))
        main, rest = rest[0], rest[1:]
        if any(abs(_cents(f)) * CHARGE_SHARE >= abs(_cents(main)) for f in rest):
            return None  # a line that large isn't a charge
        for m in sorted((l for l in named if _cents(l["amount"]) == _cents(main)), key=lambda l: l["txn_date"]):
            pick = [m]
            for f in rest:
                used = {x["id"] for x in pick}
                near = [l for l in pool if l["id"] not in used and _cents(l["amount"]) == _cents(f) and days(l, m) <= FEE_DAYS]
                if not near:
                    break
                pick.append(min(near, key=lambda l: (days(l, m), l["line_no"])))
            else:
                return pick
        return None
    for m in sorted(named, key=lambda l: l["txn_date"]):
        rest = _cents(bp["net"]) - _cents(m["amount"])
        if not rest or abs(rest) >= abs(_cents(m["amount"])) or (m["amount"] > 0) != (bp["net"] > 0):
            continue
        near = [l for l in pool if l["id"] != m["id"] and _cents(l["amount"]) == rest and days(l, m) <= FEE_DAYS]
        if near:
            return [m, min(near, key=lambda l: (days(l, m), l["line_no"]))]
    return None


def _combination(cands, amount):
    """The smallest set of candidate lines adding up exactly to the amount, or None."""
    from itertools import combinations
    if cands and abs(round(sum(abs(l["amount"]) for l in cands), 2) - amount) < 0.005:
        return list(cands)  # all of them, e.g. RM50,000 sent as five RM10,000 transfers
    cands = cands[:12]  # keeps the search small; a payee rarely has more lines in one month
    for size in range(1, min(len(cands), 6) + 1):
        for combo in combinations(cands, size):
            if abs(round(sum(abs(l["amount"]) for l in combo), 2) - amount) < 0.005:
                return list(combo)
    return None


def shift(month, n):
    from .db import shift_month
    return shift_month(month, n)


# ---------- suggestions for lines still to explain (never applied by themselves) ----------

SUGGEST_MIN = 50  # of 100. Exact amount (40) + a date within 3 days of due (20) passes on its own, as does a close name
# with a date near; a name alone (40) or an exact amount alone (40) does not, so a coincidence is not suggested.
SUGGEST_MAX = 3


def _norm(s):
    return " ".join(sorted(re.findall(r"[A-Z]{3,}", (s or "").upper())))


def _name_score(p, line_desc):
    """0-1: how close the payee's name (or match words, or the payment's description) is to the bank's text."""
    from difflib import SequenceMatcher
    best, ld = 0.0, _norm(line_desc)
    lw = words(line_desc)
    for i, src in enumerate((p["payee_name"], p["match_words"], p["description"])):
        if not src:
            continue
        r = SequenceMatcher(None, _norm(src), ld).ratio()
        # a shared word counts as "matches" only from the payee's name or match words; a word in the payment's own
        # description (CLAUDE, say) is too common to say it is the same payee. The match words were chosen to pick
        # this payee out, so they rank above one shared word of a name (a word two consultants' names share).
        if i < 2 and words(src) and overlaps(words(src), lw):
            r = max(r, 1.0 if i == 1 else 0.9)
        best = max(best, r)
    return best if best >= 0.5 else 0.0


def suggest(con, entity_id, statement_id=None):
    """Up to SUGGEST_MAX open payments for each bank line still to explain (no payment; one undone by hand is
    included, but never offered the payment it was undone from) of the company, as {line id: [{payment_id,
    description, month, score (0-100), reason}]}, best first; a line with nothing plausible is left out. Same account
    and direction (money out for a debit), not yet covered by its bank lines (a split payment is offered for what is
    still open), a payroll month within the statement's month or the month before (as auto_match). Score out of 100:
    amount up to 40 (exact; an estimate within 50% scores less the further off; a line smaller than a firm amount,
    which may be one of several, 10), name up to 40, date up to 20 (3 days or less from the paid or due date, down to
    0 at 45 days). Reads only. With statement_id, only for the lines of that statement.
    A payment whose SQL receipt or payment posted to the bank in several lines (recon.bank_parts) is offered by those
    lines instead: while none is linked, for a line going its way equal to its net movement or to its largest line; once
    some are, only for a line equal to one still open (recon.open_lines: the fee left after the amount was linked),
    whatever its name. A fee line is never offered while the document's other line isn't linked."""
    from datetime import date as _d
    from . import recon
    out = {}
    for st in con.execute("""SELECT s.* FROM statements s JOIN accounts a ON a.id = s.account_id
                             WHERE a.entity_id = ? AND (? IS NULL OR s.id = ?) ORDER BY s.month DESC, s.id""",
                          (entity_id, statement_id, statement_id)).fetchall():
        lines = con.execute("""SELECT * FROM statement_lines WHERE statement_id = ? AND payment_id IS NULL
                               AND status = 'unmatched' ORDER BY line_no""", (st["id"],)).fetchall()
        if not lines:
            continue
        # A payment paid in several lines (Maybank splits large transfers) stays open for the amount its linked lines
        # don't cover yet; one fully covered, or with no amount to compare, is not offered.
        pays = con.execute(
            f"""SELECT p.*, py.match_words, py.name AS payee_name,
                      (SELECT SUM(ABS(s.amount)) FROM {recon.db.line_links(con)} s WHERE s.payment_id = p.id) AS linked
               FROM payments p LEFT JOIN payees py ON py.id = p.payee_id
               WHERE p.account_id = ? AND p.month BETWEEN ? AND ?""",
            (st["account_id"], shift(st["month"], -1), st["month"])).fetchall()
        bank = recon.bank_parts(con, entity_id, [p["id"] for p in pays])
        on_stmt = recon._linked_amounts(con, bank)
        opens = {pid: recon.open_lines(bp, on_stmt.get(pid, [])) for pid, bp in bank.items()}
        pays = [p for p in pays if (opens[p["id"]] if p["id"] in bank
                                    else not p["linked"] or (p["amount"] and p["linked"] < p["amount"] - 0.005))]
        for l in lines:
            amt, found = abs(l["amount"]), []
            for p in pays:
                bp = bank.get(p["id"])
                if p["id"] == l["undone_payment_id"] or (not bp and (l["amount"] < 0) != (p["direction"] == "out")):
                    continue  # the payment a person just unlinked from this line is not offered back
                parts, notes = 0.0, []
                if bp:
                    cl = _cents(l["amount"])
                    if on_stmt.get(p["id"]):  # some of its lines are linked: only one still open, the fee among them
                        if not any(_cents(x) == cl for x in opens[p["id"]]):
                            continue
                        name = 0.0
                        parts += 40
                        notes.append(f"Same as the bank line still open on {', '.join(bp['docs'])}")
                    else:
                        if (l["amount"] > 0) != (bp["net"] > 0):
                            continue  # a fee line on its own is never offered
                        name = _name_score(p, l["description"])
                        if cl == _cents(bp["net"]):
                            parts += 40
                            notes.append("Same as what reached the bank (after the bank's charge)" if len(bp["lines"]) > 1 else "Same amount")
                        elif cl == _cents(max(bp["lines"], key=abs)):
                            parts += 40
                            notes.append("Same amount")
                    target = None
                else:
                    name = _name_score(p, l["description"])
                    if p["linked"] and name < 0.9:
                        continue  # the rest of a split payment is a round figure (10,000) too common to go on without the name
                    target = p["amount"] - (p["linked"] or 0) if p["amount"] else None  # what is still open
                if target:
                    off = abs(amt - target) / target
                    if off < 0.00005 or abs(amt - target) < 0.005:
                        parts += 40
                        notes.append("Same as the amount still open" if p["linked"] else "Same amount")
                    elif p["amount_is_estimate"] and not p["linked"] and off <= 0.5:
                        parts += 40 * (1 - off)
                        notes.append(f"Amount {off * 100:.0f}% off")
                    elif amt < target and name >= 0.9:  # one of several lines only counts for a strong name
                        parts += 10
                        notes.append("Part of the amount")
                if name:
                    parts += 40 * name
                    notes.append("name close" if name < 0.9 else "name matches")
                try:
                    gap = abs((_d.fromisoformat(l["txn_date"]) - _d.fromisoformat(p["paid_date"] or p["due_date"])).days)
                except (TypeError, ValueError):
                    gap = None
                if gap is not None and gap <= 45:
                    parts += 20 * (1 if gap <= 3 else (45 - gap) / 42)
                    notes.append("same day as due" if gap == 0 else f"{gap} day{'s' if gap > 1 else ''} from due")
                score = round(parts)
                if score >= SUGGEST_MIN:
                    shown = [n for n in notes if n.startswith(("Same", "Amount", "Part"))]
                    reason = ", ".join(shown + [n for n in notes if n not in shown])
                    if name and p["payee_name"]:  # the payment's own description is shown beside the reason
                        payee = p["payee_name"] if len(p["payee_name"]) <= 30 else p["payee_name"][:29] + "..."
                        reason = reason.replace("name close", f"name close: {payee}").replace("name matches", f"name matches: {payee}")
                    found.append({"payment_id": p["id"], "description": p["description"], "month": p["month"],
                                  "score": score, "reason": reason[:1].upper() + reason[1:]})
            if found:
                out[l["id"]] = sorted(found, key=lambda f: -f["score"])[:SUGGEST_MAX]
    return out
