import unittest

from textstats.stats import longest_word, words_per_sentence


class WordsPerSentence(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(words_per_sentence("The cat sat. The dog, too, sat down."), 4.0)

    def test_apostrophes_and_hyphens(self):
        self.assertEqual(words_per_sentence("It's a state-of-the-art tool. Don’t panic."), 3.0)

    def test_no_sentences(self):
        self.assertEqual(words_per_sentence(""), 0.0)


class LongestWord(unittest.TestCase):
    def test_hyphenated(self):
        self.assertEqual(longest_word("A tiny state-of-the-art lab."), "state-of-the-art")

    def test_empty(self):
        self.assertEqual(longest_word(""), "")


if __name__ == "__main__":
    unittest.main()
