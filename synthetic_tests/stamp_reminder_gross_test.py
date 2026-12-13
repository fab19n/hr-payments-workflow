"""The joiner's stamp duty reminder goes by the gross salary (review R13), on made-up records only.

The appointment letter's stamp duty reminder is only for a salary over a figure (Setup's rule: RM 3,000). It used to be
judged on the usual amount paid, which is net pay, and was skipped when the pay varied. Checked here, for a company that
runs payroll (it has a KWSP payee), each joiner starting this month:
  - gross RM 3,400, usual amount (net) RM 2,950: gets the reminder (the gross is over the figure);
  - gross RM 2,800, usual amount RM 3,100 (an odd net, made up): no reminder (the gross is not over);
  - no gross, amount empty, the amount marked fixed: gets the reminder, saying the pay isn't known as no gross salary or
    usual amount is set (never that the amount varies);
  - no gross, an estimate marked as changing monthly: gets it, saying the pay isn't known as the amount changes monthly;
  - in both, the rule's own words keep what they ask for but drop their "as the monthly salary is over RM 3,000", so the
    reminder never says the salary is over the figure and that it isn't known (review R13 follow-up);
  - no gross, a fixed amount of RM 3,500: gets it, with no such words; a fixed RM 2,500: none.
And the reminders that ask for no salary (EPF, SOCSO...) are given to each, as before.

Run: .venv\\Scripts\\python -m synthetic_tests.stamp_reminder_gross_test
"""
import json
import os
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-stamp-reminder-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import checklistbook, config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QZA", "name": "Quillmoor Zinnia Sdn Bhd", "accounts": [{"label": "Zinnia main", "bank": "Sample Bank", "number": "000-901"}]},
]}), encoding="utf-8")

failures, passed = [], []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    (passed if ok else failures).append(name)
    if not ok and detail != "":
        print("     " + str(detail)[:900])


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def j(method, path, expect=200, **kw):
    r = getattr(c, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:500])
    return r.get_json()


meta = j("get", "/api/meta")
QZA = meta["entities"][0]["id"]
ACCT = meta["entities"][0]["accounts"][0]["id"]
M = db.current_cycle()
j("post", "/api/months/open", json={"entity_id": QZA, "month": M})
j("post", "/api/payees", json={"entity_id": QZA, "name": "KWSP - sample", "desc_template": "KWSP {M}", "category": "statutory",
                               "amount": 500, "due_day": 15, "month_offset": 1, "account_id": ACCT})

con = db.connect()
book = checklistbook.get(con)
stamp_rules = [r for r in book.people() if r["kind"] == "joiner" and (book.people_term(r["key"], M) or {}).get("salary_over") is not None]
con.close()
check("the setting: the company runs payroll, and a joiner rule asks for a salary over a figure",
      db.runs_payroll(db.connect(), QZA) and len(stamp_rules) == 1, stamp_rules)
KEY = stamp_rules[0]["key"] if stamp_rules else "stamp"
OVER = book.people_term(KEY, M)["salary_over"] if stamp_rules else 3000
check("...of RM 3,000 (the built-in rule)", OVER == 3000, OVER)
others = {r["key"] for r in book.people() if r["kind"] == "joiner"} - {KEY}


def joiner(name, amount, gross=None, varies=0):
    return j("post", "/api/payees", json={"entity_id": QZA, "name": name, "desc_template": "Salary {M}", "category": "salary",
                                          "amount": amount, "gross": gross, "amount_varies": varies, "due_day": 28,
                                          "month_offset": 0, "account_id": ACCT, "start_date": f"{M}-02"})["id"]


people = {
    "gross over, net under": (joiner("Orvella Tansy (Orvy)", 2950, gross=3400), True, False),
    "gross under, amount over": (joiner("Pellam Rook (Pel)", 3100, gross=2800), False, False),
    "pay unknown, empty": (joiner("Brennick Lowe (Bren)", None), True, True),
    "pay unknown, estimate": (joiner("Sorrel Vance (Sor)", 3200, varies=1), True, True),
    "no gross, fixed over": (joiner("Tamsin Quill (Tam)", 3500), True, False),
    "no gross, fixed under": (joiner("Ulric Fenn (Ul)", 2500), False, False),
}

con = db.connect()
for what, (pid, wants, unknown) in people.items():
    p = con.execute("SELECT * FROM payees WHERE id = ?", (pid,)).fetchone()
    got = db.reminders_for(con, p)
    keys = {k.split("-")[1] for k in got}
    stamp = got.get(f"joiner-{KEY}-{pid}")
    check(f"{what}: the stamp duty reminder {'is' if wants else 'is not'} given", (stamp is not None) == wants, sorted(keys))
    if stamp:
        said = "pay isn't known" in stamp[0]["detail"]
        check(f"{what}: {'it says the pay is not known' if unknown else 'it says nothing of the pay'}", said == unknown,
              stamp[0]["detail"])
        check(f"{what}: it names no pay figure", not any(f"{a:,}" in stamp[0]["detail"] for a in (2950, 3400, 3100, 3200, 3500)),
              stamp[0]["detail"])
        if unknown:
            d = stamp[0]["detail"]
            check(f"{what}: it never also says the salary is over the figure", "as the monthly salary is over" not in d
                  and d.count("RM 3,000") == 1 and "applies only if the monthly salary is over RM 3,000" in d, d)
            check(f"{what}: it keeps what the rule asks for", "Stamp duty on the appointment letter" in d and "within 30 days" in d, d)
            varies = what.endswith("estimate")
            check(f"{what}: it gives the record's own reason the pay isn't known",
                  ("the amount changes monthly" in d) == varies and ("no gross salary or usual amount is set" in d) == (not varies), d)
    check(f"{what}: the other joiner reminders are given as before", others <= keys, sorted(keys))
    task = con.execute("SELECT * FROM tasks WHERE entity_id = ? AND code = ?", (QZA, f"joiner-{KEY}-{pid}")).fetchone()
    check(f"{what}: the checklist {'has' if wants else 'has no'} the stamp item", bool(task) == wants)
con.close()

readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "stamp_reminder_gross_test" in readme)
print(f"\n{len(passed)} passed, {len(failures)} failed")
if failures:
    raise SystemExit(1)
