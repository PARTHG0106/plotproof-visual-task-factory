"""Meaningful parser, failure-denominator, leakage, and resume-integrity checks."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from plotproof import evaluation
from plotproof.evaluation import ResponseFormatError, parse_response, score_response
from plotproof.metrics import compute_metrics, validate_task_groups


def tasks_for_groups(count=1):
    tasks = []
    for index in range(count):
        for variant, answer in (("base", 10), ("evidence", 20), ("style", 10)):
            tasks.append({"id": f"g{index}-{variant}", "group_id": f"g{index}", "seed": 100 + index,
                          "split": "test", "variant": variant, "family": "grouped_bar", "operation": "lookup",
                          "difficulty": "medium", "question": "What value is shown for Alpha?",
                          "answer": answer, "answer_type": "number", "validation": {"accepted": True},
                          "image_path": f"images/g{index}-{variant}.png"})
    return tasks


def make_suite(tmp_path, count=1):
    suite = tmp_path / "suite"
    (suite / "images").mkdir(parents=True)
    tasks = tasks_for_groups(count)
    # Evaluation integrity tests do not execute a vision model; bytes are hashed.
    for task in tasks:
        data = b"hashed-fixture-image-" + task["id"].encode()
        (suite / task["image_path"]).write_bytes(data)
        task["image_sha256"] = hashlib.sha256(data).hexdigest()
    (suite / "tasks.jsonl").write_text("".join(json.dumps(task) + "\n" for task in tasks), encoding="utf-8")
    (suite / "manifest.json").write_text(json.dumps({"id": "suite-test", "task_count": len(tasks), "group_count": count}), encoding="utf-8")
    return suite, tasks


def response(task, parsed=None, correct=True, status="ok"):
    return {"task_id": task["id"], "status": status, "correct": correct,
            "parsed_answer": task["answer"] if parsed is None else parsed, "latency_ms": 2,
            "usage": {"input_tokens": 8, "output_tokens": 3, "total_tokens": 11}}


@pytest.mark.parametrize("raw,kind,expected", [
    ('{"answer":42}', "number", 42), ('```json\n{"answer":-2}\n```', "number", -2),
    ("Answer: 0042", "number", 42), ('{"answer":"42.000"}', "number", 42),
    ('{"answer":" Orion  East "}', "label", "orion east"), ("The answer is Alpha.", "label", "alpha"),
    ('"ALPHA"', "label", "alpha"),
])
def test_accepts_unambiguous_answers(raw, kind, expected):
    assert parse_response(raw, kind) == expected


@pytest.mark.parametrize("raw,kind", [
    ("", "number"), ("42 or 43", "number"), ("42 units", "number"), ('{"answer":true}', "number"),
    ('{"answer":42.5}', "number"), ('{"answer":42,"reason":"reading"}', "number"),
    ('{"answer":1,"answer":2}', "number"), ('{"answer":["Alpha","Beta"]}', "label"),
    ("Alpha\nBeta", "label"), ('{"answer":', "number"),
])
def test_rejects_ambiguous_or_malformed_answers(raw, kind):
    with pytest.raises(ResponseFormatError):
        parse_response(raw, kind)


def test_exact_scores_do_not_extract_expected_values_from_explanation():
    result = score_response("The chart has 42, so probably 41", 42, "number")
    assert result["status"] == "format_error" and result["correct"] is False
    assert score_response('{"answer":"BETA"}', "Alpha", "label")["correct"] is False


def test_failures_and_missing_remain_in_accuracy_denominator():
    tasks = tasks_for_groups()
    responses = [response(tasks[0]), response(tasks[1], correct=False, status="request_error")]
    metrics = compute_metrics(tasks, responses)
    assert metrics["accuracy"] == 1 / 3
    assert metrics["evaluated_tasks"] == 2 and metrics["missing_tasks"] == 1
    assert metrics["failures"] == {"request_error": 1, "format_error": 0, "missing": 1}
    assert metrics["paired"]["evidence"]["accuracy"] == 0
    assert metrics["paired"]["style"]["consistency_rate"] == 0


def test_style_consistency_does_not_imply_correctness():
    tasks = tasks_for_groups()
    responses = [response(task, parsed=99, correct=False) for task in tasks]
    metrics = compute_metrics(tasks, responses)
    assert metrics["paired"]["style"]["consistency_rate"] == 1
    assert metrics["paired"]["style"]["accuracy"] == 0
    assert metrics["paired"]["evidence"]["answer_change_rate"] == 0


def test_paired_evidence_requires_both_correct_and_bootstrap_groups():
    tasks = tasks_for_groups(2)
    responses = [response(task, correct=task["group_id"] == "g0") for task in tasks]
    metrics = compute_metrics(tasks, responses)
    assert metrics["paired"]["evidence"]["accuracy"] == .5
    assert metrics["paired"]["all_three_correct"]["accuracy"] == .5
    assert metrics["uncertainty"]["group_count"] == 2
    assert metrics["uncertainty"]["lower"] == 0 and metrics["uncertainty"]["upper"] == 1
    assert metrics["usage"]["total_tokens"] == 66


def test_rejects_duplicate_or_unknown_responses():
    tasks = tasks_for_groups()
    with pytest.raises(ValueError, match="Duplicate response"):
        compute_metrics(tasks, [response(tasks[0]), response(tasks[0])])
    bad = response(tasks[0]); bad["task_id"] = "foreign"
    with pytest.raises(ValueError, match="unknown task"):
        compute_metrics(tasks, [bad])


def test_group_split_leakage_and_partial_groups_rejected():
    tasks = tasks_for_groups()
    tasks[1]["split"] = "development"
    with pytest.raises(ValueError, match="Split leakage"):
        validate_task_groups(tasks)
    with pytest.raises(ValueError, match="triplet"):
        validate_task_groups(tasks_for_groups()[:2])
    tasks = tasks_for_groups(2)
    for task in tasks[3:]:
        task["seed"] = tasks[0]["seed"]
        task["split"] = "development"
    with pytest.raises(ValueError, match="underlying seed"):
        validate_task_groups(tasks)


class FakeAdapter:
    def __init__(self, results):
        self.results = iter(results)
        self.prompts = []

    def describe(self):
        return {"adapter": "test-only-injected-adapter"}

    def predict(self, image, prompt):
        self.prompts.append(prompt)
        value = next(self.results)
        if isinstance(value, Exception):
            raise value
        return {"raw_response": value, "usage": {"input_tokens": 5, "output_tokens": 2, "total_tokens": 7}}


def test_real_request_errors_are_recorded_without_losing_tasks(tmp_path, monkeypatch):
    suite, tasks = make_suite(tmp_path)
    adapter = FakeAdapter(['{"answer":10}', RuntimeError("provider timed out"), "ambiguous answer"])
    monkeypatch.setattr(evaluation, "_create_adapter", lambda *args: adapter)
    run_dir = tmp_path / "run"
    run = evaluation.evaluate_suite(suite, run_dir, "transformers", "test-only")
    assert run["status"] == "complete" and run["request_count"] == 3
    records = evaluation._read_jsonl(run_dir / "responses.jsonl")
    assert [record["status"] for record in records] == ["ok", "request_error", "format_error"]
    assert all("Question:" in prompt and "expected_answer" not in prompt for prompt in adapter.prompts)
    assert json.loads((run_dir / "metrics.json").read_text())["accuracy"] == 1 / 3


def test_resume_only_requests_missing_records(tmp_path, monkeypatch):
    suite, tasks = make_suite(tmp_path)
    run_dir = tmp_path / "run"
    adapter = FakeAdapter(['{"answer":10}', '{"answer":20}', '{"answer":10}'])
    monkeypatch.setattr(evaluation, "_create_adapter", lambda *args: adapter)
    initial = evaluation.evaluate_suite(suite, run_dir, "transformers", "test-only")
    records = evaluation._read_jsonl(run_dir / "responses.jsonl")
    (run_dir / "responses.jsonl").write_text(json.dumps(records[0]) + "\n")
    second = FakeAdapter(['{"answer":20}', '{"answer":10}'])
    monkeypatch.setattr(evaluation, "_create_adapter", lambda *args: second)
    resumed = evaluation.evaluate_suite(suite, run_dir, "transformers", "test-only")
    assert resumed["fingerprint"] == initial["fingerprint"]
    assert len(second.prompts) == 2 and resumed["request_count"] == 3


def test_resume_refuses_config_change_and_preserves_prior_artifact(tmp_path, monkeypatch):
    suite, tasks = make_suite(tmp_path)
    monkeypatch.setattr(evaluation, "_create_adapter", lambda *args: FakeAdapter(["10", "20", "10"]))
    run_dir = tmp_path / "run"
    evaluation.evaluate_suite(suite, run_dir, "transformers", "test-only")
    before = (run_dir / "run.json").read_bytes()
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        evaluation.evaluate_suite(suite, run_dir, "transformers", "test-only", max_new_tokens=64)
    assert (run_dir / "run.json").read_bytes() == before


def test_frozen_image_mutation_and_partial_limits_rejected(tmp_path, monkeypatch):
    suite, tasks = make_suite(tmp_path)
    with pytest.raises(ValueError, match="complete groups"):
        evaluation.evaluate_suite(suite, tmp_path / "run", "transformers", "test-only", limit=1)
    (suite / tasks[0]["image_path"]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        evaluation.inspect_suite(suite)


def test_shards_merge_only_disjoint_complete_groups(tmp_path, monkeypatch):
    suite, tasks = make_suite(tmp_path, 2)
    for index in range(2):
        monkeypatch.setattr(evaluation, "_create_adapter", lambda *args: FakeAdapter(["10", "20", "10"]))
        evaluation.evaluate_suite(suite, tmp_path / f"shard{index}", "transformers", "test-only",
                                  shard_count=2, shard_index=index)
    run = evaluation.merge_sharded_runs(suite, [tmp_path / "shard0", tmp_path / "shard1"], tmp_path / "merged")
    assert run["request_count"] == 6 and run["selection"]["group_count"] == 2
    assert json.loads((tmp_path / "merged" / "metrics.json").read_text())["accuracy"] == 1
    with pytest.raises(ValueError, match="distinct shard"):
        evaluation.merge_sharded_runs(suite, [tmp_path / "shard0", tmp_path / "shard0"], tmp_path / "badmerge")


def test_raw_key_values_and_credentials_in_urls_are_rejected():
    with pytest.raises(ValueError, match="environment variable"):
        evaluation._configuration({"api_key_env": "sk-secret-value"})
    with pytest.raises(ValueError, match="credentials"):
        evaluation._configuration({"base_url": "https://user:password@example.com/v1"})
    with pytest.raises(ValueError, match="Unsupported evaluation settings"):
        evaluation._configuration({"api_key": "not-allowed"})


def test_hosted_adapter_sends_only_chart_and_question_and_observed_usage(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_ONLY_PROVIDER_KEY", "secret-test-only")
    image = tmp_path / "chart.png"; image.write_bytes(b"test-image")
    observed = {}

    class FakeHTTPResponse:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return json.dumps({"id": "actual-provider-shaped-fixture", "model": "test-model",
                               "choices": [{"message": {"content": '{"answer":42}'}, "finish_reason": "stop"}],
                               "usage": {"prompt_tokens": 17, "completion_tokens": 5, "total_tokens": 22}}).encode()

    def fake_urlopen(request, timeout):
        observed.update(json.loads(request.data))
        return FakeHTTPResponse()
    monkeypatch.setattr(evaluation, "_open_hosted_request", fake_urlopen)
    adapter = evaluation.HostedAdapter("test-model", evaluation._configuration({"api_key_env": "TEST_ONLY_PROVIDER_KEY"}))
    result = adapter.predict(image, "What value is shown?")
    content = observed["messages"][0]["content"]
    assert len(content) == 2 and content[0] == {"type": "text", "text": "What value is shown?"}
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert "expected_answer" not in json.dumps(observed) and "chart.png" not in json.dumps(observed)
    assert result["usage"] == {"input_tokens": 17, "output_tokens": 5, "total_tokens": 22}
    assert "secret-test-only" not in json.dumps(adapter.describe())


def test_manifest_content_hash_detects_pre_evaluation_task_edits(tmp_path):
    suite, tasks = make_suite(tmp_path)
    manifest = json.loads((suite / "manifest.json").read_text())
    manifest["content_sha256"] = hashlib.sha256((suite / "tasks.jsonl").read_bytes()).hexdigest()
    (suite / "manifest.json").write_text(json.dumps(manifest))
    evaluation.inspect_suite(suite)
    with (suite / "tasks.jsonl").open("a") as handle:
        handle.write("\n")
    with pytest.raises(ValueError, match="content hash"):
        evaluation.inspect_suite(suite)


def test_resume_rejects_scores_changed_without_matching_raw_evidence(tmp_path, monkeypatch):
    suite, tasks = make_suite(tmp_path)
    monkeypatch.setattr(evaluation, "_create_adapter", lambda *args: FakeAdapter(["10", "20", "10"]))
    run_dir = tmp_path / "run"
    evaluation.evaluate_suite(suite, run_dir, "transformers", "test-only")
    records = [json.loads(line) for line in (run_dir / "responses.jsonl").read_text().splitlines()]
    records[0]["raw_response"] = "999"
    (run_dir / "responses.jsonl").write_text("".join(json.dumps(record) + "\n" for record in records))
    before = (run_dir / "run.json").read_bytes()
    with pytest.raises(ValueError, match="raw evidence"):
        evaluation.evaluate_suite(suite, run_dir, "transformers", "test-only")
    assert (run_dir / "run.json").read_bytes() == before
