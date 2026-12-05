# CUDA compatibility verified — 5 December 2026

The remaining CUDA compatibility check passed. Private Kaggle notebook `niles13/plotproof-gpu-compat-20261204`, version **2**, completed three actual generation calls on a frozen development triplet. Independent offline rescoring accepted **3/3 responses**, with no request errors.

| Check | Verified result |
| --- | --- |
| Model | `Qwen/Qwen3-VL-2B-Instruct` |
| Model revision | `89644892e4d85e24eaac8bacfd4f463576704203` |
| Libraries | Transformers **5.10.1**, Accelerate **1.15.0**, PyTorch **2.11.0+cu130** |
| Allocation and execution | Two Tesla T4 devices allocated; one inference replica used `cuda:0` |
| Settings | FP16, unquantized weights, SDPA, deterministic generation, `max_pixels=786432`, `max_new_tokens=64` |
| Timing | 74.208 seconds for the model run; 86.871 seconds for the environment job |
| Completion | 5 December 2026, 07:46 IST, according to the saved run timestamps |

This verifies that the updated inference dependencies load the pinned 2B model and generate answers on T4 hardware. It does not establish full-cohort accuracy, 4B compatibility, or inference on both allocated GPUs. The historical 300-response model comparison and submitted benchmark scores remain unchanged.

## Evidence and independent verification

The [supplemental release](https://github.com/PARTHG0106/plotproof-visual-task-factory/releases/tag/gpu-verification-2026-12-05) contains `PlotProof_GPU_Verification_20261205.zip`, including the raw responses, frozen charts, run and environment records, submitted notebook, downloaded notebook, retrieval inventory, verifier, and verification receipts. The captured runtime log and Python bytecode caches are omitted; the verifier explicitly reports these omissions. Credentials are excluded.

The verifier checks both recorded version identities, the complete retrieved source inventory, parsed notebook identity, embedded payload and source manifest, frozen chart/task bytes, evaluator source, exact model settings, recomputed run fingerprint, response scoring, and saved metrics. The downloaded notebook has different JSON formatting from the submitted notebook; its parsed content matches. Modified responses, a changed Transformers version, and a mismatched kernel version were each rejected in temporary negative controls.

From a reviewed checkout with the documented Python dependencies installed, extract the supplemental ZIP into a new directory and run:

```sh
python -B evidence/verify_retrieved.py --project-root . --launch evidence/submitted-source/launch.json --evidence-dir evidence --output-dir evidence/recheck --compact-evidence
```

Use the actual extraction directory in place of `evidence`. The output directory must be new. Verification uses the checkout's reviewed evaluator; it executes no downloaded notebook code and makes no model or network requests. Inventory hashes establish file consistency, with execution provenance supported by authenticated retrieval and the retained runtime records.

## Account correction and preservation

An earlier polling helper ignored the temporary configuration directory and selected its default profile. Claims that those earlier checks used the Krishna credential were incorrect. The helper now isolates each invocation and honors `PLOTPROOF_KAGGLE_PROFILE`; focused regression checks cover profile selection, credential precedence, redaction, and cleanup.

The Krishna credential authenticates but cannot access this private notebook. A read-only check using its original owner found version 2 already complete, and the outputs were retrieved using that owner. No replacement inference run was launched. The obsolete monitor was deleted, and notebook sharing is no longer needed to complete this verification.

A new preservation check confirmed all **2,217 original suite/run files** match the pre-audit baseline. GPU outputs remain in an isolated directory. Local receipts are `output/audit/gpu-compatibility-20261205.json` and `output/audit/frozen-preservation-20261205.json`; historical receipts remain available.
