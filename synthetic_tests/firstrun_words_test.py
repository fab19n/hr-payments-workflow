"""First run's words match the app as it is (review R62), on the page script as text.

First run called the company code "Short name" (Setup's Short name is another, optional field), sent the Staff step to
the Staff page that is still coming later, promised a company Kept here its sales, purchases, journals and period close
(not built yet), and said the first backup is "kept in the backup folder", a folder that isn't set until one is chosen.
Checks:
1. the code field is "Code", with Setup's own hint, and its error asks for a code; "Short name" is gone;
2. the Staff step says it is coming later, has no address (a grey Coming later pill, never a link to the Staff page),
   and the menu's Staff is still marked soon (so the step is right to say so);
3. the Kept here card says its books come later, never that they are kept in this app now;
4. the backup step says the backup is saved in the backups folder on this PC, and that a backup folder, once chosen,
   gets a copy.

Run: .venv\\Scripts\\python -m synthetic_tests.firstrun_words_test
"""
import os
import re
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-firstrun-words-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, masters  # noqa: E402
from synthetic_tests.appsource import STATIC  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


FR = (STATIC / "js" / "pages" / "firstrun.js").read_text(encoding="utf-8")
MENU = (STATIC / "js" / "core" / "menu.js").read_text(encoding="utf-8")

# 1. Code, as Setup calls it
code_field = next(f for f in masters.KINDS["entities"]["fields"] if f["key"] == "code")
setup_hint = code_field["hint"]
check("Setup calls the field Code", code_field["label"] == "Code", code_field)
m = re.search(r'field\("code", "([^"]+)", "([^"]+)"', FR)
check("the code field is called Code", m and m.group(1) == "Code", m and m.groups())
check("...with Setup's own hint", m and m.group(2) == setup_hint, (m and m.group(2), setup_hint))
check("...and its error asks for a code", '"Type a code for the company."' in FR)
check("Short name is not used on First run", "Short name" not in FR and "short name" not in FR)

# 2. Staff is coming later
st = re.search(r'^  \["staff", "([^"]+)", "([^"]+)", "([^"]+)", ([^,]+), (true)\],', FR, re.M)
check("the Staff step says it is coming later", st and "coming later" in st.group(1).lower() and st.group(3) == "Coming later", st and st.groups())
check("...and opens nothing (no address, never the Staff page)", st and st.group(4).strip() == "() => null" and 'MENU_BY_PAGE["hr/staff"]' not in FR, st and st.group(4))
check("...shown as a grey pill whatever else is done", "${soon ? `<span class=\"pill grey\">${esc(where)}</span>` : done" in FR)
check("the menu's Staff is still coming later", re.search(r'page: "hr/staff".*soon: true', MENU) is not None)

# 3. Kept here
here = re.search(r'kindCard\("here", "Kept here", "([^"]+)"\)', FR)
check("the Kept here card says its books come later", here and "come later" in here.group(1) and "The books are kept in this app" not in here.group(1),
      here and here.group(1))

# 4. the backup step
bk = re.search(r'^  \["vault", "Make the first backup", "([^"]+)"', FR, re.M)
check("the backup step says it is saved in the backups folder on this PC, and copied to a backup folder once one is chosen",
      bk and "backups folder on this PC" in bk.group(1) and "Choose a backup folder" in bk.group(1) and "kept in the backup folder" not in bk.group(1),
      bk and bk.group(1))

readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "firstrun_words_test" in readme)

print()
print("FAILED: " + ", ".join(failures) if failures else "All first run word checks passed.")
raise SystemExit(1 if failures else 0)
