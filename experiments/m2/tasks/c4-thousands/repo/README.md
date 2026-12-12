# ledger

Monthly totals from the bank's CSV export.

- `parse_amount(text)` in `ledger/amounts.py` returns an amount in cents. Amounts look like `12.50`, `-3.00` or `1,234.50`: two decimals, an optional minus sign, and commas as thousands separators.
- `monthly_totals(path)` in `ledger/report.py` reads an export (CSV with a header row: `date,description,amount`, dates as `YYYY-MM-DD`) and returns a dict from month (`"YYYY-MM"`) to the total of that month's amounts in cents.
- `largest_expense(path)` in `ledger/report.py` returns the description of the most negative amount in the export, or `None` if nothing is negative.

Run the tests with `python3 -m unittest discover -s tests`. Standard library only.
