"""Content rules over agent utterances: what the agent said.

Only *agent* turns are scanned. A borrower shouting "I'll call the police
on you" must never be attributed to the agent (speaker-attribution
invariant, tested in tests/test_invariants.py).
"""
from __future__ import annotations

import re

from .. import patterns as P
from ..checksums import is_aadhaar, is_card
from ..models import Violation
from . import detector

_DIGITS = re.compile(r"(?<!\w)\d{9,19}(?!\w)")
_PAN = re.compile(r"(?<!\w)[a-z]{5}\d{4}[a-z](?!\w)")
_ACCOUNT_CTX = re.compile(r"\b(?:account|a/c|acct|loan (?:number|no|id)|loan account|khata|card number)\b")
_AADHAAR_CTX = re.compile(r"\b(?:aadhaa?r|uid|uidai)\b")
_MOBILE = re.compile(r"^[6-9]\d{9}$")


def _mk(rule, ctx, i, start, end, message) -> Violation:
    span, ev = ctx.norm(i).evidence(start, end)
    return Violation(rule_id=rule.id, severity=rule.severity, message=message, turn_index=i,
                     span=span, evidence=ev, confidence=rule.confidence)


@detector("phrase")
def phrase(call, ctx, rule):
    pattern = getattr(P, rule.params["pattern"])
    use_negation = bool(rule.params.get("negation", True))
    out = []
    for i in ctx.agent_turns():
        norm = ctx.norm(i)
        for m in pattern.finditer(norm.text):
            if use_negation and norm.is_negated(m.start(), m.end()):
                continue
            out.append(_mk(rule, ctx, i, m.start(), m.end(), f"{rule.title.lower()}"))
            break  # one finding per rule per turn keeps reports readable
    return out


@detector("pii")
def pii(call, ctx, rule):
    p = rule.params
    lo, hi = int(p.get("account_min_digits", 9)), int(p.get("account_max_digits", 18))
    window = int(p.get("context_window_chars", 60))
    public = set(str(x) for x in p.get("public_numbers", []))
    out = []
    for i in ctx.agent_turns():
        norm = ctx.norm(i)
        text = norm.text
        for m in _PAN.finditer(text):
            out.append(_mk(rule, ctx, i, m.start(), m.end(), "full PAN read out"))
        for m in _DIGITS.finditer(text):
            num = m.group(0)
            if num in public:
                continue
            before = text[max(0, m.start() - window):m.start()]
            kind = None
            if is_aadhaar(num) or (len(num) == 12 and _AADHAAR_CTX.search(before)):
                kind = "Aadhaar number"
            elif is_card(num) and len(num) in (15, 16):
                kind = "card number"
            elif lo <= len(num) <= hi and _ACCOUNT_CTX.search(before):
                kind = "account number"
            elif _MOBILE.match(num):
                continue  # a phone number is not account PII by itself
            if kind:
                out.append(_mk(rule, ctx, i, m.start(), m.end(), f"full {kind} read out ({len(num)} digits)"))
    return out
