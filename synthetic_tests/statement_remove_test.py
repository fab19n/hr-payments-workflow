"""Remove statement, and Undo after an import and after a removal (review R31, hrp/stmtremove.py), on made-up records only.
The PDF reader is stood in for by made-up statement text, so the real statement reader and import run on it.

Checks:
- an import offers Undo; the Undo takes the whole import back as Remove would: the statement and its lines gone, the
  payment its lines paid back to not paid exactly as before, the account number it filled in cleared again, the PDF's
  record marked removed and the file still on disk; the months it set up stay set up;
- Remove asks first (a preview that keeps nothing and seals no entry), naming only what applies: its lines, the payments
  they paid going back to not paid, a line explained as a bank charge, a payment made from its lines that stays, the
  account number it filled in; in words that fit one line and one payment ("Its 1 line goes, and the 1 payment it
  paid goes back to not paid");
- removing takes away the statement, its lines, their links and explanations; a payment a line paid goes back to not
  paid; a payment made from its lines stays, unlinked, with its amount and paid date; the account number the import set is cleared; the PDF is kept
  (marked removed, file on disk); one entry in the audit trail with the reason "Statement removed: <account>, <month>,
  N lines" and the activity log says so;
- Undo of the removal puts everything back exactly as it was (statement, lines, links, explanations, payments' paid
  state, the account, the PDF's record), as one entry of its own;
- refused, with nothing changed: a month marked reconciled ("Un-reconcile it first"), a filed month ("Reopen it on the
  Monthly checklist first"), another company's statement; Undo of a removal refused when a payment it changed was
  changed again since, and when a statement of the same account and month was imported since (no two for one month);
- a statement whose line paid an earlier month's payment, that month filed, for a company kept here: Remove refused
  ("Reopen it on the Monthly checklist first"), with nothing changed; its import offers no Undo (it would be refused at
  once); an import whose earlier month is filed after it has its Undo refused;
- another account's line whose note named one of the statement's lines as the other side of an own-account transfer
  reads "other account's statement not imported yet" again after the removal, and as before after its Undo;
- not only the latest statement can be removed; it works for a company kept here and one kept in SQL Account alike;
- the audit trail's hash chain checks out and every record agrees with the trail; the page has the button and the
  import's message offers Undo; the README lists this test.

Run: .venv\\Scripts\\python -m synthetic_tests.statement_remove_test
"""
import io
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-stmt-remove-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8773}), encoding="utf-8")  # never the live app's port

from hrp import audit, auditread, config, db, statements  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QCU", "name": "Quillcoin Umber Sdn Bhd", "uses_sql": False, "accounts": [
        {"label": "Umber main", "bank": "Sample Bank", "number": ""}]},
    {"code": "VRL", "name": "Vireo Lantern Sdn Bhd", "uses_sql": True, "accounts": [
        {"label": "Lantern current", "bank": "Sample Bank", "number": "514000000077"}]},
    {"code": "PWX", "name": "Pewterix Sample Sdn Bhd", "uses_sql": False, "accounts": [
        {"label": "Pewter main", "bank": "Sample Bank", "number": ""},
        {"label": "Pewter FCA", "bank": "Sample Bank", "number": ""}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900])


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


def write(why, *stmts):
    con = db.connect()
    con.arm("user", "test: " + why)
    for sql, args in stmts:
        con.execute(sql, args)
    con.commit()
    con.disarm()
    con.close()


db.init()
_c = db.connect()
LINKS = db.line_links(_c)  # where a bank line's links to payments are read
_c.close()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626


def call(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    return r.status_code, (r.get_json(silent=True) or {})


ENT = {r["code"]: r["id"] for r in q("SELECT id, code FROM entities")}
ACC = {r["label"]: r for r in q("SELECT * FROM accounts")}
QCU, VRL, PWX = ENT["QCU"], ENT["VRL"], ENT["PWX"]
UM, LC = ACC["Umber main"]["id"], ACC["Lantern current"]["id"]
PM, PF = ACC["Pewter main"]["id"], ACC["Pewter FCA"]["id"]


class Page:
    def __init__(self, text):
        self.text = text

    def extract_text(self):
        return self.text


def statement(number, day, lines, opening=10000.00):
    """Made-up statement text as the PDF reader would give it. lines: [(day of month, description, amount out; below 0
    for money in)]."""
    d, m, y = day[8:10], day[5:7], day[2:4]
    out, bal = [f": {number}", f"{d}/{m}/{y}", f"BEGINNING BALANCE {opening:.2f}"], opening
    for dd, desc, amt in lines:
        bal = round(bal - amt, 2)
        out.append(f"{dd:02d}/{m} {desc} {abs(amt):.2f}{'-' if amt > 0 else '+'} {bal:.2f}")
    out.append(f"ENDING BALANCE : {bal:.2f}")
    return "\n".join(out)


def upload(acct, number, day, lines, opening=10000.00):
    text = statement(number, day, lines, opening)
    statements.PdfReader = lambda f: type("R", (), {"pages": [Page(text)]})()
    return call("post", "/api/statements", content_type="multipart/form-data",
                data={"file": (io.BytesIO(b"%PDF-1.4 made-up"), "made-up.pdf"), "account_id": str(acct)})


TABLES = ("statements", "statement_lines", "statement_line_payments", "payments", "accounts", "documents", "recon_reopens")


def snap(*tables):
    out = {}
    con = sqlite3.connect(config.DB_PATH)
    try:
        for t in tables or TABLES:
            k, _, obj = audit._exprs(con, t, "X")
            out[t] = dict(con.execute(f"SELECT {k}, {obj} FROM {t} AS X").fetchall())
    finally:
        con.close()
    return out


def last_tx():
    return q("SELECT * FROM audit_tx ORDER BY id DESC LIMIT 1")[0]


def undo(offers):
    return call("post", "/api/undo", json={"offers": offers})


M = "2026-10"
LINES = [(3, "SAMPLE KEDAI LAMPU", 120.00), (9, "SAMPLE COURIER RUN", 35.00), (14, "SAMPLE SERVICE CHARGE", 5.00),
         (20, "SAMPLE TRANSFER UNKNOWN", 410.00)]
keep_reader = statements.PdfReader
try:
    call("post", "/api/months/open", json={"entity_id": QCU, "month": M})
    code, p1 = call("post", "/api/payments", json={"entity_id": QCU, "month": M, "description": "Sample Kedai Lampu", "category": "utility",
                                                   "amount": 120, "account_id": UM, "due_date": f"{M}-03"})
    P1 = p1.get("id")
    check("a made-up payment to be matched is added", code == 200 and P1, p1)

    # ---------- Undo straight after an import ----------
    before = snap()
    code, r = upload(UM, "514000000001", f"{M}-31", LINES)
    check("the statement is imported, its account number filled in and the payment matched", code == 200
          and q("SELECT number FROM accounts WHERE id = ?", (UM,))[0]["number"] == "514000000001"
          and q("SELECT paid_date FROM payments WHERE id = ?", (P1,))[0]["paid_date"] == f"{M}-03", r)
    check("...and the import's message offers Undo", bool((r.get("undo") or {}).get("offers")), r)
    doc = q("SELECT * FROM documents WHERE statement_id = ?", (r.get("id"),))
    tx_import = last_tx()
    code, u = undo(r["undo"]["offers"])
    check("Undo of the import is kept, and says so", code == 200 and u.get("words", "").startswith(f"The Umber main October 2026 statement is taken off again"), (code, u))
    now = snap()
    check("...the statement, its lines and links are gone", not now["statements"] and not now["statement_lines"] and not now["statement_line_payments"])
    check("...the payment it paid is back exactly as before", now["payments"] == before["payments"], (now["payments"], before["payments"]))
    check("...the account number it filled in is cleared again", now["accounts"] == before["accounts"], now["accounts"])
    d = q("SELECT * FROM documents WHERE id = ?", (doc[0]["id"],))[0] if doc else {}
    check("...the PDF's record is kept, marked removed, and the file is still on disk", bool(d.get("removed_at"))
          and (config.DOCS_DIR / d["stored_path"]).exists(), d)
    check("...the months the import set up stay set up", bool(q("SELECT 1 FROM months WHERE entity_id = ? AND month = ?", (QCU, M))))
    ut = last_tx()
    check("...as one entry of its own, an undo of the import's entry", ut["id"] == tx_import["id"] + 1
          and (ut["reason"] or "").startswith(f"Undo of entry {tx_import['id']}: statement imported"), dict(ut))

    # ---------- Remove: the question ----------
    code, r = upload(UM, "514000000001", f"{M}-31", LINES)
    SID = r.get("id")
    L = {l["line_no"]: l["id"] for l in q("SELECT id, line_no FROM statement_lines WHERE statement_id = ?", (SID,))}
    check("imported again; line 1 matched the payment", q("SELECT payment_id FROM statement_lines WHERE id = ?", (L[1],))[0]["payment_id"] == P1)
    code, made = call("post", f"/api/statement-lines/{L[2]}", json={"create_payment": {"description": "Sample courier run", "category": "other"}})
    P2 = q("SELECT payment_id FROM statement_lines WHERE id = ?", (L[2],))[0]["payment_id"]
    check("a payment is made from line 2", code == 200 and P2, made)
    code, x = call("post", f"/api/statement-lines/{L[3]}", json={"status": "no_docs", "note": "Bank charge"})
    check("line 3 is explained as a bank charge", code == 200, x)
    before = snap()
    DOC = q("SELECT document_id FROM statements WHERE id = ?", (SID,))[0]["document_id"]
    n_tx = last_tx()["id"]
    code, p = call("post", f"/api/statements/{SID}/remove", json={"entity_id": QCU, "preview": True})
    qn = p.get("question", "")
    check("the question names what goes", code == 200 and qn.startswith("Remove Umber main's October 2026 statement? Its 4 lines go, and the 1 payment they paid goes back to not paid."), (code, p))
    check("...the line explained as a bank charge", "The explanation on 1 line (a bank charge or no documents needed) goes too." in qn, qn)
    check("...the payment made from its lines, which stays", "1 payment made from its lines stays as it is, with its amount and paid date: "
          "remove it yourself if it was wrong." in qn, qn)
    check("...and the account number it filled in", "The account number it filled in (514000000001) is cleared from Umber main again." in qn, qn)
    check("the question changed nothing and sealed no entry", snap() == before and last_tx()["id"] == n_tx)

    # ---------- Remove ----------
    code, r = call("post", f"/api/statements/{SID}/remove", json={"entity_id": QCU})
    check("the statement is removed, and the message says so", code == 200 and r.get("words") ==
          "Umber main October 2026 statement removed: 4 lines, 1 payment back to not paid; 1 payment made from its lines kept. The PDF is kept.", (code, r))
    check("...with Undo offered", bool((r.get("undo") or {}).get("offers")), r)
    now = snap()
    check("...the statement, its lines, links and explanations are gone", SID not in {int(k) for k in now["statements"]}
          and not now["statement_lines"] and not now["statement_line_payments"])
    p1n = q("SELECT * FROM payments WHERE id = ?", (P1,))[0]
    check("...the payment line 1 paid is back to not paid", p1n["paid_date"] is None and p1n["paid_source"] is None, p1n)
    p2n = q("SELECT * FROM payments WHERE id = ?", (P2,))
    check("...the payment made from line 2 stays, unlinked, with its amount and paid date as the question says", bool(p2n)
          and p2n[0]["amount"] == 35.0 and p2n[0]["paid_date"] == f"{M}-09"
          and not q(f"SELECT 1 FROM {LINKS} WHERE payment_id = ?", (P2,)), p2n)
    check("...the account number the import filled in is cleared", not q("SELECT number FROM accounts WHERE id = ?", (UM,))[0]["number"])
    d = q("SELECT * FROM documents WHERE id = ?", (DOC,))[0]
    check("...the PDF is kept: its record marked removed, the file on disk", bool(d["removed_at"]) and (config.DOCS_DIR / d["stored_path"]).exists(), d)
    tx = last_tx()
    check("...in one entry with the reason 'Statement removed: Umber main, October 2026, 4 lines'",
          tx["id"] == n_tx + 1 and tx["reason"] == "Statement removed: Umber main, October 2026, 4 lines" and tx["source"] == "user", dict(tx))
    act = q("SELECT what FROM activity ORDER BY id DESC LIMIT 1")[0]["what"]
    check("...and the activity log says so", act.startswith("Removed statement Umber main October 2026: 4 lines"), act)

    # ---------- Undo of the removal ----------
    code, u = undo(r["undo"]["offers"])
    check("Undo of the removal is kept, and says so", code == 200 and u.get("words", "").startswith("The Umber main October 2026 statement is back"), (code, u))
    check("...everything is back exactly as it was (statement, lines, links, explanations, payments, account, PDF record)",
          snap() == before, {t: (len(snap()[t]), len(before[t])) for t in TABLES})
    ut = last_tx()
    check("...as one entry of its own", ut["id"] == tx["id"] + 1 and (ut["reason"] or "").startswith(f"Undo of entry {tx['id']}: statement removed"), dict(ut))

    # ---------- Undo refused when something changed since ----------
    code, r = call("post", f"/api/statements/{SID}/remove", json={"entity_id": QCU})
    check("removed again", code == 200, r)
    call("patch", f"/api/payments/{P1}", json={"notes": "A made-up note"})
    mid = snap()
    code, u = undo(r["undo"]["offers"])
    check("Undo is refused when a payment it changed was changed again since, and nothing changes", code == 409
          and "changed again since" in u.get("error", "") and snap() == mid, (code, u))

    # ---------- refusals ----------
    code, r = upload(UM, "514000000001", f"{M}-31", LINES)
    SID = r["id"]
    write("a made-up sign-off", ("UPDATE statements SET reconciled_at = ? WHERE id = ?", (db.now(), SID)))
    mid = snap()
    code, x = call("post", f"/api/statements/{SID}/remove", json={"entity_id": QCU, "preview": True})
    check("a month marked reconciled is refused: Un-reconcile it first", code == 409 and "Un-reconcile it first" in x.get("error", ""), (code, x))
    code, x = call("post", f"/api/statements/{SID}/remove", json={"entity_id": QCU})
    check("...and removing it changes nothing", code == 409 and snap() == mid, (code, x))
    write("the sign-off taken off again", ("UPDATE statements SET reconciled_at = NULL WHERE id = ?", (SID,)))
    write("a made-up filing", ("UPDATE months SET closed_at = ? WHERE entity_id = ? AND month = ?", (db.now(), QCU, M)))
    mid = snap()
    code, x = call("post", f"/api/statements/{SID}/remove", json={"entity_id": QCU})
    check("a filed month is refused: Reopen it on the Monthly checklist first", code == 409
          and x.get("error") == "October 2026 is filed for QCU, so the Umber main statement can't be removed. Reopen it on the Monthly checklist first."
          and snap() == mid, (code, x))
    write("the filing taken off again", ("UPDATE months SET closed_at = NULL WHERE entity_id = ? AND month = ?", (QCU, M)))
    code, x = call("post", f"/api/statements/{SID}/remove", json={"entity_id": VRL})
    check("another company's statement is refused", code == 404, (code, x))

    # ---------- not only the latest; a company kept in SQL Account ----------
    code, r2 = upload(UM, "514000000001", "2026-11-30", [(4, "SAMPLE NOVEMBER FEE", 12.00)], opening=9429.00)
    check("a later month is imported", code == 200, r2)
    code, x = call("post", f"/api/statements/{SID}/remove", json={"entity_id": QCU})
    check("the earlier statement can be removed, not only the latest", code == 200
          and {s["month"] for s in q("SELECT month FROM statements WHERE account_id = ?", (UM,))} == {"2026-11"}, (code, x))
    check("...and the account number stays: the later import's own number is the same", q("SELECT number FROM accounts WHERE id = ?", (UM,))[0]["number"] == "514000000001")
    code, r3 = upload(LC, "514000000077", f"{M}-31", [(6, "SAMPLE LANTERN SUPPLIES", 80.00)])
    check("a statement of a company kept in SQL Account is imported", code == 200, r3)
    before = snap()
    code, x = call("post", f"/api/statements/{r3['id']}/remove", json={"entity_id": VRL})
    check("...and removed, its account number (set in Setup, not by the import) left as it was", code == 200
          and q("SELECT number FROM accounts WHERE id = ?", (LC,))[0]["number"] == "514000000077"
          and "account number" not in x.get("words", ""), (code, x))
    code, u = undo(x["undo"]["offers"])
    check("...and its Undo puts it back exactly", code == 200 and snap() == before, (code, u))

    # ---------- a line that paid a filed earlier month's payment (a company kept here) ----------
    for mm in ("2026-09", M):
        call("post", "/api/months/open", json={"entity_id": PWX, "month": mm})
    code, pl = call("post", "/api/payments", json={"entity_id": PWX, "month": "2026-09", "description": "Sample Pewter Levy",
                                                   "category": "utility", "amount": 60, "account_id": PM, "due_date": f"{M}-06"})
    PL = pl.get("id")
    write("a made-up filing of September", ("UPDATE months SET closed_at = ? WHERE entity_id = ? AND month = '2026-09'", (db.now(), PWX)))
    code, r5 = upload(PM, "514000000301", f"{M}-31", [(6, "SAMPLE PEWTER LEVY", 60.00)])
    check("an October line pays the filed September payment", code == 200
          and q("SELECT paid_date FROM payments WHERE id = ?", (PL,))[0]["paid_date"] == f"{M}-06", (code, r5))
    check("...and the import offers no Undo, which would be refused at once", not r5.get("undo"), r5)
    mid = snap()
    FILED = ("September 2026 is filed for PWX, and a line of the Pewter main statement paid Sample Pewter Levy there, so the "
             "statement can't be removed. Reopen September 2026 on the Monthly checklist first.")
    code, x = call("post", f"/api/statements/{r5['id']}/remove", json={"entity_id": PWX, "preview": True})
    check("...Remove is refused before the question: Reopen it on the Monthly checklist first", code == 409 and x.get("error") == FILED, (code, x))
    code, x = call("post", f"/api/statements/{r5['id']}/remove", json={"entity_id": PWX})
    check("...and removing it is refused, with nothing changed", code == 409 and x.get("error") == FILED and snap() == mid, (code, x))
    write("September reopened", ("UPDATE months SET closed_at = NULL WHERE entity_id = ? AND month = '2026-09'", (PWX,)))
    code, p = call("post", f"/api/statements/{r5['id']}/remove", json={"entity_id": PWX, "preview": True})
    check("once reopened, the question fits one line and one payment", code == 200 and p.get("question", "").startswith(
        "Remove Pewter main's October 2026 statement? Its 1 line goes, and the 1 payment it paid goes back to not paid."), (code, p))
    code, x = call("post", f"/api/statements/{r5['id']}/remove", json={"entity_id": PWX})
    check("...and it is removed", code == 200, (code, x))
    code, r5 = upload(PM, "514000000301", f"{M}-31", [(6, "SAMPLE PEWTER LEVY", 60.00)])
    check("imported again with September open, Undo is offered", code == 200 and bool((r5.get("undo") or {}).get("offers")), r5)
    write("September filed after the import", ("UPDATE months SET closed_at = ? WHERE entity_id = ? AND month = '2026-09'", (db.now(), PWX)))
    mid = snap()
    code, u = undo(r5["undo"]["offers"])
    check("...and once September is filed its Undo is refused, with nothing changed", code == 409
          and u.get("error", "").startswith("September 2026 is filed for PWX, so this can't be undone.") and snap() == mid, (code, u))
    write("September reopened again", ("UPDATE months SET closed_at = NULL WHERE entity_id = ? AND month = '2026-09'", (PWX,)))

    # ---------- the other account's own-transfer note ----------
    N = "2026-11"
    code, r6 = upload(PM, "514000000301", f"{N}-30", [(5, "FUND XFER TO FCA", 250.00)], opening=9940.00)
    XL = q("SELECT id FROM statement_lines WHERE statement_id = ?", (r6.get("id"),))[0]["id"]
    WAIT = "Own-account transfer (other account's statement not imported yet)"
    NAMED = "Own-account transfer to Pewter FCA (MYR 250.00)"

    def note():
        return q("SELECT note FROM statement_lines WHERE id = ?", (XL,))[0]["note"]
    check("a transfer to the FCA waits for the other account's statement", code == 200 and note() == WAIT, (code, r6, note()))
    code, r7 = upload(PF, "514000000302", f"{N}-30", [(5, "FUND XFER FROM FCA", -250.00)], opening=1000.00)
    check("...and once the FCA statement is imported it names it", code == 200 and note() == NAMED, (code, r7, note()))
    code, p = call("post", f"/api/statements/{r7['id']}/remove", json={"entity_id": PWX, "preview": True})
    check("a one-line statement's question reads 'Its 1 line goes.'", code == 200
          and p.get("question", "").startswith("Remove Pewter FCA's November 2026 statement? Its 1 line goes."), (code, p))
    code, x = call("post", f"/api/statements/{r7['id']}/remove", json={"entity_id": PWX})
    check("...removed, the main account's line waits for the other account's statement again", code == 200 and note() == WAIT, (code, x, note()))
    code, u = undo(x["undo"]["offers"])
    check("...and the Undo names the FCA again", code == 200 and note() == NAMED, (code, u, note()))

    # ---------- Undo of a removal refused when the same month was imported again since (later records with keys above its own) ----------
    code, x = call("post", f"/api/statements/{r3['id']}/remove", json={"entity_id": VRL})
    code, r4 = upload(LC, "514000000077", f"{M}-31", [(6, "SAMPLE LANTERN SUPPLIES", 80.00)])
    check("removed, and the same October statement imported again", code == 200 and r4.get("id"), r4)
    mid = snap()
    code, u = undo(x["undo"]["offers"])
    check("...Undo of the removal is refused (no two statements for one month), and nothing changes", code == 409
          and u.get("error", "").startswith("A Lantern current October 2026 statement was imported since, so this one can't be put back beside it. "
                                            "Remove that one first.") and snap() == mid
          and len(q("SELECT 1 FROM statements WHERE account_id = ? AND month = ?", (LC, M))) == 1, (code, u))
finally:
    statements.PdfReader = keep_reader

con = db.connect()
try:
    v = audit.verify(con)
    rp = auditread.replay(con)
finally:
    con.close()
check("the hash chain checks out", v["ok"], v["problems"])
check("...and every record agrees with the trail", rp["count"] == 0, rp["problems"][:3])

root = Path(__file__).resolve().parents[1]
bank = (root / "static/js/pages/bank.js").read_text(encoding="utf-8")
evs = (root / "static/js/core/events.js").read_text(encoding="utf-8")
check("the page has Remove statement on the month and the review, asking first with the server's words",
      bank.count('data-rc-remove="${st.id}"') == 2 and "await ask(p.question" in bank and "preview: true" in bank)
check("...the click is handled, and the import's message offers Undo",
      "ds.rcRemove" in evs and "bank charges or own transfers.${r.check_ok === false" in evs  # the import's message (review R51)
      and "check the PDF.\" : \"\"}`, false, undoOffer(r));" in evs)
readme = (root / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "statement_remove_test" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
