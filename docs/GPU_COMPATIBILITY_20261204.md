# GPU dependency compatibility check — 4 December 2026

**Completed on 5 December:** version 2 passed independent CUDA/T4 verification, with three actual 2B requests and 3/3 correct. The [final verification report](GPU_VERIFICATION_20261205.md) supersedes the pending status and sharing instructions below. These dated notes retain the earlier observations and credential-selection correction.

## Credential-selection correction — 5 December 2026

At 2026-12-05T05:27:54.952451+00:00, an explicit `PLOTPROOF_KAGGLE_PROFILE` override used a temporary copy of `kaggle-krishna.json`. That account successfully listed its own notebooks, but Kaggle denied access to the existing private `niles13/plotproof-gpu-compat-20261204/2` job. Its current runtime status is therefore unknown through the selected account.

Earlier polling only set `KAGGLE_CONFIG_DIR`; `scripts/kaggle_remote.py` instead loaded its default profile and replaced that configuration directory. Previous claims that those observations used the alternate credential were incorrect. Historical status receipts are retained as observations under the default profile. The helper now creates and cleans up a fresh temporary CLI configuration, and callers explicitly select the intended profile. Focused checks passed profile selection, ambient credential override, API token removal, secret redaction, and temporary configuration cleanup.

The inaccessible 15-minute monitor was deleted. Share the existing private notebook with the account represented by `kaggle-krishna.json` before resuming it. No job was started or cancelled, no paid resources were enabled, and CUDA/T4 inference remains unverified. Receipt: `output/audit/gpu-auth-corrected-check-20261205T052754Z.json`.

**CUDA/T4 inference is not yet verified.** A queued job is not a test pass. The official status command separately reports COMPLETE for the retained historical 4B kernel, confirming that the CLI can distinguish terminal state from this queue state.

The compatibility job pins `transformers==5.10.1` and `accelerate==1.15.0`. Its source payload SHA-256 is `d14c1d4865707b5fe397b8b5718ea72ebee34dd74020c6d04ed718922b0ebaf5`; notebook SHA-256 is `6074cf4d9427caed8b7d24134329690bda1f60fb86080b32cf83579133099c7d`. The source pulled back from Kaggle has the same literal payload hash and job settings, and pulled metadata confirms that the notebook is private with NVIDIA T4 requested.

It requests the pinned `Qwen/Qwen3-VL-2B-Instruct` revision `89644892e4d85e24eaac8bacfd4f463576704203` and three actual requests on one complete development triplet. Settings are FP16, SDPA, `max_pixels=786432`, `max_new_tokens=64`, deterministic generation, one inference replica, and a required allocation of two T4 devices. A successful run would establish a small compatibility smoke only; it would not establish 4B or full-cohort performance under these new pins.

The CPU-only fixture in `output/audit/optional-inference-compatibility-20261202.json` passed imports, Qwen3-VL AutoModel mapping, and `pip check`. Its SHA-256 is `cd8ae648b2540967cbb242ff2070b1969a02fe990522d639251cb4804c47ffba`. It did not download weights or run generation and cannot substitute for the pending CUDA check.

At `2026-12-04T08:15:59.714827+00:00`, the official SDK's read-only quota endpoint reported **1,046.275 seconds used of 108,000 seconds allowed** (30 hours), with **zero seconds reserved** by running GPU sessions. Paid scaling is disabled. This does not explain the queue by exhausted GPU time or an active reservation; Kaggle has not identified the actual queue cause. The snapshot is retained in `output/audit/gpu-quota-20261204.json`.

The machine receipt is `output/audit/gpu-compatibility-20261204.json`. The corrected authentication check is recorded in `output/audit/gpu-auth-corrected-check-20261205T052754Z.json`. Historical suites, runs, responses, and measured scores remain unchanged. Historical held-out runs used Transformers 4.57.1. Version 1 was confirmed cancelled before version 2 was submitted; this check could not observe current job activity through the selected account.

## Additional environment diagnostics

The local device inventory identified an NVIDIA GeForce RTX 3050 Laptop GPU with **4,096 MiB** of memory and driver **621.24**. The isolated optional environment uses **PyTorch 2.11.0+cpu**. This local environment does not verify the requested pretrained CUDA/T4 configuration.

The installed official SDK exposes only status and failure-message fields for the session status endpoint. Its log-stream documentation says that the upstream log URL is published after worker allocation. The selected browser could not display the private notebook page, while the authenticated CLI could retrieve its private source and queued status. No actionable failure or safe recovery for the existing job was identified. These diagnostics are recorded in `output/audit/gpu-local-diagnostics-20261204.json`.
