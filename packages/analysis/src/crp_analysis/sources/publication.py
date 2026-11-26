"""What refactorX posts back to a pull request or commit: one check (GitHub) or status (Azure
DevOps) and one summary comment or thread (P06; P13, ADR 0028).

The text is plain language. Paths and titles come from the repository and the engines, so they are
escaped before being put into Markdown. Only *new* findings are annotated, capped at GitHub's 50
annotations per request. The check fails only when the project set a severity threshold and a new
finding reaches it. Incomplete reviews are ``neutral`` on GitHub and ``error`` on Azure DevOps,
never success.
"""

from __future__ import annotations

import re
from typing import Any

from crp_core.domain.states import CheckFailThreshold

MARKER = "<!-- refactorx:review -->"
CHECK_NAME = "refactorX"
STATUS_GENRE = "refactorx"  # Azure DevOps pull request status context (genre/name)
STATUS_NAME = "review"
MAX_ANNOTATIONS = 50
_ORDER = ("critical", "high", "medium", "low", "info")
_RANK = {name: index for index, name in enumerate(_ORDER)}
_MD = re.compile(r"([\\`*_{}\[\]()#+!|<>~])")
_LABELS = {
    "critical": "Critical",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
    "info": "Info",
}


def md(text: object) -> str:
    """Escape Markdown and strip line breaks (repository text is untrusted)."""
    return _MD.sub(r"\\\1", " ".join(str(text).split()))[:300]


def _meets(severity: str, threshold: str) -> bool:
    if threshold == CheckFailThreshold.NEVER.value:
        return False
    return _RANK.get(severity, 9) <= _RANK.get(threshold, -1)


def conclusion(result: dict[str, Any], threshold: str) -> str:
    new = result.get("new_items", [])
    if result.get("state") not in {"SUCCEEDED", "PARTIAL"}:
        return "neutral"
    if any(_meets(str(item.get("severity")), threshold) for item in new):
        return "failure"
    if result.get("state") == "PARTIAL" or result.get("new", 0):
        return "neutral"
    return "success"


def _headline(result: dict[str, Any], subject: str) -> str:
    if result.get("state") not in {"SUCCEEDED", "PARTIAL"}:
        return f"refactorX could not finish reviewing {subject}"
    count = int(result.get("new", 0))
    if count == 0:
        return f"No new problems in {subject}"
    return f"{count} new problem{'s' if count != 1 else ''} in {subject}"


def _subject(info: dict[str, Any]) -> str:
    if info.get("pr_number"):
        return "this pull request"
    return f"commit {str(info.get('head_sha', ''))[:7]}"


def summary_markdown(info: dict[str, Any], result: dict[str, Any], link: str | None) -> str:
    subject = _subject(info)
    lines = [f"**{_headline(result, subject)}**", ""]
    compared = result.get("compared_with")
    if compared:
        lines.append(f"Compared with {md(compared)}.")
    elif info.get("pr_number") is None:
        lines.append("First review of this branch: everything found is listed as new.")
    counts = result.get("by_severity") or {}
    if counts:
        lines += ["", "| Severity | New |", "|---|---|"]
        lines += [f"| {_LABELS[s]} | {counts[s]} |" for s in _ORDER if counts.get(s)]
    lines += [
        "",
        f"Fixed: {result.get('fixed', 0)} · Still present: {result.get('unchanged', 0)} · "
        f"Not rechecked: {result.get('not_rechecked', 0)}",
    ]
    new = result.get("new_items") or []
    if new:
        lines += ["", "New problems:"]
        for item in new[:10]:
            where = md(item.get("path", ""))
            if item.get("line"):
                where += f":{item['line']}"
            label = _LABELS.get(str(item.get("severity", "")), "")
            lines.append(f"- {label}: {md(item.get('title'))} ({where})")
        if len(new) > 10:
            lines.append(f"- … and {len(new) - 10} more")
    affected = checkpoints_of(new)
    if affected:
        lines += [
            "",
            "NFR checkpoints these new problems count against: "
            + "; ".join(f"{md(title)} ({count})" for title, count in affected)
            + ".",
        ]
    lines += _impact_lines(result.get("impact"))
    lines += _sap_lines(result.get("sap_changes"))
    incomplete = result.get("incomplete") or []
    if incomplete:
        lines += ["", "Not every check finished: " + ", ".join(md(x) for x in incomplete) + "."]
    if link:
        lines += ["", f"[Open the review in refactorX]({link})"]
    lines += ["", "_Source-level review: nothing was built, run or deployed._"]
    return "\n".join(lines)


_CONFIDENCE = {"direct": "through SAP configuration", "inferred": "through code references"}


def _impact_lines(impact: object) -> list[str]:
    """Business flows the change can affect (P13 S3a), strongest first; never "safe"."""
    if not isinstance(impact, dict):
        return []
    counts = impact.get("counts") or {}
    top = [t for t in impact.get("top") or [] if isinstance(t, dict)]
    unreached = int(impact.get("unreached") or 0)
    if not top:
        if not unreached:
            return []
        return [
            "",
            f"Business impact: none of the {unreached} SAP Commerce or code changes reached a "
            "business process, API, integration, job or search in the model. That is not proof "
            "that nothing breaks.",
        ]
    parts = [f"{counts.get(r, 0)} {r}" for r in ("high", "medium", "low") if counts.get(r)]
    lines = ["", "Business impact (provisional weights): " + ", ".join(parts) + "."]
    for flow in top:
        how = _CONFIDENCE.get(str(flow.get("confidence")), str(flow.get("confidence")))
        lines.append(
            f"- {str(flow.get('risk', '')).capitalize()}: {md(flow.get('kind'))} "
            f"{md(flow.get('name'))} ({how})"
        )
    if unreached:
        lines.append(f"- {unreached} change(s) reached no business flow in the model")
    return lines


def _sap_lines(sap: object) -> list[str]:
    """SAP Commerce changes (P13 S2): counts per area and the first changes, removals first."""
    if not isinstance(sap, dict) or not sap.get("count"):
        return []
    areas = []
    by_area = dict(sap.get("by_area") or {})
    # Stored JSON does not keep key order: areas with removals first, then changes, then name.
    ordered = sorted(
        by_area.items(),
        key=lambda kv: (-int(kv[1].get("removed", 0)), -int(kv[1].get("changed", 0)), kv[0]),
    )
    for area, counts in ordered:
        parts = [f"{counts[k]} {k}" for k in ("removed", "changed", "added") if counts.get(k)]
        areas.append(f"{md(area)}: {', '.join(parts)}")
    count = int(sap["count"])
    lines = ["", f"SAP Commerce changes ({count}): " + "; ".join(areas) + "."]
    top = [str(label) for label in sap.get("top") or []]
    lines += [f"- {md(label)}" for label in top]
    if count > len(top):
        lines.append(f"- … and {count - len(top)} more in refactorX")
    return lines


def checkpoints_of(items: list[dict[str, Any]]) -> list[tuple[str, int]]:
    """The NFR checkpoints new findings count against (ADD-A6), most affected first."""
    from crp_analysis.catalog import lookup
    from crp_analysis.insights.engine import TrackedIssue, checkpoint_for

    counts: dict[str, int] = {}
    for item in items:
        engine, rule = str(item.get("engine", "")), str(item.get("rule_id", ""))
        info = lookup(engine, rule, None, None)
        category = str(item.get("category") or info.category.value)
        issue = TrackedIssue(
            str(item.get("finding_id", "")),
            engine,
            rule,
            category,
            info.family,
            str(item.get("severity", "")),
            str(item.get("title", "")),
            str(item.get("path", "")),
            "OPEN",
        )
        checkpoint = checkpoint_for(issue)
        if checkpoint is not None:
            counts[checkpoint.title] = counts.get(checkpoint.title, 0) + 1
    return sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))


def check_run_payload(
    info: dict[str, Any], result: dict[str, Any], threshold: str, link: str | None
) -> dict[str, Any]:
    annotations = []
    for item in (result.get("new_items") or [])[:MAX_ANNOTATIONS]:
        if not item.get("line") or not item.get("path"):
            continue
        severity = str(item.get("severity", ""))
        label = _LABELS.get(severity, severity)
        annotations.append(
            {
                "path": item["path"],
                "start_line": int(item["line"]),
                "end_line": int(item.get("end_line") or item["line"]),
                "annotation_level": "failure" if _meets(severity, threshold) else "warning",
                "title": str(item.get("title", ""))[:255],
                "message": f"{label}: {item.get('message') or item.get('title')}"[:4000],
            }
        )
    payload: dict[str, Any] = {
        "name": CHECK_NAME,
        "head_sha": info["head_sha"],
        "status": "completed",
        "conclusion": conclusion(result, threshold),
        "external_id": str(info["review_id"]),
        "output": {
            "title": _headline(result, _subject(info))[:255],
            "summary": summary_markdown(info, result, link)[:60000],
            "annotations": annotations,
        },
    }
    if link:
        payload["details_url"] = link
    return payload


def comment_body(info: dict[str, Any], result: dict[str, Any], link: str | None) -> str:
    return f"{MARKER}\n{summary_markdown(info, result, link)}"


def status_payload(
    info: dict[str, Any], result: dict[str, Any], threshold: str, link: str | None
) -> dict[str, Any]:
    """An Azure DevOps commit or pull request status (P13; ADR 0028).

    Azure DevOps has no "neutral": a finished review with no new problem at or above the
    project's threshold is ``succeeded`` (the description still counts new problems), one that
    meets it is ``failed``, and an incomplete review is ``error``, never ``succeeded``. Whether a
    status blocks merging is the customer's branch policy, not refactorX's.
    """
    verdict = conclusion(result, threshold)
    complete = result.get("state") == "SUCCEEDED"
    if verdict == "failure":
        state = "failed"
    elif not complete:
        state = "error"
    else:
        state = "succeeded"
    description = _headline(result, _subject(info))
    if result.get("state") == "PARTIAL":
        description += " (not every check finished)"
    payload: dict[str, Any] = {
        "state": state,
        "description": description[:250],
        "context": {"genre": STATUS_GENRE, "name": STATUS_NAME},
    }
    if link:
        payload["targetUrl"] = link
    return payload
