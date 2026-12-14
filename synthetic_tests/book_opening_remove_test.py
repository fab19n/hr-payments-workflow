"""A book opening removed, and one typed against what the books carry (review R35), on made-up records only, through the
real routes, for a company kept here. Account Main has books from August 2026 (opening 1,000) and payments of 100, 50 and
20 in August, September and October, so the books carry 900 into September, 850 into October and 830 into November:
  - an opening typed with the figure the books already carry into the month saves without asking;
  - one that differs asks first, naming both figures ("Your books carry RM 830.00 into November 2026; this opening says
    RM 700.00. Save it anyway?"), keeps nothing, and saves with the yes;
  - each opening is listed for the page; Remove asks first (a preview naming the account, month and balance that keeps
    nothing), removes it with a History line, and offers Undo, which puts it back as it was; with no earlier opening but a
    later one, the question and the words after name only the months up to the later opening as needing one;
  - Remove is refused, with nothing changed, when a month whose books the opening sets is marked reconciled ("Un-reconcile
    September 2026 first") or filed; a month after the next opening doesn't stop it;
  - Undo of a removal is refused once a month it sets is filed since.

Run: .venv\\Scripts\\python -m synthetic_tests.book_opening_remove_test
"""
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-book-opening-remove-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8768}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QOB", "name": "Quillbrook Oaks Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-773"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def call(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    return r.status_code, (r.get_json(silent=True) or {})


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


def by_hand(what, sql, args=()):
    con = db.connect()
    con.arm("user", f"test: {what}")
    con.execute(sql, args)
    con.commit()
    con.close()


EID = q("SELECT id FROM entities WHERE code = 'QOB'")[0]["id"]
AID = q("SELECT id FROM accounts WHERE entity_id = ?", (EID,))[0]["id"]
NOW = db.now()
con = db.connect()
con.arm("user", "test: made-up books from August 2026")
con.execute("UPDATE entities SET first_month = '2026-08' WHERE id = ?", (EID,))
con.execute("INSERT INTO book_openings (account_id, month, amount, set_at) VALUES (?, '2026-08', 1000, ?)", (AID, NOW))
for day, amt in (("2026-08-10", 100), ("2026-09-10", 50), ("2026-10-10", 20)):
    con.execute("""INSERT INTO payments (entity_id, month, account_id, category, description, amount, due_date, paid_date, paid_source,
                   direction, created_at) VALUES (?, ?, ?, 'other', 'Made-up rent', ?, ?, ?, 'manual', 'out', ?)""",
                (EID, day[:7], AID, amt, day, day, NOW))
for m in ("2026-08", "2026-09", "2026-10", "2026-11"):
    con.execute("INSERT OR IGNORE INTO months (entity_id, month, generated_at) VALUES (?, ?, ?)", (EID, m, NOW))
con.commit()
con.close()
ACC = {"entity_id": EID, "account_id": AID}


def opening(month):
    rows = q("SELECT amount, set_at FROM book_openings WHERE account_id = ? AND month = ?", (AID, month))
    return rows[0] if rows else None


def history():
    return q("SELECT what FROM activity ORDER BY id DESC LIMIT 1")[0]["what"]


# ---------- typed against what the books carry ----------
code, r = call("post", "/api/recon/book-opening", json={**ACC, "month": "2026-10", "amount": 850})
check("an opening typed with the figure the books carry into October saves without asking",
      code == 200 and opening("2026-10")["amount"] == 850, (code, r))
code, r = call("post", "/api/recon/book-opening", json={**ACC, "month": "2026-11", "amount": 700})
check("an opening that differs asks first, naming both figures, and keeps nothing",
      code == 409 and r.get("ask") == "carried" and opening("2026-11") is None
      and r.get("error") == "Your books carry RM 830.00 into November 2026; this opening says RM 700.00. Save it anyway?", (code, r))
code, r = call("post", "/api/recon/book-opening", json={**ACC, "month": "2026-11", "amount": 700, "carried_ok": True})
check("...and saves with the yes", code == 200 and opening("2026-11")["amount"] == 700, (code, r))
code, r = call("get", f"/api/recon/year?entity={EID}&account={AID}&year=2026")
check("the page lists every opening set so far",
      [(o["month"], o["amount"]) for o in r.get("openings", [])] == [("2026-08", 1000), ("2026-10", 850), ("2026-11", 700)], r.get("openings"))

# ---------- Remove, its question and its Undo ----------
was = opening("2026-11")
code, r = call("post", "/api/recon/book-opening/remove", json={**ACC, "month": "2026-11", "preview": True})
check("Remove asks first, naming the account, the month and the balance, and the preview keeps nothing",
      code == 200 and "Main" in r.get("question", "") and "November 2026" in r["question"] and "RM 700.00" in r["question"]
      and opening("2026-11") is not None, (code, r))
code, r = call("post", "/api/recon/book-opening/remove", json={**ACC, "month": "2026-11"})
check("...the yes removes it, saying the books carry on from the October opening",
      code == 200 and opening("2026-11") is None and "carry on from the October 2026 opening" in r.get("words", ""), (code, r))
check("...with a History line naming it", history() == "Removed the book opening of Main for November 2026 (RM 700.00)", history())
offers = (r.get("undo") or {}).get("offers")
check("...and Undo offered", bool(offers), r)
code, u = call("post", "/api/undo", json={"offers": offers or []})
check("Undo puts it back exactly as it was (amount and the day it was typed)", code == 200 and opening("2026-11") == was, (code, u, opening("2026-11")))

# ---------- the question when a later opening is set ----------
code, r = call("post", "/api/recon/book-opening/remove", json={**ACC, "month": "2026-08", "preview": True})
check("Remove of the first opening, with a later one set, names only the months up to it as needing an opening",
      code == 200 and r.get("question") == "Remove the book opening of Main for August 2026, RM 1,000.00? August and September 2026 "
      "then show Needs book opening until one is typed; from October 2026 the books carry on from that opening."
      and opening("2026-08") is not None, (code, r))
was = opening("2026-08")
code, r = call("post", "/api/recon/book-opening/remove", json={**ACC, "month": "2026-08"})
check("...the words after the removal say the same",
      code == 200 and r.get("words") == "Book opening of Main for August 2026 removed. August and September 2026 then show Needs "
      "book opening until one is typed; from October 2026 the books carry on from that opening.", (code, r))
code, u = call("post", "/api/undo", json={"offers": (r.get("undo") or {}).get("offers") or []})
check("...(and Undo puts it back)", code == 200 and opening("2026-08") == was, (code, u))
from hrp import recon  # noqa: E402
check("a run of months is named in words", [recon._months_named(*x) for x in (("2026-08", "2026-08"), ("2026-08", "2026-11"),
                                                                              ("2026-12", "2027-01"), ("2026-11", "2027-02"))]
      == ["August 2026", "August to November 2026", "December 2026 and January 2027", "November 2026 to February 2027"])

# ---------- refusals ----------
by_hand("September 2026 marked reconciled",
        "INSERT INTO statements (account_id, month, opening, closing, imported_at, check_ok, reconciled_at, reconciled_how) "
        "VALUES (?, '2026-09', 900, 850, ?, 1, ?, 'review')", (AID, NOW, NOW))
code, r = call("post", "/api/recon/book-opening/remove", json={**ACC, "month": "2026-08", "preview": True})
check("Remove of the August opening is refused while September, whose books it sets, is marked reconciled",
      code == 409 and "Un-reconcile September 2026 first" in r.get("error", ""), (code, r))
code, r = call("post", "/api/recon/book-opening/remove", json={**ACC, "month": "2026-08"})
check("...also without the preview, and nothing changes", code == 409 and opening("2026-08")["amount"] == 1000, (code, r))

by_hand("October 2026 filed", "UPDATE months SET closed_at = ? WHERE entity_id = ? AND month = '2026-10'", (NOW, EID))
code, r = call("post", "/api/recon/book-opening/remove", json={**ACC, "month": "2026-10"})
check("Remove of the October opening is refused while October is filed, and nothing changes",
      code == 409 and "October 2026 is filed for QOB" in r.get("error", "") and opening("2026-10")["amount"] == 850, (code, r))
code, r = call("post", "/api/recon/book-opening/remove", json={**ACC, "month": "2026-11"})
check("a filed October before the November opening doesn't stop its Remove", code == 200 and opening("2026-11") is None, (code, r))
offers = (r.get("undo") or {}).get("offers")
by_hand("November 2026 filed", "UPDATE months SET closed_at = ? WHERE entity_id = ? AND month = '2026-11'", (NOW, EID))
code, u = call("post", "/api/undo", json={"offers": offers or []})
check("Undo of the removal is refused once November is filed since, and nothing changes",
      code != 200 and "November 2026 is filed" in u.get("error", "") and opening("2026-11") is None, (code, u))

print()
if failures:
    print(f"{len(failures)} FAILED")
    raise SystemExit(1)
print("All passed.")
