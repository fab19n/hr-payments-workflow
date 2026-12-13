"""Backups and the voucher numbers' note (review R6), on made-up records only.

The backup held records.db but not voucher-numbers.json, so a backup restored into a fresh folder gave a PV number
again. Now:
1. Each backup holds "voucher-numbers (from backup).json": the highest number of each series.
2. Restored over the records folder (records.db and that note copied back), start-up keeps the higher of the folder's
   own note and the backup's, so the next number is never one given since the backup; the copied note is then removed.
3. With a backup folder set, the note is kept there too, so a new PC that restores the backup and is given the same
   backup folder counts on from the numbers given after the backup.
4. A records.db with numbers but no note beside it: start-up warns in the log, and the Backup page's status says so.
5. The Backup page names the note in how to restore.

Run: .venv\\Scripts\\python -m synthetic_tests.backup_voucher_note_test
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-backup-vno-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
os.environ.pop("HRP_PORT", None)

from synthetic_tests.appsource import app_source  # noqa: E402
from hrp import config, db, vouchers  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"
config.SETTINGS.pop("backup_dir", None)

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXB", "name": "Example Backup Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-971"}]},
]}), encoding="utf-8")


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name}" + (f"\n     {detail}" if detail else ""))
        sys.exit(1)
    print(f"PASS {name}")


db.init()
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}


def call(m, p, **kw):
    r = getattr(c, m)(BASE + p, headers=H, **kw)
    return r.status_code, r.get_json()


EID = db.connect().execute("SELECT id FROM entities WHERE code = 'EXB'").fetchone()[0]
M = date.today().strftime("%Y-%m")
PER = vouchers.period_of(M + "-01")
add = lambda desc: call("post", "/api/payments", json={"entity_id": EID, "month": M, "category": "other", "amount": 5,
                                                      "description": desc, "voucher_date": f"{M}-02"})
OFFSITE = Path(tempfile.mkdtemp(prefix="hrp-backup-vno-offsite-"))
s, j = call("post", "/api/settings/backup-dir", json={"backup_dir": str(OFFSITE)})
check("a backup folder is set", s == 200, f"{s} {j}")

s, j = add("Made-up first")
check("the first payment is numbered 001", j.get("voucher_no") == f"PV{PER}-001", j)

# ---------- 1. the backup holds the note ----------
s, j = call("post", "/api/backup", json={})
check("a backup is made", s == 200, f"{s} {j}")
ZIP = Path(j["file"])
with zipfile.ZipFile(ZIP) as z:
    names = z.namelist()
    note = json.loads(z.read(vouchers.BACKUP_NAME)) if vouchers.BACKUP_NAME in names else {}
check("the backup holds the voucher numbers' note", vouchers.BACKUP_NAME in names, names)
check("...with the highest number of the series", note.get("series", {}).get(f"{EID}|PV|{PER}") == 1, note)

s, j = add("Made-up after the backup")
check("a payment after the backup is numbered 002", j.get("voucher_no") == f"PV{PER}-002", j)
check("the note in the backup folder holds 002 too",
      json.loads((OFFSITE / vouchers.FILE.name).read_text(encoding="utf-8"))["series"].get(f"{EID}|PV|{PER}") == 2)


def restored(folder, take, settings=None):
    """Starts the app on folder (records.db and the files named in take copied from the backup) in a process of its
    own and adds one payment: its number, what the log said and the Backup page's status."""
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ZIP) as z:
        for n in take:
            (folder / n).write_bytes(z.read(n))
    if settings is not None:
        (folder / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    script = f'''
import json, logging, os, io
os.environ["HRP_DATA_DIR"] = {str(folder)!r}
log = io.StringIO()
logging.basicConfig(stream=log, level=logging.INFO)
from hrp import config, db
assert str(config.DATA_DIR) == {str(folder)!r}
db.init()
from hrp.app import app
c = app.test_client()
BASE, H = f"http://127.0.0.1:{{config.SETTINGS['port']}}", {{"X-HRP": "1"}}
st = c.get(BASE + "/api/backup/status", headers=H).get_json()
r = c.post(BASE + "/api/payments", headers=H, json={{"entity_id": {EID}, "month": "{M}", "category": "other", "amount": 7,
                                                   "description": "Made-up restored", "voucher_date": "{M}-03"}}).get_json()
print(json.dumps({{"no": r.get("voucher_no"), "log": log.getvalue(), "missing": st.get("voucher_note_missing")}}))
'''
    env = {k: v for k, v in os.environ.items() if k != "HRP_PORT"}
    env["HRP_DATA_DIR"] = str(folder)
    out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, cwd=os.getcwd())
    check(f"the app starts on {folder.name}", out.returncode == 0, out.stderr[-1500:])
    return json.loads(out.stdout.strip().splitlines()[-1])


# ---------- 2. restored over the records folder ----------
over = Path(tempfile.mkdtemp(prefix="hrp-backup-vno-over-"))
shutil.copy2(vouchers.FILE, over / vouchers.FILE.name)  # the folder's own note, newer than the backup
got = restored(over, ["records.db", vouchers.BACKUP_NAME])
check("restored over the folder, the next number is 003, never 002 again", got["no"] == f"PV{PER}-003", got)
check("the backup's note was folded in and removed", not (over / vouchers.BACKUP_NAME).exists())

# ---------- 3. a new PC given the same backup folder ----------
newpc = Path(tempfile.mkdtemp(prefix="hrp-backup-vno-newpc-"))
got = restored(newpc, ["records.db", vouchers.BACKUP_NAME], settings={"backup_dir": str(OFFSITE)})
check("a new PC with the backup and the same backup folder counts on: 003", got["no"] == f"PV{PER}-003", got)

# ---------- 4. no note at all ----------
bare = Path(tempfile.mkdtemp(prefix="hrp-backup-vno-bare-"))
got = restored(bare, ["records.db"])
check("start-up warns when the note is missing but numbers have been given",
      "WARNING" in got["log"] and vouchers.FILE.name in got["log"], got["log"][-800:])
check("the Backup page's status says the note is missing", vouchers.BACKUP_NAME in (got["missing"] or ""), got["missing"])
s, j = call("get", "/api/backup/status")
check("with the note in place, the Backup page says nothing of it", s == 200 and j.get("voucher_note_missing") is None, j)

# ---------- 5. the page ----------
JS = app_source()
check("the Backup page names the note in how to restore and shows the warning",
      "st.voucher_note" in JS and "voucher_note_missing" in JS and "bkVoucherNote" in JS)
print("All backup voucher note checks passed.")
