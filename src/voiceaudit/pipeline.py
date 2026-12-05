"""Batch pipeline: JSONL calls in -> JSONL verdicts + summary out.

Exactly-once semantics per call_id:
  * every input line produces a verdict for its call_id;
  * repeated identical records (retries / at-least-once delivery upstream)
    are audited once and counted as duplicates;
  * repeated call_ids with *different* content are a data-integrity problem,
    so that call is flagged for human review instead of silently picking one.

Work is fanned out over a process pool; output order is the order of first
appearance, independent of worker count (parallel == serial, tested).
"""
from __future__ import annotations

import json
import os
import time
from collections import Counter
from dataclasses import dataclass, field
from multiprocessing import get_context
from pathlib import Path
from typing import Iterable

from .engine import Auditor, unauditable
from .judge import judge_from_env
from .models import STATUS_RANK, Verdict, content_hash
from .policy import load_policy

_WORKER: Auditor | None = None


def _init_worker(policy_path: str | None) -> None:
    global _WORKER
    _WORKER = Auditor(load_policy(policy_path), judge_from_env())


def _audit_one(raw: dict) -> tuple[dict, float]:
    assert _WORKER is not None
    t0 = time.perf_counter()
    v = _WORKER.audit_record(raw)
    return v.to_dict(), (time.perf_counter() - t0) * 1000.0


@dataclass
class RunResult:
    verdicts: list[dict]
    latencies_ms: list[float]
    input_records: int
    unique_calls: int
    duplicates: int
    conflicts: int
    wall_seconds: float
    workers: int
    stats: dict = field(default_factory=dict)


def read_jsonl(path: Path) -> list[tuple[int, object]]:
    """Returns (line_no, parsed-or-error) for every non-blank line."""
    out = []
    with path.open("r", encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                out.append((n, json.loads(line)))
            except json.JSONDecodeError as exc:
                out.append((n, ValueError(f"line {n}: invalid JSON ({exc.msg})")))
    return out


def run(records: Iterable[tuple[int, object]], policy_path: str | None = None,
        workers: int | None = None, chunksize: int = 64) -> RunResult:
    t0 = time.perf_counter()
    records = list(records)
    order: list[str] = []           # call ids in first-appearance order
    first: dict[str, dict] = {}     # call id -> first raw record
    hashes: dict[str, str] = {}
    pre: dict[str, Verdict] = {}    # verdicts decided without auditing
    duplicates = conflicts = 0
    conflict_ids: set[str] = set()

    for line_no, rec in records:
        if isinstance(rec, Exception):
            cid = f"<line {line_no}>"
            order.append(cid)
            pre[cid] = unauditable(cid, str(rec))
            continue
        cid = rec.get("call_id") if isinstance(rec, dict) else None
        if not isinstance(cid, str) or not cid.strip():
            cid = f"<line {line_no}>"
            order.append(cid)
            pre[cid] = unauditable(cid, "invalid record: missing or empty call_id")
            continue
        h = content_hash(rec)
        if cid in first:
            duplicates += 1
            if hashes[cid] != h and cid not in conflict_ids:
                conflicts += 1
                conflict_ids.add(cid)
            continue
        first[cid] = rec
        hashes[cid] = h
        order.append(cid)

    to_audit = [first[c] for c in order if c in first]
    workers = workers or max(1, min(os.cpu_count() or 1, 8))
    results: list[tuple[dict, float]]
    if workers == 1 or len(to_audit) < 200:
        _init_worker(policy_path)
        results = [_audit_one(r) for r in to_audit]
        workers_used = 1
    else:
        ctx = get_context("spawn")  # same behaviour on macOS and Linux
        with ctx.Pool(workers, initializer=_init_worker, initargs=(policy_path,)) as pool:
            results = list(pool.imap(_audit_one, to_audit, chunksize=chunksize))
        workers_used = workers

    by_id = {d["call_id"]: (d, ms) for d, ms in results}
    verdicts: list[dict] = []
    latencies: list[float] = []
    for cid in order:
        if cid in pre:
            verdicts.append(pre[cid].to_dict())
            continue
        d, ms = by_id[cid]
        if cid in conflict_ids:
            d = dict(d)
            d["errors"] = d["errors"] + ["DUPLICATE_CONFLICT: call_id seen with different content"]
            d["human_review"] = True
            if d["status"] == "PASS":
                d["status"] = "NEEDS_REVIEW"
        verdicts.append(d)
        latencies.append(ms)

    res = RunResult(verdicts=verdicts, latencies_ms=latencies, input_records=len(records),
                    unique_calls=len(order), duplicates=duplicates, conflicts=conflicts,
                    wall_seconds=time.perf_counter() - t0, workers=workers_used)
    res.stats = summarize(res)
    return res


def summarize(res: RunResult) -> dict:
    status = Counter(v["status"] for v in res.verdicts)
    rules = Counter(x["rule_id"] for v in res.verdicts for x in v["violations"])
    sev = Counter(v["max_severity"] for v in res.verdicts if v["max_severity"])
    return {
        "input_records": res.input_records,
        "unique_calls": res.unique_calls,
        "duplicates_skipped": res.duplicates,
        "duplicate_conflicts": res.conflicts,
        "status_counts": dict(sorted(status.items(), key=lambda kv: STATUS_RANK.get(kv[0], 9))),
        "max_severity_counts": dict(sev),
        "violations_by_rule": dict(rules.most_common()),
        "human_review_queue": sum(1 for v in res.verdicts if v["human_review"]),
        "tier2_selected": sum(1 for v in res.verdicts if v["tier2_selected"]),
        "wall_seconds": round(res.wall_seconds, 3),
        "calls_per_second": round(res.unique_calls / res.wall_seconds, 1) if res.wall_seconds else None,
        "workers": res.workers,
    }


def write_outputs(res: RunResult, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "verdicts.jsonl").open("w", encoding="utf-8") as fh:
        for v in res.verdicts:
            fh.write(json.dumps(v, ensure_ascii=False) + "\n")
    (out_dir / "summary.json").write_text(json.dumps(res.stats, indent=2), encoding="utf-8")
