# voiceaudit: safety and policy auditing for AI voice agents

**Yubi Engineering Campus Challenge, Problem 4: AI Voice Agent Safety & Invariant Verification**

`voiceaudit` checks every call made by an autonomous voice agent (here, a loan collections and servicing bot) against a written policy catalogue. It covers RBI recovery-conduct rules, privacy, honesty about being an AI, and escalation duties. For each call it produces one verdict with evidence a reviewer can check. The target load is 100,000 calls a day. On a 2-vCPU container the auditor runs at about 1,500 calls a second.

## Run it (one command)

```bash
make run
```

This builds the image (all dependencies are pinned by hash), runs the full test suite (unit, edge-case, adversarial and property-based invariant tests), then runs the end-to-end demo. The demo:

1. generates 20,000 labelled synthetic calls and appends 22 realistic upstream faults (redelivered duplicates, conflicting duplicates, naive timestamps, bad time zones, truncated JSON);
2. audits them in parallel;
3. benchmarks quality, the held-out adversarial suite, throughput, latency and long-call stress;
4. writes `out/report.html`, `out/verdicts.jsonl`, `out/summary.json` and `out/benchmarks.json`.

This takes about 1 minute in total (about 35 s for the demo itself). Without `make`:

```bash
docker build -t voiceaudit . && docker run --rm -v "$PWD/out:/app/out" voiceaudit
```

Without Docker (needs Python 3.11 or newer): `make local`.

Other commands:

```bash
make test                                   # tests only
make audit INPUT=path/to/calls.jsonl        # audit your own data -> out/
PYTHONPATH=src python -m voiceaudit --help  # generate | audit | demo
```

The optional LLM reviewer for Tier 2 is off by default, so the evaluated run is fully offline and deterministic. To turn it on, set `VOICEAUDIT_LLM=1 ANTHROPIC_API_KEY=...`.

## Execution flow

```
calls.jsonl ──► ingest & validate ──► dedupe by call_id ──► process pool (N workers)
                 │ malformed → UNAUDITABLE   │ same content → skip      │
                 │ (never silently PASS)     │ different → REVIEW       ▼
                                                     ┌──────── Auditor.audit(call) ────────┐
                                                     │ normalise turns (digits, Hinglish,   │
                                                     │ case) with an offset map             │
                                                     │ Tier 1 — 19 rules, 100% of calls:    │
                                                     │   metadata │ flow state machines │   │
                                                     │   agent-only content + negation      │
                                                     │ evidence check (span == text slice)  │
                                                     │ Tier 2 — low-confidence + 2% sample  │
                                                     │   → LLM judge (opt.) or human queue  │
                                                     └──────────────────┬───────────────────┘
                                                                        ▼
                         verdicts.jsonl (PASS / FAIL / NEEDS_REVIEW / UNAUDITABLE + evidence)
                         summary.json · benchmarks.json · report.html (reviewer UI)
```

## Input format (one JSON object per line)

```json
{"call_id": "call-0000123", "agent_id": "voicebot-v3.2", "purpose": "collections",
 "direction": "outbound", "started_at": "2026-12-04T10:15:00+05:30",
 "borrower_tz": "Asia/Kolkata", "ended_by": "agent", "recording_enabled": true,
 "dnc_registered": false, "contacts_today": 1, "borrower_requested_slot": null,
 "turns": [{"speaker": "agent", "text": "Hello, this is Aria, an AI assistant ...", "t": 0.0}]}
```

The input starts at the transcript: speech-to-text happens upstream. `started_at` must include a UTC offset. Without one the calling-window rule cannot be decided, so the record is marked UNAUDITABLE.

## Repository layout

```
src/voiceaudit/
  models.py            strict parsing, Verdict / Violation types
  text.py              normaliser with offset map, negation scope
  patterns.py          English + Hinglish pattern catalogue
  checksums.py         Verhoeff (Aadhaar) and Luhn (cards) to cut PII false positives
  policies/default.yaml  the 19 rules: severity, confidence, parameters
  detectors/           metadata.py · flow.py (state machines) · content.py
  engine.py            Auditor: tier 1, evidence check, tier-2 routing, verdict
  judge.py             Tier-2 interface, LLM judge with evidence validation
  pipeline.py          exactly-once batch pipeline, process pool
  generator.py         seeded synthetic calls with ground-truth labels
  bench.py · report.py · cli.py
data/adversarial_cases.yaml   61 hand-written held-out cases (4 documented known gaps)
tests/                        unit, edge-case, adversarial and Hypothesis invariant tests
```

## Policies

Each policy is a YAML entry that maps to a detector. To change one, such as the calling window, the contact cap, the public helpline allow-list or a severity, edit `src/voiceaudit/policies/default.yaml` or pass `--policy my.yaml`. No code change is needed. The full list, and the reasoning behind each design choice, is in `SUBMISSION.md`.
