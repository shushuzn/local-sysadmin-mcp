#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Parameterised ANSYS APDL analysis of a rectangular bar under axial tension."""

from __future__ import annotations

import os
import re
from typing import Annotated

from pydantic import Field

from ansys_common import FEA_WORKDIR, check_jobname, run_solver, parse_ansys_output


def _fmt(v: float, digits: int = 4) -> str:
    return f"{v:.{digits}f}"


def _rel_err(sim: float, theory: float) -> float:
    if theory == 0:
        return 0.0
    return abs(sim - theory) / abs(theory) * 100.0


def build_axial_bar_apdl(
    length: float,
    width: float,
    height: float,
    force: float,
    youngs_modulus: float,
    poisson: float,
    mesh_size: float,
) -> str:
    """Build a SOLID185 hexahedral APDL model for a bar pulled along +X."""
    pressure = float(force) / (width * height)  # MPa (N/mm^2); positive = tension
    return f"""/TITLE,Axial tension of a rectangular bar - MCP
/PREP7
ET,1,SOLID185
MP,EX,1,{youngs_modulus:.10g}
MP,PRXY,1,{poisson:.10g}
BLOCK,0,{length:.10g},0,{width:.10g},0,{height:.10g}
ESIZE,{mesh_size:.10g}
VMESH,ALL
! Fixed support on the left end face X = 0
NSEL,S,LOC,X,0
D,ALL,ALL,0
ALLSEL
! Uniform tensile traction on the right end face X = L (APDL PRES < 0 = tension)
ASEL,S,LOC,X,{length:.10g}
SFA,ALL,1,PRES,{-pressure:.10g}
ALLSEL
FINISH
/SOLU
SOLVE
FINISH
/POST1
SET,LAST
NSORT,U,X,0,1
*GET,UXMAX,SORT,0,MAX
NID=NODE({length / 2.0:.10g},{width / 2.0:.10g},{height / 2.0:.10g})
*GET,SXMID,NODE,NID,S,X
*GET,EXMID,NODE,NID,EPEL,X
FINISH
/EXIT,NOSAVE
"""


def _parse_named_values(out_path: str) -> dict[str, float]:
    values: dict[str, float] = {}
    with open(out_path, "r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            m = re.search(
                r"\*GET\s+([A-Za-z][A-Za-z0-9_]*)\s+FROM\s+.*?VALUE=\s*([-+]?\d*\.?\d+(?:[Ee][-+]?\d+)?)",
                line,
            )
            if m:
                values[m.group(1).upper()] = float(m.group(2))
    return values


async def fea_axial_bar_static(
    length: Annotated[float, Field(description="Bar length in mm (X direction).")] = 100.0,
    width: Annotated[float, Field(description="Cross-section width in mm (Y direction).")] = 15.0,
    height: Annotated[float, Field(description="Cross-section thickness in mm (Z direction).")] = 8.0,
    force: Annotated[float, Field(description="Axial tensile force in N applied at X = L.")] = 800.0,
    youngs_modulus: Annotated[float, Field(description="Young's modulus in MPa.")] = 200000.0,
    poisson: Annotated[float, Field(description="Poisson's ratio.")] = 0.3,
    mesh_size: Annotated[float, Field(description="Global element size in mm.")] = 5.0,
    jobname: Annotated[str, Field(description="Job name (letters, digits, underscores).")] = "axial_bar",
    timeout: Annotated[float, Field(description="Solver timeout in seconds.")] = 600.0,
) -> str:
    """Run a parameterised solid-element (SOLID185) axial tension analysis in ANSYS APDL batch mode.

    Applies the same model as the Workbench experiment (left end fixed, right end
    uniformly loaded) and returns the maximum axial displacement, mid-span axial
    stress and elastic strain together with theoretical reference values.
    """
    jobname = check_jobname(jobname)
    if length <= 0 or width <= 0 or height <= 0 or mesh_size <= 0:
        raise ValueError("length, width, height and mesh_size must be positive")
    if force <= 0:
        raise ValueError("force must be positive for a tensile load")
    os.makedirs(FEA_WORKDIR, exist_ok=True)
    script = build_axial_bar_apdl(length, width, height, force, youngs_modulus, poisson, mesh_size)
    inp = os.path.join(FEA_WORKDIR, f"{jobname}.inp")
    with open(inp, "w", encoding="utf-8", errors="replace") as handle:
        handle.write(script)

    returncode, out, stderr = await run_solver(jobname, timeout)
    report = parse_ansys_output(out)
    vals = _parse_named_values(out)

    area = width * height
    sigma_th = force / area
    eps_th = sigma_th / youngs_modulus
    dL_th = force * length / (youngs_modulus * area)

    uxmax = vals.get("UXMAX")
    sxmid = vals.get("SXMID")
    exmid = vals.get("EXMID")

    lines = [
        f"Job: {jobname}",
        f"Geometry: {length:g} x {width:g} x {height:g} mm, A = {area:g} mm^2",
        f"Load: F = {force:g} N (tension, +X), E = {youngs_modulus:g} MPa, nu = {poisson:g}",
        f"Mesh size: {mesh_size:g} mm",
        report,
        "Theoretical values:",
        f"  sigma = {_fmt(sigma_th)} MPa, epsilon = {eps_th:.4e}, dL = {_fmt(dL_th, 6)} mm",
        "ANSYS APDL results:",
    ]
    if uxmax is not None:
        lines.append(
            f"  u_x,max = {_fmt(uxmax, 6)} mm (theory {_fmt(dL_th, 6)} mm, error {_rel_err(uxmax, dL_th):.2f}%)"
        )
    if sxmid is not None:
        lines.append(
            f"  sigma_x(mid-span node) = {_fmt(sxmid)} MPa (theory {_fmt(sigma_th)} MPa, error {_rel_err(sxmid, sigma_th):.2f}%)"
        )
    if exmid is not None:
        lines.append(
            f"  epsilon_x(mid-span node) = {exmid:.5e} (theory {eps_th:.5e}, error {_rel_err(exmid, eps_th):.2f}%)"
        )
    if not vals:
        lines.append("  (no *GET values were found in the output file)")
    lines.append(f"Process return code: {returncode}")
    lines.append(f"Stderr: {stderr.strip() or '(empty)'}")
    return "\n".join(lines)
