"""Group-aware metrics for actual model responses; failures stay in denominators."""
from __future__ import annotations

from collections import Counter, defaultdict
import math
import random
import statistics
from typing import Any


def validate_task_groups(tasks: list[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = defaultdict(list)
    ids: set[str] = set()
    seed_splits: dict[int, set[str]] = defaultdict(set)
    for task in tasks:
        if not task.get("id") or task["id"] in ids:
            raise ValueError("Task IDs must be present and unique")
        ids.add(task["id"])
        if not task.get("group_id"):
            raise ValueError("Each task must have a group_id")
        groups[task["group_id"]].append(task)
        if "seed" in task:
            seed_splits[task["seed"]].add(task.get("split"))
    if any(len(splits) > 1 for splits in seed_splits.values()):
        raise ValueError("Split leakage: an underlying seed appears in multiple splits")
    for group_id, members in groups.items():
        if len(members) != 3 or {t.get("variant") for t in members} != {"base", "evidence", "style"}:
            raise ValueError(f"Group {group_id} must contain one base/evidence/style triplet")
        if len({t.get("split") for t in members}) != 1:
            raise ValueError(f"Split leakage within group {group_id}")
        if len({t.get("seed") for t in members}) != 1:
            raise ValueError(f"Seed mismatch within group {group_id}")
        by_variant = {t["variant"]: t for t in members}
        if by_variant["base"]["answer"] == by_variant["evidence"]["answer"]:
            raise ValueError(f"Evidence answer must change in group {group_id}")
        if by_variant["base"]["answer"] != by_variant["style"]["answer"]:
            raise ValueError(f"Style answer must remain unchanged in group {group_id}")
    return dict(groups)


def _ratio(numerator: int | float, denominator: int | float) -> float | None:
    return numerator / denominator if denominator else None


def _percentile(values: list[float], probability: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * probability
    lo, hi = math.floor(index), math.ceil(index)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (index - lo)


def compute_metrics(tasks: list[dict], responses: list[dict], *, bootstrap_resamples: int = 2000) -> dict[str, Any]:
    """Compute metrics from selected complete groups, including missing responses.

    Correctness is trusted only for an ``ok`` response explicitly scored True.
    A consistency score is separate from correctness: two wrong identical answers
    can be consistent. Bootstrap resamples complete groups, never individual images.
    """
    groups = validate_task_groups(tasks)
    task_by_id = {task["id"]: task for task in tasks}
    observed: dict[str, dict] = {}
    for response in responses:
        task_id = response.get("task_id")
        if task_id not in task_by_id:
            raise ValueError(f"Response references an unknown task: {task_id}")
        if task_id in observed:
            raise ValueError(f"Duplicate response for task: {task_id}")
        if response.get("status") not in {"ok", "format_error", "request_error"}:
            raise ValueError(f"Invalid response status for task: {task_id}")
        observed[task_id] = response

    def is_correct(task_id: str) -> bool:
        result = observed.get(task_id, {})
        return result.get("status") == "ok" and result.get("correct") is True

    def summary(members: list[dict]) -> dict:
        total = len(members)
        count = sum(task["id"] in observed for task in members)
        correct = sum(is_correct(task["id"]) for task in members)
        return {"total": total, "observed": count, "missing": total - count,
                "correct": correct, "accuracy": _ratio(correct, total)}

    overall = summary(tasks)
    paired = {
        "evidence": {"groups": len(groups), "correct_pairs": 0, "answer_changed_pairs": 0},
        "style": {"groups": len(groups), "correct_pairs": 0, "consistent_pairs": 0},
        "all_three_correct": {"groups": len(groups), "correct": 0},
    }
    group_scores = []
    for members in groups.values():
        by_variant = {task["variant"]: task for task in members}
        base, evidence, style = (by_variant[name]["id"] for name in ("base", "evidence", "style"))
        paired["evidence"]["correct_pairs"] += int(is_correct(base) and is_correct(evidence))
        paired["style"]["correct_pairs"] += int(is_correct(base) and is_correct(style))
        paired["all_three_correct"]["correct"] += int(all(is_correct(t["id"]) for t in members))
        for variant, companion, field, comparison in (
            ("evidence", evidence, "answer_changed_pairs", False),
            ("style", style, "consistent_pairs", True),
        ):
            first, second = observed.get(base, {}), observed.get(companion, {})
            if first.get("status") == second.get("status") == "ok":
                equal = first.get("parsed_answer") == second.get("parsed_answer")
                paired[variant][field] += int(equal is comparison)
        group_scores.append(sum(is_correct(t["id"]) for t in members) / len(members))
    for key in ("evidence", "style"):
        paired[key]["accuracy"] = _ratio(paired[key]["correct_pairs"], len(groups))
    paired["evidence"]["answer_change_rate"] = _ratio(paired["evidence"]["answer_changed_pairs"], len(groups))
    paired["style"]["consistency_rate"] = _ratio(paired["style"]["consistent_pairs"], len(groups))
    paired["all_three_correct"]["accuracy"] = _ratio(paired["all_three_correct"]["correct"], len(groups))

    breakdowns = {}
    for field in ("family", "operation", "difficulty", "split"):
        values: dict[str, list[dict]] = defaultdict(list)
        for task in tasks:
            values[str(task.get(field, "unknown"))].append(task)
        breakdowns[field] = {key: summary(members) for key, members in sorted(values.items())}
    bootstrap = []
    if len(group_scores) >= 2 and responses:
        rng = random.Random(1729)
        for _ in range(bootstrap_resamples):
            bootstrap.append(sum(rng.choice(group_scores) for _ in group_scores) / len(group_scores))
    uncertainty = {
        "method": "group_bootstrap", "confidence": 0.95, "group_count": len(groups),
        "resamples": bootstrap_resamples if len(group_scores) >= 2 and responses else 0,
        "lower": _percentile(bootstrap, 0.025), "upper": _percentile(bootstrap, 0.975),
        "limitations": "Small group counts give unstable intervals; this is uncertainty over generated groups, not all real-world charts.",
    }
    failures = Counter(response["status"] for response in responses if response["status"] != "ok")
    failures["missing"] = overall["missing"]
    latencies = [float(r["latency_ms"]) for r in responses
                 if isinstance(r.get("latency_ms"), (int, float))
                 and math.isfinite(r["latency_ms"]) and r["latency_ms"] >= 0]
    usage = {"observed_response_count": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    for response in responses:
        record = response.get("usage") or {}
        if record:
            usage["observed_response_count"] += 1
        for name in ("input_tokens", "output_tokens", "total_tokens"):
            value = record.get(name)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                usage[name] += value
    return {
        "total_tasks": overall["total"], "evaluated_tasks": overall["observed"],
        "missing_tasks": overall["missing"], "correct": overall["correct"],
        "accuracy": overall["accuracy"], "overall": overall, "paired": paired,
        "breakdowns": breakdowns, "uncertainty": uncertainty,
        "failures": {name: failures[name] for name in ("request_error", "format_error", "missing")},
        "latency": {"observed_count": len(latencies),
                    "mean_ms": statistics.mean(latencies) if latencies else None,
                    "median_ms": statistics.median(latencies) if latencies else None,
                    "p95_ms": _percentile(latencies, .95)},
        "usage": usage,
    }
