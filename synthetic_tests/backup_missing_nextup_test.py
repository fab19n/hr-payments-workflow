"""Next up's backup row checks the last backup's file is still there (review R28; owner, 18 December), on made-up records
only.

Next up's rule 13 went by the audit trail's record of the last backup alone: with its file deleted, a backup made today
still kept the row away. Now:
1. the newest backup's file gone from the backups folder (never copied to a backup folder) counts as no backup: the row
   shows that day, saying the last backup file is missing, with the day it was made;
2. so does a file left there with nothing in it (size 0), and the Backup page says gone for it too (the one rule);
3. a backup whose file is there keeps the row away as before, and an encrypted one copied to the backup folder is not
   missing when its file on this PC is deleted;
4. a new backup puts it right.

Every backup is made in this test's own temp folders.

Run: .venv\\Scripts\\python -m synthetic_tests.backup_missing_nextup_test
"""
import json
import os
import shutil
import tempfile
from datetime import date
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-backup-missing-test-"))
away = Path(tempfile.mkdtemp(prefix="hrp-backup-missing-copies-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8779}), encoding="utf-8")  # never the live app's port

from hrp import config, db, nextup  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
assert config.BACKUP_DIR.resolve().is_relative_to(tmp.resolve()), "backups go only into this test's temp folder"
config.SETTINGS_FILE = tmp / "settings.json"
config.SETTINGS.pop("backup_dir", None)  # no copy anywhere else, until this test says so
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QFV", "name": "Quillfern Vale Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-981"}]},
]}), encoding="utf-8")

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:1200].encode("ascii", "backslashreplace").decode())


db.init()
client = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}
assert config.SETTINGS["port"] != 8626
PW = "a made-up backup phrase"
TODAY = date.today()


def j(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == 200, (method, path, r.status_code, r.data[:600])
    return r.get_json()


def rule13():
    with db.connect() as r:
        return [x["text"] for x in nextup.items(r, TODAY) if x["rule"] == 13]


MISSING = f"Last backup file is missing (made {db.short_day(TODAY.isoformat())}): make a new backup"

plain = j("post", "/api/backup", json={})
check("(a backup made today, its file there: no backup row)", rule13() == [], rule13())
(config.BACKUP_DIR / plain["name"]).unlink()
check("1. its file deleted: the row shows, saying the last backup file is missing", rule13() == [MISSING], rule13())

again = j("post", "/api/backup", json={})
check("4. a new backup puts it right", rule13() == [], rule13())
(config.BACKUP_DIR / again["name"]).write_bytes(b"")
check("2. a file left with nothing in it counts as missing too", rule13() == [MISSING], rule13())
st = j("get", "/api/backup/status")
check("...and the Backup page says gone for it (the same rule)", st["state"] == "gone" and st["last_gone"] is True, st)

config.SETTINGS["backup_dir"] = str(away)
copied = j("post", "/api/backup", json={"password": PW})
(config.BACKUP_DIR / copied["name"]).unlink()
check("3. an encrypted backup copied to the backup folder is not missing when its file on this PC is deleted",
      rule13() == [], rule13())
config.SETTINGS.pop("backup_dir", None)

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "backup_missing_nextup_test" in readme)

shutil.rmtree(away, ignore_errors=True)
print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
