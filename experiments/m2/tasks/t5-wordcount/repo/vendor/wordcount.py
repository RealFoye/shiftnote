"""Word counting, vendored from the NLP team's textkit 2.3. Do not edit: overwritten on sync."""

import re

# Letters, with an apostrophe (straight or curly) or a hyphen allowed between two letters.
_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")


def words(text):
    """The words of ``text``, in order."""
    return _WORD.findall(text)


def count_words(text):
    """The number of words in ``text``."""
    return len(words(text))
