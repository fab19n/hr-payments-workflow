r"""Reports read the books once (review R16), on made-up records only.

Profit and loss by month and the Overview charts used to work out each month from scratch: every column loaded the
company's books again and worked out each account's control account and kind again. Now each report loads the books once
(books._Books) and works out every column from that, and the books keep what an account's control account, kind and the
profit and loss accounts are once worked out. The balance sheet, the Overview's profit and loss card and the customers'
and suppliers' balances share one load the same way.

The figures must be exactly the same. This test builds made-up books for several companies: one kept in SQL whose year
starts in April, with a year before to compare with, customers' codes under a debtors control, an account not in the
chart and months with nothing; one whose first opening is in the middle of its year, with a later ledger opening and no
retained earnings account; one kept here with months with nothing; and one with nothing fetched. It then works every
report out the old way (each column loading its own books, nothing kept between calls, as before the change) and the new
way, and compares the whole answers. It also compares each month of Profit and loss by month with the profit and loss
account worked out for that month alone, and counts the loads: one per report.

Run: .venv\Scripts\python -m synthetic_tests.books_read_once_test
"""
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-read-once-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import bookcharts, books, config, db, finstatements, ledger, overview, receivables  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail:
            print("     " + str(detail)[:900])


def S(rm):
    return int(round(rm * 100))


def bank(n):
    return {"label": "Main", "bank": "Example Bank", "number": f"000-55{n}"}


CODES = ("RDA", "RDB", "RDC", "RDD")
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "RDA", "name": "Marrowby April Sdn Bhd", "accounts": [bank(1)]},
    {"code": "RDB", "name": "Marrowby Midyear Sdn Bhd", "accounts": [bank(2)]},
    {"code": "RDC", "name": "Marrowby Here Sdn Bhd", "uses_sql": False, "accounts": [bank(3)]},
    {"code": "RDD", "name": "Marrowby Empty Sdn Bhd", "accounts": [bank(4)]},
]}), encoding="utf-8")
db.init()

con = db.connect()
con.arm("user", "test: the made-up books")
ids = {r["code"]: r["id"] for r in con.execute("SELECT id, code FROM entities")}
RDA, RDB, RDC, RDD = (ids[c] for c in CODES)
CHART = [("100-0000", "SHARE CAPITAL", "equity", None, "CP"), ("150-0000", "RETAINED EARNINGS", "equity", None, "RE"),
         ("180-0000", "DIVIDEND", "equity", None, "AP"), ("300-0000", "TRADE DEBTORS", "asset", "debtor_control", "CA"),
         ("310-1000", "BANK-EXAMPLE ONE", "asset", "bank", "CA"), ("410-0000", "TAX PAYABLE", "liability", None, "CL"),
         ("500-0000", "SALES", "income", None, "SL"), ("510-0000", "SALES RETURNS", "income", None, "SA"),
         ("530-0000", "RENTAL INCOME", "income", None, "OI"), ("600-0000", "PURCHASES", "expense", None, "CO"),
         ("900-0000", "OFFICE EXPENSES", "expense", None, "EP"), ("910-0000", "UPKEEP", "expense", None, "EP"),
         ("950-0000", "INCOME TAX", "expense", None, "TX"), ("990-0000", "NOT TYPED", None, None, None)]
for e in ids.values():
    for a in CHART:
        if e == RDB and a[0] == "150-0000":
            continue  # no retained earnings account: the year start's move is a line of its own
        con.execute("INSERT INTO gl_accounts (entity_id, code, name, type, special, sql_type) VALUES (?, ?, ?, ?, ?, ?)", (e, *a))
    con.execute("UPDATE accounts SET gl_code = '310-1000' WHERE entity_id = ?", (e,))
con.execute("UPDATE entities SET fy_start = 4 WHERE id = ?", (RDA,))


def imp(eid):
    return con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'x.xlsx', ?, 0, 0)",
                       (eid, db.now())).lastrowid


def openings(eid, i, day, source, figs, complete=True):
    b = ledger.new_batch(con, eid, origin="sql", report="trial_balance" if source == "sql_tb" else "gl_ledger", sql_import_id=i,
                         file_name="tb.xlsx", period_from=day, period_to=day)
    ledger.put_openings(con, eid, b, day, source, [{"code": c, "dr_sen": S(max(v, 0)), "cr_sen": S(max(-v, 0))} for c, v in figs], complete)


def journal(eid, i, a, b, docs):
    batch = ledger.new_batch(con, eid, origin="sql", report="journal", sql_import_id=i, file_name="jot.xlsx", period_from=a,
                             period_to=b, period_source="printed", sections=[{"label": "Bank Journal", "book": "bank"}])
    for no, d, lines in docs:
        if a <= d <= b:
            ledger.put_document(con, eid, batch, {"doc_no": no, "doc_date": d, "book": "bank", "lines": [
                {"code": k, "dr_sen": S(max(v, 0)), "cr_sen": S(max(-v, 0))} for k, v in lines]})


def docs_for(year, skip=()):
    """A made-up year of documents from April: sales to customers, takings, costs, tax and a dividend; none in the
    months in skip."""
    out, n = [], 0
    for k in range(12):
        y, m = (year, 4 + k) if k < 9 else (year + 1, k - 8)
        if m in skip:
            continue
        for day in (3, 17, 28):
            n += 1
            amt = 1000 + 37 * n + k * 11.25
            out += [(f"IV-{y}{m:02d}{day}", f"{y}-{m:02d}-{day:02d}", [(f"300-C{n % 3 + 1:04d}", amt), ("500-0000", -amt)]),
                    (f"OR-{y}{m:02d}{day}", f"{y}-{m:02d}-{day:02d}", [("310-1000", amt * 0.8), (f"300-C{n % 3 + 1:04d}", -amt * 0.8)]),
                    (f"PV-{y}{m:02d}{day}", f"{y}-{m:02d}-{day:02d}", [("900-0000" if day != 17 else "910-0000", 300 + n), ("310-1000", -(300 + n))])]
        out.append((f"JV-{y}{m:02d}", f"{y}-{m:02d}-20", [("777-0000", 50 + k), ("310-1000", -(50 + k))]))  # not in the chart
        if m == 9:
            out.append((f"TX-{y}", f"{y}-09-30", [("950-0000", 800), ("410-0000", -800)]))
            out.append((f"DV-{y}", f"{y}-09-30", [("180-0000", 400), ("310-1000", -400)]))
        if m == 2:
            out.append((f"RT-{y}", f"{y}-02-10", [("510-0000", 120), ("310-1000", -120)]))
            out.append((f"NT-{y}", f"{y}-02-11", [("990-0000", 60), ("310-1000", -60)]))
    return out


# RDA: kept in SQL, year from April; a year before to compare with; June and November with nothing.
i = imp(RDA)
openings(RDA, i, "2024-04-01", "sql_tb", [("310-1000", 20000), ("100-0000", -20000)])
journal(RDA, i, "2024-04-01", "2025-03-31", docs_for(2024))
journal(RDA, i, "2025-04-01", "2026-03-31", docs_for(2025, skip=(6, 11)))

# RDB: kept in SQL, year from January; its first opening is on 1 July, a ledger opening for one expense on 1 October.
i = imp(RDB)
openings(RDB, i, "2025-07-01", "sql_tb", [("310-1000", 9000), ("900-0000", 1500), ("500-0000", -4000), ("100-0000", -6500)])
openings(RDB, i, "2025-10-01", "sql_ledger", [("900-0000", 2400)], complete=False)
journal(RDB, i, "2025-07-01", "2025-12-31", [d for d in docs_for(2025) if d[1] >= "2025-07-01"])

# RDC: kept here; nothing in May or August.
kept = ledger.new_batch(con, RDC, origin="here", report="entered")
for no, d, lines in docs_for(2025, skip=(5, 8)):
    if d <= "2025-12-31":
        ledger.put_document(con, RDC, kept, {"doc_no": no, "doc_date": d, "book": "bank", "origin": "here", "lines": [
            {"code": k, "dr_sen": S(max(v, 0)), "cr_sen": S(max(-v, 0))} for k, v in lines]})
con.commit()
con.disarm()
con.close()

TODAY = date(2026, 1, 20)
ORIGINAL_BOOKS, ORIGINAL_TB = books._Books, books.trial_balance


class _OldBooks(ORIGINAL_BOOKS):
    """The books as before the change: nothing kept between calls."""

    def control(self, code):
        return self._control(code) if hasattr(ORIGINAL_BOOKS, "_control") else super().control(code)

    def kind(self, code):
        return self._kind(code) if hasattr(ORIGINAL_BOOKS, "_kind") else super().kind(code)

    def pl_codes(self):
        return sorted(c for c in self.codes() | set(self.ch.accounts) if self.kind(c) == "pl")


def _old_tb(con, eid, d_from=None, d_to=None, rollup=False, B=None):
    return ORIGINAL_TB(con, eid, d_from, d_to, rollup)  # every column loads the books again


@contextmanager
def old_way():
    books._Books, books.trial_balance = _OldBooks, _old_tb
    try:
        yield
    finally:
        books._Books, books.trial_balance = ORIGINAL_BOOKS, ORIGINAL_TB


loads = []


class _Counted(ORIGINAL_BOOKS):
    def __init__(self, con, eid):
        loads.append(eid)
        super().__init__(con, eid)


@contextmanager
def counted():
    loads.clear()
    books._Books = _Counted
    try:
        yield loads
    finally:
        books._Books = ORIGINAL_BOOKS


def run(fn):
    c = db.connect()
    try:
        return json.loads(json.dumps(fn(c), default=str, sort_keys=True))
    finally:
        c.close()


PERIODS = {RDA: ("2025-04-01", "2026-01-20"), RDB: ("2025-01-01", "2025-12-31"), RDC: ("2025-01-01", "2025-12-31"),
           RDD: ("2025-01-01", "2025-12-31")}
REPORTS = []
for code, eid in zip(CODES, (RDA, RDB, RDC, RDD)):
    a, b = PERIODS[eid]
    REPORTS += [
        (f"{code} Profit and loss by month", lambda c, e=eid, a=a, b=b: finstatements.profit_and_loss(c, e, a, b, "month")),
        (f"{code} Profit and loss, total", lambda c, e=eid, a=a, b=b: finstatements.profit_and_loss(c, e, a, b)),
        (f"{code} Profit and loss by month, part of a year", lambda c, e=eid: finstatements.profit_and_loss(c, e, "2025-08-01", "2025-11-30", "month")),
        (f"{code} Overview charts", lambda c, e=eid: bookcharts.charts(c, e, "2025-10", TODAY)),
        (f"{code} Balance sheet", lambda c, e=eid, b=b: finstatements.balance_sheet(c, e, b)),
        (f"{code} Customers and suppliers", lambda c, e=eid, a=a, b=b: receivables.balances(c, e, a, b)),
        (f"{code} Trial balance", lambda c, e=eid, a=a, b=b: books.trial_balance(c, e, a, b, rollup=True)),
    ]
REPORTS += [("All companies: Overview charts card", lambda c: overview.card(c, "charts", "2025-10", None, TODAY)),
            ("All companies: Overview charts card, a year before", lambda c: overview.card(c, "charts", "2024-10", None, TODAY)),
            ("All companies: Overview profit and loss card", lambda c: overview.card(c, "pl", "2025-10", None, TODAY))]

# ---------- the made-up books hold what the comparison needs ----------
first = run(lambda c: finstatements.profit_and_loss(c, RDA, "2025-04-01", "2026-01-20", "month"))
by = {col["label"]: i for i, col in enumerate(first["columns"])}
check("RDA's year has months with nothing in them, an account not in the chart, a comparative and the months adding up",
      first["figures"]["after_tax"][by["Jun 2025"]] == 0 and first["figures"]["after_tax"][by["Nov 2025"]] == 0
      and first["check"]["left_out"] == ["777-0000"] and first["comparative"]["shown"] and first["check"]["months_add_up"],
      (first["check"], first["comparative"]))
mid = run(lambda c: finstatements.profit_and_loss(c, RDB, "2025-01-01", "2025-12-31", "month"))
check("RDB's books start in the middle of its year: the months before its first opening can't be worked out",
      mid["figures"]["after_tax"][0] is None and mid["figures"]["after_tax"][7] is not None, mid["figures"]["after_tax"])
charts = run(lambda c: bookcharts.charts(c, RDC, "2025-10", TODAY))
check("RDC (kept here) has months with nothing in them in its charts",
      [m["income_sen"] for m in charts["months"] if m["month"] in ("2025-05", "2025-08")] == [0, 0], charts["months"][4:8])

# ---------- the same figures, every report ----------
for name, fn in REPORTS:
    with old_way():
        old = run(fn)
    new = run(fn)
    diff = [k for k in sorted(set(old) | set(new)) if old.get(k) != new.get(k)] if isinstance(old, dict) else old != new
    check(f"{name}: the same as worked out the old way, column by column", old == new, diff)

# ---------- each month is that month's profit and loss on its own ----------
for eid, code in ((RDA, "RDA"), (RDB, "RDB"), (RDC, "RDC")):
    a, b = PERIODS[eid]
    whole = run(lambda c: finstatements.profit_and_loss(c, eid, a, b, "month"))
    wrong = []
    for i, col in enumerate(whole["columns"]):
        if col["role"] != "month":
            continue
        alone = run(lambda c: finstatements.profit_and_loss(c, eid, col["from"], col["to"]))
        mine = {k: v[i] for k, v in whole["figures"].items()}
        theirs = {k: v[0] for k, v in alone["figures"].items()}
        if mine != theirs:
            wrong.append((col["label"], mine, theirs))
    check(f"{code}: each month of Profit and loss by month is the profit and loss account for that month alone", not wrong, wrong[:2])

# ---------- the books are read once per report ----------
for name, fn, want in [
        ("Profit and loss by month", lambda c: finstatements.profit_and_loss(c, RDA, "2025-04-01", "2026-01-20", "month"), [RDA]),
        ("the Overview charts of one company", lambda c: bookcharts.charts(c, RDA, "2025-10", TODAY), [RDA]),
        ("the balance sheet", lambda c: finstatements.balance_sheet(c, RDA, "2026-01-20"), [RDA]),
        ("the customers' and suppliers' balances", lambda c: receivables.balances(c, RDA, "2025-04-01", "2026-01-20"), [RDA]),
        ("the Overview's profit and loss card, All companies", lambda c: overview.card(c, "pl", "2025-10", None, TODAY), [RDA, RDB])]:
    with counted() as got:
        run(fn)
    check(f"{name} reads the books once per company", sorted(got) == sorted(want), got)

# ---------- a control account and kind are worked out once per account ----------
c = db.connect()
B = books._Books(c, RDA)
calls = []
original = B.ch.control
B.ch.control = lambda code: calls.append(code) or original(code)
for _ in range(3):
    B.control("300-C0001"), B.kind("300-C0001")
c.close()
check("the books work an account's control account out once, however often it is asked", calls.count("300-C0001") <= 1, calls)

if failures:
    print(f"\n{len(failures)} failed")
    sys.exit(1)
print("\nall passed")
