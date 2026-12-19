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
from load import DataError, parse_amount, parse_month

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
        self.assertEqual(self.report.total("USD", AUGUST, "gross_margin")[1], {"r"})
        self.assertEqual(self.report.total("USD", AUGUST, "revenue")[1], set())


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
        out = io.StringIO()
        argv = ["run.py", "--data", str(self.data), "--mapping", str(self.mapping), "--as-of", run.DEMO_DAY, *args]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out):
            run.main()
        return out.getvalue()

    def refuses(self, message):
        with self.assertRaisesRegex(DataError, message):
            self.report()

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
        self.assertIn("from before 2026-09 left out", self.printed())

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
        for company, month in (("demo-parts", OCTOBER), ("nobody", JULY)):
            with self.assertRaises(DataError):
                run.print_trace(report, company, month)


if __name__ == "__main__":
    unittest.main()
