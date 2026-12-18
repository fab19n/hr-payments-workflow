"""Search finds an amount typed the way the app shows it, with RM, MYR or USD in front (review R59), on made-up records only.

Search found "2,500" and "2500" but not "RM 2500" or "RM2,500.00", the way amounts are shown on every page: RM was taken
as a word that must be in the text. Now a leading RM, MYR or USD before an amount is left out, joined to it or as a word
of its own, and the thousands commas are left out as before. Checks:
1. "2500", "2,500", "RM 2500", "RM2,500.00", "rm 2,500.00", "MYR 2500", "USD2500" all find a payment of RM 2,500.00, and
   a bank line of the same amount;
2. "RM 2500 lantern" still needs every other word to match;
3. a currency word not before an amount is kept as typed: "USD" finds a payment whose description holds USD, and
   "RM" alone does not find every amount;
4. a pay payment of that amount is still not found by the amount with RM in front (it shows no amount).

Run: .venv\\Scripts\\python -m synthetic_tests.search_currency_test
"""
import json
import os
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-search-currency-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8781}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from hrp.search import words_of  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "WLD", "name": "Wendlow Dray Sdn Bhd", "accounts": [{"label": "Wendlow main", "bank": "Sample Bank", "number": "000-881"}]},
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
assert config.SETTINGS["port"] != 8626
meta = c.get(BASE + "/api/meta", headers=H).get_json()
EID = meta["entities"][0]["id"]
ACCT = meta["entities"][0]["accounts"][0]["id"]
M, NOW = "2026-10", db.now()


def one(sql, args=()):
    con = db.connect()
    con.arm("user", "test: made-up records")
    rid = con.execute(sql, args).lastrowid
    con.commit()
    con.disarm()
    con.close()
    return rid


def pay(desc, amount, category="other"):
    return one("""INSERT INTO payments (entity_id, month, category, description, amount, due_date, created_at, account_id)
                  VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (EID, M, category, desc, amount, f"{M}-20", NOW, ACCT))


lantern = pay("Lantern repair works", 2500.0)
other = pay("Courier charges", 41.0)
usd = pay("USD software licence", 99.0)
salary = pay("Salary Oct - Corwen Thale", 2500.0, "salary")
stmt = one("INSERT INTO statements (account_id, month, imported_at, check_ok) VALUES (?, ?, ?, 1)", (ACCT, M, NOW))
line = one("INSERT INTO statement_lines (statement_id, line_no, txn_date, description, amount, balance) VALUES (?, 1, ?, 'IBG DR LANTERN WORKS', -2500.0, 100)",
           (stmt, f"{M}-21"))


def s(qs):
    r = c.get(BASE + "/api/search", query_string={"q": qs, "entity_id": "all", "month": "all"}, headers=H)
    assert r.status_code == 200, (qs, r.status_code, r.data[:300])
    return r.get_json()


def ids(res, kind):
    return [r["id"] for g in res["groups"] if g["kind"] == kind for r in g["rows"]]


# 1. the amount with or without the currency, commas or none
for typed in ("2500", "2,500", "RM 2500", "RM2,500.00", "rm 2,500.00", "MYR 2500", "USD2500", "RM 2,500"):
    res = s(typed)
    check(f"'{typed}' finds the payment of RM 2,500.00", lantern in ids(res, "payment") and other not in ids(res, "payment"), ids(res, "payment"))
    check(f"'{typed}' finds the bank line of 2,500.00", line in ids(res, "bank_line"), ids(res, "bank"))
check("the query is searched without the currency word", words_of("RM 2500 lantern") == ("2500 lantern", ["2500", "lantern"])
      and words_of("RM2,500.00") == ("2,500.00", ["2,500.00"]), [words_of("RM 2500 lantern"), words_of("RM2,500.00")])

# 2. every other word still matches
check("'RM 2500 lantern' finds the lantern payment", lantern in ids(s("RM 2500 lantern"), "payment"))
check("'RM 2500 courier' finds nothing (every word must match)", not ids(s("RM 2500 courier"), "payment"), ids(s("RM 2500 courier"), "payment"))

# 3. a currency word not before an amount is kept
check("'USD' alone finds the payment whose description holds USD", ids(s("USD"), "payment") == [usd], ids(s("USD"), "payment"))
check("'USD software' keeps USD as a word", ids(s("USD software"), "payment") == [usd], ids(s("USD software"), "payment"))
check("'RM' alone does not find every amount", not ids(s("RM"), "payment"), ids(s("RM"), "payment"))

# 4. a pay payment stays unfound by its amount, with RM in front too
check("a pay payment of the same amount is not found by 'RM 2,500.00'", salary not in ids(s("RM 2,500.00"), "payment"), ids(s("RM 2,500.00"), "payment"))
check("nor by 'RM2500'", salary not in ids(s("RM2500"), "payment"))

print()
print("FAILED: " + ", ".join(failures) if failures else "All search currency checks passed.")
raise SystemExit(1 if failures else 0)
