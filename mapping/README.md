# The mapping: how every account finds its place

Two files decide how each company's numbers are read. The report uses nothing else.

| File | Who looks after it | What it says |
|---|---|---|
| [`accounts.csv`](accounts.csv) | Someone in finance | Where each account goes |
| [`companies.json`](companies.json) | Whoever sets up the files | What each company's file looks like, and when it is due |

## The rules

1. **An account nobody has mapped stops the whole month.** All six numbers for that company and month say `incomplete`, and so do the totals that need them. We can't know which number the new account belongs to.
2. **Nothing is guessed.** The program never matches accounts by similar names.
3. **The code and the name must both match.** If account 6200 was "Advertising" and is now "Owner travel", it counts as unmapped until someone looks at it.
4. **A mapped account must have an amount every month.** A zero has to be sent as `0`. If the row is gone or blank, the numbers that need it say `incomplete`. If an account is closed, fill in its `last_month`.
5. **Leaving an account out needs a reason.** Use `left_out` and say why.
6. **A company's own totals are checks.** They are never added up with the accounts.
7. **Amounts are for one month only, not year to date.** Cash and headcount are at month end. The program can't tell the difference for sure, so you have to state it.
8. **A `!` covers everything built from the same accounts.** If one of the company's totals differs, every number that uses those accounts gets a `!`, unless the company has a total for that number and it ties. A `?` means the file has no total for that number, so nothing confirms it. Operating costs need both a gross margin total and EBITDA. Cash and headcount are never checked.
9. **Different currencies stay apart** unless you supply the rates.

## accounts.csv

One line for each account in each company. The columns must be in this order.

| Column | What to write |
|---|---|
| `company_id` | The company's name in `companies.json`, which is also its folder name |
| `account` | The account code, or the account name if the file has no codes |
| `account_name` | The name next to the code, exactly as in the file. Blank if the file has no separate name |
| `goes_to` | One of the values in the next table |
| `flip` | `yes` to change the sign, `no` to keep it |
| `first_month`, `last_month` | Only if the account started or stopped, like `2026-10`. Otherwise blank |
| `reason` | A note. Required for `left_out` |

| `goes_to` | Use it for |
|---|---|
| `revenue` | Sales, and anything that reduces sales, such as refunds |
| `cost_of_sales` | Direct costs, as the company defines them |
| `operating_costs` | Other running costs above EBITDA |
| `cash` | Bank accounts. Every mapped account is added up |
| `headcount` | Number of people, as the company counts them |
| `reported_ebitda` | The company's own EBITDA line. It is shown as it is, and also used as a check |
| `stated_revenue` | The company's own revenue total, used only as a check |
| `stated_gross_margin` | The company's own gross margin total, used only as a check |
| `left_out` | Anything you don't want in the report. Give a reason |

**When to flip.** After flipping, sales and costs should both be positive, and refunds should be negative.

| In the company's file | `flip` |
|---|---|
| Costs are positive | `no` |
| Costs are negative or in brackets | `yes` |
| Refunds are shown as a positive number | `yes` |
| Debit and credit columns, sales account | `yes` (the amount is debit less credit, so sales come out negative) |
| Debit and credit columns, cost account | `no` |

A wrong sign usually shows up as a total that doesn't tie. Map all three of the company's own totals if you can.

## companies.json

Every setting is required. A missing or unknown one stops the report.

| Setting | What it means |
|---|---|
| `name` | The name to print |
| `currency` | Three letters, like `USD`. One currency per company |
| `units` | `1`, or `1000` if the file is in thousands, or `1000000`. Headcount is never multiplied. Nothing in the report can tell you that this is wrong, so compare one month with a number you know |
| `amounts` | `month` if every amount is for that month alone. `year_to_date` if they add up through the year. The report refuses `year_to_date` files, so ask for a monthly export |
| `columns` | Which column holds what. See below |
| `ignore_columns` | Columns you have looked at and don't need. Any other extra column is an error. They are listed in the report. A column that holds only currency codes stops the report if any of them isn't the company's, whatever the column is called. So does a column named like a currency with anything else in it. A column that only says `ALL`, as in all branches, is fine |
| `delimiter` | What separates the columns: `,` `;` `\|` or a tab (`\t`) |
| `skip_lines` | Title lines above the column names |
| `date_format` | `%m/%d/%Y` is 07/31/2026, `%d/%m/%Y` is 31/07/2026, `%b %Y` is Jul 2026 |
| `decimal` | `.` for 1,234.50 or `,` for 1.234,50 |
| `month_end` | `calendar` if every month ends on its last day. `nearest` for other closing days: a date up to 10 days from a month end counts as that month |
| `first_month` | The first month you expect from this company |
| `last_month` | The last month you expect, if the company was sold. Otherwise `""` |
| `due_days` | Days after the calendar month ends that the file is due |
| `tie_within` | A difference you accept as rounding, in whole units of the currency. `0` shows every cent |

**How to spot a year to date file:** costs that never change, such as rent, go up by the same amount every month. If a file has both, use the monthly columns and put the year to date column in `ignore_columns`.

**Three kinds of file work:**

| Layout | `columns` |
|---|---|
| One row per account, one amount | `account`, `date`, `amount` |
| One row per account, debit and credit | `account`, `date`, `debit`, `credit` |
| Months across the top | `account`, and `"months_across": true` |

Add `account_name` to any of them if the file has a code and a name. Each account can appear only once per month in a file, so export one total per account, not one line per department.

## File names

Put each company's files in its own folder. Start each name with the day it arrived:

```text
my_files/
  demo-hvac/
    2026-08-14_july.csv
    2026-09-11_august.csv
    2026-09-25_august-corrected.csv
```

That date decides what was late, what was restated and which version is newest. Never overwrite an old file. A newer file replaces the **whole** month, so a correction has to include every account. If the newest file lists a month and leaves it blank, that month says `incomplete`. The older numbers don't stay.

## Exchange rates

Rates are yours to choose. The program has none of its own. [`example/rates.csv`](../example/rates.csv) shows the format with made-up rates:

| Column | What to write |
|---|---|
| `month` | Like `2026-07` |
| `currency` | The currency to convert from |
| `average_rate` | How much one unit buys. Used for revenue, margin, costs and EBITDA |
| `month_end_rate` | Used for cash |

If a rate is missing, the total says `incomplete`. Ask your accountant which rates to use.
