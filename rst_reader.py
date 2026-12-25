#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read ANSYS .rst results via a batch POST1 job and summarise the specimen response.

Purpose: separate the physically meaningful directional deformation along the
load axis from Total Deformation (which includes any arbitrary rigid-body
translation of frictionless models) and return mid-span deflection, stress
extrema and the Z-drift statistics in one call.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from typing import Annotated

from pydantic import Field

from ansys_common import FEA_WORKDIR, LICENSE_FILE, SOLVER

_AXIS_ITEMS = {"X": "UX", "Y": "UY", "Z": "UZ"}


def _build_post_inp(xmin: float, xmax: float, ymin: float, ymax: float,
                    zmin: float, zmax: float, axis: str) -> str:
    return f"""/POST1
FILE,file,rst
SET,LAST
/OUTPUT,res,txt
ESEL,S,CENT,X,{xmin / 1000.0:.10g},{xmax / 1000.0:.10g}
ESEL,R,CENT,Y,{ymin / 1000.0:.10g},{ymax / 1000.0:.10g}
ESEL,R,CENT,Z,{zmin / 1000.0:.10g},{zmax / 1000.0:.10g}
NSLE,S
*GET,SPEC_NN,NODE,0,COUNT
*GET,SPEC_NE,ELEM,0,COUNT
NSORT,U,{axis},0,0
*GET,DUMIN,SORT,0,MIN
*GET,DUMINN,SORT,0,IMIN
*GET,DUMAX,SORT,0,MAX
*GET,DUMAXN,SORT,0,IMAX
*GET,XDUMIN,NODE,DUMINN,LOC,X
*GET,YDUMIN,NODE,DUMINN,LOC,Y
*GET,ZDUMIN,NODE,DUMINN,LOC,Z
*GET,XDUMAX,NODE,DUMAXN,LOC,X
*GET,YDUMAX,NODE,DUMAXN,LOC,Y
*GET,ZDUMAX,NODE,DUMAXN,LOC,Z
*VWRITE,'UDIR',SPEC_NN,SPEC_NE,DUMIN,DUMINN,XDUMIN,YDUMIN,ZDUMIN,DUMAX,DUMAXN,XDUMAX,YDUMAX,ZDUMAX
(A6,2X,2E16.8,3X,E16.8,2X,E16.8,3E13.5,3X,E16.8,2X,E16.8,3E13.5)
NSORT,S,X,0,0
*GET,SX_MAX,SORT,0,MAX
*GET,SX_MAXN,SORT,0,IMAX
*GET,X_SMAX,NODE,SX_MAXN,LOC,X
*GET,Y_SMAX,NODE,SX_MAXN,LOC,Y
*GET,Z_SMAX,NODE,SX_MAXN,LOC,Z
*GET,SX_MIN,SORT,0,MIN
*GET,SX_MINN,SORT,0,IMIN
*GET,X_SMIN,NODE,SX_MINN,LOC,X
*GET,Y_SMIN,NODE,SX_MINN,LOC,Y
*GET,Z_SMIN,NODE,SX_MINN,LOC,Z
*VWRITE,'SXSTAT',SX_MAX,SX_MAXN,X_SMAX,Y_SMAX,Z_SMAX,SX_MIN,SX_MINN,X_SMIN,Y_SMIN,Z_SMIN
(A6,2X,E16.8,2X,E16.8,3E13.5,3X,E16.8,2X,E16.8,3E13.5)
NSORT,U,Z,0,0
*GET,UZ_MIN,SORT,0,MIN
*GET,UZ_MAX,SORT,0,MAX
*GET,UZ_MINN,SORT,0,IMIN
*VWRITE,'UZSTAT',UZ_MIN,UZ_MAX,UZ_MINN
(A6,2X,2E16.8,2X,E16.8)
NSORT,U,SUM,0,0
*GET,US_MAX,SORT,0,MAX
*GET,US_MIN,SORT,0,MIN
*GET,US_MAXN,SORT,0,IMAX
*GET,X_US,NODE,US_MAXN,LOC,X
*GET,Y_US,NODE,US_MAXN,LOC,Y
*GET,Z_US,NODE,US_MAXN,LOC,Z
*GET,UX_US,NODE,US_MAXN,U,X
*GET,UY_US,NODE,US_MAXN,U,Y
*GET,UZ_US,NODE,US_MAXN,U,Z
*VWRITE,'USUM',US_MAX,US_MIN,US_MAXN,X_US,Y_US,Z_US,UX_US,UY_US,UZ_US
(A6,2X,2E16.8,2X,E16.8,3E13.5,3X,3E13.5)
SU=0
SU2=0
KK=0
*GET,NID,NODE,0,NUM,MIN
*DO,II,1,SPEC_NN
  *GET,UZV,NODE,NID,U,Z
  SU=SU+UZV
  SU2=SU2+UZV*UZV
  KK=KK+1
  NID=NDNEXT(NID)
*ENDDO
UZAVG=SU/SPEC_NN
UZSTD=SQRT(SU2/SPEC_NN-UZAVG*UZAVG)
*VWRITE,'UZMEAN',UZAVG,UZSTD,KK
(A6,2X,2E16.8,2X,E16.8)
/OUTPUT
FINI
"""


def _parse_res(path: str) -> dict[str, list[str]]:
    data: dict[str, list[str]] = {}
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            parts = line.split()
            if not parts:
                continue
            key = parts[0]
            if key in ("UDIR", "SXSTAT", "UZSTAT", "USUM", "UZMEAN") and len(parts) > 1:
                data[key] = parts[1:]
    return data


def _i(v: str) -> int:
    return int(round(float(v)))


def fea_rst_summary(
    rst_path: Annotated[str, Field(description="Absolute path of the ANSYS result file (.rst).")],
    x_min_mm: Annotated[float, Field(description="Specimen bounding box minimum X in mm.")],
    x_max_mm: Annotated[float, Field(description="Specimen bounding box maximum X in mm.")],
    y_min_mm: Annotated[float, Field(description="Specimen bounding box minimum Y in mm.")],
    y_max_mm: Annotated[float, Field(description="Specimen bounding box maximum Y in mm.")],
    z_min_mm: Annotated[float, Field(description="Specimen bounding box minimum Z in mm.")],
    z_max_mm: Annotated[float, Field(description="Specimen bounding box maximum Z in mm.")],
    load_axis: Annotated[str, Field(description="Directional displacement axis to report as deflection: X, Y or Z (three-point bending uses Y).")] = "Y",
    timeout: Annotated[float, Field(description="ANSYS POST1 batch timeout in seconds.")] = 300.0,
) -> str:
    """Read a .rst file with ANSYS POST1 and summarise the specimen (bounding box selection).

    Returns the directional displacement along load_axis (min/max with node
    coordinates), normal stress SX max/min (MPa), Z displacement statistics
    (min/max/mean/std over ALL selected specimen nodes), total deformation
    max/min and the rigid-drift assessment. When Total Deformation is inflated
    by an arbitrary Z rigid translation the summary says so explicitly and
    reports the directional deflection to use in the report.
    """
    axis = load_axis.upper().strip()
    if axis not in _AXIS_ITEMS:
        raise ValueError("load_axis must be one of X, Y, Z")
    if not os.path.isfile(rst_path):
        raise FileNotFoundError(f"Result file not found: {rst_path}")
    if not (x_max_mm > x_min_mm and y_max_mm > y_min_mm and z_max_mm > z_min_mm):
        raise ValueError("Bounding box must have positive extent in all directions")
    if not os.path.isfile(SOLVER):
        raise FileNotFoundError(f"ANSYS solver not found: {SOLVER}")

    base = os.path.join(FEA_WORKDIR, "rst_summary_tmp")
    os.makedirs(base, exist_ok=True)
    work = tempfile.mkdtemp(prefix="rst_", dir=base)
    try:
        shutil.copyfile(rst_path, os.path.join(work, "file.rst"))
        inp_path = os.path.join(work, "post.inp")
        out_path = os.path.join(work, "post.out")
        with open(inp_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_build_post_inp(x_min_mm, x_max_mm, y_min_mm, y_max_mm, z_min_mm, z_max_mm, axis))
        env = os.environ.copy()
        env.setdefault("ANSYSLMD_LICENSE_FILE", LICENSE_FILE)
        proc = subprocess.run(
            [SOLVER, "-b", "-i", inp_path, "-o", out_path, "-dir", work],
            cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=float(timeout),
        )
        res_path = os.path.join(work, "res.txt")
        if not os.path.isfile(res_path) or os.path.getsize(res_path) == 0:
            tail = ""
            if os.path.isfile(out_path):
                text = open(out_path, "r", encoding="utf-8", errors="replace").read()
                errs = [l for l in text.splitlines() if "ERROR" in l.upper() or "***" in l]
                tail = "\n".join(errs[-8:]) or text[-800:]
            raise RuntimeError(f"POST1 produced no result summary (rc={proc.returncode}). Output tail: {tail}")
        data = _parse_res(res_path)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    for key in ("UDIR", "SXSTAT", "UZSTAT", "USUM", "UZMEAN"):
        if key not in data:
            raise RuntimeError(f"Unexpected POST1 output: missing record {key} (got {', '.join(sorted(data))})")

    v = data["UDIR"]
    nn, ne = _i(v[0]), _i(v[1])
    u_min = float(v[2]) * 1000.0
    u_minn = _i(v[3])
    umin_xyz = [float(v[4 + k]) * 1000.0 for k in range(3)]
    u_max = float(v[7]) * 1000.0
    u_maxn = _i(v[8])
    umax_xyz = [float(v[9 + k]) * 1000.0 for k in range(3)]

    v = data["SXSTAT"]
    sx_max = float(v[0]) / 1e6
    sx_maxn = _i(v[1])
    sxmax_xyz = [float(v[2 + k]) * 1000.0 for k in range(3)]
    sx_min = float(v[5]) / 1e6
    sx_minn = _i(v[6])
    sxmin_xyz = [float(v[7 + k]) * 1000.0 for k in range(3)]

    v = data["UZSTAT"]
    uz_min, uz_max = float(v[0]) * 1000.0, float(v[1]) * 1000.0
    uz_minn = _i(v[2])

    v = data["USUM"]
    us_max, us_min = float(v[0]) * 1000.0, float(v[1]) * 1000.0
    us_node = _i(v[2])
    us_xyz = [float(v[3 + k]) * 1000.0 for k in range(3)]
    us_comp = [float(v[6 + k]) * 1000.0 for k in range(3)]

    v = data["UZMEAN"]
    uz_mean, uz_std = float(v[0]) * 1000.0, float(v[1]) * 1000.0
    uz_count = _i(v[2])

    deflection = max(abs(u_min), abs(u_max))
    lines = [
        f"RST summary: {os.path.abspath(rst_path)}",
        f"Specimen selection (bbox mm): X[{x_min_mm:g},{x_max_mm:g}] Y[{y_min_mm:g},{y_max_mm:g}] Z[{z_min_mm:g},{z_max_mm:g}]",
        f"Specimen nodes/elements selected: {nn} nodes, {ne} elements",
        f"Directional displacement along load axis {axis}:",
        f"  min = {u_min:.7f} mm (node {u_minn} at x={umin_xyz[0]:.3f}, y={umin_xyz[1]:.3f}, z={umin_xyz[2]:.3f} mm)",
        f"  max = {u_max:.7f} mm (node {u_maxn} at x={umax_xyz[0]:.3f}, y={umax_xyz[1]:.3f}, z={umax_xyz[2]:.3f} mm)",
        f"  => reported deflection along {axis} (max |value|) = {deflection:.7f} mm",
        "Normal stress SX:",
        f"  max = {sx_max:.4f} MPa (node {sx_maxn} at x={sxmax_xyz[0]:.3f}, y={sxmax_xyz[1]:.3f}, z={sxmax_xyz[2]:.3f} mm)",
        f"  min = {sx_min:.4f} MPa (node {sx_minn} at x={sxmin_xyz[0]:.3f}, y={sxmin_xyz[1]:.3f}, z={sxmin_xyz[2]:.3f} mm)",
        f"Z displacement: min = {uz_min:.7f} mm, max = {uz_max:.7f} mm, "
        f"mean = {uz_mean:.7f} mm, std = {uz_std:.7f} mm (all {uz_count} specimen nodes, rigid offset at node {uz_minn})",
        f"Total deformation (UMAG): max = {us_max:.7f} mm, min = {us_min:.7f} mm",
        f"  UMAG max node {us_node} at ({us_xyz[0]:.3f}, {us_xyz[1]:.3f}, {us_xyz[2]:.3f}) mm has "
        f"UX={us_comp[0]:.7f}, UY={us_comp[1]:.7f}, UZ={us_comp[2]:.7f} mm",
    ]

    findings: list[str] = []
    if deflection > 0 and us_max > 1.10 * deflection:
        findings.append(
            f"Total Deformation ({us_max:.6f} mm) exceeds the load-axis directional deformation "
            f"({deflection:.6f} mm) by {(us_max / deflection - 1) * 100:.1f}%: the magnitude contains an "
            "arbitrary rigid translation (Total Deformation = sqrt(UX^2+UY^2+UZ^2))."
        )
    if abs(uz_mean) > 0 and uz_std < 0.05 * abs(uz_mean):
        findings.append(
            f"Z displacement is an almost constant rigid translation of {uz_mean:.6f} mm "
            f"(std {uz_std:.7f} mm < 5% of |mean|: the specimen translates as a rigid block in Z, it does not bend in Z)."
        )
    if findings:
        lines.append("Interpretation / warnings:")
        lines += [f" ! {f}" for f in findings]
        lines.append(
            f" Use the {axis}-directional deformation ({deflection:.7f} mm) as mid-span deflection in the report; "
            "do NOT use Total Deformation."
        )
    else:
        lines.append("Interpretation: total deformation is consistent with the directional deformation.")
    return "\n".join(lines)
