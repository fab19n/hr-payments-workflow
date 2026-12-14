"""Builds one printable PDF per entity and month: an index page, then every document in filing order."""
import hashlib
import io
import json
import platform
from datetime import date, datetime
from importlib import metadata

import fpdf
import pypdf
from fpdf import FPDF
from pypdf import PdfReader, PdfWriter
from pypdf.errors import FileNotDecryptedError

from . import audit, db, recon, rulebook, rules, vouchers
from .config import PACKS_DIR, PROGRAM_DIR
from .db import (_listed, day_label, evidence, latest_pack, linked_total, money, month_label, month_statements, not_counted,
                 not_in_sql, payment_flag, payment_status, short_day, status_word, task_status, waits_for)
from .docstore import path_of, verify

IMAGE_EXT = {".png", ".jpg", ".jpeg"}
COLS = (110, 25, 55)  # index columns in mm: transaction / task, status, documents
LINE = 5


class PackError(ValueError):
    """The pack could not be built. The message names the document at fault, for showing to the user; where says what holds
    it, for the page's link to it: {fix: payment, task or account, id, title}, or None."""

    def __init__(self, message, where=None):
        super().__init__(message)
        self.where = where


_PROGRAM = None


def _git_commit():
    """The commit the program folder is checked out at, read from .git's files (git itself may not be installed), or
    None: no .git, a worktree's pointer that leads nowhere, or anything unreadable. Never fails."""
    try:
        git = PROGRAM_DIR / ".git"
        if git.is_file():  # a worktree: .git names the real folder
            git = (PROGRAM_DIR / git.read_text(encoding="utf-8").split("gitdir:", 1)[1].strip()).resolve()
        common = git
        if (git / "commondir").is_file():
            common = (git / (git / "commondir").read_text(encoding="utf-8").strip()).resolve()
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            return head or None  # a detached checkout names the commit itself
        ref = head[4:].strip()
        for folder in (git, common):
            f = folder / ref
            if f.is_file():
                return f.read_text(encoding="utf-8").strip() or None
        packed = common / "packed-refs"
        if packed.is_file():
            for line in packed.read_text(encoding="utf-8").splitlines():
                parts = line.split()
                if len(parts) == 2 and parts[1] == ref:
                    return parts[0]
    except (OSError, IndexError, UnicodeDecodeError, ValueError):  # ValueError: a NUL or other bad path text
        pass
    return None


def _version(dist, module):
    try:
        return metadata.version(dist)
    except Exception:
        return getattr(module, "__version__", None)


def _program():
    h = hashlib.sha256()
    try:
        for f in sorted((PROGRAM_DIR / "hrp").glob("*.py")):
            data = f.read_bytes()
            h.update(f"{f.name}|{len(data)}|".encode("utf-8") + data)
        files = h.hexdigest()
    except OSError:
        files = None
    try:
        commit = _git_commit()
    except Exception:  # what built a pack must never stop the app starting or a pack being built
        commit = None
    return {"code_commit": commit, "code_files": files, "python": platform.python_version(),
            "fpdf2": _version("fpdf2", fpdf), "pypdf": _version("pypdf", pypdf)}


def program():
    """What a pack is built with, recorded in its audit event so it can be rebuilt exactly later: the git commit (None
    without .git), a fingerprint of the program's own Python files (it also tells apart a commit with changes not
    committed, and works with no .git), and the versions of Python, fpdf2 and pypdf. Worked out when the app starts and
    kept: the code that builds packs is the code loaded then, not a file edited on disk since."""
    global _PROGRAM
    if _PROGRAM is None:
        _PROGRAM = _program()
    return dict(_PROGRAM)


def _latin(s):
    return (s or "").encode("latin-1", "replace").decode("latin-1")


def _image_pdf(path):
    pdf = FPDF(unit="mm", format="A4")
    pdf.add_page()
    pdf.image(str(path), x=10, y=10, w=190, keep_aspect_ratio=True, h=277)
    return bytes(pdf.output())


def _pages(d):
    """The document's pages, or None and the reason it can't go into the PDF."""
    path = path_of(d)
    ext = path.suffix.lower()
    if not path.exists():
        return None, "file is missing from the records folder"
    if not verify(d):
        return None, "file changed since upload"
    if ext != ".pdf" and ext not in IMAGE_EXT:
        return None, "not a PDF or image - print it separately, or save it as PDF and replace it"
    try:
        reader = PdfReader(str(path)) if ext == ".pdf" else PdfReader(io.BytesIO(_image_pdf(path)))
        return list(reader.pages), None
    except FileNotDecryptedError:
        return None, "has a password - save a copy without the password and replace it"
    except Exception:
        return None, ("could not be read as PDF - save it again as PDF and replace it" if ext == ".pdf"
                      else "could not be read as an image - save it again and replace it")


_PRINTS = {}  # (document id, fingerprint, size, time on disk) -> why it can't go into the PDF (None: it can)


def _unprintable(d):
    """Why a document can't go into the PDF, or None, as _pages says it, but read once: a stored file is read-only, so
    the answer is kept until its size or its time on disk changes. For Next up, which asks on every redraw."""
    try:
        st = path_of(d).stat()
    except OSError:
        return _pages(d)[1]
    key = (d["id"], d["sha256"], st.st_size, st.st_mtime_ns)
    if key not in _PRINTS:
        _PRINTS[key] = _pages(d)[1]
    return _PRINTS[key]


program()  # now, while the files on disk are the ones just loaded


def _payments(con, entity, month):
    return con.execute(
        "SELECT * FROM payments WHERE entity_id = ? AND month = ? ORDER BY due_date, id", (entity["id"], month)).fetchall()


def _tasks(con, entity, month):
    """The checklist items a month's pack covers: all but the one the pack is for, and no reminder waiting here for a
    later month (it belongs to that month's pack)."""
    return [t for t in con.execute("SELECT * FROM tasks WHERE entity_id = ? AND month = ? ORDER BY due_date, sort",
                                   (entity["id"], month)) if t["code"] != rules.TASK_PACK and not waits_for(t, con)]


def _docs(con, field, ident):
    return con.execute(f"SELECT * FROM documents WHERE {field} = ? AND replaced_by IS NULL AND removed_at IS NULL",
                       (ident,)).fetchall()


def _statement_docs(con, entity, month):
    return con.execute(
        """SELECT d.*, s.account_id FROM statements s JOIN documents d ON d.id = s.document_id JOIN accounts a ON a.id = s.account_id
           WHERE a.entity_id = ? AND s.month = ? ORDER BY a.id""", (entity["id"], month)).fetchall()


def build(con, entity, month, built=None):
    """Builds the pack and returns its path. built: a dict to fill with what went into it beyond the records, for its
    audit event (program() and the day the statuses were worked out on, the Generated line and the trail entry and
    check code printed on the cover), so the same pack can be built again exactly later."""
    R = rulebook.get(con)
    order = R.doc_order

    today = date.today().isoformat()
    # (title, [docs], status, missing, what SQL or the bank statement shows instead of an upload, why what SQL shows
    # doesn't count)
    sections, ours = [], {}  # ours: {a payment's place in sections: the words for its own number} (review R36)
    for p in _payments(con, entity, month):
        docs = _docs(con, "payment_id", p["id"])
        ev = evidence(con, pay=p)
        status, missing = payment_status(con, p, entity["uses_sql"], ev)
        label = status_word(p, status)
        flag = payment_flag(con, entity, p, today)
        if flag:
            label = flag["text"] if status == "planned" else f"{label}\n{flag['text']}"
        amt = f"{p['currency']} {p['amount']:,.2f}" if p["amount"] is not None else "amount not set"
        title = f"{p['description']}  ({amt})"
        ours[len(sections)] = our_no(con, p)
        sections.append((title, sorted(docs, key=lambda d: order.get(d["doc_type"], 99)), label, missing,
                         _proofs(R.required_docs(p["category"], entity["uses_sql"], p["month"], p["entity_id"]), docs, ev),
                         not_counted(con, pay=p)))
    for t in _tasks(con, entity, month):
        docs = _docs(con, "task_id", t["id"])
        ev = evidence(con, task=t)
        st = task_status(con, entity, t, ev)
        # What the records show, or still lack, worded as on the month page ('Done' is in the status column).
        why = st["why"] or ""
        if why.startswith("Done: "):
            why = why[6].upper() + why[7:]
        elif why and st["done"]:
            why = "Ticked by hand. " + why
        proofs = _proofs(json.loads(t["required_docs"]), docs, ev) + st["shown"] + ([why] if why else [])
        sections.append((t["title"], sorted(docs, key=lambda d: order.get(d["doc_type"], 99)), "Done" if st["done"] else "Not done",
                         st["missing"], proofs, not_counted(con, task=t)))
    stmts = _statement_docs(con, entity, month)
    if stmts:
        sections.append(("Bank statements", list(stmts), "", [], [], {}))

    # Read every document first, so the index page can list anything that couldn't be included, after the bank
    # statements not imported.
    parts, index_rows = [], []
    not_merged = [("Bank statements", a["label"], f"{month_label(month)} statement not imported")
                  for a in month_statements(con, entity, month) if not a["statement"]]
    for i, (title, docs, status, missing, proofs, nc) in enumerate(sections):
        for d in docs:
            pages, why = _pages(d)
            if why:
                not_merged.append((title, d["original_name"], why))
            else:
                parts.append((f"{title} - {R.doc_label(d['doc_type'])}", d, pages, title))
        index_rows.append((f"{title}\n{ours[i]}" if i in ours else title, status, missing, docs, proofs, nc))

    out = PdfWriter()
    trail = audit.status(con) if audit.present(con) else None  # the trail as it stood when this pack was built
    generated = datetime.now()
    if built is not None:
        built.update(program())
        built.update({"today": today, "generated": _generated(generated),
                      "trail_entry": trail["entries"] if trail and trail["entries"] else None,
                      "check_code": trail["check_code"] if trail and trail["entries"] else None})
    for pg in PdfReader(io.BytesIO(_cover(entity, month, index_rows, not_merged, trail, R, generated))).pages:
        out.add_page(pg)
    out.add_outline_item("Index", 0)
    first = len(out.pages)
    for pg in PdfReader(io.BytesIO(_reconciliation(con, entity, month))).pages:
        out.add_page(pg)
    out.add_outline_item("Bank reconciliation", first)
    first = len(out.pages)
    checks = {**books_checks(con, entity, month), "head": f"{entity['name']} - {month_label(month)}"}
    for pg in PdfReader(io.BytesIO(_books_pages(checks))).pages:
        out.add_page(pg)
    for i, title in enumerate(BOOKS_PAGES):
        out.add_outline_item(title, first + i)
    first = len(out.pages)
    for pg in PdfReader(io.BytesIO(_numbers_page(con, entity, month))).pages:
        out.add_page(pg)
    out.add_outline_item(NUMBERS_PAGE, first)
    for label, d, pages, owner in parts:
        first = len(out.pages)
        try:
            for pg in pages:
                out.add_page(pg)
        except Exception as ex:
            # A bank statement has no Replace, so there is nothing to tell the user to do with it.
            fix = "" if d["statement_id"] else " Open it, save it again as PDF, replace it and build the pack again."
            if d["payment_id"]:  # where it is fixed, named as its page names it (the page's Open link)
                where = {"fix": "payment", "id": d["payment_id"], "title": con.execute(
                    "SELECT description FROM payments WHERE id = ?", (d["payment_id"],)).fetchone()[0]}
            elif d["task_id"]:
                where = {"fix": "task", "id": d["task_id"], "title": owner}
            else:
                where = {"fix": "account", "id": d["account_id"] if "account_id" in d.keys() else None, "title": owner}
            raise PackError(f"'{d['original_name']}' ({label}) could not be added to the audit pack.{fix}", where) from ex
        out.add_outline_item(label, first)
    target = PACKS_DIR / entity["code"]
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now()
    fname = target / f"Audit pack {entity['code']} {month} ({stamp:%Y%m%d-%H%M}).pdf"
    if fname.exists():  # a second build in the same minute keeps the first (each is recorded in the audit trail)
        fname = target / f"Audit pack {entity['code']} {month} ({stamp:%Y%m%d-%H%M%S}).pdf"
    with open(fname, "wb") as f:
        out.write(f)
    return fname


# How each kind of thing still open is counted in a short summary, one and several.
OPEN = {"lines": ("bank line to explain", "bank lines to explain"), "payment": ("payment not complete", "payments not complete"),
        "task": ("checklist item missing documents", "checklist items missing documents"),
        "task_open": ("checklist item not done", "checklist items not done"),
        "not_in_sql": ("paid payment not recorded in SQL", "paid payments not recorded in SQL"),
        "unprintable": ("file that won't print", "files that won't print")}


def sql_to_print(con, entity, pays):
    """The SQL vouchers that stand for a document a payment must have, in place of an upload, so the pack doesn't hold
    them: {doc type: voucher numbers}. pays: [(payment, its evidence)]."""
    R = rulebook.get(con)
    nos = {}
    for p, ev in pays:
        up = {d["doc_type"] for d in _docs(con, "payment_id", p["id"])}
        for t in R.required_docs(p["category"], entity["uses_sql"], p["month"], p["entity_id"]):
            if t in R.sql_only and t in ev and t not in up:
                nos.setdefault(t, set()).update(ev[t]["ref"].split(", "))  # the voucher numbers linked (db.evidence)
    return nos


def to_print(nos, R=None):
    R = R or rulebook.FROZEN
    """The SQL vouchers to print (sql_to_print), per type as up to 3 runs (PV2601-001 to PV2601-007, PV2601-017 and
    PV2602-004 to PV2602-006), or counted from the first to the last (23 payment vouchers, PV2601-001 to PV2602-019)."""
    out = []
    for t, found in sorted(nos.items(), key=lambda kv: min(kv[1])):
        runs = _runs(found)
        out += runs if len(runs) <= 3 else [f"{len(found)} {R.doc_counted.get(t, (t, t))[1]} ({min(found)} to {max(found)})"]
    return _listed(out) if out else ""


def _runs(nos):
    """Voucher numbers as the runs to print: PV2601-001 to PV2601-007, PV2601-017, PV2602-004 to PV2602-006."""
    runs = []
    for no in sorted(set(nos)):
        head, _, n = no.rpartition("-")
        last = runs[-1][-1] if runs else None
        if last and n.isdigit() and last[0] == head and last[1].isdigit() and int(n) == int(last[1]) + 1:
            runs[-1].append((head, n, no))
        else:
            runs.append([(head, n, no)])
    return [x for r in runs for x in ([f"{r[0][2]} to {r[-1][2]}"] if len(r) > 2 else [no for *_, no in r])]


def readiness(con, entity, month, cached=False):
    """What still stands between a month and a clean printed pack ("Before you print"), worked out here for the Audit
    page, the warning before a month is marked as filed and its line in the activity log (and, with cached, for Next
    up, which leaves out re-reading a file whose size and time on disk haven't changed). In this order: each account
    whose statement for the month isn't imported; lines left to explain on the month's statements; each payment not
    complete, with what it lacks (not paid yet: why, in its status words; paid: the documents neither uploaded nor shown
    by SQL or the bank); each checklist item the pack covers with its own documents missing, then each other one not
    done (filing a month stops counting it); for a company kept in SQL, payments paid but not recorded there; and each
    file the pack can't print (not a PDF or image, a password, missing or changed).
    Returns {items: [{kind, title, detail, fix: where it is fixed (payment, task, account or sql), id}], summary: the
    same counted in short lines, ready: nothing listed, pack: the latest pack built {name, when, changed} or None,
    pack_open: no pack built or one out of date, in words (None when it is up to date), still_open: the summary and
    pack_open, which marking the month as filed warns of and logs, to_print: the SQL vouchers the pack doesn't hold,
    to print from SQL (to_print), or an empty string, documents: how many document files a pack built now would hold}."""
    R = rulebook.get(con)
    today = date.today().isoformat()
    items = []

    def add(kind, title, detail, fix, ident=None):
        items.append({"kind": kind, "title": title, "detail": detail, "fix": fix, "id": ident})

    mon = month_label(month)
    accts = month_statements(con, entity, month)
    for a in accts:
        if not a["statement"]:
            add("statement", a["label"], f"{mon} statement not imported yet", "account", a["id"])
    for a in accts:
        if a["to_explain"]:
            n = a["to_explain"]
            add("lines", a["label"], f"{n} line{'s' if n > 1 else ''} to explain on the {mon} statement", "account", a["id"])
    pays = _payments(con, entity, month)
    evs = {p["id"]: evidence(con, pay=p) for p in pays}
    for p in pays:
        status, missing = payment_status(con, p, entity["uses_sql"], evs[p["id"]])
        if status == "complete":
            continue
        what = []
        if status == "planned":
            what.append((payment_flag(con, entity, p, today) or {"text": status_word(p, status)})["text"])
        elif status == "part_paid":
            what.append(f"Part paid: {money(linked_total(con, p), p['currency'])} of {money(p['amount'], p['currency'])}")
        if missing and status != "planned":  # not paid yet says it all
            nc = not_counted(con, pay=p)
            what.append("Missing " + _listed(R.short_doc(m) + (f" ({nc[m]['why']})" if m in nc else "") for m in missing))
        add("payment", p["description"], ". ".join(what), "payment", p["id"])
    tasks = _tasks(con, entity, month)
    sts = [task_status(con, entity, t) for t in tasks]
    for t, st in zip(tasks, sts):
        if st["missing"]:
            add("task", t["title"], "Missing " + _listed(map(R.short_doc, st["missing"])), "task", t["id"])
    for t, st in zip(tasks, sts):
        if not st["done"] and not st["missing"]:
            add("task_open", t["title"], f"{st['why'] or 'Not ticked yet'}, due {short_day(t['due_date'])}", "task", t["id"])
    for p in pays:
        if not_in_sql(entity, p):
            add("not_in_sql", p["description"], f"Paid {short_day(p['paid_date'])}, not recorded in SQL yet", "sql")
    why_not = _unprintable if cached else (lambda d: _pages(d)[1])
    owners = [(p["description"], "payment", p["id"], _docs(con, "payment_id", p["id"])) for p in pays]
    owners += [(t["title"], "task", t["id"], _docs(con, "task_id", t["id"])) for t in tasks]
    owners += [("Bank statements", "account", d["account_id"], [d]) for d in _statement_docs(con, entity, month)]
    for title, fix, ident, docs in owners:
        for d in docs:
            why = why_not(d)
            if why:
                add("unprintable", d["original_name"], f"On {title}: {why}", fix, ident)

    absent = [x["title"] for x in items if x["kind"] == "statement"]
    summary = [f"{_listed(absent)} statement{'s' if len(absent) > 1 else ''} not imported"] if absent else []
    receipts = {p["id"] for p in pays if p["direction"] == "in"}  # money in is counted apart from payments out
    for kind, (one, many) in OPEN.items():
        if kind == "lines":
            n = sum(a["to_explain"] for a in accts)
        elif kind == "payment":
            n = sum(x["kind"] == kind and x["id"] not in receipts for x in items)
        else:
            n = sum(x["kind"] == kind for x in items)
        if n:
            summary.append(f"{n} {one if n == 1 else many}")
        k = kind == "payment" and sum(x["kind"] == kind and x["id"] in receipts for x in items)
        if k:
            summary.append(f"{k} receipt{'s' if k > 1 else ''} not complete")
    pack = latest_pack(con, entity, month)
    n = pack and pack["changed"]
    pack_open = ("No audit pack built yet" if not pack else
                 f"Pack out of date: {n} document{'s' if n > 1 else ''} added or removed since {pack['when']}" if n else None)
    return {"items": items, "summary": summary, "ready": not items,
            "documents": sum(len(docs) for *_, docs in owners),  # the document files a pack built now would hold
            "pack": pack and {"name": pack["path"].name, "when": pack["when"], "changed": n},
            "pack_open": pack_open, "still_open": summary + ([pack_open] if pack_open else []),
            "to_print": to_print(sql_to_print(con, entity, [(p, evs[p["id"]]) for p in pays]), R)}


def reconciliation(con, entity, month):
    """Each account of the company with what its statement for the month shows, for the bank reconciliation pages and the
    Excel report: [{label, currency, statement: the statements row or None, lines: its lines, sum (the lines added up),
    difference (opening + lines - closing), balanced, matched (lines linked to a payment), to_explain (lines left),
    no_docs (lines marked as needing no documents), recon (the month's reconciliation: recon.month_summary), no_line: paid payments on the account with no bank line anywhere that were
    paid in the statement's month (whatever their payroll month) or belong to the month's payroll (paid in another month)}]. A payment with no account of its own counts for the only account in its currency."""
    all_accts = con.execute("SELECT * FROM accounts WHERE entity_id = ?", (entity["id"],)).fetchall()
    # a stopped account counts only in a month it has a statement for (as db.month_statements has it)
    accts = con.execute("""SELECT * FROM accounts WHERE entity_id = ? AND (active = 1 OR id IN (SELECT account_id FROM statements
                           WHERE month = ?)) ORDER BY id""", (entity["id"], month)).fetchall()
    pays = con.execute(
        f"""SELECT * FROM payments WHERE entity_id = ? AND paid_date IS NOT NULL AND paid_date <> ''
           AND (substr(paid_date, 1, 7) = ? OR month = ?) AND NOT EXISTS
           (SELECT 1 FROM {db.line_links(con)} l WHERE l.payment_id = payments.id) ORDER BY paid_date, id""",
        (entity["id"], month, month)).fetchall()
    out = []
    for a in accts:
        st = con.execute("SELECT * FROM statements WHERE account_id = ? AND month = ?", (a["id"], month)).fetchone()
        lines = con.execute("SELECT * FROM statement_lines WHERE statement_id = ? ORDER BY line_no", (st["id"],)).fetchall() if st else []
        total = round(sum(l["amount"] for l in lines), 2)
        diff = round(st["opening"] + total - st["closing"], 2) if st and st["opening"] is not None and st["closing"] is not None else None
        same = [x for x in all_accts if x["currency"] == a["currency"]]  # all accounts, as recon.movements counts them
        no_line = [p for p in pays if p["account_id"] == a["id"] or (p["account_id"] is None and p["currency"] == a["currency"] and len(same) == 1)]
        out.append({"label": a["label"], "currency": a["currency"], "statement": st, "lines": lines, "sum": total, "difference": diff,
                    "balanced": diff is not None and abs(diff) <= 0.01,
                    "matched": [l for l in lines if l["payment_id"]],
                    "to_explain": [l for l in lines if l["status"] == "unmatched" and not l["payment_id"]],
                    "no_docs": [l for l in lines if l["status"] == "no_docs" and not l["payment_id"]], "no_line": no_line,
                    "recon": recon.month_summary(con, entity, a, month)})
    return out


def _no_line_note(p, month):
    """Why a paid payment with no bank line is listed on the month's page."""
    paid = p["paid_date"][:7]
    if paid != month:  # a payment of this month paid in another month: its statement is the one to check
        return f"{month_label(p['month'])} payment paid in {month_label(paid)}, check that statement"
    base = "paid per SQL, not on the statement" if p["sql_ref"] else "not on the statement"
    return base if p["month"] == month else f"{month_label(p['month'])} payment, {base}"


def _reconciled(r, say, table, heading, cur):
    """The reconciliation of one account: whether it is signed off, book against bank, and the two lists that explain a
    difference between them."""
    heading("Reconciled with the books")
    if r["status"] == "reconciled":
        how = "before tracking began" + (f" ({r['reconciled_note']})" if r["reconciled_note"] else "")             if r["reconciled_how"] == "before tracking" else "after checking every line"
        say(f"Reconciled on {day_label(r['reconciled_at'][:10])}, {how}" + (f", prepared by {r['prepared_by']} (declared, not verified)"
                                                                              if r.get("prepared_by") else "") + ". The month is locked.")
    if r.get("locked"):
        # The signed statement: its code, the note the app wrote at sign-off as the month stood, and the free note.
        say(f"Reconciliation statement {r['statement_code']}" + (
            f"; the signed copy is filed on the checklist item {r['recon_task']['title']}: "
            + ", ".join(d["original_name"] for d in r["recon_task"]["documents"]) + "."
            if r.get("recon_task") and r["recon_task"]["documents"] else f"; no signed copy of {r['statement_code']} is filed yet."))
        if r.get("sign_note"):
            heading("Sign-off note")
            for line in r["sign_note"]:
                say(line)
            say(f"Note: {r['free_note']}." if r.get("free_note") and r.get("reconciled_how") != "before tracking" else "Note: none.")
    for x in r.get("reopens") or []:
        say(f"Reopened on {day_label(x['at'][:10])}: {x['reason']} (it was marked reconciled on {day_label(x['was_at'][:10]) if x['was_at'] else 'an earlier day'}).")
    if r["status"] == "reconciled":
        ch = r.get("book_changed")
        if ch:
            o, n = ch["old"], ch["new"]
            say(f"{ch['text']}. Signed off with in {money(o['in'], cur)}, out {money(o['out'], cur)}, closing {money(o['closing'], cur)}; "
                f"counting SQL's receipts and payments by their lines on the bank account it is now in {money(n['in'], cur)}, "
                f"out {money(n['out'], cur)}, closing {money(n['closing'], cur)}."
                + ("" if r.get("can_reconfirm") else " The new book closing doesn't agree with the bank, so the month needs reviewing again."))
    else:
        say(f"Not reconciled yet ({r['status_text'].lower()}). " + ("; ".join(r["why_not"]).capitalize() + "." if r["why_not"] else ""))
    b = r["book"]
    if b["state"] == "ok":
        say(f"Book closing {money(b['closing'], cur)} (opening {money(b['opening'], cur)}, in {money(b['in'], cur)}, out {money(b['out'], cur)}). "
            f"Bank closing {money(r['bank_closing'], cur) if r['bank_closing'] is not None else 'not on statement'}. "
            + (f"Difference {money(r['difference'], cur)}." if r["difference"] is not None else ""))
    else:
        say(f"Book closing: {b['note']}. Bank closing {money(r['bank_closing'], cur) if r['bank_closing'] is not None else 'not on statement'}.")
    if r["left_out"]["journals"] or r["left_out"]["invoices"]:
        j, i = r["left_out"]["journals"], r["left_out"]["invoices"]
        say(f"Not counted as bank movements: {j} journal{'s' if j != 1 else ''} and {i} customer invoice{'s' if i != 1 else ''} (customer refunds included) in the SQL listing (a journal's lines pasted on the SQL page count one that moves the bank).")
    if r["left_out"].get("unknown"):
        u = r["left_out"]["unknown"]
        say(f"Not counted: {u} cash book entr{'ies' if u != 1 else 'y'} with no money in or out shown, so the books may differ by that amount.")
    head = ("Date", "Description", "Amount", "Why")
    if r["books_only"]:
        table(f"In the books, not on this statement ({len(r['books_only'])})", head,
              [(x["date"], (x["ref"] + " " if x["ref"] else "") + x["description"], f"{x['amount']:,.2f}", x["why"]) for x in r["books_only"]])
    else:
        say("Nothing in the books is missing from this statement.")
    if r["bank_only"]:
        table(f"On the statement, not in the books ({len(r['bank_only'])})", head,
              [(x["date"], x["description"], f"{x['amount']:,.2f}", x["why"]) for x in r["bank_only"]])
    else:
        say("Every line on this statement is in the books.")
    if r["differ"]:
        table(f"Matched, but the amounts differ ({len(r['differ'])})", ("Payment", "Description", "Bank minus books", "Books / bank"),
              [(x["ref"] or "", x["description"], f"{x['amount']:,.2f}", f"{x['book']:,.2f} / {x['bank']:,.2f}") for x in r["differ"]])
    rc = r["reconciliation"]
    if rc and abs(rc["other"]) > 0.005:
        say(f"Not explained by the lists: {money(rc['other'], cur)}.")


def _reconciliation(con, entity, month):
    """The bank reconciliation pages: one section per account of the company for the month."""
    pdf = FPDF(unit="mm", format="A4")
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 8, _latin(f"{entity['name']} - Bank reconciliation {month_label(month)}"), new_x="LMARGIN", new_y="NEXT")
    cols = (22, 100, 30, 38)

    def heading(text):
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, _latin(text), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9)

    def say(text):
        pdf.multi_cell(0, LINE, _latin(text), new_x="LMARGIN", new_y="NEXT")

    def table(title, head, rows):
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(0, 6, _latin(title), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "B", 8.5)
        for w, t in zip(cols, head):
            pdf.cell(w, 5, t, border="B")
        pdf.ln(5)
        pdf.set_font("Helvetica", "", 8.5)
        for r in rows:
            cells = [_latin(str(s)) for s in r]
            h = max(LINE, *(pdf.multi_cell(w, LINE, s, dry_run=True, output="HEIGHT") for w, s in zip(cols, cells)))
            if pdf.will_page_break(h):
                pdf.add_page()
            x, y = pdf.l_margin, pdf.get_y()
            for i, (w, s) in enumerate(zip(cols, cells)):
                pdf.set_xy(x, y)
                pdf.multi_cell(w, LINE, s, align="R" if i == 2 else "L")
                x += w
            pdf.set_y(y + h)
        pdf.ln(2)
        pdf.set_font("Helvetica", "", 9)

    for a in reconciliation(con, entity, month):
        cur, st = a["currency"], a["statement"]
        heading(a["label"] if a["label"].endswith(")") else f"{a['label']} ({cur})")
        if not st:
            say(f"The {month_label(month)} statement is not imported.")
            continue
        n = lambda v: "not on statement" if v is None else money(v, cur)
        say(f"Opening balance {n(st['opening'])}. Closing balance {n(st['closing'])}. "
            f"Total debits {n(st['total_debits'])}. Total credits {n(st['total_credits'])}. {len(a['lines'])} lines.")
        if a["difference"] is None:
            say("Check: the statement has no opening or closing balance to check against.")
        else:
            say(f"Check: opening {money(st['opening'], cur)} + lines {money(a['sum'], cur)} = {money(st['opening'] + a['sum'], cur)}; "
                f"closing {money(st['closing'], cur)}. " + ("The balances add up." if a["balanced"]
                                                              else f"THE BALANCES DO NOT ADD UP (difference {money(a['difference'], cur)})."))
        m = a["matched"]
        say(f"Lines matched to a payment: {len(m)}. Money out {money(-sum(l['amount'] for l in m if l['amount'] < 0), cur)}, "
            f"money in {money(sum(l['amount'] for l in m if l['amount'] > 0), cur)}.")
        _reconciled(a["recon"], say, table, heading, cur)
        if a["no_docs"]:
            say(f"Lines marked as needing no documents: {len(a['no_docs'])}, total {money(sum(l['amount'] for l in a['no_docs']), cur)}.")
        if a["to_explain"]:
            table(f"Lines still to explain ({len(a['to_explain'])}, total {money(sum(l['amount'] for l in a['to_explain']), cur)})",
                  ("Date", "Description", "Amount", "Note"),
                  [(l["txn_date"], l["description"], f"{l['amount']:,.2f}", l["note"] or "") for l in a["to_explain"]])
        else:
            say("No lines left to explain.")
        if a["no_line"]:
            table(f"Paid with no bank line ({len(a['no_line'])})", ("Paid", "Payment", "Amount", "Note"),
                  [(p["paid_date"], p["description"], "" if p["amount"] is None else f"{p['amount']:,.2f}",
                    _no_line_note(p, month)) for p in a["no_line"]])
        else:
            say("Every payment paid in the month on this account has a bank line.")
    return bytes(pdf.output())


BOOKS_PAGES = ("SQL books check", "Statutory payables check", "Trial balance against SQL")


def books_checks(con, entity, month):
    """What the pack's three books pages say for a month, worked out as the app shows them: the SQL books checklist
    item (sqlbooks.month_check), the statutory payables check for the payroll month (statutory.report), and whether
    the trial balance here agrees with SQL's own, taken as the SQL books item takes it (the stored trial balance of
    SQL's nearest on or after the month's last day). Reads only. Records from before the books or the statutory check
    were added say the same as records with nothing fetched. Returns {sql_books: {state ('done', 'not_done',
    'not_checked'), text}, statutory: {summary, lines}, trial_balance: {outcome, text, source, differences, stale}}, stale
    being True when a GL Journal of Transaction read after SQL's trial balance changed documents in its dates, as the
    Books page shows it ("possibly out of date")."""
    from . import books, ledger, sqlbooks, statutory
    first, last = sqlbooks._span(month)
    ok, why = sqlbooks.month_check(con, entity, month)
    if ok:
        why = why[6:] if why.startswith("Done: ") else why
        sb = {"state": "done", "text": why[0].upper() + why[1:] + "."}
    elif ok is False:
        sb = {"state": "not_done", "text": why}
    else:
        sb = {"state": "not_checked", "text": why or (f"{month_label(month)} is before the first month tracked in this app, "
                                                       "so SQL's books are not checked for it.")}
    if not entity["uses_sql"]:  # the pages name the company's kind as every screen does (AuditPackBooks.dc.html)
        sb["text"] = "This company's books are Kept here, not in SQL Account, so nothing here can show this done: tick it by hand."

    none = "No statutory accounts are confirmed for this company yet, so nothing is checked."
    st = {"summary": none, "lines": []}
    if statutory.ready(con):
        rep = statutory.report(con, entity["id"], month, month)
        st["summary"] = rep["summary"]
        for a in rep["accounts"]:
            for x in a["months"]:
                if x["month"] == month:
                    st["lines"].append(f"{a['label']} ({a['payable_code']}): {x['text']}")
            st["lines"] += a["notes"]
        st["lines"] += [x["text"] for x in rep.get("postings") or [] if x["month"] == month]

    if not entity["uses_sql"]:
        tb = {"outcome": "skipped", "source": None, "differences": [],
              "text": "This company's books are Kept here, not in SQL Account, so there is no SQL trial balance to check against."}
    else:
        near = sqlbooks.nearest_tb(con, entity["id"], last) if ledger.ready(con) else None
        if near is None:
            tb = {"outcome": "skipped", "source": None, "differences": [],
                  "text": f"No trial balance of SQL's as at {day_label(last)} or later is kept, so the books here can't be "
                          f"checked against SQL's. Fetch SQL's Trial Balance as at {day_label(last)}."}
        else:
            res = books.check_against_sql(con, entity["id"], near["period_from"], near["period_to"])
            tb = {"outcome": res["outcome"], "text": res["text"], "differences": [d["text"] for d in res["differences"]],
                  "stale": bool(res.get("stale")),
                  "source": f"SQL's trial balance {near['file_name'] or ''}".rstrip() + (
                      f", {day_label(near['period_from'])} to {day_label(near['period_to'])}" if near["period_from"]
                      else f", as at {day_label(near['period_to'])}")}
    return {"sql_books": sb, "statutory": st, "trial_balance": tb}


def _books_pages(chk):
    """The three books pages (books_checks), one short page each."""
    pdf = FPDF(unit="mm", format="A4")
    pdf.set_auto_page_break(True, 15)

    def page(title, lines):
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 15)
        pdf.multi_cell(0, 8, _latin(title), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
        pdf.set_font("Helvetica", "", 9)
        for text in lines:
            if text:
                pdf.multi_cell(0, LINE, _latin(text), new_x="LMARGIN", new_y="NEXT")
                pdf.ln(1.5)

    head = chk["head"]
    sb, st, tb = chk["sql_books"], chk["statutory"], chk["trial_balance"]
    words = {"done": "Done", "not_done": "Not done", "not_checked": "Not checked here"}
    page(f"{head} - {BOOKS_PAGES[0]}", [f"{words[sb['state']]}.", sb["text"],
                                         "Whether SQL Account's books for the month agree with the mirror kept here: SQL's journal "
                                         "covers the month, its documents agree with the listings, and SQL's trial balance agrees "
                                         "with the books here. SQL Account stays the books; nothing here changes them."])
    page(f"{head} - {BOOKS_PAGES[1]}", [st["summary"], *(f"- {x}" for x in st["lines"])])
    agree = {"ok": "Agrees with SQL's trial balance.", "warn": "Differs from SQL's trial balance.", "skipped": "Not checked."}
    first = ("Possibly out of date: SQL's trial balance was read before a later GL Journal of Transaction."
             if tb.get("stale") else agree[tb["outcome"]])
    page(f"{head} - {BOOKS_PAGES[2]}", [first, tb["source"] and f"Compared with {tb['source']}.", tb["text"],
                                         *(f"- {x}" for x in tb["differences"])])
    return bytes(pdf.output())


NUMBERS_PAGE = "Our voucher numbers"


def our_no(con, p):
    """The words for a payment's own number on its row of the pack's index (review R36): "Our no. PV2612-004", or
    "Our no.: no number" (a company kept here, or a payment from before numbers were given)."""
    no = vouchers.number_of(con, p["id"])
    return f"Our no. {no}" if no else "Our no.: no number"


def numbers_lines(con, entity, month):
    """The pack's page of our own numbers (review R36): every number with a voucher date in the month, in order (PV, then
    OR), the cancelled ones marked cancelled with when, why and what the payment was, so a gap in the count is explained."""
    out = []
    for v in vouchers.month_numbers(con, entity["id"], month):
        gone = bool(v["cancelled_at"])
        desc = v["was_description"] if gone else v["description"]
        amount, cur = (v["was_amount"], v["was_currency"]) if gone else (v["amount"], v["currency"])
        what = f"{desc or 'no description'}, " + (money(amount, cur or "MYR") if amount is not None else "amount not set")
        when = day_label(v["voucher_date"]) if v["voucher_date"] else "no date"
        if gone:
            out.append(f"{v['voucher_no']}  {when}  Cancelled on {day_label(v['cancelled_at'][:10])}: {v['cancel_reason'] or 'no reason kept'}"
                       f" (was {what})")
        else:
            out.append(f"{v['voucher_no']}  {when}  {what}" + (f" (a payment of {month_label(v['pay_month'])})"
                                                                if v["pay_month"] and v["pay_month"] != month else ""))
    return out


def _numbers_page(con, entity, month):
    """The page listing the month's own numbers (numbers_lines)."""
    pdf = FPDF(unit="mm", format="A4")
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.multi_cell(0, 8, _latin(f"{entity['name']} - {month_label(month)} - {NUMBERS_PAGE}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 9)
    lines = numbers_lines(con, entity, month)
    head = (f"Every number of ours with a voucher date in {month_label(month)}, in order: PV for money paid out, OR for money "
            "received. A cancelled number stays cancelled and is never given again, so it explains a gap in the count. "
            "Each payment's row in the index gives its own number.")
    if not lines:
        head = (f"No number of ours has a voucher date in {month_label(month)}."
                + ("" if entity["uses_sql"] else " This company's books are Kept here, not in SQL Account: its payments get no "
                   "number of ours."))
    for text in (head, *lines):
        pdf.multi_cell(0, LINE, _latin(text), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1.5)
    return bytes(pdf.output())


def _proofs(required, docs, ev):
    """What stands for the documents required but not uploaded (from db.evidence), e.g. PV2601-020 (print from SQL)."""
    have = {d["doc_type"] for d in docs}
    return [ev[t]["text"] for t in required if t in ev and t not in have]


def _index_head(pdf):
    pdf.set_font("Helvetica", "B", 9)
    for w, text in zip(COLS, ("Transaction / task", "Status", "Documents")):
        pdf.cell(w, 6, text, border="B")
    pdf.ln(6)
    pdf.set_font("Helvetica", "", 8.5)


def _generated(when):
    """The time printed on the cover, to the minute."""
    return f"{when:%d %b %Y %H:%M}"


def _cover(entity, month, rows, not_merged, trail=None, R=None, generated=None):
    R = R or rulebook.FROZEN
    pdf = FPDF(unit="mm", format="A4")
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 8, _latin(f"{entity['name']} - Audit pack {month_label(month)}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 6, _latin(f"Generated {_generated(generated or datetime.now())}. Documents follow in the order below."), new_x="LMARGIN", new_y="NEXT")
    if trail and trail["entries"]:
        # Ties the printed pack to the audit trail as it stood: the check code is the start of the last entry's
        # fingerprint, so a trail rebuilt later no longer matches what was printed.
        pdf.cell(0, 5, _latin(f"Audit trail entry {trail['entries']} · check code {trail['check_code']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    _index_head(pdf)
    short = lambda t: R.doc_label(t).split(" (")[0].split(" /")[0]
    for title, label, missing, docs, proofs, nc in rows:
        doc_txt = "; ".join(filter(None, [", ".join(short(d["doc_type"]) for d in docs), *proofs]))
        if missing:
            doc_txt = (doc_txt + ". " if doc_txt else "") + "MISSING: " + ", ".join(
                short(m) + (f" ({nc[m]['why']})" if m in nc else "") for m in missing)
        cells = [_latin(s) for s in (title, label, doc_txt)]
        # Measure the whole row first, so a row that doesn't fit starts the next page instead of breaking inside a cell.
        h = max(LINE, *(pdf.multi_cell(w, LINE, s, dry_run=True, output="HEIGHT") for w, s in zip(COLS, cells)))
        if pdf.will_page_break(h):
            pdf.add_page()
            _index_head(pdf)
        x, y = pdf.l_margin, pdf.get_y()
        for w, s in zip(COLS, cells):
            pdf.set_xy(x, y)
            pdf.multi_cell(w, LINE, s)
            x += w
        pdf.set_y(y + h + 1)
    if not_merged:
        pdf.ln(4)
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(0, 6, "Not included in this PDF - print or check separately", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 8.5)
        for title, name, why in not_merged:
            pdf.multi_cell(0, LINE, _latin(f"- {title}: {name} ({why})"), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
