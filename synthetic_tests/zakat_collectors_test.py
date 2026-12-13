"""Zakat known by its collector's name, or marked on its recurring payment (review R11), on made-up records only.

Zakat is about 2.5% of pay, so the Overview and Next up never show its amount (owner, 4 December). Until now it was only
known by the word "zakat": a payment called "PPZ-MAIWP - Dec" showed its amount. Checked here:
  - the collectors' names, whole words in any case (PPZ, LZS, MAIWP, Baitulmal, Pusat Pungutan, Lembaga Zakat), make a
    payment zakat, by its description or its payee's name; a word that only holds one of them (PPZA, Baitulmalam) doesn't;
  - a recurring payment marked as zakat in its drawer (update 52) makes its payments zakat whatever they are named, and the
    mark is saved, checked (yes or no only), kept in the setup file and named in History;
  - Next up and the Due and overdue card give none of those amounts;
  - Next up's one-row rule: an unpaid statutory payment of a recurring payment marked as zakat, named for no collector,
    stands for zakat, so rule 14 adds no second zakat row beside its own (review R11 follow-up).

Run: .venv\\Scripts\\python -m synthetic_tests.zakat_collectors_test
"""
import json
import os
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-zakat-collectors-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import auditread, budget, config, db, nextup, overview as ov, setupfile, statutory  # noqa: E402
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
day = lambda d: f"{M}-{d:02d}"
TODAY = date.fromisoformat(day(16))
j("post", "/api/months/open", json={"entity_id": QZA, "month": M})


def pay(desc, cat, amount, due):
    return j("post", "/api/payments", json={"entity_id": QZA, "month": M, "description": desc, "category": cat, "amount": amount,
                                            "account_id": ACCT, "due_date": day(due)})["id"]


# ---- the words ----
names = {"PPZ-MAIWP - Dec": True, "lzs contribution - sample": True, "Baitulmal Negeri - sample": True,
         "Pusat  Pungutan Zakat - sample": True, "pusat pungutan - sample": True, "Lembaga Zakat Negeri - sample": True,
         "Baitul Mal - sample": True, "PPZA stationery - sample": False, "Baitulmalam - sample": False,
         "Pusat Pungutanx - sample": False, "Electricity - sample": False}
got = {n: "zakat" in statutory.kinds_of_name(n) for n in names}
check("the collectors' names are zakat, whole words in any case; a word only holding one isn't", got == names, got)
check("kind_of_name agrees", {n: statutory.kind_of_name(n) == "zakat" for n in names} == names)

# ---- payments named after the collector ----
Z1, Z2, BILL = 54.21, 61.37, 47.47
z1 = pay("PPZ-MAIWP - Dec", "utility", Z1, 18)
z2 = pay("LZS contribution - sample", "statutory", Z2, 19)
b = pay("Stationery - sample", "utility", BILL, 18)

# ---- a recurring payment marked as zakat, its name and description naming no collector ----
Z3 = 73.19
y = j("post", "/api/payees", json={"entity_id": QZA, "name": "Majlis Sample - sample", "desc_template": "Monthly remittance - {M}",
                                   "category": "utility", "amount": Z3, "due_day": 17, "month_offset": 0, "account_id": ACCT,
                                   "zakat": 1})["id"]
con = db.connect()
row = con.execute("SELECT * FROM payees WHERE id = ?", (y,)).fetchone()
check("the mark is saved on the recurring payment", row["zakat"] == 1, dict(row))
made = [r["id"] for r in con.execute("SELECT id FROM payments WHERE payee_id = ? AND month = ?", (y, M))]
z3 = made[0] if made else None
con.close()
if z3 is None:
    z3 = pay("Monthly remittance - sample", "utility", Z3, 17)
    con = db.connect()
    con.arm("user", "test: the payment is the recurring payment's")
    con.execute("UPDATE payments SET payee_id = ? WHERE id = ?", (y, z3))
    con.commit()
    con.disarm()
    con.close()
j("post", "/api/payees", expect=400, json={"id": y, "entity_id": QZA, "name": "Majlis Sample - sample", "category": "utility",
                                           "zakat": "maybe"})
check("a mark other than yes or no is refused", True)

con = db.connect()
P = lambda i: con.execute("SELECT * FROM payments WHERE id = ?", (i,)).fetchone()
check("the payments named PPZ-MAIWP and LZS, and the one of the marked recurring payment, are zakat; the bill isn't",
      [budget.is_zakat_payment(con, P(i)) for i in (z1, z2, z3, b)] == [True, True, True, False])
rows = nextup.items(con, TODAY, QZA)
AMTS = (Z1, Z2, Z3)
said = [r for r in rows if r["amount"] in AMTS or any(f"{a:,.2f}" in r["text"] or f"{a:.2f}" in r["text"] for a in AMTS)]
check("Next up gives none of their amounts", not said, said)
named = " ".join(r["text"] for r in rows)
check("...and still names them", all(w in named for w in ("PPZ-MAIWP - Dec", "LZS contribution - sample")), named)
due = ov.card(con, "due", M, QZA, TODAY)["companies"][0]
check("Due and overdue counts them apart, with only the bill in its amounts",
      due["soon"]["zakat_n"] == 3 and due["soon"]["sums"] == {"MYR": BILL}, due)

# ---- unmarking takes it back ----
j("post", "/api/payees", json={"id": y, "entity_id": QZA, "name": "Majlis Sample - sample", "category": "utility", "zakat": 0})
check("unmarked, the recurring payment's payment is no longer zakat", not budget.is_zakat_payment(con, P(z3)))
j("post", "/api/payees", json={"id": y, "entity_id": QZA, "name": "Majlis Sample - sample", "category": "utility", "zakat": 1})
con.close()

# ---- Next up's one-row rule goes by the mark too ----
con = db.connect()
con.arm("user", "test: the marked recurring payment's payment is a statutory one")
con.execute("UPDATE payments SET category = 'statutory' WHERE id = ?", (z3,))
con.commit()
con.disarm()
e = con.execute("SELECT * FROM entities WHERE id = ?", (QZA,)).fetchone()
check("the marked payment, named for no collector, has a legal due date", db.legal_due(P(z3), None) is not None
      and not statutory.kinds_of_name(P(z3)["description"]))
covered = nextup._unpaid_statutory(con, e)
check("unpaid, it stands for zakat of its month, so rule 14 adds no second zakat row", ("zakat", M) in covered, covered)
con.close()

# ---- the setup file keeps it; History names it ----
con = db.connect()
f = setupfile.export(con, "full", payees=True)
con.close()
payees_out = (f or {}).get("payees") or []
check("the setup file keeps the mark", any(p.get("name") == "Majlis Sample - sample" and p.get("zakat") == 1 for p in payees_out),
      payees_out)
check("History names the column", auditread.FIELD_LABELS.get("zakat") == "Marked as zakat")

con = db.connect()
check("the records are at update 52 or later, with the column", con.execute("PRAGMA user_version").fetchone()[0] >= 52
      and "zakat" in {r[1] for r in con.execute("PRAGMA table_info(payees)")})
con.close()

readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "zakat_collectors_test" in readme)
print(f"\n{len(passed)} passed, {len(failures)} failed")
if failures:
    raise SystemExit(1)
