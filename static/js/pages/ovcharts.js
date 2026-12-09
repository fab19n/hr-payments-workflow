"use strict";
/* ---------------- Overview › Accounting: the two charts ---------------- */
// The cash position (the book balance of the bank at each month end) and income and expenses by month, under the Accounting
// cards, from /api/overview/charts (hrp/bookcharts.py), which reads the figures the Balance sheet and the Profit and loss show.
// The period is the financial year that holds the month on show, up to the latest data, and each chart says it. A pair of
// charts per company that has books: companies are never added together (their years and currencies need not agree). A
// month with no figure is never drawn as nothing: it is marked and said in words below its chart. Each month is a column
// that shows its figures on hover and on keyboard focus (arrows move along, Escape hides them), and each chart has its
// figures as a table, closed until asked for. A chart wider than its card scrolls, opening at its latest month. Read-only.
// pages/overview.js reads and places them, and says what is shown when there is nothing to draw.
const chRm = n => n == null ? "—" : `${n < 0 ? "-" : ""}RM ${rmPlain(Math.abs(n))}`;  // with sen, for a month's figures
const chWhole = sen => money0(sen / 100);  // whole ringgit, for a chart's one-line summary, as the Overview's cards have it
const chShort = n => {
  const v = Math.abs(n) / 100, s = n < 0 ? "-" : "";
  const cut = (x, unit) => s + (Math.round(x * 100) / 100).toLocaleString("en-MY") + unit;
  return v >= 1e6 ? cut(v / 1e6, "m") : v >= 1e3 ? cut(v / 1e3, "k") : cut(v, "");
};
const chDrawn = p => p.state === "ok" || p.state === "incomplete";
const chMonth = m => `${m.label}${m.part ? ` (${m.part})` : ""}`;

// A scale that always holds 0: round steps, and where a value sits as a percentage down from the top.
function chScale(values) {
  let lo = Math.min(0, ...values), hi = Math.max(0, ...values);
  if (lo === hi) hi = 100000;
  const raw = (hi - lo) / 4, pow = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(k => k * pow).find(s => s >= raw);
  lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
  const ticks = [];
  for (let i = 0; i <= Math.round((hi - lo) / step); i++) ticks.push(lo + i * step);
  return { ticks, pos: v => Math.round((hi - v) / (hi - lo) * 10000) / 100 };
}

// The frame both charts share: the amounts at the side, the grid, one focusable column per month and the months below.
function chPlot(label, months, scale, columns, line = "") {
  const n = months.length;
  const col = (c, i) => `<button type="button" class="ch-col" data-ch-col="${i}" tabindex="${i ? -1 : 0}" aria-label="${esc(`${c.tip[0]}. ${c.tip.slice(1).join(". ")}`)}">${c.marks}<span class="ch-tip" aria-hidden="true"><b>${esc(c.tip[0])}</b>${c.tip.slice(1).map(t => `<span>${esc(t)}</span>`).join("")}</span></button>`;
  const name = (m, i) => `<div><b>${esc(m.label.slice(0, 3))}</b>${i === 0 || m.month.endsWith("-01") ? `<span>${esc(m.month.slice(0, 4))}</span>` : ""}${m.part ? `<span>${esc(m.part)}</span>` : ""}</div>`;
  return `<div class="ch-plot" style="--n:${n}"><div class="ch-y" aria-hidden="true">${scale.ticks.map(t => `<span style="top:${scale.pos(t)}%">${esc(chShort(t))}</span>`).join("")}</div>
    <div class="ch-scroll" data-ch-n="${n}"><div class="ch-inner"><div class="ch-area">${scale.ticks.map(t => `<div class="ch-grid${t === 0 ? " zero" : ""}" style="top:${scale.pos(t)}%" aria-hidden="true"></div>`).join("")}${line}
      <div class="ch-cols" role="group" aria-label="${esc(label)}. Left and right arrows move between months.">${columns.map(col).join("")}</div></div>
    <div class="ch-x" aria-hidden="true">${months.map(name).join("")}</div></div></div></div>`;
}

// The months with no figure, or a figure that may be short, each reason said once with its months.
function chGaps(months, items) {
  const by = new Map();
  items.forEach((p, i) => {
    if (p.state === "ok") return;
    const k = `${p.state === "incomplete" ? "May be incomplete" : "Not drawn"}: ${bkDates(p.why || "")}`;
    by.set(k, [...(by.get(k) || []), months[i].label]);
  });
  return by.size ? `<ul class="ch-gaps">${[...by].map(([why, ms]) => `<li>${esc(ms.join(", "))}. ${esc(why)}</li>`).join("")}</ul>` : "";
}

const chNote = p => p.state === "ok" ? "" : p.state === "incomplete" ? `May be incomplete. ${bkDates(p.why)}` : bkDates(p.why || "");
const chData = (key, title, head, rows, foot = "") => `<details class="ch-data" data-ch-data="${key}"${OV.chOpen[key] ? " open" : ""}><summary>Figures as a table</summary>
  <div class="tbl-wrap" tabindex="0"><table><caption class="sr-only">${esc(title)}</caption><thead><tr>${head}</tr></thead><tbody>${rows}</tbody>${foot}</table></div></details>`;

/* ---------- narrow cards ---------- */
// Where a month's figures sit, in px from its column's left edge: centred on it, kept inside what the chart shows.
const chTipLeft = (colX, colW, tipW, boxX, boxW) => Math.max(boxX, Math.min(colX + colW / 2 - tipW / 2, boxX + boxW - tipW)) - colX;
function chPlaceTip(col) {
  const tip = col?.querySelector?.(".ch-tip"), box = col?.closest?.(".ch-scroll");
  if (!box || !tip?.offsetWidth) return;
  const c = col.getBoundingClientRect(), b = box.getBoundingClientRect();
  tip.style.left = `${chTipLeft(c.left, c.width, tip.getBoundingClientRect().width, b.left, b.width)}px`;
}
// A chart too wide for its card is scrolled to its end, where the latest month is.
function chShowLatest(root) {
  for (const box of root?.querySelectorAll?.(".ch-scroll") || []) box.scrollLeft = Math.max(0, box.scrollWidth - box.clientWidth);
}

/* ---------- a chart's card ---------- */
// "1 Apr 2026 to 17 Nov 2026, financial year from April": the period each chart says.
const chPeriod = c => `${fmtDate(c.from)} to ${fmtDate(c.upto)}, financial year from ${monthName(c.from.slice(0, 7)).split(" ")[0]}${c.fy_set ? "" : " (not set in Setup)"}`;
// id: cash or ie. first: the first card on the page, whose link takes the focus after Try again.
function chCard(c, id, { title, glyph, many, first, source, tab, where, body }) {
  const key = `ch-${id}-${c.entity_id}`;
  const href = ovHref("books", c.entity_id, { tab, from: c.from, to: c.upto });
  return `<article class="ov-card ch-card" aria-labelledby="ov-h-${key}"><div class="ov-hd"><span class="ov-tile" aria-hidden="true">${icon(glyph)}</span><h3 id="ov-h-${key}" tabindex="-1">${title}${many ? `<span class="sr-only">, ${esc(c.code)}</span>` : ""}</h3>${many ? `<span class="ov-chip" aria-hidden="true">${esc(c.code)}</span>` : ""}${ovAbout("charts", source, many ? `${title}, ${c.code}` : title)}</div>
    ${body}${href ? `<a class="ov-foot" id="${first ? "ov-link-charts" : `ov-link-${key}`}" href="${esc(href)}">Open Books<span class="sr-only">${esc(where)}${many ? `, ${esc(c.code)}` : ""}</span> <span aria-hidden="true">›</span></a>` : ""}</article>`;
}

/* ---------- the cash position ---------- */
// What can be drawn: the total of the bank accounts when the server gave one (then it is the only choice), else each account.
function chCashChoices(cash) {
  const label = a => a.labels.length ? a.labels.join(", ") : a.code;
  if (cash.total) return [{ key: "total", points: cash.total, label: `All ${cash.accounts.length} bank accounts together` }];
  return cash.accounts.map(a => ({ key: a.code, points: a.points, label: label(a) }));
}

function chCashHtml(c, opts) {
  const cash = c.cash, M = c.months;
  const card = body => chCard(c, "cash", { ...opts, title: "Cash position", glyph: "ovBank", tab: "bs", where: ", Accounting, Books, Balance sheet",
    source: "The book balance of the bank at each month end, as the Balance sheet shows it. It is not the bank statement's balance.", body });
  const noCode = cash.no_code.length ? `<p class="ov-fine">No G/L code is set for ${esc(cash.no_code.join(", "))}, so ${cash.no_code.length === 1 ? "its balance is" : "their balances are"} not shown here. Set it in Setup › Bank accounts.</p>` : "";
  const choices = chCashChoices(cash);
  if (!choices.length) return card(`<p class="ch-period">${esc(chPeriod(c))}</p>${noCode || `<p class="ov-lbl">No bank account is set up for this company, so there is no balance to show. Add it in Setup › Bank accounts, with its G/L code.</p>`}`);
  const now = choices.find(x => x.key === OV.chAcct[c.entity_id]) || choices[0];
  const P = now.points, drawn = P.map((p, i) => ({ ...p, i })).filter(chDrawn);
  const pick = choices.length > 1 ? `<label class="field ch-pick"><span>Bank account</span><select id="ch-acct-${c.entity_id}" data-ch-acct="${c.entity_id}">${choices.map(x => `<option value="${esc(x.key)}"${x.key === now.key ? " selected" : ""}>${esc(x.label)}</option>`).join("")}</select></label>` : "";
  const fx = cash.foreign.find(f => f.code === now.key);  // said only while that account is the one drawn
  const foreign = fx ? `<p class="ov-fine">${esc(now.label)} is a ${esc(fx.currency)} account: the figure here is its balance as the books keep it, not the bank's own currency balance.</p>` : "";
  const words = sen => sen < 0 ? `${chWhole(-sen)} overdrawn` : chWhole(sen);
  let plot = "", summary = "No month end has a balance that can be drawn.";
  if (drawn.length) {
    const scale = chScale(drawn.map(p => p.sen));
    const last = drawn[drawn.length - 1], low = drawn.reduce((a, b) => b.sen < a.sen ? b : a);
    summary = `${words(last.sen)} at ${fmtDate(last.as_at)}${last.state === "incomplete" ? " (may be incomplete)" : ""}${low.sen < last.sen ? ` · lowest ${words(low.sen)} in ${M[low.i].label}` : ""}`;
    const line = P.slice(1).map((p, i) => chDrawn(P[i]) && chDrawn(p)
      ? `<line x1="${i + .5}" y1="${scale.pos(P[i].sen)}" x2="${i + 1.5}" y2="${scale.pos(p.sen)}" vector-effect="non-scaling-stroke"${P[i].state === "incomplete" || p.state === "incomplete" ? ' class="half"' : ""}/>` : "").join("");
    const cols = P.map((p, i) => ({
      marks: chDrawn(p) ? `<span class="ch-dot${p.sen < 0 ? " below" : ""}${p.state === "incomplete" ? " half" : ""}" style="top:${scale.pos(p.sen)}%" aria-hidden="true"></span>`
        : `<span class="ch-none" style="top:${scale.pos(0)}%" aria-hidden="true">?</span>`,
      tip: [chMonth(M[i]), ...(chDrawn(p) ? [`${p.sen < 0 ? `${chRm(-p.sen)} overdrawn` : chRm(p.sen)} at ${fmtDate(p.as_at)}`] : []), ...(chNote(p) ? [chNote(p)] : [])],
    }));
    plot = chPlot("Bank balance at each month end", M, scale, cols, `<svg class="ch-line" viewBox="0 0 ${P.length} 100" preserveAspectRatio="none" aria-hidden="true">${line}</svg>`);
  }
  const rows = P.map((p, i) => `<tr><th scope="row">${esc(chMonth(M[i]))}</th><td>${esc(fmtDate(p.as_at))}</td><td class="num">${fsAmt(p.sen)}</td><td>${esc(chNote(p))}</td></tr>`).join("");
  return card(`<p class="ch-period">${esc(chPeriod(c))}</p>${pick || `<div class="ch-legend"><span><i class="ch-key dot" aria-hidden="true"></i>${esc(now.label)}</span></div>`}
    <p class="ch-sum">${esc(summary)}</p>${plot}${chGaps(M, P)}${noCode}${cash.total_why ? `<p class="ov-fine">${esc(cash.total_why)}</p>` : ""}${foreign}
    ${chData(`cash-${c.entity_id}`, `Bank balance at each month end, ${now.label}, ${c.code}`, `<th scope="col">Month</th><th scope="col">As at</th><th scope="col" class="num">Balance (RM)</th><th scope="col">Note</th>`, rows)}`);
}

/* ---------- income and expenses ---------- */
const chNetWords = (n, fmt = chRm) => n == null ? "net can't be worked out" : n < 0 ? `net loss ${fmt(-n)}` : `net profit ${fmt(n)}`;

function chIeHtml(c, opts) {
  const M = c.months, T = c.totals, drawn = M.filter(chDrawn);
  const card = body => chCard(c, "ie", { ...opts, title: "Income and expenses", glyph: "ovChart", tab: "pl", where: ", Accounting, Books, Profit and loss",
    source: "Income is sales and other income; expenses are cost of sales, expenses and taxation, as the Profit and loss shows them. Income less expenses is its net profit or loss after tax.", body });
  const short = M.some(m => m.state !== "ok");
  const check = c.reconciles === false ? `<span class="ov-stale">Doesn't reconcile to the trial balance: see the Profit and loss in Books.</span>` : "";
  if (!c.moved) return card(`<p class="ch-period">${esc(chPeriod(c))}</p><p class="ov-lbl">${short ? "No income or expense can be drawn for these dates." : "No income or expense account moved in these dates, so there is nothing to draw."}</p>${check}${chGaps(M, M)}`);
  const amount = n => n == null ? "can't be worked out" : n < 0 ? `-${chWhole(-n)}` : chWhole(n);
  const summary = !drawn.length ? "No month has figures that can be drawn."
    : `Income ${amount(T.income_sen)} · expenses ${amount(T.expense_sen)} · ${chNetWords(T.net_sen, chWhole)}${short ? " (months are missing or may be incomplete)" : ""}`;
  let plot = "";
  const below = drawn.some(m => m.income_sen < 0 || m.expense_sen < 0);
  if (drawn.length) {
    const scale = chScale(drawn.flatMap(m => [m.income_sen, m.expense_sen]));
    const zero = scale.pos(0);
    const bar = (v, cls, half) => v === 0 ? "" : `<span class="ch-bar ${cls}${v < 0 ? " below" : ""}${half ? " half" : ""}" style="top:${v > 0 ? scale.pos(v) : zero}%;height:${Math.round(Math.abs(scale.pos(v) - zero) * 100) / 100}%" aria-hidden="true"></span>`;
    const cols = M.map(m => ({
      marks: chDrawn(m) ? bar(m.income_sen, "one", m.state === "incomplete") + bar(m.expense_sen, "two", m.state === "incomplete")
        : `<span class="ch-none" style="top:${zero}%" aria-hidden="true">?</span>`,
      tip: [chMonth(m), ...(chDrawn(m) ? [`Income ${chRm(m.income_sen)}`, `Expenses ${chRm(m.expense_sen)}`, chNetWords(m.net_sen).replace(/^n/, "N")] : []), ...(chNote(m) ? [chNote(m)] : [])],
    }));
    plot = chPlot("Income and expenses of each month", M, scale, cols);
  }
  const rows = M.map(m => `<tr><th scope="row">${esc(chMonth(m))}</th><td class="num">${fsAmt(m.income_sen)}</td><td class="num">${fsAmt(m.expense_sen)}</td><td class="num">${fsAmt(m.net_sen)}</td><td>${esc(chNote(m))}</td></tr>`).join("");
  const foot = `<tfoot><tr><th scope="row">The period</th><td class="num">${fsAmt(T.income_sen)}</td><td class="num">${fsAmt(T.expense_sen)}</td><td class="num">${fsAmt(T.net_sen)}</td><td></td></tr></tfoot>`;
  return card(`<p class="ch-period">${esc(chPeriod(c))}</p>
    <div class="ch-legend"><span><i class="ch-key" aria-hidden="true"></i>Income (left bar, solid)</span><span><i class="ch-key two" aria-hidden="true"></i>Expenses (right bar, striped)</span></div>
    <p class="ch-sum">${esc(summary)}</p>${check}${plot}
    ${below ? `<p class="ov-fine">A bar below the 0 line is a month whose income or expenses came to less than nothing, as when a journal moves an amount out to another account or a credit note takes back more than was billed.</p>` : ""}${chGaps(M, M)}
    ${chData(`ie-${c.entity_id}`, `Income, expenses and net of each month, ${c.code} (negative figures in brackets)`, `<th scope="col">Month</th><th scope="col" class="num">Income (RM)</th><th scope="col" class="num">Expenses (RM)</th><th scope="col" class="num">Net (RM)</th><th scope="col">Note</th>`, rows, foot)}`);
}

/* ---------- the charts of the companies in view ---------- */
function ovCharts(d) {
  const many = d.companies.length > 1, drawn = d.companies.filter(c => !c.empty), rest = d.companies.filter(c => c.empty);
  const cards = drawn.map((c, i) => chCashHtml(c, { many, first: !i }) + chIeHtml(c, { many })).join("");
  const none = rest.length ? `<p class="ov-fine ch-rest">No charts for ${rest.map(c => `${esc(c.code)}: ${esc(c.empty)}`).join("; ")}.</p>` : "";
  return `<div class="ch-wrap"><div class="ch-pair">${cards}</div>${none}</div>`;
}

/* ---------- the charts' own listeners ---------- */
document.addEventListener("change", ev => {
  const eid = ev.target?.dataset?.chAcct;
  if (state.view !== "overview" || !eid) return;
  OV.chAcct[eid] = ev.target.value;
  ovPlace("charts"); $(`#ch-acct-${eid}`)?.focus?.({ preventScroll: true });
});
document.addEventListener("keydown", ev => {
  const t = ev.target;
  if (state.view !== "overview" || t?.dataset?.chCol === undefined) return;
  if (ev.key === "Escape") return t.classList.add("hush");
  const all = [...(t.parentNode?.querySelectorAll?.("[data-ch-col]") || [])], i = all.indexOf(t);
  const to = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: all.length - 1 }[ev.key];
  if (to === undefined || !all[to]) return;
  ev.preventDefault();
  t.tabIndex = -1; all[to].tabIndex = 0; all[to].focus();
});
// A figure hidden with Escape shows again the next time its month is pointed at or focused.
for (const type of ["focusout", "pointerout"]) document.addEventListener(type, ev => ev.target?.closest?.("[data-ch-col]")?.classList.remove("hush"));
// A month's figures are placed as they show, and again when the chart scrolls under them.
for (const type of ["focusin", "pointerover"]) document.addEventListener(type, ev => chPlaceTip(ev.target?.closest?.("[data-ch-col]")));
document.addEventListener("scroll", ev => {
  if (ev.target?.classList?.contains("ch-scroll")) ev.target.querySelectorAll(".ch-col:focus-visible, .ch-col:hover").forEach(chPlaceTip);
}, true);
// A table left open stays open when the charts are drawn again (another bank account, another month).
document.addEventListener("toggle", ev => {
  const k = ev.target?.dataset?.chData;
  if (k) OV.chOpen[k] = ev.target.open;
}, true);
