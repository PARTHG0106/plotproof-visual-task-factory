# PlotProof engineering audit and improvements

Audit started 2 December 2026; verification and packaging finished on 4 December (Asia/Kolkata). The dated filenames identify the audit start. Machine receipts retain their actual UTC timestamps.

## Original assessment and scope

PlotProof already implements the core Track 2 objective: generate controlled chart questions, independently validate answers and saved images, then evaluate real vision-language models on complete base/evidence/style triplets. It is a local React/TypeScript/Vite dashboard and FastAPI modular monolith, with a reusable Python library, file-backed frozen artifacts, and private Kaggle batch execution. A database or framework rewrite would add migration risk without a measured benefit at the present scale.

The review read the attached audit request, the referenced chat and its linked development-history chats, organizer requirements saved in `sources/OFFICIAL_TECHNICAL_GUIDE.md`, project decisions, contracts, actual source, tests, deployment files and retained evidence. Seven independent specialist reviews covered architecture, code quality, performance, security, testing, dependencies/infrastructure and research validity. Important defects were independently reproduced. Findings in conversations were checked against code rather than accepted as authority. No applicable `AGENTS.md` was found.

The initial Python baseline passed **153 tests**; the frontend passed **six tests** and its production build. That baseline used Python 3.12.16 with the old venv's pinned package directory, not its broken launcher. A separate fresh environment was then created for final pins. The old `.local/venv` points at a removed bundled runtime and was preserved.

The local evidence inventory is six suites / **1,095 tasks**, including three bulk suites / **1,080 tasks**, and three recorded runs. Independent rescoring of all **603 responses**, full metrics and suite fingerprints matched retained results. The matched held-out comparison remains 2B **152/300** and 4B **203/300**; the historical pilot is separately **3/3**. This audit did not run new model inference.

## Prioritized findings and implementation plan

Severity describes practical impact; High security issues depend on access to the local API or the affected artifact path. No Critical issue was established. Locations name the final implementation so reviewers can inspect the fix. Complexity and regression risk are relative to this project. These are defects or measured costs, not stylistic preferences.

| Priority / severity | Affected code and original problem | Why it matters and selected remedy | Complexity / expected benefit / regression risk |
| --- | --- | --- | --- |
| 1 / High | `plotproof/api.py:preflight_run`, `plotproof/evaluation.py:HostedAdapter`: clients could name any server environment variable and any endpoint. A synthetic key was observed in a mocked attacker-destination request. | Dashboard credentials and endpoint now come from fixed server configuration; conflicting client fields fail before queuing. Hosted redirects are refused. Trusted CLI endpoint/key selection remains available. | Medium / closes credential forwarding and caller-controlled SSRF / Medium: custom dashboard endpoints must be configured on the server. |
| 2 / High | `requirements.txt`, `plotproof/api.py`: FastAPI 0.115.12 forced Starlette below 0.47, including known Range-header CPU exhaustion and Windows StaticFiles SMB disclosure. | Pin compatible FastAPI 0.165.0 and Starlette 1.10.0, verify the exact environment and Linux image. | Medium / removes reachable known dependency vulnerabilities / Medium: framework compatibility requires API and container checks. |
| 3 / Medium | `plotproof/validation.py:validate_task`, `plotproof/api.py:audit_demo`, `requirements.txt`: arbitrary Pillow decoders ran before format/dimension validation; Pillow 11.3 had known advisories. | Pin Pillow 13.0.0; allow PNG only and require RGB/1280×800 headers before decoding. Preserve original images/runtime provenance. | Medium / reduces native decoder attack surface / Medium: old PNG regeneration requires its original renderer environment. |
| 4 / Medium | `plotproof/storage.py:load_suite`, `plotproof/api.py:get_suite/get_task/get_image`: altered answers and PNGs could retain stored accepted flags in the dashboard. | Check frozen task-file hash, task fingerprints, identities, groups and recorded acceptance; check image hashes before display/export. The API explicitly distinguishes current byte integrity from historical raster acceptance. | Medium / protects the product's principal evidence claim / Low–Medium: checked all retained suites for compatibility. |
| 5 / Medium | `plotproof/storage.py:verify_suite`, `plotproof/api.py:get_image`: a missing `tasks.jsonl` escaped the verifier; a missing PNG produced HTTP 500 via deferred FileResponse access. | Read required bytes inside the verifier's guarded boundary; check images before returning FileResponse. Missing files receive 404; damaged evidence receives a structured failure. | Low / predictable damaged-artifact behavior / Low. |
| 6 / Medium | `plotproof/api.py:preflight_run`: whitespace models and incomplete-triplet limits returned pending and were queued. | Validate model, provider, configuration, selection and suite images before writing run metadata or reserving work. | Low / avoids invalid jobs and misleading acceptance / Low. |
| 7 / Medium | `plotproof/jobs.py`, API lifespan: the executor had unlimited queued admission and no restart reconciliation. | Admit two running plus six queued jobs, return 429 when full, release capacity after completion/cancel/failure. Fail only proven-dead local API-owned jobs on startup; preserve responses and live/CLI/foreign/ambiguous locks. No automatic provider retries. | Medium / bounded resource use and truthful interrupted-run status / Medium: conservative owner/process tokens and lifecycle tests protect live work. |
| 8 / Medium | `notebooks/templates/runtime.py:_import_kernel_suite`: all archive members were retained decompressed in memory with no quota. | Preflight 25,000 members, 64 MiB/member and 2 GiB total; enforce actual bytes while streaming to staging; validate CRC/path/link/duplicate/existing destinations before publication; roll back failed publication. | Medium / bounds memory and decompression cost / Low–Medium: quota tests include a supported 400-group-shaped suite. |
| 9 / Medium | `web/src/runEvidence.ts:assertComparableRuns`: same-suite/task comparisons accepted different prompts and evaluator code. | Require matching nonempty prompt version and evaluator-source hash, as the report builder already did. Show inference settings for inspection. | Low / prevents attributing prompt/scorer differences to model quality / Low: incomplete historical provenance is rejected for matched comparisons. |
| 10 / Medium | `docs/DEMO_SCRIPT.md`, submission fields: a portable evidence package was claimed but absent. | Implement allowlisted builder and offline verifier, include real frozen suites/runs and hash-matching historical source payloads, and build a concrete package. Never execute archive historical code or call a model during verification. | Medium / makes organizer evidence inspectable and portable / Low–Medium: safety, tamper and source/cohort identity regressions. |
| 11 / Low | `plotproof/storage.py:read_jsonl`, `plotproof/api.py:get_run`: polling could parse a partially appended UTF-8/JSON record. | Active polling exposes newline-complete records only; malformed complete lines and completed/resumed runs remain strict. | Low / avoids transient live-poll errors / Low. |
| 12 / Low | `plotproof/render.py:_font`, `plotproof/validation.py:_font`: repeated font construction occurred dozens of times per image. | Add independent bounded caches per thread, preserving separate raster/oracle calculations. | Low / measured 25–34% combined render/audit time reduction / Low: exact PNG, manifest and audit equality tested. |
| 13 / Low | `web/src/App.tsx`, `web/src/types.ts`: each live poll redundantly refreshed overview; types declared `content_hash`/`runtime` instead of emitted fields. | Refresh overview when a run finishes while retaining its independent timer; correct `content_sha256`/`runtime_seconds` and provenance interfaces. | Low / fewer requests and accurate contracts / Low; no database or pagination rewrite. |
| 14 / Low | `.dockerignore`, `Dockerfile`: generated evidence could inflate build context; no container health declaration. | Exclude output/build/dependency artifacts and add a health check using the existing HTTP endpoint. | Low / small repeatable image context and observable health / Low. |
| 15 / Low | Submission fields named a nonexistent final PDF. | Correct the instructions to distinguish the editable final draft, earlier PDF and outstanding final visual/export verification. | Low / avoids claiming a stale export is final / Low; deck contents were not changed in this engineering audit. |

A basic local Host/Origin boundary was also added against DNS rebinding and unsafe cross-origin writes. It does not replace authentication. The unused direct Requests dependency was removed; its advisory affected a utility this project did not call, so no Requests application exploit is claimed.

## Implemented behavior and compatibility

Valid generation, task operations, CLI invocation, frozen exports, hosted inference and Kaggle workflows are retained. The two answer interpreters and independent raster calculations remain separate. New generation receives new source provenance. Historical task specifications, images, acceptance records, model responses and metrics are never rewritten to match new code.

Dashboard hosted configuration is now `PLOTPROOF_API_KEY` plus server `PLOTPROOF_BASE_URL` (default `https://api.openai.com/v1`). Same-valued legacy request fields remain accepted; arbitrary request-selected secrets/endpoints do not. Configure these on the server before launch. The CLI still permits explicitly selected operator endpoints/environment variables.

API jobs record local host, PID, process creation token and session ownership independently of evaluation fingerprints. Compose uses a stable `PLOTPROOF_JOB_HOST=plotproof-local` namespace across recreation; independent hosts/stacks sharing storage must use distinct namespaces. Orphans are marked failed without repeating requests. A source/configuration mismatch still prevents resuming old measured runs under changed evaluator code.

## Measurements

`output/audit/font-benchmark-20261202.json` compares the saved original source with final source in the **same** Python 3.12.16 / Pillow 13.0.0 / NumPy 2.2.6 runtime. Each condition has 20 interleaved samples; values are medians. System load affects absolute timings. These are local microbenchmarks, not claimed Kaggle throughput or end-to-end model speedups.

| Medium chart family | Render before → after | Validation before → after | Combined time reduction |
| --- | --- | --- | --- |
| Grouped bars | 60.752 → 50.738 ms | 70.400 → 47.242 ms | 25.29% |
| Stacked bars | 69.523 → 51.012 ms | 79.268 → 47.023 ms | 34.11% |
| Lines | 67.024 → 58.870 ms | 78.913 → 50.651 ms | 24.95% |

All compared PNG bytes, complete renderer manifests and complete validation dictionaries were identical. Regression tests additionally cover all three variants and cache separation/boundedness.

Before changes, a 360-task suite load measured 14.58 ms, a six-suite/three-run overview 11.30 ms, a 300-response run parse 3.71 ms, and 100-group final bootstrapping 35.89 ms. Those measurements do not justify a database, broker or incremental-response rewrite at current scale. Full hash checks deliberately add I/O to opening/displaying evidence; correctness takes precedence over a cache that might hide tampering.

## Verification and evidence

The final integrated run passed **226 Python tests, zero failures/errors/skips**, in 518.368 seconds. This completed run is recorded in `output/audit/full-test-results-20261202.xml`; its result was recovered after the interrupted chat. All application and test changes preceded that run. Seven frontend tests, TypeScript compilation and the production frontend build passed again on 4 December. The frontend dependency audit reported zero listed vulnerabilities. The optional GPU requirements were then updated separately; their environment passed `pip check`, and a CPU-only fixture resolved Qwen3-VL's `AutoModelForImageTextToText` and processor classes. The exact candidate versions have no listed advisories in the saved PyPI metadata snapshot. This did not verify CUDA/T4 inference.

The isolated environment uses FastAPI 0.165.0, Starlette 1.10.0, Uvicorn 0.34.2, Pydantic 2.11.4, NumPy 2.2.6, Pillow 13.0.0, HTTPX 0.28.1 and pytest 8.3.5. `pip check` passed. Version-specific PyPI advisory metadata reported zero listed advisories across the 18 selected direct/framework/HTTP runtime packages checked; this is a dated dependency check, not a proof of no vulnerabilities. The frontend dependency audit and production build are separately recorded.

The Docker image builds the frontend with `npm ci` and installs final Python pins on Linux. The initial smoke attempt using a Windows-mounted temporary directory exceeded its 120-second generation timeout under system load, leaving a diagnostic staging directory. It is preserved. The subsequent isolated Linux-storage workflow **passed**: 54 tasks cover all 18 family/operation pairs; suite/image/export requests, three corruption rejections, CLI verification, exact regeneration, Host/Origin checks, `pip check`, container health and persistence after restart all passed. Its receipt binds image `sha256:a593de40b8fbb4e26d1f5c4d9563c4cb3aba3c242d3a0bb419d8fe8bc1bb1c83`, two CPUs and 768 MiB memory. The temporary Linux volume was removed after success. This establishes the Linux volume workflow; the failed Windows bind-mount attempt is not counted as a pass. Docker was stopped when results were collected on 4 December; no fresh container run is implied.

The current-source raster recheck accepted **all 1,080 bulk tasks** and separately binds unchanged original bytes. The historical three-task pilot fails the newer gate because of its old chart template; this expected historical failure remains visible. Newly generated suites pass exact regeneration within their recorded environment. A final byte comparison confirms all **2,217 original suite/run files are unchanged**, with no new data files. The measured-results report was regenerated using the completed test log and the current-source raster receipt.

## Files and reproducibility

`output/audit/modifications-20261202.json` lists every changed/created project file and before/after hashes. The original source snapshot and baseline inventory are preserved under `.local/audit-20261202/before` and `baseline-files.json`. No project file, dataset, credential or local configuration was removed. The existing project files were untracked when this audit began; no commit, branch publication or remote write is implied.

Modified application areas are API/jobs/evaluation transport, storage, renderer/auditor, Kaggle runtime/builder, frontend contracts/comparisons/polling, dependency/container configuration and corresponding documentation/tests. New files provide job ownership/recovery, focused regressions, the judge-bundle builder/verifier, this report and dated verification receipts. Generated temporary test data stays in temporary folders or `.local`; frozen-data preservation is checked against all original suite/run file hashes.

To build and verify the portable evidence package after installing dependencies:

```sh
python scripts/build_judge_bundle.py --output output/submission/PlotProof_Judge_Evidence_20261202.zip
python scripts/verify_judge_bundle.py output/submission/PlotProof_Judge_Evidence_20261202.zip
```

The builder refuses to replace an existing package unless explicitly requested. The verifier checks inventory/path/size/hash constraints, frozen task/image identities, group completeness, raw-response scores, full metrics, matched cohort/prompt/scorer provenance and historical source identities. It performs no inference or network access and does not re-run raster acceptance. A separately trusted archive hash is needed to authenticate a received package; an embedded hash manifest alone cannot authenticate a publisher.

## Remaining technical debt and recommended next work

The application remains a **local workbench**, not an authenticated multi-user service. The CLI and Compose defaults bind the host port to loopback, but the container process listens on all container interfaces. Publishing that port on a non-loopback host interface exposes an unauthenticated API; direct clients can omit `Origin` and send a loopback `Host`, so the Host/Origin checks do not replace authentication. Keep the host port on loopback until access controls are added. A shared deployment also needs per-user/rate limits. The queue is bounded and orphan status is reconciled, but it is not a distributed durable broker. Ambiguous or foreign locks require operator inspection. Whole-file run polling and directory scans remain appropriate for current evidence volume; reconsider pagination/indexing only after larger workloads establish a cost.

The Starlette TestClient warns that its HTTPX adapter is deprecated. Tests pass; a future test-only migration can remove that warning. Complete transitive Python lockfiles and immutable container-base digests would strengthen long-term environment reproduction, but were not introduced without a supported update workflow. The optional GPU pins were moved to advisory-clear Transformers 5.10.1 and Accelerate 1.15.0 after a CPU-only Qwen3-VL config/model/processor import fixture passed. CUDA/T4 generation and current cloud execution were not tested; the earlier recorded scores still used Transformers 4.57.1.

Research limitations remain deliberate: controlled labelled positive-integer warehouse charts, fixed layouts/fonts/palettes, density-based difficulty, no general OCR, no real-chart robustness claim, no training, and no automatic adaptive discovery. Adding SQLite, distributed orchestration, fine-tuning or arbitrary-chart support would expand scope and cost without resolving the defects found here. Near-duplicate detection beyond seed/group controls is a justified future research extension if the task distribution expands.

The final PDF still needs export and visual review. Public repository publication, hosted demo video and authenticated portal submission remain external delivery steps; none is claimed complete. Original model findings were rescored, not rerun; current provider credentials, GPUs and remote jobs were not needed to test these changes.

| Original state | Final state |
| --- | --- |
| Functional factory, dashboard, real recorded evaluation, strong semantic/raster tests | Same architecture and evidence, with targeted trust, integrity and recovery fixes |
| 153 Python / 6 frontend tests | 226 Python / 7 frontend tests pass; production frontend build passes |
| Request-selected credential destination and vulnerable framework/image pins | Server-controlled destination, no redirects and tested patched pins |
| Stored accepted flags could survive changed task/image bytes | Current frozen-byte integrity checked before display/export, historical acceptance kept explicit |
| Unlimited job admission; dead jobs stayed active | Bounded admission and conservative ownership-aware interruption reporting |
| Repeated font construction | Independent bounded per-thread caches with byte-identical outputs and measured improvement |
| Claimed portable judge package absent | Builder/verifier and concrete hash-verified package, with preserved historical source |

## 4 December 2026 delivery follow-through

This dated addendum supersedes the outstanding-delivery status above without changing its historical results. The integrated 4 December run passed **250 Python tests, zero failures/errors/skips**, in **68.407 seconds**, recorded in `output/audit/full-test-results-20261204.xml`. The earlier 226-test result remains the completed 2 December audit checkpoint. Seven frontend tests and the TypeScript/Vite production build passed separately.

Optional workbench authentication now uses one server-configured `PLOTPROOF_ACCESS_PASSWORD` and username `plotproof`. It covers the dashboard, API, artifacts and documentation; the health endpoint remains public. This closes the prior lack of an application access-control option when enabled. An unset password still permits anonymous access, and the feature is not a multi-user identity system. Keep the upstream loopback binding, use HTTPS for remote access and apply rate limits at the proxy. See [deployment security](DEPLOYMENT_SECURITY.md).

The final presentation PDF has **11 pages**, **4,033,419 bytes**, and SHA-256 `b8b2208de0d892ab4629931fde4990635ac2bb6b2ffb9c3faa5338f5e19c45a0`. Every source-slide render and every resulting PDF page was inspected. The image-backed PDF preserves the reviewed rendering; selectable/editable slide text remains in the unchanged checked PPTX. The narrated demo is an edited walkthrough of actual application screenshots and historical recorded inference, with synthesized narration explicitly disclosed. Its duration is 2:43.26; decoding completed without errors. Neither artifact constitutes a fresh model inference test.

The new optional CUDA/T4 compatibility job remains unverified at this checkpoint; the CPU import fixture does not establish GPU success. The original matched model results and their original Transformers 4.57.1 environment remain unchanged.

A fresh 4 December preservation receipt confirms all **2,217 original suite/run files** remain unchanged. A run export retrieved through the actual dashboard matched all three retained JSON payloads exactly. The dated evidence package retains `frozen-preservation-20261204.json`, `dashboard-export-verification-20261204.json` and `demo-verification-20261204.json` in its `reports/` directory. References to `output/audit/` elsewhere in this historical report describe the original project locations.

The public source tree is selected by an explicit allowlist and checked against token/private-key patterns and the known local Kaggle key without logging credentials. Datasets, local profiles, generated notebooks and raw audit logs are excluded from Git. The [dated release](https://github.com/PARTHG0106/plotproof-visual-task-factory/releases/tag/submission-2026-12-04) is the delivery location for retained evidence and receipts; asset availability is determined by its published inventory. [Delivery notes](DELIVERY_20261204.md) explain verification and restoration. No hackathon portal submission is claimed by this addendum.

