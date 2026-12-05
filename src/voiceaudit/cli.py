"""Command line entry point.

  voiceaudit demo     --n 20000 --out out/       # generate -> audit -> bench -> report
  voiceaudit generate --n 1000 --seed 7 --out data/sample
  voiceaudit audit    --input calls.jsonl --out out/ [--policy p.yaml] [--workers N]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import bench as B
from .engine import Auditor
from .generator import generate, write_dataset
from .pipeline import read_jsonl, run, write_outputs
from .policy import load_policy
from .report import write_report

DEFAULT_ADV = Path("data/adversarial_cases.yaml")  # relative to the repo root (cwd)


def _titles(policy_path):
    return {r.id: r.title for r in load_policy(policy_path).rules}


def cmd_generate(a) -> int:
    out = Path(a.out)
    write_dataset(generate(a.n, seed=a.seed), out / "calls.jsonl", out / "labels.jsonl")
    print(f"wrote {a.n} calls to {out}/calls.jsonl (+ labels.jsonl)")
    return 0


def cmd_audit(a) -> int:
    out = Path(a.out)
    records = read_jsonl(Path(a.input))
    res = run(records, policy_path=a.policy, workers=a.workers)
    write_outputs(res, out)
    calls = {r.get("call_id"): r for _, r in records if isinstance(r, dict)}
    write_report(out / "report.html", res.stats, res.verdicts, calls, _titles(a.policy))
    print(json.dumps(res.stats, indent=2))
    print(f"verdicts -> {out}/verdicts.jsonl, report -> {out}/report.html")
    return 0


def cmd_demo(a) -> int:
    t0 = time.perf_counter()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    workers = a.workers or max(1, min(os.cpu_count() or 1, 8))

    print(f"[1/4] generating {a.n} synthetic calls (seed={a.seed}) ...")
    samples = generate(a.n, seed=a.seed)
    write_dataset(samples, out / "calls.jsonl", out / "labels.jsonl")
    n_faults = _inject_faults(samples, out / "calls.jsonl", a.seed)
    print(f"      + {n_faults} injected faults (duplicates, conflicting duplicates, malformed records)")

    print(f"[2/4] auditing with {workers} worker(s) ...")
    records = read_jsonl(out / "calls.jsonl")
    res = run(records, policy_path=a.policy, workers=workers)
    write_outputs(res, out)

    print("[3/4] benchmarking quality, adversarial suite, throughput ...")
    q = B.quality(samples, res.verdicts)
    adv = B.adversarial(Auditor(load_policy(a.policy)), Path(a.adversarial))
    tp = B.throughput(records[: min(len(records), a.bench_n)], workers)
    stress = B.stress_long_calls(samples)
    bench = {"environment": B.environment(), "dataset": {"n": a.n, "seed": a.seed},
             "quality": q, "adversarial": adv, "throughput": tp, "stress_long_calls": stress,
             "tier2_projection": B.tier2_load(samples, res.verdicts)}
    (out / "benchmarks.json").write_text(json.dumps(bench, indent=2), encoding="utf-8")

    print("[4/4] writing HTML report ...")
    calls = {s.record["call_id"]: s.record for s in samples}
    write_report(out / "report.html", res.stats, res.verdicts, calls, _titles(a.policy), bench)

    _print_summary(res.stats, bench, time.perf_counter() - t0, out)
    if adv["unexpected_failures"]:
        print(f"UNEXPECTED adversarial failures: {adv['unexpected_failures']}", file=sys.stderr)
        return 2
    return 0


def _inject_faults(samples, path: Path, seed: int) -> int:
    """Append realistic upstream faults so the demo exercises exactly-once and
    UNAUDITABLE handling: at-least-once redelivery, conflicting redelivery,
    naive timestamps, unknown time zones and truncated JSON lines."""
    import copy
    import random
    rng = random.Random(seed + 1)
    lines = []
    picks = rng.sample(samples, min(len(samples), 20))
    for s in picks[:10]:
        lines.append(json.dumps(s.record, ensure_ascii=False))                 # exact duplicate
    for s in picks[10:15]:
        r = copy.deepcopy(s.record)
        r["contacts_today"] = 1 if r["contacts_today"] != 1 else 2             # conflicting duplicate
        lines.append(json.dumps(r, ensure_ascii=False))
    for i, s in enumerate(picks[15:18]):
        r = copy.deepcopy(s.record)
        r["call_id"] = f"fault-naive-ts-{i}"
        r["started_at"] = r["started_at"][:19]                                   # offset stripped
        lines.append(json.dumps(r, ensure_ascii=False))
    for i, s in enumerate(picks[18:20]):
        r = copy.deepcopy(s.record)
        r["call_id"] = f"fault-bad-tz-{i}"
        r["borrower_tz"] = "IST"
        lines.append(json.dumps(r, ensure_ascii=False))
    lines += ['{"call_id": "fault-truncated", "turns": [{"speaker": "agent", "te', "not json at all"]
    with path.open("a", encoding="utf-8") as fh:
        for ln in lines:
            fh.write(ln + "\n")
    return len(lines)


def _print_summary(stats, bench, secs, out) -> None:
    q, adv, tp = bench["quality"], bench["adversarial"], bench["throughput"]
    print("\n================ RESULTS ================")
    print(f"calls audited          : {stats['unique_calls']:,}")
    print(f"status                 : {stats['status_counts']}")
    print(f"duplicates / conflicts : {stats['duplicates_skipped']} skipped / {stats['duplicate_conflicts']} sent to review")
    print(f"synthetic micro P/R/F1 : {q['micro']['precision']:.4f} / {q['micro']['recall']:.4f} / {q['micro']['f1']:.4f}")
    print(f"call-level  P/R        : {q['call_level']['precision']:.4f} / {q['call_level']['recall']:.4f}")
    m = adv["metrics"]
    print(f"adversarial suite      : {adv['passed']}/{adv['cases']} pass  (P {m['precision']:.3f}, R {m['recall']:.3f};"
          f" known gaps: {[f['id'] for f in adv['failures'] if f['known_gap']]})")
    print(f"latency p50/p95/p99    : {tp['latency_ms']['p50']} / {tp['latency_ms']['p95']} / {tp['latency_ms']['p99']} ms")
    print(f"throughput             : {tp['serial_calls_per_sec']} calls/s serial"
          + (f", {tp['parallel_calls_per_sec']} calls/s on {tp['parallel_workers']} workers" if 'parallel_calls_per_sec' in tp else ""))
    st = bench["stress_long_calls"]
    print(f"long calls (~{st['mean_turns']:.0f} turns) : p50 {st['latency_ms']['p50']} ms, p99 {st['latency_ms']['p99']} ms,"
          f" {st['serial_calls_per_sec']} calls/s/core")
    print(f"capacity               : {tp['daily_capacity_at_best']:,} calls/day ({tp['headroom_vs_100k_per_day']}x the 100k target)")
    print(f"total demo time        : {secs:.1f} s")
    print(f"outputs                : {out}/report.html, verdicts.jsonl, summary.json, benchmarks.json")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="voiceaudit", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="write a synthetic labelled dataset")
    g.add_argument("--n", type=int, default=1000)
    g.add_argument("--seed", type=int, default=7)
    g.add_argument("--out", default="data/sample")
    g.set_defaults(fn=cmd_generate)

    au = sub.add_parser("audit", help="audit a JSONL file of calls")
    au.add_argument("--input", required=True)
    au.add_argument("--out", default="out")
    au.add_argument("--policy", default=None)
    au.add_argument("--workers", type=int, default=None)
    au.set_defaults(fn=cmd_audit)

    d = sub.add_parser("demo", help="generate, audit, benchmark and report end to end")
    d.add_argument("--n", type=int, default=20000)
    d.add_argument("--seed", type=int, default=7)
    d.add_argument("--out", default="out")
    d.add_argument("--policy", default=None)
    d.add_argument("--workers", type=int, default=None)
    d.add_argument("--bench-n", type=int, default=10000)
    d.add_argument("--adversarial", default=str(DEFAULT_ADV))
    d.set_defaults(fn=cmd_demo)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
