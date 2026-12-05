"""Detector registry.

A detector is a pure function ``(call, ctx, rule) -> list[Violation]``. It
must not mutate the call, must be deterministic, and must only report spans
that exist in the original turn text (the engine enforces this).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ..models import Call, Violation
from ..text import Normalized, normalize

DetectorFn = Callable[["Call", "Context", object], list[Violation]]
DETECTORS: dict[str, DetectorFn] = {}


def detector(name: str):
    def wrap(fn: DetectorFn) -> DetectorFn:
        if name in DETECTORS:
            raise RuntimeError(f"detector {name} registered twice")
        DETECTORS[name] = fn
        return fn
    return wrap


@dataclass
class Context:
    call: Call
    cache: dict = field(default_factory=dict)

    def norm(self, i: int) -> Normalized:
        key = ("norm", i)
        if key not in self.cache:
            self.cache[key] = normalize(self.call.turns[i].text)
        return self.cache[key]

    def agent_turns(self) -> list[int]:
        return [i for i, t in enumerate(self.call.turns) if t.speaker == "agent"]

    def customer_turns(self) -> list[int]:
        return [i for i, t in enumerate(self.call.turns) if t.speaker == "customer"]


# Register built-in detectors.
from . import content, flow, metadata  # noqa: E402,F401
