"""The Payments register's own search and the bank link picker find an amount typed the way the app shows it (review R59
follow-up), on made-up figures only, run in Node on the page's own code (no server, no records).

R59 taught the palette's search (hrp/search.py) to leave out a leading RM, MYR or USD before an amount and the thousands
commas. The register's search box and the bank line's link picker match in the page (LT.match), which still needed every
typed word in the row's text: "RM 2500" and "RM2,500.00" found nothing. Checks:
1. on the register (regFound with the page's own regText), "2500", "2,500", "RM 2500", "RM2,500.00", "rm 2,500.00",
   "MYR 2500", "USD2500" and "RM 2,500" all find a payment of RM 2,500.00, and not one of RM 1,800.00;
2. every other word typed must still match: "RM 2500 rent" finds it, "RM 2500 courier" finds nothing;
3. a currency word not before an amount is kept as typed: "USD" finds only the payment whose description holds USD,
   "RM" alone finds nothing it doesn't hold;
4. the bank line's link picker (LT.linkList) finds the payment by "RM2,500.00" and "RM 2500" too;
5. a plain word search is as before: "office" finds the rent payment.

Run: .venv\\Scripts\\python -m synthetic_tests.search_register_currency_test
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-search-register-currency-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)  # set before anything of hrp is imported; nothing here opens the records

from synthetic_tests.appsource import app_source  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900].encode("ascii", "backslashreplace").decode())


APP_JS = app_source()
LT_BLOCK = re.search(r"// LT-BEGIN.*?// LT-END", APP_JS, re.S).group(0)
REG = re.search(r"const regText = [\s\S]*?\nconst regFound = [^\n]*", APP_JS)
check("the register's search is the page's own regText and regFound", bool(REG))
check("...and matches with LT.match", bool(REG) and "LT.match(regText(p), q)" in REG.group(0))

PAYS = [
    {"id": 1, "description": "Office rent - sample", "category": "other", "amount": 2500.0, "month": "2026-11", "direction": "out"},
    {"id": 2, "description": "Courier fee - sample", "category": "other", "amount": 1800.0, "month": "2026-11", "direction": "out"},
    {"id": 3, "description": "USD software seat - sample", "category": "other", "amount": 410.0, "month": "2026-11", "direction": "out"},
]
TYPED = ["2500", "2,500", "RM 2500", "RM2,500.00", "rm 2,500.00", "MYR 2500", "USD2500", "RM 2,500"]
OTHER = ["RM 2500 rent", "RM 2500 courier", "USD", "USD software", "RM", "office"]
LINK = ["RM2,500.00", "RM 2500", "2500"]
f = tmp / "probe.js"
f.write_text(f"""{LT_BLOCK}
const state = {{ meta: {{ categories: {{ other: "Other" }} }} }};
let Q = "";
const regState = () => ({{ q: Q }});
{REG.group(0) if REG else ""}
const d = {{ payments: {json.dumps(PAYS)} }};
const find = q => {{ Q = q; return regFound(d).map(p => p.id); }};
const line = {{ id: 9, amount: -2500, suggestions: [] }};
const out = {{ reg: {{}}, link: {{}} }};
for (const q of {json.dumps(TYPED + OTHER)}) out.reg[q] = find(q);
for (const q of {json.dumps(LINK)}) out.link[q] = LT.linkList(line, d.payments, q, true).map(r => r.p.id);
console.log(JSON.stringify(out));
""", encoding="utf-8")
node = shutil.which("node")
if not node:
    print("SKIPPED: Node.js isn't installed")
    raise SystemExit(1)
r = subprocess.run([node, str(f)], capture_output=True, text=True, encoding="utf-8")
check("the page's code runs in Node", r.returncode == 0, r.stderr[-800:])
o = json.loads(r.stdout) if r.returncode == 0 else {"reg": {}, "link": {}}
reg, link = o["reg"], o["link"]

# 1. the amount with or without the currency, commas or none
for q in TYPED:
    check(f"the register's search '{q}' finds the payment of RM 2,500.00 only", reg.get(q) == [1], reg.get(q))
# 2. every other word still matches
check("'RM 2500 rent' finds the rent payment", reg.get("RM 2500 rent") == [1], reg.get("RM 2500 rent"))
check("'RM 2500 courier' finds nothing (every word must match)", reg.get("RM 2500 courier") == [], reg.get("RM 2500 courier"))
# 3. a currency word not before an amount is kept
check("'USD' alone finds only the payment whose description holds USD", reg.get("USD") == [3], reg.get("USD"))
check("'USD software' keeps USD as a word", reg.get("USD software") == [3], reg.get("USD software"))
check("'RM' alone finds nothing that doesn't hold it", reg.get("RM") == [], reg.get("RM"))
# 4. the bank line's link picker
for q in LINK:
    check(f"the link picker's search '{q}' finds the payment of RM 2,500.00 only", link.get(q) == [1], link.get(q))
# 5. a plain word search
check("'office' finds the rent payment, as before", reg.get("office") == [1], reg.get("office"))

shutil.rmtree(tmp, ignore_errors=True)
print()
print("FAILED: " + ", ".join(failures) if failures else "All register search currency checks passed.")
raise SystemExit(1 if failures else 0)
