"use strict";
/* ---------------- Notifications (slice 10, design/canvas/Notifications.dc.html) ----------------
   The bell in the top bar (#tb-bell, index.html) says what has happened since you last looked: a statement or SQL listing imported,
   an SQL amount changed, a document uploaded, the audit trail checked, a backup made (hrp/events.py writes them, each with the action
   it tells of). What still needs doing is Next up's, never listed here.
   - The number: GET /api/events/count, at most once a minute, sooner after a change was saved (api() keeps state.lastWriteAt) and when
     the tab comes back into view (bellEnsure, called where the menu's numbers are, core/shell.js and core/listeners.js). It writes the
     badge and the bell's name alone ("Notifications, 3 unread"): no page is ever drawn again for it.
   - The panel: a dialog over the page (420 px; full width on a phone) with All and Unread tabs, newest first, every company's events
     each naming its company. Its reads are numbered draws of its own (drawTicket, drawWhile: core/page.js): an answer that comes after
     the panel closed, or after a later read, writes nothing. Opening it marks nothing: a row clicked is marked read, then opened with
     goTo (so an unsaved dialog still asks first); Mark all as read has an Undo for 6 seconds, refused by the server if the marks moved
     since. The newest 50, then Show 50 more.
   - Keys: Esc closes, Tab stays inside, the arrow keys, Home and End move between the tabs; the focus goes to the heading on open and
     back to what opened it (else the bell) on close. Back closes it. Ctrl K closes it first (core/search.js).
   Slices 11 to 13 add their kinds in hrp/events.py; the panel draws any kind from its words, tone and glyph. */
// gen: goes up each time the panel is opened or closed; picks: each time a row is picked (a mark's late answer opens nothing after either).
const BELL = { open: false, closing: false, rows: [], unread: null, more: false, total: 0, tab: "all", loading: false, err: null, asked: 0, moreBusy: false,
  moreErr: null, countAt: 0, counting: false, seq: 0, opener: null, layer: null, strip: null, stripT: null, t: null, fade: null, gen: 0, picks: 0 };
const BELL_EVERY = 60000, BELL_STRIP_MS = 6000, BELL_PAGE = 50;

// ---- the number on the bell ----
function bellBadge(n) {
  if (typeof n !== "number" || n < 0) return;
  BELL.unread = n;
  const b = $("#tb-bell"), c = $("#tb-bell-n");
  if (b) b.setAttribute("aria-label", `Notifications, ${n ? `${n} unread` : "none unread"}`);
  if (c) { c.textContent = n > 99 ? "99+" : String(n); c.hidden = !n; }
}
// The number read again: at most once a minute, unless something was saved since it was last read (or force). A failure leaves it as it was.
function bellEnsure(force) {
  if (!state.meta) return;
  if (BELL.counting) { if (force) BELL.again = true; return; }  // forced while a read is out: read again once it is back (it may predate a change)
  const wrote = (state.lastWriteAt || 0) > BELL.countAt;
  if (!force && !wrote && BELL.countAt && Date.now() - BELL.countAt < BELL_EVERY) return;
  BELL.counting = true;
  const asked = Date.now(), n = ++BELL.seq;
  api("/api/events/count")
    .then(r => { if (n === BELL.seq) bellBadge(r?.unread); })   // a later mark or list read wins over this answer
    .catch(() => {})
    .finally(() => { BELL.countAt = asked; BELL.counting = false; if (BELL.again) { BELL.again = false; bellEnsure(true); } });
}

// ---- drawing ----
const BELL_TONE = { ok: "ok", warn: "warn", bad: "bad" };
// When an event happened: Today, 16:04; Yesterday, 09:30; 12 Nov, 16:04 this year; 12 Nov 2025 before.
function bellWhen(at) {
  if (!at) return "Now";
  const day = at.slice(0, 10), time = at.slice(11, 16), today = dayKey();
  const y = new Date(); y.setDate(y.getDate() - 1);
  const yesterday = `${y.getFullYear()}-${String(y.getMonth() + 1).padStart(2, "0")}-${String(y.getDate()).padStart(2, "0")}`;
  if (day === today) return `Today, ${time}`;
  if (day === yesterday) return `Yesterday, ${time}`;
  return day.slice(0, 4) === today.slice(0, 4) ? `${shortDate(day)}, ${time}` : fmtDate(day);
}
const bellShown = () => BELL.tab === "unread" ? BELL.rows.filter(r => r.unread) : BELL.rows;
function bellHref(r) {
  try { const p = r.go ? linkPlace(r.go) : null; return (p && addrOf(p)) || "#/"; } catch { return "#/"; }
}
function bellRowHtml(r, i) {
  return `<a href="${esc(bellHref(r))}" class="nt-row${r.unread ? " unread" : ""}" data-nt-i="${i}">`
    + `<span class="nt-tile ${BELL_TONE[r.tone] || "ok"}">${icon(r.glyph || "bell")}</span>`
    + `<span class="nt-words"><span class="nt-title">${esc(r.title)}</span>${r.body ? `<span class="nt-body">${esc(r.body)}</span>` : ""}<span class="nt-when">${esc(bellWhen(r.at))}</span></span>`
    + (r.unread ? `<span class="nt-dot" role="img" aria-label="Unread"></span>` : "") + `</a>`;
}
const BELL_EMPTY = "New events appear here as imports finish, documents are uploaded, backups are checked and amounts change.";
function bellListHtml() {
  if (BELL.err && !BELL.rows.length) {
    return `<div class="nt-state" role="alert">${icon("alert", "nt-big bad")}<b>Notifications could not load</b><span class="note">${esc(BELL.err)} Nothing was lost. Things to do are still in Next up.</span>`
      + `<button type="button" class="ghost small" data-nt-retry="1">Try again</button></div>`;
  }
  if (BELL.loading && !BELL.rows.length) {
    const row = w => `<div class="nt-sk-row"><span class="sk nt-sk-tile"></span><span class="nt-sk-lines"><span class="sk" style="width:${w}"></span><span class="sk nt-sk-sub"></span></span></div>`;
    return `<div aria-hidden="true">${["50%", "70%", "40%", "60%"].map(row).join("")}</div><span class="sr-only" role="status">Loading notifications</span>`;
  }
  const rows = bellShown();
  if (!rows.length) {
    return `<div class="nt-state">${icon("check", "nt-big ok")}<b>You're all caught up</b><span class="note">${BELL.tab === "unread" && BELL.rows.length
      ? "Nothing unread. Every notification here has been read." : BELL_EMPTY}</span></div>`;
  }
  let h = rows.map(bellRowHtml).join("");
  const stored = BELL.rows.filter(r => !r.computed).length, of = Math.max(BELL.total, stored);  // total counts stored events only, on every page
  if (BELL.more) {
    h += `<div class="nt-more"><span>Showing ${fmtCount(stored)} of ${fmtCount(of)}.</span>`
      + (BELL.moreErr ? ` <span role="alert">${esc(BELL.moreErr)}</span>` : "")
      + `<button type="button" class="link" data-nt-more="1"${BELL.moreBusy ? ` aria-disabled="true"` : ""}>${BELL.moreBusy ? "Reading…" : BELL.moreErr ? "Try again" : `Show ${BELL_PAGE} more`}</button></div>`;
  }
  return h;
}
function bellStripHtml() {
  const s = BELL.strip;
  if (!s) return "";
  return `<div class="nt-strip${s.bad ? " bad" : ""}" role="${s.bad ? "alert" : "status"}"><span>${esc(s.text)}</span>`
    + (s.undo ? `<button type="button" class="link" data-nt-undo="1">${icon("undo")}Undo</button>` : "") + `</div>`;
}
// Writes the parts that change; the heading, the tabs and the buttons stay, with the focus where it is. The focus on something in the
// parts written again (a row, Try again, Show 50 more, Undo) goes to the same thing drawn again, else to the heading: never to the page
// behind, where Esc would no longer close the panel.
function bellPaint() {
  const L = BELL.layer;
  if (!BELL.open || !L) return;
  const was = bellFocusIn(L);
  const n = BELL.unread || 0, all = BELL.tab === "all";
  const rd = L.querySelector("[data-nt-all]");
  if (rd) rd.setAttribute("aria-disabled", String(!n));
  for (const [id, on] of [["nt-tab-all", all], ["nt-tab-unread", !all]]) {
    const t = L.querySelector("#" + id);
    if (t) { t.setAttribute("aria-selected", String(on)); t.setAttribute("tabindex", on ? "0" : "-1"); }
  }
  const cn = L.querySelector("#nt-unread-n"); if (cn) cn.textContent = String(n);
  const panel = L.querySelector("#nt-panel"); if (panel) panel.setAttribute("aria-labelledby", all ? "nt-tab-all" : "nt-tab-unread");
  const strip = L.querySelector("#nt-strip"); if (strip) strip.innerHTML = bellStripHtml();
  const box = L.querySelector("#nt-rows"); if (box) box.innerHTML = bellListHtml();
  const list = L.querySelector(".nt-list"); if (list) { if (BELL.fade) list.classList.add("nt-fading"); else list.classList.remove("nt-fading"); }
  if (was) (was.sel && L.querySelector(was.sel) || L.querySelector("#nt-title"))?.focus?.({ preventScroll: true });
}
// What has the focus in the parts bellPaint writes: { sel } to find it drawn again (sel null: nothing like it), or null when the focus is
// elsewhere.
const BELL_KEEP = ["data-nt-i", "data-nt-more", "data-nt-retry", "data-nt-undo"];
function bellFocusIn(L) {
  const a = document.activeElement;
  const parts = [L.querySelector("#nt-rows"), L.querySelector("#nt-strip")];
  if (!a || !parts.some(p => p && p.contains?.(a))) return null;
  const at = BELL_KEEP.find(k => a.hasAttribute?.(k));
  return { sel: at ? `[${at}="${a.getAttribute(at)}"]` : null };
}

// ---- reading ----
// One read of the list (more: the next 50 after the last one shown), as a numbered draw of its own.
function bellRead(more) {
  const asked = ++BELL.asked, last = BELL.rows.filter(r => !r.computed).pop();
  if (more) { BELL.moreBusy = true; BELL.moreErr = null; } else { BELL.loading = true; BELL.err = null; }
  bellPaint();
  const n = ++BELL.seq;
  return drawWhile(drawTicket(() => asked !== BELL.asked || !BELL.open), async t => {
    let r;
    try { r = await t.read(api(`/api/events?limit=${BELL_PAGE}${more && last ? `&before=${encodeURIComponent(last.id)}` : ""}`)); }
    catch (e) {
      t.check();
      BELL.loading = false; BELL.moreBusy = false;
      if (more) BELL.moreErr = errorWords(e); else { BELL.err = errorWords(e); BELL.rows = []; }
      return bellPaint();
    }
    const got = Array.isArray(r?.rows) ? r.rows : [];
    const was = BELL.rows.length;
    BELL.rows = more ? [...BELL.rows, ...got.filter(x => !x.computed)] : got;
    Object.assign(BELL, { loading: false, moreBusy: false, err: null, more: !!r.more, total: +r.total || BELL.rows.filter(x => !x.computed).length });
    if (n === BELL.seq) bellBadge(r.unread);
    BELL.countAt = Date.now();
    bellPaint();
    if (more) {  // the first of the ones just read that is on show (the Unread tab may show none of them: then Show 50 more, else the heading)
      const i = bellShown().findIndex(r => BELL.rows.indexOf(r) >= was);
      const to = i >= 0 ? BELL.layer?.querySelector(`[data-nt-i="${i}"]`) : null;
      to?.focus?.();
    }
  }).catch(() => {});
}

// ---- opening and closing ----
function bellFrame() {
  return `<div class="nt-cover" data-nt-cover="1" aria-hidden="true"></div>
    <section class="nt-panel" role="dialog" aria-modal="true" aria-labelledby="nt-title" tabindex="-1">
      <div class="nt-head"><h2 id="nt-title" tabindex="-1">Notifications</h2>
        <button type="button" class="link nt-all-read" data-nt-all="1" aria-disabled="true">Mark all as read</button>
        <button type="button" class="nt-x" data-nt-close="1" aria-label="Close notifications">${icon("close")}</button></div>
      <p class="nt-lead">What has happened since you last looked. What still needs doing is in Next up.</p>
      <div role="tablist" aria-label="Show notifications" class="nt-tabs">
        <button type="button" role="tab" id="nt-tab-all" aria-selected="true" aria-controls="nt-panel" tabindex="0" data-nt-tab="all">All</button>
        <button type="button" role="tab" id="nt-tab-unread" aria-selected="false" aria-controls="nt-panel" tabindex="-1" data-nt-tab="unread">Unread <span class="nt-count" id="nt-unread-n">0</span></button>
      </div>
      <div id="nt-strip"></div>
      <div role="tabpanel" id="nt-panel" aria-labelledby="nt-tab-all" class="nt-list"><div id="nt-rows"></div></div>
      <div class="nt-foot"><span>Things to do are not listed here.</span><a href="#/" data-nt-next="1">Open Next up</a></div>
    </section>`;
}
function bellOpen(from) {
  if (!state.meta || state.startFailed || DLG.asking) return;  // nothing started yet, or a confirm is open: it has the keys
  if (BELL.open) { if (BELL.closing) bellFinish(); else { $("#nt-title")?.focus?.({ preventScroll: true }); return; } }
  if (typeof tbClose === "function") tbClose(false);
  if (typeof CP !== "undefined" && CP.open) cpClose(false);
  const a = document.activeElement;
  BELL.opener = from && from !== document.body ? from : a && a !== document.body ? a : null;
  clearTimeout(BELL.stripT);
  Object.assign(BELL, { open: true, closing: false, tab: "all", rows: [], err: null, loading: true, more: false, total: 0, moreBusy: false, moreErr: null, strip: null, fade: null });
  BELL.gen++;
  const layer = document.createElement("div");
  layer.className = "nt-layer";
  layer.id = "nt-layer";
  layer.innerHTML = bellFrame();
  // It hangs from the bell: below it wherever the top bar has wrapped to (a narrow window puts the menu above the bar), never higher
  // than under a bar of one row (app.css). On a phone it is full width from the top (app.css).
  const bell = $("#tb-bell")?.getBoundingClientRect?.();
  if (bell && bell.bottom > 0) layer.style?.setProperty?.("--nt-top", `${Math.round(Math.max(60, Math.min(bell.bottom + 8, (window.innerHeight || 800) - 240)))}px`);
  document.body.appendChild(layer);
  BELL.layer = layer;
  $("#tb-bell")?.classList?.add("seen");  // its number fades out while the panel is open (nothing is marked read by it)
  layer.addEventListener("keydown", bellKey);
  layer.addEventListener("click", bellClick);
  layer.querySelector(".nt-panel")?.addEventListener?.("animationend", ev => { if (BELL.closing && ev.target === ev.currentTarget) bellFinish(); });
  for (const s of [".side", ".content", "#drawer"]) { const e = document.querySelector(s); if (e) e.inert = true; }
  if (dlgCanAnimate()) layer.querySelector(".nt-panel")?.classList.add("nt-in");
  bellPaint();
  $("#nt-title")?.focus?.({ preventScroll: true });
  bellRead(false);
}
// Closes it: the page can be reached again at once and the focus goes back to what opened it, else the bell (back false: a row or
// Open Next up leaves the focus to the page it opens). The panel then goes out (at once with reduced motion).
function bellClose(back = true) {
  if (!BELL.open || BELL.closing) return;
  BELL.asked++; BELL.gen++; clearTimeout(BELL.stripT); clearTimeout(BELL.fade);
  BELL.closing = true; BELL.strip = null; BELL.fade = null;
  const L = BELL.layer;
  L?.classList.add("nt-closing");
  dlgInert();
  if (back) {
    const o = BELL.opener;
    const to = o && o.isConnected !== false && o !== document.body ? o : $("#tb-bell");
    to?.focus?.({ preventScroll: true });
  }
  BELL.opener = null;
  if (!dlgCanAnimate()) return bellFinish();
  const p = L?.querySelector(".nt-panel"); p?.classList.remove("nt-in"); p?.classList.add("nt-out");
  clearTimeout(BELL.t); BELL.t = setTimeout(bellFinish, 400);  // only a safety net if animationend never comes
}
function bellFinish() {
  clearTimeout(BELL.t);
  if (!BELL.open) return;
  BELL.open = false; BELL.closing = false;
  BELL.layer?.remove(); BELL.layer = null;
  $("#tb-bell")?.classList?.remove("seen");
}

// ---- what is done in it ----
function bellTab(t, focus) {
  if (t !== "all" && t !== "unread") return;
  if (t !== BELL.tab) { BELL.tab = t; bellPaint(); }
  if (focus) BELL.layer?.querySelector(`#nt-tab-${t}`)?.focus?.();
}
// A row: marked read (if it isn't), then opened. A mark that fails still opens it; it stays unread. When the mark answers after the
// panel was closed (or closed and opened again), or after another row was picked, it opens nothing: a late answer never takes you
// anywhere.
async function bellPick(i) {
  const r = bellShown()[i];
  if (!r) return;
  const gen = BELL.gen, pick = ++BELL.picks;
  if (r.unread) {
    const n = ++BELL.seq;
    try { const x = await api("/api/events/read", { json: { ids: [r.id] } }); r.unread = false; if (n === BELL.seq) bellBadge(x?.unread); } catch { /* opened all the same */ }
    if (!BELL.open || BELL.closing || BELL.gen !== gen || BELL.picks !== pick) return;
  }
  bellClose(false);
  if (r.go) return goTo(r.go);
}
function bellStrip(s, ms) {
  clearTimeout(BELL.stripT);
  BELL.strip = s;
  bellPaint();
  if (ms) BELL.stripT = setTimeout(() => { const had = BELL.layer?.contains?.(document.activeElement); BELL.strip = null; bellPaint(); if (!had || !BELL.layer?.contains?.(document.activeElement)) $("#nt-title")?.focus?.({ preventScroll: true }); }, ms);
}
// Mark all as read: the server first; then the unread dots fade (at once with reduced motion) and the strip offers Undo for 6 seconds.
async function bellAllRead() {
  if (!BELL.unread || BELL.fade) return;
  const n = ++BELL.seq;
  let r;
  try { r = await api("/api/events/read", { json: { all: true } }); }
  catch (e) { if (BELL.open) bellStrip({ text: changeError(e), bad: true }, 0); return; }
  if (n === BELL.seq) bellBadge(r?.unread ?? 0);
  const done = () => { BELL.fade = null; for (const x of BELL.rows) x.unread = false; if (BELL.open) bellStrip({ text: "All marked as read.", undo: { was: r.was, now: r.now } }, BELL_STRIP_MS); };
  if (!BELL.open) return;
  if (!dlgCanAnimate()) return done();
  BELL.fade = setTimeout(done, 220);  // the dots fade (app.css .nt-fading), then the rows turn read
  bellPaint();
}
async function bellUndoAll() {
  const u = BELL.strip?.undo;
  if (!u) return;
  clearTimeout(BELL.stripT);
  BELL.strip = null; bellPaint();
  $("#nt-title")?.focus?.({ preventScroll: true });
  const n = ++BELL.seq;
  let r;
  try { r = await api("/api/events/read", { json: { restore: u.was, if_now: u.now } }); }
  catch (e) { if (BELL.open) bellStrip({ text: e.status === 409 ? e.message : changeError(e), bad: true }, 0); return; }
  if (n === BELL.seq) bellBadge(r?.unread);
  if (BELL.open) bellRead(false);
}
async function bellNextUp() {
  bellClose(false);
  return navigate({ ...homePlace(), month: state.month }, { fresh: true, then: () => $("#ov-next-h")?.focus?.({ preventScroll: false }) });
}

function bellClick(ev) {
  const t = ev.target;
  if (t.closest?.("[data-nt-cover]") && !t.closest?.(".nt-panel")) return bellClose();
  const b = t.closest?.("[data-nt-close],[data-nt-all],[data-nt-tab],[data-nt-i],[data-nt-more],[data-nt-retry],[data-nt-undo],[data-nt-next]");
  if (!b) return;
  const ds = b.dataset;
  if (ds.ntI != null || ds.ntNext) {
    if (ev.button || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return;  // a new tab is the browser's
    ev.preventDefault();
    return ds.ntNext ? bellNextUp() : bellPick(+ds.ntI);
  }
  if (ds.ntClose) return bellClose();
  if (ds.ntAll) return bellAllRead();
  if (ds.ntTab) return bellTab(ds.ntTab, false);
  if (ds.ntMore) return BELL.moreBusy ? undefined : bellRead(true);
  if (ds.ntRetry) return bellRead(false);
  if (ds.ntUndo) return bellUndoAll();
}
const BELL_FOCUSABLE = 'button:not([disabled]),a[href],input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
function bellKey(ev) {
  const k = ev.key;
  if (BELL.closing) return;
  if (k === "Escape") { ev.preventDefault(); ev.stopPropagation(); return bellClose(); }
  if (k === "Tab") {  // Tab stays inside the panel (the heading, focused on open, wraps too)
    const panel = BELL.layer?.querySelector(".nt-panel"), f = [...(panel?.querySelectorAll(BELL_FOCUSABLE) || [])];
    if (!f.length) return;
    const i = f.indexOf(document.activeElement);
    if (ev.shiftKey && i <= 0) { ev.preventDefault(); f[f.length - 1].focus(); }
    else if (!ev.shiftKey && (i === -1 || i === f.length - 1)) { ev.preventDefault(); f[0].focus(); }
    return;
  }
  const tab = ev.target?.closest?.("[data-nt-tab]");
  if (tab && ["ArrowRight", "ArrowLeft", "Home", "End"].includes(k)) {
    ev.preventDefault();
    const order = ["all", "unread"], i = order.indexOf(BELL.tab);
    bellTab(k === "Home" ? "all" : k === "End" ? "unread" : order[(i + 1) % 2], true);
  }
}
// Back (or Forward) while it is open closes it.
if (typeof window !== "undefined" && window.addEventListener) window.addEventListener("popstate", () => { if (BELL.open) bellClose(false); });
