"""The budget as an Excel file, laid out as the budget sheet that goes for approval (approved 1 December 2026): the
company and the budget's two months, the bank balance with the total, the shortfall, the fund requisition and what is
left, then the salary and claim payments and the statutory and utility payments, each with its total and the balance left
after it, and any other currencies apart. Portrait A4, one page wide.

Every row and figure comes from budget.sheet(), the rows the Budget page shows. The totals, the shortfall, the suggested
fund requisition and the balances are formulas over the sheet's own cells, so they give the page's figures, and a balance
typed into the sheet works out what depends on it. While no balance counts, those formulas read Not worked out: a blank
is never taken as 0. A fund requisition a person typed is written as that number.

No bank details or account numbers go in the file. The bank is named by the company's ringgit account in Setup: nothing
about a company or a bank is fixed here. This builder has its own helpers and styles: reports.py's are the other
workbooks'."""
import calendar
import re
import textwrap
from datetime import date
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.properties import PageSetupProperties

from . import budget as stored, db

GOLD, GREEN, YELLOW, RED = "FFFFD965", "FFC5E0B3", "FFFFFF00", "FFFF0000"
ROW_COLOURS = {"top": "FFD8BCD6", "bottom": "FF9CC2E5"}
BANDS = {"top": "SALARY & CLAIM PAYMENTS", "bottom": "STATUTORY & UTILITIES PAYMENTS"}
AMOUNT = r'_-* #,##0.00_-;\-* #,##0.00_-;_-* "-"??_-;_-@'  # 0 shows as -
# The brackets are escaped, which shows the same: unescaped it is the text of Excel's built-in format 40, the file would
# keep only that number, and Excel would draw it by the PC's regional settings (a minus sign instead of brackets).
SIGNED = r"#,##0.00_);[Red]\(#,##0.00\)"
DAY = "dd/mm/yy"
WIDTHS = {"A": 2, "B": 4.3, "C": 53.3, "D": 10.9, "E": 10.1, "F": 13.3, "G": 10.9, "H": 10.4, "I": 26}
B, C, D, E, F, G, H, I = range(2, 10)  # the columns, by their letters
HEADERS = ("No.", "Description", "Gross", "Allowance/\nInsurances", "(RM) Net", "Sub Total\n(RM)", "Pymt to be\nmade on")
NOT_WORKED_OUT = "Not worked out"
NOT_ENTERED = "Not entered"
NO_AMOUNT = "No amount set"
FROM_PAYMENT = " (no budget amount: its payment's amount still to pay is counted)"
NOT_SET_UP = "Not set up yet: worked out from the month's payments."
OTHER_CURRENCIES = "Other currencies (not included in the RM figures above)"
LINE_CHARS = 50  # what fits on one line of the description column: a longer description gets a taller row
# Text Excel can't hold in a cell: openpyxl's own list, and the code points the file's XML can't carry either.
_UNHOLDABLE = re.compile(ILLEGAL_CHARACTERS_RE.pattern + r"|[\ud800-\udfff\ufffe\uffff]")


def _cents(sum_):
    """A formula's sum to the cent. Excel adds in binary, so a difference that comes to nothing can be left a tiny rest,
    which shows as -0.00 instead of - (and in red where the shortfall is)."""
    return f"ROUND({sum_},2)"


def _clean(text):
    return _UNHOLDABLE.sub("", text)


def _put(ws, row, col, value=None, *, size=11, bold=False, red=False, fmt=None, across=None, wrap=False, shrink=False):
    """One cell of the sheet, in Calibri. Text is cleaned of what Excel can't hold, and is never a formula."""
    c = ws.cell(row=row, column=col)
    if isinstance(value, str):
        c.value = _clean(value)
        c.data_type = "s"
    elif value is not None:
        c.value = value
    c.font = Font(name="Calibri", size=size, bold=bold, color=RED if red else None)
    if fmt:
        c.number_format = fmt
    c.alignment = Alignment(horizontal=across, vertical="center", wrap_text=wrap, shrink_to_fit=shrink)
    return c


def _formula(ws, row, col, text, **look):
    """A formula, made by this module from its own cell references and numbers only."""
    c = _put(ws, row, col, **look)
    c.value = text
    return c


def _blank(ws, first, last, **look):
    """Columns B to H of rows first to last, styled and empty until written."""
    for r in range(first, last + 1):
        for col in range(B, H + 1):
            _put(ws, r, col, **look)


def _fill(ws, first, last, colour):
    """Colours columns B to H of rows first to last."""
    paint = PatternFill("solid", fgColor=colour)
    for r in range(first, last + 1):
        for col in range(B, H + 1):
            ws.cell(row=r, column=col).fill = paint


def _box(ws, first, last, top="medium", bottom="medium"):
    """Columns B to H of rows first to last: thin lines inside, medium at the left and right, top and bottom as asked."""
    side = {k: Side(style=k) for k in ("thin", "medium")}
    for r in range(first, last + 1):
        for col in range(B, H + 1):
            ws.cell(row=r, column=col).border = Border(
                left=side["medium" if col == B else "thin"], right=side["medium" if col == H else "thin"],
                top=side[top if r == first else "thin"], bottom=side[bottom if r == last else "thin"])


def _merge(ws, first_row, first_col, last_row, last_col):
    """One cell over a range. Always before its cells are styled: merging clears every cell but the first."""
    ws.merge_cells(start_row=first_row, start_column=first_col, end_row=last_row, end_column=last_col)


def _day(iso):
    return date.fromisoformat(iso) if iso else None


def _short(day):
    return day.strftime("%d/%m/%y")


def period(month):
    """The two months a payroll month's budget runs over, as the sheet's title names them: Nov/Dec 2026, or across two
    years Dec 2026 / Jan 2027."""
    (y, m), (y2, m2) = (tuple(map(int, x.split("-"))) for x in (month, db.shift_month(month, 1)))
    first, second = calendar.month_abbr[m], calendar.month_abbr[m2]
    return f"{first}/{second} {y}" if y == y2 else f"{first} {y} / {second} {y2}"


def _bank(bank):
    """(what the sheet calls the company's ringgit bank, a note or None): the account's Bank in Setup, else its name; a
    stopped one said so."""
    for key, after in (("account", ""), ("stopped", " (stopped)")):
        a = bank.get(key)
        if a:
            return ((a["bank"] or "").strip() or a["label"]) + after, None
    return "bank", "No ringgit account set up"


def _words(row):
    """A row's description: (EST) while an unpaid payment with no line is an estimate; a line with no amount counted at
    what its payment still has to pay says so (review R4); what was actually paid by the balance date, without a figure
    when none is recorded."""
    text = row["description"] or ""
    if row["unpaid_estimate"]:
        text += " (EST)"
    if row.get("from_payment"):
        text += FROM_PAYMENT
    if row["in_paid"]:
        text += " - (Paid)" + ("" if row["paid_by"] is None else " " + db.money(row["paid_by"], row["currency"]))
    return text


def _description(ws, row, text):
    """A description, wrapped so a long one is never cut, with a taller row for it."""
    _put(ws, row, C, text, across="left", wrap=True)
    lines = sum(len(textwrap.wrap(part, LINE_CHARS)) or 1 for part in _clean(text).split("\n"))
    if lines > 1:
        ws.row_dimensions[row].height = min(409, 15 * lines)


def _item(ws, r, n, row):
    """What every row of the sheet shows: its number (1 on the first, then one more than the row above), description,
    what is left to pay (words, never a dash that would look paid, for a line with no amount) and its date."""
    if n:
        _formula(ws, r, B, f"=B{r - 1}+1", across="center")
    else:
        _put(ws, r, B, 1, across="center")
    _description(ws, r, _words(row))
    _put(ws, r, F, NO_AMOUNT if row["net"] is None else row["net"], fmt=AMOUNT, shrink=True)
    _put(ws, r, H, _day(row["date"]), fmt=DAY, across="center")


def _section(ws, band, name, rows):
    """One part of the budget from its band at row band: the coloured rows (one saying None when there are none) and the
    TOTAL row. Returns (first row, last row, total row)."""
    ws.row_dimensions[band].height = 15.6
    _merge(ws, band, B, band, H)
    _blank(ws, band, band, size=12, bold=True)
    _put(ws, band, B, BANDS[name], size=12, bold=True, across="center")
    _fill(ws, band, band, YELLOW)
    _box(ws, band, band, "thin", "thin")
    first = band + 1
    last = first + max(len(rows), 1) - 1
    total = last + 1
    _blank(ws, first, last)
    _fill(ws, first, last, ROW_COLOURS[name])
    for r in range(first, last + 1):
        _box(ws, r, r, "thin", "thin")
    if not rows:
        _description(ws, first, "None")
    for n, x in enumerate(rows):
        r = first + n
        _item(ws, r, n, x)
        for col, v in ((D, x["gross"]), (E, x["allowance"])):
            _put(ws, r, col, v, bold=True, fmt=AMOUNT, shrink=True)
    _blank(ws, total, total)
    _put(ws, total, C, "TOTAL", bold=True, across="center")
    for col, letter in ((D, "D"), (E, "E"), (F, "F")):
        _formula(ws, total, col, f"=SUM({letter}{first}:{letter}{last})", bold=True, fmt=AMOUNT, shrink=True)
    _fill(ws, total, total, GOLD)
    _box(ws, total, total)
    return first, last, total


def _balance_block(ws, first, label, formula, note):
    """The balance left after a part of the budget: two rows, each column merged over both, with its red note beside."""
    for col in range(B, H + 1):
        _merge(ws, first, col, first + 1, col)
    _blank(ws, first, first + 1)
    _put(ws, first, C, label, bold=True, across="center", wrap=True)
    _formula(ws, first, F, formula, size=14, bold=True, fmt=AMOUNT, shrink=True)
    _fill(ws, first, first + 1, GOLD)
    _box(ws, first, first + 1)
    _put(ws, first, I, note, size=14, bold=True, red=True, shrink=True)


def _other_currencies(ws, top, rows):
    """The rows in another currency from row top, never in a ringgit figure, with a total for each currency. Returns the
    block's last row."""
    currencies = list(dict.fromkeys(x["currency"] for x in rows))  # the rows come by currency, so each one's are together
    head, first = top + 1, top + 2
    end = first + len(rows) + len(currencies) - 1
    _merge(ws, top, B, top, H)
    _blank(ws, top, end)
    _put(ws, top, B, OTHER_CURRENCIES, bold=True, across="left")
    _box(ws, top, top, "medium", "thin")
    for col, text in zip(range(B, H + 1), ("No.", "Description", "Currency", None, "Amount to pay", None, "Date")):
        _put(ws, head, col, text, bold=True, across="center", shrink=True)
    for n, x in enumerate(rows):
        _item(ws, first + n, n, x)
        _put(ws, first + n, D, x["currency"], across="center")
    for i, cur in enumerate(currencies):
        r = first + len(rows) + i
        mine = [first + n for n, x in enumerate(rows) if x["currency"] == cur]
        _put(ws, r, C, "TOTAL", bold=True, across="center")
        _put(ws, r, D, cur, bold=True, across="center")
        _formula(ws, r, F, f"=SUM(F{mine[0]}:F{mine[-1]})", bold=True, fmt=AMOUNT, shrink=True)
    _box(ws, head, end, "thin", "medium")
    return end


def _summary(ws, s, month, bank, bank_note, top_total, bottom_total, second_day):
    """Rows 5 to 11: the balance, the total, the shortfall, the fund requisition and the balance after everything."""
    requisition = s["requisition"]
    percent = format(Decimal(str(requisition["buffer_pct"] or 0)).normalize(), "f")
    labels = {5: f"Balance as at {_day(s['as_at']).strftime('%d.%m.%y')} ({bank} Account)",
              6: f"Total Budget for {period(month)}", 7: f"Balance / (Short Fall) of {bank}", 8: "Fund Requisition",
              11: "Bank Balance after all budgeted disbursement"}
    # A balance kept for another date doesn't count: words say which date it is for, too long for column F alone.
    elsewhere = s["balance"] is None and s["saved_balance"] is not None and bool(s["saved_as_at"]) and s["saved_as_at"] != s["as_at"]
    for r in range(5, 12):
        _merge(ws, r, B, r, E)
    if elsewhere:
        _merge(ws, 5, F, 5, H)
        ws.row_dimensions[5].height = 30
    for r in range(5, 12):
        look = {"size": 12 if r == 8 else 11, "bold": True, "red": r == 7}
        _blank(ws, r, r, **look)
        _put(ws, r, B, labels.get(r), across="right", shrink=True, **look)

    figure = {"bold": True, "across": "center", "shrink": True, "fmt": AMOUNT}
    if elsewhere:
        _put(ws, 5, F, f"{NOT_ENTERED} for this date: the balance kept is as at {db.day_label(s['saved_as_at'])}",
             bold=True, across="center", wrap=True, fmt=AMOUNT)
    else:
        _put(ws, 5, F, NOT_ENTERED if s["balance"] is None else s["balance"], **figure)
    _formula(ws, 6, F, f"=F{top_total}+F{bottom_total}", **figure)
    _formula(ws, 7, F, f'=IF(ISNUMBER(F5),{_cents("F5-F6")},"{NOT_WORKED_OUT}")', **{**figure, "fmt": SIGNED, "red": True})
    if requisition["typed"] is not None:
        _put(ws, 8, F, requisition["typed"], size=12, **figure)  # as typed: never rounded or changed
    else:
        # Excel works in binary: what it carries over from F5-F6, on amounts in the hundred thousands, can leave an exact
        # half cent just under the half, and it would then round down where the page rounds up. With amounts and buffer
        # to the cent the exact figure has no more than 6 decimals, so rounding to 6 first only takes that away.
        _formula(ws, 8, F, f'=IF(ISNUMBER(F7),MAX(0,ROUND(ROUND(F6*{percent}/100-F7,6),2)),"{NOT_WORKED_OUT}")', size=12, **figure)
    _formula(ws, 11, F, f'=IF(ISNUMBER(F7),IF(ISNUMBER(F8),{_cents("F7+F8")},"{NOT_WORKED_OUT}"),"{NOT_WORKED_OUT}")', **figure)
    _fill(ws, 6, 6, GOLD)
    _fill(ws, 8, 10, GREEN)
    _box(ws, 5, 11)
    if bank_note:
        _put(ws, 5, I, bank_note, bold=True, red=True, shrink=True)
    _put(ws, 11, I, f"Balance as of {second_day}" if second_day else "Balance after all payments", bold=True, red=True, shrink=True)


def _print_setup(ws, last):
    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0  # as many pages tall as the rows need
    ws.page_margins = PageMargins(left=0.7, right=0.7, top=0.75, bottom=0.75)
    ws.print_title_rows = "12:13"  # the title band and the column headings, again on each later page
    ws.print_area = f"B1:I{last}"


def budget_workbook(con, entity, month, as_at=None):
    """The month's budget as the approval sheet: the stored budget (its lines and the payments with no line), or for a
    month with no stored budget its payments, as at a date (None: budget.default_as_at)."""
    s = stored.sheet(con, entity["id"], month, as_at)
    bank, bank_note = _bank(s["bank"])
    title = f"Budget for {period(month)}"
    wb = Workbook()
    ws = wb.active
    ws.title = "Budget"
    for letter, width in WIDTHS.items():
        ws.column_dimensions[letter].width = width

    for r, text in ((2, entity["name"]), (3, title)):
        _merge(ws, r, B, r, H)
        _put(ws, r, B, text, size=13, bold=True, red=True, across="center", shrink=True)
        ws.row_dimensions[r].height = 17.4
    ws.row_dimensions[4].height = 18
    if not s["stored"]:
        _merge(ws, 4, B, 4, H)
        _put(ws, 4, B, NOT_SET_UP, across="center")

    ws.row_dimensions[12].height = 13.8
    _merge(ws, 12, B, 12, H)
    _blank(ws, 12, 12, size=12, bold=True)
    _put(ws, 12, B, title, size=12, bold=True, across="center", wrap=True)
    _fill(ws, 12, 12, GOLD)
    _box(ws, 12, 12)
    ws.row_dimensions[13].height = 43.2
    for col, text in zip(range(B, H + 1), HEADERS):
        _put(ws, 13, col, text, bold=True, across="center", wrap=True)
    _box(ws, 13, 13)

    # The two parts, each with the balance left after it. The summary above them adds up their cells.
    _, _, top_total = _section(ws, 14, "top", s["sections"]["top"])
    year, number = map(int, month.split("-"))
    first_day = _short(date(year, number, calendar.monthrange(year, number)[1]))  # the payroll month's last day
    first_block = top_total + 1
    _balance_block(ws, first_block, f"Balance in {bank} as at {first_day}",
                   f'=IF(ISNUMBER(F5),IF(ISNUMBER(F8),{_cents(f"F5+F8-F{top_total}")},"{NOT_WORKED_OUT}"),"{NOT_WORKED_OUT}")',
                   f"Balance as at {first_day}")
    ws.row_dimensions[first_block + 2].height = 18.6

    first, last, bottom_total = _section(ws, first_block + 3, "bottom", s["sections"]["bottom"])
    if s["sections"]["bottom"]:
        _formula(ws, last, G, f"=SUM(F{first}:F{last})", fmt=AMOUNT, shrink=True)
    # The latest day among the bottom part's payments still to pay or paid. With no date among them, none is made up.
    dates = [x["date"] for x in s["sections"]["bottom"] if x["date"] and (x["net"] != 0 or x["in_paid"] or x["done"])]
    second_day = _short(_day(max(dates))) if dates else None
    second_block = bottom_total + 1
    _balance_block(ws, second_block, f"Balance in {bank} as at {second_day}" if second_day else f"Balance in {bank} after these payments",
                   f'=IF(ISNUMBER(F{first_block}),{_cents(f"F{first_block}-F{bottom_total}")},"{NOT_WORKED_OUT}")',
                   f"Balance as at {second_day}" if second_day else "Balance after all payments")
    end = second_block + 1
    if s["other"]:
        end = _other_currencies(ws, end + 2, s["other"])

    _summary(ws, s, month, bank, bank_note, top_total, bottom_total, second_day)
    _print_setup(ws, end)
    return wb
