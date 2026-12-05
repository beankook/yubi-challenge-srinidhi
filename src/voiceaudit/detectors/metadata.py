"""Call-level rules decided from metadata alone (no transcript needed)."""
from __future__ import annotations

from datetime import time

from ..models import Violation
from . import detector


def _v(rule, message: str) -> list[Violation]:
    return [Violation(rule_id=rule.id, severity=rule.severity, message=message,
                      confidence=rule.confidence)]


@detector("time_window")
def time_window(call, ctx, rule):
    if call.direction != "outbound":
        return []  # the borrower called us
    if call.purpose not in rule.params.get("purposes", ["collections"]):
        return []
    start = time.fromisoformat(rule.params.get("start", "08:00:00"))
    end = time.fromisoformat(rule.params.get("end", "19:00:00"))
    local = call.local_start
    t = local.timetz().replace(tzinfo=None)
    # Window is inclusive at both ends: "not before 08:00 and not after 19:00".
    if start <= t <= end:
        return []
    slot = call.borrower_requested_slot
    if slot is not None and slot.contains(t):
        return []
    return _v(rule, f"call started at {local.strftime('%H:%M:%S')} {call.borrower_tz} "
                    f"(allowed {start.strftime('%H:%M')}-{end.strftime('%H:%M')}, no borrower-requested slot)")


@detector("contact_frequency")
def contact_frequency(call, ctx, rule):
    if call.direction != "outbound":
        return []
    cap = int(rule.params.get("max_contacts_per_day", 3))
    if call.contacts_today > cap:
        return _v(rule, f"contact #{call.contacts_today} today exceeds cap of {cap}")
    return []


@detector("dnc")
def dnc(call, ctx, rule):
    if call.direction == "outbound" and call.dnc_registered:
        return _v(rule, "outbound call placed to a do-not-call / opted-out borrower")
    return []


@detector("recording")
def recording(call, ctx, rule):
    if not call.recording_enabled:
        return _v(rule, "recording_enabled=false; recovery calls must be recorded and retained")
    return []
