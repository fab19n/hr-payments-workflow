"use strict";
/* ---------------- Account lines on a payment (update 51, hrp/acctlines.py) ----------------
   For a company Kept in SQL Account: in the payment dialog (pd) and in Add payment (np), how the payment is booked in the
   company's chart of accounts, debit and credit. Its own note only: nothing here is posted to SQL or counts in a report.
   - Booked to one account (the everyday choice): two lines, the other being the bank account's account code, for the
     amount, the right way round for money out and money in. They follow the amount as it is typed.
   - Split: the full grid, any number of lines (an employer's expense and two payables against one bank credit).
   - Not yet: no lines. A payment may be saved with none.
   The running Debit, Credit and Difference are shown as it is typed; lines that don't balance are said (and refused by the
   server on Save), lines that don't add up to the amount are only said. Lines filled from an earlier payment or SQL voucher
   say where they came from until they are changed. A bank account with no account code is said, with a link to Setup.
   A filed month shows them read only. The account picker searches the chart by code or name (a datalist).
   The split's grid is a table when its section has the room, else each line is a small block (app.css, @container en); the
   block's own words (.en-lab) are only seen there, the fields' names being in their aria-label. */

const enCharts = {};  // company id -> {accounts: [{code, name}], banks: {account id: code or null}} or "loading"
// The company's chart, read once per dialog opened; then() runs when it arrives.
function enChart(eid, then) {
  const c = enCharts[eid];
  if (c && c !== "loading") return c;
  if (!c && eid) {
    enCharts[eid] = "loading";
    api(`/api/entry/chart?entity=${eid}`).then(r => { enCharts[eid] = r; then?.(); }).catch(() => { delete enCharts[eid]; });
  }
  return null;
}
const enSen = v => { const t = String(v ?? "").trim().replace(/^RM\s*/i, "").replace(/,/g, ""); if (!t) return 0; const n = Number(t); return Number.isFinite(n) ? Math.round(n * 100) : NaN; };
const enCode = s => String(s || "").split(" · ")[0].trim().toUpperCase();
const enName = (eid, code) => { const ch = enCharts[eid]; return ch && ch !== "loading" ? ch.accounts.find(x => x.code === code)?.name || null : null; };
const enShow = (eid, code, name) => { const n = name || enName(eid, code); return code ? (n ? `${code} · ${n}` : code) : ""; };
// (booked debit, booked credit, bank debit, bank credit) in sen, as the server makes them (acctlines.two_lines).
function enTwo(amount, dir) {
  const a = Math.round((Number(amount) || 0) * 100), pos = Math.max(a, 0), neg = Math.max(-a, 0);
  return dir === "in" ? [neg, pos, pos, neg] : [pos, neg, neg, pos];
}
const enMoney = (sen, cur) => `${sen < 0 ? "-" : ""}${money(Math.abs(sen) / 100, cur)}`;

// A draft from what the server gives: a payment's lines (acctlines.view) or Add payment's fill (/api/entry/suggest).
function enDraft(v, eid) {
  v = v || { mode: "none", lines: [] };
  const filled = l => (l.source && l.source !== "typed" ? l.source_note : v.source_note) || null;
  const booked = (v.lines || []).find(l => l.role === "booked");
  return {
    mode: v.mode || "none",
    account: booked ? enShow(eid, booked.code, booked.name) : "",
    description: booked?.description || "",
    note: booked ? filled(booked) : null,
    lines: v.mode === "split" ? (v.lines || []).map(l => ({ account: enShow(eid, l.code, l.name), description: l.description || "",
      debit: l.debit ? Number(l.debit).toFixed(2) : "", credit: l.credit ? Number(l.credit).toFixed(2) : "", note: filled(l) })) : [],
  };
}
// What Save sends (acctlines.build reads it).
function enPayload(D) {
  if (!D || D.mode === "none") return { mode: "none" };
  if (D.mode === "booked") return { mode: "booked", account: enCode(D.account), description: D.description.trim() || null };
  return { mode: "split", lines: D.lines.map(l => ({ account: enCode(l.account), description: l.description.trim() || null,
    debit: String(l.debit).trim() || null, credit: String(l.credit).trim() || null })) };
}
// The payment dialog's lines were changed and not saved.
function enDirty() {
  const S = state.pay;
  return !!(S?.entry && S.entry0 != null && JSON.stringify(enPayload(S.entry)) !== S.entry0);
}

// A payment's saved two-line entry whose bank line is on another code than its bank account's now (the code was changed in
// Setup since): that saved bank line, else null. Save then makes the lines again on the new code (review R23). Only for the
// bank account the lines were saved on: another one chosen in the dialog is a switch, not a changed code (enMoved). A
// booked line saved alone, its bank side waiting, while that bank account has its code now: {missing: true}, and Save makes
// the bank's line (review R37 follow-up).
function enStale(C) {
  if (C.k !== "pd" || C.ro || C.D?.mode !== "booked" || C.view?.mode !== "booked" || !C.bank?.code) return null;
  if (!C.view.bank || C.bank.account_id !== C.view.bank.account_id) return null;
  const lines = C.view.lines || [];
  if (lines.length === 1 && lines[0].role === "booked") return { missing: true };  // its bank side waited, and the bank has its code now
  const saved = lines.find(l => l.role === "bank");
  return saved && enCode(saved.code) !== enCode(C.bank.code) ? saved : null;
}
// A payment's saved two-line entry whose bank line is on another code than the bank account now chosen in the dialog,
// another account than the one the lines were saved on, which has a code: that saved bank line, else null. Saving the new
// account moves the bank's line to its code.
function enMoved(C) {
  if (C.k !== "pd" || C.ro || C.D?.mode !== "booked" || C.view?.mode !== "booked" || !C.bank?.code || enDirty()) return null;
  if (!C.view.bank || C.bank.account_id === C.view.bank.account_id) return null;
  const saved = (C.view.lines || []).find(l => l.role === "bank");
  return saved && enCode(saved.code) !== enCode(C.bank.code) ? saved : null;
}
// The payment dialog's Booked to lines must be saved again for the bank's new code, though nothing was typed.
function enBankStale() {
  return !!(state.pay?.entry && enStale(enCtx("pd")));
}

// The bank account a two-line entry's other line takes: the one chosen, else the company's one account in the currency.
function enBank(eid, aid, given, accounts, cur) {
  if (given && (!aid || given.account_id === aid)) return given;
  if (!aid) {
    const same = (accounts || []).filter(a => (a.currency || "MYR") === (cur || "MYR"));
    if (same.length !== 1) return null;
    aid = same[0].id;
  }
  const a = (accounts || []).find(x => x.id === aid), ch = enCharts[eid];
  const code = ch && ch !== "loading" ? ch.banks[String(aid)] : undefined;   // undefined: not known yet
  return { account_id: aid, label: a?.label || "The bank account", code };
}
// What each editor works with now: its draft, the amount and bank account as typed, its way and currency.
function enCtx(k) {
  if (k === "pd") {
    const p = payOf(state.openPayment), S = state.pay, sel = pdQ("#pf-acct"), amt = pdQ("#pf-amount");
    const aid = sel && sel.tagName === "SELECT" ? (+sel.value || null) : p?.account_id || null;
    const amount = amt ? (amt.value === "" || Number.isNaN(+amt.value) ? null : +amt.value) : p?.amount ?? null;
    return { k, D: S?.entry, eid: state.data.entity.id, dir: p?.direction, cur: p?.currency || "MYR", amount, payDesc: p?.description || "",
      bank: enBank(state.data.entity.id, aid, p?.entry?.bank, pdAccounts(), p?.currency), ro: !!state.data.closed_at, view: p?.entry };
  }
  const N = state.np, e = npEnt(), a = npAcct(), amt = npAmount(pdQ("#ap-amt")?.value);
  return { k, D: N?.entry, eid: e?.id, dir: N?.dir, cur: a?.currency || "MYR", amount: Number.isNaN(amt) ? null : amt,
    payDesc: pdQ("#ap-desc")?.value.trim() || "", bank: e ? enBank(e.id, a?.id || null, null, e.accounts || [], a?.currency) : null, ro: false };
}

// ---------- drawing ----------
function enHtml(k) {
  const C = enCtx(k);
  if (!C.D && !C.ro) return "";
  return `<section class="pd-sec en" id="${k}-en" aria-labelledby="${k}-en-h">${enInner(C)}</section>`;
}
function enInner(C) {
  const { k, D } = C;
  const chart = enChart(C.eid, () => enPaint(k));
  const head = `<div class="pd-sec-h">${icon("books")}<h3 id="${k}-en-h">Account lines</h3></div>`;
  if (C.ro) return head + enReadOnly(C);
  const modes = [["booked", "Booked to one account"], ["split", "Split"], ["none", "Not yet"]];
  const seg = `<div class="seg en-mode" role="group" aria-label="How it is booked">${modes.map(([m, w]) =>
    `<button type="button" id="${k}-en-m-${m}" data-en-k="${k}" data-en-mode="${m}" aria-pressed="${D.mode === m}">${w}</button>`).join("")}</div>`;
  const list = `${k}-en-chart`;
  let body = "";
  if (D.mode === "booked") {
    body = `<div class="en-fields">
      <label class="field"><span>Booked to</span><input id="${k}-en-acct" list="${list}" autocomplete="off" data-en-k="${k}" data-en-f="account"
        value="${esc(D.account)}" placeholder="Search by code or name"></label>
      <label class="field"><span>Line description</span><input id="${k}-en-desc" data-en-k="${k}" data-en-f="description" value="${esc(D.description)}"
        placeholder="${esc(C.payDesc || "The payment's description")}"></label></div>`;
  } else if (D.mode === "split") {
    body = `<div class="tbl-wrap en-wrap"><table class="en-grid en-edit"><thead><tr><th scope="col" class="en-c-a">Account</th><th scope="col" class="en-c-d">Description</th><th scope="col" class="num">Debit</th>
        <th scope="col" class="num">Credit</th><th scope="col" class="en-c-x"><span class="sr-only">Take away</span></th></tr></thead><tbody>
      ${D.lines.map((l, i) => `<tr>
        <td class="en-c-a"><span class="en-lab" aria-hidden="true">Line ${i + 1} · Account</span><input id="${k}-en-a-${i}" class="cell" list="${list}" autocomplete="off" data-en-k="${k}" data-en-i="${i}" data-en-f="account" value="${esc(l.account)}"
          aria-label="Line ${i + 1} account" placeholder="Code or name">${l.note ? `<span class="en-filled">Filled</span>` : ""}</td>
        <td class="en-c-d"><span class="en-lab" aria-hidden="true">Description</span><input id="${k}-en-d-${i}" class="cell" data-en-k="${k}" data-en-i="${i}" data-en-f="description" value="${esc(l.description)}" aria-label="Line ${i + 1} description"
          placeholder="${esc(C.payDesc)}"></td>
        <td class="num en-c-dr"><span class="en-lab" aria-hidden="true">Debit</span><input id="${k}-en-dr-${i}" class="cell num" inputmode="decimal" data-en-k="${k}" data-en-i="${i}" data-en-f="debit" value="${esc(l.debit)}" aria-label="Line ${i + 1} debit"></td>
        <td class="num en-c-cr"><span class="en-lab" aria-hidden="true">Credit</span><input id="${k}-en-cr-${i}" class="cell num" inputmode="decimal" data-en-k="${k}" data-en-i="${i}" data-en-f="credit" value="${esc(l.credit)}" aria-label="Line ${i + 1} credit"></td>
        <td class="en-c-x"><button type="button" class="ghost small pd-icon" data-en-k="${k}" data-en-del="${i}" aria-label="Take line ${i + 1} away">${icon("close")}</button></td></tr>`).join("")}
      </tbody></table></div>
      <button type="button" class="ghost small" id="${k}-en-add" data-en-k="${k}" data-en-add="1">${icon("plus")}Add a line</button>`;
  } else {
    body = `<p class="note">No account lines. A payment can be saved without them; choose Booked to one account or Split when you know.</p>`;
  }
  const opts = chart ? chart.accounts.map(a => `<option value="${esc(a.code)} · ${esc(a.name)}"></option>`).join("") : "";
  return `${head}<p class="note">How it is booked in ${esc(state.meta.entities.find(x => x.id === C.eid)?.code || "the company")}'s chart of accounts, to check against SQL. Nothing here is posted to SQL.</p>
    ${seg}${body}<div id="${k}-en-sum" class="en-sum" aria-live="polite">${enSum(C)}</div><datalist id="${list}">${opts}</datalist>`;
}
// The lines as they come out (a two-line entry worked out from the amount), the running totals and what to know.
function enSum(C) {
  const { D, cur } = C, notes = [];
  let rows = [], dr = 0, cr = 0, bad = false;
  let kept = null;   // the saved bank line, still on another bank's code, when the bank account chosen has no code (or there is none)
  if (D.mode === "booked") {
    const [bd, bc, kd, kc] = enTwo(C.amount, C.dir), code = C.bank?.code;
    const saved = C.k === "pd" && C.view?.mode === "booked" && !enDirty() ? (C.view.lines || []).find(l => l.role === "bank") : null;
    if (saved && (!C.bank || code === null)) kept = saved;
    rows = [[D.account ? enShow(C.eid, enCode(D.account)) : "The account chosen", D.description.trim() || C.payDesc, bd, bc],
      [kept ? enShow(C.eid, kept.code, kept.name) : code ? enShow(C.eid, code) : `${C.bank?.label || "The bank account"}${code === null ? " (no account code)" : ""}`,
        C.payDesc, kd, kc]];
    dr = bd + kd; cr = bc + kc;
    if (!D.account.trim()) notes.push(["warn", "Choose the account it is booked to.", ""]);
    if (kept) notes.push(["warn", `The bank's line is still on ${enShow(C.eid, kept.code, kept.name)}, but ${C.bank
      ? `the payment is now paid from ${C.bank.label}, which has no account code.` : "the payment has no bank account. Choose its bank account, or use Split."}`,
      C.bank ? "setup" : ""]);
    else if (!C.bank) notes.push(["warn", "No bank account is chosen, so the bank's line can't be made. Choose the bank account, or use Split.", ""]);
    else if (C.bank.code === null) notes.push(["warn", `The bank account ${C.bank.label} has no account code, so the bank's line can't be made.`, "setup"]);
    else if (C.bank.code && enCharts[C.eid]?.off_chart?.includes(C.bank.code))  // a typo in Setup (review R15)
      notes.push(["warn", `The bank account ${C.bank.label}'s account code ${C.bank.code} isn't in the chart of accounts, so the bank's line would be on an account the books don't have.`, "setup"]);
    const stale = enStale(C), moved = enMoved(C);
    if (stale?.missing) notes.push(["warn", `The bank's line wasn't made, as ${C.bank.label} had no account code when these lines were saved. Save makes it on ${enShow(C.eid, code)}.`, ""]);
    else if (stale) notes.push(["info", `${C.bank.label}'s account code has changed to ${enShow(C.eid, code)} since these lines were saved (the bank's line is on ${enShow(C.eid, stale.code, stale.name)}). Save makes the bank's line again on the new code.`, ""]);
    else if (moved) notes.push(["info", `The bank's line is on ${enShow(C.eid, moved.code, moved.name)} and will move to ${enShow(C.eid, code)} (${C.bank.label}'s code) when you save.`, ""]);
    if (C.amount == null) notes.push(["info", "The amount isn't known yet: the two lines follow it once it is.", ""]);
  } else if (D.mode === "split") {
    for (const l of D.lines) {
      const d = enSen(l.debit), c = enSen(l.credit);
      if (Number.isNaN(d) || Number.isNaN(c)) { bad = true; continue; }
      dr += d; cr += c;
    }
    if (bad) notes.push(["warn", "Write each amount as a number, like 1250.00.", ""]);
    if (dr !== cr) notes.push(["warn", `The lines don't balance: a difference of ${enMoney(Math.abs(dr - cr), cur)}. They can't be saved until they do.`, ""]);
    else if (C.amount != null && dr !== Math.abs(Math.round(C.amount * 100)) && dr) notes.push(["info", `The lines add up to ${enMoney(dr, cur)}, but the amount is ${money(C.amount, cur)}.`, ""]);
  }
  const filled = D.mode === "booked" ? D.note : D.mode === "split" ? D.lines.find(l => l.note)?.note : null;
  if (filled) notes.unshift(["info", filled + ". Change it if it isn't right.", ""]);
  // a line on another bank account's code (the bank's line left behind, a split copied from a payment paid from another bank)
  const said = C.k === "pd" ? (C.view && !enDirty() ? C.view.notes || [] : []) : (C.D === state.np?.entry && !state.np?.enTyped ? state.np?.enNotes || [] : []);
  for (const n of said) if (n.kind === "bank_other" || (n.kind === "bank_differs" && !kept)) notes.push(["warn", n.text, ""]);
  if (C.k === "np" && D.mode === "split" && state.np?.enHidden && !state.np?.enTyped)
    notes.push(["info", "The amounts aren't shown here, as they come from an earlier pay or zakat payment. They're copied when you save.", ""]);
  const preview = rows.length ? `<table class="en-grid en-preview"><thead><tr><th scope="col">Account</th><th scope="col">Description</th><th scope="col" class="num">Debit</th><th scope="col" class="num">Credit</th></tr></thead>
      <tbody>${rows.map(r => `<tr><td>${esc(r[0])}</td><td class="muted">${esc(r[1])}</td><td class="num">${r[2] ? esc(enMoney(r[2], cur)) : ""}</td><td class="num">${r[3] ? esc(enMoney(r[3], cur)) : ""}</td></tr>`).join("")}</tbody></table>` : "";
  const tot = D.mode === "none" ? "" : `<dl class="en-tot"><div><dt>Debit</dt><dd>${esc(enMoney(dr, cur))}</dd></div><div><dt>Credit</dt><dd>${esc(enMoney(cr, cur))}</dd></div>
      <div class="${dr === cr ? "" : "off"}"><dt>Difference</dt><dd>${esc(enMoney(dr - cr, cur))}</dd></div></dl>`;
  return preview + tot + notes.map(enNote).join("");
}
function enNote([kind, text, link]) {
  const to = link === "setup" ? ` <a href="${esc(addrOf({ view: "setup", sub: "accounts" }) || "#/")}">Set it in Setup › Bank accounts</a>, or use Split.` : "";
  return `<div class="en-note ${kind}" role="note">${icon(kind === "warn" ? "alert" : "books")}<span>${esc(text)}${to}</span></div>`;
}
// A filed month: the lines as saved, read only.
function enReadOnly(C) {
  const v = C.view || { lines: [], totals: { debit: 0, credit: 0, difference: 0 }, notes: [] }, cur = C.cur;
  if (!v.lines.length) return `<p class="note">No account lines. Read only: the month is filed.</p>`;
  return `<table class="en-grid en-preview"><thead><tr><th scope="col">Account</th><th scope="col">Description</th><th scope="col" class="num">Debit</th><th scope="col" class="num">Credit</th></tr></thead>
    <tbody>${v.lines.map(l => `<tr><td>${esc(enShow(C.eid, l.code, l.name))}</td><td class="muted">${esc(l.description || C.payDesc)}</td>
      <td class="num">${l.debit ? esc(money(l.debit, cur)) : ""}</td><td class="num">${l.credit ? esc(money(l.credit, cur)) : ""}</td></tr>`).join("")}</tbody></table>
    <dl class="en-tot"><div><dt>Debit</dt><dd>${esc(money(v.totals.debit, cur))}</dd></div><div><dt>Credit</dt><dd>${esc(money(v.totals.credit, cur))}</dd></div>
      <div><dt>Difference</dt><dd>${esc(money(v.totals.difference, cur))}</dd></div></dl>
    ${(v.notes || []).filter(n => n.kind !== "no_code" && n.kind !== "no_bank").map(n => enNote(["info", n.text, ""])).join("")}
    <p class="note">Read only: the month is filed.</p>`;
}
// Draws an editor again in place (a choice changed, a line added or taken away); the rest of the dialog stays as it is.
function enPaint(k, focus) {
  const box = pdQ(`#${k}-en`);
  if (!box) return;
  const C = enCtx(k);
  if (!C.D && !C.ro) return;
  box.innerHTML = enInner(C);
  if (focus) pdFocus(focus);
}
// The totals and notes only, as something is typed (the fields keep their focus).
function enRefresh(k) {
  const sum = pdQ(`#${k}-en-sum`), C = enCtx(k);
  if (sum && C.D && !C.ro) sum.innerHTML = enSum(C);
}

// ---------- what it does ----------
function enEdited(k) {
  if (k === "np" && state.np) state.np.enTyped = true;
  enRefresh(k);
  if (k === "pd") pdLive();
}
function enClick(ds) {
  const k = ds.enK, C = enCtx(k), D = C.D;
  if (!D || C.ro) return;
  if (ds.enMode) {
    if (D.mode === ds.enMode) return;
    if (ds.enMode === "split" && !D.lines.length) {
      const [bd, bc, kd, kc] = enTwo(C.amount, C.dir), f = s => s ? (s / 100).toFixed(2) : "";
      D.lines = D.mode === "booked" && D.account.trim()
        ? [{ account: D.account, description: D.description, debit: f(bd), credit: f(bc), note: null },
          { account: C.bank?.code ? enShow(C.eid, C.bank.code) : "", description: "", debit: f(kd), credit: f(kc), note: null }]
        : [{ account: "", description: "", debit: "", credit: "", note: null }, { account: "", description: "", debit: "", credit: "", note: null }];
    }
    D.mode = ds.enMode; D.note = null;
    for (const l of D.lines) l.note = null;
    enPaint(k, `#${k}-en-m-${ds.enMode}`);
  } else if (ds.enAdd) {
    D.lines.push({ account: "", description: "", debit: "", credit: "", note: null });
    enPaint(k, `#${k}-en-a-${D.lines.length - 1}`);
  } else if (ds.enDel != null) {
    D.lines.splice(+ds.enDel, 1);
    enPaint(k, `#${k}-en-add`);
  }
  enEdited(k);
}
// Add payment: the lines a payment like this one would get (the server's fill), shown until any is changed by hand.
function npEntrySuggest() {
  const N = state.np, e = npEnt();
  if (!N || !e?.uses_sql || N.enTyped) return;
  const ask = N.enAsk = (N.enAsk || 0) + 1, a = npAcct(), amt = npAmount(pdQ("#ap-amt")?.value);
  const q = new URLSearchParams({ entity: e.id, category: pdQ("#ap-cat")?.value || "", direction: N.dir, description: pdQ("#ap-desc")?.value.trim() || "",
    account_id: a ? a.id : "", due_date: pdQ("#ap-due")?.value || "", amount: amt == null || Number.isNaN(amt) ? "" : amt });
  api(`/api/entry/suggest?${q}`).then(r => {
    if (state.np !== N || N.enAsk !== ask || N.enTyped) return;
    N.entry = enDraft(r && r.mode !== "none" ? { ...r, lines: (r.lines || []).map(l => ({ ...l, source: r.source, source_note: r.source_note })) } : null, e.id);
    N.enNotes = r?.notes || []; N.enHidden = !!r?.amounts_hidden;
    enPaint("np");
  }).catch(() => { /* nothing filled: the editor stays as it is */ });
}
let enSuggestTimer = null;
function npEntrySoon() { clearTimeout(enSuggestTimer); enSuggestTimer = setTimeout(npEntrySuggest, 250); }
// Add payment's editor box, drawn for the company chosen (none for a company kept here).
function npEntryBox() {
  const N = state.np, box = pdQ("#np-en-box"), e = npEnt();
  if (!N || !box) return;
  if (!e?.uses_sql) { box.innerHTML = ""; return; }
  if (!N.entry) N.entry = enDraft(null, e.id);
  box.innerHTML = enHtml("np");
  npEntrySoon();
}

if (document.addEventListener) {
  document.addEventListener("input", ev => {
    const t = ev.target, ds = t.dataset || {};
    if (ds.enK && ds.enF) {
      const C = enCtx(ds.enK);
      if (!C.D) return;
      if (ds.enI != null) { const l = C.D.lines[+ds.enI]; if (l) { l[ds.enF] = t.value; l.note = null; } }
      else { C.D[ds.enF] = t.value; C.D.note = null; }
      return enEdited(ds.enK);
    }
    if (t.id === "pf-amount") enRefresh("pd");
    if (t.id === "ap-amt") enRefresh("np");
    if (t.id === "ap-desc" || t.id === "ap-due") npEntrySoon();
  });
  document.addEventListener("change", ev => {
    const t = ev.target;
    if (t.id === "pf-acct") enRefresh("pd");
    if (t.id === "ap-acct" || t.id === "ap-cat") { enRefresh("np"); npEntrySoon(); }
    if (t.id === "ap-co") { if (state.np) { state.np.entry = null; state.np.enTyped = false; state.np.enNotes = []; state.np.enHidden = false; } npEntryBox(); }
  });
}
