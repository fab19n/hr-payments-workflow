"""Account lines filled from earlier payments whose description differs only by the month (review R37), on made-up
records only, through the real routes, for a company kept in SQL Account with two bank accounts:
  - month names (full and short, any case) and years (4 digits, and 2 just after a month word) are left out when a new
    payment's description is compared with earlier ones, with the spaces and punctuation they leave: "Electricity Jan" is
    filled from "Electricity Dec 2026", for a payment saved and for Add payment's preview; words that only start like a
    month ("Decor", "Maybank") are kept;
  - filled only when every earlier payment it is like agrees on the accounts; when they differ, nothing is filled;
  - an exact match keeps working as before (the latest one), even when the month-free ones differ; an exact match
    through an SQL voucher linked to an earlier payment comes before a month-free one booked to another account;
  - with no bank account chosen, the booked side is filled and the bank side waits: the dialog shows Booked to with its
    note that no bank account is chosen; the booked line follows the amount, and choosing the bank account makes the
    bank's line, as a two-line entry; so does giving the chosen bank account its code in Setup later, unless the
    payment's month is filed, whose dialog then says the bank's line is missing (and Booked to saved again makes it).

Run: .venv\\Scripts\\python -m synthetic_tests.account_lines_month_words_test
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlencode

tmp = Path(tempfile.mkdtemp(prefix="hrp-account-lines-month-words-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8771}), encoding="utf-8")  # never the live app's port

from hrp import acctlines, config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_source  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QLM", "name": "Quillmarsh Lamps Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-776"},
                                                                    {"label": "Spare", "bank": "Sample Bank", "number": "000-777"},
                                                                    {"label": "Petty", "bank": "Sample Bank", "number": "000-778"},
                                                                    {"label": "Reserve", "bank": "Sample Bank", "number": "000-779"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:1200])


def run(sql, args=()):
    con = db.connect()
    con.arm("user", "test: made-up records")
    con.execute(sql, args)
    con.commit()
    con.close()


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626
EID = q("SELECT id FROM entities WHERE code = 'QLM'")[0]["id"]
MAIN = q("SELECT id FROM accounts WHERE label = 'Main'")[0]["id"]
SPARE = q("SELECT id FROM accounts WHERE label = 'Spare'")[0]["id"]
PETTY = q("SELECT id FROM accounts WHERE label = 'Petty'")[0]["id"]
RESERVE = q("SELECT id FROM accounts WHERE label = 'Reserve'")[0]["id"]
run("UPDATE accounts SET gl_code = '3100-001' WHERE id = ?", (MAIN,))
run("UPDATE accounts SET gl_code = '3100-002' WHERE id = ?", (SPARE,))
for code, name in (("3100-001", "Bank Main"), ("3100-002", "Bank Spare"), ("6100-01", "Electricity"), ("6200-01", "Phone line A"),
                   ("6200-02", "Phone line B"), ("6300-01", "Water"), ("6300-02", "Water other"), ("6400-01", "Decor"),
                   ("6500-01", "Repairs"), ("6900-02", "Sundry"), ("3100-003", "Bank Petty"), ("3100-004", "Bank Reserve")):
    run("INSERT INTO gl_accounts (entity_id, code, name, active) VALUES (?, ?, ?, 1)", (EID, code, name))


def j(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    out = r.get_json(silent=True) or {}
    assert r.status_code == 200, (method, path, r.status_code, out)
    return out


def add(desc, due, amount, account=MAIN, entry=None):
    body = {"entity_id": EID, "month": due[:7], "description": desc, "category": "utility", "direction": "out", "due_date": due,
            "amount": amount, "account_id": account}
    if entry:
        body["entry"] = {"mode": "booked", "account": entry}
    return j("post", "/api/payments", json=body)["id"]


def short(pid):
    return [(r["account_code"], r["debit"], r["credit"], r["role"])
            for r in q("SELECT * FROM payment_lines WHERE payment_id = ? ORDER BY line_no", (pid,))]


def view(pid):
    p = q("SELECT entity_id, month FROM payments WHERE id = ?", (pid,))[0]
    m = j("get", f"/api/month?entity={EID}&month={p['month']}")
    return next(x for x in m["payments"] if x["id"] == pid)["entry"]


def suggest(desc, account=MAIN):
    return j("get", "/api/entry/suggest?" + urlencode({"entity": EID, "category": "utility", "direction": "out", "description": desc,
                                                      "account_id": account or "", "due_date": "2027-03-10", "amount": 50}))


# ---------- what is left out ----------
keys = {t: acctlines.desc_key(t) for t in ("Electricity Dec", "Electricity Jan 2026", "ELECTRICITY - DECEMBER 2026", "Electricity, Nov 26",
                                           "electricity sept25", "Decor fee", "Maybank charge", "Dec 2026")}
check("month words and years are left out, with the punctuation they leave, in any case",
      {keys[t] for t in ("Electricity Dec", "Electricity Jan 2026", "ELECTRICITY - DECEMBER 2026", "Electricity, Nov 26", "electricity sept25")}
      == {"electricity"}, keys)
check("...words that only start like a month are kept", keys["Decor fee"] == "decor fee" and keys["Maybank charge"] == "maybank charge", keys)
check("...and a description that is only a month and year compares with nothing", keys["Dec 2026"] == "", keys)

# ---------- filled from a month-free match ----------
dec = add("Electricity Dec 2026", "2026-12-10", 210.4, entry="6100-01")
check("the earlier payment has its two lines", short(dec) == [("6100-01", 210.4, 0, "booked"), ("3100-001", 0, 210.4, "bank")], short(dec))
jan = add("Electricity Jan", "2027-01-10", 198.1)
check("a payment whose description differs only by the month is filled from it",
      short(jan) == [("6100-01", 198.1, 0, "booked"), ("3100-001", 0, 198.1, "bank")], short(jan))
note = q("SELECT fill_source, fill_note FROM payment_lines WHERE payment_id = ? ORDER BY line_no", (jan,))[0]
check("...saying where they came from", note["fill_source"] == "same" and "Electricity Dec 2026" in (note["fill_note"] or ""), note)
s = suggest("ELECTRICITY - FEBRUARY 2027")
check("Add payment's preview fills it too", s.get("mode") == "booked" and s.get("account") == "6100-01", s)
check("a description with nothing like it before fills nothing", suggest("Decor fee Feb").get("mode") == "none")

# ---------- ambiguous: nothing ----------
add("Phone Nov", "2026-11-12", 80, entry="6200-01")
add("Phone Dec", "2026-12-12", 85, entry="6200-02")
ph = add("Phone Jan", "2027-01-12", 90)
check("when the earlier month-free matches differ on the accounts, nothing is filled", short(ph) == [], short(ph))
check("...nor in Add payment's preview", suggest("Phone Feb").get("mode") == "none")

# ---------- an exact match as before ----------
add("Water bill", "2026-10-05", 30, entry="6300-02")
add("Water bill Nov", "2026-11-05", 31, entry="6300-01")
add("Water bill", "2026-12-05", 32, entry="6300-02")
w = add("Water bill", "2027-01-05", 33)
check("an exact match fills from the latest exact one, as before, though the month-free ones differ",
      short(w) == [("6300-02", 33, 0, "booked"), ("3100-001", 0, 33, "bank")], short(w))

# ---------- an exact match through SQL comes before a month-free one ----------


def packet(rows):
    def attrs(r):
        return " ".join('%s="%s"' % (k, v) for k, v in r.items())
    return ('<?xml version="1.0" standalone="yes"?><DATAPACKET Version="2.0"><METADATA><FIELDS/><PARAMS/></METADATA><ROWDATA>'
            + "".join("<ROW %s/>" % attrs(r) for r in rows) + "</ROWDATA></DATAPACKET>")


def sql_voucher(no_, amount, when, desc):
    """A made-up SQL payment voucher pasted in, and its account lines as SQL's GL Journal of Transaction gives them."""
    row = {"DOCKEY": "901", "DOCNO": no_, "DOCTYPE": "PV", "DOCDATE": when.replace("-", ""), "DESCRIPTION": desc,
           "DOCAMT": f"{amount:.2f}", "CANCELLED": "FALSE", "PAYMENTMETHODDESC": "BANK", "DR": "0.00", "CR": f"{amount:.2f}"}
    pre = j("post", "/api/sql/preview", json={"entity_id": EID, "text": packet([row])})
    j("post", "/api/sql/apply", json={"token": pre["token"], "header_row": pre["header_row"], "mapping": pre["mapping"], "links": {}})
    con = db.connect()
    con.arm("user", "test: made-up records")
    imp = con.execute("INSERT INTO sql_imports (entity_id, filename, imported_at, entries, linked) VALUES (?, 'journal.xml', ?, 0, 0)",
                      (EID, db.now())).lastrowid
    b = con.execute("INSERT INTO ledger_batches (entity_id, origin, report, sql_import_id, read_at) VALUES (?, 'sql', 'journal', ?, ?)",
                    (EID, imp, db.now())).lastrowid
    sen = int(round(amount * 100))
    d = con.execute("""INSERT INTO ledger_docs (entity_id, origin, doc_no, doc_key, doc_date, book, description, dr_sen, cr_sen, line_count,
                       fingerprint, batch_id) VALUES (?, 'sql', ?, ?, ?, 'bank', 'made up', ?, ?, 2, ?, ?)""",
                    (EID, no_, no_.upper(), when, sen, sen, f"fp-{no_}", b)).lastrowid
    for i, (code, dr, cr) in enumerate((("6500-01", sen, 0), ("3100-001", 0, sen)), 1):
        con.execute("INSERT INTO ledger_lines (doc_id, entity_id, seq, account_code, description, dr_sen, cr_sen) VALUES (?, ?, ?, ?, 'SQL line', ?, ?)",
                    (d, EID, i, code, dr, cr))
    con.commit()
    con.close()
    return q("SELECT id FROM sql_entries WHERE doc_no = ?", (no_,))[0]["id"]


add("Aircond repair June", "2026-06-08", 400, entry="6900-02")
july = j("post", "/api/payments", json={"entity_id": EID, "month": "2026-07", "description": "Aircond repair", "category": "utility",
                                         "direction": "out", "due_date": "2026-07-08", "amount": 700, "account_id": MAIN,
                                         "entry": {"mode": "none"}})["id"]
check("(the earlier exact match has no lines of its own)", short(july) == [], short(july))
j("post", f"/api/sql/entries/{sql_voucher('PV-7001', 700, '2026-07-08', 'AIRCOND REPAIR JULY')}", json={"payment_id": july})
rep = add("Aircond repair", "2026-08-08", 650)
got = q("SELECT account_code, fill_source FROM payment_lines WHERE payment_id = ? ORDER BY line_no", (rep,))
check("an exact match through the SQL voucher linked to an earlier payment fills before a month-free match on another account",
      [(r["account_code"], r["fill_source"]) for r in got] == [("6500-01", "sql"), ("3100-001", "sql")], got)
s = j("get", "/api/entry/suggest?" + urlencode({"entity": EID, "category": "utility", "direction": "out", "description": "Aircond repair",
                                               "account_id": MAIN, "due_date": "2026-08-20", "amount": 50}))
check("...in Add payment's preview too", s.get("account") == "6500-01", s)

# ---------- no bank account chosen: the bank side waits ----------
mar = add("Electricity March 2027", "2027-03-10", 205, account=None)
check("with no bank account chosen, the booked side is filled and the bank side waits", short(mar) == [("6100-01", 205, 0, "booked")], short(mar))
v = view(mar)
check("...the dialog shows Booked to, saying no bank account is chosen, with no note that the lines don't balance",
      v["mode"] == "booked" and v["account"] == "6100-01" and v["bank"] is None
      and [n["kind"] for n in v["notes"]] == ["no_bank"], v)
s = suggest("Electricity April", account=None)
check("...Add payment's preview fills Booked to as well", s.get("mode") == "booked" and s.get("account") == "6100-01"
      and [l["role"] for l in s["lines"]] == ["booked"], s)
j("patch", f"/api/payments/{mar}", json={"amount": 207.5})
check("...the booked line follows the amount", short(mar) == [("6100-01", 207.5, 0, "booked")], short(mar))
j("patch", f"/api/payments/{mar}", json={"account_id": SPARE})
check("...and choosing the bank account makes the bank's line on its code, as a two-line entry",
      short(mar) == [("6100-01", 207.5, 0, "booked"), ("3100-002", 0, 207.5, "bank")] and view(mar)["mode"] == "booked"
      and not view(mar)["notes"], (short(mar), view(mar)))
src = q("SELECT fill_source FROM payment_lines WHERE payment_id = ? ORDER BY line_no", (mar,))
check("...the bank's line said to come from where the booked one came from", [r["fill_source"] for r in src] == ["same", "same"], src)

# ---------- the chosen bank account gets its code later ----------
apr = add("Electricity April 2027", "2027-04-10", 55, account=None)
j("patch", f"/api/payments/{apr}", json={"account_id": PETTY})
check("moved to a bank account with no code, the booked line still waits", short(apr) == [("6100-01", 55, 0, "booked")], short(apr))
check("...saying the bank account has no code", [n["kind"] for n in view(apr)["notes"]] == ["no_code"], view(apr))
j("patch", f"/api/setup/accounts/{PETTY}", json={"fields": {"gl_code": "3100-003"}})
check("giving that bank account its code in Setup makes the waiting payment's bank line on it",
      short(apr) == [("6100-01", 55, 0, "booked"), ("3100-003", 0, 55, "bank")] and not view(apr)["notes"], (short(apr), view(apr)))
may = add("Electricity May 2027", "2027-05-10", 60, account=None)
j("patch", f"/api/payments/{may}", json={"account_id": RESERVE})
run("INSERT INTO months (entity_id, month, generated_at, closed_at) VALUES (?, '2027-05', ?, ?) "
    "ON CONFLICT (entity_id, month) DO UPDATE SET closed_at = excluded.closed_at", (EID, db.now(), db.now()))
j("patch", f"/api/setup/accounts/{RESERVE}", json={"fields": {"gl_code": "3100-004"}})
v = view(may)
check("a filed month's waiting payment is left as it is when its bank account gets a code",
      short(may) == [("6100-01", 60, 0, "booked")], short(may))
check("...and its dialog says the bank's line is missing and the lines don't balance, with no Save to suggest",
      [n["kind"] for n in v["notes"]] == ["bank_missing"] and "Reserve" in v["notes"][0]["text"]
      and "don't balance" in v["notes"][0]["text"] and "Save" not in v["notes"][0]["text"], v)
run("UPDATE months SET closed_at = NULL WHERE entity_id = ? AND month = '2027-05'", (EID,))
v = view(may)
check("...once reopened, it says Booked to saved again makes it", [n["kind"] for n in v["notes"]] == ["bank_missing"]
      and "Save Booked to again" in v["notes"][0]["text"], v)
# The dialog, as the page has it (enSum and enStale run in Node): a waiting booked line whose bank account has its code now
# is said to be missing its bank line, and Save sends Booked to again (enBankStale).
APP = app_source()
grab = lambda pat: re.search(pat, APP, re.S | re.M).group(0)  # noqa: E731
src = "\n".join([grab(r"^const enCode = .*?;$"), grab(r"^const enName = .*?;$"), grab(r"^const enShow = .*?;$"), grab(r"^function enTwo\(.*?^\}$"),
                 grab(r"^const enMoney = .*?;$"), grab(r"^function enStale\(C\) \{.*?^\}$"), grab(r"^function enMoved\(C\) \{.*?^\}$"),
                 grab(r"^function enSum\(C\) \{.*?^\}$"), grab(r"^function enNote\(.*?^\}$")])
probe = tmp / "page.js"
probe.write_text(f"""
const state = {{ meta: {{ entities: [] }} }}, esc = s => String(s), icon = () => "", addrOf = () => "#/setup", enDirty = () => false;
const money = (n, cur) => "RM " + Number(n).toFixed(2);
const enCharts = {{}};
{src}
const view = {json.dumps(v)};
const C = {{ k: "pd", eid: {EID}, D: {{ mode: "booked", account: "6100-01", description: "" }}, cur: "MYR", amount: 60, dir: "out",
  payDesc: "Electricity May 2027", bank: view.bank, view }};
console.log(JSON.stringify({{ stale: enStale(C), sum: enSum(C) }}));
""", encoding="utf-8")
out = subprocess.run([shutil.which("node") or "node", str(probe)], capture_output=True, text=True, encoding="utf-8")
check("(the page's code runs in Node)", out.returncode == 0, out.stderr[-800:])
page = json.loads(out.stdout or "{}")
check("...the dialog counts it as to save again and says Save makes the bank's line on Reserve's code",
      page.get("stale") == {"missing": True} and "wasn't made" in page.get("sum", "") and "3100-004" in page.get("sum", ""), page)
j("patch", f"/api/payments/{may}", json={"entry": {"mode": "booked", "account": "6100-01"}})
check("...and it does", short(may) == [("6100-01", 60, 0, "booked"), ("3100-004", 0, 60, "bank")] and not view(may)["notes"],
      (short(may), view(may)))

# An update step that drops a column calls audit.drop_triggers first (audit.py): the new trigger reads months.closed_at,
# so it goes with the audit triggers, and start-up's acctlines.ensure puts it back.
from hrp import audit  # noqa: E402
con = db.connect()
audit.drop_triggers(con)
try:
    con.execute("ALTER TABLE months DROP COLUMN closed_at")
    dropped = True
except sqlite3.OperationalError as ex:
    dropped = str(ex)
check("an update step can drop a months column after audit.drop_triggers, as audit.py says", dropped is True, dropped)
con.rollback()
con.execute("ALTER TABLE months ADD COLUMN closed_at TEXT") if dropped is True and "closed_at" not in [r[1] for r in con.execute("PRAGMA table_info(months)")] else None
check("...and start-up puts acctline_wait_code back", "acctline_wait_code" in acctlines.ensure(con)
      and con.execute("SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = 'acctline_wait_code'").fetchone())
con.rollback()
con.close()

print()
if failures:
    print(f"{len(failures)} FAILED")
    raise SystemExit(1)
print("All passed.")
