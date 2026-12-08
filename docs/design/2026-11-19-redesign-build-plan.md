# HR Payments: building the redesign (plan of 19 November 2026)

This plan replaces `review/2026-11-14-redesign-build-plan.md`. That plan covered 52 boards in slices 0 to 7. The
design has since grown to the approved HR, Payments and Accounting scope, so the slices are re-cut here.

---

## 1. What this plan builds, and from what

**The design.** The redesign is finished as a Design canvas: **92 boards**, published as **version 79** at
https://claude.ai/artifact/FifhhSp76WmpJXqEpCeBJ9 (private to the owner). Every board and the layout
(`canvas.json`) are copied into this repository under `design/canvas/`; start with `design/README.md`. None of it is
in the app yet.

**Words used in this plan.**
- A **board** is one design file (`Name.dc.html`). Each board draws one page or part, in several **states** (empty,
  loading, an error, a filled form, and so on).
- A **slice** is one piece of the build, made on its own branch, reviewed and merged before the next depends on it.
- A **route** is an address the server answers (the `@app.get` / `@app.post` lines in `hrp/app.py`, 128 today).
- A **migration** is a numbered update to the records file that runs once (`MIGRATIONS` in `hrp/db.py`, at update 38
  today).
- An **address** is the part of the page link after `#`, for example `#/AISB/2026-10/payments/register`.

**Sources.**
- The approved scope, `docs/2026-11-16-hr-payments-accounting-scope.md`: section 1 (the Decided table, with the rows
  added 17 to 19 November), section 2 (menu and placements) and section 10 (order, screens, out of scope).
- The gap review, `docs/design/2026-11-17-redesign-scope-gaps.md`: sections 2 to 4, 6 and 7.
- The final design sweep, `docs/design/2026-11-19-design-sweep-k.md` (28 decisions, the owner's answers of 19 November,
  what is still open) and the leftovers list `design/notes/design-leftovers.md`.
- The app as it is: `static/app.js` (the `VIEWS` menu list and the `view…` page functions), the modules in `hrp/`, the
  local test files in `tests/` (gitignored, they hold real data) and the committed made-up-data suite in
  `synthetic_tests/` (38 test files).

**What it builds, in the owner's order.**
1. **The redesign build** (slices 0 to 10): the new five-area shell, every existing page moved to its new place and
   restyled, the stage 1 app fixes drawn on the boards, and the new features the owner kept.
2. **HR step 1** (slices 11 to 14): approvals and To pay, staff records, leave, claims and advances.
3. **Payroll** (slice 15): payroll run in the app, its outputs, the parallel run and the switch-over.
4. **Users and access** (slice 16): sign-in and access rights, with hosting. It is built when the owner decides
   hosting (section 7, decision 5), whenever that falls.

Stage 2 (books kept in hr-payments) comes after payroll, with its own design. It does not wait for slice 16 or for
the hosting decision.

**What is deferred.**
- **Phone design** (owner, 18 November). The five phone boards are not built and the fifth phone screen
  (MobileApprovalPhoto) was never drawn. Today's phone behaviour stays: the app's narrow-screen layout in `app.css`.
  See the ground rules for new pages.
- **Stage 2 pages.** Book a statement line (BankBookLine), and real Sales, Purchases, Journals and Period close pages.
  This plan builds only their placeholders.
- **Stage 2 states on boards built now.** Some boards built in this plan also draw what a Kept here company sees once
  it posts its own vouchers (a payment voucher "posted here", a journal voucher on a claim, and so on). Those states
  wait for stage 2. Each slice lists them under "Waits for stage 2", with what the app shows in their place.
- **Out of scope** as the scope says: attendance, recruitment, performance reviews, staff self-service, director
  logins before slice 16, benefits-in-kind valuation, foreign worker levy, sending files to government portals, and
  writing anything back to SQL Account.

---

## 2. Ground rules

Kept from the old plan:
- **Same server, new face.** Each slice rebuilds screens in `static/` (`app.js`, `app.css`, `index.html`). The routes
  and `hrp/` modules stay as they are, except where a slice lists server work.
- **Nothing breaks between slices.** Pages not rebuilt yet keep working inside the new shell, at their new menu place.
  Every slice leaves month-end work possible.
- **Real data stays out.** Every check runs on a temporary copy: `HRP_DATA_DIR` is set to a temp folder before `hrp`
  is imported. Nothing reads or writes `C:\HR-Records`. `tests/` and `samples/` stay local (they are gitignored
  because they hold real data); test failures are reported by line number and error type only.
- **Offline first.** The app works with no internet. The fonts are bundled in `static/fonts/` (decision 1 in section 7).

New:
- **Company differences are settings.** Nothing is fixed to AISB or any company code. Payroll, approvers, leave
  policy, public holidays, claim types and statutory accounts are per-company settings; the owner's main company is
  simply the first to use them. A grep for company codes in `hrp/` and `static/` is part of every review. One exception: `rules.CHECKLIST` (keyed
  "AISB" and "AI", `hrp/rules.py`) is the documented fallback for records from before update 21 and for tests. It stays
  a fallback only: no new code may read it.
- **The canvas is the spec; its sample data is not real data.** Build to the boards' layout, wording and states. Never
  copy the boards' names, figures or codes into the app, seed files or commits. Test data is made up, and every new
  person name is checked against the app's git history first (the "Soon" rule).
- **Phone is deferred.** No phone layouts are built. Today's narrow-screen behaviour (the `@media` rules in `app.css`
  at 860, 700, 640 and 520 pixels wide) is carried into the new shell, and new pages must still not break at phone
  width (no sideways scroll of the page). Where a new page cannot work at that width (a wide payroll table, say), it
  shows a short note in the wording of MobileDesktopOnly.dc.html ("best done on a computer"), not a phone design.
  Every slice from 4 on says whether it needs the note ("Phone note" in its block).
- **Tests use made-up data and are committed.** New tests go in `synthetic_tests/`, with made-up data, so they reach
  the slice branch for review. The local files in `tests/` are gitignored because they hold real data: they are still
  run before each merge (on a temporary copy), and are updated locally where a slice changes what they check, but no
  new test is written there.
- **Every new list has an Excel export** (the scope's Decided "Data" row): each slice that adds a list adds its
  Excel button, and its "Checked by" covers it.
- **English only**, on screens and on everything printed.
- **Branches and commits.** One branch per slice, named like the phase branches so far (for example
  `slice-0-shell`, `slice-11-approvals`). Nothing is committed or pushed unless the owner asks.
- **One migration chain.** Migrations are numbered in merge order. Only one open branch adds migrations at a time, or
  the later one renumbers before it merges.

**A slice is done when:**
1. every state on its boards can be reached in the app, with the boards' wording, except those listed under the
   slice's "Waits for stage 2" (they show what that list says) and those a later slice finishes;
2. every address a board links to (a tab or a filter, such as Approvals' "Paid without approval") opens that state,
   or, while the target's slice is not merged, its interim landing as named in the slice;
3. keyboard, focus and reduced-motion rules hold (Escape, focus trap and return, arrow keys, visible focus rings);
4. light and dark both pass contrast (4.5:1 for text, 3:1 for control borders);
5. the existing tests pass (`synthetic_tests/` and the local `tests/`), and new tests in `synthetic_tests/` cover
   every server change;
6. no company code is fixed in the code, and no canvas sample data is in the app;
7. every new list has its Excel export, and the page passes the phone-width check (no sideways scroll, or the note);
8. the owner has clicked through it on sample data and approved the merge.

**Synthetic tests run in every slice.** The whole `synthetic_tests/` suite runs before every merge. Each slice's
"Checked by" names the ones closest to its work. `seed_names_test` checks seed.json's placeholder names; it runs
wherever seeds or checklist names change (0, 9a, 12). It does not check sample person names against the app's
history: that stays a review step (the "Soon" rule above).

---

## 3. The slices

### 3.1 The order at a glance

| # | Slice | Phase | Boards | Size | Needs first |
|---|---|---|---|---|---|
| 0 | Shell and foundations, Payroll check moved | Redesign | 5 | L | nothing |
| 1 | Overview | Redesign | 2 | M | 0, 8 (Funds to request uses its Budget rules) |
| 2 | Payments register and Monthly checklist | Redesign | 3 | M | 0 |
| 3 | Payment dialog and Add payment | Redesign | 3 | M | 2 |
| 4 | Bank and reconciliation | Redesign | 4 | L | 3 |
| 5 | SQL import | Redesign | 2 | M | 0 |
| 6 | e-Invoices | Redesign | 2 | M | 5 |
| 7 | Books, Customers and suppliers, Statutory payables | Redesign | 6 | L | 5 |
| 8 | Budget and Recurring | Redesign | 2 | M | 0 |
| 9 | Admin: Setup (9a), Audit pack, Audit trail, Backup (9b) | Redesign | 16 | L | 0 (9a and 7 in either order) |
| 10 | Search, notifications and Undo | Redesign | 2 | L | 9a, 9b |
| 11 | Approvals and To pay | HR step 1 | 7 | L | all of 0 to 10 |
| 12 | HR staff | HR step 1 | 7 | L | 11 |
| 13 | HR leave | HR step 1 | 3 | L | 12 |
| 14 | HR claims and advances | HR step 1 | 4 | L | 11, 12 |
| 15 | Payroll (15a run, 15b outputs, 15c parallel run and switch-over) | Payroll | 9 | L × 3 | 12, 13, 14 |
| 16 | Users and access, sign-in, hosting | When hosting is decided | 2 | L | all before it, and the hosting decision |

Sizes: **S** is a page or two with little server work; **M** is a few pages or one real server change; **L** is
many pages or new tables and rules.

79 boards are built in slices. The other 13 are reference or deferred boards (3.2). That makes 92.

**Boards on more than one slice.** Each board belongs to the slice that first builds its page. Some of its states
need server work from a later slice (the Approval marker on the payment dialog, say). The later slice finishes those
states and lists them under "Finishes on earlier boards". Since slice 11 needs all of 0 to 10, every HR and payroll
slice can finish states on any redesign board.

**Interim landings.** A card, link or menu item whose target page is built by a later slice opens the named interim
landing until that slice is merged, then its real address. The slice that builds the target switches the link.

### 3.2 Reference and deferred boards (13)

| Board | Kind | Used by |
|---|---|---|
| Foundations.dc.html | Reference | Slice 0 (tokens, glyphs, components, card anatomy, pills, print block, addresses) and every slice after |
| DarkPalette.dc.html | Reference | Slice 0 (dark tokens) and every slice's dark check |
| States.dc.html | Reference | Slice 0 (empty, loading, error, many rows, refused, confirms, toasts) and every slice after |
| ShellMenus.dc.html | Reference | Slice 0 (menu for the three company kinds); slice 16 (menus by access) |
| CompanySwitcher.dc.html | Reference | Slice 0 |
| OverviewCards.dc.html | Reference | Slice 1, and the HR and Approvals slices that fill their cards |
| Company.dc.html | Reference: the source of the split | Slice 2. No board links to it; it can leave the canvas once slice 2 is merged |
| MobileDesktopOnly.dc.html | Deferred (phone); its wording is used for the "best done on a computer" note | Any slice that needs the note |
| MobileOverview.dc.html | Deferred (phone) | None |
| MobileCompany.dc.html | Deferred (phone) | None |
| MobilePayment.dc.html | Deferred (phone) | None |
| MobileNewPayment.dc.html | Deferred (phone) | None |
| BankBookLine.dc.html | Deferred to stage 2 (book a statement line, Kept here only) | None |

### 3.3 Each slice

**Stage 0: ready to build** (before slice 0). Three jobs, all done before any slice opens.
1. **The settings fix.** `hrp/config.py` always reads and writes `settings.json` in the program folder, so a test that
   saves a setting under `HRP_DATA_DIR` would change the live app's file. Keep `settings.json` in the `HRP_DATA_DIR`
   folder when that is set, or read a separate `HRP_SETTINGS_FILE`. One synthetic test: a settings save under
   `HRP_DATA_DIR` leaves the program folder's file alone.
2. **The six failing local tests sorted.** Six files in `tests/` fail today (`b1_payments_test`, `b3_sql_months_test`,
   `b5_frontend_test`, `b6_auditpack_test`, `n12_recon_test`, `n4_next_api_test`), each at one line with an
   AssertionError. For each: if the app changed on purpose, update the test locally; if the app broke, fix the app and
   add a synthetic test. Report by line and error type only. Rule 5 of "A slice is done when" cannot hold until this is
   done.
3. **The corrections folded into this plan** (from `docs/design/2026-11-19-build-check-and-stages.md`).

Exit: both suites pass (38 synthetic, 23 local), and the settings test proves a save stays in the temporary folder.

---

**Slice 0 · Shell and foundations, Payroll check moved** (L, branch `slice-0-shell`)

- **Boards:** Sidebar.dc.html, Topbar.dc.html, Icon.dc.html, PayrollCheck.dc.html, AccountingKeptHere.dc.html.
  Reference: Foundations, DarkPalette, States, ShellMenus, CompanySwitcher.
- **Screens.**
  - Colour tokens for light and dark, the existing Auto / Light / Dark switch restyled, fonts, the two-tone icons as
    one SVG sprite (80 glyphs: the 68 drawn before plus 12 new: staff, leave, reminder, birthday, claim, advance,
    payroll, approval, toPay, statutory, access, qr).
  - Components: buttons, pills (with the company-kind chip "Kept in SQL Account" / "Kept here"), fields, tables, cards,
    tabs, menus, toasts, skeletons, busy buttons, motion and reduced motion.
  - The dialog shell: focus trap, Escape, focus return, close at the end of the animation, "Discard your changes?".
  - The States patterns: empty, loading, could not load, many rows, refused with the reason, page not used for this
    company, the company-switch toast.
  - The five-area side menu (Overview, HR, Payments, Accounting, Admin) for the three company kinds, as ShellMenus draws
    it: Calendar and reminders as a tab of Staff, "Claims and advances" as one item, no user block in the sidebar.
  - The top bar: company switcher (All companies on the Overview only; stopped companies not offered; "No company yet"
    with "Add your first company"), month switcher reading "October 2026", breadcrumbs, user menu for the one person
    who uses the app today.
  - Addresses carry company, month, page and an optional state, so Back and Refresh keep your place and card links land
    on a filter.
  - Pages not rebuilt yet open at their new place. Pages not built yet (Staff, Leave, Claims and advances, Approvals,
    To pay) show a short "Coming soon" page. Sales, Purchases, Journals and Period close show the AccountingKeptHere
    placeholders, for Kept here companies only, until stage 2.
  - Menu items that are parts of other pages today open there until their own slice: **e-Invoices** opens the
    MyInvois e-Invoices part of today's SQL import page (slice 6 makes it a page; for a Kept here company, "Coming
    soon"); **Customers and suppliers** opens today's Books page on its parties tab, and **Statutory payables** on its
    statutory tab (slice 7 makes both pages).
  - **Narrow screens.** The new sidebar, top bar and switchers keep today's narrow-screen behaviour (the `app.css`
    rules at 860, 700, 640 and 520 pixels), restyled. No phone design is added.
  - **Payroll check moved:** `viewPayroll` moves from Monthly work to HR › Payroll › Workbook check, for every
    company, with no change to what it does. It follows PayrollCheck.dc.html's wording, including "The records need
    update 38" and the IC masking.
  - Sidebar badges by the existing one-badge rule (a number is how many Next up rows belong to that area).
  - `app.js` is split into one plain module per page (no build step).
- **Server work.** `/api/meta` gives each company's kind and which pages it uses: the kind is worked out from
  `entities.uses_sql` (0 or 1), so no migration. Next up rows carry a new `area` field on every row (`_row` in
  `hrp/nextup.py`; today the nearest thing is `go.view`), so badges and new addresses can be worked out; rule 15's
  target opens HR › Payroll. No migration.
- **Steps.** One branch, cut into six steps, each reviewed before the next. Today the app has no addresses at all
  (`app.js` keeps the page, company and month in memory), so the router is new work.

  | Step | What | Visible change | Check |
  |---|---|---|---|
  | 0a | Split `app.js` into classic scripts: `static/js/core/` (util, api, state, ui, router, events), `static/js/pages/` (one per page), `main.js` last. No `type="module"` | None | The local front end tests, every page opens with no console error, a click through of today's app |
  | 0b | Tokens (light and dark in one place), fonts linked, the 80 glyph sprite, buttons, pills, fields, reduced motion | The new look on the old layout | Contrast in both themes |
  | 0c | The dialog shell (focus trap, Escape, focus return, `role="dialog"`, a styled "Discard your changes?" replacing `confirm()`) and the States patterns | Dialogs and empty, loading and error states | Keyboard only walk |
  | 0d | Addresses `#/CODE/YYYY-MM/page/state`: a hash router replacing `render()`'s chain; `go()` and `goTo()` write the address | Back and Refresh keep your place | New synthetic test: every old page key opens its address |
  | 0e | The shell: five area menu, top bar, company and month switchers, breadcrumbs, badges; `/api/meta` kind and pages; Next up area; Coming soon pages, Kept here placeholders, interim landings | The new menu | Tests for the interim landings, the company switch toast and the Kept here menu; phone width (375 px) |
  | 0f | Payroll check moves to HR › Payroll › Workbook check; rule 15's target follows | One page moves | `payroll_check_test` unchanged |
- **Depends on:** stage 0 (above). Nothing else runs while it is open.
- **Phone note:** none. The shell is checked at phone width (375 pixels): menu, switchers and every existing page
  usable with no sideways scroll of the page.
- **Checked by:** local `smoke_test`, `b5_frontend_test`, `n5_next_ui_test` updated for the new shell. Synthetic:
  `payroll_check_test` (the check unchanged at its new place), `checklist_test`, `seed_names_test`. New synthetic
  tests: every old page key opens its new address; the interim landings of e-Invoices, Customers and suppliers and
  Statutory payables; switching to a company without the page lands on its Overview with the toast; the menu for a
  Kept here company. Click-through: a normal month's work inside the new shell, then again at phone width.

**Step 0a done (19 November).** `static/app.js` is now 22 plain scripts under `static/js/` (`core/`: base, shell, next, events, listeners; `pages/`: one per page, with Setup in four parts; `main.js` last), loaded in order by `index.html`. They are contiguous slices of the old file, so joined they are byte for byte the old `app.js` (checked), and nothing was reordered. The names say where the code is today; the finer split into util, api, state, ui and router comes with 0c to 0e, as those parts are rewritten. Tests that read the page script as text use `synthetic_tests/appsource.py` (`app_source`, `app_files`, `app_bundle`), which reads the list from the `<script>` tags in `index.html`. New files under `static/js/` must be added to that list, in load order.

**Step 0b done (19 November).** The new look on the old layout. `static/app.css` is rewritten on the design's tokens: every colour is declared once with `light-dark()`, so the dark values are no longer written twice (Chrome or Edge 123 or later, Firefox 120 or later; Auto follows Windows and the Theme button still forces Light or Dark through `color-scheme`). Inter and Space Grotesk are linked from `static/fonts/fonts.css`. The 80 glyphs are one sprite, `static/icons.svg`, drawn by `icon()` in `core/base.js` (`<use href="/static/icons.svg#i-name">`; the stroke is the text colour, the tint is `--glyph-tint`). Buttons, fields, pills, chips, the navy sidebar, focus rings, the motion tokens and the reduced-motion rule follow the boards. Not done in 0b because they need markup or script: the three-option Theme control (0e), the toast's exit animation and alert glyph, the busy field, and the plus glyph on the missing-document chip. Known and left: the Backup page's long folder path pushes the page sideways at phone width (as before; fix with the phone-width check in 0e).

**Step 0c done (19 November).** `core/dialog.js`: the side panel is now a modal dialog (`role="dialog"`, the page behind inert, focus to its heading and back to the opener, Tab kept inside, Escape and the dim close it through the unsaved-edits check, closing finishes with its animation). `ask(message, options)` is the styled confirm and replaces every browser `confirm()`; `mayLeave()`, `closeDrawer()`, `go()` and `goTo()` are now async, so callers await them. `core/states.js`: `emptyState`, `loadingSkeleton`, `errorState`, `stoppedState`, `refusedNote`, `manyRows`, `unusedCard`, and the toast stack (three at most, errors stay, pause on hover or focus, Undo and action buttons ready for slice 10). A page the company does not use (SQL import for a Kept here company) lands on that company's page with the "Switched to" toast. Harness tests stub `ask` instead of `confirm`. Not wired yet because no page needs them: `manyRows` and the compact empty state in a list.

**Step 0d done (19 November).** `core/router.js` holds the one route table. Every page has its final address: `#/<CODE|all>/<YYYY-MM>/<area>/<page>` for month pages (register, budget, recurring, bank, SQL import, payroll workbook, audit pack, overview), `#/<CODE>/accounting/books?tab=…` and `#/admin/audit-trail`, `#/admin/backup`, `#/admin/setup[/<kind>[/<id>]]` without a month. Filters ride in the query (`mark`, `pay`, `task`, `as_at`, `filter`, `account`, `tab`, `from`, `to`; never names or amounts). `go()`, `goTo()`, the month buttons and the company pick write the address; Back, Forward, Refresh and a pasted link apply it; Back with unsaved edits asks first and "Keep editing" restores the address without a new history entry. A bad address or a page the company does not use opens the Overview with a toast. Known and left for 0e or later: Setup uses one shape (`admin/setup/<kind>`, with `entities` for Companies) where the design also draws `#/AISB/admin/setup/hr/approvers`; the register answers `payments/checklist` as an alias until slice 2; Customers and suppliers, Statutory payables and e-Invoices are still tabs of Books or the SQL page until slices 6 and 7; staff addresses (`hr/staff/S003`) arrive with slice 12. Small items left: a stopped company's address still opens; a rollover seen through a plain redraw leaves the old month in the address until the next navigation; a Books address without a tab keeps the last Books dates.

**Step 0e: known departures from the boards, left on purpose (20 November).** The menu, top bar and company switcher are built; these differ from the boards and are handled later. (1) Approvals and To pay count badges (requests waiting; items to pay, red when overdue) come with slice 11, which builds the pages that hold the counts; Staff's number from probation and permit reminders comes with the reminders rule. Until then an item shows a number only for the Next up rows that name it (`row.page`), and an area heading shows its number only while folded, as the board does. (2) The sidebar status card shows the verified glyph and "Records stay on this PC"; its second line (last encrypted backup, audit trail intact) and the red "The audit trail needs attention" state arrive in a later slice, when the backup and trail status are on the front end's data. (3) The sidebar brand sub line is the organisation name setting, empty until one is set. (4) A Kept in SQL Account company that reaches Sales, Purchases, Journals or Period close by address sees the States "page not used" card, not the longer AccountingKeptHere old-address card (three links, two buttons); the long card is slice 7 work with the real Kept here pages. (5) The account button shows a person glyph, not initials, and its menu has no name, access line, Users and access or Sign out: there is one local person until sign-in (slice 16). The Theme control is a three-option group inside the account menu, not the board's separate button with a menu; move it when the notifications bell and search arrive (slice 10) or change the board. (6) The month label is a plain label with Previous, Next and Current; the board's month menu (per-month status tags) needs per-month status from the server and comes in a later slice.

**Step 0f done (20 November). Slice 0 is complete.** The Payroll check is HR › Payroll with its Workbook check tab (`#/<CODE>/<YYYY-MM>/hr/payroll/workbook`), for every company, doing what it did before. The page follows PayrollCheck.dc.html: the Payroll heading and its sentence, the one Workbook check tab (the run tabs come with slice 15), the headline banner, the Next up sentence while the latest check has things to fix, the filter chips of What the check found with Show everything, a refused workbook explained in place ("… wasn't checked", "Nothing was kept"), the busy Check button, the closing note with the audit trail link, and no company control on the page (the top bar's switcher drives it). Next up rule 15 opens it through the router. Not drawn yet because the setting does not exist: the note that the run tabs need "Runs payroll in this app" and the link to Setup › HR › Payroll settings (slice 15).

---

**Slice 1 · Overview** (M, `slice-1-overview`)

- **Boards:** Main.dc.html, DarkOverview.dc.html. Reference: OverviewCards.dc.html.
- **Screens.** The top part stays: audit-trail notice, date, Next up with Go, older open months, the rollover
  banner. Below it, 13 cards in four rows, in the calmer design of 18 November (one headline, one note, company lines
  only with All companies, four per row). The card rules are in section 4.4. Every card has its empty, out-of-date
  and could-not-load state. The tiles, the per-company cards and "Show tasks for" go (the switcher is the company
  filter). Recent activity (a kept feature).
  - Cards whose pages are not built yet: HR cards read "Add your staff to see this"; Requests waiting reads "Nothing
    waiting"; Paid without approval stays hidden.
  - **Interim landings** (each switched by the slice named):

    | Link | Until then it opens | Real target from |
    |---|---|---|
    | Due and overdue | Payments register, Not paid tab (slice 2 merges first); before that, today's company month page | To pay, slice 11 |
    | Needs attention: Past due, Part paid, Not in SQL | Today's company month page, unfiltered | Register tabs, slice 2 |
    | Needs attention: Documents missing; Checklist card | Today's company month page, at its checklist | Monthly checklist and its Missing documents filter, slice 2 |
    | Needs attention: Lines to explain; Bank card | Today's Bank statements page at that month | Bank and reconciliation, slice 4 |
    | Profit or loss | Today's Books page, profit and loss tab | Books › Profit and loss, slice 7 |
    | Customers overdue, Suppliers due | Today's Books page, parties tab | Customers and suppliers `#customers-overdue` / `#suppliers-due`, slice 7 |
    | HR cards, Requests waiting | No link while empty | Slices 11 to 13 |

    Slices 2 and 4 are likely merged before slice 1 (section 6.2); then only the later rows apply.
- **Server work.** One small route per card, so one failing card never hides the others. The 19 November rule: one
  Next up row per unpaid statutory payment (`hrp/nextup.py`, section 4.2): rule 5 (`_to_pay`) already lists unpaid
  statutory payments, and rule 14 comes from `statutory.next_up`, which returns late and short only, so the change is
  a de-duplication between the two. The rollover banner counts the rows of the company it names. **Customers overdue
  at 30 days:** this slice owns the change to `hrp/receivables.py`. The ageing already has buckets (current up to 30
  days, 31 to 60, 61 to 90, over 90, brought forward); the card is the sum of the 31 and over buckets, a small
  change. **Balances from before tracking** (the brought forward bucket) do not count as overdue: the card shows them
  apart, labelled "Before tracking" (owner, 19 November). Slice 7's Customers overdue view reuses this and does not
  change it.
- **Depends on:** 0 and 8 (Funds to request uses slice 8's Budget rules: the no-balance sentence, payments counted up
  to the balance date, the company's own bank label).
- **Phone note:** none; cards stack at narrow widths.
- **Checked by:** local `n4_next_api_test`, `n5_next_ui_test`. Synthetic: `receivables_test`, `statutory_test`. New
  synthetic tests: each card's figures on made-up data; the one-row rule (unpaid gives only "Pay KWSP for October";
  short-paid or not entered gives the rule 14 row); Customers overdue counts only balances older than 30 days inside the tracked period, with brought forward
  balances shown apart as "Before tracking"; each card's link opens its target or interim landing. Click-through: All companies, one company, a company with nothing
  yet.

**Slice 1 done (21 November).** The **Overview** (`pages/overview.js`, Main.dc.html) keeps its top part and gets the 13 cards. Top: the audit trail notice, the date ("Saturday 21 November 2026 · Payroll month"), "<month> cycle" with Open budget and Add a payment, the rollover banner (on the current payroll month, when a company in view has the next month set up: "November has started" or "EXA's November is set up", counting only that company's Next up rows of the month on show; Go to November, Dismiss), Next up with Go, Show all and the older months still open, its heading saying whose rows it lists, and Recent activity (`/api/overview/activity`: the newest audit trail entries in words with no figure or name, by the route that made them, else what they changed; who, company, when). The company switcher is the one filter: All companies, or one company's cards and Next up rows (and those of no company). "Show tasks for", the per-company cards and their tiles are gone. **Cards** (`hrp/overview.py`, one route each, `GET /api/overview/<card>?month=&entity_id=`): Needs attention (Past due: payments not paid whose word is red; Part paid; Documents missing: checklist items whose documents are missing; Lines to explain; Not in SQL for Kept in SQL Account only; a block per company with All companies, grey at zero; a filed month counts nothing, a month before tracking only the lines to explain); Payments: Checklist ("18 of 27"), Due and overdue (from today, every open month, overdue and the next 7 days, with what is still to pay), Funds to request (slice 8's `balance_for` / `funds_to_request`, the company's own account label), Paid without approval (hidden); Accounting: Bank (balance per account at its latest line, by label, the month's in and out; "Statement runs to" when it stops short), Profit or loss (the month and the financial year to it, from SQL's books up to the day its data runs to), Customers overdue and Suppliers due (as at today); HR: On leave, Dates coming up, Headcount ("Add your staff to see this") and Requests waiting ("Nothing waiting"), no link while empty. Each card has its empty sentence, its out-of-date line (SQL's data more than 3 days old: "SQL data runs to 12 Nov, fetch again", "as at 12 Nov, fetch again"; a statement that stops before the month's end) and "Could not load, try again" with Try again reading that card alone; the others never wait for it. With All companies a line per company and the companies added up where they agree. Links: Needs attention's counters open the register's Not paid tab (marked `past_due`), Needs attention tab, Not in SQL tab, the checklist's Missing documents filter and the bank's lines to explain; Checklist the Monthly checklist; Due and overdue the register's Not paid tab (until To pay, slice 11); Funds the Budget; Bank its page; Profit or loss today's Books tab, Customers overdue and Suppliers due today's Books parties tab (both until slice 7). **Customers overdue at 30 days** (`receivables.customers_overdue`, slice 7 reuses it): the 31-60, 61-90 and over 90 buckets; the brought forward bucket is never overdue and shows apart as "Before tracking". `receivables.suppliers_due` takes a bill as due 30 days after its date (SQL's exports carry no due dates). **The one-row rule** (`nextup._statutory_pays`): each statutory payment not paid has one row of its own, "Pay KWSP for October: RM 1,500.00", from 7 days before its due date (rule 5) and on after it, overdue (rule 4, saying past the legal deadline or not on the statement); rules 3, 4 and 5 leave it out, and rule 14 says nothing about its kind and month (`_unpaid_statutory`: the kind from its name, PERKESO standing for SOCSO, EIS and SKBBK); rule 14 shows when paid short or never entered, or the payment's month is filed. **Slice 3 leftover:** Add a payment from the Overview asks which company (Required; the switcher's company to start with, none with All companies) and its bank accounts follow. The old `/api/overview` stays for tests. **Departures:** Next up rows keep the app's one sentence, due pill and Go (not the board's title, meta and verb); the board's "four steps of a payment" card is not built (approvals are slice 11) and "How a payment is completed" is folded at the foot; the source of each card's figures is a small "?" fold, not a hover tooltip; Recent activity says what was done by kind (Added a payment, Imported a bank statement), never the activity log's own sentence, which can hold names and amounts. **Review fixes (21 November):** a total with All companies never counts an unknown figure as 0 (Funds to request with a balance not entered: "No total", naming the company; Profit or loss: the others' total, saying which company it leaves out) and never adds one currency into another (Bank: each currency totalled on its own, overdrawn balances keep their minus sign). **Pay is never on the Overview:** a payment type whose documents ask for a payslip (`rulebook.pay_type`: salaries, directors' allowances, any such type in Setup) is counted but never added to Due and overdue's amounts; Funds to request gives neither what is still to pay nor the balance when that is pay alone; in Next up a month's pay is one row, "Pay salaries for October (3 payments)", with no name or amount, and rules 3, 7 and 8 and the next due count pay-type payments by type ("1 salary payment"), with no name or amount. The one-row rule reads every kind a payment's name gives (`statutory.kinds_of_name`: "SOCSO & EIS", "EIS & KWSP"). One company's Overview reads that company's Next up from the server (its rows, older months and next due). Try again and Recent activity's retry move the focus only when their answer was drawn on the same page. Tests: `overview_cards_test`, `next_one_row_test` (new); `register_checklist_test` updated.

---

**Slice 2 · Payments register and Monthly checklist** (M, `slice-2-register`)

- **Boards:** PaymentsRegister.dc.html, DarkCompany.dc.html, MonthlyChecklist.dc.html. Reference: Company.dc.html.
- **Screens.** Today's company month page splits in two.
  - Register: columns Payment, Type, Paid / received, Amount, Documents, Status; tabs All, Not paid, Needs attention,
    Not in SQL (Kept in SQL Account only), Complete; search, bulk bar, "Add a payment", Excel; money in counted apart;
    the link "3 to-dos for AISB on the Overview" in place of the company Next up panel; a salary row's link "The payroll
    check found 3 things to fix"; a filed month read only.
  - Checklist: "18 of 27", ticks, slots, "Tick anyway?", Mark month as filed, Reopen, the Missing documents filter,
    the payroll workbook item with "Uploaded on HR › Payroll › Workbook check" and its replaced history, not set up.
- **Server work.** Little: the register's Excel (from the existing month export if it covers it).
- **Depends on:** 0. It switches the Overview's register and checklist links from their interim landings.
- **Checked by:** local `b1_payments_test`, `n1_status_test`, `n2_checklist_test`, `n3_closing_test`. Synthetic:
  `checklist_test`, `checklist_equivalence_test`, `stage1_settle_test`; a new one for the Missing documents filter.
  Click-through.

**Slice 2 done (20 November).** The company month page is two pages. **Payments › Payments register** (view key `entity`, `#/<CODE>/<YYYY-MM>/payments/register`, `pages/company.js`): the head with the company's kind and the month's state, the link "N to-dos for CODE on the Overview, M overdue" (with the older months still open) in place of the company's Next up card, the link to the checklist, Excel (the existing month report, `/api/export/month.xlsx`, whose Payments sheet holds every column), Add a payment; the figures that pick a tab (payments out counted apart from money in, which has its own figure); the tabs All, Not paid, Needs attention, Not in SQL (Kept in SQL Account only), Complete, in the address as `?tab=`, with the keyboard rules; the search (never in the address); columns Payment, Type, Paid / received, Amount, Documents, Status, grouped by due date with money out and money in added up apart, sorting, 25 at a time; the bulk bar (a paid date only on payments not paid yet, one bank slip to all; refused ones stay picked); a salary row's payroll check link; a filed month read only (no Add, no picking, the payment read only). **Payments › Monthly checklist** (view key `checklist`, `#/<CODE>/<YYYY-MM>/payments/checklist`, `pages/checklist.js`): "N of M done" with its bar, the filters All items, Not done, Done and Missing documents (`?tab=missing`, items whose documents are missing; slice 1's Overview card will open it through `pillGo("docs_missing")`), sections by due date, ticks, document slots, Tick anyway?, Mark month as filed, Reopen, the payroll workbook item ("Uploaded on HR › Payroll › Workbook check", its replaced history), reminders from other months, not set up; 50 items at a time. `/api/month` adds the latest payroll check (counts only) and, per checklist document, whether the Payroll check filed it and the earlier files it replaced. Next up rows and the Overview's counts about checklist items land on the checklist (marked), the rest on the register's tab; an old `register?task=` address opens the checklist. Departures: the Approval column and Paid without approval tab wait for slice 11, the payment dialog and document viewer for slice 3, Print the Month review for slice 11, the Period close lock and "once it has books" notes for stage 2, the status "why?" popovers (title tooltips stay); kept although the boards drop them: the older months still open line and Remove on the check's workbook (Replace goes through the check); the state pill says "Before tracking" as the rest of the app does. **Not now:** the filed-month lock is screen-only (the server guard comes with slice 4's month lock); a reminder from an open month shown in a filed month is locked with it; the Overview's payment figures count payments out only while the register's tabs include money in.

---

**Slice 3 · Payment dialog and Add payment** (M, `slice-3-payment`)

- **Boards:** Payment.dc.html, DarkPayment.dc.html, NewPayment.dc.html.
- **Screens.** The centred payment dialog: documents (several files per type, drop on a row), Pay to, the one-way
  estimate tick, part paid, status words, the **Bank account** field (paid from / paid into), the document viewer
  beside the dialog with Download, the note when the linked voucher changed in SQL, the paid date typed in, a locked
  month. Add payment: "For one-off bills and money in, not coming from a request", types in Setup's order, the
  register behind it.
- **Server work.** Most of it exists; check each against the app first and build only what is left.
  - The payment save already takes `account_id` (`PAY_FIELDS` in `hrp/app.py`, checked by `own_account()`). Left:
    when `account_id` changes, recheck the reconciliation of both the old and the new account for that month.
  - `/api/documents/<id>/file` already serves a file inline, or as a download with `?download=1`. Left: check the
    file type before serving it inline (PDF and images inline; anything else only as a download).
- **Waits for stage 2** (Kept here posting its own vouchers):
  - The "cancels voucher … and posts a new one" warning, the "posted here" voucher box and the "Payment voucher
    (posted here)" label on Payment and DarkPayment. In their place the payment shows the record reference field, as
    for any payment with no SQL voucher, and saving asks nothing.
  - NewPayment's "open a Sales receipt instead" for a Kept here company's money in from a customer. In its place Add
    payment keeps today's Money received type for every company.
- **Depends on:** 2.
- **Phone note:** none for the dialog (full width at narrow widths, as today); the document viewer beside it opens
  in place of the dialog below 860 pixels.
- **Checked by:** local `b1_payments_test`, `b2_undo_links_test`, `n12_recon_test`. Synthetic: `types_test`,
  `recon_bank_lines_test`, `stage1_settle_test`. New synthetic tests: moving a payment's account rechecks both; the
  viewer refuses an unknown file type inline. Click-through.

**Slice 3 done (20 November).** The payment editor is a centred dialog (`pages/payment.js`, drawn into `#drawer > #pd-box`, with the document viewer in its own box beside it, in place of the dialog below 860 pixels): the head with status and estimate pills, the four facts, document rows (missing, file, or ticked from SQL or the bank line) with View, Download and a menu holding Replace file and Remove, each asking in the row; Upload several files with per-file progress and refusals; Other documents; the SQL Account and Bank statement boxes; the details form with the **Bank account** field (every account in use, any currency), part paid, the estimate tick and its note; a filed month read only. Add payment is its own dialog (types in Setup's order, the `oneOffType()` default, an error summary). Server: moving a payment to another account, or taking it off its account, frees only its lines on the old account's statements and rechecks both sides (`_account_moved`, `recon.recheck`, `recon.sole_account` by the books' rule; a before-tracking sign-off is kept); `/api/documents/<id>/file` shows only PDFs and images inline (anything else downloads), and is the one route the app may frame itself. The viewer fetches a file once per View, so the audit trail logs one opening. Tests: `payment_dialog_test` (new); `register_checklist_test` updated. Left for slice 11: the approval marker, the Request and Approval boxes, the same-name warning and the Needs approval tick. Left for slice 1: the company chooser on the Overview's Add payment.

---

**Slice 4 · Bank and reconciliation** (L, `slice-4-bankrec`)

- **Boards:** Bank.dc.html, DarkBank.dc.html, BankReview.dc.html, PrintBankRec.dc.html.
- **Screens.** The page moves to Accounting and is renamed. Import card, year table, month panel, Book opening.
  The review with Apply, Confirm all matched and Explain; **one statement line linked to several payments** with a
  running total ("Link 8 payments"); the "Enter this in SQL Account" note on a bank-only line; the **No money moved**
  group (pairs with their documents, Net nil pill, reason filled in and editable, tick to confirm). Sign-off with an
  optional note, and the note the app writes. **Sign-off locks the month**; "Reopen month" with a reason replaces
  "Undo sign-off". **The printed reconciliation statement** per account and month (PrintBankRec: standard layout, No
  money moved, totals check, SQL check, Prepared by and Reviewed by, code, keyed check and QR).
- **Server work.**
  - A link table so one statement line can carry several payments (migration; today a line holds one payment).
  - Pair finding reused from the SQL import page; pair confirmation with its reason (migration).
  - The sign-off keeps its note as it stood, the free note and the declared Prepared by name (migration). The free
    note column exists (`statements.reconciled_note`); `recon.sign_off` sets it to empty today, and there is no
    Prepared by yet.
  - The lock: a signed-off month refuses changes to its lines and to its payments' bank fields. **It replaces
    today's clear on change:** `recon.line_changed` removes the sign-off when a line changes. Find every caller
    (`hrp/app.py`) and update the tests that rely on the clearing (local `n12_recon_test` at least). Reopening is
    logged with the reason, needs a new sign-off, and keeps the old note in the audit trail.
  - The sign-off rule is today's: the book closing must equal the bank closing (owner, 19 November; section 7.1). A
    reconciling items section is not needed for sign-off.
  - **Reopen replaces Undo sign-off.** Today's `/api/recon/undo-sign-off` route (`recon.undo_sign_off`) becomes the
    reopen route, which takes a reason; the old route is retired, not kept beside it. The "Undo sign-off" button
    (`data-rc-undo` in `app.js`) goes. The local `n12_recon_test` and `b2_undo_links_test` are updated to the reopen
    route.
  - A small form-code module (code, keyed check, QR) for the statement. The **keyed check** is a short code worked
    out from the printed figures with a secret kept in the records, so a changed statement no longer matches. The
    statement's code is `BR-yymm-<company code>-<last 4 digits of the account number>`, as PrintBankRec draws it.
    Slice 11 reuses the module for approval forms.
  - **The secret** is created on first use (the first statement printed), and its creation is written to the audit
    trail. It is never in a Move setup file: `hrp/setupfile.py` leaves it out of `export`, and `load` never reads
    one. A test checks both. Slice 11 adds the Setup › HR › Approvers screen that shows when it was made and can
    replace it.
  - The statement PDF, and the audit pack's reconciliation page showing the signed statement and its note.
  - Until slice 11 brings code reading, the signed statement is filed as an ordinary document on the month's bank
    reconciliation checklist item.
- **Waits for stage 2:** booking a bank-only line for a Kept here company (BankBookLine). In its place the line stays
  a line to explain, as today.
- **Depends on:** 3 (decision 2 is closed, so nothing else waits).
- **Phone note:** needed on the review (BankReview: statement lines beside payments) and on the statement print
  preview. The year table and month panel keep the narrow layout.
- **Checked by:** local `n12_recon_test`, `b2_undo_links_test`, `n10_backup_match_test`. Synthetic:
  `recon_bank_lines_test`, `recon_bank_lines_fixes_test`, `recon_review_fixes_test`, `journal_bank_test`. New
  synthetic tests: one line to several payments; sign-off refused while a pair is unconfirmed or not nil; reopen
  needs a reason and is logged; the old undo route is gone; the keyed check changes when a figure changes; the secret
  is created once, logged, and never in a setup file. Click-through: reconcile a month, print the statement.

**Slice 4 done (20 November).** **Accounting › Bank and reconciliation** is rebuilt (`pages/bank.js`): import card, year table, month panel, Book opening, the review with one statement line linked to several payments (link table `statement_line_payments`, migration 39), the No money moved group with confirmed pairs and their reasons (`recon_pairs`, migration 40), and sign-off with its note, free note and Prepared by (migration 41, with `recon_reopens` and `form_keys`). **Sign-off locks the month:** a signed-off month's figures, lines, links and counted payments can't change. Each route checks first and says why ("Operating September 2026 is marked reconciled and locked"), and a central check at the audited commit (`recon.GUARD`) compares the signed-off months before and after every change, scoped to the accounts and months touched, so a side door can't move a locked figure. Work that can be kept figure-neutral is never blocked: adding a bank account pins no-account payments to the sole account in that currency, and each pin is logged. Entries the lock holds back on the SQL import page are listed in its result. **Reopen month** with a reason replaces Undo sign-off (`/api/recon/undo-sign-off` is gone); a sign-off can change only through sign-off, before-tracking sign-off and reopen. Sign-offs made before tracking lock their month too. **The printed statement** (`/api/recon/print`, `/api/recon/statement.pdf`, `hrp/bankrecpdf.py`) carries the code `BR-yymm-<company>-<last 4>`, the keyed check and a QR (`hrp/formcode.py`); the secret is made on first print, logged, and never in a setup file or the audit trail. Excel export `/api/export/recon.xlsx`. Tests: `bank_rec_test`, `bank_rec_print_test`, `bank_rec_page_test`, `bank_rec_guard_test`, `bank_rec_opening_test` (new: a route sweep, the lock at commit, large writes, undo inside a change, book openings for both company kinds, and a timing check that the scoped guard stays cheap);`payment_dialog_test`, `recon_bank_lines_test`, `fetch_checks_test`, `stage1_leftovers_test`, `payroll_check_test` updated; local `n12_recon_test`, `b5_frontend_test`, `n5` updated.

---

**Slice 5 · SQL import** (M, `slice-5-sql`)

- **Boards:** Sql.dc.html, SqlBooks.dc.html.
- **Screens.** Kept in SQL Account companies only. Everything on today's SQL page except e-Invoices: Fetch and its
  preview, paste, entries not linked, Journals and invoices, Find an SQL entry, Probably a correction, Replaced by a
  later version, Deleted in SQL and Ignored, Before tracking, Imported files, Use another folder, the checks against
  SQL's reports, account lines. The "this company is kept here" message at an old address. Drag and drop on the file
  box (a kept feature).
- **Server work.** The SQL fixes in section 4.1 only.
- **Depends on:** 0. Sql's payroll-run journal match ("Matches the October payroll run") is finished by slice 15.
- **Phone note:** needed on the check tables and the account lines; the rest keeps the narrow layout.
- **Checked by:** local `sql_test`, `sql_multi_test`, `sql_paste_test`, `b3_sql_months_test`. Synthetic:
  `sql_exports_test`, `sql_books_item_test`, `fetch_checks_test`, `ledger_fetch_test`, `before_tracking_test`.
  Click-through: a fetch.

**Slice 5 done (20 November).** **Accounting › SQL import** (`pages/sql.js`, which now also holds the preview code that was in `books.js`) follows Sql.dc.html and SqlBooks.dc.html: the three steps, Fetch with its folder row and Use another folder, what the fetch found (files read, files not used with a way on each), the preview (nothing saved yet, account lines, Columns read folded, the import note and Import in a bar that stays in view), Copy and paste or Choose an exported file (drag and drop, refusals under the box), the import result in place with Just imported, Find an SQL entry with the shared list bar and sortable columns, Changed in SQL, entries not linked (Create payments for all and Ignore all ask first, once), Linked, Ignored with a Deleted in SQL pill, Before tracking, Replaced, Journals and invoices, the checks with sections named in words, and Imported files. A failed fetch or paste keeps the preview and its picks. Undo says whether the payment made from an entry was removed or stays. Server: `sqlimport.doc_label` names supplier invoices, debit and credit notes (PI, SD, SC) as such. Tests: `sql_doc_labels_test` and `sql_page_test` (new); `books_test` and `states_test` updated. The e-Invoices card and print bar stay on this page until slice 6. Left: the kept-here card's second button (Open the Overview), and Imported files' list of files read (needs the server to link kept files to an import).

---

**Slice 6 · e-Invoices** (M, `slice-6-einvoices`)

- **Boards:** MyInvois.dc.html, InvoicePdf.dc.html.
- **Screens.** Its own Accounting page, for both company kinds. Issued, Received and Self-billed tabs, links to
  documents, unbooked received e-Invoices. A Print column (invoices, debit and credit notes, self-billed vouchers),
  "All of the month" zip, and each document's print note beside its PDF button. The MyInvois copy is still read by
  Fetch, shown as a source line. A Kept here company prints its own documents and reads "Submission method not decided
  yet". The printed documents keep SQL's layout.
- **Server work.** None new. The existing invoice check route finally gets its screen.
- **Depends on:** 5 (both take code out of today's SQL page, so they never run at the same time). It switches the
  e-Invoices menu item from its interim landing.
- **Phone note:** none; the tabs' lists keep the narrow layout.
- **Checked by:** synthetic `myinvois_test`, `myinvois_amount_test`, `invoice_pdf_test`, `invoice_notes_test`.
  Click-through: print one invoice and the month zip.

**Slice 6 done (20 November).** **Accounting › e-Invoices** is its own page (`pages/einvoices.js`, server lists in `hrp/einvoicebook.py`, `GET /api/einvoices` and `/api/export/einvoices.xlsx`) for both company kinds: Issued, Received and Self-billed tabs (arrow keys, the tab in the address), the month opening on the month being worked, the Print column with each document's print note beside its PDF button, All of the month zip (one at a time; its count from the server), the MyInvois source line with times like "18 Nov 2026, 10:42", other-direction e-Invoices in a fold, received e-Invoices not found in SQL's books, Unlink where main had it, and Excel with a sheet per tab. A Kept here company reads "Submission method not decided yet". The e-Invoices card, print bar and e-Invoice column are off the SQL import page. The lists are built in one pass on one rule: every MyInvois e-Invoice and every live SQL document carrying one appears exactly once (cancelled and reissued attempts fold under the valid one; reused numbers, superseded chains, date-edited documents and same-day different types are told apart); `einvoices_groups_test` checks that rule on 28 seeded case types with expectations declared by hand. Known limits: two rows of one number in a single import, or across a year end with no shared e-Invoice, stay two documents, since they can't be told from a reused number. Tests: `einvoices_page_test`, `einvoices_groups_test` (new); `sql_page_test`, `invoice_notes_test`, `addresses_test`, `menu_test` updated.

---

**Slice 7 · Books, Customers and suppliers, Statutory payables** (L, `slice-7-books`)

- **Boards:** Books.dc.html, BooksLedger.dc.html, BooksStatements.dc.html, BooksParties.dc.html,
  BooksStatutory.dc.html, SetupStatutory.dc.html.
- **Screens.**
  - Books with four tabs (trial balance checked against SQL, general ledger, profit and loss, balance sheet), the From /
    To bar and "financial year to date", Excel, account to ledger, the document pop-up, "No books yet" for Kept here.
  - Customers and suppliers as its own page: both sides, ageing, one party's statement, as-at date, the Customers
    overdue and Suppliers due views.
  - Statutory payables as its own page: per authority and payroll month (EPF, SOCSO, EIS, Lindung 24 Jam (SKBBK), PCB,
    zakat, HRDF with "Not set up" or "Not registered"); Net salaries payable with its paid-in-full check; Use this
    account, Open the payment, Go to Setup.
  - Setup › Statutory accounts with the new kinds, built into whichever Setup shell is merged at the time: inside
    today's Setup page if slice 9a is not merged yet (9a then moves it into the new Setup menu), or straight into the
    new Setup menu if it is.
- **Server work.** Statutory kinds gain **Net salaries payable** and **Zakat**. `statutory.KIND_WORDS` has EPF, SOCSO,
  EIS, SKBBK, PCB, HRDF and Other today, so SKBBK and HRDF already exist. The statutory accounts table has a `CHECK`
  on kind (`statutory.py`), which SQLite cannot change, so the migration **rebuilds the table**. Net salaries payable follows the account each company chooses
  (420-000 Accruals in the owner's SQL books). Rule 14's wording and target (section 4.2). The Books fixes in 4.1.
- **Depends on:** 5 (Books reads what the SQL import keeps). The 30-day Customers overdue rule comes from slice 1;
  if slice 7 merges first, it shows today's ageing until slice 1 lands. Balances from before tracking show apart as
  "Before tracking", not as overdue. It switches the Customers and suppliers and
  Statutory payables menu items and the Overview's Profit or loss, Customers overdue and Suppliers due links from
  their interim landings.
- **Phone note:** needed on the trial balance, general ledger and statutory tables; the party lists keep the narrow
  layout.
- **Checked by:** local `n9_reports_test`. Synthetic: `statutory_test`, `receivables_test`, `books_test`,
  `books_excel_test`, `gl_reports_test`, `parties_test`, `statements_test`, `financial_year_test`. New synthetic
  tests: the two new kinds, the paid-in-full check, rule 14's text and target, the Customers overdue view following
  slice 1's rule. Click-through.

**Slice 7 done (4 December 2026).** **Books** (`pages/books.js`) has four tabs (trial balance checked against SQL, general ledger, profit and loss, balance sheet) under the From / To bar with This financial year to date and Excel; an account's code anywhere opens its ledger, a doc no. opens the document's lines under its row, and a company kept here with nothing posted says No books yet (`books.has_books`). The 4.1 fixes: the trial balance carries a `state` (balanced, unbalanced, unknown, empty; a chart with nothing fetched is empty), so the pill is Balances, Doesn't balance, a grey Can't be totalled, or none; an Excel file the server couldn't make is said under the bar, never as its error page; a refusal is said in place and a server error is the error state with its own reason; one date style (the page writes the server's 01/10/2026 as 1 Oct 2026); the statutory check doesn't judge a month the GL Journal of Transaction kept doesn't reach (Not covered, with how far the journal runs). **Customers and suppliers** (`pages/parties.js`) is its own page at `#/<code>/accounting/parties` (no month; `tab=suppliers`, `filter=overdue` or `due`, From and To): both sides, ageing at the To date, each code's statement; the Overview's Customers overdue and Suppliers due cards open it filtered to exactly what they count (`receivables.view`, the parties route's `view=`), a balance from before tracking shown apart as Before tracking, never overdue. **Statutory payables** (`pages/statutory.js`) is its own page at `#/<code>/accounting/statutory`: a card per authority in the board's order (Net salaries payable, EPF, SOCSO, EIS, Lindung 24 Jam (SKBBK), PCB, zakat, HRDF), Not set up with Go to Setup for a kind with no account, months before tracking folded, Use this account (one suggestion) and Use these accounts, Open the payment, the document lines. **Setup › Statutory accounts** takes the new kinds, groups its fields as the board does and says where they are checked. Server: kinds `net` and `zakat`; **update 45** (`statutory.widen_kinds`) rebuilds `statutory_accounts` so its CHECK allows them, every row put back with its id, only the table's own capture triggers dropped and restored, nothing in the trail changed; the net pay check (the payroll journal crediting the net salaries payable is never taken as a correction; due by the 7th, s.19; "Not paid in full"); Net salaries payable suggested by its name (SALARY, SALARIES or WAGES with PAYABLE or ACCRUED); rule 14 says "Check it on Statutory payables." and opens that page on its month to today, a net pay row says only late or not paid in full with no amount, and an unpaid salary payment stands for its month's net pay (the one-row rule). The menu and the Overview's links go to the new pages; an old Books address naming the customers, suppliers or statutory tab, and an old parties or statutory address with a month, still open them. On a narrow screen the trial balance, general ledger and statutory tables become a card per row, each figure labelled. Departures from the boards: no Undo (slice 10), no Pay it in To pay (slice 11), no arrival from Payroll (slice 15); HRDF reads Not set up, never Not registered (no setting says a company is HRDF-registered); Suppliers due follows slice 1's 30-day rule, not a bill's own due date (Setup holds no supplier terms); Books' tabs are buttons, not links; the statutory cards go by kind, then Setup's order; Not covered also covers a month not paid in full whose due day the journal kept doesn't reach yet; No books yet's buttons go to Bank and to the Journals placeholder. Tests: `statutory_kinds_test` (the kinds, update 45 on an update-44 records file, the paid-in-full check, Not covered, rule 14's text and target), `parties_view_test` (the two views against the cards' own figures, the route, the page drawing exactly what the card counts), `accounting_pages_test` (the three pages in Node, against the server's answers) are new; `addresses_test`, `books_test`, `books_excel_test`, `menu_test`, `overview_cards_test`, `page_load_test`, `receivables_test`, `statements_test`, `statutory_test` updated. Known limits: the Excel files and the server's own sentences still write 01/10/2026 (only the pages rewrite it); a net salaries account named otherwise (ACCRUALS) is chosen in Setup, not suggested; the paid-in-full check counts only payments that debit the net salaries payable; the local `n9_reports_test` and the click-through are the lead's.

---

**Slice 8 · Budget and Recurring** (M, `slice-8-budget`)

- **Boards:** Budget.dc.html, Recurring.dc.html.
- **Screens.** Budget under Payments: stored budget, editable lines, set-up, Print, Excel, each company's own bank
  label, "Enter the bank balance to see funds to request" when no balance is entered. Recurring under Payments: the
  full form, types with Setup's labels, Add to month. Salary advances stay on Recurring until slice 14.
- **Server work.** The Budget rules in section 4.3, checked against `hrp/budget.py`. Payments counted up to the balance
  date is already done (`line_left`, `payment_left`). Left: the no balance state (today a blank balance counts as 0
  and reads "None (balance covers the budget)"), the balance read only from the stored budget (the page also keeps it
  in the browser's `localStorage` today), and a new bank label taken from the company's own account (none exists).
- **Depends on:** 0. Slice 1 waits for it (Funds to request).
- **Phone note:** needed on the budget table and its print; Recurring keeps the narrow layout.
- **Checked by:** local `b4_budget_test`, `n6_budget_test`, `n7_money_in_test`. No synthetic test covers Budget
  today; new synthetic tests: the no-balance sentence and hidden fund-request print, the balance read only from the
  stored budget, the company's own bank label, and payments counted up to the balance date (done in the code, but no synthetic
  test covers it). Click-through: a budget print.

**Slice 8 done (20 November).** **Payments › Budget** (`pages/budget.js`) follows Budget.dc.html: the head (Payments, "Budget for <month>", the company and its bank, the payroll month it covers, Excel, Print budget), the bank balance card (the bank named from the company's own account, the date and balance boxes saving on the stored budget when you leave them or press Enter, with Saved, the "Enter the date this balance was taken" and "As at today … Use <date>" notes), the figures (balance, still to pay, funds to request, already paid, other currencies), Budget vs paid, Budget lines (edited in place, Select all, Delete selected, Add line per currency, the not-linked note, History, 25 at a time), Paid but not in the budget, Budget against paid, Already paid (in the balance) folded on a button, the estimate help card, the not-set-up banner with Set up budget and its read-only list, the month-not-set-up card, and a print preview (the budget, or the fund request while there is a shortfall). **Server (section 4.3):** `budget.balance_of` and `budget.funds_to_request`: the balance is read only from the stored budget (a month with none has no balance) and the funds to request are `None` while no ringgit balance is entered, never worked out from a blank as 0, and `None` too when the page is at another date than the balance's own (`budget.balance_for`: a Next up link as at today never sets the balance of another day against what is left today; the page, its print and the Excel say "the balance is for <date>; open the budget as at that date to see funds to request"); `/api/budget` gives `balance`, `funds_to_request`, `bank` (`budget.bank_account`: the company's cash book account when in ringgit, else its first ringgit account in use, with its other-currency accounts) and `today`; `sums.<cur>.paid_by` (paid against the budget by the balance date, by the rule `line_left` uses: bank lines dated by then for a payment paid in parts). `bank` names a stopped ringgit account as stopped. The page shows "Enter the bank balance to see funds to request", hides the fund request print and prints "not worked out, bank balance not entered"; the fund request print lists only what is still to pay, so its total is the Still to pay figure. `localStorage` is gone from `budget.js`, and the Overview no longer sends `as_at_<id>` (the server takes the date kept with the budget; the parameter stays for tests). A balance a browser kept before slice 8 goes across to the stored budget once (`core/legacy.js`, with its date as kept, never today in its place) and leaves the browser; a month not set up keeps it until its budget is. A balance saved with no date leaves the date empty until one is entered; Saved shows only once the server took the save; Enter saves once. Each currency's table shows 25 lines at a time on its own; Select all and Delete selected take the lines shown only; the payment picker shows each payment's amount. The worked-out list moved to `budget.worked_out`; `/api/export/budget.xlsx` now exports a month with no stored budget too (the worked-out list), and both sheets carry the bank account, "Not entered" and the funds to request. **Payments › Recurring** (`pages/recurring.js`) follows Recurring.dc.html: the head with Excel (new `/api/export/recurring.xlsx`, every field, types in Setup's words, bank details masked to the last 4 as the owner chose on 20 November) and Add recurring payment, the search and count, Show stopped, Show deleted, the type filter (Setup's labels, with counts), the table (25 at a time, empty and no-match states), Add to <month> on a row not in the month (a stopped one too, under its Stopped pill: nothing else can add its last payment), and the form in the board's order with its own checks (Required, hints, fields marked in red). Salary advances stay in the form until slice 14. The "best done on a computer" note (`desktopNote`, `core/states.js`) shows at narrow widths above the budget tables; Recurring keeps the narrow layout; no sideways page scroll at 375 px (checked). New synthetic test `budget_recurring_test`. **Departures:** the balance box is off until the budget is set up (the stored budget is the one place it is kept), where the board lets it be typed before set-up; the recurring form stays in the side panel (dialog) rather than the board's panel beside the list, keeping its unsaved-edits guard; Budget against paid keeps today's SVG chart, without the board's sort buttons and links; Start date and Last day stay on salary rows (the staff records come with slice 12); the Approval column and section (slice 11), Staff on this row (slice 12), the advance pointer to HR (slice 14), the payroll switch-over notes (slice 15) and money in on the Already paid card are not built; the print's "Prepared … by <name>" has no name until sign-in (slice 16); Add to <month> stays on a stopped row, where the board leaves it off (kept: nothing may be lost). Local `n9_reports_test` was updated for the new export but needs `samples/` in its folder to run.

---

**Slice 9 · Admin** (L, reviewed and merged in two halves)

- **9a Setup** (`slice-9a-setup`). **Boards:** Setup.dc.html, SetupNav.dc.html, SetupCompanies.dc.html,
  SetupChart.dc.html, SetupParties.dc.html, SetupTypes.dc.html, SetupRequired.dc.html, SetupChecklist.dc.html,
  SetupMatching.dc.html, SetupGeneral.dc.html, SetupMove.dc.html, FirstRun.dc.html.
  - **Screens.** The Setup menu (the HR group appears with slice 11), the shared list toolbar and record dialog (Where
    used, Stop / Use again / Delete with a reason), Show deleted and Put back, Paste a list, Move setup. Matching words
    hidden for a Kept here company. Company labels "Kept in SQL Account" / "Kept here". First run: the welcome page
    for an empty install, using the existing setup-file import, with "Where are the books kept?".
  - **Server work.** The Setup fixes in 4.1. First run needs no new route.
  - **Waits for stage 2:** SetupRequired's "posted here" payment-voucher box for a Kept here company. In its place the
    payment voucher is required only where the company's rules say so today, with no "posted here" choice.
  - **Phone note:** none; Setup keeps today's narrow layout (the 520-pixel form rules).
  - **Checked by:** synthetic `setup_test`, `types_test`, `parties_test`, `masters_equivalence_test`,
    `stage1_leftovers_test`, `seed_names_test`; new ones for each Setup fix in 4.1.

**Slice 9a done (21 November).** **Admin › Setup** follows the Setup boards (`pages/setup.js`, `setup-paste.js`, `setup-checklist.js`, `setup-reminders.js`, the Show deleted code in `pages/trail.js`, and the new `pages/firstrun.js`). **Menu:** drawn from the server's groups (`masters.types()`: `groups` keep their shape; each section also carries `glyph`, `intro`, `field_groups` (the groups of its record dialog), `stop_note`, `use_note`, `delete_note` and, for Recurring payments, `link_note`; `sql_only` names the groups for a company Kept in SQL Account). Recurring payments is a link to Payments › Recurring (its old address `#/admin/setup/payees` opens that page); the Matching words group is left out of the menu of a company Kept here, an old link shows "Matching words aren't used for <code>", and switching company to one Kept here from Matching words lands on its Overview with the toast; a group the server adds with slice 11 (HR) shows with no change here (a test adds one). **List:** the head (group, section · company, sentence, Paste a list, Add), tab strips for Payment types | Document types and Chart of accounts | Customers and suppliers (with counts), the toolbar (search with count, Show stopped (n), Show deleted, Tree / Flat list for the chart), rows with a sub line, Used by and status, the three empty states with their action (none yet, only stopped, no match), and 25 rows at a time with Show 25 more (the many-rows state the boards draw none of); a company's list has the Books column and the labels Kept in SQL Account / Kept here; a per-company section follows the top bar's company (the company buttons on the page are gone). **Record dialog** (the New payment dialog's frame; it fills the screen under 700 pixels and its fields keep the 520-pixel rule): the fields in the boards' groups, Required and Can't be changed tags, ticks as check boxes, an error summary and each field's message, Where used, In use with Stop using / Use again / Delete (each opens the reason box in place with the section's note; a refusal shows under it with "Nothing was changed."), the company's Printed invoices and Printed company names (only for a company Kept in SQL Account, each with a link to its page), and History. **Show deleted** is a table (name, when and entry, by whom, why, Put it back and History, or why it can't be put back); **Put it back** is a dialog (what was deleted, that it comes back as it was, a required reason). **Move setup** has the board's Export and Import cards; its Everything sentence now names the statutory accounts, what the printed invoices need and the printed company names. **First run** takes the Overview's place while the install has no company, with no menu or top bar: Import a setup file (the same file, checks and counts table as Move setup, one function), Add your first company with Where are the books kept?, and What comes next (open once a company is in, until Open Overview). **Counts** come from the setup file: a stopped record is in the file and counted, a deleted one is gone; the preview also counts the starter checklist an import gives a company with none in the file (`setupfile._Import.more`), so what First run says it adds is what Move setup says the install holds afterwards (a test imports a file into a fresh install and compares both, figure by figure). **Section 4.1 fixes:** Printed invoices and Printed company names are left out of a Kept here company's dialog (see Review fixes for the names it may still hold); Open Setup from a print note opens that company's own dialog (`goSetupRecord`, address `#/admin/setup/entities/<id>`); the Everything sentence. Required documents has no "posted here" box (stage 2): for a company Kept here its note says the Payment Voucher, Journal Voucher and Official Receipt are issued by SQL Account, so they are not asked for while the company is Kept here, and the table greys them (changed in review round 1: the first wording said the voucher is required where the rules say so, which the server does not do). **Departures:** Required documents, Monthly checklist and Joiner and leaver reminders keep today's tables and side drawers under the new head (not the board's matrix and dialogs); Matching words stay three menu sections with the Order field (no Move grip, no "Try a voucher description"); General settings keeps its form (no Saved / Unsaved chip, day stepper or "This PC only" card); History in the dialog is today's trail view (not the timeline with diff toggles); Paste a list stays the wide side drawer; no Undo on any toast or on First run's note (slice 10); no HRDF or Runs payroll fields on Companies (slice 15) and no Needs approval on payment types (slice 11); First run's header has no name or Sign out (slice 16) and its import reason is optional (a default is sent; the server asks for one); the breadcrumb of the Matching words card names the section. **Tests (final counts after the review rounds):** new `setup_page_test` (185 checks: the server's own answers drive the page script in Node), `setup_records_test` (127: the groups, Where used, Stop using / Use again / Delete with a reason, Show deleted and Put it back, the counts of First run and Move setup, the GL code rules) and `start_test` (24: the app's start and its Try again), with `synthetic_tests/flags.py` as the shared keep-going helper; two older tests changed: `topbar_test` (the switcher rows show short names: one check rewritten, two added) and `budget_recurring_test` kept its count of Required tags by a class on the reason box's tag.

**Review fixes (21 November).** Add customer or supplier no longer refuses an empty Words in SQL descriptions: an optional words field left empty is stored as no words, on add and on edit (a matching-word rule still needs its words). Where used (`masters.USES`) now lists every table that refers to a company (printed company names, SQL journal lines, SQL account fetches, documents and lines, opening balances, MyInvois documents, payroll workbook checks), a bank account's confirmed pairs and the statutory accounts that name a GL account, so Delete is not offered and then refused; a delete that still meets a reference says "It is still used by other records, so nothing was deleted. Stop using it instead." and changes nothing. A company switched to Kept here still lists the printed company names confirmed while it was Kept in SQL Account (only them, with Remove and a sentence that they are not used now), so the export's "Remove the name in Setup › Companies" is true. The stopped note shows once. First run counts the install as ready only when a company exists after the records are read again: a file of rules alone leaves the page, with a note ("Rules imported. Now add your first company.", no Open Overview, steps still grey); the banner says how many companies came in and mentions stopped ones only when there are some; a step with no address of its own is grey, never "#/"; a network failure leaves the page usable with what was typed. The Setup menu scrolls in its own frame when taller than the window. Rows shown by Show 25 more stay shown across a redraw and start again with another section or company. An arrow key on a tab strip keeps the focus on the tab chosen. A second Enter while a change is being made sends nothing; Enter in the Put it back reason puts it back. The old address of Recurring payments with no company opens the first section. Open Setup › Bank accounts in a company's dialog opens that company's accounts. Required documents for a company Kept here says which documents SQL Account issues (the server leaves them out for such a company) and greys them in its table. Stopped notes say "company switcher" and "Everything recorded stays"; Statutory accounts names Accounting › Statutory payables. Move setup's Export buttons say "<file> is downloading. It is noted in the audit trail." and, right after an import, its card links to the companies it added. Show deleted names a company as CODE · Name and a chart account with its code, under the section's own words (Filing words, not SQL filing words). Each fix has a check in `setup_records_test` or `setup_page_test` that fails without it (both run with `HRP_KEEP_GOING=1` to list every failing check; at that time the company's Short name was shown in no place outside Setup: round 7 put it in the company switcher, see there). **Round 2 (22 November).** The rows Show 25 more showed start again with any other section (also one that is no list), with a changed search and on leaving Setup (`setupLeft`, called by `applyPlace`); the Setup menu keeps its scroll when the page is drawn again, scrolls its item on show into view and takes the focus after a click or Enter on an item; every template of the review fixes was checked for unescaped pieces (only the Required documents note had some); Required documents for a company Kept in SQL Account has a check that nothing is greyed; Put it back opened from the audit trail or a History is headed CODE · Name; the printed company names sentence says what they still do (while they stay, no other company can take them); First run, when a write was saved but the records can't be read again, says so with a Try again that only reads; Put it back with the app stopped says so; a link's old address with a record number and no company opens the first section and no record; the link to the companies an import added shows once, right after an import that added one; a chart account named only by an opening balance or a SQL journal line is no longer offered Delete; an empty list is still refused for Salary words and Filing words as for Payment type guesses. **Round 3 (22 November).** A chart account's Where used is counted in one grouped pass over each table for the whole chart (`masters.gl_use_map`, the stored code compared as capitals without padding inside that one scan, never per account), where it had been one scan per account: a chart of 500 accounts with 50,000 journal lines lists in 0.03 s (it took 11 s), pastes in 0.07 s (15 s) and an edit asks what uses an account only when its code changes, once per call (`gl_used`, existence only), with a speed check and a count of the statements that read the journal lines. A bank account's GL code is kept in capitals without padding, on save and on import, and Where used finds one an older record holds padded or in lower case; rows of a second company with the same code, and padded or lower-case codes, are in the checks. A page drawn again no longer moves the window: the Setup menu is scrolled last, once the section is drawn, and only itself (no scrollIntoView). First run, after a second company is saved but not read again, shows only the alert (the earlier Company added note and Open Overview are gone), which takes the focus, and its Try again button keeps it. A fresh page (the menu's Setup item, a record's address) starts Setup's lists at 25 rows. A record's History key and a list's name are escaped. Put it back with the app stopped says it couldn't load, with Try again. A company Kept here that still holds a confirmed printed name is checked to keep others from taking it. **Round 4 (22 November).** A bank account's GL code is tidied (stripped, in capitals) on save, edit and setup-file import but never refused for its shape, as it was free text before round 3: an install that holds 'Example Bank CA 1' or a 30-character value exports and imports (the values come back in capitals), and a save that posts the old value unchanged with another field is not refused; Where used still finds it through the normalised comparison. (A first design of the redraw that kept a copy of the old section in place was replaced in round 5.) The guards on the chart's work count every table once for the list and the record and are shown to fail when an edit asks per field or the record asks twice, and Put it back's Try again with the app stopped is in the suite (one request, one dialog). **Round 5 (22 November).** A Setup section is drawn again with the page held at its old height (main's minimum height, read before the page is replaced) until the whole section is written, the Show deleted table included (or the read failed), so a short page never clamps the window and nothing old is shown meanwhile; the window itself is never scrolled, except to start at the top when another section or company is drawn (no hold then); the menu gets its scroll back as it is drawn. A draw has a number (`viewSetup.n`): one that a newer draw overtook, or that Setup was left for, writes nothing, no markup, no state, no list to redraw, and never ends the hold of the draw that overtook it (a draw still the latest whose page render() covered with its loading skeleton puts its grid back and writes the section: round 6). Live, with every read of Setup delayed 300 ms and 1.5 s: General settings Save 233 to 232 and 232 to 232; Delete, Put it back, Stop using and Use again in Customers and suppliers after Show 25 more, with Show deleted on and off, left the window exactly where it was; a scroll during a 1.5 s read was kept; the menu never moved; each redraw said its count once. First run's saved-but-not-read note is over once any successful read of the records has happened after the save (`state.metaReads`, counted by `readMeta`), whatever the records list. The bank account's GL code input is a code input (monospace, no spell check, in capitals), and its limit of 200 characters is the length of the code as it is kept, in capitals (round 6: one rule for every caller; round 5 had checked the typed length). **Round 6 (22 November).** A draw that is still the latest but whose page render() covered with its loading skeleton (a read over 0.3 s on arriving from another page, on a company switch, or on the first read of the types) puts its grid back (`setupBox`) and writes the section, instead of writing nothing and leaving Loading until a click (live, with a 700 ms read: arrival drew the section at 766 ms, a company switch at 775 ms). Leaving Setup ends its draws (`setupLeft` makes the number of the latest draw stale and clears main's hold; render() calls it for any page that isn't Setup, as applyPlace does), so the new page has no blank hold and nothing is drawn over it when a read comes late or never (live: the Overview was 1286 px high, as without the hold, while a 1.5 s Setup read was still out); the hold and the grid are inside the try, so a failure in drawing the grid clears it. render() says a page was the last one drawn, and paints an error, only for the current render. readMeta() takes only a reply with a list of companies as a reading: any other 200 is a failed read, not counted and not kept. A GL code is put in capitals and then its length is checked against 200, the one rule for every caller, so what is kept is accepted again (100 sharp s are 200 capitals and round-trip through an export and an import, 101 are refused when typed on the page or sent to the API as a new value; since round 7 a setup file takes up to 600). Every section that reads its own records (checklist, reminders, general settings, Move setup, Required documents, the lists, and the types read at the start) is checked to write no state and no markup when it is overtaken, to leave the hold of the draw that overtook it alone, and to raise nothing and say nothing when an overtaken read fails; the checklist and the reminders are checked to hold the page until Show deleted is written. Show deleted unticked while its table is read draws nothing. HRP_KEEP_GOING is read in one module both tests import (`synthetic_tests/flags.py`), and its check reads the real variable in a new process. Each of these checks was shown to fail when the code it guards is taken out. A live run of General settings Save at 1366x768 with every read delayed 300 ms stayed at 233. **Round 7 (22 November), as it stands after round 9.** Round 7 fixed the six limits that round 6 left; the re-check of round 7 found that its shared-code fixes did harm of their own, round 8 backed out one and closed the holes of the others, and round 9 closed the last (a dialog whose record could not be opened again). (1) `viewSetup` draws a section once more when `render()`'s loading skeleton covered it while its Show deleted read took over 0.3 s. The second draw is made after the first is over, outside its `try` (round 7 made it inside, where a failure of the second draw was taken for an overtaken draw and swallowed: no error, no Try again, a blank section), so a read that answers 500 or an app that has stopped reaches `render()`, which paints it with its Try again; and it is the last: a section is read twice in all, never a third time. Live, with a 900 ms Show deleted read: the skeleton showed from 0.45 s, the section came back at 1.4 s and its deleted table at 2.2 s. (2) One helper, `afterSaved(refresh, reopen, {dialogSaved})` in `pages/setup.js`, follows every change that was kept (a record added, saved, stopped, used again, deleted or put back, Tidy up, General settings, Move setup import, Paste a list, the checklist, reminders and Required documents saves, Put it back in the trail). When the records or the page can't be read again it says "It was saved, but this page could not reload. Try again.", once: on the page when `render({saved: true})` painted it (that page's own Try again is `data-retry="saved"` and says it again if it fails again), else in a toast. There is no global flag any more (`state.saved` leaked to later, unrelated failures; it is an argument of `render()` and a value of the Try again button). The toast's Try again only runs `refresh` again (the reading and the drawing): it never sends the change again, never opens a record again and never closes a dialog. A dialog the change was made in is closed on a failure only when nothing has been typed in it since (an Add dialog left open would add the record twice; what the dialog held when it was saved doesn't count as typed); a dialog with something typed in it, or another record's dialog opened meanwhile, is left alone, and the record's dialog is opened again after a success only if it is still the one on show. A failure to open it again says "It was saved, but its dialog could not be opened again." and closes the dialog if nobody has typed in it since (it leaves a dialog that was typed in, or replaced, alone); an Add dialog that stays open that way is marked saved and refuses a second Add ("This was saved. Close it and open it again from the list."), so it can never make the record twice (`setupSave`). `reloadMeta` no longer swallows a failed read, so the checklist, reminders and Put it back say it was saved too. Live, with the records overview failing once after a General settings save: one PATCH, the toast, and Try again made no write; with the bank accounts list failing once after a delete: the page said it was saved, and its Try again drew the list without the account. (3) `main.js` `start()` catches the failures that reach it: the /api/meta read failing, a reply that is not the records, and `routerBoot` throwing (`openCycleMonths()` wraps its own calls and says a failure in a toast, so a months/open failure never reaches it and the app starts). It draws "HR Payments couldn't start / The records couldn't be read just now." with a Try again (`data-retry="start"`, with a busy state like the stopped page's button), keeps the cause in the console and in Copy details, ignores a Try again while a start is running, and a start that a newer one overtook writes nothing (a late failure of the first no longer overwrites the healthy page the second drew). The address is listened to once. What a failed start leaves: if the records can't be read at all, only the header and the month arrows (the arrows, pressed, give a raw TypeError toast, as when the page was blank before round 7); a first page whose own read fails is painted by `render()` as "Couldn't load this page … Try again" (`data-retry="1"`, which draws that page again), never by `start()`; `start()`'s catch is reached after the records were read only if `routerBoot` throws (a bug in drawing the first page), and then the shell it had drawn (menu, top bar) stays and is live beside "HR Payments couldn't start", which looks half-working but works, and Try again starts the app again over it. (4) A bank account's GL code kept by an older version in capitals longer than 200 (150 sharp s are 300 capitals) is accepted when it is re-posted unchanged (compared in capitals, without the spaces round it) and from a setup file, up to three times the usual length (600) as a hard cap; a value typed or changed on the page or sent to the API keeps the strict rule (100 sharp s accepted, 101 refused), while a setup file's own check takes up to 600 stored characters, so a file refuses only what is over 600. Only `accounts.gl_code` is kept in capitals, so nothing else is widened (a check lists the fields kept in capitals and that every other text field of every kind keeps its limit in a file's check). (5) The company switcher shows each company's short name beside its code (Setup's, else the name without a trailing Sdn Bhd, Sdn. Bhd., Bhd, Ltd or Limited; a name that is only such a word is kept whole), escaped, with the full name in the row's title and for a screen reader; Setup's Companies list says the same on its "Switcher:" line, from one function (`companyShortName`). (6) Round 7's redo in `render()` (draw a page once more when a newer render had finished) is backed out: it was itself an unguarded late painter. The timeline: the Payments register read (A, slow), the Overview opened 0.3 s later (B, fast), A returns and paints over B and the redo reads the Overview again (slow), the user opens the Audit trail (C, fast, correct), and then the redo's Overview draw lands over C, with `state.view` the trail and the Overview on show. `render()` leaves a page that was overtaken exactly as on 616d2dd (it returns whether it drew, for `afterSaved`). Checks over rounds 7 to 9: `start_test` 24, `setup_page_test` 137 to 185, `setup_records_test` 115 to 127, `topbar_test` one changed and two added. **Guarded by a check that fails when its fix is taken out** (shown against the previous commit's code, or by removing the fix): the second draw (twice, a 500, a fetch that rejects, a runaway fails fast), every flow's "it was saved" (said once, Try again reads only, opens no record and closes no dialog), the dialogs (typed text kept, another dialog kept whether the re-read fails or works, a clean dialog closed, the re-baseline after a save, a dialog that can't be opened again closed or kept, an Add that can't add twice, a Try again that fails again), no leak of "saved" into a later failure, no redo in `render()`, `start()` (busy, an ignored click, a start overtaken in its read, in its months and when it ends late, the cause, `routerBoot` throwing), the short names in the list and the switcher, and the GL limits. **Guarded by checks that pass on the previous code too** (they confirm what was already right): the longer limit reaches only the GL code, a normal render draws once, a failure after Try again says what it said. **Covered by a live check only:** the look of the switcher with and without a short name, the busy Try again and the error cards as drawn, what a failed start leaves on screen, the timing of the second draw (skeleton 0.45 s, section 1.4 s, table 2.2 s), and the real dialogs' own inputs (the tests' stand-in builds its inputs from the dialog's HTML). **Known limits left:** (a) Another page's slow draw can paint over any page, Setup included (a page draws into the page whenever its read comes, even if the user has gone on). It needs a shell-level fix, not a Setup-only one: every page draw must know it was overtaken (a render number checked before it writes), as Setup's draws do for themselves. (b) Bank, Books, Customers and suppliers and Statutory payables are left on the loading skeleton when their read takes over 0.3 s on a fresh arrival: `render()`'s 300 ms skeleton replaces the shell they already wrote and their fill goes into a detached body. It is older than slice 9a (it is on 7441bb5), needs the same shell-level fix, and will matter on a hosted server. (c) Write-then-reread flows outside Setup still say "Nothing was changed" when the write was kept and the read fails: the payment dialog and register (`pages/payment.js`), the company page (`pages/company.js`), Recurring payments (`pages/recurring.js`), the SQL import page (`pages/sql.js`), Bank (`pages/bank.js`), Budget (`pages/budget.js`), the audit pack (`pages/packcheck.js`), the audit trail's accept (`pages/trail.js`) and the click handlers in `core/events.js` (month set up and reopen, documents, SQL links, checklist ticks). They are not changed. (d) The short-name switcher is an open decision for the owner: CompanySwitcher.dc.html and Topbar.dc.html show the full name in each row, SetupCompanies.dc.html says the short name is shown in the switcher's list. It is left as built until the owner decides; to show the full name again, pass `x.name` instead of `companyShortName(x)` as the third argument of `row(...)` in `tbCompanyHtml` (`core/topbar.js`), and Setup's "Switcher:" line is then not true and goes (`SETUP_SUB.entities` in `pages/setup.js`). (e) `api()` turns a 200 reply whose body is not JSON into `{}`: the list sections then show "HR Payments isn't running", and the checklist and reminders pages paint empty with no error. (f) The top bar's month arrows still raise a raw "Cannot read properties of null" toast while the first start has failed (a guard in the month handler would fix it). (g) A network failure at start shows the generic "couldn't start" card instead of the stopped page's text (double-click Start HR Payments.bat). (h) Keyboard focus after a failed Try again at start drops to the page. (i) Text typed in a dialog during a slow, successful re-read is lost when the dialog opens again (typing within the re-read's time, normally well under a second). (j) After a saved change whose dialog can't be opened again, the dialog is closed when `typed()` sees nothing typed, but `typed()` does not count a reason half-typed in the Stop using / Delete box (`mayLeave()` does), so that reason can be lost without a Discard prompt: it needs the save's re-read AND the record's read to fail within the same moment. The fix is one line (`typed()` should also test `reasonTyped()`) with a check. (k) The Monthly checklist and Joiner and leaver reminders Add dialogs have no saved marker like `setupSave`'s: after a failed re-read a typed-in dialog can add the same item twice (the server refuses a duplicate title, but a changed title would add a second item). (l) Found by the last re-check and older than round 9: typing in an Add dialog while its POST is still in flight loses that text silently (it becomes the clean baseline); closing an Add dialog during a slow POST or read and opening another one can let the saved record's dialog replace the new one; a programmatic second submit during a slow POST (not reachable by a click or Enter) makes a second record. **Fixed in slice 9c: (j), (k) and (l).**

**Slice 0g done (26 November).** Known limits (a) to (c) and (e) to (h) above are fixed. **Changed:** every page, and every part of a page, that waits for the server is a numbered draw (`core/page.js`); once a newer one is asked for it writes and says nothing, and nothing is drawn again by itself. Setup uses the same number. Of two dialogs being read, the one asked for last is shown, and a save answered after its dialog was closed leaves the next dialog alone. When the page can't be read back, only the dialog a change was sent from is closed, and only with nothing typed in it and no file waiting there; a change made on a page, or by a message's Undo, closes none (Setup's record dialogs keep their old rule, see the limits). A Try again on the saved message that fails while a dialog covers the page brings the message back. A line added to the budget is said to be added as soon as the server keeps it. A bank, payroll or Books read-back draws its part directly only on a page drawn whole, and otherwise reads the whole page again; a result that goes onto a page (the auditor package's link, the trail check's, a payroll or pair refusal, a backup's, the document check's) is written only onto a page drawn whole, and is otherwise said in a message, as an SQL import's is when its reading back is overtaken; an e-Invoices zip that couldn't be made is said in a message too when its card isn't on show. A filter or tick of the audit trail, or the date of a budget not set up, picked on the page still on show while it is read again, is kept and read by that page's own draw before it writes (the audit trail's Export link follows its filters and tick at once). What follows a link or a button once its page is drawn (a Setup record's dialog, Add company's form, the focus on the backup password) waits for the page, also when a late change's reading back asks for it again, and is dropped once you have gone elsewhere or asked for a dialog; a link to a bank month's lines to explain and a Next up row's budget day are kept until they have been read, and are dropped, with a link's marks, when another company is picked on the page's own company buttons (a day and marks also by a month arrow; the lines to explain stay for the month it goes to). An SQL import's result is dropped as soon as the SQL import page is arrived at from another page or company, so a late change's reading back that overtakes the arrival doesn't bring it back. A payment's upload with no clear answer reads Not known if added on its row; when the rows are gone by the time the uploads and their reading back are over, a message names the files not added, the refused ones apart from the ones it isn't known about. The loading skeleton comes only while the new page has written nothing. "It was saved" is one shared helper (`core/saved.js`); its Try again only reads. "Nothing was changed" is said only after a refusal; otherwise the change's words say it isn't known whether it was saved. A backup that can't be made is now answered 409, not 500 (`hrp/app.py`: no file is left), so the page says only the server's words. A bulk action or upload that got no answer with the app stopped leaves the stopped page and its steps, saying the same in place of "nothing was sent or saved", also after Try again. SQL's Take it for says the server's reason when the Fetch after it is refused. A 200 that isn't JSON is an error. The three start problems are fixed. **For a new page:** wait with `page.read`; call `page.check()` after waiting for another draw and first in a `catch`; add it to `PAGES` in `page_load_test`. A change sent from a dialog gives `afterSaved` that dialog (`here: dialogHere()`, asked before it is sent), and what draws a part the page's draw writes too (unless it paints its own failure there, as a Books report does), or writes a change's result into the page, does so only while `pageWhole()`. **Tests:** new `page_load_test` (slow reads, pages opened out of order, a failed read-back after each change outside Setup; Setup's are in `setup_page_test`). Its checks were shown to fail on the old page script or with their fix taken out, apart from a few that only confirm what held already; review round 1's checks were shown to fail on the script as it was before that round, or with their one part of the fix taken out, and round 2's (part E) were shown to fail on the script as it was before that round, apart from seven that only confirm what held already; each part of that round's fix was also taken out on its own, and a check failed. Round 3's (part F) hold the same way for each part of its fix taken out on its own (the backup's with the server's old 500), apart from those that only confirm what held already. `start_test` and `setup_page_test` changed where the behaviour is meant to change; `bank_rec_page_test` now lets the app's own start finish first. **Known limits left:** no live click-through with slow reads yet (the checks use a stand-in page). While the next page is read, the old one stays (dimmed, except on a month change) and can be clicked. If the day's automatic month set-up runs and the page then fails to load, it still says "Nothing was changed." Setup's own saves answered late can still close or replace a newer dialog (part of limit (l)). Some one-click actions that get no answer still show only the browser's or the server's own words in their message, without saying it isn't known whether it was saved (older; Confirm all matched or setting up a month, for example, and Create payments for all with the app stopped). Older: two quick clicks can send an Explain a line choice twice during a slow save, or open a document's lines twice. An upload's Retry after no clear answer sends the file again without looking whether it was kept (its row says to check the payment's documents first, and the server does not refuse a second copy). A payroll check chosen with its Show button, and the date of a budget not set up that was picked before the page was asked for again, go back to the latest check and the usual date, as on any reading of the page. Limits (d) and (i) to (l) are unchanged (9c has (d) and (j) to (l)).

**Slice 9c done (27 November).** The five points of the spec. **Switcher:** full company names; Setup's "Switcher:" line is gone. **Matching words:** the payment type guesses and filing words have a Move grip (drag, or pick up and move with the arrow keys), saved as the Order field in one audited change (`POST /api/setup/<kind>/order`, refused if the list changed since it was read). A drag brought back to the order on show as it was when the rule was picked up puts every rule back where it was then, hidden stopped ones too, so it sends nothing; **Try a voucher description** is answered by the same server matching that adds an SQL voucher. A rule picked up goes back when a dialog opens over the list (a click on a row, a rule's name or Add), so it is never held behind it; if it had been moved, a message says its new place wasn't saved, as it does when the same list is drawn again under it. Tab drops a rule, and so does the focus moving to another control of the list's page that opens nothing over it (the search box, Show stopped, the Try box). A click on a plain place, the heading, the Setup menu, the side menu, the top bar or a message doesn't drop it: nothing is sent, the rule stays held (Escape puts it back), and opening another page drops it unsaved. After a refused or unanswered move, and a section drawn again while a move was saved, the focus goes back to the grip or name that had it. **First run:** the import reason is filled with "Started this install from <file name>." **Limits (j), (k), (l):** a half-typed reason counts as typed, the checklist and reminders Add never add twice, and a Setup save answered late keeps what was typed since, leaves a newer dialog alone and is sent once. **Required documents** is now the board's grid (`pages/setup-required.js`; the table and side drawer are gone): payment types down, document types across, for every company or one. Clicked boxes are marked until saved; one **Save from <month>** with one optional reason sends only the changed types. Server: the old one-type save is unchanged; the same route also takes `changes` for several types, each checked as a single save is, in one transaction and one audit entry with a line for each type, all or nothing, with a preview that keeps nothing. It is refused (409) if the records are no longer what the page showed, and a company must be named or null (anything else is refused, never read as every company). `GET /api/setup/required?month=` adds what each type needs in that month. As a one-type save always has, a save from a month **replaces that type's later sets**; the grid says so before Save. A company's new set also runs on past a month it was to follow all companies again from (so that return is lost) and past their later sets; both are said, and the view's `returns` and `every_later` (the later months every company's set changes, for a company whose set in force isn't its own) are part of the 409 check. So is `other_later`: for a type with no set in force, the later months from which what Other gives it changes (a company's own Other or every company's). A new set of its own stands over each, so for one company the grid says that the change through Other is done away with. For every company the grid also names each company with its own set, with its months (`own_in` spans), and says when the change reaches it all the same: before an own set that starts later, between two, or from the month it follows all companies again. For every company, a type that follows Other also names each company in use that needs its own Other list for it, with the months (`other_own_in`: no set of the type, its own or every company's): a set for every company stands over a company's own Other, so the save gives that company the new set instead. It also says types that need what Other needs, which types get a set of their own (for one company, or, for every company, one that needed what Other needs, which later changes to Other then no longer reach), and documents no longer in use that will be left out. A type to follow all companies again that then needs what Other needs shows Other as the same save leaves it. Boxes ticked on a row before Follow all companies again are kept for Keep its own set (they go, and it is said, if the company's own set goes meanwhile). A row's document count leaves out SQL Account's documents for a company Kept here. Column headings and type names have the board's glyphs (one added in Setup: the document glyph; under 700 px the type's glyph is left out). Every way off the grid, and changing For or the month, asks **Discard your changes?**; boxes never carry over to another company or month. A page read again keeps the boxes, takes the others from the records and names any ticked row that moved. A refused save keeps boxes and reason; a saved one that can't be read back says it was saved. After a save, saved or refused, the focus goes back to what had it on the grid (else Save), never from anything else. A save refused or unanswered while **Leave while saving?** is up is said in a message if you choose Leave; so is a refusal of a Setup record dialog's Save or reason box that arrives under its **Discard your changes?**, if you discard. For a company Kept here, SQL Account's documents are greyed and can't be changed (the old drawer let them be ticked). **Not as the board draws:** no "posted here" box (stage 2: nothing posts vouchers yet, and a company Kept here isn't asked for them); the approval marker says the form is uploaded by hand until Approvals (slice 11); no Payment types / Document types tab strip on this page (it stays its own menu section); the leave question is the app's dialog, not a strip on the page; a change of month asks too; no Undo (slice 10); columns are every document type in use; added: the reason box, the lines saying what a save also changes, "Changes from <month>" under In force (the first later month another set is in force for the row, its own, every company's or Other's: the view's `changes_from`; for a type to follow all companies again, as it is once it does, `follow_changes_from`, and left out where it would then need Other and the same save changes Other; for a row with no set of its own in force it is also left out once a box of it is ticked, when the same save has Other follow all companies again, and, with a box of Other changed, where the month is one of `other_later`), and Keep its own set. Matching words stay three menu sections. **Tests:** new `matching_words_test`, `required_matrix_test` (the server) and `required_matrix_page_test` (the page script on a stand-in page, every request answered by the real server); new checks in `setup_page_test` and `topbar_test`. The new checks were shown to fail with their part of the code taken out, apart from some that only confirm what held already. Changed where behaviour is meant to change: `topbar_test` (full names), `setup_page_test` (no Switcher line; the greyed documents are boxes, not chips; the re-read-fails flow saves through the grid), `setup_records_test` (wording). **Review fixes, round 1:** the points above on the months of companies' own sets, Other under Follow all companies again, kept ticks, the count, `every_later`, the line for a type that followed Other, the glyphs, refusals said after Leave or Discard, and a picked-up rule under a dialog; each with new checks, shown to fail without its code. **Review fixes, round 2:** "Changes from <month>" follows what is in force (before, it read only the scope's own sets, so a change through every company's sets or through Other was missed or given a later month); the focus after a save and after a refused move; and which focus moves drop a picked-up rule (before, any control or the page itself did, so a click on a name, Add, a menu, or a plain place once a dialog had been closed could save a half-made move); each with new checks, shown to fail without its code (the stand-in's new mouse click moves the focus first, as a browser does; `matching_words_test`'s check of leaving the grip now moves to the search box, not to a rule's name). **Review fixes, round 3:** the points above on a change through Other done away with (`other_later`, its line and its part in the 409 check), companies that need their own Other for a type (`other_own_in`), "Changes from" on a row with no set of its own, and a drag brought back (before, it could leave the rule the other side of a hidden stopped one and save that); each with new checks, shown to fail without its code, apart from two that only confirm what held already (a drag taken further on saves as a straight one does, and what is saved once the refused change is sent again). `matching_words_test` and `required_matrix_page_test` no longer hold answers back for a set time: the probe holds each and lets it go itself. Before, correct code failed some of their checks when the server answered 150 ms late (the first) or 400 ms late (the second); both now pass at those delays. **Known limits left:** A row with a box ticked shows "Changes from <month>" as the records have it (the lines above the grid say what the save replaces or stands over), except a row with no set of its own in force. `other_later`, like "Changes from", counts each month another set of Other takes over, also one that asks for the same documents. in the payment and New payment dialogs (not 9c's pages), a refusal that arrives under Discard this payment? or Discard your changes? is still lost with the dialog if you discard. A row with no set of its own and no box changed shows Other as saved while Other has boxes not saved (the line above the grid says the change reaches it). A save for every company isn't refused when a company's own set, of the type or of Other, was added or ended after the page was read (nothing of the company's is written; the line above the grid is then out of date). No live click-through, so the real look of the grid, grip and menu, dark mode, narrow screens and sideways scrolling, real focus, drag and touch, and screen readers are unchecked. Closing or reloading the tab doesn't warn about unsaved boxes (the app guards this nowhere). The month list goes back two years when nothing is filed (or to the earliest dated set) and a year ahead; the old box took any month. Taking Payslip off Salary or Director allowance also makes the Overview show those payments' amounts on their own (as before; the grid doesn't say so). A drag doesn't scroll the page at its edge; until a words list has been moved once, a rule's Order can differ from its place; a reason half-typed in a Setup dialog is dropped when a good reading back reopens it.

**Slice 9b done (4 December).** **Admin › filing** follows AuditPack.dc.html, AuditPackBooks.dc.html, AuditTrail.dc.html and Backup.dc.html. **Audit pack** (`pages/audit.js`, rewritten): the head (Audit pack · CODE · month, Filed chip); a filed month's banner with Reopen and, until an encrypted backup has been made since the filing, a **Next step** card (Go to Backup, the focus on the password); the phone note; **Before you print** in the board's groups (bank statements, payments not complete, checklist documents missing, checklist items not done, paid not in SQL, files that won't print), each line a button to the screen that fixes it, Ready to print once clear, folded away under one line for a filed month; **Build the pack**: whether a pack is built and up to date, the Include payslips switch (off, Not used), what SQL prints instead, the build with a progress bar and a line naming how many documents go in, Excel report, Auditor package (asks first: it holds staff pay, bank and ID details); the last build's result stays under the button for its company and month until the next build (Open PDF and Check this pack; the auditor package's files left out, each named with what it belongs to; a failure in the server's words with **Open <payment or item>** for the file that stopped it and Try again); **Printed and filed?** (Yes, mark month as filed / Not yet, then a short line); Recent packs; **Books pages in the PDF**, a panel that reads what the pack's three books pages would say now. Mark as filed asks with what is still open, then offers the encrypted backup. **Check this pack** (`pages/packcheck.js`): the verdict, what built it, its own trail entry and each change since in groups, each with **Open in the audit trail**, which opens the trail on that entry (`?entry=`, a new route parameter). **Audit trail** (`pages/trail.js`): the status panel (needs attention with each reason and what to do, never checked in full, or intact with the day of the last full check; the changes made outside the app as a counter that goes to the reason box), the check's result kept on the page until the next check (Everything checks out, Checked with changes to review, Problems found, The check didn't run), the **Record** filter, chips with Clear all, an empty state with Clear all filters, the bank details switch with On / Off, the count, and Declared, not verified beside the names; an entry opened says Sealed late when it was. **Backup** (`pages/backup.js`, rewritten): am I backed up (today, recent, stale against the reminder in Setup, never), the encrypted backup with the two rules ticked as the password is typed, a strength meter (guidance only: 12 to 15 characters OK, 16 to 19 Good, 20 or more Strong), Show passwords, the result in the card with name and size; on this PC only behind a question; the documents check naming each file missing or changed since upload; the activity log with Who; the backup folder; **Recent backups** (the last five from the trail, each with encrypted or not, size, copied to, and whether the file is still on this PC); Restoring. **Server:** `auditread.RECORD_GROUPS` and the trail's `rec` filter (each kind of record with its logged reads and exports: Payroll checks and Months among them), `labels.records`; the status's last full check gets its time; `/api/activity` gives who; `/api/integrity` says missing or changed and when it ran; `/api/backup` returns the name and size; new `GET /api/backup/status` (from the trail's backup events, `auditread.backups`); a pack that can't be built is refused with where to fix it (`auditpack.PackError`, payment or checklist item, by id and title); the auditor package returns the files it left out; `/api/audit-readiness` gives `documents` and `backup_after_filed`; new `GET /api/audit-pack/books`; the books pages of a company Kept here say so. `api()` errors carry the refusal's fields (`core/base.js`). No migration. **Departures:** the progress is a moving bar and a line, not a count (the server builds the pack in one request and says nothing until it is done); no HR pages, approval names or payslips in the pack (later HR slices; the payslips switch is shown off and Not used); no Declared, not verified chip on the Audit pack page (it names no approver yet; the trail has it); a filed month's Before you print says what is still open now, not as at the filing; the trail's switch says "Show bank details and account numbers" (pay is not masked in the trail, so "and pay" is left out) and the IC-masking sentence is left out; the Record filter's HR groups (Staff, Leave, Claims, Users) wait for their slices, and it adds Checklist items, Budgets, SQL and the books, Packs backups and exports, Setup, Settings, Put back and Audit trail; Sealed late is explained in the opened entry rather than in a separate toggle; the books pages are an in-page panel without page numbers; the Audit pack page's own company buttons are gone (the top bar picks the company); Recent backups don't name the filed month a backup followed; results (a build's, a check's) are kept in memory while the app is open, not in the records; no Undo (slice 10); Setup › Statutory accounts, Books and Next up are not touched (slice 7). **Tests:** new `trail_filters_test` (13 checks), `backup_extras_test` (16), `audit_pack_extras_test` (12) for the server, and `filing_pages_test` (49: the three pages' scripts on a stand-in page, every request answered by the real server, the build failure forced by the test). The three server tests fail on main's server at their first new field or route; 47 of the 49 page checks fail on main's page script (the other two only say the script ran and left no promise unheard). `page_load_test` changed where the behaviour is meant to change: a backup's result, a refused or failed backup (now with its Try again) and the document check (now under its own button, in `#docOut`, each file on its line) are read from the markup the page writes, and the audit pack's refusals from `#packOut`'s markup; the checks themselves say the same as before (the audit pack's draw also copes with a packs reply that is not a list). **Known limits:** the progress is not counted; backups made before the trail recorded backups are unknown to the status and Recent backups; Next up's backup row (`hrp/nextup.py`, slice 7's) still counts any backup in the activity log, so it can say a backup was made while the Backup page says no encrypted backup yet; a backup's or document check's result shows only while the page is on show (else a message). Looked at once in a browser on made-up records (dark at desktop width: the build, its result, Check this pack, the trail check, the password meter; light at 375 px: no page wider than the screen); not compared with the boards side by side, and no screen reader or keyboard run. **Review fixes, round 1 (4 December).** The trail's Excel export starts at the entry the trail was opened on, as the list does (`auditread.export_rows` began at the newest entry, so it held newer entries than the list). The Next step's lookup of the trail row that filed the month is this company's month's (it matched the filing time alone, so another company's month filed in the same second could be taken); with no such row, a backup counts only from the second after the filing, compared to the second (milliseconds against seconds took one made in the same second, just before, as after). The trail opened on an entry clears the filters left from before, once for that entry, so none of them hides it; filters picked after that stay when the page is drawn again (and the filters' All option is no longer marked chosen beside the one picked). A build that fails while the Audit pack page is being drawn again is said once, by the page's draw, with a message only if that draw isn't shown. Checks: `trail_filters_test` (the export opened on an entry), `backup_extras_test` (two companies filed in the same second; a filing with no trail row, a backup in the same second and the second after), `filing_pages_test` (leftover filters, a filter picked there, a failure during a redraw); each fails on b9fb16f's code.

**Wave 3.2 follow-ups (4 December 2026).** Five changes the owner approved after slices 7 and 9b. **Kinds that don't apply:** a company says whether it is registered with HRD Corp and whether zakat is deducted through payroll, as one setting, **update 46** (`entities.statutory_off`, the kinds by key; empty for every company, so every kind applies as before; `statutory.not_applying`, `applies`, `set_not_applying`). The switches are **What applies to CODE** at the top of **Setup › Statutory accounts** (a tick each, an optional reason, Save; `GET`/`POST /api/statutory/applies`), not Setup › Companies as BooksStatutory.dc.html's note has it: the board's HRDF registered there belongs with the levy rate and HRD Corp number of the HR slices, zakat has no place on Companies, and Statutory accounts is where the accounts the switch stands in for are chosen. Unticked, Statutory payables' card says HRDF **Not registered** or zakat **Not used**, with why and no Go to Setup; no account of that kind is suggested; it is never a problem or a Next up row. The safer of the two choices for a kind with an account: refused, never hidden while it is checked. It can't be unticked while it has an account in use (the account is named; stop it first, its history stays), and Setup refuses an account in use of a kind marked (added, used again, its kind changed to it, put back). The change is a change to the company's record, so the trail keeps it with its reason and route, and the company's History names it "Statutory kinds that don't apply". **Zakat in Next up:** rule 14's zakat rows carry no amount or currency and their words none either ("Zakat for March 2026 isn't paid in full."), as net pay's; Statutory payables keeps the amounts; EPF, SOCSO, EIS and PCB rows are unchanged. **Any backup counts:** an unencrypted backup writes the same trail event as an encrypted one (with `encrypted` false), so the trail's backup events are the one source: `auditread.last_backup` gives the Backup page's status (`/api/backup/status`'s new `last`; state and days from it), the Audit pack's Next step (`backup_after_filed` counts either kind; `backup_after_filed_encrypted` says whether an encrypted one is among them) and Next up's rule 13 (it read the activity log before). The status says whether the last was encrypted ("Last backup today, on this PC only (not encrypted).") and, when it wasn't, when the last encrypted one was or "No encrypted backup yet. Only an encrypted backup can be kept off this PC"; with none at all it says "No backup yet" and asks for an encrypted one. The Next step goes once any backup is made after the filing; one on this PC only is then said in the filed banner. Recent backups listed both kinds already. **Books opens on the trial balance** from the menu or at an address naming no tab (`applyPlace`); a link or address naming a tab (the Overview's Profit or loss, `tab=pl`) opens it, and the tabs still write the address. No migration besides 46. **Tests:** new `statutory_applies_test` (update 46 on an update-45 records file, the switch and its refusals, the trail, the page cards and Setup's switch in Node, zakat's rule 14 rows); `backup_extras_test` (any backup counts, `last`, rule 13 from the same events, the Next step with either kind), `filing_pages_test` (the status's words, the filed banner) and `menu_test` (Books from the menu, from Books itself and at an address with no tab) changed where they pinned the old behaviour, and `statutory_kinds_test`'s zakat row now has no amount. **Review fixes (same day):** zakat entered as a payment (named for zakat, or paid to a payee named for it: `budget.is_zakat_payment`) keeps its name in Next up's rules 3, 4, 5 and 8 but shows no amount and is left out of their totals, as pay is (`nextup._is_zakat`); the Overview's Still to pay, excluding pay leaves zakat out too (`budget.to_pay_without_pay`, `is_zakat_row`) and Due and overdue counts it apart (`zakat_n`), never in its amounts; PCB, EPF and SOCSO are unchanged (the separate owner question). Move setup carries the setting (`statutory_off` on the company, as a list checked against `statutory.OPTIONAL`), and the import checks a statutory account with its In use, so a stopped HRDF or zakat account of a company marking that kind comes in stopped. Next up's backup row adds "on this PC only" when the last backup wasn't encrypted; with no backup in the trail at all `last_backup` falls back to the activity log's last "Backup created" line (encrypted not known, so the page says so and never "not encrypted"), so records whose backups predate update 17 aren't told "never"; and `upto` compares to the second, so a backup in a day's last second counts that day. The trail shows the setting in words ("Zakat, HRDF"). New tests `zakat_amounts_test` (real unpaid zakat payments through the real Next up and the Overview's cards, every figure and every sum or difference of two against each zakat amount) and `statutory_off_move_test` (Move setup's export, a new install's import in a child process, the refusals); `backup_extras_test`, `filing_pages_test` and `statutory_applies_test` gained checks.

**Budget Excel (approved 1 Dec 2026).** The budget's Excel follows the approval sheet, and payments with no budget line are counted. **Records (update 42):** gross and allowance/insurances on recurring payments and budget lines (shown on the budget only: no total, balance, funds figure or status uses them), a budget line's own section, a budget's buffer % and typed fund requisition, and each money-out payment type's part of the budget (Setup › Payment types: salary, director allowance, consultant fees and both claim types at the top, every other and any added type at the bottom). New and copied lines take gross and allowance by the carry-over rules in `hrp/budget.py`; the setup file and the recurring payments' Excel carry the new fields. **One row function** (`budget._row`) now feeds the page, its prints, the Excel, the Overview and Next up: the month's payments with no line are rows of their own (marked, with Add to budget), Already paid is the money actually paid by the balance date (a payment with no amount recorded is said, never made up), and a line and a payment with no line that look the same are warned of with Link to line (nothing is linked by itself). The Overview also treats a salary line that lost its payment as pay. **Budget page:** under each line's description, Section (follow the payment type, or choose), Gross and Allowance / Insurances; a **Fund requisition** card with Buffer %, the server's suggestion (still to pay less the balance plus the buffer's share of still to pay, at least 0) and Your figure (empty uses the suggestion). Funds to request and the fund request print keep the exact shortfall (the Overview gives only the part that is not pay: see Budget follow-up 2). The **Recurring** form has Gross and Allowance / Insurances for money out. **Excel** (`hrp/budgetexcel.py`, same route and file name; the other workbooks are unchanged): portrait A4, one page wide, the summary box, the salary and claim payments and the statutory and utility payments with totals and balance blocks, other currencies apart; totals, shortfall, suggested requisition and balances are live formulas (Not worked out while no balance counts, so typing one in works them out); a typed requisition is written as the number; no bank details or account numbers; the old Details, Currency, Budget, Paid, Against budget and Linked payment columns are gone, and the sheet does not mark which rows have no budget line. **Tests:** new `budget_sheet_fields_test`, `budget_unlined_test`, `budget_excel_test` (reads the file cell by cell and works its formulas out with `synthetic_tests/sheetcalc.py`) and `budget_sheet_page_test` (the page script against the real server); the older Excel checks in `budget_recurring_test` moved to the new layout. **Review fixes, round 1:** the sheet's formula for the suggested requisition rounds to 6 decimals before it rounds to the cent: =MAX(0,ROUND(ROUND(F6*<pct>/100-F7,6),2)), inside the same guard. As the spec writes it, Excel's binary arithmetic could take an exact half cent on amounts in the hundred thousands down, a cent below the page (the review worked the corrected formula out in Excel 16 on made-up half cents; the tests use `sheetcalc.py`, whose SUM now adds one after another, as Excel does). Your figure is now compared with the figure the server gives back (before, with a name the server never sends: a box left as it was, or empty, was saved again, which from an old page could write over a newer figure, and a figure carried over a redraw could be sent twice). After a save that is kept but can't be read back, or one with no clear answer and no reading, a buffer or figure typed back is still sent, and a redraw from the old reading shows in those two boxes what the server took. A gross or allowance/insurances over a million million (the typed requisition's limit) is refused with the plain message (before, a very large whole number gave a server error). Each with new checks, shown to fail without its code. **Review fixes, round 2:** **Overview:** the funds card stopped giving a figure while any ringgit pay was still to pay from the balance, because with pay beside other bills the card's still to pay less the bills Due and overdue and Next up show was that pay (made-up case: still to pay 5,234.56, Due and Next up a water bill of 111.11, leaving the salary of 5,123.45), which the spec's strict rule forbids: no Overview figure may be one person's pay, even by subtracting. That hiding was replaced by Budget follow-up 2 below, which shows the part that is not pay and is never hidden. **Excel:** the shortfall (row 7), the balance after everything (row 11) and both balance blocks are rounded to the cent inside their formulas: Excel adds in binary, and one that came to nothing showed -0.00 instead of - (usual with an empty buffer and a shortfall). Row 7's format is written with its brackets escaped: as the spec writes it, it is the text of Excel's built-in format 40, which the file keeps only as a number and Excel draws by the PC's regional settings (a minus sign on this PC). Both were read back from a made-up file in Excel 16 here. The tests' loop of 400 half cents now uses amounts that fail again without the formula's rounding to 6 decimals. **Relinked lines:** when a line is linked to a payment of another recurring payment, by hand or by the app, and its gross and allowance are the two its old recurring payment holds, the app carried them: it takes the new one's instead, or none where that one holds none (before, a wrong pick left one person's figures under another's name). Next month's copy does the same for a line matched by its words to another's payment. Figures that differ were typed or changed by a person and stay. **Page:** leaving the browser window with a carried Fund requisition box still in focus no longer saves a half-typed figure (the box saves when it is left). Marking a field and clearing the mark (`markField`, every page) now keep the field's own description, so Your figure, Gross and Allowance keep their hints for screen readers. Each with new checks, shown to fail without its code. **Review fixes, round 3:** **Payments added by hand:** a payment of no recurring payment no longer empties a line's gross and allowance (before, from round 2: a month's payment deleted, added again by hand and linked, by Link to line, the Payment box or the app itself, left the line and the approval sheet blank, with nothing said). The line keeps them, and while they are the two its recurring payment holds it stays that recurring payment's, so a later link to another's payment still takes them off. Next month's copy of a line matched to such a payment takes the line's own recurring payment's figures, else the line before's, as the carry-over rule says. A line on such a payment whose figures a person cleared isn't filled again by a save on the recurring payment. **Next up (older than this change):** a salary or director's allowance whose payment type has been given a legal deadline (Setup takes one for any type) no longer has a row naming it with the amount. Those of a month with one due date and the same thing to say are one row, counted, with no name or amount (Pay salaries for November (1 payment; legal deadline 7 Dec)), listed before and after the due date as the one-row rule lists statutory payments. **Budget page:** a box drawn again under a save keeps what was selected in it, for a line's boxes and the Fund requisition boxes (before, the figure Tab had selected was no longer selected, so a new one typed joined it, 180.25 and 200 saved as 200180.25). Budget vs paid says As at the date, and no longer that its figures are the Overview card's. Each with new checks, shown to fail without its code. **Known limits:** the file's look, page breaks and the estimated heights of wrapped descriptions have not been seen in Excel or LibreOffice (a figure too wide for its column shrinks to fit; in Excel 16 only the cells' values and shown text were read, for the balances and row 7); no live click-through of the page, so what a real browser does when its window loses focus is not checked. Row 7 at exactly 0 shows 0.00, as the spec's format gives it. A line's carried gross and allowance are told from typed ones only by being the same as what its old recurring payment holds: if that recurring payment's figures were changed after the line took them, they count as typed and stay when the line is linked elsewhere (the boxes under the description show them, and can be changed). Carried figures can still be those of the wrong person (see Budget follow-up 1 below, which says so on the page and gives Clear). The older limit that they could show under a line with no sign of it is gone. That a redrawn box keeps its selection is checked on the page test's stand-in boxes, which follow a browser's rules for the caret, and has not been seen in a browser. Seen in the code and not changed, being older than this change: the Overview's Bank card adds up a statement's money out, which for a statement whose only payment out is one salary is that pay. The bank balance box (older) still compares with the last reading, so after a save that can't be read back, the balance from before typed again is not sent, while the suggestion and the Excel use the one kept. Until the page is read again after such a save, the card's Suggested and its line on which figure the Excel gets stay as last read. A line with no amount (or 0) linked to a payment counts nothing, even when the payment has an amount (the older line rule), and no warning says so. A payment of the month on another month's stored budget line is counted there only (and in both while this month has no stored budget). Link to line counts the pair at the line's amount. Budgeted, Paid against the budget, the lines' TOTAL row and the Budget against paid chart cover lines only. A month with no stored budget has no Fund requisition card. Setup shows Part of the budget for a money-in type too, and refuses a choice there. A line box (gross and allowance too) whose typed text is put back because another save redrew the page is expected, in a browser, not to save on leaving unless typed in again (older behaviour of the line boxes); the Fund requisition boxes save it.
 **Budget follow-up 1 (2 Dec 2026): carried gross and allowance on a payment added by hand.** A line linked to the wrong person's payment takes that person's gross and allowance; moved on to a payment added by hand (of no recurring payment), or left with no payment, it keeps them and still counts as that recurring payment's, as before: an earlier version cleared them, which blanked the sheet in the normal case of a payment deleted, added again by hand and linked, so that stays as it is. What is new is that the Budget page says so, on that line only: under its Gross and Allowance / Insurances boxes a note, "Gross and Allowance came from <name>'s recurring payment.", with a **Clear** button (`budget.carried_from`; GET /api/budget gives the line `carried_from`, the recurring payment's name and nothing else, and leaves the key out of every other line; the page escapes it). The note shows only while all hold: the line holds either figure and they are the two its recurring payment holds now (so the app carried them, the same test as `_own_figures`), the line still counts as that recurring payment's, and its payment is of no recurring payment (or it has none). It goes when a person types or empties either figure, when the line is linked to a payment of a recurring payment (it then takes that one's figures as before), and after Clear. **Clear** is one press, through the page's own `change()` and `afterSaved`, with no confirmation box (only the two information-only figures change): PATCH with `clear_carried` empties Gross and Allowance and takes the line off that recurring payment (`budget.clear_carried`; its payment is not touched), so a save on the recurring payment, next month's copy and the app's own link, which looks for a payment by recurring payment first, never put them back, and next month's copy takes the line's own typed figures or none. The audit trail records it with the plain labels (Gross, Allowance / Insurances, Recurring payment) and the activity log in words; a Clear sent when the figures were typed or changed since the page was read is refused with a plain message and changes nothing; pressed again it does nothing. No total, balance, requisition, status, Overview figure or the Excel changes. **Tests:** new `budget_carried_test` (real routes on made-up data: the wrong link moved to a payment added by hand, a payment deleted, added again by hand and linked with Link to line and the Payment box, typed figures, linking on, Clear and what it writes, a second press, a stale Clear, a save on the recurring payment after Clear, next month's copy and the app's own link, two companies with a recurring payment of the same name, a month marked as filed, the key not reaching Next up or the Overview) and `budget_carried_page_test` (the page script in Node against the real server: the note and its escaped name, one press with no confirmation, typing, linking, a refused Clear, a lost answer, a page that can't be read after, a second company); each shown to fail without its code. **Limits left:** carried is told from typed only by sameness with what the recurring payment holds now, so figures a person typed that equal the recurring payment's show the note too (until changed), and carried ones whose recurring payment's figures were changed since count as typed and show no note. The note also shows on a line with no payment (a payment deleted, or next month's copy of a line whose payment isn't made yet) while it holds those figures, as asked. Clear takes the line off the recurring payment completely: a later change of that recurring payment's figures never fills it, and the app's own link no longer pairs it with that recurring payment's payment (it still pairs by the line's words, and a link to a payment of a recurring payment gives that one's figures, as any link does). The page's note and Clear are checked on the stand-in page only, not seen in a browser. **Budget follow-up 2 (2 Dec 2026): the Overview's funds card is never hidden.** The card (route `/api/overview/funds`, now titled **Still to pay, excluding pay**) gives everything still to pay except pay: bills, statutory payments, claims, consultant fees and other payments (only a payment type whose documents ask for a payslip, a salary or a director's allowance, is pay). It is worked out from the same rows as the Budget page (`budget.rows_as_at`, on the budget's balance date, else today) less every row the pay rule says is pay (`budget.to_pay_without_pay` and `is_pay_row`: a row with a payment is pay by `budget.is_pay_payment`: its own type in its own payroll month is a pay type, or the type its line was made with is, the one rule the card, Due and overdue and Next up all use; a row with no payment is pay when its line was made with a pay type, so a salary line that lost its payment is), in ringgit only (another currency is not in it, as before). It always shows for a month that is set up, whatever pay is still to pay (this replaces the round 2 hiding), and never gives a total with pay, a shortfall or funds to request, or the bank balance: any of them less the bills Due and overdue and Next up show would be one person's pay. A plain line says the full figure, with pay, is on the Budget page and links there (`#ov-pointer-funds`); the Budget page, its Excel and its prints are unchanged and keep every figure. With All companies the head is the sum of each company's part that is not pay; a company whose month is not set up is as before (its words, never counted as 0). The answer has `bills_to_pay` (no `still_to_pay`, `funds`, `balance`, `bank` or `pay_hidden` any more) and `budget.holds_pay` is gone. **Tests:** new `overview_pay_privacy_test`: two made-up companies, the first built again for every way its pay is held (month not set up, no line, on a line, a line that lost its payment, in another currency) and paid (not paid, part paid, paid by the balance date, paid after it, and a salary with an allowance of one person) beside no bills, bills on lines, bills with no line, and a mix with a typed line, a statutory payment and a bill in another currency; on three days, every sum or difference of up to three of the figures the Overview shows (this card, Due and overdue, the Bank card, the amounts in Next up's rows and words, the companies added up) is worked out, and none is a pay, what is left of one, or one person's pay; the card is also exactly the bills' figure, the same in every state of the pay; a payment moved to a month where its type is pay, on the line of a month where it is not, is left out as Due and overdue leaves it out; and the check finds the leak the earlier card had. The old checks of the hiding in `overview_cards_test` and `budget_unlined_test` were changed to the new behaviour (they asserted the card gave no figure); the page checks in `overview_cards_test` now check the title, the pointer, the sum with All companies and a company not set up. Each new check shown to fail without its code. **Limits left:** older than this change, unchanged: the Bank card adds up a statement's money out, which for a statement whose only payment out is one salary is that pay (`overview_pay_privacy_test` says so as a known limit); Profit or loss (SQL's books) is one figure for the month with every payment in it; a payment whose type was changed away from a pay type stays pay, to this card, Due and overdue and Next up alike, while it is on a stored budget line made with a pay type (a line keeps the type it was made with); with no such line it is what its own type says, in all three; claims, consultant fees, rentals, transfers and other types that carry no payslip are in this card's figure (it says "everything still to pay except pay", not bills only), and Due and overdue already showed the same amounts; and a hand-typed line with no payment type counts as other (nothing kept says it is pay), so a person's pay typed there is in this card's figure as in the Budget's; the old route `GET /api/overview` (not drawn by the page, used by tests) still gives each company's budget totals with pay. New: the card's figure is as at the budget's balance date, so it can differ from Due and overdue's, which is as at today (a bill paid between them), and the Overview no longer gives the funds to request or the balance entered (the Budget page does). The card was checked on the stand-in page only, not seen in a browser; its pointer line wraps (it is not cut off) and has not been seen in a real card. **Review fixes, round 1 (2 Dec 2026):** the card's pay rule was wider than Due and overdue's and Next up's: a row counted as pay when its payment's type or the type its line was made with was a pay type, while they went by the payment's own type, and a line keeps its type when its payment's type is edited afterwards. So a salary retyped to another type after set-up was left out of the card while Due and overdue and Next up still added it up, and their figure less the card's was that salary (made-up case: 5,234.56 less 111.11). There is now one rule, `budget.is_pay_payment` (the payment's own type in its own month, or the type its stored line was made with), used by the card (`is_pay_row`), Due and overdue (`overview.due`) and every place in Next up that counted pay (`nextup._is_pay`, which now takes the connection), so a retyped salary on its line is pay in all three and shows no amount or name; the reverse (a bill retyped to a pay type) and a payment moved to a month with another rule are checked both ways. The card's words said "bills and statutory payments only", which a claim or a consultant fee in the figure made untrue; they now say "everything still to pay except pay" (the card, its tip and its sum with All companies), and the limit above names claims and consultant fees. The README no longer says no Overview figure is one person's pay by any subtraction: it says the card gives no pay, that nothing in it taken from or added to Due and overdue or Next up gives one person's pay, and that the Bank card's money out is a known exception. **Tests:** `overview_pay_privacy_test` has new cases (a lined salary retyped away from pay, a lined bill retyped to pay, both at once with Next up's row checked, and a payment in a month where its type is not pay on a line made with a salary), each shown to fail without its code; the card's wording checks in `overview_cards_test` changed to the new words. **Review fixes, round 2 (2 Dec 2026):** a line made with a pay type that was linked to a payment of another type took that payment's type, so the salary's figure (the line's amount) was a bill's: the card gave it, Due and overdue showed it as a bill and Next up named the bill with it (found by a fuzz of about 1,400 random sequences of the real routes; older than the follow-ups, found while they set the card's rule). A line now keeps its pay type when linked to a payment whose own type is not pay (`budget._linked_category`, used by the Payment box and Link to line, the app's own link of a line to a payment added later, and next month's copy), so that payment is pay to the card, Due and overdue and Next up alike; a retyped salary linked again to its own payment (the Payment box sending the same payment) also keeps it. Lines already moved before this stay as they were. A line of a type that is not pay still takes its payment's type. The card's tip and the README now say that a line typed by hand has no type, so it counts as not pay (a person's pay typed into one is in the card, as in the Budget's), and that a pay line moved to another payment keeps that payment out of the figures. **Page:** after Clear the focus goes to that line's Gross box (before, the redraw took the pressed button away and the focus fell to the page's start), also when the server refused the Clear or its answer was lost and the page was read again; when the page isn't drawn again the button, and the focus, stay. **Tests:** new cases in `overview_pay_privacy_test` (a salary's line moved onto a bill's payment, and that payment then deleted; the same payment sent again after a retype; the app's own link; next month's copy) and in `budget_carried_page_test` (the focus after a saved, a refused and a lost Clear, and none when the page can't be read), each shown to fail without its code (the focus on the page script as it was, and with only the refused and lost paths taken out). **Limits left:** a pay line moved to a bill keeps the bill out of the card, Due and overdue and Next up (the bill's figure is not shown there, until the line is moved off it or deleted); the line's amount is not changed, so it still says the salary's figure. A line typed by hand cannot be given a type, so a person's pay typed into one is in the card. The focus goes to the Gross box also for a Clear pressed with the pointer (the same as after Add). **Review fixes, round 4 (2 Dec 2026):** a round 3 that kept a line's type that is not pay when it was linked to a pay payment was undone: it let a person's pay show on the Overview card once that payment went (made-up case: a payment typed other, retyped to a salary after set-up, its month copied to one with a salary payment, that payment then removed: the card less Due and overdue was the salary). The owner's rule wins over counting a bill: no Overview or Next up figure may be one person's pay, and a bill's amount hidden by mistake is acceptable. Now a pay amount never sits on a type that is not pay once a pay payment is on its line: a line linked to a pay payment takes its type (`budget._linked_category`, as in round 2), a payment retyped to pay gives its line that type (`budget.keep_pay_type`, called by the payment's type change, a recurring payment's type change that reaches the month's payment, and a line leaving its payment), and a line copied to the next month carries what its payment is treated as (`budget._carried_category`), so a payment retyped to pay carries pay into the copy whether or not a payment matches it. **Tests:** new cases in `overview_pay_privacy_test` (a payment retyped from other to a salary, then removed, the month copied to one with a salary payment that is then removed, copied with no payment, the line taken off its payment, in two companies and in dollars; a line of type other linked to a salary payment by the app's own link and by Link to line, then that payment removed; a recurring payment retyped to a salary), each shown to fail without its code. **Limits left:** a line moved onto a pay payment becomes pay and stays pay, so a bill moved there by mistake (or a bill's payment retyped to pay by mistake and back) is left out of the card, Due and overdue and Next up until the line is deleted and added again: this fails towards privacy, and is the trade made. A line that already holds a type that is not pay under a pay payment from before round 4 is put right when its payment is retyped, when it is taken off the payment, when its month is copied or (round 5) when the payment is deleted. **Review fixes, round 5 (2 Dec 2026):** the one gap left in round 4: data made before it can hold a line with a type that is not pay under a payment that is pay, and when that payment was deleted the line (budget_lines.payment_id is ON DELETE SET NULL) kept its type and no payment, so the card less Due and overdue was that person's pay. Every deletion of a payment now goes through one function, `budget.delete_payments`, which calls `keep_pay_type` for each payment first, in the caller's own transaction (a refused or failed deletion undoes the line's change too): the Remove button (`DELETE /api/payments/<id>`), Tidy up months before the first month tracked, a payment made from bank lines that loses its last line, a payment made from an SQL voucher that is unlinked, and a recurring payment's change that removes the month's payment (`db.sync_payee`). No sweep of stored data and no schema change. **Tests:** `overview_pay_privacy_test` removes the payment by each of those routes after a direct write that gives the legacy state (two companies and dollars), and reads the code to make sure nothing else deletes from payments; each shown to fail without the hook.

- **9b Filing** (`slice-9b-filing`). **Boards:** AuditPack.dc.html, AuditPackBooks.dc.html, AuditTrail.dc.html,
  Backup.dc.html.
  - **Screens.** Audit pack: Before you print, build with progress, Check this pack, Auditor package, Excel, filed and
    reopen, the books pages. Audit trail: filters (adding Payroll checks and Months), history, the needs-attention
    state. Backup with the documents check and the backup extras.
  - **Server work.** The new trail filters; backup extras read backup events from the trail.
  - **Phone note:** none for Audit trail and Backup; the audit pack's Before you print and build steps show it.
  - **Checked by:** synthetic `trail_view_test`, `audit_trail_test`, `pack_check_test`, `restore_test`; new ones for
    the trail filters and backup extras.
- **Depends on:** 0. 9a and slice 7 can merge in either order (Setup › Statutory accounts goes into whichever Setup
  shell is there). 9a before 11 (Setup › HR goes into its menu).
- **Checked by (both halves):** local `b0_migrations_test`, `b6_auditpack_test`, `n10_backup_match_test`,
  `smoke_test`. Click-through.

---

**Slice 10 · Search, notifications and Undo** (L, `slice-10-search`)

- **Boards:** CommandPalette.dc.html, Notifications.dc.html.
- **Screens.** Search with Ctrl K (recent, grouped results, nothing found; Go to rows with the new areas; "Switch
  company" opens the switcher). The notifications bell with read state, kept apart from Next up. Undo on the toasts of
  every rebuilt page.
- **Server work.** A search route over payments, SQL entries, bank lines, documents, checklist items and Setup
  records. An events table and a read marker (migration). Undo: a short-lived undo record per action, written to the
  audit trail as its own entry; today's SQL link undo stays (sign-off has no undo since slice 4: it is reopened with a
  reason). Each later slice adds its own records to search and its own events to notifications.
- **Depends on:** 9a and 9b, so Undo covers the Setup pages in one go.
- **Phone note:** none; search and the bell open full width at narrow widths.
- **Checked by:** local `n11_ui_extras_test` (updated if it touches the list search). New synthetic tests for
  search per record kind, read state, an undo written and reversed, an undo that has expired; `audit_trail_test` for
  the undo entries. Click-through.

**Slice 10 done (5 December 2026).** **Search:** Ctrl K, or the search box in the top bar, opens the palette (`core/search.js`, CommandPalette.dc.html): Recent (this browser only, no amounts), Actions, results grouped by kind with an exact code first, Go to the pages the company uses, nothing found, error, keys and screen reader, full width on a phone. `GET /api/search` (`hrp/search.py`, read only, the words never logged) looks through payments, bank lines, SQL documents, documents, checklist items, Recurring and Setup records. **Notifications:** the bell between the month and the account menu (`core/bell.js`, Notifications.dc.html): the unread number, a panel with All and Unread, a row opened marked read, Mark all as read with Undo for 6 seconds, Show 50 more, Open Next up. Events are written in the same save by the statement and SQL imports (and an SQL amount changed on a linked voucher), uploads, the audit check and backups; "the audit trail needs attention" is worked out, not stored (`GET /api/events`, `/api/events/count`, `POST /api/events/read`). **Undo:** a message that confirms a change offers Undo only when the server offers it (`hrp/undo.py`; `undoOffer` in `core/saved.js`): a payment added (also Add to month into a month already set up), a payment's references, notes or paid date typed in, a bank line explained that was waiting, a No money moved pair, and on the Setup pages a record added, saved, stopped, in use again, deleted or put back, the order of matching words, statutory accounts added (one Undo for all), What applies, General settings, a checklist item or reminder deleted. The offer holds no values: `POST /api/undo` puts the change back from the trail's sealed rows through the same functions as a change by hand, within 2 minutes, as an entry of its own ("Undo of entry N: ..."); the trail shows "Undone in entry M" and "Undid entry N" and has an Undo filter. It is refused, with nothing changed, when too late, undone already (a second click or another tab), changed since (with Open in the audit trail on that entry), the Setup list changed since, something put on a payment added, a filed month or a signed-off bank month, or a record now in use. SQL Linked, Created and Ignored keep their own Undo (no time limit), now with the reason "Undone from the message". **Updates:** 47 (`events`, append-only in the trail; `event_reads`, the read marker, kept out of it) and 48 (`undo_offers`, kept out of the trail); both start empty. **Tests:** new `search_test`, `palette_page_test`, `events_test`, `events_read_test`, `bell_page_test`, `undo_test`, `undo_refusals_test`, `undo_offer_rules_test`, `undo_page_test`; `audit_trail_test` gains the undo entry checks; `menu_test`, `topbar_test`, `page_load_test`, `sql_page_test` and `matching_words_test` changed only where the behaviour is meant to change. Each new Undo check was shown to fail with its piece of code taken out. The full synthetic run passes, 99 of 99. **Departures:** no Undo on checklist item and reminder saves, stops and use again, required documents, paste, Setup import, checklist copy, Tidy up, printed name, logo or signature (owner D1), nor on Recurring, Budget lines, a payment's amount, estimate, account or type, or a line explained again (owner D2); the theme stays in the account menu (owner D3); Setup deletes get Undo through put back, though States says never on a removal; search never shows or finds pay or zakat by amount, and leaves out notes, account, tax and registration numbers and payslip, payroll and statement documents; Requests, Staff and the HR events wait for their slices; no automatic 08:00 audit check; read state is per Windows user until sign-in. **Known limits:** read state and Undo offers are outside the trail (every Undo check still runs on sealed trail rows); the 2 minutes run on this PC's clock; the second mark against a double click only matters for a threaded server, and no test reaches it; search scans with LIKE and no index; `search_test`'s speed check is wall-clock, so each word is the best of 3 runs against 500 ms or, on a slow PC, 25 plain scans of the same tables (it can still fail on a PC busy with other work); not clicked through in a browser. **Review fixes, round 1:** a bank line explained watches the payment it made or linked and that payment's budget line, so its Undo is refused once the payment was changed; the offer is checked again against the entry as sealed, so a bank account added that also set the payments with no account (the books check) offers no Undo, nor does a save that changed nothing; General settings' Undo goes through the settings check (a default type stopped since is refused); the undo reply says whether the record is gone, and Setup's record dialog left open is opened again (or closed) after an Undo; search reads past the pay and zakat rows it drops (payments, bank lines, SQL documents, documents), so they never hide other matches or skew found and more, treats a new entry of an edited pay voucher as pay, and finds a pay voucher by its cheque no. and code; the trail's notification row is keyed by its newest outside change, so new changes after an accepted one come back unread; a bell row whose mark answers after the panel closed opens nothing; Try again and Show 50 more keep the focus in the palette or panel; the palette's listbox holds options only; Switch company is left out of the palette while a dialog is open; the palette and panel sit on the board's panel colour, with the selection and unread rows told apart in both themes; the bell's number fades while the panel is open; the panel hangs below the bell when the top bar has wrapped. Left as it is: a Setup checklist item or reminder is found by its newest wording, as Setup itself shows it. **Review fixes, round 2:** the Undo of a typed paid date is refused when a bank line or SQL voucher was put on the payment since (it would leave a bank-linked payment with no date); search keeps every entry of a pay voucher private by doc no. and type whatever its status (a new version ignored or deleted in SQL is not found by its amount); Explain bank lines counts the lines on the page its click opens and says the rest apart; Add a payment from the palette in a filed month says the month is filed; a Setup group over several tables passing 200 rows says 200+; the bell's total counts stored events only, so Show 50 more is right with the audit trail row on top; the bell's unread dot, numbers and tiles are drawn in system colours in Windows high contrast. **Review fixes, round 3:** a bell row, Recent pick or Next up link for a payment or checklist item removed since says it is no longer in the records, once, where the page would have opened it; palette results and Go to rows are links (a new tab and Copy link address work); the matched words in a title are bold in the accent colour; in Windows high contrast the palette's selected row is all in system colours; a payment with no amount is not found by '0', '00' or '0.00'; search ignores case for accented and non-Latin letters (`ulower` on the connection, both sides); search reads once down the ordered rows instead of batches with OFFSET, so 20,000 pay payments matched only by a short amount no longer slow every key (a pay-heavy case is in the speed check); README.md is back to LF line endings.

**Overview redesign (8 December).** The Overview was redrawn from a preview the owner approved, replacing the layout of
the Slice 1 note and the look in section 4.4; what each figure is worked out from is unchanged. From the top: the audit
trail notice, the rollover banner, the heading with Open budget and Add a payment, Next up (7 rows), Needs attention as
a thin strip of the counts that are not 0, then Payments (Due and overdue large, Checklist, Still to pay excluding pay),
Accounting (Profit or loss large, Customers overdue, Bank and Suppliers due in one card) and HR. Accounting cards with
nothing to show are listed together under Nothing to show yet once all four have answered; the HR section is hidden
until one of its cards has something to show or fails. Each card's source text moved under its "?". Recent activity and
"How a payment is completed" are off the page (the activity route stays; the statuses are explained in README.md).
Build the later slices' Overview cards on this layout: `ovState` and `ovCalm` in `pages/overview.js`, styles under
`.ov-page` in `app.css`.

---

**Slice 11 · Approvals and To pay** (L, `slice-11-approvals`)

- **Boards:** Approvals.dc.html, ApprovalUpload.dc.html, ToPay.dc.html, PrintApprovalForm.dc.html,
  PrintMonthReview.dc.html, SetupApprovers.dc.html, AuditPackHR.dc.html (its approval pages; its HR pages are finished
  by slices 12 to 15).
- **Why approvers are here.** The gap review put Setup › HR › Approvers with HR staff. A form cannot print without
  approvers, and the keyed-check secret is shown and replaced on that board, so it moves to this slice. (The secret
  itself is created by slice 4.)
- **Screens.** Approvals with its tabs (To print, Waiting for approval, Approved, Not approved and Withdrawn, Paid
  without approval on file with Approved after payment), print dialog single and batch, Not approved and Withdrawn
  dialogs, the no-approvers state. Upload a signed form with all its cases. To pay grouped as overdue, this week and
  later, select several and Pay. The printed approval form and Month review sheet. Setup › HR › Approvers with their
  history and the form key. Excel exports of Approvals (every form: who signed, date signed, upload date, requests
  covered) and To pay. AuditPackHR's "Steps done by one name alone" page: per month, each request whose declared
  requester, payer and approver were the same name.
- **Finishes on earlier boards.** The Approval marker's six readings, the Request and Approval form blocks and the
  same-name warning on Payment and DarkPayment. The Approval column and Paid without approval tab on PaymentsRegister
  and DarkCompany. The two checklist items on MonthlyChecklist and SetupChecklist. "Needs approval" on NewPayment. The
  approval line on Recurring. The per-type default and the new document types on SetupTypes. The Approval box on
  SetupRequired. The form secret and approver names in SetupMove. Before you print and "declared, not verified" on
  AuditPack. The Paid without approval and Requests waiting cards on Main. The Approvals and To pay count badges on
  Sidebar. The signed reconciliation statement upload (ApprovalUpload's bank-rec states) for slice 4. The Approvals
  record filter on AuditTrail.
- **Server work.** The rules are in section 4.5.
  - New tables (migration): approvers per company with dated history; forms and their items; uploads; request status
    on payments; the needs-approval setting per type (default for every type in use, section 4.3) and per payment;
    the **declared names** at each step: who requested, who entered or paid the payment, and who chose the approver
    from a paper scan.
  - **Reading the code back.** From a PDF's text with `pypdf` (already in `requirements.txt`). From the QR in a scan
    or photo with an offline QR-reading library, not yet chosen (section 7, decision 6); `segno`, already there,
    only makes QR codes. A typed code is always the fallback, and is the only way until decision 6 is made.
  - **Digitally signed PDFs.** The signer's name is read from the PDF's signature field with `pypdf` and matched to
    the company's approvers. A PDF with no readable signer is handled like a paper scan (choose the approver).
- **Waits for stage 2:** paying a Kept here company's item on ToPay posts its payment voucher, and the paid toast
  names it. In its place the app shows the state ToPay already draws for a company with no chart of accounts: paying
  records the payment, with nothing posted.
- **Depends on:** all of 0 to 10 (it finishes states on Main, Recurring, Payment, the register, Setup and AuditPack,
  and uses slice 4's form-code module and slice 10's search and events).
- **Phone note:** needed on the print dialog and the upload matching screen. The Approvals and To pay lists keep the
  narrow layout.
- **Checked by:** new synthetic tests: the keyed check changes when an amount, payee or line changes; every upload
  case; a typed code, a PDF-text code and a signed PDF's signer; lock and void on change; every marker reading; the
  Paid without approval list; one payment per item when paying several; an approver's name stays as it was after
  Setup changes; the same declared name warns and appears on the one-name-alone page; the Approvals and To pay
  exports. Synthetic `types_test` and `setup_test` for the needs-approval defaults. Click-through: print a form, sign
  it on paper, scan it, upload it.

---

**Slice 12 · HR staff** (L, `slice-12-staff`)

- **Boards:** HrStaff.dc.html, HrStaffRecord.dc.html, HrStaffForm.dc.html, HrStaffExport.dc.html, HrCalendar.dc.html,
  SetupHolidays.dc.html, PrintHrLists.dc.html (the staff record PDF; its leave and claim lists come with 13 and 14).
- **Screens.** The staff list (In employment, Left, All; All companies read only; first run "Add your staff or paste
  the Excel list"), paste and Excel import with a preview, all or nothing. The staff record with its tabs, add and
  edit, Left with last day and reason, move to another company. Staff Excel export with a column choice. Calendar and
  reminders as a Staff tab (list, month view, mark done, one-off reminder). Setup › HR › Public holidays.
- **Finishes on earlier boards.** Salary rows on Recurring linked to their staff record. SetupChecklist's reminders
  driven by the staff record (probation and work-pass templates read only). The Dates coming up and Headcount cards.
  Next up rule 16 (probation and permit dates, with no name). Staff in search, permit expiry in notifications. The Staff
  filter and IC and pay masking on AuditTrail. The HR summary page of AuditPackHR. HR settings in SetupMove (staff
  records never). FirstRun's next step.
- **Server work.** Section 4.6. New tables (migration): staff records, pay history, staff documents, reminders,
  holidays per company. The merged joiner reminders (section 4.2): the reminders live in the records (`people_tasks`,
  `people_task_terms`), seeded from `rules.PEOPLE_TASKS`, with short names in `checklistbook.PEOPLE_NAMES`, so the
  migration rewrites the stored tasks, terms and short names and the Move setup `reminders` section; the merged
  reminder gets a new key with a 7 day term.
  - **Preferred name** (owner, 19 November: yes). A preferred name field on the staff record, used as {name} in
    reminders. Today {name} is `db.short_name()`, the bracketed part of the payee name; that stays the fallback for
    payees and for staff records with no preferred name.
  - **Moving from payees to staff records.** A company's joiner and leaver reminders keep coming from its recurring
    salary rows until that company has at least one staff record. From then on they come from staff records, and a
    salary row linked to a staff record no longer makes its own. Existing open reminders are not lost or doubled at
    the change.
  - **Who is staff** (scope Decided row, 17 November): directors on the payroll are staff records (they have EPF and
    PCB); contract workers stay payees unless they are on the payroll. The import and the "Add staff" form follow
    this, and a payee is never turned into a staff record without HR choosing it.
- **Depends on:** 11 (Setup › HR group, requests), and through it 0 to 10.
- **Phone note:** none for the staff list and record (narrow layout); needed on the import preview, the export column
  choice and the calendar's month view.
- **Checked by:** new synthetic tests: the worked-out categories change the month after the 60th birthday; an
  override needs a reason; IC masked to the last 4; the import is all or nothing; a director on the payroll imports
  as staff and a contract worker not on the payroll does not; the export leaves sensitive columns off; merged
  reminder dates; reminders from salary rows for a company with no staff records, and from staff records once it has
  one, with none lost or doubled; holidays below 11 refused; replacement days. a preferred name is used in a reminder and the bracketed payee name is the fallback; `seed_names_test` and
  `checklist_test` for the reminder wording. Click-through with made-up staff.

---

**Slice 13 · HR leave** (L, `slice-13-leave`)

- **Boards:** HrLeave.dc.html, HrLeaveYear.dc.html, SetupLeave.dc.html.
- **Screens.** Taken and booked (Booked, Taken, Cancelled), add leave (half day, certificate, warnings), cancel with a
  reason, maternity eligibility, Balances (also at a date), Team calendar with the public holidays. Opening balances
  and year end. Setup › HR › Leave types and policy.
- **Finishes on earlier boards.** The On leave card (no leave type). "Back on Monday" notifications. The Leave tab on
  HrStaffRecord. The leave lists on PrintHrLists. The Leave filter on AuditTrail.
- **Server work.** Section 4.7. New tables (migration): leave, policy per company with dated values, opening balances.
- **Depends on:** 12. Can run beside 14, with migration numbers agreed before both open.
- **Phone note:** needed on the team calendar and Balances at a date; the leave list keeps the narrow layout.
- **Checked by:** new synthetic tests: working days skip rest days and holidays; entitlement by service and work
  location; proration; leave above the legal days warns and is never refused; a policy below the legal minimum is
  refused; the Excel export of each leave list. Click-through.

---

**Slice 14 · HR claims and advances** (L, `slice-14-claims`)

- **Boards:** HrClaims.dc.html, HrClaim.dc.html, HrAdvances.dc.html, SetupClaimTypes.dc.html.
- **Screens.** Claims and advances with the Claims and Advances tabs, a new claim with lines and receipts, the claim
  page with its approval and payment links, the advance page with its schedule. Setup › HR › Claim types.
- **Finishes on earlier boards.** Recurring's advances block becomes a pointer to HR. NewPayment sends Staff claim and
  Salary advance to HR. The payment dialog shows the claim and its receipts, and the viewer shows receipts. The claim
  list on PrintHrLists. The Claims and advances tab on HrStaffRecord. Advances and amounts to collect on AuditPackHR.
  HR requests on the Requests waiting card and the Approvals filter. The Claims and Salary advances record filters on
  AuditTrail.
- **Screens, exports.** Excel export of the Claims list and the Advances list.
- **Server work.** Section 4.8.
  - New tables (migration): claim types per company (expense account, optional monthly limit, receipt required,
    stopped); claims (staff record, company, status, the request it belongs to, the payment it became); claim lines
    (date, claim type, amount, note); receipts (stored as documents, linked to their claim line and, once paid, to
    the payment); the app-wide **SA series** for advances (one counter for all companies, like AF); on each advance,
    its staff record, SA number and the **amount to collect** left after a leaver's last deduction.
  - Routes: claim types (list, add, change, stop), claims (list, add, change, withdraw, send for approval), claim
    lines and receipts (add, remove), advances under HR (list, add, change, end), the Claims and Advances Excel
    exports. Today's `/api/payees/<pid>/advances` and `/api/advances/<id>` routes are retired once the HR routes
    replace them.
  - **Moving existing advances.** The migration keeps every advance row as it is and adds its staff record where the
    payee has one (matched by the link slice 12 makes between a salary row and its staff record). An advance whose
    payee has no staff record yet stays on its payee, works as today, and is shown on HR with "No staff record yet:
    add one to move this advance". It moves when HR links that payee to a staff record. Deductions, months and
    balances never change in the move.
- **Waits for stage 2:** HrClaim's "Recorded" journal voucher for a Kept here company, and HrAdvances' Kept here
  booking (a payment voucher to Advances to staff). In their place both show the state the boards draw for a Kept
  here company with no chart of accounts: nothing is posted, the claim or advance is paid and recorded as a payment.
- **Depends on:** 11, 12. Can run beside 13, with migration numbers agreed before both open.
- **Phone note:** needed on a new claim with its lines and receipts; the Claims and Advances lists keep the narrow
  layout.
- **Checked by:** new synthetic tests: a claim over its limit is flagged, not refused; receipts become the payment's
  documents; a director's own claim cannot be approved by that director; SA numbers run app-wide; every existing
  advance survives the move with its balance, both with and without a staff record; the Claims and Advances exports.
  Click-through: a claim from entry to paid.

---

**Slice 15 · Payroll** (L in three parts, `slice-15a-run`, `slice-15b-outputs`, `slice-15c-parallel`)

- **Boards:** 15a PayrollRun.dc.html, SetupPayroll.dc.html; 15b PayrollTotals.dc.html, PayrollFiles.dc.html,
  PrintPayslip.dc.html, PrintPayrollOutputs.dc.html; 15c PayrollLeaver.dc.html, PayrollParallel.dc.html,
  PayrollOpeningYtd.dc.html.
- **Screens.** HR › Payroll gains the Run, Summary, Statutory files, Parallel run and Opening year to date tabs, only
  for a company with "Runs payroll in this app" on. The Workbook check tab stays for every company, read only for past
  months after the switch-over. Setup › HR › Payroll settings. Payslip, bank payment list, monthly summary and journal
  summary as printed.
- **Finishes on earlier boards.** "Runs payroll in this app", "HRDF registered" with its levy rate and headcount
  warning, and the HRD Corp employer number on SetupCompanies. The Payroll run type and the "Tax clearance letter
  (LHDN)" document type on SetupTypes. The salary-approval checklist item ticking itself from the run's form after the
  switch-over on SetupChecklist. Rows stopped at the switch-over on Recurring. The tax-clearance hold on ToPay.
  NewPayment sends Payroll run to HR. Salary-run forms (totals on page 1, people on page 2) on Approvals and
  PrintApprovalForm. "Include payslips" and the payroll pages on AuditPack. The link from per-authority totals to
  Statutory payables (BooksStatutory). FirstRun's "Runs payroll in this app" choice. On Sql, the payroll run's
  journal match ("Matches the October payroll run", "Open the payroll run"), and the run's "Waiting for SQL record"
  state on Payment and DarkPayment. A Payroll runs record filter on AuditTrail: the board does not draw one, so it is
  built in the style of the other filters (section 7.2).
- **Server work.** Section 4.9.
  - New company columns (migration): Runs payroll in this app, HRDF registered, HRDF levy rate, HRD Corp employer
    number, the other employer numbers the files need.
  - New tables (migration): pay items per company with their ticks; **payroll rates by date** (EPF, SOCSO, EIS,
    Lindung 24 Jam, PCB tables and minimum wage, each with the date it applies from); pay rules; yearly form due
    dates; runs (company, month, status, declared names, dates); run lines per person with **frozen figures** (every
    amount stored once approved, never recalculated in place); the opening year-to-date figures per person.
  - **Where dated rates live, and payrollcheck.py.** Today the Workbook check's rates are a fixed `RATES` table in
    `hrp/payrollcheck.py`. The dated rates go in the new table, filled at the migration from `RATES` with today's
    start dates. `payrollcheck.py` then reads the same table for the month it checks, so the Workbook check and the
    run can never use different rates. `payroll_check_test` must still pass unchanged after the switch.
  - **Payslip password key.** Personal payslip passwords are stored encrypted with a key kept like the form secret:
    in the records, made on first use, its creation logged, never in a Move setup file, an export or an audit entry.
    Backups carry it so a restore can still open payslips. `cryptography` is in `requirements.txt` already, but only `pypdf` uses it today (encrypted bank PDFs) and nothing
    imports it directly, so this key is its first direct use.
  - **Email sending** of payslips waits for decision 3 (section 7). Until then payslips are made as password-protected
    PDFs for download and the email states are not offered.
  - Routes: payroll settings, pay items and rates (list, add from a date), runs (start, recalculate a draft, check,
    approve, send to pay, file), payslips and output files, the parallel-run comparison and its sign-off, the
    switch-over, the opening year-to-date import with its preview.
- **Waits for stage 2:** a Kept here company's run posting its own journal. In its place the run stops at "Sent to
  pay" and "Filed", with the journal summary printed for the books.
- **Decisions first:** section 7, decisions 3 and 4 (how payslips are emailed; Maybank bulk payment), and the checks
  listed there.
- **Depends on:** 12, 13 (unpaid leave), 14 (advance repayments).
- **Phone note:** needed on the run, Summary, Statutory files, Parallel run and Opening year to date tabs; the
  payslip PDF is unaffected.
- **Checked by:** every figure tested against the government calculators and the payroll workbook check; then the
  parallel run for 2 to 3 months before the switch-over. Local `n8_payslips_test` (updated for the new payslips).
  Synthetic: `payroll_check_test` (unchanged on the dated
  rates), `statutory_test` (per-authority totals become statutory payments), new synthetic tests for each rate table
  by date, frozen figures, the payslip password never shown or exported, and the opening year-to-date import.

---

**Slice 16 · Users and access, sign-in, hosting** (L, `slice-16-access`)

- **Boards:** UsersAccess.dc.html, SignIn.dc.html.
- **Screens.** The people list with six rights (HR, Payroll figures, Payments, Accounting, Approver, Admin), add,
  edit, remove, last admin refused, menu previews; sign in, session timed out, user menu with sign out.
- **Finishes on earlier boards.** The menus by access on ShellMenus and Sidebar; HR cards hidden without HR access;
  pay amounts hidden without Payroll figures; search and notifications within access; real, verified names on
  AuditTrail, with its Users and access record filter; the Approver right tied to the approvers list; every view of
  a staff record logged.
- **Server work.** User accounts, password hashing, sessions and timeout, rights on every route, the signed-in name on
  every audit entry.
- **When.** Built when the owner decides hosting (section 7, decision 5). Stage 2 does not wait for it: if hosting is
  still open when payroll is switched over, stage 2 starts first and slice 16 follows whenever hosting is decided.
- **Depends on:** everything before it, and the hosting decision.
- **Phone note:** none for sign-in, which works at phone width; needed on Users and access's rights table.
- **Checked by:** new synthetic tests per right on every route; click-through as each of the four sample kinds of
  user.

### 3.4 Stays as it is

Routes and modules the slices do not name, which the pages keep calling as they are: `/api/open-payments`,
`/api/export`, `/api/overview`, `/api/integrity`, `/api/statement-suggestions`, `/api/statement-lines`, `/api/audit/*`,
`/api/auditor-export`, `/api/settings`, `/api/upload`, `/api/tasks`; and the modules `docstore`, `trail`,
`finstatements`, `sqlgl`, `ledger` and `partybook`. A slice that moves a page keeps its calls to these, and changes
one only where its "Server work" says so.

**Local tests no slice cited.** `n8_payslips_test` is added to slice 15 and `n11_ui_extras_test` to slice 10. All the
other tests named in this plan exist.

---

## 4. App changes the design asks for

These are behaviours the boards draw that the app does not do today. Restyling is not listed. Each goes with its
slice and gets a test.

### 4.1 Stage 1 app fixes (old plan section 3b)

Checked against the code on 19 November: only "Confirm again" exists; the rest are still to build. Lines are in
`static/app.js` unless named.

- **Slice 4, Bank:** "Confirm again" when book figures change after sign-off. Done in the app (line 1037, route
  `/api/recon/confirm-book`); only compare it with the board's state and wording.
- **Slice 5, SQL import:** supplier invoices labelled as such in the preview; a "Deleted in SQL" pill under Ignored;
  check-table sections in words; the unfinished import toast's sentence completed (no unfinished sentence was found in
  the code: compare the toasts at lines 4372 to 4386 with the Sql board). Today: every invoice is labelled "Customer
  invoice" (line 2160; `sqlimport.py` puts PI, SD and SC under the same kind); Deleted in SQL not shown (1588; the date
  is in the row data); raw `bank` / `general` sections (1496; `BOOK_NAMES` at 1651).
- **Slice 6, e-Invoices:** the print month defaults to the month being worked; MyInvois times as "1 Oct 2026, 11:19";
  each document's print note beside its PDF button. Today: the newest month (2084), raw ISO times (2053, 2058), no
  print note (2072).
- **Slice 7, Books:** a grey "Can't be totalled" pill on the trial balance when an opening is missing (it shows
  "Doesn't balance" today); no pill on an empty trial balance (a third, unknown, state in `books.py`, which has two today); an Excel failure shown in place, not as a raw error
  page; the statutory check does not judge months the kept journal doesn't cover (only months before tracking are greyed,
  `statutory.py`); one date style on Books pages (three in use).
- **Slice 9, Setup:** Printed invoices and Printed company names hidden for a company not kept in SQL (shown for every
  company today, line 2912); "Open Setup" from a print note opens that company's drawer (opens the list, 4393); the Move
  setup "Everything" sentence names statutory accounts, print settings and printed company names (line 3232 misses
  them; the export has all three).

### 4.2 The owner's decisions of 19 November

| Change | Slice | Where |
|---|---|---|
| **Joiner reminders merged.** One reminder "Register {name} with KWSP and PERKESO", due 7 days after the start date, replaces the separate KWSP (7 days) and PERKESO (30 days) registration reminders. "Stamp the contract of {name}" replaces "Stamp {name}'s appointment letter". The LHDN titles drop "to LHDN": "e-CP22 for {name}", "CP22A for {name}". {name} is the preferred name from the staff record (owner, 19 November: a preferred name field is added; the bracketed payee name, `db.short_name()`, is the fallback). A migration merges open, unticked registration items; ticked ones stay in history as they were. | 12 | The reminders live in the records (`people_tasks`, `people_task_terms`), seeded from `rules.PEOPLE_TASKS`, with short names in `checklistbook.PEOPLE_NAMES`: the migration rewrites those and the Move setup `reminders` section |
| **One Next up row per unpaid statutory payment.** While a statutory payment for the month is entered and unpaid, Next up shows only its payment row ("Pay KWSP for October", overdue after the due date). The rule 14 check row shows only when there is no unpaid payment to point at (paid short, or never entered). | 1 | `hrp/nextup.py` (`_statutory` rule 14, `_to_pay` rule 5) and `statutory.next_up` (`hrp/statutory.py`): rule 5 already lists unpaid statutory payments, so the change is a de-duplication |
| **Rule 14 wording and target.** "…Check it on Statutory payables." (not "on the Statutory tab"), opening the Statutory payables page, with the meta "Accounting › Statutory payables". | 7 | `hrp/nextup.py` line 462 |

### 4.3 Design-sweep decisions that change app behaviour

Of the sweep's 28 decisions, these change what the app does. The others only settle the boards' sample data, and the
build ignores them.

| Decision | Change | Slice |
|---|---|---|
| Payment names | None: the boards now follow the app ("KWSP", "PERKESO", "PCB" for payments; "EPF (KWSP)" and the other kind words for statutory kinds). | — |
| Reminder titles | Next up shows joiner and leaver reminders by their title with the preferred name ("e-CP22 for Daniel"). The new HR date rows (probation, permit) carry no name. | 12 |
| Documents missing | The Overview counter counts **checklist items** whose documents are missing; the checklist gets a "Missing documents" filter it opens. | 1, 2 |
| Rollover banner | Counts only the open month's Next up rows of the company it names. | 1 |
| Card and tab links | Every card and cross-page link opens the named tab or filter, through the address. | 0, then each slice |
| Discard and Undo | "Discard your changes?" on every form, except a dialog that discards a whole new item. Every Setup toast that confirms a change offers Undo. | 0, 10 |
| Many rows | Every new list has a many-rows state ("Showing 25 of 120", "Show 25 more"). Exception: six boards drawn before the scope (Setup, SetupCompanies, SetupParties, SetupChart, SetupMatching, SqlBooks) draw none; the sweep accepted that, so slices 9a and 5 build those states from the States patterns, without a board. | each slice |
| Budget with no balance | With no ringgit balance entered, Funds to request reads "Enter the bank balance to see funds to request", the fund-request print is hidden, and the print says "not worked out, bank balance not entered". Paid against the budget counts payments up to the balance date (already done in `hrp/budget.py`). Not done: the no balance state (a blank balance counts as 0 today), the balance read only from the stored budget (the browser keeps a copy today), and the bank label from the company's own account. | 8 |
| Paid date typed in | A payment can be paid with a typed date while the statement isn't imported, noted "Entered by hand"; the payment shows when its linked voucher changed in SQL, with "Move the link on the SQL import page to follow it". | 3 |
| Payment types | Setup's payment types are the one list on every page. The "Needs approval" default is set per type, following SetupTypes: no for Statutory, Utility / telco and Money received; yes for every other type, including Salary, Director allowance, Rental, Consultant fee, Other payment, Staff claim, Staff claim - overseas service, Inter-company transfer, Salary advance, Payroll run, and any type a company added. Slice 11's migration sets this default on every type in use. Owner-confirmed on 19 November: the Yes for Staff claim - overseas service, Inter-company transfer and any type a company added (the design sweep, D12, named only the others). | 11 |
| No approvers | A company with no approvers cannot print a form; Approvals says so and links to Setup. Form (AF) and advance (SA) numbers run app-wide, not per company. | 11, 14 |
| Bank reconciliation statement | The printed statement, the No money moved pairs, and the bank-rec upload states. | 4, 11 |
| Signature block | Every printed form has separate Signature and Date lines; with one approver it reads "The approver's signature approves this form." | 4, 11 |

### 4.4 Overview card rules (slice 1)

The 18 November design: one headline, one note, company lines only with All companies, four cards per row. With All
companies, money cards show one line per company marked Kept in SQL Account or Kept here. Every Accounting card for a
Kept in SQL Account company shows the date SQL's data runs to. A card that fails shows "Could not load, try again"
without hiding the others.

| Card | Shows | Follows the month? | Empty | Out of date | Opens |
|---|---|---|---|---|---|
| Needs attention | Past due, Part paid, Documents missing, Lines to explain, Not in SQL (Kept in SQL Account only); grey at zero | Yes | "Nothing needs attention" | | Each counter its own list |
| Checklist | Items done of total, "18 of 27" | Yes | "No checklist for this month yet" | | Monthly checklist |
| Due and overdue | Number and amount due in the next 7 days, and overdue | No, from today | "Nothing due" | | To pay, filtered (the register's Not paid tab until slice 11) |
| Funds to request | Still to pay less the bank balance on the Budget's balance date | Yes | "Enter the bank balance to see funds to request" | | Budget |
| Paid without approval on file | Count, including Paid more than approved and Paid, approval refused | Yes | Hidden | | Approvals, filtered (slice 11) |
| Bank | Balance per account at the latest statement line, with its date; the month's money in and out | Yes | "No statement imported for <month>" | "Statement runs to 12 Nov" | Bank and reconciliation |
| Profit or loss | This month and the financial year to date | Yes, plus year to date | "No books yet" (Kept here); "Nothing fetched from SQL yet" | "SQL data runs to 12 Nov, fetch again" | Books › Profit and loss |
| Customers overdue | Number and amount of customer balances **older than 30 days** inside the tracked period; balances brought forward from before tracking are not counted and show apart as "Before tracking" | No, as at today | "No balances" | "as at 12 Nov, fetch again" | Customers and suppliers, customers overdue |
| Suppliers due | Owed to suppliers, due in the next 14 days and overdue | No, as at today | "No balances" | "as at 12 Nov, fetch again" | Customers and suppliers, suppliers due |
| On leave | Names on leave today and a count for the week; never the leave type | No | "Add your staff to see this" | | Leave, team calendar (slice 13) |
| Dates coming up | Probation ends, contract ends, passport and permit expiries in 60 days, counted with no name; this month's birthdays and anniversaries, day and month only | No | "Add your staff to see this" | | Staff › Calendar and reminders, filtered (slice 12) |
| Headcount | In employment today; joiners and leavers this month | No | "Add your staff to see this" | | Staff (slice 12) |
| Requests waiting | Waiting for approval; approved, waiting to pay | No, now | "Nothing waiting" | | Approvals (slice 11; HR requests from slice 14) |

**Never on the Overview:** a salary or pay figure, payslip, IC or passport number, bank account, address, tax or EPF
number, a reason or type of leave, a medical detail, a claim receipt or one person's claim, an age or year of birth.
The payroll total shows only as one Payments line ("Salaries, October").

### 4.5 Approvals and To pay rules (slice 11)

- **Requests.** For now a request is a payment that needs approval (a supplier bill, a recurring set-up or amount
  change). Claims, advances and salary runs join the same model in slices 14 and 15. Statuses: Draft, Waiting for
  approval, Approved, Not approved, Paid, approval refused, Withdrawn, Paid, Recorded, Done.
- **Forms.** Code AF-yymm-nnn, a keyed check and a QR. Up to 3 approvers per company, printed with signature lines;
  any one signature approves. Single, batch and mixed forms. An approver who is the payee is struck through ("Can't
  sign: payee"); with one approver it is "Self-approved" and listed in the audit pack.
- **Upload.** The code is read from the PDF's text, from the QR in a scan or photo, or typed. The date on the form is
  typed; the upload date is kept apart. A digitally signed PDF's signer is matched to the approvers. A paper scan asks
  which approver signed, and shows "Approver chosen by <name> from a paper scan". Cases: some requests changed, no
  longer matches, uploaded twice, signer not an approver.
- **Locks.** Once approved, a request is locked. Changing its amount, payee or lines sends it back to Draft and voids
  the approval (kept in history). Not approved and Withdrawn need a reason.
- **The Approval marker** on every payment: Not needed, Waiting, Approved by <name> <date>, Paid without approval on
  file, Paid more than approved (RM x), Paid, approval refused. Approval never blocks a payment.
- **Paid without approval on file** list, and Approved after payment with both dates; the checklist item "Approvals on
  file for every payment" ticks itself when the month's list is empty.
- **Month review.** MR-yymm-company, printed, signed by one approver, uploaded the same way; "Month reviewed" ticks
  when it is on file.
- **Declared names.** Until sign-in (slice 16) the app cannot know who is at the keyboard, so "who" at each step is
  the name chosen or typed there: the requester, who entered or paid the payment, and who chose the approver from a
  paper scan. Each is stored with its step and labelled "declared, not verified" in the audit pack.
- **Warnings, never blocks:** the same declared name as requester, payer and approver. AuditPackHR's "Steps done by
  one name alone" page lists, per month, every request where they were the same name.
- **Approvers.** Kept per company with dated history; an old approval keeps the name as it was. Creating or changing
  the secret is logged; it is never in a Move setup file. Approver names in Move setup sit behind a checkbox.
- **Recurring.** Approved once, when set up or when its amount changes ("Amount changed: needs a new approval form"),
  or per payment where the row says so.
- **To pay.** Approved and not-needed items, not yet paid, grouped as overdue, this week and later, with Excel.
  Selecting several and pressing Pay makes one payment per item, all with the same bank reference; slice 4's
  one-line-to-many link matches them to the bulk bank line. Unapproved items show only on Approvals.

### 4.6 HR staff rules (slice 12)

- **Who is staff** (17 November): directors on the payroll are staff records (they have EPF and PCB). Contract workers
  stay payees unless they are on the payroll.
- **From payees to staff records:** joiner and leaver reminders come from recurring salary rows until a company has
  staff records, then from the records (slice 12 block).
- **The record:** personal (including a **preferred name**, used in reminders, with the bracketed payee name as the
  fallback), job, pay (salary history from a date, never overwritten), statutory numbers, PCB details,
  documents with expiry dates (stored under a code, not the person's name), emergency contact, notes.
- **Worked out:** EPF rate group, SOCSO category and EIS cover from date of birth, citizenship and first-contribution
  date, changing from the month after the 60th birthday (common practice, marked "check with KWSP and PERKESO").
  Override only with a reason. Lindung 24 Jam covered or opted out from a date.
- **Payslip password:** the IC number without dashes by default (passport number for a foreign worker), or a personal
  password set by HR, stored encrypted, never shown again, resettable. It appears in no list, export or audit entry.
- **Privacy:** IC masked to the last 4 everywhere on screen; race and religion optional and out of exports by default;
  the Excel export asks for columns with sensitive ones off, and is logged as a read; the staff record PDF shows the
  full IC and is marked "Confidential: personal data".
- **Leaving:** "Left" with last day and reason; no delete once the person has pay, leave or claims; CP22A or CP21
  reminders from the reason, which start the tax-clearance hold (shown in To pay with slice 15). Kept 7 years after
  leaving, then listed for removal with a confirm. A move to another company makes a leaver and a joiner, linked.
- **Reminders** from the record: birthday and anniversary (no year), probation 30 and 7 days before, contract 60 and
  30, passport and permit 90, 60 and 30; joiner and leaver tasks on the month's checklist as today, now from the start
  date and last day; mark done; one-off reminders.
- **Public holidays** per company: state and rest day; 2026 Wilayah Persekutuan Kuala Lumpur bundled (2027 only once
  checked against the official list); the five holidays fixed by law locked; untick down to 11, never fewer; moving
  dates marked; one-off days; replacement days worked out from the rest day.

### 4.7 HR leave rules (slice 13)

- Working days skip rest days and the company's public holidays. Entitlement is the legal minimum by years of
  service, using the person's work location (Peninsular Malaysia and Labuan, or Sabah and Sarawak with a note).
  Prorated for joiners and leavers.
- Leave above the legal days, or a policy value set above the law, shows a warning only, never refused. A policy below
  the legal minimum is refused. Over-balance and clashing leave are warned about, never refused.
- Cancelled leave stays with its reason; its days go back to the balance. Maternity asks HR to confirm eligibility.
- Opening balances import, year-end carry-forward, balances at a date, Excel of every list. Unpaid leave days are kept
  for payroll; a company without payroll in the app gets the note to deduct them by hand.

### 4.8 HR claims and advances rules (slice 14)

- Claim types per company: expense account, optional monthly limit, receipt required. Over the limit is flagged, not
  refused. An overseas claim needs its self-billed e-Invoice, as today.
- A claim goes on an approval form, then to To pay, and is paid on its own, never through payroll. Its receipts become
  its payment's documents; the claim and the payment link to each other.
- A director's own claim or advance needs a different approver.
- Advances: amount, monthly deduction, from and to month, as today, now under HR with an SA number. Warnings, never
  blocks, when an advance is over one month's pay or a month's deductions pass 50% of wages. A leaver's balance is
  deducted within that limit and the rest kept as an amount to collect.
- Bookings for a Kept here company (journal and payment vouchers) wait for stage 2.
- Existing advances keep their payee and gain a staff record where one exists; the rest move when HR links the payee
  (slice 14 block). Claims and Advances each have an Excel export.

### 4.9 Payroll rules (slice 15)

- **Settings per company:** "Runs payroll in this app", HRDF registered (off by default, with a warning at 10
  Malaysian staff), employer numbers. Pay items with their ticks (EPF, SOCSO and EIS, HRDF, PCB normal, PCB
  additional). Rates and tables with the date they apply from, matching the Workbook check's rates. Minimum wage.
  Pay rules (a less generous rule is refused). Yearly form due dates; the monthly due days stay on Statutory accounts.
- **The run:** Draft, Checked, Approved, Sent to pay, Filed, plus "Waiting for SQL record" and "Recorded" for Kept in
  SQL Account. Self-checks before approval. Refused while recurring salary rows are in use for the same people and
  month. Warned when approved after the 7th. Figures frozen once approved or sent to pay; recalculating an old run is
  for comparison only.
- **Outputs:** payslip PDF (IC masked, "Approved by", password as in 4.6, emailed with the rule named and never the
  password; each send or failure in the audit trail); monthly summary; per-authority totals that become the statutory
  payments; bank payment list; EPF, PERKESO and e-PCB Plus files; the journal summary that Fetch matches for a Kept in
  SQL Account company. EA forms and Form E before the first February after go-live.
- **Leaver's final pay** with "Hold until tax clearance" until LHDN's letter is uploaded or 90 days pass.
- **Parallel run:** the app's figures beside the month's latest Workbook check, every difference listed, signed off
  with a declared name. **Switch-over** stops the company's recurring salary and statutory rows from the signed-off
  month.
- **Opening year to date** imported once, with a preview.

---

## 5. New features kept from the design

These are not on screen today. The owner chose to keep them. Each is built inside the slice named. Some already
have part of their server support; the column says only what is left, to be checked against the app first.

| Feature | Server work left | Size | Slice |
|---|---|---|---|
| Document viewer beside the payment dialog, and Download; later also claim receipts and signed forms | The file route already serves inline, or as a download with `?download=1`; left: check the file type before serving inline | S | 3; receipts 14, signed forms 11 |
| Bank account field in the payment dialog | The save already takes `account_id` (checked by `own_account()`); left: recheck both accounts' reconciliation when it changes | S | 3 |
| Drag and drop on the SQL file box | None | S | 5 |
| Sidebar badges: Next up rows per area, plus the Approvals and To pay counts (blue; To pay red when overdue) | Next up rows carry their area; one cheap counts route | S | 0; counts 11 |
| Overview extras: Funds to request (now a card), Recent activity (HR and payroll-check events with no private detail), Needs attention, the switcher as company filter | Activity is read from the audit trail (`/api/activity` exists) | M | 1 |
| Backup extras: recent backups, password strength meter, Restoring card, "am I backed up" | Backup events read from the trail | S | 9b |
| First run, with "Where are the books kept?"; "Add your staff" as next step | None (setup-file import exists) | S | 9a; next step 12 |
| Undo on toasts, every rebuilt page and every Setup toast | A short-lived undo record per action, in the audit trail as its own entry | M | 10, then each slice |
| Search (Ctrl K), with staff and requests, and the actions Add leave, New claim, Print approval form, Upload a signed form | A search route; later slices add their records | M | 10; staff 12, requests 11, leave 13, claims 14 |
| Notifications bell with read state: approval form uploaded, form doesn't match, leave ending, permit expiring | An events table and a read marker | M | 10; events 11 to 13 |
| Sign in, session timeout, user menu, real names in the audit trail | Accounts, password hashing, sessions, `who` on every entry | L | 16 |
| Phone photo of a signed form (the fifth phone screen) | | | Deferred with the phone design |

---

## 6. Order and rough effort

### 6.1 Phases

| Phase | Slices | Sizes | What the owner gets |
|---|---|---|---|
| Redesign build | 0 to 10 | 5 L, 6 M | The whole app in its new shape, the stage 1 fixes, the kept features |
| HR step 1 | 11 to 14 | 4 L | Approvals on paper, To pay, staff, leave, claims and advances |
| Payroll | 15a to 15c | 3 L, then 2 to 3 months of parallel run | Payroll in the app, then the switch-over |
| Users and access | 16 | 1 L | Sign-in and access rights, with hosting; built when hosting is decided, and stage 2 does not wait for it |

Payroll is the largest and riskiest part: its figures must agree with the government calculators month after month
before the switch-over.

### 6.2 What can run side by side

**Never side by side:**
- Anything with slice 0: every other slice builds on it.
- Two slices that both add migrations, unless their numbers are agreed first (one chain in `hrp/db.py`).
- Two slices that both change `hrp/nextup.py`: 0, 1, 7, 11, 12, 15 (and 13, if it adds Next up work; its block has none today).
- Slices 5 and 6: both take code out of today's SQL page.
- Slice 11 with any HR slice: they all build on its request model.
- Slice 1 beside or before slice 8: Funds to request needs 8's Budget rules.
- Slice 11 while any of slices 0 to 10 is still open.

**Side by side, after slice 0:**
- 8 (Budget and Recurring) beside 2 then 3 (register, then dialog); then 1 (Overview) once 8 is merged.
- 2 then 3 beside 5 then 6 (SQL import, then e-Invoices).
- 4 (Bank) beside 9a (Setup), once 3 is merged.
- 7 (Books) after 5, beside 9a or 9b; 7 and 9a in either order.
- 13 (leave) beside 14 (claims and advances), after 12.
- Stage 2, after payroll, beside or before 16 (16 waits for hosting).

With one reviewer, two slices open at a time is the practical limit.

### 6.3 Where the owner clicks through

Every slice ends with a click-through on sample data. These are the larger walk-throughs:

| After | The walk |
|---|---|
| Slice 0 | A normal month's work inside the new shell: nothing lost, every page at its new place |
| Slices 1 to 4 | Month-end in the new face: Overview, register, checklist, a payment, reconciliation and its printed statement |
| Slices 5 to 10 | The whole redesign: SQL fetch, e-Invoices, Books, Budget, Setup, audit pack, search, Undo; light and dark; keyboard only |
| Slice 11 | A paper round trip: print a form, sign it, scan it, upload it, pay from To pay, print the Month review |
| Slice 14 | HR step 1: add a joiner, record leave, a claim from entry to paid, an advance |
| Slice 15 | Each parallel-run month's comparison and sign-off, then the switch-over |
| Slice 16 | Sign in as each kind of user, with hosting |

---

## 7. Open decisions and known design leftovers

### 7.1 Decisions still open for the owner

Decisions 1 and 2 are closed (below); the numbers stay as they are.

3. **How payslips are emailed** (slice 15b). The boards draw emailed and failed payslips "with the mail server's
   reason". Which mail account sends them, and where is it set? Nothing in the sources decides this. **On hold
   (owner, 26 November):** 15b shows Email payslips as a Coming soon placeholder; payslips print and download as PDF.
4. **Maybank bulk payment** (slice 15b). The scope says to confirm, when payroll is built, that the company uses
   Maybank's bulk payment file. **On hold (owner, 26 November):** 15b shows the bulk file as a Coming soon
   placeholder.
5. **Hosting** (slice 16). Where the app is hosted, and when. Sign-in is built with it. Stage 2 does not wait for
   this decision. **On hold until the owner is ready (26 November).**
6. **Reading QR codes from scans and photos** (slice 11). Already approved by the owner on 16 November: add a
   QR-reading library when HR is built (for example zxing-cpp). Still to confirm in slice 11: which one, checked for
   offline use on Windows and its licence (some ship a native file, a DLL, with the app); `segno`, already there, only
   makes QR codes. A typed code is the fallback either way. Signers of digitally signed PDFs are read with `pypdf`,
   already there, with no new library. (26 November: confirmed as decided; the pick is a build check in slice 11.)

**Owner answers of 26 November** (built in slices 0g and 9c, wave 3.1b; details in the stages document, section 5):
company switcher shows full names as the boards draw; the import preview counts starter checklists (already so);
Matching words get the Move grip and "Try a voucher description" now; First run's reason box is filled with
"Started this install from <file name>."; the shell loading fix is planned as slice 0g; Required documents becomes the
board's matrix, replacing 9a's departure (table and drawer).

**Closed since the old plan:**
- **Decision 1, fonts** (slice 0): decided 19 November, bundled. Inter and Space Grotesk (variable, SIL Open Font
  License) are in `static/fonts/` with `fonts.css` and the two licences. Slice 0 links `/static/fonts/fonts.css` from
  `index.html`.
- **Decision 2, sign-off with items left** (slice 4): owner, 19 November: **no**. Keep today's rule, the book closing
  must equal the bank closing. The boards already keep it. Slice 4 does not wait on it.
- KWSP on Next up (one row, 19 November); the tenant sample figure (sample data only);
sign-in timing (with hosting, slice 16).

**Checks, not decisions, before payroll goes live:** whether the 60-and-over rates start in the birthday month or the
month after (KWSP, PERKESO); Lindung 24 Jam's banded amounts and rounding (PERKESO); whether the company is registered
with HRD Corp; the official 2027 Kuala Lumpur holidays.

### 7.2 Design leftovers to handle during the build

From the final sweep and `packageK-notes.md`. None needs the canvas redrawn before the build starts.

| Leftover | What the build does | Slice |
|---|---|---|
| Phone boards still carry old wording ("KWSP (EPF)", "e-CP22 for the joiner") and links to Company.dc.html | Nothing: phone is deferred | — |
| MobileApprovalPhoto is linked from five boards but not drawn | Those links show no phone action; on the computer the upload is on Approvals | 11 |
| Approvals does not list printed reconciliation statements waiting for their signed copy | List them on Approvals' Waiting tab, since their upload uses the same screen | 11 |
| AuditPack does not show the signed statement and its sign-off note | Show both on the pack's reconciliation page, as the scope says | 4 |
| Payment and DarkPayment "Open on Purchases" lands on Sales | Link it to the Purchases placeholder | 3 |
| ToPay's Kept here paid toast names "PV2611-001" without the company prefix | Stage 2 wording; ignore now | — |
| States and DarkPalette show a generic "November payroll has started … 3 things left" banner | Use the Overview's wording ("November has started", the named company's count), with no "payroll" | 1 |
| SetupMove's counts ("2 companies"; totals that include the stopped company) and FirstRun's counts disagree | Counts come from the app's setup file (`hrp/setupfile.py`: stopped rows in, deleted rows out) | 9a |
| Requests waiting opens Approvals only; "approved, to pay" is in its note | Build as drawn | 1 |
| The empty Funds to request and Bank sentences wrap to two lines | Allowed | 1 |
| PrintHrLists draws only two people's records and October's lists | The build prints any person and any period | 12 to 14 |
| AF-2611-003's over-limit line prints plain (the limit was set after printing) | Intended: a form prints its requests as they were at printing | 11 |
| Audit entry numbers on the Setup boards (1xxx) disagree with the trail's (4xxx); two Maybank savings numbers; Recurring's "Add to Oct" on a paid bill; the Telephone & internet bank line | Sample data only; the app shows real numbers | — |
| Two boards print warnings from their checker (Sql reports-only, SetupChecklist reminders) | Board scripts only; not app behaviour | — |
| `$preview` heights of Main, DarkOverview, OverviewCards and Foundations are estimates | Canvas layout only | — |
| Company.dc.html kept as an unlinked source | Retire it from the canvas once slice 2 is merged | 2 |
| AuditTrail draws record filters for Approvals, Claims, Salary advances and Users and access, but none for payroll runs | Each slice adds its filter (11, 14, 16); slice 15 adds a Payroll runs filter in the same style | 11, 14, 15, 16 |
| Stage 2 states drawn on boards built now (Kept here vouchers on Payment, NewPayment, ToPay, HrClaim, HrAdvances, SetupRequired, payroll runs) | Each slice's "Waits for stage 2" list says what the app shows instead | 3, 9a, 11, 14, 15 |
