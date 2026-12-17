"""The budget's Excel as the approval sheet (approved 1 December 2026), on made-up records only. It downloads the file
as the Budget page's button does, reads it back cell by cell against the layout approved, and works its formulas out with
the small calculator in sheetcalc.py (no Excel or LibreOffice needed), comparing what they give with the Budget page's
own figures from the server. It checks:
  - the page set-up (portrait A4, one page wide, rows 12 and 13 repeated, the print area to the note column), the column
    widths, and nothing frozen or filtered, no picture;
  - the titles, the summary box, the two parts of the budget with their rows in order, their totals and balance blocks,
    and the other currencies apart: each cell's words, number, format, colour, borders and merges;
  - the sheet's totals, shortfall, fund requisition (suggested, with a half cent, or typed) and balances give the page's
    figures; with no balance, or one kept for another date, they read Not worked out until a balance is typed in;
  - a month with no stored budget, an empty part, a part with no dates, a bank named by its Bank or else its name, a
    stopped one, no ringgit account, a month that runs into the next year;
  - no bank details or account numbers anywhere in the file; text is never a formula and can't break the file;
  - the download is still marked in the audit trail.

Run: .venv\\Scripts\\python -m synthetic_tests.budget_excel_test
"""
import io
import json
import os
import random
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import date, datetime
from pathlib import Path
from xml.etree import ElementTree

tmp = Path(tempfile.mkdtemp(prefix="hrp-budget-excel-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from openpyxl import load_workbook  # noqa: E402

from hrp import budget, budgetexcel, config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.sheetcalc import ExcelError, Sheet  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

# Account numbers, payee bank details and references that must appear nowhere in any file.
SECRETS = ("551-000-123456", "551-000-654321", "551-000-777000", "661-000-888111", "771-000-222333",
           "SECRET-BANK 7788 9900 1122", "SECRET-REF-99887766", "SECRET-DETAIL 4455 6677")
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "TFN", "name": "Tessellate Fern Sdn Bhd", "accounts": [
        {"label": "Everyday money", "bank": "Kestrel Sample Bank", "number": SECRETS[0]},
        {"label": "Dollar jar", "bank": "Kestrel Sample Bank", "number": SECRETS[1], "currency": "USD"},
        {"label": "Singapore jar", "bank": "Kestrel Sample Bank", "number": SECRETS[2], "currency": "SGD"}]},
    {"code": "TMS", "name": "Tessellate Moss Sdn Bhd", "accounts": [{"label": "Moss current", "number": SECRETS[3]}]},
    {"code": "TLC", "name": "Tessellate Lichen Trading", "accounts": [
        {"label": "Dollar only", "bank": "Kestrel Sample Bank", "number": SECRETS[4], "currency": "USD"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(method, path, **kw):
    return getattr(c, method)(BASE + path, headers=H, **kw)


def j(method, path, expect=200, **kw):
    r = call(method, path, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:500])
    return r.get_json()


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


def write(why, *statements):
    con = db.connect()
    con.arm("user", "test: " + why)
    out = [con.execute(sql, args).lastrowid for sql, args in statements]
    con.commit()
    con.disarm()
    con.close()
    return out


meta = j("get", "/api/meta")
IDS = {e["code"]: e["id"] for e in meta["entities"]}
ACCT = {(e["code"], a["currency"]): a["id"] for e in meta["entities"] for a in e["accounts"]}
CODE = {v: k for k, v in IDS.items()}
TFN, TMS, TLC = IDS["TFN"], IDS["TMS"], IDS["TLC"]
MAIN, AT = "2031-11", "2031-11-20"


def pay(eid, desc, cat, amount, due, paid=None, cur="MYR", month=MAIN, payee=None):
    pid = j("post", "/api/payments", json={"entity_id": eid, "month": month, "description": desc, "category": cat, "amount": amount,
                                           "account_id": ACCT[(CODE[eid], cur)], "due_date": due, "paid_date": paid})["id"]
    if payee:
        write("the payment is of a recurring payment", ("UPDATE payments SET payee_id = ? WHERE id = ?", (payee, pid)))
    return pid


def payee(eid, name, cat, **more):
    return j("post", "/api/payees", json={"entity_id": eid, "name": name, "category": cat, "amount": 1, "due_day": 10,
                                          "account_id": ACCT[(CODE[eid], "MYR")], **more})["id"]


def add_line(eid, desc, amount, currency="MYR", month=MAIN):
    return j("post", "/api/budget/lines", json={"entity_id": eid, "month": month, "description": desc, "amount": amount,
                                                "currency": currency})["result"]


def patch(lid, **fields):
    j("patch", f"/api/budget/lines/{lid}", json=fields)


def header(eid, month=MAIN, **fields):
    j("post", "/api/budget/header", json={"entity_id": eid, "month": month, **fields})


def view(eid, month=MAIN, as_at=AT):
    return j("get", f"/api/budget?entity={eid}&month={month}" + (f"&as_at={as_at}" if as_at else ""))


def cash(eid, *lines_):
    """A made-up bank statement with these lines: (date, amount, payment id)."""
    sid = write("a statement", ("INSERT INTO statements (account_id, month, statement_date, imported_at, check_ok) VALUES (?, ?, ?, ?, 1)",
                                (ACCT[(CODE[eid], "MYR")], MAIN, f"{MAIN}-28", db.now())))[0]
    write("its lines", *[("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance, payment_id, status) "
                          "VALUES (?, ?, ?, 'TRANSFER TEST', ?, 0, ?, 'matched')", (sid, n, d, amt, pid))
                         for n, (d, amt, pid) in enumerate(lines_, 1)])


class Got:
    """One download: the response, the file's bytes, the sheet as read back from it, and the same workbook as built (for
    the styles of merged cells, which openpyxl doesn't read back), with the formulas worked out."""

    def __init__(self, eid, month=MAIN, as_at=AT):
        path = f"/api/export/budget.xlsx?entity_id={eid}&month={month}" + (f"&as_at={as_at}" if as_at else "")
        self.r = call("get", path)
        if self.r.status_code != 200:
            check(f"the budget's Excel downloads ({path})", False, (self.r.status_code, self.r.data[:300]))
            raise SystemExit(1)
        self.data = self.r.data
        self.wb = load_workbook(io.BytesIO(self.data))
        self.ws = self.wb.worksheets[0]
        with db.connect() as con:
            entity = con.execute("SELECT * FROM entities WHERE id = ?", (eid,)).fetchone()
            self.built = budgetexcel.budget_workbook(con, entity, month, as_at).worksheets[0]
        self.calc = Sheet(self.ws)

    def v(self, ref, typed=None):
        """What the cell shows, worked out; typed: values typed into the sheet first. An Excel error comes back as text."""
        try:
            return (Sheet(self.ws, typed) if typed else self.calc).value(ref)
        except ExcelError as x:
            return f"ERROR {x}"

    def f(self, ref):
        return self.calc.formula(ref)

    def merges(self):
        return {str(m) for m in self.ws.merged_cells.ranges}

    def heights(self):
        return {r: d.height for r, d in self.ws.row_dimensions.items() if d.height is not None}

    def text(self, ref):
        return self.ws[ref].value


def near(a, b):
    return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) < 0.005


def argb(colour):
    return None if colour is None else colour.rgb


def font(cell):
    return (cell.font.name, cell.font.sz, bool(cell.font.b), argb(cell.font.color))


def fill(cell):
    return argb(cell.fill.fgColor) if cell.fill.fill_type == "solid" else None


def sides(cell):
    b = cell.border
    return tuple(s.style for s in (b.left, b.right, b.top, b.bottom))


def align(cell):
    return (cell.alignment.horizontal, bool(cell.alignment.wrap_text))


def boxed(ws, first, last, top="medium", bottom="medium"):
    """The cells of B to H, rows first to last, whose borders aren't thin inside with medium at the sides and the top and
    bottom as given."""
    bad = []
    for r in range(first, last + 1):
        for col in "BCDEFGH":
            want = ("medium" if col == "B" else "thin", "medium" if col == "H" else "thin",
                    top if r == first else "thin", bottom if r == last else "thin")
            if sides(ws[f"{col}{r}"]) != want:
                bad.append((f"{col}{r}", sides(ws[f"{col}{r}"]), want))
    return bad


def colours(ws, first, last, want):
    return [(f"{col}{r}", fill(ws[f"{col}{r}"])) for r in range(first, last + 1) for col in "BCDEFGH" if fill(ws[f"{col}{r}"]) != want]


AMOUNT = '_-* #,##0.00_-;\\-* #,##0.00_-;_-* "-"??_-;_-@'
SIGNED = r"#,##0.00_);[Red]\(#,##0.00\)"  # brackets escaped: else it is built-in 40, drawn as the PC's settings say
RED, GOLD, GREEN, YELLOW, TOPC, BOTC = "FFFF0000", "FFFFD965", "FFC5E0B3", "FFFFFF00", "FFD8BCD6", "FF9CC2E5"

# ---------- the calculator the checks below rely on ----------
from openpyxl import Workbook  # noqa: E402

probe = Workbook().active
for ref, v in {"A1": 2.675, "A2": "words", "A3": None, "A4": 4, "B1": "=ROUND(A1,2)", "B2": "=SUM(A1:A4)", "B3": "=MAX(0,A4-10)",
               "B4": '=IF(ISNUMBER(A2),A2,"Not worked out")', "B5": "=IF(ISNUMBER(A3),1,2)", "B6": "=A2+1", "B7": "=AND(A4,1)",
               "B8": "=ROUND(15840.9*5/100-(5000-15840.9),2)", "B9": "=A3+A4*2"}.items():
    probe[ref] = v
probe["C1"] = "=1+1"
probe["C1"].data_type = "s"
calc = Sheet(probe)


def attempt(ref):
    try:
        return calc.value(ref)
    except ExcelError:
        return "refused"


check("the calculator: a half goes up as in Excel, SUM and MAX pass over text and empty cells, IF and ISNUMBER guard, "
      "arithmetic with text and any other function are refused, and text beginning with = stays text",
      [attempt(f"B{n}") for n in range(1, 10)] == [2.68, 6.675, 0, "Not worked out", 2, "refused", "refused", 11632.95, 8]
      and calc.value("C1") == "=1+1", [attempt(f"B{n}") for n in range(1, 10)])

# ---------- the main budget: every kind of row ----------
P_DIR = payee(TFN, "Director fee payee - sample", "director", gross=12000, allowance=350.5)
P_SAL = payee(TFN, "Quenby payee - sample", "salary", gross=4000)
P_STAT = payee(TFN, "Statutory payee - sample", "statutory", bank_details=SECRETS[5], reference=SECRETS[6])
P_WATER = payee(TFN, "Water payee - sample", "utility", gross=130, allowance=5, bank_details=SECRETS[5], reference=SECRETS[6])
director = pay(TFN, "Director fee - sample", "director", 10000, "2031-11-28", payee=P_DIR)
salary = pay(TFN, "Pay Quenby - sample", "salary", 3500, "2031-11-27", payee=P_SAL)
advice = pay(TFN, "Advice fee - sample", "consultant", 800, "2031-11-05", "2031-11-04")
epf = pay(TFN, "Fund contribution - sample", "statutory", 1200.30, "2031-12-15", payee=P_STAT)
rent = pay(TFN, "Rent - sample", "rental", 1500, "2031-12-28", "2031-11-06")  # due after everything, but paid before
cleared = pay(TFN, "Cleared amount - sample", "other", 60, "2031-11-12")
j("post", "/api/budget/setup", json={"entity_id": TFN, "month": MAIN})
lid = {r["description"]: r["id"] for r in view(TFN)["lines"]}
patch(lid["Cleared amount - sample"], amount="")
patch(lid["Fund contribution - sample"], details=SECRETS[7])
HOSTILE = "=1+1 typed\u0007 words\u000c - sample"
t_hostile = add_line(TFN, HOSTILE, 25.50)
add_line(TFN, "Blank typed - sample", None)
LONG = ("A long description of a made-up maintenance arrangement covering several visits across the quarter, the parts, "
        "the labour and the call-out fee agreed for both sites - sample")
add_line(TFN, LONG, 10)
t_top = add_line(TFN, "Typed at the top - sample", 100)
patch(t_top, section="top", gross=111, allowance=22)
add_line(TFN, "Dollar typed - sample", 12, "USD")
add_line(TFN, "Singapore typed - sample", 7.5, "SGD")
travel = pay(TFN, "Travel claim - sample", "claim", None, "2031-11-08", "2031-11-07")
pay(TFN, "Site claim - sample", "claim", 220.10, "2031-11-18")
water = pay(TFN, "Water - sample", "utility", 110, "2031-12-20", payee=P_WATER)
write("the water bill's amount is an estimate", ("UPDATE payments SET amount_is_estimate = 1 WHERE id = ?", (water,)))
fitting = pay(TFN, "Fitting works - sample", "other", 1000, "2031-11-09")
covered = pay(TFN, "Covered transfer - sample", "transfer", 300, "2031-11-16")
cash(TFN, ("2031-11-08", -400, fitting), ("2031-11-25", -600, fitting), ("2031-11-15", -300, covered))
pay(TFN, "Paid later - sample", "other", 75, "2031-11-11", "2031-11-24")
pay(TFN, "Overseas tool - sample", "other", 45, "2031-11-21", cur="USD")
abroad = pay(TFN, "Overseas paid - sample", "other", 30, "2031-11-10", "2031-11-10", cur="USD")
pay(TFN, "Money received - sample", "receipt", 999, "2031-11-05", "2031-11-05")
# A paid payment is on the sheet through its budget line (one with no line is left out once done).
for paid_one in (travel, covered, abroad):
    j("post", "/api/budget/lines", json={"entity_id": TFN, "month": MAIN, "payment_id": paid_one})
header(TFN, balance=5000, as_at=AT, buffer_pct=5)

page = view(TFN)
rows = page["lines"] + page["unlined"]
by_name = {r["description"]: r for r in rows}
g = Got(TFN)
ws, built = g.ws, g.built

check("the same route and file name, one sheet called Budget, and the download marked in the audit trail",
      f"TFN {MAIN} budget.xlsx" in g.r.headers.get("Content-Disposition", "") and g.wb.sheetnames == ["Budget"]
      and q("SELECT COUNT(*) AS n FROM audit_row WHERE op = 'event' AND tbl = 'read' AND row_key = 'budget export' AND entity_id = ?",
            (TFN,))[0]["n"] == 1,
      (g.r.headers.get("Content-Disposition"), g.wb.sheetnames))
ps, m = ws.page_setup, ws.page_margins
check("portrait A4, one page wide and as many tall as needed",
      (ps.orientation, ps.paperSize, ws.sheet_properties.pageSetUpPr.fitToPage, ps.fitToWidth, ps.fitToHeight) == ("portrait", 9, True, 1, 0),
      (ps.orientation, ps.paperSize, ps.fitToWidth, ps.fitToHeight))
check("margins 0.7 at the sides, 0.75 top and bottom", (m.left, m.right, m.top, m.bottom) == (0.7, 0.7, 0.75, 0.75), (m.left, m.right, m.top, m.bottom))
check("rows 12 and 13 repeat on later pages, and the print area runs from B to the note column",
      ws.print_title_rows == "$12:$13" and ws.print_area == "'Budget'!$B$1:$I$47", (ws.print_title_rows, ws.print_area))
widths = {k: ws.column_dimensions[k].width for k in "ABCDEFGHI"}
check("the column widths", widths == {"A": 2, "B": 4.3, "C": 53.3, "D": 10.9, "E": 10.1, "F": 13.3, "G": 10.9, "H": 10.4, "I": 26}, widths)
check("nothing frozen or filtered, no picture", ws.freeze_panes is None and ws.auto_filter.ref is None and not ws._images
      and not [n for n in zipfile.ZipFile(io.BytesIO(g.data)).namelist() if "media" in n or "drawing" in n])
fonts = {c_.coordinate: (c_.font.name, c_.font.sz) for row in built.iter_rows() for c_ in row if c_.value is not None}
check("Calibri throughout, 11 unless said", all(n == "Calibri" for n, _ in fonts.values())
      and {k for k, (_, s) in fonts.items() if s != 11} == {"B2", "B3", "F8", "B8", "B12", "B14", "F22", "I22", "B25", "F37", "I37"},
      sorted((k, v) for k, v in fonts.items() if v != ("Calibri", 11)))
def as_read(sheet_):
    return [[c_.value.date() if isinstance(c_.value, datetime) else c_.value for c_ in row] for row in sheet_.iter_rows()]


check("the file as downloaded is the workbook as built", as_read(ws) == as_read(built),
      [(a, b) for x, y in zip(as_read(ws), as_read(built)) for a, b in zip(x, y) if a != b][:6])


def file_styles(data):
    """{cell: (borders left, right, top, bottom; fill)} as the file itself holds them, merged cells too."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        sheet_xml = ElementTree.fromstring(z.read("xl/worksheets/sheet1.xml"))
        styles = ElementTree.fromstring(z.read("xl/styles.xml"))
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}

    def side(border, name):
        found = border.find(f"m:{name}", ns)
        return None if found is None else found.get("style")

    def colour(f):
        p = f.find("m:patternFill", ns)
        return p.find("m:fgColor", ns).get("rgb") if p is not None and p.get("patternType") == "solid" else None
    borders = [tuple(side(b, k) for k in ("left", "right", "top", "bottom")) for b in styles.find("m:borders", ns)]
    fills = [colour(f) for f in styles.find("m:fills", ns)]
    xfs = [(borders[int(x.get("borderId", 0))], fills[int(x.get("fillId", 0))]) for x in styles.find("m:cellXfs", ns)]
    return {x.get("r"): xfs[int(x.get("s", 0))] for x in sheet_xml.iter("{%s}c" % ns["m"])}


held = file_styles(g.data)
differ = [(c_.coordinate, held.get(c_.coordinate), (sides(c_), fill(c_))) for row in built.iter_rows() for c_ in row
          if held.get(c_.coordinate, ((None,) * 4, None)) != (sides(c_), fill(c_))]
check("...every cell's borders and colour are in the file, the merged cells' too", not differ
      and held.get("H12") == (("thin", "medium", "medium", "medium"), "FFFFD965")
      and held.get("B23") == (("medium", "thin", "thin", "medium"), "FFFFD965"), differ[:4] or (held.get("H12"), held.get("B23")))

with zipfile.ZipFile(io.BytesIO(g.data)) as z:
    ns_ = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    styles_ = ElementTree.fromstring(z.read("xl/styles.xml"))
    cells_ = ElementTree.fromstring(z.read("xl/worksheets/sheet1.xml")).iter("{%s}c" % ns_["m"])
    ids_ = [int(x.get("numFmtId", 0)) for x in styles_.find("m:cellXfs", ns_)]
    used_ids = {c_.get("r"): ids_[int(c_.get("s", 0))] for c_ in cells_}
    own_ = {int(x.get("numFmtId")): x.get("formatCode") for x in styles_.find("m:numFmts", ns_)}
local = {ref: n for ref, n in used_ids.items() if n and n not in own_}
check("every number format is written out in the file, none one Excel draws by the PC's regional settings: row 7's shortfall in "
      "brackets on every PC", not local and own_.get(used_ids.get("F7")) == SIGNED, (local, own_.get(used_ids.get("F7"))))

# rows 2 to 4
check("the company's full name and the title, across B to H, red bold 13, centred",
      (g.text("B2"), g.text("B3")) == ("Tessellate Fern Sdn Bhd", "Budget for Nov/Dec 2031") and {"B2:H2", "B3:H3"} <= g.merges()
      and all(font(built[r]) == ("Calibri", 13, True, RED) and align(built[r])[0] == "center" for r in ("B2", "B3")),
      (g.text("B2"), g.text("B3"), font(built["B2"])))
check("row 4 is empty for a stored budget", all(ws.cell(row=4, column=n).value is None for n in range(1, 10)))

# rows 5 to 11
labels = [g.text(f"B{r}") for r in range(5, 12)]
check("the summary's labels, the bank named by the account's Bank",
      labels == ["Balance as at 20.11.31 (Kestrel Sample Bank Account)", "Total Budget for Nov/Dec 2031",
                 "Balance / (Short Fall) of Kestrel Sample Bank", "Fund Requisition", None, None,
                 "Bank Balance after all budgeted disbursement"], labels)
check("...each across B to E, right aligned, bold; row 7 red; row 8 at 12",
      all(f"B{r}:E{r}" in g.merges() for r in range(5, 12))
      and all(align(built[f"B{r}"])[0] == "right" and built[f"B{r}"].font.b for r in range(5, 12))
      and font(built["B7"]) == ("Calibri", 11, True, RED) and font(built["B8"]) == ("Calibri", 12, True, None)
      and font(built["B5"]) == ("Calibri", 11, True, None), [font(built[f"B{r}"]) for r in range(5, 12)])
check("...the figures in F bold and centred, red on row 7, 12 on row 8",
      all(built[f"F{r}"].font.b and align(built[f"F{r}"])[0] == "center" for r in (5, 6, 7, 8, 11))
      and font(built["F7"])[3] == RED and font(built["F8"])[1] == 12, [font(built[f"F{r}"]) for r in (5, 6, 7, 8, 11)])
check("...the amount format, the signed one on row 7",
      [ws[f"F{r}"].number_format for r in (5, 6, 7, 8, 11)] == [AMOUNT, AMOUNT, SIGNED, AMOUNT, AMOUNT],
      [ws[f"F{r}"].number_format for r in (5, 6, 7, 8, 11)])
check("...G and H part of the box and empty, one box with a medium edge and thin lines inside",
      all(ws[f"{col}{r}"].value is None for col in "GH" for r in range(5, 12)) and not boxed(built, 5, 11), boxed(built, 5, 11)[:4])
check("...row 6 gold, rows 8 to 10 green, the others not coloured",
      not colours(built, 6, 6, GOLD) and not colours(built, 8, 10, GREEN) and not colours(built, 5, 5, None)
      and not colours(built, 7, 7, None) and not colours(built, 11, 11, None),
      colours(built, 6, 6, GOLD) + colours(built, 8, 10, GREEN))
check("...rows 9 and 10 empty", all(ws.cell(row=r, column=n).value is None for r in (9, 10) for n in range(1, 10)))

# rows 12 to 14
check("row 12: the title again across B to H, gold, bold 12, centred, wrapped",
      g.text("B12") == "Budget for Nov/Dec 2031" and "B12:H12" in g.merges() and font(built["B12"]) == ("Calibri", 12, True, None)
      and align(built["B12"]) == ("center", True) and not colours(built, 12, 12, GOLD), (g.text("B12"), font(built["B12"])))
heads = [g.text(f"{col}13") for col in "BCDEFGH"]
check("row 13: the column headings", heads == ["No.", "Description", "Gross", "Allowance/\nInsurances", "(RM) Net", "Sub Total\n(RM)",
                                              "Pymt to be\nmade on"], heads)
check("...bold, centred, wrapped, thin borders with a medium outer edge, no colour",
      all(built[f"{col}13"].font.b and align(built[f"{col}13"]) == ("center", True) for col in "BCDEFGH") and not boxed(built, 13, 13)
      and not colours(built, 13, 13, None), boxed(built, 13, 13))
for band, words, row in (("top", "SALARY & CLAIM PAYMENTS", 14), ("bottom", "STATUTORY & UTILITIES PAYMENTS", 25)):
    check(f"the {band} part's band: {words}, across B to H, yellow, bold 12, centred",
          g.text(f"B{row}") == words and f"B{row}:H{row}" in g.merges() and font(built[f"B{row}"]) == ("Calibri", 12, True, None)
          and align(built[f"B{row}"])[0] == "center" and not colours(built, row, row, YELLOW), (g.text(f"B{row}"), font(built[f"B{row}"])))

# the rows of the two parts: (description in the sheet, the page's row it is, gross, allowance, net, date)
D = date.fromisoformat
TOP = [("Director fee - sample", "Director fee - sample", 12000, 350.5, 10000, "2031-11-28"),
       ("Pay Quenby - sample", "Pay Quenby - sample", 4000, None, 3500, "2031-11-27"),
       ("Advice fee - sample - (Paid) RM 800.00", "Advice fee - sample", None, None, 0, "2031-11-04"),
       ("Travel claim - sample - (Paid)", "Travel claim - sample", None, None, 0, "2031-11-07"),
       ("Site claim - sample", "Site claim - sample", None, None, 220.10, "2031-11-18"),
       ("Typed at the top - sample", "Typed at the top - sample", 111, 22, 100, None)]
BOTTOM = [("Fund contribution - sample", "Fund contribution - sample", None, None, 1200.30, "2031-12-15"),
          ("Water - sample (EST)", "Water - sample", 130, 5, 110, "2031-12-20"),
          ("Rent - sample - (Paid) RM 1,500.00", "Rent - sample", None, None, 0, "2031-11-06"),
          ("Covered transfer - sample - (Paid) RM 300.00", "Covered transfer - sample", None, None, 0, "2031-11-16"),
          # a line made blank counts what its payment still has to pay, and says so (review R4)
          ("Cleared amount - sample" + budgetexcel.FROM_PAYMENT, "Cleared amount - sample", None, None, 60, "2031-11-12"),
          ("Fitting works - sample - (Paid) RM 400.00", "Fitting works - sample", None, None, 600, "2031-11-09"),
          ("Paid later - sample", "Paid later - sample", None, None, 75, "2031-11-11"),
          ("=1+1 typed words - sample", HOSTILE, None, None, 25.50, None),
          ("Blank typed - sample", "Blank typed - sample", None, None, "No amount set", None),
          (LONG, LONG, None, None, 10, None)]


def day_of(v):
    return v.date() if isinstance(v, datetime) else v


def part(got, first, expected, colour, label):
    """Checks a part's data rows from row first, cell by cell."""
    sheet_, made = got.ws, got.built
    texts = [sheet_[f"C{first + i}"].value for i in range(len(expected))]
    check(f"the {label} part's rows, in the sheet's order, each with what was paid or its estimate mark",
          texts == [e[0] for e in expected], texts)
    nets = [got.v(f"F{first + i}") for i in range(len(expected))]
    check(f"...Net: what is left to pay, 0 once done, No amount set in words ({label} part)", nets == [e[4] for e in expected], nets)
    gross = [(sheet_[f"D{first + i}"].value, sheet_[f"E{first + i}"].value) for i in range(len(expected))]
    check(f"...gross and allowance/insurances, blank when none ({label} part)", gross == [(e[2], e[3]) for e in expected], gross)
    days = [day_of(sheet_[f"H{first + i}"].value) for i in range(len(expected))]
    check(f"...the date to be paid on, or paid once done, as real dates; none for a typed line ({label} part)",
          days == [D(e[5]) if e[5] else None for e in expected], days)
    nums = [got.v(f"B{first + i}") for i in range(len(expected))]
    forms = [got.f(f"B{first + i}") for i in range(len(expected))]
    check(f"...numbered from 1, then each one more than the row above ({label} part)",
          nums == list(range(1, len(expected) + 1)) and forms == [None] + [f"=B{first + i}+1" for i in range(len(expected) - 1)], (nums, forms))
    last = first + len(expected) - 1
    styles = [(r, col) for r in range(first, last + 1) for col in "BCDEFGH"
              if not (align(made[f"{col}{r}"])[0] == {"B": "center", "C": "left", "H": "center"}.get(col, align(made[f"{col}{r}"])[0])
                      and (made[f"{col}{r}"].font.sz == 11) and bool(made[f"{col}{r}"].font.b) == (col in "DE"))]
    check(f"...B and H centred, C left and wrapped, gross and allowance bold ({label} part)", not styles
          and all(align(made[f"C{r}"]) == ("left", True) for r in range(first, last + 1)), styles[:6])
    formats = [(r, col, made[f"{col}{r}"].number_format) for r in range(first, last + 1) for col, want in
               (("D", AMOUNT), ("E", AMOUNT), ("F", AMOUNT), ("H", "dd/mm/yy")) if made[f"{col}{r}"].number_format != want]
    check(f"...in the amount format, the dates day first ({label} part)", not formats, formats[:6])
    bad = colours(made, first, last, colour) + [x for r in range(first, last + 1) for x in boxed(made, r, r, "thin", "thin")]
    check(f"...coloured, with thin borders and a medium edge at the left and right ({label} part)", not bad, bad[:6])
    page_nets = [by_name[e[1]]["net"] for e in expected]
    check(f"...each Net the Budget page's own for that row ({label} part)",
          [None if n == "No amount set" else n for n in nets] == page_nets
          and [by_name[e[1]]["section"] for e in expected] == [("top" if colour == TOPC else "bottom")] * len(expected), (nets, page_nets))


part(g, 15, TOP, TOPC, "top")
part(g, 26, BOTTOM, BOTC, "bottom")
in_sheet = [str(ws[f"C{r}"].value) for r in list(range(15, 21)) + list(range(26, 36))]


def sheet_rows_for(description):
    plain = description.replace("\u0007", "").replace("\u000c", "")  # as the sheet holds it
    return [n for n in in_sheet if n == plain or n.startswith((plain + " - (Paid)", plain + " (EST)", plain + budgetexcel.FROM_PAYMENT))]


ringgit = [r["description"] for r in rows if r["currency"] == "MYR"]
check("every ringgit row of the Budget page is in the sheet, once, and the sheet's parts hold no other",
      all(len(sheet_rows_for(d)) == 1 for d in ringgit) and len(in_sheet) == len(ringgit), [d for d in ringgit if len(sheet_rows_for(d)) != 1])
check("G holds the bottom part's sub total on its last row only",
      g.f("G35") == "=SUM(F26:F35)" and ws["G35"].number_format == AMOUNT
      and all(ws[f"G{r}"].value is None for r in list(range(15, 21)) + list(range(26, 35))), [ws[f"G{r}"].value for r in range(26, 36)])
for total, first, last in ((21, 15, 20), (36, 26, 35)):
    got = [g.text(f"{col}{total}") for col in "BCDEFGH"]
    check(f"the total row {total}: TOTAL, with gross, allowance and Net added up over the part's own rows",
          got == [None, "TOTAL", f"=SUM(D{first}:D{last})", f"=SUM(E{first}:E{last})", f"=SUM(F{first}:F{last})", None, None], got)
    check(f"...gold, bold, centred word, medium top and bottom (row {total})",
          not colours(built, total, total, GOLD) and not boxed(built, total, total)
          and all(built[f"{col}{total}"].font.b for col in "CDEF") and align(built[f"C{total}"])[0] == "center"
          and [built[f"{col}{total}"].number_format for col in "DEF"] == [AMOUNT] * 3, boxed(built, total, total)[:3])
for block, label, note in ((22, "Balance in Kestrel Sample Bank as at 30/11/31", "Balance as at 30/11/31"),
                           (37, "Balance in Kestrel Sample Bank as at 20/12/31", "Balance as at 20/12/31")):
    want = {f"{col}{block}:{col}{block + 1}" for col in "BCDEFGH"}
    check(f"the balance block at row {block}: each column merged over two rows, its words in C",
          want <= g.merges() and g.text(f"C{block}") == label and font(built[f"C{block}"]) == ("Calibri", 11, True, None)
          and align(built[f"C{block}"]) == ("center", True), (g.text(f"C{block}"), sorted(want - g.merges())))
    check(f"...gold with a medium top and bottom, the balance bold 14 in the amount format (row {block})",
          not colours(built, block, block, GOLD) and fill(built[f"F{block}"]) == GOLD and not boxed(built, block, block + 1)
          and font(built[f"F{block}"]) == ("Calibri", 14, True, None) and ws[f"F{block}"].number_format == AMOUNT,
          (font(built[f"F{block}"]), boxed(built, block, block + 1)[:3]))
    check(f"...its note beside it in red bold 14: {note}",
          g.text(f"I{block}") == note and font(built[f"I{block}"]) == ("Calibri", 14, True, RED), (g.text(f"I{block}"), font(built[f"I{block}"])))
check("the second balance date is the latest a bottom row is to be paid or was paid on, not a done row's later due date",
      str(g.text("C37")).endswith("20/12/31") and g.text("I11") == "Balance as of 20/12/31" and font(built["I11"]) == ("Calibri", 11, True, RED),
      (g.text("C37"), g.text("I11"), font(built["I11"])))
check("a blank row between the parts", all(ws.cell(row=24, column=n).value is None and ws.cell(row=39, column=n).value is None
                                          for n in range(1, 10)))

# heights
long_rows = {35: g.heights().get(35), 30: g.heights().get(30)}  # 30: the blank line's description, with what it counts
check("the row heights: 2 and 3 at 17.4, 4 at 18, 12 at 13.8, 13 at 43.2, the bands at 15.6, the blank row at 18.6, a long "
      "description's row taller, every other row left as it comes",
      {r: h for r, h in g.heights().items() if r not in long_rows} == {2: 17.4, 3: 17.4, 4: 18, 12: 13.8, 13: 43.2, 14: 15.6, 24: 18.6, 25: 15.6}
      and (long_rows[35] or 0) >= 45 and (long_rows[30] or 0) >= 30, g.heights())

# other currencies
other = [[g.text(f"{col}{r}") if col != "B" else g.v(f"B{r}") for col in "BCDEFG"] + [day_of(g.text(f"H{r}"))] for r in range(41, 48)]
check("the other currencies, after a blank row, under their own heading across B to H",
      g.text("B40") == "Other currencies (not included in the RM figures above)" and "B40:H40" in g.merges() and built["B40"].font.b,
      g.text("B40"))
check("...their columns", other[0] == ["No.", "Description", "Currency", None, "Amount to pay", None, "Date"], other[0])
check("...each row with its currency, what is left and its date, paid ones in their own currency's words, by currency",
      other[1:5] == [[1, "Singapore typed - sample", "SGD", None, 7.5, None, None],
                     [2, "Overseas paid - sample - (Paid) USD 30.00", "USD", None, 0, None, D("2031-11-10")],
                     [3, "Overseas tool - sample", "USD", None, 45, None, D("2031-11-21")],
                     [4, "Dollar typed - sample", "USD", None, 12, None, None]], other[1:5])
check("...numbered from 1 again", [g.f(f"B{r}") for r in range(42, 46)] == [None, "=B42+1", "=B43+1", "=B44+1"])
check("...and a total for each currency, adding up only its own rows",
      [[g.text(f"{col}{r}") for col in "BCDEF"] for r in (46, 47)] == [[None, "TOTAL", "SGD", None, "=SUM(F42:F42)"],
                                                                       [None, "TOTAL", "USD", None, "=SUM(F43:F45)"]]
      and near(g.v("F46"), page["totals"]["SGD"]) and near(g.v("F47"), page["totals"]["USD"]),
      ([[g.text(f"{col}{r}") for col in "BCDEF"] for r in (46, 47)], page["totals"]))
check("...in the amount format, dates day first, with borders", all(ws[f"F{r}"].number_format == AMOUNT for r in range(42, 48))
      and ws["H43"].number_format == "dd/mm/yy" and all(None not in sides(built[f"{col}{r}"]) for r in range(41, 48) for col in "BCDEFGH"))
check("...and nothing more", ws.max_row == 47 and all(ws.cell(row=r, column=1).value is None for r in range(1, 48)), ws.max_row)

check("no column about paying against the budget or linked payments",
      not [c_.value for row in ws.iter_rows() for c_ in row if isinstance(c_.value, str)
           and any(w in c_.value for w in ("Against budget", "Linked payment", "Counted as", "Details", "No budget line"))])


def leaks(got):
    with zipfile.ZipFile(io.BytesIO(got.data)) as z:
        everything = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
    return [s for s in SECRETS if s in everything]


check("the page has the payee's bank details and the line's, so the sheet had them to leave out",
      any(r.get("details") == SECRETS[7] for r in page["lines"]) and any(r.get("bank_details") == SECRETS[5] for r in page["unlined"]))
check("no bank details, reference or account number anywhere in the file", not leaks(g), leaks(g))
check("text beginning with = stays text, and a pasted control character is left out",
      ws["C33"].value == "=1+1 typed words - sample" and ws["C33"].data_type == "s", (ws["C33"].value, ws["C33"].data_type))
allowed = {c_ for c_ in g.calc.all_formulas()}
expected_formulas = ({f"B{r}" for r in list(range(16, 21)) + list(range(27, 36)) + [43, 44, 45]}
                     | {"F6", "F7", "F8", "F11", "D21", "E21", "F21", "F22", "D36", "E36", "F36", "G35", "F37", "F46", "F47"})
check("the only formulas are the sheet's own: the numbers, the totals, the summary and the balances", allowed == expected_formulas,
      sorted(allowed ^ expected_formulas))


# ---------- the sheet's figures are the page's ----------
def sums(got_page, section):
    mine = [r for r in got_page["lines"] + got_page["unlined"] if r["currency"] == "MYR" and r["section"] == section]
    return tuple(round(sum(r[k] or 0 for r in mine), 2) for k in ("gross", "allowance", "net"))


top_sums, bottom_sums = sums(page, "top"), sums(page, "bottom")
total = page["totals"]["MYR"]
used = page["requisition"]["used"]
check("the made-up figures make the suggestion end on half a cent, which Excel and the page both take up",
      round(total * 100) % 20 == 10 and used == page["requisition"]["suggested"] == 11695.95, (total, used))
check("gross, allowance and Net totals give each part's own, from the page's rows",
      all(near(g.v(f"{col}21"), want) for col, want in zip("DEF", top_sums))
      and all(near(g.v(f"{col}36"), want) for col, want in zip("DEF", bottom_sums)) and near(g.v("G35"), bottom_sums[2])
      and top_sums == (16111, 372.5, 13820.10), ([g.v(f"{col}{r}") for r in (21, 36) for col in "DEF"], top_sums, bottom_sums))
check("the balance is the one kept with the budget, written as a number", g.text("F5") == page["balance"] == 5000 and g.f("F5") is None, g.text("F5"))
check("Total Budget adds the two parts' totals and is what is still to pay in ringgit on the page",
      g.f("F6") == "=F21+F36" and near(g.v("F6"), total), (g.f("F6"), g.v("F6"), total))
check("Balance / (Short Fall) is the balance less the total: the page's shortfall, shown below 0",
      g.f("F7") == '=IF(ISNUMBER(F5),ROUND(F5-F6,2),"Not worked out")' and near(g.v("F7"), 5000 - total) and near(-g.v("F7"), page["funds_to_request"]),
      (g.f("F7"), g.v("F7"), page["funds_to_request"]))
check("with no figure typed, the fund requisition is a live formula with the saved buffer, giving the page's suggestion",
      g.f("F8") == '=IF(ISNUMBER(F7),MAX(0,ROUND(ROUND(F6*5/100-F7,6),2)),"Not worked out")' and near(g.v("F8"), used), (g.f("F8"), g.v("F8"), used))
check("Bank Balance after all disbursement adds the requisition to the shortfall",
      g.f("F11") == '=IF(ISNUMBER(F7),IF(ISNUMBER(F8),ROUND(F7+F8,2),"Not worked out"),"Not worked out")'
      and near(g.v("F11"), round(5000 - total + used, 2)), (g.f("F11"), g.v("F11")))
check("the first balance: the balance and the requisition less the salary and claim payments",
      g.f("F22") == '=IF(ISNUMBER(F5),IF(ISNUMBER(F8),ROUND(F5+F8-F21,2),"Not worked out"),"Not worked out")'
      and near(g.v("F22"), round(5000 + used - top_sums[2], 2)), (g.f("F22"), g.v("F22")))
check("the second: the first less the statutory and utility payments, the same as the balance after everything",
      g.f("F37") == '=IF(ISNUMBER(F22),ROUND(F22-F36,2),"Not worked out")' and near(g.v("F37"), g.v("F11"))
      and near(g.v("F37"), round(5000 + used - total, 2)), (g.f("F37"), g.v("F37")))
header(TFN, buffer_pct=2.5)
g25 = Got(TFN)
check("a buffer of 2.5% is in the formula as saved", g25.f("F8") == '=IF(ISNUMBER(F7),MAX(0,ROUND(ROUND(F6*2.5/100-F7,6),2)),"Not worked out")'
      and near(g25.v("F8"), view(TFN)["requisition"]["used"]), (g25.f("F8"), g25.v("F8")))
header(TFN, buffer_pct="")
g0 = Got(TFN)
check("no buffer: 0 in the formula, the requisition the exact shortfall",
      g0.f("F8") == '=IF(ISNUMBER(F7),MAX(0,ROUND(ROUND(F6*0/100-F7,6),2)),"Not worked out")' and near(g0.v("F8"), view(TFN)["funds_to_request"]),
      (g0.f("F8"), g0.v("F8")))
header(TFN, balance=90000, buffer_pct=5)
rich = Got(TFN)
check("a balance that covers everything: nothing to request, never below 0", rich.v("F8") == 0 == view(TFN)["requisition"]["used"]
      and near(rich.v("F7"), 90000 - total) and near(rich.v("F37"), 90000 - total), (rich.v("F8"), rich.v("F37")))
header(TFN, balance=5000)

# a fund requisition a person typed
header(TFN, requisition=20000.55)
typed_page = view(TFN)
t = Got(TFN)
check("a typed fund requisition is written as that number, never a formula or rounded",
      t.f("F8") is None and t.text("F8") == 20000.55 == typed_page["requisition"]["used"] and t.ws["F8"].number_format == AMOUNT, t.text("F8"))
check("...and the balances follow it", near(t.v("F11"), round(5000 - total + 20000.55, 2)) and near(t.v("F22"), round(5000 + 20000.55 - top_sums[2], 2))
      and near(t.v("F37"), t.v("F11")), (t.v("F11"), t.v("F22"), t.v("F37")))
header(TFN, requisition=0)
zero = Got(TFN)
check("...a typed 0 stays 0, not the suggestion", zero.text("F8") == 0 and zero.f("F8") is None and near(zero.v("F11"), 5000 - total), zero.text("F8"))
header(TFN, requisition=20000.55, balance="")

# no balance
none_page = view(TFN)
NW = "Not worked out"
t = Got(TFN)
check("no balance: F5 says Not entered", t.text("F5") == "Not entered" and none_page["balance"] is None and t.f("F5") is None, t.text("F5"))
check("...a typed requisition still shows, and nothing is worked out from a blank as 0",
      [t.v(x) for x in ("F7", "F8", "F11", "F22", "F37")] == [NW, 20000.55, NW, NW, NW], [t.v(x) for x in ("F7", "F8", "F11", "F22", "F37")])
header(TFN, requisition="")
t = Got(TFN)
check("...with none typed, the requisition isn't worked out either", [t.v(x) for x in ("F7", "F8", "F11", "F22", "F37")] == [NW] * 5,
      [t.v(x) for x in ("F7", "F8", "F11", "F22", "F37")])
check("...an empty F5 isn't taken as 0", [t.v(x, {"F5": None}) for x in ("F7", "F8", "F11", "F22", "F37")] == [NW] * 5,
      [t.v(x, {"F5": None}) for x in ("F7", "F8", "F11", "F22", "F37")])
into = {x: t.v(x, {"F5": 5000}) for x in ("F7", "F8", "F11", "F22", "F37")}
check("...a balance typed into the sheet works them all out, as the page does with it saved",
      near(into["F7"], 5000 - total) and near(into["F8"], 11695.95) and near(into["F11"], round(5000 - total + 11695.95, 2))
      and near(into["F22"], round(5000 + 11695.95 - top_sums[2], 2)) and near(into["F37"], into["F11"]), into)
check("...the totals are given all the same", near(t.v("F6"), none_page["totals"]["MYR"]) and near(t.v("F21"), top_sums[2]), t.v("F6"))

# a balance kept for another date
header(TFN, balance=5000, as_at=AT)
later_page = view(TFN, as_at="2031-11-26")
t = Got(TFN, as_at="2031-11-26")
check("a balance kept for another date: F5 says which, across F to H on two lines",
      t.text("F5") == "Not entered for this date: the balance kept is as at 20 Nov 2031" and "F5:H5" in t.merges()
      and align(t.built["F5"]) == ("center", True) and t.heights().get(5) == 30, (t.text("F5"), sorted(t.merges()), t.heights().get(5)))
check("...the box keeps its edges", not boxed(t.built, 5, 11), boxed(t.built, 5, 11)[:4])
# Paid later - sample is paid by then and has no line, so it is off the sheet and the rows below move up one.
check("...and no figure is worked out from it",
      [t.v(x) for x in ("F7", "F8", "F11", "F22", "F36")] == [NW] * 5 and later_page["funds_to_request"] is None,
      [t.v(x) for x in ("F7", "F8", "F11", "F22", "F36")])
check("...as at that date the rows and totals are the page's as at it, paid by then",
      near(t.v("F6"), later_page["totals"]["MYR"]) and later_page["totals"]["MYR"] == round(total - 600 - 75, 2)
      and "Fitting works - sample - (Paid) RM 1,000.00" in [t.ws[f"C{r}"].value for r in range(26, 36)]
      and t.text("B5") == "Balance as at 26.11.31 (Kestrel Sample Bank Account)", (t.v("F6"), later_page["totals"], t.text("B5")))
check("...a balance typed in works them out", near(t.v("F7", {"F5": 7000}), 7000 - later_page["totals"]["MYR"]), t.v("F7", {"F5": 7000}))

# text that could harm the file, in the company, the bank and a description
write("hostile names", ("UPDATE entities SET name = ? WHERE id = ?", ("=Fern\u0001 & <Co> Sdn Bhd", TFN)),
      ("UPDATE accounts SET bank = ? WHERE id = ?", ("=Kestrel\u001f Bank", ACCT[("TFN", "MYR")])),
      ("UPDATE budget_lines SET description = ? WHERE id = ?", ("#REF!\ufffe\u0000 typed", t_hostile)))
try:
    t = Got(TFN)
    got = (t.text("B2"), t.ws["B2"].data_type, t.text("B5"), t.text("C22"), t.ws["C33"].value, t.ws["C33"].data_type)
except Exception as x:  # the download or the reading of it broke
    got = repr(x)
check("a company, bank or description with a formula's =, an error's words or characters Excel can't hold stays plain text",
      got == ("=Fern & <Co> Sdn Bhd", "s", "Balance as at 20.11.31 (=Kestrel Bank Account)",
              "Balance in =Kestrel Bank as at 30/11/31", "#REF! typed", "s"), got)
write("the names put back", ("UPDATE entities SET name = ? WHERE id = ?", ("Tessellate Fern Sdn Bhd", TFN)),
      ("UPDATE accounts SET bank = ? WHERE id = ?", ("Kestrel Sample Bank", ACCT[("TFN", "MYR")])))

# ---------- a month with no stored budget, an empty part, and a year's end ----------
pay(TMS, "Moss director - sample", "director", 5000, "2031-12-28", month="2031-12")
claim_paid = pay(TMS, "Moss claim - sample", "claim", 50, "2031-12-02", "2031-12-03", month="2031-12")
moss_page = view(TMS, "2031-12", "2031-12-20")
n = Got(TMS, "2031-12", "2031-12-20")
check("a month with no stored budget says so in row 4, across B to H",
      n.text("B4") == "Not set up yet: worked out from the month's payments." and "B4:H4" in n.merges() and moss_page["stored"] is False,
      n.text("B4"))
check("a budget running into the next year is named for both",
      (n.text("B3"), n.text("B12"), n.text("B6")) == ("Budget for Dec 2031 / Jan 2032",) * 2 + ("Total Budget for Dec 2031 / Jan 2032",),
      (n.text("B3"), n.text("B6")))
check("a bank with nothing in Bank is named by the account's name",
      (n.text("B5"), n.text("B7"), n.text("C18")) == ("Balance as at 20.12.31 (Moss current Account)", "Balance / (Short Fall) of Moss current",
                                                      "Balance in Moss current as at 31/12/31"), (n.text("B5"), n.text("C18")))
check("its rows from the payments, in the sheet's order: still to pay and already paid",
      [(n.text(f"C{r}"), n.v(f"F{r}")) for r in (15, 16)] == [("Moss director - sample", 5000), ("Moss claim - sample - (Paid) RM 50.00", 0)],
      [(n.text(f"C{r}"), n.v(f"F{r}")) for r in (15, 16)])
check("...and no balance, so nothing worked out", n.text("F5") == "Not entered" and [n.v(x) for x in ("F7", "F8", "F11", "F18", "F24")] == [NW] * 5
      and near(n.v("F6"), moss_page["totals"]["MYR"]), (n.text("F5"), n.v("F6")))
empty = [n.text(f"{col}22") for col in "BCDEFGH"]
check("an empty part has one coloured row saying None, with no number, figure or sub total",
      empty == [None, "None", None, None, None, None, None] and not colours(n.built, 22, 22, BOTC) and not boxed(n.built, 22, 22, "thin", "thin"),
      empty)
check("...and its totals add up that row only, never the headings or themselves",
      [n.text(f"{col}23") for col in "DEF"] == ["=SUM(D22:D22)", "=SUM(E22:E22)", "=SUM(F22:F22)"] and n.v("F23") == 0,
      [n.text(f"{col}23") for col in "DEF"])
check("with no date in the bottom part, none is made up",
      (n.text("C24"), n.text("I24"), n.text("I11")) == ("Balance in Moss current after these payments", "Balance after all payments",
                                                        "Balance after all payments") and n.text("I18") == "Balance as at 31/12/31",
      (n.text("C24"), n.text("I24"), n.text("I11")))
check("no other currencies: no block for them", n.ws.max_row == 25 and n.ws.print_area == "'Budget'!$B$1:$I$25"
      and not [1 for row in n.ws.iter_rows() for c_ in row if str(c_.value).startswith("Other currencies")], (n.ws.max_row, n.ws.print_area))
check("the blank row between the parts keeps its height, and the second band its own", n.heights().get(20) == 18.6 and n.heights().get(21) == 15.6, n.heights())

# a bottom part with rows but no dates, and an empty top part
j("post", "/api/budget/setup", json={"entity_id": TMS, "month": "2031-10"})
add_line(TMS, "Typed only - sample", 50, month="2031-10")
header(TMS, "2031-10", balance=80, as_at="2031-10-15")
o = Got(TMS, "2031-10", None)
check("an empty top part says None, and its total adds up that row only",
      o.text("C15") == "None" and o.text("F16") == "=SUM(F15:F15)" and o.v("F16") == 0 and not colours(o.built, 15, 15, TOPC),
      (o.text("C15"), o.text("F16")))
check("a bottom part whose rows have no date: no date is made up, and the sub total still shows",
      (o.text("C21"), o.v("G21"), o.text("C23"), o.text("I23"), o.text("I11"))
      == ("Typed only - sample", 50, "Balance in Moss current after these payments", "Balance after all payments", "Balance after all payments"),
      [(r, o.text(f"C{r}"), o.text(f"G{r}"), o.text(f"I{r}")) for r in range(19, 26)])
check("the date of the balance kept with the budget is used when none is asked for, and the figures follow",
      o.text("B5") == "Balance as at 15.10.31 (Moss current Account)" and o.text("F5") == 80 and near(o.v("F7"), 30) and o.v("F8") == 0,
      (o.text("B5"), o.v("F7")))

# an exact suggestion ending on half a cent, on amounts large enough for Excel's binary arithmetic to fall just under it
j("post", "/api/budget/setup", json={"entity_id": TMS, "month": "2031-08"})
big_line = add_line(TMS, "Large typed - sample", 1, month="2031-08")
for still, bal, pct, want in ((275466.10, 315737.33, 15, 1048.69), (278004.05, 305675.78, 10, 128.68)):
    patch(big_line, amount=still)
    header(TMS, "2031-08", balance=bal, as_at="2031-08-15", buffer_pct=pct)
    big_page, big = view(TMS, "2031-08", "2031-08-15"), Got(TMS, "2031-08", "2031-08-15")
    check(f"half a cent on large amounts ({still:,.2f} to pay, {bal:,.2f} in the bank, {pct}%): the sheet works out the page's "
          f"{want:,.2f}, not a cent less, and the balances follow",
          big_page["requisition"]["used"] == want and near(big.v("F6"), still) and big.v("F8") == want
          and round(big.v("F11"), 2) == round(bal - still + want, 2) and round(big.v("F23"), 2) == round(bal - still + want, 2),
          (big_page["requisition"], big.f("F8"), big.v("F8"), big.v("F11"), big.v("F23")))
# many more of them, typed into the last download's own formula (10%): the total ends so that the exact figure is a half cent
wrong, tried = [], 0
for cents in range(90_000_005, 90_000_005 + 400 * 10, 10):  # a tenth of it ends on half a cent
    still, bal = cents / 100, (cents + cents // 10 - 100_000) / 100  # about 1,000 to request, on six figures
    want = budget.suggested_requisition({"MYR": still}, bal, 10)
    got_it = big.v("F8", {"F5": bal, "F6": still})
    tried += 1
    if got_it != want:
        wrong.append((still, bal, want, got_it))
check("...and so do 400 more made-up half cents, each typed into that sheet", tried == 400 and not wrong, (len(wrong), wrong[:3]))

# balances that come to nothing: exactly 0, which the sheet shows as -. Binary sums leave a tiny rest (-0.00 on the
# sheet) unless each difference is rounded to the cent, and near() would not see it
j("post", "/api/months/open", json={"entity_id": TMS, "month": "2031-07"})
write("only this check's own payments in that month", ("DELETE FROM payments WHERE entity_id = ? AND month = '2031-07'", (TMS,)))
for desc, cat, amount, due in (("Zero pay one - sample", "salary", 12215.18, 27), ("Zero pay two - sample", "salary", 9612.50, 28),
                               ("Zero advice - sample", "consultant", 4379.13, 20), ("Zero power - sample", "utility", 4798.01, 12),
                               ("Zero fund - sample", "statutory", 712.85, 15)):
    pay(TMS, desc, cat, amount, f"2031-07-{due:02d}", month="2031-07")
j("post", "/api/budget/setup", json={"entity_id": TMS, "month": "2031-07"})
header(TMS, "2031-07", balance=22144.69, as_at="2031-07-10")


def balances(got, typed=None):
    """The shortfall, the balance after everything and the two balance blocks, as the sheet works them out."""
    blocks = [f"F{r + 1}" for r in range(1, got.ws.max_row + 1) if got.ws[f"C{r}"].value == "TOTAL"][:2]
    return [got.v(x, typed) for x in ("F7", "F11", *blocks)]


zero_page = view(TMS, "2031-07", "2031-07-10")
z = Got(TMS, "2031-07", "2031-07-10")
got = balances(z)
check("with no buffer the suggestion is the shortfall, and the balance after everything and after the second part are exactly 0",
      zero_page["totals"]["MYR"] == 31717.67 and zero_page["requisition"]["used"] == 9572.98 == z.v("F8") and got[0] == -9572.98
      and got[1] == 0 and got[3] == 0, (zero_page["totals"], z.v("F8"), got))
got = balances(z, {"F5": 31717.67})
check("...a balance equal to the total leaves exactly 0 short and exactly 0 after everything", got[0] == 0 and got[1] == 0 and got[3] == 0
      and z.v("F8", {"F5": 31717.67}) == 0, got)
# many made-up sheets, typed into that sheet's own formulas: each of the four is the exact figure, to the last binary digit
tops = [r for r in range(1, z.ws.max_row + 1) if z.ws[f"C{r}"].value == "TOTAL"][:2]
rng = random.Random(2031)
wrong, tried = [], 0
for k in range(600):
    top_c, bottom_c = rng.randrange(1, 40_000_000), rng.randrange(1, 9_000_000)
    bal_c = (top_c + bottom_c, rng.randrange(0, top_c + bottom_c), top_c + bottom_c + rng.randrange(1, 500_000))[k % 3]
    got = balances(z, {"F5": bal_c / 100, f"F{tops[0]}": top_c / 100, f"F{tops[1]}": bottom_c / 100})
    short_c = bal_c - top_c - bottom_c
    asked_c = max(0, -short_c)
    want = [short_c / 100, (short_c + asked_c) / 100, (bal_c + asked_c - top_c) / 100, (short_c + asked_c) / 100]
    tried += 1
    if got != want:
        wrong.append((bal_c, top_c, bottom_c, got, want))
check("...and over 600 made-up sheets each of the four balances is exactly the figure to the cent, none a tiny rest",
      tried == 600 and not wrong, (len(wrong), wrong[:2]))

# a stopped ringgit account, and none
write("the ringgit account stopped", ("UPDATE accounts SET active = 0 WHERE id = ?", (ACCT[("TMS", "MYR")],)))
s = Got(TMS, "2031-12", "2031-12-20")
check("a stopped ringgit account is named as stopped", (s.text("B5"), s.text("B7"), s.text("C18")) == (
    "Balance as at 20.12.31 (Moss current (stopped) Account)", "Balance / (Short Fall) of Moss current (stopped)",
    "Balance in Moss current (stopped) as at 31/12/31") and s.text("I5") is None, (s.text("B5"), s.text("C18"), s.text("I5")))
pay(TLC, "Lichen overseas - sample", "utility", 80, "2031-11-22", cur="USD")
u = Got(TLC)
check("with no ringgit account, the bank is called bank and row 5's note says none is set up",
      u.text("B5") == "Balance as at 20.11.31 (bank Account)" and u.text("B7") == "Balance / (Short Fall) of bank"
      and u.text("I5") == "No ringgit account set up" and u.built["I5"].font.b and argb(u.built["I5"].font.color) == RED,
      (u.text("B5"), u.text("I5")))
check("...both parts empty, the other currency below, never in a ringgit figure",
      u.text("C15") == "None" and u.v("F6") == 0 and "Lichen overseas - sample" in [u.ws[f"C{r}"].value for r in range(20, u.ws.max_row + 1)]
      and [u.text(f"B{r}") for r in range(1, u.ws.max_row + 1)].count("Other currencies (not included in the RM figures above)") == 1,
      (u.text("C15"), u.v("F6")))
check("no bank details or account numbers in these files either", not [x for z in (n, o, s, u, g25, t) for x in leaks(z)],
      [x for z in (n, o, s, u) for x in leaks(z)])

# paid payments with no budget line: left out, unless they carry a gross or an allowance; the second balance date still counts them
LATER = "2032-03"
j("post", "/api/budget/setup", json={"entity_id": TFN, "month": LATER})
add_line(TFN, "Held rent - sample", 100, month=LATER)
header(TFN, LATER, balance=900, as_at="2032-03-17")
pay(TFN, "Gone claim - sample", "claim", 40, "2032-03-02", "2032-03-03", month=LATER)
pay(TFN, "Gone water - sample", "utility", 55, "2032-03-20", "2032-03-15", month=LATER)
pay(TFN, "Kept director - sample", "director", 70, "2032-03-04", "2032-03-05", month=LATER,
    payee=payee(TFN, "Kept director payee - sample", "director", gross=12000, allowance=350.5))
with db.connect() as con:
    later = budget.sheet(con, TFN, LATER, "2032-03-17")
shown = [r["description"] for rows in later["sections"].values() for r in rows]
check("a paid payment with no line is left off, one with a gross or allowance stays, and the figures still count them all",
      "Gone claim - sample" not in shown and "Gone water - sample" not in shown and "Kept director - sample" in shown
      and later["already_paid"]["MYR"]["total"] == 165, (shown, later["already_paid"]))
check("...and the second balance date still counts a row left off", later["bottom_date"] == "2032-03-15", later["bottom_date"])

if os.environ.get("HRP_KEEP_SHEETS"):  # for looking at a made-up sheet by hand
    (Path(os.environ["HRP_KEEP_SHEETS"]) / "main.xlsx").write_bytes(g.data)
    (Path(os.environ["HRP_KEEP_SHEETS"]) / "not-set-up.xlsx").write_bytes(n.data)
shutil.rmtree(tmp, ignore_errors=True)
if failures:
    print("\n%d failed: %s" % (len(failures), "; ".join(failures)))
    raise SystemExit(1)
print("\nbudget_excel_test: all passed")
