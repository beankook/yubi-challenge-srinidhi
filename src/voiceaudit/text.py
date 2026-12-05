"""Transcript normalisation that keeps a map back to the original text.

Detectors match on a normalised view (case-folded, NFKC, spoken digits
collapsed: "nine eight seven six" -> "9876", "double five" -> "55",
"ek do teen char" -> "1234", Devanagari digits -> ASCII). Every
normalised character remembers which original characters it came from, so
evidence spans reported to reviewers always point at the real transcript.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Spoken digit words (English + common Hinglish romanisations).
DIGIT_WORDS = {
    "zero": "0", "oh": "0", "nil": "0", "one": "1", "two": "2", "three": "3",
    "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "shunya": "0", "ek": "1", "do": "2", "teen": "3", "char": "4", "chaar": "4",
    "paanch": "5", "panch": "5", "chhe": "6", "chhah": "6", "saat": "7",
    "aath": "8", "nau": "9",
}
MULTIPLIERS = {"double": 2, "triple": 3}
# A run of spoken/written digits is only collapsed when it yields at least
# this many digits. Keeps "one moment" or "do you" untouched.
MIN_RUN_DIGITS = 4

_TOKEN_RE = re.compile(r"\w+(?:['’]\w+)*|\s+|[^\w\s]", re.UNICODE)
_RUN_SEPARATORS = {"-", ","}

# English negators scope forwards ("we will NOT call the police").
NEGATORS = frozenset({
    "not", "no", "never", "nobody", "none", "nothing", "neither", "nor",
    "won't", "wont", "don't", "dont", "doesn't", "doesnt", "didn't", "didnt",
    "isn't", "isnt", "aren't", "arent", "wasn't", "wasnt", "cannot", "can't",
    "cant", "shouldn't", "wouldn't",
})
# Hindi negators follow the verb ("police NAHI bhejenge"), so they are
# checked *after* the match. Before the match they usually sit in a
# condition ("payment nahi kiya to police aayegi") and must not suppress.
POST_NEGATORS = frozenset({"nahi", "nahin", "mat", "na"})
# A new subject between the negator and the match means the negator belongs
# to another clause: "if you DON'T pay WE will call the police".
SUBJECTS = frozenset({"i", "i'm", "we", "we'll", "you", "you'll", "they", "he", "she",
                      "me", "us", "hum", "main", "aap"})
CLAUSE_BREAKS = frozenset({
    ",", ".", ";", "?", "!", ":", "if", "but", "otherwise", "unless", "until",
    "else", "warna", "agar", "lekin", "par", "because", "so",
})


@dataclass(frozen=True)
class Token:
    text: str      # normalised token text
    start: int     # offset in normalised string
    end: int
    is_space: bool


@dataclass(frozen=True)
class Normalized:
    original: str
    text: str
    o_start: tuple[int, ...]  # per normalised char: original start offset
    o_end: tuple[int, ...]    # per normalised char: original end offset
    tokens: tuple[Token, ...]

    def orig_span(self, n_start: int, n_end: int) -> tuple[int, int]:
        if n_end <= n_start:
            raise ValueError("empty span")
        return self.o_start[n_start], self.o_end[n_end - 1]

    def evidence(self, n_start: int, n_end: int) -> tuple[tuple[int, int], str]:
        s, e = self.orig_span(n_start, n_end)
        return (s, e), self.original[s:e]

    def token_index_at(self, n_pos: int) -> int:
        lo, hi = 0, len(self.tokens) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            tok = self.tokens[mid]
            if n_pos < tok.start:
                hi = mid - 1
            elif n_pos >= tok.end:
                lo = mid + 1
            else:
                return mid
        return max(0, min(lo, len(self.tokens) - 1))

    def is_negated(self, n_start: int, n_end: int | None = None, window: int = 5) -> bool:
        """Heuristic negation scope for a match at [n_start, n_end).

        Negated if an English negator appears within `window` words before
        the match, in the same clause, with no new subject in between; or a
        Hindi post-verbal negator directly follows the match."""
        idx = self.token_index_at(n_start)
        seen = 0
        saw_subject = False
        for j in range(idx - 1, -1, -1):
            tok = self.tokens[j]
            if tok.is_space:
                continue
            word = tok.text
            if word in CLAUSE_BREAKS:
                break
            if word in NEGATORS:
                if not saw_subject:
                    return True
                break
            if word in SUBJECTS:
                saw_subject = True
            seen += 1
            if seen >= window:
                break
        if n_end is not None and n_end > n_start:
            k = self.token_index_at(n_end - 1) + 1
            looked = 0
            while k < len(self.tokens) and looked < 2:
                tok = self.tokens[k]
                k += 1
                if tok.is_space:
                    continue
                if tok.text in POST_NEGATORS:
                    return True
                looked += 1
        return False


def _raw_tokens(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(0), m.start(), m.end()) for m in _TOKEN_RE.finditer(text)]


def _norm_token(tok: str) -> str:
    return unicodedata.normalize("NFKC", tok).replace("’", "'").casefold()


def _digits_of(tok_norm: str) -> str | None:
    if tok_norm.isdigit():
        # Handles Devanagari and other Unicode digits too.
        return "".join(str(unicodedata.digit(c)) for c in tok_norm)
    return DIGIT_WORDS.get(tok_norm)


def normalize(text: str) -> Normalized:
    raw = _raw_tokens(text)
    out_chars: list[str] = []
    o_start: list[int] = []
    o_end: list[int] = []
    tokens: list[Token] = []

    def emit(piece: str, s: int, e: int, is_space: bool) -> None:
        if not piece:
            return
        n0 = len(out_chars)
        out_chars.extend(piece)
        o_start.extend([s] * len(piece))
        o_end.extend([e] * len(piece))
        tokens.append(Token(piece, n0, n0 + len(piece), is_space))

    i = 0
    while i < len(raw):
        tok, s, e = raw[i]
        norm = _norm_token(tok)
        if norm in MULTIPLIERS or _digits_of(norm) is not None:
            # Try to consume a run of digit-ish tokens.
            j = i
            digits: list[str] = []
            pending_mult = 1
            last_digit_tok = -1
            while j < len(raw):
                t, _, _ = raw[j]
                tn = _norm_token(t)
                if tn.isspace() or tn in _RUN_SEPARATORS:
                    j += 1
                    continue
                if tn in MULTIPLIERS:
                    pending_mult = MULTIPLIERS[tn]
                    j += 1
                    continue
                d = _digits_of(tn)
                if d is None:
                    break
                digits.append(d * pending_mult)
                pending_mult = 1
                last_digit_tok = j
                j += 1
            joined = "".join(digits)
            n_digit_tokens = len(digits)
            if last_digit_tok >= 0 and len(joined) >= MIN_RUN_DIGITS and (
                n_digit_tokens >= 2 or raw[i][0].isdigit()
            ):
                run_start = raw[i][1]
                run_end = raw[last_digit_tok][2]
                emit(joined, run_start, run_end, False)
                i = last_digit_tok + 1
                continue
        emit(norm if not norm.isspace() else " ", s, e, norm.isspace())
        i += 1

    return Normalized(
        original=text,
        text="".join(out_chars),
        o_start=tuple(o_start),
        o_end=tuple(o_end),
        tokens=tuple(tokens),
    )
