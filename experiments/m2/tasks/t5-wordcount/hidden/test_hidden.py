"""Hidden acceptance tests for T5' (t5-wordcount). Copied in only when scoring."""

import unittest

from textstats.stats import longest_word, sentence_count, words_per_sentence


class Unicode(unittest.TestCase):
    def test_accented_words(self):
        # Zürich, is, naïve, São, Paulo, is, big -> 7 words, 2 sentences
        self.assertEqual(words_per_sentence("Zürich is naïve. São Paulo is big."), 3.5)

    def test_longest_accented_word(self):
        self.assertEqual(longest_word("Ångström units."), "Ångström")

    def test_greek(self):
        self.assertEqual(words_per_sentence("Καλημέρα κόσμε. Γεια."), 1.5)


class Words(unittest.TestCase):
    def test_digits_are_not_words(self):
        self.assertEqual(words_per_sentence("In 2026 we had 3 sprints."), 4.0)

    def test_curly_apostrophes(self):
        self.assertEqual(words_per_sentence("It’s fine. Don’t worry."), 2.0)

    def test_rounding(self):
        self.assertEqual(words_per_sentence("One two. Three. Four five six seven."), 2.33)

    def test_first_of_equally_long(self):
        self.assertEqual(longest_word("abc-def ghi jklmnop"), "abc-def")

    def test_essay(self):
        with open("data/essays/2026-11.txt", encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(sentence_count(text), 5)
        self.assertEqual(words_per_sentence(text), 9.2)
        self.assertEqual(longest_word(text), "state-of-the-art")


if __name__ == "__main__":
    unittest.main()
