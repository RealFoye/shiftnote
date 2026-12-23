"""The condensed brief, for agents that cut long hook output.

Claude Code replaces hook context over 10,000 characters with a file path and a 2,000-character preview, and
doesn't ask the agent to read the file. A brief over the agent's limit is therefore condensed here: it says first
where the complete record is and that it must be read, then gives each part of the record a share of the space.
Nothing is left out silently: headings count what is shown, and shortened entries are marked.

Only the text handed to the agent is condensed. The record itself (HANDOFF.md, GOALS.md, .shiftnote/) is never
touched, and `shiftnote brief` always prints the full brief.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field

TARGET = 8_000  # size of a condensed brief, well under the limit it has to fit
MIN_ITEM = 160  # show fewer entries rather than cut each one shorter than this
MARK = " … [shortened]"
_COUNT_ROOM = 28  # for " (12 of 345 shown)" after a heading
_SENTENCE_END = re.compile(r"[。！？；]|[.!?;](?=\s)")
_JOINERS = "\u200d\ufe0e\ufe0f"  # zero-width joiner and variation selectors, as in many emoji


def size(text: str) -> int:
    """Length in UTF-16 code units, as JavaScript counts it, so an emoji can't push a brief over the limit."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def shorten(text: str, width: int) -> str:
    """``text`` cut to ``width`` and marked as cut, at the end of a sentence if one is near."""
    if size(text) <= width:
        return text
    room = width - size(MARK)
    if room <= 0:
        return ""
    cut = text.encode("utf-16-le", "surrogatepass")[: room * 2].decode("utf-16-le", "ignore")
    # Don't leave half a character: a letter without its accent, or part of a joined emoji.
    while cut and (unicodedata.combining(text[len(cut)]) or text[len(cut)] in _JOINERS or cut[-1] == "\u200d"):
        cut = cut[:-1]
    ends = [m.end() for m in _SENTENCE_END.finditer(cut)]
    if ends and ends[-1] >= len(cut) * 0.6:
        cut = cut[: ends[-1]]
    return cut.rstrip() + MARK


def share(needs: Sequence[int], weights: Sequence[int], total: int) -> list[int]:
    """Split ``total`` by weight. Nobody gets more than they need; what they leave goes to the others."""
    got = [0] * len(needs)
    waiting = [i for i, need in enumerate(needs) if need > 0]
    left = max(total, 0)
    while waiting:
        weight = sum(weights[i] for i in waiting)
        offer = {i: left * weights[i] // weight for i in waiting}
        content = [i for i in waiting if needs[i] <= offer[i]]
        if not content:
            for i in waiting:
                got[i] = offer[i]
            break
        for i in content:
            got[i] = needs[i]
            left -= needs[i]
        waiting = [i for i in waiting if i not in content]
    return got


@dataclass(frozen=True)
class Item:
    text: str
    tail: str = ""  # kept whole when the text is shortened: who wrote an entry and its evidence IDs

    def render(self, width: int | None = None) -> str:
        tail = f"\n{self.tail}" if self.tail else ""
        return (self.text if width is None else shorten(self.text, width - size(tail))) + tail

    @property
    def need(self) -> int:
        return size(self.render()) + 1  # and its newline

    @property
    def least(self) -> int:
        return self.need - size(self.text) + min(size(self.text), MIN_ITEM)


@dataclass(frozen=True)
class Section:
    heading: str
    items: Sequence[Item]
    weight: int
    rank: Sequence[int] = field(default=())  # item indexes, most important first; default: in order
    empty: str = "(none)"

    def full(self) -> str:
        return "\n".join([self.heading, *[item.render() for item in self.items]] if self.items
                         else [self.heading, self.empty])  # fmt: skip

    def render(self, width: int) -> str:
        """The section within ``width``: the most important items that fit, in their original order."""
        full = self.full()
        if size(full) <= width:
            return full
        room = width - size(self.heading) - _COUNT_ROOM
        chosen: list[int] = []
        used = 0
        for i in self.rank or range(len(self.items)):
            used += self.items[i].least
            if used > room:
                break
            chosen.append(i)
        if not chosen:
            return f"{self.heading}\n({len(self.items)} not shown: read the complete record)"
        chosen.sort()
        least = [self.items[i].least for i in chosen]
        extra = share([self.items[i].need - self.items[i].least for i in chosen], [1] * len(chosen), room - sum(least))
        lines = [self.items[i].render(low + more - 1) for i, low, more in zip(chosen, least, extra, strict=True)]
        count = f" ({len(chosen)} of {len(self.items)} shown)" if len(chosen) < len(self.items) else ""
        return "\n".join([self.heading + count, *lines])


def condense(head: str, sections: Sequence[Section], foot: str, *, target: int = TARGET) -> str:
    """``head`` and ``foot`` whole, and the sections in the space between them."""
    room = target - size(head) - size(foot) - 3  # two blank lines' worth of joins and the final newline
    needs = [size(s.full()) + 2 for s in sections]
    widths = share(needs, [s.weight for s in sections], room)
    body = [s.render(width - 2) for s, width in zip(sections, widths, strict=True)]
    # Only a head longer than the target (an extreme path) can still be too long. Its start matters most.
    return shorten("\n\n".join([head, *body, foot]), target - 1) + "\n"
