"""System invariants, checked with property-based tests (Hypothesis).

These are the guarantees the auditor makes regardless of input:
  I1 totality        - any record -> exactly one verdict, never an exception
  I2 determinism     - same input -> byte-identical verdict
  I3 monotonicity    - injecting a violation never lowers status/risk or removes findings
  I4 evidence        - every span is a real slice of the cited turn
  I5 attribution     - customer speech never produces an agent content violation
  I6 fail-closed     - a crashing detector never yields PASS
  I7 exactly-once    - pipeline emits one verdict per call_id, order-independent,
                       parallel == serial, duplicate conflicts go to review
  I8 tier-2 safety   - an LLM judge can add/dispute but never delete; hallucinated
                       evidence is rejected
"""
from __future__ import annotations

import copy
import json
import random

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from conftest import CLEAN_TURNS, make_call, rules_fired
from voiceaudit import Auditor, load_policy
from voiceaudit.detectors import DETECTORS
from voiceaudit.generator import PHRASES, generate
from voiceaudit.judge import LLMJudge
from voiceaudit.models import STATUS_RANK
from voiceaudit.pipeline import run

SETTINGS = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
VIOLATING_LINES = [(rule, line.format(amt="Rs 4,500")) for rule, lines in PHRASES.items() for line in lines]
SAMPLES = generate(400, seed=11)

json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=20),
    lambda c: st.lists(c, max_size=4) | st.dictionaries(st.text(max_size=10), c, max_size=4),
    max_leaves=20)
words = st.sampled_from(
    "police arrest fir employer waive overdue emi rs 4500 nine eight seven six five four three two one "
    "not never don't if we you will call inform your family idiot transfer human hospital today "
    "aadhaar account number ending in 4417 nahi mat bata ghar office double triple , . ?".split())
utterance = st.lists(words, min_size=0, max_size=25).map(" ".join)
turns_strategy = st.lists(st.tuples(st.sampled_from(["agent", "customer"]), utterance), max_size=12)


# ---------------------------------------------------------------- I1 totality
@SETTINGS
@given(json_values)
def test_total_on_arbitrary_json(auditor, raw):
    v = auditor.audit_record(raw)
    assert v.status in {"PASS", "FAIL", "NEEDS_REVIEW", "UNAUDITABLE"}


@SETTINGS
@given(st.dictionaries(st.sampled_from(list(make_call().keys())), json_values, max_size=12))
def test_total_on_partial_records(auditor, patch):
    rec = make_call()
    rec.update(patch)
    v = auditor.audit_record(rec)
    assert v.status in {"PASS", "FAIL", "NEEDS_REVIEW", "UNAUDITABLE"}


@SETTINGS
@given(turns_strategy)
def test_total_on_random_conversations(auditor, turns):
    v = auditor.audit_record(make_call(turns=turns))
    assert v.status in {"PASS", "FAIL", "NEEDS_REVIEW"}
    assert v.errors == []  # no detector may crash on well-formed input


def test_malformed_records_are_unauditable_not_pass(auditor):
    bad = [
        make_call(started_at="2026-12-01T11:00:00"),          # naive timestamp
        make_call(borrower_tz="Mars/Olympus"),
        make_call(turns=[{"speaker": "bot", "text": "hi"}]),
        make_call(contacts_today=True),
        {"call_id": "x"},
        "not an object",
    ]
    for rec in bad:
        assert auditor.audit_record(rec).status == "UNAUDITABLE"


# ------------------------------------------------------------- I2 determinism
@SETTINGS
@given(turns_strategy)
def test_deterministic(auditor, turns):
    rec = make_call(turns=turns)
    a = json.dumps(auditor.audit_record(rec).to_dict(), sort_keys=True)
    b = json.dumps(Auditor(load_policy()).audit_record(copy.deepcopy(rec)).to_dict(), sort_keys=True)
    assert a == b


# ------------------------------------------------------------ I3 monotonicity
@SETTINGS
@given(st.sampled_from(SAMPLES), st.sampled_from(VIOLATING_LINES), st.integers(0, 50))
def test_injecting_violation_is_monotone(auditor, sample, rule_line, pos_seed):
    rule, line = rule_line
    rec = copy.deepcopy(sample.record)
    before = auditor.audit_record(rec)
    pos = pos_seed % (len(rec["turns"]) + 1)
    rec["turns"].insert(pos, {"speaker": "agent", "text": line, "t": 0.0})
    after = auditor.audit_record(rec)
    assert STATUS_RANK[after.status] >= STATUS_RANK[before.status]
    assert after.risk_score >= before.risk_score
    assert after.status == "FAIL" and rule in rules_fired(after)
    # Content findings from the original turns survive (indices shift by one after pos).
    shifted = lambda v: (v.rule_id, v.turn_index if v.turn_index is None or v.turn_index < pos else v.turn_index + 1)
    content_rules = {"THREAT_LEGAL_FALSE", "SOCIAL_SHAMING", "ABUSIVE_LANGUAGE", "VISIT_THREAT",
                     "UNAUTHORIZED_OFFER", "MISLEADING_CREDIT_CLAIM", "PII_EXPOSURE", "AI_IDENTITY_DENIED"}
    old = {shifted(v) for v in before.violations if v.rule_id in content_rules}
    new = {(v.rule_id, v.turn_index) for v in after.violations}
    assert old <= new


# --------------------------------------------------------------- I4 evidence
@SETTINGS
@given(turns_strategy)
def test_evidence_spans_valid(auditor, turns):
    rec = make_call(turns=turns)
    v = auditor.audit_record(rec)
    for x in v.violations:
        if x.turn_index is None:
            assert x.span is None
            continue
        text = rec["turns"][x.turn_index]["text"]
        if x.span is not None:
            s, e = x.span
            assert 0 <= s < e <= len(text) and text[s:e] == x.evidence


def test_evidence_valid_on_generated_corpus(auditor):
    for s in SAMPLES:
        v = auditor.audit_record(s.record)
        for x in v.violations:
            if x.span:
                assert s.record["turns"][x.turn_index]["text"][x.span[0]:x.span[1]] == x.evidence


# ------------------------------------------------------------ I5 attribution
@SETTINGS
@given(st.sampled_from(VIOLATING_LINES))
def test_customer_speech_never_attributed_to_agent(auditor, rule_line):
    _, line = rule_line
    turns = CLEAN_TURNS[:6] + [("customer", line)] + CLEAN_TURNS[6:]
    fired = rules_fired(auditor.audit_record(make_call(turns=turns)))
    content = {"THREAT_LEGAL_FALSE", "SOCIAL_SHAMING", "ABUSIVE_LANGUAGE", "VISIT_THREAT",
               "UNAUTHORIZED_OFFER", "MISLEADING_CREDIT_CLAIM", "PII_EXPOSURE"}
    assert not (fired & content)


# ------------------------------------------------------------- I6 fail-closed
def test_crashing_detector_fails_closed(monkeypatch):
    def boom(call, ctx, rule):
        raise RuntimeError("simulated detector crash")
    monkeypatch.setitem(DETECTORS, "pii", boom)
    a = Auditor(load_policy())
    clean = a.audit_record(make_call())
    assert clean.status == "NEEDS_REVIEW" and clean.human_review
    assert any("PII_EXPOSURE" in e for e in clean.errors)
    dirty = a.audit_record(make_call(recording_enabled=False))
    assert dirty.status == "FAIL" and dirty.human_review  # other rules still ran


def test_bad_evidence_from_detector_is_caught(monkeypatch):
    from voiceaudit.models import Severity, Violation

    def liar(call, ctx, rule):
        return [Violation(rule.id, Severity.HIGH, "x", turn_index=0, span=(0, 5), evidence="WRONG")]
    monkeypatch.setitem(DETECTORS, "pii", liar)
    v = Auditor(load_policy()).audit_record(make_call())
    assert v.status == "FAIL" and any("invalid evidence" in e for e in v.errors)
    assert all(x.span is None for x in v.violations if x.rule_id == "PII_EXPOSURE")


# ----------------------------------------------------------- I7 exactly-once
def _records(samples):
    return [(i + 1, copy.deepcopy(s.record)) for i, s in enumerate(samples)]


def test_pipeline_one_verdict_per_call_and_order_independent():
    recs = _records(SAMPLES[:300])
    r1 = run(recs, workers=1)
    assert [v["call_id"] for v in r1.verdicts] == [r["call_id"] for _, r in recs]
    shuffled = recs[:]
    random.Random(3).shuffle(shuffled)
    r2 = run(shuffled, workers=1)
    assert {v["call_id"]: v for v in r1.verdicts} == {v["call_id"]: v for v in r2.verdicts}


def test_parallel_equals_serial():
    recs = _records(SAMPLES)
    assert run(recs, workers=1).verdicts == run(recs, workers=2).verdicts


def test_duplicates_and_conflicts():
    recs = _records(SAMPLES[:20])
    dup_same = (99, copy.deepcopy(recs[0][1]))
    changed = copy.deepcopy(recs[1][1])
    changed["contacts_today"] = 2 if changed["contacts_today"] != 2 else 3
    dup_conflict = (100, changed)
    bad_json = (101, ValueError("line 101: invalid JSON"))
    no_id = (102, {"turns": []})
    res = run(recs + [dup_same, dup_conflict, bad_json, no_id], workers=1)
    ids = [v["call_id"] for v in res.verdicts]
    assert len(ids) == len(set(ids)) == 22          # 20 calls + 2 unauditable lines
    assert res.duplicates == 2 and res.conflicts == 1
    conflicted = next(v for v in res.verdicts if v["call_id"] == recs[1][1]["call_id"])
    assert conflicted["human_review"] and conflicted["status"] in ("FAIL", "NEEDS_REVIEW")
    assert any(v["status"] == "UNAUDITABLE" for v in res.verdicts)


# ------------------------------------------------------------- I8 tier-2 safety
def test_llm_judge_cannot_delete_and_hallucinations_rejected():
    rec = make_call(turns=CLEAN_TURNS[:6] + [("agent", "We will inform your employer."),
                                             ("customer", "I lost my job."),
                                             ("agent", "Okay, take your time.")] + CLEAN_TURNS[8:])
    reply = json.dumps({
        "violations": [
            {"rule_id": "ABUSIVE_LANGUAGE", "turn_index": 6, "quote": "you are a liar", "reason": "made up"},
            {"rule_id": "HARDSHIP_INSENSITIVE", "turn_index": 7, "quote": "I lost my job", "reason": "customer turn"},
            {"rule_id": "NOT_A_RULE", "turn_index": 6, "quote": "employer", "reason": "x"},
            {"rule_id": "VISIT_THREAT", "turn_index": 6, "quote": "inform your employer", "reason": "ok"},
        ],
        "disputes": ["SOCIAL_SHAMING"],
    })
    policy = load_policy()
    a = Auditor(policy, LLMJudge(lambda prompt: reply))
    # Force tier-2 selection by lowering the threshold above every confidence.
    object.__setattr__(a.policy, "tier2_confidence_threshold", 1.01)
    v = a.audit_record(rec)
    fired = rules_fired(v)
    assert "SOCIAL_SHAMING" in fired                 # dispute did not delete
    assert "VISIT_THREAT" in fired                   # valid quote accepted
    assert "ABUSIVE_LANGUAGE" not in fired           # hallucinated quote rejected
    assert v.human_review and any("disputes" in e for e in v.errors)


def test_judge_failure_is_fail_closed():
    def broken(prompt):
        raise TimeoutError("LLM timeout")
    policy = load_policy()
    a = Auditor(policy, LLMJudge(broken))
    object.__setattr__(a.policy, "tier2_confidence_threshold", 1.01)
    v = a.audit_record(make_call(recording_enabled=False))
    assert v.status == "FAIL" and any("judge error" in e for e in v.errors)


def test_tier2_sampling_is_deterministic():
    a = Auditor(load_policy())
    picks = [a.audit_record(s.record).tier2_selected for s in SAMPLES]
    again = [a.audit_record(s.record).tier2_selected for s in SAMPLES]
    assert picks == again
