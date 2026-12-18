"""The audit trail's names for records (review R63 and R64), on made-up entries only.

R63: SQL's ledger lines (ledger_lines, read from SQL Account) and our own payment account lines (payment_lines, chosen in
the payment dialog) were both called "Account line", so an SQL read couldn't be told from a person's edit. Now they are
"SQL ledger line" and "Payment account line".
R64: the headline lower-cased a record's whole name ("Added 1 gl account", "Changed 2 sql filing words") and some names
had no proper singular ("1 SQL filing words", "1 Salary words", "3 chart of accounts"). Now only a first letter is
lower-cased, never a name that starts with capitals (GL account, SQL filing word) or has a capital inside (MyInvois
e-Invoice), each name has a singular and a plural, and the record history's "Changed salary advance" line does the same.
Checks:
1. the two kinds of line have their own names, singular and plural;
2. headlines: "Added 1 GL account", "Changed 2 SQL filing words", "Removed 1 SQL filing word", "Added 1 salary word",
   "Added 3 GL accounts", "Added 1 set of required documents", "Added 2 payment account lines", "Added 5 SQL ledger lines",
   "Added 1 MyInvois e-Invoice", and a plain name still lower-cased ("added 1 bank line" after a payment);
3. every name in the trail has a singular and a plural, and none of the plurals is a name of something else
   (chart of accounts);
4. the page's own trailNoun (run in Node) writes a related record's name in the history the same way.

Run: .venv\\Scripts\\python -m synthetic_tests.audit_trail_names_test
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-audit-trail-names-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import auditread, config  # noqa: E402
from synthetic_tests.appsource import app_source  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


def head(counts):
    return auditread.headline({"summary": None, "counts": json.dumps(counts), "action": "test"})


# 1. the two kinds of line
L = auditread.TABLE_LABELS
check("SQL's ledger lines are SQL ledger lines", L["ledger_lines"] == ("SQL ledger line", "SQL ledger lines"), L["ledger_lines"])
check("our own payment account lines are Payment account lines", L["payment_lines"] == ("Payment account line", "payment account lines"),
      L["payment_lines"])
check("the two names differ", L["ledger_lines"][0] != L["payment_lines"][0])

# 2. headlines
cases = [
    ({"gl_accounts": {"insert": 1}}, "Added 1 GL account"),
    ({"filing_words": {"update": 2}}, "Changed 2 SQL filing words"),
    ({"filing_words": {"delete": 1}}, "Removed 1 SQL filing word"),
    ({"hint_words": {"insert": 1}}, "Added 1 salary word"),
    ({"gl_accounts": {"insert": 3}}, "Added 3 GL accounts"),
    ({"required_sets": {"insert": 1}}, "Added 1 set of required documents"),
    ({"payment_lines": {"insert": 2}}, "Added 2 payment account lines"),
    ({"ledger_lines": {"insert": 5}}, "Added 5 SQL ledger lines"),
    ({"myinvois_docs": {"insert": 1}}, "Added 1 MyInvois e-Invoice"),
    ({"payments": {"insert": 1}, "statement_lines": {"insert": 1}}, "Added 1 payment, added 1 bank line"),
    ({"sql_entries": {"update": 1}}, "Changed 1 SQL entry"),
]
for counts, want in cases:
    got = head(counts)
    check(f"the headline reads '{want}'", got == want, got)
check("a baseline names the record the same way", head({"gl_accounts": {"baseline": 1}}) == "Recorded 1 GL account as they stood",
      head({"gl_accounts": {"baseline": 1}}))
check("lower_first: a plain name lower-cased, capitals and inner capitals kept",
      [auditread.lower_first(x) for x in ("Payment", "Bank line", "GL account", "SQL filing word", "MyInvois e-Invoice", "")]
      == ["payment", "bank line", "GL account", "SQL filing word", "MyInvois e-Invoice", ""])

# 3. every name has a singular and a plural, and no plural is the name of something else
odd = [k for k, (one, many) in L.items() if not one or not many]
check("every record's name has a singular and a plural", not odd, odd)
check("the chart of accounts is not the plural of a GL account", L["gl_accounts"][1] == "GL accounts", L["gl_accounts"])
same = [k for k, (one, many) in L.items() if one.lower() == many.lower() and k not in ("restore", "undo", "audit", "payroll_allowances")
        and not one.lower().endswith(("series",))]
check("no record has the same singular and plural (bar names that are both, like series)", not same, same)

# 4. the page's history line, run in Node
APP = app_source()
m = re.search(r"^const trailNoun = .*?;$", APP, re.M)
base = re.search(r"^const lowerFirst = .*?;$", APP, re.M)
check("the trail page has trailNoun, and lowerFirst is defined once", bool(m) and len(re.findall(r"^const lowerFirst\b", APP, re.M)) == 1)
check("the history no longer lower-cases a whole name", "table_label.toLowerCase()" not in APP and "trailNoun(ch.table_label)" in APP)
if m and base:
    probe = tmp / "page.js"
    probe.write_text(base.group(0) + "\n" + m.group(0) + "\nconsole.log(JSON.stringify(['Salary advance', 'GL account', 'SQL filing word', 'MyInvois e-Invoice', 'Payment account line', ''].map(trailNoun)));\n",
                     encoding="utf-8")
    out = subprocess.run([shutil.which("node") or "node", str(probe)], capture_output=True, text=True, encoding="utf-8")
    check("(the page's code runs in Node)", out.returncode == 0, out.stderr[-600:])
    check("the history writes salary advance, GL account, SQL filing word, MyInvois e-Invoice, payment account line",
          json.loads(out.stdout or "[]") == ["salary advance", "GL account", "SQL filing word", "MyInvois e-Invoice", "payment account line", ""],
          out.stdout)

readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "audit_trail_names_test" in readme)

print()
print("FAILED: " + ", ".join(failures) if failures else "All audit trail name checks passed.")
raise SystemExit(1 if failures else 0)
