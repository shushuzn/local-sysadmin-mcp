#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read ANSYS .rst results via a batch POST1 job and summarise the specimen response.

Purpose: separate the physically meaningful directional deformation along the
load axis from Total Deformation (which includes any arbitrary rigid-body
translation of frictionless models) and return mid-span deflection, stress
extrema and rigid-translation statistics for all three axes in one call.

The reported deflection is taken from the mid-span band of the specimen
(|x - x_mid| <= tol), mirroring the mid-span probe used in the report, not
from the global maximum of the whole specimen. The post-processing is
parameterised (stress component, load step, mid-span tolerance) and guards
against an empty node selection instead of dividing by zero.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from typing import Annotated

from pydantic import Field

from ansys_common import FEA_WORKDIR, LICENSE_FILE, SOLVER, kill_process_tree

_AXIS_ITEMS = {"X": "UX", "Y": "UY", "Z": "UZ"}
_STRESS_ITEMS = {
    "SX": ("S", "X"),
    "SY": ("S", "Y"),
    "SZ": ("S", "Z"),
    "SXY": ("S", "XY"),
    "SYZ": ("S", "YZ"),
    "SXZ": ("S", "XZ"),
}
_RECORD_KEYS = (
    "UDIR", "STRSTAT", "UXSTAT", "UYSTAT", "UZSTAT", "USUM", "UMEAN", "MIDS", "NONODES",
)

# APDL *VWRITE field widths: enough leading blanks so whitespace splitting is unambiguous.
_F_LABEL = "A6"
_F_MAIN = "E16.8"
_F_COORD = "E14.6"


def _apdl_fmt(fields: list[str]) -> str:
    return "(" + ",2X,".join(fields) + ")"


def _build_post_inp(
    xmin: float, xmax: float, ymin: float, ymax: float, zmin: float, zmax: float,
    axis: str, stress_component: str = "SX", load_step: int | None = None,
    midspan_tol_mm: float | None = None,
) -> str:
    """Build the POST1 input deck.

    Coordinates are given in mm and converted to metres for ESEL; displacements
    are written in metres and stresses in Pa (converted in Python). All three
    displacement components are summarised; the reported deflection comes
    from the mid-span X band.
    """
    axis = axis.upper().strip()
    if axis not in _AXIS_ITEMS:
        raise ValueError("load_axis must be one of X, Y, Z")
    comp = stress_component.upper().strip()
    if comp not in _STRESS_ITEMS:
        raise ValueError("stress_component must be one of " + ", ".join(_STRESS_ITEMS))
    if load_step is not None and int(load_step) < 1:
        raise ValueError("load_step must be a positive integer")
    sfam, scomp = _STRESS_ITEMS[comp]
    set_cmd = "SET,LAST" if load_step is None else f"SET,{int(load_step)},LAST"
    x_mid = 0.5 * (xmin + xmax)
    if midspan_tol_mm is None:
        x_tol = max(0.01 * (xmax - xmin), 0.5)
    else:
        x_tol = float(midspan_tol_mm)
    if x_tol <= 0:
        raise ValueError("midspan_tol_mm must be positive")

    fmt_udir = _apdl_fmt([
        _F_LABEL, _F_MAIN, _F_MAIN, _F_MAIN, _F_MAIN, _F_COORD, _F_COORD, _F_COORD,
        _F_MAIN, _F_MAIN, _F_COORD, _F_COORD, _F_COORD,
    ])
    fmt_str = _apdl_fmt([
        _F_LABEL, _F_MAIN, _F_MAIN, _F_COORD, _F_COORD, _F_COORD,
        _F_MAIN, _F_MAIN, _F_COORD, _F_COORD, _F_COORD,
    ])
    fmt_ax = _apdl_fmt([_F_LABEL, _F_MAIN, _F_MAIN, _F_MAIN])
    fmt_usum = _apdl_fmt([
        _F_LABEL, _F_MAIN, _F_MAIN, _F_MAIN,
        _F_COORD, _F_COORD, _F_COORD, _F_MAIN, _F_MAIN, _F_MAIN,
    ])
    fmt_umean = _apdl_fmt([_F_LABEL, _F_MAIN, _F_MAIN, _F_MAIN, _F_MAIN, _F_MAIN, _F_MAIN, _F_MAIN])
    fmt_mids = _apdl_fmt([
        _F_LABEL, _F_MAIN, _F_MAIN, _F_MAIN, _F_MAIN, _F_COORD, _F_COORD,
    ])

    return f"""/POST1
FILE,file,rst
{set_cmd}
/OUTPUT,res,txt
ESEL,S,CENT,X,{xmin / 1000.0:.10g},{xmax / 1000.0:.10g}
ESEL,R,CENT,Y,{ymin / 1000.0:.10g},{ymax / 1000.0:.10g}
ESEL,R,CENT,Z,{zmin / 1000.0:.10g},{zmax / 1000.0:.10g}
NSLE,S
*GET,SPEC_NN,NODE,0,COUNT
*GET,SPEC_NE,ELEM,0,COUNT
CM,SPEC_NODES,NODE
*IF,SPEC_NN,EQ,0,THEN
  *VWRITE,'NONODES',SPEC_NN,SPEC_NE
{_apdl_fmt([_F_LABEL, _F_MAIN, _F_MAIN])}
*ELSE
  NSORT,U,{axis},0,0
  *GET,UVMIN,SORT,0,MIN
  *GET,UVMINN,SORT,0,IMIN
  *GET,UVMAX,SORT,0,MAX
  *GET,UVMAXN,SORT,0,IMAX
  *GET,XVMIN,NODE,UVMINN,LOC,X
  *GET,YVMIN,NODE,UVMINN,LOC,Y
  *GET,ZVMIN,NODE,UVMINN,LOC,Z
  *GET,XVMAX,NODE,UVMAXN,LOC,X
  *GET,YVMAX,NODE,UVMAXN,LOC,Y
  *GET,ZVMAX,NODE,UVMAXN,LOC,Z
  *VWRITE,'UDIR',SPEC_NN,SPEC_NE,UVMIN,UVMINN,XVMIN,YVMIN,ZVMIN,UVMAX,UVMAXN,XVMAX,YVMAX,ZVMAX
{fmt_udir}
  NSORT,{sfam},{scomp},0,0
  *GET,SVMAX,SORT,0,MAX
  *GET,SVMAXN,SORT,0,IMAX
  *GET,XSVMAX,NODE,SVMAXN,LOC,X
  *GET,YSVMAX,NODE,SVMAXN,LOC,Y
  *GET,ZSVMAX,NODE,SVMAXN,LOC,Z
  *GET,SVMIN,SORT,0,MIN
  *GET,SVMINN,SORT,0,IMIN
  *GET,XSVMIN,NODE,SVMINN,LOC,X
  *GET,YSVMIN,NODE,SVMINN,LOC,Y
  *GET,ZSVMIN,NODE,SVMINN,LOC,Z
  *VWRITE,'STRSTAT',SVMAX,SVMAXN,XSVMAX,YSVMAX,ZSVMAX,SVMIN,SVMINN,XSVMIN,YSVMIN,ZSVMIN
{fmt_str}
  NSORT,U,X,0,0
  *GET,UXLO,SORT,0,MIN
  *GET,UXHI,SORT,0,MAX
  *GET,UXLON,SORT,0,IMIN
  *VWRITE,'UXSTAT',UXLO,UXHI,UXLON
{fmt_ax}
  NSORT,U,Y,0,0
  *GET,UYLO,SORT,0,MIN
  *GET,UYHI,SORT,0,MAX
  *GET,UYLON,SORT,0,IMIN
  *VWRITE,'UYSTAT',UYLO,UYHI,UYLON
{fmt_ax}
  NSORT,U,Z,0,0
  *GET,UZLO,SORT,0,MIN
  *GET,UZHI,SORT,0,MAX
  *GET,UZMINN,SORT,0,IMIN
  *VWRITE,'UZSTAT',UZLO,UZHI,UZMINN
{fmt_ax}
  NSORT,U,SUM,0,0
  *GET,USMAX,SORT,0,MAX
  *GET,USMIN,SORT,0,MIN
  *GET,USMAXN,SORT,0,IMAX
  *GET,XUS,NODE,USMAXN,LOC,X
  *GET,YUS,NODE,USMAXN,LOC,Y
  *GET,ZUS,NODE,USMAXN,LOC,Z
  *GET,UXUS,NODE,USMAXN,U,X
  *GET,UYUS,NODE,USMAXN,U,Y
  *GET,UZUS,NODE,USMAXN,U,Z
  *VWRITE,'USUM',USMAX,USMIN,USMAXN,XUS,YUS,ZUS,UXUS,UYUS,UZUS
{fmt_usum}
  QUX=0
  QUX2=0
  QUY=0
  QUY2=0
  QUZ=0
  QUZ2=0
  KNT=0
  *GET,NXID,NODE,0,NUM,MIN
  *DO,II,1,SPEC_NN
    *GET,CVX,NODE,NXID,U,X
    *GET,CVY,NODE,NXID,U,Y
    *GET,CVZ,NODE,NXID,U,Z
    QUX=QUX+CVX
    QUX2=QUX2+CVX*CVX
    QUY=QUY+CVY
    QUY2=QUY2+CVY*CVY
    QUZ=QUZ+CVZ
    QUZ2=QUZ2+CVZ*CVZ
    KNT=KNT+1
    NXID=NDNEXT(NXID)
  *ENDDO
  QUXAVG=QUX/SPEC_NN
  QUYAVG=QUY/SPEC_NN
  QUZAVG=QUZ/SPEC_NN
  RAX=QUX2/SPEC_NN-QUXAVG*QUXAVG
  *IF,RAX,LT,0,THEN
    RAX=0
  *ENDIF
  RAY=QUY2/SPEC_NN-QUYAVG*QUYAVG
  *IF,RAY,LT,0,THEN
    RAY=0
  *ENDIF
  RAZ=QUZ2/SPEC_NN-QUZAVG*QUZAVG
  *IF,RAZ,LT,0,THEN
    RAZ=0
  *ENDIF
  QUXSTD=SQRT(RAX)
  QUYSTD=SQRT(RAY)
  QUZSTD=SQRT(RAZ)
  *VWRITE,'UMEAN',QUXAVG,QUXSTD,QUYAVG,QUYSTD,QUZAVG,QUZSTD,KNT
{fmt_umean}
  CMSEL,S,SPEC_NODES
  NSEL,R,LOC,X,{x_mid / 1000.0 - x_tol / 1000.0:.10g},{x_mid / 1000.0 + x_tol / 1000.0:.10g}
  *GET,MIDNN,NODE,0,COUNT
  *IF,MIDNN,GT,0,THEN
    NSORT,U,{axis},0,0
    *GET,MIDLO,SORT,0,MIN
    *GET,MIDHI,SORT,0,MAX
    MIDSUM=0
    *GET,MIDNID,NODE,0,NUM,MIN
    *DO,JJ,1,MIDNN
      *GET,MIDVAL,NODE,MIDNID,U,{axis}
      MIDSUM=MIDSUM+MIDVAL
      MIDNID=NDNEXT(MIDNID)
    *ENDDO
    MIDAVG=MIDSUM/MIDNN
  *ELSE
    MIDLO=0
    MIDHI=0
    MIDAVG=0
  *ENDIF
  *VWRITE,'MIDS',MIDNN,MIDLO,MIDHI,MIDAVG,{x_mid / 1000.0:.10g},{x_tol / 1000.0:.10g}
{fmt_mids}
*ENDIF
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
            if key in _RECORD_KEYS and len(parts) > 1:
                data[key] = parts[1:]
    return data


def _i(v: str) -> int:
    return int(round(float(v)))


def _fmt_axis_findings(
    deflection: float,
    axis_stats: dict[str, tuple[float, float, float]],
    means: dict[str, tuple[float, float]],
) -> list[str]:
    findings: list[str] = []
    for ax, (mean_mm, std_mm) in means.items():
        if abs(mean_mm) > 1e-12 and std_mm < 0.05 * abs(mean_mm) \
                and abs(mean_mm) >= 0.01 * max(deflection, 1e-12):
            lo, hi, _ = axis_stats[ax]
            findings.append(
                f"U{ax} displacement is an almost constant rigid translation of {mean_mm:.6f} mm "
                f"(min {lo:.6f}, max {hi:.6f}, std {std_mm:.7f} mm < 5% of |mean|: the specimen "
                f"translates as a rigid block in {ax}, it does not deform in {ax})."
            )
    return findings


def _summarise_records(
    data: dict[str, list[str]],
    rst_path: str,
    axis: str,
    bbox_mm: tuple[float, float, float, float, float, float] | None = None,
    stress_component: str = "SX",
) -> str:
    """Turn parsed POST1 records into the human-readable summary (pure function)."""
    axis = axis.upper().strip()
    comp = stress_component.upper().strip()
    if axis not in _AXIS_ITEMS:
        raise ValueError("load_axis must be one of X, Y, Z")
    if comp not in _STRESS_ITEMS:
        raise ValueError("stress_component must be one of " + ", ".join(_STRESS_ITEMS))
    if "NONODES" in data:
        raise RuntimeError(
            "POST1 selected no specimen nodes inside the given bounding box; check the bbox coordinates (mm)."
        )
    for key in ("UDIR", "STRSTAT", "UXSTAT", "UYSTAT", "UZSTAT", "USUM", "UMEAN", "MIDS"):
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
    global_deflection = max(abs(u_min), abs(u_max))

    v = data["STRSTAT"]
    s_max = float(v[0]) / 1e6
    s_maxn = _i(v[1])
    smax_xyz = [float(v[2 + k]) * 1000.0 for k in range(3)]
    s_min = float(v[5]) / 1e6
    s_minn = _i(v[6])
    smin_xyz = [float(v[7 + k]) * 1000.0 for k in range(3)]

    axis_stats: dict[str, tuple[float, float, float]] = {}
    for ax in ("X", "Y", "Z"):
        v = data[f"U{ax}STAT"]
        axis_stats[ax] = (float(v[0]) * 1000.0, float(v[1]) * 1000.0, _i(v[2]))

    v = data["USUM"]
    us_max, us_min = float(v[0]) * 1000.0, float(v[1]) * 1000.0
    us_node = _i(v[2])
    us_xyz = [float(v[3 + k]) * 1000.0 for k in range(3)]
    us_comp = [float(v[6 + k]) * 1000.0 for k in range(3)]

    v = data["UMEAN"]
    means: dict[str, tuple[float, float]] = {}
    for k, ax in enumerate(("X", "Y", "Z")):
        means[ax] = (float(v[2 * k]) * 1000.0, float(v[2 * k + 1]) * 1000.0)
    count = _i(v[6])

    v = data["MIDS"]
    mid_nn = _i(v[0])
    mid_min = float(v[1]) * 1000.0
    mid_max = float(v[2]) * 1000.0
    mid_avg = float(v[3]) * 1000.0
    x_mid_used = float(v[4]) * 1000.0
    x_tol_used = float(v[5]) * 1000.0
    midspan_deflection = max(abs(mid_min), abs(mid_max)) if mid_nn > 0 else None
    deflection = midspan_deflection if midspan_deflection is not None else global_deflection

    lines = [
        f"RST summary: {os.path.abspath(rst_path)}",
    ]
    if bbox_mm is not None:
        x_min_mm, x_max_mm, y_min_mm, y_max_mm, z_min_mm, z_max_mm = bbox_mm
        lines.append(
            f"Specimen selection (bbox mm): X[{x_min_mm:g},{x_max_mm:g}] "
            f"Y[{y_min_mm:g},{y_max_mm:g}] Z[{z_min_mm:g},{z_max_mm:g}]"
        )
    lines += [
        f"Specimen nodes/elements selected: {nn} nodes, {ne} elements",
        f"Directional displacement along load axis {axis}:",
        f"  min = {u_min:.7f} mm (node {u_minn} at x={umin_xyz[0]:.3f}, y={umin_xyz[1]:.3f}, z={umin_xyz[2]:.3f} mm)",
        f"  max = {u_max:.7f} mm (node {u_maxn} at x={umax_xyz[0]:.3f}, y={umax_xyz[1]:.3f}, z={umax_xyz[2]:.3f} mm)",
        f"  global max |{axis} displacement| over all specimen nodes = {global_deflection:.7f} mm",
        f"Mid-span band along {axis} (x = {x_mid_used:.3f} mm, |x - x_mid| <= {x_tol_used:g} mm, {mid_nn} nodes):",
    ]
    if mid_nn > 0:
        lines.append(
            f"  min = {mid_min:.7f} mm, max = {mid_max:.7f} mm, mean = {mid_avg:.7f} mm"
        )
        lines.append(
            f"  => reported deflection (max |mid-span {axis} displacement|) = {deflection:.7f} mm"
        )
    else:
        lines.append(
            f"  no nodes inside the band; falling back to global max |{axis} displacement| = {deflection:.7f} mm"
        )
    lines += [
        f"Normal stress {comp}:",
        f"  max = {s_max:.4f} MPa (node {s_maxn} at x={smax_xyz[0]:.3f}, y={smax_xyz[1]:.3f}, z={smax_xyz[2]:.3f} mm)",
        f"  min = {s_min:.4f} MPa (node {s_minn} at x={smin_xyz[0]:.3f}, y={smin_xyz[1]:.3f}, z={smin_xyz[2]:.3f} mm)",
        f"Displacement statistics over {count} averaged specimen nodes (rigid-translation check):",
    ]
    for ax in ("X", "Y", "Z"):
        lo, hi, lon = axis_stats[ax]
        mean_mm, std_mm = means[ax]
        lines.append(
            f"  U{ax}: min = {lo:.7f}, max = {hi:.7f} (min node {lon}), mean = {mean_mm:.7f}, std = {std_mm:.7f} mm"
        )
    lines += [
        f"Total deformation (UMAG): max = {us_max:.7f} mm, min = {us_min:.7f} mm",
        f"  UMAG max node {us_node} at ({us_xyz[0]:.3f}, {us_xyz[1]:.3f}, {us_xyz[2]:.3f}) mm has "
        f"UX={us_comp[0]:.7f}, UY={us_comp[1]:.7f}, UZ={us_comp[2]:.7f} mm",
    ]

    findings: list[str] = []
    if mid_nn <= 0:
        findings.append(
            f"No specimen nodes fall inside the mid-span band (x = {x_mid_used:.3f} +/- {x_tol_used:g} mm); "
            f"the reported deflection uses the global max |{axis} displacement| instead. "
            "Increase midspan_tol_mm to probe the true mid-span value."
        )
    if deflection > 0 and us_max > 1.10 * deflection:
        findings.append(
            f"Total Deformation ({us_max:.6f} mm) exceeds the load-axis directional deformation "
            f"({deflection:.6f} mm) by {(us_max / deflection - 1) * 100:.1f}%: the magnitude contains an "
            "arbitrary rigid translation (Total Deformation = sqrt(UX^2+UY^2+UZ^2))."
        )
    findings += _fmt_axis_findings(deflection, axis_stats, means)
    if findings:
        lines.append("Interpretation / warnings:")
        lines += [f" ! {f}" for f in findings]
        lines.append(
            f" Use the mid-span {axis}-directional deformation ({deflection:.7f} mm) as deflection in the report; "
            "do NOT use Total Deformation."
        )
    else:
        lines.append("Interpretation: total deformation is consistent with the mid-span directional deformation.")
    return "\n".join(lines)


def fea_rst_summary(
    rst_path: Annotated[str, Field(description="Absolute path of the ANSYS result file (.rst).")],
    x_min_mm: Annotated[float, Field(description="Specimen bounding box minimum X in mm.")],
    x_max_mm: Annotated[float, Field(description="Specimen bounding box maximum X in mm.")],
    y_min_mm: Annotated[float, Field(description="Specimen bounding box minimum Y in mm.")],
    y_max_mm: Annotated[float, Field(description="Specimen bounding box maximum Y in mm.")],
    z_min_mm: Annotated[float, Field(description="Specimen bounding box minimum Z in mm.")],
    z_max_mm: Annotated[float, Field(description="Specimen bounding box maximum Z in mm.")],
    load_axis: Annotated[str, Field(description="Directional displacement axis to report as deflection: X, Y or Z (three-point bending uses Y).")] = "Y",
    stress_component: Annotated[str, Field(description="Normal/shear stress component to summarise: SX, SY, SZ, SXY, SYZ or SXZ (three-point bending uses SX).")] = "SX",
    load_step: Annotated[int | None, Field(description="Load step to read (SET,n,LAST). Omit to use the last result set (SET,LAST).")] = None,
    midspan_tol_mm: Annotated[float | None, Field(description="Half-width in mm of the mid-span band |x - x_mid| <= tol. Default: max(1% of X extent, 0.5 mm).")] = None,
    timeout: Annotated[float, Field(description="ANSYS POST1 batch timeout in seconds.")] = 300.0,
) -> str:
    """Read a .rst file with ANSYS POST1 and summarise the specimen (bounding box selection).

    The reported deflection is the maximum |directional displacement| inside
    the mid-span X band (not the global maximum), mirroring the report probe.
    Rigid-translation statistics (min/max/mean/std) are computed for all three
    displacement components, the stress component is selectable and a specific
    load step can be read. An empty node selection is reported explicitly
    instead of dividing by zero.
    """
    axis = load_axis.upper().strip()
    if axis not in _AXIS_ITEMS:
        raise ValueError("load_axis must be one of X, Y, Z")
    comp = stress_component.upper().strip()
    if comp not in _STRESS_ITEMS:
        raise ValueError("stress_component must be one of " + ", ".join(_STRESS_ITEMS))
    if load_step is not None and int(load_step) < 1:
        raise ValueError("load_step must be a positive integer")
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
            fh.write(_build_post_inp(
                x_min_mm, x_max_mm, y_min_mm, y_max_mm, z_min_mm, z_max_mm,
                axis, comp, load_step, midspan_tol_mm,
            ))
        env = os.environ.copy()
        env.setdefault("ANSYSLMD_LICENSE_FILE", LICENSE_FILE)
        proc = subprocess.Popen(
            [SOLVER, "-b", "-i", inp_path, "-o", out_path, "-dir", work],
            cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        try:
            proc.communicate(timeout=float(timeout))
        except subprocess.TimeoutExpired:
            kill_process_tree(proc.pid)
            proc.communicate()
            raise RuntimeError(f"ANSYS POST1 batch exceeded timeout of {timeout} s")
        res_path = os.path.join(work, "res.txt")
        if not os.path.isfile(res_path) or os.path.getsize(res_path) == 0:
            tail = ""
            if os.path.isfile(out_path):
                text = open(out_path, "r", encoding="utf-8", errors="replace").read()
                errs = [line for line in text.splitlines() if "ERROR" in line.upper() or "***" in line]
                tail = "\n".join(errs[-8:]) or text[-800:]
            raise RuntimeError(f"POST1 produced no result summary (rc={proc.returncode}). Output tail: {tail}")
        data = _parse_res(res_path)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    bbox = (x_min_mm, x_max_mm, y_min_mm, y_max_mm, z_min_mm, z_max_mm)
    return _summarise_records(data, rst_path, axis, bbox, comp)
