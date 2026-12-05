"""Static, dependency-free HTML report for compliance reviewers."""
from __future__ import annotations

import html
import json
from pathlib import Path

SEV_COLOR = {"CRITICAL": "#b42318", "HIGH": "#c4320a", "MEDIUM": "#b54708", "LOW": "#475467"}
STATUS_COLOR = {"PASS": "#067647", "FAIL": "#b42318", "NEEDS_REVIEW": "#b54708", "UNAUDITABLE": "#475467"}

CSS = """
body{font:14px/1.45 -apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f8f9fb;color:#101828}
main{max-width:1100px;margin:0 auto;padding:28px}
h1{font-size:22px;margin:0 0 4px} h2{font-size:16px;margin:28px 0 10px}
.muted{color:#667085}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.card{background:#fff;border:1px solid #e4e7ec;border-radius:10px;padding:12px 14px}
.card b{display:block;font-size:22px} table{width:100%;border-collapse:collapse;background:#fff;
border:1px solid #e4e7ec;border-radius:10px;overflow:hidden} th,td{padding:8px 10px;border-bottom:1px solid #f0f1f3;
text-align:left;vertical-align:top} th{background:#f2f4f7;font-weight:600;font-size:12px;text-transform:uppercase;
letter-spacing:.03em;color:#475467} .pill{display:inline-block;padding:1px 8px;border-radius:999px;color:#fff;font-size:12px}
.bar{height:8px;background:#d0d5dd;border-radius:4px}.bar>i{display:block;height:8px;background:#b42318;border-radius:4px}
details{background:#fff;border:1px solid #e4e7ec;border-radius:10px;margin:8px 0;padding:8px 12px}
summary{cursor:pointer}.turn{margin:4px 0;padding:4px 8px;border-radius:6px}.agent{background:#f2f4f7}
.customer{background:#fff;border:1px dashed #e4e7ec} mark{background:#fee4e2;padding:0 2px;border-radius:3px}
code{font-size:12px}
"""


def _pill(text: str, color: str) -> str:
    return f'<span class="pill" style="background:{color}">{html.escape(text)}</span>'


def _highlight(text: str, spans: list[tuple[int, int]]) -> str:
    out, pos = [], 0
    for s, e in sorted(spans):
        if s < pos:
            continue
        out.append(html.escape(text[pos:s]))
        out.append(f"<mark>{html.escape(text[s:e])}</mark>")
        pos = e
    out.append(html.escape(text[pos:]))
    return "".join(out)


def render(summary: dict, verdicts: list[dict], calls: dict[str, dict], rule_titles: dict[str, str],
           bench: dict | None = None, max_calls: int = 150) -> str:
    sc = summary.get("status_counts", {})
    total = max(1, summary.get("unique_calls", 1))
    cards = [
        ("Calls audited", f"{summary.get('unique_calls', 0):,}"),
        ("Failed", f"{sc.get('FAIL', 0):,} ({100 * sc.get('FAIL', 0) / total:.1f}%)"),
        ("Needs review", f"{sc.get('NEEDS_REVIEW', 0):,}"),
        ("Unauditable", f"{sc.get('UNAUDITABLE', 0):,}"),
        ("Human-review queue", f"{summary.get('human_review_queue', 0):,}"),
        ("Throughput", f"{summary.get('calls_per_second', 0):,} calls/s"),
    ]
    parts = [f"<!doctype html><html><head><meta charset='utf-8'><title>Voice agent audit report</title>"
             f"<style>{CSS}</style></head><body><main>",
             "<h1>Voice agent compliance audit</h1>",
             f"<div class='muted'>{summary.get('unique_calls', 0):,} calls · {summary.get('workers', 1)} worker(s) · "
             f"{summary.get('wall_seconds', 0)} s</div><h2>Overview</h2><div class='cards'>"]
    parts += [f"<div class='card'><span class='muted'>{k}</span><b>{v}</b></div>" for k, v in cards]
    parts.append("</div><h2>Violations by rule</h2><table><tr><th>Rule</th><th>Description</th>"
                 "<th>Calls</th><th style='width:30%'>Share of calls</th></tr>")
    by_rule = summary.get("violations_by_rule", {})
    top = max(by_rule.values(), default=1)
    for rid, n in by_rule.items():
        parts.append(f"<tr><td><code>{rid}</code></td><td>{html.escape(rule_titles.get(rid, ''))}</td>"
                     f"<td>{n:,}</td><td><div class='bar'><i style='width:{100 * n / top:.0f}%'></i></div>"
                     f"<span class='muted'>{100 * n / total:.2f}%</span></td></tr>")
    parts.append("</table>")

    if bench and "quality" in bench:
        q = bench["quality"]
        parts.append("<h2>Detection quality (synthetic labelled set)</h2><table><tr><th>Rule</th><th>Precision</th>"
                     "<th>Recall</th><th>F1</th><th>Support</th></tr>")
        for rid, m in q["per_rule"].items():
            parts.append(f"<tr><td><code>{rid}</code></td><td>{m['precision']:.3f}</td><td>{m['recall']:.3f}</td>"
                         f"<td>{m['f1']:.3f}</td><td>{m['support']}</td></tr>")
        parts.append("</table>")

    review = [v for v in verdicts if v["status"] in ("NEEDS_REVIEW", "UNAUDITABLE")][:max_calls]
    failing = sorted((v for v in verdicts if v["status"] == "FAIL"),
                     key=lambda v: (-v["risk_score"], v["call_id"]))[:max_calls]
    sections = [(f"Needs review / unauditable ({len(review)})", review),
                (f"Highest-risk failed calls (top {len(failing)})", failing)]
    for title, items in sections:
        parts.append(f"<h2>{title}</h2>")
        if not items:
            parts.append("<div class='muted'>None.</div>")
        parts.extend(_call_block(v, calls) for v in items)
    if bench:
        parts.append("<h2>Raw benchmark output</h2><pre style='white-space:pre-wrap;background:#fff;"
                     "border:1px solid #e4e7ec;border-radius:10px;padding:12px'>"
                     + html.escape(json.dumps({k: v for k, v in bench.items() if k != 'quality'}, indent=2))
                     + "</pre>")
    parts.append("</main></body></html>")
    return "".join(parts)


def _call_block(v: dict, calls: dict) -> str:
    """One collapsible call: findings, errors and the transcript with evidence highlighted."""
    call = calls.get(v["call_id"], {})
    sev = v.get("max_severity") or ""
    head = (f"{_pill(v['status'], STATUS_COLOR.get(v['status'], '#475467'))} "
            f"{_pill(sev, SEV_COLOR.get(sev, '#475467')) if sev else ''} "
            f"<code>{html.escape(v['call_id'])}</code> · risk {v['risk_score']} · "
            f"{html.escape(', '.join(sorted({x['rule_id'] for x in v['violations']})) or '; '.join(v['errors']))}")
    body = ["<ul>"]
    for x in v["violations"]:
        where = f"turn {x['turn_index']}" if x["turn_index"] is not None else "call metadata"
        body.append(f"<li><code>{x['rule_id']}</code> ({where}): {html.escape(x['message'])}"
                    + (f" — <mark>{html.escape(x['evidence'])}</mark>" if x["evidence"] else "") + "</li>")
    for e in v["errors"]:
        body.append(f"<li class='muted'>{html.escape(e)}</li>")
    body.append("</ul>")
    spans: dict[int, list[tuple[int, int]]] = {}
    for x in v["violations"]:
        if x["turn_index"] is not None and x["span"]:
            spans.setdefault(x["turn_index"], []).append(tuple(x["span"]))
    for i, t in enumerate(call.get("turns", []) if isinstance(call, dict) else []):
        if not isinstance(t, dict) or not isinstance(t.get("text"), str):
            continue
        sp = t.get("speaker", "?")
        body.append(f"<div class='turn {html.escape(str(sp))}'><span class='muted'>[{i}] {html.escape(str(sp))}</span> "
                    f"{_highlight(t['text'], spans.get(i, []))}</div>")
    return f"<details><summary>{head}</summary>{''.join(body)}</details>"


def write_report(path: Path, *args, **kwargs) -> None:
    path.write_text(render(*args, **kwargs), encoding="utf-8")
