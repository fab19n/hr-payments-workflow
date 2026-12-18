# HR Payments

A personal tracker for a group of companies' monthly payroll, statutory and supplier payment cycle.
It keeps every supporting document with its payment, so the month can be printed and filed as one audit pack.

## Start it

Double-click **Start HR Payments.bat**. Your browser opens at http://127.0.0.1:8626. Keep the black window open while you work; close it to stop the app.

## Where your records are

Everything is stored in `C:\HR-Records`, not in this program folder:

| Folder / file | What it holds |
|---|---|
| `records.db` | Payments, checklist, bank statement lines, activity log |
| `documents\<AISB or AI>\<YYYY-MM>\` | Uploaded documents, one folder per payment. Files are made read-only and fingerprinted at upload. |
| `audit-packs\` | Generated audit pack PDFs |
| `exports\<company>\` | Auditor packages (zips) built on the Audit pack page |
| `company-assets\` | Each company's logo and signature, uploaded in Setup › Companies and printed on its invoices |
| `backups\` | Zip backups made from the Backup & log page |
| `seed.json` | Starting payees and accounts, read once on first start. An optional `"names"` gives the real names for the made-up related company and tenant in the built-in checklists (`rules.PLACEHOLDERS`), so they never sit in the program |

The app only listens on this PC (127.0.0.1) and contacts nothing on the internet itself. The MyInvois links on the e-Invoices
page, and the QR codes on printed invoices, point to the tax authority's MyInvois site (myinvois.hasil.gov.my): your
browser opens it only when you click a link or someone scans a code. Don't put `C:\HR-Records` inside OneDrive or
Google Drive.

The app answers more than one request at a time: pages and reports, which only read, are answered side by side, so a
long report (Profit and loss by month, the Overview charts for All companies) never holds up another page. Every request
that can change the records (every save, and a download noted in the audit trail) runs one at a time, so each save is one
entry of its own in the audit trail, keeps its Undo and gets its own voucher number (review R16).

## Backups

On **Backup & log**, type a password (at least 12 characters) twice and press **Make encrypted backup**. This writes
`HR-Records backup <date> (encrypted).zip` (AES-256) in the `backups\` folder, then opens it again and checks every file.
The password is typed each time; it is never saved or logged. As it is typed, the page ticks off the two rules (at least
12 characters, both the same) and a meter says how strong it is (guidance only). **Backup on this PC only (not
encrypted)** asks first, then makes a plain zip.

The top of the page says whether you are backed up: the newest backup the audit trail recorded, encrypted or on this PC
only (today, a few days ago, or older than the reminder set in Setup › General settings), or none yet, and whether it
was encrypted. When the last one is on this PC only, it also says when the last encrypted one was (or that there is none
yet), as only an encrypted backup can be kept off this PC. When the newest backup's file is no longer in the backups
folder on this PC and it was never copied to your backup folder, it says **Your last backup is no longer on this PC**
instead: "You are backed up" shows only while a backup file is really there (a file with nothing in it counts as gone too).
Next up's backup row counts such a backup as none: it says **Last backup file is missing** with the day it was made, until a
new backup is made. Next up's backup row and the Audit pack's Next step count
backups the same way, from the same trail entries, so the three always agree; Next up's row adds "on this PC only" when
the last backup wasn't encrypted. Records whose backups were all made before the trail recorded them (before 12 November
2026) take the activity log's last "Backup created" line instead, which doesn't say whether it was encrypted, so they
aren't told "never". **Recent backups** lists the last
five from the trail, each saying whether it was encrypted, its size, where it was copied and whether the file is still
in the `backups\` folder. **Check documents haven't changed** names each document whose file is missing or changed since
it was uploaded. The activity log says who did each thing.

Before a program update changes the records, the app saves a copy of `records.db` in the `backups\` folder
(`records-before-update-<date>-<time>.db`). **Copies made before updates** on the Backup page lists them, newest first,
with when each was made, its size and the update its records were at, and says plainly that each is a full copy of the
records, staff records and pay included, and is not encrypted. **Remove** on a copy asks first ("This copy is deleted for
good") and is noted in the activity log and the audit trail. Nothing removes them automatically: the newest is kept
unless you remove it. Recent backups counts them too.

**Backup folder (optional)** is where encrypted backups are also copied (saved in `settings.json` as `backup_dir`). Put it
inside your OneDrive folder, for example `C:\Users\<you>\OneDrive\HR-Backup`, and OneDrive uploads it. Only encrypted
backups are copied there; a plain backup stays on this PC. After you mark a month as filed, the app offers to make an
encrypted backup, and the Audit pack page shows it as the **Next step** until a backup has been made since the filing
(one on this PC only counts too, and the filed banner then says it isn't encrypted).

`settings.json` is kept in the program folder. When the `HRP_DATA_DIR` environment variable is set (the tests do this),
the settings are kept in that folder instead and the program folder's file is neither read nor written.

Only the contents of an encrypted backup are protected. The names of the files inside (the documents and
company-assets folders) can be seen without the password, so avoid putting a person's name in a document's file name if
the backup goes to OneDrive.

### Restore from an encrypted backup

1. Close HR Payments.
2. Open the zip with 7-Zip (Windows Explorer cannot open AES zips) and type the password. Without the password the backup
   cannot be opened.
3. Copy `records.db`, the `documents` folder, the `company-assets` folder (the logos and signatures printed on
   invoices), the `audit-packs` folder (the audit packs built, so the checklist still finds each filed month's pack), the
   `exports` folder (the auditor packages) and `voucher-numbers (from backup).json` from the zip into the records folder (`C:\HR-Records`), replacing
   what is there (keep a copy of the old folder first). Leave the folder's own `voucher-numbers.json` where it is.
4. Start HR Payments again. It takes the higher voucher number of each series from the backup's note, the folder's own
   `voucher-numbers.json` and the copy in the **Backup folder** (when one is set), so no voucher number is given twice.
   On a new PC, set the same **Backup folder** as before (it holds the numbers given since the backup too). When
   `voucher-numbers.json` is missing though numbers have been given, the start-up log and the Backup page say so.

Records saved by a newer version of HR Payments (a backup made on a PC with a later version, or after going back to an
older program) are never opened by an older one: start-up stops and says "These records were updated by a newer version
of HR Payments. Install that version or newer before opening them.", and changes nothing in the records folder. The
check reads the records the same way wherever the records folder is, a network share or a mapped drive included.

## The Overview and what to do next

The **Overview** is for the company in the top bar, or for all of them. From the top: a notice when the audit trail needs
attention; a note once the next month is set up and the one on show still has things to do; the month's heading with
today's date, **Open budget** and **Add a payment**; **Next up**; the **Needs attention** strip; then the cards.

**Next up** is what is due or waiting, worked out from your records each time the page is drawn (nothing is stored, so a
row goes as soon as the records show it done). Most urgent first: by priority, then overdue, due today, due soon, later.
Each row has a due pill (red overdue, amber today or within 3 days, grey later) and **Go**, which sets the company and
month and opens the payment, the checklist items or payments the row names (marked for a moment), the Bank statements
page on the right account with only the lines to explain, or the SQL, Budget, Audit or Backup page. On a "Pay ... by
6 Nov" row, **Go** opens the Budget page as at today, which is what the row adds up (not the balance date you saved
there; a note offers it). It shows 7 rows; **Show all** lists the rest, kept for the Overview of all companies and of
each company apart. **Open backup** on the backup row goes to the Backup page, where the password is typed. The payments
register and the Monthly checklist link to the company's to-dos there. Months still open from before are named in one
line under the list; they only give the rows that cost money or risk a penalty (payments not found, statutory payments
past the legal deadline, part paid, lines to explain), so with nothing due the card says so rather than "All caught up".
A statutory payment not recorded as paid gets a row from 3 days before its legal deadline. Once a pack is built, a row
stays until you mark the month as filed (the Audit page asks "Printed and filed?" whenever the pack is up to date). A
page drawn on a new day (a click, or coming back to the tab) sets up the new payroll month and moves to it if it was on
the one before.

**Needs attention** has a link for each count that is not 0 (past due, part paid, documents missing, lines to explain,
not in SQL), naming the company with All companies, to what it counts; with nothing to do it says so, with the day each
filed month was filed. Past due counts every payment of the month not paid yet and past its due date, whatever its word
(waiting for a statement or SQL's record, not on the statement, past the legal deadline), and **Past due in other
months** counts those of the company's other open months (not filed, from the first month tracked), opening the oldest,
so the strip never says there is nothing while Due and overdue shows a payment overdue. Counts only, never an amount.

The cards: under **Payments**, Due and overdue, Checklist and Still to pay excluding pay. Due and overdue says what its
amounts leave out (pay and zakat payments are counted, never added in); its link opens the oldest month it counts, and
when it counts more than one month it links to each month's Not paid list too, with how many each holds, as the
Payments register shows one month at a time (review R57). Under **Accounting**, Profit or loss, Customers
overdue, Bank and Suppliers due; those with nothing to show for any company in view are listed together under **Nothing
to show yet**, once all four are read (a card that could not be read stays in its place with **Try again**). The **HR**
cards show only once one of them has something to show, or could not be read. Each card's **?** says where its figures
come from, its **Open** link goes to its page, and with All companies a row for each company goes to that company's (5
rows, then **Show all companies**). Customers overdue and Suppliers due say **No books kept here** for a Kept here
company with nothing in its books yet (never None, which would read as nothing owed); with All companies it is left out
of the total, which says so ("leaves out ...: no books kept here").

Under the Accounting cards are two **charts** (`hrp/bookcharts.py`, `static/js/pages/ovcharts.js`): the **cash position**
(the bank's book balance at each month end) and **income and expenses** (two bars a month), from the same figures as the
Books page's Balance sheet and Profit and loss. They cover the company's financial year that holds the month on show, up
to the latest data kept, and each says its period, with a line of totals, the figures of a month on hover or keyboard
focus (arrows move along the months), the figures as a table (closed until asked for) and **Open Books** for the same
dates. A month with no figure is marked and said in words, never drawn as nothing; one the journal was not read for in
full is marked as possibly incomplete. With All companies each company with books has its own pair (companies are never
added together) and the others are named under them; with no company in view to draw, the charts are listed under
**Nothing to show yet** (a company kept here has no books on the Overview, as for Profit or loss). Where the bank
accounts can't be totalled (another currency, or one with no G/L code), the cash position says why and offers each
account. The charts are read apart from the cards, which don't wait for them.

## Search

**Ctrl K** (Cmd K on a Mac), or the search box at the top of every page, opens search over this PC's records: payments
(by description, payee, type, our voucher no., SQL's PV no., bank or e-Invoice reference, or amount: 1163.2, 1163.20, 1,163.20, RM 1163.20 and RM1,163.20 all find
RM 1,163.20: a leading RM, MYR or USD is left out, as it is in the Payments register's own search box and the bank line's link picker), bank lines (description, date, amount, account), SQL documents (doc no., description, payee, code, cheque
no., amount), documents filed on a payment or a checklist item (by file name), checklist items, Recurring payments (by
name and description) and Setup records. Every word typed must match, in capitals or small letters (accented letters
too); a payment with no amount yet is found by its words only. It searches the company in the top bar (all
companies on the Overview of all) and **This month** or **All months**; nothing found offers to search all months and
companies, in the search only. Results are grouped by kind, best match first (an exact PV or doc no. first), with at
most 3 of each kind when there are many (a result is a link: Ctrl or middle click, or Open in new tab, keeps this page);
Enter or a click opens the payment, the checklist item, the bank month's lines
to explain, SQL import or the Setup record (a record of another company opens with that company). With nothing typed it
lists your last few picks, **Actions** (add a payment, fetch from SQL exports, explain bank lines, import a statement,
make an encrypted backup, build the audit pack, and switch company when no window is open over the page) and **Go to**
the pages your company uses. Explain bank lines counts the lines on the page it opens (the newest month of the first
company that has any) and says how many wait in other months or companies. Add a payment in a filed month says it is filed. Arrow keys
move, Home and End jump, Esc closes. Search only reads: the words typed are never kept or logged (the black window's
request line leaves them out), a person's pay or zakat is never shown or found by its amount (nor the bank lines and SQL
entries linked to it, nor any entry of such a voucher edited in SQL, whatever its status, nor the documents filed on it), though it is still
found by its other words and never hides other records that match, and notes, account numbers, tax and registration numbers, bank
details and a recurring payment's amount are never searched. Your recent picks stay in this browser only, without
amounts. A link, the bell or a recent pick for a payment or checklist item removed since says it is no longer in the records.
A search for a company that isn't in the records (an old link, a company since deleted) or a month that isn't one
searches nothing and says so, with **Search all months and companies**: it never widens to every company by itself.
On a window narrower than 1280 px (a laptop with the side menu open) the search box is its icon and the company
button shows the company's code only, so the top bar stays on one row; on a phone-sized window search fills the screen.
A side menu name too long for the menu wraps to a second line, and shows whole on hover.

## Notifications

The **bell** in the top bar says what has happened since you last looked; what still needs doing stays in **Next up**.
Its number is how many you haven't read (read again at most once a minute, and straight after you save a change). The
numbers on the side menu (the to-dos of Next up) are read again straight after any change saved too (a payment paid,
added, changed or removed, a line linked, a statement imported, a checklist item ticked), not only once a minute. A to-do
counts on the menu item of the page its Go opens: payments to pay by a day open the Budget, so they count on the Budget (review R58). Open it
for the list, newest first, each naming its company: a bank statement imported (lines and how many matched), an SQL
listing imported (its counts), an SQL voucher whose amount changed after it was linked to a payment (told once, with no
figures; open SQL import to decide), a document uploaded to a payment or checklist item (never the file's name or its
type) or a payroll workbook checked on Payroll check (its company and month only, never a figure), the audit trail checked, and a backup made (encrypted and checked, copied to your backup folder, named by its
last part only, or kept on this PC). A person's pay or zakat is named only by its type and month. **The audit trail
needs attention** sits on top while changes made outside the app wait for a reason, and comes back unread when their
number changes or new ones come after the ones you read. Click a row to mark it read and open where it happened; **Mark all as read** has an **Undo** for 6
seconds; **All** and **Unread** are tabs, and **Show 50 more** reads older ones. Opening the list marks nothing (the bell's number fades while it is
open). Each
event is written by its action in the same save and kept in the audit trail, where it can't be changed; what you have
read is kept for each Windows user and is not part of the trail. On a phone-sized window the list is full width.

## Undo

The message that confirms a change offers **Undo** for 8 seconds (longer while the pointer or the keyboard is on it), and
the server keeps it valid for **2 minutes** after the change. It is offered on: a payment added (also from Recurring's
Add to month, when the month was already set up); a payment's references, notes, reason for a difference or paid date typed
in; a payment's amount, estimate (its amount confirmed), type, bank account, description or due date changed, with the account
lines, bank lines and budget line that followed it; a bank line explained that was waiting to be explained, and one already
explained that is explained again (it goes back to how it was explained before; a payment made from it is removed again); in
Recurring, a recurring payment added, saved, stopped, in use again or deleted and its salary advance added, saved or removed,
with the months' payments it brought into line (one added is taken off again with them); on the Budget page, a line added,
changed, linked to a payment or deleted (one or several); a No money moved pair confirmed or no longer confirmed; a bank statement imported or removed; a book opening removed; a payroll check's
Allowances as wages tick (the month's workbook is checked again with the setting put back); and in Setup, a record added, saved,
stopped, in use again, deleted (also a checklist item or a reminder) or put back, the order of matching words, the
statutory accounts added (one Undo for them all), which statutory kinds apply, General settings, a checklist item or reminder
added, saved, stopped or in use again (a checklist copied or started too, with the months' checklist items it brought into
line), required documents saved, a pasted list (one Undo for the list: what it added is deleted again, what it changed is
saved back), Tidy up (the payments and checklist items it removed come back; a voucher number it cancelled stays cancelled,
so a payment put back gets a new one), a printed company name removed, and a company's logo or signature uploaded or taken
off (the files stay in the records folder either way). Undo puts the change
back through the same rules as changing it by hand, as one new entry in the audit trail whose reason says "Undo of entry
N"; the trail shows "Undone in entry M" on the change and "Undid entry N" on the undo. It is refused, and nothing is
changed, when it is too late, when it was undone already (a second click or another tab), when the record was changed
again since (for a bank line explained, also the payment made or linked with it; the message offers the audit trail entry
that did it), when the Setup list was changed since, when something
was put on a payment added (a document, a bank line, an SQL voucher), or a bank line or voucher was put on a payment
whose paid date the change typed in, or a document, bank line or SQL voucher was put on a payment the save made (Recurring,
Create payment from a bank line explained again), or a record added since uses one the save added (a payment of a
recurring payment added by Add to month: "A record added since uses one this change added, so it can't be undone here.
Remove that record from its page first."), when its month (for a bank line, its statement's month) is filed (for a checklist, reminder or required documents save, also
the month the change runs from, so it works again once that month is reopened, within the 2 minutes) or a signed-off bank month
would change, when a value it would put back is no longer allowed (General settings' default type for new recurring
payments stopped since), or when the record is now in use. A save that changed nothing, and a change that did more than its
kind can put back (a bank account added that also set the payments with no account to the first one), offer no Undo.
A payment the save made that the Undo takes off again has its voucher number cancelled saying so ("Removed: Undo of the
recurring payment saved"), as Remove this payment says why. In
Setup, the record's window, when still open, shows the record as the undo left it. The Undo of an SQL voucher linked, created or ignored stays as it was (no
time limit); the trail keeps its reason, "Undone from the message". A payment removed and the other
removals (all but Setup deletes, Remove statement, and a recurring payment, salary advance or budget line deleted), filing, set-up
and sign-off, imports other than a bank statement's (a setup file imported too), backups, and a budget's own balance, date and
buffer have no Undo: change them back by hand.

## The monthly flow

1. **Recurring** – keep salaries, consultant fees, bills and statutory payments up to date. The current payroll month and the
   month before are set up from this list when the app opens; other months when you click **Set up this month**. Saving a
   change also updates the payments not due yet that you haven't changed by hand, from the current payroll month on;
   payments already due are left as they were, as they were most likely paid already.
2. **Budget** (by the 20th) – enter the bank balance and the date it was taken. The budget is the month's payments still to
   pay after that date, with the shortfall to request as funds; payments paid on or before it are already out of the
   balance and are listed under **Already paid**. A payment made in several transfers counts the ones after that date. An
   estimate whose bank lines so far add up to less (the fund requisition paid in tranches) is budgeted at the estimate
   until you confirm the amount in the payment; once the payment has nothing left to pay and its amount is settled (typed
   or confirmed, recorded by SQL, or its difference noted, not only what the bank lines so far add up to), its budget line
   has nothing left either, even when the line's own amount is higher, and says "Settled RM 100.00 under"; as at a
   balance taken before it went out, such a line counts what the payment still had to pay then (900 of a 1,000 line), never
   more than the line. A payment whose
   amount is only what its bank lines add up to, under its line's, offers the same Confirm tick in its window, which ends the
   rest of the line. A line whose own amount is blank (a bill not known on the 20th) counts what its payment still has to
   pay once the payment has an amount; the page names such lines above the table and under each one, and the Excel and
   the print add "no budget amount: its payment's amount still to pay is counted" to their description. A new balance typed while the one kept is for an earlier day
   is saved only once you say whether it is as at today or a correction of that day's figure; changing the date alone shows
   the budget as at that day and never moves the balance. When a payment is deleted its budget line stays, marked "Payment
   removed: not counted", until it is linked again or deleted (lines that lost their payment before this was in place are
   marked so by update 44, from the audit trail, except in a month marked as filed, and History notes them); in a month
   marked as filed, for every company, **Remove this payment** is refused, paid or not ("October 2026 is filed: reopen it
   on the Monthly checklist first."), and a payment that still goes another way leaves its line with its amount, words
   and type, marked "Payment removed: not counted" too (the one the app linked by itself as well, never put back as a counted line), so money already paid never
   shows as still to pay and the Overview's bills never become one person's pay; retyping such a payment to a pay type
   gives its line that pay type, as in any month, which changes no figure of the budget; a payment added by hand, from a bank line or from SQL is
   linked by itself to the one budget line it matches (same description, or same recurring payment when it is that
   recurring payment's one payment of the month; same currency) when that line is on no payment, and undoing the payment
   puts the line back as it was. **Set up budget** in a month after one with a budget copies its lines (a line marked "Payment removed: not counted" is
   left out, and History says so): a month in a line's
   description moves on only where a year sits with it (Oct 2026, Oct'26, Dec-26, 10/2026, 2026-10; December into January
   of the next year), so a name such as May Tan stays as typed; a copied line links to a payment of the same description
   first, and to one of the same recurring payment only when that is its one payment of the month and the line its one
   line left; a line whose recurring payment now pays in another currency follows it, at the payment's amount, and History
   says so. The Budget page is wider than the others; when the window is too narrow for both, Already paid and the help note go under the lines. Where the lines' table doesn't fit (a 1280 px laptop with the side menu open, a tablet, a phone), each line is a small block of its own, with Select, its number, History and Delete line on its top row, so the page never scrolls sideways; wider windows and the print keep the table (review R47). The Still to pay card counts lines, with how many have no amount yet; Delete line names a line with no amount as "no amount set"; the month's payments with no line are listed under **Payments not in the budget** (review R48 to R50). The table's TOTAL says how many lines are
   not paid yet instead of Matched while any is. A month marked as filed locks its budget (lines, balance, date, buffer
   and fund requisition) until it is reopened on the Monthly checklist; Excel and Print still work. No new payment can be
   added to a filed month either (by hand, Add to month, a bank line or SQL; an SQL import holds such vouchers and says why; **A filed month**, below, says what else is locked); in a filed month the Recurring page says **Filed**, with a link to reopen it on the Monthly checklist, where it offers Add to <month> in an open one (review R46). History notes each
   change to the balance, its date, the buffer and the fund requisition. A line's amount and the bank balance are capped
   as the other budget figures are (1,000,000,000,000; an overdraft below 0 is still taken), and the balance date must be
   from the start of the month before to the end of the month after. The date box left empty gets its last date back.
   **Delete budget**, at the foot of the lines, asks first and removes the month's lines, balance and fund requisition (never
   a payment), so **Set up budget** can make it again. The Overview's card **Still to pay, excluding pay** shows only the part of
   that figure that is not pay or zakat (everything except a salary, a director's allowance or a payment named for zakat
   or paid to a zakat payee: bills, the other statutory payments, PCB, EPF and SOCSO among them, claims, consultant fees
   and other payments), always, and says the full figure, with pay and zakat, is on the Budget page; for a month not set
   up it says so ("January 2027 isn't set up yet: set it up on the Monthly checklist to see what is still to pay", review
   R55). Due and overdue
   counts zakat payments apart, as it counts pay, never in its amounts, and so a one-person company's EPF, SOCSO and PCB
   (below). The card gives no
   pay, and nothing in it taken from or added to Due and overdue or Next up gives one person's pay, with two exceptions: a
   budget line typed by hand has no payment type, so it counts as other and is in the card (a person's pay typed into one is
   in the card's figure, as in the Budget's), and the Bank card's money out (for a statement whose only payment out is one
   salary, it is that pay). A line made from a salary or a director's allowance stays pay when it is moved to a payment of
   another type, so the card, Due and overdue and Next up leave out that payment too. A line moved onto a pay payment
   becomes pay and stays pay: a bill moved there by mistake is left out of those figures until its line is deleted and added
   again (a bill's amount may be hidden by mistake; a person's pay is never shown). A payment retyped to pay makes its line pay
   too (for good, even if it is retyped back), so the pay stays out of them when that payment is removed or the month is copied on. A line made before that, still holding a type that is not pay under a pay payment, is put right at the moment its payment is retyped, removed (by any route) or taken off, or its month is copied, without waiting for an edit.
3. **AISB / AI** – work through the checklist; click a payment to enter the paid date, bank ref, SQL PV no. and upload its documents.
   Pick or drop several files at once; each is kept as its own document (several transfer slips for one payment, say).
   Replace asks first. Each **＋** on a checklist item uploads that document; a checklist document can also be removed
   (the file stays on this PC, out of the audit pack). In a month marked as filed no document of a payment or checklist
   item can be removed or replaced, for any company ("October 2026 is filed: reopen it on the Monthly checklist to remove
   this document.", or "... to replace this document. Nothing was uploaded."); once the month is reopened it can. Checklist items the records can show tick themselves and say why:
   the bank statements imported for every account (and, for the reconciliation, balancing with every line explained and
   the reconciliation filed), a PV in SQL for each salary, each fund receipt's OR and validated e-Invoices for the month
   that add up to what was received, KWSP / PERKESO / PCB paid or their
   acknowledgement filed on the payment, each overseas claim's e-Invoice, and an audit pack built since the last document
   was added. Ticking an item by hand while something is missing asks **Tick anyway?** first. A salary's start date or
   last day adds reminders to the checklist of the month each falls due in, or until that month is set up the latest
   one set up, where it shows without counting in that month or its audit pack (e-CP22, PERKESO and KWSP registration,
   stamping over RM 3,000; CP22A): reminders to check, not legal advice. The stamping reminder goes by the recurring
   salary's Gross when it is set, else its usual amount when that is fixed; with neither known (the amount varies or is
   empty) it is added anyway and says, in place of the rule's "as the monthly salary is over RM 3,000", that it applies
   only over that figure and why the pay isn't known (the amount changes monthly, or no gross salary or usual amount is
   set), so check whether it applies.
   **Payroll check** (Monthly work, before paying salaries) – upload the month's payroll workbook (.xlsx). It is read by
   its headings and checked: each Summary row against its person's payslip (and that every link points at that
   person's own pay row, not another person's sheet, a month of the table or another workbook), the Summary's sums and
   totals, each payslip's year-to-date box against its monthly table (and YTD formulas that will go wrong next month),
   the sheet's own check cells, money with more than 2 decimals, and EPF, SOCSO, EIS and SKBBK against the rates as at
   Nov 2026 (in `hrp/payrollcheck.py`, to check each year). PCB amounts themselves are not checked. The report starts
   with a headline (things to fix before paying, to check, notes), then the Summary and each person with the cells, and
   the month's amounts to pay per person and per authority; **Excel report** exports it. The workbook is filed as the
   month's payroll summary on the checklist; **Check again** with a corrected file keeps the earlier checks listed. IC
   numbers show only their last 4 characters. While the latest check has things to fix, Next up says so in one line.
   A workbook whose Summary is for another month than the page's is refused with a sentence, and nothing is kept; in a
   month marked as filed no workbook is checked or kept, so the filed payroll summary is never replaced (reopen the month
   first), and the page says the month is filed and on which day. In a month with no checklist item asking for the payroll
   summary the page says so (the workbook is kept, not filed on an item), and says a month isn't set up only when it isn't.
   **Foreign worker** (update 53): tick it on a person of the latest check and the company keeps it, per person (known by
   the name and the last 4 of the NRIC, never guessed from a name or a passport number); the month's filed workbook is
   checked again with it (a filed month's check stays as it was). A foreign worker's EPF is then checked at 2% employee
   and 2% employer (on wages from October 2025, KWSP's Third Schedule), SOCSO at the second category (the employer's
   share only) and EIS as none, so an employee SOCSO or EIS share, or the local EPF rates, is to fix; SKBBK at 0 is to
   check, as Lindung 24 Jam is compulsory for them.
   **Allowances as wages** (update 54): each allowance column of the workbook is read on its own, by its heading as
   written (Transport Allowance, Fixed Allowance, Attendance Allowance...), on the payslips and the Summary; net pay, the
   Summary's TOTAL and the year to date take them all added up, so a workbook with one Transport Allowance column checks
   as before. A column adding the others up (Total Allowance) is their total, not an allowance of its own: those sums take
   it instead of them, it is never wages, and it is to fix if it isn't them added up. The monthly table's allowance
   columns are compared with the pay row's by heading, else left to right when headed differently ("Allowance" under
   "Transport Allowance"); a column headed only "Allowance" where the workbook names one allowance elsewhere (the
   Summary's "Transport Allowance") is that allowance and takes its setting. Which allowances count as wages is the company's setting, per heading (case, spaces and punctuation
   ignored), with two ticks on the page: EPF wages, and SOCSO, EIS and SKBBK wages. Until a heading is set, a transport
   or travelling allowance is left out of both (EPF Act 1991 s.2, SOCSO Act 1969 s.2) and every other allowance counted,
   and the check notes what it assumed. EPF, SOCSO, EIS and SKBBK (foreign workers too) are worked out on the basic plus
   the allowances counted, and each line names those wages ("on EPF wages of RM 2,300.00 (basic RM 2,000.00 + Fixed
   Allowance RM 300.00)"). A change is one save with Undo, and the month's workbook is checked again with it (a filed
   month's check stays as it was).
4. **Bank statements** – import each Maybank statement PDF. Lines are matched to payments automatically; explain the rest.
   The statement's account number is checked against the one in Setup by its digits only, so it may be kept there with
   hyphens or spaces. A statement in another currency than its account's is refused ("This is a USD statement; Main is in
   MYR."); one that shows no currency is taken as the account's. The import's message counts the bank charges and own
   transfers of the statement just imported only, and adds "The statement doesn't add up to its closing balance: check
   the PDF" when its lines don't come to the closing balance printed on it (review R51).
   A statement imported by mistake is taken away again with **Remove statement** (on the month's panel and its review),
   for any statement whose month is not marked reconciled ("Un-reconcile it first") and not filed, and whose lines paid
   no payment of a filed month ("Reopen it on the Monthly checklist first"), not only the latest. It asks first, naming
   what goes: its lines, the payments they paid (back to not paid, their paid date worked out again from what is left),
   its lines' explanations, the payments made from its lines (they stay as they are, with their amount and paid date,
   only unlinked: remove them yourself if they were wrong) and the account number the import filled in (cleared again,
   unless another statement of the account is left). Another account's own-account transfer that named this statement's
   line reads "other account's statement not imported yet" again. The PDF is kept, as a removed document is. The
   audit trail and History keep it as one entry, "Statement removed: Main, December 2026, 42 lines". Undo is offered
   straight after an import (it takes the whole import back, as Remove would; the months it set up stay set up; not
   offered when the import paid a filed month's payment) and straight after a removal (it puts the statement back
   exactly as it was; refused once a statement of the same account and month has been imported since).
   A line can be linked to a payment of the statement's month or the month before, and also to an older payment of the
   account the bank hasn't covered yet (a bill paid late, a cheque presented months later): the review's list and **More
   options** show those in a group of their own, **Earlier months, not yet through the bank**, never chosen by themselves.
   Such a payment is offered by its bank lines, not by its paid date: a cheque marked paid by SQL's voucher or a typed
   date when it was written, and a bill an earlier bank line paid only in part, are offered too. Payments of a filed
   month, or of a month before tracking, are left out, as they could never be linked. Linking one keeps the usual rules:
   a signed-off month is refused, and a payment is never linked past its amount. A line is linked only to a payment of the
   same company, paid from the statement's bank account or from none, and an SQL voucher only to one of its own company's
   (a page left open across a company switch is refused: "That payment belongs to another company: reload the page.").
5. **SQL import** (AISB) – sign in to SQL Account yourself, export the PV / JV / Cash Book listing to Excel, and import it here.
   Each entry's doc no. is saved on the payment it records; estimated bills take SQL's actual amount. Entries in SQL but not
   in the tracker are listed so nothing is missed. Re-importing the same export is safe.
   **Fetch from SQL exports** reads every listing exported from SQL Account in one click: in SQL, the arrow beside the print
   button › Export to Microsoft Excel Workbook, saved in `SQL Drive on SQL Connect › Download` (the browser then downloads
   it). The files are read by what they hold, not by their names, from your Downloads folder or the folder saved on the SQL
   page (`sql_exports_dir` in `settings.json`), and each document is shown once as new or already imported. A listing that
   doesn't add up to its own grand total, or belongs to another company, is left out with the reason; nothing in the folder is
   changed. It reads the Cash Book, Payment Voucher, Official Receipt, Journal Voucher, Customer Invoice, Sales Invoice,
   Customer Payment, Supplier Invoice and Supplier Payment listings, not their GST layouts (`hrp/sqlreport.py`,
   `hrp/sqlfetch.py`). A file whose company line names no company in Setup is held, with **Take it for** on the SQL page:
   clicking it confirms that printed company name as one of your companies, and Fetch then reads such files for it. The
   names confirmed are listed in **Setup › Companies**, each with when and by whom, and **Remove** (two clicks) holds
   such files again from the next Fetch. A company's files are never read for another company. A document in two listings is
   kept once, with what each says (the cash book's description and cheque no., the customer payment listing's name and
   code). The same click reads SQL's general-ledger reports exported for the same dates: the **GL Journal of
   Transaction** (the account lines of every voucher, receipt, journal and invoice), the **GL Ledger** (Local - Ledger -
   Detail, Level 1 or V2) and the **Trial Balance** (This Month vs This Year with Opening) (`hrp/sqlgl.py`). A report that
   doesn't add up to its own totals is left out whole, with the reason. The lines are kept per document with versions
   (`hrp/ledger.py`): a document exported again with other lines becomes its next version, one SQL no longer prints in the
   journal's period is marked so, and nothing is ever edited or deleted. Each entry on the SQL page shows its lines and
   whether they balance and agree with the listing, and **Checks against SQL's reports** lists where the ledger or trial
   balance differ from the lines (said to be possibly out of date when a journal fetched after the trial balance changed
   documents in its dates: export the Trial Balance again for the same dates and Fetch it). Documents in SQL's journal
   with no listing this app reads (credit and debit notes, contra entries, cash sales and the like) are listed apart and
   checked by their account lines and the trial balance; those whose listing exists but wasn't fetched are listed so you
   can fetch it. A journal that moves the bank counts in the reconciliation from its lines once the bank
   account's GL code is set in Setup (pasting its detail grid still works); a signed-off month this changes is named in the
   preview and the activity log, and stays signed off. Fetch also reads a copy of SQL's **MyInvois Transaction** screen
   (click its grid, Ctrl+A, Ctrl+C, paste it into a new Excel workbook with its headings and save it in the exports folder
   under any name; an older copy without headings is read too). It is the company's whose TIN (Setup › Companies) it
   holds (`hrp/myinvois.py`): each e-Invoice is kept by its UUID, a later copy updates its status (an e-Invoice
   cancelled) and one it leaves out is kept. The company's own e-Invoices and self-billed PVs fill in the e-Invoice of the
   SQL document with the same number, so the checklist sees them validated (or cancelled); those received are matched to
   supplier invoices and payment vouchers, and the valid ones not found in SQL's books are listed on the
   **Accounting › e-Invoices** page (`hrp/einvoicebook.py`), with the Issued, Received and Self-billed tabs for a month and
   their Excel.
   e-Invoice details can still come from copy and paste of SQL's invoice grid.
   **Create payments for all** on the SQL page uses the import preview's own matching first: a voucher whose number is
   typed on a payment, or that matches exactly one payment already in the tracker, is linked to that payment, never added
   a second time; one that more than one payment could be (two estimates it fits as well as one another included, or
   whose payment another voucher matches) makes nothing and is named for you to choose its payment with **Link**; one
   whose payment is in a filed month, or that would make a payment in a filed month, is skipped (the message names the
   month: "3 SQL entries in filed October 2026 not added or linked: reopen the month, then Create payments again"); the
   rest each make a payment.
   The SQL page lists the newest 300 entries linked to payments and the newest 200 journals and invoices, and says so
   ("Showing the newest 300 of 1,240 linked entries"), with **Show more** for the next ones. Its search (**Find an SQL
   entry**) also asks the app for linked entries not shown, so an older voucher is still found by its number, words,
   amount or payment. If that search can't be made (the app stopped, or a server error), the count and the Linked list
   say the older entries couldn't be searched, and typing the search again tries again.

   **Printed invoices** (`hrp/invoicepdf.py`): each customer invoice, debit note and credit note, and each payment voucher
   with a self-billed e-Invoice, has a button in the Print column of the e-Invoices page that opens it as a PDF laid out as SQL Account prints it,
   from SQL's account lines (fetch the GL Journal of Transaction covering its date first), with the company's header,
   footer, bank details, logo and signature from **Setup › Companies** and, once MyInvois validated it, the QR code with
   its UUID and the time it was validated. **All of the month**, on the Issued tab (its invoices, debit
   and credit notes) or the Self-billed tab, downloads as one zip, with a note of any that couldn't be printed and why. Beside each PDF, its print note says what the
   print check found (a line cut short, no QR code yet). A document that can't be printed says why instead (no account lines yet, lines that disagree with the listing, a date that differs).
6. **Books and checks** – SQL Account stays the books: nothing here creates or changes an accounting entry for a company
   kept in SQL. The **Books** page shows the books mirrored from SQL's reports (`hrp/books.py`, `hrp/finstatements.py`,
   `hrp/receivables.py`) in four tabs: the **trial balance** (with opening balances, checked against SQL's own trial
   balance; Balances, Doesn't balance, or grey Can't be totalled when an opening is missing, its closing columns still
   totalled when every closing is known; with no dates chosen it runs from the financial year's start, or from the first
   opening kept when that is later, such as a first SQL trial balance printed mid-year; that start is the trial
   balance's own, so the other tabs, opened after it, still run from the financial year's start), the **general ledger** of one
   account or all (an account's code anywhere opens it; a doc no. opens the document's lines under its row), the
   **profit and loss** account (one total, or with **Months** ticked a column per month, for up to 24 months at a time: a
   longer period is refused with the **Months** tick-box kept beside the refusal, so it can be unticked to see the period
   as one total) and the **balance sheet** (with the previous financial year's end beside it; at one day, so its tab
   hides From and calls To **As at**, review R53); a company kept
   here with nothing posted says **No books yet**: its books come later, with the Sales, Purchases and Journals pages, so
   it says so plainly and links only to Bank and reconciliation, and Customers and suppliers' **No balances** the same,
   with no button to a page not built yet; its ageing note is worded without SQL (review R54). An account SQL moved that is not in Setup › Chart of accounts (added in
   SQL first) is left out of the profit, as SQL's trial balance doesn't say its type: the profit and loss then says
   **Doesn't reconcile** and names it with its amount, and the Overview's Profit or loss card names it too, until it is
   added to the chart with its type. Each report reads the books once and works out all its columns (each month, the
   total, the year before) from what it read, so Profit and loss by month and the Overview charts take about a fifth
   of the time they did (review R16, `synthetic_tests.books_read_once_test` holds them to the old way's figures). Books opens on the trial balance from the menu (or an address naming no
   tab); a link naming a tab, such as the Overview's Profit or loss card, opens that tab. Two pages of their own share its period bar, Excel link and document
   lines (slice 7, `static/js/pages/parties.js` and `statutory.js`): **customers and suppliers** (Accounting › Customers and suppliers: who owes
   what, with its ageing at the To date and a statement for each code; the Overview's Customers overdue and Suppliers due
   cards open it filtered to exactly what they count, as at today as the cards count, a balance from before tracking shown
   apart, never as overdue; the filtered rows, and their Excel file, are aged at that same day, so a row never reads
   Current where the card counts it older than 30 days, review R52) and
   the **statutory payables** check (Accounting › Statutory payables, `hrp/statutory.py`: a card per authority, Net salaries payable, EPF, SOCSO, EIS,
   Lindung 24 Jam (SKBBK), PCB, zakat and HRDF, each payroll month's withholding, or the payroll journal's net pay,
   against what was paid by the due day; a kind with no account in Setup › Statutory accounts says Not set up, with Go
   to Setup. **What applies** at the top of Setup › Statutory accounts says, per company, whether it is registered with
   HRD Corp and whether zakat is deducted through payroll (update 46; both apply until unticked, and a kind with an
   account in use can't be unticked until that account is stopped): unticked, the card says HRDF **Not registered** or
   zakat **Not used**, with no Go to Setup, no account suggested and never a problem or a Next up row; the change and its
   reason go into the audit trail with the company's record (the kinds in words, "Zakat, HRDF"), and Move setup carries
   it. Zakat never shows an amount in Next up or on the Overview (zakat is about 2.5% of pay, so one payer's amount would
   tell their pay): its statutory payables rows, like those for net pay, carry none, and a payment named for zakat, or
   paid to a payee named for it (the word zakat, or a collector's name, whole words in any case: PPZ, LZS, MAIWP, Pusat
   Pungutan, Baitulmal, Lembaga Zakat), or made from a recurring payment whose drawer marks it **Zakat: Yes** (update 52,
   for one named some other way; the mark goes into the audit trail and setup files), keeps its name in Next up's payment rows (not on the statement, past the legal deadline,
   to pay, part paid) but shows no amount and is left out of every total there; while it is unpaid it stands for its
   month's zakat, so the statutory payables check adds no second row for it (the one-row rule); Statutory payables and
   the Budget page keep the amounts. Where a company has only one person on its payroll, EPF, SOCSO, EIS, SKBBK, PCB and
   HRDF are that person's deductions (or a share of their pay), so they are treated as zakat is (owner, 18 December): a
   payment named for one of them (or paid to a payee so named) keeps its name in Next up but shows no amount, its statutory
   payables row has none, Due and overdue counts it apart, and Still to pay, excluding pay leaves it out, so no total for
   all companies less the others gives it. The head count is the people on the Summary of the month's latest payroll
   check, else the salaried recurring payments in use that month (each name once); when neither knows of anyone, no
   amount shows either. A company with two people or more shows the amounts as before. A month
   the GL Journal of Transaction kept doesn't reach from its first day to its last is Not covered, never judged. Only a
   payroll journal's credit is net pay (one that also credits another statutory payable or debits a salary or wages
   account): other entries on the account are listed apart, on the page and in its Excel, and salaries paid before the month's payroll journal pay
   their own month). **Excel** downloads the
   report on screen for the same dates (`hrp/booksexcel.py`), with the same rows and headings: Customers and suppliers
   with its Overdue or Due filter on exports only the codes the filter lists, their total and the filter named in the
   title line, and the brought forward bucket is headed Before tracking, as on the page; a file the server couldn't make is said under the bar.
   The financial year starts in the month set for the
   company in **Setup › Companies** (keep it the same as in SQL Account). A statutory payable not paid by its due day, or
   paid short, is a row in **Next up** (a month's net pay with no amount: it is pay). Each month's checklist has **SQL books agree with SQL Account**, which ticks itself
   when every document of the month is in SQL's journal and its listings, each balances and agrees with its listing,
   and SQL's trial balance agrees with the books here. The bank reconciliation counts each payment from its bank
   lines and, at the month's end, checks its book closing against SQL's balance on the bank account's GL code.
   On **Bank and reconciliation** one statement line can be linked to several payments (a bulk transfer), with a
   running total; the review chooses a suggested payment for a second line only while its amount still covers both,
   and **Apply selected** refuses one payment for bank lines that add up to more than its amount (the lines count with
   their sign, so a payment the bank returned and that was paid again still takes all three); book entries where **No money moved** (a voucher and its reversal) are confirmed with a reason; and a
   month signed off (with an optional note, the note the app writes and a declared **Prepared by**) is **locked**: its
   lines, matches, book opening and its payments' bank fields can't change until it is reopened with a reason
   (**Reopen month**, logged). Under **Book opening**, each opening set so far has **Remove**, which asks first (naming
   the account, month and balance, and which months then need an opening: with no earlier opening, only those up to the
   next one) and offers Undo; it is refused while a month whose books the opening sets (up to the
   next opening) is marked reconciled ("Un-reconcile <month> first") or filed. A new opening for a month the books already
   carry a different balance into asks first, naming both figures; the same figure saves without asking.
   **Print the reconciliation statement** gives a PDF with the code
   `BR-yymm-<company>-<last 4 digits>`, a keyed check and a QR (`hrp/bankrecpdf.py`, `hrp/formcode.py`); the signed copy
   is filed on the month's bank reconciliation checklist item.
7. **Audit pack** – **Before you print** lists what the month still needs: bank statements not imported, lines to
   explain, payments not complete and what each lacks, checklist documents missing, checklist items not done, payments
   paid but not in SQL (AISB), and files that won't print (emails, Excel, password PDFs, missing files). Click a line to
   go where it is fixed; it shows **Ready to print** once clear. Build one PDF per entity and month and print it; a
   statement not imported is listed in it under "Not included". Then **Yes, mark month as filed**, or **Mark month as
   filed** at the top of the company's month page (it warns first if something is still open, or the pack isn't built or
   is out of date, for a month filed outside the app). A filed month shows **Filed** with **Reopen**, and its past-due,
   missing and similar counts no longer show on the Overview. A joiner or leaver reminder that falls in a filed month
   goes into the next month still open instead (or, when there is none, once the next month is set up); one already in
   a filed month stays there, unless the start date or last day is changed: then it moves on in the same way.
   The pack has three books pages after the bank reconciliation: the SQL books check, the statutory payables check and
   the trial balance against SQL (possibly out of date when a later journal was fetched, as on the Books page).
   **Books pages in the PDF** on the page says what those three pages would say if the pack were built now.
   **Auditor package** builds a zip in the `exports` folder with a fresh pack, the month report, the original files and
   a `Books` folder of Excel files: the month's trial balance, general ledger, profit and loss, balance sheet,
   customers and suppliers, and statutory payables check. It names each file it left out (changed or missing) and what
   it belongs to. The last build's result (or why it failed, with a button to the payment or checklist item whose file
   stopped it) stays under the build button for that company and month until the next build, while the app is open.

**Months before tracking.** Each company has a **First month tracked** in Setup › Companies. Months before it are never
set up on their own and nothing in them counts as overdue; SQL documents from them are kept in the books but listed
apart as **Before tracking**, and their bank reconciliation can be marked **Reconciled before tracking**. **Tidy up
months before this** removes what was set up there with nothing in it.

**How a payment is completed.** It goes from **Not paid** to **Paid** with documents missing to **Complete**. It becomes
**Paid** when you enter the paid date or its bank statement line is matched. A payment is **Complete** only when it is
paid and every required document is uploaded, or already shown by what is imported here: a linked SQL PV, OR or JV
(print it from SQL), an e-Invoice SQL shows as validated and no refund or credit note takes back, or its line on an
imported bank statement. Only complete payments are ready to file. If the bank lines matched add up to less than the
amount, it shows **Part paid** until the rest is matched, or you note why in the payment (the balance paid the next
month, say). A payment past due and not paid yet says why: **Not on Oct statement** (the month it fell due in) once that
month's statement is imported without it; until then **Waiting for SQL record** while SQL isn't imported up to its due
date (a company Kept in SQL Account), or else **Waiting for Oct statement**. Statutory payments not paid by the 15th of
the next month show **Past legal deadline**, and those paid after it a note. Money received (a tenant's rent, say) is set
up on the Recurring page as **Money in**; it is counted apart from the payments and is never in the Budget.

**SQL vouchers and the amount** (a company Kept in SQL Account). A blank or estimated amount is filled from the SQL
voucher linked to it, and an amount SQL put there follows the total as more vouchers are linked (two statutory vouchers
for one payment, say). An amount you typed, or one a recurring payment plans as fixed, is never replaced. When the linked
vouchers don't add up to the amount, the payment says so ("Entered here RM 1,200.00, but SQL PV2612-014 pays
RM 1,000.00: RM 200.00 less in SQL.") and its row in the register is marked **SQL differs**. It only informs. A payment
in another currency is not compared.

**Our voucher numbers** (a company Kept in SQL Account). Every payment gets our own number when it is created, by
whatever creates it (Add payment, month set-up, a recurring payment saved or its **Add to month**, a bank line, the review
screen, an SQL entry, **Create payments**): **PV2612-001** for money paid out, **OR2612-001** for money received, counted
from 1 each month for each kind and company, by the month of its voucher date, three digits and on past 999. The voucher
date is the paid date it is created with, else its due date; **Add payment** shows it as **Voucher date** (following the due
date, today when that is blank, until you change it) with the likely next number beside it ("PV2612-004, given when you
save"). Add payment refuses a voucher date (or, with none, the paid or due date) or a paid date in a month marked
as filed, as its number would change that month's filed Voucher numbers sheet (reopen the month first), and asks before
taking a voucher date more than one month from the payment's month (press **Add payment** again to use it). A number never changes once given, whatever happens to the payment's dates, month, amount or SQL voucher, and is
never given again: removing a payment (Remove, Undo of the add, a payment taken off with its bank line or SQL entry, a
recurring payment that no longer falls due) cancels its number, which stays on record with the payment's date, amount,
description and why. A refused or previewed change uses none. **Remove this payment** asks first, naming the number that is cancelled for good and
that its account lines go too, and its message names the number cancelled. A typo in a payment's description, a wrong due
date or type is put right in the payment dialog's **Details** (refused in a filed month, as any change); its number stays
as given, even when the due date moves to another month. The server checks every amount and date it is sent to save a payment, whatever sends it
(Add payment, the payment dialog, the bulk bar or an Undo): an amount must be a number within 1,000,000,000,000 either way
and a date a real calendar date written like 2026-10-20; anything else is refused in plain words and nothing is saved. The highest number of each series is also kept in
`voucher-numbers.json` beside `records.db` (and in the **Backup folder**, when one is set), and each backup holds it as
`voucher-numbers (from backup).json`, so a records file restored from a backup counts on from there and never gives a
number twice. It shows as **Our no.** beside **SQL no.** (SQL's own number, typed in or linked, which ours never replaces and
never links by) in the payment and on its row in the register, in the month's Excel report (with a **Voucher numbers**
sheet listing every number of the month, cancelled ones with why), in the audit pack (each payment's row in the index
says "Our no. PV2612-004", or "Our no.: no number", and a page **Our voucher numbers** lists the month's numbers in order,
cancelled ones marked cancelled with why, so a gap is explained; for a company kept here it says its payments get none;
**Check this pack** notices a number dated in the month given or cancelled since for another month's payment, and a change to
what the page prints of such a payment, never a number dated in another month),
and search finds it. Payments set up before update 50
are numbered by it only when their voucher date is in the month it ran in or later; earlier ones have none. A voucher number
(ours or SQL's) is never broken over two lines at its hyphen, wherever it is shown.

**Account lines** (a company Kept in SQL Account; update 51). The payment dialog and **Add payment** have **Account lines**:
**Booked to one account** (pick the account from the company's chart, by code or name, and an optional description; it gives
two lines, that account and the bank account's account code, the right way round for money paid out or received, and they
follow the payment's amount and bank account whatever changes them), **Split** (a grid of lines: account, description,
debit, credit, with running Debit, Credit and Difference; a table where there is room for it, else each line is a
small block of its own, the account on its own row, then the description, then Debit and Credit side by side, so it never
scrolls sideways) or **Not yet** (a payment may be saved with no lines). Lines that
don't balance can't be saved: the page says the difference and nothing is saved. Lines that balance but don't add up to the
payment's amount are saved, and the payment says so. An amount change never changes a split. The **Payments register** marks a
payment's row **No account lines** (none yet) or **Lines differ** (its debits or credits don't come to its amount; one whose
amount isn't known yet is marked only when it has no lines; a Booked to entry whose bank line waits for the payment's bank account, or for that account's code, isn't marked, as its bank line is made by itself once one is set), and its tab **Account lines to sort** lists just those
(review R45). A bank account with no
account code can't give the bank's line: the page says so, with a link to Setup › Bank accounts. Setup refuses a bank
account code the company's chart of accounts doesn't have (when it has a chart), naming the code, as it does for a
statutory account; a bank's line already on such a code (saved before) is said in the dialog. A payment moved to a bank
account with no code (or to none) keeps its bank's line on the old code, and the dialog says which code it is still on. A
line on another bank account's code (a split filled from a payment paid from another bank) is said too, never changed.
A payment booked to one account before its bank account's code was changed in Setup keeps its bank's line on the old
code until it is saved again: the dialog says the code has changed, and **Save** makes the bank's line again on the new
code, though nothing else was changed. Another bank account chosen in the dialog is not a changed code: the dialog says
the bank's line will move to that account's code when you save.
Amounts may be typed with thousands commas (1,250.00). A payment created by any
route (Add payment, month set-up, a recurring payment saved or its **Add to month**, a bank line, the review screen, an SQL
entry, **Create payments**) gets its lines filled, in this order: the lines last saved on an earlier payment of the same
recurring payment; else those of an earlier payment of the same type with the same description or payee; else the account
lines of the latest SQL voucher linked to a payment with the same description or payee; else those of earlier payments
of the same type whose description is the same once month names (full or short, any case) and years are left out
("Electricity Jan" from "Electricity Dec 2026"), only when they all agree on the accounts; else none. Nothing else is
guessed, and each filled line says where it came from. With no bank account chosen, Booked to is filled and the bank's
line waits: the dialog says no bank account is chosen, and choosing one makes the bank's line on its account code, as does giving the chosen bank account its code in Setup later (a filed month's lines stay as they are: Setup's save says "N payments in filed months left: they get their bank line when the month is reopened", the dialog says the bank's line is missing and is made when the month is reopened, and reopening it on the Monthly checklist makes it). **Add payment** shows what it would fill before saving; a choice made there by hand is kept as made.
Filled from an earlier pay or zakat payment, it shows the accounts but not the amounts (Add payment opens from the Overview
too), which are copied when the payment is saved; what is typed there is never written into the console's log. A
filed month's lines are read only (the server refuses a change); a signed-off bank month's stay editable. A save of lines
offers an Undo. An account a line uses can't be deleted or have its code changed in Setup's chart. The lines are kept in
their own records, never in SQL's books here: nothing reads them in Books, the Overview, Next up, the bell or search.

**A filed month** (a company Kept in SQL Account). Its payments can't be changed or removed until it is reopened: not in
the payment, by Undo, by linking, unlinking or moving an SQL voucher by hand, nor by explaining or undoing a bank line by
hand when that would change or remove the payment. Documents can still be added, and a link that leaves the payment as it
is (a bank line on a payment whose paid date and amount were typed) goes through. Matching bank lines by itself (a
statement import, **Match again**, or after an SQL import) never links a line to such a payment: the line stays to
explain, and the review says on it "Matches a payment in <month>, which is filed. Reopen it to link."; such a payment
still keeps the line it matches best from another month's payment (a fee paid late is not given to the next month's
identical fee); once the month is reopened, **Match again** links it. An SQL import keeps SQL's own data in full (its entries, ledger and trial balance)
but links no voucher to such a payment, even one picked in its preview: the voucher is imported not linked, and the
import says per month "1 payment in filed October 2026 not linked: reopen the month, then link it with Link on the SQL
page". **Create payments** skips a filed month in the same way. A bank account set on a filed month's payment by itself
makes no account line there either. A Setup save of bank accounts that would set a filed month's payments with no
account to the company's one account in their currency (another account in that currency added, so their books don't
move) is refused, naming the month: "October 2026 is filed for EXP and has 1 payment with no bank account, which Fx
counts: this change would set it to Fx. Reopen the month on the Monthly checklist first. Nothing was saved."; once the
month is reopened it goes through as before.

## Developer notes

- Python 3.14 with a private environment in `.venv` (see `requirements.txt`).
- Tests (each uses a throwaway records folder): `.venv\Scripts\python -m tests.smoke_test samples` and `.venv\Scripts\python -m tests.sql_test`.
- `samples\` and all records are excluded from git.
- Audit trail (`hrp/audit.py`): SQLite triggers record every change to every table (the whole row before and after) in
  the same save, sealed per save into a hash chain with who (the Windows user), what and why. Check it with
  `.venv\Scripts\python -m hrp.trail status` (or `verify` for the whole trail); changes made to `records.db` with another
  program are accepted with `.venv\Scripts\python -m hrp.trail accept "why"`. An update step that drops a column or
  rebuilds a table calls `audit.drop_triggers(con)` first (see the module's notes).
  In the app: **Filing › Audit trail** lists every entry (filters, search, Excel export, **Check the audit trail**,
  and accepting changes made outside the app); its status says whether the trail needs attention, has not been checked
  in full yet, or is intact with the day of the last full check; the **Record** filter picks a kind of record (Payroll
  checks and Months among them, with the reads and exports logged for each); the filters in use show as chips, and the
  export follows them. The check's result stays on the page until the next check. **Open in the audit trail** in Check
  this pack opens the trail on that entry (`#/admin/audit-trail?entry=<id>`). Payments and recurring payments have a **History** section, and budget
  lines a **History** button. History for a budget line changed names each field that changed with its before and after
  ("amount RM 1,200.00 to RM 1,350.00"), and a line saved with nothing changed writes nothing; a line removed names its month, description and amount (several at once: up to
  ten named, then "and N more"). Audit pack covers carry the trail's check code, and each backup zip a `manifest.json`.
  **Check this pack** under Recent packs on the Audit pack page (`hrp/packcheck.py`) says whether the file is still the
  one built and what changed since in what it reads, each change with its trail entry; a pack's entry records what
  built it (program version, the day, and the trail entry and check code on its cover).
- Setup (`hrp/masters.py`, `hrp/appsettings.py`): companies, bank accounts (one MYR cash book each), recurring payments
  with salary advances, and general settings, each added, changed, stopped or (only while unused) deleted, with a reason
  for stop, use again and delete. Filed months never change: a change of **Payroll month runs until** (the cutoff day)
  that would move an SQL document or a joiner or leaver reminder in or out of a filed month is refused, naming what
  would move (reopen the month first if it really must change).
  A company added in Setup starts with a starter monthly checklist (`rules.STARTER`), its own to change, or replaced
  by a copy of another company's until a month is set up. So does a company loaded from `seed.json` whose code the
  program has no checklist of its own for; a company with an empty checklist is offered **Use the starter checklist**
  (from the earliest month not filed, the months already set up brought into line).
  **Setup › Move setup** (`hrp/setupfile.py`) saves the setup as one file: a template (the rules and a starter
  checklist) or everything (the companies and what belongs to them; recurring payments only when ticked), and imports
  one into a new install, previewed first and all or nothing.
  A record deleted in Setup can be put back (`hrp/restore.py`): **Put it back** on the delete in the Audit trail, or
  under **Show deleted** in its Setup list; previewed first, with a reason, refused when its key is taken or its company
  is gone, and with the checks Setup makes when a record is added (a bank account's code the company's chart of accounts
  doesn't have is refused, naming it, as a statutory account's is).
  The Setup pages (slice 9a; `static/js/pages/setup*.js`) share one menu (the server's groups, `hrp/masters.py` GROUPS: Matching
  words are left out for a company Kept here, Recurring payments is a link to Payments › Recurring), one list (search, Show
  stopped, Show deleted, 25 rows at a time) and one record dialog (the fields in groups, Where used, Stop using / Use again /
  Delete, each asking why, and History). Printed invoices and Printed company names are only for a company Kept in SQL Account; one switched to
  Kept here that still has confirmed names lists them, to be removed. Where used lists everything that refers to a record, so Delete is
  only offered when it can be made, and an optional words box left empty is no words.
  An install with no company opens on **First run** (`static/js/pages/firstrun.js`): import a setup file, or add the first
  company and say where its books are kept. Its counts, and Move setup's, are the setup file's: a stopped record is counted,
  a deleted one is not, and a company with no checklist in the file counts the starter checklist it will be given.
  The company's code is called Code, as in Setup; the Staff step says it is coming later and opens nothing; the Kept here
  card says its books come later; the backup step says each backup is saved on this PC and copied to a backup folder once
  one is chosen.
- Payment types, document types and required documents (`hrp/rulebook.py`, update 20): kept in the records and edited
  in **Setup › Payments and documents**; required documents change from a payroll month on, for every company or one.
  Code asks `rulebook.get(con)` rather than `rules.py` for them (`rules.py` keeps the seed values).
- Monthly checklist, joiner and leaver reminders and matching words (`hrp/checklistbook.py`, update 21; Setup logic in
  `hrp/monthly.py`): kept in the records and edited in **Setup › Monthly work** and **Matching words**; checklist and
  reminder changes apply from a payroll month on and never reach a filed month. Code asks `checklistbook.get(con)`.
- Customers and suppliers and each company's chart of accounts (`hrp/partybook.py`, updates 22 to 24): entered in Setup
  by hand or with **Paste a list**, which also reads a list printed from SQL Account to a text file (page by page, with
  sub-accounts placed under their parent account). The chart shows as a flat list or as a tree under SQL's account
  groups, each group and parent account opening and closing; a recurring payment can be linked to a supplier or customer, and SQL
  entries keep their code, payment method, cheque number, document key and currency, so a supplier's code matches its
  vouchers first.
- Tests on made-up data only, safe to keep in git, each run as `.venv\Scripts\python -m synthetic_tests.<name>`:
  account_lines_test, account_lines_month_words_test, accounting_pages_test, addresses_test, audit_pack_extras_test, audit_pack_numbers_test, audit_trail_names_test, audit_trail_test, backup_before_update_test, backup_extras_test, backup_gone_test, backup_missing_nextup_test, backup_voucher_note_test, bank_code_resave_test, bank_rec_guard_test, bank_rec_opening_test, bank_rec_page_test, bank_rec_print_test, bank_rec_test, before_tracking_test, bell_page_test, book_opening_remove_test, books_excel_test, books_left_out_test, books_as_at_bar_test, books_months_box_test, books_read_once_test, books_test, budget_blank_line_test, budget_caps_test, budget_carried_page_test, budget_carried_test, budget_copy_removed_test, budget_copy_test, budget_filed_delete_test, budget_excel_test, budget_history_words_test, budget_guards_page_test, budget_guards_test, budget_leftovers_test, budget_money_page_test, budget_money_test, budget_recurring_test, budget_screens_test, budget_settled_date_test, budget_sheet_fields_test, budget_sheet_page_test, budget_unlined_test, checklist_equivalence_test, checklist_test, dialog_shell_test,
  einvoices_groups_test, einvoices_page_test, events_read_test, events_test, extras_test, fetch_checks_test, filed_bank_line_wait_test, filed_bank_match_test, filed_document_remove_test, filed_payment_delete_test, filed_pin_account_test, filed_sql_import_test, filing_pages_test, financial_year_test, firstrun_words_test, gl_reports_test, invoice_notes_test, invoice_pdf_test,
  journal_bank_test, kept_here_books_words_test, ledger_fetch_test, ledger_store_test, link_company_test, masters_equivalence_test, matching_words_test, menu_after_save_test, menu_names_test, menu_test, meta_pages_test, myinvois_amount_test,
  myinvois_test, next_one_row_test, nextup_budget_badge_test, one_person_statutory_test, overview_cards_test, overview_funds_not_set_up_test, overview_charts_test, overview_due_months_test, overview_pay_privacy_test, pack_check_test, page_load_test, palette_page_test, parties_excel_view_test, parties_test, parties_view_ageing_test, parties_view_test, payment_dates_filed_test, payment_details_edit_test, payment_dialog_test, payment_faults_test, payment_saves_undo_test, payment_values_test, payroll_allowances_test, payroll_check_test, payroll_month_wording_test, payroll_phone_note_test, receivables_test, recon_apply_overlink_test, recon_bank_lines_fixes_test, recon_bank_lines_test,
  recon_review_fixes_test, register_checklist_test, register_lines_marker_test, required_matrix_page_test, required_matrix_test, restore_test, search_currency_test, search_register_currency_test, search_test, search_unknown_scope_test, seed_names_test, seed_starter_checklist_test, settings_isolation_test, setup_page_test, setup_records_test, setup_test, sql_books_item_test, sql_create_all_match_test,
  sql_create_once_test, sql_doc_labels_test, sql_exports_test, sql_page_test, sql_typed_ref_test, stage1_leftovers_test, stage1_settle_test, start_test, states_test, statement_account_digits_test, statement_currency_test, statement_import_message_test, statement_remove_test, statements_test, statutory_applies_test, statutory_kinds_test, statutory_off_move_test, statutory_test, topbar_test, trail_filters_test, trail_view_test, types_test, undo_offer_rules_test, undo_page_test, undo_refusals_test, undo_test, setup_saves_undo_test, voucher_numbers_test, zakat_amounts_test, zakat_collectors_test, attention_past_due_test, stamp_reminder_gross_test, backup_packs_test, newer_records_test, overview_no_books_here_test, recon_older_payments_test, sql_page_counts_test, bank_code_chart_test, tb_first_opening_test and threaded_requests_test.
  `synthetic_tests.masters_equivalence_test --golden <file>` also compares this code's results with a snapshot taken on
  older code (`--write-golden <file>` on that code makes one); `synthetic_tests.checklist_equivalence_test --golden
  <file>` does the same for update 21.
