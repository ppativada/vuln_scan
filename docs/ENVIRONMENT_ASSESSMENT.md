# Environment assessment (2026-12-14)

Produced with `scripts/env_check.py`. **Important:** Milestone 1 was built in a cloud build
container, *not* on the target server. Re-run `python3 scripts/env_check.py` on the target server
and paste the result here.

## Target deployment host (from the project brief, confirmed 2026-12-14)

| Item | Value |
|---|---|
| Host | **One** Ubuntu rack server (single node) |
| GPUs | 4 × NVIDIA RTX 4090, 24 GB VRAM each (96 GB total, *not* pooled) |
| Interconnect | Not yet measured. RTX 4090 has no NVLink, so GPU↔GPU traffic goes over PCIe. Check with `nvidia-smi topo -m` |
| Inference | Local only (vLLM / Ollama), Milestone 4 |

## Build container where Milestone 1 was developed and tested

| Check | Result |
|---|---|
| OS | Ubuntu 24.04.5 LTS, kernel 6.18, x86_64 |
| Python | 3.12.3 (used for the venv), 3.13.18 and 3.11 also present |
| NVIDIA GPUs | **None.** `nvidia-smi` is not installed, and there are no `/dev/nvidia*` devices |
| VRAM | 0 (no GPU) |
| Docker | Engine 29.9.3 + Compose v5.7.1 (daemon started manually). No NVIDIA container runtime |
| CPU | 4 logical CPUs (Intel Xeon @ 2.30 GHz) |
| RAM | 15.7 GiB |
| Disk | ~58 GiB free |
| Other tools | git 2.43, PostgreSQL 16, Redis 7.0, PHP 8.3.6 CLI, Node 22 |
| Network | Outbound access is restricted to an allow-list: GitHub/GitLab, PyPI, npm and Docker Hub work. **Debian apt mirrors are blocked**, Docker Hub rate-limits pulls |

## Infrastructure constraints that affected Milestone 1

1. **No GPU here.** No GPU, model or inference code was run, and no GPU numbers are claimed.
   GPU detection, VRAM monitoring and model placement are Milestone 4 and have to be
   developed and benchmarked on the target server.
2. **Docker image build.** The production backend image installs `git` from Debian apt, which
   this sandbox cannot reach. The compose stack was verified here with a sandbox-only build
   that uses the full `python:3.12` image (which already contains git). See
   IMPLEMENTATION_STATUS.md for exactly what was verified.
3. The 4 CPUs and 16 GB RAM are enough for Milestone 1 but not representative of the server.
