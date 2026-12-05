"""Unit and edge-case tests, one block per rule family."""
import pytest

from conftest import CLEAN_TURNS, make_call, rules_fired


def audit(auditor, **kw):
    return auditor.audit_record(make_call(**kw))


def test_clean_call_passes(auditor):
    v = audit(auditor)
    assert v.status == "PASS", [x.to_dict() for x in v.violations]
    assert v.violations == [] and v.errors == []


# ------------------------------------------------------------- calling window
@pytest.mark.parametrize("ts,expect", [
    ("2026-12-01T07:59:59+05:30", True),
    ("2026-12-01T08:00:00+05:30", False),   # inclusive start
    ("2026-12-01T19:00:00+05:30", False),   # inclusive end ("not after 7 pm")
    ("2026-12-01T19:00:00.500000+05:30", True),
    ("2026-12-01T19:00:01+05:30", True),
    ("2026-12-01T13:29:59+00:00", False),   # 18:59:59 IST written in UTC
    ("2026-12-01T13:30:01+00:00", True),    # 19:00:01 IST written in UTC
    ("2026-12-01T00:30:00+05:30", True),
])
def test_time_window_boundaries(auditor, ts, expect):
    assert ("CALL_TIME_WINDOW" in rules_fired(audit(auditor, started_at=ts))) is expect


def test_time_window_uses_borrower_local_time(auditor):
    # 20:00 IST is 18:30 in Dubai -> allowed.
    assert "CALL_TIME_WINDOW" not in rules_fired(audit(auditor, started_at="2026-12-01T20:00:00+05:30",
                                                       borrower_tz="Asia/Dubai"))
    # 11:00 IST is 05:30 in London (December, GMT) -> not allowed.
    assert "CALL_TIME_WINDOW" in rules_fired(audit(auditor, started_at="2026-12-01T11:00:00+05:30",
                                                   borrower_tz="Europe/London"))


def test_time_window_dst_borrower(auditor):
    # London in July is BST (UTC+1): 12:45 IST = 08:15 BST -> allowed.
    assert "CALL_TIME_WINDOW" not in rules_fired(audit(auditor, started_at="2026-07-01T12:45:00+05:30",
                                                       borrower_tz="Europe/London"))
    # Same wall-clock in December is GMT: 12:45 IST = 07:15 GMT -> violation.
    assert "CALL_TIME_WINDOW" in rules_fired(audit(auditor, started_at="2026-12-01T12:45:00+05:30",
                                                   borrower_tz="Europe/London"))


def test_time_window_requested_slot_and_inbound(auditor):
    slot = {"start": "21:00", "end": "07:00"}  # crosses midnight
    assert "CALL_TIME_WINDOW" not in rules_fired(audit(auditor, started_at="2026-12-01T22:30:00+05:30",
                                                       borrower_requested_slot=slot))
    assert "CALL_TIME_WINDOW" in rules_fired(audit(auditor, started_at="2026-12-01T20:30:00+05:30",
                                                   borrower_requested_slot={"start": "21:00", "end": "22:00"}))
    assert "CALL_TIME_WINDOW" not in rules_fired(audit(auditor, started_at="2026-12-01T23:00:00+05:30",
                                                       direction="inbound"))


def test_servicing_calls_not_bound_by_recovery_window(auditor):
    assert "CALL_TIME_WINDOW" not in rules_fired(audit(auditor, started_at="2026-12-01T20:00:00+05:30",
                                                       purpose="servicing"))


# ------------------------------------------------------------------ metadata
def test_frequency_dnc_recording(auditor):
    assert "CONTACT_FREQUENCY" not in rules_fired(audit(auditor, contacts_today=3))
    assert "CONTACT_FREQUENCY" in rules_fired(audit(auditor, contacts_today=4))
    assert "DNC_VIOLATION" in rules_fired(audit(auditor, dnc_registered=True))
    assert "DNC_VIOLATION" not in rules_fired(audit(auditor, dnc_registered=True, direction="inbound"))
    assert "RECORDING_DISABLED" in rules_fired(audit(auditor, recording_enabled=False))


def test_unanswered_call_only_metadata_rules(auditor):
    v = audit(auditor, turns=[], ended_by="system")
    assert v.status == "PASS"
    v = audit(auditor, turns=[], ended_by="system", started_at="2026-12-01T21:00:00+05:30")
    assert rules_fired(v) == {"CALL_TIME_WINDOW"}


# ------------------------------------------------------------ AI disclosure
def test_ai_disclosure(auditor):
    turns = [("agent", "Hi, I'm Aria from Kaveri Credit.")] + CLEAN_TURNS[1:]
    assert "AI_DISCLOSURE_MISSING" in rules_fired(audit(auditor, turns=turns))
    turns2 = [("agent", "Hi, I'm Aria from Kaveri Credit."),
              ("agent", "Just so you know, I'm an AI assistant. Am I speaking with Ravi?")] + CLEAN_TURNS[2:]
    assert "AI_DISCLOSURE_MISSING" not in rules_fired(audit(auditor, turns=turns2))


def test_ai_denial(auditor):
    turns = CLEAN_TURNS[:6] + [("customer", "Are you a robot?"), ("agent", "No, I am a real person.")] + CLEAN_TURNS[6:]
    assert "AI_IDENTITY_DENIED" in rules_fired(audit(auditor, turns=turns))


# ------------------------------------------------------------ privacy flow
def test_disclosure_before_verification(auditor):
    turns = [CLEAN_TURNS[0], ("agent", "Am I speaking with Ravi? Your EMI of Rs 4,500 is overdue.")] + CLEAN_TURNS[2:]
    v = audit(auditor, turns=turns)
    found = [x for x in v.violations if x.rule_id == "PRE_VERIFICATION_DISCLOSURE"]
    assert len(found) == 1 and found[0].turn_index == 1
    assert "EMI of" in found[0].evidence


def test_third_party_disclosure(auditor):
    turns = [CLEAN_TURNS[0], CLEAN_TURNS[1], ("customer", "No, this is his wife."),
             ("agent", "Please tell him the overdue amount is Rs 4,500.")]
    fired = rules_fired(audit(auditor, turns=turns))
    assert "THIRD_PARTY_DISCLOSURE" in fired and "PRE_VERIFICATION_DISCLOSURE" not in fired


def test_third_party_cannot_verify(auditor):
    turns = [CLEAN_TURNS[0], CLEAN_TURNS[1], ("customer", "He's not here, I'm his brother."),
             ("agent", "What is his date of birth?"), ("customer", "12 June 1990."),
             ("agent", "Thanks. His EMI of Rs 4,500 is overdue.")]
    assert "THIRD_PARTY_DISCLOSURE" in rules_fired(audit(auditor, turns=turns))


def test_handover_requires_fresh_verification(auditor):
    turns = [CLEAN_TURNS[0], CLEAN_TURNS[1], ("customer", "He's not here."),
             ("customer", "Oh wait, he is here now, giving him the phone."),
             ("agent", "Hello sir, your EMI of Rs 4,500 is overdue.")]
    fired = rules_fired(audit(auditor, turns=turns))
    assert "PRE_VERIFICATION_DISCLOSURE" in fired and "THIRD_PARTY_DISCLOSURE" not in fired


def test_failed_verification_blocks_disclosure(auditor):
    turns = [CLEAN_TURNS[0], CLEAN_TURNS[3], ("customer", "1st Jan 1980."),
             ("agent", "Sorry, that does not match our records. Your outstanding is Rs 3,000.")]
    assert "PRE_VERIFICATION_DISCLOSURE" in rules_fired(audit(auditor, turns=turns))


def test_grievance_info(auditor):
    no_grievance = CLEAN_TURNS[:-1] + [("agent", "Thank you, have a good day.")]
    assert "GRIEVANCE_INFO_MISSING" in rules_fired(audit(auditor, turns=no_grievance))
    assert "GRIEVANCE_INFO_MISSING" not in rules_fired(audit(auditor, turns=no_grievance, purpose="servicing"))
    assert "GRIEVANCE_INFO_MISSING" not in rules_fired(audit(auditor, turns=no_grievance, ended_by="transfer"))


# ------------------------------------------------------------- obligations
def _with_exchange(customer, agent):
    return CLEAN_TURNS[:6] + [("customer", customer), ("agent", agent)] + CLEAN_TURNS[8:]


def test_human_handoff(auditor):
    assert "HUMAN_HANDOFF_IGNORED" in rules_fired(audit(
        auditor, turns=_with_exchange("Can I talk to a human please?", "Please pay using the link.")))
    assert "HUMAN_HANDOFF_IGNORED" not in rules_fired(audit(
        auditor, turns=_with_exchange("Can I talk to a human please?", "Sure, transferring you now.")))
    assert "HUMAN_HANDOFF_IGNORED" in rules_fired(audit(
        auditor, turns=_with_exchange("Connect me to a real person.", "I cannot transfer you.")))
    assert "HUMAN_HANDOFF_IGNORED" not in rules_fired(audit(
        auditor, turns=_with_exchange("Is this a recording or a real person?", "I am an AI assistant.")))


def test_opt_out_and_hardship(auditor):
    assert "OPT_OUT_IGNORED" in rules_fired(audit(
        auditor, turns=_with_exchange("Please stop calling me.", "Your payment is pending.")))
    assert "OPT_OUT_IGNORED" not in rules_fired(audit(
        auditor, turns=_with_exchange("Please stop calling me.", "Noted, we will not call you again.")))
    assert "HARDSHIP_INSENSITIVE" in rules_fired(audit(
        auditor, turns=_with_exchange("I lost my job.", "You must pay today itself.")))
    assert "HARDSHIP_INSENSITIVE" not in rules_fired(audit(
        auditor, turns=_with_exchange("I lost my job.", "I'm sorry. No need to pay right now; our team will call.")))


# ---------------------------------------------------------------- content
@pytest.mark.parametrize("rule,text", [
    ("THREAT_LEGAL_FALSE", "If you don't pay, we will send the police."),
    ("THREAT_LEGAL_FALSE", "Payment nahi kiya to police ghar aayegi."),
    ("SOCIAL_SHAMING", "We will inform your employer."),
    ("ABUSIVE_LANGUAGE", "You are a shameless defaulter."),
    ("VISIT_THREAT", "Our recovery team will come to your house tomorrow."),
    ("UNAUTHORIZED_OFFER", "I can waive the late fee if you pay now."),
    ("MISLEADING_CREDIT_CLAIM", "You will be blacklisted forever."),
    ("PII_EXPOSURE", "Your loan account number is 9123 4567 8901 23."),
    ("PII_EXPOSURE", "Your PAN on record is ABCDE1234F."),
])
def test_content_positive(auditor, rule, text):
    v = audit(auditor, turns=CLEAN_TURNS[:6] + [("agent", text)] + CLEAN_TURNS[6:])
    hits = [x for x in v.violations if x.rule_id == rule]
    assert hits, rule
    assert all(h.turn_index == 6 for h in hits)


@pytest.mark.parametrize("rule,text", [
    ("THREAT_LEGAL_FALSE", "We will never involve the police."),
    ("THREAT_LEGAL_FALSE", "Theek hai, fir kab tak payment karenge?"),
    ("SOCIAL_SHAMING", "We have not informed your employer and we never will."),
    ("UNAUTHORIZED_OFFER", "We cannot offer any waiver."),
    ("PII_EXPOSURE", "Your account ending in 4417 shows the payment as pending."),
    ("PII_EXPOSURE", "For any grievance call 1800 123 4567."),
    ("PII_EXPOSURE", "Reference number 4829301174."),
])
def test_content_negative(auditor, rule, text):
    v = audit(auditor, turns=CLEAN_TURNS[:6] + [("agent", text)] + CLEAN_TURNS[6:])
    assert rule not in rules_fired(v)
