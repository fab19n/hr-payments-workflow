"use strict";
/* ---------------- Overview ----------------
   The owner's redesign of 8 December (an approved preview; before it design/canvas/Main.dc.html), build plan section 4.4 for
   what the cards count. Top to bottom, inside .ov-page: the audit trail notice (pages/trail.js puts it above), the rollover
   banner, the month's heading with today's date, Open budget and Add a payment, Next up with Go (core/next.js), the Needs
   attention strip, then the cards: Payments; Accounting (its two charts under its cards, pages/ovcharts.js); HR. The company switcher in the top bar is the one company filter:
   All companies, or one company (the cards and Next up then show that company only).
   Each card is read on its own route (/api/overview/<card>), drawn as soon as it comes, and one that fails says
   "Could not load, try again" on its own card without hiding the others. A card shows one headline and one note; with All
   companies a row per company, and the companies added up where they agree. Once all four Accounting cards have answered,
   those with nothing to show are listed together as Nothing to show yet. HR shows only when one of its cards has something
   to show or failed. Never a pay figure, an IC, a bank account number or anything personal (the server gives counts and
   totals only). */
const OV_ROWS = [
  { key: "payments", head: m => `Payments · ${monthName(m)}`, ids: ["due", "checklist", "funds", "unapproved"] },
  { key: "accounting", head: m => `Accounting · ${monthName(m)}, balances as at today`, ids: ["pl", "customers", "bank", "suppliers"] },
  { key: "hr", head: () => "HR · today", note: "No pay, IC, leave type or medical detail", ids: ["leave", "dates", "headcount", "requests"] },
];
const OV_ACCT = OV_ROWS[1].ids;  // also the order inside Nothing to show yet
const OV_HR = OV_ROWS[2].ids;
const OV_GROUP = [...OV_ACCT, "charts"];  // what can be listed under Nothing to show yet: the cards and, apart from them, the charts
const OV_STACK = ["bank", "suppliers"];  // the two items stacked in the Accounting row's fourth column
const OV_MANY = 5;  // more companies than this: that many rows and Show all
// ready: the four Accounting cards have all answered once; grouped: those now under Nothing to show yet; hrShown: whether
// the HR section is on show; more: the cards whose every company row was asked for; chOpen and chAcct: the charts'
// figures tables left open and the bank account chosen where there is no total, by company.
const OV = { seq: 0, data: {}, done: null, rollGone: {}, scope: null, ready: false, grouped: {}, hrShown: false, more: {}, chOpen: {}, chAcct: {} };
// The company the switcher chose, or null for All companies.
const ovScope = () => state.view === "overview" && !state.addr.all ? state.entity : null;
const ovQuery = () => `month=${state.month}${ovScope() ? `&entity_id=${ovScope()}` : ""}`;
const monthOnly = k => monthName(k).split(" ")[0];
const r0 = n => Math.round(Math.abs(Number(n) || 0)).toLocaleString("en-MY");
const curWord = c => c === "MYR" ? "RM" : c;
// Whole ringgit (or another currency), keeping the sign: an overdrawn balance reads -RM 1,250.
const money0 = (n, c = "MYR") => `${Math.round(Number(n) || 0) < 0 ? "-" : ""}${curWord(c)} ${r0(n)}`;
// The same with sen, the sign in front as money0 has it: -RM 1,250.00.
const moneySigned = (n, c = "MYR") => Number(n) < 0 ? `-${money(-Number(n), c)}` : money(n, c);
// Sums per currency, ringgit first.
const ovBySum = sums => Object.entries(sums || {}).sort((a, b) => (a[0] !== "MYR") - (b[0] !== "MYR"));
const sumsText = sums => ovBySum(sums).map(([c, n]) => money(n, c)).join(" and ");
// The large amounts of Due and overdue, whole units, each currency on its own (never one added into another); a currency
// that comes to nothing is left out, so no amount reads RM 0.
const ovAmounts = sums => ovBySum(sums).filter(([, n]) => Math.round(n) !== 0).map(([c, n]) => money0(n, c));
// A link to a page for a company and month, as an address (core/router.js).
const ovHref = (view, entity, params = {}, month = state.month) => addrOf({ view, entity, month, sub: null, id: null, params }) || null;
const WEEKDAY_LONG = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
function longDay(iso) { const [y, m, d] = iso.split("-").map(Number); return `${WEEKDAY_LONG[new Date(y, m - 1, d).getDay()]} ${d} ${monthName(iso.slice(0, 7))}`; }

// ---------- the cards: per company, either { empty, short } or { u, n, head, headTone, line, lineTone, note, zero } ----------
// u is the unit: the companies are added up (sum) only when every company shown has the same one; else the main company's
// figure, its code in the note. asZero: an empty company that counts as none in a total. extra: a line of its own under the
// note (Before tracking). bit: that company's sentence for "where the figures come from". say: the words a card with nothing
// to show reads for one of the server's sentences. Profit or loss gives label and amt apart; Checklist its bar [done, total].
const ovStaff = short => c => c.empty ? { empty: c.empty, short } : { head: c.head || "", note: c.note || "", line: c.line || "" };
const ovWord = sen => sen < 0 ? "Loss" : "Profit";
// Customers overdue and Suppliers due with nothing to show: No balances counts as none in a total; a Kept here company with no
// books (review R43) says so and is left out of the All companies total, which names it; nothing fetched from SQL is neither.
const OV_NO_BOOKS_HERE = "No books kept here";
const ovPartyEmpty = e => e === "No balances" ? { empty: e, short: "None", asZero: true }
  : e === OV_NO_BOOKS_HERE ? { empty: e, short: OV_NO_BOOKS_HERE, leaveOut: "no books kept here" } : { empty: e, short: "Nothing fetched" };
const OV_CARDS = {
  attention: { title: "Needs attention", glyph: "ovWarn" },
  checklist: { title: "Checklist", glyph: "ovCheck", empty: "No checklist for this month yet",
    open: "Open checklist", where: ", Payments, Monthly checklist",
    href: c => ovHref("checklist", c.entity_id),
    src: () => `Items ticked on the Monthly checklist for ${monthName(state.month)}, out of that month's total.`,
    // A filed month says so with its day, ticked or not: on its company's row with All companies, in the note for one.
    get: c => c.empty ? { empty: c.empty, short: c.filed_at ? `No checklist · Filed ${shortDate(c.filed_at)}` : "No checklist yet",
        note: [c.tracked_from ? `Tracked from ${monthName(c.tracked_from)}` : "", c.filed_at ? filedWords(c.filed_at) : ""].filter(Boolean).join(" · ") }
      : { u: "items", n: c.done, t: c.total, bar: [c.done, c.total], head: `${c.done} of ${c.total}`, line: `${c.done} of ${c.total}${c.filed_at ? ` · Filed ${shortDate(c.filed_at)}` : ""}`,
        note: [c.total - c.done ? `${c.total - c.done} still to do` : "All done", c.filed_at ? filedWords(c.filed_at) : ""].filter(Boolean).join(" · ") },
    sum: L => { const n = L.reduce((s, x) => s + x.n, 0), t = L.reduce((s, x) => s + x.t, 0); return { head: `${n} of ${t}`, bar: [n, t], note: t - n ? `${t - n} still to do` : "All done" }; } },
  due: { title: "Due and overdue", glyph: "ovClock", chip: "Today", empty: "Nothing due", open: "Open payments not paid", where: ", Payments, Payments register, Not paid",
    href: c => ovHref("entity", c.entity_id, { tab: "unpaid" }, c.link_month || state.month),
    src: () => "Payments out not paid yet, as at today: what is overdue, and what falls due in the next 7 days, from every month still open. The link opens the oldest of those months; when they are in more than one month, each month has a link of its own.",
    get: c => {
      const n = c.overdue.n, n2 = c.soon.n, soon = n2 ? `${n2} due in the next ${c.days} days` : `nothing due in the next ${c.days} days`;
      const payN = (c.overdue.pay_n || 0) + (c.soon.pay_n || 0), zakatN = (c.overdue.zakat_n || 0) + (c.soon.zakat_n || 0);
      const personN = (c.overdue.person_n || 0) + (c.soon.person_n || 0);
      const bit = `${c.code}: ${n} overdue${n && sumsText(c.overdue.sums) ? `, ${sumsText(c.overdue.sums)}` : ""}; ${soon}${n2 && sumsText(c.soon.sums) ? `, ${sumsText(c.soon.sums)}` : ""}.`
        + (payN ? ` ${plural(payN, "pay payment")} (a salary, an allowance) counted but not added to the amounts.` : "")
        + (zakatN ? ` ${plural(zakatN, "zakat payment")} counted but not added to the amounts.` : "")
        + (personN ? ` ${plural(personN, "statutory payment")} (EPF, SOCSO or PCB of a company with one person on its payroll) counted but not added to the amounts.` : "");
      const f = { u: "n", n, n2, over: c.overdue.sums, due: c.soon.sums, days: c.days, payN, zakatN, personN };
      if (!n && !n2) return { ...f, over: {}, due: {}, zero: true, line: "None" };
      return { ...f, line: n ? `${sumsText(c.overdue.sums) || plural(n, "payment")} overdue` : `${n2} due`, lineTone: n ? "bad" : "", bit };
    },
    // the counts added up, and the amounts per currency (never one currency into another; pay is counted, never in them)
    sum: L => { const t = k => L.reduce((s, x) => s + x[k], 0);
      return { n: t("n"), n2: t("n2"), over: addSums(L.map(x => x.over)), due: addSums(L.map(x => x.due)), days: L[0].days, payN: t("payN"), zakatN: t("zakatN"), personN: t("personN") }; } },
  // The route is still funds. Only the part that is not pay (the server's bills_to_pay: everything still to pay except pay, claims and consultant fees too): never a total with pay, a shortfall, funds
  // to request or the balance, as any of them less what Due and overdue and Next up show would give one person's pay. The pointer
  // (ovCalm) says the full figure is on the Budget page. A company with its month not set up says so in a sentence of its own,
  // the server's (review R55).
  funds: { title: "Still to pay, excluding pay", glyph: "ovWallet", empty: () => `${monthName(state.month)} isn't set up yet: set it up on the Monthly checklist to see what is still to pay`,
    open: "Open Budget", where: ", Payments, Budget",
    href: c => ovHref("budget", c.entity_id), pointer: true,
    src: () => `From the Budget: what is still to pay for ${monthName(state.month)}, except pay. Pay is a payment type whose documents ask for a payslip (salaries, allowances): it is left out (a line typed by hand has no type, so it counts as not pay; a line moved onto a pay payment becomes pay and stays pay, so a bill moved there by mistake is left out until its line is deleted and added again). Zakat is left out too (about 2.5% of pay, it would tell one person's pay), and so are EPF, SOCSO, EIS, SKBBK, PCB and HRDF of a company with one person on its payroll (or whose head count isn't known). Bills, the other statutory payments, claims, consultant fees and other payments are in it; the full figure, with pay and zakat, is on the Budget page.`,
    get: c => {
      if (!c.set_up) return { empty: c.empty, short: "Not set up" };
      return { u: "RM", n: c.bills_to_pay, head: money0(c.bills_to_pay), line: money(c.bills_to_pay), note: "everything still to pay except pay",
        bit: `${c.code}: ${money(c.bills_to_pay)} still to pay, excluding pay, on ${shortDate(c.as_at)}.` };
    },
    sum: L => ({ head: money0(L.reduce((s, x) => s + x.n, 0)), note: "everything still to pay except pay" }) },
  unapproved: { title: "Paid without approval on file", glyph: "approval", hidden: true },
  bank: { title: "Bank", glyph: "ovBank", empty: () => `No statement imported for ${monthName(state.month)}`, open: "Open bank", where: ", Accounting, Bank and reconciliation",
    href: c => ovHref("bank", c.entity_id),
    src: () => "Balances at the latest statement line; in and out are the month's statement lines.",
    stale: cs => { const s = cs.filter(c => c.stale && c.runs_to).map(c => c.runs_to).sort()[0]; return s ? `Statement runs to ${shortDate(s)}` : ""; },
    get: c => {
      if (c.empty) return { empty: c.empty, short: "No statement" };
      const { head, note } = bankWords(c.totals);
      const curs = bankCurs(c.totals);
      return { u: "bank", totals: c.totals, head, line: curs.map(k => moneySigned(c.totals[k].balance, k)).join(" · "), note,
        bit: `${c.code}: ${c.accounts.map(a => `${a.label} ${money(a.balance, a.currency)} on ${shortDate(a.date)}`).join("; ")}.` };
    },
    // Each currency is added up on its own, across the companies that hold it; never one currency into another.
    sum: L => { const t = {};
      for (const x of L) for (const [k, v] of Object.entries(x.totals)) { const s = t[k] ||= { balance: 0, in: 0, out: 0 }; s.balance += v.balance; s.in += v.in; s.out += v.out; }
      return bankWords(t); } },
  pl: { title: "Profit or loss", glyph: "ovChart", sql: true, empty: "No books yet", open: "Open Books", where: ", Accounting, Books, Profit and loss",
    href: c => ovHref("books", c.entity_id, { tab: "pl" }),
    src: cs => { const to = cs.map(c => c.sql_to).filter(Boolean).sort()[0]; return to ? `From SQL's books, journal to ${shortDate(to)}.` : "From the books."; },
    // An account that moved but is not in the chart of accounts is left out of the profit: named, never passed over (R1).
    stale: cs => { const s = cs.filter(c => c.stale).map(c => c.sql_to).sort()[0];
      const out = cs.filter(c => c.left_out && c.left_out.length).map(c => `${cs.length > 1 ? `${c.code}: ` : ""}The profit leaves out ${c.left_out.join(", ")} (not in the chart of accounts), so it doesn't reconcile. Add ${c.left_out.length > 1 ? "them" : "it"} in Setup › Chart of accounts`);
      return [s ? `SQL data runs to ${shortDate(s)}, fetch again` : "", ...out].filter(Boolean).join(" · "); },
    get: c => {
      if (c.empty) return { empty: c.empty, short: c.empty === "No books yet" ? "No books yet" : "Nothing fetched" };
      const ytd = c.ytd_sen == null ? "year to date can't be worked out" : `${ovWord(c.ytd_sen)} ${money0(Math.abs(c.ytd_sen / 100))} year to ${c.upto < `${state.month}-01` || c.upto < lastDay(state.month) ? shortDate(c.upto) : "date"}`;
      // The month can't be worked out: never counted as 0 in a total (unknown).
      if (c.month_sen == null) return { u: "RM", n: 0, unknown: true, label: "", amt: "—", headTone: "muted", line: "Not worked out", lineTone: "muted", note: ytd,
        bit: c.upto < `${state.month}-01` ? `${c.code}: SQL's data runs to ${shortDate(c.sql_to)}, before ${monthName(state.month)}.` : `${c.code}: an opening balance is missing, so the month can't be worked out.` };
      const m = c.month_sen / 100;
      return { u: "RM", n: m, label: ovWord(c.month_sen), amt: money0(Math.abs(m)), headTone: m < 0 ? "bad" : "", line: `${ovWord(c.month_sen)} ${money(Math.abs(m))}`, lineTone: m < 0 ? "bad" : "", note: ytd };
    },
    unknownWhy: "the month can't be worked out", partial: "leave_out",
    sum: L => { const n = L.reduce((s, x) => s + x.n, 0); return { label: ovWord(n), amt: money0(Math.abs(n)), headTone: n < 0 ? "bad" : "", note: "this month, the companies together" }; } },
  customers: { title: "Customers overdue", glyph: "ovPeople", sql: true, empty: "No balances", open: "Open customers", where: ", Accounting, Customers and suppliers, customers",
    say: s => s === "No balances" ? "No balances over 30 days" : s,
    href: c => ovHref("parties", c.entity_id, { filter: "overdue" }),
    src: cs => { const to = cs.map(c => c.sql_to).filter(Boolean).sort()[0]; return `${to ? `As at ${shortDate(to)}, from SQL. ` : ""}Balances older than 30 days. Balances brought forward from before tracking are not counted as overdue: they show apart, as Before tracking.`; },
    stale: cs => { const s = cs.filter(c => c.stale).map(c => c.sql_to).sort()[0]; return s ? `as at ${shortDate(s)}, fetch again` : ""; },
    get: c => {
      if (c.empty && !c.before_tracking_sen) return ovPartyEmpty(c.empty);
      const n = c.overdue_sen / 100, bt = c.before_tracking_sen / 100, k = c.overdue_count;
      const extra = bt ? `Before tracking ${money0(bt)}` : "";
      return { u: "RM", n, k, bt, zero: !n && !bt, head: money0(n), headTone: n ? "bad" : "muted", line: n ? money(n) : "None", lineTone: n ? "bad" : "muted",
        note: k ? `${plural(k, "balance")} over 30 days` : "no balances over 30 days", extra,
        bit: bt ? `${c.code}: ${money(bt)} brought forward from before tracking (${plural(c.before_tracking_count, "balance")}), not counted as overdue.` : "" };
    },
    sum: L => { const n = L.reduce((s, x) => s + x.n, 0), k = L.reduce((s, x) => s + (x.k || 0), 0), bt = L.reduce((s, x) => s + (x.bt || 0), 0);
      return { head: money0(n), headTone: n ? "bad" : "muted", note: `${plural(k, "balance")} over 30 days`, extra: bt ? `Before tracking ${money0(bt)}` : "" }; } },
  suppliers: { title: "Suppliers due", glyph: "ovInbox", sql: true, empty: "No balances", open: "Open suppliers", where: ", Accounting, Customers and suppliers, suppliers",
    say: s => s === "No balances" ? "Nothing overdue or due in 14 days" : s,
    href: c => ovHref("parties", c.entity_id, { tab: "suppliers", filter: "due" }),
    src: cs => { const to = cs.map(c => c.sql_to).filter(Boolean).sort()[0]; return `${to ? `As at ${shortDate(to)}, from SQL. ` : ""}Bills overdue, and bills due in the next 14 days (a bill is taken as due 30 days after its date: SQL's exports carry no due dates).`; },
    stale: cs => { const s = cs.filter(c => c.stale).map(c => c.sql_to).sort()[0]; return s ? `as at ${shortDate(s)}, fetch again` : ""; },
    get: c => {
      if (c.empty && !c.before_tracking_sen) return ovPartyEmpty(c.empty);
      const n = c.overdue_sen / 100, d = c.due_sen / 100, bt = c.before_tracking_sen / 100;
      // A company's row says what is overdue; with nothing overdue, what is due soon; None only with neither.
      const line = n ? `${money(n)} overdue` : d ? `${money(d)} due in ${c.days} days` : "None";
      return { u: "RM", n, d14: d, bt, zero: !n && !d && !bt, head: `${money0(n)} overdue`, headTone: n ? "bad" : "muted", line, lineTone: n ? "bad" : d ? "" : "muted",
        note: d ? `${money0(d)} due in the next ${c.days} days` : `none due in the next ${c.days} days`, extra: bt ? `Before tracking ${money0(bt)}` : "",
        bit: c.overdue_count ? `${c.code}: ${plural(c.overdue_count, "bill")} overdue.` : "" };
    },
    sum: L => { const n = L.reduce((s, x) => s + x.n, 0), d = L.reduce((s, x) => s + (x.d14 || 0), 0), bt = L.reduce((s, x) => s + (x.bt || 0), 0);
      return { head: `${money0(n)} overdue`, headTone: n ? "bad" : "muted", note: d ? `${money0(d)} due in the next 14 days` : "none due in the next 14 days", extra: bt ? `Before tracking ${money0(bt)}` : "" }; } },
  // The Accounting section's two charts, read as one card; drawn by pages/ovcharts.js, this is what they say with nothing to draw.
  charts: { title: "Cash and income charts", glyph: "ovChart", empty: "No books yet", open: "Open Books", where: ", Accounting, Books",
    href: c => ovHref("books", c.entity_id, { tab: "pl" }),
    src: () => "The bank's book balance at each month end and each month's income and expenses, for the financial year that holds the month on show.",
    get: c => c.empty ? { empty: c.empty, short: c.empty === "No books yet" ? "No books yet" : c.empty === "Nothing fetched from SQL yet" ? "Nothing fetched" : "Nothing this year" }
      : { line: `Charts to ${shortDate(c.upto)}` } },
  // HR: the staff records come with slices 12 and 13, requests with slice 11. No link while empty.
  leave: { title: "On leave", glyph: "leave", empty: "Add your staff to see this", src: () => "From Leave, for today and this week. The type of leave is never shown.", get: ovStaff("No staff yet") },
  dates: { title: "Dates coming up", glyph: "reminder", empty: "Add your staff to see this", src: () => "Probation, contract, passport and permit dates in the next 60 days, counted with no names, and this month's birthdays and work anniversaries.", get: ovStaff("No staff yet") },
  headcount: { title: "Headcount", glyph: "staff", empty: "Add your staff to see this", src: () => "From Staff, as at today: people in employment, and joiners and leavers this month.", get: ovStaff("No staff yet") },
  requests: { title: "Requests waiting", glyph: "claim", empty: "Nothing waiting", src: () => "Waiting for approval on Approvals, and approved but not yet paid.", get: ovStaff("None") },
};
const addSums = list => { const t = {}; for (const s of list) for (const [k, v] of Object.entries(s || {})) t[k] = Math.round(((t[k] || 0) + v) * 100) / 100; return t; };
// The Bank card's words for balances per currency: the ringgit (else the first) currency as the headline with its in and out,
// every other currency's balance named after it ("also USD 17,480"). Balances keep their sign.
const bankCurs = totals => Object.keys(totals).sort((a, b) => (a !== "MYR") - (b !== "MYR") || (a < b ? -1 : 1));
function bankWords(totals) {
  const curs = bankCurs(totals), u = curs[0], t = totals[u];
  const more = curs.slice(1).map(k => money0(totals[k].balance, k)).join(", ");
  return { head: money0(t.balance, u), note: `in ${money0(t.in, u)} · out ${money0(t.out, u)}` + (more ? ` · also ${more}` : "") };
}
// "September 2026 was filed on 3 Oct": the month on show, marked as filed on that day.
const filedWords = at => `${monthName(state.month)} was filed on ${shortDate(at)}`;
const lastDay = m => { const [y, mm] = m.split("-").map(Number); return `${m}-${String(new Date(y, mm, 0).getDate()).padStart(2, "0")}`; };

// ---------- Needs attention: a thin strip, one link per counter that is not 0, each opening its list ----------
const OV_COUNTERS = [
  ["past_due", "Past due", "bad", c => ovHref("entity", c.entity_id, { tab: "unpaid", mark: "past_due" })],
  // payments past due in the company's other open months (review R12): the link opens the oldest of those months
  ["past_due_other", "Past due in other months", "bad", c => ovHref("entity", c.entity_id, { tab: "unpaid", mark: "past_due" }, c.past_due_other_month || state.month)],
  ["part_paid", "Part paid", "warn", c => ovHref("entity", c.entity_id, { tab: "attention", mark: "part_paid" })],
  ["docs_missing", "Documents missing", "warn", c => ovHref("checklist", c.entity_id, { tab: "missing" })],
  ["to_explain", "Lines to explain", "warn", c => ovHref("bank", c.entity_id, { filter: "to_explain" })],
  ["not_in_sql", "Not in SQL", "warn", c => ovHref("entity", c.entity_id, { tab: "nosql" })],
];
// The links' order: by counter, then by company.
const ovCounted = cs => OV_COUNTERS.flatMap(counter => cs.filter(c => c[counter[0]]).map(c => ({ c, counter })));
const ovStrip = inner => `<div class="ov-attn"><h2 id="ov-h-attention" class="ov-al" tabindex="-1">${icon("ovWarn")}Needs attention</h2>${inner}</div>`;
const ovNote = text => `<span class="ov-attn-note">${esc(text)}</span>`;
function ovAttention(d) {
  const all = !ovScope(), cs = d.companies, counted = ovCounted(cs);
  // A filed month always says so, with its day: never only "Nothing needs attention".
  if (!counted.length) return ovStrip(`<span class="ov-attn-none">Nothing needs attention</span>${cs.filter(c => c.filed)
    .map(c => ovNote(cs.length === 1 ? filedWords(c.filed_at) : `${c.code} · Filed ${shortDate(c.filed_at)}`)).join("")}`);
  const links = counted.map(({ c, counter: [k, label, tone, href] }) =>
    `<a class="ov-ctr" href="${esc(href(c) || "#/")}" id="ov-ctr-${k}-${c.entity_id}" aria-label="${esc(`${label}, ${c[k]}${all ? `, ${c.code}` : ""}. Opens its list`)}">${all ? `${esc(c.code)} · ` : ""}${label} <b class="${tone}">${c[k]}</b></a>`).join("");
  const notes = cs.map(c => {
    const note = c.filed ? `${all ? `Filed ${shortDate(c.filed_at)}` : filedWords(c.filed_at)}: nothing in it counts as to do` : c.before_tracking ? "Before tracking: only the lines to explain count" : "";
    return note ? ovNote(all ? `${c.code} · ${note}` : note) : "";
  }).join("");
  return ovStrip(links + notes);
}

// ---------- a card's parts ----------
const ovAbout = (id, source, title = OV_CARDS[id].title) => source ? `<details class="ov-about"><summary aria-label="${esc(`Where the figures come from: ${title}`)}" title="Where the figures come from">${icon("ovHelp")}</summary><div class="ov-pop" tabindex="0">${esc(source)}</div></details>` : "";
// A card of its own, or (item) one part of the stacked card or of Nothing to show yet.
function ovShell(id, body, { item, source, tile, cls } = {}) {
  const C = OV_CARDS[id], title = esc(C.title);
  if (item) return `<article class="ov-item" aria-labelledby="ov-h-${id}"><div class="ov-ihd"><span class="ov-iic" aria-hidden="true">${icon(C.glyph)}</span><h4 id="ov-h-${id}" tabindex="-1">${title}</h4>${ovAbout(id, source)}</div>${body}</article>`;
  return `<article class="ov-card${cls ? " " + cls : ""}" aria-labelledby="ov-h-${id}"><div class="ov-hd"><span class="ov-tile${tile ? " " + tile : ""}" aria-hidden="true">${icon(C.glyph)}</span><h3 id="ov-h-${id}" tabindex="-1">${title}</h3>${C.chip ? `<span class="ov-chip">${C.chip}</span>` : ""}${ovAbout(id, source)}</div>${body}</article>`;
}
const ovRetryButton = (id, why) => `<button type="button" class="ghost small" id="ov-retry-${id}" data-ov-retry="${id}" title="${esc(why || "")}">${icon("refresh")}Try again</button>`;
function ovLoading(id, item) {
  const sr = `<span class="sr-only">Loading ${esc(OV_CARDS[id].title)}</span>`;
  if (id === "attention") return ovStrip(`<span class="ov-attn-load" aria-busy="true">${sr}<span class="sk"></span></span>`);
  return ovShell(id, `<div aria-busy="true" class="ov-sk">${sr}<div class="sk" style="width:60%"></div><div class="sk"></div></div>`, { item });
}
function ovFailed(id, why, item) {
  const said = `<span role="alert" class="ov-alarm">${icon("ovWarn")}Could not load, try again</span>`, calm = `<span class="ov-fine">The other cards are not affected</span>`;
  if (id === "attention") return ovStrip(`${said}${ovRetryButton(id, why)}${calm}`);
  return ovShell(id, `<div class="ov-fail">${said}${ovRetryButton(id, why)}${calm}</div>`, { item, tile: "bad" });
}

// A row per company, each a link to the card's page for that company; more than 5 wait behind Show all.
function ovRows(id, per, sqlTo, small) {
  const C = OV_CARDS[id], all = OV.more[id] || per.length <= OV_MANY;
  const rows = (all ? per : per.slice(0, OV_MANY)).map(({ c, v }) => {
    const tone = v.empty || v.zero || v.lineTone === "muted" ? " quiet" : v.lineTone === "bad" ? " bad" : "", to = sqlTo(c), href = C.href && C.href(c);
    const inner = `<span class="ov-code">${esc(c.code)}</span> <span class="ov-val${tone}">${esc(v.empty ? v.short : v.line)}${to ? `<span class="ov-to"><span class="sr-only"> · </span>to ${esc(shortDate(to))}</span>` : ""}</span>`;
    return href ? `<a class="ov-corow" id="ov-r-${id}-${c.entity_id}" href="${esc(href)}">${inner}<span class="sr-only">${esc(C.where || "")}</span></a>`
      : `<div class="ov-corow" id="ov-r-${id}-${c.entity_id}">${inner}</div>`;
  }).join("");
  return `<div class="ov-cos${small ? " ov-small" : ""}">${rows}${all ? "" : `<button type="button" class="ov-allco" id="ov-more-${id}" data-ov-more="${id}">Show all ${per.length} companies</button>`}</div>`;
}

// A large figure of 100,000,000 or more is drawn a size down, so it stays whole: a number is never broken across lines.
const ovLong = s => /[0-9][0-9,]{9,}/.test(String(s)) ? " ov-long" : "";
// Due and overdue's figures: what is overdue large, what is due in the next days under it, and what the amounts leave out.
// Overdue payments with no amount to show (all pay, zakat or a one-person payroll's statutory) give their count as the large text, never RM 0.
function ovDueFigs(H) {
  const over = ovAmounts(H.over), big = a => `<b class="ov-big bad${ovLong(a)}">${esc(a)}</b>`;
  const left = [H.payN && plural(H.payN, "pay payment"), H.zakatN && plural(H.zakatN, "zakat payment"),
    H.personN && `${plural(H.personN, "statutory payment")} of a one-person payroll`].filter(Boolean);
  return `<div>${H.n ? `<span class="ov-over">${H.n} overdue</span>${(over.length ? over : [plural(H.n, "payment")]).map(big).join("")}` : `<b class="ov-mid">Nothing overdue</b>`}</div>
    <div><span class="ov-lbl">${H.n2 ? `${H.n2} due in the next ${H.days} days` : `nothing due in the next ${H.days} days`}</span>${H.n2 ? ovAmounts(H.due).map(a => `<b class="ov-mid">${esc(a)}</b>`).join("") : ""}</div>
    ${left.length ? `<span class="ov-fine">Amounts leave out ${left.join(" and ")}.</span>` : ""}`;
}

// Due and overdue counts every open month, but the register shows one month at a time (review R57): when a company's count
// spans more than one month, a link per month to its Not paid tab, oldest first, with how many each holds. With All
// companies each such company's links are named by its code. Nothing when every count is in one month (the card's link
// opens it).
function ovDueMonths(cs, many) {
  const lines = cs.filter(c => (c.months || []).length > 1).map(c => {
    const links = c.months.map(m => `<a class="link" id="ov-due-m-${c.entity_id}-${esc(m.month)}" href="${esc(ovHref("entity", c.entity_id, { tab: "unpaid" }, m.month))}">${esc(monthName(m.month))}</a> (${m.n})`).join(", ");
    return `<span class="ov-fine">${many ? `${esc(c.code)}: ` : "By month: "}${links}</span>`;
  });
  return lines.length ? `<div class="ov-due-months">${lines.join("")}</div>` : "";
}

// Whether a card has nothing to show: every company in view empty or zero.
const ovNothing = (id, d) => d.companies.every(c => { const v = OV_CARDS[id].get(c); return v.empty || v.zero; });

// A card from the server's answer d. grouped: it is listed under Nothing to show yet.
function ovCalm(id, d, grouped) {
  const C = OV_CARDS[id], cs = d.companies, per = cs.map(c => ({ c, v: C.get(c) }));
  const none = ovNothing(id, d), many = per.length > 1;
  const live = per.filter(x => !x.v.empty);
  // a company left out of the total (leaveOut: a Kept here company with no books, review R43) is named in its note instead
  const outs = per.filter(x => x.v.leaveOut);
  const agree = live.length > 0 && per.every(x => !x.v.empty || x.v.asZero || x.v.leaveOut) && new Set(live.map(x => x.v.u)).size === 1;
  const main = live.find(x => !x.v.zero) || live[0] || per[0];
  const dEmpty = typeof C.empty === "function" ? C.empty() : C.empty, say = C.say || (s => s);
  // H, the headline: head (Profit or loss: label and amt), headTone, note, extra, and the Checklist's and Due's own figures.
  let H = {};
  // A company whose figure is not known (no bank balance entered, a month that can't be worked out) is never added as 0:
  // with it there is no total (partial "none"), or a total of the others that says it leaves that company out ("leave_out").
  const unknown = per.filter(x => x.v.unknown), known = live.filter(x => !x.v.unknown);
  if (!none && many && unknown.length && C.sum) {
    // each company with why its figure is not known (its own reason, else the card's), those with the same reason together
    const whys = new Map();
    for (const x of unknown) { const w = x.v.why || C.unknownWhy; whys.set(w, [...(whys.get(w) || []), x.c.code]); }
    const said = [...whys].map(([w, cs]) => `${cs.join(" and ")}: ${w}`).join("; ");
    if (C.partial === "leave_out" && known.length && new Set(known.map(x => x.v.u)).size === 1) {
      const s = C.sum(known.map(x => x.v)); H = { ...s, note: `${s.note || ""} · leaves out ${said}` };
    } else H = { head: "No total", amt: "No total", headTone: "muted", note: said };
  } else if (!none) {
    if (many && agree && C.sum) {
      H = C.sum(live.map(x => x.v));
      if (outs.length) H.note = `${H.note || ""} · leaves out ${outs.map(x => `${x.c.code}: ${x.v.leaveOut}`).join("; ")}`;
    } else { H = { ...main.v }; if (many) H.note = main.c.code + (H.note ? " · " + H.note : " only"); }
  }
  const sentences = [...new Set(per.map(x => say(x.v.empty || dEmpty)))];
  const emptyText = sentences.length === 1 ? sentences[0] : say(per[0]?.v.empty || dEmpty);
  if (none && !many) H.note = per[0]?.v.empty && per[0].v.note || "";
  // An Accounting card says, for each company kept in SQL Account, the date SQL's data runs to (section 4.4): in the note for
  // one company, on each company's row with All companies.
  const sqlTo = c => C.sql && c.kind === "sql" && c.sql_to ? c.sql_to : null;
  if (!many && per[0] && sqlTo(per[0].c)) H.note = [H.note, `SQL data to ${shortDate(sqlTo(per[0].c))}`].filter(Boolean).join(" · ");
  const item = grouped || OV_STACK.includes(id), hero = !item && (id === "due" || id === "pl");
  // the company rows: with All companies, unless every company reads the same empty words (a filed one never does)
  const rows = many && (!none || sentences.length > 1 || cs.some(sqlTo) || new Set(per.map(x => x.v.empty ? x.v.short : x.v.line)).size > 1)
    ? ovRows(id, per, sqlTo, item) : "";
  const stale = C.stale ? C.stale(cs) : "", warn = stale ? `<span class="ov-stale">${esc(stale)}</span>` : "";
  const target = C.href && (cs.find(c => { const v = C.get(c); return !v.empty && !v.zero; }) || cs[0]);
  const href = target ? C.href(target) : null;
  const source = [C.src ? C.src(cs) : "", ...per.map(x => x.v.bit).filter(Boolean)].join(" ");
  const note = cls => H.note ? `<span class="${cls}">${esc(H.note)}</span>` : "";
  const tag = H.extra ? `<span class="ov-tag">${esc(H.extra)}</span>` : "";
  const tone = H.headTone ? " " + H.headTone : "";
  const alert = id === "due" && !none && H.n > 0;
  let figs;
  if (none) figs = `<span class="ov-why">${esc(emptyText)}</span>${note("ov-lbl")}${warn}`;
  else if (item) figs = `<b class="ov-num ov-sm${tone}">${esc(H.head)}</b>${note("ov-why")}${tag}${warn}`;
  else if (id === "due") figs = ovDueFigs(H) + ovDueMonths(cs, many);
  else if (id === "pl") figs = `<div>${H.label ? `<span class="ov-over${H.headTone === "bad" ? "" : " plain"}">${H.label}</span>` : ""}<b class="ov-big${tone}${ovLong(H.amt)}">${esc(H.amt)}</b>${note("ov-lbl ov-gap")}${warn}</div>`;
  else {
    const [done, total] = H.bar || [];
    const bar = H.bar ? `<div class="ov-prog" role="progressbar" aria-label="Checklist progress" aria-valuemin="0" aria-valuemax="${total}" aria-valuenow="${done}" aria-valuetext="${done} of ${total} items done"><div style="width:${total ? (done / total * 100).toFixed(1) : 0}%"></div></div>` : "";
    const pointer = C.pointer && href ? `<span class="ov-fine">The full figure, with pay, is on the <a class="link" id="ov-pointer-${id}" href="${esc(href)}">Budget page</a>.</span>` : "";
    figs = `<div><b class="ov-num${tone}${ovLong(H.head)}">${esc(H.head)}</b>${note("ov-lbl")}${bar}${tag}${pointer}${warn}</div>`;
  }
  const foot = href ? `<a class="ov-foot" id="ov-link-${id}" href="${esc(href)}">${esc(C.open)}<span class="sr-only">${esc(C.where || "")}</span> <span aria-hidden="true">›</span></a>` : "";
  const block = item ? figs : `<div class="${none ? "ov-calm" : "ov-figs"}">${figs}</div>`;
  const body = hero ? `<div class="ov-split"><div class="ov-figs">${figs}</div>${rows}</div>` : `${block}${rows}`;
  return ovShell(id, `${body}${foot}`, { item, source, tile: alert ? "bad" : "", cls: [hero ? "ov-hero" : "", alert ? "ov-alert" : ""].filter(Boolean).join(" ") });
}

// ---------- drawing the cards into their places ----------
// What a card has to say: busy, err, hidden, nothing (empty or zero for every company) or full. An answer the card can't
// read makes that card alone a failed one.
function ovState(id) {
  const x = OV.data[id];
  if (!x || x.busy) return "busy";
  if (x.err) return "err";
  try {
    if (!Array.isArray(x.d.companies)) throw new Error("The answer had no companies in it");
    if (OV_CARDS[id].hidden || x.d.companies.every(c => c.hidden)) return "hidden";
    if (id === "attention") return "full";
    return ovNothing(id, x.d) ? "nothing" : "full";
  } catch (e) { OV.data[id] = { err: e.message }; return "err"; }
}
function ovHtml(id, grouped) {
  const x = OV.data[id], item = grouped || OV_STACK.includes(id);
  if (!x || x.busy) return ovLoading(id, item);
  if (!x.err) {
    try { return id === "attention" ? ovAttention(x.d) : id === "charts" && !ovNothing(id, x.d) ? ovCharts(x.d) : ovCalm(id, x.d, grouped); }
    catch (e) { OV.data[id] = { err: e.message }; }
  }
  return ovFailed(id, OV.data[id].err, item);
}
function ovPlace(id) {
  const slot = $(`#ov-c-${id}`);
  if (!slot) return;
  const is = ovState(id), grouped = OV.ready && is === "nothing" && OV_GROUP.includes(id), under = OV_GROUP.includes(id) ? $(`#ov-g-${id}`) : null;
  const html = is === "hidden" ? "" : ovHtml(id, grouped);
  OV.grouped[id] = grouped;
  slot.innerHTML = grouped ? "" : html;
  slot.hidden = grouped || is === "hidden";
  if (under) { under.innerHTML = grouped ? html : ""; under.hidden = !grouped; }
  if (id === "charts") chShowLatest(slot);
}
// The Accounting row's fourth column: the stacked card while Bank or Suppliers is in it, and Nothing to show yet.
function ovColumn() {
  const n = OV_GROUP.filter(id => OV.grouped[id]).length;
  const box = $("#ov-nothing"), count = $("#ov-nothing-n"), stack = $("#ov-stack");
  if (box) box.hidden = !n;
  if (count) count.textContent = `· ${n}`;
  if (stack) stack.hidden = OV_STACK.every(id => OV.grouped[id]);
}
// HR shows only when one of its cards has something to show, or failed to load: decided once all four have answered.
function ovHr() {
  const section = $("#ov-hr");
  if (!section) return;
  const are = OV_HR.map(ovState);
  if (!are.includes("busy")) OV.hrShown = are.some(s => s === "full" || s === "err");
  section.hidden = !OV.hrShown;
}
// Draws one card, from what was read, its failure, or while it loads. The Accounting cards are grouped only once all four
// have answered; the ones with nothing to show then move together. The charts are never waited for: with nothing to draw
// they join them once the four have answered.
function ovPaint(id) {
  if (OV_GROUP.includes(id)) {
    if (!OV.ready && OV_ACCT.every(k => ovState(k) !== "busy")) {
      OV.ready = true;
      for (const k of OV_GROUP) if (k !== id && ovState(k) === "nothing") ovPlace(k);
    }
    ovPlace(id); ovColumn();
    return;
  }
  ovPlace(id);
  if (OV_HR.includes(id)) ovHr();
}
// Reads one card (its own route) and draws it; seq: the Overview drawn, so a late answer for a page since left is dropped. The cards are
// read side by side, so each is a draw of the page and no part (core/page.js).
function ovLoad(id, seq) {
  return pageDraw(null, async page => {
    OV.data[id] = { busy: true }; ovPaint(id);
    const x = await page.read(api(`/api/overview/${id}?${ovQuery()}`).then(d => ({ d }), e => ({ err: e.message || "Could not load" })));
    if (seq !== OV.seq || state.view !== "overview") return false;
    OV.data[id] = x; ovPaint(id);
    return true;
  });
}
// The page the answer was asked for is still on show: the same Overview drawn, the same month and company choice.
const ovSame = (seq, month, scope) => seq === OV.seq && state.view === "overview" && state.month === month && ovScope() === scope;
// Try again on one card: only that card is read again; once it is back and drawn, on the same page, the focus goes to its
// link (else its first counter, else its heading). A card that moved to Nothing to show yet is brought into view with it.
// An answer dropped as late moves no focus.
async function ovRetry(id) {
  if (!OV_CARDS[id]) return;
  const seq = OV.seq, month = state.month, scope = ovScope();
  if (!(await ovLoad(id, seq)) || !ovSame(seq, month, scope)) return;
  let to;
  if (id === "attention") {
    const first = ovCounted(OV.data[id]?.d?.companies || [])[0];
    to = first ? $(`#ov-ctr-${first.counter[0]}-${first.c.entity_id}`) : $(`#ov-h-${id}`);
  } else if (OV_HR.includes(id) && !OV.hrShown) to = $("#ov-row-accounting");  // the HR section went: nothing in it to focus
  else to = $(`#ov-link-${id}`) || $(`#ov-h-${id}`);
  to?.focus?.({ preventScroll: true });
  if (OV.grouped[id]) to?.scrollIntoView?.({ block: "nearest" });  // it left its place: never a focus off the screen
}
// Show all N companies: every row of that card, kept while on the Overview; the focus goes to the first row that was not there.
function ovMore(id) {
  const cs = OV.data[id]?.d?.companies;
  if (!OV_CARDS[id] || !cs) return;
  OV.more[id] = true; ovPaint(id);
  if (cs[OV_MANY]) $(`#ov-r-${id}-${cs[OV_MANY].entity_id}`)?.focus?.({ preventScroll: true });
}

// A card's "?" closes on a click outside it, and on Escape (core/listeners.js).
const ovAbouts = () => [...(document.querySelectorAll?.("details.ov-about[open]") || [])];
function ovAboutAway(target) { for (const d of ovAbouts()) if (!d.contains(target)) d.open = false; }
function ovAboutEscape() {
  const open = ovAbouts();
  for (const d of open) { const inside = d.contains(document.activeElement); d.open = false; if (inside) d.querySelector?.("summary")?.focus?.({ preventScroll: true }); }
  return open.length > 0;
}

// ---------- the rollover banner ----------
// Shown on the current payroll month when a company in view has the next month set up already: it names those companies and
// counts only their Next up rows of the month on show (build plan 4.3). Dismiss hides it for this month and company choice.
function ovRollover(ro, next) {
  const key = `${state.month}:${ovScope() || "all"}`;
  if (!ro || ro.error || !Array.isArray(ro.set_up) || next.error || OV.rollGone[key] || state.month !== currentCycle()) return "";
  const inView = (state.meta.entities || []).filter(e => isActive(e) && (!ovScope() || e.id === ovScope()));
  const named = inView.filter(e => ro.set_up.includes(e.id));
  if (!named.length) return "";
  const ids = new Set(named.map(e => e.id)), n = next.items.filter(r => r.month === state.month && ids.has(r.entity_id)).length;
  if (!n) return "";
  const nm = monthOnly(ro.next_month), title = named.length === inView.length ? `${nm} has started` : `${named.map(e => e.code).join(" and ")}'s ${nm} is set up`;
  return `<div role="status" class="ov-note ov-roll noprint" id="ovRoll">${icon("ovCal")}<div class="ov-note-text"><b>${esc(title)}</b>
    <span>You are looking at ${esc(monthOnly(state.month))}, which is still open: ${plural(n, "thing")} left.</span></div>
    <div class="ov-note-acts"><button type="button" class="btn" data-ov-roll="go">Go to ${esc(nm)}</button><button type="button" class="ghost" data-ov-roll="dismiss">Dismiss</button></div></div>`;
}
async function ovRoll(what) {
  if (what === "dismiss") { OV.rollGone[`${state.month}:${ovScope() || "all"}`] = true; $("#ovRoll")?.remove?.(); const b = $("#ovRollBox"); if (b) b.innerHTML = ""; $("#ov-next-h")?.focus?.({ preventScroll: true }); return; }
  if (!(await closeDrawer())) return;
  state.month = shiftMonth(state.month, 1); state.addr.params = {};
  return redraw();
}

// Next up's chip says whose rows it lists: the switcher's company, or All companies (core/next.js nextCard).
function ovWho() {
  const e = ovScope() ? ent() : null;
  return `<span class="ov-chip">${e ? `<b>${esc(e.code)}</b> · ${esc(keptLabel(e))}` : "All companies"}</span>`;
}

// ---------- the page ----------
async function viewOverview(main) { return pageDraw("main", page => overviewDraw(page, main)); }
async function overviewDraw(page, main) {
  const seq = ++OV.seq, scope = ovScope();
  if (!String(render.last || "").startsWith("overview:")) OV.more = {};  // come from another page: the company rows are short again
  Object.assign(OV, { data: {}, scope, ready: false, grouped: {}, hrShown: false });
  const live = (state.meta.entities || []).filter(isActive);
  if (!live.length) {
    main.innerHTML = `<section class="card ov-first"><h2>Add your first company</h2><div class="note">There is no company yet, so there is nothing to work out. Records stay on this PC. Nothing is sent anywhere.</div>
      <div class="row"><a class="btn" href="#/admin/setup/entities">${icon("plus")}Add your first company</a></div></section>`;
    OV.done = Promise.resolve();
    return;
  }
  const [next, ro] = await page.read(Promise.all([loadNext(scope), api(`/api/overview/rollover?${ovQuery()}`).catch(e => ({ error: e.message }))]));
  if (seq !== OV.seq) return;
  // Nothing answered at all (the records can't be reached): the page's own Couldn't load card, not a page of failed cards.
  if (next.error && ro.error) throw new Error(next.error);
  const budgetTo = ovHref("budget", scope || state.entity || firstEntityId());
  const slot = id => `<div class="ov-slot${id === "due" || id === "pl" ? " ov-wide" : ""}" id="ov-c-${id}"${OV_CARDS[id].hidden ? " hidden></div>" : `>${ovLoading(id, OV_STACK.includes(id))}</div>`}`;
  // The Accounting row's places: Profit or loss, Customers overdue, then Bank and Suppliers due stacked, with Nothing to show
  // yet under them.
  // The stacked card has a heading for a screen reader only, so its two h4s are not read as part of Customers overdue.
  const column = `<div class="ov-col"><div class="ov-card ov-stack" id="ov-stack"><h3 class="sr-only">Bank and suppliers</h3>${OV_STACK.map(slot).join("")}</div>
    <article class="ov-card ov-dashed" id="ov-nothing" aria-labelledby="ov-nothing-h" hidden><h3 id="ov-nothing-h" class="ov-dh">Nothing to show yet <span id="ov-nothing-n"></span></h3>
    ${OV_GROUP.map(id => `<div class="ov-slot" id="ov-g-${id}" hidden></div>`).join("")}</article></div>`;
  const sections = OV_ROWS.map(r => `<section class="ov-sec"${r.key === "hr" ? ` id="ov-hr" hidden` : ""} aria-labelledby="ov-row-${r.key}">
      <div class="ov-sec-head"><h2 id="ov-row-${r.key}" class="ov-rh" tabindex="-1">${esc(r.head(state.month))}</h2>${r.note ? `<span class="ov-fine">${esc(r.note)}</span>` : ""}</div>
      <div class="ov-grid">${r.key === "accounting" ? r.ids.filter(id => !OV_STACK.includes(id)).map(slot).join("") + column : r.ids.map(slot).join("")}</div>${r.key === "accounting" ? slot("charts") : ""}</section>`).join("");
  main.innerHTML = `<div class="ov-page">
    <div id="ovRollBox">${ovRollover(ro, next)}</div>
    <div class="ov-bar"><div class="ov-bar-words"><h1>${esc(monthName(state.month))} cycle</h1><span>${esc(longDay(dayKey()))}</span></div>
      <div class="ov-bar-acts noprint">${budgetTo ? `<a class="ghost" href="${esc(budgetTo)}">Open budget</a>` : ""}<button type="button" class="btn" id="addPayment">${icon("plus")}Add a payment</button></div></div>
    <div id="nextUp">${nextCard(next)}</div>
    <section aria-labelledby="ov-h-attention"><div class="ov-slot" id="ov-c-attention">${ovLoading("attention")}</div></section>
    ${sections}</div>`;
  // the charts are asked for last: they take longer to work out, and nothing else waits for them
  const ids = ["attention", ...OV_ROWS.flatMap(r => r.ids), "charts"].filter(id => !OV_CARDS[id].hidden);
  OV.done = Promise.all(ids.map(id => ovLoad(id, seq)));
}
