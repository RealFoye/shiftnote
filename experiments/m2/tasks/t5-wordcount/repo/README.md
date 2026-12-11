# textstats

Simple statistics for the essays in `data/essays/`.

| Function (in `textstats/stats.py`) | Returns |
|---|---|
| `sentence_count(text)` | the number of sentences |
| `words_per_sentence(text)` | the number of words divided by the number of sentences, rounded to 2 decimals; `0.0` when there are no sentences |
| `longest_word(text)` | the longest word (the first one, if several are equally long); `""` when there are no words |

A sentence ends at `.`, `!` or `?` followed by whitespace or the end of the text, except for a `.` right after one of the abbreviations in `ABBREVIATIONS`.

A word is a run of letters, accented and non-Latin letters included. An apostrophe (`'` or `’`) or a hyphen between two letters belongs to the word, so "don’t" and "state-of-the-art" are one word each. Digits and punctuation are not part of words.

`vendor/wordcount.py` is vendored from the NLP team's textkit.

Run the tests with `python3 -m unittest discover -s tests`. Standard library only.
