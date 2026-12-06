"""Notifications (slice 10, design/canvas/Notifications.dc.html): what has happened since you last looked. What still needs
doing is Next up's (hrp/nextup.py), never listed here.

- events (update 47): one row per thing that happened, written by the action itself in its own transaction (raise_), so an
  event exists only when its action was saved. The table is in the audit trail and append-only (audit.APPEND_ONLY): a row
  can't be changed or removed, and none is ever pruned. Its words come only from the fixed templates in KINDS, filled with
  names and counts from the records: never from an activity-log line, never a figure of a payment (a person's pay or zakat,
  and PCB, EPF or SOCSO, which budget.is_pay_payment does not cover), a file name, a document type, an account, IC, tax or
  registration number, or a path. A pay or zakat payment is named by its type and month only (payment_name).
- event_reads (update 47): the read marker, one row per reader (the Windows user, audit.who, until sign-in in slice 16): every
  event up to `upto` is read, and those in `ids` above it; `trail_seen` is the key of the computed row last read. It is view
  state, kept out of the trail (audit.SKIP): marking something read writes no trail entry and no activity line.
- One row is worked out on every read rather than stored: "The audit trail needs attention" (changes made outside the app, or
  a records.db behind or rebuilt), keyed by what it says and which changes it is about (_trail_key), so it comes back unread
  when that changes, also for new changes after earlier ones were accepted, and goes once accepted.
- Every company's events are listed, whatever company the top bar is on; each names its company in its words.

Slices 11 to 13 add their kinds to KINDS (an approval form uploaded or not matching, leave ending, a permit expiring) and any
computed rows to computed(). Code reads these tables only after ready(con): older records have an empty bell.
"""
import json

from . import audit, db

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, kind TEXT NOT NULL, entity_id INTEGER, area TEXT, page TEXT,
  go TEXT CHECK (go IS NULL OR json_valid(go)), title TEXT NOT NULL, body TEXT, tone TEXT NOT NULL CHECK (tone IN ('ok', 'warn', 'bad')),
  glyph TEXT, dedupe TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS events_dedupe ON events (dedupe) WHERE dedupe IS NOT NULL;
CREATE INDEX IF NOT EXISTS events_entity ON events (entity_id, id);
CREATE TABLE IF NOT EXISTS event_reads (
  reader TEXT PRIMARY KEY, upto INTEGER NOT NULL DEFAULT 0, ids TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(ids)), trail_seen TEXT, at TEXT
);
"""

# The kinds raised, each with where it opens (area, menu page), its glyph and tone, and its words as templates filled from facts.
# A kind's facts are names and counts only (see the module's docstring).
KINDS = {
    "statement": {"area": "accounting", "page": "accounting/bank", "glyph": "bank", "tone": "ok",
                  "title": "{month} statement imported", "body": "{code} · {account} · {lines}, {matched} matched."},
    "statement_unchecked": {"area": "accounting", "page": "accounting/bank", "glyph": "bank", "tone": "warn",
                            "title": "{month} statement imported", "body": "{code} · {account} · {lines}, {matched} matched. Its totals don't add up: check it."},
    "sql_listing": {"area": "accounting", "page": "accounting/sql", "glyph": "database", "tone": "ok",
                    "title": "SQL listing imported", "body": "{code} · {added} added, {linked} linked."},
    "sql_amount": {"area": "accounting", "page": "accounting/sql", "glyph": "database", "tone": "warn",
                   "title": "SQL amount changed for {payment}", "body": "{code} · The payment and SQL amounts now differ. Open SQL import to see them."},
    "sql_changed": {"area": "accounting", "page": "accounting/sql", "glyph": "database", "tone": "warn",
                    "title": "SQL voucher changed for {payment}", "body": "{code} · {doc_no} was changed in SQL. Open SQL import to see what changed."},
    "upload": {"area": "payments", "page": "payments/register", "glyph": "upload", "tone": "ok",
               "title": "{what} uploaded to {owner}", "body": "{code} · {where}."},
    "audit_check": {"area": "admin", "page": "admin/audit-trail", "glyph": "verified", "tone": "ok",
                    "title": "Audit trail checked", "body": "{entries}, chain intact."},
    "audit_check_bad": {"area": "admin", "page": "admin/audit-trail", "glyph": "alert", "tone": "bad",
                        "title": "Audit trail checked: problems found", "body": "{entries} checked, {problems} found. Open the audit trail to see them."},
    "backup_copied": {"area": "admin", "page": "admin/backup", "glyph": "vault", "tone": "ok",
                      "title": "Encrypted backup made and checked", "body": "Copied to the {folder} backup folder."},
    "backup_here": {"area": "admin", "page": "admin/backup", "glyph": "vault", "tone": "ok",
                    "title": "Encrypted backup made and checked", "body": "Kept on this PC only."},
    "backup_copy_failed": {"area": "admin", "page": "admin/backup", "glyph": "vault", "tone": "warn",
                           "title": "Encrypted backup made and checked", "body": "Kept on this PC only: copying it to the {folder} backup folder failed."},
    "backup_plain": {"area": "admin", "page": "admin/backup", "glyph": "vault", "tone": "ok",
                     "title": "Backup made", "body": "Not encrypted, so it was not tested. Kept on this PC only."},
    # Slices 11 to 13: approval form uploaded, form doesn't match, leave ending, work permit expiring.
}
TRAIL_KIND = "trail"  # the computed row (computed())
PAGE_SIZE = 50


def install(con):
    """Update 47: the two tables, empty. audit.refresh after the step gives events its capture and its guards."""
    for stmt in SCHEMA.split(";"):
        if stmt.strip():
            con.execute(stmt)


def ready(con):
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'events'").fetchone())


def _reads_ready(con):
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'event_reads'").fetchone())


def counted(n, one, many=None):
    """'1 line', '14 lines', '4,812 entries'."""
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


def raise_(c, kind, entity_id=None, dedupe=None, go=None, **facts):
    """Writes one event of a kind in KINDS, in the caller's transaction (sealed with the action's own entry). A dedupe key
    already used writes nothing (INSERT OR IGNORE). Does nothing on records older than update 47. Returns the new id or None."""
    if not ready(c):
        return None
    k = KINDS[kind]
    cur = c.execute("""INSERT OR IGNORE INTO events (at, kind, entity_id, area, page, go, title, body, tone, glyph, dedupe)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (db.now(), kind, entity_id, k["area"], k["page"], json.dumps(go, separators=(",", ":")) if go else None,
                     k["title"].format(**facts), k["body"].format(**facts) if k.get("body") else None, k["tone"], k["glyph"], dedupe))
    return cur.lastrowid if cur.rowcount else None


def payment_name(con, R, p):
    """How an event names a payment: by its description, except a person's pay or zakat (budget.is_pay_payment,
    is_zakat_payment), named by its type and month only ('Salary, October 2026'), as its description may name the person."""
    from . import budget
    if budget.is_pay_payment(con, R, p) or budget.is_zakat_payment(con, p):
        return f"{R.label(p['category'])}, {db.month_label(p['month'])}"
    return p["description"]


# ---------- the computed row ----------

def computed(con):
    """The rows worked out on each read, newest first: [{id (its key), kind, ...}]. Now only the audit trail's."""
    if not audit.present(con):
        return []
    st = audit.status(con)
    head = "behind" if st["head_behind"] else "rewritten" if st["head_rewritten"] else "ok"
    if not st["outside"] and head == "ok":
        return []
    n = st["outside"]
    body = (f"{'1 change was' if n == 1 else f'{n:,} changes were'} made to the records outside this app."
            if n else "The records file doesn't match the last entry recorded beside it.")
    return [{"id": _trail_key(con, n, head), "kind": TRAIL_KIND, "at": None, "entity_id": None, "entity": None, "area": "admin",
             "page": "admin/audit-trail", "go": {"view": "trail"}, "title": "The audit trail needs attention", "body": body,
             "tone": "bad", "glyph": "alert", "computed": True}]


def _trail_key(con, n, head):
    """The computed row's key: what it says, and which changes it says it of, so a key read once never comes back for new
    ones. Outside changes by the newest of their trail rows (a new change outside the app has a higher id than any before it,
    accepted or not); a records file that doesn't match by the head file's entry and hash and the records' last entry."""
    top = con.execute(f"SELECT COALESCE(MAX(id), 0) FROM audit_row WHERE {audit.uncovered(con)}").fetchone()[0] if n else 0
    key = f"trail:{n}:{top}:{head}"
    if head != "ok":
        p = audit.head_problem(con) or {}
        last = con.execute("SELECT COALESCE(MAX(id), 0) FROM audit_tx").fetchone()[0]
        key += f":{p.get('head_last_tx')}.{str(p.get('head_hash') or '')[:12]}.{last}"
    return key


# ---------- read state ----------

def reader():
    return audit.who()[0]


def marker(con, who=None):
    """The reader's marker: {upto, ids, trail_seen}."""
    r = con.execute("SELECT upto, ids, trail_seen FROM event_reads WHERE reader = ?", (who or reader(),)).fetchone() \
        if _reads_ready(con) else None
    if not r:
        return {"upto": 0, "ids": [], "trail_seen": None}
    try:
        ids = sorted({int(x) for x in json.loads(r[1] or "[]")})
    except (TypeError, ValueError):
        ids = []
    return {"upto": int(r[0] or 0), "ids": ids, "trail_seen": r[2]}


def _put(con, m, who=None):
    con.execute("""INSERT INTO event_reads (reader, upto, ids, trail_seen, at) VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT (reader) DO UPDATE SET upto = excluded.upto, ids = excluded.ids, trail_seen = excluded.trail_seen, at = excluded.at""",
                (who or reader(), m["upto"], json.dumps(sorted(m["ids"])), m["trail_seen"], db.now()))


def _compact(con, m):
    """Moves upto past the ids read just above it, so the list of ids stays short."""
    ids = set(i for i in m["ids"] if i > m["upto"])
    upto = m["upto"]
    while ids:
        nxt = con.execute("SELECT MIN(id) FROM events WHERE id > ?", (upto,)).fetchone()[0]
        if nxt is None or nxt not in ids:
            break
        upto = nxt
        ids.discard(nxt)
    return {"upto": upto, "ids": sorted(ids), "trail_seen": m["trail_seen"]}


def _is_read(m, row):
    if row.get("computed"):
        return m["trail_seen"] == row["id"]
    return row["id"] <= m["upto"] or row["id"] in m["ids"]


def unread(con):
    """How many events the reader hasn't read, the computed row included."""
    m = marker(con)
    n = sum(1 for r in computed(con) if not _is_read(m, r))
    if ready(con):
        n += con.execute(f"SELECT COUNT(*) FROM events WHERE id > ? AND id NOT IN (SELECT value FROM json_each(?))",
                         (m["upto"], json.dumps(m["ids"]))).fetchone()[0]
    return n


def listing(con, before=None, limit=PAGE_SIZE):
    """A page of events, newest first, each with its company's code and whether it is unread; the computed rows on top of the
    first page. {rows, unread, more, total}; total is the number of stored events on every page, the computed rows not among them,
    so a page read later gives the same total as the first."""
    m = marker(con)
    rows = [] if before else [dict(r, unread=not _is_read(m, r)) for r in computed(con)]
    more, total = False, 0
    if ready(con):
        got = con.execute("""SELECT v.*, e.code AS entity FROM events v LEFT JOIN entities e ON e.id = v.entity_id
                             WHERE (? IS NULL OR v.id < ?) ORDER BY v.id DESC LIMIT ?""", (before, before, limit + 1)).fetchall()
        more = len(got) > limit
        for r in got[:limit]:
            d = {k: r[k] for k in ("id", "at", "kind", "entity_id", "entity", "area", "page", "title", "body", "tone", "glyph")}
            d["go"] = json.loads(r["go"]) if r["go"] else None
            d["unread"] = not _is_read(m, d)
            rows.append(d)
        total += con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    return {"rows": rows, "unread": unread(con), "more": more, "total": total}


def mark(con, ids):
    """Marks these rows read: event ids, and the computed row's key while it is still the one on show."""
    if not _reads_ready(con):
        return
    m = marker(con)
    keys = {r["id"] for r in computed(con)}
    nums = [i for i in ids if isinstance(i, int) and not isinstance(i, bool) and i > m["upto"]]
    have = ({r[0] for r in con.execute("SELECT id FROM events WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(nums),))}
            if nums and ready(con) else set())
    for i in ids:
        if isinstance(i, str) and i in keys:
            m["trail_seen"] = i
    m["ids"] += [i for i in nums if i in have]  # only events there are: an id no event has yet is never read in advance
    _put(con, _compact(con, m) if ready(con) else m)


def mark_all(con):
    """Every event read, and the computed row on show. Returns {was, now}: the marker before and after, for Undo."""
    was = marker(con)
    if not _reads_ready(con):
        return {"was": was, "now": was}
    top = con.execute("SELECT MAX(id) FROM events").fetchone()[0] if ready(con) else None
    rows = computed(con)
    now = {"upto": max(was["upto"], top or 0), "ids": [], "trail_seen": rows[0]["id"] if rows else was["trail_seen"]}
    _put(con, now)
    return {"was": was, "now": marker(con)}


def _shape(m):
    """A marker as a request gives it back, checked; None when it isn't one."""
    if not isinstance(m, dict):
        return None
    upto, ids, seen = m.get("upto"), m.get("ids"), m.get("trail_seen")
    if not isinstance(upto, int) or isinstance(upto, bool) or upto < 0 or not isinstance(ids, list) or len(ids) > 10000:
        return None
    if not all(isinstance(i, int) and not isinstance(i, bool) for i in ids) or not (seen is None or isinstance(seen, str) and len(seen) < 100):
        return None
    return {"upto": upto, "ids": sorted(set(ids)), "trail_seen": seen}


def restore(con, was, if_now):
    """Mark all's Undo: puts the marker back as it was, only while it is still as Mark all left it (if_now). Returns True when
    put back, False when it moved since (another tab marked something), None when the request's markers aren't markers."""
    was, if_now = _shape(was), _shape(if_now)
    if was is None or if_now is None:
        return None
    if marker(con) != if_now:
        return False
    if _reads_ready(con):
        _put(con, was)
    return True
