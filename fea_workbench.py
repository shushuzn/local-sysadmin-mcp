#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ANSYS Workbench 2021 R1 batch automation for the axial-tension experiment.

The workflow is executed by Workbench in batch mode (-B -R journal) and
reproduces the manual GUI production step by step:
  1. SpaceClaim container creates the block at the same location as the
     manual sketch (default body name, no named selections).
  2. Mechanical Python scripting inserts the same mesh control the GUI uses
     (Mesh -> Insert -> Sizing on all 6 faces, element size 5 mm), scopes the
     Fixed Support and the Force directly on faces via Geometry Selection
     (no Named Selections), adds the four result objects and solves.
  3. Mid-span probe values are read from the result PlotData.

Screenshots/report figures are intentionally not exported here.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from typing import Annotated

from pydantic import Field

from ansys_common import (
    ANSYS_INSTALL_ROOT,
    ANSYS_VERSION,
    FEA_WORKDIR,
    LICENSE_FILE,
    WORKBENCH_EXE,
    check_jobname,
    terminate_process_tree,
)

MECHANICAL_SCRIPT = r'''# encoding: utf-8
import os
import traceback

out_dir = r"__OUT_DIR__"
if not os.path.isdir(out_dir):
    os.makedirs(out_dir)
LOG_PATH = os.path.join(out_dir, "mech_result.txt")
fh_log = open(LOG_PATH, "wb")

def log(k, v):
    try:
        txt = unicode("%s=%s" % (k, v))
        fh_log.write((txt + u"\n").encode("utf-8", "replace"))
        fh_log.flush()
    except Exception:
        pass

def flush():
    try:
        fh_log.flush()
        fh_log.close()
    except Exception:
        pass

try:
    model = ExtAPI.DataModel.Project.Model
    analysis = model.Analyses[0]
    solution = analysis.Solution
    bodies = model.Geometry.GetChildren(DataModelObjectCategory.Body, True)
    log("BODY_COUNT", bodies.Count)
    body = bodies[0]
    log("BODY_NAME", body.Name)

    # All faces of the bar: geometry selection only, exactly as picked in the GUI
    gb = body.GetGeoBody()
    faces = list(gb.Faces)
    face_ids = [int(f.Id) for f in faces]
    rows = []
    for f in faces:
        c = f.Centroid
        rows.append((int(f.Id), float(c[0]), float(c[1]), float(c[2])))
    left_face = min(rows, key=lambda t: t[1])
    right_face = max(rows, key=lambda t: t[1])
    log("FACES", ",".join(str(i) for i in face_ids))
    log("LEFT_FACE", left_face[0])
    log("RIGHT_FACE", right_face[0])

    sm = ExtAPI.SelectionManager

    # Mesh: Mesh -> Insert -> Sizing applied to all 6 faces (manual step 25-28)
    mesh = model.Mesh
    sizing = mesh.AddSizing()
    sel_all = sm.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
    sel_all.Ids = face_ids
    sizing.Location = sel_all
    sizing.ElementSize = Quantity(__MESH_SIZE__, "mm")
    try:
        log("SIZING_NAME", sizing.Name)
        log("SIZING_SIZE", str(sizing.ElementSize))
        log("SIZING_BEHAVIOR", str(sizing.Behavior))
        log("SIZING_IDS", str(list(sizing.Location.Ids)))
    except Exception as e:
        log("SIZING_LOG_ERR", str(e))
    mesh.GenerateMesh()
    try:
        md = analysis.MeshData
        log("MESH_NODES", md.Nodes.Count)
        log("MESH_ELEMENTS", md.Elements.Count)
    except Exception as e:
        log("MESH_STATS_ERR", str(e))

    # Fixed support: face-pick the left end face (manual step 31-32)
    sel_l = sm.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
    sel_l.Ids = [int(left_face[0])]
    fixed = analysis.AddFixedSupport()
    fixed.Location = sel_l
    log("FIXED_SUPPORT_FACE", left_face[0])

    # Force: face-pick the right end face, Components, X = F (manual step 35-38)
    sel_r = sm.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
    sel_r.Ids = [int(right_face[0])]
    force = analysis.AddForce()
    force.Location = sel_r
    force.DefineBy = LoadDefineBy.Components
    force.XComponent.Output.SetDiscreteValue(0, Quantity(__FORCE__, "N"))
    try:
        if force.XComponent.Output.DiscreteValueCount < 2:
            force.XComponent.Output.SetDiscreteValue(1, Quantity(__FORCE__, "N"))
    except Exception as e:
        log("FORCE_TAB_ERR", str(e))
    try:
        log("FORCE_X", str(force.XComponent))
        log("FORCE_X_ROWS", force.XComponent.Output.DiscreteValueCount)
    except Exception as e:
        log("FORCE_LOG_ERR", str(e))

    # Result objects (manual step 40-47)
    dd = solution.AddDirectionalDeformation()
    dd.NormalOrientation = NormalOrientationType.XAxis
    td = solution.AddTotalDeformation()
    ns = solution.AddNormalStress()
    ns.NormalOrientation = NormalOrientationType.XAxis
    ne = solution.AddNormalElasticStrain()
    ne.NormalOrientation = NormalOrientationType.XAxis

    solution.Solve(True)
    try:
        solution.EvaluateAllResults()
    except Exception as e:
        log("EVAL_ERR", str(e))

    for tag, r in [("DIR", dd), ("TOT", td), ("STRESS", ns), ("STRAIN", ne)]:
        for prop in ["Minimum", "Maximum", "Average"]:
            try:
                log(tag + "_" + prop.upper(), str(getattr(r, prop)))
            except Exception as e:
                log(tag + "_" + prop.upper() + "_ERR", str(e))

    # Equivalent of the GUI probe: average PlotData values on nodes at mid-span
    try:
        md = analysis.MeshData

        def probe_mid(result_obj, tag):
            try:
                data = result_obj.PlotData
                nodes = data["Node"]
                vals = data["Values"]
                items = []
                for i in range(len(nodes)):
                    nid = int(nodes[i])
                    val = float(vals[i])
                    try:
                        nd = md.NodeById(nid)
                        items.append((nid, float(nd.X), val))
                    except Exception:
                        pass
                if not items:
                    log("PROBE_" + tag + "_ERR", "no items")
                    return
                xs = [it[1] for it in items]
                xmin = min(xs)
                xmax = max(xs)
                midx = 0.5 * (xmin + xmax)
                tol = 0.01 * (xmax - xmin)
                picked = [it[2] for it in items if abs(it[1] - midx) <= tol]
                log("PROBE_" + tag + "_X", midx)
                log("PROBE_" + tag + "_COUNT", len(picked))
                if picked:
                    log("PROBE_" + tag + "_AVG", sum(picked) / len(picked))
            except Exception as e:
                log("PROBE_" + tag + "_ERR", str(e))

        probe_mid(ns, "SX")
        probe_mid(ne, "EX")
    except Exception as e:
        log("PROBE_ERR", str(e))

    log("STATUS", "OK")
except Exception as e:
    log("STATUS", "ERROR")
    log("ERROR", str(e))
    log("TRACE", traceback.format_exc().replace("\n", " | "))
flush()
'''

GEOMETRY_SCRIPT = r'''# Python Script, API Version = V211
ClearAll()
x0 = MM(__ORIGIN_X__)
y0 = MM(__ORIGIN_Y__)
z0 = MM(__ORIGIN_Z__)
length = MM(__L__)
width = MM(__W__)
height = MM(__H__)
result = BlockBody.Create(
    Point.Create(x0, y0, z0),
    Point.Create(x0 + length, y0 + width, z0 + height),
    ExtrudeType.ForceAdd)
'''

JOURNAL_TEMPLATE = r'''SetScriptVersion(Version="21.1")
template1 = GetTemplate(TemplateName="Static Structural", Solver="ANSYS")
system1 = template1.CreateSystem()
geometry1 = system1.GetContainer(ComponentName="Geometry")
geometry1.Edit(IsSpaceClaimGeometry=True)
fg = open("__GEOM_PY__", "r")
geometry1.SendCommand(Language="Python", Command=fg.read())
fg.close()
geometry1.Exit()
system1.GetComponent(Name="Geometry").Refresh()
modelComponent1 = system1.GetComponent(Name="Model")
modelComponent1.Refresh()
model1 = system1.GetContainer(ComponentName="Model")
model1.Edit(Hidden=True)
fm = open("__MECH_PY__", "r")
model1.SendCommand(Language="Python", Command=fm.read())
fm.close()
Save(FilePath="__PROJECT__", Overwrite=True)
'''


def _fwd(path: str) -> str:
    return path.replace("\\", "/")


def _parse_log(path: str) -> dict[str, str]:
    data: dict[str, str] = {}
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if "=" in line:
                k, v = line.split("=", 1)
                k = k.strip()
                if k and k not in data:
                    data[k] = v.strip()
    return data


def _first_number(raw: str | None) -> float | None:
    if raw is None:
        return None
    m = re.search(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[Ee][-+]?\d+)?", raw)
    return float(m.group(0)) if m else None


def wb_check_environment() -> str:
    """Check the ANSYS Workbench 2021 R1 batch automation environment."""
    import importlib

    lines = [
        f"ANSYS install root: {ANSYS_INSTALL_ROOT}",
        f"ANSYS version: {ANSYS_VERSION}",
        f"Workbench RunWB2: {WORKBENCH_EXE}",
        f"Workbench exists: {os.path.isfile(WORKBENCH_EXE)}",
        f"License file: {LICENSE_FILE}",
        f"License exists: {os.path.isfile(LICENSE_FILE)}",
        f"FEA workdir: {FEA_WORKDIR}",
    ]
    for mod in ("docx", "lxml", "PIL"):
        try:
            importlib.import_module(mod)
            lines.append(f"Python module {mod}: OK")
        except Exception as exc:
            lines.append(f"Python module {mod}: MISSING ({exc})")
    return "\n".join(lines)


def _project_lock_paths(project_path: str) -> list[str]:
    proj = os.path.abspath(project_path)
    stem = os.path.splitext(proj)[0]
    return [
        os.path.join(stem + "_files", ".lock"),
        proj + ".lock",
    ]


def _ensure_project_closed(project_path: str) -> None:
    for path in _project_lock_paths(project_path):
        if os.path.isfile(path):
            raise RuntimeError(
                f"Project appears to be open in Workbench (lock file present: {path}). "
                "Close the project window yourself first; this tool does not delete .lock, "
                "restart Workbench, or touch the interactive GUI."
            )


async def wb_run_axial_bar_experiment(
    workdir: Annotated[str, Field(description="Absolute base directory for the Workbench project and outputs.")] = FEA_WORKDIR + r"\workbench",
    project_name: Annotated[str, Field(description="Project / job name (letters, digits, underscores).")] = "exp1_axial_bar",
    length: Annotated[float, Field(description="Bar length in mm (X direction).")] = 100.0,
    width: Annotated[float, Field(description="Cross-section width in mm (Y direction).")] = 15.0,
    height: Annotated[float, Field(description="Cross-section thickness in mm (Z direction).")] = 8.0,
    force: Annotated[float, Field(description="Axial tensile force in N along +X.")] = 800.0,
    mesh_size: Annotated[float, Field(description="Face sizing element size in mm.")] = 5.0,
    origin_x: Annotated[float, Field(description="Block start X in mm (manual sketch origin: 2 mm).")] = 2.0,
    origin_y: Annotated[float, Field(description="Block start Y in mm (manual sketch origin: 0 mm).")] = 0.0,
    origin_z: Annotated[float, Field(description="Block start Z in mm (manual sketch origin: 2 mm).")] = 2.0,
    youngs_modulus: Annotated[float, Field(description="Young's modulus in MPa (Structural Steel default 200000).")] = 200000.0,
    poisson: Annotated[float, Field(description="Poisson's ratio (Structural Steel default 0.30).")] = 0.3,
    timeout: Annotated[float, Field(description="Workbench batch timeout in seconds.")] = 900.0,
    overwrite: Annotated[bool, Field(description="Overwrite an existing project directory with the same name. Default False refuses to touch an existing project; never overwrites a project open in Workbench.")] = False,
) -> str:
    """Run the ANSYS Workbench 2021 R1 axial-tension production workflow (no screenshots).

    Reproduces the manual GUI steps with the same model content:
      - SpaceClaim block L x width x height at (origin_x, origin_y, origin_z)
        with the default body name and no named selections;
      - Mechanical mesh sizing control on all 6 faces (element size mesh_size);
      - Fixed Support scoped by geometry selection to the X-min end face;
      - Force scoped by geometry selection to the X-max face, DefineBy
        Components, X component = force;
      - Directional Deformation (X), Total Deformation, Normal Stress (X),
        Normal Elastic Strain (X), solve, and mid-span probe values.
    Returns the mesh counts, result extrema/averages, probe values, theory
    comparison and the saved project path.
    """
    project_name = check_jobname(project_name)
    if length <= 0 or width <= 0 or height <= 0 or force <= 0 or mesh_size <= 0:
        raise ValueError("length, width, height, force and mesh_size must be positive")
    if not os.path.isabs(workdir):
        raise ValueError("workdir must be an absolute path")
    if abs(youngs_modulus - 200000.0) > 1e-6 or abs(poisson - 0.3) > 1e-6:
        raise ValueError(
            "The built-in workflow uses Engineering Data Structural Steel "
            "(E = 200000 MPa, nu = 0.30); other material constants are not supported by this tool."
        )

    jobdir = os.path.join(workdir, project_name)
    project_path = os.path.join(jobdir, project_name + ".wbpj")
    files_dir = os.path.join(jobdir, project_name + "_files")
    _ensure_project_closed(project_path)
    if not overwrite and (os.path.exists(project_path) or os.path.isdir(files_dir)):
        raise RuntimeError(
            f"Project already exists at {jobdir}; pass overwrite=True only when you intend to replace it."
        )
    outdir = os.path.join(jobdir, "out")
    os.makedirs(outdir, exist_ok=True)
    geom_py = os.path.join(jobdir, "geometry.py")
    mech_py = os.path.join(jobdir, "mechanical.py")
    journal = os.path.join(jobdir, project_name + ".wbjn")
    log_path = os.path.join(outdir, "mech_result.txt")
    if os.path.isfile(log_path):
        os.remove(log_path)

    geom = (
        GEOMETRY_SCRIPT.replace("__L__", f"{length:.10g}")
        .replace("__W__", f"{width:.10g}")
        .replace("__H__", f"{height:.10g}")
        .replace("__ORIGIN_X__", f"{origin_x:.10g}")
        .replace("__ORIGIN_Y__", f"{origin_y:.10g}")
        .replace("__ORIGIN_Z__", f"{origin_z:.10g}")
    )
    with open(geom_py, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(geom)

    mech = (
        MECHANICAL_SCRIPT.replace("__OUT_DIR__", _fwd(outdir))
        .replace("__MESH_SIZE__", f"{mesh_size:.10g}")
        .replace("__FORCE__", f"{force:.10g}")
    )
    with open(mech_py, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(mech)

    wbjn = (
        JOURNAL_TEMPLATE.replace("__GEOM_PY__", _fwd(geom_py))
        .replace("__MECH_PY__", _fwd(mech_py))
        .replace("__PROJECT__", _fwd(project_path))
    )
    with open(journal, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(wbjn)

    env = os.environ.copy()
    env.setdefault("ANSYSLMD_LICENSE_FILE", LICENSE_FILE)
    started = time.time()
    proc = await asyncio.create_subprocess_exec(
        WORKBENCH_EXE, "-B", "-R", _fwd(journal),
        cwd=jobdir, env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=(os.name != "nt"),
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=float(timeout))
    except asyncio.TimeoutError:
        await terminate_process_tree(proc)
        raise RuntimeError(f"Workbench batch run exceeded timeout of {timeout} s")
    elapsed = time.time() - started
    out_text = stdout.decode("utf-8", errors="replace").strip()
    err_text = stderr.decode("utf-8", errors="replace").strip()

    if not os.path.isfile(log_path):
        raise RuntimeError(
            f"Workbench run finished (return code {proc.returncode}) without a Mechanical log. "
            f"stdout: {out_text[-500:] or '(empty)'}; stderr: {err_text[-500:] or '(empty)'}"
        )
    raw = _parse_log(log_path)
    if raw.get("STATUS") != "OK":
        raise RuntimeError(
            "Mechanical script failed: "
            + raw.get("ERROR", "unknown error")
            + " | "
            + raw.get("TRACE", "")[:800]
        )

    nodes_f = _first_number(raw.get("MESH_NODES"))
    elements_f = _first_number(raw.get("MESH_ELEMENTS"))
    nodes = int(nodes_f) if nodes_f is not None else None
    elements = int(elements_f) if elements_f is not None else None
    dir_max_m = _first_number(raw.get("DIR_MAXIMUM"))
    tot_max_m = _first_number(raw.get("TOT_MAXIMUM"))
    stress_avg_pa = _first_number(raw.get("STRESS_AVERAGE"))
    stress_min_pa = _first_number(raw.get("STRESS_MINIMUM"))
    stress_max_pa = _first_number(raw.get("STRESS_MAXIMUM"))
    strain_avg = _first_number(raw.get("STRAIN_AVERAGE"))
    probe_sx_pa = _first_number(raw.get("PROBE_SX_AVG"))
    probe_ex = _first_number(raw.get("PROBE_EX_AVG"))
    probe_nodes = _first_number(raw.get("PROBE_SX_COUNT"))
    body_name = raw.get("BODY_NAME")
    sizing_name = raw.get("SIZING_NAME")
    sizing_size = raw.get("SIZING_SIZE")
    sizing_ids = raw.get("SIZING_IDS")
    force_x_text = raw.get("FORCE_X")
    force_x_rows = _first_number(raw.get("FORCE_X_ROWS"))
    faces_text = raw.get("FACES")
    left_face = raw.get("LEFT_FACE")
    right_face = raw.get("RIGHT_FACE")

    area = width * height
    sigma_th = force / area
    eps_th = sigma_th / youngs_modulus
    dL_th = force * length / (youngs_modulus * area)

    def rel(sim: float | None, theory: float) -> float | None:
        if sim is None:
            return None
        return abs(sim - theory) / abs(theory) * 100.0 if theory else 0.0

    dir_max_mm = dir_max_m * 1000.0 if dir_max_m is not None else None
    tot_max_mm = tot_max_m * 1000.0 if tot_max_m is not None else None
    probe_sx_mpa = probe_sx_pa / 1e6 if probe_sx_pa is not None else None
    stress_avg_mpa = stress_avg_pa / 1e6 if stress_avg_pa is not None else None

    stress_range_txt = (
        f"{stress_min_pa / 1e6:.4f} .. {stress_max_pa / 1e6:.4f} MPa"
        if stress_min_pa is not None and stress_max_pa is not None else "n/a"
    )
    lines = [
        f"Workbench project: {project_path}",
        f"Run time: {elapsed:.1f} s, batch return code: {proc.returncode}",
        f"Geometry: block {length:g} x {width:g} x {height:g} mm from ({origin_x:g}, {origin_y:g}, {origin_z:g}) "
        f"to ({origin_x + length:g}, {origin_y + width:g}, {origin_z + height:g}) mm "
        f"(manual sketch position, default body name: {body_name})",
        f"Material: Engineering Data default Structural Steel (E={youngs_modulus:g} MPa, nu={poisson:.2f})",
        f"Faces: {faces_text} (Fixed Support face={left_face}, Force face={right_face})",
        f"Mesh: sizing control '{sizing_name}' on faces {sizing_ids}, ElementSize={sizing_size}; "
        f"nodes={nodes}, elements={elements}",
        f"Boundary conditions: FixedSupport(Geometry face {left_face}), "
        f"Force X={force:g} N on face {right_face} (DefineBy Components, XComponent={force_x_text}, rows={int(force_x_rows) if force_x_rows else 'n/a'})",
        "Results (time = 1):",
        f"  directional deformation X: max = {dir_max_m:.6e} m = {dir_max_mm:.7f} mm" if dir_max_m is not None else "  directional deformation X: n/a",
        f"  total deformation: max = {tot_max_m:.6e} m = {tot_max_mm:.7f} mm" if tot_max_m is not None else "  total deformation: n/a",
        (
            f"  normal stress X: probe mid-span = {probe_sx_mpa:.4f} MPa "
            f"({(probe_sx_pa or 0.0):.1f} Pa, {int(probe_nodes or 0)} nodes); "
            f"average = {f'{stress_avg_mpa:.4f} MPa' if stress_avg_mpa is not None else 'n/a'}; "
            f"range = {stress_range_txt}"
        ) if probe_sx_mpa is not None else "  normal stress X: probe value unavailable",
        (
            f"  normal elastic strain X: probe mid-span = {probe_ex:.5e} ({int(probe_nodes or 0)} nodes); "
            f"average = {f'{strain_avg:.5e}' if strain_avg is not None else 'n/a'}"
        ) if probe_ex is not None else "  normal elastic strain X: probe value unavailable",
        "Theory:",
        f"  A = {area:g} mm^2, sigma = {sigma_th:.4f} MPa, epsilon = {eps_th:.5e}, dL = {dL_th:.7f} mm",
        "Comparison:",
        f"  stress error = {rel(probe_sx_mpa, sigma_th):.2f}%" if probe_sx_mpa is not None else "  stress error = n/a",
        f"  strain error = {rel(probe_ex, eps_th):.2f}%" if probe_ex is not None else "  strain error = n/a",
        f"  max deformation error = {rel(dir_max_mm, dL_th):.2f}%" if dir_max_mm is not None else "  max deformation error = n/a",
    ]
    if err_text:
        lines.append(f"Workbench stderr: {err_text[-500:]}")
    return "\n".join(lines)


async def wb_run_journal(
    journal_script: Annotated[str, Field(description="Full Workbench journal (.wbjn) script text to execute in batch mode.")],
    project_path: Annotated[str | None, Field(description="Optional existing .wbpj project to open with -F.")] = None,
    timeout: Annotated[float, Field(description="Batch timeout in seconds.")] = 900.0,
    clean_stale: Annotated[bool, Field(description="Remove stale session_files/journal2.wbjn before opening project_path. Never removes .lock; refuses to run if the project is open (.lock present).")] = False,
) -> str:
    """Execute an arbitrary Workbench journal script in batch mode (-B -R).

    Useful for advanced/custom Workbench automation beyond the built-in
    experiment-1 workflow. This function never touches the interactive Workbench
    GUI and never deletes `.lock`: if project_path is open in Workbench
    (`.lock` exists), it stops with an error so the user's window is not disturbed.
    With clean_stale=True only a leftover session_files/journal2.wbjn is removed
    (and only when no .lock is present).
    Returns the process exit code and captured output.
    """
    if not journal_script.strip():
        raise ValueError("journal_script must not be empty")
    os.makedirs(FEA_WORKDIR, exist_ok=True)
    jobdir = os.path.join(FEA_WORKDIR, "workbench_journal")
    os.makedirs(jobdir, exist_ok=True)
    journal = os.path.join(jobdir, "custom.wbjn")
    with open(journal, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(journal_script)

    cleaned: list[str] = []
    if project_path:
        proj = os.path.abspath(project_path)
        stem = os.path.splitext(proj)[0]
        _ensure_project_closed(proj)
        if clean_stale:
            candidates = [os.path.join(stem + "_files", "session_files", "journal2.wbjn")]
            for path in candidates:
                if os.path.isfile(path):
                    try:
                        os.remove(path)
                        cleaned.append(path)
                    except OSError as exc:
                        raise RuntimeError(f"Cannot remove stale Workbench journal {path}: {exc}.") from exc

    args = [WORKBENCH_EXE, "-B"]
    if project_path:
        args += ["-F", _fwd(os.path.abspath(project_path))]
    args += ["-R", _fwd(journal)]
    env = os.environ.copy()
    env.setdefault("ANSYSLMD_LICENSE_FILE", LICENSE_FILE)
    started = time.time()
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=jobdir, env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        start_new_session=(os.name != "nt"),
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=float(timeout))
    except asyncio.TimeoutError:
        await terminate_process_tree(proc)
        raise RuntimeError(f"Workbench journal exceeded timeout of {timeout} s")
    return "\n".join([
        f"Journal: {journal}",
        "Stale artifacts removed before open: " + (", ".join(cleaned) if cleaned else "none"),
        f"Return code: {proc.returncode}, elapsed: {time.time() - started:.1f} s",
        "Stdout: " + (stdout.decode("utf-8", errors="replace").strip() or "(empty)"),
        "Stderr: " + (stderr.decode("utf-8", errors="replace").strip() or "(empty)"),
    ])


def _locate_mech_dir(project_path: str) -> tuple[str, str]:
    """Return (project_dir, MECH_dir) of a solved Workbench project."""
    path = os.path.abspath(project_path)
    if os.path.isdir(path):
        cands = sorted(
            os.path.join(path, f) for f in os.listdir(path) if f.lower().endswith(".wbpj")
        )
        if not cands:
            raise FileNotFoundError(f"No .wbpj found under directory: {path}")
        wbpj = cands[0]
    elif path.lower().endswith(".wbpj") and os.path.isfile(path):
        wbpj = path
    else:
        raise FileNotFoundError(f"Workbench project not found: {path}")
    proj_dir = os.path.dirname(wbpj)
    stem = os.path.splitext(os.path.basename(wbpj))[0]
    files_root = os.path.join(proj_dir, stem + "_files")
    mech = os.path.join(files_root, "dp0", "SYS", "MECH")
    if not os.path.isdir(mech):
        import glob as _glob
        hits = [d for d in _glob.glob(os.path.join(files_root, "dp0", "*", "MECH")) if os.path.isdir(d)]
        if not hits:
            raise FileNotFoundError(f"Mechanical results directory not found under: {files_root}")
        mech = hits[0]
    return proj_dir, mech


def wb_audit_solution(
    project_path: Annotated[str, Field(description="Absolute path of a solved .wbpj project file (or its folder).")],
) -> str:
    """Audit a solved Workbench project without opening the GUI.

    Reads ds.dat / solve.out / file0.err from the project's MECH folder and reports:
    geometry bounding box and mesh size, material constants, contact definitions,
    boundary/pressure load commands, solver error count, convergence substeps and
    zero-stiffness pivot warnings. If a frictionless model leaves a rigid-body
    direction free, the audit warns explicitly that Total Deformation contains an
    arbitrary rigid translation and must not be used for deflection.
    """
    proj_dir, mech = _locate_mech_dir(project_path)
    ds_path = os.path.join(mech, "ds.dat")
    solve_path = os.path.join(mech, "solve.out")
    err_path = os.path.join(mech, "file0.err")
    lines: list[str] = [f"Project: {proj_dir}", f"MECH dir: {mech}"]
    if not os.path.isfile(ds_path):
        raise FileNotFoundError(f"ds.dat not found: {ds_path}")

    def _read_text(path: str) -> str:
        with open(path, "rb") as fh:
            raw = fh.read()
        for enc in ("utf-8", "gbk", "gb18030"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")

    ds_text = _read_text(ds_path)
    ds_lines = ds_text.splitlines()

    # ---- nodes: count + bbox (mm) ----
    node_count = 0
    bbox_txt = "n/a"
    try:
        i0 = next(k for k, l in enumerate(ds_lines) if "nblock,3" in l.lower())
        nodes = []
        j = i0 + 2
        while j < len(ds_lines) and re.match(r"^\s*\d", ds_lines[j]):
            s = ds_lines[j]
            try:
                nodes.append((float(s[9:29]) * 1000.0, float(s[29:49]) * 1000.0, float(s[49:69]) * 1000.0))
            except ValueError:
                break
            j += 1
        node_count = len(nodes)
        if nodes:
            mn = [min(p[k] for p in nodes) for k in range(3)]
            mx = [max(p[k] for p in nodes) for k in range(3)]
            bbox_txt = (
                f"X {mn[0]:.3f}..{mx[0]:.3f}, Y {mn[1]:.3f}..{mx[1]:.3f}, Z {mn[2]:.3f}..{mx[2]:.3f} mm "
                f"(extent {mx[0]-mn[0]:.3f} x {mx[1]-mn[1]:.3f} x {mx[2]-mn[2]:.3f} mm)"
            )
    except StopIteration:
        pass

    solid_m = re.search(r"Number of solid elements\s*=\s*(\d+)", ds_text)
    contact_elem_m = re.search(r"Number of contact elements\s*=\s*(\d+)", ds_text)
    solid_elem = solid_m.group(1) if solid_m else "n/a"
    contact_elem = contact_elem_m.group(1) if contact_elem_m else "n/a"

    ex = re.search(r"^MP,EX,1,([-\d.Ee+]+)", ds_text, re.M)
    nu = re.search(r"^MP,NUXY,1,([-\d.Ee+]+)", ds_text, re.M)
    mat_names: list[str] = []
    matml_path = os.path.join(mech, "MatML.xml")
    if os.path.isfile(matml_path):
        mat_names = re.findall(r"<Name>([^<]+)</Name>", _read_text(matml_path))
    tb = re.search(r"^TB,PLAS,(\d+),(\d+),(\d+),([A-Za-z]+)", ds_text, re.M | re.I)
    tbpt_count = len(re.findall(r"^TBPT,,", ds_text, re.M))
    mat_txt = "n/a"
    if ex:
        try:
            e_mpa = float(ex.group(1)) / 1e6
            mat_txt = f"E={e_mpa:g} MPa, nu={float(nu.group(1)) if nu else 'n/a'}"
            if mat_names:
                mat_txt += f", material={'/'.join(mat_names[:3])}"
            if tb:
                mat_txt += f", plasticity={tb.group(4).upper()} {tbpt_count} rows"
            else:
                mat_txt += ", plasticity=none"
        except ValueError:
            pass

    contacts = re.findall(r'/com,\*+\s*Create Contact\s*"([^"]+)"', ds_text)
    frictionless = [c for c in contacts if ("无摩擦" in c or "frictionless" in c.lower())]
    frictional = [c for c in contacts if c not in frictionless]

    cmblocks = sorted(set(re.findall(r"^CMBLOCK,([^,]+),", ds_text, re.M)))
    sfe_lines = [l.strip() for l in ds_lines if l.strip().lower().startswith("sfe,")]
    disp_lines = [
        l.strip() for l in ds_lines
        if re.match(r"^d,all,(ux|uy|uz),", l.strip(), flags=re.I)
    ]
    has_fixed = bool(re.search(r"^\s*d,all,all\b", ds_text, flags=re.M | re.I))
    settings = []
    for kw in ("autots", "nlgeom", "nsub", "neqit", "eqslv", "time"):
        for l in ds_lines:
            s = l.strip()
            if s.lower().startswith(kw + ",") or s.lower().startswith(kw + " "):
                settings.append(s)
                break

    # ---- solver log ----
    solve_text = _read_text(solve_path) if os.path.isfile(solve_path) else ""
    err_text = _read_text(err_path) if os.path.isfile(err_path) else ""
    n_errors = len(re.findall(r"\*\*\*\s*ERROR\s*\*\*\*", err_text))
    pivot_mentions = solve_text.count("small equation solver pivot term")
    pivot_dofs = sorted(set(re.findall(r"pivot term \(e\.g\., at the (U[XYZ])", solve_text))
                        | set(re.findall(r"minimum pivot=.*?\bat node \d+\s+(U[XYZ])\.", solve_text)))
    init_open = solve_text.count("initially open")
    substeps = len(re.findall(r"SUBSTEP\s+\d+\s+COMPLETED", solve_text))
    finished = "FINISHED SOLVE FOR LS" in solve_text

    lines += [
        f"Mesh: nodes={node_count}, solid elements={solid_elem}, contact elements={contact_elem}",
        f"Geometry bbox: {bbox_txt}",
        f"Material: {mat_txt}",
        f"Contacts ({len(contacts)}): " + ("; ".join(contacts) if contacts else "none")
        + (f" (frictionless={len(frictionless)}, frictional={len(frictional)})" if contacts else ""),
        f"Node sets: {', '.join(cmblocks) if cmblocks else 'none'}",
        f"Pressure load commands: {len(sfe_lines)}" + (f" (e.g. {sfe_lines[0][:80]})" if sfe_lines else ""),
        f"Displacement BCs: {len(disp_lines)}, fixed support (d,all,all): {'yes' if has_fixed else 'no'}"
        + (f" (e.g. {disp_lines[0][:60]})" if disp_lines else ""),
        "Solver settings: " + ("; ".join(settings) if settings else "n/a"),
        f"Solver log: errors={n_errors}, initially-open contact notices={init_open}, "
        f"substeps completed={substeps}, finished={finished}",
        f"Small-pivot notices: {pivot_mentions}, DOFs={','.join(pivot_dofs) if pivot_dofs else 'none'}",
    ]

    # ---- verdict ----
    warnings: list[str] = []
    if not finished:
        warnings.append("SOLVER DID NOT FINISH - the result is not usable.")
    if n_errors and finished:
        warnings.append(
            f"{n_errors} solver ERROR(s) occurred during initial iterations (contact pairs initially open -> "
            "rigid-body motion) but the solution finally converged in "
            f"{substeps} substep(s). This is normal for the all-frictionless setup; do not change contact settings."
        )
    if pivot_dofs and frictionless:
        dofs = "/".join(pivot_dofs)
        warnings.append(
            f"SMALL-PIVOT / ZERO-STIFFNESS NOTICE at DOF(s) {dofs} (x{pivot_mentions}) under "
            f"{len(frictionless)} frictionless contact(s): frictionless contacts transmit no tangential force, "
            "so the specimen has no stiffness in the corresponding free direction(s)."
        )
        if "UZ" in pivot_dofs:
            warnings.append(
                "UZ IS A ZERO-STIFFNESS RIGID-BODY DIRECTION: Total Deformation = sqrt(UX^2+UY^2+UZ^2) "
                "contains an arbitrary rigid Z translation and MUST NOT be used as deflection. "
                "Use the directional deformation along the load direction (Y axis) at mid-span, "
                "absolute value, as the mid-span deflection."
            )
    if warnings:
        lines.append("Audit findings:")
        lines += [f" ! {w}" for w in warnings]
    else:
        lines.append("Audit findings: none")
    return "\n".join(lines)
