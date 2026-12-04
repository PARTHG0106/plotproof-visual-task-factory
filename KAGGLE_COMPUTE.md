# Kaggle compute for PlotProof

The user has authorized the `kaggle-nilesh.json` profile for Kaggle notebooks and prefers Kaggle for CPU-heavy work as well as GPU work. CPU execution and two Tesla T4 workers have been verified from retrieved artifacts. TPU v5e8 availability was reported by the user; no TPU execution was tested.

## Verified held-out GPU evaluations on 1 December 2026

Qwen3-VL-2B-Instruct and Qwen3-VL-4B-Instruct each completed the same 100 held-out groups (300 task requests) from the unchanged 120-group medium test suite. Both used two independent Tesla T4 workers, FP16, SDPA, no quantization, `max_pixels=786432`, `max_new_tokens=64`, and deterministic decoding. Each model fits on one card; complete groups were split across workers and merged after retrieval. The recorded model commits, device details, source hashes, response bytes, and settings are retained in the runs and verification receipts.

The verified scores are 152/300 correct (50.7%) for 2B and 203/300 (67.7%) for 4B. These are measured results on the selected synthetic cohort; the remaining 60 suite tasks were not evaluated by either model. See `docs/MEASURED_RESULTS.md` and `output/audit/heldout-2b-verification-20261201.json`, `heldout-4b-verification-20261201.json`, and `heldout-model-comparison-20261201.json` for raw-evidence checks and uncertainty.

## Verified on 30 November 2026

- The installed official Kaggle CLI authenticated successfully using the supplied profile.
- A private CPU notebook was pushed, completed, and its output artifacts downloaded.
- Retrieved notebook metadata confirms `is_private: true`, GPU/TPU disabled, and internet disabled for the smoke test.
- The run reported 4 logical CPUs, 31.35 GiB RAM, Python 3.13.18, NumPy 2.1.3, Matplotlib 3.10.0, Pillow 13.0.0, PyTorch 2.11.0+cpu, and Transformers 5.20.2.
- It generated a seeded PNG chart, checked two calculations of the expected answer, and wrote an environment report. This verifies access, rendering, and output retrieval; it is not full image validation or a model evaluation.

Notebook: https://www.kaggle.com/code/niles13/plotproof-private-environment-check

Source: `notebooks/environment-check/environment_check.ipynb`

Outputs: `remote-output/environment-check/`

## Workload routing

| Workload | Execution target |
| --- | --- |
| Chart/question generation at scale | Kaggle CPU |
| Independent answer checks, raster/OCR audits, statistics and exports | Kaggle CPU |
| Pretrained VLM inference | Kaggle T4x2; verified for the two recorded Qwen3-VL runs |
| Optional LoRA/QLoRA experiment | Kaggle T4 GPU; add distributed setup only if justified |
| Dashboard development and small integration checks | Local workstation |
| TPU v5e8 | Evaluate only for a workload with demonstrated compatibility and a throughput advantage |

Two T4 cards normally provide separate 16 GB memories, not a single automatically pooled 32 GB memory. Profile Qwen3-VL-4B with FP16, batch size 1, and bounded image resolution first. If one model fits on each card, use separate task shards for inference throughput. If needed, use explicitly configured sharding or 4-bit quantization, recording the actual precision and configuration in every run.

T4 is a CUDA/PyTorch route. Do not assume native BF16 or FlashAttention-2 support; select supported FP16 and attention implementations. TPU has a different execution stack, and variable-length multimodal generation should undergo a small compatibility test before committing to a full run. These are starting configurations, not measured performance claims.

Heavy batches should use immutable seeded manifests, bounded worker counts based on the actual allocated CPUs, resumable output shards, and recorded acceptance/rejection reasons. Keep each base chart and all its companions in the same data split.

## Launch and retrieve

The project wrapper loads the credential only into the Kaggle child process environment. It uses a separate local configuration directory so another Kaggle profile is not changed. It redacts the key from CLI output. The source credential remains in its supplied location and is excluded by `.gitignore`.

With Python and the official `kaggle` CLI installed:

```powershell
python scripts/kaggle_remote.py kernels push -p notebooks/environment-check -t 300
python scripts/kaggle_remote.py kernels status niles13/plotproof-private-environment-check
python scripts/kaggle_remote.py kernels output niles13/plotproof-private-environment-check -p remote-output/environment-check
```

Only push a dedicated notebook directory. This smoke-test directory contains the notebook and its metadata. Credential files must never be included in notebook code, notebook metadata, uploaded source directories, or dataset packages. To use a different local profile path, set `PLOTPROOF_KAGGLE_PROFILE`; do not place key values in command arguments.

For GPU runs, select the exact accelerator offered by Kaggle and verify the devices inside the notebook before loading a model. The current CLI exposes `kernels push --accelerator`; validate the current accelerator identifier when creating that run. Do not assume that simply setting `enable_gpu` requests two T4 cards. Record the actual devices, runtime limits, library versions, and measured memory use.

Retain logs and output manifests for every remote run. A completed run must have its artifacts retrieved and inspected before reporting success.
