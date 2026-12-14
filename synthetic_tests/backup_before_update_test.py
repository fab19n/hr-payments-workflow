"""The copies of the records made before program updates, on the Backup page (review R42), on made-up records only.

Each program update that changes the records first saves a full, unencrypted copy of records.db in the backups folder
(db.copy_before_update). Nothing listed them and nothing removed them. Now:
1. /api/backup/status lists them (before_update): newest first, each with when it was made (from its name), its size and
   how many updates the records in it had, the newest marked, and the count and size in all; other files are not listed;
2. POST /api/backup/before-update/remove deletes one, by its file name alone (never a path, never another file), noted in
   the activity log and the audit trail; the newest is removed only this way too;
3. nothing removes them automatically: a start with nothing to update, and a backup made, leave them where they are;
4. the Backup page lists them, says plainly they are full, unencrypted copies, gives each a Remove that asks first ("This
   copy is deleted for good"), and its recent backups count mentions them.

Every file is made in this test's own temp folder.

Run: .venv\\Scripts\\python -m synthetic_tests.backup_before_update_test
"""
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-before-update-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)
(tmp / "settings.json").write_text(json.dumps({"port": 8779}), encoding="utf-8")  # never the live app's port

from hrp import auditread, config, db  # noqa: E402
from hrp.app import app  # noqa: E402
from synthetic_tests.appsource import app_bundle  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
assert config.BACKUP_DIR.resolve().is_relative_to(tmp.resolve()), "backups go only into this test's temp folder"
config.SETTINGS_FILE = tmp / "settings.json"
config.SETTINGS.pop("backup_dir", None)  # no copy anywhere else
(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "QBU", "name": "Quillbourne Updates Sdn Bhd", "accounts": [{"label": "Main", "bank": "Sample Bank", "number": "000-781"}]},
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


def call(method, path, expect=200, **kw):
    r = getattr(client, method)(BASE + path, headers=H, **kw)
    assert r.status_code == expect, (method, path, r.status_code, r.data[:600])
    return r.get_json()


B = config.BACKUP_DIR
version = len(db.MIGRATIONS)
with db.connect() as c:
    made = db.copy_before_update(c)  # the program's own copy: its name is the one the page reads
check("(the program's own copy is in the backups folder)", made.is_file() and made.parent == B, made)
# two older copies, named as the program names them, an older update's records in one
OLD, MID = "records-before-update-20261101-090000.db", "records-before-update-20261201-100000.db"
shutil.copy2(made, B / OLD)
shutil.copy2(made, B / MID)
s = sqlite3.connect(str(B / OLD))
s.execute("PRAGMA user_version = 40")
s.commit()
s.close()
(B / "records-before-update-not-a-date.db").write_bytes(b"x")  # not a copy the program makes
(B / "notes.txt").write_text("made-up", encoding="utf-8")
newest = sorted([made.name, OLD, MID], key=lambda n: n[len("records-before-update-"):])[-1]

st = call("get", "/api/backup/status")
pre = st.get("before_update") or {}
names = [x["name"] for x in pre.get("copies", [])]
check("1. the status lists the copies made before updates, newest first", names == sorted([made.name, OLD, MID],
      key=lambda n: n[len("records-before-update-"):], reverse=True), pre)
check("1. ...and nothing else in the backups folder", "records-before-update-not-a-date.db" not in names and "notes.txt" not in names)
by = {x["name"]: x for x in pre.get("copies", [])}
check("1. each with when it was made (from its name), its size and the update its records were at",
      by[OLD]["at"] == "2026-11-01T09:00:00" and by[OLD]["size"] == (B / OLD).stat().st_size and by[OLD]["version"] == 40
      and by[MID]["version"] == version, by)
check("1. the newest is marked, and the count and size in all are given",
      [x["name"] for x in pre["copies"] if x["newest"]] == [newest] and pre["count"] == 3
      and pre["size"] == sum((B / n).stat().st_size for n in names), pre)

# 2. Remove: a name alone, only a copy made before an update.
for bad in ("records.db", "../records.db", f"sub/{OLD}", f"..\\{OLD}", "notes.txt", "records-before-update-not-a-date.db", ""):
    r = client.post(BASE + "/api/backup/before-update/remove", headers=H, json={"name": bad})
    check(f"2. '{bad}' is refused in words", r.status_code == 400 and r.get_json().get("error"), (r.status_code, r.data[:200]))
check("2. ...and nothing was deleted", all((B / n).is_file() for n in names) and (tmp / "records.db").is_file()
      and (B / "notes.txt").is_file())
r = client.post(BASE + "/api/backup/before-update/remove", headers=H, json={"name": "records-before-update-20200101-000000.db"})
check("2. a copy no longer there is refused", r.status_code == 404 and "no longer" in r.get_json()["error"], r.data[:200])
r = client.post(BASE + "/api/backup/before-update/remove", json={"name": OLD})  # no X-HRP: another site can't remove one
check("2. a request from another site is refused", r.status_code == 403 and (B / OLD).is_file(), r.status_code)

d = call("post", "/api/backup/before-update/remove", json={"name": OLD})
check("2. the copy is deleted for good and the list given again", not (B / OLD).exists() and d["removed"] == OLD
      and d["before_update"]["count"] == 2 and OLD not in [x["name"] for x in d["before_update"]["copies"]], d)
with db.connect() as c:
    logged = [r_["what"] for r_ in c.execute("SELECT what FROM activity ORDER BY id DESC LIMIT 3")]
    trail = c.execute("SELECT * FROM audit_row WHERE tbl = 'backup_removed' AND op = 'event'").fetchall()
check("2. noted in the activity log and the audit trail", any(OLD in w and w.startswith("Removed the copy") for w in logged)
      and len(trail) == 1 and trail[0]["row_key"] == OLD, logged)
trail_page = call("get", "/api/audit?rec=files")
check("2. the trail's Packs, backups and exports filter finds it, in words",
      OLD in json.dumps(trail_page) and auditread._label("backup_removed") == "Copy before an update removed", json.dumps(trail_page)[:600])

# 3. Nothing removes them automatically.
db.init()
call("post", "/api/backup", json={})
st = call("get", "/api/backup/status")
check("3. a start with nothing to update and a backup made leave the copies as they were",
      sorted(x["name"] for x in st["before_update"]["copies"]) == sorted([made.name, MID]) and (B / newest).is_file(), st["before_update"])
replies = {"two": st, "none": {**st, "before_update": {"copies": [], "count": 0, "size": 0}}}
d = call("post", "/api/backup/before-update/remove", json={"name": newest})
check("2. the newest is removed only when the person removes it", not (B / newest).exists() and d["before_update"]["count"] == 1, d)

# 4. The page.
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
  for (const k of Object.keys(fx)) out[k] = { list: run("bkBeforeHtml")(fx[k]), recent: run("bkRecentHtml")(fx[k]) };
  // Remove asks first with the words below, and sends the name alone only after a yes
  const asked = [], sent = [];
  ctx.__fx = fx.two;
  run(`BK.pre = __fx.before_update; ask = async (m, o) => { __asked.push([m, o.title, o.yes]); return __yes; };
       api = async (u, o) => { __sent.push([u, o && o.json]); return { before_update: __fx.before_update }; }; toast = () => {}; bkSideRead = () => {};`);
  ctx.__asked = asked; ctx.__sent = sent;
  const name = fx.two.before_update.copies[0].name;
  ctx.__yes = false; await run("bkBeforeRemove")(name);
  const afterNo = sent.length;
  ctx.__yes = true; await run("bkBeforeRemove")(name);
  out.remove = { asked, sent, afterNo };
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
    two = o["two"]["list"]
    check("4. the page lists each copy with its date, size and update, and a Remove for each",
          two.count("data-bk-pre=") == 2 and f'data-bk-pre="{MID}"' in two and f"records at update {version}" in two
          and "the newest" in two and "2 copies" in two, two)
    check("4. ...saying plainly they are full, unencrypted copies", "full copy of the records" in two and "not encrypted" in two
          and "the newest is kept unless you remove it" in two, two)
    check("4. the recent backups count mentions them", "Also 2 copies of the records made before program updates" in o["two"]["recent"],
          o["two"]["recent"])
    check("4. with none, the page says so and the count says nothing", "None." in o["none"]["list"] and "data-bk-pre" not in o["none"]["list"]
          and "before program updates" not in o["none"]["recent"], o["none"])
    rm = o["remove"]
    check("4. Remove asks first: This copy is deleted for good", len(rm["asked"]) == 2 and rm["asked"][0][0].startswith("This copy is deleted for good.")
          and rm["asked"][0][2] == "Remove copy", rm)
    first = replies["two"]["before_update"]["copies"][0]["name"]
    check("4. ...sends nothing on No, and the name alone on yes", rm["afterNo"] == 0
          and rm["sent"] == [["/api/backup/before-update/remove", {"name": first}]], rm)

readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
check("the README lists this test", "backup_before_update_test" in readme)
check("the README says the copies are listed on the Backup page", "Copies made before updates" in readme)

print("\n%s" % ("all passed" if not failures else "%d failed: %s" % (len(failures), "; ".join(failures))))
raise SystemExit(1 if failures else 0)
