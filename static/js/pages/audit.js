"use strict";
/* ---------------- Audit pack (slice 9b: design/canvas/AuditPack.dc.html, AuditPackBooks.dc.html) ----------------
   One PDF per company and month. Before you print lists what the month still needs, as the server works it out, grouped as
   the board groups it; each line opens the screen that fixes it. The build card says whether a pack is built and up to date,
   builds it (the server builds it in one go, so the progress line names the documents being added and doesn't count them),
   and keeps what the last build said (it stays until the next build of that company and month). Printed and filed? marks the
   month as filed; then a Next step offers an encrypted backup until a backup has been made since. The books pages panel says
   what the pack's three books pages would say if it were built now. Check this pack: pages/packcheck.js. */

// Each kind of line Before you print lists: its group, glyph, tone and what its link does. Both bank kinds are one group.
const AP_KIND = {
  statement: ["Bank statements", "bank", "warn", "Import"], lines: ["Bank statements", "inbox", "warn", "Explain lines"],
  payment: ["Payments not complete", "payment", "warn", "Open payment"], task: ["Checklist documents missing", "checklist", "warn", "Open checklist"],
  task_open: ["Checklist items not done", "checklist", "mute", "Open checklist"], not_in_sql: ["Paid, not recorded in SQL", "database", "warn", "Open SQL import"],
  unprintable: ["Files that won't print", "printer", "bad", "Replace file"],
};
// What the page keeps for each company and month while the app is open: the last build's result (it stays until the next
// build), a build going on, Not yet pressed, the filed month's list opened, the books panel opened, and how many document
// files a pack would hold (the progress line).
const AP = { by: Object.create(null) };
const apKey = (e = state.entity, m = state.month) => `${e}:${m}`;
const apMine = (k = apKey()) => AP.by[k] || (AP.by[k] = { res: null, busy: null, notYet: false, listOpen: false, booksOpen: false, docs: 0 });
// plural(n, one, many): pages/setup-paste.js

async function viewAudit(main) { return pageDraw("main", page => auditDraw(page, main)); }
async function auditDraw(page, main) {
  const me = apMine();
  const r = await page.read(api(`/api/audit-readiness?entity_id=${state.entity}&month=${state.month}`));
  if (!r.set_up && !r.payments) { main.innerHTML = apHead(r) + notSetUp(r.entity, r.month, r.payments); return; }
  const q = `entity_id=${state.entity}&month=${state.month}`;
  const [read, books] = await page.read(Promise.all([api(`/api/audit-packs?entity=${state.entity}&month=${state.month}`),
    me.booksOpen ? api(`/api/audit-pack/books?${q}`).catch(e => ({ error: e.message })) : null]));
  const packs = Array.isArray(read) ? read : [];
  me.docs = r.documents ?? 0;
  main.innerHTML = `<div class="ap">${apHead(r)}${r.set_up ? "" : notSetUp(r.entity, r.month, r.payments)}${apFiled(r)}
    ${desktopNote("The audit pack", "Before you print and the build are best done on a computer: the pack is a PDF to print and file.")}
    <div class="ap-cols"><section class="card ap-ready" aria-labelledby="ap-bp-title">${apReady(r, me)}</section>
      <div class="ap-side"><section class="card ap-build" aria-labelledby="ap-build-title">${apBuild(r, me, packs)}</section>
        ${apAsk(r, me)}
        <section class="card ap-packs" id="ap-packs" aria-labelledby="ap-packs-title"><div class="ap-sec-head"><h2 id="ap-packs-title">Recent packs</h2>
          <span class="note">Built for ${esc(r.entity.code)} · ${esc(r.label)}, newest first</span></div>
          ${packs.length ? `<ul class="ap-list">${packs.map(packRow).join("")}</ul>` : `<div class="ap-none">${icon("document")}None built for ${esc(r.label)} yet.</div>`}</section>
        <section class="card ap-books" aria-labelledby="ap-books-title">${apBooks(me, books)}</section></div></div></div>`;
}

function apHead(r) {
  const chip = r.closed_at ? `<span class="pill ok">${icon("verified")}Filed ${esc(shortDate(r.closed_at))}</span>` : "";
  return `<div class="pg-head ap-head"><div class="pg-words">${r.set_up ? `<span class="eyebrow">One PDF per company and month</span>` : ""}
    <div class="ap-title"><h1 id="pg-h1" tabindex="-1">Audit pack · ${esc(r.entity.code)} · ${esc(r.label)}</h1>${chip}</div>
    ${r.set_up ? `<p class="note">One PDF with an index page, the bank reconciliation and three pages on the books (Books pages in the PDF, below), then every payment's documents in filing order (PV, approval, invoice, bank receipt, e-Invoice), then checklist documents and the bank statement. Print it once and file it.</p>` : ""}</div></div>`;
}

// A filed month: when, Reopen, and the Next step (an encrypted backup) until a backup has been made since it was filed. Any backup
// counts (as on the Backup page and in Next up); when every backup since is on this PC only, the banner says so.
function apFiled(r) {
  if (!r.closed_at) return "";
  const month = monthName(r.month).split(" ")[0];
  const since = r.backup_after_filed && !r.backup_after_filed_encrypted ? " Backed up since, on this PC only (not encrypted)." : "";
  return `<div class="banner ok ap-filed">${icon("verified")}<div><h2 id="ap-filed-title" tabindex="-1">Filed ${esc(shortDate(r.closed_at))}</h2>
      <span>This month is marked as filed, so nothing in it counts as to do on the Overview.${since}</span></div>
      <button class="ghost small" type="button" data-reopen-month="1">Reopen</button></div>
    ${r.backup_after_filed ? "" : `<section class="card ap-next" aria-labelledby="ap-next-title"><span class="plate brand">${icon("lock")}</span>
      <div class="ap-next-words"><span class="ap-kicker">Next step</span><h2 id="ap-next-title">Make an encrypted backup</h2>
        <span class="note">${esc(month)} is filed. Back up its records and documents now; the backup password is typed each time.</span></div>
      <button class="btn" type="button" data-next-backup="1">${icon("vault")}Go to Backup</button></section>`}`;
}

// Before you print: the lines still open, grouped; a filed month folds them away under one line.
function apReady(r, me) {
  const n = r.items.length, left = n ? `${plural(n, "line")} still open` : "Everything is clear";
  const head = r.closed_at
    ? `<h2 id="ap-bp-title" class="ap-fold-h"><button type="button" class="ap-fold" data-ap-list="1" aria-expanded="${me.listOpen}" aria-controls="ap-list">${icon("chevronRight", "ap-chev")}<span><span class="ap-fold-t">Before you print</span>
        <span class="note">Closed with the month. ${n ? `${plural(n, "line")} ${n === 1 ? "is" : "are"} still open now.` : "Everything is clear."}</span></span></button></h2>`
    : `<div class="ap-sec-head row spread"><h2 id="ap-bp-title">Before you print</h2><span class="note" role="status">${esc(left)}</span></div>`;
  if (r.closed_at && !me.listOpen) return head + `<div id="ap-list" hidden></div>`;
  const ready = `<div class="ap-ready-box">${icon("verified")}<div><b>Ready to print</b><span class="note">Every bank statement is imported and explained, every payment and checklist item is done with its documents, and every file will print.</span></div></div>`;
  const groups = [];
  for (const x of r.items) {
    const [label] = AP_KIND[x.kind] || [x.kind];
    let g = groups.find(y => y.label === label);
    if (!g) groups.push(g = { label, rows: [] });
    g.rows.push(x);
  }
  const row = x => {
    const [, glyph, tone, act] = AP_KIND[x.kind] || ["", "alert", "warn", "Open"];
    return `<li><button type="button" class="ap-row" data-fix="${esc(x.fix)}" data-id="${esc(x.id ?? "")}"><span class="ap-tile ${tone}">${icon(glyph)}</span>
      <span class="ap-row-words"><b>${esc(x.title)}</b><span class="note">${esc(x.detail)}</span></span><span class="ap-act">${esc(act)}${icon("chevronRight")}</span></button></li>`;
  };
  const open = `<div class="ap-open"><ul class="ap-pills" aria-label="Still open">${r.summary.map(s => `<li class="pill warn">${esc(s)}</li>`).join("")}</ul>
      <span class="note">Click a line to fix it. You can still build the pack: what is missing is listed on its index page.</span></div>
    ${groups.map((g, i) => `<div class="ap-group"><h3 id="ap-g${i}">${esc(g.label)}<span class="ap-count">${g.rows.length}</span></h3>
      <ul class="ap-list" aria-labelledby="ap-g${i}">${g.rows.map(row).join("")}</ul></div>`).join("")}`;
  return `${head}<div id="ap-list">${r.ready ? ready : open}</div>`;
}

// Build the pack: whether one is built and up to date, the payslips switch (no payroll is run in this app yet), what SQL
// prints instead, the build and its progress, the Excel report and the auditor package, and the last build's result.
function apBuild(r, me, packs) {
  const status = !r.pack ? `<span class="ap-status">${icon("clock")}No audit pack built yet</span>`
    : r.pack.changed ? `<div class="ap-stale"><span class="pill warn">${icon("alert")}${esc(r.pack_open)}</span><span>Build it again before you print.</span></div>`
    : `<span class="ap-status ok">${icon("check")}The pack built ${esc(r.pack.when)} is up to date.</span>`;
  const busy = me.busy;
  return `<div class="ap-build-head"><span class="plate brand">${icon("pack")}</span><div><h2 id="ap-build-title">Build the pack</h2>
      <span class="note">Payments, approvals, documents, statements and the checklist, in filing order</span></div></div>
    <div role="status">${status}</div>
    <div class="ap-switch-box"><label class="switch is-off"><input type="checkbox" role="switch" id="apSlips" disabled aria-describedby="apSlipsNote"><span class="sw-track" aria-hidden="true"></span><span class="sw-label">Include payslips</span><b class="sw-word">Not used</b></label>
      <span class="note" id="apSlipsNote">No payroll is run in this app yet, so there are no payslips to include.</span></div>
    ${r.to_print ? `<div class="ap-print">${icon("printer")}<span><b>Not in the PDF:</b> print ${esc(r.to_print)} from SQL.</span></div>` : ""}
    <button class="btn ap-go" id="buildPack" type="button"${busy ? ` disabled aria-busy="${busy === "pack"}"` : ""}>${busy === "pack" ? `<span class="spin" aria-hidden="true"></span>Building…` : `${icon("printer")}Build audit pack PDF`}</button>
    <div id="apProg" class="ap-prog"${busy ? "" : " hidden"}>${busy ? apProgress(busy, me.docs) : ""}</div>
    <div class="row tight"><a class="ghost" id="excelReport" href="/api/export/month.xlsx?entity_id=${state.entity}&month=${state.month}">${icon("sheet")}Excel report</a>
      <button class="ghost" id="auditorPack" type="button" aria-haspopup="dialog" aria-describedby="apAudNote"${busy ? ` disabled aria-busy="${busy === "aud"}"` : ""}>${busy === "aud" ? `<span class="spin" aria-hidden="true"></span>Building…` : `${icon("archive")}Auditor package`}</button></div>
    <span class="note" id="apAudNote">Auditor package: one zip with a fresh pack, the Excel month report, the Books Excel files and the original files. It holds staff pay, bank and ID details.</span>
    <div id="packOut" class="ap-out">${apResult(me.res, packs)}</div>
    <span class="note">You can build before everything is clear. What is missing, and a statement not imported, is listed on the pack's index page.</span>`;
}

// While it builds: an honest line, not a count (the server builds the pack in one go and says nothing until it is done).
const apProgress = (busy, docs) => `<div class="ap-bar" role="progressbar" aria-label="${busy === "aud" ? "Building the auditor package" : "Building the audit pack"}"><i></i></div>
  <span class="note" aria-live="polite">${docs ? `Adding the month's ${plural(docs, "document")} to the pack, then the index…` : "Building the index and the books pages…"}${busy === "aud" ? " Then the zip." : ""}</span>`;

// The last build's result, kept for its company and month until the next build.
function apResult(res, packs = []) {
  if (!res) return "";
  if (res.kind === "pack") {
    const p = packs.find(x => x.name === res.name);
    return `<div class="ap-res ok">${icon("check")}<div><h3 id="ap-res-ok" tabindex="-1">Audit pack built ${esc(res.when)}</h3>
      <span><b>${esc(res.name)}</b> is in the audit packs folder on this PC and at the top of Recent packs.</span>
      <div class="row tight"><a class="btn" href="${esc(res.url)}" target="_blank" rel="noopener">${icon("external")}Open PDF</a>
        <button class="ghost" type="button" data-pack-check="${esc(p?.event ?? "")}" data-pack-file="${esc(res.name)}" aria-haspopup="dialog">Check this pack</button></div></div></div>`;
  }
  if (res.kind === "aud") {
    const n = res.left?.length || res.left_out || 0;
    return `<div class="ap-res ${n ? "warn" : "ok"}">${icon(n ? "alert" : "check")}<div><h3 id="ap-aud-ok" tabindex="-1">Auditor package built${n ? `, ${plural(n, "file")} left out` : ""}</h3>
      <span>${esc(res.said)}: <b>${esc(res.name)}</b>. It also built a fresh audit pack, and it is in the exports folder on this PC.</span>
      ${res.left?.length ? `<span class="ap-left">Left out, and listed on the Files sheet of the month report: ${esc(res.left.join(", "))}.</span>` : ""}
      <div class="row tight"><a class="btn" href="${esc(res.url)}">${icon("download")}Download the package</a></div></div></div>`;
  }
  // A build that failed: the server's words, a way to the file that stopped it, Try again.
  const open = res.where?.fix && res.where.fix !== "sql" ? `<button class="btn" type="button" data-fix="${esc(res.where.fix)}" data-id="${esc(res.where.id ?? "")}">Open ${esc(res.where.title || "it")}</button>` : "";
  return `<div class="ap-res bad" role="alert">${icon("alert")}<div><h3 id="ap-res-fail" tabindex="-1">${esc(res.title)}</h3><span>${esc(res.text)}</span>
    <div class="row tight">${open}<button class="ghost" type="button" data-ap-again="${res.kind === "audFail" ? "aud" : "pack"}">${icon("refresh")}Try again</button></div>
    <span class="note">This stays here until the next build.</span></div></div>`;
}

// Printed and filed? once the pack is built and up to date and the month isn't filed; after Not yet, a short line.
function apAsk(r, me) {
  if (!(r.pack && !r.pack.changed && r.set_up && !r.closed_at)) return "";
  if (me.notYet) return `<div class="card ap-later">${icon("clock")}<span>Printed and filed? ${esc(monthName(r.month).split(" ")[0])} isn't marked as filed yet.</span>
    <button class="ghost small" type="button" data-close-month="built" aria-haspopup="dialog">Mark as filed</button></div>`;
  return `<section class="card ap-ask" aria-labelledby="ap-ask-title"><div class="row tight">${icon("check")}<h2 id="ap-ask-title" tabindex="-1">Printed and filed?</h2></div>
    <span class="note">The pack is up to date. Marking the month as filed stops its counts showing on the Overview. You can reopen it later.</span>
    <div class="row tight"><button class="btn ok-solid" type="button" data-close-month="built" aria-haspopup="dialog">Yes, mark month as filed</button>
      <button class="ghost" type="button" data-ap-not-yet="1">Not yet</button></div></section>`;
}

// A pack built for the month: its file (or that it has gone), when, Open and Check this pack (by its trail row, or by its
// file for one built before the trail recorded packs).
const packRow = p => `<li class="ap-pack"><span class="ap-tile ${p.missing ? "bad" : "brand"}">${icon(p.missing ? "alert" : "document")}</span>
  <div class="ap-row-words"><b>${esc(p.name)}</b><span class="note">${esc(fmtWhen(p.at))}${p.via ? ` · for the ${esc(p.via)}` : ""}${p.missing ? ` <span class="pill bad">File missing</span>` : ""}</span></div>
  <div class="row tight">${p.url ? `<a class="ghost small" href="${esc(p.url)}" target="_blank" rel="noopener" aria-label="Open ${esc(p.name)}">${icon("external")}Open</a>` : ""}
    <button class="ghost small" type="button" data-pack-check="${esc(p.event ?? "")}" data-pack-file="${esc(p.name)}" aria-haspopup="dialog" aria-label="Check ${esc(p.name)}">Check this pack</button></div></li>`;

// Books pages in the PDF: what the pack's three books pages would say if it were built now (read when opened).
function apBooks(me, b) {
  const head = `<h2 id="ap-books-title" class="ap-fold-h"><button type="button" class="ap-fold" data-ap-books="1" aria-expanded="${me.booksOpen}" aria-controls="apBooks">${icon("chevronRight", "ap-chev")}<span><span class="ap-fold-t">Books pages in the PDF</span>
    <span class="note">Three pages after the bank reconciliation, each with its own bookmark</span></span></button></h2>`;
  return `${head}<div id="apBooks"${me.booksOpen ? "" : " hidden"}>${me.booksOpen ? apBooksBody(b) : ""}</div>`;
}
function apBooksBody(b) {
  if (!b) return `<div class="note" role="status">Loading…</div>`;
  if (b.error) return `<div class="note bad-text" role="alert">${esc(b.error)}</div>`;
  const WORD = { done: ["ok", "Done"], not_done: ["warn", "Not done"], not_checked: ["grey", "Not checked here"] };
  const [tone, word] = WORD[b.sql_books.state] || ["grey", b.sql_books.state];
  const tb = b.trial_balance, agree = { ok: "Agrees with SQL's trial balance.", warn: "Differs from SQL's trial balance.", skipped: "Not checked." };
  const lines = xs => xs.length ? `<ul class="ap-bk-lines">${xs.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : "";
  return `<p class="note">They say what SQL Account's books and the statutory accounts look like for the month when the pack is built. This is what they would say now; nothing on them can be edited.</p>
    <div class="ap-bk"><h3>${esc(b.pages[0])} <span class="pill ${tone}">${esc(word)}</span></h3><span>${esc(b.sql_books.text)}</span></div>
    <div class="ap-bk"><h3>${esc(b.pages[1])}</h3><span>${esc(b.statutory.summary)}</span>${lines(b.statutory.lines)}</div>
    <div class="ap-bk"><h3>${esc(b.pages[2])}</h3><span>${esc(tb.stale ? "Possibly out of date: SQL's trial balance was read before a later GL Journal of Transaction." : agree[tb.outcome] || "")}</span>
      ${tb.source ? `<span class="note">Compared with ${esc(tb.source)}.</span>` : ""}<span>${esc(tb.text)}</span>${lines(tb.differences)}</div>`;
}

/* ---- What the page's buttons do (core/events.js calls these) ---- */
// A part of the page drawn again in place, from the state, while it is the one on show, drawn whole.
function apRepaint(k) {
  if (!(pageWhole() && state.view === "audit" && apKey() === k)) return false;
  const me = apMine(k), b = $("#buildPack"), a = $("#auditorPack"), prog = $("#apProg");
  if (b) { b.disabled = !!me.busy; b.setAttribute("aria-busy", String(me.busy === "pack")); b.innerHTML = me.busy === "pack" ? `<span class="spin" aria-hidden="true"></span>Building…` : `${icon("printer")}Build audit pack PDF`; }
  if (a) { a.disabled = !!me.busy; a.setAttribute("aria-busy", String(me.busy === "aud")); a.innerHTML = me.busy === "aud" ? `<span class="spin" aria-hidden="true"></span>Building…` : `${icon("archive")}Auditor package`; }
  if (prog) { prog.hidden = !me.busy; prog.innerHTML = me.busy ? apProgress(me.busy, me.docs) : ""; }
  const out = $("#packOut");
  if (out) out.innerHTML = apResult(me.res);
  return !!out;
}

// A build that failed is said once: under the button while the page is on show, drawn whole; while that page is being drawn
// again, by its own draw, which draws the kept result (a message only if that draw doesn't come to be shown); with the page
// left, in a message.
async function apFailSaid(k, here, res) {
  if (here() && apRepaint(k)) return;
  if (here()) {
    await pageSettled(here);
    if (here() && pageWhole() && $("#packOut")) return;
  }
  toast(`${res.title}: ${res.text}`, true, { ms: 0 });
}

async function packBuild() {
  const k = apKey(), me = apMine(k), entity = state.entity, month = state.month, here = pageHere();
  if (me.busy) return;
  me.busy = "pack"; me.res = null; apRepaint(k);
  let r;
  try { r = await api("/api/audit-pack", { json: { entity_id: entity, month } }); }
  catch (e) {
    me.busy = null;
    me.res = e.unsure
      ? { kind: "packFail", title: "It isn't known whether the pack was built", text: `${errorWords(e)} Look under Recent packs before building it again.` }
      : { kind: "packFail", title: "The pack wasn't built", text: e.message, where: e.data };
    // The reason stays under the button while the page is on show; else a message says it (once: apFailSaid).
    return apFailSaid(k, here, me.res);
  }
  me.busy = null;
  const now = new Date();
  me.res = { kind: "pack", name: r.name, url: r.url, when: `${now.getDate()} ${MONTHS[now.getMonth()]} ${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}` };
  me.notYet = false;
  // Read back: the status, Recent packs and Printed and filed? follow; the result is drawn from the state.
  const drawn = here() && await readBackPage();
  if (!(drawn && here())) toast(`Audit pack built: ${r.name}`, false, { ms: 0, action: { label: "Open PDF", href: r.url } });
}

async function packAuditor() {
  const k = apKey(), me = apMine(k), entity = state.entity, month = state.month;
  if (me.busy) return;
  if (!(await ask("The auditor package holds staff pay, bank and ID details. It stays on this PC until you send it.", { title: "Build the auditor package?", yes: "Build it", no: "Cancel", tone: "warn", glyph: "lock",
    note: "In the zip: a fresh audit pack, the Excel month report with a Files sheet, the Books Excel files and the original files. A file that changed or is missing is left out and listed." }))) return;
  if (apKey() !== k || state.view !== "audit") return;  // another page was opened while it asked
  const here = pageHere();
  me.busy = "aud"; me.res = null; apRepaint(k);
  let r;
  try { r = await api("/api/auditor-export", { json: { entity_id: entity, month } }); }
  catch (e) {
    me.busy = null;
    me.res = e.unsure
      ? { kind: "audFail", title: "It isn't known whether the package was built", text: `${errorWords(e)} Check before building it again.` }
      : { kind: "audFail", title: "The package wasn't built", text: e.message, where: e.data };
    return apFailSaid(k, here, me.res);
  }
  me.busy = null;
  const said = `Auditor package built (${r.files} files${r.left_out ? `, ${r.left_out} left out because they changed or are missing` : ""})`;
  me.res = { kind: "aud", name: r.name, url: r.url, said, left: r.left_out_files || [], left_out: r.left_out };
  // The package also built a fresh audit pack: Recent packs and Before you print follow, then the link. With the page left, asked for
  // again while it was read back, or not read back, the link comes in a message that stays.
  const drawn = here() && await readBackPage();
  if (!(drawn && here())) toast(`${said}: ${r.name}. It also built a fresh audit pack, and it is in the exports folder on this PC.`, false, { ms: 0, action: { label: "Download", href: r.url } });
}

// Not yet: the green card gives way to a short line. The filed month's list and the books panel open and close in place.
function apNotYet() { apMine().notYet = true; return render(); }
function apToggle(which, btn) {
  const me = apMine(), key = which === "books" ? "booksOpen" : "listOpen";
  me[key] = !me[key];
  if (which === "list") return render();
  btn.setAttribute("aria-expanded", String(me[key]));
  const box = $("#apBooks");
  if (!box) return;
  box.hidden = !me[key];
  if (!me[key]) return;
  box.innerHTML = apBooksBody(null);
  const k = apKey();
  return pageDraw("ap-books", async draw => {
    const b = await draw.read(api(`/api/audit-pack/books?entity_id=${state.entity}&month=${state.month}`).catch(e => ({ error: e.message })));
    if (apKey() === k && $("#apBooks") === box) box.innerHTML = apBooksBody(b);
  });
}
