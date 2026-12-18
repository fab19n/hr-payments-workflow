"use strict";
/* ---------------- Addresses ----------------
   Every page has an address, so Back, Forward and Refresh keep your place and a link lands on a filter:
     #/<company code | all>/<YYYY-MM>/<area>/<page>[/<id>][?<filters>]   a page of one month
     #/<company code>/<area>/<page>[/<id>][?<filters>]                    a page with no month
     #/<area>/<page>[/<kind>[/<id>]]                                      a page with no company
   Only the company code, the month, the page's words, a record number and the filter keys below ever go in an address:
   never a name, an amount or anything personal. ROUTES is the one table of pages (state.view is the page's key in it);
   addrOf(place) writes a place as an address and parseAddr(hash) reads one back (null when it is not one of ours).
   A place is { view, entity (id, "all" or null), month, sub, id, params }: sub and id are the Setup section and record, or the
   payment to open on the register; params are the filters (mark, pay, task, as_at, filter, account, tab, from, to, and the audit trail's entry).
   navigate(place) writes the address and applies the place; applyPlace(place) sets the state and draws; go() and goTo() call
   navigate. Setup's section for recurring payments (#/admin/setup/payees) is the Recurring page; goSetupRecord() (pages/setup.js) opens a Setup record by its address. Known departure from the design: Setup is #/admin/setup[/<kind>[/<id>]] with today's server kind names; the design's
   #/<CODE>/admin/setup/<group>/<page> (companies, hr/approvers) comes with the Setup HR group. Where the page has no real location or history (the test stand-ins) a place is applied with no address. */

// The areas of the menu (core/menu.js draws it): the first word of an address after the company and month.
const AREAS = ["payments", "accounting", "hr", "admin"];
const DATE_RE = /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/, MONTH_RE = /^\d{4}-(0[1-9]|1[0-2])$/;
const IDS_RE = /^\d{1,9}(,\d{1,9}){0,199}$/;
// The tabs a page's address may name (All, the first tab, is left out of the address): the Payments register's and the Monthly
// checklist's (slice 2); Customers and suppliers' side (slice 7); any other page with a tab filter is Books, whose tabs of
// before slice 7 (customers, suppliers, statutory) still open the pages those became.
const PAGE_TABS = { entity: ["unpaid", "attention", "nosql", "lines", "complete"], checklist: ["open", "done", "missing"], einvoices: ["received", "self-billed"], parties: ["suppliers"] };
const BOOKS_TABS = ["tb", "gl", "pl", "bs", "customers", "suppliers", "statutory"];
const BOOKS_OLD_TABS = ["customers", "suppliers", "statutory"];
// The filters an address may carry, and what each may hold (for the page given). Nothing else is read from or written to an address.
const PARAM_RULES = {
  mark: v => /^[a-z0-9][a-z0-9_-]{0,40}$/.test(v), pay: v => IDS_RE.test(v), task: v => IDS_RE.test(v),
  as_at: v => DATE_RE.test(v), filter: (v, view) => view === "parties" ? v === "overdue" || v === "due" : v === "to_explain", account: v => /^\d{1,9}$/.test(v),
  tab: (v, view) => (PAGE_TABS[view] || BOOKS_TABS).includes(v), from: v => DATE_RE.test(v), to: v => DATE_RE.test(v),
  entry: v => /^[1-9]\d{0,11}$/.test(v),  // the audit trail opened on one entry (Check this pack's Open in the audit trail)
};
// view (the page's key in state.view) -> its address. company: "any" (a code or all), "one" (a code) or "none"; month: the
// page is one month's. The draw function is looked up when it is wanted: the page scripts come after this one.
const ROUTES = {
  overview: { area: null, page: "overview", company: "any", month: true, params: [], draw: () => viewOverview },
  entity: { area: "payments", page: "register", company: "one", month: true, params: ["mark", "pay", "tab"], draw: () => viewEntity },
  budget: { area: "payments", page: "budget", company: "one", month: true, params: ["as_at"], draw: () => viewBudget },
  payees: { area: "payments", page: "recurring", company: "one", month: true, params: [], draw: () => viewPayees },
  bank: { area: "accounting", page: "bank", company: "one", month: true, params: ["filter", "account"], draw: () => viewBank },
  sql: { area: "accounting", page: "sql", company: "one", month: true, params: [], draw: () => viewSql },
  books: { area: "accounting", page: "books", company: "one", month: false, params: ["tab", "from", "to"], draw: () => viewBooks },
  payroll: { area: "hr", page: "payroll/workbook", company: "one", month: true, params: [], draw: () => viewPayroll },
  audit: { area: "admin", page: "audit-pack", company: "one", month: true, params: [], draw: () => viewAudit },
  trail: { area: "admin", page: "audit-trail", company: "none", month: false, params: ["entry"], draw: () => viewTrail },
  settings: { area: "admin", page: "backup", company: "none", month: false, params: [], draw: () => viewSettings },
  setup: { area: "admin", page: "setup", company: "none", month: false, params: [], draw: () => viewSetup },
  // The pages the menu adds (step 0e). Staff, Leave, Claims and advances, Approvals and To pay are not built yet (Coming soon);
  // Sales, Purchases, Journals and Period close are the Kept here placeholders. pages/placeholders.js draws them. e-Invoices is its
  // own page (slice 6, pages/einvoices.js); Customers and suppliers (pages/parties.js: the side, the Overview cards' filter and the
  // dates) and Statutory payables (pages/statutory.js: the dates) are their own pages since slice 7.
  staff: { area: "hr", page: "staff", company: "one", month: false, params: [], draw: () => viewStaff },
  leave: { area: "hr", page: "leave", company: "one", month: false, params: [], draw: () => viewLeave },
  claims: { area: "hr", page: "claims", company: "one", month: false, params: [], draw: () => viewClaims },
  approvals: { area: "payments", page: "approvals", company: "one", month: false, params: [], draw: () => viewApprovals },
  topay: { area: "payments", page: "to-pay", company: "one", month: false, params: [], draw: () => viewToPay },
  einvoices: { area: "accounting", page: "einvoices", company: "one", month: true, params: ["tab"], draw: () => viewEinvoices },
  parties: { area: "accounting", page: "parties", company: "one", month: false, params: ["tab", "filter", "from", "to"], draw: () => viewParties },
  statutory: { area: "accounting", page: "statutory", company: "one", month: false, params: ["from", "to"], draw: () => viewStatutory },
  sales: { area: "accounting", page: "sales", company: "one", month: false, params: [], draw: () => viewSales },
  purchases: { area: "accounting", page: "purchases", company: "one", month: false, params: [], draw: () => viewPurchases },
  journals: { area: "accounting", page: "journals", company: "one", month: false, params: [], draw: () => viewJournals },
  close: { area: "accounting", page: "period-close", company: "one", month: false, params: [], draw: () => viewPeriodClose },
  // Slice 2: the Monthly checklist, split from the company month page (the register keeps the key entity). pages/checklist.js draws it.
  checklist: { area: "payments", page: "checklist", company: "one", month: true, params: ["mark", "task", "tab"], draw: () => viewChecklist },
};
const ROUTER = { at: null, busy: 0, i: 0 };  // at: the address last written or applied; busy: our own change is going on, so a hashchange or a sync is not a new place; i: the number of the history entry on show
const placeLoc = () => typeof window !== "undefined" && window.location && typeof window.location.hash === "string" ? window.location : null;
const ROUTE_WORDS = r => [...(r.area ? [r.area] : []), ...r.page.split("/")];
const homePlace = () => ({ view: "overview", entity: "all", month: state.month, sub: null, id: null, params: {} });
const entCode = id => state.meta?.entities.find(e => e.id === +id)?.code || null;
const entByCode = code => state.meta?.entities.find(e => String(e.code).toLowerCase() === String(code).toLowerCase()) || null;
const booksTab = B => B.tab === "ledger" ? "gl" : B.tab;

// Only the filters this page has, and only valid ones; in the table's order.
function cleanParams(view, raw) {
  const out = {};
  for (const k of ROUTES[view]?.params || []) { const v = raw?.[k]; if (v != null && v !== "" && PARAM_RULES[k](String(v), view)) out[k] = String(v); }
  return out;
}

// A place as an address (a string starting #/), or null for a page that is not in ROUTES.
function addrOf(place) {
  const R = ROUTES[place?.view];
  if (!R) return null;
  const seg = [];
  if (R.company !== "none") {
    const id = place.entity === "all" || place.entity == null ? (R.company === "any" ? "all" : state.entity ?? firstEntityId()) : place.entity;
    const code = id === "all" ? "all" : entCode(id);
    if (!code) return null;
    seg.push(encodeURIComponent(code));
  }
  if (R.month) seg.push(MONTH_RE.test(place.month || "") ? place.month : state.month);
  seg.push(...ROUTE_WORDS(R));
  if (place.view === "entity" && /^\d+$/.test(String(place.id ?? ""))) seg.push(String(place.id));
  if (place.view === "setup" && /^[a-z][a-z0-9_]*$/.test(place.sub || "")) { seg.push(place.sub); if (/^\d+$/.test(String(place.id ?? ""))) seg.push(String(place.id)); }
  const q = Object.entries(cleanParams(place.view, place.params)).map(([k, v]) => `${k}=${v}`).join("&");
  return "#/" + seg.join("/") + (q ? "?" + q : "");
}

// An address as a place, or null when it is not one: another shape, an unknown company, a bad month, an unknown page, a page
// given a company or month it does not have, or all on a page that is one company's.
function parseAddr(hash) {
  if (!state.meta) return null;
  let s = String(hash ?? "");
  if (s[0] === "#") s = s.slice(1);
  const qi = s.indexOf("?"), path = qi < 0 ? s : s.slice(0, qi), query = qi < 0 ? "" : s.slice(qi + 1);
  if (path[0] !== "/") return null;
  let segs = path.slice(1).split("/");
  if (segs[segs.length - 1] === "") segs.pop();
  try { segs = segs.map(decodeURIComponent); } catch { return null; }
  if (!segs.length || segs.some(x => !x || /[\/?#\s]/.test(x))) return null;
  let co = null, month = null;
  if (!(segs[0] === "admin" && ["audit-trail", "backup", "setup"].includes(segs[1]))) {
    co = segs.shift();
    if (MONTH_RE.test(segs[0] || "")) month = segs.shift();
  }
  let view = null, extra = [];
  for (const [v, R] of Object.entries(ROUTES)) {
    for (const page of [R.page, ...(R.alias || [])]) {
      const words = [...(R.area ? [R.area] : []), ...page.split("/")];
      if (words.every((w, i) => segs[i] === w)) { view = v; extra = segs.slice(words.length); break; }
    }
    if (view) break;
  }
  const R = ROUTES[view];
  // Customers and suppliers and Statutory payables carried the month before slice 7: such an address still opens, without it.
  if (month && (view === "parties" || view === "statutory")) month = null;
  if (!R || !!month !== R.month || (R.company === "none") !== (co == null)) return null;
  let entity = null, sub = null, id = null;
  if (R.company !== "none") {
    if (co.toLowerCase() === "all") { if (R.company !== "any") return null; entity = "all"; }
    else { const e = entByCode(co); if (!e) return null; entity = e.id; }
  }
  if (view === "entity") { if (extra.length > 1 || (extra.length && !/^\d{1,9}$/.test(extra[0]))) return null; id = extra[0] || null; }
  else if (view === "setup") {
    if (extra.length > 2 || (extra[0] && !/^[a-z][a-z0-9_]*$/.test(extra[0])) || (extra[1] && !/^\d{1,9}$/.test(extra[1]))) return null;
    sub = extra[0] || null; id = extra[1] || null;
  } else if (extra.length) return null;
  const raw = {};
  for (const part of query.split("&")) {
    if (!part) continue;
    const eq = part.indexOf("=");
    try { raw[decodeURIComponent(eq < 0 ? part : part.slice(0, eq))] = eq < 0 ? "" : decodeURIComponent(part.slice(eq + 1)); } catch { /* a malformed pair is left out */ }
  }
  // A register address of before slice 2 that names checklist items (?task=, the checklist was part of that page) opens them on
  // the Monthly checklist, marked.
  if (view === "entity" && !id && raw.task != null && PARAM_RULES.task(String(raw.task))) { view = "checklist"; delete raw.pay; }
  return { view, entity, month, sub, id, params: cleanParams(view, raw) };
}

// The place the state is in now: what addrOf needs to write the address of the page on show. Books and Setup keep their
// own state (the tab, dates, section and record), so those are read live; the other filters are what the place asked for.
function placeFromState() {
  const v = state.view, R = ROUTES[v] || ROUTES.overview, p = { view: R === ROUTES[v] ? v : "overview", entity: null, month: null, sub: null, id: null, params: {} };
  if (R.company !== "none") p.entity = v === "overview" && state.addr.all ? "all" : state.entity;
  if (R.month) p.month = state.month;
  if (v === "entity") { p.id = state.addr.id; p.params = state.addr.params; }
  else if (v === "books") { const B = state.books, same = B.entity === state.entity; p.params = { tab: booksTab(B), from: same ? B.from : null, to: same ? B.to : null }; }
  else if (v === "parties") {
    const P = state.parties, same = P.entity === state.entity;
    p.params = { tab: P.side === "suppliers" ? "suppliers" : null, filter: P.filter, from: same ? P.from : null, to: same ? P.to : null };
  }
  else if (v === "statutory") { const S = state.stat, same = S.entity === state.entity; p.params = { from: same ? S.from : null, to: same ? S.to : null }; }
  else if (v === "setup") { p.sub = state.setup.kind; p.id = state.setup.id; }
  else p.params = state.addr.params;
  return p;
}
const currentAddr = () => addrOf(placeFromState());

// Writes an address: a new history entry, or (replace) in place of the current one. The same address writes nothing.
function writeAddr(addr, replace) {
  const L = placeLoc();
  if (!L || !addr) return;
  if (L.hash === addr) { ROUTER.at = addr; return; }
  ROUTER.at = addr;  // set first: the hashchange our own write raises is then not a new place
  const H = window.history && window.history.replaceState ? window.history : null;
  if (replace) { if (H) H.replaceState({ i: ROUTER.i }, "", addr); else if (L.replace) L.replace(addr); }
  else { L.hash = addr; ROUTER.i++; if (H) H.replaceState({ i: ROUTER.i }, "", addr); }  // every entry of ours is numbered, so Keep editing can step back to it
}
const entryNo = () => { const s = window.history && window.history.state; return s && typeof s.i === "number" ? s.i : null; };
// The address follows the state when a page changes something an address holds (a tab, a section, an account, the month).
function syncAddr(replace = true) { if (!ROUTER.busy) { writeAddr(currentAddr(), replace); if (state.meta) renderNav(); } }  // the menu lights the page the tab or section moved to
// After a page was drawn: the address says what is really on show (a page the company does not use, a month moved on).
function settleAddr() { const a = currentAddr(); if (a && placeLoc() && placeLoc().hash !== a) writeAddr(a, true); }

// Sets the state from a place and draws it. opts: write (put the address in the history first), replace (in place of the
// current entry), fresh (a page change: searches and the review start again, as go() always did), link (arrived by a link or
// address: the page starts at the top and a bank page takes its focus), fromAddress (also: a page this company doesn't use
// gives the Overview and the toast), bad (the address was not one of ours: the Overview and the toast), then (done once the
// page is drawn, unless you have gone elsewhere or asked for a dialog by then).
async function applyPlace(place, opts = {}) {
  ROUTER.busy++;
  try {
    // Recurring payments has one home, Payments › Recurring: its old Setup address opens it there (Setup's menu links to it).
    if (place.view === "setup" && place.sub === "payees" && (state.entity ?? firstEntityId()) != null) place = { view: "payees", entity: state.entity ?? firstEntityId(), month: state.month, sub: null, id: null, params: {} };
    let e = place.entity && place.entity !== "all" ? state.meta.entities.find(x => x.id === +place.entity) : null;
    if (opts.bad) { toast("That address isn't used here. Showing the Overview."); place = homePlace(); }
    else if (opts.fromAddress) {
      const gone = e && unusedPage(place.view, e);
      if (gone) { switchedNote(gone, e, PAGE_RULES[place.view]?.plural); place = { ...homePlace(), month: place.month || state.month }; }
    }
    // A Books address of before slice 7 that names its Customers and suppliers or Statutory tab opens that page, with its dates.
    const oldTab = place.view === "books" && BOOKS_OLD_TABS.includes(place.params?.tab) ? place.params.tab : null;
    if (oldTab) place = { ...place, view: oldTab === "statutory" ? "statutory" : "parties", params: { ...place.params, tab: oldTab === "suppliers" ? "suppliers" : null } };
    const v = place.view, R = ROUTES[v], p = cleanParams(v, place.params), B = state.books, was = `${state.view}:${state.entity}`;
    state.view = v;
    if (v !== "setup") setupLeft();  // what Setup keeps only while it is on show (the rows Show more showed, the link after an import) goes
    if (place.entity && place.entity !== "all") state.entity = +place.entity;
    if (!state.entity) state.entity = firstEntityId();
    // Arriving at an SQL import page from another page or company: an import's result is not shown again. Dropped here, not by the page's draw:
    // a late change's reading back can end that draw before it gets there, and its own draw keeps the result (it may read back that import).
    if (v === "sql" && was !== `sql:${state.entity}` && state.sq) Object.assign(state.sq, { done: null, arrive: false });
    if (R.month && MONTH_RE.test(place.month || "")) state.month = place.month;
    if (opts.fresh) {
      state.recon.rv = null; state.payeeSaved = null; state.reg = null; state.cl = null;
      for (const k in state.lists) { state.lists[k].q = ""; if (k.startsWith("setup-")) setupMoreReset(k); }  // searches start again, and so do Setup's 25 rows
    }
    state.addr = { all: place.entity === "all", id: v === "entity" && place.id ? String(place.id) : null, params: p };
    state.openPayment = state.addr.id ? +state.addr.id : null;
    state.mark = v !== "entity" && v !== "checklist" ? null : p.pay ? { pay: x => p.pay.split(",").map(Number).includes(x.id) }
      : p.task ? { task: t => p.task.split(",").map(Number).includes(t.id) } : p.mark ? markFor(p.mark) : null;
    state.asAt = v === "budget" ? p.as_at || null : null;
    state.bankOnly = v === "bank" && p.filter === "to_explain";
    if (opts.link) state.focusBank = v === "bank" ? { account: +p.account || null } : null;
    else if (opts.fresh) state.focusBank = null;  // one a page left unused (its read failed) isn't kept for a later visit
    if (v === "books" && p.tab) {  // the tab an address or a link names (the Overview's Profit or loss, an account's ledger), with its dates
      if (B.entity !== state.entity) Object.assign(B, { entity: state.entity, from: null, to: null, account: null, q: "", open: null });
      B.tab = p.tab === "gl" ? "ledger" : p.tab;
      if (p.from || p.to || opts.fromAddress) { B.from = p.from || null; B.to = p.to || null; }
    } else if (v === "books") B.tab = "tb";  // the menu's Books, or an address naming no tab: the trial balance, never the tab left last time
    if (v === "parties") {  // the side, the Overview card's view (filter=overdue or due) and the dates the address names
      const P = state.parties;
      if (P.entity !== state.entity) Object.assign(P, { entity: state.entity, from: null, to: null, open: null, data: null });
      Object.assign(P, { side: p.tab === "suppliers" ? "suppliers" : "customers", filter: p.filter || null, party: null, open: null, limit: PT_STEP });
      // an Overview card's view (filter) is as at today unless the link names dates, so the list is what the card counts
      if (p.from || p.to || p.filter || opts.fromAddress) { P.from = p.from || null; P.to = p.to || null; }
    }
    if (v === "statutory") {  // the payroll months the address names (Next up's rule 14 rows: the row's month to today)
      const S = state.stat;
      if (S.entity !== state.entity) Object.assign(S, { entity: state.entity, from: null, to: null, open: null, data: null, unfold: {} });
      S.open = null;
      if (p.from || p.to || opts.fromAddress) { S.from = p.from || null; S.to = p.to || null; }
    }
    if (v === "setup") { if (place.sub) state.setup.kind = place.sub; state.setup.id = null; }
    if (opts.write) writeAddr(currentAddr(), opts.replace);
    if (opts.link) window.scrollTo?.(0, 0);
    renderNav();
    // The record a Setup address names opens in its drawer; a section drawn in place of the one named (a link's old address) has no such record.
    const record = v === "setup" && place.id
      ? () => state.view === "setup" && state.setup.kind && state.setup.kind === place.sub ? openSetup(state.setup.kind, +place.id, { force: true }) : null : null;
    // It waits for the page, not for this draw of it: a late change's reading back, or a Try again, asks for the same page again while it is
    // read. Going to another place closes the dialog first, so dialogsSince (core/dialog.js) says that too.
    const then = opts.then || record, wanted = dialogsSince();
    await render();
    if (then) {
      await pageSettled(wanted);
      if (wanted()) try { await then(); } catch (err) { toast(err.message, true); }
    }
    settleAddr();
  } finally { ROUTER.busy--; }
}

// Asks to leave an unsaved drawer, and what a page holds unsaved (Setup's Required documents grid) with the Discard dialog, then writes the
// address and applies the place. false: you kept editing.
async function navigate(place, opts = {}) {
  ROUTER.busy++;
  try {
    if (!(await closeDrawer()) || rqHeld() && !(await rqMayLeave())) return false;
    await applyPlace(place, { write: true, ...opts });
    return true;
  } finally { ROUTER.busy--; }
}
// Draws the page again after a change of month, company or section that has been put into the state already: the address
// follows (a new history entry unless replace).
async function redraw(opts = {}) {
  ROUTER.busy++;
  try { writeAddr(currentAddr(), opts.replace); renderNav(); await render(); settleAddr(); } finally { ROUTER.busy--; }
}

// Back, Forward, a pasted or refreshed address, a link. Our own writes were set in ROUTER.at first, so they are skipped.
async function onHashChange() {
  const L = placeLoc();
  if (!L || !state.meta || L.hash === ROUTER.at) return;
  const h = L.hash, home = !h || h === "#" || h === "#/", place = home ? homePlace() : parseAddr(h), was = ROUTER.at, wasI = ROUTER.i, cur = entryNo();
  ROUTER.busy++;
  try {
    if (!(await closeDrawer()) || rqHeld() && !(await rqMayLeave())) {  // Keep editing: step back to the entry you were on (a typed address, which has no number, is replaced); nothing is drawn
      if (was) {
        ROUTER.at = was;
        if (cur != null && cur !== wasI && window.history && window.history.go) window.history.go(wasI - cur);
        else if (window.history && window.history.replaceState) window.history.replaceState({ i: wasI }, "", was);
        else if (L.replace) L.replace(was);
      }
      return;
    }
    ROUTER.at = h;
    if (cur != null) ROUTER.i = cur; else { ROUTER.i++; if (window.history && window.history.replaceState) window.history.replaceState({ i: ROUTER.i }, "", h); }
    await applyPlace(place || homePlace(), { link: true, fresh: true, fromAddress: true, bad: !place && !home, write: home, replace: true });
  } finally { ROUTER.busy--; }
}

// The first draw: the address in the bar is the place; with none it is the Overview, and the address is written.
async function routerBoot() {
  const L = placeLoc();
  if (window.addEventListener && !routerBoot.on) { routerBoot.on = true; window.addEventListener("hashchange", onHashChange); }  // once, if the app starts again after a failed start
  const h = L ? L.hash : "", home = !h || h === "#" || h === "#/", place = home ? null : parseAddr(h);
  if (h && !home) ROUTER.at = h;
  if (entryNo() != null) ROUTER.i = entryNo();
  await applyPlace(place || homePlace(), { link: !!place, fresh: true, fromAddress: !!place, bad: !!h && !home && !place, write: !place, replace: true });
  if (L && L.hash && entryNo() == null && window.history && window.history.replaceState) window.history.replaceState({ i: ROUTER.i }, "", L.hash);
}

// What go(view, entity) and goTo(g) ask for, as places.
function goPlace(view, entity) {
  const R = ROUTES[view];
  if (!R) return null;
  const id = entity ? +entity : view === "overview" ? "all" : state.entity ?? firstEntityId();
  return { view, entity: id, month: state.month, sub: view === "setup" ? state.setup.kind : null, id: null, params: {} };
}
// Next up rows and the Overview's counts say view "entity" (the company month page of before slice 2): one about checklist items
// (task_id, task_ids, or a count of them such as overdue_tasks) lands on the Monthly checklist, the rest on the Payments register.
function linkPlace(g) {
  let view = g.view;
  const tasks = g.task_ids || (g.task_id ? [g.task_id] : null), params = {};
  if (view === "entity" && (tasks || (g.filter && MARKS[g.filter]?.task))) view = "checklist";
  if (!ROUTES[view]) return null;
  if (view === "entity") { if (g.payment_ids) params.pay = g.payment_ids.join(","); else if (g.filter) params.mark = g.filter; if (g.tab) params.tab = g.tab; }
  if (view === "checklist") { if (tasks) params.task = tasks.join(","); else if (g.filter) params.mark = g.filter; if (g.tab) params.tab = g.tab; }
  if (view === "budget" && g.as_at) params.as_at = g.as_at;
  if (view === "bank") { if (g.account_id) params.account = String(g.account_id); if (g.filter === "to_explain") params.filter = "to_explain"; }
  if (view === "books" || view === "parties" || view === "statutory") { for (const k of ["tab", "filter", "from", "to"]) if (g[k]) params[k] = g[k]; }
  // A Setup record found by search (slice 10): its section, and its dialog when it has an id, for the company it belongs to.
  if (view === "setup" && g.sub) return { view, entity: g.entity_id || (state.entity ?? firstEntityId()), month: state.month, sub: String(g.sub), id: g.id != null ? String(g.id) : null, params };
  return { view, entity: g.entity_id || (view === "overview" ? "all" : state.entity ?? firstEntityId()), month: ["books", "parties", "statutory"].includes(view) ? null : g.month || state.month,
    sub: null, id: view === "entity" && g.payment_id ? g.payment_id : null, params };
}
