#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ANSYS Workbench 2021 R1 headless automation for the axial-tension experiment.

The workflow is executed by Workbench in batch mode (-B -R journal):
  1. SpaceClaim geometry container creates a rectangular block with two named
     groups (FixedFace at X = 0 and LoadFace at X = L).
  2. Mechanical Python scripting generates the mesh, applies the fixed support
     and the axial force, inserts the four result objects, solves, extracts
     probe values at mid-span and exports white-background contour images.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from typing import Annotated

from pydantic import Field

from ansys_common import FEA_WORKDIR, LICENSE_FILE, WORKBENCH_EXE, check_jobname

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
    log("MATERIAL", "default Engineering Data material (Structural Steel)")

    # Mesh with global element size
    mesh = model.Mesh
    mesh.ElementSize = Quantity(__MESH_SIZE__, "mm")
    mesh.GenerateMesh()
    try:
        md = analysis.MeshData
        log("MESH_NODES", md.Nodes.Count)
        log("MESH_ELEMENTS", md.Elements.Count)
    except Exception as e:
        log("MESH_STATS_ERR", str(e))

    # Boundary conditions from named selections created in SpaceClaim
    fixed = analysis.AddFixedSupport()
    fixed.Location = ExtAPI.DataModel.GetObjectsByName("FixedFace")[0]
    force = analysis.AddForce()
    force.Location = ExtAPI.DataModel.GetObjectsByName("LoadFace")[0]
    force.DefineBy = LoadDefineBy.Components
    force.XComponent.Output.SetDiscreteValue(0, Quantity(__FORCE__, "N"))
    log("FIXED_SUPPORT", "FixedFace")
    log("FORCE_X_N", __FORCE__)

    # Result objects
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

    # Export images (white background, high resolution)
    try:
        settings = Ansys.Mechanical.Graphics.GraphicsImageExportSettings()
        settings.Resolution = GraphicsResolutionType.HighResolution
        settings.Width = 1200
        settings.Height = 720
        settings.Background = GraphicsBackgroundType.White
        settings.CurrentGraphicsDisplay = False
    except Exception as e:
        log("IMG_SETTINGS_ERR", str(e))
        settings = None

    # Geometry view
    try:
        try:
            Tree.Activate(model.Geometry)
        except Exception:
            Tree.Activate(bodies[0])
        try:
            ExtAPI.Graphics.Camera.SetFit()
        except Exception:
            pass
        path = os.path.join(out_dir, "fig_geom.png")
        if settings is not None:
            ExtAPI.Graphics.ExportImage(path, GraphicsImageExportFormat.PNG, settings)
        else:
            ExtAPI.Graphics.ExportImage(path)
        log("IMG_FIG_GEOM", "OK")
    except Exception as e:
        log("IMG_FIG_GEOM_ERR", str(e))

    for name, r in [("fig_dir", dd), ("fig_total", td), ("fig_stress", ns), ("fig_strain", ne)]:
        try:
            r.Activate()
            try:
                ExtAPI.Graphics.Camera.SetFit()
            except Exception:
                pass
            path = os.path.join(out_dir, name + ".png")
            if settings is not None:
                ExtAPI.Graphics.ExportImage(path, GraphicsImageExportFormat.PNG, settings)
            else:
                ExtAPI.Graphics.ExportImage(path)
            log("IMG_" + name.upper(), "OK")
        except Exception as e:
            log("IMG_" + name.upper() + "_ERR", str(e))

    log("STATUS", "OK")
except Exception as e:
    log("STATUS", "ERROR")
    log("ERROR", str(e))
    log("TRACE", traceback.format_exc().replace("\n", " | "))
flush()
'''

GEOMETRY_SCRIPT = r'''# Python Script, API Version = V211
ClearAll()
length = MM(__L__)
width = MM(__W__)
height = MM(__H__)
result = BlockBody.Create(Point.Create(MM(0), MM(0), MM(0)), Point.Create(length, width, height), ExtrudeType.ForceAdd)
body = result.CreatedBodies[0]
body.SetName('Bar')

def group_face(axis, target, name):
    picked = []
    for f in body.Faces:
        p = f.EvalMid().Point
        val = getattr(p, axis)
        if abs(val - target) < 1e-7:
            picked.append(f)
    if not picked:
        raise Exception('No face found for ' + name)
    Selection.Create(picked).CreateAGroup(name)

group_face('X', MM(0), 'FixedFace')
group_face('X', length, 'LoadFace')
Selection.Create(body).CreateAGroup('BarBody')
'''

JOURNAL_TEMPLATE = r'''SetScriptVersion(Version="21.1")
Reset()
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


async def wb_run_axial_bar_experiment(
    workdir: Annotated[str, Field(description="Absolute base directory for the Workbench project and outputs.")] = FEA_WORKDIR + r"\workbench",
    project_name: Annotated[str, Field(description="Project / job name (letters, digits, underscores).")] = "exp1_axial_bar",
    length: Annotated[float, Field(description="Bar length in mm (X direction).")] = 100.0,
    width: Annotated[float, Field(description="Cross-section width in mm (Y direction).")] = 15.0,
    height: Annotated[float, Field(description="Cross-section thickness in mm (Z direction).")] = 8.0,
    force: Annotated[float, Field(description="Axial tensile force in N along +X.")] = 800.0,
    mesh_size: Annotated[float, Field(description="Global element size in mm.")] = 5.0,
    youngs_modulus: Annotated[float, Field(description="Young's modulus in MPa (Structural Steel default 200000).")] = 200000.0,
    poisson: Annotated[float, Field(description="Poisson's ratio (Structural Steel default 0.30).")] = 0.3,
    timeout: Annotated[float, Field(description="Workbench batch timeout in seconds.")] = 900.0,
) -> str:
    """Run the complete ANSYS Workbench 2021 R1 axial-tension workflow in batch mode.

    Steps: SpaceClaim block geometry with named selections, Static Structural
    system, mesh sizing, fixed support, axial force, directional deformation,
    total deformation, normal stress, normal elastic strain, solve, mid-span
    probe values and contour PNG exports. Returns values and image paths.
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
    outdir = os.path.join(jobdir, "out")
    os.makedirs(outdir, exist_ok=True)
    project_path = os.path.join(jobdir, project_name + ".wbpj")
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
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=float(timeout))
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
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

    area = width * height
    sigma_th = force / area
    eps_th = sigma_th / youngs_modulus
    dL_th = force * length / (youngs_modulus * area)

    def rel(sim: float | None, theory: float) -> float | None:
        if sim is None:
            return None
        return abs(sim - theory) / abs(theory) * 100.0 if theory else 0.0

    images = {}
    for key, fname in [
        ("geom", "fig_geom.png"),
        ("dir", "fig_dir.png"),
        ("total", "fig_total.png"),
        ("stress", "fig_stress.png"),
        ("strain", "fig_strain.png"),
    ]:
        p = os.path.join(outdir, fname)
        images[key] = p if os.path.isfile(p) and os.path.getsize(p) > 0 else None

    dir_max_mm = dir_max_m * 1000.0 if dir_max_m is not None else None
    tot_max_mm = tot_max_m * 1000.0 if tot_max_m is not None else None
    probe_sx_mpa = probe_sx_pa / 1e6 if probe_sx_pa is not None else None
    stress_avg_mpa = stress_avg_pa / 1e6 if stress_avg_pa is not None else None

    lines = [
        f"Workbench project: {project_path}",
        f"Run time: {elapsed:.1f} s, batch return code: {proc.returncode}",
        f"Geometry: {length:g} x {width:g} x {height:g} mm (block along X, fixed face X=0)",
        f"Material: Engineering Data default Structural Steel (E={youngs_modulus:g} MPa, nu={poisson:.2f})",
        f"Mesh: {mesh_size:g} mm global element size, nodes={nodes}, elements={elements}",
        f"Boundary conditions: FixedSupport(FixedFace), Force X={force:g} N (LoadFace)",
        "Results (time = 1):",
        f"  directional deformation X: max = {dir_max_m:.6e} m = {dir_max_mm:.7f} mm" if dir_max_m is not None else "  directional deformation X: n/a",
        f"  total deformation: max = {tot_max_m:.6e} m = {tot_max_mm:.7f} mm" if tot_max_m is not None else "  total deformation: n/a",
        (
            f"  normal stress X: probe mid-span = {probe_sx_mpa:.4f} MPa "
            f"({probe_sx_pa:.1f} Pa, {int(probe_nodes or 0)} nodes); average = {stress_avg_mpa:.4f} MPa; "
            f"range = {stress_min_pa / 1e6:.4f} .. {stress_max_pa / 1e6:.4f} MPa"
        ) if probe_sx_mpa is not None else "  normal stress X: probe value unavailable",
        (
            f"  normal elastic strain X: probe mid-span = {probe_ex:.5e} ({int(probe_nodes or 0)} nodes); "
            f"average = {strain_avg:.5e}"
        ) if probe_ex is not None else "  normal elastic strain X: probe value unavailable",
        "Theory:",
        f"  A = {area:g} mm^2, sigma = {sigma_th:.4f} MPa, epsilon = {eps_th:.5e}, dL = {dL_th:.7f} mm",
        "Comparison:",
        f"  stress error = {rel(probe_sx_mpa, sigma_th):.2f}%" if probe_sx_mpa is not None else "  stress error = n/a",
        f"  strain error = {rel(probe_ex, eps_th):.2f}%" if probe_ex is not None else "  strain error = n/a",
        f"  max deformation error = {rel(dir_max_mm, dL_th):.2f}%" if dir_max_mm is not None else "  max deformation error = n/a",
        "Contour / geometry images:",
    ]
    for key, p in images.items():
        lines.append(f"  {key}: {p if p else 'NOT EXPORTED'}")
    if err_text:
        lines.append(f"Workbench stderr: {err_text[-500:]}")
    return "\n".join(lines)


async def wb_run_journal(
    journal_script: Annotated[str, Field(description="Full Workbench journal (.wbjn) script text to execute in batch mode.")],
    project_path: Annotated[str | None, Field(description="Optional existing .wbpj project to open with -F.")] = None,
    timeout: Annotated[float, Field(description="Batch timeout in seconds.")] = 900.0,
) -> str:
    """Execute an arbitrary Workbench journal script in batch mode (-B -R).

    Useful for advanced/custom Workbench automation beyond the built-in
    axial-tension workflow. Returns the process exit code and captured output.
    """
    if not journal_script.strip():
        raise ValueError("journal_script must not be empty")
    os.makedirs(FEA_WORKDIR, exist_ok=True)
    jobdir = os.path.join(FEA_WORKDIR, "workbench_journal")
    os.makedirs(jobdir, exist_ok=True)
    journal = os.path.join(jobdir, "custom.wbjn")
    with open(journal, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(journal_script)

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
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=float(timeout))
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        raise RuntimeError(f"Workbench journal exceeded timeout of {timeout} s")
    return "\n".join([
        f"Journal: {journal}",
        f"Return code: {proc.returncode}, elapsed: {time.time() - started:.1f} s",
        "Stdout: " + (stdout.decode("utf-8", errors="replace").strip() or "(empty)"),
        "Stderr: " + (stderr.decode("utf-8", errors="replace").strip() or "(empty)"),
    ])
