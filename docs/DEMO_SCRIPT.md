# PlotProof three-minute demo

Show the running application with the two verified held-out model runs loaded and choose an actual failure from their retained responses. Keep the measured-results report nearby. Identify recorded inference as recorded; a live model response is shown only if a real request completes.

## 0:00–0:20 — Problem and evidence question

“AI systems increasingly interpret business charts. A correct answer on one chart does not show whether the model followed the evidence. PlotProof generates fresh chart tasks, validates their answers and images, and checks whether model behavior follows controlled changes.”

Open the dashboard. Point out actual suite/run counts. If model evaluation is incomplete, use the visible state and state its status.

## 0:20–0:55 — Generate a fresh seed

Choose a new seed on camera, 6 groups, medium difficulty, development split, then click **Generate suite**. Explain that each group yields three tasks and that seeded generation is bounded and repeatable. Six groups cover the six operations in the first chart structure; larger coverage batches include all three structures.

Open the new suite and one ranking or conditional task. Read the question while the answer remains hidden. Show that the chart includes the exact values and legend needed to answer it. The model sees this image and question.

## 0:55–1:25 — Show the controlled triplet

Click **Reveal verified answer**. Switch to **Evidence**, reveal its answer, and point out the single changed datum and the changed correct answer. Switch to **Style** and show that it restyles the base while preserving the base answer.

“The question stays fixed. One companion changes the relevant evidence; the other changes presentation. We evaluate correctness on both members, because a model can change its answer and still be wrong.”

## 1:25–1:55 — Challenge the acceptance gate

Expand **Validation & provenance**. Briefly show the independent answers, pixel geometry/glyph checks, seed, and image hash; show declared limitations. In **Challenge the validator**, run **Incorrect bar geometry** on a bar task, then **Missing legend** or **Clipped required label**. Point to the specific failed checks.

“These are separate diagnostic copies. The frozen suite is intact. The gate checks the saved image, not only the source table. The checks are designed for these controlled charts and this font; we do not claim general OCR.”

## 1:55–2:35 — Inspect a real recorded model result

Open the verified model comparison. State that both completed 100 medium test groups / 300 tasks from the same 120-group frozen suite, using FP16 on two T4 workers. Show task accuracy, both-correct evidence/style pairs, and consistency as separate metrics.

Use `Qwen--Qwen3-VL-2B-Instruct-79f442b800` and `Qwen--Qwen3-VL-4B-Instruct-79f442b800`: accuracy 50.7% versus 67.7%, evidence pairs 30/100 versus 55/100, presentation pairs 45/100 versus 58/100, and presentation consistency 69/100 versus 71/100. The +17-point accuracy difference has a +10 to +23.7-point paired group-bootstrap interval. Say that results apply to this selected synthetic cohort and that 60 suite tasks were not evaluated. The original acceptance records remain intact, with a separate successful current-gate recheck of the frozen suite. Nine actual 2B format errors and parseable wrong answers in both runs are available to inspect.

Open one **actual recorded failure** if available. Show its chart, question, expected answer, raw response, and parsed score. Describe only that concrete failure—for example, the recorded model copied the wrong series, miscomputed a sum, or failed to return the required format, if the artifacts demonstrate it. Do not generalize an unobserved category of errors.

“Raw responses and failures remain in the evidence package. A consistently wrong answer is not a success, and request/format failures remain in the denominator.”

## 2:35–3:00 — Export and repeatability

Click **Export suite** and, if a real run is available, **Export run**. Show the ZIP's manifest, task records, PNGs/render records, and raw evaluation evidence. Show the CLI regeneration command or a previously retained successful regeneration report, labeling recorded checks accurately.

“The output is an inspectable task factory and evaluation trail. The judge evidence bundle includes three bulk suites with 1,080 tasks, two matched raw model runs, source snapshots, hashes, and an offline verification script. Anyone can inspect a failure and re-score the retained answers. Regeneration uses the recorded source and rendering environment. These results apply to the declared synthetic chart distribution.”

## Recording preparation

- Serve the built application, load the retrieved artifacts, and choose a recorded run without modifying it.
- Verify the new seed is unused for the chosen configuration so the generation is fresh.
- Keep a bar task selected for the bar-height corruption; line tasks use the other diagnostics.
- Keep keys, account credentials, unrelated browser tabs, and model caches outside the recording and export.
- Use the current measured results and actual raw failure; avoid planned counts, illustrative responses, or unpublished links as completed evidence.
