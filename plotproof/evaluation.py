"""Real VLM evaluation, immutable suites, and fingerprinted resumable runs.

Heavy model dependencies are imported only by the Transformers adapter. No oracle
values, source tables, filenames containing answers, or validation records are sent
to either model adapter: inputs are the rendered image and the formatted question.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time
import unicodedata
from urllib import error as urlerror, request as urlrequest
from urllib.parse import urlparse

from .metrics import compute_metrics, validate_task_groups

PROMPT_VERSION = "plotproof-answer-json-v1"
PROMPT = ("Answer the question using only the attached chart. Do not assume hidden values. "
          "Return only a JSON object with one key, answer. No explanation or markdown. "
          "For a numerical answer use an exact integer; for a label copy the chart label.\nQuestion: {question}")
DEFAULT_CONFIG = {
    "max_new_tokens": 128, "timeout_seconds": 120, "device": "auto", "dtype": "auto",
    "attention": "sdpa", "quantization": None, "revision": None,
    "max_pixels": 1048576, "base_url": "https://api.openai.com/v1",
    "api_key_env": "OPENAI_API_KEY", "shard_index": 0, "shard_count": 1,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _hash(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _write_json(path: Path, value: dict) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    result = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSONL record {number} in {path.name}; preserve and repair the incomplete record before resuming") from exc
        if not isinstance(value, dict):
            raise ValueError(f"JSONL record {number} must be an object")
        result.append(value)
    return result


def _image_path(suite_dir: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError("image_path must be relative to the suite")
    path = (suite_dir / relative).resolve()
    if not path.is_relative_to(suite_dir.resolve()):
        raise ValueError("Image path escapes the frozen suite")
    if path.suffix.lower() != ".png":
        raise ValueError("Only PNG suite images are supported")
    return path


def inspect_suite(suite_dir: Path) -> tuple[dict, list[dict], str]:
    """Check task grouping and final-image hashes, derive an independent fingerprint."""
    suite_dir = Path(suite_dir).resolve()
    manifest_bytes = (suite_dir / "manifest.json").read_bytes()
    tasks_bytes = (suite_dir / "tasks.jsonl").read_bytes()
    manifest = json.loads(manifest_bytes)
    tasks = _read_jsonl(suite_dir / "tasks.jsonl")
    if manifest.get("content_sha256") and manifest["content_sha256"] != _hash(tasks_bytes):
        raise ValueError("Frozen tasks.jsonl content hash mismatch")
    validate_task_groups(tasks)
    if manifest.get("task_count") != len(tasks):
        raise ValueError("Manifest task_count does not match the frozen task file")
    if manifest.get("group_count") != len({t["group_id"] for t in tasks}):
        raise ValueError("Manifest group_count does not match the frozen groups")
    if not manifest.get("id"):
        raise ValueError("Suite manifest must have an id")
    images = []
    for task in tasks:
        if task.get("validation", {}).get("accepted") is not True:
            raise ValueError(f"Unvalidated task cannot be evaluated: {task['id']}")
        actual = _hash(_image_path(suite_dir, task["image_path"]).read_bytes())
        if actual != task.get("image_sha256"):
            raise ValueError(f"Frozen image hash mismatch: {task['id']}")
        images.append([task["id"], task["image_path"], actual])
    fingerprint = _hash(_canonical({"manifest_sha256": _hash(manifest_bytes),
                                   "tasks_sha256": _hash(tasks_bytes), "images": images}))
    return manifest, tasks, fingerprint


class ResponseFormatError(ValueError):
    pass


def normalize_label(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split()).strip(" \"'`.")


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ResponseFormatError("Duplicate JSON answer field")
        result[key] = value
    return result


def parse_response(raw_response: str, answer_type: str) -> str | int:
    """Accept JSON or a single concise unambiguous label/integer, never mine prose."""
    if not isinstance(raw_response, str) or not raw_response.strip():
        raise ResponseFormatError("Empty model response")
    text = raw_response.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()
    try:
        decoded = json.loads(text, object_pairs_hook=_unique_pairs)
    except json.JSONDecodeError:
        if text.startswith(("{", "[")):
            raise ResponseFormatError("Malformed answer JSON")
        decoded = re.sub(r"^(?:the\s+)?answer\s*(?::|=|is\s)\s*", "", text, flags=re.IGNORECASE).strip()
    if isinstance(decoded, dict):
        if set(decoded) != {"answer"}:
            raise ResponseFormatError("Answer JSON must have exactly one answer field")
        decoded = decoded["answer"]
    if answer_type == "number":
        if isinstance(decoded, bool):
            raise ResponseFormatError("Boolean is not a numerical chart answer")
        if isinstance(decoded, int):
            return decoded
        if isinstance(decoded, float) and math.isfinite(decoded) and decoded.is_integer():
            return int(decoded)
        if isinstance(decoded, str) and re.fullmatch(r"[-+]?\d+(?:\.0+)?", decoded.strip()):
            return int(decoded.strip().split(".")[0])
        raise ResponseFormatError("Expected one exact integer, without units or explanation")
    if answer_type == "label":
        if not isinstance(decoded, str) or not decoded.strip() or len(decoded) > 128 or "\n" in decoded:
            raise ResponseFormatError("Expected one chart label")
        label = normalize_label(decoded)
        if not label:
            raise ResponseFormatError("Empty label")
        return label
    raise ValueError(f"Unsupported answer_type: {answer_type}")


def score_response(raw_response: str, expected_answer: str | int, answer_type: str) -> dict:
    try:
        parsed = parse_response(raw_response, answer_type)
        expected = normalize_label(str(expected_answer)) if answer_type == "label" else expected_answer
        return {"parsed_answer": parsed, "correct": parsed == expected, "status": "ok"}
    except ResponseFormatError as exc:
        return {"parsed_answer": None, "correct": False, "status": "format_error", "error": str(exc)}


def validate_response_records(tasks: list[dict], responses: list[dict], provider: str, model: str) -> None:
    """Re-score retained raw evidence before resuming or merging a measured run."""
    compute_metrics(tasks, responses, bootstrap_resamples=0)
    by_id = {task["id"]: task for task in tasks}
    for response in responses:
        task = by_id[response["task_id"]]
        for field in ("group_id", "variant", "family", "operation", "difficulty"):
            if response.get(field) != task[field]:
                raise ValueError(f"Retained response {field} mismatch: {task['id']}")
        if response.get("expected_answer") != task["answer"] or (response.get("provider"), response.get("model")) != (provider, model):
            raise ValueError(f"Retained response provenance mismatch: {task['id']}")
        if response["status"] == "request_error":
            if response.get("correct") is not False or response.get("parsed_answer") is not None:
                raise ValueError(f"Request failure cannot retain a successful score: {task['id']}")
            continue
        rescored = score_response(response.get("raw_response"), task["answer"], task["answer_type"])
        if any(response.get(field) != rescored[field] for field in ("status", "correct", "parsed_answer")):
            raise ValueError(f"Retained response score disagrees with raw evidence: {task['id']}")


def _configuration(config: dict) -> dict:
    config = dict(config)
    if "max_tokens" in config:
        if "max_new_tokens" in config:
            raise ValueError("Use either max_tokens or max_new_tokens")
        config["max_new_tokens"] = config.pop("max_tokens")
    unknown = set(config) - set(DEFAULT_CONFIG)
    if unknown:
        raise ValueError(f"Unsupported evaluation settings: {', '.join(sorted(unknown))}")
    resolved = DEFAULT_CONFIG | config
    for name in ("max_new_tokens", "max_pixels", "shard_count"):
        if isinstance(resolved[name], bool) or not isinstance(resolved[name], int) or resolved[name] < 1:
            raise ValueError(f"{name} must be a positive integer")
    if resolved["shard_count"] > 16 or not isinstance(resolved["shard_index"], int) or not 0 <= resolved["shard_index"] < resolved["shard_count"]:
        raise ValueError("Invalid group shard selection")
    if resolved["dtype"] not in {"auto", "float16", "float32", "bfloat16"}:
        raise ValueError("Unsupported dtype")
    if resolved["quantization"] not in {None, "int4"} or resolved["attention"] not in {"sdpa", "eager"}:
        raise ValueError("Unsupported quantization or attention; FlashAttention is not assumed")
    if not isinstance(resolved["timeout_seconds"], (int, float)) or not 1 <= resolved["timeout_seconds"] <= 1800:
        raise ValueError("timeout_seconds must be between 1 and 1800")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", resolved["api_key_env"]):
        raise ValueError("api_key_env must be an environment variable name, never a key value")
    url = urlparse(resolved["base_url"])
    if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("base_url must be HTTP(S) without credentials, query, or fragment")
    return resolved


def _selection(tasks: list[dict], limit: int | None, config: dict) -> list[dict]:
    groups = list(validate_task_groups(tasks).values())
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 3 or limit % 3:
            raise ValueError("limit must select complete groups: a positive multiple of 3")
        groups = groups[:limit // 3]
    selected_ids = {t["id"] for index, members in enumerate(groups)
                    if index % config["shard_count"] == config["shard_index"] for t in members}
    return [t for t in tasks if t["id"] in selected_ids]


def run_fingerprint(suite_fingerprint: str, provider: str, model: str, config: dict, task_ids: list[str]) -> str:
    return _hash(_canonical({"suite": suite_fingerprint, "provider": provider, "model": model,
                             "config": config, "task_ids": task_ids,
                             "prompt_version": PROMPT_VERSION, "prompt_template": PROMPT,
                             "evaluator_source_sha256": evaluator_source_fingerprint()}))


def evaluator_source_fingerprint() -> str:
    """Bind resume to the same parser/metrics implementation as the initial run."""
    directory = Path(__file__).parent
    return _hash((directory / "evaluation.py").read_bytes() + (directory / "metrics.py").read_bytes())


class _NoHostedRedirects(urlrequest.HTTPRedirectHandler):
    """Never forward a provider's bearer credential through an HTTP redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open_hosted_request(request, timeout):
    return urlrequest.build_opener(_NoHostedRedirects()).open(request, timeout=timeout)


class HostedAdapter:
    def __init__(self, model: str, config: dict):
        self.model, self.config = model, config
        self.key = os.environ.get(config["api_key_env"])
        if not self.key:
            raise ValueError(f"Set the environment variable {config['api_key_env']} to evaluate this provider")

    def describe(self) -> dict:
        return {"adapter": "openai-compatible", "endpoint": self.config["base_url"],
                "precision": "provider-managed", "temperature": 0, "max_new_tokens": self.config["max_new_tokens"]}

    def predict(self, image: Path, prompt: str) -> dict:
        payload = {"model": self.model, "temperature": 0, "max_tokens": self.config["max_new_tokens"],
                   "messages": [{"role": "user", "content": [
                       {"type": "text", "text": prompt},
                       {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(image.read_bytes()).decode("ascii")}},
                   ]}]}
        request = urlrequest.Request(self.config["base_url"].rstrip("/") + "/chat/completions",
                                     data=_canonical(payload), headers={"Content-Type": "application/json", "Authorization": "Bearer " + self.key})
        try:
            with _open_hosted_request(request, timeout=self.config["timeout_seconds"]) as result:
                response = json.loads(result.read().decode("utf-8"))
        except urlerror.HTTPError as exc:
            detail = exc.read(4096).decode("utf-8", errors="replace").replace(self.key, "[REDACTED]")
            raise RuntimeError(f"Hosted provider HTTP {exc.code}: {detail}") from None
        choices = response.get("choices", [])
        if not choices:
            raise RuntimeError("Hosted provider returned no model choice")
        content = choices[0].get("message", {}).get("content")
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if not isinstance(content, str):
            raise RuntimeError("Hosted provider returned no textual answer")
        source_usage = response.get("usage") or {}
        usage = {name: source_usage.get(source) for name, source in
                 (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens"), ("total_tokens", "total_tokens"))
                 if isinstance(source_usage.get(source), int)}
        return {"raw_response": content, "usage": usage,
                "provider_response_id": response.get("id"), "finish_reason": choices[0].get("finish_reason"),
                "reported_model": response.get("model", self.model)}


class TransformersAdapter:
    def __init__(self, model: str, config: dict):
        import torch
        import transformers
        from transformers import AutoModelForImageTextToText, AutoProcessor
        self.torch, self.transformers, self.config = torch, transformers, config
        device = config["device"]
        if device == "auto":
            device = "cuda:0" if torch.cuda.is_available() else "cpu"
        cuda = str(device).startswith("cuda")
        if cuda and not torch.cuda.is_available():
            raise RuntimeError("CUDA was requested but is unavailable")
        dtype_name = config["dtype"]
        if dtype_name == "auto":
            dtype_name = "float16" if cuda else "float32"
        if cuda and dtype_name == "bfloat16" and (torch.cuda.get_device_capability(device)[0] < 8 or not torch.cuda.is_bf16_supported()):
            raise RuntimeError("Native BF16 is unavailable on this GPU; use float16 on T4")
        kwargs = {"torch_dtype": getattr(torch, dtype_name), "attn_implementation": config["attention"],
                  "device_map": device, "trust_remote_code": False}
        revision = config.get("revision")
        if revision:
            kwargs["revision"] = revision
        if config["quantization"]:
            if not cuda:
                raise RuntimeError("This int4 configuration requires CUDA")
            from transformers import BitsAndBytesConfig
            kwargs["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                                               bnb_4bit_compute_dtype=getattr(torch, dtype_name))
        self.processor = AutoProcessor.from_pretrained(model, trust_remote_code=False, max_pixels=config["max_pixels"],
                                                       **({"revision": revision} if revision else {}))
        self.model = AutoModelForImageTextToText.from_pretrained(model, **kwargs).eval()
        self.device, self.dtype_name = device, dtype_name
        if cuda:
            torch.cuda.reset_peak_memory_stats()

    def describe(self) -> dict:
        torch = self.torch
        cuda = torch.cuda.is_available()
        devices = [{"index": i, "name": torch.cuda.get_device_name(i),
                    "total_memory_bytes": torch.cuda.get_device_properties(i).total_memory}
                   for i in range(torch.cuda.device_count())] if cuda else []
        return {"adapter": "transformers", "precision": self.config["quantization"] or self.dtype_name,
                "compute_dtype": self.dtype_name, "weight_quantization": self.config["quantization"],
                "torch_version": torch.__version__, "transformers_version": self.transformers.__version__,
                "model_class": type(self.model).__name__, "model_commit": getattr(self.model.config, "_commit_hash", None),
                "device": str(self.device), "devices": devices, "visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
                "attention": self.config["attention"], "max_pixels": self.config["max_pixels"],
                "max_new_tokens": self.config["max_new_tokens"], "do_sample": False,
                "peak_allocated_bytes": torch.cuda.max_memory_allocated() if cuda else None,
                "peak_reserved_bytes": torch.cuda.max_memory_reserved() if cuda else None}

    def predict(self, image: Path, prompt: str) -> dict:
        torch = self.torch
        messages = [{"role": "user", "content": [{"type": "image", "image": str(image)}, {"type": "text", "text": prompt}]}]
        inputs = self.processor.apply_chat_template(messages, tokenize=True, add_generation_prompt=True,
                                                    return_dict=True, return_tensors="pt")
        inputs = inputs.to(self.model.device)
        input_length = inputs["input_ids"].shape[-1]
        with torch.inference_mode():
            output = self.model.generate(**inputs, max_new_tokens=self.config["max_new_tokens"], do_sample=False)
        generated = output[:, input_length:]
        text = self.processor.batch_decode(generated, skip_special_tokens=True, clean_up_tokenization_spaces=False)[0]
        output_length = generated.shape[-1]
        image_grid = inputs.get("image_grid_thw")
        return {"raw_response": text, "usage": {"input_tokens": input_length, "output_tokens": output_length,
                "total_tokens": input_length + output_length},
                "processor_image_grid_thw": image_grid.detach().cpu().tolist() if image_grid is not None else None,
                "finish_reason": "token_limit" if output_length >= self.config["max_new_tokens"] else "eos"}

    def close(self):
        import gc
        del self.model
        del self.processor
        gc.collect()
        if self.torch.cuda.is_available():
            self.torch.cuda.empty_cache()


def _create_adapter(provider: str, model: str, config: dict):
    if provider == "transformers":
        return TransformersAdapter(model, config)
    if provider == "openai-compatible":
        return HostedAdapter(model, config)
    raise ValueError("Supported providers: transformers, openai-compatible")


def evaluate_suite(suite_dir: Path, run_dir: Path, provider: str, model: str,
                   limit: int | None = None, *, api_job_owner: dict | None = None, **config) -> dict:
    suite_dir, run_dir = Path(suite_dir).resolve(), Path(run_dir).resolve()
    if provider not in {"transformers", "openai-compatible"} or not isinstance(model, str) or not model.strip():
        raise ValueError("Choose a supported provider and a model name")
    resolved = _configuration(config)
    manifest, tasks, suite_hash = inspect_suite(suite_dir)
    tasks = _selection(tasks, limit, resolved)
    fingerprint = run_fingerprint(suite_hash, provider, model, resolved, [t["id"] for t in tasks])
    run_dir.mkdir(parents=True, exist_ok=True)
    lock = run_dir / ".evaluation.lock"
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise RuntimeError("Run is already locked. If a process crashed, inspect it before removing .evaluation.lock to resume") from None
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        lock_metadata = {"pid": os.getpid(), "created_at": _now()}
        if api_job_owner is not None:
            lock_metadata["api_job"] = api_job_owner
        json.dump(lock_metadata, handle)
    run = {}
    started = time.perf_counter()
    prior_runtime = 0.0
    adapter = None
    try:
        metadata_path, response_path = run_dir / "run.json", run_dir / "responses.jsonl"
        if metadata_path.exists():
            run = json.loads(metadata_path.read_text(encoding="utf-8"))
        responses = _read_jsonl(response_path)
        if run.get("fingerprint") and run["fingerprint"] != fingerprint:
            raise ValueError("Resume fingerprint mismatch: suite, model, prompt, configuration, or selected groups changed")
        if responses and not run.get("fingerprint"):
            raise ValueError("Cannot resume responses without a matching run fingerprint")
        validate_response_records(tasks, responses, provider, model)
        prior_runtime = float(run.get("runtime_seconds", 0))
        run = {**run, "id": run_dir.name, "suite_id": manifest["id"], "provider": provider, "model": model,
               "created_at": run.get("created_at", _now()), "completed_at": None, "status": "running",
               "config": resolved, "prompt_version": PROMPT_VERSION, "prompt_template": PROMPT,
               "evaluator_source_sha256": evaluator_source_fingerprint(),
               "suite_fingerprint": suite_hash, "fingerprint": fingerprint,
               "selection": {"requested_limit": limit, "task_count": len(tasks), "group_count": len(tasks) // 3,
                             "task_ids": [t["id"] for t in tasks], "splits": sorted({t["split"] for t in tasks})},
               "request_count": len(responses), "runtime_seconds": prior_runtime,
               "provenance": "Actual model requests; no simulated or fixture responses"}
        run.pop("error", None)
        _write_json(metadata_path, run)
        done = {r["task_id"] for r in responses}
        pending = [task for task in tasks if task["id"] not in done]
        if pending:
            adapter = _create_adapter(provider, model, resolved)
            run["runtime_environment"] = adapter.describe()
            _write_json(metadata_path, run)
        for task in pending:
            image = _image_path(suite_dir, task["image_path"])
            if _hash(image.read_bytes()) != task["image_sha256"]:
                raise ValueError(f"Frozen image changed during evaluation: {task['id']}")
            request_started = time.perf_counter()
            response = {"task_id": task["id"], "group_id": task["group_id"], "variant": task["variant"],
                        "family": task["family"], "operation": task["operation"], "difficulty": task["difficulty"],
                        "expected_answer": task["answer"], "provider": provider, "model": model, "created_at": _now(),
                        "raw_response": None, "parsed_answer": None, "correct": False, "usage": {}}
            try:
                result = adapter.predict(image, PROMPT.format(question=task["question"]))
                response.update(result)
                response.update(score_response(result["raw_response"], task["answer"], task["answer_type"]))
            except Exception as exc:
                message = str(exc)
                key = getattr(adapter, "key", None)
                if key:
                    message = message.replace(key, "[REDACTED]")
                response.update(status="request_error", error=f"{type(exc).__name__}: {message[:2000]}")
            response["latency_ms"] = round((time.perf_counter() - request_started) * 1000, 3)
            with response_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(response, ensure_ascii=False, allow_nan=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            responses.append(response)
            run["request_count"] = len(responses)
            run["runtime_seconds"] = round(prior_runtime + time.perf_counter() - started, 3)
            _write_json(run_dir / "metrics.json", compute_metrics(tasks, responses, bootstrap_resamples=0))
            _write_json(metadata_path, run)
        if inspect_suite(suite_dir)[2] != suite_hash:
            raise ValueError("Frozen suite changed during evaluation; results cannot be certified")
        run.update(status="complete", completed_at=_now(), request_count=len(responses),
                   runtime_seconds=round(prior_runtime + time.perf_counter() - started, 3))
        if adapter:
            run["runtime_environment"] = adapter.describe()
        _write_json(run_dir / "metrics.json", compute_metrics(tasks, responses))
        _write_json(metadata_path, run)
        return run
    except Exception as exc:
        # Do not mutate a pre-existing run when a resume identity check fails.
        if run.get("fingerprint") == fingerprint and run.get("status") == "running":
            message = str(exc)
            if adapter and getattr(adapter, "key", None):
                message = message.replace(adapter.key, "[REDACTED]")
            run.update(status="failed", completed_at=_now(), error=f"{type(exc).__name__}: {message[:2000]}",
                       runtime_seconds=round(prior_runtime + time.perf_counter() - started, 3))
            _write_json(run_dir / "run.json", run)
            _write_json(run_dir / "error.json", {"error": run["error"], "created_at": _now()})
        raise
    finally:
        try:
            if adapter and hasattr(adapter, "close"):
                adapter.close()
        finally:
            lock.unlink(missing_ok=True)


def merge_sharded_runs(suite_dir: Path, shard_dirs: list[Path], run_dir: Path) -> dict:
    """Merge complete disjoint group shards only after checking their provenance."""
    manifest, tasks, suite_hash = inspect_suite(suite_dir)
    shards = [json.loads((Path(path) / "run.json").read_text(encoding="utf-8")) for path in shard_dirs]
    if not shards:
        raise ValueError("No shards to merge")
    first = shards[0]
    count = first["config"]["shard_count"]
    if len(shards) != count or {r["config"]["shard_index"] for r in shards} != set(range(count)):
        raise ValueError("All distinct shard indexes are required")
    config = dict(first["config"], shard_count=1, shard_index=0)
    limit = first["selection"]["requested_limit"]
    selected = _selection(tasks, limit, config)
    results = []
    for path, shard in zip(shard_dirs, shards):
        normalized = dict(shard["config"], shard_count=1, shard_index=0)
        if shard["status"] != "complete" or shard["suite_fingerprint"] != suite_hash or normalized != config:
            raise ValueError("Shard status, suite, or configuration mismatch")
        if (shard["model"], shard["provider"], shard["prompt_version"], shard["selection"]["requested_limit"]) != (
            first["model"], first["provider"], PROMPT_VERSION, limit):
            raise ValueError("Shard model, provider, prompt, or limit mismatch")
        expected = _selection(tasks, limit, shard["config"])
        if shard["fingerprint"] != run_fingerprint(suite_hash, shard["provider"], shard["model"], shard["config"], [t["id"] for t in expected]):
            raise ValueError("Shard fingerprint mismatch")
        part = _read_jsonl(Path(path) / "responses.jsonl")
        validate_response_records(expected, part, shard["provider"], shard["model"])
        if {r["task_id"] for r in part} != {t["id"] for t in expected}:
            raise ValueError("A complete shard is missing responses")
        results.extend(part)
    metrics = compute_metrics(selected, results)
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    if (run_dir / "responses.jsonl").exists():
        raise ValueError("Merge output already contains responses; use a new run directory")
    by_id = {r["task_id"]: r for r in results}
    with (run_dir / "responses.jsonl").open("w", encoding="utf-8") as handle:
        for task in selected:
            handle.write(json.dumps(by_id[task["id"]], ensure_ascii=False, allow_nan=False) + "\n")
    run = {"id": run_dir.name, "suite_id": manifest["id"], "provider": first["provider"], "model": first["model"],
           "status": "complete", "created_at": min(r["created_at"] for r in shards),
           "completed_at": max(r["completed_at"] for r in shards), "config": config,
           "prompt_version": PROMPT_VERSION, "prompt_template": PROMPT, "suite_fingerprint": suite_hash,
           "evaluator_source_sha256": evaluator_source_fingerprint(),
           "fingerprint": run_fingerprint(suite_hash, first["provider"], first["model"], config, [t["id"] for t in selected]),
           "selection": {"requested_limit": limit, "task_count": len(selected), "group_count": len(selected) // 3,
                         "task_ids": [t["id"] for t in selected], "splits": sorted({t["split"] for t in selected})},
           "request_count": len(results), "runtime_seconds": max(r["runtime_seconds"] for r in shards),
           "aggregate_worker_seconds": sum(r["runtime_seconds"] for r in shards),
           "runtime_environment": {"replicas": count, "workers": [r.get("runtime_environment") for r in shards]},
           "provenance": "Merged actual model responses from verified disjoint group shards",
           "shard_fingerprints": [r["fingerprint"] for r in shards]}
    _write_json(run_dir / "run.json", run)
    _write_json(run_dir / "metrics.json", metrics)
    return run
