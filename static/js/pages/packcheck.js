"use strict";
/* ---- Check this pack (hrp/packcheck.py; the panel of design/canvas/AuditPack.dc.html) ---- */
// The verdict on the file: [tone, glyph, words].
const PACK_FILE = { unchanged: ["ok", "verified", "File unchanged"], changed: ["bad", "alert", "File changed"], missing: ["bad", "alert", "File missing"],
  not_recorded: ["warn", "alert", "Not recorded in the trail"] };
// A trail entry: what it is, and Open in the audit trail (the trail opens on that entry).
const trailEntryLink = id => `<a class="pc-trail" href="${esc(addrOf({ view: "trail", params: { entry: id } }) || "#")}" data-trail-entry="${esc(id)}">Open in the audit trail</a>`;
const entryLink = (id, text, detail = "") => id ? `<details class="pc-x"><summary>${icon("chevronRight", "ap-chev")}${icon("trail")}<span>${esc(text)}</span></summary>
  <div class="pc-x-body">${detail ? `<span>${esc(detail)}</span>` : ""}${trailEntryLink(id)}</div></details>` : "";

// The drawer: whether the file is the one built, what built it, and what changed since in what it reads (grouped, each
// change with its trail entry), then what the check can't tell.
async function openPackCheck(event, file) {
  if (!(await closeDrawer())) return;
  $("#drawer").innerHTML = `<div class="pc-panel"><div class="pc-head"><div class="pd-words"><span class="ap-kicker">Check this pack</span><h2 id="drawerTitle" tabindex="-1">${esc(file || "Audit pack")}</h2></div>
      <button class="ghost small pd-x" id="closeDrawer" type="button" aria-label="Close">${icon("close")}</button></div>
    <div id="pcBody" class="pc-body">${pcLoading()}</div></div>`;
  showDrawer();
  return dialogDraw(dlg => packCheckFill(dlg, event, file));
}
const pcLoading = () => `<div aria-busy="true" class="pc-loading"><span role="status" class="note">Checking the file against the trail…</span>${loadingSkeleton(3, { label: "Checking the pack" })}</div>`;
async function packCheckFill(dlg, event, file) {
  let r;
  try {
    r = await dlg.read(api(event ? `/api/audit-pack/check?event=${encodeURIComponent(event)}`
      : `/api/audit-pack/check?entity=${state.entity}&month=${state.month}&file=${encodeURIComponent(file)}`));
  } catch (e) {
    dlg.check();
    if (!$("#pcBody")) return;
    // Not found: the board's words; any other failure: its own, with Try again either way. Checking changes nothing.
    const none = /no such|not found|404/i.test(e.message || "");
    $("#pcBody").innerHTML = `<div class="ap-res bad" role="alert">${icon("alert")}<div><h3>${none ? "No such audit pack." : "The pack couldn't be checked."}</h3>
      <span>${none ? "The check couldn't find this pack in the audit trail or in the audit packs folder." : esc(errorWords(e))} Nothing was changed.</span>
      <div class="row tight"><button class="ghost" type="button" data-pack-check="${esc(event ?? "")}" data-pack-file="${esc(file || "")}">${icon("refresh")}Try again</button></div></div></div>`;
    return;
  }
  if (!$("#pcBody")) return;
  const p = r.pack, pr = p.printed || {}, [tone, glyph, word] = PACK_FILE[r.file.state] || ["warn", "alert", r.file.state];
  const cover = pr.trail_entry ? `${pr.generated ? `Generated ${esc(pr.generated)}, ` : ""}audit trail entry ${esc(pr.trail_entry)} · check code ${esc(pr.check_code)}${pr.worked_out ? " (worked out from the trail)" : ""}` : "";
  const prog = p.same_program === true ? "Built by the version of the program running now." : p.same_program === false ? "Built by another version of the program." : "";
  const built = r.recorded ? `${esc(fmtWhen(p.at))}${p.actor ? ` by ${esc(p.actor)}` : ""}${p.via ? `, for the ${esc(p.via)}` : ""}` : `File saved ${esc(fmtWhen(p.at))}`;
  const row = (g, x) => `<li class="pc-change"><span class="pc-meta"><span class="mono">${esc(fmtWhen(x.at))}</span><span class="pill ${SRC_TONE[x.source] ?? "grey"}">${esc(x.source_label || "")}</span>${x.actor ? `<span>${esc(x.actor)}</span>` : ""}${x.late ? `<span class="pill warn">Sealed late</span>` : ""}</span>
    ${g.key === "packs" ? `<div class="tr-change"><b>Built ${esc(x.record)}</b></div>` : changeHtml(x)}${x.reason ? `<span class="note">Why: ${esc(x.reason)}</span>` : ""}
    ${entryLink(x.entry, `Entry ${x.entry}`, x.headline || "")}</li>`;
  const groups = r.changes.groups.map(g => `<details class="pc-group"><summary>${icon("chevronRight", "ap-chev")}<span>${esc(g.label)}</span><span class="ap-count">${esc(g.count)}</span></summary>
    <ul class="pc-rows">${g.rows.map(x => row(g, x)).join("")}</ul>${g.more ? `<div class="note">And ${esc(g.more)} more, not listed here.</div>` : ""}</details>`).join("");
  const docs = r.documents.problems.length
    ? `<div class="pc-sec"><h3>Its documents' files now · ${esc(r.documents.problems.length)}</h3><ul class="pc-docs">${r.documents.problems.map(d => `<li>${icon("alert")}<span><b>${esc(d.name)}</b> on ${esc(d.owner)}: ${esc(d.why)}</span></li>`).join("")}</ul></div>`
    : r.documents.checked ? `<div class="pc-docs-ok">${icon("check")}<span>The ${esc(r.documents.checked)} document file${r.documents.checked === 1 ? "" : "s"} it would hold now still match${r.documents.checked === 1 ? "es" : ""} the fingerprint taken at upload.</span></div>` : "";
  $("#pcBody").innerHTML = `<div class="ap-res ${tone}">${icon(glyph)}<div><span class="pill ${tone}">${esc(word)}</span><span>${esc(r.file.text)}</span></div></div>
    <dl class="pc-dl"><dt>Company</dt><dd>${esc(r.company)} · ${esc(r.label)}</dd><dt>Built</dt><dd>${built}</dd>
      ${cover ? `<dt>On its cover</dt><dd>${cover}</dd>` : ""}${prog ? `<dt>Program</dt><dd>${esc(prog)}</dd>` : ""}</dl>
    ${entryLink(p.entry, `Entry ${p.entry}: the pack built`, `Sealed ${fmtWhen(p.at)}${p.actor ? ` by ${p.actor}` : ""}, with the file's fingerprint and what built it.`)}
    <div class="pc-sec"><h3>Since it was built</h3><span class="note">${esc(r.changes.summary)}</span>${groups}</div>${docs}
    <div class="pc-sec"><h3>What this check can't tell</h3><ul class="pc-cannot">${r.cannot_tell.map(t => `<li>${esc(t)}</li>`).join("")}</ul></div>`;
}

// Marks the month on show as filed. With anything still open (Before you print, or the pack not built or out of date)
// it asks first, naming it: a month filed outside the app can still be marked. afterBuild: asked from 'Printed and
// filed?' on the Audit page. Then it offers an encrypted backup (the password is typed on the Backup page).
async function markFiled(afterBuild) {
  // The company and month the button was on. Another page opened while they are looked at: nothing is asked over it and nothing is filed.
  const entity = state.entity, month = state.month, here = pageHere();
  const r = await api(`/api/audit-readiness?entity_id=${entity}&month=${month}`);
  if (!here()) return;
  const name = monthName(month).split(" ")[0];
  if (r.still_open.length && !(await ask(`Still open in ${r.entity.code} ${r.label}:`, { title: `Mark ${name} as filed?`, yes: "File anyway", no: "Go back", tone: "brand", glyph: "pack",
    list: r.still_open.map(text => ({ glyph: "alert", tone: "warn", text })),
    closing: { glyph: "history", text: `Mark it as filed anyway? The list is kept with the filing in the activity log.${afterBuild ? "" : " If this month was already filed outside the app, that is fine."}` } }))) return;
  await api("/api/months/close", { json: { entity_id: entity, month, closed: true } });
  apMine(apKey(entity, month)).notYet = false;
  toast(`${r.label} marked as filed`); await afterSaved(render);
  // The password is typed each time, so a backup is offered, not made.
  if (await ask(`${r.label} is marked as filed. The backup password is typed each time, so the Backup page opens with its password box ready.`, { title: "Make an encrypted backup now?", yes: "Go to Backup", no: "Not now", safe: "yes", tone: "brand", glyph: "vault" })) await goToBackupPassword();
}

// A line of Before you print opens the screen that fixes it, for this company and month: the payment's drawer on the Payments
// register, the item on the Monthly checklist, the Bank statements page on that account, or the SQL page.
function fixIt(where, id) {
  const view = { payment: "entity", task: "checklist", account: "bank", sql: "sql" }[where];
  return goTo({ view, payment_id: where === "payment" ? id : null, task_id: where === "task" ? id : null, account_id: where === "account" ? id : null });
}

// Open in the audit trail: the trail on that entry (and older ones), with the entry opened.
async function openTrailEntry(id) {
  if (!(await closeDrawer())) return;
  state.trail.entryFor = null;  // the trail's draw clears the filters left from before, so none hides the entry (pages/trail.js)
  return navigate({ view: "trail", entity: null, month: state.month, sub: null, id: null, params: { entry: String(id) } }, { fresh: true });
}
