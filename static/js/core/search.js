"use strict";
/* ---------------- Search (slice 10, design/canvas/CommandPalette.dc.html) ----------------
   Ctrl K or Cmd K anywhere (core/listeners.js), or the search box in the top bar (#tb-search, index.html), opens the palette:
   a dialog over the page with a combobox (#cp-input) and a listbox of results grouped by kind. It never changes the
   records and never draws a page again: a pick goes through goTo or navigate (core/next.js, core/router.js), so an unsaved
   dialog still asks first.
   - Scope: the company in the top bar (all companies on the Overview of all) and This month or All months, set again on
     every open. "Search all months and companies" (nothing found) widens it in the palette only; the top bar stays.
   - Reads: GET /api/search (hrp/search.py) after a 150 ms pause in typing, each one a numbered draw of its own
     (drawTicket, drawWhile: core/page.js): an answer overtaken by later typing, a scope change or the palette closing writes
     nothing. The skeleton shows as soon as the request is sent. The words typed go only in that request: never in the
     address, never kept.
   - With nothing typed: Recent (the last picks, at most 3 in scope), Actions and Go to. With words: Actions, the server's
     groups, Go to; more than 12 in all lists at most 3 of each kind. Actions and Go to are matched here, by their words.
   - Recent picks are kept in this browser (localStorage hrp.search.recent, at most 8): kind, id, title, glyph and where
     it opens. Never a sub line, an amount, a query, nor a row marked private (a person's pay or zakat).
   - A result and a Go to row are links (an address, so a new tab or Copy link address works, as the bell's rows do); an action is not.
   - Keys: arrows move (and wrap), Home and End jump, Enter opens (pressed before the answer to what was typed: the first
     row of that answer, never a row of before), Esc or a click on the dim closes, Tab stays inside. The focus goes back to
     what opened it, else #tb-search. Back closes it.
   Slices 11 to 14 add their actions to CP_ACTIONS (Add leave, New claim, Print approval form, Upload a signed form) and their
   groups to hrp/search.py's KINDS (Requests and Staff, after Payments). */
const CP = { open: false, closing: false, q: "", sel: 0, asked: 0, timer: null, mo: "this", co: "all", res: null, loading: false, err: null,
  acts: null, opener: null, rows: [], layer: null, t: null, pick: false };
const CP_KEY = "hrp.search.recent", CP_LIMIT = 12, CP_PER = 3, CP_WAIT = 150;
const CP_KIND_WORD = { payment: "Payment", bank_line: "Bank line", sql: "SQL document", document: "Document", task: "Checklist item", payee: "Recurring payment",
  setup: "Setup record", action: "Action", page: "Page" };
const CP_GO_KEYS = ["view", "entity_id", "month", "payment_id", "task_id", "account_id", "filter", "sub", "id"];

const cpLive = () => (state.meta?.entities || []).filter(isActive);
const cpEnt = () => CP.co === "all" ? null : (state.meta?.entities || []).find(e => e.id === +CP.co) || null;
// A menu page in scope: the company's own pages, or under all companies any company's.
function cpVisible(page) {
  if (!page) return true;
  const e = cpEnt(), live = cpLive();
  if (e) return menuVisible(e).has(page);
  return live.length ? live.some(x => menuVisible(x).has(page)) : page === "admin/backup" || page === "admin/audit-trail" || page === "admin/setup" || page === "overview";
}
// Where a menu page opens for the scope: its company, else what the menu would give.
function cpPlace(page) {
  const item = MENU_BY_PAGE[page], e = cpEnt();
  if (!item) return null;
  if (e && ROUTES[item.view]?.company !== "none" && menuVisible(e).has(page)) return goPlace(item.view, e.id);
  return item.view === "overview" ? homePlace() : menuPlace(item);
}
const cpScopeLabel = () => `${cpEnt()?.code || "all companies"} · ${CP.mo === "this" ? monthName(state.month) : "all months"}`;
const cpCodes = () => { const c = cpLive().map(e => e.code); return c.length > 1 ? `${c.slice(0, -1).join(", ")} or ${c[c.length - 1]}` : c[0] || ""; };

// The actions, as data: each says which menu page it needs (page), its words, and what it does. Slices 11 to 14 add theirs here:
// Add leave (13), New claim (14), Print approval form and Upload a signed form (11).
const CP_ACTIONS = [
  { key: "add-payment", glyph: "plus", title: "Add a payment", page: "payments/register", needs: true, sub: () => "Opens the new payment form",
    run: () => { const e = cpEnt(); return navigate(e ? goPlace("entity", e.id) : homePlace(), { fresh: true, then: () => $("#addPayment") ? addPaymentDrawer() : $(".banner.filed")
      ? toast("This month is filed, so no payment can be added to it. Reopen it on the Monthly checklist first.") : null }); } },
  { key: "sql-fetch", glyph: "database", title: "Fetch from SQL exports", page: "accounting/sql", needs: true, sub: () => "Opens SQL import, ready to read the export folder",
    run: () => navigate(cpPlace("accounting/sql"), { fresh: true, then: () => $("#sqlFetch")?.focus?.() }) },
  { key: "explain", glyph: "inbox", title: "Explain bank lines", page: "accounting/bank", needs: true,
    // The count is of what the click opens (one company's month); lines waiting in other companies or months are said apart.
    sub: () => { const t = CP.acts?.to_explain, n = t?.n, more = t?.elsewhere || 0;
      return n == null ? "Opens the lines still to explain" : n ? `${n} line${n === 1 ? "" : "s"} still to explain${more ? `, and ${more} more in other months or companies` : ""}` : "No lines left to explain"; },
    run: () => { const t = CP.acts?.to_explain || {}, p = cpPlace("accounting/bank");
      return goTo({ view: "bank", entity_id: t.entity_id || p?.entity, month: t.month || state.month, filter: "to_explain" }); } },
  { key: "statement", glyph: "upload", title: "Import a bank statement", page: "accounting/bank", needs: true, sub: () => "Opens Bank and reconciliation",
    run: () => navigate(cpPlace("accounting/bank"), { fresh: true, then: () => $("#stmtFile")?.focus?.() }) },
  { key: "backup", glyph: "vault", title: "Make an encrypted backup", page: "admin/backup", sub: () => CP.acts?.last_backup ? `Last one ${shortDate(CP.acts.last_backup)}` : CP.acts ? "No backup made yet" : "Opens Backup",
    run: () => goToBackupPassword() },
  { key: "pack", glyph: "pack", title: "Build the audit pack", page: "admin/audit-pack", needs: true, sub: () => "For the month being worked",
    run: () => navigate(cpPlace("admin/audit-pack"), { fresh: true, then: () => $("#buildPack")?.focus?.() }) },
  // Not while a dialog is open: the top bar is behind it (inert), so its company menu could not be reached.
  { key: "switch", glyph: "company", title: "Switch company", page: null, needs: true, sub: cpCodes, when: () => !dlgDrawerOpen(), run: () => tbSet("company", "chosen") },
];
const cpActions = () => CP_ACTIONS.filter(a => (!a.needs || cpLive().length) && cpVisible(a.page) && (!a.when || a.when()));
// Go to: the menu's pages for the scope company, not the placeholders still drawn by pages/placeholders.js (soon).
function cpPages() {
  const out = [];
  for (const g of MENU) {
    for (const i of g.items) if (!i.soon && cpVisible(i.page)) out.push({ item: i, area: g.label });
    for (const i of g.sub?.items || []) if (!i.soon && cpVisible(i.page)) out.push({ item: i, area: `${g.label} · ${g.sub.label}` });
  }
  return out;
}
const cpActRow = a => ({ kind: "action", id: a.key, title: a.title, sub: a.sub(), glyph: a.glyph, act: a });
const cpPageRow = ({ item, area }) => ({ kind: "page", id: item.page, title: item.label, sub: area, glyph: item.glyph, page: item.page });

// ---- Recent picks, in this browser ----
function cpCleanGo(go) {
  if (!go || typeof go !== "object") return null;
  const out = {};
  for (const k of CP_GO_KEYS) if (go[k] != null && (typeof go[k] === "string" || typeof go[k] === "number")) out[k] = go[k];
  return out.view ? out : null;
}
function cpRecent() {
  let list = [];
  try { list = JSON.parse(localStorage.getItem(CP_KEY) || "[]"); } catch { list = []; }
  if (!Array.isArray(list)) return [];
  return list.filter(r => r && typeof r === "object" && typeof r.kind === "string" && typeof r.title === "string" && !r.private).slice(0, 8);
}
function cpRemember(row) {
  if (!row || row.private) return;
  const entry = { kind: row.kind, id: row.id, title: String(row.title || "").slice(0, 200), glyph: row.glyph || "search" };
  if (row.kind !== "action" && row.kind !== "page") Object.assign(entry, { go: cpCleanGo(row.go), entity_id: row.entity_id ?? null, month: row.month ?? null });
  const list = [entry, ...cpRecent().filter(r => !(r.kind === entry.kind && String(r.id) === String(entry.id)))].slice(0, 8);
  try { localStorage.setItem(CP_KEY, JSON.stringify(list)); } catch { /* not kept */ }
}
// The recent picks in scope (their company and month, an action or page still offered), as rows: at most 3.
function cpRecentRows() {
  const out = [];
  for (const r of cpRecent()) {
    if (r.kind === "action") { const a = cpActions().find(x => x.key === r.id); if (a) out.push({ ...cpActRow(a), recent: true }); }
    else if (r.kind === "page") { const p = cpPages().find(x => x.item.page === r.id); if (p) out.push({ ...cpPageRow(p), recent: true }); }
    else if (r.go && (r.entity_id == null ? true : cpLive().some(e => e.id === r.entity_id) && (CP.co === "all" || r.entity_id === +CP.co))
      && (CP.mo === "all" || !r.month || r.month === state.month))
      out.push({ kind: r.kind, id: r.id, title: r.title, glyph: r.glyph, go: r.go, entity_id: r.entity_id, entity: entCode(r.entity_id), month: r.month,
        sub: CP_KIND_WORD[r.kind] || "", recent: true });
    if (out.length >= 3) break;
  }
  return out;
}

// ---- Drawing ----
// The title with the first place the words typed are found in it bolded (the whole query, else its first word).
function cpTitle(title, q) {
  const t = String(title ?? ""), low = t.toLowerCase(), words = q.trim().toLowerCase();
  let at = words ? low.indexOf(words) : -1, len = words.length;
  if (at < 0 && words) { const w = words.split(/\s+/)[0]; at = low.indexOf(w); len = w.length; }
  // a slice of the title, with the part of it found bolded
  const piece = (a, b) => {
    const s = Math.max(a, at), e = Math.min(b, at + len);
    return at < 0 || s >= e ? esc(t.slice(a, b)) : `${esc(t.slice(a, s))}<b>${esc(t.slice(s, e))}</b>${esc(t.slice(e, b))}`;
  };
  // a voucher no. or date in it is kept whole (escNb, core/base.js), even with only part of it bolded
  let out = "", i = 0;
  for (const m of t.matchAll(NB_CODE)) {
    if (!nbCode(m[0])) continue;
    out += piece(i, m.index) + `<span class="nb">${piece(m.index, m.index + m[0].length)}</span>`;
    i = m.index + m[0].length;
  }
  return out + piece(i, t.length);
}
const CP_TONE = { bad: "bad", warn: "warn", ok: "ok" };
// Where a result or a Go to row opens, as a link (a new tab, Copy link address): none for an action, which has no address.
function cpHref(r) {
  try { const p = r.kind === "page" ? cpPlace(r.page) : r.kind === "action" ? null : r.go ? linkPlace(r.go) : null; return (p && addrOf(p)) || ""; } catch { return ""; }
}
function cpRowHtml(r, i) {
  const on = i === CP.sel, tone = CP_TONE[r.tone] || "brand", href = cpHref(r), tag = href ? "a" : "div";
  const where = r.entity ? `${r.entity}${r.month ? ` · ${MONTHS[+r.month.slice(5, 7) - 1]} ${r.month.slice(0, 4)}` : ""}` : "";
  const sub = [r.sub, where].filter(Boolean).join(" · ");
  const chip = r.chip ? `<span class="pill ${r.tone === "muted" || !CP_TONE[r.tone] ? "grey" : r.tone}">${esc(r.chip)}</span>` : "";
  return `<${tag} role="option"${href ? ` href="${esc(href)}" tabindex="-1"` : ""} id="cp-opt-${i}" class="cp-opt" aria-selected="${on}" data-cp-i="${i}"><span class="cp-tile ${tone}">${icon(r.glyph || "search")}</span>`
    + `<span class="cp-words"><span class="cp-line"><span class="cp-title">${cpTitle(r.title, CP.q)}</span>${chip}</span>${sub ? `<span class="cp-sub">${escNb(sub)}</span>` : ""}</span>`
    + `<kbd class="cp-kbd cp-enter" aria-hidden="true">Enter</kbd></${tag}>`;  // shown on the selected row only (app.css)
}
// The groups to show now, with their rows, and the counts for the many-rows line: {groups, found, more, shown}.
function cpGroups() {
  const q = CP.q.trim();
  if (!q) {
    const groups = [{ label: "Recent", rows: cpRecentRows() }, { label: "Actions", rows: cpActions().map(cpActRow) }, { label: "Go to", rows: cpPages().map(cpPageRow) }];
    return { groups: groups.filter(g => g.rows.length), found: 0, more: false };
  }
  const acts = cpActions().map(cpActRow).filter(r => LT.match(`${r.title} ${r.sub}`, q));
  const pages = cpPages().map(cpPageRow).filter(r => LT.match(`${r.title} ${r.sub}`, q));
  const server = (CP.res?.groups || []).map(g => ({ label: g.label, rows: g.rows, found: g.found, more: g.more }));
  let groups = [{ label: "Actions", rows: acts, found: acts.length }, ...server, { label: "Go to", rows: pages, found: pages.length }].filter(g => g.rows.length);
  const found = groups.reduce((n, g) => n + (g.found ?? g.rows.length), 0), more = groups.some(g => g.more);
  if (found > CP_LIMIT) {  // many: at most 3 of each kind and 12 in all, in group order
    let left = CP_LIMIT;
    groups = groups.map(g => { const rows = g.rows.slice(0, Math.min(CP_PER, left)); left -= rows.length; return { ...g, rows }; }).filter(g => g.rows.length);
  }
  return { groups, found, more };
}
function cpSkeleton() {
  const row = w => `<div class="cp-sk-row"><span class="sk cp-sk-tile"></span><span class="cp-sk-lines"><span class="sk" style="width:${w}"></span><span class="sk cp-sk-sub"></span></span></div>`;
  return `<div class="cp-skel" aria-hidden="true"><span class="sk cp-sk-label"></span>${["55%", "70%", "45%"].map(row).join("")}</div>`;
}
// Writes the parts that change (results, scope bar, status): the input stays as it is, with the focus and what is typed. Only the
// groups and their options go in the listbox (#cp-results); the skeleton, the error, nothing found and the many-results line go after
// it (#cp-extra), as on the board. The focus on a button written again (Try again, Search all months and companies) goes back to the
// box: never to the page behind, where Esc would no longer close the palette.
function cpPaint() {
  const box = $("#cp-results"), extra = $("#cp-extra");
  if (!CP.open || !box) return;
  const lost = [box, extra].some(x => x && x.contains?.(document.activeElement));
  const q = CP.q.trim(), label = cpScopeLabel();
  let html = "", after = "", status = "";
  CP.rows = [];
  if (q && CP.loading) { after = cpSkeleton(); status = `Searching ${label}`; }
  else if (q && CP.err) {
    after = `<div class="cp-state" role="alert">${icon("alert", "cp-big bad")}<b>Search could not read the records</b><span class="note">Nothing was changed. Try again, or open a page from the menu.</span>`
      + `<button type="button" class="ghost" data-cp-retry="1">${icon("refresh")}Try again</button></div>`;
    status = "Search could not read the records";
  } else {
    const { groups, found, more } = cpGroups();
    let n = 0;
    CP.rows = groups.flatMap(g => g.rows);
    if (CP.sel >= CP.rows.length) CP.sel = CP.rows.length ? CP.rows.length - 1 : 0;
    html = groups.map((g, gi) => `<div role="group" aria-labelledby="cp-g-${gi}" class="cp-group"><span id="cp-g-${gi}" class="cp-glabel">${esc(g.label)}</span>${g.rows.map(r => cpRowHtml(r, n++)).join("")}</div>`).join("");
    const narrowed = CP.mo === "this" || CP.co !== "all", unknown = q && CP.res?.scope?.unknown;
    if (unknown) {  // a company or month not in the records: nothing was searched, and it says so (review R26)
      after = `<div class="cp-state" role="alert">${icon("alert", "cp-big")}<b>Nothing was searched</b><span class="note">${esc(unknown)}</span>`
        + `<button type="button" class="ghost" data-cp-widen="1">Search all months and companies</button></div>`;
    } else if (q && !CP.rows.length) {
      after = `<div class="cp-state">${icon("search", "cp-big")}<b>Nothing matches “${esc(q)}”</b><span class="note">Searched ${esc(label)}. Try a payee, an amount, a PV number, a file name or a page name.</span>`
        + `${narrowed ? `<button type="button" class="ghost" data-cp-widen="1">Search all months and companies</button>` : ""}</div>`;
    } else if (q && found > CP.rows.length) {
      after = `<div class="cp-more">Showing ${CP.rows.length} of ${found}${more ? "+" : ""} results, at most ${CP_PER} of each kind. Type more to narrow them, or choose one month or one company.</div>`;
    }
    status = unknown ? `Nothing was searched. ${unknown}` : CP.rows.length ? `${CP.rows.length} result${CP.rows.length === 1 ? "" : "s"} in ${label}` : `No results in ${label}`;
  }
  box.innerHTML = html;
  if (extra) extra.innerHTML = after;
  if (lost) $("#cp-input")?.focus?.({ preventScroll: true });
  const st = $("#cp-status"); if (st) st.textContent = status;
  const lb = $("#cp-scope-label"); if (lb) lb.textContent = label;
  for (const b of document.querySelectorAll("[data-cp-mo]")) b.setAttribute("aria-pressed", String(b.getAttribute("data-cp-mo") === CP.mo));
  const inp = $("#cp-input");
  if (inp) { if (CP.rows.length) inp.setAttribute("aria-activedescendant", `cp-opt-${CP.sel}`); else inp.removeAttribute("aria-activedescendant"); }
}
// Moves the selection: only the two rows change (the list is not drawn again under the pointer); a keyboard move brings the
// row into view, a hover never scrolls.
function cpSelect(i, byKey) {
  if (!CP.rows.length || i < 0 || i >= CP.rows.length) return;
  $(`#cp-opt-${CP.sel}`)?.setAttribute("aria-selected", "false");
  CP.sel = i;
  const now = $(`#cp-opt-${i}`);
  now?.setAttribute("aria-selected", "true");
  $("#cp-input")?.setAttribute("aria-activedescendant", `cp-opt-${i}`);
  if (byKey) now?.scrollIntoView?.({ block: "nearest" });
}

// ---- Reading ----
function cpUrl(q) {
  const p = new URLSearchParams();
  p.set("q", q); p.set("entity_id", String(CP.co)); p.set("month", CP.mo === "this" ? state.month : "all");
  return `/api/search?${p.toString()}`;
}
// One read, as a numbered draw of its own: overtaken by later typing, a scope change or the palette closing, it writes nothing.
function cpRead() {
  clearTimeout(CP.timer); CP.timer = null;
  const asked = ++CP.asked, q = CP.q.trim();
  CP.err = null;
  if (q) { CP.loading = true; CP.res = null; }  // the skeleton as soon as the request is sent
  cpPaint();
  return drawWhile(drawTicket(() => asked !== CP.asked || !CP.open), async t => {
    let r;
    try { r = await t.read(api(cpUrl(q))); }
    catch (e) {
      t.check();
      if (!q) return;  // the actions' numbers: they stay as they were
      CP.loading = false; CP.pick = false; CP.err = errorWords(e); return cpPaint();
    }
    if (r?.actions) CP.acts = r.actions;
    CP.loading = false;
    CP.res = q ? r : null;
    cpPaint();
    if (CP.pick) { CP.pick = false; if (CP.rows.length) cpPick(CP.sel); }  // Enter was pressed before this answer: it opens the first row of it
  }).catch(() => {});
}
function cpTyped(value) {
  CP.q = String(value ?? "");
  CP.pick = false;
  if (CP.rows.length) cpSelect(0, false); else CP.sel = 0;  // the rows on show until the read is sent, with the first one chosen
  clearTimeout(CP.timer);
  if (!CP.q.trim()) { CP.asked++; CP.loading = false; CP.err = null; CP.res = null; cpPaint(); return; }  // back to Recent: a read still out is dropped
  CP.timer = setTimeout(cpRead, CP_WAIT);
}

// ---- Opening and closing ----
function cpFrame() {
  return `<div class="cp-dim" data-cp-dim="1" aria-hidden="true"></div>
    <div class="cp-panel" role="dialog" aria-modal="true" aria-labelledby="cp-title" tabindex="-1">
      <h2 id="cp-title" class="sr-only" tabindex="-1">Search and jump</h2>
      <div class="cp-head">${icon("search")}<label for="cp-input" class="sr-only">Search</label>
        <input id="cp-input" type="text" role="combobox" aria-expanded="true" aria-controls="cp-list" aria-autocomplete="list" autocomplete="off" spellcheck="false"
          placeholder="Search payments, bank lines, SQL docs and pages">
        <button type="button" class="cp-x" data-cp-close="1" aria-label="Close search"><kbd class="cp-kbd" aria-hidden="true">Esc</kbd></button></div>
      <div class="cp-scope"><span class="cp-scope-words">Searching <b id="cp-scope-label"></b></span>
        <div class="seg" role="group" aria-label="Month"><button type="button" data-cp-mo="this" aria-pressed="true">This month</button><button type="button" data-cp-mo="all" aria-pressed="false">All months</button></div></div>
      <span id="cp-status" class="sr-only" role="status"></span>
      <div class="cp-list"><div role="listbox" id="cp-list" aria-label="Results"><div id="cp-results"></div></div><div id="cp-extra"></div></div>
      <div class="cp-foot"><span class="cp-keys"><kbd class="cp-kbd">↑</kbd> <kbd class="cp-kbd">↓</kbd> to move</span><span class="cp-keys"><kbd class="cp-kbd">Enter</kbd> to open</span>
        <span class="cp-where">Searches this PC’s records only</span></div>
    </div>`;
}
function cpOpen(from) {
  if (!state.meta || state.startFailed || DLG.asking) return;  // nothing started yet, or a confirm is open: it has the keys
  if (CP.open) { if (CP.closing) cpFinish(); else { $("#cp-input")?.focus?.({ preventScroll: true }); return; } }
  if (typeof tbClose === "function") tbClose(false);  // a top bar menu (and, from slice 10's bell, the notifications panel) closes first
  if (typeof bellClose === "function") bellClose();
  const a = document.activeElement;
  CP.opener = from && from !== document.body ? from : a && a !== document.body ? a : null;
  Object.assign(CP, { open: true, closing: false, q: "", sel: 0, res: null, err: null, loading: false, pick: false, mo: "this", co: tbScope().all || !state.entity ? "all" : state.entity });
  const layer = document.createElement("div");
  layer.className = "cp-layer";
  layer.id = "cp-layer";
  layer.innerHTML = cpFrame();
  document.body.appendChild(layer);
  CP.layer = layer;
  layer.addEventListener("keydown", cpKey);
  layer.addEventListener("input", ev => { if (ev.target.id === "cp-input") cpTyped(ev.target.value); });
  layer.addEventListener("click", cpClick);
  layer.addEventListener("mousemove", ev => { const o = ev.target.closest?.("[data-cp-i]"); if (o && +o.dataset.cpI !== CP.sel) cpSelect(+o.dataset.cpI, false); });
  layer.querySelector(".cp-panel")?.addEventListener?.("animationend", ev => { if (CP.closing && ev.target === ev.currentTarget) cpFinish(); });
  for (const s of [".side", ".content", "#drawer"]) { const e = document.querySelector(s); if (e) e.inert = true; }
  if (dlgCanAnimate()) { layer.querySelector(".cp-dim")?.classList.add("cp-in"); layer.querySelector(".cp-panel")?.classList.add("cp-in"); }
  cpPaint();
  $("#cp-input")?.focus?.({ preventScroll: true });
  cpRead();  // with nothing typed: only the actions' numbers
}
// Closes it. The page can be reached again at once, and the focus goes back to what opened it (else the search box); a pick
// (back false) leaves the focus to the page it opens. The panel then goes out in 120 ms (at once with reduced motion), letting
// clicks through while it does.
function cpClose(back = true) {
  if (!CP.open || CP.closing) return;
  CP.asked++; clearTimeout(CP.timer); CP.timer = null;
  CP.closing = true;
  const L = CP.layer;
  L?.classList.add("cp-closing");
  dlgInert();  // the page (or the dialog under the palette) can be reached again
  if (back) {
    const o = CP.opener;
    const to = o && o.isConnected !== false && o !== document.body ? o : $("#tb-search");
    to?.focus?.({ preventScroll: true });
  }
  CP.opener = null;
  if (!dlgCanAnimate()) return cpFinish();
  for (const el of [L?.querySelector(".cp-dim"), L?.querySelector(".cp-panel")]) { el?.classList.remove("cp-in"); el?.classList.add("cp-out"); }
  clearTimeout(CP.t); CP.t = setTimeout(cpFinish, 400);  // only a safety net if animationend never comes
}
function cpFinish() {
  clearTimeout(CP.t);
  if (!CP.open) return;
  CP.open = false; CP.closing = false;
  CP.layer?.remove(); CP.layer = null;
}
// A pick: kept in Recent (unless private), the palette closed, then what it opens.
async function cpPick(i) {
  const r = CP.rows[i];
  if (!r) return;
  cpRemember(r);
  cpClose(false);
  try {
    if (r.kind === "action") return await r.act.run();
    if (r.kind === "page") return await navigate(cpPlace(r.page) || homePlace(), { fresh: true });
    return await goTo(r.go);
  } catch (e) { toast(e.message, true); }
}

function cpClick(ev) {
  const t = ev.target;
  if (t.closest?.("[data-cp-dim]") && !t.closest?.(".cp-panel")) return cpClose();
  const b = t.closest?.("[data-cp-close],[data-cp-retry],[data-cp-widen],[data-cp-mo],[data-cp-i]");
  if (!b) return;
  const ds = b.dataset;
  if (ds.cpClose) return cpClose();
  if (ds.cpI != null) {
    if (b.hasAttribute?.("href") && (ev.button || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey)) return;  // a new tab or window is the browser's: this page stays as it is
    ev.preventDefault();  // a plain click goes through navigate (an unsaved dialog asks first), not the address
    return cpPick(+ds.cpI);
  }
  if (ds.cpRetry) return cpRead();
  if (ds.cpWiden) { CP.mo = "all"; CP.co = "all"; CP.sel = 0; CP.pick = false; $("#cp-input")?.focus?.({ preventScroll: true }); return cpRead(); }
  if (ds.cpMo && ds.cpMo !== CP.mo) { CP.mo = ds.cpMo === "all" ? "all" : "this"; CP.sel = 0; CP.pick = false; return cpRead(); }
}
const CP_FOCUSABLE = 'button:not([disabled]),a[href]:not([tabindex="-1"]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
function cpKey(ev) {
  const k = ev.key, n = CP.rows.length;
  if (CP.closing) return;
  if (k === "Escape") { ev.preventDefault(); ev.stopPropagation(); return cpClose(); }
  if (k === "Tab") {  // Tab stays inside the palette
    const panel = CP.layer?.querySelector(".cp-panel"), f = [...(panel?.querySelectorAll(CP_FOCUSABLE) || [])];
    if (!f.length) return;
    const i = f.indexOf(document.activeElement);
    if (ev.shiftKey && i <= 0) { ev.preventDefault(); f[f.length - 1].focus(); }
    else if (!ev.shiftKey && (i === -1 || i === f.length - 1)) { ev.preventDefault(); f[0].focus(); }
    return;
  }
  if (ev.target.id !== "cp-input") return;
  if (k === "Enter") {  // before the answer to what was typed: it opens the first row of that answer, never a row of before
    ev.preventDefault();
    if (CP.q.trim() && (CP.timer || CP.loading)) { CP.pick = true; if (CP.timer) cpRead(); return; }
    if (n) cpPick(CP.sel);
    return;
  }
  if (!n || !["ArrowDown", "ArrowUp", "Home", "End"].includes(k)) return;
  ev.preventDefault();
  cpSelect(k === "ArrowDown" ? (CP.sel + 1) % n : k === "ArrowUp" ? (CP.sel - 1 + n) % n : k === "Home" ? 0 : n - 1, true);
}
// Back (or Forward) while it is open closes it.
if (typeof window !== "undefined" && window.addEventListener) window.addEventListener("popstate", () => { if (CP.open) cpClose(false); });
