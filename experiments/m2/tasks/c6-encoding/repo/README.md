# contacts

Imports the CRM's contact export (`data/contacts.csv`).

- `normalize_email(text)` in `contacts/email.py` returns the address trimmed and lowercased.
- `load_contacts(path)` in `contacts/load.py` reads an export (CSV with a header row: `name,email,city`) and returns a list of `Contact(name, email, city)`, in file order, with emails normalized. Names and cities are kept exactly as written.
- `by_city(contacts)` in `contacts/load.py` returns a dict from city to the names of the contacts there, sorted.

`Contact` is defined in `contacts/models.py`.

Run the tests with `python3 -m unittest discover -s tests`. Standard library only.
