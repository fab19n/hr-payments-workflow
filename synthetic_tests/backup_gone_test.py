"""The Backup page warns when the latest backup file is no longer on this PC and was never copied (review R28), on made-up
records only.

The backup status went by the audit trail's record of the last backup, not by whether its file was still there: with
the only backup file deleted, the Backup page still said "You are backed up". Now:
1. the newest backup's file gone from the backups folder, and never copied to a backup folder, is state gone
   (last_gone), never today or recent;
2. the page says "Your last backup is no longer on this PC" and never "You are backed up";
3. a backup whose file is still there, or an encrypted one copied to the backup folder (its copy is off this PC), is not
   gone; a new backup puts it right.

Every backup is made in this test's own temp folders.

Run: .venv\\Scripts\\python -m synthetic_tests.backup_gone_test
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-backup-gone-test-"))
away = Path(tempfile.mkdtemp(prefix="hrp-backup-gone-copies-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8777}), encoding="utf-8")  # never the live app's port

from hrp import config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
assert config.BACKUP_DIR.resolve().is_relative_to(tmp.resolve()), "backups go only into this test's temp folder"
config.SETTINGS_FILE = tmp / "settings.json"
config.SETTINGS.pop("backup_dir", None)  # no copy anywhere else, until this test says so
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QBG", "name": "Quillbourne Gable Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-733"}]},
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


def j(method, path, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == 200, (method, path, r.status_code, r.data[:600])
    return r.get_json()


replies = {}
plain = j("post", "/api/backup", json={})
st = j("get", "/api/backup/status")
check("(a backup on this PC: backed up today)", st["state"] == "today" and st.get("last_gone") is False, st)
replies["kept"] = st
(config.BACKUP_DIR / plain["name"]).unlink()
st = j("get", "/api/backup/status")
check("1. the only backup's file deleted, never copied: state gone, not today", st["state"] == "gone" and st.get("last_gone") is True, st)
check("...the recent list says its file is gone too", st["recent"][0]["exists"] is False, st["recent"])
replies["gone"] = st

enc = j("post", "/api/backup", json={"password": PW})
st = j("get", "/api/backup/status")
check("3. a new backup puts it right", st["state"] == "today" and st.get("last_gone") is False, st)
(config.BACKUP_DIR / enc["name"]).unlink()
st = j("get", "/api/backup/status")
check("1. an encrypted backup never copied to a backup folder, its file deleted: gone", st["state"] == "gone", st)

config.SETTINGS["backup_dir"] = str(away)
copied = j("post", "/api/backup", json={"password": PW})
st = j("get", "/api/backup/status")
check("(an encrypted backup copied to the backup folder)", st["last"]["copied_to"] and (away / copied["name"]).is_file(), st["last"])
(config.BACKUP_DIR / copied["name"]).unlink()
st = j("get", "/api/backup/status")
check("3. an encrypted backup copied to the backup folder is not gone when its file on this PC is", st["state"] == "today" and st.get("last_gone") is False, st)
config.SETTINGS.pop("backup_dir", None)

fx = tmp / "fixture.json"
fx.write_text(json.dumps(replies), encoding="utf-8")
PROBE = r"""
const fs = require("fs"), vm = require("vm");
const [appPath, fxPath] = process.argv.slice(2);
const fx = JSON.parse(fs.readFileSync(fxPath, "utf8"));
const el = () => ({ innerHTML: "", classList: { add() {}, remove() {}, toggle() {} }, setAttribute() {}, addEventListener() {} });
const document = { querySelector: () => el(), querySelectorAll: () => [], addEventListener() {}, getElementById: () => null };
const fetch = async () => ({ ok: false, status: 404, json: async () => ({ error: "not stubbed" }) });
const ctx = vm.createContext({ document, fetch, FormData: class {}, console, setTimeout, clearTimeout, URLSearchParams, Date,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: {} });
const run = code => vm.runInContext(code, ctx);
(async () => {
  run(fs.readFileSync(appPath, "utf8"));
  await new Promise(r => setTimeout(r, 50));
  const out = {};
  for (const k of Object.keys(fx)) out[k] = run("bkStatusHtml")(fx[k]);
  process.stdout.write(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""
probe = tmp / "probe.js"
probe.write_text(PROBE, encoding="utf-8")
node = shutil.which("node")
check("Node.js is there to run the page", node is not None)
res = subprocess.run([node, str(probe), app_bundle(tmp / "app.js"), str(fx)], capture_output=True, text=True, encoding="utf-8", timeout=120)
o = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else None
check("the page script ran", o is not None, res.stderr[-1200:])
if o:
    check("2. the page says the last backup is no longer on this PC", "Your last backup is no longer on this PC" in o["gone"]
          and "never copied to a backup folder" in o["gone"] and 'bkp-status bad' in o["gone"], o["gone"])
    check("...and never 'You are backed up'", "You are backed up" not in o["gone"], o["gone"])
    check("(a backup whose file is there still says You are backed up)", "You are backed up" in o["kept"], o["kept"])

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "backup_gone_test" in readme)

shutil.rmtree(away, ignore_errors=True)
print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
