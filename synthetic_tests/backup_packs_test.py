"""Backups hold the audit packs and the auditor packages (review R30), on made-up records only.

After a PC failure and a restore from a backup, every audit pack built was gone, and the checklist went back to "No audit
pack built": the backup held records.db, the documents and the company assets only. Checked here:
  - a plain backup holds the audit-packs folder and the exports folder, each file at its place in the records folder,
    beside records.db, the documents and the company assets;
  - an encrypted backup holds them too;
  - the folder backups (the backups themselves) is never put in a backup;
  - the Backup page's restore steps and the README name both folders.

Run: .venv\\Scripts\\python -m synthetic_tests.backup_packs_test
"""
import json
import os
import tempfile
import zipfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-backup-packs-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import config, db  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file
config.SETTINGS["backup_dir"] = ""  # nothing is copied anywhere

from hrp.app import app  # noqa: E402

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXQ", "name": "Example Quill Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-777"}]},
]}), encoding="utf-8")

failures, passed = [], []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    (passed if ok else failures).append(name)
    if not ok and detail != "":
        print("     " + str(detail)[:900])


db.init()
(config.PACKS_DIR / "EXQ").mkdir(parents=True, exist_ok=True)
(config.PACKS_DIR / "EXQ" / "Audit pack EXQ 2026-11.pdf").write_bytes(b"%PDF-1.4 made-up pack")
(config.EXPORTS_DIR / "EXQ").mkdir(parents=True, exist_ok=True)
(config.EXPORTS_DIR / "EXQ" / "Auditor package EXQ 2026-11.zip").write_bytes(b"PK made-up package")
(config.DOCS_DIR / "EXQ").mkdir(parents=True, exist_ok=True)
(config.DOCS_DIR / "EXQ" / "made-up.pdf").write_bytes(b"%PDF made-up document")
c = app.test_client()
BASE, H = f"http://127.0.0.1:{config.SETTINGS['port']}", {"X-HRP": "1"}

r = c.post(BASE + "/api/backup", headers=H, json={})
check("a plain backup is made", r.status_code == 200, r.data[:300])
names = set(zipfile.ZipFile(r.get_json()["file"]).namelist())
check("it holds the audit pack at its place", "audit-packs/EXQ/Audit pack EXQ 2026-11.pdf" in names, sorted(names))
check("it holds the auditor package at its place", "exports/EXQ/Auditor package EXQ 2026-11.zip" in names, sorted(names))
check("...beside records.db and the documents", {"records.db", "documents/EXQ/made-up.pdf"} <= names, sorted(names))
check("no backup is put in a backup", not any(n.startswith("backups/") for n in names), sorted(names))

try:
    import pyzipper
except ImportError:
    pyzipper = None
if pyzipper:
    PW = "made-up password 123"
    r = c.post(BASE + "/api/backup", headers=H, json={"password": PW})
    check("an encrypted backup is made", r.status_code == 200, r.data[:300])
    with pyzipper.AESZipFile(r.get_json()["file"]) as z:
        z.setpassword(PW.encode("utf-8"))
        enames = set(z.namelist())
        pack = z.read("audit-packs/EXQ/Audit pack EXQ 2026-11.pdf") if "audit-packs/EXQ/Audit pack EXQ 2026-11.pdf" in enames else None
    check("it holds the audit pack and the auditor package too",
          pack == b"%PDF-1.4 made-up pack" and "exports/EXQ/Auditor package EXQ 2026-11.zip" in enames, sorted(enames))

root = Path(__file__).resolve().parents[1]
js = (root / "static/js/pages/backup.js").read_text(encoding="utf-8")
restore = js[js.index("<b>Restoring</b>"):]
restore = restore[:restore.index("</section>")]
check("the Backup page's restore steps name audit-packs and exports",
      "audit-packs</span>" in restore and "exports</span>" in restore, restore)
readme = (root / "README.md").read_text(encoding="utf-8")
steps = readme[readme.index("### Restore from an encrypted backup"):]
steps = steps[:steps.index("\n## ")]
check("the README's restore steps name them", "`audit-packs` folder" in steps and "`exports` folder" in steps, steps)
check("the README lists this test", "backup_packs_test" in readme)
print(f"\n{len(passed)} passed, {len(failures)} failed")
if failures:
    raise SystemExit(1)
