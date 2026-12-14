# AI models and GPU infrastructure

**Status: not implemented (Milestone 4).** No models were downloaded, loaded or benchmarked.
The Milestone 1 build environment has no GPU, so any numbers here would be invented. None are given.

## Target hardware

One Ubuntu rack server with 4 × RTX 4090 (24 GB each). The GPUs are four separate devices
on one host. A model only gets more than 24 GB through tensor/pipeline parallelism, which on
4090s runs over PCIe (no NVLink).

## Plan (to be validated with real measurements on the server)

* GPU discovery via NVML at runtime (count, VRAM, utilisation, temperature, processes).
* Default placement (logical, configurable through env):
  GPU0 code reasoning · GPU1 security analysis · GPU2 independent verifier · GPU3 embeddings
  and light tasks.
* Alternative layouts: 2-GPU tensor-parallel group, all-independent services, CPU-only
  preprocessing.
* Candidate families: Qwen3-Coder and Qwen reasoning models, other open-weight code models.
  Choose by **measured** quantised memory, context length and quality on our eval set. MoE
  models need VRAM for *all* experts' weights, not just the active parameters.
* `scripts/benchmark_models.py` (M4) will record VRAM, tokens/s, time-to-first-token, context
  throughput, concurrency and quality to `model_runs`.

Run `python3 scripts/env_check.py` on the server first and record the output in
`docs/ENVIRONMENT_ASSESSMENT.md`.
