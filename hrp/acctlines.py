"""Account lines on payments (update 51), for a company kept in SQL Account.

A payment carries account lines from its company's chart of accounts (gl_accounts), debit and credit. They are the
app's own note of how the payment is booked: SQL Account stays the books, so nothing here posts to SQL or counts in
any report (Books, the Overview, ageing, statutory checks and charts read SQL's data only). They live in their own
table, payment_lines, never in ledger_docs or ledger_lines, and nothing reads them but the payment dialog, Add
payment, the audit trail, the audit pack's change check and Setup's chart (a code a line uses is protected there).

- Everyday entry is one choice, Booked to an account: two lines (role 'booked' and 'bank'), the other being the
  payment's bank account's GL code (Setup › Bank accounts) for the payment's amount, debit and credit the right way
  round for money out (Dr the account, Cr the bank) and money in (Dr the bank, Cr the account). A payment with no
  bank account uses the company's one account in its currency (recon.sole_account). A bank account with no GL code
  can't give that line: the page says so, with a link to Setup.
- Split: any number of lines (role 'line'), typed by a person. Saving lines that don't balance is refused. Lines
  that don't add up to the amount are said, never refused. An amount change leaves a split alone; a two-line entry
  follows the amount (acctline_amount, a trigger, so every route that changes an amount, a person's or SQL's or the
  bank's, moves it in the same save) and its bank line follows the payment's bank account when that one has a code
  (acctline_bank). Moved to a bank account with no code, or to none, its bank line stays where it was, and the dialog
  says so (bank_notes), as it says a split's line on another bank account's code (one filled from a payment paid from
  another bank): said, never changed.
- Amounts are read as the page reads them: "1,250.00" and "RM 1,250.00" are 1250.00.
- No lines at all is allowed: a payment may be saved with no account.
- Lines fill themselves when a payment is created, by whatever route (Add payment, month set-up, a recurring
  payment's Add to month, a bank line, an SQL entry, Create payments), in this order: (1) the lines last saved on an
  earlier payment of the same recurring payment; (2) else on an earlier payment of the same type, same way, and the
  same description or payee; (3) else the account lines of the latest SQL voucher linked to an earlier payment as in
  (2) (SQL's lines kept from its GL Journal of Transaction, ledger_lines); (3b) else on the latest earlier payment of
  the same type and way whose description is the same once month names and years are left out (desc_key, review R37),
  only when every such payment's lines agree on the accounts: an exact match, SQL's included, always comes first;
  (4) else none. A two-line entry filled for a
  payment with no bank account (and no one account in its currency) is its booked line alone, the bank side waiting:
  the dialog says no bank account is chosen, the line follows the amount (acctline_wait_amount), and the bank's line is
  made once a bank account with a code is chosen (acctline_wait_bank), or once the bank account chosen gets its code in
  Setup (acctline_wait_code; a filed month's lines stay as they are, Setup's save says how many, and the dialog then
  says the bank's line is missing, until the month is reopened: reopening makes it, fill_reopened). Each filled line says where it
  came from (fill_source, fill_note). Nothing is guessed otherwise. It is done once, at the commit of the save that
  created the payment (fill_new, from audit.Connection.commit), so a refused or previewed creation fills nothing. Add
  payment sends lines a person chose or typed, which are kept as sent (mark_done).
- A filed month's lines are read only (the payment dialog's Save is refused there, as any change). A signed-off bank
  month is not: lines change nothing in it.
- Removing a payment removes its lines (budget.delete_payments, the one way a payment is deleted).
- Companies kept here get none.
"""
import json
import re
import sqlite3

NOW = "strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime')"
ROLES = ("booked", "bank", "line")
SOURCES = ("typed", "recurring", "same", "sql")
MAX_LINES = 60

TABLE = """
CREATE TABLE IF NOT EXISTS payment_lines (
  id INTEGER PRIMARY KEY, payment_id INTEGER NOT NULL REFERENCES payments(id), entity_id INTEGER NOT NULL,
  line_no INTEGER NOT NULL, account_code TEXT NOT NULL, description TEXT,
  debit REAL NOT NULL DEFAULT 0, credit REAL NOT NULL DEFAULT 0,
  role TEXT NOT NULL DEFAULT 'line' CHECK (role IN ('booked', 'bank', 'line')),
  fill_source TEXT NOT NULL DEFAULT 'typed' CHECK (fill_source IN ('typed', 'recurring', 'same', 'sql')),
  fill_note TEXT,
  UNIQUE (payment_id, line_no)
);
CREATE INDEX IF NOT EXISTS payment_lines_code ON payment_lines (entity_id, account_code)
"""

_A = "ROUND(COALESCE(NEW.amount, 0), 2)"
_POS = f"(CASE WHEN {_A} > 0 THEN {_A} ELSE 0 END)"
_NEG = f"(CASE WHEN {_A} < 0 THEN -{_A} ELSE 0 END)"
_SAME_SIDE = "((role = 'booked') = (NEW.direction <> 'in'))"  # the booked line of money out, the bank line of money in: the debit
_TWO = ("(SELECT COUNT(*) FROM payment_lines WHERE payment_id = NEW.id AND role = 'booked') = 1 "
        "AND (SELECT COUNT(*) FROM payment_lines WHERE payment_id = NEW.id) = 2")
_BANK_CODE = "UPPER(TRIM(COALESCE((SELECT gl_code FROM accounts WHERE id = NEW.account_id), '')))"
# A two-line entry whose bank side waits for a bank account to be chosen (review R37): its booked line alone.
_WAITING = ("(SELECT COUNT(*) FROM payment_lines WHERE payment_id = NEW.id) = 1 "
            "AND (SELECT COUNT(*) FROM payment_lines WHERE payment_id = NEW.id AND role = 'booked') = 1")
_BOOKED = "(SELECT {col} FROM payment_lines WHERE payment_id = NEW.id AND role = 'booked')"
_NEW_CODE, _OLD_CODE = "UPPER(TRIM(COALESCE(NEW.gl_code, '')))", "UPPER(TRIM(COALESCE(OLD.gl_code, '')))"
# The payment's month is open (not marked as filed): a filed month's lines are read only, so the triggers that would add
# or move its bank line by themselves (a bank account set on it by Setup, say) leave it as it is (batch 7 A4).
_OPEN = ("NOT EXISTS (SELECT 1 FROM months m WHERE m.entity_id = NEW.entity_id AND m.month = NEW.month "
         "AND m.closed_at IS NOT NULL)")
_PA = "ROUND(COALESCE(p.amount, 0), 2)"
_PPOS, _PNEG = f"(CASE WHEN {_PA} > 0 THEN {_PA} ELSE 0 END)", f"(CASE WHEN {_PA} < 0 THEN -{_PA} ELSE 0 END)"
TRIGGERS = {
    # a two-line entry follows the payment's amount, whatever changes it
    "acctline_amount": ("CREATE TRIGGER IF NOT EXISTS acctline_amount AFTER UPDATE OF amount ON payments "
                        f"WHEN OLD.amount IS NOT NEW.amount AND {_TWO} BEGIN "
                        f"UPDATE payment_lines SET debit = CASE WHEN {_SAME_SIDE} THEN {_POS} ELSE {_NEG} END, "
                        f"credit = CASE WHEN {_SAME_SIDE} THEN {_NEG} ELSE {_POS} END "
                        "WHERE payment_id = NEW.id AND role IN ('booked', 'bank'); END"),
    # and its bank line the payment's bank account, when that has a GL code (in an open month)
    "acctline_bank": ("CREATE TRIGGER IF NOT EXISTS acctline_bank AFTER UPDATE OF account_id ON payments "
                      f"WHEN OLD.account_id IS NOT NEW.account_id AND {_BANK_CODE} <> '' AND {_TWO} AND {_OPEN} BEGIN "
                      f"UPDATE payment_lines SET account_code = {_BANK_CODE} WHERE payment_id = NEW.id AND role = 'bank'; END"),
    # a booked line waiting for its bank side follows the amount too (review R37)
    "acctline_wait_amount": ("CREATE TRIGGER IF NOT EXISTS acctline_wait_amount AFTER UPDATE OF amount ON payments "
                             f"WHEN OLD.amount IS NOT NEW.amount AND {_WAITING} BEGIN "
                             f"UPDATE payment_lines SET debit = CASE WHEN NEW.direction <> 'in' THEN {_POS} ELSE {_NEG} END, "
                             f"credit = CASE WHEN NEW.direction <> 'in' THEN {_NEG} ELSE {_POS} END "
                             "WHERE payment_id = NEW.id AND role = 'booked'; END"),
    # and gets its bank line once a bank account with a GL code is chosen, said to come from where the booked line came from
    # (in an open month; a filed month's gets it when the month is reopened, fill_reopened)
    "acctline_wait_bank": ("CREATE TRIGGER IF NOT EXISTS acctline_wait_bank AFTER UPDATE OF account_id ON payments "
                           f"WHEN NEW.account_id IS NOT NULL AND {_BANK_CODE} <> '' AND {_WAITING} AND {_OPEN} BEGIN "
                           "INSERT INTO payment_lines (payment_id, entity_id, line_no, account_code, description, debit, credit, role, "
                           f"fill_source, fill_note) VALUES (NEW.id, NEW.entity_id, {_BOOKED.format(col='line_no')} + 1, {_BANK_CODE}, NULL, "
                           f"CASE WHEN NEW.direction = 'in' THEN {_POS} ELSE {_NEG} END, CASE WHEN NEW.direction = 'in' THEN {_NEG} ELSE {_POS} END, "
                           f"'bank', {_BOOKED.format(col='fill_source')}, {_BOOKED.format(col='fill_note')}); END"),
    # or once the bank account chosen gets its GL code in Setup (review R37 follow-up), a filed month's left as they are
    # until the month is reopened (fill_reopened)
    "acctline_wait_code": ("CREATE TRIGGER IF NOT EXISTS acctline_wait_code AFTER UPDATE OF gl_code ON accounts "
                           f"WHEN {_NEW_CODE} <> '' AND {_OLD_CODE} IS NOT {_NEW_CODE} BEGIN "
                           "INSERT INTO payment_lines (payment_id, entity_id, line_no, account_code, description, debit, credit, role, "
                           f"fill_source, fill_note) SELECT p.id, p.entity_id, l.line_no + 1, {_NEW_CODE}, NULL, "
                           f"CASE WHEN p.direction = 'in' THEN {_PPOS} ELSE {_PNEG} END, CASE WHEN p.direction = 'in' THEN {_PNEG} ELSE {_PPOS} END, "
                           "'bank', l.fill_source, l.fill_note FROM payments p JOIN payment_lines l ON l.payment_id = p.id AND l.role = 'booked' "
                           "WHERE p.account_id = NEW.id AND (SELECT COUNT(*) FROM payment_lines x WHERE x.payment_id = p.id) = 1 "
                           "AND NOT EXISTS (SELECT 1 FROM months m WHERE m.entity_id = p.entity_id AND m.month = p.month "
                           "AND m.closed_at IS NOT NULL); END"),
}


class Refused(ValueError):
    """Lines that can't be saved, in words for the person using the app."""


# ---------- update 51 ----------

def install(con):
    """Update 51: the account lines, empty, and the two triggers. Nothing else in the records changes."""
    for stmt in TABLE.split(";"):
        if stmt.strip():
            con.execute(stmt)
    ensure(con)


def ready(con):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'payment_lines'").fetchone() is not None


def drop_naming_others(con):
    """Drops the lines' triggers that read another table than their own (acctline_wait_code reads months), for an update
    step that drops a column or rebuilds a table (audit.drop_triggers calls this): SQLite would refuse it while they name
    the column. Start-up puts them back (ensure, after the update steps). Returns the names."""
    names = [n for n, sql in TRIGGERS.items() if " months " in sql]
    for n in names:
        con.execute(f"DROP TRIGGER IF EXISTS {n}")
    return names


def ensure(con):
    """Puts back a trigger of the lines that is missing, or one whose words are no longer this version's (start-up runs
    it, as the voucher numbers'; batch 7 A4 changed acctline_bank and acctline_wait_bank, so records made before get the
    new ones once). Returns the names."""
    if not ready(con):
        return []
    have = {r[0]: r[1] for r in con.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'acctline\\_%' ESCAPE '\\'")}
    put = []
    for n, sql in TRIGGERS.items():
        if n in have and have[n] != sql.replace("CREATE TRIGGER IF NOT EXISTS ", "CREATE TRIGGER ", 1):
            con.execute(f"DROP TRIGGER {n}")  # SQLite keeps a trigger's words as written, less IF NOT EXISTS
            del have[n]
        if n not in have:
            con.execute(sql)
            put.append(n)
    return put


def fill_reopened(con, entity_id, month):
    """A month marked as filed is reopened: each of its payments whose Booked to entry still waits for its bank line (its
    booked line alone) gets it, on its bank account's GL code, now that the account has one, as acctline_wait_bank and
    acctline_wait_code give it in an open month (batch 7 A4). In the caller's save. Returns how many."""
    if not ready(con):
        return 0
    return con.execute(
        f"""INSERT INTO payment_lines (payment_id, entity_id, line_no, account_code, description, debit, credit, role, fill_source, fill_note)
            SELECT p.id, p.entity_id, l.line_no + 1, UPPER(TRIM(a.gl_code)), NULL,
                   CASE WHEN p.direction = 'in' THEN {_PPOS} ELSE {_PNEG} END, CASE WHEN p.direction = 'in' THEN {_PNEG} ELSE {_PPOS} END,
                   'bank', l.fill_source, l.fill_note
            FROM payments p JOIN payment_lines l ON l.payment_id = p.id AND l.role = 'booked' JOIN accounts a ON a.id = p.account_id
            WHERE p.entity_id = ? AND p.month = ? AND UPPER(TRIM(COALESCE(a.gl_code, ''))) <> ''
              AND (SELECT COUNT(*) FROM payment_lines x WHERE x.payment_id = p.id) = 1""", (entity_id, month)).rowcount


def filed_waiting(con, account_id):
    """How many payments of months marked as filed, paid from the bank account, still wait for their bank line (their
    booked line alone): Setup's save of the account's GL code leaves them so, and says it (batch 7 A4)."""
    if not ready(con):
        return 0
    return con.execute(
        """SELECT COUNT(*) FROM payments p WHERE p.account_id = ?
           AND (SELECT COUNT(*) FROM payment_lines x WHERE x.payment_id = p.id) = 1
           AND EXISTS (SELECT 1 FROM payment_lines l WHERE l.payment_id = p.id AND l.role = 'booked')
           AND EXISTS (SELECT 1 FROM months m WHERE m.entity_id = p.entity_id AND m.month = p.month AND m.closed_at IS NOT NULL)""",
        (account_id,)).fetchone()[0]


# ---------- figures ----------

def sen(x):
    return int(round(float(x or 0) * 100))


def rm(s):
    return round(s / 100, 2)


def money(s, cur="MYR"):
    sign = "-" if s < 0 else ""
    return f"{sign}{'RM' if (cur or 'MYR') == 'MYR' else cur} {abs(s) / 100:,.2f}"


def norm(code):
    return str(code or "").strip().upper()


def two_lines(amount, direction):
    """(booked debit, booked credit, bank debit, bank credit) in sen for a two-line entry of this amount and way."""
    a = sen(amount)
    pos, neg = max(a, 0), max(-a, 0)
    if direction == "in":
        return neg, pos, pos, neg
    return pos, neg, neg, pos


# ---------- what a payment has ----------

def _row(r):
    return {k: r[k] for k in ("id", "line_no", "account_code", "description", "debit", "credit", "role", "fill_source", "fill_note")}


def lines_of(c, pid):
    if not ready(c):
        return []
    return [_row(r) for r in c.execute("SELECT * FROM payment_lines WHERE payment_id = ? ORDER BY line_no", (pid,))]


def mode_of(rows):
    if not rows:
        return "none"
    if len(rows) == 2 and {r["role"] for r in rows} == {"booked", "bank"}:
        return "booked"
    if waiting(rows):
        return "booked"
    return "split"


def waiting(rows):
    """A two-line entry whose bank side waits for the payment's bank account (review R37): its booked line alone."""
    return len(rows) == 1 and rows[0]["role"] == "booked"


def chart(c, eid):
    """{code: {name, active}} of the company's chart of accounts."""
    return {norm(r["code"]): {"name": r["name"], "active": bool(r["active"])}
            for r in c.execute("SELECT code, name, active FROM gl_accounts WHERE entity_id = ? ORDER BY code", (eid,))}


def off_chart(ch, code):
    """Whether a code is missing from a company's chart of accounts ({code: ...}, as chart gives it): never when the
    company has no chart."""
    return bool(ch) and bool(norm(code)) and norm(code) not in ch


def bank_of(c, p):
    """The bank account whose GL code a two-line entry's bank line takes: the payment's, else the company's one account
    in its currency. {account_id, label, code (None when Setup gives it none)}, or None when there is no such account."""
    from . import recon
    aid = p.get("account_id") or recon.sole_account(c, p["entity_id"], p.get("currency") or "MYR")
    if not aid:
        return None
    a = c.execute("SELECT id, label, gl_code FROM accounts WHERE id = ?", (aid,)).fetchone()
    if not a:
        return None
    return {"account_id": a["id"], "label": a["label"], "code": norm(a["gl_code"]) or None}


# ---------- building lines from what a person chose ----------

def _figure(v, where):
    if isinstance(v, str):  # as typed: "1,250.00" or "RM 1,250.00" as the page reads it (enSen)
        v = v.strip()
        if v[:2].upper() == "RM":
            v = v[2:].strip()
        v = v.replace(",", "")
    if v in (None, ""):
        return 0
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise Refused(f"{where}: write the amount as a number, like 1250.00.")
    if f != f or f in (float("inf"), float("-inf")):
        raise Refused(f"{where}: write the amount as a number, like 1250.00.")
    if f < 0:
        raise Refused(f"{where}: an amount is never below 0. Put it on the other side instead.")
    if abs(f * 100 - round(f * 100)) > 1e-6:
        raise Refused(f"{where}: an amount has at most 2 decimals.")
    return sen(f)


def _desc(v):
    s = str(v or "").strip()
    return s[:200] or None


def build(c, p, entry, old=()):
    """The lines a person's choice gives payment p (a dict with entity_id, amount, direction, account_id, currency):
    entry {mode: 'none'} | {mode: 'booked', account, description?} | {mode: 'split', lines: [{account, description,
    debit, credit}]}. Raises Refused with the sentence the page shows. old: the lines it has now (a stopped account they
    already use may stay)."""
    if not isinstance(entry, dict) or entry.get("mode") not in ("none", "booked", "split"):
        raise Refused("Say how the payment is booked: to one account, split, or not yet.")
    mode = entry["mode"]
    if mode == "none":
        return []
    ch = chart(c, p["entity_id"])
    kept = {norm(r["account_code"]) for r in old}
    code_of = lambda raw: norm(str(raw or "").split(" · ")[0])  # noqa: E731  (the picker shows "CODE · Name")
    ent = c.execute("SELECT code FROM entities WHERE id = ?", (p["entity_id"],)).fetchone()
    co = ent["code"] if ent else "this company"

    def known(code, where):
        if code not in ch:
            raise Refused(f"{where}: {code} isn't in {co}'s chart of accounts. Choose one from the list, or add it in Setup › Chart of accounts.")
        if not ch[code]["active"] and code not in kept:
            raise Refused(f"{where}: {code} {ch[code]['name']} is stopped in the chart of accounts. Choose another, or use it again in Setup.")

    if mode == "booked":
        code = code_of(entry.get("account"))
        if not code:
            raise Refused("Choose the account it is booked to, or choose Not yet.")
        known(code, "Booked to")
        bank = bank_of(c, p)
        if not bank:
            raise Refused("The payment has no bank account, so the bank's line can't be made. Choose its bank account, or use Split.")
        if not bank["code"]:
            raise Refused(f"The bank account {bank['label']} has no account code, so the bank's line can't be made. "
                          "Set it in Setup › Bank accounts, or use Split.")
        bd, bc, kd, kc = two_lines(p.get("amount"), p.get("direction"))
        return [{"account_code": code, "description": _desc(entry.get("description")), "debit": rm(bd), "credit": rm(bc), "role": "booked"},
                {"account_code": bank["code"], "description": None, "debit": rm(kd), "credit": rm(kc), "role": "bank"}]
    raw = entry.get("lines")
    if not isinstance(raw, list):
        raise Refused("Give the lines of the split.")
    out = []
    for i, ln in enumerate(raw, 1):
        if not isinstance(ln, dict):
            raise Refused(f"Line {i} can't be read.")
        code, where = code_of(ln.get("account")), f"Line {i}"
        dr, cr = _figure(ln.get("debit"), where), _figure(ln.get("credit"), where)
        if not code and not dr and not cr and not _desc(ln.get("description")):
            continue  # an empty row
        if not code:
            raise Refused(f"{where} has no account. Choose one, or take the line away.")
        known(code, where)
        if dr and cr:
            raise Refused(f"{where} has a debit and a credit. Give one of them: split it over two lines if both are needed.")
        if not dr and not cr:
            raise Refused(f"{where} has no amount. Give its debit or its credit, or take the line away.")
        out.append({"account_code": code, "description": _desc(ln.get("description")), "debit": rm(dr), "credit": rm(cr), "role": "line"})
    if len(out) > MAX_LINES:
        raise Refused(f"A payment can have up to {MAX_LINES} lines.")
    if not out:
        return []
    dr, cr = sum(sen(x["debit"]) for x in out), sum(sen(x["credit"]) for x in out)
    if dr != cr:
        cur = p.get("currency") or "MYR"
        raise Refused(f"The lines don't balance: debit {money(dr, cur)}, credit {money(cr, cur)}, a difference of {money(abs(dr - cr), cur)}. "
                      "Nothing was saved. Make the debits and credits equal.")
    return out


def _same(a, b):
    key = lambda r: (r["role"], norm(r["account_code"]), r.get("description"), sen(r["debit"]), sen(r["credit"]))  # noqa: E731
    return [key(r) for r in a] == [key(r) for r in b]


def write(c, p, rows, source=None, note=None):
    """Gives payment p exactly these lines (changed in place, line by line, so the audit trail shows what changed). A
    line a person keeps as it was keeps where it came from; any other is typed unless source says it was filled.
    Returns True when anything changed."""
    old = lines_of(c, p["id"])
    if _same(old, rows):
        return False
    for i, r in enumerate(rows, 1):
        src, sn = (source, note) if source else ("typed", None)
        if not source:
            was = next((o for o in old if _same([o], [r])), None)
            if was:
                src, sn = was["fill_source"], was["fill_note"]
        vals = (norm(r["account_code"]), r.get("description"), round(float(r["debit"]), 2), round(float(r["credit"]), 2),
                r["role"], src, sn)
        have = next((o for o in old if o["line_no"] == i), None)
        if have is None:
            c.execute("""INSERT INTO payment_lines (payment_id, entity_id, line_no, account_code, description, debit, credit, role,
                         fill_source, fill_note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (p["id"], p["entity_id"], i, *vals))
        elif (have["account_code"], have["description"], have["debit"], have["credit"], have["role"], have["fill_source"], have["fill_note"]) != vals:
            c.execute("""UPDATE payment_lines SET account_code = ?, description = ?, debit = ?, credit = ?, role = ?, fill_source = ?,
                         fill_note = ? WHERE id = ?""", (*vals, have["id"]))
    c.execute("DELETE FROM payment_lines WHERE payment_id = ? AND line_no > ?", (p["id"], len(rows)))
    return True


def remove(c, pids):
    """The lines of payments about to be deleted (budget.delete_payments)."""
    if ready(c):
        c.executemany("DELETE FROM payment_lines WHERE payment_id = ?", [(i,) for i in pids])


def put_back(c, pid, images):
    """The Undo of a save of lines: the lines the save wrote are taken away and the ones it changed or took away put
    back as they were, with their ids. images: {line id: its row before the save, or None for one the save added}."""
    for key in images:
        c.execute("DELETE FROM payment_lines WHERE id = ? AND payment_id = ?", (int(key), pid))
    cols = [r[1] for r in c.execute("PRAGMA table_info(payment_lines)")]
    for key, img in images.items():
        if img:
            c.execute(f"INSERT INTO payment_lines ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [img.get(k) for k in cols])


# ---------- filling lines from earlier payments and SQL ----------

def _payee_keys(c, p):
    """What names a payment's payee: the SQL code (else the id) of the supplier or customer its recurring payment is
    linked to, and the codes of the SQL entries linked to it."""
    keys = set()
    if p.get("payee_id"):
        r = c.execute("""SELECT pt.id, pt.sql_code FROM payees py JOIN parties pt ON pt.id = py.party_id WHERE py.id = ?""",
                      (p["payee_id"],)).fetchone()
        if r:
            keys.add(norm(r["sql_code"]) or f"PARTY:{r['id']}")
    if p.get("id"):
        keys |= {norm(r[0]) for r in c.execute("SELECT code FROM sql_entries WHERE payment_id = ? AND TRIM(COALESCE(code, '')) <> ''",
                                               (p["id"],))}
    return sorted(k for k in keys if k)


def _earlier(p):
    """Due before p, or on the same day and added before it."""
    return "(x.due_date < :due OR (x.due_date = :due AND x.id < :id))"


def _like(c, p):
    """The SQL for the earlier payments like p, by the fill's rules: (1) its recurring payment's, (2) its type's and way's
    with the same description or payee. As (recurring, same, args) on payments x ("0": no recurring payment)."""
    a = {"e": p["entity_id"], "due": p.get("due_date") or "9999-12-31", "id": p.get("id") or (1 << 62),
         "payee": p.get("payee_id"), "cat": p.get("category"), "way": p.get("direction") or "out",
         "desc": (p.get("description") or "").strip().lower(), "keys": json.dumps(_payee_keys(c, p))}
    rec = "x.payee_id = :payee" if p.get("payee_id") else "0"
    same = ("(x.category = :cat AND x.direction = :way AND (LOWER(TRIM(x.description)) = :desc OR "
            "x.payee_id IN (SELECT py.id FROM payees py JOIN parties pt ON pt.id = py.party_id "
            "WHERE COALESCE(NULLIF(UPPER(TRIM(pt.sql_code)), ''), 'PARTY:' || pt.id) IN (SELECT value FROM json_each(:keys))) OR "
            "x.id IN (SELECT payment_id FROM sql_entries WHERE payment_id IS NOT NULL AND UPPER(TRIM(code)) IN (SELECT value FROM json_each(:keys)))))")
    return rec, same, a


# Month words (full and short, any case) with what follows them as a year (4 digits, or 2 just after the word), and years
# of 4 digits: left out when descriptions are compared (review R37), so "Electricity Dec 2026" is like "Electricity Jan".
_MONTH_WORDS = (r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?"
                r"|nov(?:ember)?|dec(?:ember)?)(?:[\s\-/.,']*(?:\d{4}|\d{2}))?\b")
_DATED = re.compile(_MONTH_WORDS + r"|\b(?:19|20)\d{2}\b", re.I)


def desc_key(text):
    """A description as it is compared with earlier ones for filling lines: month words and years left out, with the
    spaces and punctuation they leave, in lower case. "" when nothing else is left."""
    s = _DATED.sub(" ", text or "")
    return " ".join(re.sub(r"[\W_]+", " ", s).split()).lower()


def _agree_key(rows):
    """What two payments' lines must share to be filled from either: the accounts, not the bank's line or the amounts."""
    return tuple(sorted(norm(r["account_code"]) for r in rows if r["role"] != "bank"))


def _like_description(c, p, sql, a, came):
    """Lines from earlier payments of the same type and way whose description is like p's once month words and years are
    left out (desc_key), when no exact match or payee gave them, SQL's included (review R37). Filled only when every such payment's lines
    agree on the accounts (else none: nothing is guessed), from the latest of them."""
    from . import rulebook
    key = desc_key(p.get("description"))
    if not key:
        return None  # nothing but a month and year: nothing to compare
    hits = [x for x in c.execute(sql, a).fetchall() if desc_key(x["description"]) == key]
    if not hits or len({_agree_key(lines_of(c, x["id"])) for x in hits}) != 1:
        return None
    x = hits[0]
    rows = _copy(c, p, lines_of(c, x["id"]))
    if not rows:
        return None
    came["payment_id"] = x["id"]
    return ("same", f"Filled from an earlier {rulebook.get(c).label(x['category'])} with the same description but for the "
                    f"month: {_label(c, x)}", rows)


def _label(c, x):
    from . import db, vouchers
    no = vouchers.number_of(c, x["id"])
    return f"{x['description']}, {db.month_label(x['month'])}" + (f", our no. {no}" if no else "")


def find(c, p, came=None):
    """Where p's lines would come from: (source, note, rows) or None. Rows as build gives them, amounts for p. came (a dict),
    when given, gets the id of the earlier payment they come from ("payment_id")."""
    from . import rulebook
    came = {} if came is None else came
    rec, same, a = _like(c, p)
    base = f"SELECT x.* FROM payments x WHERE x.entity_id = :e AND x.id IS NOT :id AND {_earlier(p)} AND "
    has = "EXISTS (SELECT 1 FROM payment_lines l WHERE l.payment_id = x.id)"
    order = " ORDER BY x.due_date DESC, x.id DESC LIMIT 1"
    for src, cond in (("recurring", rec), ("same", same)):
        if cond == "0":
            continue
        x = c.execute(base + cond + " AND " + has + order, a).fetchone()
        if x:
            what = ("Filled from the same recurring payment: " if src == "recurring"
                    else f"Filled from an earlier {rulebook.get(c).label(x['category'])} with the same "
                         + ("description" if (x["description"] or "").strip().lower() == a["desc"] else "payee") + ": ")
            rows = _copy(c, p, lines_of(c, x["id"]))
            came["payment_id"] = x["id"]
            return (src, what + _label(c, x), rows) if rows else None
    # (3), an exact description or payee match through SQL, before (3b), the looser month-free match
    got = _from_sql(c, p, rec, same, a, came)
    if got:
        return got
    return _like_description(c, p, base + "x.category = :cat AND x.direction = :way AND " + has
                             + " ORDER BY x.due_date DESC, x.id DESC", a, came)


def _from_sql(c, p, rec, same, a, came):
    """(3): the account lines of the latest SQL voucher linked to an earlier payment of p's recurring payment, or of its
    type and way with the same description or payee: (source, note, rows) or None."""
    from . import ledger
    if not ledger.ready(c):
        return None
    conds = " OR ".join(x for x in (rec, same) if x != "0")
    hit = c.execute(f"""SELECT s.doc_no, s.doc_date, x.id, x.description, x.month FROM sql_entries s JOIN payments x ON x.id = s.payment_id
                        JOIN ledger_docs d ON d.entity_id = s.entity_id AND d.origin = 'sql' AND d.doc_key = UPPER(TRIM(s.doc_no))
                        AND d.state = 'current' AND d.line_count > 0
                        WHERE x.entity_id = :e AND x.id IS NOT :id AND {_earlier(p)} AND ({conds}) AND COALESCE(s.kind, 'payment') <> 'invoice'
                        ORDER BY s.doc_date DESC, s.id DESC LIMIT 1""", a).fetchone()
    if not hit:
        return None
    d = c.execute("""SELECT id FROM ledger_docs WHERE entity_id = ? AND origin = 'sql' AND doc_key = ? AND state = 'current'""",
                  (p["entity_id"], norm(hit["doc_no"]))).fetchone()
    sql_lines = c.execute("SELECT account_code, description, dr_sen, cr_sen FROM ledger_lines WHERE doc_id = ? ORDER BY seq", (d["id"],)).fetchall()
    banks = ledger.bank_codes(c, p["entity_id"])
    on_bank = [x for x in sql_lines if norm(x["account_code"]) in banks]
    rows = None
    if len(sql_lines) == 2 and len(on_bank) == 1:
        other = next(x for x in sql_lines if x is not on_bank[0])
        rows = _two(c, p, norm(other["account_code"]), None)
    else:
        rows = [{"account_code": norm(x["account_code"]), "description": _desc(x["description"]), "debit": rm(x["dr_sen"]),
                 "credit": rm(x["cr_sen"]), "role": "line"} for x in sql_lines if x["dr_sen"] or x["cr_sen"]]
    if not rows:
        return None
    came["payment_id"] = hit["id"]
    return ("sql", f"Filled from SQL {hit['doc_no']}, linked to {_label(c, hit)}", rows)


def _two(c, p, code, desc):
    bank = bank_of(c, p)
    bd, bc, kd, kc = two_lines(p.get("amount"), p.get("direction"))
    if not bank:  # no bank account chosen (review R37): the booked line alone, its bank side waiting for one
        return [{"account_code": code, "description": desc, "debit": rm(bd), "credit": rm(bc), "role": "booked"}]
    if not bank["code"]:
        return None  # never a two-line entry without the bank's own code: nothing is guessed
    return [{"account_code": code, "description": desc, "debit": rm(bd), "credit": rm(bc), "role": "booked"},
            {"account_code": bank["code"], "description": None, "debit": rm(kd), "credit": rm(kc), "role": "bank"}]


def _copy(c, p, src):
    """Another payment's lines for p: a two-line entry is booked to the same account, for p's amount and bank; a split
    is copied as it was."""
    if mode_of(src) == "booked":
        booked = next(r for r in src if r["role"] == "booked")
        return _two(c, p, booked["account_code"], booked["description"])
    return [{k: r[k] for k in ("account_code", "description", "debit", "credit")} | {"role": "line"} for r in src]


def fill(c, pid):
    """Fills a payment's lines by the rules (find), when it has none and its company is kept in SQL Account. Returns the
    source or None."""
    p = c.execute("SELECT p.*, e.uses_sql FROM payments p JOIN entities e ON e.id = p.entity_id WHERE p.id = ?", (pid,)).fetchone()
    if not p or not p["uses_sql"] or lines_of(c, pid):
        return None
    got = find(c, dict(p))
    if not got:
        return None
    src, note, rows = got
    write(c, dict(p), rows, src, note)
    return src


def mark_done(c, pid):
    """The lines of a payment created in this save were chosen by a person (Add payment): fill_new leaves them."""
    done = getattr(c, "_lines_done", None)
    if done is None:
        done = c._lines_done = set()
    done.add(pid)


def fill_new(c):
    """At the commit of a save (audit.Connection.commit): the payments it created get their lines filled (fill). What
    the save wrote is read from the audit trail's own rows of it, so no route that creates a payment is missed. It never
    stops the save: a fill that fails is taken back alone."""
    done, c._lines_done = getattr(c, "_lines_done", None) or set(), None
    try:
        if not ready(c):
            return
        new = [int(r[0]) for r in c.execute("SELECT DISTINCT row_key FROM audit_row WHERE id > ? AND tbl = 'payments' AND op = 'insert'",
                                            (c._mark,))]
    except sqlite3.Error:
        return
    new = [pid for pid in new if pid not in done]
    if not new:
        return
    c.execute("SAVEPOINT acctline_fill")
    try:
        for pid in sorted(new):
            fill(c, pid)
        c.execute("RELEASE acctline_fill")
    except sqlite3.Error:
        c.execute("ROLLBACK TO acctline_fill")
        c.execute("RELEASE acctline_fill")


def suggest(c, eid, category, direction, description, account_id=None, currency="MYR", due_date=None, amount=None, came=None):
    """What Add payment would fill for a payment like this (find), for the page to show before it is saved. came: as find's."""
    p = {"id": None, "entity_id": eid, "category": category, "direction": direction, "description": description or "",
         "account_id": account_id, "currency": currency, "due_date": due_date, "amount": amount, "payee_id": None}
    got = find(c, p, came) if (description or "").strip() else None
    return got


def bank_notes(c, p, rows, ch=None, bank=False):
    """What to say when lines are on a bank account's code that isn't the payment's bank account's: a two-line entry whose
    bank line stayed on the old bank's code (the payment moved to a bank account with no code, or to none), or a split
    (filled from an earlier payment or SQL, or typed) with a line on another bank account's code. rows in order, with
    account_code and role. [{kind: 'bank_differs' | 'bank_other', text}]."""
    if not rows:
        return []
    ch = chart(c, p["entity_id"]) if ch is None else ch
    bank = bank_of(c, p) if bank is False else bank
    named = lambda code: f"{code} {ch[code]['name']}" if ch.get(code) else code  # noqa: E731
    paid = ("the payment has no bank account" if not bank else
            f"the payment is paid from {bank['label']}, which has no account code" if not bank["code"] else
            f"the payment is paid from {bank['label']} ({bank['code']})")
    if waiting(rows):
        return []  # the bank side waits for a bank account: view says so (no_bank)
    if mode_of(rows) == "booked":
        code = norm(next(r for r in rows if r["role"] == "bank")["account_code"])
        if not bank or not bank["code"]:
            return [{"kind": "bank_differs", "text": f"The bank's line is still on {named(code)}, but {paid}."}]
        if code != bank["code"]:
            return [{"kind": "bank_differs", "text": f"The bank's line is on {code}, but {bank['label']}'s account code is {bank['code']}."}]
        return []
    if not bank:
        return []
    others = {}
    for r in c.execute("SELECT id, label, gl_code FROM accounts WHERE entity_id = ? AND TRIM(COALESCE(gl_code, '')) <> '' ORDER BY id",
                       (p["entity_id"],)):
        if r["id"] != bank["account_id"]:
            others.setdefault(norm(r["gl_code"]), r["label"])
    out = []
    for i, r in enumerate(rows, 1):
        code = norm(r["account_code"])
        if code in others and code != bank["code"]:
            out.append({"kind": "bank_other", "text": f"Line {i} is on {named(code)}, the account code of {others[code]}, but {paid}."})
    return out


# ---------- what the page shows ----------

def view(c, p, ch=None):
    """For the payment dialog: {mode, account (the booked one), lines: [{line_no, code, name, description, debit, credit,
    role, source, source_note}], totals {debit, credit, difference}, bank {account_id, label, code} or None, notes:
    [{kind, text}]}. Amounts in the payment's currency."""
    from . import db
    ch = chart(c, p["entity_id"]) if ch is None else ch
    rows = lines_of(c, p["id"])
    cur = p.get("currency") or "MYR"
    out_lines = [{"line_no": r["line_no"], "code": r["account_code"], "name": (ch.get(norm(r["account_code"])) or {}).get("name"),
                  "description": r["description"], "debit": r["debit"], "credit": r["credit"], "role": r["role"],
                  "source": r["fill_source"], "source_note": r["fill_note"]} for r in rows]
    dr, cr = sum(sen(r["debit"]) for r in rows), sum(sen(r["credit"]) for r in rows)
    mode = mode_of(rows)
    bank = bank_of(c, p)
    notes = []
    if rows and dr != cr and not waiting(rows):
        notes.append({"kind": "unbalanced", "text": f"The lines don't balance: debit {money(dr, cur)}, credit {money(cr, cur)}."})
    if rows and p.get("amount") is None:
        notes.append({"kind": "amount", "text": "The amount isn't known yet. "
                      + ("The two lines follow it once it is." if mode == "booked" else "Check the lines once it is.")})
    elif rows and dr == cr and dr != abs(sen(p.get("amount"))) and not waiting(rows):
        notes.append({"kind": "amount", "text": f"The lines add up to {money(dr, cur)}, but the payment is {money(sen(p['amount']), cur)}: "
                      f"{money(abs(dr - abs(sen(p['amount']))), cur)} {'more' if dr > abs(sen(p['amount'])) else 'less'} in the lines."})
    if not bank:
        notes.append({"kind": "no_bank", "text": "The payment has no bank account, so Booked to can't make the bank's line. Choose its bank account, or use Split."})
    elif not bank["code"]:
        notes.append({"kind": "no_code", "text": f"The bank account {bank['label']} has no account code, so Booked to can't make the bank's line. "
                      "Set it in Setup › Bank accounts, or use Split."})
    elif waiting(rows):  # the bank account has its code now, but its line wasn't made (a filed month's, review R37 follow-up)
        notes.append({"kind": "bank_missing", "text": f"The bank's line wasn't made: {bank['label']} had no account code when the "
                      f"lines were filled, so the lines don't balance (debit {money(dr, cur)}, credit {money(cr, cur)})."
                      + (" It is made when the month is reopened." if p.get("month") and db.closed_at(c, p["entity_id"], p["month"])
                         else " Save Booked to again to make it.")})
    notes += bank_notes(c, p, rows, ch, bank)
    # The bank's line on a code the company's chart doesn't have (a typo in Setup › Bank accounts, review R15).
    off = sorted({norm(r["account_code"]) for r in rows if r["role"] == "bank" and off_chart(ch, r["account_code"])})
    for code in off:
        notes.append({"kind": "bank_not_in_chart", "text": f"The bank's line is on {code}, which isn't in the chart of accounts. "
                      "Check the bank account's account code in Setup › Bank accounts."})
    return {"mode": mode, "account": next((r["account_code"] for r in rows if r["role"] == "booked"), None),
            "account_description": next((r["description"] for r in rows if r["role"] == "booked"), None),
            "lines": out_lines, "totals": {"debit": rm(dr), "credit": rm(cr), "difference": rm(dr - cr)}, "bank": bank, "notes": notes,
            "flag": flag(p, rows, dr, cr, bank)}


def flag(p, rows, dr=None, cr=None, bank=False):
    """What the Payments register marks on a payment's row (review R45): 'none' when it has no account lines, 'differs'
    when its debits or credits don't come to its amount, else None. A payment whose amount isn't known yet isn't marked
    for its lines. A Booked to entry whose bank line waits for the payment's bank account, or for that account's code, is
    not marked when its booked line comes to the amount: the bank's line is made by itself once one is set, and the
    dialog says what it waits for. One whose bank account has its code but whose bank line wasn't made (a filed month's)
    still differs. bank: bank_of(c, p), needed only for a waiting entry (False: not given, treated as having its code)."""
    if not rows:
        return "none"
    if p.get("amount") is None:
        return None
    dr = sum(sen(r["debit"]) for r in rows) if dr is None else dr
    cr = sum(sen(r["credit"]) for r in rows) if cr is None else cr
    amt = abs(sen(p.get("amount")))
    if waiting(rows) and bank is not False and (not bank or not bank["code"]):
        return "differs" if max(dr, cr) != amt else None
    return "differs" if dr != amt or cr != amt else None
