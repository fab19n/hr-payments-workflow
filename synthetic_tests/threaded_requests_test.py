"""The app answers more than one request at a time (review R16, second part), on made-up records only.

The app is served the way main() serves it (werkzeug, threaded=app.THREADED) on a free port (never 8626), and asked over HTTP.

Checks:
- a slow read (Profit and loss, held up on purpose) does not hold up a quick page, nor a save, sent while it runs;
- two saves sent at the same moment (each held up on purpose before its commit) both succeed, one after the other: no
  "database is locked", no lost write, two voucher numbers in turn, each its own entry in a sound audit trail and each with
  its Undo; the later one's Undo works, and two Undo clicks sent at once for it put it back once;
- a GET that notes in the audit trail that a file was handed over (an Excel) waits for a save still under way, so the save
  keeps its Undo; a plain page sent at the same time does not wait;
- which requests run one at a time: every one but a GET or HEAD, and the GETs marked audited_read; no other GET;
- what pages share in memory or on disk is safe side by side: the settings cache is never seen half filled while it is read
  again, the computer's font index is never used half built, the audit head file and the voucher note are read and
  written by one thread at a time, and one bank reconciliation statement is drawn at a time;
- main() runs threaded, undo.py says what is now true, and the README lists this test.

Run: .venv\\Scripts\\python -m synthetic_tests.threaded_requests_test
"""
import http.client
import inspect
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="hrp-threaded-requests-test-"))
os.environ["HRP_DATA_DIR"] = str(tmp)

from werkzeug.serving import make_server  # noqa: E402
from werkzeug.test import EnvironBuilder  # noqa: E402

from hrp import appsettings, audit, bankrecpdf, config, db, invoicepdf, undo, vouchers  # noqa: E402
from hrp import app as web  # noqa: E402
from hrp.app import app  # noqa: E402

assert config.DATA_DIR == tmp, "the test must never open the real records folder"
config.SETTINGS_FILE = tmp / "settings.json"  # never the program's own settings file

(tmp / "seed.json").write_text(json.dumps({"entities": [
    {"code": "EXT", "name": "Example Threads Sdn Bhd", "accounts": [{"label": "Main", "bank": "Example Bank", "number": "000-771"}]},
    {"code": "EXK", "name": "Example Kept Here Trading", "uses_sql": False, "accounts": [{"label": "Current", "bank": "Example Bank", "number": "000-772"}]},
]}), encoding="utf-8")
db.init()

failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)
        if detail != "":
            print("     " + str(detail)[:900].encode("ascii", "backslashreplace").decode())


def q(sql, args=()):
    r = sqlite3.connect(config.DB_PATH)
    r.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in r.execute(sql, args)]
    finally:
        r.close()


EXT = q("SELECT id FROM entities WHERE code = 'EXT'")[0]["id"]
M, M2 = "2027-03", "2027-04"

# ---------- the app, served as main() serves it ----------
srv = make_server("127.0.0.1", 0, app, threaded=getattr(web, "THREADED", False))
threading.Thread(target=srv.serve_forever, daemon=True).start()
PORT = srv.server_port
assert PORT != 8626
HOST = f"127.0.0.1:{config.SETTINGS['port']}"  # the Host the app accepts (ALLOWED_HOSTS)


def call(method, path, body=None):
    h = http.client.HTTPConnection("127.0.0.1", PORT, timeout=120)
    headers = {"Host": HOST, "X-HRP": "1"}
    data = None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode("utf-8"), "application/json"
    start = time.perf_counter()
    h.request(method, path, body=data, headers=headers)
    r = h.getresponse()
    raw = r.read()
    h.close()
    try:
        js = json.loads(raw)
    except ValueError:
        js = None
    return {"status": r.status, "json": js, "raw": raw, "start": start, "end": time.perf_counter()}


def in_thread(fn, *a):
    out = {}
    t = threading.Thread(target=lambda: out.update(fn(*a)))
    t.start()
    return t, out


def add(desc, month=M):
    return call("POST", "/api/payments", {"entity_id": EXT, "month": month, "description": desc, "category": "other",
                                          "direction": "out", "due_date": f"{month}-08", "amount": 120})


locked = []  # every reply's body, to look for "database is locked"


def kept(r):
    locked.append(r["raw"])
    return r


# =============================== a slow read holds up nothing ===============================
SLOW = 3.0
real_pl = app.view_functions["books_profit_and_loss"]


def slow_pl(*a, **kw):
    time.sleep(SLOW)
    return real_pl(*a, **kw)


app.view_functions["books_profit_and_loss"] = slow_pl
try:
    t_slow, slow = in_thread(call, "GET", f"/api/books/profit-and-loss?entity={EXT}")
    time.sleep(0.3)
    quick = kept(call("GET", "/api/meta"))
    save = kept(add("Paper for the printer"))
    t_slow.join(30)
finally:
    app.view_functions["books_profit_and_loss"] = real_pl
check("a slow report (Profit and loss) is answered", slow.get("status") in (200, 400), slow.get("raw", b"")[:300])
check("...a quick page sent while it runs is answered before it, without waiting for it",
      quick["status"] == 200 and quick["end"] < slow.get("end", 0) and quick["end"] - quick["start"] < 1.5,
      (quick["status"], round(quick["end"] - quick["start"], 2)))
check("...and so is a save", save["status"] == 200 and save["end"] < slow.get("end", 0) and save["end"] - save["start"] < 2.0,
      (save["status"], round(save["end"] - save["start"], 2), save["raw"][:300]))

# =============================== two saves at the same moment ===============================
HOLD = 0.8
real_offer, real_reply = undo.offer, undo.reply


def held_offer(*a, **kw):
    time.sleep(HOLD)  # the save is under way, its first rows written, not yet committed
    return real_offer(*a, **kw)


top = q("SELECT COALESCE(MAX(id), 0) AS n FROM audit_tx")[0]["n"]
undo.offer = held_offer
try:
    gate = threading.Barrier(2)

    def at_once(desc):
        gate.wait()
        return kept(add(desc, M2))

    (ta, a), (tb, b) = in_thread(at_once, "Toner, first"), in_thread(at_once, "Toner, second")
    ta.join(30), tb.join(30)
finally:
    undo.offer = real_offer
both = [a, b]
check("two saves sent at the same moment both succeed", all(r.get("status") == 200 for r in both),
      [(r.get("status"), r.get("raw", b"")[:200]) for r in both])
first, second = sorted(both, key=lambda r: r.get("end", 0))
check("...one after the other (the second waited for the first)", second.get("end", 0) - min(a.get("start", 0), b.get("start", 0)) >= 2 * HOLD - 0.05,
      round(second.get("end", 0) - min(a.get("start", 0), b.get("start", 0)), 2))
pays = q("SELECT id, description FROM payments WHERE month = ? ORDER BY id", (M2,))
check("...no write is lost: both payments are in the records", sorted(p["description"] for p in pays) == ["Toner, first", "Toner, second"], pays)
nos = sorted(r["json"].get("voucher_no") or "" for r in both if r.get("json"))
check("...each has its own voucher number, given in turn", len(set(nos)) == 2 and all(nos) and nos[0][:-3] == nos[1][:-3]
      and int(nos[1][-3:]) == int(nos[0][-3:]) + 1, nos)
check("...each carries its Undo", all((r.get("json") or {}).get("undo") for r in both), [r.get("json") for r in both])
entries = q("""SELECT t.id, COUNT(r.id) AS pays FROM audit_tx t LEFT JOIN audit_row r ON r.token = t.token AND r.tbl = 'payments'
               AND r.op = 'insert' WHERE t.id > ? GROUP BY t.id ORDER BY t.id""", (top,))
check("...each is one entry of its own in the audit trail", [e["pays"] for e in entries] == [1, 1], entries)
c = db.connect()
v = audit.verify(c)
c.close()
check("...and the trail is sound (its chain, nothing unsealed)", v["ok"] and not v["problems"], v)

offers = (((second.get("json") or {}).get("undo")) or {}).get("offers", [])
gate = threading.Barrier(2)


def undo_once():
    gate.wait()
    return kept(call("POST", "/api/undo", {"offers": offers}))


(t1, u1), (t2, u2) = in_thread(undo_once), in_thread(undo_once)
t1.join(30), t2.join(30)
done = [u for u in (u1, u2) if u.get("status") == 200 and (u.get("json") or {}).get("ok")]
check("two Undo clicks sent at once for the later save put it back once, the other is refused",
      len(done) == 1 and [u.get("status") for u in (u1, u2)].count(409) == 1, [(u.get("status"), u.get("json")) for u in (u1, u2)])
first_desc = next((p["description"] for p in pays if p["id"] == (first.get("json") or {}).get("id")), None)
check("...the later payment is gone, the first stays",
      [p["description"] for p in q("SELECT description FROM payments WHERE month = ?", (M2,))] == [first_desc], first_desc)

# =============================== a GET that writes waits; a plain page does not ===============================


def held_reply(*a, **kw):
    time.sleep(HOLD)  # committed, the Undo not yet worked out
    return real_reply(*a, **kw)


undo.reply = held_reply
try:
    t_save, save = in_thread(lambda: kept(add("Courier, held")))
    time.sleep(0.2)
    t_xl, xl = in_thread(call, "GET", f"/api/export/month.xlsx?entity_id={EXT}&month={M}")
    time.sleep(0.1)
    page = kept(call("GET", "/api/meta"))
    t_save.join(30), t_xl.join(30)
finally:
    undo.reply = real_reply
check("an Excel handed over (noted in the audit trail) during a save is given", xl.get("status") == 200, xl.get("raw", b"")[:300])
check("...after the save is done, so the save keeps its Undo", save.get("status") == 200 and (save.get("json") or {}).get("undo")
      and xl.get("end", 0) >= save.get("end", 0), (save.get("json"), xl.get("end", 0) - save.get("end", 0)))
saved = q("SELECT t.id FROM audit_row r JOIN audit_tx t ON t.token = r.token WHERE r.tbl = 'payments' AND r.op = 'insert' ORDER BY t.id DESC LIMIT 1")
opened = q("SELECT id, action FROM audit_tx WHERE action LIKE 'Opened%' ORDER BY id DESC LIMIT 1")
check("...its 'opened' entry comes after the save's", opened and saved and opened[0]["id"] > saved[0]["id"], (opened, saved))
check("a plain page sent meanwhile does not wait for the save", page["status"] == 200 and page["end"] < save.get("end", 0),
      (page["status"], page["end"] - save.get("end", 0)))
check("no reply said 'database is locked'", not any(b"database is locked" in r for r in locked))

# =============================== which requests run one at a time ===============================
writes = getattr(web, "writes", None)
wrong, audited, plain = [], 0, 0
adapter = app.url_map.bind("x")
for rule in app.url_map.iter_rules():
    values = {arg: 7 if type(conv).__name__ == "IntegerConverter" else "x" for arg, conv in rule._converters.items()}
    path = adapter.build(rule.endpoint, values, method=sorted(rule.methods)[0])
    for method in sorted((rule.methods or set()) - {"OPTIONS"}):
        try:
            endpoint, _ = adapter.match(path, method=method)
        except Exception:
            continue
        want = method not in ("GET", "HEAD") or bool(getattr(app.view_functions[endpoint], "audited_read", None))
        got = writes(EnvironBuilder(path=path, method=method).get_environ()) if writes else None
        if got != want:
            wrong.append((method, path, endpoint, got))
        if method == "GET":
            audited += want
            plain += not want
check("every request but a GET or HEAD, and every GET marked audited_read, runs one at a time; no other GET does",
      writes is not None and not wrong and audited >= 10 and plain >= 50, (wrong[:10], audited, plain))
check("...a page that isn't there runs side by side", writes is not None and writes(EnvironBuilder(path="/api/nothing-here").get_environ()) is False)

# =============================== what pages share ===============================
# The settings cache, read again while a page reads it: never seen half filled.
seen = []


class Peek(dict):
    def __iter__(self):
        return super().__iter__()

    def __getitem__(self, k):
        seen.append(set(appsettings.values()) >= set(appsettings.SPEC))
        return super().__getitem__(k)


defaults = appsettings.DEFAULTS
appsettings.DEFAULTS = Peek(defaults)
try:
    c = db.connect()
    appsettings.load(c)
    c.close()
finally:
    appsettings.DEFAULTS = defaults
check("the settings cache is never seen half filled while it is read again", seen and all(seen), seen[:5])

# The computer's font index: a second invoice printed meanwhile waits for it, never uses it half built.
fonts = tmp.parent / (tmp.name + "-fonts")
fonts.mkdir()
(fonts / "hrptestface.ttf").write_bytes(b"made-up font file")
was_dirs, was_walk = invoicepdf.SYSTEM_FONT_DIRS, os.walk
invoicepdf.SYSTEM_FONT_DIRS = (str(fonts),)
invoicepdf._system_index.clear()
other = {}


def walk(top, *a, **kw):
    if "t" not in other:
        other["t"] = threading.Thread(target=lambda: other.__setitem__("got", invoicepdf._in_system("hrptestface.ttf")))
        other["t"].start()
        other["t"].join(0.3)
        other["waited"] = other["t"].is_alive()
    yield from was_walk(top, *a, **kw)


os.walk = walk
try:
    mine = invoicepdf._in_system("hrptestface.ttf")
finally:
    os.walk = was_walk
    invoicepdf.SYSTEM_FONT_DIRS = was_dirs
other["t"].join(5)
invoicepdf._system_index.clear()
check("the computer's font index is never used half built: another invoice waits for it and finds the same file",
      mine is not None and other.get("waited") and other.get("got") == mine, (mine, other))


def waits_for(lock_name, module, run):
    """Whether run() waits while module's lock_name is held, and finishes once it is let go."""
    lock = getattr(module, lock_name, None)
    if lock is None:
        return False
    out = {}
    with lock:
        t = threading.Thread(target=lambda: out.update(done=(run(), True)[1]))
        t.start()
        t.join(0.3)
        waited = t.is_alive()
    t.join(10)
    return waited and out.get("done")


head = audit.read_head()
check("the audit head file is written by one thread at a time", waits_for("_HEAD_LOCK", audit, lambda: audit.write_head(head)))
check("...and read by one at a time", waits_for("_HEAD_LOCK", audit, audit.read_head))
check("the voucher note is written by one thread at a time",
      waits_for("_FILE_LOCK", vouchers, lambda: vouchers._put(tmp / "note-copy.json", {"1|PV|2703": 1})))


def draw():
    try:
        bankrecpdf.render({})
    except Exception:
        pass  # made-up empty data: only the wait is looked at


check("one bank reconciliation statement is drawn at a time (its font notes are the sheet's own)", waits_for("_DRAWING", bankrecpdf, draw))

# =============================== the server, undo.py and the README ===============================
main_src = inspect.getsource(web.main)
check("main() runs the app threaded", getattr(web, "THREADED", False) is True and "threaded=THREADED" in main_src)
undo_doc = undo.__doc__ or ""
check("undo.py says what is now true: one request at a time is behind app.WRITES", "threaded=False" not in undo_doc and "app.WRITES" in undo_doc)
readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
check("the README lists this test", "threaded_requests_test" in readme)

srv.shutdown()
if failures:
    print(f"\n{len(failures)} failed")
    sys.exit(1)
print("\nall passed")
