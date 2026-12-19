"""Combine monthly numbers from companies that keep their books in different ways.

    python3 example/run.py                                      the made-up demo companies
    python3 example/run.py --trace demo-hvac 2026-08            every file and row behind one month
    python3 example/run.py --rates example/rates.csv --to USD   also add up currencies, at your rates
    python3 example/run.py --data my_files --mapping my_mapping your own files

Runs offline. It reads your files, prints a report, and saves nothing.
"""
import argparse
import re
import sys
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from load import DataError, is_month, last_day, load, read_csv, safe

HERE = Path(__file__).parent
DEMO_DATA, DEMO_MAPPING, DEMO_DAY = HERE / "data", HERE.parent / "mapping", "2026-11-25"

# Which mapped lines each number needs, and whether a line is added or subtracted.
NUMBERS = {
    "revenue": {"revenue": 1},
    "gross_margin": {"revenue": 1, "cost_of_sales": -1},
    "operating_costs": {"operating_costs": 1},
    "ebitda": {"reported_ebitda": 1},  # the company's own figure, never our calculation
    "cash": {"cash": 1},
    "headcount": {"headcount": 1},
}
TITLES = {"revenue": "Revenue", "gross_margin": "Gross margin", "operating_costs": "Operating costs",
          "ebitda": "EBITDA (reported)", "cash": "Cash", "headcount": "Headcount"}
# The company's own totals: the number each one is for, and how to rebuild it from the accounts.
TIES = {
    "stated_revenue": ("revenue", {"revenue": 1}),
    "stated_gross_margin": ("gross_margin", {"revenue": 1, "cost_of_sales": -1}),
    "reported_ebitda": ("ebitda", {"revenue": 1, "cost_of_sales": -1, "operating_costs": -1}),
}


class Report:
    """Works out every number and every problem. Values are whole hundredths, or None when incomplete."""

    def __init__(self, data, mapping, as_of):
        self.as_of = as_of
        self.db, self.companies, self.notes = load(data, mapping, as_of)
        try:
            self.build()
        finally:
            self.db.close()

    def build(self):
        sent = self.query("SELECT MAX(month) FROM amounts")[0][0] or ""
        self.months, day = [], last_day(min(s["first_month"] for s in self.companies.values()))
        while day.isoformat() <= self.as_of or f"{day:%Y-%m}" <= sent:
            self.months.append(f"{day:%Y-%m}")
            day = last_day(f"{day + timedelta(days=1):%Y-%m}")
        if not self.months:
            raise DataError(f"No company has a month to report as of {self.as_of}. Check first_month and --as-of")
        self.rows, self.missing_accounts, self.arrived = {}, {}, {}
        for row in self.query("SELECT * FROM placed WHERE is_latest ORDER BY path, line"):
            self.rows.setdefault((row["company_id"], row["month"]), []).append(row)
        self.absent = self.query("SELECT * FROM absent ORDER BY company_id, month, account")
        for row in self.absent:
            self.missing_accounts.setdefault((row["company_id"], row["month"]), set()).add(row["goes_to"])
        for row in self.query("SELECT company_id, month, received FROM versions WHERE version = 1"):
            self.arrived[row["company_id"], row["month"]] = row["received"]
        self.changes = self.query("SELECT * FROM changes ORDER BY company_id, month, version, account, account_name")
        self.unmapped = self.query("""
            SELECT p.*, (SELECT group_concat(m.account_name || CASE WHEN m.account_name = p.account_name
                                THEN ' (only from ' || COALESCE(NULLIF(m.first_month, ''), 'the start')
                                     || ' to ' || COALESCE(NULLIF(m.last_month, ''), 'now') || ')' ELSE '' END, ', ')
                         FROM mapping m WHERE m.company_id = p.company_id AND m.account = p.account) AS mapped_as
            FROM placed p WHERE is_latest AND goes_to IS NULL ORDER BY company_id, month, line""")
        self.tie_results = [tie for c, m in sorted(self.arrived) for tie in self.check_ties(c, m)]
        self.marks = self.collect_marks()
        self.clues = {company: self.year_to_date_clues(company) for company in self.companies}
        self.same = [pair for company in self.companies for pair in self.same_figures(company)]

    def query(self, sql):
        return self.db.execute(sql).fetchall()

    def owned(self, company, month):
        s = self.companies[company]
        return s["first_month"] <= month and (not s["last_month"] or month <= s["last_month"])

    def due(self, company, month):
        return (last_day(month) + timedelta(days=self.companies[company]["due_days"])).isoformat()

    def status(self, company, month):
        """'sent', 'late', 'missing', 'not due' or 'not owned'."""
        if not self.owned(company, month):
            return "not owned"
        received = self.arrived.get((company, month))
        if received:
            return "late" if received > self.due(company, month) else "sent"
        return "missing" if self.as_of > self.due(company, month) else "not due"

    def add_up(self, company, month, lines):
        """Add up mapped lines, or return None if anything is unmapped or absent."""
        rows = self.rows.get((company, month), [])
        if not rows or any(row["goes_to"] is None for row in rows):
            return None
        present = {row["goes_to"] for row in rows}
        if not set(lines) <= present or set(lines) & self.missing_accounts.get((company, month), set()):
            return None
        return sum(row["value"] * lines[row["goes_to"]] for row in rows if row["goes_to"] in lines)

    def number(self, company, month, name):
        return self.add_up(company, month, NUMBERS[name])

    def check_ties(self, company, month):
        """Compare the company's own totals with the accounts in the same file."""
        rows = self.rows.get((company, month), [])
        for line, (own, parts) in TIES.items():
            stated, ours = self.add_up(company, month, {line: 1}), self.add_up(company, month, parts)
            row = next((r for r in rows if r["goes_to"] == line), None)
            result = {"company": company, "month": month, "own": own, "title": TITLES[own].split(" (")[0],
                      "stated": stated, "ours": ours, "lines": {line, *parts}, "row": row}
            if rows and not row:
                result["result"] = "no total"
            elif stated is None or ours is None:
                result["result"] = "incomplete"
            else:
                close = abs(stated - ours) <= self.companies[company]["tie_within"] * 100
                result["result"] = "ties" if close else "differs"
            yield result

    def collect_marks(self):
        """A total that differs puts a ! on every number made from the same lines, not only on the total itself.

        A number is spared only if the company has a total for that very number, and it ties.
        A number without a total of its own gets a ?, even if EBITDA ties: a cost in the wrong group leaves EBITDA right.
        Operating costs are gross margin less EBITDA, so both of those have to be checked.
        """
        marks, checks = {}, {}
        for tie in self.tie_results:
            checks.setdefault((tie["company"], tie["month"]), []).append(tie)
        for (company, month), ties in checks.items():
            for name in ("revenue", "gross_margin", "operating_costs", "ebitda"):
                differs = any(t["result"] == "differs" and set(NUMBERS[name]) & t["lines"] for t in ties)
                needed = {"gross_margin", "ebitda"} if name == "operating_costs" else {name}
                checked = needed <= {t["own"] for t in ties if t["result"] in ("ties", "differs")}
                spared = any(t["own"] == name and t["result"] == "ties" for t in ties)
                if differs and not spared:
                    marks[company, month, name] = {"!"}
                elif not checked:
                    marks[company, month, name] = {"?"}
        for change in self.changes:
            for name, lines in NUMBERS.items():
                if change["goes_to"] in lines:
                    marks.setdefault((change["company_id"], change["month"], name), set()).add("r")
        return marks

    def year_to_date_clues(self, company):
        """Two signs of a year to date file: revenue jumps to about double, or it rises at least twice in a row.

        Only neighbouring months are compared. A fall to under half can be the start of a new year, so it ends
        one run of months and starts another. Any other fall means the files are not year to date.
        """
        clues, runs, fell = [], [[]], False
        values = [(month, self.number(company, month, "revenue")) for month in self.months]
        for (_, old), (month, new) in zip([("", None)] + values, values):
            if new is None:
                continue
            if old is None or new * 2 < old:
                runs.append([month])
                continue
            fell = fell or new <= old
            runs[-1].append(month)
            if 0 < old * 18 <= new * 10:
                clues.append(f"is {Decimal(new) / old:.1f} times the month before in {month}")
        if not fell:
            clues += [f"rises every month from {run[0]} to {run[-1]}" for run in runs if len(run) > 2]
        return clues

    def same_figures(self, company):
        """Pairs of months with exactly the same sales and costs, as when a file is sent twice under two dates."""
        seen = {}
        for month in self.months:
            rows = [r for r in self.rows.get((company, month), [])
                    if r["goes_to"] in ("revenue", "cost_of_sales", "operating_costs")]
            figures = frozenset((r["account"], r["account_name"], r["value"]) for r in rows)
            if any(r["value"] for r in rows):
                if figures in seen:
                    yield company, seen[figures], month
                seen[figures] = month

    def group(self, currency, month):
        """The companies owned in this month, for one currency or for all of them (None)."""
        return [c for c, s in self.companies.items() if currency in (None, s["currency"]) and self.owned(c, month)]

    def total(self, currency, month, name, rates=None, to=None):
        """Return (value, marks), or (None, no marks) if any company is incomplete. Rates are only used with None."""
        group = self.group(currency, month)
        values, marks = [], set()
        for company in group:
            value, unit = self.number(company, month, name), self.companies[company]["currency"]
            if value is not None and currency is None and name != "headcount" and unit != to:
                pair = rates.get((month, unit))
                value = value * pair["month_end_rate" if name == "cash" else "average_rate"] if pair else None
            values.append(value)
            marks |= self.marks.get((company, month, name), set())
        if not values or None in values:
            return None, set()
        return int(Decimal(sum(values)).quantize(Decimal(1), ROUND_HALF_UP)), marks


def read_rates(path, to):
    """Rates come from the user. One unit of the currency buys this many units of the --to currency."""
    header, rows = read_csv(Path(path))
    if header != ["month", "currency", "average_rate", "month_end_rate"]:
        raise DataError(f"{safe(path)} needs exactly these columns: month, currency, average_rate, month_end_rate")
    rates = {}
    for line, row in rows:
        key = row["month"], row["currency"]
        good = all(re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,8})?", row[c]) and Decimal(row[c]) > 0 for c in header[2:])
        if not is_month(key[0]) or not re.fullmatch("[A-Z]{3}", key[1]) or not good or key in rates or key[1] == to:
            raise DataError(f"{safe(path)} line {line}: needs a month like 2026-07, a currency other than {to}, "
                            "and two rates above 0, once for each month")
        rates[key] = {c: Decimal(row[c]) for c in header[2:]}
    return rates


def money(value, places=0):
    amount = (Decimal(value) / 100).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)
    return f"{amount + 0:,.{places}f}"


def people(value):
    return f"{Decimal(value) / 100:,.2f}".rstrip("0").rstrip(".")


def table(header, rows, left=1):
    widths = [max(len(row[i]) for row in [header] + rows) for i in range(len(header))]
    lines = [header, ["-" * w for w in widths]] + rows
    return "\n".join("  " + "  ".join(cell.ljust(w) if i < left else cell.rjust(w)
                                      for i, (cell, w) in enumerate(zip(line, widths))).rstrip() for line in lines)


def number_cells(values):
    """Format {number: (value, marks)}, with gross margin % after gross margin."""
    cells = []
    for name in NUMBERS:
        value, marks = values[name]
        text = "incomplete" if value is None else people(value) if name == "headcount" else money(value)
        tail = "".join(sorted(marks)) if value is not None else ""
        cells.append(text + tail.ljust(3))
        if name == "gross_margin":
            revenue = values["revenue"][0]
            cells.append(f"{100 * value / revenue:.1f}" if value is not None and revenue and revenue > 0 else "-")
    return cells


HEADER = ["Month"] + [t for name in NUMBERS for t in ([TITLES[name] + "   "] + (["GM %"] if name == "gross_margin" else []))]


def company_table(report, company):
    rows = []
    for month in report.months:
        status = report.status(company, month)
        if status in ("sent", "late"):
            rows.append([month] + number_cells({n: (report.number(company, month, n),
                                                    report.marks.get((company, month, n), set())) for n in NUMBERS}))
        else:
            rows.append([month] + [status.upper() if status == "missing" else status] + [""] * 6)
    return table(HEADER, rows)


def total_table(report, currency, rates=None, to=None):
    rows = []
    for month in report.months:
        group = report.group(currency, month)
        if group:
            totals = {n: report.total(currency, month, n, rates, to) for n in NUMBERS}
            sent = sum((c, month) in report.rows for c in group)
            rows.append([month] + number_cells(totals) + [f"{sent} of {len(group)}"])
    return table(HEADER + ["Sent"], rows)


def growth_warning(report, companies):
    return "".join(f"\n  CHECK: {safe(report.companies[c]['name'])} revenue {', and '.join(report.clues[c])}. "
                   "Make sure its files are not year to date." for c in companies if report.clues[c])


def account(row):
    return safe(f"{row['account']} {row['account_name']}".strip())


def place(row):
    return f"{row['path']} line {row['line']}"


def problem_sections(report):
    """Yield (title, introduction, lines) for every check."""
    name = lambda company: safe(report.companies[company]["name"])
    currency = lambda company: report.companies[company]["currency"]

    lines = []
    for row in report.unmapped:
        lines.append(f"{name(row['company_id'])}, {row['month']}: {account(row)}, "
                     f"{currency(row['company_id'])} {money(row['value'], 2)} in their file\n      {place(row)}")
        if row["mapped_as"]:
            lines.append(f"    The mapping has this account as: {safe(row['mapped_as'])}")
    yield "Accounts nobody has mapped", "The whole month stays incomplete until each one is in accounts.csv.", lines

    lines = []
    for company in report.companies:
        for month in report.months:
            status, due = report.status(company, month), report.due(company, month)
            if status == "missing":
                lines.append(f"{name(company)}, {month}: MISSING. It was due {due}")
            elif status == "late":
                received = report.arrived[company, month]
                days = (date.fromisoformat(received) - date.fromisoformat(due)).days
                lines.append(f"{name(company)}, {month}: {days} day(s) late. Due {due}, arrived {received}")
            elif status == "not due":
                lines.append(f"{name(company)}, {month}: not here yet. It is due {due}")
    yield "Missing and late months", f"Checked on {report.as_of}.", lines

    lines = []
    for row in report.changes:
        show = lambda v: "no amount" if v is None else people(v) if row["goes_to"] == "headcount" else money(v, 2)
        moved = "" if None in (row["was"], row["now"]) else f" (change {show(row['now'] - row['was'])})"
        was = f"{row['was_path']} line {row['was_line']}" if row["was_path"] else "not in the earlier file"
        now = row["now_path"] + (f" line {row['now_line']}" if row["now_line"] else ", account not there")
        lines.append(f"{name(row['company_id'])}, {row['month']}: {account(row)}, {show(row['was'])} to "
                     f"{show(row['now'])}{moved}\n      was {was}\n      now {now}")
    yield "Restated months", "An old month changed after it was first sent. The report uses the newest file.", lines

    ties = report.tie_results
    count = lambda result: sum(tie["result"] == result for tie in ties)
    lines = [f"{name(t['company'])}, {t['month']}: {t['title']}. Their total {money(t['stated'], 2)}, their accounts "
             f"add up to {money(t['ours'], 2)}, difference {money(t['stated'] - t['ours'], 2)}\n      {place(t['row'])}"
             for t in ties if t["result"] == "differs"]
    yield ("Totals that do not tie to the company's own file",
           f"{len(ties)} totals looked at: {count('ties')} tie, {count('differs')} differ, "
           f"{count('incomplete')} not checked because the month is incomplete, {count('no total')} not in the file.",
           lines)

    lines = [f"{name(r['company_id'])}, {r['month']}: {account(r)} has no amount in {r['path']}" for r in report.absent]
    for company in report.companies:
        lines += [f"{name(company)}, {month}: no account is mapped to {line}"
                  for month in report.months if (company, month) in report.rows
                  for line in ("revenue", "cost_of_sales", "operating_costs", "reported_ebitda", "cash", "headcount")
                  if not any(r["goes_to"] == line for r in report.rows[company, month])
                  and line not in report.missing_accounts.get((company, month), set())]
    yield ("Mapped accounts with no amount", "The numbers that need them stay incomplete. A zero has to be sent as 0.", lines)

    lines = []
    for company in report.companies:
        ends = [(m, report.rows[company, m][0]["period_end"]) for m in report.months if (company, m) in report.rows]
        odd = [f"{m} ended {end}" for m, end in ends if end != last_day(m).isoformat()]
        if odd:
            lines.append(f"{name(company)}: {', '.join(odd)}")
    yield "Months that do not end on the last day", "These do not cover the same days as the other companies.", lines

    lines = [f"{name(company)}: {first} and {second} have exactly the same sales and costs"
             for company, first, second in report.same]
    yield "Months with the same figures", "One month may have been sent twice, with two dates.", lines

    notes, lines, latest = report.notes, [], {}
    for (company, month), rows in sorted(report.rows.items()):
        latest.update({(company, account(row)): row for row in rows if row["goes_to"] == "left_out"})
    for (company, shown), row in latest.items():
        lines.append(f"{name(company)}: {shown}, {money(row['value'], 2)} in {row['month']}. "
                     f"Reason: {safe(row['reason'])}")
    for (company, column), values in notes["ignored"].items():
        found = sorted(safe(value) for value in values if value)
        always = f", always {found[0]!r}" if len(found) == 1 else ", always blank" if not found else ""
        always = always.replace("always ", "always blank or ") if found and "" in values else always
        lines.append(f"{name(company)}: the column {safe(column)!r} is ignored{always}")
    yield "Left out on purpose", "Somebody decided this in the mapping. Check that you agree.", lines

    lines = [f"{name(t['company'])}, {t['month']}: the file has no {t['title'].lower()} total to check against"
             for t in ties if t["result"] == "no total"]
    lines += [f"{name(company)}: differences up to {s['tie_within']:,} in its totals are accepted as rounding"
              for company, s in report.companies.items() if s["tie_within"]]
    for company, n in notes["not_owned"].items():
        s = report.companies[company]
        after = f" or after {s['last_month']}" if s["last_month"] else ""
        lines.append(f"{name(company)}: {n} amount(s) from before {s['first_month']}{after} not used")
    lines += [f"{shown}: arrived after {report.as_of}, not used" for shown in notes["after"]]
    lines += [f"{shown}: not a CSV file in a company folder, not read" for shown in notes["skipped"]]
    lines += [f"{shown}: no amount in this row, skipped" for shown in notes["blank"]]
    lines.append("Every amount is read as one month only. A year to date file can tie perfectly and still be wrong")
    lines.append("A wrong units or currency setting changes every amount of a company, and everything still ties")
    lines.append("Cash and headcount have no total to check against, for any company")
    lines.append("An account mapped to the wrong line only shows up here if it changes one of the totals")
    yield "Not checked or not used", f"{len(report.rows)} company months arrived.", lines


def print_report(report, rates, to):
    print(f"As of {report.as_of}. EBITDA is the figure each company reports. It is not recalculated or adjusted.")
    print("! = does not tie to the company's own totals.  ? = no total of its own to check it.  r = restated.")
    print("incomplete = something is missing, see below.  Cash and headcount are never checked.")
    for company, s in report.companies.items():
        warning = growth_warning(report, [company])
        print(f"\n{safe(s['name'])} ({s['currency']})\n{company_table(report, company)}{warning}")
    for currency in sorted({s["currency"] for s in report.companies.values()}):
        owned = [s for s in report.companies.values() if s["currency"] == currency]
        warning = growth_warning(report, [c for c, s in report.companies.items() if s["currency"] == currency])
        print(f"\nAll {currency} companies ({len(owned)}), simple sum\n{total_table(report, currency)}{warning}")
    if rates is None:
        print("\nDifferent currencies are never added together unless you give the rates.")
    else:
        print(f"\nAll companies in {to}, at the rates you gave, simple sum\n{total_table(report, None, rates, to)}"
              + growth_warning(report, report.companies))
        used = {(m, report.companies[c]["currency"]) for c, m in report.rows if report.companies[c]["currency"] != to}
        for month, currency in sorted(used - set(rates)):
            print(f"  No {currency} rate for {month}, so that total is incomplete.")
    print("\nA simple sum does not remove sales between your own companies. It is not a set of consolidated accounts.")
    for number, (title, intro, lines) in enumerate(problem_sections(report), start=1):
        print(f"\n{number}. {title}\n   {intro}")
        print("\n".join(f"  - {line}" if not line.startswith("    ") else line for line in lines)
              or "  None found in the files that arrived.")


def print_trace(report, company, month):
    """Show every row behind one company month: the file, the line, the text as written, and the value used."""
    if company not in report.companies:
        raise DataError(f"{safe(company)!r} is not in companies.json")
    rows = report.rows.get((company, month))
    if not rows:
        blank = " The newest file leaves the month blank" if (company, month) in report.arrived else ""
        raise DataError(f"No amounts for {safe(company)} {safe(month)} as of {report.as_of}.{blank}")
    s = report.companies[company]
    print(f"{safe(s['name'])}, {month}, {s['currency']}, file units {s['units']:,}, period ended {rows[0]['period_end']}")
    print(f"From {rows[0]['path']}, arrived {rows[0]['received']}\n")

    def lines(chosen, signs):
        return table(["Line", "Column", "Account", "As written", "Value used"],
                     [[str(r["line"]), safe(r["column_name"]), account(r), safe(r["raw"]),
                       (people if r["goes_to"] == "headcount" else lambda v: money(v, 2))(r["value"] * signs.get(r["goes_to"], 1))]
                      for r in chosen], left=3)
    for name, signs in NUMBERS.items():
        value = report.number(company, month, name)
        text = "incomplete" if value is None else people(value) if name == "headcount" else money(value, 2)
        print(f"{TITLES[name]}: {text}\n{lines([r for r in rows if r['goes_to'] in signs], signs)}")
        for row in report.absent:
            if (row["company_id"], row["month"]) == (company, month) and row["goes_to"] in signs:
                print(f"  MISSING: {account(row)} has no amount in this file")
        if any(r["goes_to"] is None for r in rows):
            print("  INCOMPLETE: an account is not mapped, see below")
        print()
    for title, choose in {"Their own totals, used only as a check": lambda r: r["goes_to"] in ("stated_revenue", "stated_gross_margin"),
                          "Left out on purpose": lambda r: r["goes_to"] == "left_out",
                          "NOT MAPPED": lambda r: r["goes_to"] is None}.items():
        chosen = [r for r in rows if choose(r)]
        if chosen:
            print(f"{title}\n{lines(chosen, {})}\n")


def main():
    parser = argparse.ArgumentParser(description="Combine monthly numbers from several companies.")
    parser.add_argument("--data", help="folder with one folder of CSV files for each company")
    parser.add_argument("--mapping", help="folder with companies.json and accounts.csv")
    parser.add_argument("--as-of", help="report what you knew on this day, like 2026-11-25 (default: today)")
    parser.add_argument("--trace", nargs=2, metavar=("COMPANY", "MONTH"), help="show the rows behind one month")
    parser.add_argument("--rates", help="CSV with your own exchange rates")
    parser.add_argument("--to", help="currency to convert to with --rates, like USD")
    args = parser.parse_args()
    if bool(args.data) != bool(args.mapping):
        parser.error("give --data and --mapping together")
    if bool(args.rates) != bool(args.to) or (args.to and not re.fullmatch("[A-Z]{3}", args.to)):
        parser.error("give --rates and --to together, with --to like USD")
    as_of = args.as_of or (date.today().isoformat() if args.data else DEMO_DAY)
    try:
        if date.fromisoformat(as_of).isoformat() != as_of:
            raise ValueError
    except ValueError:
        parser.error("--as-of must look like 2026-11-25")
    try:
        rates = read_rates(args.rates, args.to) if args.rates else None
        report = Report(args.data or DEMO_DATA, args.mapping or DEMO_MAPPING, as_of)
        if not args.data:
            print("Demo data. Every company and number is made up. These are not benchmarks.")
        if args.trace:
            print_trace(report, *args.trace)
        else:
            print_report(report, rates, args.to)
    except DataError as error:
        sys.exit(f"Stopped. {error}")


if __name__ == "__main__":
    main()
