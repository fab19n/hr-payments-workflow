"use strict";
/* ---------------- Backup (slice 9b: design/canvas/Backup.dc.html) ----------------
   Am I backed up (from the audit trail's backup events, /api/backup/status), the encrypted backup with its password checks
   and strength meter, a backup on this PC only behind a question, the documents check, the activity log with who did each,
   the backup folder, the recent backups, the copies made before program updates (review R42) and how to restore. A result is written in its card while the page is on show,
   drawn whole; with the page left or being read again it is said in a message that stays. */
// Backup, with the focus on the password once the page is drawn: it is typed there (Next up's backup row, Mark as filed's offer).
const goToBackupPassword = () => navigate(goPlace("settings"), { fresh: true, then: () => $("#bkPw")?.focus() });
// What the page keeps while it is open: the passwords shown or hidden, the PC-only question open, a backup or check going on.
const BK = { show: false, pcAsk: false, busy: null, docBusy: false, docs: 0, pre: null, preBusy: false };

async function viewSettings(main) { return pageDraw("main", page => backupDraw(page, main)); }
async function backupDraw(page, main) {
  const [log, st] = await page.read(Promise.all([api("/api/activity"), api("/api/backup/status").catch(e => ({ error: e.message }))]));
  BK.pcAsk = false; BK.docs = st.documents ?? 0; BK.pre = st.before_update || null;
  const dir = st.data_dir || state.meta.data_dir;
  main.innerHTML = `<div class="bkp">
    <div class="pg-head"><div class="pg-words"><span class="eyebrow">Records folder · <span class="mono">${esc(dir)}</span></span><h1 id="pg-h1" tabindex="-1">Backup</h1></div></div>
    <div id="bkStatus">${bkStatusHtml(st)}</div>${bkVoucherNote(st)}
    <div class="bkp-cols"><div class="bkp-main">
      <section class="card bkp-enc" aria-labelledby="bk-enc-title"><div class="bkp-card-head"><span class="plate brand">${icon("vault")}</span><div><h2 id="bk-enc-title">Encrypted backup</h2>
          <span class="note">AES-256 zip, opened again and every file checked after it is made</span></div></div>
        <div class="bkp-pw"><label class="field"><span>Password</span><input type="${BK.show ? "text" : "password"}" id="bkPw" autocomplete="new-password" aria-describedby="bkLen"></label>
          <label class="field"><span>Type it again</span><input type="${BK.show ? "text" : "password"}" id="bkPw2" autocomplete="new-password" aria-describedby="bkPw2Err"><span id="bkPw2Err" role="alert"></span></label></div>
        <div class="bkp-meter-box"><div class="bkp-meter" id="bkMeter" aria-hidden="true">${bkMeterBars(0)}</div>
          <div class="bkp-hints"><span id="bkLen" class="bkp-hint">${icon("clock")}At least 12 characters<span class="sr-only"> (not yet)</span></span>
            <span id="bkMatch" class="bkp-hint">${icon("clock")}Both match<span class="sr-only"> (not yet)</span></span>
            <span id="bkStrength">Strength: <b>Not yet</b> <span class="muted">Longer is stronger. A phrase of several words is best.</span></span>
            <button type="button" class="ghost small bkp-show" id="bkShow" aria-pressed="${BK.show}">${icon(BK.show ? "eyeOff" : "eye")}${BK.show ? "Hide passwords" : "Show passwords"}</button></div></div>
        <div class="bkp-warn">${icon("alert")}<span>The password is never saved or logged. Without it the backup cannot be opened. File names inside the zip can be seen without it. Keep people's names out of document file names. Open it with 7-Zip (Windows Explorer cannot open AES zips).</span></div>
        <div class="bkp-go"><button class="btn" id="doBackupEnc" type="button" aria-describedby="bkReason">${icon("lock")}Make encrypted backup</button>
          <span id="bkReason" class="note">Enter a password of at least 12 characters, and type it again.</span></div>
        <div id="setOut" class="bkp-out" tabindex="-1" aria-live="polite"></div>
        <div class="bkp-pc"><button type="button" class="ghost small bkp-link" id="bkPcOpen" aria-expanded="false" aria-controls="bkPcAsk">Backup on this PC only (not encrypted)</button>
          <div id="bkPcAsk" class="bkp-pc-ask" role="group" aria-labelledby="bk-pc-title" hidden><h3 id="bk-pc-title" tabindex="-1">Save without a password?</h3>
            <span>Anyone who can open this PC can read the records in it, staff records and pay included. It stays in the backups folder on this PC and is not copied to the backup folder.</span>
            <div class="row tight"><button class="ghost" id="doBackup" type="button">Save on this PC only</button><button class="ghost" id="bkPcCancel" type="button">Cancel</button></div></div></div>
      </section>
      <section class="card bkp-docs" aria-labelledby="bk-doc-title"><div class="bkp-card-head"><span class="plate brand">${icon("verified")}</span><div><h2 id="bk-doc-title">Documents</h2>
          <span class="note">Compares every uploaded document with the fingerprint taken when it was uploaded.</span></div></div>
        <div><button class="ghost" id="doCheck" type="button">Check documents haven't changed</button></div>
        <div id="docOut" aria-live="polite"></div></section>
      <section class="card bkp-log" aria-labelledby="bk-log-title"><div class="ap-sec-head"><h2 id="bk-log-title">Activity log</h2>
          <span class="note">Everything done in the app, newest first, last 200 lines.</span></div>
        <div class="tbl-wrap"><table><caption class="sr-only">Activity log</caption><thead><tr><th scope="col">When</th><th scope="col">What</th><th scope="col">Who</th></tr></thead><tbody id="bkLog">${bkLogRows(log)}</tbody></table></div></section>
    </div><div class="bkp-side">
      <section class="card bkp-dir" aria-labelledby="bk-dir-title"><div class="row tight">${icon("folder")}<h2 id="bk-dir-title">Backup folder (optional)</h2></div>
        <span class="note" id="bkDirNote">Encrypted backups are also copied here. Only encrypted backups are copied there. If this folder is inside your OneDrive folder, OneDrive uploads it. Leave it empty to copy nowhere.</span>
        <div class="bkp-dir-row"><label class="field"><span class="sr-only">Backup folder</span><input id="bkDir" value="${esc(st.backup_dir ?? state.meta.backup_dir ?? "")}" placeholder="C:\\Users\\you\\OneDrive\\HR-Backup" autocomplete="off" aria-describedby="bkDirNote bkDirMsg"></label>
          <button class="ghost" id="saveBackupDir" type="button">Save folder</button><button class="ghost" id="clearBackupDir" type="button">Clear folder</button></div>
        <div id="bkDirMsg" role="status"></div></section>
      <section class="card bkp-recent" aria-labelledby="bk-rec-title"><div class="ap-sec-head"><h2 id="bk-rec-title">Recent backups</h2></div><div id="bkRecent">${bkRecentHtml(st)}</div></section>
      <section class="card bkp-recent" aria-labelledby="bk-pre-title"><div class="ap-sec-head"><h2 id="bk-pre-title">Copies made before updates</h2></div><div id="bkBefore">${bkBeforeHtml(st)}</div></section>
      <section class="card bkp-restore">${icon("help")}<div><b>Restoring</b> · Close HR Payments, open the zip with 7-Zip (Windows Explorer cannot open AES zips) and type the password, then copy <span class="mono">records.db</span>, <span class="mono">documents</span>, <span class="mono">company-assets</span>, <span class="mono">audit-packs</span>, <span class="mono">exports</span> and <span class="mono">${esc(st.voucher_note || "voucher-numbers (from backup).json")}</span> into <span class="mono">${esc(dir)}</span>. Each backup includes that last file: the highest voucher number given in each series, so no number is given twice after a restore.</div></section>
    </div></div></div>`;
}

// Am I backed up: the newest backup the trail recorded, encrypted or on this PC only (any backup counts, as in Next up), against the
// reminder set in Setup, and whether it was encrypted. The encrypted backup stays the one asked for: when the last one is on this PC
// only, a line says so and when the last encrypted one was (or that there is none yet).
function bkStatusHtml(st) {
  if (st.error) return `<section class="bkp-status grey" aria-labelledby="bk-st-title"><span class="bkp-st-icon">${icon("clock")}</span><div><h2 id="bk-st-title">Not known just now</h2><div class="note">${esc(st.error)}</div></div></section>`;
  // A backup known only from the activity log (made before the audit trail recorded backups) doesn't say whether it was encrypted.
  const last = st.last || st.last_encrypted, enc = !!last?.encrypted, unknown = !!last && last.encrypted == null, day = last ? fmtDate(last.at) : "";
  const how = enc ? "encrypted, every file checked" : unknown ? "as the activity log has it (whether it was encrypted isn't recorded)"
    : "on this PC only (not encrypted)", ago = `${st.days} day${st.days === 1 ? "" : "s"} ago`;
  const [tone, glyph, title, text] = {
    today: ["ok", "verified", "You are backed up", `Last backup today, ${how}.`],
    recent: ["ok", "verified", "You are backed up", `Last backup ${day}, ${how}. That was ${ago}.`],
    stale: ["warn", "alert", `Your last backup is ${st.days} days old`, `It was made on ${day}, ${how}. You asked to be reminded after ${st.every} day${st.every === 1 ? "" : "s"}. Make a new one below.`],
    never: ["bad", "alert", "No backup yet", "If this PC fails, the records and documents would be lost. Make an encrypted backup below."],
    gone: ["bad", "alert", "Your last backup is no longer on this PC", `It was made on ${day}, ${how}, but its file is no longer in the backups folder on this PC and was never copied to a backup folder, so there is nothing to restore from. Make a new one below.`],
  }[st.state] || ["grey", "clock", "", ""];
  // the last one on this PC only: the encrypted backup is still the one to make (it alone can be copied off this PC)
  const pcOnly = last && !enc && !unknown ? (st.last_encrypted ? `Last encrypted backup ${fmtDate(st.last_encrypted.at)}. An encrypted backup can be kept off this PC; make one below.`
    : "No encrypted backup yet. Only an encrypted backup can be kept off this PC; make one below.") : "";
  return `<section class="bkp-status ${tone}" aria-labelledby="bk-st-title"><span class="bkp-st-icon">${icon(glyph)}</span><div><h2 id="bk-st-title">${esc(title)}</h2><div class="note">${esc(text)}</div>${pcOnly ? `<div class="note" id="bkEncNote">${esc(pcOnly)}</div>` : ""}</div>
    <a class="ghost small" href="${esc(addrOf({ view: "setup", sub: "settings" }) || "#")}" data-setup-settings="1">Change the reminder in Setup</a></section>`;
}
// The records folder's note of the highest voucher numbers given is missing though numbers have been given (review R6).
function bkVoucherNote(st) {
  return st.voucher_note_missing ? `<section class="bkp-status warn" id="bkVno" aria-labelledby="bk-vno-title"><span class="bkp-st-icon">${icon("alert")}</span><div><h2 id="bk-vno-title">Voucher number note missing</h2><div class="note">${esc(st.voucher_note_missing)}</div></div></section>` : "";
}
function bkRecentHtml(st) {
  if (st.error) return `<div class="note bkp-none">${esc(st.error)}</div>`;
  if (!st.recent?.length) return `<div class="note bkp-none">${st.last ? `None in the audit trail yet. The last backup, ${esc(fmtDate(st.last.at))}, is known from the activity log below (made before the trail recorded backups).` : "No backups yet."}</div>`;
  return `<ul class="bkp-list">${st.recent.map(b => {
    const enc = !!b.encrypted, bad = !!b.copy_failed, gone = b.exists === false;
    const sub = [fmtWhen(b.at), b.size != null ? pdSize(b.size) : "", enc ? "every file checked" : "saved on this PC only, not copied because it is not encrypted",
      enc && b.copied_to ? `copied to ${b.copied_to}` : "", enc && bad ? "not copied: the copy failed" : "", gone ? "no longer in the backups folder on this PC" : ""].filter(Boolean).join(" · ");
    return `<li class="bkp-rec${bad || gone ? " warn" : enc ? " ok" : ""}">${icon(enc ? (bad || gone ? "alert" : "verified") : "lock")}<div><b>${esc(fmtDate(b.at))} · ${enc ? "encrypted" : "this PC only"}</b><span class="note">${esc(sub)}</span></div></li>`;
  }).join("")}</ul>${st.count > st.recent.length ? `<div class="note bkp-none">${st.count - st.recent.length} older in the audit trail.</div>` : ""}${bkBeforeCount(st)}`;
}
// The copies made before program updates, counted under the recent backups too (review R42): they are listed apart, as
// they are not backups made here and are never encrypted.
function bkBeforeCount(st) {
  const n = st.before_update?.count || 0;
  return n ? `<div class="note bkp-none">Also ${n === 1 ? "1 copy" : `${n} copies`} of the records made before program updates (${esc(pdSize(st.before_update.size))} in all), listed below.</div>` : "";
}
// Copies made before updates (review R42): each with when it was made, its size and how many updates the records in it had,
// said plainly to be a full, unencrypted copy, with Remove (asked first, deleted for good). None is ever removed automatically.
function bkBeforeHtml(st) {
  const b = st.before_update;
  if (st.error || !b) return `<div class="note bkp-none">${esc(st.error || "Not known just now.")}</div>`;
  if (!b.count) return `<div class="note bkp-none">None. Before a program update changes the records, a copy of them is saved in the backups folder and listed here.</div>`;
  const items = b.copies.map(x => {
    const sub = [fmtWhen(x.at), pdSize(x.size), x.version != null ? `records at update ${x.version}` : "", x.newest ? "the newest" : ""].filter(Boolean).join(" · ");
    return `<li class="bkp-rec warn">${icon("lock")}<div><b>${esc(fmtDate(x.at))} · before an update</b><span class="note">${esc(sub)}</span></div>
      <button type="button" class="ghost small" data-bk-pre="${esc(x.name)}" aria-label="Remove the copy made ${esc(fmtWhen(x.at))}">Remove</button></li>`;
  }).join("");
  return `<div class="note bkp-none">${b.count === 1 ? "1 copy" : `${b.count} copies`}, ${esc(pdSize(b.size))} in all. Each is a full copy of the records as they were before a program update, staff records and pay included. They are not encrypted: anyone who can open this PC can read them. Remove the ones you no longer need; the newest is kept unless you remove it.</div>
    <ul class="bkp-list">${items}</ul>`;
}
// Remove a copy made before an update: asked first, naming it; deleted for good. The list and the counts are drawn again.
async function bkBeforeRemove(name) {
  if (BK.preBusy) return;
  const x = BK.pre?.copies?.find(c => c.name === name), when = x ? fmtWhen(x.at) : "";
  const newest = x?.newest ? " It is the newest copy made before an update." : "";
  if (!(await ask(`This copy is deleted for good. It is the full copy of the records saved${when ? ` on ${when}` : ""} before a program update${x ? `, ${pdSize(x.size)}` : ""}.${newest}`,
    { title: "Remove this copy made before an update?", yes: "Remove copy", no: "Cancel", danger: true, tone: "bad", glyph: "trash" }))) return;
  BK.preBusy = true;
  try {
    const r = await api("/api/backup/before-update/remove", { json: { name } });
    BK.pre = r.before_update;
    toast(`Removed the copy made before an update${when ? ` on ${when}` : ""}. It is deleted for good.`);
  } finally { BK.preBusy = false; }
  bkSideRead();
}
const bkLogRows = log => log.map(a => `<tr><td class="mono muted bkp-when">${esc(a.at.replace("T", " ").slice(0, 16))}</td><td>${esc(a.what)}</td><td class="muted">${esc(a.who || "")}</td></tr>`).join("")
  || `<tr><td colspan="3" class="empty">Nothing yet.</td></tr>`;

// The password: 12 characters and a match are the only rules; the meter is guidance (12-15 OK, 16-19 Good, 20 or more Strong).
const bkScore = pw => pw.length < 12 ? 0 : pw.length < 16 ? 2 : pw.length < 20 ? 3 : 4;
const BK_WORDS = ["Too short", "", "OK", "Good", "Strong"];
const bkMeterBars = score => [0, 1, 2, 3].map(i => `<span class="bkp-bar${i < score ? ` on s${score}` : ""}"></span>`).join("");
function bkMeter() {
  const pw = $("#bkPw")?.value || "", pw2 = $("#bkPw2")?.value || "", score = bkScore(pw);
  const lenOk = pw.length >= 12, matchOk = pw.length > 0 && pw === pw2, mismatch = pw2.length > 0 && pw2 !== pw;
  const hint = (id, ok, words) => { const h = $(id); if (h) { h.className = `bkp-hint${ok ? " ok" : ""}`; h.innerHTML = `${icon(ok ? "check" : "clock")}${words}<span class="sr-only"> (${ok ? "done" : "not yet"})</span>`; } };
  if ($("#bkMeter")) $("#bkMeter").innerHTML = bkMeterBars(score);
  hint("#bkLen", lenOk, "At least 12 characters"); hint("#bkMatch", matchOk, "Both match");
  if ($("#bkStrength")) $("#bkStrength").innerHTML = `Strength: <b>${pw ? BK_WORDS[score] : "Not yet"}</b> <span class="muted">Longer is stronger. A phrase of several words is best.</span>`;
  const err = $("#bkPw2Err"), p2 = $("#bkPw2");
  if (err) err.innerHTML = mismatch ? `<span class="field-err">${icon("alert")}The two passwords are not the same</span>` : "";
  if (p2) { if (mismatch) p2.setAttribute("aria-invalid", "true"); else p2.removeAttribute?.("aria-invalid"); }
  const why = lenOk ? (matchOk ? "" : "Type the same password again.") : "Enter a password of at least 12 characters, and type it again.";
  if ($("#bkReason")) $("#bkReason").textContent = BK.busy ? "" : why;
  return why;
}
function bkShowToggle(btn) {
  BK.show = !BK.show;
  for (const id of ["#bkPw", "#bkPw2"]) { const i = $(id); if (i) i.type = BK.show ? "text" : "password"; }
  btn.setAttribute("aria-pressed", String(BK.show)); btn.innerHTML = `${icon(BK.show ? "eyeOff" : "eye")}${BK.show ? "Hide passwords" : "Show passwords"}`;
}
function bkPcToggle(open) {
  BK.pcAsk = open;
  const box = $("#bkPcAsk"), b = $("#bkPcOpen");
  if (box) box.hidden = !open;
  if (b) b.setAttribute("aria-expanded", String(open));
  if (open) $("#bk-pc-title")?.focus?.({ preventScroll: true }); else b?.focus?.({ preventScroll: true });
}

// A result block: tone (ok, warn, bad), a title and words, and buttons.
const bkRes = (tone, title, text, extra = "") => `<div class="ap-res ${tone}"${tone === "bad" ? ` role="alert"` : ""}>${icon(tone === "ok" ? "check" : "alert")}<div><b>${esc(title)}</b>${text ? `<span>${esc(text)}</span>` : ""}${extra}</div></div>`;

// Make a backup: encrypted (with the password typed twice) or on this PC only. The result goes in the card while the page is on show,
// drawn whole; then the status, the recent backups and the log are read again.
async function backupMake(enc) {
  if (BK.busy) return;
  let body = {};
  if (enc) {
    const pw = $("#bkPw")?.value || "";
    if (pw.length < 12 || pw !== ($("#bkPw2")?.value || "")) { const why = bkMeter(); toast(why || "The two passwords are not the same.", true); $(pw.length < 12 ? "#bkPw" : "#bkPw2")?.focus?.(); return; }
    body = { password: pw };
  }
  const here = pageHere(), out = $("#setOut");
  BK.busy = enc ? "enc" : "pc";
  const go = $("#doBackupEnc");
  if (go && enc) { go.disabled = true; go.setAttribute("aria-busy", "true"); go.innerHTML = `<span class="spin" aria-hidden="true"></span>Encrypting, then checking…`; }
  if (out && pageWhole()) out.innerHTML = `<div class="ap-res brand"><span class="spin dark" aria-hidden="true"></span><div><span>${enc ? "Encrypting, then opening it again and checking every file…" : "Saving the backup on this PC…"}</span></div></div>`;
  let r, said, tone, title, text = "";
  try {
    r = await api("/api/backup", { json: body });
    const name = r.name || String(r.file || "").split(/[\\/]/).pop(), size = r.size != null ? ` (${pdSize(r.size)})` : "";
    if (r.warning) [tone, title, text] = ["warn", r.warning, "The copy on this PC is fine and was checked. Check the backup folder, then make another backup."];
    else if (!r.encrypted && r.encrypted !== undefined || !enc) [tone, title, text] = ["warn", "Saved on this PC only", `Saved ${name}${size}. ${r.not_copied ? r.not_copied.replace(/^Saved on this PC only\. /, "") : "It is not encrypted, so it is never copied to a backup folder."} Anyone who can open this PC can read it, staff records and pay included.`];
    else [tone, title, text] = ["ok", "Backup made and checked", r.copied ? `Saved ${name}${size}, opened again with every file checked, and copied to ${r.copied}.` : `Saved ${name}${size} in the backups folder on this PC, opened again with every file checked. No backup folder is set, so it was not copied anywhere.`];
    said = `${title}${text ? ": " + text : ""}`;
  } catch (e) { [tone, title] = ["bad", changeError(e)]; said = title; }
  finally {
    body = null; BK.busy = null;
    if (enc && $("#bkPw")) { $("#bkPw").value = ""; $("#bkPw2").value = ""; }
    const g = $("#doBackupEnc");
    if (g) { g.disabled = false; g.removeAttribute?.("aria-busy"); g.innerHTML = `${icon("lock")}Make encrypted backup`; }
    if (pageWhole() && here()) { bkMeter(); bkPcToggle(false); }
  }
  // Written in its card while the page is still on show; with the page left, or being read again, said in a message that stays.
  const o = here() && pageWhole() ? $("#setOut") : null;
  if (!o) return toast(`Backup: ${said}`, tone === "bad", { ms: 0 });
  o.innerHTML = bkRes(tone, title, text, tone === "bad" ? `<div class="row tight"><button class="ghost small" type="button" id="${enc ? "doBackupEnc" : "doBackup"}">${icon("refresh")}Try again</button></div>`
    : tone === "warn" && r?.warning ? `<div class="row tight"><a class="ghost small" href="#bkDir" data-go-field="bkDir">Check the backup folder</a></div>` : "");
  o.focus?.({ preventScroll: true });
  if (r) bkSideRead();
}
// The status, the recent backups and the log, read again after a backup (only while the page is on show, drawn whole).
function bkSideRead() {
  if (!pageWhole() || state.view !== "settings") return;
  return pageDraw("bk-side", async draw => {
    const [log, st] = await draw.read(Promise.all([api("/api/activity").catch(() => null), api("/api/backup/status").catch(() => null)]));
    if (!pageWhole() || state.view !== "settings") return;
    if (st && !st.error) {
      BK.pre = st.before_update || null;
      if ($("#bkStatus")) $("#bkStatus").innerHTML = bkStatusHtml(st); if ($("#bkRecent")) $("#bkRecent").innerHTML = bkRecentHtml(st);
      if ($("#bkBefore")) $("#bkBefore").innerHTML = bkBeforeHtml(st);
    }
    if (log && $("#bkLog")) $("#bkLog").innerHTML = bkLogRows(log);
  });
}

// The documents check: every stored document against its upload fingerprint, missing and changed named.
async function docsCheck(btn) {
  if (BK.docBusy) return;
  const here = pageHere();
  BK.docBusy = true;
  if (btn?.setAttribute) { btn.disabled = true; btn.setAttribute("aria-busy", "true"); btn.innerHTML = `<span class="spin" aria-hidden="true"></span>Checking ${fmtCount(BK.docs)} documents…`; }
  let r;
  try { r = await api("/api/integrity"); }
  finally {
    BK.docBusy = false;
    const b = $("#doCheck");
    if (b) { b.disabled = false; b.removeAttribute?.("aria-busy"); b.innerHTML = "Check documents haven't changed"; }
  }
  const n = r.problems.length, name = p => p.original_name || p.stored_path;
  const found = n ? `${n} of ${r.checked} documents are missing or changed: ${r.problems.map(name).join(", ")}` : `All ${r.checked} documents match their upload fingerprints.`;
  // Written in its card while the page is on show, drawn whole; with it left, or being read again, said in a message that stays.
  const out = here() && pageWhole() && $("#docOut");
  if (!out) return toast(`Document check: ${found}`, n > 0, { ms: 0 });
  const at = r.at ? `${fmtDate(r.at)}, ${r.at.slice(11, 16)}` : "just now";
  out.innerHTML = n ? bkRes("bad", `${n} of ${r.checked} documents are missing or changed`, "Put them back from a backup, or upload them again.",
    `<ul class="bkp-docs-list">${r.problems.map(p => `<li><b>${esc(name(p))}</b> · ${esc(p.why || "missing or changed")}</li>`).join("")}</ul>`)
    : bkRes("ok", `All ${r.checked} documents match their upload fingerprints`, `Checked ${at}. Nothing has been changed since it was uploaded.`);
}

// The backup folder: saved, or cleared, with the message beside it (a refusal marks the box).
async function backupDir(clear, btn) {
  const inp = $("#bkDir"), msg = $("#bkDirMsg"), here = pageHere();
  const value = clear ? "" : (inp?.value || "");
  if (btn) { btn.disabled = true; btn.setAttribute?.("aria-busy", "true"); }
  const was = btn?.innerHTML;
  if (btn && !clear) btn.innerHTML = `<span class="spin" aria-hidden="true"></span>Saving…`;
  const say = (tone, text) => { if (here() && msg) msg.innerHTML = `<span class="bkp-dir-msg ${tone}">${icon(tone === "ok" ? "check" : "alert")}<span>${esc(text)}</span></span>`; else toast(text, tone !== "ok"); };
  try {
    const r = await api("/api/settings/backup-dir", { json: { backup_dir: value } });
    state.meta.backup_dir = r.backup_dir;
    if (here() && inp) { inp.value = r.backup_dir || ""; inp.removeAttribute?.("aria-invalid"); }
    say("ok", r.backup_dir ? "Backup folder saved" : "Backup folder cleared");
  } catch (e) {
    if (here() && inp) inp.setAttribute("aria-invalid", "true");
    say("bad", changeError(e));
  } finally { if (btn) { btn.disabled = false; btn.removeAttribute?.("aria-busy"); if (was != null) btn.innerHTML = was; } }
}
