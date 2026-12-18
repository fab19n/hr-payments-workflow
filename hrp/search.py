"""Search (slice 10): one read-only route over the records, for the Ctrl K palette (static/js/core/search.js).

search(con, q, entity_id, month) is what GET /api/search answers. It is a GET, so app.con() has made the connection
query_only: it writes nothing, arms nothing and raises no event. The query is never stored, and the console's request
line for /api/search is written without it (app._QuietSearch).

What is searched, kind by kind, in the order the palette groups them (KINDS):
  - Payments: description, payee name, payment type, our voucher no. (vouchers.py), SQL's PV no. (sql_ref), bank and
    e-Invoice references, amount. Never the
    notes (free text that can hold an IC or bank number).
  - (Requests and Staff come with slices 11 and 12: their kinds go in KINDS here, in that place.)
  - Bank lines: description, date, amount, the account's label. Never the account number.
  - SQL documents: doc no., description, payee, code, cheque no., amount, of companies Kept in SQL Account; entries
    replaced by a later edit in SQL left out.
  - Documents: the file name, of documents filed on a payment or a checklist item and still in use (not removed or
    replaced). Payslips, payroll summaries and bank statements are left out, and so is every document of a pay or zakat
    payment: its file name is never matched or shown.
  - Checklist items: title and detail, never the note.
  - Recurring: name and description only; the sub line is the type and schedule, never an amount, bank details or a
    reference.
  - Setup records: the record's name, code or key (masters), accounts by label and bank (the number shown as its last 4
    digits only), customers and suppliers by name, short name and SQL code (never TIN or BRN), checklist items and
    reminders by the title of their current wording.

Every word typed must match (AND), anywhere in the kind's fields, as LIKE '%word%' with % _ and \\ taken literally. A word
that is an amount (1163.2, 1163.20, 1,163.20, and RM 1163.20 or RM1,163.20: a leading RM, MYR or USD is left out) also matches the amount (a payment with no amount yet has none to match). Case is
ignored for every letter, accented and non-Latin ones too (ulower, registered on the connection, folds both sides).

Scope: the company (entity_id, or all) and the month (YYYY-MM, or all). A company that isn't in the records, or a month
that isn't one, searches nothing and says so (scope.unknown): it never widens to every company or month. Rows with no
month (Recurring, Setup) are in every month; global Setup kinds and customers or suppliers of every company are in every company. Stopped companies'
records are left out (the stopped company's own Setup record is still found, marked Stopped); deleted records are gone
from their tables and are never found.

Privacy: a payment that is a person's pay or zakat (budget.is_pay_payment, budget.is_zakat_payment), and a bank line or
SQL entry linked to one (or an entry of the same voucher edited in SQL, whatever its status: not linked yet, ignored, deleted in SQL), shows no amount and
is never found by an amount word; it is still found by its other fields. No IC number, account number, tax or
registration number, medical detail or leave type is matched or shown.

Per kind 201 rows are kept (found is exact up to 200, more says there are others), ranked here and the first 12 returned; rows
dropped for privacy are not kept, and the next ones are read in their place (_read_kept): an exact code first (PV no., doc no., bank reference, a Setup code), then a title that starts with what was
typed, a title word that starts with the first word, a title that holds it, any other field; ties go to the month on
show, then newer months, then the newer record. Stopped, ignored, deleted-in-SQL rows always come last.

Each row: {kind, id, title, sub, chip, tone, glyph, entity_id, entity, month, private, go}. go has the shape of a Next up
row's (nextup._row), so the palette opens it with goTo; a Setup record's go is {view: 'setup', sub: kind, id}.
"""
import re
from datetime import date

from . import auditread, budget, db, rulebook, vouchers

FOUND_MAX = 200     # found is exact up to this
SHOW = 12           # rows given per kind
MAX_CHARS, MAX_WORDS = 100, 8
AMOUNT_RE = re.compile(r"^(\d{1,3}(,\d{3})+|\d+)(\.\d{0,2})?$")
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
LEFT_OUT_DOCS = ("payslip", "payroll", "statement")  # never searched: pay and statements
CURRENCY_RE = re.compile(r"^(RM|MYR|USD)(.*)$", re.IGNORECASE)


# ---------- the words typed ----------

def _amount_words(ws):
    """An amount typed the way the app shows it: a leading RM, MYR or USD is left out before an amount, joined to it (RM2,500.00)
    or as a word of its own (RM 2500), so it finds the amount as 2500 does (review R59); the thousands commas are already
    left out when an amount word is compared with an amount (_match). A currency word not before an amount (RM alone, USD
    account) is kept as typed."""
    out = []
    for i, w in enumerate(ws):
        m = CURRENCY_RE.match(w)
        if m and m.group(2) and AMOUNT_RE.match(m.group(2)):
            out.append(m.group(2))
        elif m and not m.group(2) and i + 1 < len(ws) and AMOUNT_RE.match(ws[i + 1]):
            continue
        else:
            out.append(w)
    return out


def words_of(q):
    """The query as searched: trimmed, cut to 100 characters and 8 words (cut, never refused), a currency before an amount
    left out (_amount_words). (text, [words])."""
    ws = _amount_words(str(q or "").strip()[:MAX_CHARS].split()[:MAX_WORDS])
    return " ".join(ws), ws


def ulower(s):
    """Lower case for every letter (SQLite's own LOWER and LIKE fold ASCII letters only), the one folding both sides use: the SQL
    here (registered on the connection by search()) and the Python that ranks and drops rows (_text_has, _tier)."""
    return s.lower() if isinstance(s, str) else s


def _fold(expr, text):
    """(sql, argument) for comparing expr with text in any case: SQLite's own LOWER for plain ASCII text (it folds ASCII only, and
    costs no call into Python for each row), ulower for text with any other letter."""
    return (f"LOWER({expr})", text.lower()) if text.isascii() else (f"ulower({expr})", ulower(text))


def _like(w):
    return "%" + ulower(w).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _hay(*cols):
    return "(" + " || ' ' || ".join(f"COALESCE({c}, '')" for c in cols) + ")"


def _match(hay, words, amount=None):
    """SQL that every word matches the fields (hay), or for an amount word the amount; and its arguments."""
    parts, args = [], []
    for w in words:
        # LIKE folds ASCII letters itself; a word with any other letter compares both sides lower-cased by ulower
        cond, a = f"{hay if w.isascii() else 'ulower(' + hay + ')'} LIKE ? ESCAPE '\\'", [_like(w)]
        if amount and AMOUNT_RE.match(w):
            # a payment with no amount yet (NULL) has no figure to match: printf('%.2f', NULL) would read 0.00
            cond = f"({cond} OR ({amount} IS NOT NULL AND printf('%.2f', ABS({amount})) LIKE ? ESCAPE '\\'))"
            a.append(_like(w.replace(",", "")))
        parts.append(cond)
        args += a
    return (" AND ".join(parts) or "1"), args


def _text_has(texts, words):
    """Whether every word is in the texts themselves (not only in an amount): a private row found only by its amount is
    dropped."""
    t = " ".join(str(x or "") for x in texts).lower()
    return all(w.lower() in t for w in words)


def _in(ids):
    return "(" + ",".join(str(int(i)) for i in ids) + ")" if ids else "(NULL)"


def _read_kept(sc, sql, args, keep):
    """The rows of sql (ordered, no LIMIT) that keep(row) makes a result of (None: dropped, a pay or zakat record found only by
    its amount, or a pay payment's document), read in one pass down the ordered rows until FOUND_MAX + 1 are kept or none are
    left: so rows dropped never hide others further down, and found and more count only what is kept. One pass, not a batch
    at a time with LIMIT and OFFSET: that sorted every row again for each batch, which a company with thousands of pay
    payments matched only by their amount felt on every key. (rows, more)."""
    out = []
    cur = sc.con.execute(sql, args)
    try:
        for row in cur:
            r = keep(row)
            if r is not None:
                out.append(r)
                if len(out) > FOUND_MAX:
                    break
    finally:
        cur.close()
    return out[:FOUND_MAX], len(out) > FOUND_MAX


# ---------- the scope ----------

class Scope:
    def __init__(self, con, entity_id, month, today):
        self.con, self.today = con, today
        self.all_ents = {e["id"]: e for e in con.execute("SELECT * FROM entities ORDER BY sort, id")}
        self.live = {i: e for i, e in self.all_ents.items() if e["active"] is None or int(e["active"])}
        # A company or month asked for that isn't in the records (an old saved search, a company since deleted, a month
        # that isn't one) searches nothing and says so (unknown), never every company or every month (review R26).
        self.unknown = None
        eid = None
        if entity_id not in (None, "", "all"):
            try:
                eid = int(entity_id)
            except (TypeError, ValueError):
                eid = None
            if eid not in self.all_ents:
                eid, self.unknown = None, "That company isn't in the records. Reload the page, or search all companies."
        self.entity_id = eid
        self.month = None
        if month not in (None, "", "all"):
            if isinstance(month, str) and MONTH_RE.match(month):
                self.month = month
            elif not self.unknown:
                self.unknown = "That month isn't a month (months are written like 2026-10). Search all months instead."
        self.ids = [] if self.unknown else [self.entity_id] if self.entity_id in self.live else [] if self.entity_id else list(self.live)
        self.sql_ids = [i for i in self.ids if int(self.live[i]["uses_sql"] or 0)]
        self.R = rulebook.get(con)
        self.sql_private = {}  # company id -> its SQL entries private through their voucher (_sql_private)

    def label(self):
        if self.unknown:
            return "nothing: the company or month asked for isn't in the records"
        who = self.all_ents[self.entity_id]["code"] if self.entity_id else "all companies"
        return f"{who} · {db.month_label(self.month) if self.month else 'all months'}"

    def code(self, eid):
        e = self.all_ents.get(eid)
        return e["code"] if e else None


def _row(kind, rid, title, sub, glyph, eid, sc, month=None, chip=None, tone=None, private=False, go=None, codes=(),
         last=False):
    return {"kind": kind, "id": rid, "title": title or "", "sub": sub or "", "chip": chip, "tone": tone, "glyph": glyph,
            "entity_id": eid, "entity": sc.code(eid) if eid else None, "month": month, "private": bool(private),
            "go": go, "_codes": codes, "_last": last}


def _private_payment(sc, p):
    return budget.is_pay_payment(sc.con, sc.R, p) or budget.is_zakat_payment(sc.con, p)


def _money(n, currency):
    return db.money(abs(n), currency or "MYR") if n is not None else None


# ---------- the kinds ----------

def k_payments(sc, words, q):
    if not sc.ids:
        return [], False
    # Our voucher no. (vouchers.py, update 50) is matched by a word that isn't an amount (PV2612-004, 2612-004), never by one
    # that is (an amount word like 31 or 0 would find every number holding those digits); an exact SQL, bank or e-Invoice code
    # ranks above an exact number of ours, as SQL's own numbers look the same.
    ours = vouchers.ready(sc.con)
    base = ("p.description", "pe.name", "pt.label", "p.sql_ref", "p.bank_ref", "p.einvoice_ref")
    hay, hay_ours = _hay(*base), _hay(*base, "vn.voucher_no") if ours else _hay(*base)
    where, args = [], []
    for w in words:
        cond, a = _match(hay if AMOUNT_RE.match(w) else hay_ours, [w], "p.amount")
        where.append(cond)
        args += a
    where = " AND ".join(where) or "1"
    mon = "AND p.month = ?" if sc.month else ""
    exact = [_fold(f"TRIM(COALESCE(p.{col}, ''))", q.strip()) for col in ("sql_ref", "bank_ref", "einvoice_ref")]  # an exact code ranks first
    own = _fold("TRIM(COALESCE(vn.voucher_no, ''))", q.strip()) if ours else None

    def keep(p):
        private = _private_payment(sc, p)
        label = p["type_label"] or sc.R.label(p["category"])
        texts = [p["description"], p["payee_name"], label, p["sql_ref"], p["bank_ref"], p["einvoice_ref"]]
        if private and not all(_text_has(texts if AMOUNT_RE.match(w) else texts + [p["voucher_no"]], [w]) for w in words):
            return None
        sub = label if private or p["amount"] is None else " · ".join(x for x in [_money(p["amount"], p["currency"]), p["sql_ref"]] if x)
        r = _row("payment", p["id"], p["description"], sub, "payment", p["entity_id"], sc, p["month"], private=private,
                 go={"view": "entity", "entity_id": p["entity_id"], "month": p["month"], "payment_id": p["id"]},
                 codes=(p["sql_ref"], p["bank_ref"], p["einvoice_ref"]))
        r["_ours"] = p["voucher_no"]
        r["_rec"] = p
        return r
    join = "LEFT JOIN voucher_numbers vn ON vn.payment_id = p.id AND vn.cancelled_at IS NULL" if ours else ""
    return _read_kept(sc, f"""SELECT p.*, pe.name AS payee_name, pt.label AS type_label, {"vn.voucher_no" if ours else "NULL"} AS voucher_no
            FROM payments p LEFT JOIN payees pe ON pe.id = p.payee_id LEFT JOIN payment_types pt ON pt.key = p.category {join}
            WHERE p.entity_id IN {_in(sc.ids)} {mon} AND {where}
            ORDER BY ({" OR ".join(e + " = ?" for e, _ in exact)}) DESC{f", ({own[0]} = ?) DESC" if own else ""}, p.month DESC, p.id DESC""",
                      ([sc.month] if sc.month else []) + args + [a for _, a in exact] + ([own[1]] if own else []), keep)


def chip_payment(sc, r):
    p, e = r["_rec"], sc.all_ents[r["entity_id"]]
    if p["paid_date"]:
        status, missing = db.payment_status(sc.con, p, e["uses_sql"])
        word = db.status_word(p, status)
        if status == "paid" and missing:
            return f"{word}, docs missing", "warn"
        return word, "ok" if status == "complete" else "warn"
    not_paid = "Not received" if p["direction"] == "in" else "Not paid"
    if db.before_tracking(e, p["month"]) or db.closed_at(sc.con, e["id"], p["month"]):
        return not_paid, "muted"
    today = sc.today.isoformat()
    if p["due_date"] < today:
        return f"Overdue {db.short_day(p['due_date'])}", "bad"
    if p["due_date"] == today:
        return "Today", "warn"
    return f"Due {db.short_day(p['due_date'])}", "muted"


def _line_payments(sc, line_id):
    return [x[0] for x in sc.con.execute(f"SELECT payment_id FROM {db.line_links(sc.con)} WHERE line_id = ?", (line_id,))]


def _any_private(sc, pids):
    for pid in pids:
        p = pid and sc.con.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
        if p and _private_payment(sc, p):
            return True
    return False


def k_bank(sc, words, q):
    if not sc.ids:
        return [], False
    where, args = _match(_hay("l.description", "l.txn_date", "a.label"), words, "l.amount")
    mon = "AND s.month = ?" if sc.month else ""

    def keep(l):
        pids = _line_payments(sc, l["id"])
        private = _any_private(sc, pids)
        if private and not _text_has([l["description"], l["txn_date"], l["account_label"]], words):
            return None
        amt = None if private else ("+" if l["amount"] > 0 else "") + _money(l["amount"], l["currency"])
        chip, tone = (("To explain", "warn") if l["status"] == "unmatched" else ("Linked", "ok") if pids
                      else ("Explained", "muted"))
        go = {"view": "bank", "entity_id": l["entity_id"], "month": l["month"], "account_id": l["account_id"]}
        if l["status"] == "unmatched":
            go["filter"] = "to_explain"
        return _row("bank_line", l["id"], l["description"], " · ".join(x for x in [l["account_label"], db.short_day(l["txn_date"]), amt] if x),
                    "bank", l["entity_id"], sc, l["month"], chip, tone, private, go)
    return _read_kept(sc, f"""SELECT l.id, l.txn_date, l.description, l.amount, l.status, l.payment_id, s.month, s.account_id,
                   a.label AS account_label, a.entity_id, a.currency
            FROM statement_lines l JOIN statements s ON s.id = l.statement_id JOIN accounts a ON a.id = s.account_id
            WHERE a.entity_id IN {_in(sc.ids)} {mon} AND {where}
            ORDER BY s.month DESC, l.txn_date DESC, l.id DESC""", ([sc.month] if sc.month else []) + args, keep)


def k_sql(sc, words, q):
    if not sc.sql_ids:
        return [], False
    where, args = _match(_hay("s.doc_no", "s.description", "s.payee", "s.code", "s.cheque_no"), words, "s.amount")
    # 'this month' is the document's own month, or the month of the payment it is linked to
    mon = "AND (substr(s.doc_date, 1, 7) = ? OR p.month = ?)" if sc.month else ""
    exact, code = _fold("TRIM(s.doc_no)", q.strip())

    def keep(s):
        # pay or zakat: linked to such a payment, or an entry of a voucher whose linked entry is (an edit in SQL fetched
        # again comes in as a new entry, not linked yet: its amount is still that person's pay)
        private = _any_private(sc, [s["payment_id"]]) or s["id"] in _sql_private(sc, s["entity_id"])
        if private and not _text_has([s["doc_no"], s["description"], s["payee"], s["code"], s["cheque_no"]], words):
            return None
        month = s["pay_month"] or s["task_month"] or s["doc_date"][:7]
        if s["payment_id"]:
            go = {"view": "entity", "entity_id": s["entity_id"], "month": s["pay_month"], "payment_id": s["payment_id"]}
        elif s["task_id"]:
            go = {"view": "entity", "entity_id": s["entity_id"], "month": s["task_month"], "task_id": s["task_id"]}
        else:
            go = {"view": "sql", "entity_id": s["entity_id"], "month": s["doc_date"][:7]}
        if s["deleted_in_sql"]:
            chip, tone = "Deleted in SQL", "bad"
        elif s["status"] == "ignored":
            chip, tone = "Ignored", "muted"
        elif s["payment_id"] or s["task_id"]:
            chip, tone = "Linked", "ok"
        else:
            chip, tone = "Not linked", "warn"
        what = s["description"] or s["payee"]
        return _row("sql", s["id"], s["doc_no"], " · ".join(x for x in [what, None if private else _money(s["amount"], "MYR")] if x),
                    "database", s["entity_id"], sc, month, chip, tone, private, go, codes=(s["doc_no"],),
                    last=bool(s["deleted_in_sql"]) or s["status"] == "ignored")
    return _read_kept(sc, f"""SELECT s.id, s.entity_id, s.doc_no, s.doc_date, s.description, s.payee, s.code, s.cheque_no, s.amount, s.status,
                   s.payment_id, s.task_id, s.deleted_in_sql, p.month AS pay_month, t.month AS task_month, t.title AS task_title
            FROM sql_entries s LEFT JOIN payments p ON p.id = s.payment_id LEFT JOIN tasks t ON t.id = s.task_id
            WHERE s.entity_id IN {_in(sc.sql_ids)} AND s.status <> 'superseded' {mon} AND {where}
            ORDER BY ({exact} = ?) DESC, s.doc_date DESC, s.id DESC""",
                      ([sc.month, sc.month] if sc.month else []) + args + [code], keep)


def _sql_private(sc, eid):
    """The SQL entries of a company that are a person's pay or zakat through their voucher: every entry that is not replaced,
    whatever its status (a new version not linked yet, ignored, deleted in SQL), of a doc no. and doc type any entry of which
    is linked to a pay or zakat payment. SQL keeps one voucher under one doc no., so an edit fetched again is the same
    voucher, and its new figure is still that person's pay. Worked out once per search and company."""
    memo = sc.sql_private
    if eid not in memo:
        groups, linked = {}, {}
        for r in sc.con.execute("""SELECT id, doc_no, doc_type, payment_id, status FROM sql_entries
                                   WHERE entity_id = ? AND TRIM(COALESCE(doc_no, '')) <> ''""", (eid,)):
            g = groups.setdefault((r["doc_no"].strip().upper(), r["doc_type"] or ""), [False, []])
            if r["payment_id"]:
                if r["payment_id"] not in linked:
                    linked[r["payment_id"]] = _any_private(sc, [r["payment_id"]])
                g[0] = g[0] or linked[r["payment_id"]]
            if r["status"] != "superseded":
                g[1].append(r["id"])
        memo[eid] = {i for pay, ids in groups.values() if pay for i in ids}
    return memo[eid]


def chips_sql(sc, shown):
    """Changed in SQL: a linked entry a later edit in SQL replaced (sqlimport.changed_linked), for the rows shown only."""
    from . import sqlimport
    for eid in {r["entity_id"] for r in shown if r["chip"] == "Linked"}:
        old = {x["old"]["id"] for x in sqlimport.changed_linked(sc.con, eid)}
        for r in shown:
            if r["entity_id"] == eid and r["id"] in old and r["chip"] == "Linked":
                r["chip"], r["tone"] = "Changed in SQL", "warn"


def k_documents(sc, words, q):
    if not sc.ids:
        return [], False
    where, args = _match("COALESCE(d.original_name, '')", words)
    mon = "AND d.month = ?" if sc.month else ""

    def keep(d):
        if d["payment_id"]:
            if _any_private(sc, [d["payment_id"]]):
                return None  # a document of a pay or zakat payment: its file name is never matched or shown
            sub, go = f"Uploaded to {d['pay_desc']}", {"view": "entity", "entity_id": d["entity_id"], "month": d["pay_month"], "payment_id": d["payment_id"]}
        else:
            sub, go = f"Filed on {d['task_title']}", {"view": "entity", "entity_id": d["entity_id"], "month": d["task_month"], "task_id": d["task_id"]}
        return _row("document", d["id"], d["original_name"], f"{sc.R.doc_types.get(d['doc_type'], d['doc_type']).split(' (')[0]} · {sub}",
                    "document", d["entity_id"], sc, d["month"], go=go)
    return _read_kept(sc, f"""SELECT d.id, d.entity_id, d.month, d.doc_type, d.original_name, d.payment_id, d.task_id,
                   p.description AS pay_desc, p.month AS pay_month, t.title AS task_title, t.month AS task_month
            FROM documents d LEFT JOIN payments p ON p.id = d.payment_id LEFT JOIN tasks t ON t.id = d.task_id
            WHERE d.entity_id IN {_in(sc.ids)} {mon} AND d.removed_at IS NULL AND d.replaced_by IS NULL
              AND (p.id IS NOT NULL OR t.id IS NOT NULL) AND d.doc_type NOT IN {tuple(LEFT_OUT_DOCS)} AND {where}
            ORDER BY d.month DESC, d.id DESC""", ([sc.month] if sc.month else []) + args, keep)


def k_tasks(sc, words, q):
    if not sc.ids:
        return [], False
    where, args = _match(_hay("t.title", "t.detail"), words)
    mon = "AND t.month = ?" if sc.month else ""
    rows = sc.con.execute(
        f"""SELECT t.* FROM tasks t WHERE t.entity_id IN {_in(sc.ids)} {mon} AND {where}
            ORDER BY t.month DESC, t.id DESC LIMIT {FOUND_MAX + 1}""", ([sc.month] if sc.month else []) + args).fetchall()
    out = []
    for t in rows[:FOUND_MAX]:
        r = _row("task", t["id"], t["title"], "Monthly checklist", "checklist", t["entity_id"], sc, t["month"],
                 go={"view": "entity", "entity_id": t["entity_id"], "month": t["month"], "task_id": t["id"]})
        r["_rec"] = t
        out.append(r)
    return out, len(rows) > FOUND_MAX


def chip_task(sc, r):
    t, e = r["_rec"], sc.all_ents[r["entity_id"]]
    if db.task_status(sc.con, e, t)["done"]:
        return "Complete", "ok"
    if db.before_tracking(e, t["month"]) or db.closed_at(sc.con, e["id"], t["month"]):
        return None, None
    today = sc.today.isoformat()
    if t["due_date"] < today:
        return f"Overdue {db.short_day(t['due_date'])}", "bad"
    return (f"Due {db.short_day(t['due_date'])}", "warn" if t["due_date"] == today else "muted")


def k_payees(sc, words, q):
    if not sc.ids:
        return [], False
    where, args = _match(_hay("name", "desc_template"), words)
    rows = sc.con.execute(
        f"""SELECT id, entity_id, name, category, month_offset, due_day, active FROM payees
            WHERE entity_id IN {_in(sc.ids)} AND {where} ORDER BY id DESC LIMIT {FOUND_MAX + 1}""", args).fetchall()
    out = []
    for p in rows[:FOUND_MAX]:
        stopped = not int(p["active"] if p["active"] is not None else 1)
        sub = f"{sc.R.label(p['category'])} · {'Next month' if p['month_offset'] else 'Same month'}, day {p['due_day']}"
        out.append(_row("payee", p["id"], p["name"], sub, "recurring", p["entity_id"], sc, None, "Stopped" if stopped else None,
                        "muted" if stopped else None, go={"view": "payees", "entity_id": p["entity_id"]}, last=stopped))
    return out, len(rows) > FOUND_MAX


# Setup records: (kind, table, words, code fields, per company, what it is called, glyph, SQL companies only)
SETUP = [
    ("entities", "entities", ("name", "code", "short_name"), ("code",), False, "Company", "company", False),
    ("accounts", "accounts", ("label", "bank"), (), True, "Bank account", "bank", False),
    ("gl_accounts", "gl_accounts", ("code", "name"), ("code",), True, "GL account", "trail", False),
    ("statutory_accounts", "statutory_accounts", ("label", "payable_code"), ("payable_code",), True, "Statutory account", "statutory", False),
    ("parties", "parties", ("name", "short_name", "sql_code"), ("sql_code",), True, "Customer or supplier", "users", False),
    ("payment_types", "payment_types", ("label", "key"), ("key",), False, "Payment type", "payment", False),
    ("doc_types", "doc_types", ("label", "key"), ("key",), False, "Document type", "document", False),
    ("guess_words", "guess_words", ("label",), (), False, "Payment type from SQL vouchers", "database", True),
    ("hint_words", "hint_words", ("label",), (), False, "Salary words for SQL matching", "search", True),
    ("filing_words", "filing_words", ("label",), (), False, "SQL documents on the checklist", "filter", True),
]
PARTY_WORD = {"customer": "Customer", "supplier": "Supplier", "related": "Related company", "statutory": "Statutory body"}


def _has_table(con, name):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def k_setup(sc, words, q):
    con, out, more = sc.con, [], False
    open_sql = (sc.sql_ids or [i for i, e in sc.live.items() if int(e["uses_sql"] or 0)] or [None])[0]
    for kind, table, fields, codes, per_entity, what, glyph, sql_only in SETUP:
        if not _has_table(con, table) or (sql_only and not sc.sql_ids):
            continue
        where, args = _match(_hay(*fields), words)
        if kind == "entities":
            scope = ""  # global; a stopped company's own record is still found
        elif kind == "parties":
            scope = f"AND (entity_id IS NULL OR entity_id IN {_in(sc.ids)})"
        elif per_entity:
            scope = f"AND entity_id IN {_in(sc.ids)}"
        else:
            scope = ""
        rows = con.execute(f"SELECT * FROM {table} WHERE {where} {scope} ORDER BY id DESC LIMIT {FOUND_MAX + 1}", args).fetchall()
        more = more or len(rows) > FOUND_MAX
        for x in rows[:FOUND_MAX]:
            keys = x.keys()
            stopped = "active" in keys and x["active"] is not None and not int(x["active"])
            if kind == "entities":
                title, sub, eid = x["name"], f"{what} · {x['code']}", None
                go_e = None
            elif kind == "accounts":
                last4 = re.sub(r"\s", "", str(x["number"] or ""))[-4:]
                title = x["label"]
                sub = " · ".join(s for s in [what, x["bank"], f"···· {last4}" if last4 else None] if s)
                eid = go_e = x["entity_id"]
            elif kind == "gl_accounts":
                title, sub, eid = f"{x['code']} {x['name']}", what, x["entity_id"]
                go_e = eid
            elif kind == "statutory_accounts":
                title, sub, eid = x["label"], f"{what} · {x['payable_code']}", x["entity_id"]
                go_e = eid
            elif kind == "parties":
                title = x["name"]
                sub = " · ".join(s for s in [PARTY_WORD.get(x["kind"], what), x["sql_code"]] if s)
                eid = go_e = x["entity_id"]
            else:
                title, sub, eid = x["label"], what, None
                go_e = open_sql if sql_only else None
            go = {"view": "setup", "sub": kind, "id": x["id"], "entity_id": go_e}
            out.append(_row("setup", f"{kind}:{x['id']}", title, sub, glyph, eid, sc, None, "Stopped" if stopped else None,
                            "muted" if stopped else None, go=go, codes=tuple(x[c] for c in codes), last=stopped))
    # Setup's checklist items and reminders, by the title of their current wording; they open their section
    if _has_table(con, "checklist_terms"):
        where, args = _match("COALESCE(tm.title, '')", words)
        rows = con.execute(
            f"""SELECT i.id, i.entity_id, i.code, tm.title, tm.in_use FROM checklist_items i
                JOIN checklist_terms tm ON tm.id = (SELECT id FROM checklist_terms WHERE item_id = i.id ORDER BY from_month DESC, id DESC LIMIT 1)
                WHERE i.entity_id IN {_in(sc.ids)} AND {where} ORDER BY i.id DESC LIMIT {FOUND_MAX + 1}""", args).fetchall()
        more = more or len(rows) > FOUND_MAX
        for x in rows[:FOUND_MAX]:
            stopped = not int(x["in_use"])
            out.append(_row("setup", f"checklist:{x['id']}", x["title"], "Monthly checklist item", "checklist", x["entity_id"], sc, None,
                            "Stopped" if stopped else None, "muted" if stopped else None,
                            go={"view": "setup", "sub": "checklist", "id": None, "entity_id": x["entity_id"]}, codes=(x["code"],), last=stopped))
    if _has_table(con, "people_task_terms"):
        where, args = _match("COALESCE(tm.title, '')", words)
        rows = con.execute(
            f"""SELECT k.id, k.key, tm.title, tm.in_use FROM people_tasks k
                JOIN people_task_terms tm ON tm.id = (SELECT id FROM people_task_terms WHERE people_task_id = k.id ORDER BY from_month DESC, id DESC LIMIT 1)
                WHERE {where} ORDER BY k.id DESC LIMIT {FOUND_MAX + 1}""", args).fetchall()
        more = more or len(rows) > FOUND_MAX
        for x in rows[:FOUND_MAX]:
            stopped = not int(x["in_use"])
            out.append(_row("setup", f"reminders:{x['id']}", x["title"], "Joiner and leaver reminder", "person", None, sc, None,
                            "Stopped" if stopped else None, "muted" if stopped else None,
                            go={"view": "setup", "sub": "reminders", "id": None, "entity_id": None}, last=stopped))
    return out, more


# The kinds, in the order the palette groups them. Slices 11 and 12 add Requests and Staff after Payments.
KINDS = [
    {"kind": "payment", "label": "Payments", "rows": k_payments, "chip": chip_payment},
    # {"kind": "request", "label": "Requests", ...}  slice 11
    # {"kind": "staff", "label": "Staff", ...}       slice 12
    {"kind": "bank_line", "label": "Bank lines", "rows": k_bank},
    {"kind": "sql", "label": "SQL documents", "rows": k_sql, "chips": chips_sql},
    {"kind": "document", "label": "Documents", "rows": k_documents},
    {"kind": "task", "label": "Checklist items", "rows": k_tasks, "chip": chip_task},
    {"kind": "payee", "label": "Recurring", "rows": k_payees},
    {"kind": "setup", "label": "Setup records", "rows": k_setup},
]


# ---------- ranking ----------

_WORD_SPLIT = re.compile(r"[\s\-·,/()'\"]+")


def _tier(r, ql, first):
    t = (r["title"] or "").lower()
    if any(c and str(c).strip().lower() == ql for c in r["_codes"]):
        return 0
    if r.get("_ours") and r["_ours"].lower() == ql:  # our voucher no., after SQL's own code that looks the same
        return 0.5
    if t.startswith(ql):
        return 1
    if first and any(w.startswith(first) for w in _WORD_SPLIT.split(t) if w):
        return 2
    if ql in t:
        return 3
    return 4


def rank(rows, q, words, month):
    """Best first: exact code, title starts with the query, a title word starts with the first word, the title holds the
    query, any other field; then the month on show, newer months, newer records. Stopped, ignored and deleted rows last."""
    ql, first = q.lower(), (words[0].lower() if words else "")
    rows = sorted(rows, key=lambda r: r["id"] if isinstance(r["id"], int) else int(str(r["id"]).rpartition(":")[2] or 0), reverse=True)
    rows = sorted(rows, key=lambda r: r["month"] or "", reverse=True)
    return sorted(rows, key=lambda r: (r["_last"], _tier(r, ql, first), 0 if month and r["month"] == month else 1))


# ---------- the Actions' numbers ----------

def actions(sc):
    """What the palette's actions say: the lines still to explain on the page the action opens (the newest month in scope,
    in the first company that has any, as its Bank page shows them), how many more wait elsewhere in scope, and the last
    backup made."""
    mon = "AND s.month = ?" if sc.month else ""
    base = f"""FROM statement_lines l JOIN statements s ON s.id = l.statement_id JOIN accounts a ON a.id = s.account_id
               WHERE a.entity_id IN {_in(sc.ids)} {mon} AND l.status = 'unmatched'"""
    args = [sc.month] if sc.month else []
    n, elsewhere, first = 0, 0, None
    if sc.ids:
        f = sc.con.execute(f"SELECT a.entity_id, s.month {base} ORDER BY s.month DESC, a.entity_id LIMIT 1", args).fetchone()
        if f:
            first = {"entity_id": f["entity_id"], "month": f["month"]}
            n = sc.con.execute(f"SELECT COUNT(*) {base} AND a.entity_id = ? AND s.month = ?", [*args, f["entity_id"], f["month"]]).fetchone()[0]
            elsewhere = sc.con.execute(f"SELECT COUNT(*) {base}", args).fetchone()[0] - n
    last = auditread.last_backup(sc.con)
    return {"to_explain": {"n": n, "elsewhere": elsewhere, **(first or {"entity_id": None, "month": None})},
            "last_backup": last["at"] if last else None}


# ---------- the route's answer ----------

def search(con, q, entity_id=None, month=None, today=None):
    con.create_function("ulower", 1, ulower, deterministic=True)  # on a query_only connection too: it writes nothing
    sc = Scope(con, entity_id, month, today or date.today())
    text, words = words_of(q)
    out = {"q": text, "scope": {"entity_id": sc.entity_id, "month": sc.month, "label": sc.label(), "unknown": sc.unknown},
           "groups": [], "actions": actions(sc)}
    if not words or sc.unknown:
        return out
    for k in KINDS:
        rows, more = k["rows"](sc, words, text)
        if not rows:
            continue
        rows = rank(rows, text, words, sc.month)
        more = more or len(rows) > FOUND_MAX  # a group made of several tables (Setup) can pass 200 with no table passing it
        shown = rows[:SHOW]
        if "chip" in k:
            for r in shown:
                r["chip"], r["tone"] = k["chip"](sc, r)
        if "chips" in k:
            k["chips"](sc, shown)
        for r in shown:
            for x in ("_codes", "_last", "_rec", "_ours"):
                r.pop(x, None)
        out["groups"].append({"kind": k["kind"], "label": k["label"], "found": min(len(rows), FOUND_MAX), "more": more,
                              "rows": shown})
    return out
