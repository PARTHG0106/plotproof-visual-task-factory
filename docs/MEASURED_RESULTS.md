# PlotProof measured results

Generated from retrieved local artifacts at `2026-12-04T10:52:09+05:30` (Asia/Kolkata).

This report reads manifests and response files. It checks task-file hashes/counts, frozen image fingerprints for evaluated suites, and re-scores raw answers; it does not rerun model inference or the raster acceptance gate. Generation targets and supported capabilities are separate from observed coverage.

Recorded model runs below used Transformers 4.57.1. The optional GPU requirements now pin Transformers 5.10.1 and Accelerate 1.15.0 after an advisory check and CPU-only Qwen3-VL import fixture; that fixture did not download weights or run inference, and CUDA/T4 compatibility remains unverified.

## Source versions

| Component | Current source version |
| --- | --- |
| Application | 0.1.0 |
| Generator | 1.0.0 |
| Renderer | pillow-controlled-1.0.0 |
| Raster acceptance audit | semantic-and-pixel-1.2.0 |
| Model prompt | plotproof-answer-json-v1 |

Each suite and run below retains its own recorded versions and source hashes. A current source version is not evidence that an older artifact used it.

## Test evidence

JUnit file: `output\audit\full-test-results-20261202.xml`. Recorded cases: **226**; passed: **226**; failures: **0**; errors: **0**; skipped: **0**.

Test fixtures exercise scoring and resume behavior. Fixture responses are not model performance evidence.

## Retrieved suite inventory

Accepted-record inventory: **6 suites**, **1095 unique task IDs**, **365 unique group IDs**. Repeated IDs across suites count once in these totals.

| Suite | Tasks / groups | Split / difficulty | Rejected candidates | Generator / renderer | Task-file SHA-256 |
| --- | --- | --- | --- | --- | --- |
| suite-11302026-120-medium-test-6ff0b92670 | 360 / 120 | test / medium | 0 | 1.0.0 / pillow-controlled-1.0.0 | 91e2c75091e2e37927300d7aa4f21b94199e36f40de127c0c086a58181d080e7 |
| suite-202611301-3-medium-test-6ff0b92670 | 9 / 3 | test / medium | 0 | 0.1.0 / unrecorded | 90dae27153ffe3ecedd891bd9a3f8cc1c3012d7c0e958a759fbbcf6cc97318a2 |
| suite-21302026-120-easy-development-6ff0b92670 | 360 / 120 | development / easy | 0 | 1.0.0 / pillow-controlled-1.0.0 | 824a301a1eec2fe13ab5730d37031dd81e3a7812560639b3bd68a07ef89b5a28 |
| suite-31302026-120-hard-development-6ff0b92670 | 360 / 120 | development / hard | 0 | 1.0.0 / pillow-controlled-1.0.0 | ebb0ce1273049ed7e3d7410bd3e89f3d5aaef853e9ad09822c770b798121e76a |
| suite-42-1-easy-test-593fa049ab | 3 / 1 | test / easy | 0 | 0.1.0 / unrecorded | 38011587bb04435bebdb0427df25b9cb95ececa9a7ddbdbac418fbbb0e5a8d05 |
| suite-8712-1-easy-development-6ff0b92670 | 3 / 1 | development / easy | 0 | 1.0.0 / pillow-controlled-1.0.0 | e8b3a0a30aa660668b96fb31701c9068c3c7fa17d0b630d147645f73fdf3a5b1 |

Recorded raster-audit versions: `semantic-and-pixel-1.0.0`, `semantic-and-pixel-1.1.0`.

| Supported family | lookup | ranking | aggregation | difference | conditional | trend |
| --- | --- | --- | --- | --- | --- | --- |
| grouped_bar | 24 | 22 | 22 | 21 | 21 | 21 |
| stacked_bar | 21 | 21 | 21 | 21 | 21 | 21 |
| line | 18 | 18 | 18 | 18 | 18 | 18 |

Cells show retrieved base-group records, including repeated groups across artifacts; zero means no retrieved group for that supported pair.

Observed base-group records by difficulty: easy: 122; medium: 123; hard: 120.

Suite `suite-11302026-120-medium-test-6ff0b92670` recorded runtime: `{"numpy": "2.2.6", "pillow": "11.3.0", "python": "3.13.18"}`.

**Historical artifact:** `suite-11302026-120-medium-test-6ff0b92670` has historical/unrecorded acceptance audit. The retained records preserve their original acceptance provenance.

External current-gate recheck: **accepted**, recorded at `2026-12-02T18:32:37.846054+00:00` in `C:\Users\Admin\Desktop\Innodata AI Hackathon\output\audit\retained-suite-recheck-20261202.json`. The receipt's task, manifest, and complete-bundle hashes match the unchanged local bytes. This is a separate recheck; it does not replace the original validation records.

Suite `suite-202611301-3-medium-test-6ff0b92670` recorded runtime: `unrecorded`.

**Historical artifact:** `suite-202611301-3-medium-test-6ff0b92670` has historical/unrecorded acceptance audit. The retained records preserve their original acceptance provenance.

External current-gate recheck: **accepted**, recorded at `2026-12-02T18:32:37.846054+00:00` in `C:\Users\Admin\Desktop\Innodata AI Hackathon\output\audit\retained-suite-recheck-20261202.json`. The receipt's task, manifest, and complete-bundle hashes match the unchanged local bytes. This is a separate recheck; it does not replace the original validation records.

Suite `suite-21302026-120-easy-development-6ff0b92670` recorded runtime: `{"numpy": "2.2.6", "pillow": "11.3.0", "python": "3.13.18"}`.

**Historical artifact:** `suite-21302026-120-easy-development-6ff0b92670` has historical/unrecorded acceptance audit. The retained records preserve their original acceptance provenance.

External current-gate recheck: **accepted**, recorded at `2026-12-02T18:32:37.846054+00:00` in `C:\Users\Admin\Desktop\Innodata AI Hackathon\output\audit\retained-suite-recheck-20261202.json`. The receipt's task, manifest, and complete-bundle hashes match the unchanged local bytes. This is a separate recheck; it does not replace the original validation records.

Suite `suite-31302026-120-hard-development-6ff0b92670` recorded runtime: `{"numpy": "2.2.6", "pillow": "11.3.0", "python": "3.13.18"}`.

**Historical artifact:** `suite-31302026-120-hard-development-6ff0b92670` has historical/unrecorded acceptance audit. The retained records preserve their original acceptance provenance.

External current-gate recheck: **accepted**, recorded at `2026-12-02T18:32:37.846054+00:00` in `C:\Users\Admin\Desktop\Innodata AI Hackathon\output\audit\retained-suite-recheck-20261202.json`. The receipt's task, manifest, and complete-bundle hashes match the unchanged local bytes. This is a separate recheck; it does not replace the original validation records.

Suite `suite-42-1-easy-test-593fa049ab` recorded runtime: `unrecorded`.

**Historical artifact:** `suite-42-1-easy-test-593fa049ab` has historical/unrecorded acceptance audit; footer differs from current renderer/validation template. The retained records preserve their original acceptance provenance.

External current-gate recheck: **failed**, recorded at `2026-12-02T18:32:37.846054+00:00` in `C:\Users\Admin\Desktop\Innodata AI Hackathon\output\audit\retained-suite-recheck-20261202.json`. The receipt's task, manifest, and complete-bundle hashes match the unchanged local bytes. This is a separate recheck; it does not replace the original validation records.

Suite `suite-8712-1-easy-development-6ff0b92670` recorded runtime: `{"numpy": "2.2.6", "pillow": "11.3.0", "python": "3.12.16"}`.

**Historical artifact:** `suite-8712-1-easy-development-6ff0b92670` has historical/unrecorded acceptance audit. The retained records preserve their original acceptance provenance.

External current-gate recheck: **accepted**, recorded at `2026-12-02T18:32:37.846054+00:00` in `C:\Users\Admin\Desktop\Innodata AI Hackathon\output\audit\retained-suite-recheck-20261202.json`. The receipt's task, manifest, and complete-bundle hashes match the unchanged local bytes. This is a separate recheck; it does not replace the original validation records.

## Retrieved model runs

### Qwen/Qwen3-VL-2B-Instruct — Qwen--Qwen3-VL-2B-Instruct-79f442b800

Scope: **held-out evaluation**, recorded status **complete**. Selected 100 complete groups (300 tasks) from `suite-11302026-120-medium-test-6ff0b92670`. Retrieved 300 response records; missing 0.

This run evaluates a frozen suite with historical acceptance provenance. The unchanged suite separately passed the externally recorded current raster-gate recheck. The scores describe only its selected tasks. The recorded gate versions remain attached to the unchanged suite.

| Metric | Observed value | Numerator / denominator |
| --- | --- | --- |
| Task accuracy | 50.7% | 152 / 300 |
| Evidence pair: both correct | 30.0% | 30 / 100 |
| Evidence: model answer changed | 69.0% | 69 / 100 |
| Style pair: both correct | 45.0% | 45 / 100 |
| Style: answer consistency | 69.0% | 69 / 100 |
| All three correct | 30.0% | 30 / 100 |

Answer-change and consistency rates are behavioral checks; they do not establish correctness. Request, format, and missing-response failures stay in denominators.

Stored 95% group-bootstrap task-accuracy interval: **43.0%–58.0%**, 2000 resamples. Small pilot intervals are unstable.

Incorrect parseable answers: **139**; format errors: **9**; request errors: **0**; missing: **0**.

Recorded wall runtime: `251.933` seconds. Mean recorded request latency: `1205.42453` ms. No currency cost is inferred from token counts or GPU time.

Returned usage records: **300 / 300** responses; observed input tokens: **324405**, output tokens: **2366**, reported total tokens: **326771**. Missing usage is not estimated.

Recorded worker 1 environment: `{"attention": "sdpa", "compute_dtype": "float16", "device": "cuda:0", "max_new_tokens": 64, "max_pixels": 786432, "model_commit": "89644892e4d85e24eaac8bacfd4f463576704203", "precision": "float16", "torch_version": "2.11.0+cu130", "transformers_version": "4.57.1"}`.

| Worker 1 visible GPU | Recorded device name | Memory bytes |
| --- | --- | --- |
| 0 | Tesla T4 | 15636037632 |

Recorded worker 1 peak allocated GPU memory: **4671818752 bytes**; reserved: **4911529984 bytes**.

Recorded worker 2 environment: `{"attention": "sdpa", "compute_dtype": "float16", "device": "cuda:0", "max_new_tokens": 64, "max_pixels": 786432, "model_commit": "89644892e4d85e24eaac8bacfd4f463576704203", "precision": "float16", "torch_version": "2.11.0+cu130", "transformers_version": "4.57.1"}`.

| Worker 2 visible GPU | Recorded device name | Memory bytes |
| --- | --- | --- |
| 0 | Tesla T4 | 15636037632 |

Recorded worker 2 peak allocated GPU memory: **4671818752 bytes**; reserved: **4911529984 bytes**.

Prompt version: `plotproof-answer-json-v1`. Evaluator source SHA-256: `dd956a97affd0000e65153536ba0c0f8dc03a02cd6c82ec537982edef099b00a`.

| Family breakdown | Correct / tasks | Accuracy |
| --- | --- | --- |
| grouped_bar | 59 / 108 | 54.6% |
| line | 44 / 90 | 48.9% |
| stacked_bar | 49 / 102 | 48.0% |

| Operation breakdown | Correct / tasks | Accuracy |
| --- | --- | --- |
| aggregation | 1 / 51 | 2.0% |
| conditional | 29 / 48 | 60.4% |
| difference | 19 / 51 | 37.3% |
| lookup | 50 / 51 | 98.0% |
| ranking | 39 / 51 | 76.5% |
| trend | 14 / 48 | 29.2% |

| Difficulty breakdown | Correct / tasks | Accuracy |
| --- | --- | --- |
| medium | 152 / 300 | 50.7% |

Recorded failure examples (full raw evidence remains in `responses.jsonl`):

| Task / variant | Expected | Parsed / status | Raw response or error excerpt |
| --- | --- | --- | --- |
| g-69aaf679cd70cfc9657a-base / base | 179 | 216 / ok | "{ \"answer\": \"216\" }" |
| g-69aaf679cd70cfc9657a-evidence / evidence | 212 | 252 / ok | "{ \"answer\": \"252\" }" |
| g-69aaf679cd70cfc9657a-style / style | 179 | 180 / ok | "{ \"answer\": \"180\" }" |

### Qwen/Qwen3-VL-2B-Instruct — Qwen--Qwen3-VL-2B-Instruct-b612748fb9

Scope: **historical pilot**, recorded status **complete**. Selected 1 complete groups (3 tasks) from `suite-42-1-easy-test-593fa049ab`. Retrieved 3 response records; missing 0.

This run evaluates a frozen suite with historical acceptance provenance. No matching current raster-gate acceptance recheck is available. The scores describe only its selected tasks. A one-group profile cannot establish general performance.

| Metric | Observed value | Numerator / denominator |
| --- | --- | --- |
| Task accuracy | 100.0% | 3 / 3 |
| Evidence pair: both correct | 100.0% | 1 / 1 |
| Evidence: model answer changed | 100.0% | 1 / 1 |
| Style pair: both correct | 100.0% | 1 / 1 |
| Style: answer consistency | 100.0% | 1 / 1 |
| All three correct | 100.0% | 1 / 1 |

Answer-change and consistency rates are behavioral checks; they do not establish correctness. Request, format, and missing-response failures stay in denominators.

No compatible resampled confidence interval is available in the retrieved artifacts.

Incorrect parseable answers: **0**; format errors: **0**; request errors: **0**; missing: **0**.

Recorded wall runtime: `60.638` seconds. Mean recorded request latency: `2416.962666666667` ms. No currency cost is inferred from token counts or GPU time.

Returned usage records: **3 / 3** responses; observed input tokens: **3222**, output tokens: **9**, reported total tokens: **3231**. Missing usage is not estimated.

Recorded worker 1 environment: `{"attention": "sdpa", "compute_dtype": "float16", "device": "cuda:0", "max_new_tokens": 64, "max_pixels": 786432, "model_commit": "89644892e4d85e24eaac8bacfd4f463576704203", "precision": "float16", "torch_version": "2.11.0+cu130", "transformers_version": "4.57.1"}`.

| Worker 1 visible GPU | Recorded device name | Memory bytes |
| --- | --- | --- |
| 0 | Tesla T4 | 15636037632 |
| 1 | Tesla T4 | 15636037632 |

Recorded worker 1 peak allocated GPU memory: **4665473024 bytes**; reserved: **4756340736 bytes**.

Prompt version: `plotproof-answer-json-v1`. Evaluator source SHA-256: `dd956a97affd0000e65153536ba0c0f8dc03a02cd6c82ec537982edef099b00a`.

| Family breakdown | Correct / tasks | Accuracy |
| --- | --- | --- |
| grouped_bar | 3 / 3 | 100.0% |

| Operation breakdown | Correct / tasks | Accuracy |
| --- | --- | --- |
| lookup | 3 / 3 | 100.0% |

| Difficulty breakdown | Correct / tasks | Accuracy |
| --- | --- | --- |
| easy | 3 / 3 | 100.0% |

No scored failures occurred in these retrieved records. This observation does not establish reliability outside the selected tasks.

### Qwen/Qwen3-VL-4B-Instruct — Qwen--Qwen3-VL-4B-Instruct-79f442b800

Scope: **held-out evaluation**, recorded status **complete**. Selected 100 complete groups (300 tasks) from `suite-11302026-120-medium-test-6ff0b92670`. Retrieved 300 response records; missing 0.

This run evaluates a frozen suite with historical acceptance provenance. The unchanged suite separately passed the externally recorded current raster-gate recheck. The scores describe only its selected tasks. The recorded gate versions remain attached to the unchanged suite.

| Metric | Observed value | Numerator / denominator |
| --- | --- | --- |
| Task accuracy | 67.7% | 203 / 300 |
| Evidence pair: both correct | 55.0% | 55 / 100 |
| Evidence: model answer changed | 82.0% | 82 / 100 |
| Style pair: both correct | 58.0% | 58 / 100 |
| Style: answer consistency | 71.0% | 71 / 100 |
| All three correct | 49.0% | 49 / 100 |

Answer-change and consistency rates are behavioral checks; they do not establish correctness. Request, format, and missing-response failures stay in denominators.

Stored 95% group-bootstrap task-accuracy interval: **60.3%–74.7%**, 2000 resamples. Small pilot intervals are unstable.

Incorrect parseable answers: **97**; format errors: **0**; request errors: **0**; missing: **0**.

Recorded wall runtime: `399.386` seconds. Mean recorded request latency: `2025.0230466666667` ms. No currency cost is inferred from token counts or GPU time.

Returned usage records: **300 / 300** responses; observed input tokens: **324405**, output tokens: **2443**, reported total tokens: **326848**. Missing usage is not estimated.

Recorded worker 1 environment: `{"attention": "sdpa", "compute_dtype": "float16", "device": "cuda:0", "max_new_tokens": 64, "max_pixels": 786432, "model_commit": "ebb281ec70b05090aa6165b016eac8ec08e71b17", "precision": "float16", "torch_version": "2.11.0+cu130", "transformers_version": "4.57.1"}`.

| Worker 1 visible GPU | Recorded device name | Memory bytes |
| --- | --- | --- |
| 0 | Tesla T4 | 15636037632 |

Recorded worker 1 peak allocated GPU memory: **9560458240 bytes**; reserved: **10259267584 bytes**.

Recorded worker 2 environment: `{"attention": "sdpa", "compute_dtype": "float16", "device": "cuda:0", "max_new_tokens": 64, "max_pixels": 786432, "model_commit": "ebb281ec70b05090aa6165b016eac8ec08e71b17", "precision": "float16", "torch_version": "2.11.0+cu130", "transformers_version": "4.57.1"}`.

| Worker 2 visible GPU | Recorded device name | Memory bytes |
| --- | --- | --- |
| 0 | Tesla T4 | 15636037632 |

Recorded worker 2 peak allocated GPU memory: **9560458240 bytes**; reserved: **10259267584 bytes**.

Prompt version: `plotproof-answer-json-v1`. Evaluator source SHA-256: `dd956a97affd0000e65153536ba0c0f8dc03a02cd6c82ec537982edef099b00a`.

| Family breakdown | Correct / tasks | Accuracy |
| --- | --- | --- |
| grouped_bar | 73 / 108 | 67.6% |
| line | 57 / 90 | 63.3% |
| stacked_bar | 73 / 102 | 71.6% |

| Operation breakdown | Correct / tasks | Accuracy |
| --- | --- | --- |
| aggregation | 14 / 51 | 27.5% |
| conditional | 27 / 48 | 56.2% |
| difference | 38 / 51 | 74.5% |
| lookup | 51 / 51 | 100.0% |
| ranking | 44 / 51 | 86.3% |
| trend | 29 / 48 | 60.4% |

| Difficulty breakdown | Correct / tasks | Accuracy |
| --- | --- | --- |
| medium | 203 / 300 | 67.7% |

Recorded failure examples (full raw evidence remains in `responses.jsonl`):

| Task / variant | Expected | Parsed / status | Raw response or error excerpt |
| --- | --- | --- | --- |
| g-69aaf679cd70cfc9657a-base / base | 179 | 153 / ok | "{ \"answer\": 153 }" |
| g-69aaf679cd70cfc9657a-evidence / evidence | 212 | 193 / ok | "{ \"answer\": 193 }" |
| g-69aaf679cd70cfc9657a-style / style | 179 | 170 / ok | "{ \"answer\": 170 }" |

Matched comparison cohorts: 1. Comparisons require complete runs with the same frozen suite fingerprint, selected tasks, prompt version, and evaluator source; pilot results remain pilot results.

### Matched model comparison

Identical frozen fingerprint `79f442b800db500dd1169e760d67f03d06e9806b740eccb15a0ea7394cbaa1f9`; **300 tasks / 100 groups**. Prompt versions: `plotproof-answer-json-v1` / `plotproof-answer-json-v1`. Evaluator source matches: **True**.

| Metric | Qwen/Qwen3-VL-2B-Instruct | Qwen/Qwen3-VL-4B-Instruct |
| --- | --- | --- |
| Task accuracy | 50.7% | 67.7% |
| Evidence pair both correct | 30.0% | 55.0% |
| Style pair both correct | 45.0% | 58.0% |
| Style answer consistency | 69.0% | 71.0% |
| All three correct | 30.0% | 49.0% |

Second model minus first task accuracy: **+17.0 percentage points**; paired group-bootstrap 95% interval **+10.0 to +23.7 points** (2,000 resamples, seed 1729). This comparison is confined to the selected synthetic cohort. Differences by operation can have different directions.

## Interpretation limits

- The distribution consists of controlled synthetic warehouse charts with printed exact values. It does not represent all real-world charts.
- All companions remain within their seed group and split. Group bootstrapping captures uncertainty over generated groups, not independent images.
- Glyph-template and mark audits support this renderer; they are not general OCR or a human perceptual study.
- Difficulty denotes category/series density and has not been empirically calibrated.
- No accepted task image or answer has been manually corrected. Invalid candidates are rejected and regenerated; code fixes are separate from task-output edits.
- This report checks retained raw responses against the current scoring implementation. Local files are provenance evidence, not independent attestation of a provider's execution.
