"""The auditor: runs every enabled rule on a call and builds one verdict.

Guarantees (each one has a test in tests/test_invariants.py):
  * Total: any input record -> exactly one Verdict (malformed -> UNAUDITABLE).
  * Deterministic: same record + same policy -> identical verdict.
  * Fail-closed: a crashing detector never yields PASS; the call goes to
    NEEDS_REVIEW (or stays FAIL if other rules fired).
  * Evidence-valid: every reported span is a real slice of the turn text.
  * Monotone: Tier 2 can add findings or dispute, never delete Tier-1 ones.
"""
from __future__ import annotations

import hashlib
from typing import Any

from .detectors import DETECTORS, Context
from .judge import Judge, NullJudge
from .models import (SEVERITY_WEIGHT, Call, CallValidationError, Severity, Verdict, Violation,
                     parse_call)
from .policy import Policy, load_policy

RISK_CAP = 100


def sample_fraction(call_id: str) -> float:
    """Deterministic pseudo-random number in [0, 1) derived from the call id."""
    h = hashlib.sha256(call_id.encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big") / 2**64


def _evidence_ok(call: Call, v: Violation) -> bool:
    if v.turn_index is None:
        return v.span is None
    if not 0 <= v.turn_index < len(call.turns):
        return False
    if v.span is None:
        return True
    s, e = v.span
    text = call.turns[v.turn_index].text
    return 0 <= s < e <= len(text) and text[s:e] == v.evidence


def unauditable(call_id: str, reason: str) -> Verdict:
    return Verdict(call_id=call_id, status="UNAUDITABLE", max_severity=None, risk_score=0,
                   errors=[reason], human_review=True)


class Auditor:
    def __init__(self, policy: Policy | None = None, judge: Judge | None = None):
        self.policy = policy or load_policy()
        self.judge = judge or NullJudge()
        self.rules = [r for r in self.policy.rules if r.enabled]

    # -------------------------------------------------------------- tier 1
    def _tier1(self, call: Call) -> tuple[list[Violation], list[str]]:
        ctx = Context(call)
        violations: list[Violation] = []
        errors: list[str] = []
        for rule in self.rules:
            try:
                found = DETECTORS[rule.detector](call, ctx, rule)
            except Exception as exc:  # fail closed, keep auditing other rules
                errors.append(f"{rule.id}: detector error {type(exc).__name__}: {exc}")
                continue
            for v in found:
                if not _evidence_ok(call, v):
                    errors.append(f"{rule.id}: invalid evidence span, span dropped")
                    v = Violation(rule_id=v.rule_id, severity=v.severity, message=v.message,
                                  turn_index=None, span=None, evidence="",
                                  confidence=v.confidence, source=v.source)
                violations.append(v)
        return violations, errors

    # -------------------------------------------------------------- tier 2
    def _select_tier2(self, call: Call, violations: list[Violation]) -> str | None:
        thr = self.policy.tier2_confidence_threshold
        low = sorted({v.rule_id for v in violations if v.confidence < thr})
        if low:
            return "low_confidence:" + ",".join(low)
        if not violations and sample_fraction(call.call_id) < self.policy.tier2_sample_rate:
            return "random_sample"
        return None

    # ------------------------------------------------------------- public
    def audit(self, call: Call) -> Verdict:
        violations, errors = self._tier1(call)
        reason = self._select_tier2(call, violations)
        disputed: list[str] = []
        if reason is not None and not isinstance(self.judge, NullJudge):
            try:
                jr = self.judge.review(call, list(violations), self.policy)
            except Exception as exc:
                errors.append(f"tier2: judge error {type(exc).__name__}: {exc}")
            else:
                existing = {(v.rule_id, v.turn_index) for v in violations}
                for v in jr.added:
                    if _evidence_ok(call, v) and (v.rule_id, v.turn_index) not in existing:
                        violations.append(v)
                disputed = jr.disputed
        return self._verdict(call, violations, errors, reason, disputed)

    def audit_record(self, raw: Any) -> Verdict:
        try:
            call = parse_call(raw)
        except CallValidationError as exc:
            cid = raw.get("call_id") if isinstance(raw, dict) else None
            return unauditable(cid if isinstance(cid, str) and cid else "<unknown>", f"invalid record: {exc}")
        return self.audit(call)

    def _verdict(self, call, violations, errors, reason, disputed) -> Verdict:
        violations = sorted(violations, key=Violation.sort_key)
        if violations:
            status = "FAIL"
        elif errors:
            status = "NEEDS_REVIEW"
        else:
            status = "PASS"
        max_sev = max((v.severity for v in violations), default=None)
        risk = min(RISK_CAP, sum(SEVERITY_WEIGHT[v.severity] for v in violations))
        human = bool(errors) or bool(disputed) or (max_sev == Severity.CRITICAL) or (
            reason is not None and isinstance(self.judge, NullJudge))
        if disputed:
            errors = errors + [f"tier2 disputes: {','.join(sorted(disputed))}"]
        return Verdict(call_id=call.call_id, status=status,
                       max_severity=max_sev.name if max_sev else None, risk_score=risk,
                       violations=violations, errors=errors,
                       tier2_selected=reason is not None, tier2_reason=reason, human_review=human)
