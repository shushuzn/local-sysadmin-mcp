#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared ANSYS configuration and batch-solver helpers for local-sysadmin MCP.

All machine-specific paths are derived from environment variables with the
previous hard-coded values kept as defaults, so existing installations work
unchanged while another machine (or another ANSYS release) can be configured
without editing the source:

  ANSYS_INSTALL_ROOT           e.g. D:\\Program Files\\ANSYS Inc
  ANSYS_VERSION                e.g. v211  (directory name)
  ANSYS_RELEASE                e.g. 211   (executable suffix, ansys211.exe)
  ANSYS_SOLVER                 full path override for the APDL solver
  ANSYS_WORKBENCH_EXE          full path override for RunWB2.exe
  ANSYS_LICENSE_FILE           full path override for ansyslmd.lic
  LOCAL_SYSADMIN_FEA_WORKDIR   working directory (legacy alias: FEA_WORKDIR)
"""

from __future__ import annotations

import asyncio
import os
import re
import signal
import subprocess


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    if value is not None and value.strip():
        return value.strip()
    return default


ANSYS_INSTALL_ROOT = _env("ANSYS_INSTALL_ROOT", r"D:\Program Files\ANSYS Inc")
ANSYS_VERSION = _env("ANSYS_VERSION", "v211")
ANSYS_RELEASE = _env(
    "ANSYS_RELEASE",
    "".join(ch for ch in ANSYS_VERSION if ch.isdigit()) or "211",
)
SOLVER = _env(
    "ANSYS_SOLVER",
    os.path.join(ANSYS_INSTALL_ROOT, ANSYS_VERSION, "ANSYS", "bin", "winx64", f"ansys{ANSYS_RELEASE}.exe"),
)
LICENSE_FILE = _env(
    "ANSYS_LICENSE_FILE",
    os.path.join(ANSYS_INSTALL_ROOT, "Shared Files", "Licensing", "license_files", "ansyslmd.lic"),
)
FEA_WORKDIR = _env(
    "LOCAL_SYSADMIN_FEA_WORKDIR",
    _env("FEA_WORKDIR", os.path.join(os.path.expanduser("~"), "fea-work")),
)
WORKBENCH_EXE = _env(
    "ANSYS_WORKBENCH_EXE",
    os.path.join(ANSYS_INSTALL_ROOT, ANSYS_VERSION, "Framework", "bin", "Win64", "RunWB2.exe"),
)


def check_jobname(jobname: str) -> str:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", jobname or ""):
        raise ValueError(
            "jobname must start with a letter and contain only letters, digits, or underscores"
        )
    return jobname


def parse_ansys_output(out_path: str) -> str:
    """Extract key results and status from an ANSYS batch output file."""
    with open(out_path, "r", encoding="utf-8", errors="replace") as handle:
        lines = handle.read().splitlines()

    get_values = []
    for line in lines:
        match = re.search(r"\*GET\s+(\S+)\s+FROM\s+.*?VALUE=\s*([-\d.Ee+]+)", line)
        if match:
            get_values.append(f"{match.group(1)}={match.group(2)}")

    user_messages = [
        line.strip() for line in lines
        if re.search(r"^[A-Z][A-Z0-9_]*\s*=.*(-?\d|\.)", line.strip())
    ]

    errors = warnings = None
    for line in lines:
        if "NUMBER OF ERROR" in line and "ENCOUNTERED" in line:
            m = re.search(r"ENCOUNTERED=\s*(\d+)", line)
            if m:
                errors = int(m.group(1))
        if "NUMBER OF WARNING" in line and "ENCOUNTERED" in line:
            m = re.search(r"ENCOUNTERED=\s*(\d+)", line)
            if m:
                warnings = int(m.group(1))

    completed = any("RUN COMPLETED" in line.upper() for line in lines)
    license_time = solution_time = None
    for line in lines:
        if "obtaining a license" in line:
            m = re.search(r":\s*([\d.]+)\s*seconds", line)
            if m:
                license_time = float(m.group(1))
        if "computing solution" in line:
            m = re.search(r":\s*([\d.]+)\s*seconds", line)
            if m:
                solution_time = float(m.group(1))

    report = [
        f"Output: {out_path}",
        f"Run completed: {completed}",
        f"Errors: {errors}, Warnings: {warnings}",
    ]
    if license_time is not None:
        report.append(f"License acquisition: {license_time} s")
    if solution_time is not None:
        report.append(f"Solution compute: {solution_time} s")
    report.append("*GET results: " + (", ".join(get_values) if get_values else "none"))
    report.append("User result lines: " + (", ".join(user_messages) if user_messages else "none"))
    return "\n".join(report)


def kill_process_tree(pid: int, timeout: float = 10.0) -> None:
    """Forcefully terminate a process and all of its children.

    Workbench / ANSYS batch runs spawn child solver processes; killing only
    the parent leaves orphans that keep license seats and file locks. On
    Windows `taskkill /T` walks the tree; on POSIX the process group is used
    when the child was started in its own session.
    """
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
            return
        except Exception:
            pass
    try:
        os.kill(pid, signal.SIGKILL)
    except Exception:
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass


async def terminate_process_tree(proc, timeout: float = 10.0) -> None:
    """Async wrapper: kill a subprocess together with its whole process tree."""
    pid = proc.pid
    if os.name == "nt":
        await asyncio.to_thread(kill_process_tree, pid, timeout)
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except Exception:
            await asyncio.to_thread(kill_process_tree, pid, timeout)
    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        try:
            await proc.wait()
        except Exception:
            pass


async def run_solver(jobname: str, timeout: float) -> tuple[int, str, str]:
    """Run ANSYS in batch mode. Returns (returncode, output_path, stderr)."""
    jobname = check_jobname(jobname)
    os.makedirs(FEA_WORKDIR, exist_ok=True)
    inp = os.path.join(FEA_WORKDIR, f"{jobname}.inp")
    out = os.path.join(FEA_WORKDIR, f"{jobname}.out")
    if not os.path.isfile(inp):
        raise FileNotFoundError(f"APDL input not found: {inp}")

    env = os.environ.copy()
    env.setdefault("ANSYSLMD_LICENSE_FILE", LICENSE_FILE)

    proc = await asyncio.create_subprocess_exec(
        SOLVER, "-b", "-i", inp, "-o", out, "-j", jobname,
        cwd=FEA_WORKDIR, env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=(os.name != "nt"),
    )
    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=float(timeout))
    except asyncio.TimeoutError:
        await terminate_process_tree(proc)
        raise RuntimeError(f"ANSYS run exceeded timeout of {timeout} s")
    return (proc.returncode if proc.returncode is not None else -1), out, stderr.decode("utf-8", errors="replace")
