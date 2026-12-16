#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared ANSYS configuration and batch-solver helpers for local-sysadmin MCP."""

from __future__ import annotations

import os
import re
import asyncio

SOLVER = r"D:\Program Files\ANSYS Inc\v211\ANSYS\bin\winx64\ansys211.exe"
LICENSE_FILE = (
    r"D:\Program Files\ANSYS Inc\Shared Files\Licensing\license_files\ansyslmd.lic"
)
FEA_WORKDIR = r"D:\OpenClaw\2026-12-10-22-40-10\fea-work"
WORKBENCH_EXE = r"D:\Program Files\ANSYS Inc\v211\Framework\bin\Win64\RunWB2.exe"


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
    )
    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=float(timeout))
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        raise RuntimeError(f"ANSYS run exceeded timeout of {timeout} s")
    return proc.returncode, out, stderr.decode("utf-8", errors="replace")
