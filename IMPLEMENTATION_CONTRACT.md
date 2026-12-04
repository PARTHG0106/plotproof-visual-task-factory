# PlotProof implementation contract

## Shared paths and ownership

- Root owns `plotproof/api.py`, `plotproof/cli.py`, `plotproof/storage.py`, dependency files, Docker, integration, and project documentation.
- Core agent owns `plotproof/core.py`, `plotproof/render.py`, `plotproof/validation.py`, and core tests.
- Evaluation agent owns `plotproof/evaluation.py`, `plotproof/metrics.py`, `scripts/build_kaggle.py`, Kaggle evaluation notebook source/template, and evaluation tests.
- Frontend agent owns `web/` only.

Do not modify other owners' files without coordinating. All agents share the project directory.

## Task representation

All records are JSON dictionaries. A task has `id`, `group_id`, `seed`, `split` (development/test), `variant` (base/evidence/style), `family` (grouped_bar/stacked_bar/line), `operation` (lookup/ranking/aggregation/difference/conditional/trend), `difficulty` (easy/medium/hard), `question`, `answer` (string or integer), `answer_type` (label/number), `program` (structured interpreter arguments), `chart` (`categories`, `series`, `values` as series-major integer matrix, `title`, `unit`), `style` (palette and legend layout), `intervention` (base reference and changed cells/presentation), `validation` (`accepted`, list of `checks` with name/passed/detail, limitations), `image_path` (relative to suite root), `image_sha256`, and `task_sha256`.

Each group contains exactly three tasks: base, evidence (one meaningful data cell change causing a different answer), and style (restyle base; same chart data/program/question/answer). All group members have the same split. Generation is seeded, bounded, and rejects invalid/tied/undiscriminable tasks. Only validated groups enter the accepted suite; record rejections.

## Core callable interface

`generate_group(seed: int, family: str, operation: str, difficulty: str='medium', split: str='test') -> list[dict]` generates three task specs, before rendering.

`solve(chart: dict, program: dict) -> str|int` primary interpreter.

`independent_solve(chart: dict, program: dict) -> str|int` separately implemented verifier.

`render_task(task: dict, output_path: Path) -> dict` writes PNG and returns renderer manifest for audits (geometry/text bounding boxes/color/axis information). It does not mutate input.

`validate_task(task: dict, image_path: Path, render_manifest: dict) -> dict` returns validation record, including independent answer agreement, final-image pixel/geometry checks, label readability checks implemented, collision/clipping checks, and explicit limits. No model-generated ground truth. A renderer manifest by itself is not image evidence.

`validate_group(tasks: list[dict]) -> dict` checks expected semantic/style relations and shared split. Root runs it after each task validates.

## Suite layout

`data/suites/<suite_id>/manifest.json`, `tasks.jsonl`, `rejections.jsonl`, `images/<task_id>.png`, `render/<task_id>.json`. Manifest has `id`, `created_at`, `seed`, `group_count`, `task_count`, `rejected_groups`, `coverage`, `generator_version`, and content hash. Freeze suites: never rewrite task specs/images after evaluation.

Runs: `data/runs/<run_id>/run.json`, `responses.jsonl`, `metrics.json`, optional `error.json`. Run metadata has `id`, `suite_id`, `provider`, `model`, `status`, `created_at`, `completed_at`, `config`, real request count, and runtime. No fabricated or fixture model responses in product views. `status` pending/running/complete/failed.

## Evaluation callable interface

`evaluate_suite(suite_dir: Path, run_dir: Path, provider: str, model: str, limit: int|None=None, **config) -> dict` writes run/response/metrics artifacts and returns run metadata. Supported local `transformers` and hosted `openai-compatible` provider; keys only environment variables. Can add image-based deterministic diagnostic baseline if explicitly named and never represented as a VLM. Default evaluate every task; any limit must use complete groups and be recorded. Resume behavior must match suite/model/prompt/config hash.

Each response record: `task_id`, `group_id`, `variant`, `family`, `operation`, `difficulty`, `expected_answer`, `raw_response`, `parsed_answer`, `correct`, `status` (ok/format_error/request_error), `latency_ms`, `usage`, and error if relevant. Record provider/model/precision/prompt in run metadata. Scoring accepts unambiguous normalized labels or exact integers; failures stay in denominators.

`compute_metrics(tasks: list[dict], responses: list[dict]) -> dict` reports accuracy denominators, correct paired evidence responses, style correctness/consistency (separately), breakdowns, uncertainty grouped by group_id, failure types, latency and observed usage. Only actual responses contribute; missing responses reported separately.

Kaggle builder packages only allowlisted app Python sources, pinned requirements and selected suite; never credentials or entire workspace. Private notebook, exact accelerator selection verified before launching. Use two model sizes on same frozen test groups if access/quota supports it; first run small profile then full measured run. GPU precision FP16 on T4; avoid unsupported FlashAttention-2. Preserve source and output manifests.

## HTTP API for frontend

- `GET /api/health` -> `{status, version}`
- `GET /api/overview` -> `{suites: [...], runs: [...], totals:{suites,tasks,groups,runs}, capabilities:{families,operations,difficulties}, compute:{...}}`
- `POST /api/suites` body `{seed:int, groups:int (1..400), difficulty:'easy'|'medium'|'hard', split:'development'|'test'}` -> manifest. Small local preview; bulk defaults to Kaggle. Generation may run synchronously for small batches; UI shows loading.
- `GET /api/suites/:suite_id` -> `{manifest, tasks:[...]}`
- `GET /api/suites/:suite_id/tasks/:task_id` -> task including validation and image URL.
- `GET /api/suites/:suite_id/images/:task_id.png` -> PNG
- `GET /api/suites/:suite_id/export` -> ZIP reproducible package
- `POST /api/runs` body `{suite_id,provider,model,base_url?,api_key_env?,limit?}` -> run metadata, evaluation background job.
- `GET /api/runs/:run_id` -> `{run,metrics,responses}`
- `GET /api/runs/:run_id/export` -> ZIP
- `POST /api/audit-demo` body `{suite_id,task_id,mutation:'bar_geometry'|'missing_label'|'wrong_answer'}` -> `{original,mutated_image_url?,validation}`. Reject with genuine checks; never alter frozen accepted suite.

Frontend uses relative `/api`, Vite proxy to port 8000. API serves built frontend from `web/dist`; local frontend port 5173. Product views label provenance and actual limitations. No fake evaluation metrics. Seeded sample suite allowed as generated data with no model result claims.

## Product design

Professional scientific tool: dark ink/nav, warm off-white canvas, blue chart accent, restrained orange interventions; spacious typography, readable chart area. Main workflow: generate suite, inspect task triplet and validation, launch/view real evaluations, inspect failures, export. Initial metrics show only real data and explicit unevaluated state. Show source chart values only behind reveal/evidence controls, not as model inputs. Functional loading/error/empty states and responsive layout.
