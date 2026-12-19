"""Read the settings, the mapping and every company's files into an in-memory SQLite database.

Anything unclear stops the program with the file and line. Nothing is guessed, changed or saved.
"""
import csv
import io
import json
import re
import sqlite3
import unicodedata
from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path

SETTINGS = {"name", "currency", "units", "amounts", "columns", "ignore_columns", "delimiter", "skip_lines",
            "date_format", "decimal", "month_end", "first_month", "last_month", "due_days", "tie_within"}
COLUMN_SETS = [{"account", "date", "amount"}, {"account", "date", "debit", "credit"}, {"account", "months_across"}]
MAPPING_COLUMNS = ["company_id", "account", "account_name", "goes_to", "flip", "first_month", "last_month", "reason"]
# Used only to notice a currency column that somebody chose to ignore.
CURRENCIES = set("""
    AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF
    CLP CNH CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL
    HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL
    MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON
    RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX
    USD UYU UZS VES VND VUV WST XAF XCD XOF XPF YER ZAR ZMW ZWG""".split())
SIGNS = {"\u20ac": "EUR", "\u00a3": "GBP", "\u00a5": "JPY"}


class DataError(Exception):
    """A problem in the files that the user can fix."""


def safe(text):
    """Make text from a file safe to print: no control characters that could change the terminal."""
    return "".join(c if c.isprintable() else "?" for c in str(text))


def is_month(text):
    return bool(re.fullmatch(r"(19|20)[0-9]{2}-(0[1-9]|1[0-2])", text))


def last_day(month):
    year, number = int(month[:4]), int(month[5:])
    return date(year, number, monthrange(year, number)[1])


def parse_amount(text, decimal="."):
    """Turn '1,234.50', '(1,234.50)', '-1234.5' or '1234.50-' into hundredths. Refuse anything unclear."""
    thousands = "," if decimal == "." else "."
    match = re.fullmatch(rf"(\(|-)?([0-9]{{1,3}}(?:{re.escape(thousands)}[0-9]{{3}})+|[0-9]+)"
                         rf"(?:{re.escape(decimal)}([0-9]{{1,2}}))?(\)|-)?", text)
    if not match or (match[1] or "", match[4] or "") not in {("", ""), ("-", ""), ("", "-"), ("(", ")")}:
        raise ValueError(f"{text!r} is not an amount like {f'1234{decimal}50'}, {f'1{thousands}234{decimal}50'} "
                         f"or {f'(1{thousands}234{decimal}50)'}")
    whole = int(match[2].replace(thousands, ""))
    if whole >= 10**10:
        raise ValueError(f"{text!r} is too large")
    value = whole * 100 + int((match[3] or "0").ljust(2, "0"))
    return -value if match[1] or match[4] else value


def parse_month(text, settings):
    """Return (month, last day of the period). The date has to fit the company's own calendar."""
    try:
        day = datetime.strptime(text, settings["date_format"]).date()
    except ValueError:
        raise ValueError(f"{text!r} is not a date in the format {settings['date_format']}") from None
    if not 1900 < day.year < 2100:
        raise ValueError(f"{text!r} has an unlikely year")
    if "%d" not in settings["date_format"]:
        day = last_day(f"{day:%Y-%m}")
    if settings["month_end"] == "calendar":
        if day != last_day(f"{day:%Y-%m}"):
            raise ValueError(f"{text!r} is not the last day of a month, but month_end is 'calendar'")
        return f"{day:%Y-%m}", day.isoformat()
    ends = [last_day(f"{near:%Y-%m}") for near in (day, day.replace(day=1) - timedelta(days=1))]
    nearest = min(ends, key=lambda end: abs((end - day).days))
    if abs((nearest - day).days) > 10:
        raise ValueError(f"{text!r} is more than 10 days from the end of any month")
    return f"{nearest:%Y-%m}", day.isoformat()


def read_text(path):
    try:
        return path.read_bytes().decode("utf-8-sig")
    except FileNotFoundError:
        raise DataError(f"Missing file: {safe(path)}") from None
    except OSError as error:
        raise DataError(f"Cannot read {safe(path)}: {error.strerror}") from None
    except UnicodeDecodeError:
        raise DataError(f"{safe(path)} is not UTF-8. Save it again as 'CSV UTF-8'.") from None


def read_csv(path, delimiter=",", skip_lines=0):
    """Return the header and a list of (line number, {column: text}). Check the shape of every row."""
    lines = list(io.StringIO(read_text(path), newline=""))[skip_lines:]
    reader = csv.reader(lines, delimiter=delimiter, strict=True)
    header, rows, start = None, [], skip_lines + 1
    try:
        for fields in reader:
            fields = [field.strip() for field in fields]
            if header is None:
                header = fields
                if "" in header or len(set(header)) < len(header):
                    raise DataError(f"{safe(path)} line {start}: the header has a blank or repeated column")
            elif any(fields):
                if len(fields) > len(header):
                    raise DataError(f"{safe(path)} line {start}: more values than columns")
                rows.append((start, dict(zip(header, fields + [""] * (len(header) - len(fields))))))
            start = skip_lines + reader.line_num + 1
    except csv.Error as error:
        raise DataError(f"{safe(path)} line {start}: {error}") from None
    if not rows:
        raise DataError(f"{safe(path)} has no rows")
    return header, rows


def read_settings(path):
    def no_repeats(pairs):
        if len(dict(pairs)) < len(pairs):
            raise DataError(f"{safe(path)} has the same name twice in: {safe(', '.join(key for key, _ in pairs))}")
        return dict(pairs)
    try:
        companies = json.loads(read_text(path), object_pairs_hook=no_repeats)
    except json.JSONDecodeError as error:
        raise DataError(f"{safe(path)}: {error}") from None
    if not isinstance(companies, dict) or not companies:
        raise DataError(f"{safe(path)} lists no companies")
    for company, s in companies.items():
        where = f"{safe(path)}, {safe(company)}"
        if not isinstance(s, dict) or set(s) != SETTINGS:
            wrong = ", ".join(sorted(SETTINGS ^ set(s))) if isinstance(s, dict) else "everything"
            raise DataError(f"{where}: missing or unknown setting: {safe(wrong)}")
        for key, good in check_settings(s).items():
            if not good:
                raise DataError(f"{where}: {key} is not valid: {safe(s[key])!r}")
        if s["amounts"] == "year_to_date":
            raise DataError(f"{where}: the amounts are year to date. This report needs the amounts for one month only, "
                            "and it does not work them out. Ask the company for a monthly export")
    return companies


def check_settings(s):
    def whole(key, most):
        return type(s[key]) is int and 0 <= s[key] <= most
    text = {key: s[key] if isinstance(s[key], str) else "" for key in SETTINGS}
    columns = s["columns"] if isinstance(s["columns"], dict) else {}
    names = [value for key, value in columns.items() if key != "months_across"]
    return {
        "name": text["name"].strip(),
        "currency": re.fullmatch("[A-Z]{3}", text["currency"]),
        "units": whole("units", 1000000) and s["units"] in (1, 1000, 1000000),
        "amounts": text["amounts"] in ("month", "year_to_date"),
        "columns": set(columns) - {"account_name"} in COLUMN_SETS and columns.get("months_across", True) is True
                   and all(isinstance(name, str) for name in names) and len(set(names)) == len(names),
        "ignore_columns": isinstance(s["ignore_columns"], list)
                          and not any(name in s["ignore_columns"] for name in names),
        "delimiter": text["delimiter"] in (",", ";", "\t", "|") and text["delimiter"],
        "skip_lines": whole("skip_lines", 1000),
        "date_format": re.search("%[Yy]", text["date_format"]) and re.search("%[mbB]", text["date_format"]),
        "decimal": text["decimal"] in (".", ",") and text["decimal"],
        "month_end": text["month_end"] in ("calendar", "nearest"),
        "first_month": is_month(text["first_month"]),
        "last_month": s["last_month"] == ""
                      or is_month(text["last_month"]) and text["last_month"] >= text["first_month"],
        "due_days": whole("due_days", 365),
        "tie_within": whole("tie_within", 10**9),
    }


def read_mapping(db, path, companies):
    header, rows = read_csv(path)
    if header != MAPPING_COLUMNS:
        raise DataError(f"{safe(path)} needs exactly these columns: {', '.join(MAPPING_COLUMNS)}")
    for line, row in rows:
        where = f"{safe(path)} line {line}"
        if row["company_id"] not in companies:
            raise DataError(f"{where}: {safe(row['company_id'])!r} is not in companies.json")
        for column in ("first_month", "last_month"):
            if row[column] and not is_month(row[column]):
                raise DataError(f"{where}: {column} must look like 2026-07")
        try:
            db.execute("INSERT INTO mapping VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [row[c] for c in MAPPING_COLUMNS])
        except sqlite3.IntegrityError as error:
            raise DataError(f"{where}: {safe(error)}") from None


def is_currency(value):
    return value in CURRENCIES or len(value) == 1 and unicodedata.category(value) == "Sc"  # a sign, such as $


def check_ignored(column, values, currency):
    """Stop if an ignored column says that amounts are in another currency than the company's.

    The values decide, whatever the column is called. A column named like a currency has to say the company's currency.
    The one exception is a column that only says ALL, as in "all branches", unless it is named like a currency.
    """
    found = {value.upper() for value in values if value}
    if any(re.search("[0-9]", value) for value in found):
        found = {value for value in found if is_currency(value)}  # a column of amounts, so a note such as n/a means nothing
    found = {value for value in found if not re.fullmatch("[-. ]+", value)}
    if currency.endswith("D") or currency in ("ARS", "CLP", "COP", "MXN"):
        found = {currency if value == "$" else value for value in found}
    found = {currency if SIGNS.get(value) == currency else value for value in found}
    words = re.sub("([a-z])([A-Z])", r"\1 \2", column).lower()
    named = bool(re.search("currenc|ccy|curr?(code|(?![a-z]))", words))
    if found <= {currency} or not named and (found == {"ALL"} or not all(map(is_currency, found))):
        return
    raise ValueError(f"the ignored column {column!r} looks like a currency, with {', '.join(sorted(found)[:5])}. "
                     f"This company is set to {currency}, and different currencies cannot be added together. "
                     "If it is not a currency, take the column out of the file")


def find_amounts(row, columns, month_columns, decimal):
    """Return the amounts in one row as (date text, amount text, column name, hundredths)."""
    if "months_across" in columns:
        return [(c, row[c], c, parse_amount(row[c], decimal)) for c in month_columns if row[c]]
    when = row[columns["date"]]
    if "amount" in columns:
        raw = row[columns["amount"]]
        return [(when, raw, columns["amount"], parse_amount(raw, decimal))] if raw else []
    debit, credit = row[columns["debit"]], row[columns["credit"]]
    if not debit and not credit:
        return []
    value = parse_amount(debit or "0", decimal) - parse_amount(credit or "0", decimal)
    return [(when, f"{debit or 0} less {credit or 0}", f"{columns['debit']} less {columns['credit']}", value)]


def read_company_file(db, path, shown, company, s, received, notes):
    """Read one file. Every column must be used or listed in ignore_columns."""
    columns = s["columns"]
    header, rows = read_csv(path, s["delimiter"], s["skip_lines"])
    named = [value for key, value in columns.items() if key != "months_across"]
    missing = [c for c in named if c not in header]
    if missing:
        raise DataError(f"{shown} line {s['skip_lines'] + 1}: missing column(s): {safe(', '.join(missing))}")
    others = [c for c in header if c not in named and c not in s["ignore_columns"]]
    if others and "months_across" not in columns:
        raise DataError(f"{shown}: unexpected column(s): {safe(', '.join(others))}. "
                        "Use them, or list them in ignore_columns")
    for column in s["ignore_columns"]:
        values = {row[column] for _, row in rows if column in row}
        try:
            check_ignored(column, values, s["currency"])
        except ValueError as error:
            raise DataError(f"{shown}: {safe(error)}") from None
        if column in header:
            notes["ignored"].setdefault((company, column), set()).update(values)
    file_id = db.execute("INSERT INTO files (company_id, path, received) VALUES (?, ?, ?)",
                         (company, shown, received)).lastrowid
    ends, blank = {}, set()
    if "months_across" in columns:
        try:
            blank = {parse_month(column, s) for column in others}
        except ValueError as error:
            raise DataError(f"{shown} line {s['skip_lines'] + 1}: {safe(error)}. "
                            "If this column is not a month, list it in ignore_columns") from None
    for line, row in rows:
        try:
            found = find_amounts(row, columns, others, s["decimal"])
            account, name = row[columns["account"]], row.get(columns.get("account_name"), "")
            if not found:
                notes["blank"].append(f"{shown} line {line}: {safe(f'{account} {name}'.strip())}")
                if "date" in columns and row[columns["date"]] and account:
                    blank.add(parse_month(row[columns["date"]], s))
            for date_text, raw, column, value in found:
                if not account:
                    raise ValueError("there is an amount but no account")
                month, end = parse_month(date_text, s)
                if end > received:
                    raise ValueError(f"the period ends {end}, after the file arrived on {received}")
                if ends.setdefault(month, end) != end:
                    raise ValueError(f"two periods ({ends[month]} and {end}) both fall in {month}")
                if month < s["first_month"] or s["last_month"] and month > s["last_month"]:
                    notes["not_owned"][company] = notes["not_owned"].get(company, 0) + 1
                    continue
                try:
                    db.execute("INSERT INTO amounts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               (file_id, month, end, line, column, account, name, raw, value))
                except sqlite3.IntegrityError:
                    raise ValueError(f"account {account!r} appears twice for {month}") from None
        except ValueError as error:
            raise DataError(f"{shown} line {line}: {safe(error)}") from None
    db.executemany("INSERT INTO blank_months VALUES (?, ?)",
                   [(file_id, month) for month in {month for month, _ in blank} - set(ends)])


def received_date(path, shown):
    """The day a file arrived is the start of its name: 2026-08-14_july.csv"""
    match = re.match(r"([0-9]{4}-[0-9]{2}-[0-9]{2})_", path.name)
    try:
        return date.fromisoformat(match[1]).isoformat()
    except (TypeError, ValueError):
        raise DataError(f"{shown}: start the file name with the day it arrived, like 2026-08-14_july.csv") from None


def read_folders(db, data, companies, as_of, notes):
    for folder in sorted(data.iterdir()):
        if folder.name.startswith("."):
            continue
        if not folder.is_dir():
            notes["skipped"].append(safe(folder.name))
            continue
        if folder.name not in companies:
            raise DataError(f"Folder {safe(folder.name)!r} is not in companies.json")
        for path in sorted(folder.iterdir()):
            shown = safe(f"{folder.name}/{path.name}")
            if path.name.startswith("."):
                continue
            if not path.is_file() or path.suffix.lower() != ".csv":
                notes["skipped"].append(shown)
                continue
            received = received_date(path, shown)
            if received > as_of:
                notes["after"].append(shown)
                continue
            read_company_file(db, path, shown, folder.name, companies[folder.name], received, notes)
    clash = db.execute("""SELECT company_id, month, received FROM versions
                          GROUP BY 1, 2, 3 HAVING COUNT(*) > 1""").fetchone()
    if clash:
        raise DataError(f"{safe(clash['company_id'])} sent {clash['month']} twice on {clash['received']}. "
                        "Keep only the file that counts")


def load(data, mapping, as_of):
    """Return (database, settings, notes about what was not used)."""
    data, mapping = Path(data), Path(mapping)
    if not data.is_dir():
        raise DataError(f"Not a folder: {safe(data)}")
    companies = read_settings(mapping / "companies.json")
    notes = {"blank": [], "not_owned": {}, "ignored": {}, "skipped": [], "after": []}
    db = sqlite3.connect(":memory:")
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript((Path(__file__).parent / "schema.sql").read_text(encoding="utf-8"))
        db.executemany("INSERT INTO companies VALUES (?, ?)", [(c, s["units"]) for c, s in companies.items()])
        read_mapping(db, mapping / "accounts.csv", companies)
        read_folders(db, data, companies, as_of, notes)
    except Exception:
        db.close()
        raise
    return db, companies, notes
