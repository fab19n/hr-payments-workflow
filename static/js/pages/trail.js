"use strict";
/* ---------------- Audit trail ---------------- */
// Every change to the records, as the server recorded it when it was saved (hrp/audit.py), newest first. An entry opens
// to show what changed field by field; a record's own history shows in its drawer (payments, recurring payments) or from
// its History button (budget lines). The page is drawn once; the filters redraw only the list (and the chips that name
// them). While the page is being read again, what is picked on the one still on show is read by the page's own draw.
// Slice 9b (design/canvas/AuditTrail.dc.html): the status panel (needs attention, never checked in full, intact), the
// check's result kept until the next check, the Record filter by kind of record (Payroll checks and Months among them),
// the chips, and the trail opened on one entry (?entry=, from Check this pack).
const SRC_TONE = { user: "", auto: "grey", import: "grey", migration: "grey", seed: "grey", system: "grey", outside: "bad" };
const fmtWhen = iso => iso ? `${fmtDate(iso)} ${iso.slice(11, 16)}` : "—";
const trailVal = v => v == null || v === "" ? `<span class="muted">empty</span>` : esc(typeof v === "object" ? JSON.stringify(v) : v);
const fmtCount = n => Number(n || 0).toLocaleString("en-MY");
// A record's name inside a sentence: its first letter lower-cased, never a name starting with letters always in capitals or with a
// capital inside it (GL account, SQL filing words, MyInvois e-Invoice), as auditread.lower_first writes the headline (review R64).
const trailNoun = s => { const w = String(s || "").split(" ")[0]; return /^[A-Z][a-z0-9-]*$/.test(w) ? lowerFirst(String(s)) : String(s || ""); };
// The entry the trail was opened on (Check this pack): the list starts there and goes back.
const trailEntryParam = () => state.view === "trail" ? state.addr?.params?.entry || null : null;

function trailQuery(extra = {}) {
  const at = trailEntryParam(), f = { ...(at ? { before_id: +at + 1 } : {}), ...state.trail.f, ...extra }, q = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) if (v !== "" && v != null) q.set(k, v);
  if (state.trail.show) q.set("show", "1");
  return q.toString();
}

// One change (a row of the trail): what kind of record, which, and its fields before and after. In a record's own
// history the record is known, so only the fields show.
function changeHtml(ch, own) {
  if (ch.table === "restore") return restoreHtml(ch, null);
  const rows = ch.fields.map(f => ch.op === "update"
    ? `<tr><td>${esc(f.label)}</td><td>${trailVal(f.before)}</td><td>${trailVal(f.after)}</td></tr>`
    : `<tr><td>${esc(f.label)}</td><td colspan="2">${trailVal(ch.op === "delete" ? f.before : f.after)}</td></tr>`).join("");
  const head = ch.op === "update" ? `<tr><th>Field</th><th>Before</th><th>After</th></tr>` : "";
  return `<div class="tr-change">${own ? "" : `<div><b>${esc(ch.op_label)}</b> · ${esc(ch.table_label)} · ${esc(ch.record)}</div>`}
    ${rows ? `<table class="diff">${head}${rows}</table>` : ""}${putBackHtml(ch)}</div>`;
}

// A deleted Setup record (the server marks the deletes it could put back): Put it back, or the entry that put it back.
const putBackHtml = ch => ch.put_back_in ? `<div class="note">Put back in entry ${esc(ch.put_back_in)}.</div>`
  : ch.put_back ? `<div class="row"><button class="ghost small" type="button" data-restore="${esc(ch.id)}" data-restore-title="${esc(ch.record)}">Put it back</button></div>` : "";

// A record put back (the event hrp/restore.py records): from which entry, and under which number. Its history under
// its other number (it came back with a new one when its own had been given to another record) is a click away; in the
// trail (shownKey null) the link opens the record's history.
function restoreHtml(ch, shownKey) {
  const f = Object.fromEntries((ch.fields || []).map(x => [x.name, x.after]));
  const moved = f.as_key != null && String(f.as_key) !== String(f.key);
  const other = shownKey == null || String(shownKey) !== String(f.as_key) ? f.as_key : f.key;
  const label = shownKey == null ? "Its history" : String(other) === String(f.key) ? "Its history before it was deleted" : "Its history since";
  return `<div class="tr-change"><div><b>Put back</b>${f.record ? ` · ${esc(f.record)}` : ""} · from entry ${esc(f.from_entry)}${moved ? ` · as #${esc(f.as_key)}, as #${esc(f.key)} had been given to another record` : ""}</div>
    ${shownKey == null || moved ? `<div class="row"><button class="ghost small" type="button" data-hist-open="${esc(f.table)}:${esc(other)}" data-hist-title="${esc(f.record || "")}">${label}</button></div>` : ""}</div>`;
}

// An entry's row: what it did and why, then how, who, which company and when. Sealed late is explained once the entry is opened.
function entryHead(e) {
  return `${icon("chevronRight", "ap-chev")}<span class="tr-what"><b>${esc(e.headline)}</b>${e.reason ? `<span class="note">Why: ${esc(e.reason)}</span>` : ""}</span>
    <span class="tr-who"><span class="pill ${SRC_TONE[e.source] ?? "grey"}">${esc(e.source_label)}</span><span>${esc(e.actor)}</span>${e.company ? `<span class="pill grey">${esc(e.company)}</span>` : ""}${e.late ? `<span class="pill warn">Sealed late</span>` : ""}${e.undone_in ? `<span class="pill grey">Undone in entry ${esc(e.undone_in)}</span>` : ""}${e.undid ? `<span class="pill grey">Undid entry ${esc(e.undid.join(", "))}</span>` : ""}<span class="mono muted">${esc(fmtWhen(e.at))}</span></span>`;
}
const entryHtml = e => `<div class="tr-row" id="tx-${e.id}"><button type="button" class="tr-head" data-tx="${e.id}"${e.late ? ` data-late="1"` : ""} aria-expanded="false">${entryHead(e)}</button><div class="tr-body" hidden></div></div>`;
const SEALED_LATE = "Sealed late: sealed at a later start, after the app stopped unexpectedly. The entry is complete and in order; it was sealed to the trail when the app next opened.";

function toggleEntry(id, btn) { return pageDraw(null, page => entryToggle(page, id, btn)); }
async function entryToggle(page, id, btn) {
  const body = btn.nextElementSibling, open = btn.getAttribute("aria-expanded") === "true";
  btn.setAttribute("aria-expanded", String(!open));
  if (open) { body.hidden = true; return; }
  body.hidden = false; body.innerHTML = `<div class="note">Loading…</div>`;
  try {
    const e = await page.read(api(`/api/audit/tx/${id}${state.trail.show ? "?show=1" : ""}`));
    // The activity log's own line is the entry's headline already; it shows here only when nothing else changed.
    const shown = e.changes.some(ch => ch.table !== "activity") ? e.changes.filter(ch => ch.table !== "activity") : e.changes;
    body.innerHTML = `${btn.dataset?.late ? `<div class="note at-late" role="note">${esc(SEALED_LATE)}</div>` : ""}${shown.map(ch => changeHtml(ch)).join("") || `<div class="note">Nothing changed in the records (an event only).</div>`}
      ${e.not_shown ? `<div class="note">And ${e.not_shown} more records as they stood.</div>` : ""}
      <div class="note mono">Entry ${e.id} · ${esc(e.action)}${e.machine ? ` · ${esc(e.machine)}` : ""} · check code ${esc(e.check_code)}</div>`;
  } catch (err) { page.check(); body.innerHTML = `<div class="note bad-text">${esc(err.message)}</div>`; }
}

// The status panel: the trail needs attention (with why, and what to do), the whole trail not checked yet, or intact; beside it,
// the changes made outside the app waiting to be accepted.
function statusHtml(st) {
  const reasons = [], out = +st.outside || 0, last = st.last_full_check, warned = !!(st.head_behind || st.head_rewritten || st.check?.problems?.length);
  if (st.head_behind) reasons.push("The records file is older than the last entry recorded beside it. That is expected after restoring a backup; otherwise entries may have been removed.");
  if (st.head_rewritten) reasons.push("The last entry recorded beside the records file has a different fingerprint inside it: the trail may have been rebuilt.");
  for (const p of st.check?.problems || []) reasons.push(p);
  if (out) reasons.push(`${out === 1 ? "1 change was" : `${fmtCount(out)} changes were`} made to the records outside this app. Check ${out === 1 ? "it" : "them"} below, then accept ${out === 1 ? "it" : "them"} with the reason ${out === 1 ? "it was" : "they were"} made.`);
  if (!reasons.length && last && !last.ok) reasons.push(`The last full check${last.at ? `, on ${shortDate(last.at)},` : ""} found problems. Run the check again to see them.`);
  const code = `Check code <b class="mono">${esc(st.check_code || "—")}</b> is printed on audit pack covers.`;
  const counter = out ? `<a href="#trailOutside" class="at-oc warn" data-go-field="trailReason"><span>Changes made outside this app</span><b>${fmtCount(out)}</b><span>waiting</span></a>`
    : `<div class="at-oc"><span>Changes made outside this app</span><b>0</b></div>`;
  const [tone, glyph, title, text] = reasons.length
    ? ["bad", "alert", "The audit trail needs attention", `<ul class="at-reasons">${reasons.map(t => `<li>${esc(t)}</li>`).join("")}</ul><div class="note">${warned
      ? "If you just put a backup back, this is expected. If not, run the check and tell the person who looks after the records."
      : "Nothing is lost: every change stays in the trail, and these are shown as made outside the app."}</div>`]
    : !last ? ["brand", "clock", "The whole trail has not been checked yet", `<div>${fmtCount(st.entries)} entries. The last ${fmtCount(st.check?.checked ?? 0)} check out, and each save is sealed to the one before. Run the check to read all of them. ${code}</div>`]
    : ["ok", "verified", `Trail intact · last checked ${last.at ? shortDate(last.at) : ""}`.trim(), `<div>${fmtCount(st.entries)} entries, every save sealed to the one before. ${code}</div>`];
  return `<section class="at-status ${tone}" aria-label="Trail status"><span class="at-st-icon">${icon(glyph)}</span><div class="at-st-words"><b role="status">${esc(title)}</b>${text}</div>${counter}</section>`;
}

// The changes made outside the app waiting to be accepted. Accept seals up to the last one listed (upto_id), never more.
function outsideHtml(o) {
  const T = state.trail;
  T.upto = o.upto_id;
  if (!o.total) return "";
  const listed = o.changes.length, more = o.total - listed;
  return `<section class="card at-outside" id="trailOutside" aria-labelledby="at-out-h"><h2 id="at-out-h">Changes made outside this app · ${fmtCount(o.total)}</h2>
    <div class="note">These were saved to the records by another program (such as DB Browser for SQLite), or found by the check to differ from the trail. They were not made through this app. Check them, then accept them with the reason they were made. They stay in the trail either way.</div>
    ${o.changes.map(ch => changeHtml(ch)).join("")}
    ${more > 0 ? `<div class="note">${fmtCount(more)} more are not listed. Accepting seals only the ${listed} listed above; the next ones then show here.</div>` : ""}
    <div class="row at-accept"><label class="field"><span>Why were they made?</span><input id="trailReason" maxlength="500" value="${esc(T.reason || "")}" placeholder="e.g. Corrected a payee's name in DB Browser" aria-required="true" aria-describedby="trailReasonErr"></label>
      <button class="btn" id="trailAccept" type="button">${more > 0 || listed > 1 ? `Accept these ${listed}` : "Accept this change"}</button></div>
    <div id="trailReasonErr" class="field-err" role="alert"></div></section>`;
}

// What the check found, kept until the next check (state.trail.result): running, everything checks out, changes to review, or
// problems found.
function checkResultHtml(res) {
  if (!res) return "";
  if (res.running) return `<div class="at-res brand"><span class="spin dark" aria-hidden="true"></span><div><b>Checking ${fmtCount(res.n)} entries…</b>
    <div class="ap-bar" role="progressbar" aria-label="Checking the audit trail"><i></i></div></div></div>`;
  if (res.failed) return `<div class="at-res bad" role="alert">${icon("alert")}<div><b>The check didn't run</b><div>${esc(res.failed)}</div></div>
    <button class="ghost small" type="button" data-trail-check="1">${icon("refresh")}Try again</button></div>`;
  const r = res.r, when = `Checked at ${res.at}. This stays here until the next check.`;
  if (r.ok) return `<div class="at-res ok">${icon("check")}<div><b>Everything checks out</b><div>All ${fmtCount(r.checked)} entries check out, and all ${fmtCount(r.replay.checked)} records match the trail. Check code ${esc(r.check_code)}.</div><div class="note">${when}</div></div></div>`;
  const problems = [...r.problems, ...r.replay.problems.map(p => `${p.table_label} ${p.record} ${p.problem}.`)];
  if (!r.problems.length && r.replay.count) return `<div class="at-res warn">${icon("alert")}<div><b>Checked, with changes to review</b>
    <div>All ${fmtCount(r.checked)} entries check out, but the check found problems: ${r.replay.count === 1 ? "1 record differs" : `${fmtCount(r.replay.count)} records differ`} from the trail. They are listed under Changes made outside this app; accept them with the reason they were made.</div>
    ${problems.length ? `<ul class="at-reasons">${problems.map(p => `<li>${esc(p)}</li>`).join("")}</ul>` : ""}${r.replay.more ? `<div class="note">And ${fmtCount(r.replay.more)} more.</div>` : ""}<div class="note">${when}</div></div>
    <a href="#trailOutside" class="ghost small" data-go-field="trailReason">Review the changes</a></div>`;
  return `<div class="at-res bad" role="alert">${icon("alert")}<div><b>Problems found</b><ul class="at-reasons">${problems.map(p => `<li>${esc(p)}</li>`).join("")}</ul>
    ${r.replay.more ? `<div class="note">And ${fmtCount(r.replay.more)} more.</div>` : ""}${r.replay.count ? `<div>Records that differ are listed under Changes made outside this app.</div>` : ""}<div class="note">${when}</div></div>
    <button class="ghost small" type="button" data-trail-check="1">${icon("refresh")}Try again</button></div>`;
}

async function viewTrail(main) { return pageDraw("main", draw => trailDraw(draw, main)); }
async function trailDraw(draw, main) {
  const T = state.trail;
  let asked, st, page, outside;
  // Opened on an entry (Check this pack's Open in the audit trail, or its address): the filters left from before go, once for
  // that entry, so none of them hides it; filters picked after that stay when the page is drawn again.
  const at = trailEntryParam();
  if (at && T.entryFor !== at) T.f = {};
  T.entryFor = at;
  // The filters and the bank details switch of the page still on show can be changed while this reads: the list and the changes
  // made outside the app are read again until they are the ones for what the boxes painted below will say.
  do {
    asked = trailQuery();  // the filters, and show=1 with the switch
    [st, page, outside] = await draw.read(Promise.all([st || api("/api/audit/status"), api("/api/audit?" + asked),
      api("/api/audit/outside" + (T.show ? "?show=1" : ""))]));
  } while (asked !== trailQuery());
  T.entries = page.entries; T.more = page.more; T.labels = page.labels; T.seq = (T.seq || 0) + 1; T.total = st.entries;
  const entry = trailEntryParam();
  main.innerHTML = `<div class="at">
    <div class="pg-head at-head"><div class="pg-words"><span class="eyebrow">Every change, sealed in a hash chain</span><h1 id="pg-h1" tabindex="-1">Audit trail</h1>
        <div class="at-who"><span class="cp mute">${icon("person")}Declared, not verified</span><span class="note">Until sign-in is built, each name is the Windows user running the app on this computer.</span></div></div>
      <div class="row tight pg-actions"><a class="ghost" id="trailExport" href="/api/audit/export.xlsx?${trailQuery()}">${icon("download")}${trailExportWords()}</a>
        ${trailCheckButton(T.result?.running)}</div></div>
    <p class="note">Every change to the records is recorded here as it is saved: what changed, before and after, who made it, how and why. Entries can't be changed or removed, and each is sealed to the one before, so a change made afterwards shows up when the trail is checked.</p>
    ${statusHtml(st)}
    <div id="trailOut" aria-live="polite">${checkResultHtml(T.result)}</div>
    <div id="trailOutsideSlot">${outsideHtml(outside)}</div>
    <section class="card at-list" aria-label="Entries">
      <div id="trailFilterBox">${trailFiltersHtml()}</div>
      <div class="at-switch-row"><label class="switch${T.show ? " is-on" : ""}"><input type="checkbox" role="switch" id="trailShow"${T.show ? " checked" : ""}><span class="sw-track" aria-hidden="true"></span><span class="sw-label">Show bank details and account numbers</span><b class="sw-word" id="trailShowWord">${T.show ? "On" : "Off"}</b></label>
        <span class="note">Export to Excel follows the filters and this switch.</span><span class="at-count note" id="trailCount" aria-live="polite">${esc(trailCountWords())}</span></div>
      <div id="trailChips">${trailChipsHtml()}</div>
      <div id="trailList" class="tr-list" aria-live="polite">${listHtml(T.entries)}</div>
      <div class="row spread at-foot" id="trailMoreRow">${trailFootHtml()}</div>
    </section></div>`;
  // Opened on one entry (Check this pack): that entry opens, at the top of the list.
  if (entry) { const b = document.querySelector?.(`[data-tx="${entry}"]`); if (b) toggleEntry(+entry, b); }
}
const trailCheckButton = busy => `<button class="btn" id="trailCheck" type="button"${busy ? ` disabled aria-busy="true"` : ""}>${busy ? `<span class="spin" aria-hidden="true"></span>Checking…` : `${icon("verified")}Check the audit trail`}</button>`;

// The filters: what each box holds is the state's (state.trail.f); a change reads the list again (listeners.js).
function trailFiltersHtml() {
  const T = state.trail, opt = (v, label, cur) => `<option value="${esc(v)}"${String(cur ?? "") === String(v) ? " selected" : ""}>${esc(label)}</option>`;
  return `<div class="form trail-filters">
    <label class="field at-q"><span>Search</span><input type="search" data-tf="q" value="${esc(T.f.q || "")}" placeholder="A name, amount, ref or reason"></label>
    <label class="field"><span>From</span><input type="date" data-tf="from" value="${esc(T.f.from || "")}"></label>
    <label class="field"><span>To</span><input type="date" data-tf="to" value="${esc(T.f.to || "")}"></label>
    <label class="field"><span>Company</span><select data-tf="entity_id">${opt("", "All", T.f.entity_id)}${state.meta.entities.map(e => opt(e.id, e.code, T.f.entity_id)).join("")}</select></label>
    <label class="field"><span>Record</span><select data-tf="rec">${opt("", "All records", T.f.rec)}${(T.labels?.records || []).map(([k, v]) => opt(k, v, T.f.rec)).join("")}</select></label>
    <label class="field"><span>Made by</span><select data-tf="source">${opt("", "All", T.f.source)}${Object.entries(T.labels?.sources || {}).map(([k, v]) => opt(k, v, T.f.source)).join("")}</select></label>
  </div>`;
}
// The filters in use, each a chip that takes it away; the entry the trail was opened on is one too.
function trailChips() {
  const T = state.trail, f = T.f, out = [], recs = Object.fromEntries(T.labels?.records || []), at = trailEntryParam();
  if (f.q) out.push(["q", `Search: ${f.q}`]);
  if (f.from) out.push(["from", `From ${fmtDate(f.from)}`]);
  if (f.to) out.push(["to", `To ${fmtDate(f.to)}`]);
  if (f.entity_id) out.push(["entity_id", `Company: ${entCode(f.entity_id) || f.entity_id}`]);
  if (f.rec) out.push(["rec", `Record: ${recs[f.rec] || f.rec}`]);
  if (f.source) out.push(["source", `Made by: ${T.labels?.sources?.[f.source] || f.source}`]);
  if (at) out.push(["entry", `Entry ${at} and older`]);
  return out;
}
function trailChipsHtml() {
  const chips = trailChips();
  if (!chips.length) return "";
  return `<div class="at-chips"><span class="eyebrow">Filters</span>${chips.map(([k, label]) => `<span class="chip">${esc(label)}<button type="button" class="at-chip-x" data-tf-clear="${k}" aria-label="Remove ${esc(label)}">${icon("close")}</button></span>`).join("")}
    <button class="ghost small" type="button" data-tf-clear="*">Clear all</button></div>`;
}
const trailFiltered = () => trailChips().length > 0;
const trailExportWords = () => trailFiltered() ? "Export filtered list to Excel" : "Export to Excel";
const trailCountWords = () => { const n = state.trail.entries.length; return `${fmtCount(n)} ${n === 1 ? "entry" : "entries"}`; };
function trailFootHtml(loading = false) {
  const T = state.trail, n = T.entries.length;
  const words = T.more ? (trailFiltered() ? "Showing the newest entries that fit the filters." : `Showing the newest ${fmtCount(n)} entries.`) : n ? "That is every entry for these filters." : "";
  return `<span class="note">${esc(words)}</span>${T.more ? `<button class="ghost small" type="button" data-trail-more="1"${loading ? ` disabled aria-busy="true"` : ""}>${loading ? `<span class="spin" aria-hidden="true"></span>Loading older entries…` : "Show older"}</button>` : ""}`;
}
const listHtml = list => list.map(entryHtml).join("") || (trailFiltered()
  ? `<div class="state compact at-empty" role="status">${stPlate("search", "mute")}<b>No entries match.</b><p>Nothing in the trail fits these filters. Clear them to see every entry again.</p><div class="state-actions"><button type="button" class="ghost" data-tf-clear="*">Clear all filters</button></div></div>`
  : `<div class="empty">No entries match.</div>`);

// The Export link takes the filters and the switch as they are now; the chips, the count and the foot follow the list.
function trailExportLink() { const a = $("#trailExport"); if (a) { a.href = "/api/audit/export.xlsx?" + trailQuery(); a.innerHTML = `${icon("download")}${trailExportWords()}`; } }
function trailListPaint() {
  const T = state.trail;
  if ($("#trailList")) $("#trailList").innerHTML = listHtml(T.entries);
  if ($("#trailMoreRow")) $("#trailMoreRow").innerHTML = trailFootHtml();
  if ($("#trailCount")) $("#trailCount").textContent = trailCountWords();
  if ($("#trailChips")) $("#trailChips").innerHTML = trailChipsHtml();
  trailExportLink();
}

// A filter changed: the list again from the newest, without redrawing the page (the box being typed in keeps its focus).
// While the page is being read, its own draw writes the list, for what is picked by then (trailDraw).
function refreshTrailList() {
  trailExportLink(); if ($("#trailChips") && pageWhole()) $("#trailChips").innerHTML = trailChipsHtml();
  return pageWhole() ? pageDraw(null, trailListRead) : Promise.resolve();
}
async function trailListRead(draw) {
  const T = state.trail, seq = T.seq = (T.seq || 0) + 1;
  try {
    const page = await draw.read(api("/api/audit?" + trailQuery()));
    if (seq !== T.seq || !$("#trailList")) return;  // a newer change, or another page, came first
    T.entries = page.entries; T.more = page.more;
    trailListPaint();
  } catch (e) { draw.check(); toast(e.message, true); }
}
// A chip's remove, or Clear all: the boxes, the chips and the list again. The entry the trail was opened on is in the address,
// so taking it away opens the trail afresh.
function trailClear(k) {
  const T = state.trail;
  if (k === "*") T.f = {}; else if (k !== "entry") delete T.f[k];
  if ((k === "entry" || k === "*") && trailEntryParam()) return navigate({ view: "trail", entity: null, month: state.month, sub: null, id: null, params: {} });
  if (!pageWhole()) return;  // the page's own draw is reading; it reads for the filters as they are now
  if ($("#trailFilterBox")) $("#trailFilterBox").innerHTML = trailFiltersHtml();
  return refreshTrailList();
}

async function trailMore(btn) {
  const T = state.trail, seq = T.seq, last = T.entries[T.entries.length - 1];
  if (!last || btn.disabled || !pageWhole()) return;  // while the page is read again, its draw writes the list
  btn.disabled = true;
  if ($("#trailMoreRow")) $("#trailMoreRow").innerHTML = trailFootHtml(true);
  try {
    await pageDraw(null, async draw => {
      try {
        const page = await draw.read(api("/api/audit?" + trailQuery({ before_id: last.id })));
        if (seq !== T.seq || !$("#trailList")) return;  // the filters changed meanwhile: that list is gone
        T.entries.push(...page.entries); T.more = page.more;
        $("#trailList").insertAdjacentHTML("beforeend", page.entries.map(entryHtml).join(""));
        if ($("#trailMoreRow")) $("#trailMoreRow").innerHTML = trailFootHtml();
        if ($("#trailCount")) $("#trailCount").textContent = trailCountWords();
      } catch (e) { draw.check(); toast(e.message, true); if (seq === T.seq && $("#trailMoreRow")) $("#trailMoreRow").innerHTML = trailFootHtml(); }
    });
  } finally { btn.disabled = false; }
}

// Check the audit trail: every entry and every record against the trail. The result stays on the page until the next check.
async function trailCheck() {
  const T = state.trail;
  if (T.result?.running) return;
  const here = pageHere();
  T.result = { running: true, n: T.total || 0 };
  trailCheckPaint();
  let r;
  try { r = await api("/api/audit/check", { json: {} }); }  // the check itself is noted in the audit trail
  catch (e) {
    T.result = { failed: changeError(e) };
    if (!(here() && pageWhole() && trailCheckPaint())) toast(`The audit trail check didn't run: ${changeError(e)}`, true);
    return;
  }
  const now = new Date();
  T.result = { r, at: `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}` };
  // The differences now wait to be accepted, and the status follows the check, so the page is read again. The result goes on the page
  // while it is the one on show, drawn whole (never one about to be replaced by a reading of it asked for since); else it is said in a message.
  const drawn = here() ? await readBackPage() : false;
  if (!(here() && drawn && $("#trailOut"))) toast(r.ok ? `Audit trail checked: all ${r.checked} entries check out.` : "The audit trail check found problems. Open the audit trail to see them.", !r.ok);
}
// The check's button and result, drawn again in place while the page is on show, drawn whole.
function trailCheckPaint() {
  if (!(pageWhole() && state.view === "trail" && $("#trailOut"))) return false;
  $("#trailOut").innerHTML = checkResultHtml(state.trail.result);
  const b = $("#trailCheck"), busy = !!state.trail.result?.running;
  if (b) {
    b.disabled = busy; b.setAttribute("aria-busy", String(busy));
    b.innerHTML = busy ? `<span class="spin" aria-hidden="true"></span>Checking…` : `${icon("verified")}Check the audit trail`;
  }
  return true;
}

async function trailAccept(btn) {
  const inp = $("#trailReason"), errBox = $("#trailReasonErr"), reason = (inp?.value || "").trim();
  if (!reason) {
    if (errBox) errBox.innerHTML = `${icon("alert")}Say why these changes were made outside the app.`;
    if (inp) { inp.setAttribute("aria-invalid", "true"); inp.focus(); }
    return;
  }
  if (errBox) errBox.innerHTML = ""; inp?.removeAttribute?.("aria-invalid");
  btn.disabled = true; btn.setAttribute("aria-busy", "true"); const was = btn.innerHTML; btn.innerHTML = `<span class="spin" aria-hidden="true"></span>Accepting…`;
  try {
    const r = await api("/api/audit/accept-outside", { json: { reason, upto_id: state.trail.upto } });
    state.trail.reason = ""; toast(`Accepted ${r.accepted} change${r.accepted === 1 ? "" : "s"}`);
  } catch (e) { toast(changeError(e), true); btn.disabled = false; btn.removeAttribute?.("aria-busy"); btn.innerHTML = was; return; }
  await afterSaved(render);
}

// Bank details on or off: the open entries and the outside card again; the list itself doesn't show them. While the page is
// being read, its own draw writes them, as switched by then.
function trailShow(on) {
  state.trail.show = on; trailExportLink();
  if ($("#trailShowWord")) $("#trailShowWord").textContent = on ? "On" : "Off";
  return pageWhole() ? pageDraw("trail-show", draw => trailShowDraw(draw, on)) : Promise.resolve();
}
async function trailShowDraw(draw, on) {
  try {
    const o = await draw.read(api("/api/audit/outside" + (on ? "?show=1" : "")));
    if ($("#trailOutsideSlot")) $("#trailOutsideSlot").innerHTML = outsideHtml(o);
    for (const b of document.querySelectorAll('.tr-head[aria-expanded="true"]')) {
      b.setAttribute("aria-expanded", "false"); await toggleEntry(+b.dataset.tx, b); draw.check();
    }
  } catch (e) { draw.check(); toast(e.message, true); }
}

// A record's history, newest first (in a drawer section, or in a drawer of its own for a budget line).
function historyHtml(h) {
  if (!h.changes.length) return `<div class="note">Nothing recorded yet.</div>`;
  // A row of a related record (a recurring payment's salary advance) says what it is; the record's own rows don't need to.
  // A record put back has a row of its own: from which entry (restoreHtml).
  return h.changes.map(ch => `<div class="tr-hist"><div><span class="mono muted">${esc(fmtWhen(ch.at))}</span> · <b>${esc(ch.table === "restore" ? "Put back" : ch.op_label)}</b>${ch.table !== h.table && ch.table !== "restore" ? ` ${esc(trailNoun(ch.table_label))}` : ""}
      · <span class="pill ${SRC_TONE[ch.source] ?? "grey"}">${esc(ch.source_label || "")}</span> ${esc(ch.actor || "")}${ch.reason ? ` · Why: ${esc(ch.reason)}` : ""}</div>
    ${ch.op === "baseline" ? `<div class="note">As it stood when the audit trail started.</div>` : ch.table === "restore" ? restoreHtml(ch, h.key) : changeHtml(ch, true)}</div>`).join("");
}
const histSection = (tbl, key) => `<details class="hist" data-hist="${esc(tbl)}:${esc(key)}"><summary><h3>History</h3></summary><div class="hist-body"></div></details>`;

async function openHistory(tbl, key, title) {
  if (!(await closeDrawer())) return;
  $("#drawer").innerHTML = `<div class="row spread"><div><div class="eyebrow">History</div><h2>${esc(title || "Record")}</h2></div><button class="ghost small" id="closeDrawer">Close</button></div><div id="histOnly" class="note">Loading…</div>`;
  showDrawer();
  return dialogDraw(async dlg => {
    try { const h = await dlg.read(api(`/api/audit/record/${encodeURIComponent(tbl)}/${encodeURIComponent(key)}`)); if ($("#histOnly")) $("#histOnly").outerHTML = `<div>${historyHtml(h)}</div>`; }
    catch (e) { dlg.check(); if ($("#histOnly")) $("#histOnly").textContent = e.message; }
  });
}

/* ---- Put back a deleted Setup record (hrp/restore.py) ---- */
// The "Show deleted" tick of a Setup section (kept for every section, as Show stopped is).
const deletedToggle = kind => `<label class="row tight"><input type="checkbox" data-setup-deleted="${esc(kind)}" ${state.setup.deleted ? "checked" : ""}> Show deleted</label>`;

// Show deleted: the section's records deleted in this app and not put back since, newest first, with when, who and why, and Put it
// back, or why it can't be now (design/canvas/Setup.dc.html).
function drawDeleted(kind) { return pageDraw("deleted", draw => deletedDraw(draw, kind)); }
async function deletedDraw(draw, kind) {
  const box = $("#setupDeleted");
  if (!box) return;
  if (!state.setup.deleted) { box.innerHTML = ""; return; }
  const per = ["accounts", "parties", "gl_accounts", "statutory_accounts", "checklist", "payees"].includes(kind);
  if (per && !state.entity) { box.innerHTML = ""; return; }
  box.innerHTML = `<div class="note" role="status">Loading…</div>`;
  try {
    const d = await draw.read(api(`/api/setup/restore?kind=${encodeURIComponent(kind)}${per ? `&entity=${state.entity}` : ""}`));
    if ($("#setupDeleted") !== box || !state.setup.deleted) return;  // another page or section was drawn meanwhile, or Show deleted was unticked
    const own = state.setup.types?.kinds?.[kind], plural = own?.deleted_plural || own?.plural || d.plural;  // the section's own words (Filing words, not SQL filing words)
    const row = r => `<tr><td>${esc(r.name)}${r.code ? `<div class="note st-sub">${esc(r.code)}</div>` : ""}</td><td>${esc(fmtWhen(r.at))}<div class="note st-sub">Entry ${esc(r.entry)}</div></td><td>${esc(r.actor || "")}</td><td>${esc(r.reason || "")}</td>
      <td><div class="row tight">${r.problem ? "" : `<button class="ghost small" type="button" data-restore="${esc(r.row_id)}" data-restore-title="${esc(r.name)}" aria-haspopup="dialog">${icon("undo")}Put it back</button>`}
        <button class="ghost small" type="button" data-hist-open="${esc(r.table)}:${esc(r.key)}" data-hist-title="${esc(r.name)}" aria-haspopup="dialog">${icon("history")}History</button></div>
        ${r.problem ? `<div class="note st-problem">${icon("lock")}<span>Can't be put back: ${esc(r.problem)}</span></div>` : ""}</td></tr>`;
    box.innerHTML = `<section class="card st-deleted ex" id="st-del" aria-labelledby="st-del-h"><div class="row tight">${icon("trash")}<h2 id="st-del-h">Deleted ${esc(plural)}</h2></div>
      <div class="note">Deleted in this app and not put back since, newest first. Putting one back asks why; it comes back as it was, with its history.</div>
      <div class="tbl-wrap"><table class="st-table"><thead><tr><th scope="col">Name</th><th scope="col">Deleted</th><th scope="col">By</th><th scope="col">Why</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead><tbody>
        ${d.rows.map(row).join("") || `<tr><td colspan="5" class="empty">None deleted.</td></tr>`}</tbody></table></div></section>`;
  } catch (e) { draw.check(); if ($("#setupDeleted") === box && state.setup.deleted) box.innerHTML = `<div class="note bad-text">${esc(e.message)}</div>`; }
}

// Put it back (from the audit trail, a record's History or Show deleted): a dialog shows what it would do first (a preview: nothing is
// kept), or why it can't be put back; Put it back then needs a reason, asked in the dialog.
async function openRestore(rowId, title) {
  if (!(await closeDrawer())) return;
  $("#drawer").innerHTML = `<div class="np st-form" id="restoreBox"><div class="pd-head"><span class="plate brand">${icon("undo")}</span>
      <div class="pd-words"><span class="eyebrow" id="rs-eyebrow">Put back</span><h2 id="drawerTitle" tabindex="-1">${esc(title || "Deleted record")}</h2><span class="pd-sub" id="rs-sub"></span></div>
      <button type="button" class="ghost small pd-x" id="closeDrawer" aria-label="Close">${icon("close")}</button></div>
    <div class="np-body st-body" id="rsBody"><div class="note" role="status">Loading…</div></div>
    <div class="pd-foot"><span class="pd-foot-note ro" id="rs-foot"></span><div class="pd-foot-acts" id="rsActs"><button type="button" class="ghost" data-su-close="1">Close</button></div></div></div>`;
  showDrawer("setup");
  watchDrawer();
  return dialogDraw(dlg => restoreFill(dlg, rowId, title));
}
async function restoreFill(dlg, rowId, title) {
  let p;
  try { p = await dlg.read(api(`/api/setup/restore/${rowId}`, { json: { preview: true } })); }
  catch (e) {
    dlg.check();
    if ($("#rsBody")) $("#rsBody").innerHTML = appStopped(e)
      ? `<div class="note bad-text" role="alert">Couldn't load this. Try again.</div><div class="row"><button type="button" class="ghost small" data-restore="${esc(rowId)}" data-restore-title="${esc(title || "")}">${icon("refresh")}Try again</button></div>`
      : refusedNote(`${e.message} Nothing was changed.`, { title: "This can't be put back." });
    return;
  }
  if (!$("#rsBody")) return;
  const del = p.deleted || {}, a = p.affected || {};
  const touches = (p.lines || []).length || +a.tasks || +a.payments;
  $("#rs-eyebrow").textContent = `Put back · ${p.label}`;
  if (p.name && $("#drawerTitle")) $("#drawerTitle").textContent = p.name;  // as Show deleted names it (a company by its code), whichever way this was opened
  $("#rs-sub").textContent = `Deleted ${fmtWhen(del.at)}${del.actor ? ` by ${del.actor}` : ""}, in entry ${del.entry}.`;
  $("#rsBody").innerHTML = `<div id="rsErr"></div><div class="st-pb"><div>${esc(p.label)} deleted ${esc(fmtWhen(del.at))}${del.actor ? ` by ${esc(del.actor)}` : ""}, in entry ${esc(del.entry)}${del.reason ? `. Why: ${esc(del.reason)}` : ""}.</div>
      <div class="row tight st-back">${icon("undo")}<span>It comes back as it was when it was deleted, ${p.same_id ? "with the same number." : `as #${esc(p.id)}.`}</span></div>
      ${(p.notes || []).map(n => `<div class="row tight st-back">${icon("help")}<span>${esc(n)}</span></div>`).join("")}</div>
    ${touches ? effectCard(p, "Putting it back also changes", p.kind === "checklist" ? "checklist item" : "reminder") : `<div class="note">Nothing in the months already set up changes.</div>`}
    <label class="field"><span>Why are you putting it back? <span class="req">Required</span></span><input id="pb-why" maxlength="500" autocomplete="off" aria-required="true" aria-describedby="pb-why-err" placeholder="Kept in the audit trail with the change">
      <span class="field-err" id="pb-why-err" role="alert"></span></label>
    <div class="row"><button class="ghost small" type="button" data-hist-open="${esc(p.table)}:${esc(del.key)}" data-hist-title="${esc(p.name || title)}">${icon("history")}History</button></div>`;
  $("#rsActs").innerHTML = `<button type="button" class="ghost" data-su-close="1">Cancel</button><button type="button" class="btn" id="pb-go" data-restore-go="${esc(rowId)}">${icon("undo")}Put it back</button>`;
  watchDrawer();
  document.getElementById("pb-why")?.focus?.({ preventScroll: true });
}
async function restoreGo(rowId, btn) {
  if (restoreGo.busy) return;  // Enter pressed twice: it is put back once
  const inp = $("#pb-why"), err = $("#pb-why-err"), reason = (inp?.value || "").trim();
  if (!reason) {
    if (err) err.innerHTML = `${icon("alert")}Say why you're making this change.`;
    if (inp) { inp.setAttribute("aria-invalid", "true"); inp.focus(); }
    return;
  }
  if (err) err.innerHTML = ""; if (inp?.removeAttribute) inp.removeAttribute("aria-invalid");
  btn.disabled = true; restoreGo.busy = true;
  const here = dialogHere();
  let r;
  try { r = await api(`/api/setup/restore/${rowId}`, { json: { reason } }); }
  catch (e) {
    if (btn.isConnected) btn.disabled = false;
    if (appStopped(e)) throw e;
    if (!here()) return toast(`Put it back: ${changeError(e)}`, true);  // its dialog was closed: another one on show is left alone
    if ($("#rsErr")) $("#rsErr").innerHTML = refusedNote(e.unsure ? changeError(e) : `${e.message} Nothing was changed.`, { title: e.unsure ? "It may not have been put back" : "This can't be put back." });
    return;
  }
  finally { restoreGo.busy = false; }
  if (here()) closeDrawer(true);
  const again = async o => {
    if (["checklist", "reminders", "payees"].includes(r.kind)) await reloadMeta(); else await afterSetupChange(r.kind);
    return render(o);
  };
  toast(`${r.label} put back${r.same_id ? "" : ` as #${r.id}`}`, false, undoOffer(r, () => again));
  return afterSaved(again);
}

// The Overview says when the trail needs attention (changes made outside the app, a records.db behind or rebuilt).
function trailNotice() {
  return pageDraw(null, async page => {
    try {
      const st = await page.read(api("/api/audit/status?quick=1"));
      if (!(st.outside || st.head_behind || st.head_rewritten) || state.view !== "overview" || $("#trailNotice")) return;
      $("#main").insertAdjacentHTML("afterbegin", `<div class="ov-note ov-note-bad noprint" id="trailNotice">${icon("ovWarn")}<div class="ov-note-text"><b>The audit trail needs attention</b>
        <span>${st.outside ? `${st.outside} change(s) were made to the records outside this app.` : "records.db doesn't match the last entry recorded beside it."}</span></div>
        <div class="ov-note-acts"><button type="button" class="ghost" data-view="trail">Open the audit trail</button></div></div>`);
    } catch { page.check(); /* the notice is a convenience; the page works without it */ }
  });
}

