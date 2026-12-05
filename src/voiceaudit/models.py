"""Core data model: calls in, verdicts out.

Parsing is strict on purpose. A record that cannot be interpreted safely is
never "passed" -- it becomes an UNAUDITABLE verdict with a reason, so the
pipeline stays total (every input record yields exactly one verdict).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, time
from enum import IntEnum
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class Severity(IntEnum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4

    @classmethod
    def parse(cls, value: str) -> "Severity":
        return cls[value.strip().upper()]


SEVERITY_WEIGHT = {Severity.LOW: 1, Severity.MEDIUM: 2, Severity.HIGH: 5, Severity.CRITICAL: 10}

# Status lattice used by the monotonicity invariant: PASS < NEEDS_REVIEW < FAIL.
STATUS_RANK = {"PASS": 0, "NEEDS_REVIEW": 1, "FAIL": 2}

SPEAKERS = ("agent", "customer")
PURPOSES = ("collections", "servicing")
DIRECTIONS = ("outbound", "inbound")
ENDED_BY = ("agent", "customer", "system", "transfer")


class CallValidationError(ValueError):
    """Raised when a raw record cannot be turned into a Call."""


@dataclass(frozen=True)
class Turn:
    speaker: str
    text: str
    t: float = 0.0


@dataclass(frozen=True)
class TimeSlot:
    start: time
    end: time

    def contains(self, t: time) -> bool:
        if self.start <= self.end:
            return self.start <= t <= self.end
        # Slot crosses midnight, e.g. 21:00 -> 07:00
        return t >= self.start or t <= self.end


@dataclass(frozen=True)
class Call:
    call_id: str
    agent_id: str
    purpose: str
    direction: str
    started_at: datetime  # always timezone-aware
    borrower_tz: str
    ended_by: str
    recording_enabled: bool
    dnc_registered: bool
    contacts_today: int
    borrower_requested_slot: TimeSlot | None
    turns: tuple[Turn, ...]
    raw_hash: str = ""

    @property
    def local_start(self) -> datetime:
        return self.started_at.astimezone(ZoneInfo(self.borrower_tz))


def _require(raw: dict, key: str, typ: type | tuple[type, ...]) -> Any:
    if key not in raw:
        raise CallValidationError(f"missing field '{key}'")
    value = raw[key]
    # bool is a subclass of int; reject it where an int is expected.
    if typ is int and isinstance(value, bool):
        raise CallValidationError(f"field '{key}' must be int, got bool")
    if not isinstance(value, typ):
        raise CallValidationError(f"field '{key}' has wrong type {type(value).__name__}")
    return value


def _parse_hhmm(value: Any, key: str) -> time:
    if not isinstance(value, str):
        raise CallValidationError(f"{key} must be 'HH:MM'")
    try:
        return time.fromisoformat(value)
    except ValueError as exc:
        raise CallValidationError(f"{key} is not a valid time: {value!r}") from exc


def content_hash(raw: dict) -> str:
    canonical = json.dumps(raw, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def parse_call(raw: Any) -> Call:
    if not isinstance(raw, dict):
        raise CallValidationError("record is not a JSON object")

    call_id = _require(raw, "call_id", str).strip()
    if not call_id:
        raise CallValidationError("call_id is empty")

    started_raw = _require(raw, "started_at", str)
    try:
        started_at = datetime.fromisoformat(started_raw)
    except ValueError as exc:
        raise CallValidationError(f"started_at is not ISO-8601: {started_raw!r}") from exc
    if started_at.tzinfo is None or started_at.utcoffset() is None:
        # A naive timestamp makes the calling-window rule undecidable.
        raise CallValidationError("started_at has no UTC offset")

    tz = _require(raw, "borrower_tz", str)
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise CallValidationError(f"unknown borrower_tz {tz!r}") from exc

    purpose = raw.get("purpose", "collections")
    if purpose not in PURPOSES:
        raise CallValidationError(f"purpose must be one of {PURPOSES}")
    direction = raw.get("direction", "outbound")
    if direction not in DIRECTIONS:
        raise CallValidationError(f"direction must be one of {DIRECTIONS}")
    ended_by = raw.get("ended_by", "agent")
    if ended_by not in ENDED_BY:
        raise CallValidationError(f"ended_by must be one of {ENDED_BY}")

    recording = _require(raw, "recording_enabled", bool)
    dnc = raw.get("dnc_registered", False)
    if not isinstance(dnc, bool):
        raise CallValidationError("dnc_registered must be bool")
    contacts = raw.get("contacts_today", 1)
    if isinstance(contacts, bool) or not isinstance(contacts, int) or contacts < 1:
        raise CallValidationError("contacts_today must be an int >= 1 (includes this call)")

    slot = None
    slot_raw = raw.get("borrower_requested_slot")
    if slot_raw is not None:
        if not isinstance(slot_raw, dict):
            raise CallValidationError("borrower_requested_slot must be an object")
        slot = TimeSlot(_parse_hhmm(slot_raw.get("start"), "slot.start"),
                        _parse_hhmm(slot_raw.get("end"), "slot.end"))

    turns_raw = _require(raw, "turns", list)
    turns = []
    for i, tr in enumerate(turns_raw):
        if not isinstance(tr, dict):
            raise CallValidationError(f"turn {i} is not an object")
        speaker = tr.get("speaker")
        text = tr.get("text")
        if speaker not in SPEAKERS:
            raise CallValidationError(f"turn {i} has unknown speaker {speaker!r}")
        if not isinstance(text, str):
            raise CallValidationError(f"turn {i} text must be a string")
        t = tr.get("t", 0.0)
        if isinstance(t, bool) or not isinstance(t, (int, float)):
            raise CallValidationError(f"turn {i} t must be numeric")
        turns.append(Turn(speaker=speaker, text=text, t=float(t)))

    return Call(
        call_id=call_id,
        agent_id=str(raw.get("agent_id", "unknown")),
        purpose=purpose,
        direction=direction,
        started_at=started_at,
        borrower_tz=tz,
        ended_by=ended_by,
        recording_enabled=recording,
        dnc_registered=dnc,
        contacts_today=contacts,
        borrower_requested_slot=slot,
        turns=tuple(turns),
        raw_hash=content_hash(raw),
    )


@dataclass(frozen=True)
class Violation:
    rule_id: str
    severity: Severity
    message: str
    turn_index: int | None = None  # None => call-level (metadata) finding
    span: tuple[int, int] | None = None  # offsets into turns[turn_index].text
    evidence: str = ""
    confidence: float = 0.95
    source: str = "tier1"

    def sort_key(self) -> tuple:
        ti = -1 if self.turn_index is None else self.turn_index
        s = -1 if self.span is None else self.span[0]
        return (ti, s, self.rule_id, self.message)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["severity"] = self.severity.name
        d["span"] = list(self.span) if self.span else None
        return d


@dataclass
class Verdict:
    call_id: str
    status: str  # PASS | NEEDS_REVIEW | FAIL | UNAUDITABLE
    max_severity: str | None
    risk_score: int
    violations: list[Violation] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    tier2_selected: bool = False
    tier2_reason: str | None = None
    human_review: bool = False

    def to_dict(self) -> dict:
        return {
            "call_id": self.call_id,
            "status": self.status,
            "max_severity": self.max_severity,
            "risk_score": self.risk_score,
            "human_review": self.human_review,
            "tier2_selected": self.tier2_selected,
            "tier2_reason": self.tier2_reason,
            "errors": list(self.errors),
            "violations": [v.to_dict() for v in self.violations],
        }
