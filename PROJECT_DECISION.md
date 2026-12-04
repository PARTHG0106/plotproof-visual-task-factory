# PlotProof

**Decision: enter Challenge 02, Visual Task Factory.**

Build a reproducible factory that generates chart reasoning tasks, validates their answers and rendered evidence, and tests whether multimodal AI follows changes in the evidence.

The central question: **Does the model change its answer when the chart's meaning changes, and keep the right answer when only its appearance changes?**

This is a project proposal and implementation specification. No prototype, model evaluation, or measured performance is claimed here.

## Basis for the decision

The official event page lists these judging weights:

| Criterion | Weight | What PlotProof will demonstrate |
| --- | ---: | --- |
| Working implementation | 25% | Seeded generation, validation, model evaluation, and export in one repeatable pipeline |
| Accuracy and validation | 25% | Separate answer checks, rendered image audits, documented rejection gates, raw evaluation evidence |
| Meaningful variation | 20% | Different chart structures and reasoning operations, controlled changes to the correct answer |
| Originality and engineering | 15% | Paired interventions, failure discovery, reproducible evidence packages |
| Practical impact and clarity | 15% | An understandable demonstration of chart interpretation reliability in business reporting |

Implementation, validation, and variation account for 70%. Our investment should follow those weights.

The finalized technical guide bounds Track 1 to exactly one repository: `pallets/click`, `colinhacks/zod`, or `open-source-parsers/jsoncpp`. Its factory must generate five substantively different new features or behavior changes from an untouched, real, stable baseline commit whose existing tests pass. Bug fixes are out of scope, and generated features must not already exist upstream. Each package must use Harbor 0.25.x in Docker, with baseline `nop` reward 0.0 and reference `oracle` reward 1.0. The full 40-character baseline commit hash must be recorded.

This makes the coding alternative more concrete and feasible than the earlier public briefing suggested. It still requires automatic generation of five novel feature contracts, correct reference patches, and discriminating tests while preserving regressions. PlotProof gives us direct control over visual ground truth and controlled task variation, making rigorous validation and a clear demonstration more achievable by the deadline. The linked guide explicitly lets Track 2 choose its own image family; the repository restrictions and Harbor package requirements are scoped to Track 1, despite the submission form's broad introductory wording.

## Product and intended users

AI evaluation teams can generate fresh, inspectable tasks to assess chart interpretation before using a vision model in reporting workflows. Each failure should identify the chart, question, expected answer, observed response, and the visual intervention that exposed the problem.

Synthetic chart results establish performance on the declared task distribution. They do not establish reliability on all real-world charts. Counterfactual evaluation has research precedent; our contribution is the working factory, validation, and auditable failure evidence.

## The task contract

Every accepted task contains:

- A PNG chart and an unambiguous question.
- A structured question program and typed answer.
- The source data, generator version, configuration, and random seed.
- A validation record with the checks that passed and their evidence.
- Relationships to companion tasks, including the exact intervention and expected answer relationship.

The image must contain all information needed to derive the answer. Exact numerical questions require clearly visible values or ticks that support the declared tolerance. Exclude invisible source-data details, unintended ties, unreadable legends, clipped labels, and ambiguous associations.

Models receive only the image and question. Source data, answers, validation records, answer-bearing filenames, and auxiliary metadata stay outside the model request.

## Supported variation

Use one coherent image domain with three structures:

1. **Grouped bar charts:** compare values across categories and series.
2. **Stacked bar charts:** reason about components, totals, and composition.
3. **Line charts:** compare time points, changes, and trends across series.

Support six reasoning operations: lookup, ranking, aggregation, differences, conditional comparisons, and trend analysis. Only generate compatible combinations; a coverage table should make unsupported combinations explicit.

Difficulty varies through the number of categories and series, reasoning depth, distractors, and the margin between competing values. Enforce readability and minimum distinguishable margins. Changes in palette or label wording are robustness probes; the semantic variation claim must come from chart structure and reasoning.

## The defining mechanism: task triplets

For each base task, generate two validated companions.

**Evidence intervention:** change a value or relationship so the expected answer changes. Keep unrelated content stable. The companion must pass a check that the answer actually changed.

**Presentation intervention:** change palette, legend position, or another permitted presentation parameter while preserving the question's correct answer. The companion must pass a check that the answer stayed the same.

Example:

- A grouped revenue chart shows North at 42 and South at 38. Ask which region has higher revenue. Expected answer: North.
- Change South's visible value from 38 to 46. Ask the same question. Expected answer: South.
- Restyle the base chart and move the legend. Expected answer: North.

These are illustrative values, not observed model results. The live demonstration should use a newly generated seed and show the model's actual responses, whether correct or incorrect.

## Architecture

```mermaid
flowchart LR
    A[Seed and coverage configuration] --> B[Chart data and question program]
    B --> C[Renderer]
    B --> D[Answer interpreter]
    C --> E[Rendered image audit]
    D --> F[Separate answer checker]
    E --> G[Acceptance gate]
    F --> G
    G --> H[Validated task triplets]
    H --> I[Vision model adapters]
    I --> J[Scoring and failure dashboard]
    H --> K[Reproducible task export]
    J --> K
```

Recommended implementation: Python with FastAPI, Matplotlib/Pillow and NumPy for generation and image checks; React with TypeScript for the dashboard; SQLite for runs and provenance. Use a schema-validated task format and adapters for two accessible vision models. Pin dependencies, model identifiers, prompts, and generation versions. Provide a Dockerfile and documented container commands for generation, validation, model evaluation, and export: the finalized guide says judges execute submissions in a standardized Docker environment. Harbor is explicitly required for Track 1; the guide does not impose Harbor on Track 2.

Generation should use constrained question programs with deterministic language rendering. An LLM is useful as the model under evaluation; it is unnecessary for establishing ground truth.

## Validation that earns its name

There are two separate questions: is the intended answer correct, and does the final image faithfully support it?

1. Compute the answer from a typed question program using exact arithmetic where practical.
2. Check it through a separately implemented calculation. Do not reuse the same helper functions and call the result independent.
3. Audit the final raster for expected chart geometry and visible associations. For bars, recover relevant extents against the axis; for lines, check relevant point positions and series associations. Verify rendered values/labels using image checks or OCR appropriate to the supported layout.
4. Check clipping, collisions, contrast, required legends, and distinguishable values. Supplement automated checks with documented stratified visual review across structures, reasoning operations, and difficulty. Record every manual fix and its reason; demonstrate regeneration without manual intervention, since the guide prioritizes automated reliability over manual output correction.
5. Validate each transformation's expected answer relationship.
6. Reject failed candidates and retain the reasons.
7. Regenerate accepted packages in the pinned environment and compare canonical task and image hashes.

A source-data oracle is independent of the evaluated model, but it alone does not verify the image. Separate implementations reduce shared failure modes; they are not a mathematical guarantee. The report must state the checks actually implemented and their limits.

Inject invalid artifacts during verification: an incorrect bar height, a missing legend, a clipped required label, and an incorrectly specified companion answer. Show the gate rejecting them before evaluation.

## Evaluation and failure discovery

Freeze a held-out suite before comparing models. Keep all members of a triplet in the same split. Track duplication and prevent closely related task groups from leaking across development and evaluation splits.

Report:

- Accuracy and denominators by structure, reasoning operation, and difficulty.
- The rate at which both members of an evidence-changing pair are correct.
- Correctness on the original and presentation variant, alongside answer consistency. Consistently wrong answers must not count as success.
- Format failures, timeouts, latency, and measured usage/cost separately from correctness.
- Raw responses, scoring rules, numeric tolerances, and model versions.

Use confidence intervals or seed-group bootstrap estimates, treating related companions as grouped observations. A small synthetic evaluation should not become a claim about overall model intelligence.

After the core pipeline works, add bounded failure discovery: use development-run failures to select harder valid task configurations. Compare this with a random-generation baseline under equal evaluation budgets. Keep these exploratory results separate from the frozen held-out comparison, and include unsuccessful searches.

## Submission acceptance targets

These are targets to verify during the build, not completed results. The proposed 1,000 tasks and 100 evaluation groups are our engineering targets, not organizer minima:

- Three chart structures and six reasoning operations with a declared coverage matrix.
- At least 1,000 accepted image-question tasks, including companion variants, with recorded rejection counts.
- Actual model evaluation and documented strengths/weaknesses are required Track 2 deliverables. Our target is at least 100 held-out base groups, each with the two companions, evaluated on two real vision models: 600 requests before retries. Establish access and budget before scheduling that run; a generator alone is incomplete.
- Fresh seeded generation, reproducible exports, and a visible acceptance/rejection trace.
- A working Docker execution path with documented generation, validation, evaluation, and export commands.
- A working dashboard that opens any failure's evidence and raw response.
- Source code, setup instructions, sample packages, validation report, technical explanation, demo video, and the official submission deck exported to PDF under 5 MB. The form requires a public GitHub link and demo video link, and limits each of the prototype brief and technology-stack fields to 1,024 characters.

Actual model access and API budget must be established before evaluation. Do not fabricate responses or present a fixture as a live model run. Recorded real runs can support the demo if clearly identified.

The user has authorized Kaggle compute using the local `kaggle-nilesh.json` profile and prefers Kaggle for heavy CPU tasks too. Run bulk generation, validation, and report calculations on Kaggle CPU notebooks; use Kaggle T4 GPUs for open VLM inference and any optional fine-tuning. Keep local work focused on the dashboard and small integration checks. The private CPU execution and artifact retrieval path has passed a smoke test. GPU/TPU availability is user-reported and must be verified when an accelerator run is required. See `KAGGLE_COMPUTE.md` for the tested workflow, workload routing, and run evidence.

## Build sequence: 30 November–6 December 2026

| Date, IST | Deliverable |
| --- | --- |
| 30 November | Task schema, chart/question programs, seeded generator, answer interpreter |
| 1 December | Three renderers and independent answer checks |
| 2 December | Raster/readability audits, rejection gates, transformation engine, repeatability verification |
| 3 December | Model adapters, scoring, frozen evaluation suite, initial real runs |
| 4 December | Evidence dashboard, bounded failure discovery, error analysis |
| 5 December | Full validation run, reproducibility report, source/setup review, demo recording, official deck |
| 6 December | Rehearsal, final artifact checks, submission before the dashboard's 11:55 PM IST closing time |

These dates are a build plan. Registration or submission has not been performed.

## Three-minute demonstration

1. Enter a fresh seed and generate a task triplet.
2. Open the image and question, then reveal the ground truth and validation checks.
3. Evaluate the original and evidence-changing companion; show actual responses and scores.
4. Evaluate the restyled companion and explain the expected invariance.
5. Show an intentionally invalid chart rejected by the factory.
6. Open a saved real failure, its raw response, and its reproducible export.

The explanation should remain compelling even when the live model answers correctly: the factory and its verified evaluation are the deliverable.

## Sources and remaining event checks

- [Official Innodata AI Hackathon page](https://hack2skill.com/event/innodata): tracks, rubric, eligibility, and public deadline of 6 December 2026 at 11:59 PM IST. The authenticated submission form displays an earlier closing time of **11:55 PM IST**; use the earlier time. Grand finale: 20 December 2026 in New Delhi.
- [Organizer explainer session](https://www.youtube.com/watch?v=X6lTYulY04M&t=1160s): visual track begins around 19:20; visible answer requirements around 22:34; repeatability and variation around 26:09–27:52. The exported transcript is auto-generated, so timestamps support the interpretation rather than exact quotations.
- [Submission requirements in the briefing](https://www.youtube.com/watch?v=X6lTYulY04M&t=1848s): public GitHub repository, demo video, and deck. Around 31:19–31:40, the host says the supplied deck template is mandatory.
- The user-provided [dashboard link](https://hack2skill.com/event/innodata/dashboard/submissions/6aeb0aaf6808a5c6d6557fd3) now loads in the authenticated session and was checked on 30 November 2026. Both Coding Task Factory and Visual Task Factory remain selectable. No fields were entered and nothing was submitted.
- [Finalized participant guide and technical specifications](https://docs.google.com/document/d/1dk_C057AJFQsL5UzmNZ1YoQB7AWSml7go0NUrX-UrCM/edit): verified and saved locally in `sources/OFFICIAL_TECHNICAL_GUIDE.md`. It separates Track 1's repository/Harbor constraints from Track 2's image-family choice and requires runnable source, sample outputs, validation evidence, a technical explanation, and an end-to-end walkthrough for both tracks.
- [Official submission template](https://docs.google.com/presentation/d/1fXZJ86GvJ-UnR4C7CkeWoTnzNqC7-gznV7efty8Su50/edit): inspected and downloaded as `sources/OFFICIAL_SUBMISSION_TEMPLATE.pptx`. The template covers team/problem identification, idea, opportunity and differentiation, features, process flow, optional wireframes, architecture, technologies, optional cost, and additional hackathon requirements. Its example text must be replaced with our actual implementation and findings. The form accepts PDF files under 5 MB.

**Final choice: PlotProof.** Build the verified chart factory deeply, make controlled task variation visible, and support every benchmark claim with reproducible evidence.
