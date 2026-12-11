"use strict";
/* ---------------- Accounting › Statutory payables ---------------- */
// The statutory payables check (hrp/statutory.py, slice 7: BooksStatutory.dc.html), a page of its own: one card per
// authority (Net salaries payable, EPF, SOCSO, EIS, Lindung 24 Jam (SKBBK), PCB, zakat, HRDF), the payroll months of the
// period with what was taken off the salaries (or, for Net salaries payable, the net pay the payroll journal owes), the
// employer's share and what was paid for it, and whether it was paid in full by the due day. A kind with no account in
// Setup › Statutory accounts is a card saying "Not set up"; HRDF or zakat marked there as not applying to the company says
// "Not registered" or "Not used", with no Go to Setup (nothing is missing). Months before the company's first month tracked are grey
// (three or more fold into one line); months the journal kept doesn't cover are "Not covered", never judged. Read-only,
// except Use this account and Use these accounts, which add the accounts the chart suggests as Setup would.
const ST_PILL = { cleared: "ok", due: "warn", late: "bad", short: "bad", over: "bad", nothing: "grey", not_covered: "grey" };
const ST_WORDS = { cleared: "Cleared", due: "Due", late: "Late", short: "Short", over: "Over", nothing: "Nothing", not_covered: "Not covered" };
const ST_ORDER = ["net", "epf", "socso", "eis", "skbbk", "pcb", "zakat", "hrdf", "other"];
const ST_FAIL = "The check couldn't be worked out: the server stopped with an error. Nothing was changed. Try again; if it keeps happening, restart the app.";
const ST_LEGEND = [
  ["Cleared", "paid in full. \"Paid late\" is added when part of it came after the due day."],
  ["Due", "taken off the salaries (or owed as net pay) and not yet due: today is on or before the due day."],
  ["Late", "the due day has passed and nothing was paid. It also goes to Next up."],
  ["Short", "the due day has passed and less was paid than was taken off the salaries. It also goes to Next up. For net pay it reads \"Not paid in full\"."],
  ["Over", "more was paid than was taken off the salaries (or than the payroll journal owes)."],
  ["Nothing", "nothing was taken off the salaries and nothing was paid."],
  ["Before tracking", "before the first month tracked: shown, never asked for."],
  ["Not covered", "the journal kept doesn't reach that month, so it isn't judged."],
  ["Not set up", "no account is chosen for that kind in Setup › Statutory accounts, so it is not checked."],
  ["Not registered, Not used", "HRDF or zakat is marked in Setup › Statutory accounts as not applying to the company, so there is nothing to check."]];
const stOrd = n => { const v = +n, t = v % 100; return `${v}${t >= 11 && t <= 13 ? "th" : { 1: "st", 2: "nd", 3: "rd" }[v % 10] || "th"}`; };
const stLast = m => { const [y, mo] = m.split("-").map(Number); return `${m}-${String(new Date(Date.UTC(y, mo, 0)).getUTCDate()).padStart(2, "0")}`; };

async function viewStatutory(main) {
  const e = ent(), S = state.stat;
  if (!e) { main.innerHTML = `<div class="card"><div class="note">Add a company in Setup first.</div></div>`; return; }
  if (S.entity !== state.entity) Object.assign(S, { entity: state.entity, from: null, to: null, open: null, data: null, unfold: {} });
  const intro = "What each payroll month took off the salaries, against what was paid to each authority by its due day, and whether each run's net pay was paid in full. "
    + (e.uses_sql ? "Worked out from SQL's books (the openings it printed and its GL Journal of Transaction); nothing on this page can be changed." : "Worked out from what is posted here; nothing on this page can be changed.");
  main.innerHTML = `<div class="bk st" id="booksView">${bkHead("Statutory payables", intro)}${bkBar({ from: S.from, to: S.to, label: "Period", excelTitle: "This check as an Excel file, for the months shown" })}
    <div id="booksBody">${bkLoading("Loading the check")}</div><div class="sr-only" role="status" id="bk-say"></div></div>`;
  await drawStatutory();
}

const stQuery = () => { const S = state.stat; return `entity=${state.entity}${S.from ? `&from=${S.from}` : ""}${S.to ? `&to=${S.to}` : ""}`; };

function drawStatutory({ saved = false } = {}) { return pageDraw("books", page => statutoryDraw(page, saved || page.saved)); }
async function statutoryDraw(page, saved) {
  const S = state.stat, body = $("#booksBody");
  if (!body) return;
  body.innerHTML = bkLoading("Loading the check");
  bkExcel(null);
  try {
    const d = await page.read(api(`/api/statutory?${stQuery()}`));
    if (!$("#booksBody")) return;
    S.data = d;
    statPaint();
    const today = state.day || dayKey(), last = stLast(d.to);
    bkDatesBack(S.from || `${d.from}-01`, S.to || (last < today ? last : today));
    bkExcel(d.configured ? `/api/export/books/statutory-payables.xlsx?entity_id=${state.entity}&from=${d.from}-01&to=${stLast(d.to)}` : null);
  } catch (err) {
    page.check();
    if (saved) { body.innerHTML = errorState({ body: SAVED_NOT_READ, retry: "saved", nothingChanged: false }); return false; }
    if (appStopped(err)) throw err;
    body.innerHTML = bkFailHtml(err, ST_FAIL);
  }
}
function statPaint() { const S = state.stat, body = $("#booksBody"); if (body && S.data) body.innerHTML = statutoryHtml(S.data); }

const stSetupBtn = (label = "Go to Setup", aria = "") => `<button type="button" class="ghost small" data-st-setup="1"${aria ? ` aria-label="${esc(aria)}"` : ""} title="Admin › Setup › Statutory accounts: which account each kind is checked on, and its due day">${icon("sliders")}${esc(label)}</button>`;
// The suggestions from the chart: one row each, with Use this account.
function stSuggestTable(sug) {
  return `<div class="tbl-wrap"><table><caption class="sr-only">Statutory accounts suggested from the chart of accounts</caption><thead><tr><th scope="col">Kind</th><th scope="col">Payable account</th><th scope="col">Employer's share account</th><th scope="col" class="num">Due day</th><th scope="col">Why it is suggested</th><th scope="col"><span class="sr-only">Action</span></th></tr></thead><tbody>
    ${sug.map(x => `<tr><td>${esc(x.label)}</td><td><span class="mono">${esc(x.payable_code)}</span> ${esc(x.payable_name || "")}</td>
      <td>${x.employer_code ? `<span class="mono">${esc(x.employer_code)}</span> ${esc(x.employer_name || "")}` : "—"}</td><td class="num">${esc(x.due_day)}</td>
      <td>Its name says ${esc(x.payable_name || x.label)}.</td>
      <td><button type="button" class="ghost small" id="bsx-use-${esc(x.kind)}-${esc(x.payable_code)}" data-st-use-one="${esc(x.kind)}|${esc(x.payable_code)}" aria-label="Use ${esc(x.payable_code)} for ${esc(x.label)}">Use this account</button></td></tr>`).join("")}</tbody></table></div>`;
}

function statutoryHtml(d) {
  const e = ent() || {}, S = state.stat || {}, sug = d.suggestion || [], heads = d.from === d.to ? monthName(d.from) : `${monthName(d.from)} to ${monthName(d.to)}`;
  const APPEND = " Confirm which accounts the salary vouchers credit with what is taken off the salaries and with the net pay, and which take the employer's share.";
  if (!d.configured) {
    const note = d.stopped ? "The statutory accounts confirmed for this company are all stopped in Setup. Use one again there to have it checked."
      : sug.length ? "Suggested from the chart of accounts by their names. Add them one at a time, or all together:"
      : `${e.name || "This company"}'s chart of accounts has no account that looks like a net salaries, EPF, SOCSO, EIS, Lindung 24 Jam (SKBBK), PCB or zakat payable. Add them in Setup${e.uses_sql === false ? " once the chart exists" : ""}.`;
    return `<div class="banner grey"><b>Nothing is checked yet</b><span>${esc(d.summary)}${d.stopped ? "" : APPEND}</span></div>
      <h2 id="bsx-h2" tabindex="-1">Statutory payables</h2>
      <p class="note">${esc(note)}</p>
      ${!d.stopped && sug.length ? stSuggestTable(sug) : ""}
      <div class="row">${!d.stopped && sug.length ? `<button class="btn" type="button" id="bsx-use" data-st-use="1">Use these accounts</button>` : ""}${stSetupBtn()}</div>`;
  }
  const bad = d.problems.length > 0, open = S.open;
  const banner = `<div class="banner ${bad ? "warn" : d.empty ? "grey" : "ok"}"><b>${bad ? "Statutory payables to look at" : "Statutory payables"}</b><span>${esc(d.summary)}${d.journal_text ? ` ${esc(d.journal_text)}` : ""}</span></div>`;
  const more = sug.length ? `<div class="banner grey"><b>Not all checked yet</b><span>${esc(`${plural(sug.length, "more account")} suggested from the chart of accounts ${sug.length === 1 ? "isn't" : "aren't"} checked yet.`)}</span></div>
    ${stSuggestTable(sug)}<div class="row"><button class="btn" type="button" id="bsx-use" data-st-use="1">Use the rest</button></div>` : "";
  // the misposting: each document opens its lines under the banner
  const fix = e.uses_sql ? "Correct it in SQL Account with a journal moving the amount to the right account, then fetch again." : "Correct it with a journal moving the amount to the right account.";
  const mis = (d.postings || []).length ? `<div class="banner warn" role="group" aria-label="Employer's share on another account"><b>Employer's share on another account</b>${d.postings.map(p => {
      const key = `mp|${p.doc_no}`, on = open === key && state.bkDocs?.[p.doc_no];
      return `<span>${p.origin === "sql" ? bkDocBtn(p.doc_no, key, !!on) : `<span class="mono">${escNb(p.doc_no)}</span>`} ${esc(p.text.slice(p.doc_no.length))}${p.before_tracking ? ` <span class="pill grey">Before tracking</span>` : ""}</span>${on ? `<div role="region" aria-label="The account lines of ${esc(p.doc_no)}">${ledgerDocView(state.bkDocs[p.doc_no])}</div>` : ""}`;
    }).join("")}<span>${esc(fix)}</span></div>` : "";
  const legend = `<details class="st-legend"><summary>What the statuses mean</summary><ul>${ST_LEGEND.map(([n, t]) => `<li><b>${esc(n)}</b>: ${esc(t)}</li>`).join("")}</ul></details>`;
  const cards = [];
  for (const k of ST_ORDER) {
    d.accounts.filter(a => a.kind === k).forEach(a => cards.push(stCard(d, a)));
    (d.off || []).filter(o => o.kind === k).forEach(o => cards.push(stOff(o)));
  }
  d.accounts.filter(a => !ST_ORDER.includes(a.kind)).forEach(a => cards.push(stCard(d, a)));
  return `${banner}${more}${mis}
    <div class="row spread bk-h"><h2 id="bsx-h2" tabindex="-1">Statutory payables, ${esc(heads)}</h2>${stSetupBtn()}</div>
    <p class="note">Withheld is what the month's documents credit to the payable, with the corrections to it (a journal against the salary, shown as a correction, belongs to the month whose withholding it corrects). Paid is what the payments to the authority debit to it for that month (the month before their own first, else up to their own month), less any refund, with the employer's share they debit to its own account. For Net salaries payable, Net pay is what the payroll journal credits and Paid is what the salary payments debit. The balance is the payable's, from the books, at the end of the due day.</p>
    ${legend}${cards.join("")}`;
}

// A kind with no account: Not set up, with Go to Setup; one marked as not applying to the company (applies false): Not registered
// or Not used, with no nudge.
const stOff = o => `<div class="card-in st-off" aria-labelledby="bsx-c-${esc(o.kind)}">${icon("statutory")}<div><h3 id="bsx-c-${esc(o.kind)}">${esc(o.label)} <span class="pill grey">${esc(o.off)}</span></h3><span class="note">${esc(o.text)}</span></div>${o.applies === false ? "" : stSetupBtn("Go to Setup", `Go to Setup › Statutory accounts for ${o.label}`)}</div>`;

// One account's card: its months, the documents behind them (each opens its lines under its row) and the tracker payment.
function stCard(d, a) {
  const S = state.stat || {}, net = a.kind === "net", hasEmp = !!a.employer_code || !net, span = hasEmp ? 9 : 8, open = S.open;
  const btn = (x, m) => {
    if (x.origin !== "sql") return `<span class="mono">${escNb(x.doc_no)}</span>`;
    const key = `${a.id}|${m.month}|${x.doc_no}`;
    return bkDocBtn(x.doc_no, key, open === key && !!state.bkDocs?.[x.doc_no]);
  };
  const openNo = m => { const pre = `${a.id}|${m.month}|`; return open && open.startsWith(pre) ? open.slice(pre.length) : null; };
  const tracker = x => !x.tracker ? (x.origin === "sql" ? `<span class="muted">Not linked</span>` : "")
    : `<div><span>${esc(money(x.tracker.amount_sen == null ? null : x.tracker.amount_sen / 100))}</span> <span class="muted">${x.tracker.paid_date ? `paid ${esc(shortDate(x.tracker.paid_date))}` : "not paid"}</span></div>
      ${x.tracker.matches ? `<span class="pill ok" title="${net ? "The voucher pays the same amount as the net pay" : "The voucher pays the same amount to the statutory accounts"}">Agrees</span>` : `<span class="pill warn" title="The voucher pays ${esc(rmPlain(x.tracker.expected_sen))} to the statutory accounts">Voucher pays ${esc(rmPlain(x.tracker.expected_sen))}</span>`}
      <div><button type="button" class="linkish" data-st-pay="${esc(x.tracker.id)} ${esc(x.tracker.month)}" aria-label="Open the payment: ${esc(x.tracker.description || "")}, ${esc(money(x.tracker.amount_sen == null ? null : x.tracker.amount_sen / 100))}">Open the payment</button></div>`;
  const pill = m => {
    if (m.before_tracking) return `<span class="pill grey" title="Before the first month tracked: shown, never asked for">Before tracking</span>`;
    const words = net && m.status === "short" ? "Not paid in full" : ST_WORDS[m.status] || m.status;
    return `<span class="pill ${ST_PILL[m.status] || "grey"}">${esc(words)}</span>${m.paid_late ? ` <span class="pill warn">Paid late</span>` : ""}`;
  };
  const row = m => {
    const unc = m.status === "not_covered", no = openNo(m), docs = [...m.credits, ...m.payments];
    const lines = no && state.bkDocs?.[no] && docs.some(x => x.doc_no === no) ? `<tr class="sql-lines-row"><td colspan="${span}"><div role="region" aria-label="The account lines of ${esc(no)}">${ledgerDocView(state.bkDocs[no])}</div></td></tr>` : "";
    const pays = m.payments.length ? m.payments.map(x => `<div>${btn(x, m)} <span class="muted">${esc(shortDate(x.date))}</span></div>`).join("") : "—";
    const trk = unc ? "—" : m.payments.map(tracker).filter(Boolean).map(h => `<div>${h}</div>`).join("") || "—";
    const bal = unc || m.balance_due_sen == null ? "—" : m.balance_due_sen === 0 ? "nil" : m.balance_due_sen < 0 ? `${rmPlain(-m.balance_due_sen)} owed` : `${rmPlain(m.balance_due_sen)} paid ahead`;
    return `<tr id="bsx-r-${esc(a.id)}-${esc(m.month)}" tabindex="-1" class="${m.before_tracking || unc || m.status === "nothing" ? "muted" : ""}"><td data-label="${net ? "Payroll month" : "Month"}"><span>${esc(m.label)}</span><div class="note">Due ${esc(fmtDate(m.due))}</div></td>
      <td class="num" data-label="${net ? "Net pay" : "Withheld"}">${rmPlain(m.withheld_sen)}${!unc && m.credits.length ? `<div class="note">${m.credits.map(x => btn(x, m) + (x.correction ? ` <span class="muted">(correction)</span>` : "")).join(", ")}</div>` : ""}</td>
      ${hasEmp ? `<td class="num" data-label="Employer share">${unc ? "—" : rmCell(m.employer_sen)}</td>` : ""}<td class="num" data-label="Paid">${rmPlain(m.paid_sen)}</td>
      <td class="num" data-label="Difference">${!unc && m.difference_sen ? (m.difference_sen > 0 ? "+" : "−") + rmPlain(Math.abs(m.difference_sen)) : ""}</td>
      <td class="num" data-label="Balance at due date">${bal}</td>
      <td data-label="Status">${pill(m)}<div class="note">${esc(m.text)}</div></td><td data-label="Payment voucher">${pays}</td><td data-label="Tracker payment">${trk}</td></tr>${lines}`;
  };
  // the months before the first month tracked fold into one line when there are three or more
  const pre = a.months.filter(m => m.before_tracking), fold = pre.length >= 3, unf = !!(S.unfold || {})[a.id];
  let body = "";
  if (fold) {
    const first = monthName(pre[0].month).split(" ")[0], last = monthName(pre[pre.length - 1].month);
    body += `<tr class="st-fold"><td colspan="${span}"><button type="button" class="linkish" id="bsx-fold-${esc(a.id)}" data-st-fold="${esc(a.id)}" aria-expanded="${unf}">${unf ? "Hide" : "Show"} ${esc(first)} to ${esc(last)} (${pre.length} months)</button>
      <span class="muted">· before the first month tracked${d.first_month ? ` (${esc(monthName(d.first_month))})` : ""}: shown, never asked for.</span></td></tr>`;
    if (unf) body += pre.map(row).join("");
    body += a.months.filter(m => !m.before_tracking).map(row).join("");
  } else body = a.months.map(row).join("");
  const owed = a.opening_sen == null ? "unknown." : (() => {
    const o = -a.opening_sen, p = Math.min(Math.max(o, 0), a.brought_forward.paid_sen || 0);
    return o > 0 ? `${rmPlain(o)}${p ? `; ${rmPlain(p)} of it paid since.` : "."}` : o === 0 ? "nil." : `${rmPlain(-o)} paid ahead.`;
  })();
  const emp = net ? "The net pay the payroll journal owes the staff" : a.employer_code ? `Employer's share: ${a.employer_code} ${a.employer_name || ""}`.trim() : "No employer's share account";
  const caption = `${a.label}, ${d.from === d.to ? monthName(d.from) : `${monthName(d.from)} to ${monthName(d.to)}`}`;
  return `<div class="card-in st-card" aria-labelledby="bsx-c-${esc(a.id)}"><div class="row spread"><h3 id="bsx-c-${esc(a.id)}">${esc(a.label)} <span class="muted">· <span class="mono">${esc(a.payable_code)}</span> ${esc(a.payable_name || "")}</span></h3>
      <span class="note">${esc(emp)} · due by the ${esc(stOrd(a.due_day))} of the next month${net ? " (s.19)" : ""}</span></div>
    <p class="note">Owed at ${esc(fmtDate(a.opening_day))}: ${esc(owed)}</p>
    <div class="tbl-wrap bk-wide"><table class="st-table"><caption class="sr-only">${esc(caption)}</caption><thead><tr><th scope="col">${net ? "Payroll month" : "Month"}</th><th scope="col" class="num">${net ? "Net pay" : "Withheld"}</th>${hasEmp ? `<th scope="col" class="num">Employer share</th>` : ""}<th scope="col" class="num">Paid</th><th scope="col" class="num">Difference</th><th scope="col" class="num">Balance at due date</th><th scope="col">Status</th><th scope="col">Payment voucher</th><th scope="col">Tracker payment</th></tr></thead>
    <tbody>${body || `<tr><td colspan="${span}" class="empty">No months in this period.</td></tr>`}</tbody></table></div>
    ${stOther(a)}${bkNotes(a.notes)}</div>`;
}

// Net pay only: the entries on the account that aren't net pay (a credit from a document that isn't a payroll journal, and
// the debits that clear it), listed apart: the check leaves them out.
function stOther(a) {
  if (!a.other || !a.other.length) return "";
  const rows = a.other.map(x => `<tr><td data-label="Date">${esc(fmtDate(x.date))}</td><td data-label="Document"><span class="mono">${escNb(x.doc_no)}</span></td><td data-label="Description">${esc(x.description || "")}</td>
    <td class="num" data-label="Credit">${x.amount_sen > 0 ? rmPlain(x.amount_sen) : ""}</td><td class="num" data-label="Debit">${x.amount_sen < 0 ? rmPlain(-x.amount_sen) : ""}</td></tr>`).join("");
  return `<details class="st-other"><summary>Other entries on this account (${a.other.length})</summary><p class="note">${esc(a.other_text || "")}</p>
    <div class="tbl-wrap"><table class="st-table"><caption class="sr-only">Other entries on ${esc(a.payable_code)}, not net pay</caption><thead><tr><th scope="col">Date</th><th scope="col">Document</th><th scope="col">Description</th><th scope="col" class="num">Credit</th><th scope="col" class="num">Debit</th></tr></thead>
    <tbody>${rows}</tbody></table></div></details>`;
}

// Use these accounts (all suggestions), or Use this account (one): added as Setup would add them, then the check is drawn.
async function statutoryUse(t, one) {
  t.disabled = true; t.setAttribute("aria-busy", "true");
  const label = t.textContent; t.textContent = "Adding…";
  const here = pageHere(), [kind, code] = one ? one.split("|") : [null, null];
  const words = kind ? ((state.stat.data?.suggestion || []).find(x => x.kind === kind && x.payable_code === code)?.label || "The account") : null;
  try {
    const r = await api("/api/statutory/use-suggested", { json: kind ? { entity_id: state.entity, kind, payable_code: code } : { entity_id: state.entity } });
    toast(kind ? `${words} added` : `${plural(r.added, "statutory account")} added`, false, undoOffer(r));
  } catch (e) { toast(changeError(e), true); t.disabled = false; t.removeAttribute("aria-busy"); t.textContent = label; return; }
  await afterSaved(savedPagePart(here, () => drawStatutory({ saved: true })));
}

/* ---------- this page's own listeners ---------- */
document.addEventListener("click", ev => {
  const t = ev.target?.closest?.("button, a");
  if (!t || state.view !== "statutory") return;
  const ds = t.dataset || {}, S = state.stat;
  if (ds.stUse) return statutoryUse(t, null);
  if (ds.stUseOne) return statutoryUse(t, ds.stUseOne);
  if (ds.stPay) { const [id, month] = ds.stPay.split(" "); return goTo({ view: "entity", entity_id: state.entity, month, payment_id: +id }); }
  if (ds.stSetup) return navigate({ view: "setup", entity: state.entity, month: state.month, sub: "statutory_accounts", id: null, params: {} }, { fresh: true });
  if (ds.stFold) { (S.unfold ||= {})[ds.stFold] = !S.unfold[ds.stFold]; statPaint(); return $(`#bsx-fold-${ds.stFold}`)?.focus?.(); }
});
