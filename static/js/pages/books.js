"use strict";
/* ---------------- Accounting › Books ---------------- */
// The books worked out here from the openings SQL printed and the account lines kept (or, for a company kept here, from
// what is posted here): four tabs, the trial balance (checked against SQL's own), the general ledger, the profit and loss
// account and the balance sheet (slice 7: Books.dc.html, BooksLedger.dc.html, BooksStatements.dc.html). Customers and
// suppliers (pages/parties.js) and Statutory payables (pages/statutory.js) are pages of their own and share the period
// bar, the Excel link and the document pop-up below. Read-only: nothing on these pages changes the records.
const rmPlain = n => n == null ? "—" : (n / 100).toLocaleString("en-MY", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const rmCell = n => n ? rmPlain(n) : "";
const drCr = n => n == null ? "—" : n === 0 ? "0.00" : `${rmPlain(Math.abs(n))} ${n > 0 ? "Dr" : "Cr"}`;
const BOOK_NAMES = { bank: "Bank", general: "General", sales: "Sales", purchase: "Purchase", other: "Other" };
const BOOKS_TABS_SHOWN = [["tb", "Trial balance"], ["ledger", "General ledger"], ["pl", "Profit and loss"], ["bs", "Balance sheet"]];
const BK_FAIL = "The books couldn't be worked out: the server stopped with an error. Nothing was changed. Try again; if it keeps happening, restart the app.";
const BK_LEDGER_STEP = 10;  // the general ledger of every account shows 10 accounts at a time
const BK_MANY = 25;         // a trial balance longer than this says it shows them all

// One date style on the Books pages: the server's sentences write a day as 01/10/2026 (and a span as 01/10/2026-31/10/2026);
// the page writes it as the rest of the app does, 1 Oct 2026.
const bkDates = s => String(s ?? "")
  .replace(/\b(\d{2})\/(\d{2})\/(\d{4})-(\d{2})\/(\d{2})\/(\d{4})\b/g, (m, d, mo, y, d2, mo2, y2) => `${fmtDate(`${y}-${mo}-${d}`)} to ${fmtDate(`${y2}-${mo2}-${d2}`)}`)
  .replace(/\b(\d{2})\/(\d{2})\/(\d{4})\b/g, (m, d, mo, y) => fmtDate(`${y}-${mo}-${d}`));
const bkNote = n => `<p class="note">${esc(bkDates(n))}</p>`;
const bkNotes = ns => (ns || []).map(bkNote).join("");
// While a report is read: Loading… in the report's place, under the frame the page wrote (never the app's skeleton over it).
const bkLoading = label => `<section class="bk-loading" aria-busy="true" aria-label="${esc(label)}"><span class="note">Loading…</span></section>`;

/* ---------- the parts the three Accounting report pages share ---------- */
// The head: the eyebrow, the page's name and its sentence (Books.dc.html).
const bkHead = (title, intro) => `<div class="pg-head"><div class="pg-words"><span class="eyebrow">Accounting</span><h1 id="pg-h1" tabindex="-1">${esc(title)}</h1><p class="sq-lede">${esc(intro)}</p></div></div>`;
// The period bar: From, To, Show, This financial year to date and the Excel link (with its error in place, below it).
function bkBar({ from = "", to = "", excelTitle = "This report as an Excel file, for the dates and options shown", label = "Period and report", tabs = "" } = {}) {
  return `<section class="bk-bar card" aria-label="${esc(label)}"><div class="row bk-period">
      <label class="field" id="bk-from-f"><span>From</span><input type="date" id="bk-from" value="${esc(from || "")}"></label>
      <label class="field"><span id="bk-to-w">To</span><input type="date" id="bk-to" value="${esc(to || "")}"></label>
      <button class="btn" type="button" id="bk-show" data-bk-show="1">Show</button>
      <button class="ghost" type="button" id="bk-fy" data-bk-year="1">This financial year to date</button>
      <a class="ghost bk-excel" id="bk-excel" data-bk-excel="1" hidden title="${esc(excelTitle)}">${icon("sheet")}Excel</a></div>
    <div id="bk-xl"></div>${tabs}</section>`;
}
const BK_XL_FAIL = `<div class="banner warn bk-xl-err" role="alert">${icon("alert")}<div><b>The Excel file couldn't be made</b><span>The server stopped with an error, so nothing was downloaded. The report on the page is as it was. Try again; if it keeps happening, restart the app.</span></div><button type="button" class="ghost small" data-bk-xl-close="1" aria-label="Dismiss this message">${icon("close")}</button></div>`;
// The Excel link: the file for what is shown, or no link (off).
function bkExcel(href) {
  const a = $("#bk-excel");
  if (!a) return;
  a.hidden = !href;
  if (href) a.setAttribute("href", href); else a.removeAttribute("href");
}
// The Excel file made in place: a failure is said under the bar, never as the server's raw error page.
async function bkExcelGet(a) {
  const href = a.getAttribute("href"), box = $("#bk-xl");
  if (!href) return;
  if (box) box.innerHTML = "";
  let r;
  try { r = await fetch(href, { headers: { "X-HRP": "1" } }); } catch { r = null; }
  if (!r || !r.ok) { if (box) box.innerHTML = BK_XL_FAIL; return; }
  const cd = (r.headers && r.headers.get && r.headers.get("Content-Disposition")) || "";
  const m = /filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i.exec(cd);
  eiSave(await r.blob(), m ? decodeURIComponent(m[1] || m[2]) : "Report.xlsx");
}
// The Balance sheet is at one day (review R53): its tab hides From, which it doesn't use, and calls To "As at"; the other
// tabs show From and To. The From typed stays in its box for them.
function bkAsAtBar(on) {
  const f = $("#bk-from-f"), w = $("#bk-to-w");
  if (f) f.hidden = !!on;
  if (w) w.textContent = on ? "As at" : "To";
}
// The From and To on the bar, read back after a draw (the server fills in the dates it used).
function bkDatesBack(from, to) { const f = $("#bk-from"), t = $("#bk-to"); if (f) f.value = from || ""; if (t) t.value = to || ""; }
// A load that failed: a refusal (a From after the To, a date that isn't one) is said in place; a server error is the
// state's "Couldn't load this page" with Try again.
const bkFailHtml = (e, body = BK_FAIL) => e && e.status && e.status < 500
  ? `<section class="banner warn" role="alert">${icon("alert")}<span>${esc(e.message)}</span></section>`
  : errorState({ title: "Couldn't load this page", body: [e?.message, body].filter(Boolean).join(" "), nothingChanged: false, detail: e?.message || "" });
// No books yet: a company kept here with nothing posted (the Overview's Profit or loss card says the same). Books for a
// company kept here come later (review R54): it says so plainly, with no button to Journals, Sales or Purchases, which
// aren't built yet; its bank statements are kept on Bank and reconciliation meanwhile.
function bkNoBooks(e) {
  return `<section class="state bk-nobooks" aria-labelledby="bk-nb-h">${stPlate("books", "mute")}<h2 id="bk-nb-h">No books yet</h2>
    <p>${esc(e.name)} is kept here. Books for a company kept here come later, with the Sales, Purchases and Journals pages, which aren't built yet: until then there is no trial balance, ledger or statement for it. Its payments and bank statements are kept on the Payments register and Bank and reconciliation meanwhile.</p>
    <div class="state-actions"><a class="ghost" href="${esc(menuHref(MENU_BY_PAGE["accounting/bank"]))}">${icon("bank")}Bank and reconciliation</a></div></section>`;
}
// A document's lines, opened under its row (the document pop-up): the same view as on the SQL page.
async function bkDocLoad(no) {
  const C = (state.bkDocs ||= {});
  if (!C[no]) C[no] = await api(`/api/ledger/doc?entity=${state.entity}&doc_no=${encodeURIComponent(no)}`);
  return C[no];
}
const bkDocRow = (span, v) => `<tr class="sql-lines-row"><td colspan="${span}"><div role="region" aria-label="The account lines of ${esc(v.doc_no)}">${ledgerDocView(v)}</div></td></tr>`;
const bkDocBtn = (no, key, open) => `<button type="button" class="linkish mono" data-bk-doc="${esc(no)}" data-bk-key="${esc(key)}" aria-expanded="${open ? "true" : "false"}" title="Show the lines of ${esc(no)}">${esc(no)}</button>`;

/* ---------- Books ---------- */
async function viewBooks(main) {
  const e = ent(), B = state.books;
  if (!e) { main.innerHTML = `<div class="card"><div class="note">Add a company in Setup first.</div></div>`; return; }
  if (B.entity !== state.entity) Object.assign(B, { entity: state.entity, from: null, defaultFrom: null, to: null, account: null, q: "", limit: BK_LEDGER_STEP, open: null });
  if (!BOOKS_TABS_SHOWN.some(([k]) => k === B.tab)) B.tab = "tb";
  const intro = (e.uses_sql
    ? "The books worked out here: each account starts from the opening balance SQL printed (its trial balance or ledger, kept when they were fetched) and adds the account lines of SQL's GL Journal of Transaction."
    : "The books kept here for this company: each account starts from its opening balance entered here (or from nothing) and adds the account lines entered here.")
    + ` Profit and loss start again at the financial year start${e.fy_start ? ` (1 ${monthName("2000-" + String(e.fy_start).padStart(2, "0")).split(" ")[0]})` : " (January, as it isn't set in Setup › Companies)"}. Nothing on this page can be changed${e.uses_sql ? "; it follows what is fetched from SQL." : "."}`;
  const tabs = `<div class="seg bk-tabs" role="group" aria-label="Report">${BOOKS_TABS_SHOWN.map(([k, label]) => `<button type="button" data-bk-tab="${k}" aria-pressed="${B.tab === k}">${esc(label)}</button>`).join("")}</div>`;
  main.innerHTML = `<div class="bk" id="booksView">${bkHead("Books", intro)}${bkBar({ from: B.from || B.defaultFrom, to: B.to, tabs })}
    <div id="booksBody">${bkLoading("Loading the report")}</div><div class="sr-only" role="status" id="bk-say"></div></div>`;
  await drawBooks();
}

const booksQuery = () => { const B = state.books; return `entity=${state.entity}${B.from ? `&from=${B.from}` : ""}${B.to ? `&to=${B.to}` : ""}`; };

// The report on show in the frame viewBooks wrote: a part of its own (core/page.js), so of two tabs or dates picked quickly only the last
// one's answer is used. saved: it reads back a change that was kept, so a failure is said that way, in the report's place.
function drawBooks({ saved = false } = {}) { return pageDraw("books", page => booksDraw(page, saved || page.saved)); }
async function booksDraw(page, saved) {
  const B = state.books, body = $("#booksBody"), e = ent();
  if (!body) return;
  body.innerHTML = bkLoading("Loading the report");
  bkExcel(null);
  bkAsAtBar(B.tab === "bs");
  try {
    let d;
    if (B.tab === "pl") d = await page.read(api(`/api/books/profit-and-loss?${booksQuery()}&columns=${B.months ? "month" : "total"}`));
    else if (B.tab === "bs") d = await page.read(api(`/api/books/balance-sheet?entity=${state.entity}${B.to ? `&as_at=${B.to}` : ""}`));
    else if (B.tab === "tb") d = await page.read(api(`/api/books/trial-balance?${booksQuery()}&rollup=${B.rollup ? 1 : 0}`));
    else d = await page.read(api(`/api/books/ledger?${booksQuery()}${B.account ? `&account=${encodeURIComponent(B.account)}` : ""}`));
    if (!$("#booksBody")) return;
    bkTookDates(B, d);
    B.data = d;
    if (!e.uses_sql && d.has_books === false) { body.innerHTML = bkNoBooks(e); bkDatesBack(B.from || B.defaultFrom, B.to); return; }
    if (B.tab === "tb") { B.tb = d; body.innerHTML = tbHtml(d); paintTbRows(); }
    else if (B.tab === "ledger") { B.choices = d.choices; body.innerHTML = ledgerHtml(d); }
    else body.innerHTML = B.tab === "pl" ? plHtml(d) : bsHtml(d);
    bkDatesBack(B.from || B.defaultFrom, B.to);
    booksExcelLink();
  } catch (err) {
    page.check();
    if (saved) { body.innerHTML = errorState({ body: SAVED_NOT_READ, retry: "saved", nothingChanged: false }); return false; }
    if (appStopped(err)) throw err;
    body.innerHTML = bkFailHtml(err) + bkMonthsKept(B, err);
  }
}
// Profit and loss with Months ticked, refused (a period over 24 months): the Months tick-box stays beside the refusal, so
// it can be unticked to see the period as one total (review R24).
const bkMonthsKept = (B, err) => B.tab === "pl" && B.months && err && err.status && err.status < 500
  ? `<div class="row spread bk-h"><label class="row tight"><input type="checkbox" id="bkMonths" checked> Months</label><span class="note">Untick Months to see the period as one total.</span></div>` : "";

// BKDATES-BEGIN
// The dates a report answered with. Its From is kept apart from the From the person chose (review R33 follow-up): each
// report has its own default start (the trial balance the first opening kept when that is later than the financial
// year's start; the others the year start), so a default shown on one tab never becomes the next tab's period. It is
// shown in the From box, and Show with it unchanged still asks for each report's default.
function bkTookDates(B, d) {
  if (B.tab === "bs") { B.to = d.as_at; return; }
  B.defaultFrom = B.from ? null : d.from;
  B.to = d.to;
}
// The From the Show button asks for: none while the box still holds the report's own default.
const bkChosenFrom = (B, value) => (value && !B.from && value === B.defaultFrom ? null : value || null);
// BKDATES-END

// The Excel link: the report shown, for the dates and options on the screen.
function booksExcelLink() {
  const B = state.books, e = ent();
  const from = B.from || B.defaultFrom;  // the dates on the screen, a report's own default From too
  const q = `entity_id=${state.entity}${from ? `&from=${from}` : ""}${B.to ? `&to=${B.to}` : ""}`;
  const href = !e || (!e.uses_sql && B.data?.has_books === false) ? null : {
    tb: `trial-balance.xlsx?${q}&rollup=${B.rollup ? 1 : 0}`,
    ledger: `ledger.xlsx?${q}${B.account ? `&account=${encodeURIComponent(B.account)}` : ""}`,
    pl: `profit-and-loss.xlsx?${q}&columns=${B.months ? "month" : "total"}`,
    bs: `balance-sheet.xlsx?entity_id=${state.entity}${B.to ? `&as_at=${B.to}` : ""}`,
  }[B.tab];
  bkExcel(href ? `/api/export/books/${href}` : null);
}

// The banner of the check against SQL's own trial balance: green when it agrees, the differences when not, grey when
// it couldn't run (and why).
function sqlCheckBanner(ch) {
  if (!ch) return "";
  const t = s => esc(bkDates(s));
  if (ch.outcome === "ok") return `<div class="banner ok"><b>Checked against SQL's trial balance: agrees</b><span>${t(ch.text)}</span></div>`;
  if (ch.outcome === "skipped") return `<div class="banner grey"><b>Not checked against SQL's trial balance</b><span>${t(ch.text)}</span></div>`;
  const table = (what, sql) => `<div class="tbl-wrap"><table><caption class="sr-only">Differences from SQL's trial balance</caption><thead><tr><th scope="col">Account</th><th scope="col">${what}</th><th scope="col" class="num">${sql}</th><th scope="col" class="num">Here</th><th scope="col" class="num">Difference</th></tr></thead><tbody>
    ${ch.differences.map(x => `<tr><td class="mono">${esc(x.code)}</td><td>${t(x.text)}</td><td class="num">${drCr(x.sql_sen)}</td><td class="num">${drCr(x.here_sen)}</td><td class="num">${drCr(x.diff_sen)}</td></tr>`).join("")}
    </tbody></table></div>`;
  // A trial balance read before a later journal: its differences may be out of date, so they aren't shown as errors.
  if (ch.stale) return `<div class="banner grey"><b>Checked against SQL's trial balance: possibly out of date</b><span>${t(ch.text)}</span>${table("May differ (re-export SQL's trial balance to check)", "SQL then")}</div>`;
  return `<div class="banner warn"><b>Checked against SQL's trial balance: differences</b><span>${t(ch.text)}</span>${table("What differs", "SQL")}</div>`;
}

// An account's name: "Not in chart" when the chart lacks it, what it adds in (With ...), and, for a customer's or
// supplier's code, the control account it is a sub-ledger of, said once.
const acctName = r => r.code == null ? esc(r.name) : `${esc(r.name || "")}${r.name_from === "printed" || !r.name ? ` <span class="pill warn">Not in chart</span>` : ""}${r.rolled?.length ? `<div class="note">With ${esc(r.rolled.join(", "))}</div>` : ""}${r.control ? `<div class="note">Sub-ledger of ${esc(r.control)}</div>` : ""}`;
// The trial balance's pill: Balances, Doesn't balance, grey Can't be totalled (an opening missing), none when empty.
const TB_PILL = { balanced: ["ok", "Balances"], unbalanced: ["bad", "Doesn't balance"], unknown: ["grey", "Can't be totalled"] };
const tbPill = d => { const p = TB_PILL[d.state || (d.balanced ? "balanced" : "unbalanced")]; return p ? `<span class="pill ${p[0]}">${p[1]}</span>` : ""; };

function tbHtml(d) {
  const resets = d.accounts.some(r => r.reset_sen), h2 = `Trial balance, ${fmtDate(d.from)} to ${fmtDate(d.to)}`;
  const starts = d.openings.map(o => o.as_of ? `${esc(o.words)} at ${esc(fmtDate(o.as_of))} (${plural(o.accounts, "account")})` : `${esc(o.words)} (${plural(o.accounts, "account")})`).join("; ");
  const many = d.accounts.length > BK_MANY;
  return `${sqlCheckBanner(ent()?.uses_sql ? d.check : null)}
    <div class="row spread bk-h"><h2 id="bk-h2">${esc(h2)}</h2>${tbPill(d)}</div>
    ${starts ? `<p class="note">Openings from ${starts}.</p>` : ""}
    <div class="row bk-tools"><label class="row tight"><input type="checkbox" id="bkRollup" ${d.rollup ? "checked" : ""}> Customers and suppliers added into their control accounts, as SQL prints them</label>
      ${listBarBooks()}</div>
    <div class="tbl-wrap bk-wide" role="region" aria-label="${esc(h2)}" tabindex="0"><table class="books-tb bk-tb"><caption class="sr-only">${esc(h2)}</caption><thead><tr><th scope="col">Code</th><th scope="col">Name</th><th scope="col" class="num">Opening debit</th><th scope="col" class="num">Opening credit</th><th scope="col" class="num">Debit</th><th scope="col" class="num">Credit</th>${resets ? `<th scope="col" class="num">Year start</th>` : ""}<th scope="col" class="num">Closing debit</th><th scope="col" class="num">Closing credit</th></tr></thead>
    <tbody id="bkRows"></tbody>
    <tfoot><tr class="sql-lines-total"><td colspan="2">Total</td><td class="num" data-label="Opening debit">${rmPlain(d.totals.opening_dr_sen)}</td><td class="num" data-label="Opening credit">${rmPlain(d.totals.opening_cr_sen)}</td><td class="num" data-label="Debit">${rmPlain(d.totals.dr_sen)}</td><td class="num" data-label="Credit">${rmPlain(d.totals.cr_sen)}</td>${resets ? `<td class="num" data-label="Year start">${drCr(d.totals.reset_sen)}</td>` : ""}<td class="num" data-label="Closing debit">${rmPlain(d.totals.closing_dr_sen)}</td><td class="num" data-label="Closing credit">${rmPlain(d.totals.closing_cr_sen)}</td></tr></tfoot></table></div>
    ${many ? `<div class="note bk-many"><span role="status">Showing all ${d.accounts.length} accounts</span> A report shows every account, so its totals can be read: the heading row stays in view while the rows scroll, and the Excel file holds them all.</div>` : ""}
    ${bkNotes(d.notes)}`;
}

const listBarBooks = () => `<input type="search" id="bkSearch" value="${esc(state.books.q)}" placeholder="Search accounts" aria-label="Search accounts" autocomplete="off"><span class="muted" id="bkCount" aria-live="polite"></span>`;

function paintTbRows() {
  const d = state.books.tb, tb = $("#bkRows");
  if (!d || !tb) return;
  const resets = d.accounts.some(r => r.reset_sen);
  const rows = d.accounts.filter(r => LT.match(`${r.code || ""} ${r.name || ""} ${(r.rolled || []).join(" ")}`, state.books.q));
  const cell = (label, v) => `<td class="num" data-label="${label}">${v}</td>`;
  tb.innerHTML = rows.map(r => `<tr><td class="mono">${r.code == null ? "—" : `<button type="button" class="linkish mono" data-bk-acct="${esc(r.code)}" title="Open the ledger of ${esc(r.code)}">${esc(r.code)}</button>`}</td>
    <td>${acctName(r)}</td>${cell("Opening debit", r.opening_sen == null ? "—" : rmCell(r.opening_dr_sen))}${cell("Opening credit", r.opening_sen == null ? "—" : rmCell(r.opening_cr_sen))}
    ${cell("Debit", rmCell(r.dr_sen))}${cell("Credit", rmCell(r.cr_sen))}${resets ? cell("Year start", r.reset_sen ? drCr(r.reset_sen) : "") : ""}
    ${cell("Closing debit", r.closing_sen == null ? "—" : rmCell(r.closing_dr_sen))}${cell("Closing credit", r.closing_sen == null ? "—" : rmCell(r.closing_cr_sen))}</tr>`).join("")
    || `<tr><td colspan="${resets ? 9 : 8}" class="empty">${d.accounts.length ? "No account matches." : `No opening balance or account line is kept for these dates yet.${ent()?.uses_sql ? " Fetch SQL's reports on the SQL import page." : ""}`}</td></tr>`;
  const c = $("#bkCount"); if (c) c.textContent = `${rows.length} of ${d.accounts.length} shown`;
}

function ledgerHtml(d) {
  const B = state.books, lim = B.account ? d.accounts.length : Math.max(B.limit || BK_LEDGER_STEP, BK_LEDGER_STEP);
  const pick = `<div class="row bk-tools" style="align-items:flex-end"><label class="field" style="min-width:280px"><span>Account (type to search)</span>
      <input id="bkAcct" list="bkChoices" value="${esc(B.account || "")}" placeholder="All accounts" autocomplete="off" spellcheck="false"></label>
      <datalist id="bkChoices">${(d.choices || []).map(c => `<option value="${esc(c.code)}">${esc(c.code)} ${esc(c.name || "")}</option>`).join("")}</datalist>
      ${B.account ? `<button class="ghost small" type="button" id="bl-all" data-bk-all="1">All accounts</button>` : ""}</div>`;
  const acct = (a, ai) => {
    const row = r => {
      if (r.kind === "year_start") return `<tr class="books-reset"><td data-label="Date">${esc(shortDate(r.date))}</td><td></td><td></td><td>${esc(r.description)}</td><td class="num" data-label="Debit">${rmCell(r.dr_sen)}</td><td class="num" data-label="Credit">${rmCell(r.cr_sen)}</td><td class="num" data-label="Balance">${drCr(r.balance_sen)}</td></tr>`;
      const key = `${a.code}|${r.doc_no}`, open = r.origin === "sql" && B.open === key && state.bkDocs?.[r.doc_no];
      return `<tr><td data-label="Date">${esc(shortDate(r.date))}</td><td>${r.origin === "sql" ? bkDocBtn(r.doc_no, key, !!open) : `<span class="mono">${escNb(r.doc_no)}</span>`}</td><td data-label="Book">${esc(BOOK_NAMES[r.book] || r.book || "")}</td>
          <td>${esc(r.description || "")}</td><td class="num" data-label="Debit">${rmCell(r.dr_sen)}</td><td class="num" data-label="Credit">${rmCell(r.cr_sen)}</td><td class="num" data-label="Balance">${drCr(r.balance_sen)}</td></tr>${open ? bkDocRow(7, state.bkDocs[r.doc_no]) : ""}`;
    };
    return `<article class="card-in bk-acct" aria-labelledby="bl-a-${ai}"><div class="row spread"><h3 id="bl-a-${ai}" tabindex="-1"><span class="mono">${esc(a.code)}</span> ${esc(a.name || "")}${a.name_from === "printed" || !a.name ? ` <span class="pill warn">Not in chart</span>` : ""}</h3>
      ${a.control ? `<span class="note">Sub-ledger of <button type="button" class="linkish mono" data-bk-acct="${esc(a.control)}" title="Open the ledger of ${esc(a.control)}">${esc(a.control)}</button></span>` : ""}</div>
    <div class="tbl-wrap bk-wide"><table class="books-ledger bk-gl"><caption class="sr-only">Ledger of ${esc(a.code)} ${esc(a.name || "")}</caption><thead><tr><th scope="col">Date</th><th scope="col">Doc No</th><th scope="col">Book</th><th scope="col">Description</th><th scope="col" class="num">Debit</th><th scope="col" class="num">Credit</th><th scope="col" class="num">Balance</th></tr></thead><tbody>
      <tr class="books-open"><td data-label="Date">${esc(shortDate(d.from))}</td><td></td><td></td><td>Opening balance${a.opening_words ? ` <span class="muted">· ${esc(a.opening_words)}${a.opening_as_of ? ` at ${esc(fmtDate(a.opening_as_of))}` : ""}</span>` : ""}</td><td></td><td></td><td class="num" data-label="Balance">${drCr(a.opening_sen)}</td></tr>
      ${a.rows.map(row).join("")}
      <tr class="sql-lines-total"><td colspan="4">Total for the period</td><td class="num" data-label="Debit">${rmPlain(a.dr_sen)}</td><td class="num" data-label="Credit">${rmPlain(a.cr_sen)}</td><td></td></tr>
      <tr class="books-open"><td data-label="Date">${esc(shortDate(d.to))}</td><td></td><td></td><td>Closing balance</td><td></td><td></td><td class="num" data-label="Balance">${drCr(a.closing_sen)}</td></tr>
    </tbody></table></div>${bkNotes(a.notes)}</article>`;
  };
  const shown = d.accounts.slice(0, lim), n = d.accounts.length;
  const more = !B.account && n > BK_LEDGER_STEP ? `<div class="row bk-more"><span role="status">${lim < n ? `Showing ${lim} of ${n} accounts` : `Showing all ${n} accounts`}</span>${lim < n ? `<button type="button" class="ghost" id="bl-more" data-bk-more="1">Show ${Math.min(BK_LEDGER_STEP, n - lim)} more</button>` : ""}</div>` : "";
  return `${pick}<h2 id="bl-h2" tabindex="-1">General ledger, ${esc(fmtDate(d.from))} to ${esc(fmtDate(d.to))}</h2>
    ${shown.map(acct).join("") || `<p class="note">No line or opening balance is kept for ${B.account ? esc(B.account) : "any account"} in these dates.</p>`}
    ${more}${bkNotes(d.notes)}`;
}

// The financial statements (hrp/finstatements.py): the profit and loss account and the balance sheet, laid out as SQL
// prints them, from the trial balance with customers and suppliers added into their control accounts. Each section's
// amounts are shown its usual way round (income, liabilities and equity as credits); negatives are in brackets. An
// account's code opens its ledger, as on the trial balance. Read-only.
const fsAmt = n => n == null ? "—" : n < 0 ? `(${rmPlain(-n)})` : rmPlain(n);
const fsCells = (amounts, cols) => amounts.map((n, i) => `<td class="num${cols[i].role === "comparative" ? " fs-comp" : cols[i].role === "total" && cols.length > 1 && cols.some(c => c.role === "month") ? " fs-sum" : ""}" data-label="${esc(cols[i].label)}">${fsAmt(n)}</td>`).join("");

function fsTable(d) {
  const cols = d.columns, n = cols.length;
  const head = `<tr><th scope="col">Account</th>${cols.map(c => `<th scope="col" class="num${c.role === "comparative" ? " fs-comp" : ""}">${esc(c.label)}${c.role === "comparative" ? `<div class="note">Comparative</div>` : ""}</th>`).join("")}</tr>`;
  const row = r => r.kind === "group_total"
    ? `<tr class="fs-group"><td style="padding-left:${12 + r.depth * 18}px">${esc(r.name)}</td>${fsCells(r.amounts, cols)}</tr>`
    : `<tr><td style="padding-left:${12 + r.depth * 18}px">${r.code == null ? esc(r.name || "") : `<button type="button" class="linkish mono" data-bk-acct="${esc(r.code)}" title="Open the ledger of ${esc(r.code)}">${esc(r.code)}</button> ${esc(r.name || "")}`}${r.in_chart === false ? ` <span class="pill warn">Not in chart</span>` : ""}${r.rolled?.length ? `<div class="note">With ${esc(r.rolled.join(", "))}</div>` : ""}</td>${fsCells(r.amounts, cols)}</tr>`;
  const block = b => b.kind === "section"
    ? `<tr class="fs-head"><th colspan="${n + 1}">${esc(b.title)}${b.key === "not_classified" ? ` <span class="pill warn">Set their types in Setup</span>` : ""}</th></tr>
       ${b.rows.map(row).join("")}
       <tr class="fs-sub"><td>${esc(b.total_label)}</td>${fsCells(b.total, cols)}</tr>`
    : `<tr class="${b.kind === "total" ? "fs-total" : "fs-line"}"><td>${esc(b.label)}</td>${fsCells(b.amounts, cols)}</tr>`;
  return `<div class="tbl-wrap bk-wide"><table class="fs"><thead>${head}</thead><tbody>${d.blocks.map(block).join("")}</tbody></table></div>`;
}

function fsBanner(good, title, text) {
  return `<div class="banner ${good === true ? "ok" : good === false ? "warn" : "grey"}"><b>${esc(title)}</b><span>${esc(bkDates(text))}</span></div>`;
}

// A statement is empty when no account is listed in it (the totals between the sections are always there, all 0).
function fsEmpty(d) {
  return !d.blocks.some(b => b.kind === "section" || (b.kind === "line" && b.amounts.some(a => a !== 0)));
}

function plHtml(d) {
  const ch = d.check;
  if (fsEmpty(d)) return `${fsBanner(null, "Nothing to check", "No income or expense account moved in these dates.")}
    <h2 id="bk-h2">Profit and loss, ${esc(fmtDate(d.from))} to ${esc(fmtDate(d.to))}</h2>
    ${bkNotes(d.notes)}`;
  return `${fsBanner(ch.reconciles, ch.reconciles === true ? "Reconciles to the trial balance" : ch.reconciles === false ? "Doesn't reconcile to the trial balance" : "Not checked against the trial balance", ch.text)}
    <div class="row spread bk-h"><h2 id="bk-h2">Profit and loss, ${esc(fmtDate(d.from))} to ${esc(fmtDate(d.to))}</h2>
      <label class="row tight"><input type="checkbox" id="bkMonths" ${d.columns_mode === "month" ? "checked" : ""}> Months</label></div>
    <p class="note">Income is shown as a credit above 0 and costs as a debit above 0; a figure in brackets is the other way round. Months are shown for up to 24 months at a time.</p>
    ${fsTable(d)}
    ${d.comparative.shown ? "" : d.comparative.why ? bkNote(`No comparative column: ${d.comparative.why}`) : ""}
    ${bkNotes(d.notes)}`;
}

function bsHtml(d) {
  const ch = d.check;
  if (fsEmpty(d)) return `${fsBanner(null, "Nothing to check", "No balance is kept at this day.")}
    <h2 id="bk-h2">Balance sheet at ${esc(fmtDate(d.as_at))}</h2>
    ${bkNotes(d.notes)}`;
  const good = ch.balances === true && ch.reconciles === true ? true : ch.balances === false || ch.reconciles === false ? false : null;
  return `${fsBanner(good, good === true ? "Balances and reconciles to the trial balance" : ch.balances === false ? "Doesn't balance" : good === false ? "Doesn't reconcile" : "Can't be totalled", ch.text)}
    <div class="row spread bk-h"><h2 id="bk-h2">Balance sheet at ${esc(fmtDate(d.as_at))}</h2>
      ${d.balanced === true ? `<span class="pill ok">Balances</span>` : d.balanced === false ? `<span class="pill bad">Doesn't balance</span>` : d.balanced == null ? `<span class="pill grey">Can't be totalled</span>` : ""}</div>
    <p class="note">As at the To date above. The profit or loss for the year to date runs from ${esc(fmtDate(d.fy_from))}. Assets are shown as debits above 0, liabilities and equity as credits above 0; a figure in brackets is the other way round.</p>
    ${fsTable(d)}
    ${d.comparative.shown ? "" : d.comparative.why ? bkNote(`No comparative column: ${d.comparative.why}`) : ""}
    ${bkNotes(d.notes)}`;
}

// A doc no. opens that document's lines below its row; clicking it again closes them. One document is open at a time
// per page; its lines are kept, so the report is drawn again from what was read, not read again.
async function bkDocToggle(t, redraw) {
  const no = t.dataset.bkDoc, key = t.dataset.bkKey || no, S = bkDocState();
  if (S.open === key) { S.open = null; redraw(); return $(`[data-bk-key="${CSS.escape(key)}"]`)?.focus?.(); }
  const here = pageHere();
  try { await bkDocLoad(no); }
  catch (e) { if (here()) toast(e.message, true); return; }
  if (!here()) return;
  S.open = key; redraw();
  const say = $("#bk-say"); if (say) say.textContent = `Lines of ${no} shown below its row.`;
}
const bkDocState = () => state.view === "parties" ? state.parties : state.view === "statutory" ? state.stat : state.books;

/* ---------- this page's own listeners (and the period bar's, for all three pages) ---------- */
const BK_VIEWS = ["books", "parties", "statutory"];
function bkRedraw() {
  if (state.view === "books") { const B = state.books, body = $("#booksBody"); if (body && B.data && B.tab === "ledger") body.innerHTML = ledgerHtml(B.data); return; }
  if (state.view === "parties") return partiesPaint();
  if (state.view === "statutory") return statPaint();
}
function bkPeriod(from, to) {
  const S = state.view === "parties" ? state.parties : state.view === "statutory" ? state.stat : state.books;
  S.from = from; S.to = to;
  if (state.view === "books") state.books.limit = BK_LEDGER_STEP;
  if (state.view === "parties") state.parties.limit = PT_STEP;
  syncAddr();
  return state.view === "books" ? drawBooks() : state.view === "parties" ? drawParties() : drawStatutory();
}
document.addEventListener("click", async ev => {
  const t = ev.target?.closest?.("button, a");
  if (!t || !BK_VIEWS.includes(state.view)) return;
  const ds = t.dataset || {}, B = state.books;
  if (ds.bkExcel) { ev.preventDefault?.(); return bkExcelGet(t); }
  if (ds.bkXlClose) { const box = $("#bk-xl"); if (box) box.innerHTML = ""; return $("#bk-excel")?.focus?.(); }
  if (ds.bkShow) return bkPeriod(state.view === "books" ? bkChosenFrom(B, $("#bk-from")?.value) : $("#bk-from")?.value || null, $("#bk-to")?.value || null);
  if (ds.bkYear) { if (state.view === "books") B.defaultFrom = null; return bkPeriod(null, null); }
  if (ds.bkDoc) return bkDocToggle(t, bkRedraw);
  if (state.view !== "books") return;
  if (ds.bkTab) { B.tab = ds.bkTab; B.open = null; syncAddr(); document.querySelectorAll("[data-bk-tab]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.bkTab === B.tab))); return drawBooks(); }
  if (ds.bkAcct) { B.tab = "ledger"; B.account = ds.bkAcct; B.open = null; syncAddr(); document.querySelectorAll("[data-bk-tab]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.bkTab === "ledger"))); return drawBooks(); }
  if (ds.bkAll) { B.account = null; B.limit = BK_LEDGER_STEP; return drawBooks(); }
  if (ds.bkMore) {
    const at = Math.max(B.limit || BK_LEDGER_STEP, BK_LEDGER_STEP), n = B.data?.accounts?.length || 0;
    B.limit = at + BK_LEDGER_STEP; bkRedraw();
    const say = $("#bk-say"); if (say) say.textContent = `Showing ${Math.min(B.limit, n)} of ${n} accounts.`;
    return $(`#bl-a-${at}`)?.focus?.();
  }
});
document.addEventListener("input", ev => {
  if (state.view === "books" && ev.target?.id === "bkSearch") { state.books.q = ev.target.value; paintTbRows(); }
});
document.addEventListener("change", ev => {
  if (state.view !== "books") return;
  const t = ev.target, B = state.books;
  if (t.id === "bkRollup") { B.rollup = t.checked; return drawBooks(); }
  if (t.id === "bkMonths") { B.months = t.checked; return drawBooks(); }
  if (t.id === "bkAcct") {
    const v = t.value.trim().toUpperCase(), code = v.split(/\s+/)[0];
    if (!v) { B.account = null; B.limit = BK_LEDGER_STEP; return drawBooks(); }
    if ((B.choices || []).some(c => c.code === code)) { B.account = code; return drawBooks(); }
  }
});

// Which of the print settings are too long to print in full (their end is cut off), with where to shorten them.
const tooLongNote = rows => rows && rows.length ? `<div class="note"><b>Too long to print in full:</b><ul>${rows.map(m => `<li>${esc(m)}</li>`).join("")}</ul></div>` : "";
// Which of SQL's fonts this computer lacks and what invoices print instead (nothing when all are found).
const fontNote = fonts => fonts && fonts.length ? `<div class="note"><b>Fonts:</b><ul>${fonts.map(m => `<li>${esc(m)}</li>`).join("")}</ul></div>` : "";

function einvPill(x) {
  if (!x.einvoice && !x.einvoice_status) return `<span class="muted">—</span>`;
  const ok = (x.einvoice_status || "").startsWith("Validated") && !x.taken_back_by;
  const pill = `<span class="pill ${ok ? "ok" : "warn"}">${x.taken_back_by ? `Cancelled by ${esc(x.taken_back_by)}` : esc(x.einvoice_status || "Has UUID")}</span>`;
  return x.einvoice_link ? `${pill} <a href="${esc(x.einvoice_link)}" target="_blank" rel="noopener noreferrer">MyInvois ↗</a>` : pill;
}
