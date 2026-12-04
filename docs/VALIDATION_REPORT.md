# PlotProof validation evidence

The acceptance gate checks two different claims: the intended answer is correct, and the saved image supports that answer. A valid source table alone is insufficient. The implemented checks and their limits are described below; artifact counts and retrieved model findings are generated dynamically in [MEASURED_RESULTS.md](MEASURED_RESULTS.md).

## Observed implementation checks

On 1 December 2026, the historical full pytest run recorded **153 passed**, with no failures, errors, or skips, in `output/audit/full-test-results-20261201.xml`. Six frontend evidence tests and the production build also passed. A fresh 54-task Docker smoke test passed generation, validation, exact regeneration, and ZIP export, recorded in `output/audit/docker-smoke-20261201.json`. The subsequent [engineering audit](ENGINEERING_AUDIT_20261202.md) records expanded regression coverage, patched dependencies, the exact final environment and new dated receipts; the older results do not validate later code by themselves.

The tests cover deterministic task semantics for all 18 family/operation pairs across all 3 difficulties, known independent answer calculations, oracle independence from the primary interpreter, invalid values/conditions/ties, split and companion invariants, and rendered triplet acceptance for all 18 pairs at medium difficulty. Other modules cover evaluation scoring/denominators, resume and shard integrity, safe artifact paths, malformed records, atomic exports, and Kaggle packaging. These implementation fixtures remain separate from model-performance evidence.

Six hard conditional charts were generated locally for a small visual review: base/style companions for each of grouped bars, stacked bars, and lines. All six passed the automated gate. An AI-assisted visual inspection of grouped-bar base, stacked-bar style, and line style found the labels, legends, and series clear at full resolution. This was a small layout review, not a blinded human readability study or a bulk acceptance estimate.

## Gate checks and evidence

| Claim | Implemented evidence | Main limit |
| --- | --- | --- |
| Answer agrees with question program | Separate matrix interpreter and labelled-record verifier; exact type/value agreement; independent question-template check | Both implementations can share a specification error |
| PNG corresponds to frozen task | SHA-256 of task specification, saved image, and task-file content; frozen counts and group structure | Hashes establish identity, not correctness by themselves |
| Bars show the intended values | Independently reconstructed coordinates; actual saved-pixel color extents and fill coverage | Applies to the controlled renderer/palettes |
| Lines show the intended series | Reconstructed point centers and sampled expected segments; saved-pixel color comparisons | Segment sampling is incomplete arbitrary-raster coverage |
| Values/legends/categories are bound correctly | Complete unique label inventory, exact label text, reconstructed origins, swatch pixels | Controlled font and layout templates |
| Scale and units are faithful | Exact tick values, locations, units, axis text, foreground colors and metadata | Fixed linear axis and count units |
| Text is present and readable within defined gates | Glyph-core pixel matches, font minimum, contrast, collision and clipping checks | Not general OCR or empirical human readability |
| Evidence intervention changes meaning | Exactly one changed cell and changed verified answer; shared question/program/presentation | Automatic peak-based scaling may also change |
| Presentation intervention preserves meaning | Identical base data/program/question/answer with declared style changes | Only declared palettes/legend/background changes |
| Evaluation scores reflect retained answers | Raw-response re-scoring; strict exact integers or normalized labels; failed/missing tasks remain counted | Parser behavior is part of the declared contract |

## Adversarial mutation evidence

The following controlled corruptions are exercised in core tests. For saved-image mutations, tests update the image digest in the render manifest so a hash mismatch alone cannot account for rejection.

| Deliberate corruption | Required detecting check |
| --- | --- |
| Shorter or taller bar | `raster_geometry` |
| Removed required value glyph | `raster_labels` |
| Incorrect recorded answer with updated task hash | `independent_answer` |
| Removed legend swatch and name | `raster_legend` |
| Category moved partly outside the canvas | `clipping` |
| Incorrect tick text with matching forged manifest and replacement glyphs | `scale_label_binding`; the glyph audit still passes |
| Erased line point | `raster_geometry` |
| Duplicated value label metadata | `label_completeness` |
| Evidence companion given the unchanged base answer | `evidence_answer_flip` |
| Cross-split companion or second changed cell | Group relation gate |

The tick test exposed and corrected an implementation gap: older audit logic bound datum/category/legend text but did not independently bind scale text. Version `semantic-and-pixel-1.1.0` added that binding. The current validator is `semantic-and-pixel-1.2.0`; its label inventory also requires each title, subtitle, unit, axis label, and footer exactly once. These are source-code fixes. They do not rewrite the acceptance records or outputs of older frozen suites.

The retained prototype suite `suite-42-1-easy-test-593fa049ab` uses an older footer: “Ground truth comes from two independent interpreters.” The current renderer and fixed-text contract use “Items processed per month | Values are counts.” Rechecking that historical template with the current gate fails `scale_label_binding` because the footer differs; its tick/unit fields are otherwise consistent. The frozen outputs remain intact. Any real three-request profile on that suite is historical profiling evidence, not certification under the current full gate or performance on the final held-out suite.

The separate current-gate recheck at `output/audit/retained-suite-recheck-20261201.json` accepted all **1,080 bulk tasks / 360 groups**: 360 easy development, 360 medium test, and 360 hard development tasks. It recorded zero errors under version 1.2.0 and identical before/after complete-bundle hashes. The original acceptance records retain their historical/unrecorded versions; the external receipt certifies a new check of the same frozen bytes. Smaller retained preview suites also passed; the historical three-task prototype failed and is excluded from the judge evidence bundle.

The dashboard's diagnostic mutations create separate artifacts and leave the accepted suite intact. The current API offers wrong answer, bar geometry, missing label, missing legend, and clipped label cases. A screenshot or visual rejection alone is not the full evidence: inspect the returned failed checks and the underlying mutation tests.

## Rejection and reproduction policy

Suite generation retains failed candidate reasons in `rejections.jsonl`, retries within bounds, and accepts a group only after every task and the group relationships pass. Rejected artifacts are removed from the accepted package. Report rejected candidate attempts rather than interpreting them as a sampled failure rate over all possible charts; the constrained generator also performs internal feasibility attempts.

`plotproof verify <suite> --regenerate` rechecks frozen integrity, regenerates task specs and PNGs in a temporary directory, and compares the recorded image hashes. Run this in the pinned environment. A reproducibility target is not a completed check unless its returned report was inspected. The dynamic results builder reads manifests and re-scores responses; it does not claim to have rerun this full audit.

Manual fixes to accepted task images/answers: **none**. Invalid candidates are rejected and regenerated. Implementation fixes, deliberately corrupted test artifacts, and dashboard diagnostic copies are recorded separately from accepted outputs.

## Model evidence and interpretation

Test fixtures validate the evaluator, including consistently wrong style answers, missing responses, parser errors, and resume mismatch handling. They are never used as model results. Actual findings require retrieved `run.json`, `responses.jsonl`, `metrics.json`, and the matching frozen suite. The measured report re-scores retained raw answers, checks selected complete groups and counts, and distinguishes partial/pilot runs from complete evaluations.

The 1 December 2026 receipts `output/audit/heldout-2b-verification-20261201.json` and `heldout-4b-verification-20261201.json` record completed Qwen3-VL-2B-Instruct and Qwen3-VL-4B-Instruct runs on the same **300 tasks / 100 medium test groups**, selected from the frozen 360-task / 120-group suite. Archive and copied file hashes matched, every raw response re-scored, saved metrics equalled recomputation, and disjoint worker shards merged correctly. Model commits and GPU settings were checked. Both used FP16 without quantization, SDPA, two independent T4 workers, the same prompt/evaluator source, `max_pixels=786432`, and `max_new_tokens=64`. Per-task processor grids and input token counts matched.

The 2B result is 152/300 correct (50.7%), with 9 format errors; 4B is 203/300 (67.7%), with no format errors. Neither run has request errors or missing responses. Evidence both-correct pairs are 30/100 and 55/100; presentation both-correct pairs are 45/100 and 58/100; presentation consistency is 69/100 and 71/100. `heldout-model-comparison-20261201.json` records a +17.0-point matched accuracy difference and a +10.0 to +23.7-point 95% paired group-bootstrap interval, using 2,000 resamples and seed 1729. Conditional accuracy decreased from 29/48 to 27/48, so improvement is not uniform across operations.

Response verification checks scoring and provenance. The unchanged suite's current raster-gate acceptance is supported by the separate recheck receipt above. The remaining 60 suite tasks were not evaluated by either model. These results establish one matched comparison on controlled synthetic charts, with local retained provenance rather than independent provider attestation.

Base/evidence pair accuracy requires both answers correct; answer-change rate alone can reward two different wrong answers. Base/style pair accuracy likewise requires both correct; consistency is reported separately because an invariant wrong answer is still wrong. The group bootstrap respects companion dependence, but small synthetic evaluations remain weak evidence about broad real-world performance.

No accepted-output manual fixes, calibrated difficulty, general OCR capability, arbitrary chart reliability, additional inference, or public publication should be inferred beyond the concrete evidence listed in this report and the dynamic results file.
