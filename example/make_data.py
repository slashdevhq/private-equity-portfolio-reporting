"""Make the demo files: python3 example/make_data.py new_folder

Every company and number is made up. The problems the report should find are marked PLANTED.
It only writes to a folder that is new or empty.
"""
import csv
import sys
from calendar import monthrange
from pathlib import Path

MONTHS = ["2026-07", "2026-08", "2026-09", "2026-10"]


def write(folder, name, rows, delimiter=","):
    path = Path(folder) / name
    path.parent.mkdir(exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f, delimiter=delimiter, lineterminator="\n").writerows(rows)


def month_end(month, pattern):
    year, number = month.split("-")
    return pattern.format(y=year, m=number, d=monthrange(int(year), int(number))[1])


def hvac(folder):
    """One row per account. Everything is a positive number, even refunds and costs."""
    service, install = [412300.50, 465120, 398760.25, 371905.75], [288400, 301250, 276300, 259800]
    refunds, wages = [6200.50, 5100, 4760.25, 7305.75], [214600, 228900, 209750, 198300]
    parts, office = [131900, 142300, 127400, 119650], [58200, 58200, 59100, 59100]
    fuel, ads, rent = [21450, 23890, 20975, 19840], [18000, 22500, 16000, 12000], [26300] * 4
    checking, reserve, people = [184220.15, 213904.62, 205118.40, 190377.08], [150000] * 4, [58, 59, 57, 57]

    def rows(i, more_parts=0, extra_revenue=0):
        revenue = service[i] + install[i] - refunds[i] + extra_revenue
        gross = revenue - wages[i] - parts[i] - more_parts
        lines = [(4000, "Service revenue", service[i]), (4100, "Installation revenue", install[i]),
                 (4900, "Refunds and credits", refunds[i]), (4999, "Total revenue", revenue),
                 (5000, "Technician wages", wages[i]), (5100, "Parts and equipment", parts[i] + more_parts),
                 (5999, "Gross profit", gross), (6000, "Office wages", office[i]),
                 (6100, "Vehicles and fuel", fuel[i]), (6200, "Advertising", ads[i]),
                 (6300, "Rent and insurance", rent[i]),
                 (6999, "EBITDA", gross - office[i] - fuel[i] - ads[i] - rent[i]), (7000, "Depreciation", 14200),
                 (1000, "Checking account", checking[i]), (1010, "Reserve account", reserve[i])]
        end = month_end(MONTHS[i], "{m}/{d}/{y}")
        return ([["Account No", "Account", "Period End", "Amount"]]
                + [[code, name, end, f"{value:,.2f}"] for code, name, value in lines]
                + [[9000, "Headcount", end, people[i]]])

    write(folder, "demo-hvac/2026-08-14_july.csv", rows(0))
    write(folder, "demo-hvac/2026-09-11_august.csv", rows(1))
    write(folder, "demo-hvac/2026-09-25_august-corrected.csv", rows(1, more_parts=8400))  # PLANTED: restated
    write(folder, "demo-hvac/2026-10-13_september.csv", rows(2, extra_revenue=4200))  # PLANTED: does not tie
    write(folder, "demo-hvac/2026-11-12_october.csv", rows(3))


def parts(folder):
    """Debits and credits. The month closes on the 25th. PLANTED: October never arrives."""
    trade, online, returns = [512400, 498750, 531200], [88310.40, 92105.75, 97640.20], [11200, 9840.50, 12015]
    stock, freight = [341900, 333480, 352700], [19850, 18930.25, 21440]
    wages, rent, fees = [96400, 96400, 98150], [31000] * 3, [8120.35, 7985.10, 8460.75]
    bank, savings, people = [96410.22, 121875.90, 88230.14], [240000, 240000, 225000], [41, 41, 43]
    for i, received in enumerate(["2026-08-10", "2026-09-09", "2026-10-09"]):
        sales = trade[i] + online[i] - returns[i]
        gross = sales - stock[i] - freight[i]
        lines = [(40010, "Trade sales", -trade[i]), (40020, "Online sales", -online[i]),
                 (40900, "Sales returns", returns[i]), (49999, "Net sales", -sales),
                 (50010, "Stock sold", stock[i]), (50020, "Inbound freight", freight[i]),
                 (59999, "Gross margin", -gross), (60010, "Wages", wages[i]), (60020, "Warehouse rent", rent[i]),
                 (60030, "Card and bank fees", fees[i]), (69999, "EBITDA", -(gross - wages[i] - rent[i] - fees[i])),
                 (70010, "Loan interest", 5400), (10010, "Operating account", bank[i]),
                 (10020, "Savings account", savings[i]), (90010, "Employees at month end", people[i])]
        if i == 2:
            lines = [line for line in lines if line[0] != 10020]  # PLANTED: one bank account is gone
        write(folder, f"demo-parts/{received}_trial-balance.csv",
              [["GL Code", "Description", "Branch", "Period", "Debit", "Credit"]]
              + [[code, name, "ALL", f"{MONTHS[i]}-25", f"{value:.2f}" if value >= 0 else "",
                  f"{-value:.2f}" if value < 0 else ""] for code, name, value in lines])


def software(folder):
    """Months across the top, costs negative, no account codes. Each file repeats the older months."""
    for count, received in enumerate(["2026-08-17", "2026-09-15", "2026-10-14", "2026-11-16"], start=1):
        july = 318000 if count < 3 else 304500  # PLANTED: July changes in the third file
        subscriptions, setup = [july, 326400, 331900, 340250], [24000, 18500, 31000, 22000]
        costs = {"Hosting": [38200, 39100, 39850, 41300], "Support team": [46500, 46500, 49000, 49000],
                 "Product team": [121000, 121000, 126500, 126500], "Sales and marketing": [74300, 81200, 69900, 77450],
                 "Office and admin": [29800, 28750, 30100, 29400]}
        income = [a + b for a, b in zip(subscriptions, setup)]
        table = {"Subscriptions": subscriptions, "Setup fees": setup, "Total income": income,
                 **{name: [-v for v in values] for name, values in costs.items()},
                 "EBITDA": [income[i] - sum(values[i] for values in costs.values()) for i in range(4)]}
        rows = [["Line"] + ["Jul 2026", "Aug 2026", "Sep 2026", "Oct 2026"][:count] + ["YTD"]]
        rows += [[name] + values[:count] + [sum(values[:count])] for name, values in table.items()]
        rows += [["Cash at bank"] + [1204300, 1229850, 1251400, 1287600][:count] + [""],
                 ["Team size"] + [34, 34, 36, 36][:count] + [""]]
        write(folder, f"demo-software/{received}_board-pack.csv", rows)


def foods(folder):
    """Title lines above the table. Months end on a Saturday, so some have 5 weeks."""
    grocery, service = [611200, 598400, 742900, 605300], [204500, 211750, 263800, 218400]
    costs = {(5010, "Ingredients"): [318700, 313900, 391250, 322800], (5020, "Packaging"): [44600, 43900, 54300, 45100],
             (5030, "Plant wages"): [139500, 139500, 174400, 139500], (6010, "Delivery"): [61200, 60400, 75800, 62300],
             (6020, "Office wages"): [72400, 72400, 90500, 72400], (6030, "Building costs"): [48900] * 4}
    closes = ["01-Aug-2026", "29-Aug-2026", "03-Oct-2026", "31-Oct-2026"]
    for i, received in enumerate(["2026-08-12", "2026-09-10", "2026-10-15", "2026-11-11"]):
        new_account = 38400 if i == 3 else 0  # PLANTED: an account nobody has mapped
        sales = grocery[i] + service[i]
        gross = sales - sum(v[i] for (code, _), v in costs.items() if code < 6000)
        lines = [(3010, "Grocery sales", grocery[i]), (3020, "Food service sales", service[i]),
                 (3999, "Sales total", sales)]
        lines += [(code, name, -v[i]) for (code, name), v in costs.items() if code < 6000]
        lines += [(5999, "Gross margin", gross)]
        lines += [(code, name, -v[i]) for (code, name), v in costs.items() if code > 6000]
        if new_account:
            lines += [(6450, "Overflow cold storage", -new_account)]
        ebitda = gross - sum(v[i] for (code, _), v in costs.items() if code > 6000) - new_account
        lines += [(6999, "Plant EBITDA", ebitda), (1010, "Bank balance", [402150, 377900, 431600, 398250][i]),
                  (9010, "People on payroll", [112, 112, 115, 114][i])]
        write(folder, f"demo-foods/{received}_period-{i + 7}.csv",
              [["Demo Foods"], ["Management accounts"], [f"Printed {received}"], ["Acct", "Name", "Week Ending", "Net"]]
              + [[code, name, closes[i], value] for code, name, value in lines])


def hotels(folder):
    """British pounds, in thousands. Semicolons, day first, and brackets for costs."""
    rooms, food = [486.2, 512.4, 441.8, 398.6], [171.5, 183.9, 160.2, 149.7]
    costs = {("C100", "Room costs"): [98.4, 103.1, 91.6, 84.2], ("C200", "Kitchen and bar costs"): [82.3, 87.9, 77.4, 72.8],
             ("X100", "Wages"): [188.6, 192.3, 181.7, 176.4], ("X200", "Booking site fees"): [53.5, 57.1, 47.9, 42.3],
             ("X300", "Energy and repairs"): [61.2, 58.8, 64.5, 71.9]}
    # PLANTED: August arrives late
    for i, received in enumerate(["2026-08-19", "2026-09-30", "2026-10-19", "2026-11-18"]):
        turnover = rooms[i] + food[i]
        gross = turnover - sum(v[i] for (code, _), v in costs.items() if code[0] == "C")
        add_back = 12 if i == 2 else 0  # PLANTED: their EBITDA leaves out a cost that is in their accounts
        ebitda = turnover - sum(v[i] for v in costs.values()) + add_back
        lines = [("R100", "Rooms", rooms[i]), ("R200", "Food and drink", food[i]), ("R999", "Turnover", turnover)]
        lines += [(*key, -v[i]) for key, v in costs.items() if key[0][0] == "C"]
        lines += [("C999", "Gross profit", gross)]
        lines += [(*key, -v[i]) for key, v in costs.items() if key[0][0] == "X"]
        lines += [("X999", "Adjusted EBITDA", ebitda), ("B100", "Current account", [298.4, 341.7, 322.9, 287.5][i]),
                  ("H100", "Average employees", [64.5, 66, 61.5, 58][i])]
        end = month_end(MONTHS[i], "{d}/{m}/{y}")
        write(folder, f"demo-hotels/{received}_accounts.csv", [["Code", "Nominal", "Month End", "GBP 000"]]
              + [[code, name, end, f"({-value:.1f})" if value < 0 else f"{value:.1f}"] for code, name, value in lines],
              delimiter=";")


def main(folder):
    folder = Path(folder)
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        sys.exit(f"{folder} is not empty. Give the name of a new folder.")
    folder.mkdir(parents=True, exist_ok=True)
    for company in (hvac, parts, software, foods, hotels):
        company(folder)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
