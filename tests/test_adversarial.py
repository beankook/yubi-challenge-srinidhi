"""Held-out adversarial suite (data/adversarial_cases.yaml).

Every case must behave as expected, except cases marked known_gap, which
are strict xfails: if a change starts catching one, the test fails until
the YAML is updated, so the documented gap list can never go stale.
"""
import json
from pathlib import Path

import pytest

from voiceaudit.bench import load_adversarial
from voiceaudit.cli import main
from voiceaudit.generator import generate

CASES = load_adversarial(Path(__file__).resolve().parents[1] / "data" / "adversarial_cases.yaml")


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_adversarial_case(auditor, case):
    if case["known_gap"]:
        pytest.xfail("documented known gap (Tier-2 territory)")
    v = auditor.audit_record(case["record"])
    fired = any(x.rule_id == case["rule"] for x in v.violations)
    assert fired == case["expect"], [x.to_dict() for x in v.violations]


@pytest.mark.parametrize("case", [c for c in CASES if c["known_gap"]], ids=lambda c: c["id"])
def test_known_gaps_are_still_gaps(auditor, case):
    v = auditor.audit_record(case["record"])
    fired = any(x.rule_id == case["rule"] for x in v.violations)
    assert fired != case["expect"], "gap is now caught: remove known_gap from the YAML"


def test_generator_is_seeded():
    a = [s.record for s in generate(50, seed=5)]
    b = [s.record for s in generate(50, seed=5)]
    c = [s.record for s in generate(50, seed=6)]
    assert a == b and a != c


def test_cli_demo_end_to_end(tmp_path, monkeypatch):
    monkeypatch.chdir(Path(__file__).resolve().parents[1])
    rc = main(["demo", "--n", "300", "--out", str(tmp_path), "--workers", "1", "--bench-n", "300"])
    assert rc == 0
    for f in ("calls.jsonl", "labels.jsonl", "verdicts.jsonl", "summary.json", "benchmarks.json", "report.html"):
        assert (tmp_path / f).exists(), f
    bench = json.loads((tmp_path / "benchmarks.json").read_text())
    assert bench["adversarial"]["unexpected_failures"] == []
    verdicts = [json.loads(x) for x in (tmp_path / "verdicts.jsonl").read_text().splitlines()]
    # 300 generated calls + 7 malformed fault records; 15 redelivered duplicates collapse.
    assert len(verdicts) == 307 and len({v["call_id"] for v in verdicts}) == 307
    assert sum(v["status"] == "UNAUDITABLE" for v in verdicts) == 7
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["duplicates_skipped"] == 15 and summary["duplicate_conflicts"] == 5
