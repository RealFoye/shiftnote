# report

Renders the monthly money report that finance prints.

- `format_line(name, cents)` in `report/render.py` returns one report line: the name on the left and the amount on the right, with two decimals and commas as thousands separators.
- `render_report(title, rows)` in `report/render.py` returns the whole report for `rows`, a list of `(name, cents)` pairs: a title, one line per row, and a total line. The exact layout finance expects is in `tests/golden/report.txt`, the report for the rows in `tests/sample.py`.

Run the tests with `python3 -m unittest discover -s tests`. Standard library only.
