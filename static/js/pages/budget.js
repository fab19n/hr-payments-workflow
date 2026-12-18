"use strict";
/* ---------------- Payments › Budget (slice 8) ----------------
   View key budget, address #/<CODE>/<YYYY-MM>/payments/budget (?as_at= from a Next up row). Built to design/canvas/Budget.dc.html:
   the head with Excel and Print budget, the bank balance and its date, the figures (balance, still to pay, funds to request,
   already paid, other currencies), Budget vs paid, the stored budget's lines (edited in place, saved when you leave a box),
   Payments not in the budget, Budget against paid, Already paid (in the balance), and the print preview (the budget, or the
   fund request while there is a shortfall).
   The bank balance and its date are read only from the stored budget (hrp/budget.py): nothing is kept in this browser. With no
   ringgit balance entered, Funds to request reads "Enter the bank balance to see funds to request", there is no fund request
   to print, and the print says "not worked out, bank balance not entered". The bank is named from the company's own account in
   Setup (d.bank), never written into the app. Payments paid on or before the balance date are already out of the balance.
   The server works out every row and figure (hrp/budget.py): with a stored budget the lines (d.lines) and the month's
   payments with no line (d.unlined), which are counted too and shown marked, each with Add to budget; what is still to pay
   (d.totals) and what was actually paid by the date (d.already_paid) over both. A line and a payment with no line that
   look like the same thing (d.double_counts) are warned of, with Link to line: nothing is linked by itself. Each line also has
   what the Excel (the approval sheet) needs: its part of the budget (Section) and its gross and allowance/insurances, which
   are shown only; a line holding ones the app carried from a recurring payment, on a payment of none, says so (d.lines[].carried_from, the
   server's) with a Clear button. The Fund requisition card keeps a buffer and the person's own figure on the stored budget; the suggestion
   and the figure used are the server's (d.requisition), never worked out here. */

// A real day from the year 2000 on, as the server takes it; the date box can hold others while it is being typed in.
const isDay = v => /^[2-9]\d{3}-\d{2}-\d{2}$/.test(v) && !isNaN(new Date(v)) && new Date(v).toISOString().slice(0, 10) === v;
// The balance is taken around the budget month: a date from the month before to the month after.
function budgetRange(month) {
  const after = shiftMonth(month, 1), [ay, am] = after.split("-").map(Number);
  const first = `${shiftMonth(month, -1)}-01`, last = `${after}-${new Date(Date.UTC(ay, am, 0)).getUTCDate()}`;
  return { first, last, inRange: v => isDay(v) && v >= first && v <= last };
}
// Every row the server counts: the stored budget's lines and the payments with no line, or a month with no stored budget's
// payments.
const budgetRows = d => d.stored ? [...d.lines, ...(d.unlined || [])] : [...d.to_pay, ...d.paid];
// An amount typed in a box: commas allowed, at most two decimals. null for blank, NaN for anything else.
const budgetAmount = v => { const t = String(v ?? "").trim().replace(/,/g, ""); return t === "" ? null : /^-?\d+(\.\d{1,2})?$/.test(t) ? +t : NaN; };
const plainNum = (n, cur) => money(n, cur).replace(/^\S+ /, "");
const curTitle = cur => cur === "MYR" ? "Ringgit (RM)" : esc(cur);
const curHead = cur => cur === "MYR" ? "RM" : esc(cur);
// The company's own account the ringgit balance is for (Setup › Bank accounts): its label names the bank.
function budgetBank(d) {
  const a = d.bank?.account, others = d.bank?.others || [], code = esc(d.entity.code), st = d.bank?.stopped;
  if (a) return { label: a.label, line: `${code} · ${esc(a.label)}`, sub: `${esc(a.label)} · from the bank's app or statement` };
  if (st) return { label: null, line: code, sub: `${esc(st.label)} is stopped; use it again or add another ringgit account under Setup › Bank accounts` };
  if (others.length) {
    const names = others.map(o => `${esc(o.label)} (${esc(o.currency)})`).join(", ");
    return { label: null, line: code, sub: `${code}'s only account${others.length > 1 ? "s are" : " is"} ${names}, so no RM balance is entered` };
  }
  return { label: null, line: code, sub: `No bank account is set up for ${code} yet: add one under Setup › Bank accounts` };
}

// The stored balance is for another date than the one the page is at (a Next up row opens it as at today): it is left
// out, so it is never set against what is still to pay at this date; the server gives no funds to request then either.
const budgetOther = d => !!(d.stored && d.balance != null && d.saved_as_at && d.saved_as_at !== d.as_at);

// What the page keeps while it is open on one company and month: how many lines show per currency, the lines picked.
// picked: {key, at}, a date chosen while the page was being read, for a budget not set up (its date is kept nowhere).
// carried: a fund requisition box whose typed, unsaved text was put back after the page was drawn again.
// askDate: {n, text}, a new balance typed while the one kept is for an earlier day, waiting for which day it is as at (not saved yet).
const BUD = { key: null, printing: null, shown: {}, sel: new Set(), paidOpen: true, tick: null, visible: new Set(), picked: null, carried: null, askDate: null };
const BUD_STEP = 25;

// The Fund requisition card's two boxes, each kept on the stored budget: what its save sends (post), where the server's
// requisition gives it back (read: a person's own figure comes back as typed), its Saved tick, and what it takes.
const BUD_REQ = {
  "bud-pct": { post: "buffer_pct", read: "buffer_pct", tick: "pct", most: 100, bad: "Enter a percentage from 0 to 100, with at most 2 decimals, or leave it empty" },
  "bud-reqfig": { post: "requisition", read: "typed", tick: "reqfig", most: Infinity, bad: "Enter an amount of 0 or more, with at most 2 decimals, or leave it empty" },
};
// One of those figures as the server holds it, as far as the page knows: what it has taken since the reading on show
// (d.taken; the next reading is a new d, without it), else as read. undefined: not known, after a save with no clear answer.
const budgetHeld = (d, key) => d.taken && key in d.taken ? d.taken[key] : d.requisition?.[key];
// ...and what its box is drawn with: that, or as read where it isn't known.
const budgetBoxed = (d, key) => d.taken?.[key] !== undefined ? d.taken[key] : d.requisition?.[key];

// What is selected in a text box about to be drawn again, and that on its replacement. A box the app focuses has nothing
// selected and the caret at its start, where Tab selects its whole figure so that typing replaces it: left so, what is
// typed would join the figure there and be saved. All selected stays all selected, and a caret at the end stays at the end.
const budgetSelection = el => typeof el?.selectionStart === "number"
  ? { start: el.selectionStart, end: el.selectionEnd, way: el.selectionDirection || "none", length: el.value.length } : null;
function budgetReselect(el, s) {
  if (!s || !el.setSelectionRange) return;
  if (s.start === 0 && s.end === s.length) return el.select();
  const at = i => i === s.length ? el.value.length : Math.min(i, el.value.length);
  el.setSelectionRange(at(s.start), at(s.end), s.way);
}

async function viewBudget(main) { return pageDraw("main", page => budgetDraw(page, main)); }
async function budgetDraw(page, main) {
  // From a row of Next up (as_at: today) the page is as at that day, which is what the row totals; the balance kept with the
  // budget is for its own date, so it is left out until that date is asked for ("Use <date>"). The day is used up only when the
  // page is written, so a draw overtaken or failed at any of its reads doesn't lose it.
  let here = state.asAt;
  const asked = here, key = `${state.entity}:${state.month}`;
  if (BUD.key !== key) Object.assign(BUD, { key, shown: {}, sel: new Set(), paidOpen: true, visible: new Set() });
  BUD.printing = null; BUD.tick = null; BUD.picked = null; BUD.carried = null; BUD.askDate = null;
  const load = asAt => api(`/api/budget?entity=${state.entity}&month=${state.month}${asAt ? "&as_at=" + asAt : ""}`);
  let d = await page.read(load(here));
  // A balance this browser kept before slice 8 goes across to the stored budget once (core/legacy.js). It is a change made while
  // the page is read: if the page can't be read after it, render() says it was saved (kept).
  if (await page.read(carryBrowserBalance(d))) d = await page.read(load(here).catch(e => { throw Object.assign(e, { kept: true }); }));
  // A date chosen in the page still on show while this one was read: it is read for that date.
  for (let done = null; BUD.picked?.key === key && BUD.picked !== done;) { done = BUD.picked; here = null; d = await page.read(load(done.at)); }
  if (state.asAt === asked) state.asAt = null;
  const held = d.stored ? d.lines.length : d.to_pay.length + d.paid.length;
  if (!d.stored && !d.set_up && !held && !d.previous) {
    main.innerHTML = `<div id="bud">${budgetHead(d, false)}${emptyState({ glyph: "calendar", title: `${monthName(d.month)} isn't set up yet`,
      body: "Setting it up adds the month's recurring payments and checklist. The budget is made from the month's payments.",
      action: { label: "Set up this month", attr: "data-open-month", value: String(d.entity.id) } })}</div>`;
    return;
  }
  const R = budgetRange(d.month);
  // The page is drawn inside one box that stays, so its listeners (below) are added once.
  main.innerHTML = `<div id="bud" class="bud"></div>`;
  const box = $("#bud");
  const sending = {};  // what each fund requisition box has on its way to the server
  let redrawing = false;
  const draw = () => {
    if (BUD.printing) { box.innerHTML = budgetPrint(d, BUD.printing); $("#bud-print-h")?.focus?.({ preventScroll: true }); return; }
    // A line box being typed in when the page is drawn again (after another box saved) keeps its focus and its text.
    const act = document.activeElement, at = act?.dataset?.f && act.closest?.("tr[data-line]");
    const keep = at ? { line: at.dataset.line, f: act.dataset.f, v: act.value } : null;
    // So does a fund requisition box (Tab from one to the other, while the first saves). Its text is put back only when it was
    // typed in and is neither what is being sent nor what the server now holds.
    const req = act && BUD_REQ[act.id] ? { id: act.id, v: act.value, typed: act.value !== act.defaultValue } : null;
    // Either keeps what was selected in it too (budgetSelection).
    const picked = keep || req ? budgetSelection(act) : null;
    redrawing = true;
    try { box.innerHTML = budgetPage(d, here, R); } finally { redrawing = false; }
    if (keep) {
      const el = document.querySelector?.(`tr[data-line="${keep.line}"] [data-f="${keep.f}"]`);
      if (el) { el.focus(); if (el.tagName === "INPUT") el.value = keep.v; budgetReselect(el, picked); }
    }
    const el = req && $("#" + req.id);
    if (el) {
      el.focus?.();
      const n = budgetAmount(req.v);
      if (req.typed && !(req.id in sending && n === sending[req.id]) && n !== budgetHeld(d, BUD_REQ[req.id].read)) {
        el.value = req.v; BUD.carried = req.id;  // a browser reports no change for text put back, so leaving the box saves it
      }
      budgetReselect(el, picked);
    }
  };
  // Reading the budget again to draw it in this box is a part of the page (core/page.js): of two reads, the one asked for last is
  // drawn. Resolves true when it drew.
  const refresh = asAt => pageDraw("budget", async part => { d = await part.read(load(asAt || d.as_at)); draw(); return true; });
  const shown = () => state.view === "budget" && BUD.key === key && box.isConnected !== false;
  // A change: sent, then the page drawn again from the server. ok(r) runs once the server took it, before the reading back (its
  // message, a tick); then(r) once the page has been drawn with it.
  const change = async (call, then, ok) => {
    let r;
    try { r = await call(); }
    catch (e) { toast(changeError(e), true); try { await refresh(); } catch {} return false; }
    if (ok) ok(r);
    let drew = false;
    await afterSaved(savedPart(shown, async () => { drew = await refresh(); }));  // the lines are a part of their own, never the page's own draw
    if (drew && then) then(r);
    return true;
  };
  const eid = d.entity.id, month = d.month;
  // A line saved, added, linked or deleted offers Undo in its message (batch 7 C2); after it the lines are read again, as after a change.
  const lineUndo = r => undoOffer(r, () => savedPart(shown, async () => { await refresh(); }));
  const lineSaved = (words, r) => { const u = lineUndo(r); if (words || u.undo) toast(words || "Line saved", false, u); };
  const header = body => api("/api/budget/header", { json: { entity_id: eid, month, ...body } });
  // A line in Delete line's list: its amount, or "no amount set" for a line with none (review R50: never RM 0.00, which looks safe).
  const delItem = x => ({ glyph: "trash", tone: "muted", text: `${x.description || "New line"} · ${x.amount == null ? "no amount set" : money(x.amount, x.currency)}` });
  const remove = async (ids, title, text, list) => (await ask(text, { title, yes: ids.length === 1 ? "Delete line" : `Delete ${ids.length} lines`, no: "Cancel", danger: true, tone: "bad", glyph: "trash",
    list, note: "The payments themselves are not changed. Each deleted line keeps its History." })) && change(() => api("/api/budget/lines/delete", { json: { ids } }),
    null, r => lineSaved(ids.length === 1 ? "Line deleted" : `${ids.length} lines deleted`, r));
  let opener = null, saving = false;
  // A button that saves is pressed once: pressed again while its save is under way (a double click), nothing more is sent.
  // The page drawn again replaces it; one left on show (refused, or Cancel in a question) can be pressed again.
  // A button left on show gets the focus back when it had it and it went nowhere meanwhile (a disabled button can't take it
  // back from a question's Cancel or keep it through a refusal).
  const once = async (btn, run) => {
    if (btn.disabled) return;
    const had = document.activeElement === btn;
    btn.disabled = true; btn.setAttribute?.("aria-busy", "true");
    try { return await run(); } finally {
      if (btn.isConnected !== false) {
        btn.disabled = false; btn.removeAttribute?.("aria-busy");
        const now = document.activeElement;
        if (had && (!now || now === document.body)) btn.focus?.({ preventScroll: true });
      }
    }
  };

  // The balance: saved on the stored budget when you leave the box or press Enter (once: Enter then the box's change while
  // the save is under way send it one time). Blank is "not entered", never 0. "Saved" shows only once the server took it.
  const saveBalance = async () => {
    const box = $("#bud-bal"); if (!box || !d.stored || d.closed_at || saving) return;
    const n = budgetAmount(box.value);
    if (Number.isNaN(n)) { markField("bud-bal", "Enter an amount such as 10,000.00"); return; }
    markField("bud-bal", "");
    const other = budgetOther(d), was = other ? null : d.balance;
    if (n === was) { if (BUD.askDate) { BUD.askDate = null; draw(); } return; }
    // A new figure for a balance kept for another day than today: which day it is as at is asked, never assumed (kept as the
    // old day, the money paid since would be counted again). The question stays until Save balance or Cancel.
    if (n != null && !other && d.balance != null && d.saved_as_at && d.saved_as_at < d.today) {
      if (BUD.askDate?.n === n) return;  // already asked for this figure (Enter, then the box's change)
      // Asked already for another figure: the question's words follow, and the page isn't drawn again, so a press on Save balance
      // that made the box send its change first still lands on the button, with the day picked kept.
      const h = BUD.askDate && $("#bud-ask-h");
      BUD.askDate = { n, text: box.value };
      if (h) { h.textContent = budgetAskWords(d, n); return; }
      BUD.tick = null;
      draw();
      return $(R.inRange(d.today) ? "#bud-ask-today" : "#bud-ask-saved")?.focus?.({ preventScroll: true });
    }
    // The date goes with the balance: the one kept with it (today's); else a date typed in the date box (the page's date when
    // it is at another date than the one kept); never today filled in unasked, so the "Enter the date" note stays until one is.
    const dateBox = $("#bud-date")?.value;
    const at = !other && d.saved_as_at ? d.saved_as_at : R.inRange(dateBox) ? dateBox : null;
    await sendBalance(n, at);
  };
  const sendBalance = async (n, at) => {
    BUD.tick = null; BUD.askDate = null; saving = true;
    try {
      await change(async () => { await header({ balance: n, ...(at ? { as_at: at } : {}) }); if (at) d.as_at = at; }, null,
        () => { if (shown()) BUD.tick = "bal"; });
    } finally { saving = false; }
  };
  // Save balance, in the question: the figure in the box as at the day picked.
  const answerDate = async () => {
    const n = budgetAmount($("#bud-bal")?.value);
    if (n == null || Number.isNaN(n)) return markField("bud-bal", "Enter an amount such as 10,000.00");
    const pick = $("#bud-ask-today")?.checked ? "today" : $("#bud-ask-saved")?.checked ? "saved" : null;
    if (saving || !pick) return;
    await sendBalance(n, pick === "today" ? d.today : d.saved_as_at);
  };
  const saveDate = async () => {
    const v = $("#bud-date")?.value || "";
    if (!R.inRange(v)) {
      if (v) markField("bud-date", `Choose a date between ${shortDate(R.first)} and ${shortDate(R.last)}`);
      return;
    }
    markField("bud-date", "");
    // Nothing to keep (no stored budget, or a filed month's, which never changes), or a balance kept with its own date, which a
    // date alone never moves: the list follows
    // the date (with the balance kept for its own day, the page then says so, with Use <date>); while the page is being read
    // again, its own draw reads for it.
    if (!d.stored || d.closed_at || (d.balance != null && d.saved_as_at)) {
      if (!pageWhole()) { BUD.picked = { key: `${d.entity.id}:${d.month}`, at: v }; return; }
      try { await refresh(v); } catch (e) { toast(e.message, true); }
      return;
    }
    BUD.tick = null;
    await change(async () => { await header({ as_at: v }); d.as_at = v; }, null, () => { if (shown()) BUD.tick = "date"; });
  };
  // The buffer and the person's own fund requisition: saved on the stored budget when you leave the box or press Enter, as
  // the balance is, the same figure sent once. Blank is none. The figure is sent as typed: the server keeps it unchanged or
  // refuses it, and works out the suggestion. "Saved" shows only once the server took it. What the server then holds is noted
  // on the reading on show (budgetHeld), so a figure typed back is still sent when the page couldn't be read again.
  const saveReq = async id => {
    const el = $("#" + id), f = BUD_REQ[id];
    if (!el || !d.stored || d.closed_at) return;
    if (BUD.carried === id) BUD.carried = null;  // its text is dealt with here: leaving the box doesn't send it again
    const n = budgetAmount(el.value);
    if (Number.isNaN(n) || n < 0 || n > f.most) { markField(id, f.bad); return; }
    markField(id, "");
    if (n === (id in sending ? sending[id] : budgetHeld(d, f.read))) return;
    BUD.tick = null; sending[id] = n;
    const hold = v => { (d.taken ||= {})[f.read] = v; };
    const send = () => header({ [f.post]: n }).catch(e => { if (e.unsure) hold(undefined); throw e; });
    try { await change(send, null, () => { hold(n); if (shown()) BUD.tick = f.tick; }); }
    finally { if (sending[id] === n) delete sending[id]; }
  };

  draw();
  box.addEventListener("change", e => {
    const t = e.target, tr = t.closest?.("tr[data-line]");
    if (t.id === "bud-bal") return saveBalance();
    if (t.id === "bud-date") return saveDate();
    if (BUD_REQ[t.id]) return saveReq(t.id);
    if (t.id === "bud-all") { BUD.sel.clear(); if (t.checked) BUD.visible.forEach(id => BUD.sel.add(id)); return draw(); }  // the lines shown only
    if (t.dataset?.sel) { t.checked ? BUD.sel.add(+t.dataset.sel) : BUD.sel.delete(+t.dataset.sel); return draw(); }
    if (!tr || !t.dataset?.f) return;
    let v = t.value;
    if (t.dataset.f === "payment_id") v = v ? +v : null;
    if (["amount", "gross", "allowance"].includes(t.dataset.f)) {
      const n = budgetAmount(v);
      if (Number.isNaN(n) || n < 0) return markField(t.id, "Enter an amount such as 10,000.00");
      markField(t.id, ""); v = n;
    }
    change(() => api(`/api/budget/lines/${tr.dataset.line}`, { method: "PATCH", json: { [t.dataset.f]: v } }), null, r => lineSaved(null, r));
  });
  box.addEventListener("focusout", e => {
    // The date box left empty: a date is needed, so the last one is put back and nothing is saved or read again. Only on leaving
    // the box: emptied while a new date is typed in, it is left to the typing.
    if (e.target.id === "bud-date") {
      const back = e.target.defaultValue ?? e.target.getAttribute?.("value");
      if (!redrawing && !e.target.value && back && document.activeElement !== e.target) {
        e.target.value = back; markField("bud-date", "A date is needed, so the last one was put back.");
      }
      return;
    }
    // The window left (another window or tab) sends this too, with the box still the one in focus: the box wasn't left, so
    // a figure that may be half typed isn't saved. It stays carried until the box itself is left.
    if (redrawing || !e.target.id || BUD.carried !== e.target.id || document.activeElement === e.target) return;
    BUD.carried = null;
    return saveReq(e.target.id);
  });
  const typedIn = ["bud-bal", "bud-date", ...Object.keys(BUD_REQ)];
  box.addEventListener("input", e => { if (e.target.id === "bud-date" && e.target.value) markField("bud-date", ""); if (typedIn.includes(e.target.id)) { BUD.tick = null; for (const w of ["bal", "date", "pct", "reqfig"]) $("#bud-tick-" + w)?.remove?.(); } });
  box.addEventListener("keydown", e => {
    if (e.key !== "Enter") return;
    if (e.target.id === "bud-bal") { e.preventDefault(); return saveBalance(); }
    if (BUD_REQ[e.target.id]) { e.preventDefault(); return saveReq(e.target.id); }
    if (e.target.classList?.contains("cell")) e.target.blur();
  });
  box.addEventListener("click", e => {
    const t = e.target.closest?.("button");
    if (!t) return;
    const ds = t.dataset;
    if (ds.budPrint) { opener = t.id; BUD.printing = ds.budPrint; return draw(); }
    if (t.id === "bud-print-back") { BUD.printing = null; draw(); return $(`#${opener || "bud-print"}`)?.focus?.({ preventScroll: true }); }
    if (t.id === "bud-print-go") return window.print();
    if (t.id === "bud-setup") return once(t, () => setUpBudget(d));
    if (t.id === "bud-delbudget") return once(t, () => deleteBudget(d));
    if (t.id === "bud-ask-save") return answerDate();
    if (t.id === "bud-ask-cancel") { BUD.askDate = null; draw(); return $("#bud-bal")?.focus?.({ preventScroll: true }); }
    if (ds.budMore) { BUD.shown[ds.budMore] = (BUD.shown[ds.budMore] ?? BUD_STEP) + BUD_STEP; return draw(); }
    if (ds.budPaid) { BUD.paidOpen = !BUD.paidOpen; draw(); return $("#bud-paid-btn")?.focus?.({ preventScroll: true }); }
    if (ds.add) return once(t, () => change(() => api("/api/budget/lines", { json: { entity_id: eid, month, currency: ds.add } }),
      r => { BUD.shown[ds.add] = Math.max(BUD.shown[ds.add] ?? BUD_STEP, d.lines.filter(x => x.currency === ds.add).length); draw();
        document.querySelector?.(`tr[data-line="${r.result}"] [data-f="description"]`)?.focus(); },
      r => lineSaved("Line added. Describe it and set its amount.", r)));  // said also with the page left, or read again, before the answer
    if (ds.clearCarried) {  // only the two figures shown on the budget change: no total does
      // The page drawn again takes the note, and the Clear pressed in it, away: the focus goes to the line's Gross box, as after Add
      // and the Paid toggle, whether the Clear was saved or refused (a button still there, the page not drawn again, keeps it).
      const focusGross = () => document.querySelector?.(`#bl-g-${ds.clearCarried}`)?.focus?.({ preventScroll: true });
      return change(() => api(`/api/budget/lines/${ds.clearCarried}`, { method: "PATCH", json: { clear_carried: true } }), focusGross,
        r => lineSaved("Gross and Allowance cleared", r)).then(saved => { if (!saved && t.isConnected === false) focusGross(); });
    }
    if (ds.addPayment) return once(t, () => change(() => api("/api/budget/lines", { json: { entity_id: eid, month, payment_id: +ds.addPayment } }), null, r => lineSaved("Added to the budget", r)));
    if (ds.budLink) {  // the pair the warning names, linked only while the line is still on no payment
      const [lid, pid] = ds.budLink.split(":");
      return once(t, () => change(() => api(`/api/budget/lines/${lid}`, { method: "PATCH", json: { payment_id: +pid, if_unlinked: true } }), null,
        r => lineSaved("Linked: the payment is counted once, through the line.", r)));
    }
    if (ds.del) {
      const x = d.lines.find(l => l.id === +ds.del);
      return remove([+ds.del], "Delete this line?", "The line comes out of the budget.", x ? [delItem(x)] : []);
    }
    if (t.id === "bud-delsel") {
      const gone = d.lines.filter(x => BUD.sel.has(x.id) && BUD.visible.has(x.id)), ids = gone.map(x => x.id);  // only lines shown
      if (!ids.length) return;
      return remove(ids, ids.length === 1 ? "Delete this line?" : `Delete ${ids.length} lines?`,
        ids.length === 1 ? "The line comes out of the budget." : `These ${ids.length} lines come out of the budget.`,
        gone.map(delItem));
    }
  });
}

// Delete budget: asked first, naming what goes. The lines the page shows are sent, so a budget changed in another tab since is
// left as it is (the server refuses). Then the page is drawn again, with Set up budget.
async function deleteBudget(d) {
  const n = d.lines.length;
  const bal = d.balance == null ? "" : `, the bank balance ${money(d.balance)}${d.saved_as_at ? ` as at ${shortDate(d.saved_as_at)}` : ""}`;
  const text = `Its ${n === 1 ? "line" : `${n} lines`}${bal} and the fund requisition go. The payments are not changed, and History keeps a note. Set up budget makes it again.`;
  if (!(await ask(text, { title: `Delete ${d.label}'s budget?`, yes: "Delete budget", no: "Cancel", danger: true, tone: "bad", glyph: "trash" }))) return;
  try {
    const r = await api("/api/budget/delete", { json: { entity_id: d.entity.id, month: d.month, lines: n } });
    toast(`Budget deleted: ${r.result} line${r.result === 1 ? "" : "s"} removed`);
  } catch (e) { return toast(changeError(e), true); }
  await afterSaved(render);
}

async function setUpBudget(d) {
  try {
    const r = await api("/api/budget/setup", { json: { entity_id: d.entity.id, month: d.month } });
    toast(`Budget set up with ${r.result} line${r.result === 1 ? "" : "s"}`);
  } catch (e) { return toast(changeError(e), true); }
  await afterSaved(render);
}

const cycleNote = d => `Covers the payments for the ${esc(monthName(d.month).split(" ")[0])} payroll month, including the bills and statutory payments paid in early ${esc(monthName(shiftMonth(d.month, 1)).split(" ")[0])}.`;

// The head: Payments, the title, what the page is for with the company and its bank, the payroll month it covers; Excel and Print.
function budgetHead(d, actions) {
  const b = budgetBank(d);
  const xl = `/api/export/budget.xlsx?entity_id=${d.entity.id}&month=${d.month}&as_at=${esc(d.as_at)}`;
  return `<div class="pg-head bud-head"><div class="pg-words">
      <span class="eyebrow">Payments</span>
      <h1 id="pg-h1" tabindex="-1">Budget for ${esc(d.label)}${beforeTracking(d.entity, d.month) ? ` ${BEFORE_PILL}` : ""}</h1>
      <p class="bud-lede">The month's payments still to pay after the balance date, and the shortfall to request as funds. <b>${b.line}</b></p>
      <p class="bud-lede small">${cycleNote(d)}</p></div>
    ${actions ? `<div class="row noprint pg-actions"><a class="ghost" id="bud-excel" href="${xl}" download>${icon("download")}Excel</a>
      <button type="button" class="ghost" id="bud-print" data-bud-print="budget">${icon("printer")}Print budget</button></div>` : ""}</div>`;
}

// The figures the page and its print share: what the balance is, what is still to pay, the funds to request.
// A balance kept for another date than the page's is left out, here and in the print alike (budgetOther).
// The balance question's words, for a new figure n.
const budgetAskWords = (d, n) => `The balance kept is as at ${shortDate(d.saved_as_at)}. Is ${money(n)} as at:`;

function budgetFigures(d) {
  const other = budgetOther(d);
  const balance = other ? null : d.balance, funds = other ? null : d.funds_to_request;
  const toPay = d.totals.MYR || 0;
  // The lines still to pay in ringgit, those with no amount set among them (review R49: counted, and said, not left out).
  const rows = d.stored ? budgetRows(d).filter(x => x.currency === "MYR" && !x.done && !x.payment_removed) : d.to_pay.filter(p => p.currency === "MYR");
  const paid = d.already_paid?.MYR || { total: 0, count: 0, unknown: 0 };  // the money actually paid by the date
  const noBal = balance == null || funds == null;
  const short = noBal ? null : funds > 0.005;
  return { other, balance, funds, toPay, nPay: rows.length, nBlank: rows.filter(x => x.net == null).length, paidSum: paid.total, nPaid: paid.count, nUnknown: paid.unknown, noBal, short,
    left: noBal ? null : Math.round((balance - toPay) * 100) / 100,
    others: Object.entries(d.totals).filter(([cur]) => cur !== "MYR") };
}

function budgetPage(d, here, R) {
  const f = budgetFigures(d), b = budgetBank(d), eff = d.as_at, code = esc(d.entity.code);
  const noDate = d.stored && !f.other && d.balance != null && !d.saved_as_at;
  // A stored budget with no date kept shows an empty date box: today is never filled in unasked.
  const dateVal = d.stored && !d.saved_as_at && !here ? "" : eff;
  const tick = w => BUD.tick === w ? `<span class="ok-tick" id="bud-tick-${w}">${icon("check")}Saved</span>` : "";
  // A new balance for one kept as at an earlier day: as at today, or a correction of that day's figure (not saved until asked).
  const ask = d.stored && BUD.askDate, todayOk = R.inRange(d.today);
  const askBox = ask ? `<div class="bud-ask" id="bud-ask" role="group" aria-labelledby="bud-ask-h">
        <b id="bud-ask-h">${esc(budgetAskWords(d, ask.n))}</b>
        <label><input type="radio" name="bud-ask-at" id="bud-ask-today" value="today"${todayOk ? " checked" : " disabled"}> Today, ${esc(shortDate(d.today))}</label>
        <label><input type="radio" name="bud-ask-at" id="bud-ask-saved" value="saved"${todayOk ? "" : " checked"}> ${esc(shortDate(d.saved_as_at))} (correcting that day's figure)</label>
        ${todayOk ? "" : `<span class="note">Today is outside the dates this budget takes. For another day, choose it in the date box first, then enter the balance.</span>`}
        <div class="row tight"><button type="button" class="btn small" id="bud-ask-save">Save balance</button><button type="button" class="ghost small" id="bud-ask-cancel">Cancel</button>
          <span class="note">Not saved yet.</span></div></div>` : "";
  // A filed month: the budget is read only (the server refuses any change) until the month is reopened on the Monthly checklist.
  const filedBanner = d.closed_at ? `<div class="banner ok filed noprint" role="status" id="bud-filed">${icon("verified")}<div><b>${esc(d.label)} was filed on ${shortDate(d.closed_at)}</b>
      <span>Its budget is read-only until the month is reopened. Excel and Print still work.</span></div>
      <a class="link" href="#/${code}/${d.month}/payments/checklist">Open the Monthly checklist to reopen</a></div>` : "";
  const notSet = !d.stored ? `<section class="banner warn noprint bud-notset">${icon("alert")}<div><b>Not set up yet</b>
      <div class="note">This list is worked out from the month's payments and can't be edited. ${d.previous ? `Setting it up copies ${esc(monthName(shiftMonth(d.month, -1)).split(" ")[0])}'s budget with its amounts, so each line can then be changed, added to and deleted.`
        : "Setting it up makes a line for each payment out, which you can then change, add to and delete."} The bank balance is kept with the budget, so it is entered once the budget is set up.${d.closed_at ? " The month is filed, so its budget can be set up only once it is reopened." : ""}</div></div>
      ${d.closed_at ? "" : `<button type="button" class="btn" id="bud-setup">Set up budget</button>`}</section>` : "";
  const monthCard = d.set_up ? "" : notSetUp(d.entity, d.month, held(d));
  const balBox = `<section class="card noprint bud-bal" aria-labelledby="bud-bal-h">
      <div class="bud-bal-row">
        <div class="bud-bank"><span class="bud-plate" aria-hidden="true">${icon("bank")}</span><div><b id="bud-bal-h">Bank balance</b><div class="note">${b.sub}</div></div></div>
        <div class="field bud-f"><label for="bud-date">Bank balance as at${tick("date")}</label>
          <input id="bud-date" type="date" min="${R.first}" max="${R.last}" value="${esc(dateVal)}"></div>
        <div class="field bud-f"><label for="bud-bal">Bank balance (RM)${tick("bal")}</label>
          <input id="bud-bal" type="text" inputmode="decimal" autocomplete="off" class="num" placeholder="${f.balance == null ? "Not entered" : "10,000.00"}"
            value="${ask ? esc(ask.text) : f.balance == null ? "" : esc(plainNum(f.balance, "MYR"))}"${!d.stored ? ` disabled aria-describedby="bud-bal-why"` : d.closed_at ? " disabled" : ""}>
          ${d.stored ? "" : `<span class="note" id="bud-bal-why">Set up the budget to enter the balance: it is kept with the budget.</span>`}</div>
      </div>
      ${askBox}
      <div class="note">${!d.stored ? "The figures below follow the date." : d.closed_at ? "The month is filed: changing the date only shows the budget as at that day." : d.balance != null && d.saved_as_at
        ? "The balance saves when you leave its box or press Enter. Changing the date shows the budget as at that day; the balance keeps its own date."
        : "Both boxes save when you leave them or press Enter, and the figures below follow the date."} A payment paid on or before the date is already out of the balance, so it is not counted as still to pay.</div>
      ${noDate ? `<div class="banner warn" role="status">${icon("calendar")}<span>${d.closed_at ? `No date was kept with this balance, so the budget is as at today, ${esc(shortDate(d.today))}.`
        : `Enter the date this balance was taken. Until then the budget is as at today, ${esc(shortDate(d.today))}.`}</span></div>` : ""}
      ${f.other ? `<div class="banner warn" role="status">${icon("calendar")}<span>As at ${eff === d.today ? "today, " : ""}${esc(shortDate(eff))}${here ? ", as Next up counts it" : ""}. The balance you entered is as at ${esc(shortDate(d.saved_as_at))}.</span>
        <button type="button" class="link" data-saved-balance="1">Use ${esc(shortDate(d.saved_as_at))}</button></div>` : ""}
    </section>`;
  const fundCard = f.noBal
    ? `<div class="stat bud-stat bud-funds" aria-live="polite"><span class="t">Funds to request</span><b class="v-words" id="bud-short">${f.other ? `Not worked out for ${esc(shortDate(d.as_at))}` : "Enter the bank balance to see funds to request"}</b>
        <span class="n">${f.other ? `The balance is for ${esc(shortDate(d.saved_as_at))}: open the budget as at that date to see funds to request.`
          : d.stored ? "Worked out once a balance and its date are entered." : "Set up the budget, then enter the balance and its date."}</span></div>`
    : f.short
      ? `<div class="stat bud-stat bud-funds bad" aria-live="polite"><span class="t">Shortfall to request</span><b class="v" id="bud-short">RM ${plainNum(f.funds, "MYR")}</b><span class="n">Fund requisition needed.</span>
          <div class="row tight noprint"><button type="button" class="btn small" id="bud-fund" data-bud-print="fund">${icon("printer")}Print fund request</button>
          <a class="ghost small" href="/api/export/budget.xlsx?entity_id=${d.entity.id}&month=${d.month}&as_at=${esc(eff)}" download>Excel</a></div></div>`
      : `<div class="stat bud-stat bud-funds ok" aria-live="polite"><span class="t">Covered by the balance</span><b class="v" id="bud-short">RM ${plainNum(f.left, "MYR")}</b><span class="n">Left over: no funds needed</span></div>`;
  const cards = `<div class="bud-stats noprint">
      <div class="stat bud-stat"><span class="t">Balance on ${esc(shortDate(eff))}</span><b class="v" id="bud-balance">${f.balance == null ? "Not entered" : money(f.balance)}</b>
        <span class="n">${f.balance != null ? (b.label ? esc(b.label) : code) : f.other ? `The saved balance is as at ${esc(shortDate(d.saved_as_at))}` : d.stored ? "No balance saved yet" : "Not set up yet"}</span></div>
      <div class="stat bud-stat"><span class="t">Still to pay after ${esc(shortDate(eff))}</span><b class="v" id="bud-total">${money(f.toPay)}</b><span class="n">${f.nPay} line${f.nPay === 1 ? "" : "s"}${f.nBlank ? `, ${f.nBlank} with no amount` : ""}</span></div>
      ${fundCard}
      <div class="stat bud-stat" id="bud-paid-stat"><span class="t">Already paid (in the balance)</span><b class="v">${money(f.paidSum)}</b><span class="n">${f.nPaid} payment${f.nPaid === 1 ? "" : "s"} on or before ${esc(shortDate(eff))}${f.nUnknown ? `. ${f.nUnknown} with no amount recorded ${f.nUnknown === 1 ? "is" : "are"} not in this figure` : ""}</span></div>
      ${f.others.length ? `<div class="stat bud-stat" id="bud-other"><span class="t">Other currencies (not in the shortfall)</span><b class="v">${f.others.map(([cur, n]) => money(n, cur)).join(" · ")}</b><span class="n">Each currency on its own</span></div>` : ""}
    </div>`;
  const reqCard = d.stored ? budgetRequisition(d, f) : "";
  const bvp = d.stored ? (() => {
    const s = d.sums.MYR || { budget: 0, paid_by: 0 }, usd = d.lines.filter(x => x.currency !== "MYR" && !x.payment_removed);
    const extra = Object.entries(usd.reduce((a, x) => (a[x.currency] = (a[x.currency] || 0) + (x.amount || 0), a), {})).map(([c, n]) => money(n, c)).join(", ");
    const items = [["Budgeted", money(s.budget) + (extra ? ` (and ${extra})` : "")], ["Paid against the budget", money(s.paid_by || 0)], ["Still to pay", money(f.toPay)]];
    if (!f.noBal) items.push(["Funds to request", f.short ? money(f.funds) : "None: covered by the balance"]);
    return `<section class="card noprint bud-bvp" aria-labelledby="bud-bvp-h"><div class="bud-bvp-t"><h2 id="bud-bvp-h">Budget vs paid</h2><span class="note">As at ${esc(shortDate(eff))}</span></div>
      <dl>${items.map(([t, v]) => `<div><dt>${esc(t)}</dt><dd>${v}</dd></div>`).join("")}</dl>
      <span class="note small">Paid counts the payments on budget lines paid on or before ${esc(shortDate(eff))}. Already paid (in the balance) also counts paid payments that have no line, listed under Payments not in the budget.${d.unlined?.length ? " Budgeted counts the lines only; Still to pay and Funds to request count the payments with no line too." : ""}</span></section>`;
  })() : "";
  const main = d.stored ? budgetLines(d) : budgetWorked(d);
  return `${budgetHead(d, true)}${filedBanner}${monthCard}${notSet}${balBox}${cards}${reqCard}${bvp}
    <div class="bud-split"><div class="bud-main">${main}</div>
      <div class="bud-side noprint">${budgetPaidList(d)}
        <section class="card bud-help">${icon("help")}<p>An estimate whose bank lines so far add up to less (a fund requisition paid in tranches) is budgeted at the estimate until you confirm the amount in the payment.</p></section></div></div>`;
}
const held = d => d.stored ? d.lines.length : d.to_pay.length + d.paid.length;

// Fund requisition, under the figures: the buffer, the suggestion (the server's), the person's own figure, and which of the
// two the Excel and the printed fund request get. Funds to request above stays the exact shortfall.
function budgetRequisition(d, f) {
  const r = d.requisition || {}, pct = budgetBoxed(d, "buffer_pct"), own = budgetBoxed(d, "typed");
  const tick = w => BUD.tick === w ? `<span class="ok-tick" id="bud-tick-${w}">${icon("check")}Saved</span>` : "";
  const why = r.suggested != null ? "" : f.other ? `The balance is for ${esc(shortDate(d.saved_as_at))}, not ${esc(shortDate(d.as_at))}` : "No suggestion until a bank balance is entered";
  const used = r.used == null ? `<b>not worked out</b>` : `<b>RM ${plainNum(r.used, "MYR")}</b> (${r.typed != null ? "your figure" : "the suggestion"})`;
  return `<section class="card noprint bud-req" aria-labelledby="bud-req-h"><h2 id="bud-req-h">Fund requisition</h2>
      <div class="bud-bal-row">
        <div class="field bud-f"><label for="bud-pct">Buffer %${tick("pct")}</label>
          <input id="bud-pct" type="text" inputmode="decimal" autocomplete="off" class="num" placeholder="None" value="${pct == null ? "" : esc(String(pct))}"${d.closed_at ? " disabled" : ""}></div>
        <div class="bud-f bud-req-s"><span class="bud-req-k">Suggested</span><b id="bud-suggested">${r.suggested == null ? "Not worked out" : `RM ${plainNum(r.suggested, "MYR")}`}</b>${why ? `<span class="note">${why}</span>` : ""}</div>
        <div class="field bud-f"><label for="bud-reqfig">Your figure (RM)${tick("reqfig")}</label>
          <input id="bud-reqfig" type="text" inputmode="decimal" autocomplete="off" class="num" value="${own == null ? "" : esc(plainNum(own, "MYR"))}" aria-describedby="bud-reqfig-hint"${d.closed_at ? " disabled" : ""}>
          <span class="note" id="bud-reqfig-hint">Empty uses the suggestion</span></div>
      </div>
      <div id="bud-req-used">Fund requisition on the Excel and the fund request: ${used}</div>
      <div class="note">The suggestion is what is still to pay in ringgit less the bank balance, plus the buffer's percentage of what is still to pay, and never below 0. This card adds the buffer, so a separate “Buffer” line would count it twice.</div></section>`;
}

// "Best done on a computer" (MobileDesktopOnly.dc.html), shown only at narrow widths: the table scrolls inside its frame.
const budgetPhone = () => desktopNote("Budget", "The budget is a wide grid of figures, easier to read and enter on a computer. Here each line is shown as a block of its own.");

// The stored budget's lines: one table per currency, every figure a box that saves when you leave it.
function budgetLines(d) {
  // A filed month's lines are shown read only: no box takes a change, and nothing adds, deletes or links a line; History stays.
  const ro = !!d.closed_at, dis = ro ? " disabled" : "";
  const sel = BUD.sel;
  for (const id of [...sel]) if (!d.lines.some(x => x.id === id)) sel.delete(id);
  // Ringgit, the company's account currencies, and any line's own (an account stopped since keeps its lines shown).
  const addCurs = [...new Set(["MYR", ...(ent()?.accounts || []).map(a => a.currency)])];  // a line can be added in these
  const currencies = [...new Set([...addCurs, ...budgetRows(d).map(x => x.currency)])];
  const shown = currencies.filter(c => c === "MYR" || budgetRows(d).some(x => x.currency === c));
  BUD.visible = new Set();  // the lines shown now: Select all and Delete selected act on these only
  const diffPill = (diff, cur) => Math.abs(diff) <= 0.01 ? `<span class="pill ok">Matched</span>`
    : `<span class="pill ${diff < 0 ? "warn" : "bad"}">${diff < 0 ? "Under" : "Over"} by ${money(Math.abs(diff), cur)}</span>`;
  const sectionName = k => d.section_names?.[k] || k;
  // What the Excel (the approval sheet) needs of a line besides: its part of the budget, and its gross and allowance, shown
  // there only. They sit under the description, so the table gets no wider.
  const sheetBox = (x, no, f, id, label) => `<label><span>${label}</span><input class="cell num" id="bl-${id}-${x.id}" data-f="${f}" inputmode="decimal" autocomplete="off" value="${x[f] == null ? "" : esc(plainNum(x[f], x.currency))}" aria-label="${label}, line ${no}"${dis}></label>`;
  // Gross and Allowance the app carried from a recurring payment onto a line that is on no payment of one (the server says so, in
  // x.carried_from, only then): said under the boxes, with Clear. Typing in either box, or linking the line to a payment of a
  // recurring payment, makes the server stop saying it.
  const carriedNote = (x, no) => x.carried_from ? `<div class="note noprint bl-carried" id="bl-c-${x.id}">Gross and Allowance came from ${esc(x.carried_from)}'s recurring payment.
          ${ro ? "" : `<button type="button" class="ghost small" data-clear-carried="${x.id}" aria-label="Clear Gross and Allowance, line ${no}">Clear</button>`}</div>` : "";
  const sheetBoxes = (x, no) => `<div class="bl-sheet noprint">
          <label class="bl-sec"><span>Section</span><select class="cell" id="bl-s-${x.id}" data-f="section" aria-label="Section, line ${no}"${dis}><option value="">Follow the payment type (${esc(sectionName(x.type_section))})</option>${Object.entries(d.section_names || {}).map(([k, label]) =>
            `<option value="${esc(k)}"${k === x.section_override ? " selected" : ""}>${esc(label)}</option>`).join("")}</select></label>
          ${sheetBox(x, no, "gross", "g", "Gross")}${sheetBox(x, no, "allowance", "w", "Allowance / Insurances")}</div>${carriedNote(x, no)}`;
  // Where the table doesn't fit (a laptop with the side menu open, a phone), each line is a small block (app.css, @container budl,
  // review R47): every cell has a class for its place in the block, and the block's own words (.bl-lab) are only seen there, the
  // boxes' names being in their aria-label. History and Delete line stay at the block's top, always in view.
  const lab = t => `<span class="bl-lab" aria-hidden="true">${t}</span>`;
  const row = (x, i) => {
    const no = i + 1, name = x.description || `line ${no}`;
    return `<tr data-line="${x.id}">
      <td class="noprint bl-c-sel">${ro ? "" : `<input type="checkbox" data-sel="${x.id}" aria-label="Select line ${no}, ${esc(name)}"${sel.has(x.id) ? " checked" : ""}>`}</td><td class="bl-no bl-c-no">${lab("Line")}${no}</td>
      <td class="bl-c-d">${lab("Description")}<input class="cell" id="bl-d-${x.id}" data-f="description" maxlength="200" autocomplete="off" value="${esc(x.description)}" aria-label="Description, line ${no}"${dis}>
        ${x.in_balance ? `<div class="note">Paid ${shortDate(x.paid_date)}, already in the balance</div>` : ""}${x.payment_removed
          ? `<div class="note">Its payment was removed, so this line is not counted. Link it to a payment or delete it.</div>` : ""}${x.from_payment
          ? `<div class="note bl-frompay" id="bl-fp-${x.id}">No amount on this line: counted at what its payment still has to pay (${money(x.to_pay || 0, x.currency)}).</div>` : ""}${sheetBoxes(x, no)}</td>
      <td class="bl-c-k">${lab("Bank / details")}<input class="cell" id="bl-k-${x.id}" data-f="details" maxlength="200" autocomplete="off" value="${esc(x.details)}" placeholder="Bank / details" aria-label="Bank or details, line ${no}"${dis}></td>
      <td class="num bl-c-a">${lab(`${curHead(x.currency)} budget`)}<input class="cell amt num" id="bl-a-${x.id}" data-f="amount" inputmode="decimal" autocomplete="off" value="${x.amount == null ? "" : esc(plainNum(x.amount, x.currency))}" aria-label="Budget amount, line ${no}"${dis}></td>
      <td class="bl-c-p">${lab("Paid · against budget")}<div class="bl-paid"><b>${x.paid == null ? "—" : plainNum(x.paid, x.currency)}</b><span class="pill ${x.status.tone}">${esc(x.status.text)}</span></div></td>
      <td class="bl-pay bl-c-pay noprint">${lab("Payment · date")}<select class="cell" data-f="payment_id" aria-label="Linked payment, line ${no}"${dis}><option value="">Not linked</option>${d.payments.filter(p => p.currency === x.currency && (!p.line_id || p.line_id === x.id)).map(p =>
        `<option value="${p.id}"${p.id === x.payment_id ? " selected" : ""}>${esc(p.description)} · ${plainNum(p.amount, p.currency)} · ${p.paid_date ? "paid " + shortDate(p.paid_date) : "due " + shortDate(p.due_date)}</option>`).join("")}</select>
        <div class="note">${x.due_date ? fmtDate(x.due_date) : ""}</div></td>
      <td class="noprint bl-c-x"><div class="row tight bl-act"><button type="button" class="ghost small" data-hist-open="budget_lines:${x.id}" data-hist-title="${esc(x.description || `Line ${no}`)}" aria-label="History of line ${no}, ${esc(name)}">${icon("history")}History</button>
        ${ro ? "" : `<button type="button" class="ghost small icon-only" data-del="${x.id}" aria-label="Delete line ${no}, ${esc(name)}" title="Delete line">${icon("trash")}</button>`}</div></td></tr>`;
  };
  // A payment with no line: counted, marked, and changed only once it is added to the budget.
  const noLine = p => `<tr class="bud-noline" data-unlined="${p.payment_id}">
      <td class="noprint bl-c-sel"></td><td class="bl-no bl-c-no">–</td>
      <td class="bl-c-d"><div>${esc(p.description)}${p.unpaid_estimate ? " · EST" : ""} <span class="pill warn">No budget line</span></div>
        <div class="note">${p.done ? `Paid ${esc(shortDate(p.paid_date))}, already in the balance`
          : p.net == null ? "No amount set yet" : `Counted: ${money(p.net, p.currency)} still to pay`}</div>
        <div class="note noprint">Section: ${esc(sectionName(p.section))}${p.gross == null ? "" : ` · Gross ${plainNum(p.gross, p.currency)}`}${p.allowance == null ? "" : ` · Allowance / Insurances ${plainNum(p.allowance, p.currency)}`}. Add it to the budget to change ${p.gross == null && p.allowance == null ? "its section" : "these"}.</div></td>
      <td class="bl-c-k">${p.bank_details ? `${lab("Bank / details")}<div class="note mono">${esc(p.bank_details)}</div>` : ""}</td>
      <td class="num bl-c-a">${lab(`${curHead(p.currency)} budget`)}—</td>
      <td class="bl-c-p">${lab("Paid · against budget")}<div class="bl-paid"><b>${!p.in_paid ? "—" : p.paid_by == null ? "No amount recorded" : plainNum(p.paid_by, p.currency)}</b></div></td>
      <td class="bl-pay bl-c-pay noprint">${p.due_date ? `${lab("Payment · date")}<div class="note">${fmtDate(p.due_date)}</div>` : ""}</td>
      <td class="noprint bl-c-x">${ro ? "" : `<button type="button" class="ghost small" data-add-payment="${p.payment_id}" aria-label="Add ${esc(p.description)} to the budget">Add to budget</button>`}</td></tr>`;
  const table = cur => {
    const list = d.lines.filter(x => x.currency === cur), sums = d.sums[cur] || { budget: 0, paid: 0, diff: 0 };
    const extra = (d.unlined || []).filter(x => x.currency === cur);
    // Paid is set against the budget of the paid lines only, so while a line with an amount is still unpaid the row says that
    // instead of Matched, Under or Over.
    const unpaid = list.filter(x => x.status.code === "not_paid" && (x.amount || 0) > 0).length;
    const n = BUD.shown[cur] ?? BUD_STEP, vis = list.slice(0, n);  // each currency's table pages on its own
    vis.forEach(x => BUD.visible.add(x.id));
    return `<div class="bud-cur"><div class="bud-cur-h">${curTitle(cur)}${cur === "MYR" ? "" : ", not in the shortfall"}</div>
      <div class="tbl-wrap" role="region" aria-label="Budget lines in ${cur === "MYR" ? "ringgit" : esc(cur)}, scrolls" tabindex="0"><table class="bud-tbl">
      <thead><tr><th class="noprint"><span class="sr-only">Select</span></th><th>No.</th><th>Description</th><th>Bank / details</th><th class="num">${curHead(cur)} budget</th><th>Paid · against budget</th><th class="noprint">Payment · date</th><th class="noprint"><span class="sr-only">Actions</span></th></tr></thead><tbody>
      ${vis.map((x, i) => row(x, i)).join("") || (extra.length ? "" : `<tr><td class="noprint"></td><td colspan="7" class="muted">No lines.</td></tr>`)}
      ${extra.map(noLine).join("")}
      <tr class="tot"><td class="noprint"></td><td></td><td>${extra.length ? "TOTAL of the lines" : "TOTAL"}</td><td></td><td class="num">${plainNum(sums.budget, cur)}</td>
      <td><div class="bl-paid"><span>${list.some(x => x.paid != null) ? plainNum(sums.paid, cur) : "—"}</span>${unpaid
        ? `<span class="pill grey">${unpaid} line${unpaid === 1 ? "" : "s"} not paid yet</span>` : list.some(x => x.paid != null) ? diffPill(sums.diff, cur) : ""}</div></td><td class="noprint"></td><td class="noprint"></td></tr>${extra.length
        ? `<tr class="tot bud-still"><td class="noprint"></td><td></td><td colspan="6">Still to pay, with the payments that have no line: ${money(d.totals[cur] || 0, cur)}</td></tr>` : ""}</tbody></table></div>
      ${manyRows({ shown: vis.length, total: list.length > BUD_STEP ? list.length : 0, what: cur === "MYR" ? "lines" : `${esc(cur)} lines`, attr: "data-bud-more", value: cur })}</div>`;
  };
  const tables = shown.map(table).join("");  // first, so the lines shown are known for Select all
  const picked = [...sel].filter(id => BUD.visible.has(id)).length;
  const unlinked = d.lines.filter(x => !x.payment_id && !x.payment_removed).length;
  // A line with no amount counts what its payment still has to pay (review R4): said, naming the lines.
  const fromPay = d.lines.filter(x => x.from_payment);
  const nib = d.not_in_budget;
  return `<section class="card bud-lines" aria-labelledby="bud-lines-h">
      <div class="bud-lines-top noprint"><div><h2 id="bud-lines-h" tabindex="-1">Budget lines</h2><div class="note">${ro ? "The month is filed, so these lines can't change." : "Change any figure, description or detail here; it saves when you leave the box. The payments themselves are not changed."} Section, Gross and Allowance / Insurances are for the Excel: gross and allowance are only shown there and change no total.</div></div>
        ${ro ? "" : `<div class="row tight"><label class="bud-all"><input type="checkbox" id="bud-all"${BUD.visible.size && picked === BUD.visible.size ? " checked" : ""}> Select all</label>
          <button type="button" class="ghost small" id="bud-delsel"${picked ? "" : " disabled"}>Delete selected${picked ? ` (${picked})` : ""}</button>
          ${addCurs.map(cur => `<button type="button" class="btn small" data-add="${esc(cur)}" aria-label="Add a blank line${addCurs.length > 1 ? ` in ${cur === "MYR" ? "ringgit" : esc(cur)}` : ""}">${icon("plus")}Add line${addCurs.length > 1 ? ` (${curHead(cur)})` : ""}</button>`).join("")}</div>`}</div>
      ${unlinked ? `<div class="bud-unlinked noprint">${unlinked} line${unlinked === 1 ? " is" : "s are"} not linked to a payment, so ${unlinked === 1 ? "it shows Not paid yet and counts" : "they show Not paid yet and count"} in full in Still to pay.${ro ? "" : " Link them in the Payment column or delete the ones you do not need."}</div>` : ""}
      ${fromPay.length ? `<div class="bud-unlinked bud-frompay noprint" id="bud-frompay">${fromPay.length === 1 ? "1 line has" : `${fromPay.length} lines have`} no amount, so ${fromPay.length === 1 ? "it is" : "they are"} counted at what ${fromPay.length === 1 ? "its payment" : "their payments"} still ${fromPay.length === 1 ? "has" : "have"} to pay: ${esc(fromPay.map(x => x.description || "a line with no description").join(", "))}.${ro ? "" : " Type an amount to budget a line yourself."}</div>` : ""}
      ${d.typed_and_unlined ? `<div class="bud-unlinked bud-counted noprint">Payments with no budget line are counted. If a typed line already covers one, link them or reduce the typed line.</div>` : ""}
      ${(d.double_counts || []).map(x => { const line = x.line_description || "New line";
        return `<div class="bud-unlinked bud-twice noprint">${icon("alert")}<span>Likely counted twice (${esc(x.why)}): the line “${esc(line)}” (${money(x.line_amount, x.currency)}) and the payment “${esc(x.payment_description)}” (${money(x.payment_amount, x.currency)}), which has no line.</span>
        ${ro ? "" : `<button type="button" class="ghost small" data-bud-link="${x.line_id}:${x.payment_id}" aria-label="Link the payment ${esc(x.payment_description)} to the line ${esc(line)}">Link to line</button>`}</div>`; }).join("")}
      ${budgetPhone()}
      ${tables}
      <div class="bud-foot noprint">${icon("printer")}<span>Print budget puts these tables in light colours, without the sidebar, the buttons and the Payment picker. The paid figures and status are not printed; each line's due date is.</span></div>
      ${ro ? "" : `<div class="bud-delete noprint"><button type="button" class="ghost small danger" id="bud-delbudget">${icon("trash")}Delete budget</button>
        <span class="note">Removes the lines, the balance and the fund requisition, so the budget can be set up again. The payments are not changed.</span></div>`}
    </section>
    <section class="card noprint bud-nib" aria-labelledby="bud-nib-h"><div class="bud-sec-h">${icon("alert")}<h2 id="bud-nib-h">Payments not in the budget</h2></div>
      ${nib.length ? `<div class="note">This month's payments with no budget line, paid or still to pay. They are counted, and each shows in its table above.</div><div class="tbl-wrap"><table><thead><tr><th>Description</th><th class="num">Amount</th><th>Paid on</th><th><span class="sr-only">Action</span></th></tr></thead><tbody>
        ${nib.map(p => `<tr><td>${esc(p.description)}</td><td class="num">${money(p.amount, p.currency)}</td><td>${p.paid_date ? fmtDate(p.paid_date) : "Not paid yet"}</td>
        <td class="num">${ro ? "" : `<button type="button" class="ghost small" data-add-payment="${p.id}" aria-label="Add ${esc(p.description)} to the budget">Add to budget</button>`}</td></tr>`).join("")}</tbody></table></div>`
        : `<div class="note">Every payment for this month is on a line.</div>`}</section>
    ${(() => { const ch = budgetChart(d); return ch ? `<section class="card noprint bud-chart" aria-labelledby="bud-chart-h"><div class="bud-sec-h">${icon("chart")}<h2 id="bud-chart-h">Budget against paid</h2></div>${ch}</section>` : ""; })()}`;
}

// No stored budget: what is still to pay after the balance date, worked out from the payments, one table per currency. Read only.
function budgetWorked(d) {
  const byCur = {};
  for (const p of d.to_pay) (byCur[p.currency] ||= []).push(p);
  // due is what the row is budgeted at (an estimate the bank lines linked so far fall short of until the amount is
  // confirmed; what the lines add up to when a note accepts the difference), so due less to_pay was paid by the date.
  const note = p => {
    const full = p.due;
    if (full != null && full - p.to_pay > 0.005) return p.estimate != null
      ? `<div class="note">${money(full - p.to_pay, p.currency)} of the ${plainNum(full, p.currency)} estimated was paid by ${shortDate(d.as_at)}; the rest is budgeted until you confirm the amount in the payment</div>`
      : `<div class="note">${money(full - p.to_pay, p.currency)} of ${plainNum(full, p.currency)} paid by ${shortDate(d.as_at)}; the rest is budgeted</div>`;
    return p.paid_date > d.as_at ? `<div class="note">Paid ${shortDate(p.paid_date)}, after the balance date</div>` : "";
  };
  const tables = Object.entries(byCur).map(([cur, list]) => `<div class="bud-cur"><div class="bud-cur-h">${curTitle(cur)}${cur === "MYR" ? "" : " · not in the shortfall"}</div>
      <div class="tbl-wrap"><table><thead><tr><th>No.</th><th>Description (EST)</th><th class="num">${curHead(cur)}</th><th>Payment on</th></tr></thead><tbody>
      ${list.map((p, i) => `<tr><td>${i + 1}</td><td>${esc(p.description)}${p.amount_is_estimate || p.estimate != null ? " · EST" : ""}${note(p)}${p.bank_details ? `<div class="note mono">${esc(p.bank_details)}</div>` : ""}</td><td class="num">${plainNum(p.to_pay, cur)}</td><td>${fmtDate(p.due_date)}</td></tr>`).join("")}
      <tr class="tot"><td></td><td>TOTAL</td><td class="num">${plainNum(d.totals[cur], cur)}</td><td></td></tr></tbody></table></div></div>`).join("");
  return `<section class="card bud-lines" aria-labelledby="bud-lines-h"><div class="bud-lines-top noprint"><div><h2 id="bud-lines-h" tabindex="-1">Still to pay after ${esc(shortDate(d.as_at))}</h2>
      <div class="note">Read only. Change amounts in the Payments register; EST marks amounts not confirmed yet.</div></div></div>
    ${tables ? budgetPhone() + tables : `<div class="list-empty">${emptyState({ glyph: "check", tone: "ok", compact: true, title: d.paid.length ? `Nothing left to pay after ${fmtDate(d.as_at)}.` : "No payments planned." })}</div>`}</section>`;
}

// Already paid (in the balance): what was actually paid by the date, on the lines and on the payments with no line, folded
// away on a button. A part paid one says so; one paid with no amount recorded says that, and no figure is made up for it.
function budgetPaidList(d) {
  const list = budgetRows(d).filter(x => x.in_paid);
  const when = x => x.done ? x.paid_date : "9999";  // part paid ones after the done ones
  list.sort((a, b) => when(a) < when(b) ? -1 : 1);
  const totals = Object.entries(d.already_paid || {});
  const open = BUD.paidOpen;
  return `<section class="card bud-paid"><button type="button" class="bud-paid-btn" id="bud-paid-btn" data-bud-paid="1" aria-expanded="${open}">${icon("check")}<span>Already paid (in the balance)</span>
      <span class="muted">${totals.map(([c, s]) => money(s.total, c)).join(" · ") || money(0)}</span><span class="chev${open ? " on" : ""}">${icon("chevronRight")}</span></button>
    ${open ? `<div class="bud-paid-list">${list.map(x => `<div><span>${esc(x.description)} <span class="muted">· ${x.done ? esc(shortDate(x.paid_date)) : "part paid"}${d.stored && x.kind === "payment" ? " · no budget line" : ""}</span></span><b>${x.paid_by == null ? "No amount recorded" : money(x.paid_by, x.currency)}</b></div>`).join("")
      || `<div class="muted">Nothing paid on or before ${esc(shortDate(d.as_at))}.</div>`}</div>` : ""}</section>`;
}

// The print preview: the budget, or the fund request (only while there is a shortfall to request). Printing always uses light
// colours and leaves out the menu, the top bar, the buttons and this note.
function budgetPrint(d, kind) {
  const f = budgetFigures(d), b = budgetBank(d), eff = d.as_at, fund = kind === "fund" && f.short;
  const label = f.noBal ? "Funds to request" : f.short ? "Shortfall = fund requisition needed" : "Covered, left over";
  const value = f.other ? `not worked out: the balance is for ${shortDate(d.saved_as_at)}; open the budget as at that date to see funds to request`
    : f.noBal ? "not worked out, bank balance not entered" : f.short ? money(f.funds) : money(f.left);
  // The budget print lists every line at its budget (as Budget.dc.html prints it), then the payments with no line at what
  // they are budgeted at; the fund request lists only what is still to pay, at what is left of it, so its total is the Still
  // to pay figure above it.
  const stillToPay = fund || !d.stored;
  const noLine = (d.stored && d.unlined) || [];
  const noLineName = p => `${p.description}${p.unpaid_estimate ? " (EST)" : ""} (no budget line)`;
  const lineName = x => `${x.description}${x.from_payment ? " (no budget amount: its payment's amount still to pay is counted)" : ""}`;
  const picked = cur => d.stored && !fund ? [...d.lines.filter(x => x.currency === cur && !x.payment_removed).map(x => [lineName(x), x.details || "", x.from_payment ? x.to_pay || 0 : x.amount || 0, x.due_date]),
      ...noLine.filter(p => p.currency === cur).map(p => [noLineName(p), p.bank_details || "", p.budgeted, p.due_date])]
    : d.stored ? [...d.lines.filter(x => x.currency === cur && !x.in_balance && x.to_pay > 0).map(x => [lineName(x), x.details || "", x.to_pay, x.due_date]),
      ...noLine.filter(p => p.currency === cur && !p.done && p.net > 0).map(p => [noLineName(p), p.bank_details || "", p.net, p.due_date])]
    : d.to_pay.filter(p => p.currency === cur).map(p => [p.description + (p.amount_is_estimate || p.estimate != null ? " (EST)" : ""), p.bank_details || "", p.to_pay || 0, p.due_date]);
  const lines = cur => picked(cur).map((r, i) => [i + 1, ...r]);
  // The fund request asks for the figure the Fund requisition card uses (the person's own, else the suggestion with its
  // buffer), and says which, beside the exact shortfall.
  // A figure saved since the page was last read (d.taken) makes the one in hand old: none is printed then.
  const old = fund && !!d.taken;
  const r = (fund && !old && d.requisition) || {};
  const asked = r.used == null ? "" : `<span>Fund requisition: <b>${money(r.used)}</b>${r.typed == null && r.buffer_pct
    ? ` (shortfall plus ${esc(String(r.buffer_pct))}% of still to pay as buffer)` : ""}</span>`;
  const curs = [...new Set(["MYR", ...(d.stored ? [...d.lines.filter(x => !x.payment_removed), ...noLine] : d.to_pay).map(x => x.currency)])].filter(c => c === "MYR" || !fund);
  const tables = curs.map(cur => {
    const rows = lines(cur);
    if (!rows.length && cur !== "MYR") return "";
    const tot = stillToPay ? (d.totals[cur] || 0) : rows.reduce((a, r) => a + (r[3] || 0), 0);
    return `<div class="sheet-t"><div class="sheet-th">${curTitle(cur)}${cur === "MYR" ? "" : ", not in the shortfall"}</div><table>
      <thead><tr><th>No.</th><th>Description</th><th>Details</th><th class="num">${curHead(cur)} ${stillToPay ? "still to pay" : "budget"}</th><th>Due date</th></tr></thead><tbody>
      ${rows.map(r => `<tr><td>${r[0]}</td><td>${esc(r[1])}</td><td>${esc(r[2])}</td><td class="num">${r[3] == null ? "No amount set" : plainNum(r[3], cur)}</td><td>${r[4] ? esc(shortDate(r[4])) : "—"}</td></tr>`).join("")}
      <tr class="tot"><td></td><td>TOTAL</td><td></td><td class="num">${plainNum(tot, cur)}</td><td></td></tr></tbody></table></div>`;
  }).join("");
  return `<div class="bud-preview">
    <div class="bud-preview-top noprint"><div><span class="eyebrow">Print preview</span><h1 id="bud-print-h" tabindex="-1">${fund ? "Print fund request" : "Print budget"}</h1></div>
      <div class="row tight"><button type="button" class="ghost" id="bud-print-back">Back to budget</button><button type="button" class="btn" id="bud-print-go">${icon("printer")}Print</button></div></div>
    <p class="note noprint">Printing always uses light colours. The menu, the top bar, the buttons and this note are left out, and the Payment picker, the paid figures, the status and the row buttons are not printed. Each line's due date is.</p>
    ${old ? `<p class="note noprint">The fund requisition is left off: a figure was saved but the budget couldn't be read again. Reload the page, then print.</p>` : ""}
    <div class="sheet">
      <div class="sheet-head"><div><div class="sheet-co">${b.line}</div><div class="sheet-title">${fund ? "Fund request" : "Budget"} for ${esc(d.label)}</div></div><div class="sheet-at">As at ${esc(fmtDate(eff))}</div></div>
      <div class="sheet-figs"><span>Bank balance${b.label ? ` (${esc(b.label)})` : ""}: <b>${f.other ? `not entered for ${esc(shortDate(eff))}` : f.balance == null ? "not entered" : money(f.balance)}</b></span>
        <span>Still to pay: <b>${money(f.toPay)}</b></span><span>${label}: <b>${esc(value)}</b></span>${asked}</div>
      ${tables}
      <div class="sheet-foot">Prepared ${esc(fmtDate(d.today))}. Figures as at ${esc(fmtDate(eff))}.</div>
    </div></div>`;
}
