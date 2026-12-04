# PlotProof technical explanation

PlotProof is a reproducible factory for chart reasoning tasks and a tool for examining vision-model behavior. It asks whether a model responds to a meaningful change in visible evidence and remains correct after a presentation change. The practical use is testing chart interpretation before an AI system is used in reporting workflows.

Team PlotProof, with Parth Goyal, built this project for Track 2, Visual Problem & Model Evaluation. The image family is controlled synthetic warehouse charts. The deliverable combines a runnable pipeline, inspectable task packages, and retained real-model responses. Current measured results belong in [MEASURED_RESULTS.md](MEASURED_RESULTS.md); this document describes the implementation and assumptions.

## Design and task variation

The generator uses seeded constrained programs rather than a language model to create ground truth. Every task has a chart data matrix, a typed reasoning program, a deterministic question, and a label or exact-integer answer. It includes the seed, configuration, intervention, image and specification hashes, and validation evidence. The renderer saves a 1280 × 800 RGB PNG and an inspectable geometry/text manifest.

Three chart structures support six operations:

| Structure | Lookup | Ranking | Aggregation | Difference | Conditional ranking | Trend |
| --- | --- | --- | --- | --- | --- | --- |
| Grouped bars | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Stacked bars | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Lines | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

These are 18 compatible structure/operation pairs. An operation always refers to a named series: aggregation sums its displayed monthly values, difference takes an absolute difference, conditional ranking filters by a different series' threshold, and trend finds the unique largest positive increase between adjacent months. Stacked-bar tasks query labelled components rather than treating a segment's cumulative height as its component value. Tied or ambiguous answers are rejected.

Easy tasks use 3 months and 2 series; medium tasks use 4 months and 3 series; hard tasks use 5 months and 3 series. Difficulty denotes density and distractors. It is not an empirically calibrated measure of ability. Meaningful variation comes from chart structure, reasoning operations, data, and conditions; cosmetic changes are reported as robustness probes.

Each group contains three tasks with the same question, program, identity controls, and split:

1. **Base:** the reference chart and answer.
2. **Evidence:** one relevant data cell changes, producing a verified different answer. Other semantic fields and the presentation configuration stay fixed. Automatic axis scaling can change when the peak changes.
3. **Style:** the base data and answer stay fixed while palette, legend layout, and background change.

The style task restyles the base. It does not restyle the evidence companion. A changed model answer alone is not evidence of successful reasoning: both members of the relevant pair must be correct.

## Acceptance gate

Two independently implemented interpreters calculate the answer. The primary interpreter works directly over the matrix; the verifier builds labelled records and uses separate loops/sorting. They do not call each other. Shared specification errors remain possible, so known-answer and mutation checks complement agreement.

The raster audit independently reconstructs expected layout coordinates and scale from the semantic data. It reads the saved PNG and checks bar color extents or line point/segment samples. It binds each value, category, and legend label to its intended mark/slot; verifies expected tick/unit/axis text; compares glyph-core pixels with embedded-font templates; and checks clipping, text collisions, font size, contrast, axes, legend swatches, hashes, and companion relationships. Renderer metadata alone cannot establish acceptance.

The chart prints every exact value. Numerical questions therefore use exact integer scoring without an estimation tolerance. This measures reasoning and visual label/series binding on labelled charts. It does not measure unlabelled pixel-only value estimation.

The factory rejects invalid candidates, retains their reasons, and retries within bounded limits. Accepted images and answers are never manually corrected. Frozen suites remain unchanged after evaluation; diagnostic corruptions use separate artifacts. The documented mutation tests include wrong bar geometry, missing legends/values, clipped labels, incorrect scale labels, missing line points, and incorrect companion answers.

## Model evaluation and provenance

The evaluated model receives only the PNG and the formatted question. Source data, expected answers, validation metadata, and answer-bearing filenames are withheld. The model is asked for a JSON object containing `answer`; the parser also accepts concise unambiguous labels or integers. It does not extract a matching number from explanatory prose. Labels receive Unicode/case/whitespace normalization; numeric answers remain exact.

The implementation has a Transformers adapter for open image-text models and an OpenAI-compatible hosted adapter. Kaggle is the authorized execution target for bulk generation/validation and open-model inference. T4 inference uses FP16 and supported SDPA/eager attention; the runtime checks the actual GPU allocation before loading weights. Independent task-group shards can use one model replica per card. Hosted precision remains provider-managed.

Qwen3-VL-2B-Instruct and Qwen3-VL-4B-Instruct provide different model sizes within the same family and support image/text input. Both completed the same frozen 300-task cohort, enabling the measured size comparison below. The retrieved run manifests establish the models, revision/commit, device allocation, precision, prompt, request count, actual responses, and runtime used. No training or fine-tuning is claimed.

Runs record the frozen suite fingerprint, selected complete groups, model/provider, configuration, prompt version, evaluator source hash, raw responses, parsed answers, correctness, failures, usage when returned, and latency. Resume checks reject changes to suite/model/prompt/configuration/selection or scorer identity. Retained raw responses are re-scored before resume or shard merge. Missing, request-error, and format-error tasks stay in denominators.

Historical prototype artifacts may use an earlier fixed-text template or acceptance-audit version. They retain their original acceptance records and are not rewritten to make the current gate pass. The three bulk suites separately passed a read-only recheck under the current acceptance contract, `semantic-and-pixel-1.2.0`; its receipt binds their unchanged bytes. The old three-task pilot fails that gate and remains historical. The measured report distinguishes original provenance from the separate current recheck. Dashboard inspection additionally checks frozen task and PNG hashes before displaying their recorded acceptance; this integrity check is not a new raster acceptance claim.

Report task accuracy by structure, operation, difficulty, and split; base/evidence joint correctness; base/style joint correctness; style consistency separately; and all-three correctness. Stored uncertainty uses a seeded bootstrap of complete groups, not individual images. Currency costs are not inferred from GPU time or token counts. Small pilot results cannot support a broad capability claim or substitute for the intended two-model held-out comparison.

## Implementation and reused components

Python implements generation, validation, immutable file storage, scoring, CLI, and HTTP API. Pillow supplies raster drawing and its embedded Aileron font; NumPy supplies pixel comparisons. FastAPI/Uvicorn serve the application. React/TypeScript/Vite implement the inspection dashboard. PyTorch, Transformers, and Accelerate support optional open-model inference. Docker provides the repeatable judge execution path. Kaggle notebooks package only allowlisted sources and selected artifacts; credentials stay outside uploaded bundles.

AI coding agents assisted implementation and review. The generator's ground truth is programmatic, and evaluated-model results must come from actual retained inference responses. Third-party libraries and models are reused components rather than original research. Counterfactual evaluation has precedent; the project contribution is the working generator, controlled interventions, acceptance gate, failure inspection, and reproducible evidence packages.

## Observed evidence and execution

Three retrieved bulk suites contain 1,080 tasks in 360 complete groups: 360 easy development tasks, 360 medium test tasks, and 360 hard development tasks. Each suite covers all 18 chart/operation combinations. Their retained acceptance records report zero rejected candidate groups. All 1,080 tasks separately passed the current 1.2.0 acceptance recheck; `output/audit/retained-suite-recheck-20261202.json` records zero errors and unchanged complete-bundle hashes under the audited source and Pillow 13.0.0. This is an observed inventory of constrained generator outputs, not a universal failure-rate claim. The dynamically generated measured-results report records exact suite IDs, task-file hashes, versions, and additional historical or preview artifacts separately.

The completed Qwen3-VL-2B-Instruct held-out evaluation selected 100 complete medium test groups, or 300 tasks, from `suite-11302026-120-medium-test-6ff0b92670`. Its retained run, `Qwen--Qwen3-VL-2B-Instruct-79f442b800`, records FP16 inference, SDPA attention, and pinned model commit `89644892e4d85e24eaac8bacfd4f463576704203`. The retrieval receipt at `output/audit/heldout-2b-verification-20261201.json` checks archive safety, copied file hashes, frozen selection/source fingerprints, every raw-response score, and equality of saved and recomputed metrics.

The 2B model answered 152/300 tasks correctly (50.7%; stored 95% group-bootstrap interval 43.0–58.0%). The 4B run, `Qwen--Qwen3-VL-4B-Instruct-79f442b800`, answered 203/300 correctly (67.7%; interval 60.3–74.7%). Its pinned commit is `ebb281ec70b05090aa6165b016eac8ec08e71b17`. Both use two independent Tesla T4 workers, FP16, no quantization, SDPA, `max_pixels=786432`, `max_new_tokens=64`, and deterministic decoding. The suite fingerprint, selected task IDs, evaluator source, prompt, processor grids, and per-task input token counts match. Both evaluate 100 of the frozen suite's 120 groups; the remaining 60 tasks have no model responses.

| Measure | Qwen3-VL-2B | Qwen3-VL-4B |
| --- | --- | --- |
| Task accuracy | 152/300 (50.7%) | 203/300 (67.7%) |
| Evidence pairs both correct | 30/100 | 55/100 |
| Presentation pairs both correct | 45/100 | 58/100 |
| Presentation answer consistency | 69/100 | 71/100 |
| All three correct | 30/100 | 49/100 |
| Format errors | 9 | 0 |
| Request errors / missing responses | 0 / 0 | 0 / 0 |

The matched accuracy difference is +17.0 percentage points, with a 95% paired group-bootstrap interval of +10.0 to +23.7 points (2,000 resamples, seed 1729). Lookup improved from 50/51 to 51/51 and aggregation from 1/51 to 14/51; conditional accuracy decreased from 29/48 to 27/48. The larger model therefore did not improve every operation. Receipts `heldout-4b-verification-20261201.json` and `heldout-model-comparison-20261201.json` retain the checks. These findings apply to this selected synthetic chart cohort. Its original gate provenance remains attached, alongside the separate successful current-gate recheck.

The 1 December implementation check recorded 153 passing pytest cases with no failures or skips, six frontend evidence tests, and a fresh 54-task Docker smoke suite. The subsequent engineering audit adds security, artifact-integrity, job lifecycle, image/archive safety and portable-bundle regressions. Its final results, exact environments, performance measurements and current Docker receipt are recorded in [ENGINEERING_AUDIT_20261202.md](ENGINEERING_AUDIT_20261202.md). Historical verification receipts keep their dates and source identities.

The earlier three-request easy lookup profile remains a separate historical pilot. Its three correct answers demonstrate that one triplet succeeded; they do not replace the 300-task findings or establish general reliability.

Docker is the judge execution path. Run `docker compose up --build -d`, then open `http://127.0.0.1:8000`. The dashboard generates small previews, inspects triplets and validators, launches or opens model runs, exposes raw failures, and exports frozen evidence packages. Bulk generation and inference use private Kaggle notebooks with explicitly allowlisted sources. `README.md` and `KAGGLE_COMPUTE.md` contain the complete commands.

To reproduce a suite, run `docker compose exec plotproof python -m plotproof.cli verify /app/data/suites/SUITE_ID --regenerate` in the suite's recorded rendering environment. The command verifies frozen integrity, regenerates specifications and PNGs in temporary storage, and compares hashes without overwriting the suite. Runtime versions matter: PNG compression can change file bytes across operating systems even when decoded RGB pixels match. A cross-runtime byte mismatch must be reported and investigated; it must never be hidden by rewriting frozen images.

The three-minute walkthrough script in `DEMO_SCRIPT.md` shows fresh generation, the verified answer-changing and answer-preserving companions, deliberate diagnostic rejection, retained model responses, and export. Recorded inference is identified as recorded. The walkthrough uses an actual failure when a retrieved run contains one; otherwise it shows an actual success and states the evidence limit.

## Practical limits and outstanding evidence

The controlled glyph audit is not general OCR, and line sampling is not a proof that every arbitrary raster corruption is detected. The visual domain uses warehouse counts, positive integers, named series, chronological month labels, two palettes, and two legend layouts. It does not cover arbitrary real charts, photographs, negative values, logarithmic axes, accessibility studies, or adversarial documents. The checked templates and layout assumptions must be extended before broadening the domain.

All members of a seed group remain in one split; explicit seed overlap is rejected during metric validation. This prevents companion leakage. It does not provide a general near-duplicate detector across arbitrary charts. Frozen suites and exact selection fingerprints support fair comparison; adaptive failure discovery remains an extension unless a retrieved experiment demonstrates it.

The current evidence report distinguishes implementation capabilities, artifact inventory, pilot evaluation, and completed comparison. Public repository/video publication and official submission are separate deliverables; this document does not claim that links have been created or a submission has been sent.
