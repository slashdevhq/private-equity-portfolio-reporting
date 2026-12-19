"""Run with: python3 -m unittest discover -s example

The expected numbers are worked out in plain Python, straight from each company's files.
"""
import contextlib
import csv
import io
import json
import shutil
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

import make_data
import run
from load import DataError, check_ignored, parse_amount, parse_month

JULY, AUGUST, SEPTEMBER, OCTOBER = make_data.MONTHS
NEWEST = {  # the file each month should come from, read by a person
    "demo-hvac": ["2026-08-14_july", "2026-09-25_august-corrected", "2026-10-13_september", "2026-11-12_october"],
    "demo-parts": ["2026-08-10_trial-balance", "2026-09-09_trial-balance", "2026-10-09_trial-balance"],
    "demo-software": ["2026-11-16_board-pack"] * 4,
    "demo-foods": ["2026-08-12_period-7", "2026-09-10_period-8", "2026-10-15_period-9", "2026-11-11_period-10"],
    "demo-hotels": ["2026-08-19_accounts", "2026-09-30_accounts", "2026-10-19_accounts", "2026-11-18_accounts"],
}


def plain_amounts(company, index):
    """Read one company month without load.py. Costs come out positive. Returns {account or code: Decimal}."""
    lines = (run.DEMO_DATA / company / f"{NEWEST[company][index]}.csv").read_text(encoding="utf-8").splitlines()
    rows = list(csv.reader(lines, delimiter=";" if company == "demo-hotels" else ","))
    number = lambda text: Decimal(text.replace(",", "").strip("()"))
    if company == "demo-hvac":
        return {r[0]: number(r[3]) for r in rows[1:]}
    if company == "demo-parts":
        return {r[0]: number(r[4] or r[5]) for r in rows[1:]}
    if company == "demo-software":
        return {r[0]: abs(number(r[index + 1])) for r in rows[1:]}
    if company == "demo-foods":
        return {r[0]: abs(number(r[3])) for r in rows[4:]}
    return {r[0]: number(r[3]) * (1 if r[0] == "H100" else 1000) for r in rows[1:]}


def plain_numbers(company, index):
    """The six numbers for one company month, with the accounts written out by hand."""
    a = plain_amounts(company, index)
    if company == "demo-hvac":
        revenue = a["4000"] + a["4100"] - a["4900"]
        return [revenue, revenue - a["5000"] - a["5100"], a["6000"] + a["6100"] + a["6200"] + a["6300"],
                a["6999"], a["1000"] + a["1010"], a["9000"]]
    if company == "demo-parts":
        revenue = a["40010"] + a["40020"] - a["40900"]
        cash = a["10010"] + a["10020"] if "10020" in a else None
        return [revenue, revenue - a["50010"] - a["50020"], a["60010"] + a["60020"] + a["60030"],
                a["69999"], cash, a["90010"]]
    if company == "demo-software":
        revenue = a["Subscriptions"] + a["Setup fees"]
        return [revenue, revenue - a["Hosting"] - a["Support team"],
                a["Product team"] + a["Sales and marketing"] + a["Office and admin"],
                a["EBITDA"], a["Cash at bank"], a["Team size"]]
    if company == "demo-foods":
        if "6450" in a:
            return [None] * 6
        revenue = a["3010"] + a["3020"]
        return [revenue, revenue - a["5010"] - a["5020"] - a["5030"], a["6010"] + a["6020"] + a["6030"],
                a["6999"], a["1010"], a["9010"]]
    revenue = a["R100"] + a["R200"]
    return [revenue, revenue - a["C100"] - a["C200"], a["X100"] + a["X200"] + a["X300"], a["X999"], a["B100"], a["H100"]]


def expected():
    return {(company, make_data.MONTHS[i]): plain_numbers(company, i)
            for company, files in NEWEST.items() for i in range(len(files))}


def show(*argv):
    """Run the program and return what it prints."""
    out = io.StringIO()
    with mock.patch.object(sys, "argv", list(argv)), contextlib.redirect_stdout(out):
        run.main()
    return out.getvalue()


class DemoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = run.Report(run.DEMO_DATA, run.DEMO_MAPPING, run.DEMO_DAY)
        cls.expected = expected()

    def test_the_demo_files_can_be_made_again(self):
        with tempfile.TemporaryDirectory() as folder:
            make_data.main(folder)
            read = lambda root: {str(p.relative_to(root)): p.read_bytes() for p in Path(root).rglob("*.csv")}
            self.assertEqual(read(folder), read(run.DEMO_DATA))
            with self.assertRaises(SystemExit):  # never write over files that are already there
                make_data.main(folder)

    def test_every_number_matches_the_files(self):
        self.assertEqual(set(self.report.rows), set(self.expected))
        for (company, month), numbers in self.expected.items():
            for name, value in zip(run.NUMBERS, numbers):
                with self.subTest(company=company, month=month, number=name):
                    shown = self.report.number(company, month, name)
                    self.assertEqual(shown, None if value is None else int(value * 100))

    def test_every_number_traces_to_the_file_and_line(self):
        for rows in self.report.rows.values():
            for row in rows:
                line = (run.DEMO_DATA / row["path"]).read_text(encoding="utf-8").splitlines()[row["line"] - 1]
                self.assertIn(row["account"], line)
                for part in row["raw"].split(" less "):
                    self.assertTrue(part == "0" or part in line, (row["path"], row["line"], part))

    def test_totals_need_every_company(self):
        for i, month in enumerate(make_data.MONTHS):
            for position, name in enumerate(run.NUMBERS):
                values = [self.expected.get((c, month), [None] * 6)[position] for c in NEWEST if c != "demo-hotels"]
                total = None if None in values else int(sum(values) * 100)
                self.assertEqual(self.report.total("USD", month, name)[0], total, (month, name))
        self.assertIsNotNone(self.report.total("USD", AUGUST, "revenue")[0])
        self.assertIsNone(self.report.total("USD", SEPTEMBER, "cash")[0])
        self.assertIsNone(self.report.total("USD", OCTOBER, "revenue")[0])

    def test_currencies_are_added_only_with_rates(self):
        rates = run.read_rates(run.HERE / "rates.csv", "USD")
        dollars = [self.expected[c, JULY] for c in NEWEST if c != "demo-hotels"]
        pounds = self.expected["demo-hotels", JULY]
        for position, name, rate in (0, "revenue", "1.30"), (3, "ebitda", "1.30"), (4, "cash", "1.31"), (5, "headcount", "1"):
            total = sum(d[position] for d in dollars) + pounds[position] * Decimal(rate)
            self.assertEqual(self.report.total(None, JULY, name, rates, "USD")[0], int(total * 100))
        self.assertIsNone(self.report.total(None, JULY, "revenue", {}, "USD")[0], "a missing rate must not be guessed")

    def test_the_planted_problems_are_found_and_nothing_else(self):
        r = self.report
        self.assertEqual([(u["company_id"], u["month"], u["account"]) for u in r.unmapped], [("demo-foods", OCTOBER, "6450")])
        status = {(c, m): r.status(c, m) for c in r.companies for m in r.months if r.status(c, m) != "sent"}
        self.assertEqual(status, {("demo-parts", OCTOBER): "missing", ("demo-hotels", AUGUST): "late"})
        self.assertEqual({(c["company_id"], c["month"], c["account"], c["now"] - c["was"]) for c in r.changes},
                         {("demo-hvac", AUGUST, "5100", 840000), ("demo-hvac", AUGUST, "5999", -840000),
                          ("demo-hvac", AUGUST, "6999", -840000), ("demo-software", JULY, "Subscriptions", -1350000),
                          ("demo-software", JULY, "Total income", -1350000), ("demo-software", JULY, "EBITDA", -1350000)})
        self.assertEqual({(t["company"], t["month"], t["title"], t["stated"] - t["ours"])
                          for t in r.tie_results if t["result"] == "differs"},
                         {("demo-hvac", SEPTEMBER, "Revenue", 420000), ("demo-hvac", SEPTEMBER, "Gross margin", 420000),
                          ("demo-hvac", SEPTEMBER, "EBITDA", 420000), ("demo-hotels", SEPTEMBER, "EBITDA", 1200000)})
        self.assertEqual([(a["company_id"], a["month"], a["account"]) for a in r.absent], [("demo-parts", SEPTEMBER, "10020")])

    def test_marks_follow_the_problem_into_the_total(self):
        self.assertEqual(self.report.total("USD", SEPTEMBER, "revenue")[1], {"!"})
        self.assertEqual(self.report.total("USD", AUGUST, "gross_margin")[1], {"?", "r"})
        self.assertEqual(self.report.total("USD", AUGUST, "revenue")[1], set())


    def test_the_whole_report_is_printed_as_expected(self):
        saved = (run.HERE / "expected_output.txt").read_text(encoding="utf-8")
        self.assertEqual(show("run.py", "--rates", str(run.HERE / "rates.csv"), "--to", "USD"), saved)

    def test_the_readme_shows_real_output(self):
        output = show("run.py") + show("run.py", "--trace", "demo-hvac", AUGUST)
        blocks = (run.HERE.parent / "README.md").read_text(encoding="utf-8").split("```text\n")[1:]
        self.assertEqual(len(blocks), 2)
        for block in blocks:
            self.assertIn(block.split("```")[0], output)


class ChangedFilesTest(unittest.TestCase):
    """Copy the demo, change one thing, and look at what the report says."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data, self.mapping = Path(self.tmp.name) / "data", Path(self.tmp.name) / "mapping"
        shutil.copytree(run.DEMO_DATA, self.data)
        shutil.copytree(run.DEMO_MAPPING, self.mapping)

    def report(self, as_of=run.DEMO_DAY):
        return run.Report(self.data, self.mapping, as_of)

    def edit(self, path, old, new):
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def settings(self, company, **changes):
        path = self.mapping / "companies.json"
        settings = json.loads(path.read_text(encoding="utf-8"))
        settings[company].update(changes)
        path.write_text(json.dumps(settings), encoding="utf-8")

    def printed(self, *args):
        return show("run.py", "--data", str(self.data), "--mapping", str(self.mapping), "--as-of", run.DEMO_DAY, *args)

    def cells(self, title, month, *args):
        """The printed row for one month, in the table under a title."""
        block = self.printed(*args).split(f"\n{title}")[1].split("\n\n")[0]
        return next(line.split()[1:] for line in block.splitlines() if line.startswith(f"  {month}"))

    def year_to_date(self):
        """Turn the Auto Parts files into year to date files: every amount except balances keeps adding up."""
        so_far = {}
        for path in sorted((self.data / "demo-parts").iterdir()):
            rows = list(csv.reader(path.read_text(encoding="utf-8").splitlines()))
            for row in rows[1:]:
                if row[0][0] in "4567":
                    so_far[row[0]] = so_far.get(row[0], 0) + Decimal(row[4] or 0) - Decimal(row[5] or 0)
                    row[4:] = [str(max(so_far[row[0]], 0)), str(max(-so_far[row[0]], 0))]
            with open(path, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows(rows)

    def refuses(self, message):
        with self.assertRaisesRegex(DataError, message):
            self.report()

    def test_year_to_date_files_are_refused_or_questioned(self):
        self.year_to_date()
        self.assertEqual(self.cells("Demo Auto Parts", AUGUST)[0], "1,170,526")  # wrong, and it ties perfectly
        text = self.printed()
        warning = ("CHECK: Demo Auto Parts revenue is 2.0 times the month before in 2026-08, "
                   "and rises every month from 2026-07 to 2026-09.")
        self.assertEqual((text.count(warning), text.count("CHECK:")), (2, 2))  # under its own table and the USD total
        text = self.printed("--rates", str(run.HERE / "rates.csv"), "--to", "USD")
        self.assertEqual((text.count(warning), text.count("CHECK:")), (3, 3))
        self.assertIn(warning, text.split("All companies in USD")[1].split("\n\n")[0])
        self.settings("demo-parts", amounts="year_to_date")
        self.refuses("demo-parts: the amounts are year to date")

    def test_the_amounts_setting_is_required(self):
        path = self.mapping / "companies.json"
        self.edit(path, '    "amounts": "month",\n', "")
        self.refuses("demo-hvac: missing or unknown setting: amounts")

    def test_a_fresh_start_each_year_does_not_hide_year_to_date_files(self):
        report = self.report()
        months = [f"2026-{number:02}" for number in range(1, 13)]
        rises = lambda first, last: f"rises every month from 2026-{first:02} to 2026-{last:02}"
        times = lambda how, month: f"is {how} times the month before in 2026-{month:02}"
        for values, clues in (([50, 60, 70], [rises(1, 3)]), ([50, 60, 70, 10, 12, 14], [rises(1, 3), rises(4, 6)]),
                              ([50, 60, 10, 20, 30], [times("2.0", 4), rises(3, 5)]), ([50, 60, 10, 12], []),
                              ([50, 60, 70, 60, 70, 80], []), ([50, 60, 60, 70], []), ([50, 60], []), ([50], []),
                              ([90, 10], []), ([50, 90], [times("1.8", 2)]), ([50, 89], []),
                              ([50, 90, 80], [times("1.8", 2)]), ([0, 50], []), ([-50, 50], []),
                              ([50, None, 100], []), ([50, 60, None, 70, 80], []), ([50, None, 60, 70, 80], [rises(3, 5)]),
                              ([50, 60, 70, None, 50, 60], [rises(1, 3)]), ([None, None], [])):
            with mock.patch.object(report, "number", side_effect=values), \
                    mock.patch.object(report, "months", months[:len(values)]):
                self.assertEqual(report.year_to_date_clues("demo-hvac"), clues, values)

    def test_a_missing_month_is_not_called_the_month_before(self):
        self.year_to_date()
        (self.data / "demo-parts/2026-09-09_trial-balance.csv").unlink()
        self.assertNotIn("the month before", self.printed())

    def test_the_readme_example_gives_no_false_warning(self):
        self.assertNotIn("CHECK:", show("run.py", "--as-of", "2026-09-15"))

    def test_a_month_sent_twice_under_two_dates_is_mentioned(self):
        text = (self.data / "demo-hvac/2026-10-13_september.csv").read_text(encoding="utf-8")
        (self.data / "demo-hvac/2026-11-12_october.csv").write_text(
            text.replace("09/30/2026", "10/31/2026").replace("205,118.40", "205,118.41"), encoding="utf-8")
        self.assertIn("Demo HVAC: 2026-09 and 2026-10 have exactly the same sales and costs", self.printed())

    def test_a_total_mapped_as_revenue_marks_revenue(self):
        self.edit(self.mapping / "accounts.csv", "Total income,,stated_revenue", "Total income,,revenue")
        for title, revenue in (("Demo Software", "689,800!"), ("All USD", "2,842,235!")):
            row = self.cells(title, AUGUST)
            self.assertEqual(row[0], revenue)
            self.assertTrue(row[1].endswith(("!", "!r")) and "!" in row[3] and "!" in row[4], row)

    def test_a_wrong_cost_sign_marks_gross_margin_but_not_revenue_that_ties(self):
        self.edit(self.mapping / "accounts.csv", "Hosting,,cost_of_sales,yes", "Hosting,,cost_of_sales,no")
        self.assertEqual(self.cells("Demo Foods", AUGUST)[3], "181,700")  # gross margin and EBITDA both checked
        self.assertEqual(self.cells("Demo Software", AUGUST)[:5], ["344,900", "337,500!", "97.9", "230,950!", "28,350!"])
        self.assertEqual(self.cells("All USD", AUGUST)[:2], ["2,497,335", "1,260,625!r"])

    def test_a_total_mapped_as_revenue_is_marked_when_only_gross_margin_is_stated(self):
        self.edit(self.mapping / "accounts.csv", "Sales total,stated_revenue", "Sales total,revenue")
        self.assertEqual(self.cells("Demo Foods", AUGUST)[:2], ["1,620,300!", "1,123,000!"])
        self.assertEqual(self.cells("All USD", AUGUST)[0], "3,307,485!")

    def test_a_number_that_nothing_checks_is_marked(self):
        path = self.mapping / "accounts.csv"
        self.edit(path, "Total income,,stated_revenue,no,,,", "Total income,,revenue,no,,,")
        self.edit(path, "EBITDA,,reported_ebitda,no,,,", "EBITDA,,left_out,no,,,A test")
        self.assertEqual(self.cells("Demo Software", AUGUST)[:5], ["689,800?", "604,200?", "87.6", "230,950?", "incomplete"])
        text = self.printed()
        self.assertIn("Demo Software, 2026-08: the file has no ebitda total to check against", text)
        self.assertIn("57 totals looked at: 38 tie, 4 differ, 3 not checked because the month is incomplete, 12 not in", text)
        self.assertIn("no account is mapped to reported_ebitda", text)

    def test_a_cost_in_the_wrong_group_leaves_a_question_mark(self):
        self.assertEqual(self.cells("Demo Software", AUGUST)[:5], ["344,900", "259,300?", "75.2", "230,950?", "28,350"])
        self.edit(self.mapping / "accounts.csv", "Support team,,cost_of_sales", "Support team,,operating_costs")
        self.assertEqual(self.cells("Demo Software", AUGUST)[:5], ["344,900", "305,800?", "88.7", "277,450?", "28,350"])

    def test_gross_margin_alone_does_not_check_revenue(self):
        self.edit(self.mapping / "accounts.csv", "Sales total,stated_revenue,no,,,", "Sales total,left_out,no,,,A test")
        self.assertEqual(self.cells("Demo Foods", AUGUST)[:5], ["810,150?", "312,850", "38.6", "181,700", "131,150"])

    def test_a_sold_company_leaves_after_its_last_month(self):
        self.settings("demo-hvac", last_month=SEPTEMBER)
        r = self.report()
        self.assertEqual((r.status("demo-hvac", SEPTEMBER), r.status("demo-hvac", OCTOBER)), ("sent", "not owned"))
        self.assertEqual(self.cells("All USD", OCTOBER)[-3:], ["2", "of", "3"])
        self.assertIn("Demo HVAC: 16 amount(s) from before 2026-07 or after 2026-09 not used", self.printed())
        (self.data / "demo-hvac/2026-11-12_october.csv").unlink()
        self.assertNotIn("Demo HVAC, 2026-10: MISSING", self.printed())
        self.settings("demo-hvac", last_month="2026-06")
        self.refuses("last_month is not valid")

    def test_left_out_accounts_and_ignored_columns_are_listed(self):
        self.edit(self.mapping / "accounts.csv", "Reserve account,cash,no,,,", "Reserve account,left_out,no,,,Held for tax")
        text = self.printed()
        self.assertIn("Demo HVAC: 1010 Reserve account, 150,000.00 in 2026-10. Reason: Held for tax", text)
        self.assertIn("Demo Auto Parts: the column 'Branch' is ignored, always 'ALL'", text)

    def test_an_ignored_currency_column_stops_the_report(self):
        path = self.data / "demo-parts/2026-08-10_trial-balance.csv"
        original = path.read_text(encoding="utf-8")
        head, ignore = "GL Code,Description,Branch", ["Branch", "Cur", "TxnCurrency", "Curr.", "Current Year", "Curr YTD"]
        self.settings("demo-parts", ignore_columns=ignore)
        for column, first, rest, stops in (("Branch", "EUR", "USD", True), ("Cur", "EUR", "USD", True),
                                           ("Cur", "EUR", "EUR", True), ("Cur", "euros", "dollars", True),
                                           ("Cur", "USD", "USD", False), ("Branch", "NORTH", "SOUTH", False),
                                           ("TxnCurrency", "euro", "dollar", True), ("Curr.", "euros", "dollars", True),
                                           ("Current Year", "open", "closed", False), ("Curr YTD", "10.5", "20", False)):
            with self.subTest(column=column, first=first, rest=rest):
                text = original.replace(head, f"GL Code,Description,{column}").replace(",ALL,", f",{first},", 1)
                path.write_text(text.replace(",ALL,", f",{rest},"), encoding="utf-8")
                if stops:
                    self.refuses("looks like a currency")
                else:
                    self.report()

    def test_a_current_year_to_date_column_can_be_ignored(self):
        self.settings("demo-software", ignore_columns=["Current YTD"])
        for path in (self.data / "demo-software").iterdir():
            self.edit(path, "YTD", "Current YTD")
        self.assertIn("the column 'Current YTD' is ignored\n", self.printed())

    def test_blank_rows_in_an_ignored_column_are_mentioned(self):
        path = self.data / "demo-parts/2026-08-10_trial-balance.csv"
        self.edit(path, ",ALL,", ",,")
        self.assertIn("the column 'Branch' is ignored, always blank or 'ALL'", self.printed())
        for path in (self.data / "demo-parts").iterdir():
            path.write_text(path.read_text(encoding="utf-8").replace(",ALL,", ",,"), encoding="utf-8")
        self.assertIn("the column 'Branch' is ignored, always blank\n", self.printed())

    def test_a_month_left_blank_in_the_newest_file_is_incomplete(self):
        path = self.data / "demo-software/2026-11-16_board-pack.csv"
        rows = list(csv.reader(path.read_text(encoding="utf-8").splitlines()))
        for row in rows[1:]:
            row[2] = ""
        path.write_text("\n".join(",".join(row) for row in rows), encoding="utf-8")
        self.assertEqual(self.cells("Demo Software", AUGUST)[0], "incomplete")
        self.assertEqual(self.cells("All USD", AUGUST)[0], "incomplete")
        self.assertEqual(self.cells("Demo Software", SEPTEMBER)[0], "362,900")
        self.assertIn("6 not checked because the month is incomplete", self.printed())
        with self.assertRaisesRegex(SystemExit, "leaves the month blank"):
            self.printed("--trace", "demo-software", AUGUST)

    def test_dates_without_amounts_also_leave_a_month_blank(self):
        (self.data / "demo-hvac/2026-10-20_x.csv").write_text(
            "Account No,Account,Period End,Amount\n4000,Service revenue,09/30/2026,\n", encoding="utf-8")
        self.assertEqual(self.cells("Demo HVAC", SEPTEMBER)[0], "incomplete")

    def test_a_blank_month_that_is_filled_in_later_arrives_when_the_amounts_do(self):
        folder = self.data / "demo-hvac"
        (folder / "2026-10-01_x.csv").write_text(
            "Account No,Account,Period End,Amount\n4000,Service revenue,09/30/2026,\n", encoding="utf-8")
        (folder / "2026-10-13_september.csv").rename(folder / "2026-10-20_september.csv")
        r = self.report()
        self.assertEqual(r.status("demo-hvac", SEPTEMBER), "late")
        self.assertNotIn(SEPTEMBER, {c["month"] for c in r.changes if c["company_id"] == "demo-hvac"})

    def test_an_account_missing_only_from_the_older_file_is_not_missing(self):
        self.edit(self.data / "demo-hvac/2026-09-11_august.csv", "1010,Reserve account,08/31/2026,\"150,000.00\"\n", "")
        self.assertEqual(self.cells("Demo HVAC", AUGUST)[5], "363,905r")

    def test_months_that_were_never_filled_in_are_missing_not_blank(self):
        path = self.data / "demo-software/2026-10-14_board-pack.csv"
        (self.data / "demo-software/2026-11-16_board-pack.csv").unlink()
        lines = path.read_text(encoding="utf-8").splitlines()
        path.write_text("\n".join([lines[0] + ",Oct 2026,Dec 2026"] + [line + ",," for line in lines[1:]]), encoding="utf-8")
        self.assertEqual(self.cells("Demo Software", OCTOBER), ["MISSING"])

    def test_a_month_column_must_be_a_month(self):
        self.edit(self.data / "demo-software/2026-11-16_board-pack.csv", "YTD", "Notes")
        self.refuses("line 1: 'Notes' is not a date .*ignore_columns")

    def test_two_periods_in_one_month_are_refused(self):
        self.edit(self.data / "demo-foods/2026-10-15_period-9.csv", "3020,Food service sales,03-Oct-2026",
                  "3020,Food service sales,26-Sep-2026")
        self.refuses("two periods .* both fall in 2026-09")

    def test_a_closed_account_is_not_expected_after_its_last_month(self):
        self.edit(self.mapping / "accounts.csv", "Savings account,cash,no,,", f"Savings account,cash,no,,{AUGUST}")
        self.assertEqual(self.cells("Demo Auto Parts", SEPTEMBER)[5], "88,230")

    def test_gross_margin_percent_needs_positive_revenue(self):
        self.assertEqual(self.cells("Demo HVAC", JULY)[2], "50.1")
        self.edit(self.data / "demo-hvac/2026-08-14_july.csv", '"6,200.50"', '"900,000.00"')
        self.assertEqual(self.cells("Demo HVAC", JULY)[2], "-")

    def test_a_missing_rate_is_named_and_not_guessed(self):
        path = Path(self.tmp.name) / "rates.csv"
        path.write_text("month,currency,average_rate,month_end_rate\n2026-07,GBP,1.3,1.3\n", encoding="utf-8")
        args = ("--rates", str(path), "--to", "USD")
        self.assertIn("No GBP rate for 2026-08, so that total is incomplete.", self.printed(*args))
        self.assertNotIn("No GBP rate for 2026-07", self.printed(*args))
        self.assertEqual(self.cells("All companies in USD", AUGUST, *args)[:2], ["incomplete", "incomplete"])
        self.assertEqual(self.cells("All companies in USD", JULY, *args)[0], "3,283,220r")

    def test_mapping_the_new_account_completes_the_month(self):
        with open(self.mapping / "accounts.csv", "a", encoding="utf-8") as f:
            f.write(f"demo-foods,6450,Overflow cold storage,operating_costs,yes,{OCTOBER},,\n")
        r = self.report()
        self.assertEqual(r.number("demo-foods", OCTOBER, "operating_costs"), (62300 + 72400 + 48900 + 38400) * 100)
        self.assertFalse(r.unmapped or [t for t in r.tie_results if t["company"] == "demo-foods" and t["result"] != "ties"])
        self.assertNotIn(("demo-foods", SEPTEMBER), r.missing_accounts)  # not expected before its first month

    def test_a_renamed_account_is_not_trusted(self):
        self.edit(self.data / "demo-hvac/2026-11-12_october.csv", "Advertising", "Owner travel")
        r = self.report()
        self.assertIsNone(r.number("demo-hvac", OCTOBER, "revenue"))
        self.assertEqual(r.unmapped[-1]["mapped_as"], "Advertising")

    def test_an_account_used_outside_its_months_is_unmapped(self):
        self.edit(self.mapping / "accounts.csv", "Advertising,operating_costs,no,,", f"Advertising,operating_costs,no,,{SEPTEMBER}")
        self.assertIsNone(self.report().number("demo-hvac", OCTOBER, "revenue"))
        self.assertIsNotNone(self.report().number("demo-hvac", SEPTEMBER, "revenue"))

    def test_a_wrong_sign_shows_up_as_a_total_that_does_not_tie(self):
        self.edit(self.mapping / "accounts.csv", "Refunds and credits,revenue,yes", "Refunds and credits,revenue,no")
        bad = {(t["month"], t["title"]) for t in self.report().tie_results if t["company"] == "demo-hvac" and t["result"] == "differs"}
        self.assertIn((JULY, "Revenue"), bad)

    def test_the_rounding_allowance_is_the_users_choice(self):
        differs = lambda: [t for t in self.report().tie_results if t["company"] == "demo-hotels" and t["result"] == "differs"]
        self.settings("demo-hotels", tie_within=11999)
        self.assertEqual(len(differs()), 1)
        self.settings("demo-hotels", tie_within=12000)
        self.assertEqual(differs(), [])
        self.assertIn("differences up to 12,000", self.printed())

    def test_the_report_can_go_back_in_time(self):
        r = self.report(as_of="2026-09-15")
        self.assertEqual(r.number("demo-hvac", AUGUST, "gross_margin"), 39007000)  # before the correction
        self.assertEqual(r.number("demo-software", JULY, "revenue"), 34200000)
        self.assertEqual(r.changes, [])
        self.assertEqual(r.status("demo-hotels", AUGUST), "not due")
        self.assertIn("demo-hotels/2026-09-30_accounts.csv", r.notes["after"])

    def test_due_on_the_day_is_not_late(self):
        self.assertEqual(self.report(as_of="2026-09-20").status("demo-hotels", AUGUST), "not due")
        self.assertEqual(self.report(as_of="2026-09-21").status("demo-hotels", AUGUST), "missing")
        self.settings("demo-hotels", due_days=30)
        self.assertEqual(self.report().status("demo-hotels", AUGUST), "sent")

    def test_an_account_dropped_from_a_corrected_file_is_listed(self):
        self.edit(self.data / "demo-hvac/2026-09-25_august-corrected.csv", "1010,Reserve account,08/31/2026,\"150,000.00\"\n", "")
        r = self.report()
        self.assertIn(("1010", 15000000, None), [(c["account"], c["was"], c["now"]) for c in r.changes])
        self.assertIsNone(r.number("demo-hvac", AUGUST, "cash"))
        self.assertIn("account not there", self.printed())

    def test_a_company_bought_later_joins_from_its_first_month(self):
        self.settings("demo-software", first_month=SEPTEMBER)
        r = self.report()
        self.assertEqual(r.status("demo-software", AUGUST), "not owned")
        self.assertEqual(r.total("USD", JULY, "headcount")[0], (58 + 41 + 112) * 100)
        self.assertEqual(r.total("USD", SEPTEMBER, "headcount")[0], (57 + 43 + 36 + 115) * 100)
        self.assertIn("from before 2026-09 not used", self.printed())

    def test_a_company_that_sent_nothing_is_missing_not_zero(self):
        shutil.rmtree(self.data / "demo-foods")
        r = self.report()
        self.assertEqual(r.status("demo-foods", JULY), "missing")
        self.assertIsNone(r.total("USD", JULY, "revenue")[0])

    def test_a_month_closed_before_the_calendar_month_ends_is_shown(self):
        text = (self.data / "demo-parts/2026-10-09_trial-balance.csv").read_text(encoding="utf-8")
        (self.data / "demo-parts/2026-11-25_trial-balance.csv").write_text(text.replace("2026-09-25", "2026-11-25"), encoding="utf-8")
        r = self.report()
        self.assertEqual(r.months[-1], "2026-11")
        self.assertEqual(r.status("demo-parts", "2026-11"), "sent")

    def test_files_that_were_not_read_are_named(self):
        (self.data / "demo-hvac/october.xlsx").write_bytes(b"x")
        (self.data / "loose.csv").write_text("x", encoding="utf-8")
        self.edit(self.data / "demo-foods/2026-08-12_period-7.csv", "Bank balance,01-Aug-2026,402150", "Bank balance,01-Aug-2026,")
        text = self.printed()
        self.assertIn("demo-hvac/october.xlsx: not a CSV", text)
        self.assertIn("loose.csv: not a CSV", text)
        self.assertIn("line 16: 1010 Bank balance: no amount", text)

    def test_text_in_a_file_cannot_control_the_terminal(self):
        self.edit(self.data / "demo-foods/2026-11-11_period-10.csv", "Overflow cold storage", "Storage\x1b[2J\u202e")
        text = self.printed() + self.printed("--trace", "demo-foods", OCTOBER)
        self.assertIn("Storage?[2J?", text)
        self.assertNotIn("\x1b", text)

    def test_line_numbers_survive_quoted_line_breaks(self):
        self.edit(self.data / "demo-hvac/2026-11-12_october.csv", "4100,Installation", '"old\nnote",x,10/31/2026,\n4100,Installation')
        lines = {row["account"]: row["line"] for row in self.report().rows["demo-hvac", OCTOBER]}
        self.assertEqual((lines["4000"], lines["4100"]), (2, 5))

    def test_unclear_files_are_refused(self):
        july = self.data / "demo-hvac/2026-08-14_july.csv"
        original = july.read_text(encoding="utf-8")
        for old, new, message in [
                ("288,400.00", "$288,400.00", "line 3: .* is not an amount"),
                ("288,400.00", "288,40.00", "line 3: .* is not an amount"),
                ("07/31/2026", "31/07/2026", "line 2: .* is not a date"),
                ("07/31/2026", "07/30/2026", "not the last day"),
                ("07/31/2026", "08/31/2026", "after the file arrived"),
                ("4000,Service revenue", ",Service revenue", "no account"),
                ("Amount\n", "Amount,Currency\n", "unexpected column"),
                ("Amount\n", "Total\n", "missing column"),
                ("Amount\n", "Amount,Amount\n", "repeated column"),
                ("4100,Installation revenue", "4000,Service revenue", "appears twice"),
                ('"288,400.00"', "288,400.00", "more values than columns"),
                ('"288,400.00"', '"288,400.00', "line 3: ")]:
            with self.subTest(new=new):
                july.write_text(original.replace(old, new, 1), encoding="utf-8")
                self.refuses(message)
        july.write_bytes(original.encode("utf-16"))
        self.refuses("not UTF-8")
        july.write_text("", encoding="utf-8")
        self.refuses("no rows")

    def test_two_files_for_one_month_on_one_day_are_refused(self):
        folder = self.data / "demo-hvac"
        shutil.copy(folder / "2026-08-14_july.csv", folder / "2026-08-14_july-v2.csv")
        self.refuses("sent 2026-07 twice")

    def test_a_day_before_the_first_month_is_refused(self):
        with self.assertRaisesRegex(DataError, "No company has a month"):
            self.report(as_of="2026-07-30")

    def test_names_and_settings_are_checked(self):
        (self.data / "demo-hvac/july.csv").write_text("x", encoding="utf-8")
        self.refuses("the day it arrived")
        (self.data / "demo-hvac/july.csv").unlink()
        (self.data / "new-company").mkdir()
        self.refuses("not in companies.json")
        (self.data / "new-company").rmdir()
        for change in ({"units": 100}, {"currency": "usd"}, {"decimal": ""}, {"month_end": "maybe"}, {"due_days": True},
                       {"columns": {"account": "A", "amount": "B"}}, {"date_format": "%d/%m"}, {"extra": 1}):
            with self.subTest(change=change):
                shutil.copy(run.DEMO_MAPPING / "companies.json", self.mapping)
                self.settings("demo-hvac", **change)
                self.refuses("not valid|unknown setting")

    def test_the_mapping_is_checked(self):
        path = self.mapping / "accounts.csv"
        original = path.read_text(encoding="utf-8")
        for old, new, message in [
                ("Service revenue,revenue,no", "Service revenue,sales,no", "line 2: .*goes_to"),
                ("Service revenue,revenue,no", "Service revenue,revenue,", "line 2: .*flip"),
                ("left_out,no,,,Below EBITDA", "left_out,no,,,", "line 14: .*reason"),
                ("4100,Installation revenue", "4000,Service revenue", "line 3: UNIQUE"),
                ("demo-hvac,4000", "demo-hvca,4000", "not in companies.json"),
                ("account_name,goes_to", "name,goes_to", "exactly these columns")]:
            with self.subTest(new=new):
                path.write_text(original.replace(old, new, 1), encoding="utf-8")
                self.refuses(message)

    def test_the_users_files_are_never_changed(self):
        read = lambda: {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in Path(self.tmp.name).rglob("*") if p.is_file()}
        before = read()
        self.printed()
        self.printed("--trace", "demo-hvac", AUGUST)
        self.assertEqual(read(), before)


class SmallPartsTest(unittest.TestCase):
    def test_ignored_columns_that_hold_another_currency(self):
        named = ("Currency", "CURRENCYCODE", "currencycode", "CurrencyCode", "TRXCURRENCY", "TxnCurrency", "Currencies",
                 "BASECURR", "Basecurr", "basecur", "CURCODE", "Curr.", "cur", "Txn_Cur", "TxnCurAmt", "DocCcy", "CCYCODE")
        for column in named:
            for values in ({"EUR"}, {"EUR", "USD"}, {"eur", ""}, {"euros"}, {"ALL"}, {"\u20ac"}, {"\u20b9"}, {"\u0435\u0432\u0440\u043e"}, {"9.50", "EUR"}):
                with self.subTest(column=column, values=values), self.assertRaisesRegex(ValueError, "looks like a currency"):
                    check_ignored(column, values, "USD")
            for values in ({"USD"}, {"usd", ""}, {"$", "USD"}, {""}, set(), {"10.50", "-"}, {"1,200", "n/a"}, {"-"}):
                with self.subTest(column=column, values=values):
                    check_ignored(column, values, "USD")
        for values in ({"EUR"}, {"EUR", "USD"}, {"EUR", ""}, {"ALL", "USD"}, {"TRY"}, {"\u20ac"}, {"\u20b9"}):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, "looks like a currency"):
                check_ignored("Type", values, "USD")
        for column in ("Branch", "Dept", "Current YTD", "CURRENT YEAR", "Currently open", "Accuracy"):
            for values in ({"ALL"}, {"OPS", "FIN"}, {"ADM", "ALL"}, {"EUR", "OPS"}, {"USD"}, {"10.50", "-", "n/a"}, {""}):
                with self.subTest(column=column, values=values):
                    check_ignored(column, values, "USD")
        check_ignored("Currency", {"\u00a3", "GBP"}, "GBP")
        for values in ({"$"}, {"\u00a5"}):
            with self.assertRaises(ValueError):
                check_ignored("Currency", values, "GBP")

    def test_amounts(self):
        good = {"0": 0, "12": 1200, "12.5": 1250, "1,234.56": 123456, "(1,234.50)": -123450, "-7": -700, "7.25-": -725}
        for text, value in good.items():
            self.assertEqual(parse_amount(text), value)
        self.assertEqual(parse_amount("1.234,56", ","), 123456)
        for text in ("", "1.234", "1,23", "12,34.00", "(5", "5)", "-5-", "(-5)", "1e3", "\u0661", "n/a", "99999999999"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_amount(text)
        with self.assertRaises(ValueError):
            parse_amount("1,234", ",")

    def test_months(self):
        weeks = {"date_format": "%Y-%m-%d", "month_end": "nearest"}
        for text, month in {"2026-08-01": JULY, "2026-08-29": AUGUST, "2026-10-03": SEPTEMBER, "2027-01-02": "2026-12",
                            "2026-07-25": JULY}.items():
            self.assertEqual(parse_month(text, weeks), (month, text))
        with self.assertRaises(ValueError):
            parse_month("2026-08-15", weeks)
        self.assertEqual(parse_month("Feb 2028", {"date_format": "%b %Y", "month_end": "calendar"}), ("2028-02", "2028-02-29"))

    def test_bad_rates_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rates.csv"
            for row in ("2026-07,GBP,0,1.3", "2026-07,GBP,1.3,", "2026-07,USD,1,1", "July,GBP,1.3,1.3",
                        "2026-07,GBP,1.3,1.3\n2026-07,GBP,1.4,1.4"):
                path.write_text(f"month,currency,average_rate,month_end_rate\n{row}\n", encoding="utf-8")
                with self.subTest(row=row), self.assertRaises(DataError):
                    run.read_rates(path, "USD")

    def test_trace_shows_the_row_and_refuses_an_unknown_month(self):
        report = run.Report(run.DEMO_DATA, run.DEMO_MAPPING, run.DEMO_DAY)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            run.print_trace(report, "demo-hotels", SEPTEMBER)
        self.assertRegex(out.getvalue(), r"6 +GBP 000 +C200 Kitchen and bar costs +\(77\.4\) +-77,400\.00")
        with contextlib.redirect_stdout(out):
            run.print_trace(report, "demo-parts", SEPTEMBER)
            run.print_trace(report, "demo-foods", OCTOBER)
        self.assertIn("MISSING: 10020 Savings account has no amount in this file", out.getvalue())
        self.assertEqual(out.getvalue().count("INCOMPLETE: an account is not mapped"), 6)
        for company, month in (("demo-parts", OCTOBER), ("nobody", JULY)):
            with self.assertRaises(DataError):
                run.print_trace(report, company, month)


if __name__ == "__main__":
    unittest.main()
