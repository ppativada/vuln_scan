#!/usr/bin/env python3
"""Environment assessment for an Argus host (stdlib only).

Reports OS, Python, CPU, RAM, disk, Docker and NVIDIA GPUs (via nvidia-smi). Nothing is
assumed: anything that cannot be detected is reported as unavailable.

    python3 scripts/env_check.py          # human-readable
    python3 scripts/env_check.py --json   # machine-readable
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from typing import Any


def _run(cmd: list[str], timeout: int = 15) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return p.returncode, (p.stdout or p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, str(exc)


def os_info() -> dict[str, Any]:
    info: dict[str, Any] = {"kernel": platform.release(), "machine": platform.machine()}
    try:
        with open("/etc/os-release") as fh:
            kv = dict(line.rstrip().split("=", 1) for line in fh if "=" in line)
        info["distro"] = kv.get("PRETTY_NAME", "").strip('"')
    except OSError:
        info["distro"] = platform.platform()
    return info


def python_info() -> dict[str, Any]:
    found = {}
    for exe in ("python3.12", "python3.13", "python3.11", "python3"):
        path = shutil.which(exe)
        if path:
            found[exe] = _run([path, "--version"])[1]
    return {"running": sys.version.split()[0], "available": found}


def cpu_ram_disk(path: str) -> dict[str, Any]:
    mem_total = mem_avail = None
    try:
        with open("/proc/meminfo") as fh:
            m = {k: int(v.split()[0]) * 1024 for k, v in (ln.split(":", 1) for ln in fh)}
        mem_total, mem_avail = m.get("MemTotal"), m.get("MemAvailable")
    except OSError:
        pass
    du = shutil.disk_usage(path)
    model = ""
    try:
        with open("/proc/cpuinfo") as fh:
            model = next((ln.split(":", 1)[1].strip() for ln in fh if ln.startswith("model name")), "")
    except OSError:
        pass
    gib = 1024**3
    return {
        "cpu_model": model,
        "logical_cpus": os.cpu_count(),
        "ram_total_gib": round(mem_total / gib, 1) if mem_total else None,
        "ram_available_gib": round(mem_avail / gib, 1) if mem_avail else None,
        "disk_path": path,
        "disk_total_gib": round(du.total / gib, 1),
        "disk_free_gib": round(du.free / gib, 1),
    }


def docker_info() -> dict[str, Any]:
    if not shutil.which("docker"):
        return {"installed": False}
    _, client = _run(["docker", "version", "--format", "{{.Client.Version}}"])
    code, server = _run(["docker", "version", "--format", "{{.Server.Version}}"])
    rc_compose, compose = _run(["docker", "compose", "version", "--short"])
    rc_rt, runtimes = _run(["docker", "info", "--format", "{{json .Runtimes}}"])
    return {
        "installed": True,
        "client": client,
        "daemon_reachable": code == 0,
        "server": server if code == 0 else None,
        "compose": compose if rc_compose == 0 else None,
        "nvidia_runtime": rc_rt == 0 and "nvidia" in runtimes,
    }


def gpu_info() -> dict[str, Any]:
    if not shutil.which("nvidia-smi"):
        return {"nvidia_smi": False, "gpus": [], "note": "nvidia-smi not found; no NVIDIA GPU usable"}
    fields = "index,name,uuid,memory.total,memory.used,memory.free,utilization.gpu,driver_version,pci.bus_id,compute_cap"
    code, out = _run(["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"])
    if code != 0:
        return {"nvidia_smi": True, "gpus": [], "error": out}
    gpus = []
    for line in out.splitlines():
        v = [x.strip() for x in line.split(",")]
        gpus.append({
            "index": int(v[0]), "name": v[1], "uuid": v[2], "memory_total_mib": int(v[3]),
            "memory_used_mib": int(v[4]), "memory_free_mib": int(v[5]),
            "utilization_pct": int(v[6]) if v[6].isdigit() else None, "driver": v[7],
            "pci_bus_id": v[8], "compute_capability": v[9],
        })
    _, topo = _run(["nvidia-smi", "topo", "-m"])
    return {
        "nvidia_smi": True,
        "gpus": gpus,
        "total_vram_gib": round(sum(g["memory_total_mib"] for g in gpus) / 1024, 1),
        "topology": topo,
    }


def main() -> None:
    report = {
        "os": os_info(),
        "python": python_info(),
        "resources": cpu_ram_disk(os.getcwd()),
        "docker": docker_info(),
        "gpu": gpu_info(),
        "git": _run(["git", "--version"])[1] if shutil.which("git") else None,
    }
    if "--json" in sys.argv:
        print(json.dumps(report, indent=2))
        return
    r = report
    print(f"OS:      {r['os']['distro']} (kernel {r['os']['kernel']}, {r['os']['machine']})")
    print(f"Python:  running {r['python']['running']}; available {r['python']['available']}")
    res = r["resources"]
    print(f"CPU:     {res['logical_cpus']} logical CPUs, {res['cpu_model']}")
    print(f"RAM:     {res['ram_total_gib']} GiB total, {res['ram_available_gib']} GiB available")
    print(f"Disk:    {res['disk_free_gib']} GiB free of {res['disk_total_gib']} GiB at {res['disk_path']}")
    d = r["docker"]
    print(f"Docker:  {d}")
    g = r["gpu"]
    if not g["gpus"]:
        print(f"GPUs:    none detected ({g.get('note') or g.get('error')})")
    else:
        print(f"GPUs:    {len(g['gpus'])} detected, {g['total_vram_gib']} GiB total VRAM")
        for x in g["gpus"]:
            print(f"  [{x['index']}] {x['name']} {x['memory_total_mib']} MiB "
                  f"(free {x['memory_free_mib']} MiB) cc {x['compute_capability']} {x['pci_bus_id']}")
    print(f"Git:     {r['git']}")


if __name__ == "__main__":
    main()
