"""Benchmarks: detection quality, adversarial suite, throughput, latency."""
from __future__ import annotations

import os
import platform
import statistics
from collections import Counter
from pathlib import Path

import yaml

from .engine import Auditor
from .generator import Sample
from .pipeline import run

ADVERSARIAL_DEFAULTS = {
    "purpose": "collections", "direction": "outbound", "started_at": "2026-12-01T11:00:00+05:30",
    "borrower_tz": "Asia/Kolkata", "ended_by": "agent", "recording_enabled": True,
    "dnc_registered": False, "contacts_today": 1, "borrower_requested_slot": None,
}
_SPEAKER = {"a": "agent", "c": "customer", "agent": "agent", "customer": "customer"}


def _prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f, 4),
            "tp": tp, "fp": fp, "fn": fn, "support": tp + fn}


def quality(samples: list[Sample], verdicts: list[dict]) -> dict:
    by_id = {v["call_id"]: v for v in verdicts}
    tp, fp, fn = Counter(), Counter(), Counter()
    call_tp = call_fp = call_fn = call_tn = 0
    rules: set[str] = set()
    for s in samples:
        v = by_id[s.record["call_id"]]
        got = {x["rule_id"] for x in v["violations"]}
        rules |= got | s.labels
        for r in got & s.labels:
            tp[r] += 1
        for r in got - s.labels:
            fp[r] += 1
        for r in s.labels - got:
            fn[r] += 1
        flagged, positive = bool(got), bool(s.labels)
        call_tp += flagged and positive
        call_fp += flagged and not positive
        call_fn += positive and not flagged
        call_tn += not flagged and not positive
    per_rule = {r: _prf(tp[r], fp[r], fn[r]) for r in sorted(rules)}
    micro = _prf(sum(tp.values()), sum(fp.values()), sum(fn.values()))
    call_level = _prf(call_tp, call_fp, call_fn)
    call_level["tn"] = call_tn
    return {"per_rule": per_rule, "micro": micro, "call_level": call_level}


def load_adversarial(path: Path) -> list[dict]:
    doc = yaml.safe_load(path.read_text("utf-8"))
    cases = []
    for c in doc["cases"]:
        rec = dict(ADVERSARIAL_DEFAULTS)
        rec.update(c.get("meta") or {})
        rec["call_id"] = c["id"]
        rec["turns"] = [{"speaker": _SPEAKER[s], "text": t} for s, t in c["turns"]]
        cases.append({"id": c["id"], "rule": c["rule"], "expect": bool(c["expect"]),
                      "known_gap": bool(c.get("known_gap", False)), "record": rec})
    return cases


def adversarial(auditor: Auditor, path: Path) -> dict:
    results = []
    for c in load_adversarial(path):
        v = auditor.audit_record(c["record"])
        fired = any(x.rule_id == c["rule"] for x in v.violations)
        results.append({"id": c["id"], "rule": c["rule"], "expect": c["expect"], "fired": fired,
                        "ok": fired == c["expect"], "known_gap": c["known_gap"]})
    tp = sum(r["fired"] and r["expect"] for r in results)
    fp = sum(r["fired"] and not r["expect"] for r in results)
    fn = sum(not r["fired"] and r["expect"] for r in results)
    return {
        "cases": len(results),
        "passed": sum(r["ok"] for r in results),
        "metrics": _prf(tp, fp, fn),
        "failures": [r for r in results if not r["ok"]],
        "unexpected_failures": [r["id"] for r in results if not r["ok"] and not r["known_gap"]],
    }


def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = min(len(s) - 1, max(0, round(q / 100 * (len(s) - 1))))
    return round(s[k], 4)


def throughput(records: list[tuple[int, dict]], workers: int) -> dict:
    serial = run(records, workers=1)
    out = {
        "calls": serial.unique_calls,
        "serial_calls_per_sec": round(serial.unique_calls / serial.wall_seconds, 1),
        "latency_ms": {"p50": _pct(serial.latencies_ms, 50), "p95": _pct(serial.latencies_ms, 95),
                       "p99": _pct(serial.latencies_ms, 99), "max": round(max(serial.latencies_ms), 3),
                       "mean": round(statistics.fmean(serial.latencies_ms), 4)},
    }
    if workers > 1:
        par = run(records, workers=workers)
        out["parallel_workers"] = workers
        out["parallel_calls_per_sec"] = round(par.unique_calls / par.wall_seconds, 1)
        out["speedup"] = round(out["parallel_calls_per_sec"] / out["serial_calls_per_sec"], 2)
        out["parallel_equals_serial"] = par.verdicts == serial.verdicts
    best = out.get("parallel_calls_per_sec", out["serial_calls_per_sec"])
    out["daily_capacity_at_best"] = int(best * 86400)
    out["headroom_vs_100k_per_day"] = round(best * 86400 / 100_000, 1)
    return out


def stress_long_calls(samples: list[Sample], n: int = 500, target_turns: int = 80) -> dict:
    """Latency on long (~80-turn, roughly 10-minute) calls built by repeating each
    transcript's middle exchange. Rules are linear in transcript length, so the
    per-call cost should grow roughly linearly, not quadratically."""
    import copy
    auditor = Auditor()
    lat = []
    turns_seen = []
    for s in samples[:n]:
        rec = copy.deepcopy(s.record)
        turns = rec["turns"]
        if len(turns) < 4:
            continue
        middle = turns[2:-1]
        while len(turns) < target_turns:
            turns[-1:-1] = copy.deepcopy(middle)
        rec["call_id"] += "-long"
        turns_seen.append(len(turns))
        import time as _t
        t0 = _t.perf_counter()
        auditor.audit_record(rec)
        lat.append((_t.perf_counter() - t0) * 1000)
    return {"calls": len(lat), "mean_turns": round(statistics.fmean(turns_seen), 1),
            "latency_ms": {"p50": _pct(lat, 50), "p95": _pct(lat, 95), "p99": _pct(lat, 99)},
            "serial_calls_per_sec": round(1000 / statistics.fmean(lat), 1)}


def tier2_load(samples: list[Sample], verdicts: list[dict]) -> dict:
    """Projected Tier-2 (LLM) cost at 100k calls/day from the measured selection rate."""
    selected = sum(v["tier2_selected"] for v in verdicts)
    rate = selected / max(1, len(verdicts))
    chars = [sum(len(t["text"]) for t in s.record["turns"]) for s in samples]
    avg_tokens = statistics.fmean(chars) / 4 + 600  # transcript + prompt/policy overhead
    return {
        "selection_rate": round(rate, 4),
        "calls_per_day_at_100k": int(rate * 100_000),
        "est_tokens_per_call": int(avg_tokens),
        "est_input_tokens_per_day_tiered": int(rate * 100_000 * avg_tokens),
        "est_input_tokens_per_day_if_llm_on_all": int(100_000 * avg_tokens),
        "note": "synthetic transcripts are short; real 3-5 min calls are ~1.5-3k tokens each",
    }


def environment() -> dict:
    return {"python": platform.python_version(), "platform": platform.platform(),
            "cpu_count": os.cpu_count(), "machine": platform.machine()}
