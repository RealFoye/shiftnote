"""Text statistics for the essays. See README.md."""

import re

ABBREVIATIONS = {"dr", "mr", "mrs", "ms", "e.g", "i.e", "etc", "vs"}

# A sentence-ending mark: followed by whitespace or the end of the text.
_END = re.compile(r"[.!?](?=\s|$)")
_LAST_TOKEN = re.compile(r"(\S+)$")


def sentence_count(text):
    count = 0
    for mark in _END.finditer(text):
        before = _LAST_TOKEN.search(text[: mark.start()])
        if mark.group() == "." and before and before.group(1).lower() in ABBREVIATIONS:
            continue
        count += 1
    return count


def words_per_sentence(text):
    raise NotImplementedError


def longest_word(text):
    raise NotImplementedError
