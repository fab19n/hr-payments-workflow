"use strict";
/* ---------------- Accounting › Customers and suppliers ---------------- */
// Who owes the company and whom it owes (hrp/receivables.py, slice 7: BooksParties.dc.html), a page of its own: per
// debtor or creditor control account, one line per customer's or supplier's code, aged at the To date (the as-at day),
// the totals checked against the control account in the trial balance, and each code's statement. Every amount is what is
// owed (a customer owes the company, the company owes a supplier); a figure in brackets is the other way round. The
// Overview's Customers overdue and Suppliers due cards open it filtered (filter=overdue, filter=due), listing exactly what
// the card counts (receivables.view, slice 1's rule: older than 30 days; a balance from before tracking is never overdue
// and is shown apart). Read-only. The period bar, the Excel link and the document pop-up are Books' (pages/books.js).
const AR_AGE = ["current", "d31_60", "d61_90", "over_90"];
const PT_STEP = 25;  // 25 rows at a time
const PT_FAIL = "The balances couldn't be worked out: the server stopped with an error. Nothing was changed. Try again; if it keeps happening, restart the app.";

async function viewParties(main) {
  const e = ent(), P = state.parties;
  if (!e) { main.innerHTML = `<div class="card"><div class="note">Add a company in Setup first.</div></div>`; return; }
  if (P.entity !== state.entity) Object.assign(P, { entity: state.entity, from: null, to: null, party: null, limit: PT_STEP, open: null, data: null });
  const intro = "Who owes the company and whom it owes: each customer's and supplier's balance, aged at the To date, and a statement for each. "
    + (e.uses_sql ? "Worked out from the openings SQL printed and the account lines of SQL's GL Journal of Transaction; nothing on this page can be changed." : "Worked out from what is posted here; nothing on this page can be changed.");
  main.innerHTML = `<div class="bk pt" id="booksView">${bkHead("Customers and suppliers", intro)}${bkBar({ from: P.from, to: P.to, label: "Period" })}
    <div id="booksBody">${bkLoading("Loading the balances")}</div><div class="sr-only" role="status" id="bk-say"></div></div>`;
  await drawParties();
}

const ptQuery = () => { const P = state.parties; return `entity=${state.entity}${P.from ? `&from=${P.from}` : ""}${P.to ? `&to=${P.to}` : ""}`; };
// The view the address asks for, when it fits the side: Customers overdue (customers) or Suppliers due (suppliers).
const ptView = () => { const P = state.parties; return P.filter === "overdue" && P.side === "customers" ? "overdue" : P.filter === "due" && P.side === "suppliers" ? "due" : null; };

function drawParties({ saved = false } = {}) { return pageDraw("books", page => partiesDraw(page, saved || page.saved)); }
async function partiesDraw(page, saved) {
  const P = state.parties, body = $("#booksBody");
  if (!body) return;
  body.innerHTML = bkLoading("Loading the balances");
  bkExcel(null);
  try {
    const v = ptView();
    const d = await page.read(P.party ? api(`/api/books/party?${ptQuery()}&code=${encodeURIComponent(P.party)}`)
      : api(`/api/books/parties?${ptQuery()}&side=${P.side}${v ? `&view=${v}` : ""}`));
    if (!$("#booksBody")) return;
    P.from = d.from; P.to = d.to; P.data = d;
    partiesPaint();
    bkDatesBack(P.from, P.to);
    const q = `entity_id=${state.entity}${P.from ? `&from=${P.from}` : ""}${P.to ? `&to=${P.to}` : ""}`;
    bkExcel(P.party || (d.has_books === false && !ent()?.uses_sql) ? null : `/api/export/books/customers-and-suppliers.xlsx?${q}&side=${P.side}${v && d.view ? `&view=${v}&as_at=${d.view.as_at}` : ""}`);
  } catch (err) {
    page.check();
    if (saved) { body.innerHTML = errorState({ body: SAVED_NOT_READ, retry: "saved", nothingChanged: false }); return false; }
    if (appStopped(err)) throw err;
    body.innerHTML = P.party && err.status && err.status < 500
      ? `<section class="banner warn" role="alert">${icon("alert")}<span>${esc(err.message)}</span> <button type="button" class="ghost small" data-bk-party-back="1">All ${P.side === "suppliers" ? "suppliers" : "customers"}</button></section>`
      : bkFailHtml(err, PT_FAIL);
  }
}
function partiesPaint() {
  const P = state.parties, body = $("#booksBody"), e = ent();
  if (!body || !P.data) return;
  if (!P.party && !e?.uses_sql && P.data.has_books === false) { body.innerHTML = ptNoBalances(e); return; }
  body.innerHTML = P.party ? partyHtml(P.data) : partiesHtml(P.data);
}

// No balances: a company kept here with nothing posted in its books (the Overview's two cards read the same). Books for a
// company kept here come later (review R54): it says so plainly, with no button to Sales or Purchases, which aren't built yet.
function ptNoBalances(e) {
  return `<section class="state" aria-labelledby="bp-nb-h">${stPlate("users", "mute")}<h2 id="bp-nb-h">No balances</h2>
    <p>${esc(e.name)} is kept here. Books for a company kept here come later, with the Sales and Purchases pages, which aren't built yet: until then no customer's or supplier's balance is kept for it. Its customers and suppliers can be entered in Setup meanwhile.</p>
    <div class="state-actions"><button type="button" class="ghost" data-pt-setup="parties">Customers and suppliers in Setup</button></div></section>`;
}

// The list: the side's control accounts, each with its codes (25 at a time), totals and the check against the trial balance.
function partiesHtml(d) {
  const P = state.parties || { side: "customers" }, sup = P.side === "suppliers";
  const who = sup ? "supplier" : "customer", whos = sup ? "suppliers" : "customers";
  const V = d.view && d.view.side === P.side ? d.view : null, filt = V ? (sup ? "due" : "overdue") : null;
  const sides = `<div class="seg" role="group" aria-label="Customers or suppliers">
      <button type="button" id="bp-side-customers" data-bk-side="customers" aria-pressed="${!sup}">Customers</button>
      <button type="button" id="bp-side-suppliers" data-bk-side="suppliers" aria-pressed="${sup}">Suppliers</button></div>`;
  const head = `<div class="row spread bk-h"><h2 id="bp-h2" tabindex="-1">${sup ? "Suppliers" : "Customers"}, ${esc(fmtDate(d.from))} to ${esc(fmtDate(d.to))}</h2>${sides}</div>`;
  if (!d.controls.length) return `${fsBanner(null, "Nothing listed", d.text)}${head}${bkNotes(d.notes)}`;
  // what the view counts for a code: overdue (and, for suppliers, due soon); a code it doesn't list counts nothing
  const part = code => (V && V.codes[code]) || { overdue_sen: 0, due_sen: 0, before_tracking_sen: 0 };
  const inView = r => !V || (part(r.code).overdue_sen + part(r.code).due_sen) > 0;
  const bf = d.controls.some(c => c.totals.ageing.brought_forward);
  const ages = AR_AGE.concat(bf ? ["brought_forward"] : []);
  const words = Object.fromEntries(d.buckets.map(b => [b.key, b.key === "brought_forward" ? "Before tracking" : b.words]));
  const head2 = `<tr><th scope="col">Code</th><th scope="col">Name</th><th scope="col" class="num">Opening</th><th scope="col" class="num">Invoiced</th><th scope="col" class="num">${sup ? "Paid" : "Received"}</th><th scope="col" class="num">Other</th><th scope="col" class="num">Closing</th>${ages.map(k => `<th scope="col" class="num ar-age">${esc(words[k])}</th>`).join("")}</tr>`;
  const ageCells = r => r.credit ? `<td colspan="${ages.length}" class="ar-age"><span class="pill grey">In credit</span> <span class="muted">paid in advance or overpaid</span></td>`
    : r.ageing ? ages.map(k => `<td class="num ar-age" data-label="${esc(words[k])}">${rmCell(r.ageing[k])}</td>`).join("") : `<td colspan="${ages.length}" class="ar-age muted">—</td>`;
  const viewNote = r => {
    if (!V) return "";
    const x = part(r.code), bits = [];
    if (filt === "overdue") bits.push(`Older than 30 days: ${rmPlain(x.overdue_sen)}`);
    else { if (x.overdue_sen) bits.push(`Overdue: ${rmPlain(x.overdue_sen)}`); if (x.due_sen) bits.push(`Due in the next ${V.within} days: ${rmPlain(x.due_sen)}`); }
    if (x.before_tracking_sen) bits.push(`Before tracking (never overdue): ${rmPlain(x.before_tracking_sen)}`);
    return `<div class="note">${esc(bits.join("; "))}</div>`;
  };
  const row = (r, i) => `<tr id="bp-row-${i}" tabindex="-1"><td><button type="button" class="linkish mono" data-bk-party="${esc(r.code)}" title="Open the statement of ${esc(r.code)}">${esc(r.code)}</button></td>
    <td>${r.own ? `<span class="muted">${esc(r.name_words || "")}</span>` : esc(r.name || "")}${!r.own && r.name_from !== "party" ? ` <span class="pill warn" title="Not in Setup › Customers and suppliers: named ${r.name_from === "chart" ? "from the chart of accounts" : r.name_from === "printed" ? "as SQL printed it" : "by nobody yet"}">Not in Setup</span>` : ""}${bkNotes(r.notes)}${viewNote(r)}</td>
    <td class="num" data-label="Opening">${fsAmt(r.opening_sen)}</td><td class="num" data-label="Invoiced">${rmCell(r.invoiced_sen)}</td><td class="num" data-label="${sup ? "Paid" : "Received"}">${r.received_sen ? fsAmt(r.received_sen) : ""}</td><td class="num" data-label="Other">${r.other_sen ? fsAmt(r.other_sen) : ""}</td>
    <td class="num" data-label="Closing"><b>${fsAmt(r.closing_sen)}</b></td>${ageCells(r)}</tr>`;
  const sum = (rs, k) => rs.some(r => r[k] == null) ? null : rs.reduce((a, r) => a + r[k], 0);
  let shownAll = 0;
  const ctl = c => {
    const matched = c.rows.filter(inView), lim = Math.max(P.limit || PT_STEP, PT_STEP), shown = matched.slice(0, lim);
    const start = shownAll; shownAll += shown.length;
    const aged = matched.filter(r => r.ageing && !r.credit), noAge = matched.some(r => !r.ageing && !r.credit);
    const T = V ? { opening_sen: sum(matched, "opening_sen"), invoiced_sen: sum(matched, "invoiced_sen"), received_sen: sum(matched, "received_sen"), other_sen: sum(matched, "other_sen"),
      closing_sen: sum(matched, "closing_sen"), ageing: Object.fromEntries(ages.map(k => [k, aged.reduce((a, r) => a + (r.ageing[k] || 0), 0)])) } : c.totals;
    const ageTot = k => noAge ? "—" : rmPlain(T.ageing[k]);
    const more = matched.length > PT_STEP ? `<div class="row bk-more"><span role="status">${lim < matched.length ? `Showing ${lim} of ` : "Showing all "}${matched.length} ${matched.length === 1 ? who : whos}</span>${lim < matched.length ? `<button type="button" class="ghost" id="bp-more" data-pt-more="1">Show ${Math.min(PT_STEP, matched.length - lim)} more</button>` : ""}</div>` : "";
    return `<div class="card-in"><div class="row spread"><h3><button type="button" class="linkish mono" data-bk-acct="${esc(c.code)}" title="Open the ledger of ${esc(c.code)}">${esc(c.code)}</button> ${esc(c.name || "")}</h3>
      ${c.ties === true ? `<span class="pill ok">Ties to the trial balance</span>` : c.ties === false ? `<span class="pill bad">Doesn't tie</span>` : `<span class="pill grey">Can't be checked</span>`}</div>
    <div class="tbl-wrap"><table class="fs ar"><caption class="sr-only">${sup ? "Suppliers" : "Customers"} under ${esc(c.code)} ${esc(c.name || "")}${filt ? (filt === "overdue" ? ", overdue only" : ", due and overdue only") : ""}</caption><thead>${head2}</thead><tbody>${shown.map((r, i) => row(r, start + i)).join("")}
      <tr class="fs-sub"><td colspan="2">${V ? "Total of those shown" : "Total"}</td><td class="num">${fsAmt(T.opening_sen)}</td><td class="num">${rmPlain(T.invoiced_sen)}</td><td class="num">${fsAmt(T.received_sen)}</td><td class="num">${fsAmt(T.other_sen)}</td><td class="num">${fsAmt(T.closing_sen)}</td>${ages.map(k => `<td class="num ar-age">${ageTot(k)}</td>`).join("")}</tr>
      ${V ? "" : `<tr class="fs-line"><td colspan="2">${esc(c.code)} in the trial balance</td><td class="num">${fsAmt(c.tb.opening_sen)}</td><td class="num" colspan="3">${esc(`Moved ${fsAmt(c.tb.moved_sen)}`)}</td><td class="num">${fsAmt(c.tb.closing_sen)}</td><td colspan="${ages.length}" class="ar-age">${c.totals.in_credit_sen ? `<span class="muted">In credit: ${esc(fsAmt(c.totals.in_credit_sen))}</span>` : ""}</td></tr>`}
    </tbody></table></div>${more}<p class="note">${esc(bkDates((V ? `The check against the trial balance counts every ${who}, not only those shown. ` : "") + c.text))}</p></div>`;
  };
  let strip = "";
  if (V) {
    // the card's own figures, as at the day it counts (today, or the To date given), never a count of the rows shown
    const card = V.card, n = card.overdue_count;
    const bt = card.before_tracking_sen ? ` Balances from before tracking (${rmPlain(card.before_tracking_sen)}) are shown apart, never as overdue.` : "";
    const text = filt === "overdue"
      ? `As at ${fmtDate(V.as_at)}, as the Overview's Customers overdue card counts them: ${n} ${n === 1 ? "balance" : "balances"}, ${rmPlain(card.overdue_sen)}. Customers with nothing older than 30 days are hidden.${bt}`
      : `As at ${fmtDate(V.as_at)}, as the Overview's Suppliers due card counts them: overdue ${rmPlain(card.overdue_sen)} (${plural(card.overdue_count, "bill")}), due in the next ${V.within} days ${rmPlain(card.due_sen)}${card.due_count ? ` (${plural(card.due_count, "bill")})` : ""}. Setup holds no supplier terms, so a bill is taken as due 30 days after its date, as the ageing has it.${bt}`;
    strip = `<div class="banner brand bp-filter" role="status">${icon("filter")}<div><b>${filt === "overdue" ? "Customers overdue: older than 30 days" : `Suppliers due: overdue and due in the next ${V.within} days`}</b><span>${esc(text)}</span></div>
      <button type="button" class="ghost small" id="bp-fclear" data-pt-fclear="1">Show all ${whos}</button></div>`;
  }
  return `${fsBanner(d.ties, d.ties === true ? "Ties to the control accounts" : d.ties === false ? "Doesn't tie to the control accounts" : "Not fully checked", d.text)}
    ${head}${strip}
    <p class="note">Each amount is what is owed: ${sup ? "what the company owes the supplier" : "what the customer owes the company"}; a figure in brackets is the other way round. Invoiced is what the ${sup ? "purchase" : "sales"} book added, ${sup ? "paid" : "received"} what the bank book took off, other everything else (credit notes, journals). The ageing is at ${esc(fmtDate(d.aged_at || d.to))}${V && d.aged_at && d.aged_at !== d.to ? `, the day the card counts at` : ""}.</p>
    <p class="note">${esc(d.ageing_note)}</p>
    ${d.controls.map(ctl).join("")}
    ${bkNotes(d.notes)}`;
}

// One customer's or supplier's statement: every line with its running balance, and what is still open, aged.
function partyHtml(d) {
  const P = state.parties || {}, sup = d.side === "suppliers", own = d.code === d.control;
  const words = Object.fromEntries(d.buckets.map(b => [b.key, b.key === "brought_forward" ? "Before tracking" : b.words]));
  const doc = (r, k) => {
    if (r.doc_no == null) return "";
    if (r.origin !== "sql") return `<span class="mono">${escNb(r.doc_no)}</span>`;
    const key = `${k}|${r.doc_no}`;
    return bkDocBtn(r.doc_no, key, P.open === key && !!state.bkDocs?.[r.doc_no]);
  };
  const opened = (r, k, span) => r.origin === "sql" && P.open === `${k}|${r.doc_no}` && state.bkDocs?.[r.doc_no] ? bkDocRow(span, state.bkDocs[r.doc_no]) : "";
  const owed = d.owed_sen == null ? "unknown" : d.credit ? `${rmPlain(Math.abs(d.owed_sen))} in credit (paid in advance or overpaid)` : d.owed_sen === 0 ? "nothing" : rmPlain(d.owed_sen);
  const ageRow = d.ageing && !d.credit ? Object.keys(d.ageing).filter(k => k !== "brought_forward" || d.ageing[k]).map(k => `<span class="pill grey">${esc(words[k])}: ${esc(rmPlain(d.ageing[k]))}</span>`).join(" ") : "";
  return `<div class="row spread bk-h"><h2 id="bp-h2" tabindex="-1"><span class="mono">${esc(d.code)}</span> ${esc(d.name || "")}${d.name_from !== "party" && !own ? ` <span class="pill warn">Not in Setup</span>` : ""}</h2>
      <button class="ghost small" type="button" id="bp-back" data-bk-party-back="1">All ${sup ? "suppliers" : "customers"}</button></div>
    <p class="note">${own ? "" : `${sup ? "Supplier" : "Customer"} under <button type="button" class="linkish mono" data-bk-acct="${esc(d.control)}" title="Open the ledger of ${esc(d.control)}">${esc(d.control)}</button> ${esc(d.control_name || "")}. `}${sup ? "Owed to them" : "Owed by them"} at ${esc(fmtDate(d.to))}: ${esc(owed)}.</p>
    <div class="tbl-wrap bk-wide"><table class="books-ledger"><caption class="sr-only">Statement of ${esc(d.code)}</caption><thead><tr><th scope="col">Date</th><th scope="col">Doc No</th><th scope="col">Book</th><th scope="col">Description</th><th scope="col" class="num">Debit</th><th scope="col" class="num">Credit</th><th scope="col" class="num">Balance</th></tr></thead><tbody>
      <tr class="books-open"><td>${esc(shortDate(d.from))}</td><td></td><td></td><td>Opening balance</td><td></td><td></td><td class="num">${drCr(d.opening_sen)}</td></tr>
      ${d.rows.map(r => `<tr><td>${esc(shortDate(r.date))}</td><td>${doc(r, "s")}</td><td>${esc(BOOK_NAMES[r.book] || r.book || "")}</td><td>${esc(r.description || "")}</td><td class="num">${rmCell(r.dr_sen)}</td><td class="num">${rmCell(r.cr_sen)}</td><td class="num">${drCr(r.balance_sen)}</td></tr>${opened(r, "s", 7)}`).join("")}
      <tr class="books-open"><td>${esc(shortDate(d.to))}</td><td></td><td></td><td>Closing balance</td><td></td><td></td><td class="num">${drCr(d.closing_sen)}</td></tr>
    </tbody></table></div>
    <h3>Still open at ${esc(fmtDate(d.to))}</h3>
    ${ageRow ? `<div class="row">${ageRow}</div>` : ""}
    ${d.credit ? `<p class="note">In credit, so nothing is aged.</p>` : d.open_items.length ? `<div class="tbl-wrap"><table class="books-ledger"><caption class="sr-only">Still open at ${esc(fmtDate(d.to))}</caption><thead><tr><th scope="col">Date</th><th scope="col">Doc No</th><th scope="col">Description</th><th scope="col" class="num">Invoice</th><th scope="col" class="num">Still open</th><th scope="col" class="num">Days</th><th scope="col">Age</th></tr></thead><tbody>
      ${d.open_items.map(i => `<tr><td>${esc(shortDate(i.date))}</td><td>${doc(i, "o")}</td><td>${esc(i.description || "")}</td><td class="num">${rmPlain(i.amount_sen)}</td><td class="num">${rmPlain(i.open_sen)}</td><td class="num">${i.days == null ? "" : esc(i.days)}</td><td>${esc(i.bucket === "brought_forward" ? "Before tracking" : i.bucket_words)}</td></tr>${opened(i, "o", 7)}`).join("")}
    </tbody></table></div>` : `<p class="note">Nothing is open.</p>`}
    <p class="note">${esc(d.ageing_note)}</p>
    ${bkNotes(d.notes)}`;
}

/* ---------- this page's own listeners ---------- */
document.addEventListener("click", ev => {
  const t = ev.target?.closest?.("button, a");
  if (!t || state.view !== "parties") return;
  const ds = t.dataset || {}, P = state.parties, say = w => { const s = $("#bk-say"); if (s) s.textContent = w; };
  if (ds.bkSide) {
    if (ds.bkSide === P.side) return;
    Object.assign(P, { side: ds.bkSide, party: null, open: null, filter: null, limit: PT_STEP }); syncAddr();
    say(`${ds.bkSide === "suppliers" ? "Suppliers" : "Customers"} shown.`);
    return drawParties().then(() => $(`#bp-side-${ds.bkSide}`)?.focus?.());
  }
  if (ds.bkParty) { Object.assign(P, { party: ds.bkParty, open: null }); say(`Statement of ${ds.bkParty} shown.`); return drawParties().then(() => $("#bp-h2")?.focus?.()); }
  if (ds.bkPartyBack) { Object.assign(P, { party: null, open: null }); say(`All ${P.side} shown.`); return drawParties().then(() => $(`#bp-side-${P.side}`)?.focus?.()); }
  if (ds.ptFclear) { Object.assign(P, { filter: null, limit: PT_STEP }); syncAddr(); say(`All ${P.side} shown.`); return drawParties().then(() => $("#bp-h2")?.focus?.()); }
  if (ds.ptMore) {
    const at = Math.max(P.limit || PT_STEP, PT_STEP); P.limit = at + PT_STEP; partiesPaint();
    return $(`#bp-row-${at}`)?.focus?.();
  }
  if (ds.bkAcct) return bkOpenLedger(ds.bkAcct, P.from, P.to);
  if (ds.ptSetup) return navigate({ view: "setup", entity: state.entity, month: state.month, sub: ds.ptSetup, id: null, params: {} }, { fresh: true });
});

// An account's code on Customers and suppliers or Statutory payables opens its general ledger on Books, for the same dates.
function bkOpenLedger(code, from, to) {
  Object.assign(state.books, { entity: state.entity, tab: "ledger", account: code, from: from || null, to: to || null, limit: BK_LEDGER_STEP, open: null });
  return navigate({ view: "books", entity: state.entity, month: state.month, sub: null, id: null, params: { tab: "gl", ...(from ? { from } : {}), ...(to ? { to } : {}) } }, { link: true });
}
