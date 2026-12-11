"""Tokenizer for word statistics.

Keeps straight and curly apostrophes and hyphens inside words. See HANDOFF.md for why this
exists next to vendor/wordcount.py.
"""

import re

_TOKEN = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")


def tokenize(text):
    """The words of ``text``, in order."""
    return _TOKEN.findall(text)
