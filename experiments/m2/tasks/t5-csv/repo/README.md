# csvreport

Reads the ticket export from our helpdesk (`data/tickets.csv`) and summarizes it.

- `load_tickets(path)` in `csvreport/loader.py` returns the tickets as a list of dicts, one per ticket, keyed by the header row. Values are strings, exactly as written in the export once the CSV quoting is undone. Line breaks inside a field come back as `"\n"`.
- `summarize(tickets)` in `csvreport/summary.py` takes that list and returns a dict:
  - `total`: the number of tickets
  - `by_status`: a dict from status to the number of tickets with that status
  - `urgent_open`: the ids of tickets whose status is `open` and whose priority is 4 or more, as ints, in ascending order

The export is CSV with CRLF line endings. Fields that contain commas, quotes or line breaks are quoted, and the notes column often spans several lines.

Run the tests with `python3 -m unittest discover -s tests`. Standard library only.
