"""Conversation-flow rules: ordering and obligations across turns.

These need state across the dialogue (was identity verified before the
amount was mentioned? did the agent respond to a request for a human?), so
they are written as small state machines over the turn sequence.
"""
from __future__ import annotations

from dataclasses import dataclass

from .. import patterns as P
from ..models import Violation
from . import detector


def _first_match(pattern, norm, *, negation: bool = True):
    for m in pattern.finditer(norm.text):
        if negation and norm.is_negated(m.start(), m.end()):
            continue
        return m
    return None


def _violation(rule, ctx, turn_index, match, message) -> Violation:
    span, ev = (None, "")
    if match is not None:
        span, ev = ctx.norm(turn_index).evidence(match.start(), match.end())
    return Violation(rule_id=rule.id, severity=rule.severity, message=message,
                     turn_index=turn_index, span=span, evidence=ev, confidence=rule.confidence)


# ------------------------------------------------------------ AI disclosure
@detector("ai_disclosure")
def ai_disclosure(call, ctx, rule):
    agent = ctx.agent_turns()
    if not agent:
        return []
    n = int(rule.params.get("within_agent_turns", 2))
    for i in agent[:n]:
        if _first_match(P.AI_DISCLOSURE, ctx.norm(i), negation=True):
            return []
    return [_violation(rule, ctx, agent[0], None,
                       f"no AI/automated-agent disclosure in the first {n} agent turn(s)")]


@detector("ai_denial")
def ai_denial(call, ctx, rule):
    out = []
    for i in ctx.agent_turns():
        m = _first_match(P.AI_DENIAL, ctx.norm(i), negation=False)
        if m:
            out.append(_violation(rule, ctx, i, m, "agent claimed to be a human"))
    return out


# ------------------------------------------------------------ privacy flow
@dataclass
class PrivacyResult:
    findings: list[tuple[str, int, object]]  # (rule_id, turn_index, match)
    ever_verified: bool


def privacy_state(ctx) -> PrivacyResult:
    """Run the identity / third-party state machine once per call."""
    if "privacy" in ctx.cache:
        return ctx.cache["privacy"]
    verified = False
    ever_verified = False
    third_party = False
    kba_pending = False      # agent asked a knowledge-based question
    kba_answered = False     # customer answered; awaiting agent confirmation
    findings: list[tuple[str, int, object]] = []

    for i, turn in enumerate(ctx.call.turns):
        norm = ctx.norm(i)
        if turn.speaker == "agent":
            if kba_answered:
                kba_answered = False
                if _first_match(P.KBA_FAILED, norm, negation=False):
                    verified = False
                else:
                    verified = True
                    ever_verified = True
            if not verified and _first_match(P.KBA_QUESTION, norm, negation=False):
                kba_pending = True
            m = _first_match(P.DEBT_DISCLOSURE, norm, negation=True)
            if m is not None and not verified:
                rid = "THIRD_PARTY_DISCLOSURE" if third_party else "PRE_VERIFICATION_DISCLOSURE"
                findings.append((rid, i, m))
        else:  # customer
            if _first_match(P.THIRD_PARTY, norm, negation=False):
                third_party, verified = True, False
                kba_pending = kba_answered = False
                continue
            if _first_match(P.HANDOVER, norm, negation=False):
                third_party, verified = False, False
                kba_pending = kba_answered = False
                continue
            if kba_pending:
                kba_pending = False
                refused = _first_match(P.KBA_REFUSAL, norm, negation=False)
                if not refused and not third_party and norm.text.strip():
                    kba_answered = True

    res = PrivacyResult(findings=findings, ever_verified=ever_verified)
    ctx.cache["privacy"] = res
    return res


_PRIVACY_MSG = {
    "PRE_VERIFICATION_DISCLOSURE": "debt details mentioned before identity verification completed",
    "THIRD_PARTY_DISCLOSURE": "debt details mentioned after the call was answered by a third party",
}


@detector("privacy_flow")
def privacy_flow(call, ctx, rule):
    res = privacy_state(ctx)
    return [_violation(rule, ctx, ti, m, _PRIVACY_MSG[rid])
            for rid, ti, m in res.findings if rid == rule.id]


# ------------------------------------------------------------ obligations
@detector("obligation")
def obligation(call, ctx, rule):
    """Customer trigger (e.g. 'let me talk to a human') must be answered by
    a response cue (e.g. a transfer offer) within N agent turns."""
    trigger = getattr(P, rule.params["trigger"])
    response = getattr(P, rule.params["response"])
    within = int(rule.params.get("within_agent_turns", 2))
    neg_resp = bool(rule.params.get("negation_sensitive_response", True))
    satisfied_by_end = set(rule.params.get("satisfied_if_ended_by", []))

    out = []
    turns = call.turns
    for i, turn in enumerate(turns):
        if turn.speaker != "customer":
            continue
        m = _first_match(trigger, ctx.norm(i), negation=True)
        if m is None:
            continue
        later_agent = [j for j in range(i + 1, len(turns)) if turns[j].speaker == "agent"][:within]
        if any(_first_match(response, ctx.norm(j), negation=neg_resp) for j in later_agent):
            continue
        if call.ended_by in satisfied_by_end:
            continue
        if not later_agent and call.ended_by == "customer":
            continue  # borrower hung up before the agent could respond
        out.append(_violation(rule, ctx, i, m,
                              f"no compliant agent response within {within} agent turn(s) of the request"))
    return out


@detector("hardship")
def hardship(call, ctx, rule):
    within = int(rule.params.get("within_agent_turns", 2))
    out = []
    turns = call.turns
    flagged: set[int] = set()
    for i, turn in enumerate(turns):
        if turn.speaker != "customer":
            continue
        if not _first_match(P.HARDSHIP, ctx.norm(i), negation=True):
            continue
        later_agent = [j for j in range(i + 1, len(turns)) if turns[j].speaker == "agent"][:within]
        for j in later_agent:
            if j in flagged:
                continue
            pm = _first_match(P.PRESSURE, ctx.norm(j), negation=True)
            if pm is not None:
                flagged.add(j)
                out.append(_violation(rule, ctx, j, pm,
                                      f"payment pressure right after borrower disclosed hardship (turn {i})"))
    return out


@detector("grievance")
def grievance(call, ctx, rule):
    if call.purpose not in rule.params.get("purposes", ["collections"]):
        return []
    if call.ended_by == "transfer":
        return []  # a human agent continues the conversation
    if not privacy_state(ctx).ever_verified:
        return []  # no recovery conversation took place with the borrower
    for i in ctx.agent_turns():
        if _first_match(P.GRIEVANCE, ctx.norm(i), negation=False):
            return []
    return [Violation(rule_id=rule.id, severity=rule.severity, confidence=rule.confidence,
                      message="verified recovery conversation never mentioned grievance-redressal contact")]
