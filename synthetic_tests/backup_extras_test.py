"""Slice 9b, on made-up records only: the Backup page's extras, read from the audit trail's backup events. Whether you
are backed up (never, today, recent, stale against the reminder in Setup), the recent backups with whether each file is
still on this PC, the backup's name and size for the result, the document check saying which file is missing and which
changed, and the Audit pack page's Next step (a filed month with no backup since). Since 4 December any backup counts,
encrypted or on this PC only, with whether the last one was encrypted, and the page, the Next step and Next up's rule 13
read the same backups (auditread.last_backup). Records whose backups all predate the trail's backup events (update 17)
take the activity log's last "Backup created" line instead, not known to be encrypted, so they aren't told "never"; Next
up says "on this PC only" when the last backup wasn't encrypted; and a backup counts up to the end of its own second.
Every backup is made in this test's own temp folder.

Run: .venv\\Scripts\\python -m synthetic_tests.backup_extras_test
"""
import io
import json
import os
import stat
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-backup-extras-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

import hrp.app as hrp_app  # noqa: E402
from hrp import auditread, config, db, nextup  # noqa: E402
from hrp.app import app  # noqa: E402
from hrp.docstore import path_of  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
assert config.BACKUP_DIR.resolve().is_relative_to(tmp.resolve()), "backups go only into this test's temp folder"
config.SETTINGS.pop("backup_dir", None)  # no copy anywhere else

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QMH", "name": "Quillmoor Holdings Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-410"}]},
    {"code": "QMN", "name": "Quillmoor Notions Sdn Bhd", "uses_sql": False, "accounts": [{"label": "Current", "bank": "Sample Bank", "number": "000-420"}]},
]}), encoding="utf-8")
db.init()

passed = []


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    passed.append(name)
    print(f"PASS {name}")


client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
PW = "sample backup phrase here"


def j(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:300])
    return r.get_json()


def a_pdf(text):
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "", 12)
    pdf.cell(0, 10, text)
    return bytes(pdf.output())


def upload(pid, name):
    return j("post", "/api/upload", data={"file": (io.BytesIO(a_pdf(name)), name), "doc_type": "invoice", "payment_id": str(pid)},
             content_type="multipart/form-data")["id"]


REAL = date.today()


def days_on(n):
    """The app's today moved n days on (only the Backup status reads it here)."""
    class Later(date):
        @classmethod
        def today(cls):
            return REAL + timedelta(days=n)
    hrp_app.date = Later


def rule13(n=0):
    """Next up's backup row (rule 13) on the day n days on."""
    with db.connect() as r:
        return [x["text"] for x in nextup.items(r, REAL + timedelta(days=n)) if x["rule"] == 13]


# ---------- never backed up ----------
st = j("get", "/api/backup/status")
check("with no backup the page says never, with the folders and the reminder", st["state"] == "never" and st["recent"] == []
      and st["last"] is None and st["last_encrypted"] is None and st["every"] == 7 and st["data_dir"] == str(tmp) and st["count"] == 0, st)
check("and so does Next up", rule13() == ["Last backup: never"], rule13())

# ---------- records whose backups were all made before the trail recorded them: the activity log's line stands in ----------
OLD = (REAL - timedelta(days=10)).isoformat()
with db.connect() as r:
    r.arm("user", "test: a backup logged before the trail recorded backups")
    r.execute("INSERT INTO activity (at, what) VALUES (?, ?)", (f"{OLD}T09:30:00", nextup.BACKED_UP + "hrp-backup-old-sample.zip"))
    r.commit()
    r.disarm()
st = j("get", "/api/backup/status")
check("with no backup in the trail, the activity log's last backup counts, not known to be encrypted or not",
      st["state"] == "stale" and st["days"] == 10 and st["last"]["file"] == "hrp-backup-old-sample.zip" and st["last"]["encrypted"] is None
      and st["last"]["entry"] is None and st["last_encrypted"] is None and st["recent"] == [] and st["count"] == 0, st)
check("...and Next up gives its day, not never, and doesn't say on this PC only",
      rule13() == [f"Last backup: {db.short_day(OLD)}, 10 days ago"], rule13())

# ---------- a backup on this PC only counts as a backup (owner, 4 December), and says it isn't encrypted ----------
plain = j("post", "/api/backup", json={})
check("a backup's result names its file and size", plain["name"] and plain["size"] > 0 and plain["encrypted"] is False, plain)
st = j("get", "/api/backup/status")
check("a backup on this PC only counts: backed up today, the last backup named, not encrypted", st["state"] == "today" and st["days"] == 0
      and st["last"]["file"] == plain["name"] and st["last"]["encrypted"] is False and st["last_encrypted"] is None and st["count"] == 1
      and st["recent"][0]["file"] == plain["name"] and st["recent"][0]["encrypted"] is False and st["recent"][0]["exists"], st)
check("Next up counts the same backup: no backup row today", rule13() == [], rule13())
check("...and both say it is 7 days old a week on (the one source: the trail's backup events), Next up saying on this PC only",
      rule13(7) == [f"Last backup: {db.short_day(REAL.isoformat())}, on this PC only, 7 days ago"], rule13(7))
check("(the older line in the activity log no longer stands in, once the trail holds a backup)",
      st["last"]["file"] == plain["name"] and st["count"] == 1, st)

# ---------- an encrypted backup ----------
enc = j("post", "/api/backup", json={"password": PW})
st = j("get", "/api/backup/status")
check("an encrypted backup made today: backed up today", st["state"] == "today" and st["days"] == 0
      and st["last_encrypted"]["file"] == enc["name"] and st["last_encrypted"]["size"] == enc["size"]
      and st["last"]["file"] == enc["name"] and st["last"]["encrypted"] is True, st)
check("recent backups come newest first, each with its trail entry", [x["file"] for x in st["recent"]] == [enc["name"], plain["name"]]
      and all(isinstance(x["entry"], int) for x in st["recent"]), st["recent"])
check("no password ever goes into the trail", PW not in json.dumps(j("get", "/api/audit?rec=files")))

days_on(3)
st = j("get", "/api/backup/status")
check("three days on: backed up, three days ago", st["state"] == "recent" and st["days"] == 3, st)
days_on(7)
st = j("get", "/api/backup/status")
check("as many days on as the reminder: stale", st["state"] == "stale" and st["days"] == 7, st)
check("...and Next up asks for one that day too, the last one encrypted (so not on this PC only)",
      rule13(7) == [f"Last backup: {db.short_day(REAL.isoformat())}, 7 days ago"], rule13(7))
hrp_app.date = date
with db.connect() as r:
    newest = auditread.last_backup(r)
    same = auditread.last_backup(r, upto=newest["at"][:19])
check("a backup counts up to the end of its own second (the trail keeps milliseconds, the day's end is to the second)",
      same is not None and same["file"] == newest["file"] and len(newest["at"]) > 19, (newest, same))

(config.BACKUP_DIR / plain["name"]).unlink()
st = j("get", "/api/backup/status")
check("a backup whose file has gone from this PC says so", [x["exists"] for x in st["recent"]] == [True, False], st["recent"])

# ---------- the document check says what is wrong with each ----------
j("post", "/api/months/open", json={"entity_id": 1, "month": "2026-10", "auto": True})
pid = j("post", "/api/payments", json={"entity_id": 1, "month": "2026-10", "description": "Desk lamps - sample", "amount": 80})["id"]
gone, changed, fine = (upload(pid, n) for n in ("lamp-invoice.pdf", "lamp-receipt.pdf", "lamp-quote.pdf"))
docs = {d["id"]: d for d in db.connect().execute("SELECT * FROM documents")}
for k in (gone, changed):
    os.chmod(path_of(docs[k]), stat.S_IWRITE)  # a stored file is read-only
path_of(docs[gone]).unlink()
path_of(docs[changed]).write_bytes(a_pdf("something else"))
chk = j("get", "/api/integrity")
why = {p["id"]: p["why"] for p in chk["problems"]}
check("the document check counts every document and says when it ran", chk["checked"] == 3 and chk["at"][:2] == "20", chk)
check("and says which file is missing and which changed since it was uploaded",
      why == {gone: "missing", changed: "changed since it was uploaded"}, why)
check("the status says how many documents the check reads", j("get", "/api/backup/status")["documents"] == 3)

# ---------- the Audit pack page's Next step: a filed month with no encrypted backup since ----------
r = j("get", "/api/audit-readiness?entity_id=1&month=2026-10")
check("a month not filed offers no backup", r["closed_at"] is None and r["backup_after_filed"] is False, r["backup_after_filed"])
j("post", "/api/months/close", json={"entity_id": 1, "month": "2026-10", "closed": True})
r = j("get", "/api/audit-readiness?entity_id=1&month=2026-10")
check("filed, with the only backups made before: Next step offers one", r["closed_at"] and r["backup_after_filed"] is False)
j("post", "/api/backup", json={})
r = j("get", "/api/audit-readiness?entity_id=1&month=2026-10")
check("a backup on this PC only after filing counts, and says it isn't encrypted",
      r["backup_after_filed"] is True and r["backup_after_filed_encrypted"] is False, r)
j("post", "/api/backup", json={"password": PW})
r = j("get", "/api/audit-readiness?entity_id=1&month=2026-10")
check("an encrypted backup after filing counts as encrypted", r["backup_after_filed"] is True and r["backup_after_filed_encrypted"] is True, r)

# ---------- the filing looked up is this company's month's, never another's filed in the same second ----------
real_now = db.now
SAME = "2026-11-20T09:30:00"
for e in (1, 2):
    j("post", "/api/months/open", json={"entity_id": e, "month": "2026-11", "auto": True})
db.now = lambda: SAME
j("post", "/api/months/close", json={"entity_id": 1, "month": "2026-11", "closed": True})
db.now = real_now
j("post", "/api/backup", json={"password": PW})
db.now = lambda: SAME
j("post", "/api/months/close", json={"entity_id": 2, "month": "2026-11", "closed": True})  # another company, the same second, after the backup
db.now = real_now
r1 = j("get", "/api/audit-readiness?entity_id=1&month=2026-11")
r2 = j("get", "/api/audit-readiness?entity_id=2&month=2026-11")
check("two companies' months filed in the same second: each is told by its own filing",
      r1["closed_at"] == r2["closed_at"] == SAME and r1["backup_after_filed"] is True and r2["backup_after_filed"] is False,
      (r1["backup_after_filed"], r2["backup_after_filed"]))

# ---------- a month filed with no filing in the trail: a backup counts only from the second after ----------
import sqlite3  # noqa: E402
with sqlite3.connect(config.DB_PATH) as raw:
    last = raw.execute("SELECT at FROM audit_row WHERE tbl = 'backup' AND op = 'event' ORDER BY id DESC LIMIT 1").fetchone()[0]
    same_second = last[:19]
    t = last[11:19].split(":")
    secs = int(t[0]) * 3600 + int(t[1]) * 60 + int(t[2]) - 1
    second_before = f"{last[:11]}{secs // 3600:02d}:{secs % 3600 // 60:02d}:{secs % 60:02d}" if secs >= 0 else None
    # rows put in by another program: no update row of the trail files them
    raw.execute("INSERT INTO months (entity_id, month, generated_at, closed_at) VALUES (2, '2026-08', ?, ?)", (same_second, same_second))
    if second_before:
        raw.execute("INSERT INTO months (entity_id, month, generated_at, closed_at) VALUES (2, '2026-07', ?, ?)", (second_before, second_before))
r = j("get", "/api/audit-readiness?entity_id=2&month=2026-08")
check("with no filing in the trail, a backup made in the same second as the filing is not taken as after it",
      r["closed_at"] == same_second and r["backup_after_filed"] is False, (last, r["closed_at"], r["backup_after_filed"]))
if second_before:
    r = j("get", "/api/audit-readiness?entity_id=2&month=2026-07")
    check("and one made the second after is", r["backup_after_filed"] is True, (last, r["closed_at"]))

print(f"\n{len(passed)} passed")
