# PlotProof

PlotProof generates validated chart reasoning tasks and evaluates whether a vision model follows changes in the evidence. Each group has a base chart, a one-cell intervention that changes the correct answer, and a restyled base chart whose answer stays the same.

Built for Innodata AI Hackathon Track 2, Visual Task Factory. The model receives only the chart and question. Ground truth comes from seeded integer data and two separate interpreters. A controlled raster audit checks the saved PNG's geometry, labels, scale, legend and contrast before acceptance.

## Submission materials

The dated delivery location is the [4 December 2026 submission release](https://github.com/PARTHG0106/plotproof-visual-task-factory/releases/tag/submission-2026-12-04). Its asset inventory records publication availability:

- [Final presentation PDF](https://github.com/PARTHG0106/plotproof-visual-task-factory/releases/download/submission-2026-12-04/PlotProof_Submission_Final_20261204.pdf) — 11 visually reviewed pages, 4.03 MB.
- [Judge evidence ZIP](https://github.com/PARTHG0106/plotproof-visual-task-factory/releases/download/submission-2026-12-04/PlotProof_Judge_Evidence_20261204.zip) — retained suites, raw model runs, audit receipts and source provenance.
- [Narrated walkthrough MP4](https://github.com/PARTHG0106/plotproof-visual-task-factory/releases/download/submission-2026-12-04/PlotProof_Walkthrough_20261204.mp4) — 2:43, edited actual-application screenshots with synthesized narration. It shows recorded inference, with no claim of a new GPU run.

See [delivery and verification details](docs/DELIVERY_20261204.md). The source checkout deliberately excludes credentials, generated datasets, archived notebooks, local audit logs and organizer-owned source materials. Historical inline paths in the reports refer to the separate evidence package or locally archived organizer material; they are not promises that every such file is in this checkout. The official guide/template links remain in the [original project decision](PROJECT_DECISION.md).

## Run the dashboard

Docker Desktop must be running with Linux containers:

```sh
docker compose up --build -d
```

Open http://127.0.0.1:8000. Generate a small suite, inspect its triplets, reveal validation evidence, try a deliberately corrupted chart, and export the frozen package. The dashboard supports up to 18 preview groups; use Kaggle CPU for bulk generation. Existing artifacts in `data/` are mounted into the container.

For local development, use Python 3.12 and Node.js 22:

```sh
python -m venv .venv
# Activate .venv using your shell, then:
python -m pip install -r requirements-dev.txt
npm --prefix web ci
npm --prefix web run build
python -m plotproof.cli serve
```

For a live frontend development server, run `npm --prefix web run dev` in a second terminal. Vite proxies `/api` to port 8000.

## Generate, validate, regenerate, export

These Docker commands use the same dependency environment as the dashboard:

```sh
docker compose exec plotproof python -m plotproof.cli generate --seed 42 --groups 18 --difficulty medium --split development
docker compose exec plotproof python -m plotproof.cli verify /app/data/suites/SUITE_ID
docker compose exec plotproof python -m plotproof.cli verify /app/data/suites/SUITE_ID --regenerate
docker compose exec plotproof python -m plotproof.cli export suites SUITE_ID
```

Replace `SUITE_ID` with the returned manifest ID. `verify --regenerate` creates fresh specifications and images in temporary storage and compares their hashes with the frozen originals. It does not overwrite a suite. Failed candidates are retained in `rejections.jsonl`; incomplete failed builds retain a diagnostic under `.build-*`.

All 18 family/operation combinations are supported: grouped bars, stacked bars and lines; lookup, ranking, aggregation, difference, conditional ranking and largest consecutive increase. Easy/medium/hard change density and series count. Exact operands are printed on each chart, so these tasks test reasoning and label binding rather than unlabelled numerical estimation.

## Real model evaluation

Kaggle T4x2 is the primary inference path. A hosted OpenAI-compatible vision endpoint is also supported. Set its key in the server environment before launch; no key belongs in a request field or repository file:

```sh
# Set PLOTPROOF_API_KEY in your shell, then:
python -m plotproof.cli evaluate data/suites/SUITE_ID --run-dir data/runs/my-model-run --provider openai-compatible --model YOUR_VISION_MODEL --base-url https://YOUR_ENDPOINT/v1
```

The Docker service can receive a shell key with `docker compose run --rm -e PLOTPROOF_API_KEY plotproof python -m plotproof.cli evaluate ...`. For dashboard evaluations, configure `PLOTPROOF_API_KEY` and `PLOTPROOF_BASE_URL` in the server environment before launch. The default endpoint is `https://api.openai.com/v1`; browser requests cannot choose a different credential or destination. Hosted requests reject redirects. The trusted CLI still supports explicit `--base-url` and `--api-key-env` settings.

Limits must select whole triplets. Runs save raw responses, scored answers, observed usage, latency, model revision/precision, prompt, frozen suite identity, and failures. Resume requires the same configuration and rechecks stored scores against raw responses. Missing responses and request/format failures stay visible in denominators. Style consistency is reported separately from correctness.

## Kaggle CPU and GPU workflow

Install the official `kaggle` CLI in an environment where it is on PATH. Place the authorized profile at `kaggle-nilesh.json`, or set `PLOTPROOF_KAGGLE_PROFILE` to another local file. The wrapper loads it only into the child environment. Notebook uploads contain an explicit source allowlist and hashes, and are private by default.

```sh
python scripts/build_kaggle.py --mode generate --output notebooks/my-cpu-run --account YOUR_KAGGLE_ACCOUNT --slug plotproof-my-cpu-run --seed 93000 --groups 120 --difficulty medium --split test
python scripts/kaggle_remote.py kernels push -p notebooks/my-cpu-run -t 3600
python scripts/kaggle_remote.py kernels status YOUR_KAGGLE_ACCOUNT/plotproof-my-cpu-run
python scripts/kaggle_remote.py kernels output YOUR_KAGGLE_ACCOUNT/plotproof-my-cpu-run -p remote-output/my-cpu-run
```

For a GPU job, attach the completed private CPU notebook output. GPU inference verifies actual device count and Tesla T4 names before loading a model:

```sh
python scripts/build_kaggle.py --mode evaluate --output notebooks/my-gpu-run --account YOUR_KAGGLE_ACCOUNT --slug plotproof-my-gpu-run --input-kernel YOUR_KAGGLE_ACCOUNT/plotproof-my-cpu-run --models Qwen/Qwen3-VL-2B-Instruct --replicas 2 --required-gpus 2 --max-pixels 786432 --max-new-tokens 64
python scripts/kaggle_remote.py kernels push -p notebooks/my-gpu-run -t 3600 --accelerator NvidiaTeslaT4
python scripts/kaggle_remote.py kernels status YOUR_KAGGLE_ACCOUNT/plotproof-my-gpu-run
python scripts/kaggle_remote.py kernels output YOUR_KAGGLE_ACCOUNT/plotproof-my-gpu-run -p remote-output/my-gpu-run
```

Use an exact model `--revision` for final comparisons and the same frozen task cohort for both models. Retrieve and inspect artifacts before claiming a run succeeded. `plotproof-artifacts.zip` contains `data/suites/...` and `data/runs/...`; copy these verified directories into the local `data/` tree for the dashboard. Never extract an untrusted archive without checking its paths. See [KAGGLE_COMPUTE.md](KAGGLE_COMPUTE.md) for verified runtime evidence and [docs/MEASURED_RESULTS.md](docs/MEASURED_RESULTS.md) for measured findings.

## Verify the implementation

```sh
python -m pytest -q
npm --prefix web test
npm --prefix web run build
```

Tests cover independent calculations, all supported semantic combinations, altered answers and companions, erased or forged chart evidence, resume/merge integrity, complete group selection and private notebook allowlists. Tests that mock provider responses check evaluator behavior; they never appear as real model results in the dashboard.

The integrated 4 December 2026 check passed **250 Python tests**, with zero failures, errors or skips, in 68.407 seconds. The earlier 226-test audit result remains a historical record. Seven frontend tests and the TypeScript/Vite production build also passed. These local tests do not establish CUDA compatibility. Rebuilding `docs/MEASURED_RESULTS.md` with `python scripts/build_evidence_report.py` requires the retained evidence and recheck receipt; a bare source checkout starts without those datasets, so restore them before regenerating the report.

## Audit and portable evidence

The [engineering audit](docs/ENGINEERING_AUDIT_20261202.md) records the original findings, implemented fixes, exact test environments, performance measurements and remaining limitations. Dependency updates apply to new execution; retained suites and model runs preserve their original source and runtime provenance. A historical rendering environment may be needed for exact byte regeneration of those originals.

The portable judge bundle contains three frozen bulk suites and both matched held-out model runs. Its builder and offline verifier are in `scripts/build_judge_bundle.py` and `scripts/verify_judge_bundle.py`. Building that historical bundle requires the retained artifacts and archived source payloads, which are distributed separately from this source checkout. Verification re-scores saved responses without calling a model. Install the documented dependencies before running it offline:

```sh
python scripts/verify_judge_bundle.py downloads/PlotProof_Judge_Evidence_20261204.zip
# If its hash was obtained through a separately trusted channel:
python scripts/verify_judge_bundle.py downloads/PlotProof_Judge_Evidence_20261204.zip --expected-sha256 YOUR_TRUSTED_ARCHIVE_SHA256
```

Download the ZIP from the dated release to the `downloads/` directory first. Only after verification succeeds, extract it into a new, empty review directory. To inspect the recorded results in a fresh dashboard checkout, copy the verified package's `data/suites/` and `data/runs/` directories into the project's `data/` directory before starting the dashboard. Preserve their relative paths and never overwrite an existing suite or run. Retained reports and audit receipts are under the package's `reports/` directory; historical paths such as `output/audit/` describe their original project locations. These reports are not needed for ordinary dashboard startup. The standalone verifier is also included in the package. File hashes detect changes relative to the bundle manifest; an embedded manifest alone cannot authenticate its publisher.

Keep the dashboard bound to localhost as in Compose. Set `PLOTPROOF_ACCESS_PASSWORD` to enable browser-compatible login with username `plotproof`; it protects dashboard assets, API reads/writes, images, exports and documentation. The health endpoint stays public for container checks. For shared access, configure this separate workbench password and an HTTPS reverse proxy while keeping the upstream port on loopback. See [deployment security](docs/DEPLOYMENT_SECURITY.md). API evaluation work admits at most two running and six queued jobs, returning HTTP 429 when full. On startup, only jobs owned by a demonstrably dead local API process are marked failed; CLI, live-process and foreign-host locks are preserved. Interrupted work is never automatically retried against a paid provider. Inspect retained responses before resuming with the original source/configuration identity.

The optional password provides one shared workbench credential. It does not add per-user accounts, roles, automatic TLS or application rate limiting. An unset password keeps anonymous localhost behavior.

Compose sets `PLOTPROOF_JOB_HOST=plotproof-local` so ownership survives recreation of its container. Give each independent host/stack a distinct value when sharing storage. Native runs use their machine hostname by default. Additional reverse-proxy hosts and browser origins can be registered through comma-separated `PLOTPROOF_ALLOWED_HOSTS` and `PLOTPROOF_ALLOWED_ORIGINS`; these settings do not provide authentication.

## Evidence and limitations

- [Technical report](docs/TECHNICAL_REPORT.md)
- [Validation report](docs/VALIDATION_REPORT.md)
- [Measured results](docs/MEASURED_RESULTS.md)
- [Demo script](docs/DEMO_SCRIPT.md)
- [Original decision and event requirements](PROJECT_DECISION.md)
- [Dated delivery record](docs/DELIVERY_20261204.md)

Raster checks are specific to the controlled renderer and embedded font. They are not general OCR or a human perceptual study. Synthetic charts do not establish reliability on all business reports. Density labels are not calibrated model ability levels. Inference uses pretrained models; no training or fine-tuning is claimed.

The retained comparison evaluated the same 300 synthetic tasks: Qwen3-VL-2B scored 152/300 (50.7%) and 4B scored 203/300 (67.7%). The 17.0-point paired difference has a 10.0–23.7-point group-bootstrap 95% interval. Those historical runs used Transformers 4.57.1. The updated optional inference pins passed a CPU fixture and a separate [CUDA/T4 compatibility check](docs/GPU_VERIFICATION_20261205.md): three actual 2B requests, 3/3 correct, with Transformers 5.10.1 and Accelerate 1.15.0. That development smoke does not establish full-cohort or 4B results under the new pins.

Hack2skill marked the prototype as Submitted on 4 December 2026. The [delivery record](docs/DELIVERY_20261204.md) links the verified public walkthrough, final PDF, and dated evidence release.
