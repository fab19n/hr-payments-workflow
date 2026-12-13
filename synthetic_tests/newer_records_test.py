"""Start-up stops on records saved by a newer version (review R32), on made-up records only.

An older program used to open records a newer one had updated, and read and wrote what it doesn't fully understand.
Checked here:
  - records at more updates than this program knows: db.init stops with the plain message ("These records were updated by
    a newer version of HR Payments. Install that version or newer before opening them."), and the records file, the
    voucher numbers' note and the records folder are byte for byte as they were;
  - main() prints that message and doesn't start the app;
  - records at exactly the updates this program knows start as before, and a new records folder too;
  - records on a network share (a UNC path, as a mapped drive resolves to) start every time, not only the first.

Run: .venv\\Scripts\\python -m synthetic_tests.newer_records_test
"""
import contextlib
import hashlib
import io
import json
import os
import sqlite3
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-newer-records-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from hrp import app as appmod, config, db  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXQ", "name": "Example Quill Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-777"}]},
]}), encoding="utf-8")

failures, passed = [], []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    (passed if ok else failures).append(name)
    if not ok and detail != "":
        print("     " + str(detail)[:900])


def folder_state():
    """Every file under the records folder with its fingerprint."""
    return {str(p.relative_to(tmp)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(tmp.rglob("*")) if p.is_file()}


db.init()
N = len(db.MIGRATIONS)
check("a new records folder starts, at every update this program knows", sqlite3.connect(config.DB_PATH).execute(
    "PRAGMA user_version").fetchone()[0] == N)
db.init()
check("...and starts again as before", True)

s = sqlite3.connect(config.DB_PATH)
s.execute(f"PRAGMA user_version = {N + 3}")  # records a newer program updated: three updates past this one's
s.commit()
s.close()
before = folder_state()

try:
    db.init()
    stopped = None
except db.NewerRecords as ex:
    stopped = ex
check("start-up stops on records saved by a newer version", stopped is not None)
check("...saying so plainly", str(stopped) == "These records were updated by a newer version of HR Payments. Install that "
      "version or newer before opening them.", stopped)
check("...and nothing in the records folder changed", folder_state() == before,
      {k for k in set(before) | set(folder_state()) if before.get(k) != folder_state().get(k)})
check("the records still say the newer version", sqlite3.connect(config.DB_PATH).execute("PRAGMA user_version").fetchone()[0] == N + 3)

# main(): prints the message and doesn't start the app
ran = []
appmod.app.run = lambda *a, **k: ran.append(1)
appmod.already_running = lambda port: False
out = io.StringIO()
with contextlib.redirect_stdout(out):
    appmod.main()
check("main() prints the message", "updated by a newer version of HR Payments" in out.getvalue(), out.getvalue())
check("...and doesn't start the app", not ran)
check("...nor change the records folder", folder_state() == before)

s = sqlite3.connect(config.DB_PATH)
s.execute(f"PRAGMA user_version = {N}")
s.commit()
s.close()
db.init()
check("records at the updates this program knows start as before", sqlite3.connect(config.DB_PATH).execute(
    "PRAGMA user_version").fetchone()[0] == N)

# A records folder on a network share (\\server\share, or a mapped drive, which resolves to one): the version check
# used to build a file: URI SQLite refuses ("invalid uri authority"), so every start after the first failed. Reached
# here through the machine's own administrative share of this made-up folder.
unc = Path("\\\\127.0.0.1\\" + str(tmp)[0] + "$" + str(tmp)[2:])
if unc.exists():
    keep = db.DB_PATH
    db.DB_PATH = unc / "records.db"
    try:
        db.init()
        db.init()
        shared = None
    except Exception as ex:
        shared = ex
    finally:
        db.DB_PATH = keep
    check("records on a network share (UNC path) start, and start again", shared is None, repr(shared))
    check("...read at every update this program knows", sqlite3.connect(config.DB_PATH).execute(
        "PRAGMA user_version").fetchone()[0] == N)
else:
    print("skip records on a network share: this machine's administrative share isn't reachable")

readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "newer_records_test" in readme)
check("the README says start-up stops", "updated by a newer version of HR Payments" in " ".join(readme.split()))
print(f"\n{len(passed)} passed, {len(failures)} failed")
if failures:
    raise SystemExit(1)
