"""The Payroll page's Amounts to pay table carries the "Best done on a computer" note on a phone (review R61).

The table (a column for each authority) scrolled sideways on a phone with no word why, where the other wide tables (the
budget, the bank review, SQL's account lines) say it is best done on a computer. Checks, on the page script as text and
its note run in Node:
1. the Amounts to pay card has desktopNote, above its table and inside the card;
2. the note reads "Best done on a computer" with its own reason, and is the shared .desk-note shown only at narrow widths.

Run: .venv\\Scripts\\python -m synthetic_tests.payroll_phone_note_test
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-payroll-phone-note-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from synthetic_tests.appsource import STATIC, app_source  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


APP = app_source()
pay = re.search(r"^  const pay = rep \? .*?: \"\";\r?$", APP, re.M | re.S)
check("the Payroll page has its Amounts to pay card", bool(pay))
src = pay.group(0) if pay else ""
note = re.search(r"desktopNote\(\"The amounts to pay\", \"([^\"]+)\"\)", src)
check("the card carries the Best done on a computer note", bool(note), src[:400])
check("...above the table, inside the card", note and src.index("<h2>Amounts to pay") < note.start() < src.index('class="tbl-wrap"'), src[:400])

fn = re.search(r"^function desktopNote\(.*?^\}$", APP, re.M | re.S)
if fn and note:
    probe = tmp / "page.js"
    probe.write_text(f"""const esc = s => String(s), icon = g => `<i data-g="${{g}}"></i>`;
{fn.group(0)}
console.log(JSON.stringify(desktopNote("The amounts to pay", {json.dumps(note.group(1))})));
""", encoding="utf-8")
    out = subprocess.run([shutil.which("node") or "node", str(probe)], capture_output=True, text=True, encoding="utf-8")
    check("(the page's code runs in Node)", out.returncode == 0, out.stderr[-600:])
    html = json.loads(out.stdout or '""')
    check("the note says Best done on a computer, and why", "Best done on a computer" in html and "wide table" in html and 'class="desk-note' in html, html)
else:
    check("(desktopNote found in the page script)", False)
css = (STATIC / "app.css").read_text(encoding="utf-8")
check("the note shows only at narrow widths", re.search(r"\.desk-note \{ display: none;", css) and re.search(r"@media \(max-width: \d+px\) \{ \.desk-note \{ display: flex; \} \}", css))

readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "payroll_phone_note_test" in readme)

print()
print("FAILED: " + ", ".join(failures) if failures else "All payroll phone note checks passed.")
raise SystemExit(1 if failures else 0)
