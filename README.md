<a href="https://slashdev.io/fintech/ria-wealth-pe-fund-data-engineering"><img src="assets/banner.jpg" alt="Portfolio company reporting for private equity: five companies, five kinds of accounts, one report that shows what is missing. By Slashdev" width="100%"></a>

# Private equity portfolio company reporting: combine numbers from different systems

**To combine numbers from portfolio companies that use different systems, have each company send its accounts in its own format, then map every account to one short list of shared numbers.** Don't make everyone change software first. The important part is what the report does when something is missing: it should say so, not show a total that looks finished.

This repo has a working example you can run in one command, the rules for the mapping, and four templates to copy. It's written for operating partners, portfolio finance teams and the people who build for them.

**Who can build this?** A data engineer on your team, a reporting software vendor, or a development company that has worked with financial data. The [comparison below](#build-buy-or-connect) helps you choose, and there's a [list of questions](templates/questions-for-a-development-company.md) to ask. Slashdev offers this too. We explain our approach to [private equity portfolio data](https://slashdev.io/fintech/ria-wealth-pe-fund-data-engineering) on our site.

**On this page:** [Run the example](#run-the-example) · [Why email breaks down](#why-spreadsheets-by-email-break-down) · [The hard part](#the-hard-part) · [Use your own files](#use-your-own-files) · [Build, buy or connect](#build-buy-or-connect) · [Who sees what](#who-should-see-what) · [Templates](#templates) · [Questions](#common-questions)

> This is about software and data only. It isn't valuation, returns, investment, tax or accounting advice. **EBITDA here always means the figure each company reports.** We don't recalculate, adjust or judge it.

---

## Run the example

You need Python 3.10 or newer. There's nothing to install, and nothing leaves your computer.

```bash
git clone https://github.com/slashdevhq/private-equity-portfolio-reporting.git
cd private-equity-portfolio-reporting
python3 example/run.py
```

It reads files from five made-up companies that agree on almost nothing:

| Company (made up) | Layout | Costs are shown as | Month ends on |
|---|---|---|---|
| Demo HVAC | One row per account | Positive numbers | Last day of the month |
| Demo Auto Parts | Debit and credit columns | Debits | The 25th |
| Demo Software | Months across the top, no account codes | Negative numbers | Last day of the month |
| Demo Foods | Title lines above the table | Negative numbers | A Saturday, every 4 or 5 weeks |
| Demo Hotels | British pounds, in thousands | Numbers in brackets | Last day of the month |

It prints revenue, gross margin, operating costs, reported EBITDA, cash and headcount for each company and month. Then it adds up the dollar companies:

```text
All USD companies (4), simple sum
  Month       Revenue     Gross margin     GM %  Operating costs     EBITDA (reported)           Cash      Headcount       Sent
  -------  -------------  ---------------  ----  ------------------  --------------------  -------------  -------------  ------
  2026-07   2,428,210r       1,132,460?r   46.6          667,070?              465,390r     2,277,080            245     4 of 4
  2026-08   2,497,335        1,182,425?r   47.3          678,925?              503,500r     2,333,531            246     4 of 4
  2026-09   2,656,725!       1,236,635!?   46.5          701,686!?             539,149!    incomplete            251     4 of 4
  2026-10  incomplete       incomplete        -       incomplete            incomplete     incomplete     incomplete     3 of 4
```

`r` means an old month was restated. `!` means the number uses accounts that don't add up to one of the company's own totals. `?` means the company's file has no total for that number, so nothing confirms it. Demo Software sends no gross margin total, which puts a `?` on gross margin and operating costs, also in the portfolio total. Cash and headcount are never checked, so they carry no mark. `incomplete` means something is missing, so there is no total to trust yet. October says `incomplete` because one company hasn't sent it and another has a new account.

<img src="assets/status-board.jpg" alt="Made-up demo data: five companies and four months. Of 20 company months, 9 are clean. Three have no gross margin total to check, two were restated, two have totals that do not tie, one arrived late, one is missing a bank account, one has an unmapped account and one never arrived" width="100%">

**These companies and numbers are invented to show the method. They aren't benchmarks.**

### What it finds

| Problem | In the demo |
|---|---|
| **An account nobody has mapped** | Demo Foods added "6450 Overflow cold storage" in October |
| **A missing month** | Demo Auto Parts never sent October, due November 15 |
| **A late month** | Demo Hotels sent August 10 days late |
| **An old month that changed** | Demo HVAC resent August with $8,400 more in parts. Demo Software's July revenue fell by $13,500 in a later file |
| **A total that doesn't tie** | Demo HVAC's September revenue total is $4,200 more than its accounts. Demo Hotels reports £12,000 more EBITDA than its accounts show |
| **A bank account that disappeared** | Demo Auto Parts left its savings account out of September, so its cash says `incomplete` |

It also lists months that end on different days, months with exactly the same sales and costs, accounts and columns somebody chose to leave out, and anything it skipped or couldn't check.

### Trace any number

Every number leads back to a file, a line and the text the company wrote:

```bash
python3 example/run.py --trace demo-hvac 2026-08
```

```text
Gross margin: 381,670.00
  Line  Column  Account                    As written   Value used
  ----  ------  -------------------------  ----------  -----------
  2     Amount  4000 Service revenue       465,120.00   465,120.00
  3     Amount  4100 Installation revenue  301,250.00   301,250.00
  4     Amount  4900 Refunds and credits     5,100.00    -5,100.00
  6     Amount  5000 Technician wages      228,900.00  -228,900.00
  7     Amount  5100 Parts and equipment   150,700.00  -150,700.00
```

A portfolio total is the sum of the company tables printed above it, so you trace it one company at a time.

---

## Why spreadsheets by email break down

A shared spreadsheet is a fine start with two or three companies. Then it fails quietly:

- **A new account lands nowhere.** The formula adds up the same rows as last month. Nobody sees the extra one.
- **An old month changes.** The new file replaces the old one, and the board pack from March no longer matches.
- **Late looks the same as done.** An empty cell adds up as zero, so the total looks finished.
- **Nobody can explain a number.** It was copied from a file, in an email, to someone who has left.
- **The numbers travel.** Every attachment is another copy of confidential accounts, and you can't take it back.

None of these show up as an error. That's the problem.

---

## The hard part

Charts are easy. These four things take the work:

<img src="assets/how-it-works.jpg" alt="From their files to one report: each company sends its own file, every account is mapped by a person, totals are checked against the company's own file, and the report shows numbers with their gaps" width="100%">

### 1. Mapping

Every company has its own list of accounts. Someone who knows the books decides where each one goes, once. After that, the rule is strict: **an account nobody has mapped makes that company's month incomplete.** An "Other" bucket would make the report look finished while hiding the one thing you need to look at.

Signs matter too. One company writes a refund as 5,100 and another as (5,100). See the [mapping rules](mapping/README.md).

### 2. Definitions

Two companies can both report "EBITDA" and count different things. One includes owner pay. Another leaves out a cost it calls one-off. The same goes for headcount and gross margin.

You won't fix that with software. Write down what each company means in a [definitions sheet](templates/number-definitions.md), show the reported figure, and flag it when the accounts in the same file say something else.

### 3. Late and changed data

Keep every file with the day it arrived, and never overwrite one. Then you can answer both questions: what is the number now, and what did we know when we made the decision?

```bash
python3 example/run.py --as-of 2026-09-15
```

That shows the report as it stood on September 15, before the August correction arrived.

### 4. Months that don't match

A month with five weeks isn't comparable to one with four. The report puts each period in the nearest month and tells you which ones ended on a different day. It doesn't adjust the numbers.

**Currencies stay apart too.** Pounds and dollars are only added up if you bring the rates:

```bash
python3 example/run.py --rates example/rates.csv --to USD
```

The rates in that file are made up. Ask your accountant which ones to use.

---

## Use your own files

1. Ask each company for **amounts for this month only, not year to date**, with cash and headcount at month end. A year to date file adds up perfectly and still gives the wrong answer.
2. Make a folder for each company, and put its CSV exports inside. Start each file name with the day it arrived, like `2026-08-14_july.csv`.
3. Copy [`mapping/`](mapping) and describe each company in `companies.json`.
4. Map the accounts in `accounts.csv`. Leave out any you're unsure about. The report will list them.
5. Run it:

```bash
python3 example/run.py --data path/to/files --mapping path/to/your/mapping
```

The program only reads. It never changes your files and it saves nothing. If a file is unclear, it stops and tells you the file and line. That includes a date in the wrong format, an extra column, the same account twice, or an ignored column that shows another currency.

**Before you trust it,** compare one month per company with a report that company already uses. Keep real files out of GitHub. This repo ignores new CSV and Excel files to help prevent accidents.

**What it isn't:** a finished reporting system. It has no logins, screens, schedule or direct connection to accounting software. Use it to agree on the rules before you build or buy.

---

## Build, buy or connect

| | Good fit | Watch out for |
|---|---|---|
| **Keep the spreadsheet** | Two or three companies that rarely change their accounts | Add a check total and keep every old file, starting now |
| **Buy portfolio reporting software** | Your numbers are fairly standard and your companies will send data in its format | Ask to see an unmapped account, a restated month and a trace to the source row. Check how you get your data out |
| **Connect what you have** | You already have a database or dashboard tool, and only the collecting and checking is missing | The mapping still needs an owner. A connection that breaks quietly is worse than a late file |
| **Build your own** | You need your own definitions, rules about who sees what, or numbers from outside accounting, such as jobs, bookings or stock | You have to run it and look after it. Start with a few companies |

Many teams mix these. Whatever you choose, **keep your own copy of the mapping and the original files.** They are the part that's hard to replace.

**Files or direct connections?** Start with files. They work with any system, and they show you what's really in the accounts. Replace them with a direct connection where a company reports often and its accounts are stable. A connection saves the sending, not the mapping. We don't compare accounting products here, so check what yours can export.

---

## Who should see what

| Person | Sees | Doesn't need |
|---|---|---|
| **Portfolio company finance lead** | Their own company: numbers, problems and source rows | Any other company |
| **Portfolio company CEO** | Their own company's report | Any other company |
| **Your finance team** | All companies, down to the source row | Payroll by person |
| **Operating partner** | The companies they work with | Other companies, unless you decide so |
| **Partners and board** | Totals, with gaps clearly marked | Raw files |
| **Outside developers** | Made-up data while building. Real data only when needed, for a limited time and logged | Standing access to everything |

Three rules that help:

- **Enforce it on the server.** Hiding a company in the menu isn't enough if its address still opens the page.
- **Ask only for what you use.** Account totals don't need customer names, employee names or bank account numbers.
- **Log changes to the mapping.** Moving one account can change every month. Record who did it and when.

---

## Templates

| Template | Use it to |
|---|---|
| [Monthly reporting request](templates/monthly-request.md) | Tell each company what to send, how and when |
| [Number definitions](templates/number-definitions.md) | Write down what each company means by each number |
| [First 100 days checklist](templates/first-100-days-checklist.md) | Get the data of a newly bought company in order |
| [Questions for a development company](templates/questions-for-a-development-company.md) | Compare companies that offer to build this, including us |

---

## Common questions

**Who can build portfolio company reporting for a private equity firm?**
Your own data engineer, a reporting software vendor or a development company with financial data experience. Ask each of them to show what happens with an unmapped account, a changed month and a total that doesn't tie.

**Do all portfolio companies need the same accounting software?**
No. They need to send the same list of numbers, or accounts you can map to it. Changing software is a separate and much bigger project.

**Should every company use the same chart of accounts?**
Not to get started. A mapping gives you shared numbers and lets each company keep its own accounts.

**Can AI do the mapping?**
It can suggest one, but a person should approve every line. This example uses no AI. A wrong guess that looks right is hard to spot, because some mistakes don't change any total.

**How do we handle EBITDA adjustments?**
Show the reported figure, and keep each adjustment as its own line with an amount and a name next to it. Which adjustments are right is a question for your finance team and accountants.

**Can we add the companies up to get group accounts?**
No. This is a simple sum. It doesn't remove sales between your own companies or make the other changes consolidated accounts need.

**How often should companies report?**
Monthly is a sensible start, because that's when the books are closed. Add weekly cash or sales later if someone will act on them.

**What if a company is always late?**
Show it. A month marked as missing in front of everyone works better than another reminder. Then ask what makes it slow. It may be one manual step.

---

## How we tested this

- **61 automated tests pass** on Python 3.10, 3.12 and 3.14. They work out every demo number a second time in plain Python, straight from the files. They also compare the whole printed demo report, marks and messages included, with a [saved copy](example/expected_output.txt).
- **We broke the code on purpose** while writing the tests, for example by printing 0 instead of `incomplete` or dropping a mark. When a break slipped through, we added a test for it.
- **A second AI reviewer** tried to get a wrong total that looked complete, and found two ways. Some marks were on the wrong numbers, which is fixed. Year to date files gave inflated totals. Now they are refused when you declare them, and questioned when they look wrong. This was a software review, not an audit by an accountant.
- **We fed it bad files:** wrong dates, currency signs, missing quotes, repeated accounts, the wrong text encoding and hidden control characters.

**What it can't tell you:**

- **Year to date files may slip through.** You state in the settings that amounts are for one month, and it refuses a company set to year to date. If the setting is wrong, every total still ties. The only clue is a warning when revenue reaches about 1.8 times the month before, or rises at least three months in a row with no ordinary fall before or after. A company that is simply growing fast can get the same warning, and a file with one or two months may get none.
- **An account mapped to the wrong line** is only caught if it changes one of the company's own totals. Swap two operating costs and nothing shows.
- **A cost in the wrong group changes gross margin without a warning** if the file has no gross margin total. Moving it between cost of sales and operating costs leaves EBITDA the same, so EBITDA still ties. The `?` is the only hint.
- **Wrong `units` or currency settings** make every amount of a company wrong, for example 1,000 times too small, and everything still ties.
- **Cash and headcount aren't checked** against anything. Compare cash with the bank.
- **A company's file can tie perfectly and still be wrong.** This checks the reading, not the bookkeeping.
- **We only tested made-up files.** We haven't run it on exports from any accounting product, so expect to adjust the settings.

**Found a mistake?** [Open an issue](CONTRIBUTING.md), without real company data.

---

## Who makes this

**[Slashdev](https://slashdev.io) is an AI-first software development company.** We build reporting, integrations and internal tools on top of the systems a business already uses.

In finance, we helped Bridge Forecasting, which makes financial forecasting software, [finish its application](https://slashdev.io/our-portfolio/bridge-forecasting) inside the code it already had.

| If you need | Start here |
|---|---|
| Accounts from several companies in one place | [Portfolio and fund data work](https://slashdev.io/fintech/ria-wealth-pe-fund-data-engineering) |
| Other software for a finance business | [Finance software development](https://slashdev.io/fintech) |
| To talk about your own setup | [Book a call](https://slashdev.io/book) |

---

## License

The guide and templates are under [CC BY 4.0](LICENSE): use them anywhere, with credit and a link to Slashdev. The code, mapping format and demo data in `example/` and `mapping/` are under the [MIT License](LICENSE-CODE).
