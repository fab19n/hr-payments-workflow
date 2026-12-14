"""Our own voucher numbers (update 50), for the payments of a company kept in SQL Account.

- A payment gets its number when it is created, whatever creates it (Add payment, month set-up, a recurring payment's
  Add to month, a bank line, an SQL entry, Create payments): one SQLite trigger on payments (voucher_give) gives it in
  the same save. A refused change, a rollback or a preview is undone with its save, so it uses no number.
- PV for money paid out, OR for money received, then the year and month of the voucher date and a count:
  PV2612-001. The count starts again at 1 each month, for each kind and company, and grows past 999 (PV2612-1000).
- The voucher date is the date typed in Add payment's Voucher date (payments.voucher_date), else the paid date the
  payment is created with, else its due date. The number is never changed afterwards: not when its dates change, it moves
  month, or SQL or the bank write to it (voucher_fixed refuses it).
- Never given twice. Removing a payment, by any route, cancels its number (cancel, before budget.delete_payments
  deletes it; voucher_gone catches a payment deleted any other way): the number stays in voucher_numbers with what the
  payment was (date, amount, description) and why. A row is never deleted (voucher_kept). A payment's own number is
  its row with cancelled_at empty, so a new payment that gets a removed one's id (SQLite reuses them) never takes it.
- The highest number given in each series is kept in voucher_series, and also in voucher-numbers.json in the records
  folder beside records.db (note_file, after every save that gives one). db.init counts on from the higher of the two
  (count_on), so a records.db restored from a backup never gives a number again.
- Each backup holds that note too, as BACKUP_NAME (review R6): the higher of the records folder's note and the snapshot's
  own series. Copied back beside records.db when a backup is restored, start-up folds it into FILE (the higher number of
  each series wins, so an older backup never lowers a newer note) and removes it. When FILE is missing but the records
  have given numbers (records.db restored without it, onto a new PC say), start-up warns in the log and the Backup page
  says so (before_start, missing_note).
- With a backup folder set (Setup's backup_dir, off this PC), FILE is also written there each time it rises, so numbers
  given after the last backup are known off this PC too. Start-up, and setting the folder, take the higher of it as well
  (a new PC that restores an older backup and is given the same backup folder counts on from it).
- Our number is ours only: it is never written into payments.sql_ref and never used to link SQL entries (SQL's own
  numbers look the same).
- Companies kept here get no number.
- The triggers are not the audit trail's: an update step that rebuilds payments (audit.drop_triggers) must drop and make
  these again too; start-up puts back one that is missing (ensure).
"""
import json
import logging
import os
import sqlite3
import threading
from datetime import date
from pathlib import Path

from .config import DATA_DIR

log = logging.getLogger(__name__)
FILE = DATA_DIR / "voucher-numbers.json"
BACKUP_NAME = "voucher-numbers (from backup).json"  # its name in a backup zip, and when copied back beside records.db
NOTE_WORDS = ("The highest voucher number given in each series (company id|kind|YYMM). "
              "Kept beside records.db so a restored backup never gives a number twice.")
NOW = "strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime')"  # as db.now()
GONE = "Removed (no reason recorded)"

TABLES = """
CREATE TABLE IF NOT EXISTS voucher_series (
  id INTEGER PRIMARY KEY, entity_id INTEGER NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('PV', 'OR')),
  period TEXT NOT NULL, last_no INTEGER NOT NULL DEFAULT 0, UNIQUE (entity_id, kind, period)
);
CREATE TABLE IF NOT EXISTS voucher_numbers (
  id INTEGER PRIMARY KEY, entity_id INTEGER NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('PV', 'OR')),
  period TEXT NOT NULL, seq INTEGER NOT NULL, voucher_no TEXT NOT NULL, payment_id INTEGER, voucher_date TEXT,
  given_at TEXT NOT NULL, cancelled_at TEXT, cancel_reason TEXT,
  was_description TEXT, was_amount REAL, was_currency TEXT, was_direction TEXT, was_due_date TEXT, was_paid_date TEXT,
  UNIQUE (entity_id, kind, period, seq)
);
CREATE UNIQUE INDEX IF NOT EXISTS voucher_numbers_payment ON voucher_numbers (payment_id) WHERE cancelled_at IS NULL;
CREATE INDEX IF NOT EXISTS voucher_numbers_period ON voucher_numbers (entity_id, period)
"""

# What gives a number, written once: the trigger runs it with the new payment's values (NEW.*), the update step with each
# payment's (named parameters). E: the company, D: money in or out, V: the voucher date, P: the payment.
_KIND = "(CASE WHEN {D} = 'in' THEN 'OR' ELSE 'PV' END)"
_PERIOD = "(substr({V}, 3, 2) || substr({V}, 6, 2))"
_SERIES = "entity_id = {E} AND kind = " + _KIND + " AND period = " + _PERIOD
GIVE = [
    # a number still on this id belongs to a payment no longer in the records (deleted past voucher_gone): it is cancelled
    "UPDATE voucher_numbers SET cancelled_at = " + NOW + ", cancel_reason = 'Its payment was no longer in the records' "
    "WHERE payment_id = {P} AND cancelled_at IS NULL",
    "INSERT OR IGNORE INTO voucher_series (entity_id, kind, period, last_no) VALUES ({E}, " + _KIND + ", " + _PERIOD + ", 0)",
    "UPDATE voucher_series SET last_no = MAX(last_no, COALESCE((SELECT MAX(n.seq) FROM voucher_numbers n WHERE n.entity_id = {E} "
    "AND n.kind = " + _KIND + " AND n.period = " + _PERIOD + "), 0)) + 1 WHERE " + _SERIES,
    "INSERT INTO voucher_numbers (entity_id, kind, period, seq, voucher_no, payment_id, voucher_date, given_at) "
    "SELECT {E}, " + _KIND + ", " + _PERIOD + ", s.last_no, printf('%s%s-%03d', " + _KIND + ", " + _PERIOD + ", s.last_no), "
    "{P}, {V}, " + NOW + " FROM voucher_series s WHERE s.entity_id = {E} AND s.kind = " + _KIND + " AND s.period = " + _PERIOD,
]
_NEW = {"E": "NEW.entity_id", "D": "NEW.direction", "P": "NEW.id",
        "V": "COALESCE(NEW.voucher_date, NEW.paid_date, NEW.due_date, NEW.month || '-01')"}
_GONE_SETS = ("cancelled_at = {now}, cancel_reason = {why}, was_description = {X}.description, was_amount = {X}.amount, "
              "was_currency = {X}.currency, was_direction = {X}.direction, was_due_date = {X}.due_date, was_paid_date = {X}.paid_date")
TRIGGERS = {
    "voucher_give": ("CREATE TRIGGER IF NOT EXISTS voucher_give AFTER INSERT ON payments "
                     "WHEN (SELECT uses_sql FROM entities WHERE id = NEW.entity_id) BEGIN "
                     + " ".join(s.format(**_NEW) + ";" for s in GIVE) + " END"),
    "voucher_gone": ("CREATE TRIGGER IF NOT EXISTS voucher_gone AFTER DELETE ON payments BEGIN "
                     "UPDATE voucher_numbers SET " + _GONE_SETS.format(now=NOW, why=f"'{GONE}'", X="OLD")
                     + " WHERE payment_id = OLD.id AND cancelled_at IS NULL; END"),
    "voucher_kept": ("CREATE TRIGGER IF NOT EXISTS voucher_kept BEFORE DELETE ON voucher_numbers BEGIN "
                     "SELECT RAISE(ABORT, 'A voucher number is never removed: removing its payment cancels it.'); END"),
    "voucher_fixed": ("CREATE TRIGGER IF NOT EXISTS voucher_fixed BEFORE UPDATE ON voucher_numbers "
                      "WHEN NEW.voucher_no IS NOT OLD.voucher_no OR NEW.seq IS NOT OLD.seq OR NEW.kind IS NOT OLD.kind "
                      "OR NEW.period IS NOT OLD.period OR NEW.entity_id IS NOT OLD.entity_id OR NEW.payment_id IS NOT OLD.payment_id "
                      "OR NEW.voucher_date IS NOT OLD.voucher_date OR (OLD.cancelled_at IS NOT NULL AND NEW.cancelled_at IS NULL) BEGIN "
                      "SELECT RAISE(ABORT, 'A voucher number never changes once given, and a cancelled one is never given again.'); END"),
}


def ready(con):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'voucher_numbers'").fetchone() is not None


def install(con, today=None):
    """Update 50: the voucher date a payment may be created with, the two tables and their triggers (the audit trail's
    triggers made before anything is written, so the numbers given here are recorded as this update's), then a number for
    each payment of a company kept in SQL Account whose voucher date (paid date, else due date) is in the current calendar
    month or later, in order of that date, then of when it was added. Earlier payments get none. Each series first counts on
    from the records folder's note (_raise): a copy saved before this update and put back over newer records would otherwise
    give again the numbers those records gave."""
    from . import audit, db
    db.add_column(con, "payments", "voucher_date", "TEXT")
    for stmt in TABLES.split(";"):
        if stmt.strip():
            con.execute(stmt)
    ensure(con)
    audit.refresh(con)
    _raise(con)  # a records.db from before this update, restored over newer records: count on from the records folder's note
    since = (today or date.today()).replace(day=1).isoformat()
    for p in con.execute("""SELECT p.id, p.entity_id, p.direction, COALESCE(p.paid_date, p.due_date, p.month || '-01') AS vd
                            FROM payments p JOIN entities e ON e.id = p.entity_id
                            WHERE e.uses_sql AND COALESCE(p.paid_date, p.due_date, p.month || '-01') >= ?
                            ORDER BY vd, p.id""", (since,)).fetchall():
        args = {"E": p["entity_id"], "D": p["direction"], "V": p["vd"], "P": p["id"]}
        for s in GIVE:
            con.execute(s.format(E=":E", D=":D", V=":V", P=":P"), args)


def ensure(con):
    """Puts back a trigger of the numbers that is missing (start-up runs it, as the ledger's guards). Returns the names."""
    if not ready(con):
        return []
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'voucher\\_%' ESCAPE '\\'")}
    put = [n for n in TRIGGERS if n not in have]
    for n in put:
        con.execute(TRIGGERS[n])
    return put


def cancel(con, pids, why):
    """Cancels the numbers of the payments pids, about to be deleted (budget.delete_payments, the one way a payment is
    deleted), saying why and keeping what each payment was. In the caller's save."""
    if not ready(con):
        return
    for pid in pids:
        p = con.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
        if p:
            con.execute("""UPDATE voucher_numbers SET cancelled_at = ?, cancel_reason = ?, was_description = ?, was_amount = ?,
                           was_currency = ?, was_direction = ?, was_due_date = ?, was_paid_date = ?
                           WHERE payment_id = ? AND cancelled_at IS NULL""",
                        (_now(), why or GONE, p["description"], p["amount"], p["currency"], p["direction"], p["due_date"],
                         p["paid_date"], pid))


def _now():
    from . import db
    return db.now()


def number_of(con, pid):
    """The payment's own number, or None (none given, or a company kept here)."""
    if not ready(con):
        return None
    r = con.execute("SELECT voucher_no FROM voucher_numbers WHERE payment_id = ? AND cancelled_at IS NULL", (pid,)).fetchone()
    return r[0] if r else None


def kind_of(direction):
    return "OR" if direction == "in" else "PV"


def period_of(day):
    """'2026-12-04' -> '2612'."""
    return day[2:4] + day[5:7]


def likely_next(con, entity_id, direction, day):
    """The number the next payment of this company, way and voucher date would get now (it is only given when saved):
    counted on from the highest of what the records and the records folder's note hold."""
    kind, period = kind_of(direction), period_of(day)
    last = 0
    if ready(con):
        r = con.execute("""SELECT MAX(COALESCE((SELECT last_no FROM voucher_series WHERE entity_id = :e AND kind = :k AND period = :p), 0),
                                   COALESCE((SELECT MAX(seq) FROM voucher_numbers WHERE entity_id = :e AND kind = :k AND period = :p), 0))""",
                        {"e": entity_id, "k": kind, "p": period}).fetchone()
        last = r[0] or 0
    last = max(last, _read().get(_key(entity_id, kind, period), 0))
    return f"{kind}{period}-{last + 1:03d}"


def month_numbers(con, entity_id, month):
    """Every number of the month (its voucher date's), given or cancelled, in order: for the month's Excel report."""
    if not ready(con):
        return []
    return con.execute("""SELECT v.*, p.description, p.amount, p.currency, p.direction, p.due_date, p.paid_date, p.month AS pay_month
                          FROM voucher_numbers v LEFT JOIN payments p ON p.id = v.payment_id AND v.cancelled_at IS NULL
                          WHERE v.entity_id = ? AND v.period = ? ORDER BY v.kind DESC, v.seq""",
                       (entity_id, period_of(month + "-01"))).fetchall()


# ---------- the note in the records folder ----------

_cache = None  # what FILE holds, {key: highest}, once read
# Pages ask for the next number (next_no) side by side with a save writing FILE (review R16): FILE is read and written by one
# thread at a time, so a read never meets a half-replaced file and a replace never fails on a file open for reading.
_FILE_LOCK = threading.RLock()


def _key(entity_id, kind, period):
    return f"{entity_id}|{kind}|{period}"


def _read():
    global _cache
    with _FILE_LOCK:
        if _cache is None:
            try:
                got = json.loads(FILE.read_text(encoding="utf-8")).get("series", {})
                _cache = {k: int(v) for k, v in got.items() if isinstance(k, str) and isinstance(v, int)}
            except (OSError, ValueError, AttributeError):
                _cache = {}
        return _cache


def forget_file():
    """Reads FILE again next time (a test that replaces it)."""
    global _cache
    _cache = None


def note_file(con):
    """After a save: the highest number given in each series goes into FILE too, when it is higher than what FILE holds.
    Failing to write it never stops a save (the records still hold it)."""
    global _cache
    try:
        rows = con.execute("SELECT entity_id, kind, period, last_no FROM voucher_series").fetchall()
    except sqlite3.Error:
        return  # before update 50
    have = dict(_read())
    up = False
    for r in rows:
        k = _key(r[0], r[1], r[2])
        if r[3] > have.get(k, 0):
            have[k], up = r[3], True
    if not up:
        return
    _write(have)


def _folder_note():
    """The copy of FILE in the backup folder (Setup's backup_dir), or None when no folder is set."""
    from .config import SETTINGS
    folder = SETTINGS.get("backup_dir")
    return Path(folder) / FILE.name if folder else None


def _put(path, have):
    tmp = path.with_name(path.name + ".tmp")
    with _FILE_LOCK:
        tmp.write_text(json.dumps({"note": NOTE_WORDS, "series": dict(sorted(have.items()))}, indent=1), encoding="utf-8")
        os.replace(tmp, path)


def _write(have):
    """FILE holds have ({key: highest}) from now on, and so does its copy in the backup folder when one is set. Failing
    to write either never stops a save. Returns whether FILE was written."""
    global _cache
    try:
        _put(FILE, have)
        _cache = dict(have)
    except OSError:
        return False
    there = _folder_note()
    if there:
        try:
            # never lowered: the folder's copy may hold numbers this records folder hasn't taken yet (a new PC starting)
            theirs = _series_of(there.read_text(encoding="utf-8")) if there.exists() else {}
            both = {k: max(v, have.get(k, 0)) for k, v in theirs.items()}
            if any(have.get(k, 0) > v for k, v in theirs.items()) or set(have) - set(theirs):
                _put(there, {**have, **both})
        except OSError:
            pass  # the folder may be offline: the records folder's note and the records still hold it
    return True


def _series_of(text):
    """{key: highest} from a note's text; {} when it can't be read."""
    try:
        got = json.loads(text).get("series", {})
        return {k: int(v) for k, v in got.items() if isinstance(k, str) and isinstance(v, int)}
    except (ValueError, AttributeError, TypeError):
        return {}


def backup_note(snap):
    """The note a backup holds (as BACKUP_NAME): for each series the higher of the records folder's note and the
    snapshot's own voucher_series (snap: a connection to it)."""
    have = dict(_read())
    try:
        for eid, kind, period, last in snap.execute("SELECT entity_id, kind, period, last_no FROM voucher_series"):
            k = _key(eid, kind, period)
            have[k] = max(have.get(k, 0), last or 0)
    except sqlite3.Error:
        pass  # a snapshot from before update 50
    return json.dumps({"note": NOTE_WORDS + " Copied from a backup: when it is put back beside records.db, the app counts on "
                                            "from the higher of it and the records.", "series": dict(sorted(have.items()))}, indent=1)


def take_other_notes():
    """At start-up (and when the backup folder is set): the note of a restored backup (BACKUP_NAME beside records.db,
    then removed) and the copy in the backup folder (kept) folded into FILE, the higher number of each series winning.
    Returns how many series it raised in FILE."""
    copy, there = FILE.with_name(BACKUP_NAME), _folder_note()
    theirs = {}
    for path in (copy, there):
        try:
            if path and path.exists():
                for k, v in _series_of(path.read_text(encoding="utf-8")).items():
                    theirs[k] = max(theirs.get(k, 0), v)
        except OSError:
            pass
    have = dict(_read())
    up = {k: v for k, v in theirs.items() if v > have.get(k, 0)}
    have.update(up)
    if up and not _write(have):
        return 0  # the restored backup's note is kept, to be taken next time
    if copy.exists():
        try:
            copy.unlink()
        except OSError:
            pass
    return len(up)


def folder_set(con):
    """A backup folder was just set: its copy of the note is taken (take_other_notes), the note is written there, and a
    series the records are behind in counts on from it, in the caller's save. Returns the series raised."""
    if not ready(con):
        return []
    take_other_notes()
    if _read() or FILE.exists():
        _write(dict(_read()))
    return _raise(con)


_missing_at_start = None  # the warning start-up gave (before_start), said on the Backup page until the app is restarted


def _missing_words(when):
    return (f"{FILE.name} was missing from the records folder {when}, though voucher numbers have been given. If records.db "
            f"was restored from a backup, close HR Payments, copy \"{BACKUP_NAME}\" from the backup into the records folder and "
            "start it again (or set the same Backup folder as before), so no number given since that backup is given again.")


def _gives_none_yet(con):
    return not ready(con) or not con.execute("SELECT 1 FROM voucher_numbers LIMIT 1").fetchone()


def before_start(con):
    """First thing at start-up, before anything is saved (a save writes FILE afresh from the records): a restored
    backup's note and the backup folder's copy are taken (take_other_notes), then, when FILE is still missing but the
    records have given numbers, a warning is logged and kept for the Backup page (missing_note). Returns the warning."""
    global _missing_at_start
    took = take_other_notes()
    if took:
        log.info("Voucher numbers: %s series raised from the restored backup's note or the backup folder's", took)
    _missing_at_start = None if FILE.exists() or _gives_none_yet(con) else _missing_words("when HR Payments started")
    if _missing_at_start:
        log.warning("Voucher numbers: %s", _missing_at_start)
    return _missing_at_start


def missing_note(con):
    """The sentence the Backup page says when FILE was missing at start-up, or is missing now, though the records have
    given voucher numbers (records.db restored without the records folder's note); else None."""
    if _missing_at_start:
        return _missing_at_start
    if FILE.exists() or _gives_none_yet(con):
        return None
    return _missing_words("just now")


def _behind(con):
    """The series FILE has higher than the records (or the records don't have): [(company id, kind, period, FILE's highest)]."""
    out = []
    for k, top in sorted(_read().items()):
        try:
            eid, kind, period = k.split("|")
            eid = int(eid)
        except ValueError:
            continue
        if kind not in ("PV", "OR"):
            continue
        r = con.execute("SELECT last_no FROM voucher_series WHERE entity_id = ? AND kind = ? AND period = ?", (eid, kind, period)).fetchone()
        if r is None or r[0] < top:
            out.append((eid, kind, period, top))
    return out


def _raise(con, raised=None):
    """Raises each series the records are behind in to FILE's highest number, in the caller's save. Returns them."""
    raised = _behind(con) if raised is None else raised
    for eid, kind, period, top in raised:
        con.execute("INSERT OR IGNORE INTO voucher_series (entity_id, kind, period, last_no) VALUES (?, ?, ?, 0)", (eid, kind, period))
        con.execute("UPDATE voucher_series SET last_no = ? WHERE entity_id = ? AND kind = ? AND period = ? AND last_no < ?",
                    (top, eid, kind, period, top))
    return raised


def count_on(con):
    """At start-up: a series FILE has higher than the records (a records.db restored from a backup) counts on from FILE's.
    Armed and saved here when anything is raised; returns the series raised."""
    if not ready(con):
        return []
    raised = _behind(con)
    if raised:
        from . import db
        con.arm("system", "Voucher numbers counted on from the records folder's note (records.db is behind it: a backup restored?)")
        _raise(con, raised)
        db.log(con, f"Voucher numbers: {len(raised)} series count on from the records folder's note, so no number is given twice")
        con.commit()
        con.disarm()
    return raised
