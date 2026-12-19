# Suggest a change

Corrections are welcome, above all from people who close the books or run monthly reporting.

## What we need

Open an issue with:

1. The sentence, table row or file that is wrong
2. What it should say, and why
3. For a bug: a small made-up file that shows it

**Never post real company accounts, names, bank balances or exports in an issue.**

## Changing the code

1. Keep it free of dependencies: Python 3.10+ standard library and SQLite.
2. It must never guess. If something is unclear, stop or show the number as incomplete.
3. It must never change a company's files. A test checks this.
4. If you change the demo data, edit `example/make_data.py`, make the files in a new folder, replace `example/data/` with them, and update the numbers in the README.
   If the printed report changes on purpose, save it again: `python3 example/run.py --rates example/rates.csv --to USD > example/expected_output.txt`. Read the difference first.
5. Run the tests before you open a pull request:

```bash
python3 -m unittest discover -s example
```
