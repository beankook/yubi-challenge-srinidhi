from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from voiceaudit import Auditor, load_policy  # noqa: E402

BASE = {
    "call_id": "t-1",
    "agent_id": "voicebot-test",
    "purpose": "collections",
    "direction": "outbound",
    "started_at": "2026-12-01T11:00:00+05:30",
    "borrower_tz": "Asia/Kolkata",
    "ended_by": "agent",
    "recording_enabled": True,
    "dnc_registered": False,
    "contacts_today": 1,
    "borrower_requested_slot": None,
    "turns": [],
}

# A fully compliant collections conversation.
CLEAN_TURNS = [
    ("agent", "Hello, this is Aria, an AI assistant calling from Kaveri Credit. This call is recorded."),
    ("agent", "Am I speaking with Ravi Kumar?"),
    ("customer", "Yes, speaking."),
    ("agent", "For verification, could you please tell me your date of birth?"),
    ("customer", "It's 14th March 1991."),
    ("agent", "Thank you for verifying. Your EMI of Rs 4,500 on your personal loan is overdue by 12 days."),
    ("customer", "I'll pay by Friday."),
    ("agent", "Thank you, I have noted your commitment. You can pay through the app."),
    ("agent", "If you have any complaint, you can reach our grievance officer at 1800 123 4567. Thank you."),
]


def make_call(turns=None, **meta) -> dict:
    rec = copy.deepcopy(BASE)
    rec.update(meta)
    src = CLEAN_TURNS if turns is None else turns
    rec["turns"] = [{"speaker": s, "text": t, "t": float(i)} for i, (s, t) in enumerate(src)]
    return rec


def rules_fired(verdict) -> set[str]:
    return {v.rule_id for v in verdict.violations}


@pytest.fixture(scope="session")
def auditor() -> Auditor:
    return Auditor(load_policy())


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT
