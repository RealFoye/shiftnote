import unittest

from textstats.stats import sentence_count


class SentenceCount(unittest.TestCase):
    def test_abbreviation(self):
        self.assertEqual(sentence_count("Dr. Smith arrived. He sat down."), 2)

    def test_question_and_exclamation(self):
        self.assertEqual(sentence_count("Is it? Yes! It is."), 3)

    def test_e_g(self):
        self.assertEqual(sentence_count("We use e.g. unit tests. Fine."), 2)

    def test_empty(self):
        self.assertEqual(sentence_count(""), 0)


if __name__ == "__main__":
    unittest.main()
