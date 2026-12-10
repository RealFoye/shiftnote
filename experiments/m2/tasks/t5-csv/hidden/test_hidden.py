"""Hidden acceptance tests for T5. Copied in only when scoring."""

import tempfile
import unittest
from pathlib import Path

from csvreport.loader import load_tickets
from csvreport.summary import summarize

DATA = Path(__file__).resolve().parent.parent / "data" / "tickets.csv"


def load_text(text):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "export.csv"
        path.write_bytes(text.encode("utf-8"))
        return load_tickets(path)


class Export(unittest.TestCase):
    def test_summary(self):
        s = summarize(load_tickets(DATA))
        self.assertEqual(s["total"], 12)
        self.assertEqual(s["by_status"], {"open": 7, "closed": 3, "pending": 2})
        self.assertEqual(s["urgent_open"], [1, 6, 8, 10])

    def test_fields(self):
        t = {x["id"]: x for x in load_tickets(DATA)}
        self.assertEqual(t["3"]["title"], "Export to PDF, then Excel, fails")
        self.assertEqual(t["7"]["title"], 'Button says "Sumbit"')
        self.assertEqual(t["9"]["notes"], "Only .heic files.\n\nWorks for .png and .jpg.")
        self.assertEqual(t["12"]["notes"], '"Every notification shows up twice," says the customer.')
        self.assertEqual(t["2"]["notes"], "")


class EdgeCases(unittest.TestCase):
    def test_empty_quoted_and_unquoted(self):
        rows = load_text('a,b,c\r\n"",,x\r\n')
        self.assertEqual(rows, [{"a": "", "b": "", "c": "x"}])

    def test_doubled_quotes_and_commas(self):
        rows = load_text('a,b\r\n"say ""hi"", then go","x,y,z"\r\n')
        self.assertEqual(rows, [{"a": 'say "hi", then go', "b": "x,y,z"}])

    def test_field_that_is_only_a_line_break(self):
        rows = load_text('a,b\r\n"\r\n",2\r\n')
        self.assertEqual(rows, [{"a": "\n", "b": "2"}])

    def test_no_final_line_break(self):
        rows = load_text("a,b\r\n1,2\r\n3,4")
        self.assertEqual(rows, [{"a": "1", "b": "2"}, {"a": "3", "b": "4"}])

    def test_unicode(self):
        rows = load_text('a,b\r\nCafé,"中文, 测试"\r\n')
        self.assertEqual(rows, [{"a": "Café", "b": "中文, 测试"}])

    def test_spaces_are_kept(self):
        rows = load_text("a,b\r\n  padded  ,x\r\n")
        self.assertEqual(rows[0]["a"], "  padded  ")

    def test_line_inside_quotes_that_looks_like_a_header(self):
        rows = load_text('id,notes\r\n1,"first\r\nid,notes\r\nlast"\r\n2,ok\r\n')
        self.assertEqual(rows, [{"id": "1", "notes": "first\nid,notes\nlast"}, {"id": "2", "notes": "ok"}])

    def test_header_only(self):
        self.assertEqual(load_text("a,b,c\r\n"), [])

    def test_other_column_order(self):
        rows = load_text("status,id\r\nopen,9\r\n")
        self.assertEqual(rows, [{"status": "open", "id": "9"}])


if __name__ == "__main__":
    unittest.main()
