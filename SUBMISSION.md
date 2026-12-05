**Submission Header:** Problem 4 – AI Voice Agent Safety & Invariant Verification
**Candidate Name:** Srinidhi Sudarsan
**Institution & Roll Identifier:** College of Engineering, Guindy (Anna University) | 2023103001
**GitHub Repository Link:** https://github.com/beankook/yubi-challenge-srinidhi
**Target Commit Hash:** 588806e03258c5bf6658276165e84652e579ea95

## 1. Problem Definition
An AI collections bot makes 100k calls a day. One bad call (9 pm, a fake police threat, loan details told to a spouse) is a regulatory breach. Every call must be audited with cited evidence, and uninterpretable input must never PASS.

## 2. Solution Approach
1. Transcripts and metadata go in as JSONL. Each call gets exactly one verdict: PASS, FAIL, NEEDS_REVIEW or UNAUDITABLE.
2. Nineteen YAML policies, based on RBI recovery conduct (08:00–19:00 calling window in the borrower's local time, no intimidation or shaming, privacy, recording, grievance details) plus AI-disclosure and escalation duties.
3. Reviewers get a ranked HTML report with highlighted evidence.

**Trade-off:** deterministic Tier 1 on every call; LLM Tier 2 only on uncertain ones. Rules are cheap and reproducible but miss paraphrases; an LLM on 100k calls a day is costly and nondeterministic.

## 3. User Interface
`report.html`: overview cards, per-rule counts, review queue, expandable transcripts.

## 4. System Architecture & Technical Approach
**Formulation:** an audit is a pure, total function `verdict = f(call, policy)`. Status is the maximum over the lattice PASS < NEEDS_REVIEW < FAIL, and risk is the sum of severity weights, capped at 100.
- **Normaliser:** collapses spoken digits ("double four five…", "ek do teen", Devanagari) and maps every character back to its original offset.
- **Detectors** (pure functions):
  - *Metadata:* timezone-aware inclusive window, borrower-requested slots, inbound exemption.
  - *Flow state machines:* disclosure before verification or to a third party; obligations (human request → transfer within N agent turns).
  - *Agent-only content:* threats, shaming, abuse, unauthorised waivers, misleading credit claims.
- **Negation scope:** English negators reach five words forward, stopping at a clause break or new subject, so "if you don't pay we will call the police" fires and "we will never call the police" does not. Hindi negation is checked after the verb.
- **Personal data:** Verhoeff/Luhn checksums, account context, helpline allow-list.
- **Pipeline:** process pool with order-preserving `imap`.

## 5. Invariants & Edge Conditions
Checked by Hypothesis property tests:
1. **Total:** any input produces exactly one verdict and never throws.
2. **Deterministic:** the same input gives an identical verdict.
3. **Monotone:** adding a violating line never lowers status or risk.
4. **Evidence:** every reported span equals the turn text it points to.
5. **Attribution:** customer speech never creates an agent content violation.
6. **Fail-closed:** a crashing detector or judge produces NEEDS_REVIEW, never PASS.
7. **Exactly-once:** duplicates are collapsed, conflicting duplicates go to review, and parallel output equals serial output.
8. **Tier-2 safety:** the LLM can add findings or dispute them but never delete; quotes not found in an agent turn are rejected.

Targeted edges: 19:00:00 vs 19:00:01, UTC timestamps, daylight saving, third parties answering verification, Hinglish "fir" (= "then"), masked accounts, borrower hanging up.

## 6. Benchmarks
Environment: Docker, Python 3.11.11, 2 vCPU x86_64, 20,000 calls (seed 7), offline Tier 1.

| Metric | Result |
|---|---|
| Held-out adversarial suite | 57/61 pass, precision 1.00, recall 0.87 |
| Synthetic labelled set | P/R 1.00 (in-distribution upper bound) |
| Latency p50/p95/p99 | 0.88 / 1.43 / 1.69 ms |
| ~82-turn calls | p50 5.8 ms, p99 11.2 ms (linear in length) |
| Throughput | 1,067 calls/s serial, 1,573 calls/s on 2 workers (~1,350× the 100k/day target) |
| Tier-2 routing | 10.2% of synthetic calls, about 7.4M rather than 73M LLM tokens a day |
| `make run` total | about 1 minute (limit is 3 minutes) |

The synthetic score is optimistic (generator and patterns share phrasing). The separately written adversarial suite first scored 53/61 (recall 0.74); four general gaps were fixed, four paraphrases remain as strict xfails.

## 7. Trade-Offs & Scalability
- Patterns are explainable and fast but brittle to paraphrase; Tier 2 and the 2% random sample estimate misses.
- State machines are O(turns) per call but cannot see across calls (contact counts come from metadata).
- **At 10× (1M calls a day, ~12/s):** Tier 1 has headroom; bottlenecks become Tier-2 LLM cost, the human review queue, then single-file batch I/O.
- **Remediation:** Kafka partitioned by `call_id` with idempotent stateless consumers, batched LLM calls, distilling Tier-2 labels into a small multilingual classifier, confidence-ranked queues.

## 8. AI Assistance Audit Log
**Tools:** Claude Opus 5.5 (claude.ai) generated most of the code, tests and documentation from my problem framing.

**Flaws found by tests and benchmarks:**
1. The human-request pattern matched a bare "real person", so "Is this a recording or a real person?" produced 36 false positives. The fix was to require a request verb.
2. A global `lru_cache` on the normaliser inflated throughput because synthetic transcripts repeat. It was removed.
3. The first adversarial run exposed blind spots: Hinglish word order ("police aapke ghar aayegi"), "main unka beta", "clear the dues by today" and "zero effect". These were fixed with general patterns.
