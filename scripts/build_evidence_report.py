"""Summarize retrieved PlotProof artifacts without inventing model findings.

Reads frozen JSON/JSONL artifacts. It checks counts/content hashes and re-scores
raw answers; it does not rerun expensive raster audits or model inference.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from plotproof import __version__
from plotproof.core import DIFFICULTIES, FAMILIES, GENERATOR_VERSION, OPERATIONS
from plotproof.evaluation import PROMPT_VERSION, inspect_suite, validate_response_records
from plotproof.metrics import compute_metrics, validate_task_groups
from plotproof.render import RENDERER_VERSION
from plotproof.storage import source_fingerprint

CURRENT_AUDIT_VERSION = "semantic-and-pixel-1.2.0"
CURRENT_FOOTER = "Synthetic warehouse data | Items processed per month | Values are counts"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def read_jsonl(path):
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("JSONL records must be objects")
    return rows


def cell(value, limit=240):
    text = str(value).replace("\n", " ").replace("\r", " ")
    text = text.replace("|", "\\|").replace("`", "'")
    return text[:limit] + ("…" if len(text) > limit else "")


def pct(value):
    return "—" if value is None else f"{100 * value:.1f}%"


def table(headers, rows):
    return ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"] + [
        "| " + " | ".join(cell(value) for value in row) + " |" for row in rows]


def bundle_digest(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(directory).as_posix().encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def verified_rechecks(path: Path | None, suites: dict, warnings: list) -> dict:
    """Accept external recheck claims only when they bind the unchanged bytes."""
    if path is None or not path.exists():
        return {}
    result = {}
    try:
        receipt = read_json(path)
        if receipt.get("audit_version") != CURRENT_AUDIT_VERSION or receipt.get("current_source_fingerprint") != source_fingerprint():
            raise ValueError("Recheck receipt does not match the current acceptance source")
        for row in receipt["suites"]:
            sid = row["suite_id"]
            if sid not in suites:
                continue
            item = suites[sid]
            directory = item["directory"]
            if (row.get("tasks_sha256") != hashlib.sha256((directory / "tasks.jsonl").read_bytes()).hexdigest()
                or row.get("manifest_sha256") != hashlib.sha256((directory / "manifest.json").read_bytes()).hexdigest()
                or row.get("unchanged") is not True
                or row.get("bundle_sha256_before") != row.get("bundle_sha256_after")
                or row.get("bundle_sha256_after") != bundle_digest(directory)):
                raise ValueError(f"Recheck byte binding mismatch for {sid}")
            check = row["result"]
            if check.get("task_count") != len(item["tasks"]) or check.get("group_count") != item["manifest"]["group_count"]:
                raise ValueError(f"Recheck counts mismatch for {sid}")
            result[sid] = {"accepted": check.get("accepted") is True and not check.get("errors"),
                           "checked_at": receipt.get("checked_at", "unrecorded"), "path": path}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        warnings.append(f"External recheck receipt excluded: {cell(exc)}")
        return {}
    return result


def matched_comparison(first, second) -> tuple[float, float, float]:
    """Paired bootstrap of complete generated groups, with a fixed seed."""
    _, tasks, rows_a, metrics_a = first
    _, _, rows_b, metrics_b = second
    groups = validate_task_groups(tasks)
    correct_a = {row["task_id"]: row["status"] == "ok" and row.get("correct") is True for row in rows_a}
    correct_b = {row["task_id"]: row["status"] == "ok" and row.get("correct") is True for row in rows_b}
    differences = [sum(int(correct_b[t["id"]]) - int(correct_a[t["id"]]) for t in members) / 3 for members in groups.values()]
    rng = random.Random(1729)
    values = sorted(sum(rng.choice(differences) for _ in differences) / len(differences) for _ in range(2000))
    def percentile(p):
        position = (len(values) - 1) * p
        lower = int(position)
        upper = min(lower + 1, len(values) - 1)
        return values[lower] + (values[upper] - values[lower]) * (position - lower)
    return metrics_b["accuracy"] - metrics_a["accuracy"], percentile(.025), percentile(.975)


def build_report(data_dir: Path, junit: Path | None = None, recheck: Path | None = None) -> str:
    now = datetime.now(timezone(timedelta(hours=5, minutes=30))).isoformat(timespec="seconds")
    lines = ["# PlotProof measured results", "", f"Generated from retrieved local artifacts at `{now}` (Asia/Kolkata).", "",
             "This report reads manifests and response files. It checks task-file hashes/counts, frozen image fingerprints for evaluated suites, and re-scores raw answers; "
             "it does not rerun model inference or the raster acceptance gate. Generation targets and supported capabilities are separate from observed coverage.", "",
             "## Source versions", ""]
    lines += table(["Component", "Current source version"], [("Application", __version__), ("Generator", GENERATOR_VERSION),
                                                            ("Renderer", RENDERER_VERSION), ("Raster acceptance audit", CURRENT_AUDIT_VERSION),
                                                            ("Model prompt", PROMPT_VERSION)])
    lines += ["", "Each suite and run below retains its own recorded versions and source hashes. A current source version is not evidence that an older artifact used it.", ""]
    if junit is not None:
        cases = list(ET.parse(junit).getroot().iter("testcase"))
        failed = sum(case.find("failure") is not None for case in cases)
        errors = sum(case.find("error") is not None for case in cases)
        skipped = sum(case.find("skipped") is not None for case in cases)
        lines += ["## Test evidence", "", f"JUnit file: `{cell(junit)}`. Recorded cases: **{len(cases)}**; "
                  f"passed: **{len(cases) - failed - errors - skipped}**; failures: **{failed}**; errors: **{errors}**; skipped: **{skipped}**.", "",
                  "Test fixtures exercise scoring and resume behavior. Fixture responses are not model performance evidence.", ""]

    suites, warnings, all_ids, all_groups = {}, [], set(), set()
    for manifest_path in sorted((data_dir / "suites").glob("*/manifest.json")):
        try:
            manifest = read_json(manifest_path)
            tasks_path = manifest_path.parent / "tasks.jsonl"
            tasks = read_jsonl(tasks_path)
            groups = validate_task_groups(tasks)
            if manifest.get("task_count") != len(tasks) or manifest.get("group_count") != len(groups):
                raise ValueError("Manifest task/group counts disagree with records")
            if hashlib.sha256(tasks_path.read_bytes()).hexdigest() != manifest.get("content_sha256"):
                raise ValueError("tasks.jsonl content SHA-256 mismatch")
            if not all(t.get("validation", {}).get("accepted") is True for t in tasks):
                raise ValueError("A task lacks recorded acceptance")
            sid = manifest["id"]
            if sid in suites:
                raise ValueError("Duplicate suite id")
            rejections = read_jsonl(manifest_path.parent / "rejections.jsonl")
            audit_versions = {t.get("validation", {}).get("audit_version", "unrecorded") for t in tasks}
            legacy_reasons = []
            if audit_versions != {CURRENT_AUDIT_VERSION}:
                legacy_reasons.append("historical/unrecorded acceptance audit")
            for task in tasks:
                render_path = manifest_path.parent / "render" / (task["id"] + ".json")
                if render_path.exists():
                    footer = [r.get("text") for r in read_json(render_path).get("text_regions", []) if r.get("role") == "footer"]
                    if footer != [CURRENT_FOOTER]:
                        legacy_reasons.append("footer differs from current renderer/validation template")
                        break
            suites[sid] = {"manifest": manifest, "tasks": tasks, "rejections": rejections, "directory": manifest_path.parent,
                           "legacy_reasons": legacy_reasons}
            all_ids.update(t["id"] for t in tasks)
            all_groups.update(groups)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            warnings.append(f"Suite `{cell(manifest_path.parent.name)}` excluded: {cell(exc)}")

    rechecks = verified_rechecks(recheck, suites, warnings)
    for sid, item in suites.items():
        item["current_recheck"] = rechecks.get(sid, {}).get("accepted", False)
    lines += ["## Retrieved suite inventory", "", f"Accepted-record inventory: **{len(suites)} suites**, **{len(all_ids)} unique task IDs**, "
              f"**{len(all_groups)} unique group IDs**. Repeated IDs across suites count once in these totals.", ""]
    if suites:
        lines += table(["Suite", "Tasks / groups", "Split / difficulty", "Rejected candidates", "Generator / renderer", "Task-file SHA-256"], [
            (sid, f"{len(item['tasks'])} / {item['manifest']['group_count']}",
             f"{item['manifest'].get('split', 'unknown')} / {item['manifest'].get('difficulty', 'unknown')}", len(item["rejections"]),
             f"{item['manifest'].get('generator_version', 'unrecorded')} / {item['manifest'].get('renderer_version', 'unrecorded')}",
             item["manifest"]["content_sha256"]) for sid, item in suites.items()])
        lines += ["", "Recorded raster-audit versions: " + ", ".join(f"`{cell(v)}`" for v in sorted({
            t.get("validation", {}).get("audit_version", "unrecorded") for item in suites.values() for t in item["tasks"]})) + ".", ""]
        coverage = Counter((t["family"], t["operation"]) for item in suites.values() for t in item["tasks"] if t["variant"] == "base")
        lines += table(["Supported family", *OPERATIONS], [(family, *(coverage[(family, op)] for op in OPERATIONS)) for family in FAMILIES])
        lines += ["", "Cells show retrieved base-group records, including repeated groups across artifacts; zero means no retrieved group for that supported pair.", ""]
        difficulties = Counter(t["difficulty"] for item in suites.values() for t in item["tasks"] if t["variant"] == "base")
        lines += ["Observed base-group records by difficulty: " + "; ".join(f"{name}: {difficulties[name]}" for name in DIFFICULTIES) + ".", ""]
        for sid, item in suites.items():
            runtime = item["manifest"].get("runtime")
            lines += [f"Suite `{cell(sid)}` recorded runtime: `{cell(json.dumps(runtime, sort_keys=True)) if runtime else 'unrecorded'}`.", ""]
            if item["legacy_reasons"]:
                lines += [f"**Historical artifact:** `{cell(sid)}` has " + "; ".join(item["legacy_reasons"]) +
                          ". The retained records preserve their original acceptance provenance.", ""]
            if sid in rechecks:
                check = rechecks[sid]
                lines += [f"External current-gate recheck: **{'accepted' if check['accepted'] else 'failed'}**, "
                          f"recorded at `{cell(check['checked_at'])}` in `{cell(check['path'])}`. "
                          "The receipt's task, manifest, and complete-bundle hashes match the unchanged local bytes. "
                          "This is a separate recheck; it does not replace the original validation records.", ""]
            elif item["legacy_reasons"]:
                lines += ["No matching external current-gate recheck is available for this artifact.", ""]
            reasons = Counter(row.get("reason", "unrecorded") for row in item["rejections"])
            if reasons:
                lines += [f"Rejection examples for `{cell(sid)}`:", ""]
                lines += [f"- {count} candidate(s): {cell(reason, 420)}" for reason, count in reasons.most_common(3)] + [""]
    else:
        lines += ["No valid frozen suite artifacts were found at the selected data directory.", ""]

    lines += ["## Retrieved model runs", ""]
    measured = []
    for run_path in sorted((data_dir / "runs").glob("*/run.json")):
        try:
            run = read_json(run_path)
            rows = read_jsonl(run_path.parent / "responses.jsonl")
            if run.get("provider") not in {"transformers", "openai-compatible"}:
                raise ValueError("Unsupported provider; cannot present as a vision model")
            if not rows:
                lines += [f"Run `{cell(run.get('id', run_path.parent.name))}` ({cell(run.get('model', 'unknown model'))}): "
                          f"status **{cell(run.get('status', 'unknown'))}**, no retrieved response records. "
                          f"{cell(run.get('error', ''))}", ""]
                continue
            suite = suites.get(run["suite_id"])
            if suite is None:
                raise ValueError("Matching valid suite is missing")
            if not str(run.get("provenance", "")).lower().startswith(("actual model requests", "merged actual model responses")):
                raise ValueError("Missing actual-model-request provenance")
            if "evaluation_fingerprint" not in suite:
                suite["evaluation_fingerprint"] = inspect_suite(suite["directory"])[2]
            if suite["evaluation_fingerprint"] != run.get("suite_fingerprint"):
                raise ValueError("Run fingerprint does not match retained frozen suite/images")
            selection = run["selection"]["task_ids"]
            if len(selection) != len(set(selection)):
                raise ValueError("Duplicate selected task id")
            by_id = {t["id"]: t for t in suite["tasks"]}
            tasks = [by_id[tid] for tid in selection]
            validate_response_records(tasks, rows, run["provider"], run["model"])
            if run.get("request_count") != len(rows):
                raise ValueError("Run request_count disagrees with retained response records")
            metrics = compute_metrics(tasks, rows, bootstrap_resamples=0)
            stored = read_json(run_path.parent / "metrics.json") if (run_path.parent / "metrics.json").exists() else {}
            compatible = all(stored.get(k) == metrics[k] for k in ("total_tasks", "evaluated_tasks", "correct", "accuracy", "paired", "failures"))
            measured.append((run, tasks, rows, metrics))
            group_count = len(tasks) // 3
            scope = "pilot" if group_count < 100 else "held-out evaluation" if all(t["split"] == "test" for t in tasks) else "evaluation"
            if suite["legacy_reasons"] and not suite["current_recheck"]:
                scope = "historical " + scope
            if run.get("status") != "complete" or metrics["missing_tasks"]:
                scope = "partial " + scope
            lines += [f"### {cell(run['model'])} — {cell(run['id'])}", "",
                      f"Scope: **{scope}**, recorded status **{cell(run.get('status'))}**. "
                      f"Selected {group_count} complete groups ({len(tasks)} tasks) from `{cell(run['suite_id'])}`. "
                      f"Retrieved {len(rows)} response records; missing {metrics['missing_tasks']}.", ""]
            if suite["legacy_reasons"]:
                lines += ["This run evaluates a frozen suite with historical acceptance provenance. "
                          + ("The unchanged suite separately passed the externally recorded current raster-gate recheck. " if suite["current_recheck"] else "No matching current raster-gate acceptance recheck is available. ")
                          + "The scores describe only its selected tasks. "
                          + ("A one-group profile cannot establish general performance." if group_count == 1 else "The recorded gate versions remain attached to the unchanged suite."), ""]
            p = metrics["paired"]
            lines += table(["Metric", "Observed value", "Numerator / denominator"], [
                ("Task accuracy", pct(metrics["accuracy"]), f"{metrics['correct']} / {len(tasks)}"),
                ("Evidence pair: both correct", pct(p["evidence"]["accuracy"]), f"{p['evidence']['correct_pairs']} / {group_count}"),
                ("Evidence: model answer changed", pct(p["evidence"]["answer_change_rate"]), f"{p['evidence']['answer_changed_pairs']} / {group_count}"),
                ("Style pair: both correct", pct(p["style"]["accuracy"]), f"{p['style']['correct_pairs']} / {group_count}"),
                ("Style: answer consistency", pct(p["style"]["consistency_rate"]), f"{p['style']['consistent_pairs']} / {group_count}"),
                ("All three correct", pct(p["all_three_correct"]["accuracy"]), f"{p['all_three_correct']['correct']} / {group_count}")])
            lines += ["", "Answer-change and consistency rates are behavioral checks; they do not establish correctness. Request, format, and missing-response failures stay in denominators.", ""]
            u = stored.get("uncertainty", {})
            if compatible and u.get("resamples", 0) and u.get("method") == "group_bootstrap":
                lines += [f"Stored {int(u.get('confidence', .95) * 100)}% group-bootstrap task-accuracy interval: "
                          f"**{pct(u.get('lower'))}–{pct(u.get('upper'))}**, {u['resamples']} resamples. Small pilot intervals are unstable.", ""]
            else:
                lines += ["No compatible resampled confidence interval is available in the retrieved artifacts.", ""]
            failures = metrics["failures"]
            incorrect = sum(r["status"] == "ok" and r.get("correct") is not True for r in rows)
            lines += [f"Incorrect parseable answers: **{incorrect}**; format errors: **{failures['format_error']}**; "
                      f"request errors: **{failures['request_error']}**; missing: **{failures['missing']}**.", "",
                      f"Recorded wall runtime: `{cell(run.get('runtime_seconds', 'unrecorded'))}` seconds. "
                      f"Mean recorded request latency: `{cell(metrics['latency']['mean_ms'])}` ms. "
                      "No currency cost is inferred from token counts or GPU time.", ""]
            usage = metrics["usage"]
            lines += [f"Returned usage records: **{usage['observed_response_count']} / {len(rows)}** responses; "
                      f"observed input tokens: **{usage['input_tokens']}**, output tokens: **{usage['output_tokens']}**, "
                      f"reported total tokens: **{usage['total_tokens']}**. Missing usage is not estimated.", ""]
            environment = run.get("runtime_environment", {})
            if environment.get("workers"):
                envs = environment["workers"]
            else:
                envs = [environment]
            for index, env in enumerate(envs):
                if not isinstance(env, dict):
                    continue
                fields = ("precision", "compute_dtype", "torch_version", "transformers_version", "device", "model_commit", "attention", "max_pixels", "max_new_tokens")
                summary = {name: env[name] for name in fields if name in env}
                lines += [f"Recorded worker {index + 1} environment: `{cell(json.dumps(summary, sort_keys=True), 800)}`.", ""]
                if env.get("devices"):
                    lines += table([f"Worker {index + 1} visible GPU", "Recorded device name", "Memory bytes"], [
                        (device.get("index", "unrecorded"), device.get("name", "unrecorded"), device.get("total_memory_bytes", "unrecorded"))
                        for device in env["devices"]]) + [""]
                if env.get("peak_allocated_bytes") is not None:
                    lines += [f"Recorded worker {index + 1} peak allocated GPU memory: **{env['peak_allocated_bytes']} bytes**; "
                              f"reserved: **{env.get('peak_reserved_bytes', 'unrecorded')} bytes**.", ""]
            lines += [f"Prompt version: `{cell(run.get('prompt_version', 'unrecorded'))}`. "
                      f"Evaluator source SHA-256: `{cell(run.get('evaluator_source_sha256', 'unrecorded'))}`.", ""]
            for field in ("family", "operation", "difficulty"):
                lines += table([f"{field.capitalize()} breakdown", "Correct / tasks", "Accuracy"], [
                    (name, f"{row['correct']} / {row['total']}", pct(row["accuracy"])) for name, row in metrics["breakdowns"][field].items()]) + [""]
            examples = [r for r in rows if r.get("correct") is not True][:3]
            if examples:
                lines += ["Recorded failure examples (full raw evidence remains in `responses.jsonl`):", ""]
                lines += table(["Task / variant", "Expected", "Parsed / status", "Raw response or error excerpt"], [
                    (f"{r['task_id']} / {r['variant']}", r["expected_answer"], f"{r.get('parsed_answer')} / {r['status']}",
                     json.dumps(r.get("raw_response"), ensure_ascii=False) if r.get("raw_response") is not None else r.get("error", "No response")) for r in examples]) + [""]
            else:
                lines += ["No scored failures occurred in these retrieved records. This observation does not establish reliability outside the selected tasks.", ""]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            warnings.append(f"Run `{cell(run_path.parent.name)}` excluded from findings: {cell(exc)}")
    if not measured:
        lines += ["**No retrieved real-model response set is currently available for findings.** "
                  "Model strengths, weaknesses, or performance comparisons are not established by generation tests or fixtures.", ""]
    else:
        cohorts = {}
        for item in measured:
            run, tasks, _, metrics = item
            if (run.get("status") == "complete" and not metrics["missing_tasks"] and run.get("suite_fingerprint")
                and run.get("prompt_version") and run.get("evaluator_source_sha256")):
                key = (run["suite_fingerprint"], tuple(sorted(t["id"] for t in tasks)),
                       run["prompt_version"], run["evaluator_source_sha256"])
                cohorts.setdefault(key, []).append(item)
        lines += ["Matched comparison cohorts: " + str(sum(len({(r[0]['provider'], r[0]['model']) for r in runs}) >= 2 for runs in cohorts.values())) +
                  ". Comparisons require complete runs with the same frozen suite fingerprint, selected tasks, prompt version, and evaluator source; pilot results remain pilot results.", ""]
        for (fingerprint, task_ids, _, _), runs in cohorts.items():
            runs = sorted(runs, key=lambda item: (item[0]["model"], item[0]["id"]))
            for index, first in enumerate(runs):
                for second in runs[index + 1:]:
                    a, b = first[0], second[0]
                    if (a["provider"], a["model"]) == (b["provider"], b["model"]):
                        continue
                    difference, lower, upper = matched_comparison(first, second)
                    lines += ["### Matched model comparison", "",
                              f"Identical frozen fingerprint `{fingerprint}`; **{len(task_ids)} tasks / {len(task_ids) // 3} groups**. "
                              f"Prompt versions: `{cell(a.get('prompt_version'))}` / `{cell(b.get('prompt_version'))}`. "
                              f"Evaluator source matches: **{a.get('evaluator_source_sha256') == b.get('evaluator_source_sha256')}**.", ""]
                    lines += table(["Metric", a["model"], b["model"]], [
                        ("Task accuracy", pct(first[3]["accuracy"]), pct(second[3]["accuracy"])),
                        ("Evidence pair both correct", pct(first[3]["paired"]["evidence"]["accuracy"]), pct(second[3]["paired"]["evidence"]["accuracy"])),
                        ("Style pair both correct", pct(first[3]["paired"]["style"]["accuracy"]), pct(second[3]["paired"]["style"]["accuracy"])),
                        ("Style answer consistency", pct(first[3]["paired"]["style"]["consistency_rate"]), pct(second[3]["paired"]["style"]["consistency_rate"])),
                        ("All three correct", pct(first[3]["paired"]["all_three_correct"]["accuracy"]), pct(second[3]["paired"]["all_three_correct"]["accuracy"]))])
                    lines += ["", f"Second model minus first task accuracy: **{100 * difference:+.1f} percentage points**; "
                              f"paired group-bootstrap 95% interval **{100 * lower:+.1f} to {100 * upper:+.1f} points** (2,000 resamples, seed 1729). "
                              "This comparison is confined to the selected synthetic cohort. Differences by operation can have different directions.", ""]
    if warnings:
        lines += ["## Evidence gaps", ""] + [f"- {warning}" for warning in warnings] + [""]
    lines += ["## Interpretation limits", "",
              "- The distribution consists of controlled synthetic warehouse charts with printed exact values. It does not represent all real-world charts.",
              "- All companions remain within their seed group and split. Group bootstrapping captures uncertainty over generated groups, not independent images.",
              "- Glyph-template and mark audits support this renderer; they are not general OCR or a human perceptual study.",
              "- Difficulty denotes category/series density and has not been empirically calibrated.",
              "- No accepted task image or answer has been manually corrected. Invalid candidates are rejected and regenerated; code fixes are separate from task-output edits.",
              "- This report checks retained raw responses against the current scoring implementation. Local files are provenance evidence, not independent attestation of a provider's execution.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path(os.environ.get("PLOTPROOF_DATA_DIR", ROOT / "data")))
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "MEASURED_RESULTS.md")
    parser.add_argument("--junit", type=Path, help="Optional actual pytest JUnit XML log; fixtures remain separate from model findings")
    parser.add_argument("--recheck", type=Path, default=ROOT / "output" / "audit" / "retained-suite-recheck-20261202.json",
                        help="External current-gate recheck receipt, verified against frozen byte hashes")
    args = parser.parse_args()
    report = build_report(args.data_dir.resolve(), args.junit, args.recheck)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8", newline="\n")
    print(f"Wrote measured evidence report to {args.output.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
