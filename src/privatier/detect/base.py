"""Shared building blocks for all detectors.

A detector receives a piece of text and returns the places (spans) where it
found sensitive information. Every detector follows the same small interface,
so new ones (e.g. a local LLM reviewer) can be added later without touching
the rest of the program.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

# Entity types Privatier knows about. Each becomes a token prefix, e.g. PERSON_0001.
ENTITY_TYPES = (
    "PERSON",
    "ORG",
    "LOCATION",
    "ADDRESS",
    "DATE",
    "ID",
    "EMAIL",
    "PHONE",
    "IBAN",
)

# When two detections overlap and have the same length, the higher priority wins.
PRIORITY = {"known": 3, "pattern": 2, "ner": 1, "llm": 0}


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    entity_type: str
    text: str
    source: str  # "pattern", "known", "ner", ...
    score: float = 1.0


class Detector(Protocol):
    name: str

    def detect(self, text: str) -> list[Span]: ...


def resolve_overlaps(spans: list[Span]) -> list[Span]:
    """Keep a non-overlapping set of spans, preferring longer and higher-priority ones."""
    ranked = sorted(
        spans,
        key=lambda s: (-(s.end - s.start), -PRIORITY.get(s.source, 0), s.start),
    )
    chosen: list[Span] = []
    left_out: list[Span] = []
    for span in ranked:
        if all(span.end <= c.start or span.start >= c.end for c in chosen):
            chosen.append(span)
        else:
            left_out.append(span)
    # What sticks out of a longer detection is still sensitive: "Mount Sinai Hospital" was chosen, and the "New York"
    # of "Hospital New York" is kept as its own piece.
    pieces = [p for span in left_out for p in _leftovers(span, chosen)]
    for piece in sorted(pieces, key=lambda s: (-(s.end - s.start), s.start)):
        if all(piece.end <= c.start or piece.start >= c.end for c in chosen):
            chosen.append(piece)
    return sorted(chosen, key=lambda s: s.start)


_SPLITTABLE = {"PERSON", "ORG", "LOCATION", "ADDRESS", "ID", "PHONE"}


def _leftovers(span: Span, chosen: list[Span]) -> list[Span]:
    """The whole words of a span that no chosen span covers."""
    if span.entity_type not in _SPLITTABLE or len(span.text) != span.end - span.start:
        return []
    covered = [False] * (span.end - span.start)
    for c in chosen:
        for i in range(max(c.start, span.start), min(c.end, span.end)):
            covered[i - span.start] = True
    out, i, n = [], 0, len(covered)
    while i < n:
        if covered[i]:
            i += 1
            continue
        j = i
        while j < n and not covered[j]:
            j += 1
        a, b = i, j
        # A cut through the middle of a word leaves no piece.
        if a > 0 and span.text[a - 1].isalnum() and span.text[a].isalnum():
            while a < b and span.text[a].isalnum():
                a += 1
        if b < n and span.text[b - 1].isalnum() and span.text[b].isalnum():
            while b > a and span.text[b - 1].isalnum():
                b -= 1
        while a < b and not span.text[a].isalnum():
            a += 1
        while b > a and not (span.text[b - 1].isalnum() or span.text[b - 1] == "."):
            b -= 1
        piece = span.text[a:b]
        if sum(ch.isalnum() for ch in piece) >= 2 and not piece.islower():
            out.append(Span(span.start + a, span.start + b, span.entity_type, piece, span.source, span.score))
        i = j
    return out
