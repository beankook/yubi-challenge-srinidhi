"""Policy catalogue loading and validation."""
from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from .models import Severity

DEFAULT_CONFIDENCE = 0.95


class PolicyError(ValueError):
    pass


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: Severity
    detector: str
    confidence: float = DEFAULT_CONFIDENCE
    enabled: bool = True
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Policy:
    version: str
    rules: tuple[Rule, ...]
    tier2_confidence_threshold: float
    tier2_sample_rate: float

    def rule(self, rule_id: str) -> Rule:
        for r in self.rules:
            if r.id == rule_id:
                return r
        raise KeyError(rule_id)

    @property
    def rule_ids(self) -> list[str]:
        return [r.id for r in self.rules]


def _parse(doc: dict) -> Policy:
    from .detectors import DETECTORS  # late import avoids a cycle

    if not isinstance(doc, dict) or "rules" not in doc:
        raise PolicyError("policy must be a mapping with a 'rules' list")
    rules: list[Rule] = []
    seen: set[str] = set()
    for i, r in enumerate(doc["rules"]):
        try:
            rid = r["id"]
            det = r["detector"]
            sev = Severity.parse(r["severity"])
        except (KeyError, TypeError) as exc:
            raise PolicyError(f"rule #{i} is missing id/detector/severity") from exc
        if rid in seen:
            raise PolicyError(f"duplicate rule id {rid}")
        if det not in DETECTORS:
            raise PolicyError(f"rule {rid}: unknown detector {det!r}")
        conf = float(r.get("confidence", DEFAULT_CONFIDENCE))
        if not 0.0 < conf <= 1.0:
            raise PolicyError(f"rule {rid}: confidence must be in (0, 1]")
        seen.add(rid)
        rules.append(Rule(
            id=rid, title=r.get("title", rid), severity=sev, detector=det,
            confidence=conf, enabled=bool(r.get("enabled", True)),
            params=dict(r.get("params") or {}),
        ))
    t2 = doc.get("tier2") or {}
    thr = float(t2.get("confidence_threshold", 0.85))
    rate = float(t2.get("random_sample_rate", 0.0))
    if not 0.0 <= rate <= 1.0:
        raise PolicyError("tier2.random_sample_rate must be in [0, 1]")
    return Policy(version=str(doc.get("version", "unversioned")), rules=tuple(rules),
                  tier2_confidence_threshold=thr, tier2_sample_rate=rate)


def load_policy(path: str | Path | None = None) -> Policy:
    if path is None:
        text = resources.files("voiceaudit.policies").joinpath("default.yaml").read_text("utf-8")
    else:
        text = Path(path).read_text("utf-8")
    return _parse(yaml.safe_load(text))
