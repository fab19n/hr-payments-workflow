"""Side menu names are never cut off, and the top bar stays on one row on a laptop (review R56), on the page script and
style sheet as text, the menu's link run in Node.

On a normal laptop "Bank and reconciliation" showed as "Bank and r..." with no way to read it whole, and below about
1100 px the bell and the account button dropped to a second row of the top bar. Now:
1. a menu name wraps to a second line instead of being cut (no ellipsis, no nowrap), the menu is 252 px wide so its
   longest word (reconciliation) fits beside its number, and on a phone the menu's buttons keep their size;
2. each menu link's title is its full name (shown on hover), escaped;
3. narrower than 1280 px the search box is its icon (its words and Ctrl K hidden) and the company button shows the
   company's code without its kind, so the company, month, bell and account buttons stay on one row; the kind is still
   in the button's name for a screen reader; wider, the search box keeps its words;
4. on a phone the same rules hold (the icon search box), and the palette still fills the screen.
Checked by hand in the app on made-up records at 1280, 1241, 1100 and 1024 px with the menu open (one row, no sideways
scroll, no menu name cut off) and at phone width.

Run: .venv\\Scripts\\python -m synthetic_tests.menu_names_test
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-menu-names-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from synthetic_tests.appsource import STATIC, app_source  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


css = (STATIC / "app.css").read_text(encoding="utf-8")
APP = app_source()

# 1. names wrap, never cut
span = re.search(r"^\.nav \.nv > span:not\(\.nbadge\) \{([^}]*)\}", css, re.M)
check("a menu name is not cut with an ellipsis, nor kept to one line", span and "ellipsis" not in span.group(1) and "nowrap" not in span.group(1)
      and "overflow: hidden" not in span.group(1), span and span.group(1))
check("...it wraps at its words", span and "overflow-wrap: break-word" in span.group(1), span and span.group(1))
check("the menu is 252 px wide", "body { display: grid; grid-template-columns: 252px minmax(0, 1fr); min-height: 100vh; }" in css)
phone = css[css.find("@media (max-width: 860px) {"):]
check("on a phone the menu's buttons keep their size (no extra padding on the name)", "  .nav .nv > span:not(.nbadge) { flex: none; padding: 0; }" in phone[:3000])

# 2. the link's title, run in Node
link = re.search(r"^  const link = i => .*?;\r?$", APP, re.M)
check("the menu has its link", bool(link))
if link:
    probe = tmp / "page.js"
    probe.write_text(f"""const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");
const icon = g => "", menuHref = i => "#/x/" + i.page, menuBadge = n => n ? `<span class="nbadge">${{n}}</span>` : "";
const cur = null, counts = {{ overview: 0, pages: {{ "accounting/bank": 2 }} }};
{link.group(0)}
console.log(JSON.stringify([link({{ page: "accounting/bank", label: "Bank and reconciliation", glyph: "bank" }}), link({{ page: "x", label: 'A "quoted" <name>', glyph: "x" }})]));
""", encoding="utf-8")
    out = subprocess.run([shutil.which("node") or "node", str(probe)], capture_output=True, text=True, encoding="utf-8")
    check("(the page's code runs in Node)", out.returncode == 0, out.stderr[-600:])
    a, b = json.loads(out.stdout or '["", ""]')
    check("each menu link's title is its full name", 'title="Bank and reconciliation"' in a and "<span>Bank and reconciliation</span>" in a, a)
    check("...escaped", 'title="A &quot;quoted&quot; &lt;name>"' in b, b)

# 3. the top bar under 1280 px
m = re.search(r"@media \(max-width: (\d+)px\) \{\r?\n  \.tb-search \{ flex: none; width: 40px; min-width: 40px; max-width: 40px; padding: 0; justify-content: center; \}\r?\n"
              r"  \.tb-search \.tb-search-text, \.tb-search kbd \{ display: none; \}\r?\n  \.tb-co \.tb-dot, \.tb-co \.tb-kind \{ display: none; \}\r?\n\}", css)
check("narrower than 1280 px the search box is its icon and the company button its code", m and m.group(1) == "1279", m and m.group(1))
check("...wider, the search box keeps its words", ".tb-search { flex: 3 1 0; min-width: 170px; max-width: 380px;" in css)
top = (STATIC / "js" / "core" / "topbar.js").read_text(encoding="utf-8")
check("the company button's name still says its kind for a screen reader", "`${e.code} · ${kind}, ${e.name}`" in top)

# 4. phone
narrow = css[css.find("/* Search (slice 10"):]
narrow = narrow[narrow.find("@media (max-width: 700px) {"):]
check("on a phone the palette still fills the screen", ".cp-layer { padding: 0; }" in narrow and ".cp-panel { width: 100%; height: 100vh;" in narrow)
check("...and the search box is its icon there too (the 1279 px rule covers it)", m is not None and int(m.group(1)) > 700)

readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "menu_names_test" in readme)

print()
print("FAILED: " + ", ".join(failures) if failures else "All menu name checks passed.")
raise SystemExit(1 if failures else 0)
