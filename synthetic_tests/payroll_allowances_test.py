"""Allowances as wages on the payroll workbook check (review R14: hrp/payrollcheck.py, update 54 and the Payroll check
page), on made-up workbooks only.

Before R14 every column whose heading held "allowance" was read into one figure (the last one won) and EPF, SOCSO, EIS
and SKBBK were worked out on the basic salary alone, as if every allowance were the transport allowance: a company paying
a fixed or attendance allowance had every right contribution flagged "Fix before paying". Checked here:
- each allowance column is read on its own, by its heading as written, on the payslips and the Summary; net pay, the
  Summary's TOTAL and the year to date take them all added up;
- by default a transport or travelling allowance is left out of wages and every other allowance counted, so right
  figures on basic + Fixed + Attendance give nothing to fix, and each statutory line names the wages used;
- figures worked out on the basic alone (an allowance that counts left out) are to fix, naming the wages;
- the company's setting, per heading and per kind of wages, changes what is checked; foreign workers use the same wages;
- a heading never set gets one note saying what was assumed;
- a workbook with one Transport Allowance column checks as before (wages of the basic alone, the words as before);
- headings that differ between tables check as before: the monthly table's "Allowance" under the pay row's "Transport
  Allowance" is still compared, and payslips' "Allowance" with the Summary's "Transport Allowance" takes the Summary
  heading's setting; a Total Allowance column adds the others up and is never counted again (wages, net pay, TOTAL);
- the route: the page lists each heading with its two ticks; a change is one save with one entry in the audit trail, an
  activity line with no pay figure, the month's workbook checked again, and Undo; a filed month's check stays as it was.

Every name, IC number and amount is made up. Run: .venv\\Scripts\\python -m synthetic_tests.payroll_allowances_test
"""
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-payroll-allowances-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from openpyxl import Workbook  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

from hrp import audit, config, db, payrollcheck as pc, undo  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    print(f"PASS {name}")


# ---------- a made-up workbook: one payslip per person and a Summary, each allowance in a column of its own ----------

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEPT", "OCT", "NOV", "DEC"]
THREE = ["Transport Allowance", "Fixed Allowance", "Attendance Allowance"]


def figures(p, epf_from, socso_from, foreign=False):
    """The right EPF, SOCSO, EIS and SKBBK (ringgit) for a person, on the basic and the allowances named."""
    epf_w = pc.sen(p["basic"]) + sum(pc.sen(p["allow"].get(h, 0)) for h in epf_from)
    soc_w = pc.sen(p["basic"]) + sum(pc.sen(p["allow"].get(h, 0)) for h in socso_from)
    ee, er = pc.epf_expected(epf_w, foreign=foreign)
    s_er, s_ee = pc.socso_expected(soc_w, second=foreign)
    e_er, e_ee = pc.eis_expected(soc_w)
    sk = pc.five_sen(pc.skbbk_expected(soc_w))
    return {"epf": ee / 100, "er_epf": er / 100, "socso": pc.five_sen(s_ee) / 100, "er_socso": pc.five_sen(s_er) / 100,
            "eis": 0 if foreign else pc.five_sen(e_ee) / 100, "er_eis": 0 if foreign else pc.five_sen(e_er) / 100,
            "skbbk": sk / 100, "pcb": p.get("pcb", 0)}


def build(people, headings, table=None, summary=None, total=None, typed_oct=None):
    """The workbook as bytes, each formula's value saved beside it as Excel saves it. people: [{sheet, name, nric,
    basic, allow {heading: amount}, fig {epf, er_epf, socso, er_socso, eis, er_eis, skbbk, pcb}}]. table, summary:
    {heading: heading written instead} in the monthly table and on the Summary; total: the heading (in headings) of a
    column adding up the other allowances, which net pay, the TOTAL and the year to date then take instead of them;
    typed_oct: {heading: amount} typed in the monthly table's October row in place of the link to the pay row."""
    table, summary = table or {}, summary or {}
    wb, values = Workbook(), {}
    wb.remove(wb.active)
    keys = ["basic", "epf", "socso", "eis", "skbbk", "pcb", "total_ded", *headings, "net", "er_epf", "er_socso", "er_eis"]
    col = {k: get_column_letter(3 + i) for i, k in enumerate(keys)}  # the payslip's pay table from column C
    al = [col[total]] if total else [col[h] for h in headings]

    def f(ws, ref, formula, value):
        ws[ref] = formula
        values[(ws.title, ref)] = value
    for p in people:
        ws = wb.create_sheet(p["sheet"])
        ws["D1"] = "Sample Trading Sdn Bhd"
        ws["C8"], ws["D8"] = "Month :", "October 2026"
        ws["C9"], ws["D9"] = "Name :", p["name"]
        ws["L8"], ws["M8"] = "NRIC No :", p["nric"]
        for hrow in (13, 38):
            ws[f"{col['basic']}{hrow}"] = "Basic \nSalary"
            ws[f"{col['epf']}{hrow}"] = "Employee Deductions"
            ws[f"{col['total_ded']}{hrow}"] = "Total \nDeduction"
            for h in headings:
                ws[f"{col[h]}{hrow}"] = table.get(h, h) if hrow == 38 else h
            ws[f"{col['net']}{hrow}"] = "Net Pay"
            ws[f"{col['er_epf']}{hrow}"] = "Employer Contributions"
            for k, t in (("epf", "EPF"), ("socso", "SOCSO"), ("eis", "EIS"), ("skbbk", "SKBBK"), ("pcb", "PCB"),
                         ("er_epf", "EPF"), ("er_socso", "SOCSO"), ("er_eis", "EIS")):
                ws[f"{col[k]}{hrow + 1}"] = t
        ws["B38"] = "Month"
        fig = p["fig"]
        ded = round(sum(fig[k] for k in ("epf", "socso", "eis", "skbbk", "pcb")), 2)
        allow = round(sum(p["allow"].get(h, 0) for h in headings if h != total), 2)
        net = round(p["basic"] - ded + allow, 2)
        val = {"basic": p["basic"], **fig, "total_ded": ded, "net": net, **{h: p["allow"].get(h, 0) for h in headings}}
        if total:
            val[total] = p["allow"].get(total, allow)
        for k in keys:
            if k == total:
                f(ws, f"{col[k]}17", "=" + "+".join(f"{col[h]}17" for h in headings if h != total), val[k])
            elif k == "total_ded":
                f(ws, f"{col[k]}17", f"=SUM({col['epf']}17:{col['pcb']}17)", ded)
            elif k == "net":
                f(ws, f"{col[k]}17", f"={col['basic']}17-{col['total_ded']}17" + "".join(f"+{c}17" for c in al), net)
            else:
                ws[f"{col[k]}17"] = val[k]
        # The monthly table: only October has pay (they joined this month), linked to the pay row; Total adds the months.
        for i, m in enumerate(MONTHS):
            ws[f"B{40 + i}"] = m
        for k in keys:
            if typed_oct and k in typed_oct:
                ws[f"{col[k]}49"] = typed_oct[k]
                f(ws, f"{col[k]}52", f"=SUM({col[k]}40:{col[k]}51)", typed_oct[k])
                continue
            f(ws, f"{col[k]}49", f"={col[k]}17", val[k])
            f(ws, f"{col[k]}52", f"=SUM({col[k]}40:{col[k]}51)", val[k])
        ws["B52"] = "Total"
        # The year-to-date box: its Allowance line adds every allowance column's Total.
        ws["S22"] = "YTD Income and Employee Deductions"
        for i, (lab, form, v) in enumerate((("Gross Pay", f"={col['basic']}52", p["basic"]),
                                            ("Allowance", "=" + "+".join(f"{c}52" for c in al), val[total] if total else allow),
                                            ("Net Pay", f"={col['net']}52", net), ("Employee EPF", f"={col['epf']}52", fig["epf"]),
                                            ("Employee SOCSO", f"={col['socso']}52", fig["socso"]), ("Employee EIS", f"={col['eis']}52", fig["eis"]),
                                            ("Employee SKBBK", f"={col['skbbk']}52", fig["skbbk"]), ("Employee PCB", f"={col['pcb']}52", fig["pcb"]))):
            ws[f"S{23 + i}"] = lab
            f(ws, f"U{23 + i}", form, v)
    # The Summary: No., NAME, NRIC, Basic, the deductions, Net, each allowance, TOTAL, the employer's and the totals.
    ws = wb.create_sheet("Summary")
    ws["B2"], ws["B4"] = "Sample Trading Sdn Bhd", "SALARY FOR THE MONTH OF OCTOBER 2026"
    S = ["no", "name", "x", "nric", "basic", "epf", "socso", "eis", "skbbk", "pcb", "total_ded", "net", *headings, "pay_total",
         "er_epf", "er_socso", "er_eis", "tot_epf", "tot_socso", "tot_skbbk", "tot_eis"]
    sc = {k: get_column_letter(2 + i) for i, k in enumerate(S)}
    for k, t in (("no", "No."), ("name", "NAME"), ("nric", "NRIC NO."), ("basic", "Basic"), ("epf", "D E D U C T I O N"),
                 ("net", "Net"), ("pay_total", "TOTAL"), ("er_epf", "E M P L O Y E R"), ("tot_epf", "T O T A L"),
                 *((h, summary.get(h, h)) for h in headings)):
        ws[f"{sc[k]}6"] = t
    for k, t in (("epf", "KWSP"), ("socso", "Socso"), ("eis", "EIS"), ("skbbk", "SKBBK"), ("pcb", "e-PCB"), ("total_ded", "Total"),
                 ("er_epf", "KWSP"), ("er_socso", "Socso"), ("er_eis", "EIS"), ("tot_epf", "KWSP"), ("tot_socso", "SOCSO"),
                 ("tot_skbbk", "SKBBK"), ("tot_eis", "EIS")):
        ws[f"{sc[k]}7"] = t
    sums = {k: 0 for k in S}
    for i, p in enumerate(people):
        r, s, fig = 8 + i, p["sheet"], p["fig"]
        v = {"basic": p["basic"], **fig, **{h: p["allow"].get(h, 0) for h in headings}}
        if total:
            v[total] = round(sum(v[h] for h in headings if h != total), 2)
        v["total_ded"] = round(sum(fig[k] for k in ("epf", "socso", "eis", "skbbk", "pcb")), 2)
        v["net"] = round(p["basic"] - v["total_ded"], 2)
        v["pay_total"] = round(v["net"] + (v[total] if total else sum(v[h] for h in headings)), 2)
        v.update(tot_epf=round(fig["er_epf"] + fig["epf"], 2), tot_socso=round(fig["er_socso"] + fig["socso"], 2),
                 tot_skbbk=fig["skbbk"], tot_eis=round(fig["er_eis"] + fig["eis"], 2))
        ws[f"{sc['no']}{r}"] = i + 1
        f(ws, f"{sc['name']}{r}", f"={s}!D9", p["name"])
        f(ws, f"{sc['nric']}{r}", f"={s}!M8", p["nric"])
        for k in ("basic", "epf", "socso", "eis", "skbbk", "pcb", *headings, "er_epf", "er_socso", "er_eis"):
            f(ws, f"{sc[k]}{r}", f"={s}!{col[k]}17", v[k])
        f(ws, f"{sc['total_ded']}{r}", f"=SUM({sc['epf']}{r}:{sc['pcb']}{r})", v["total_ded"])
        f(ws, f"{sc['net']}{r}", f"={sc['basic']}{r}-{sc['total_ded']}{r}", v["net"])
        f(ws, f"{sc['pay_total']}{r}", f"={sc['net']}{r}+{sc[total]}{r}" if total else f"=SUM({sc['net']}{r}:{sc[headings[-1]]}{r})",
          v["pay_total"])
        f(ws, f"{sc['tot_epf']}{r}", f"=+{sc['er_epf']}{r}+{sc['epf']}{r}", v["tot_epf"])
        f(ws, f"{sc['tot_socso']}{r}", f"=+{sc['er_socso']}{r}+{sc['socso']}{r}", v["tot_socso"])
        f(ws, f"{sc['tot_skbbk']}{r}", f"={sc['skbbk']}{r}", v["tot_skbbk"])
        f(ws, f"{sc['tot_eis']}{r}", f"=+{sc['er_eis']}{r}+{sc['eis']}{r}", v["tot_eis"])
        for k in sums:
            sums[k] = round(sums[k] + (v.get(k) or 0), 2)
    t = 8 + len(people)
    ws[f"B{t}"] = "Total"
    for k in S[4:]:
        f(ws, f"{sc[k]}{t}", f"=SUM({sc[k]}8:{sc[k]}{t - 1})", sums[k])
    buf = io.BytesIO()
    wb.save(buf)
    return inject(buf.getvalue(), wb.sheetnames, values)


def inject(data, names, values):
    """Writes each formula's value into the saved file, as Excel saves it."""
    zin, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    zout = zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED)
    for item in zin.infolist():
        body = zin.read(item.filename)
        m = re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", item.filename)
        if m:
            title = names[int(m.group(1)) - 1]

            def put(mm):
                v = values.get((title, mm.group(1)))
                if v is None:
                    return mm.group(0)
                t = ' t="str"' if isinstance(v, str) else ""
                return f'<c r="{mm.group(1)}"{mm.group(2)}{t}><f>{mm.group(3)}</f><v>{v}</v></c>'
            body = re.sub(r'<c r="([A-Z]+\d+)"([^>]*)><f>(.*?)</f><v\s*/></c>', put, body.decode("utf-8")).encode("utf-8")
        zout.writestr(item, body)
    zout.close()
    return out.getvalue()


def person(sheet, name, nric, basic, **allow):
    return {"sheet": sheet, "name": name, "nric": nric, "basic": basic,
            "allow": {h: allow.get(re.sub(r"\W", "", h.split()[0]).lower(), 0) for h in THREE}}


P = person("SP", "Staff P", "900315-14-1235", 2000, transport=150, fixed=300, attendance=100)
Q = person("SQ", "Staff Q", "880620-10-4321", 3500, transport=200, fixed=500)
R = person("SR", "Staff R", "920101-08-5678", 4800, attendance=250)  # EPF wages over RM 5,000: the employer's 12%
COUNTED = ["Fixed Allowance", "Attendance Allowance"]  # the default: everything but the transport allowance


def staff(*people, epf_from=COUNTED, socso_from=COUNTED, foreign=()):
    return [dict(p, fig=figures(p, epf_from, socso_from, p["sheet"] in foreign)) for p in people]


def groups(rep):
    return {g["key"]: g for g in rep["groups"]}


def fixes(rep, kinds=("epf", "socso", "eis", "skbbk")):
    return [(g["key"], f["kind"], f["cell"]) for g in rep["groups"] for f in g["findings"] if f["severity"] == "fix" and f["kind"] in kinds]


# ---------- 1. three allowance columns, the figures right on basic + Fixed + Attendance ----------

RIGHT = build(staff(P, Q, R), THREE)
rep = pc.check(RIGHT, "2026-10", "right.xlsx")
g = groups(rep)
check("each allowance column is read on its own, by its heading as written",
      pc.read_person(pc.Sheet(*[x["SP"] for x in pc.open_workbook(RIGHT)[:2]]))["names"]
      == {"a:transportallowance": "Transport Allowance", "a:fixedallowance": "Fixed Allowance", "a:attendanceallowance": "Attendance Allowance"})
check("right figures on basic + Fixed + Attendance: nothing to fix (before R14 every EPF, SOCSO and EIS here was to fix)",
      rep["counts"]["fix"] == 0 and not fixes(rep, ("epf", "socso", "eis", "skbbk", "pay_row_sum", "ytd", "summary_sum")),
      [(x["key"], f["kind"], f["cell"], f["what"]) for x in rep["groups"] for f in x["findings"] if f["severity"] == "fix"])
check("each statutory line names the wages used",
      "EPF: under 60; on EPF wages of RM 2,400.00 (basic RM 2,000.00 + Fixed Allowance RM 300.00 + Attendance Allowance RM 100.00): "
      "RM 264.00 employee, RM 312.00 employer." in g["SP"]["lines"]
      and any(ln.startswith("SOCSO: first category assumed; on SOCSO wages of RM 2,400.00 (basic RM 2,000.00 + Fixed Allowance "
                            "RM 300.00 + Attendance Allowance RM 100.00); band midpoint") for ln in g["SP"]["lines"]), g["SP"]["lines"])
check("an allowance not paid this month isn't named in the wages",
      any("on EPF wages of RM 4,000.00 (basic RM 3,500.00 + Fixed Allowance RM 500.00)" in ln for ln in g["SQ"]["lines"]), g["SQ"]["lines"])
R_EE, R_ER = pc.epf_expected(505000)
check("EPF wages over RM 5,000 with the allowance: the employer's 12% (RM 13% on the basic alone)",
      (R_EE, R_ER) == (56100, 61200) and pc.epf_expected(480000)[1] == 62400
      and any(f"on EPF wages of RM 5,050.00 (basic RM 4,800.00 + Attendance Allowance RM 250.00): RM 561.00 employee, RM 612.00 employer" in ln
              for ln in g["SR"]["lines"]), g["SR"]["lines"])
note = [f for f in groups(rep)[""]["findings"] if f["kind"] == "allowance_unset"]
check("headings never set: one note saying what was assumed for each",
      len(note) == 1 and note[0]["severity"] == "note"
      and "Fixed Allowance counted as wages for EPF and SOCSO, EIS and SKBBK" in note[0]["what"]
      and "Attendance Allowance counted as wages for EPF and SOCSO, EIS and SKBBK" in note[0]["what"]
      and "Transport Allowance left out of wages for EPF and SOCSO, EIS and SKBBK" in note[0]["what"]
      and note[0]["what"].endswith(": change it on this page if not."), note)
check("the report lists the headings found and how each was taken",
      sorted((a["key"], a["heading"], a["epf"], a["socso"], a["set"]) for a in rep["allowances"]) == [
          ("attendanceallowance", "Attendance Allowance", True, True, False), ("fixedallowance", "Fixed Allowance", True, True, False),
          ("transportallowance", "Transport Allowance", False, False, False)], rep["allowances"])
pay = {x["sheet"]: x["to_pay"] for x in rep["pay"]["people"]}
check("the Summary's TOTAL takes every allowance column: Net + Insurance Premium + each allowance, with nothing to fix",
      not [f for f in groups(rep)["Summary"]["findings"] if f["severity"] == "fix"]
      and pay["SP"] == pc.sen(2000 + 550 - sum(staff(P)[0]["fig"][k] for k in ("epf", "socso", "eis", "skbbk", "pcb")))
      and pc.read_summary(pc.Sheet(*[x["Summary"] for x in pc.open_workbook(RIGHT)[:2]]))["sums_words"]["pay_total"]
      == "Net + Insurance Premium + Transport Allowance + Fixed Allowance + Attendance Allowance", (groups(rep)["Summary"]["findings"], pay))
check("net pay and the year to date add up every allowance: nothing about them",
      not [f for x in rep["groups"] for f in x["findings"] if f["kind"] in ("pay_row_sum", "ytd", "ytd_formula", "summary_differs", "summary_sum")])

# ---------- 2. the figures worked out on the basic alone: now to fix, naming the wages ----------

BASIC_ONLY = build(staff(P, Q, R, epf_from=[], socso_from=[]), THREE)
rep = pc.check(BASIC_ONLY, "2026-10", "basic.xlsx")
f = {(x["key"], y["cell"]): y for x in rep["groups"] for y in x["findings"] if y["severity"] == "fix"}
check("EPF on the basic alone while Fixed and Attendance count: to fix, on the wages named",
      f[("SP", "D17")]["what"] == "Employee EPF is RM 220.00; the Third Schedule gives RM 264.00 on EPF wages of RM 2,400.00 "
      "(basic RM 2,000.00 + Fixed Allowance RM 300.00 + Attendance Allowance RM 100.00).", f.get(("SP", "D17")))
check("...the employer's too, with the rate of the whole wages", "at 12% the Third Schedule gives RM 612.00 on EPF wages of RM 5,050.00"
      in f[("SR", "N17")]["what"], f.get(("SR", "N17")))
check("...and SOCSO and EIS name their wages", "on SOCSO wages of RM 2,400.00 (basic" in f[("SP", "E17")]["what"]
      and "on EIS wages of RM 2,400.00 (basic" in f[("SP", "F17")]["what"], (f.get(("SP", "E17")), f.get(("SP", "F17"))))

# ---------- 3. the company's setting decides ----------

no_fixed_epf = {"fixedallowance": {"heading": "Fixed Allowance", "epf": False, "socso": True}}
rep = pc.check(RIGHT, "2026-10", "right.xlsx", allowances=no_fixed_epf)
check("Fixed Allowance set out of EPF wages: EPF on basic + Attendance is checked, SOCSO still on all three",
      sorted(fixes(rep)) == [("SP", "epf", "D17"), ("SP", "epf", "N17"), ("SQ", "epf", "D17"), ("SQ", "epf", "N17")]
      and "on EPF wages of RM 2,100.00 (basic RM 2,000.00 + Attendance Allowance RM 100.00)" in [y for y in groups(rep)["SP"]["findings"] if y["cell"] == "D17"][0]["what"]
      and "on wages of RM 3,500.00." in [y for y in groups(rep)["SQ"]["findings"] if y["cell"] == "D17"][0]["what"], fixes(rep))
note = [y for y in groups(rep)[""]["findings"] if y["kind"] == "allowance_unset"][0]["what"]
check("...a heading set is no longer in the note", "Fixed Allowance" not in note and "Attendance Allowance counted" in note, note)
rep = pc.check(build(staff(P, Q, R, epf_from=["Fixed Allowance", "Attendance Allowance", "Transport Allowance"],
                           socso_from=COUNTED), THREE), "2026-10", "x.xlsx",
               allowances={"transportallowance": {"heading": "Transport allowance", "epf": True, "socso": False}})
check("a transport allowance set to count as EPF wages counts (matched with case, spaces and punctuation ignored)",
      rep["counts"]["fix"] == 0 and "transportallowance" in [a["key"] for a in rep["allowances"] if a["set"]], fixes(rep))
check("the heading key ignores case, spaces and punctuation", pc.allowance_key("Fixed  allowance (RM):") == pc.allowance_key("FIXED-ALLOWANCE RM")
      == "fixedallowancerm")
check("the default leaves transport and travelling allowances out and counts every other",
      pc.allowance_default("Transport Allowance") == pc.allowance_default("Travelling allowance") == pc.allowance_default("Travel Allow.") == (False, False)
      and pc.allowance_default("Fixed Allowance") == pc.allowance_default("Meal Allowance") == (True, True))

# Foreign workers (review R40) are checked on the same wages.
FW = pc.person_key("Staff P", "900315-14-1235")
rep = pc.check(build(staff(P, Q, R, foreign=("SP",)), THREE), "2026-10", "x.xlsx", foreign={FW})
check("a foreign worker's 2% EPF and second-category SOCSO are on the same wages: nothing to fix",
      not fixes(rep) and any("EPF: foreign worker; on EPF wages of RM 2,400.00" in ln for ln in groups(rep)["SP"]["lines"]), fixes(rep))

# ---------- 4. one Transport Allowance column: as before ----------

ONE = ["Transport Allowance"]
TP, TQ = (dict(x, allow={"Transport Allowance": x["allow"]["Transport Allowance"]}) for x in (P, Q))
rep = pc.check(build(staff(TP, TQ, epf_from=[], socso_from=[]), ONE), "2026-10", "one.xlsx")
g = groups(rep)
check("one Transport Allowance column, figures on the basic: nothing to fix, the wages read as before",
      rep["counts"]["fix"] == 0 and rep["counts"]["check"] == 0
      and "EPF: under 60; on EPF wages RM 2,000.00: RM 220.00 employee, RM 260.00 employer." in g["SP"]["lines"]
      and not any("(basic" in ln for x in rep["groups"] for ln in x["lines"]), (rep["headline"], g["SP"]["lines"]))
check("...its only note is what was assumed for it", [y["what"] for y in g[""]["findings"] if y["kind"] == "allowance_unset"]
      == ["Transport Allowance left out of wages for EPF and SOCSO, EIS and SKBBK: change it on this page if not."])
rep = pc.check(build([dict(TP, fig=dict(figures(TP, [], []), epf=230))] + staff(TQ, epf_from=[], socso_from=[]), ONE), "2026-10", "one.xlsx")
check("...a wrong EPF reads as before: on wages of the basic", [y["what"] for y in groups(rep)["SP"]["findings"] if y["kind"] == "epf"]
      == ["Employee EPF is RM 230.00; the Third Schedule gives RM 220.00 on wages of RM 2,000.00."], groups(rep)["SP"]["findings"])

# ---------- 4b. headings that differ between the tables, and a column adding the allowances up ----------

rep = pc.check(build(staff(TP, TQ, epf_from=[], socso_from=[]), ONE, table={"Transport Allowance": "Allowance"},
                     typed_oct={"Transport Allowance": 200}), "2026-10", "x.xlsx")
mrow = [y for y in groups(rep)["SP"]["findings"] if y["kind"] == "month_row"]
check("the monthly table headed Allowance over a pay row headed Transport Allowance: still compared, as before R14",
      [(y["severity"], y["cell"]) for y in mrow] == [("fix", "J49")]
      and "Transport Allowance RM 200.00 in the table, RM 150.00 on the pay row" in mrow[0]["what"], groups(rep)["SP"]["findings"])
rep = pc.check(build(staff(TP, TQ, epf_from=[], socso_from=[]), ONE, table={"Transport Allowance": "Allowance"}), "2026-10", "x.xlsx")
check("...and agreeing, nothing to fix or check", rep["counts"]["fix"] == 0 and rep["counts"]["check"] == 0, rep["headline"])
rep = pc.check(build(staff(P, Q, R), THREE, table={"Transport Allowance": "Travel Allowance (RM)", "Fixed Allowance": "Allowance - Fixed"},
                     typed_oct={"Fixed Allowance": 999}), "2026-10", "x.xlsx")
mrow = [y for y in groups(rep)["SP"]["findings"] if y["kind"] == "month_row"]
check("...with several allowances, the ones left over are paired left to right",
      len(mrow) == 1 and mrow[0]["what"].endswith("differs from the pay row: Fixed Allowance RM 999.00 in the table, RM 300.00 on the pay row."),
      mrow)

TOT = ["Fixed Allowance", "Attendance Allowance", "Total Allowance"]
TA = dict(P, allow={"Fixed Allowance": 300, "Attendance Allowance": 100})
TB = dict(Q, allow={"Fixed Allowance": 500})
rep = pc.check(build(staff(TA, TB), TOT, total="Total Allowance"), "2026-10", "total.xlsx")
g = groups(rep)
check("a Total Allowance column beside the others adds them up: not counted again in wages, net pay, TOTAL or the year to date",
      rep["counts"]["fix"] == 0
      and "EPF: under 60; on EPF wages of RM 2,400.00 (basic RM 2,000.00 + Fixed Allowance RM 300.00 + Attendance Allowance RM 100.00): "
      "RM 264.00 employee, RM 312.00 employer." in g["SP"]["lines"],
      ([(x["key"], f["kind"], f["cell"], f["what"]) for x in rep["groups"] for f in x["findings"] if f["severity"] == "fix"], g["SP"]["lines"]))
check("...it isn't listed as an allowance to set, nor in the note",
      sorted(a["key"] for a in rep["allowances"]) == ["attendanceallowance", "fixedallowance"]
      and "Total Allowance" not in [y for y in g[""]["findings"] if y["kind"] == "allowance_unset"][0]["what"], rep["allowances"])
check("...and the Summary's TOTAL takes it in place of the others",
      pc.read_summary(pc.Sheet(*[x["Summary"] for x in pc.open_workbook(build(staff(TA, TB), TOT, total="Total Allowance"))[:2]]))
      ["sums_words"]["pay_total"] == "Net + Insurance Premium + Total Allowance")
rep = pc.check(build(staff(dict(TA, allow={**TA["allow"], "Total Allowance": 450}), TB), TOT, total="Total Allowance"), "2026-10", "x.xlsx")
tot = [y for y in groups(rep)["SP"]["findings"] if y["kind"] == "pay_row_sum" and y["cell"] == "L17"]
check("...a Total Allowance that isn't the others added up is to fix",
      len(tot) == 1 and tot[0]["severity"] == "fix"
      and tot[0]["what"] == "Total Allowance is RM 450.00 but the allowances beside it add up to RM 400.00.", groups(rep)["SP"]["findings"])

GA = [dict(x, allow={"Allowance": x["allow"]["Transport Allowance"]}) for x in (P, Q)]
rep = pc.check(build(staff(*GA, epf_from=[], socso_from=[]), ["Allowance"], summary={"Allowance": "Transport Allowance"}), "2026-10", "x.xlsx")
check("payslips headed Allowance, the Summary Transport Allowance: the one allowance, left out of wages, as before R14",
      rep["counts"]["fix"] == 0 and rep["counts"]["check"] == 0
      and [a["key"] for a in rep["allowances"]] == ["transportallowance"]
      and [y["what"] for y in groups(rep)[""]["findings"] if y["kind"] == "allowance_unset"]
      == ["Transport Allowance left out of wages for EPF and SOCSO, EIS and SKBBK: change it on this page if not."],
      ([(x["key"], f["kind"], f["what"]) for x in rep["groups"] for f in x["findings"] if f["severity"] != "note"], rep["allowances"]))
rep = pc.check(build(staff(*GA, epf_from=["Allowance"], socso_from=[]), ["Allowance"], summary={"Allowance": "Transport Allowance"}),
               "2026-10", "x.xlsx", allowances={"transportallowance": {"heading": "Transport Allowance", "epf": True, "socso": False}})
check("...and the Summary heading's setting applies to it", rep["counts"]["fix"] == 0
      and any("on EPF wages of RM 2,150.00 (basic RM 2,000.00 + Allowance RM 150.00)" in ln for ln in groups(rep)["SP"]["lines"]), fixes(rep))
rep = pc.check(build(staff(TP, TQ, epf_from=[], socso_from=[]), ONE, summary={"Transport Allowance": "Allowance"}), "2026-10", "x.xlsx")
check("...the other way round too: the Summary's Allowance is the payslips' Transport Allowance",
      rep["counts"]["fix"] == 0 and [a["key"] for a in rep["allowances"]] == ["transportallowance"], rep["allowances"])

# ---------- 5. the setting on the Payroll check page ----------


def q(sql, args=()):
    with sqlite3.connect(config.DB_PATH) as r:
        r.row_factory = sqlite3.Row
        return [dict(x) for x in r.execute(sql, args)]


(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "STSB", "name": "Sample Trading Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-555"}]},
]}), encoding="utf-8")
full = db.MIGRATIONS[:]
db.MIGRATIONS[:] = full[:53]
db.init()
check("below update 54 there is no allowance setting", not q("SELECT 1 FROM sqlite_master WHERE name = 'payroll_allowances'"))
db.MIGRATIONS[:] = full
db.init()
check("update 54 makes the setting empty, with its audit triggers", len(full) >= 54
      and q("SELECT COUNT(*) AS n FROM payroll_allowances")[0]["n"] == 0
      and q("SELECT COUNT(*) AS n FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'audit_payroll_allowances%'")[0]["n"] >= 3)

c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
E = q("SELECT id, code FROM entities WHERE code = 'STSB'")[0]
EID, CODE = E["id"], E["code"]


def j(method, path, expect=200, **kw):
    resp = getattr(c, method)(BASE + path, headers=H, **kw)
    assert resp.status_code == expect, (method, path, resp.status_code, resp.data[:800])
    return resp.get_json()


def upload(data, name, month="2026-10"):
    return j("post", "/api/payroll-check", data={"file": (io.BytesIO(data), name), "entity_id": str(EID), "month": month},
             content_type="multipart/form-data")


def tick(heading, wages, on, expect=200):
    return j("post", "/api/payroll-check/allowance", expect, json={"entity_id": EID, "month": "2026-10", "heading": heading,
                                                                   "wages": wages, "on": on})


def listed(d):
    return {a["key"]: (a["epf"], a["socso"], a["set"], a["is_default"]) for a in d["allowances"]}


j("post", "/api/months/open", json={"entity_id": EID, "month": "2026-10"})
d = j("get", f"/api/payroll-check?entity_id={EID}&month=2026-10")
check("before any workbook the page lists no allowance", d["allowances"] == [])
d = upload(RIGHT, "Sample Payroll - OCT 2026.xlsx")
check("after a check the page lists each heading found, with its two ticks and that it is the default",
      listed(d) == {"attendanceallowance": (True, True, False, True), "fixedallowance": (True, True, False, True),
                    "transportallowance": (False, False, False, True)}
      and [a["heading"] for a in d["allowances"]] == ["Attendance Allowance", "Fixed Allowance", "Transport Allowance"]
      and d["chosen"]["report"]["counts"]["fix"] == 0, d["allowances"])
n_checks = len(d["checks"])
e = tick("mealallowance", "epf", False, 400)
check("a heading not on the company's workbooks is refused, and nothing is kept", "isn't on" in e["error"]
      and not q("SELECT 1 FROM payroll_allowances"), e)
e = tick("fixedallowance", "pcb", False, 400)
check("wages other than EPF or SOCSO, EIS and SKBBK are refused", "Say which wages" in e["error"])
d = tick("fixedallowance", "epf", True)
check("ticking what is already so changes nothing and checks nothing again",
      "already counts as EPF wages. Nothing was changed." in d["message"] and len(d["checks"]) == n_checks
      and not q("SELECT 1 FROM payroll_allowances") and "undo" not in d, d.get("message"))

tx0, act0 = q("SELECT COUNT(*) AS n FROM audit_tx")[0]["n"], q("SELECT COUNT(*) AS n FROM activity")[0]["n"]
d = tick("fixedallowance", "epf", False)
check("unticking Fixed Allowance's EPF wages saves it and checks the month's workbook again: EPF on basic + Attendance is to fix",
      len(d["checks"]) == n_checks + 1 and d["chosen"]["latest"]
      and sorted(fixes(d["chosen"]["report"])) == [("SP", "epf", "D17"), ("SP", "epf", "N17"), ("SQ", "epf", "D17"), ("SQ", "epf", "N17")]
      and d["message"] == f"Fixed Allowance no longer counts as EPF wages for {CODE}. The workbook was checked again with it.", d.get("message"))
check("...the page shows it set, no longer the default, the other tick kept",
      listed(d)["fixedallowance"] == (False, True, True, False) and listed(d)["attendanceallowance"] == (True, True, False, True))
row = q("SELECT * FROM payroll_allowances")
check("...kept for the company by heading, with both ticks", [(x["entity_id"], x["heading_key"], x["heading"], x["epf_wages"], x["socso_wages"])
                                                            for x in row] == [(EID, "fixedallowance", "Fixed Allowance", 0, 1)], row)
check("...one save: one entry in the audit trail, and one activity line with no pay figure",
      q("SELECT COUNT(*) AS n FROM audit_tx")[0]["n"] == tx0 + 1 and q("SELECT COUNT(*) AS n FROM activity")[0]["n"] == act0 + 2
      and q("SELECT 1 FROM activity WHERE what = ?", (f"Payroll check for {CODE}: Fixed Allowance no longer counts as EPF wages",))
      and q("SELECT what FROM activity ORDER BY id DESC LIMIT 1")[0]["what"].endswith("checked again with which allowances count as wages")
      and not re.search(r"RM|\d+\.\d\d", q("SELECT what FROM activity ORDER BY id DESC LIMIT 2")[1]["what"]))
check("...and Undo is offered", d.get("undo") and len(d["undo"]["offers"]) == 1, d.get("undo"))
u = j("post", "/api/undo", json={"offers": d["undo"]["offers"]})
d = j("get", f"/api/payroll-check?entity_id={EID}&month=2026-10")
check("Undo puts the default back and checks the workbook again: nothing to fix",
      u["ok"] and "The Fixed Allowance setting is back as it was" in u["words"] and not q("SELECT 1 FROM payroll_allowances")
      and listed(d)["fixedallowance"] == (True, True, False, True) and len(d["checks"]) == n_checks + 2
      and d["chosen"]["report"]["counts"]["fix"] == 0, (u, listed(d)))

d = tick("attendanceallowance", "socso", False)
d = tick("attendanceallowance", "socso", True)
check("set back to the default by hand: kept as set, the same as the default, and the heading is out of the note",
      listed(d)["attendanceallowance"] == (True, True, True, True)
      and "Attendance Allowance" not in [y for y in groups(d["chosen"]["report"])[""]["findings"] if y["kind"] == "allowance_unset"][0]["what"])
u = j("post", "/api/undo", json={"offers": d["undo"]["offers"]})
check("Undo of a change to a heading already set puts its ticks back as they were",
      [(x["epf_wages"], x["socso_wages"]) for x in q("SELECT * FROM payroll_allowances WHERE heading_key = 'attendanceallowance'")] == [(1, 0)], u)
d = tick("attendanceallowance", "socso", True)

j("post", "/api/months/close", json={"entity_id": EID, "month": "2026-10", "closed": True})
k0 = len(q("SELECT id FROM payroll_checks"))
d = tick("transportallowance", "epf", True)
check("in a filed month the setting is saved but the month's check stays as it was, and the page says so",
      len(q("SELECT id FROM payroll_checks")) == k0 and "is filed, so its check stays as it was" in d["message"]
      and listed(d)["transportallowance"] == (True, False, True, False), d.get("message"))
check("...with Undo, as it changes no filed record", d.get("undo"))
u = j("post", "/api/undo", json={"offers": d["undo"]["offers"]})
check("...and its Undo puts the default back without checking the filed month again",
      not q("SELECT 1 FROM payroll_allowances WHERE heading_key = 'transportallowance'") and len(q("SELECT id FROM payroll_checks")) == k0, u)
j("post", "/api/months/close", json={"entity_id": EID, "month": "2026-10", "closed": False})

check("the Undo kind is known to undo.py", "payroll.allowance" in undo.KINDS)
src = (Path(__file__).resolve().parent.parent / "static" / "js" / "pages" / "payroll.js").read_text(encoding="utf-8")
check("the page has two ticks per allowance, sent to the route, with Undo on the message",
      "data-pc-allow=" in src and 'data-pc-wages="${w}"' in src and "/api/payroll-check/allowance" in src
      and "Allowances as wages" in src and "undoOffer(out" in src)
readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
check("the README describes the setting and lists this test", "payroll_allowances_test" in readme and "Allowances as wages" in readme)
with db.connect() as r_:
    v = audit.verify(r_)
check("the audit trail checks out at the end", v["ok"], v)

print(f"All payroll allowance checks passed. Records folder used: {tmp}")
