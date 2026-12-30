#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Experiment 3 audit: low-carbon-steel elastoplastic tensile cylinder, strictly by the lab steps.

The lab procedure (实验3 有限元模拟操作步骤) requires:
  1. Static Structural system saved as 学号-姓名-实验3-有限元模拟 inside 学号-姓名-实验3;
  2. custom material 低碳钢 in Engineering Data: isotropic elasticity E=200000 MPa,
     nu=0.30 and Multilinear Isotropic Hardening
     (plastic strain -> stress MPa): 0->250, 0.002->252, 0.005->255, 0.010->260,
     0.015->265, 0.020->280, 0.040->320, 0.060->355, 0.100->405;
  3. SpaceClaim cylinder: diameter d on XY plane, extruded to length L=100 mm along Z,
     saved separately as 学号-姓名-实验3-几何结构.scdoc;
  4. the cylinder body is assigned 低碳钢 (not the default 结构钢);
  5. mesh sizing on the whole body, element size 0.002 m;
  6. Fixed Support on one circular end face;
  7. Displacement on the other end face along Z, magnitude 5 mm (0.005 m), X/Y free;
  8. Analysis Settings: Large Deflection On, Auto Time Stepping On,
     Initial Substeps 200, Minimum Substeps 100, Maximum Substeps 1000;
  9-11. result objects: Equivalent (von-Mises) Stress, Equivalent Plastic Strain,
     Force Reaction probe scoped to the displacement boundary condition;
  12. solve; results file file.rst must remain inside the project MECH folder.

This module is read-only: it audits an existing project folder and reports whether the
project itself is self-contained and follows every step. It never edits the project,
never substitutes file.rst and never touches Workbench processes.
"""

from __future__ import annotations

import os
import re
from typing import Annotated

from pydantic import Field

MATERIAL_NAME = "低碳钢"
YOUNGS_MODULUS_MPA = 200000.0
POISSON_RATIO = 0.30
# (plastic strain, stress MPa) pairs exactly as in the lab step document
HARDENING_TABLE: tuple[tuple[float, float], ...] = (
    (0.0, 250.0),
    (0.002, 252.0),
    (0.005, 255.0),
    (0.010, 260.0),
    (0.015, 265.0),
    (0.020, 280.0),
    (0.040, 320.0),
    (0.060, 355.0),
    (0.100, 405.0),
)
LENGTH_MM = 100.0
DISPLACEMENT_MM = 5.0
MESH_SIZE_M = 0.002
INITIAL_SUBSTEPS = 200
MIN_SUBSTEPS = 100
MAX_SUBSTEPS = 1000

_TEXT_EXTS = (".wbpj", ".wbdp", ".xml", ".engd", ".wbjn", ".txt", ".log")
_RESULT_OBJECT_NAMES = (
    ("等效应力", "Equivalent Stress", "Von-Mises Stress", "von Mises Stress"),
    ("等效塑性应变", "Equivalent Plastic Strain"),
    ("力反应", "Force Reaction"),
)


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _read_text(path: str) -> str:
    with open(path, "rb") as fh:
        return _decode(fh.read())


def _locate_project(path: str) -> tuple[str, str]:
    """Return (project_dir, wbpj_path)."""
    p = os.path.abspath(path)
    if os.path.isdir(p):
        hits = sorted(
            os.path.join(p, f) for f in os.listdir(p) if f.lower().endswith(".wbpj")
        )
        if not hits:
            raise FileNotFoundError(f"No .wbpj project found under: {p}")
        return p, hits[0]
    if p.lower().endswith(".wbpj") and os.path.isfile(p):
        return os.path.dirname(p), p
    raise FileNotFoundError(f"Workbench project not found: {p}")


def _files_root(proj_dir: str, wbpj: str) -> str:
    stem = os.path.splitext(os.path.basename(wbpj))[0]
    return os.path.join(proj_dir, stem + "_files")


def _find_dp0(files_root: str) -> str | None:
    dp0 = os.path.join(files_root, "dp0")
    if os.path.isdir(dp0):
        return dp0
    if os.path.isdir(files_root):
        for name in sorted(os.listdir(files_root)):
            cand = os.path.join(files_root, name, "dp0")
            if os.path.isdir(cand) or os.path.isdir(os.path.join(files_root, name)):
                return os.path.join(files_root, name)
    return None


# ---------------------------------------------------------------------------
# engineering data / material
# ---------------------------------------------------------------------------

def _material_blocks(engd_text: str) -> dict[str, dict[str, list[str]]]:
    """Parse MatML material blocks: name -> {property name: [Data strings]}."""
    props: dict[str, str] = {}
    for m in re.finditer(
        r'<PropertyDetails id="(pr\d+)">(.*?)</PropertyDetails>', engd_text, flags=re.S
    ):
        nm = re.search(r"<Name>([^<]+)</Name>", m.group(2))
        if nm:
            props[m.group(1)] = nm.group(1).strip()

    materials: dict[str, dict[str, list[str]]] = {}
    for m in re.finditer(r"<Material>(.*?)</Material>", engd_text, flags=re.S):
        block = m.group(1)
        name_m = re.search(r"<Name>([^<]+)</Name>", block)
        if not name_m:
            continue
        name = name_m.group(1).strip()
        data: dict[str, list[str]] = {}
        for pd in re.finditer(r'<PropertyData property="(pr\d+)">(.*?)</PropertyData>', block, flags=re.S):
            pname = props.get(pd.group(1), pd.group(1))
            vals = re.findall(r"<Data[^>]*>([^<]*)</Data>", pd.group(2))
            data[pname] = vals
        # ANSYSWBTransferData repeats <Material> blocks without properties; keep the bulk one
        if name not in materials or len(data) > len(materials[name]):
            materials[name] = data
    return materials


def _material_spec_errors(engd_text: str, material_name: str = MATERIAL_NAME) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for the required low-carbon-steel definition."""
    errors: list[str] = []
    warnings: list[str] = []
    try:
        mats = _material_blocks(engd_text)
    except Exception as exc:  # pragma: no cover - defensive
        return [f"cannot parse EngineeringData.xml: {exc}"], []
    if material_name not in mats:
        return [f"material '{material_name}' not defined in project's EngineeringData.xml"], []
    block = ""
    for bm in re.finditer(r"<Material>.*?</Material>", engd_text, flags=re.S):
        if re.search(r"<Name>" + re.escape(material_name) + r"</Name>", bm.group(0)) and "<PropertyData" in bm.group(0):
            block = bm.group(0)
            break
    data = mats[material_name]

    # Elasticity (pr13-like): numeric parameter values are E (MPa) then nu
    el = data.get("Elasticity", [])
    nums: list[float] = []
    for item in el:
        try:
            nums.append(float(item))
        except ValueError:
            pass
    if not nums:
        errors.append("isotropic elasticity is missing (E, nu not found)")
    else:
        if abs(nums[0] - YOUNGS_MODULUS_MPA) > 0.5:
            errors.append(f"Young's modulus = {nums[0]:g}, expected {YOUNGS_MODULUS_MPA:g} MPa")
        nu = nums[1] if len(nums) > 1 else None
        if nu is None or abs(nu - POISSON_RATIO) > 0.002:
            errors.append(f"Poisson's ratio = {nu}, expected {POISSON_RATIO}")

    # Multilinear isotropic hardening
    ih = [v for v in data.get("Isotropic Hardening", []) if "," in v]
    if len(ih) < 2:
        errors.append("Multilinear Isotropic Hardening plasticity table is missing")
    else:
        try:
            stresses = [float(x) for x in ih[0].split(",")]
            strains = [float(x) for x in ih[1].split(",")]
        except Exception:
            errors.append("plasticity table is not a pair of numeric stress/strain lists")
        else:
            exp_s = [p[1] for p in HARDENING_TABLE]
            exp_e = [p[0] for p in HARDENING_TABLE]
            if len(stresses) != len(exp_s) or any(abs(a - b) > 1e-6 for a, b in zip(stresses, exp_s)):
                errors.append(f"hardening stress row = {stresses}, expected {exp_s} MPa")
            if len(strains) != len(exp_e) or any(abs(a - b) > 1e-9 for a, b in zip(strains, exp_e)):
                errors.append(f"hardening plastic-strain row = {strains}, expected {exp_e}")

    if "Material Unique Id" not in block or 'name="guid"' not in block:
        warnings.append(
            f"material '{material_name}' has no Material Unique Id (guid) entry; "
            "a natively created material normally carries one"
        )
    return errors, warnings


def mats_index(text: str, material_name: str) -> int:
    m = re.search(r"<Name>" + re.escape(material_name) + r"</Name>", text)
    if m:
        start = text.rfind("<Material>", 0, m.start())
        return start if start >= 0 else m.start()
    return max(0, len(text) - 1)


# ---------------------------------------------------------------------------
# external file / material source references
# ---------------------------------------------------------------------------

def _clean_ref_path(s: str) -> str:
    return s.replace("%:", ":").strip()


def external_reference_issues(text: str) -> list[str]:
    """Find references in a Workbench project text that point outside the project."""
    issues: list[str] = []

    # non-None SourceFileReference fields (objects bound to an external file)
    for m in re.finditer(r'"SourceFileReference"\s*:\s*(?!None\b)(?:"([^"]*)"|([^,}\s]+))', text):
        ref = (m.group(1) or m.group(2) or "").strip()
        if ref and ref.lower() not in ("none", "null"):
            issues.append(f"SourceFileReference='{ref}'")

    # material sources registered as absolute Disk paths, e.g.
    # 低碳钢::ANSYS%:%:Disk%:%:D%:\...\EngineeringData.xml::低碳钢
    for m in re.finditer(r"ANSYS%:%:Disk%:%:([^\"<>\r\n]+)", text):
        entry = _clean_ref_path(m.group(1))
        if "General_Materials.xml" in entry:
            continue  # built-in Workbench material library (e.g. Structural Steel)
        if re.match(r"^([A-Za-z]:[\\/]|/|\\\\)", entry):
            issues.append(f"external material/file source '{entry}'")

    return sorted(set(issues))


def _external_paths_in_text(text: str) -> list[str]:
    """Absolute paths recorded in text (used for warnings about non-portable paths)."""
    out = set()
    for m in re.finditer(r"(?<![A-Za-z0-9])([A-Za-z]:[\\/][^\s\"<>,]+|\\\\[^\s\"<>,]+)", text):
        p = m.group(1).rstrip("\\/")
        if p:
            out.add(p)
    return sorted(out)


def _is_builtin_or_temp(path: str) -> bool:
    low = path.lower()
    if "general_materials.xml" in low:
        return True
    if "\\appdata\\local\\temp\\" in low or "/appdata/local/temp/" in low or "/tmp/" in low:
        return True
    if "\\\\workbenchlogs\\" in low:
        return True
    return False


# ---------------------------------------------------------------------------
# ds.dat parsing (flow / geometry / loads / analysis settings / results)
# ---------------------------------------------------------------------------

def _ds_checks(ds_text: str, diameter_mm: float | None) -> tuple[list[str], list[str], dict[str, object]]:
    errors: list[str] = []
    warnings: list[str] = []
    info: dict[str, object] = {}

    # ---- material constants ----
    ex = re.search(r"^MP,EX,1,([-+0-9.Ee]+)", ds_text, re.M)
    nu = re.search(r"^MP,NUXY,1,([-+0-9.Ee]+)", ds_text, re.M)
    if not ex:
        errors.append("ds.dat: MP,EX,1 (Young's modulus) not found")
    else:
        e_mpa = float(ex.group(1)) / 1e6
        info["E_MPa"] = e_mpa
        if abs(e_mpa - YOUNGS_MODULUS_MPA) > 0.5:
            errors.append(f"ds.dat: E = {e_mpa:g} MPa, expected {YOUNGS_MODULUS_MPA:g} MPa")
    if not nu:
        errors.append("ds.dat: MP,NUXY,1 (Poisson's ratio) not found")
    else:
        nu_v = float(nu.group(1))
        info["nu"] = nu_v
        if abs(nu_v - POISSON_RATIO) > 0.002:
            errors.append(f"ds.dat: nu = {nu_v}, expected {POISSON_RATIO}")

    tb = re.search(r"^TB,PLAS,(\d+),(\d+),(\d+),([A-Za-z]+)", ds_text, re.M | re.I)
    if not tb:
        tb = re.search(r"^TB,PLAS,(\d+),(\d+),([A-Za-z]+)", ds_text, re.M | re.I)
        tb_model = tb.group(3) if tb else None
        tb_rows = int(tb.group(2)) if tb else None
    else:
        tb_model, tb_rows = tb.group(4), int(tb.group(3))
    if not tb:
        errors.append("ds.dat: plasticity table TB,PLAS,...,MISO not found (model is not elastoplastic)")
    else:
        if tb_model.upper() != "MISO":
            errors.append(f"ds.dat: TB,PLAS model = {tb_model}, expected MISO (multilinear isotropic hardening)")
        if tb_rows != len(HARDENING_TABLE):
            warnings.append(f"ds.dat: TB,PLAS row count = {tb_rows}, expected {len(HARDENING_TABLE)}")
        points = [
            (float(a), float(b) / 1e6)
            for a, b in re.findall(r"^TBPT,,([-+0-9.Ee]+),([-+0-9.Ee]+)", ds_text, re.M)
        ]
        info["plastic_points"] = len(points)
        if len(points) != len(HARDENING_TABLE):
            errors.append(f"ds.dat: plasticity table has {len(points)} rows, expected {len(HARDENING_TABLE)}")
        else:
            for i, ((se, ss), (ee, es)) in enumerate(zip(points, HARDENING_TABLE)):
                if abs(se - ee) > 1e-7 or abs(ss - es) > 0.5:
                    errors.append(
                        f"ds.dat: plasticity row {i + 1} = ({se:g}, {ss:g} MPa), "
                        f"expected ({ee:g}, {es:g} MPa)"
                    )

    # ---- geometry bounding box (NBLOCK) ----
    lines = ds_text.splitlines()
    try:
        i0 = next(k for k, l in enumerate(lines) if l.lower().startswith("nblock"))
        nodes: list[tuple[float, float, float]] = []
        j = i0 + 2
        while j < len(lines) and re.match(r"^\s*\d", lines[j]):
            s = lines[j]
            try:
                nodes.append((float(s[9:29]) * 1000.0, float(s[29:49]) * 1000.0, float(s[49:69]) * 1000.0))
            except ValueError:
                break
            j += 1
        if nodes:
            ext = [max(p[k] for p in nodes) - min(p[k] for p in nodes) for k in range(3)]
            info["bbox_mm"] = tuple(round(v, 3) for v in ext)
            if abs(ext[2] - LENGTH_MM) > max(0.5, 0.01 * LENGTH_MM):
                errors.append(f"ds.dat geometry Z length = {ext[2]:.3f} mm, expected {LENGTH_MM:g} mm")
            dx, dy = ext[0], ext[1]
            if abs(dx - dy) > max(0.05, 0.01 * max(dx, dy)):
                warnings.append(f"ds.dat cross-section extents X={dx:.3f}, Y={dy:.3f} mm differ (not a round cylinder)")
            d_obs = 0.5 * (dx + dy)
            info["diameter_mm"] = round(d_obs, 3)
            if diameter_mm is not None and abs(d_obs - diameter_mm) > max(0.05, 0.005 * diameter_mm):
                errors.append(
                    f"ds.dat cylinder diameter = {d_obs:.3f} mm, expected group value d = {diameter_mm:g} mm"
                )
    except StopIteration:
        errors.append("ds.dat: node block (NBLOCK) not found; cannot verify geometry")

    # ---- boundary conditions ----
    fixed_ok = bool(re.search(r"\*+\s*Fixed Supports\s*\*+", ds_text, flags=re.I)) and bool(
        re.search(r"^\s*d,all,all\b", ds_text, flags=re.M | re.I)
    )
    if not fixed_ok:
        errors.append("ds.dat: Fixed Support (all DOF constrained on one end) not found")

    disp_hits = re.findall(r"^\s*d,all,(ux|uy|uz),([-+0-9.Ee]+)", ds_text, flags=re.M | re.I)
    disp_vals = {ax.lower(): float(val) for ax, val in disp_hits}
    info["displacement_m"] = disp_vals
    if "uz" not in disp_vals:
        errors.append("ds.dat: axial displacement d,all,uz,<value> not found")
    else:
        if abs(abs(disp_vals["uz"]) - DISPLACEMENT_MM / 1000.0) > 0.00005:
            errors.append(
                f"ds.dat: UZ displacement = {disp_vals['uz']:g} m, expected ±{DISPLACEMENT_MM / 1000.0:g} m (5 mm)"
            )
        if abs(disp_vals.get("ux", 0.0)) > 1e-12 or abs(disp_vals.get("uy", 0.0)) > 1e-12:
            errors.append("ds.dat: transverse displacement components UX/UY must stay free (zero constraint)")

    force_loads = [
        l.strip() for l in lines
        if re.match(r"^\s*f,(?!,)", l, flags=re.I) and not l.strip().startswith("!")
    ]
    nonzero_force = []
    for l in force_loads:
        parts = [p.strip() for p in l.split(",")]
        try:
            vals = [float(p) for p in parts[3:] if p]
        except ValueError:
            continue
        if any(abs(v) > 1e-12 for v in vals):
            nonzero_force.append(l[:120])
    if nonzero_force:
        errors.append(
            "ds.dat: force/pressure load applied; this experiment is displacement-controlled "
            f"({nonzero_force[0]})"
        )

    # ---- analysis settings ----
    if not re.search(r"^\s*nlgeom\s*,\s*on\b", ds_text, flags=re.M | re.I):
        errors.append("ds.dat: Large Deflection (NLGEOM,ON) is not enabled")
    if not re.search(r"^\s*autots\s*,\s*on\b", ds_text, flags=re.M | re.I):
        errors.append("ds.dat: Auto Time Stepping (AUTOTS,ON) is not enabled")
    nsub = re.search(r"^\s*n(sub|subst)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", ds_text, flags=re.M | re.I)
    if not nsub:
        errors.append("ds.dat: substep command (NSUB/NSUBST) not found")
    else:
        initial, maximum, minimum = int(nsub.group(2)), int(nsub.group(3)), int(nsub.group(4))
        info["substeps"] = (initial, minimum, maximum)
        if (initial, minimum, maximum) != (INITIAL_SUBSTEPS, MIN_SUBSTEPS, MAX_SUBSTEPS):
            errors.append(
                f"ds.dat: substeps initial/min/max = {initial}/{minimum}/{maximum}, "
                f"expected {INITIAL_SUBSTEPS}/{MIN_SUBSTEPS}/{MAX_SUBSTEPS}"
            )
    if not re.search(r"^\s*outres\s*,.*eppl", ds_text, flags=re.M | re.I | re.S):
        warnings.append("ds.dat: OUTRES does not explicitly request plastic strain (EPPL) output")
    return errors, warnings, info


def _result_object_errors(mechdb_path: str) -> list[str]:
    if not os.path.isfile(mechdb_path):
        return [f"Mechanical database not found: {mechdb_path}"]
    with open(mechdb_path, "rb") as fh:
        raw = fh.read()
    txt = raw.decode("utf-16-le", errors="ignore") + "\n" + raw.decode("utf-8", errors="ignore")
    missing = []
    for names in _RESULT_OBJECT_NAMES:
        if not any(n in txt for n in names):
            missing.append(names[0])
    return [f"result object not found in project database: {m}" for m in missing]


# ---------------------------------------------------------------------------
# main audit
# ---------------------------------------------------------------------------

def wb_audit_exp3_project(
    project_path: Annotated[str, Field(description="Absolute path of the experiment 3 Workbench project (.wbpj file or its folder).")],
    diameter_mm: Annotated[float | None, Field(description="Student's assigned specimen diameter d in mm from the group table; when given, geometry is checked against it.")] = None,
    check_material_name: Annotated[str, Field(description="Required material name in Engineering Data (default 低碳钢).")] = MATERIAL_NAME,
) -> str:
    """Audit an experiment 3 project folder against the lab procedure (read-only).

    Checks: material 低碳钢 (E=200000 MPa, nu=0.30, 9-row Multilinear Isotropic Hardening),
    material assigned to the body, no external file / material-source references,
    separate geometry .scdoc, mesh/BC/solver settings in ds.dat (fixed end, +5 mm
    displacement along Z, large deflection, auto time stepping, substeps 200/100/1000),
    result objects (等效应力 / 等效塑性应变 / 力反应), file.rst presence and stale
    `.files.backup` / `_ProjectScratch` / crash-journal / .lock leftovers.
    """
    if diameter_mm is not None and diameter_mm <= 0:
        raise ValueError("diameter_mm must be positive")
    proj_dir, wbpj = _locate_project(project_path)
    stem = os.path.splitext(os.path.basename(wbpj))[0]
    files_root = _files_root(proj_dir, wbpj)
    dp0 = _find_dp0(files_root)

    errors: list[str] = []
    warnings: list[str] = []
    lines: list[str] = [
        "Experiment 3 project audit (低碳钢弹塑性拉伸): " + proj_dir,
        f"Project file: {os.path.basename(wbpj)}",
    ]

    # ---- naming / folder hygiene ----
    if not re.fullmatch(r"\d{12}-[^-]+-实验3-有限元模拟", stem):
        warnings.append(
            f"project file name '{os.path.basename(wbpj)}' does not follow "
            "'学号-姓名-实验3-有限元模拟.wbpj'"
        )
    if not files_root or not os.path.isdir(files_root):
        errors.append(f"project companion folder not found: {files_root}")
    if dp0 is None:
        errors.append("project _files/dp0 folder not found")
        return _format_audit(lines, errors, warnings)

    backup_dirs = sorted(
        d for d in os.listdir(proj_dir)
        if d.endswith(".backup") or d == "_ProjectScratch"
    )
    for d in backup_dirs:
        errors.append(
            f"stale Workbench {'backup' if d.endswith('.backup') else 'scratch'} directory present: {d} "
            "(move it out of the project folder when Workbench is closed; it causes the "
            "'失效的目录' / file.rst replacement prompt)"
        )
    lock_file = os.path.join(files_root, ".lock")
    if os.path.exists(lock_file):
        errors.append(
            "project is open or has a stale .lock file; close Workbench first (audit is read-only)"
        )
    session_dir = os.path.join(files_root, "session_files")
    if os.path.isdir(session_dir):
        crash = sorted(f for f in os.listdir(session_dir) if "crashed" in f.lower() or f.lower().endswith(".wbjn"))
        if crash:
            warnings.append("stale session journal(s) present: " + ", ".join(crash[:3]))

    # ---- material & external references ----
    engd_path = os.path.join(dp0, "SYS", "ENGD", "EngineeringData.xml")
    wbdp_path = os.path.join(dp0, "designPoint.wbdp")
    if not os.path.isfile(engd_path):
        errors.append(f"EngineeringData.xml not found: {engd_path}")
    else:
        engd_text = _read_text(engd_path)
        m_err, m_warn = _material_spec_errors(engd_text, check_material_name)
        errors.extend(f"material: {e}" for e in m_err)
        warnings.extend(m_warn)
        if check_material_name in _material_blocks(engd_text):
            lines.append(f"Material '{check_material_name}': defined in project EngineeringData.xml")

    if os.path.isfile(wbdp_path):
        wbdp_text = _read_text(wbdp_path)
        refs = external_reference_issues(wbdp_text)
        if refs:
            errors.extend(f"designPoint.wbdp: external reference -> {r}" for r in refs)
        # non-portable absolute paths (excluding built-in library / temporary runtime paths)
        shown = 0
        for p in _external_paths_in_text(wbdp_text):
            if _is_builtin_or_temp(p) or p.lower().startswith(proj_dir.lower()):
                continue
            warnings.append(f"designPoint.wbdp records absolute path outside project: {p[:140]}")
            shown += 1
            if shown >= 3:
                break
    else:
        warnings.append("designPoint.wbdp not found (cannot check material source registration)")

    # scan other small project text files for external material refs
    for root, dirs, names in os.walk(proj_dir):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for name in names:
            low = name.lower()
            if not (low.endswith(".wbpj") or low.endswith(".wbdp") or low.endswith(".engd") or low == "engineeringdata.xml"):
                continue
            fp = os.path.join(root, name)
            if os.path.abspath(fp) in (os.path.abspath(wbdp_path), os.path.abspath(engd_path)):
                continue
            if os.path.getsize(fp) > 5 * 1024 * 1024:
                continue
            for ref in external_reference_issues(_read_text(fp)):
                msg = f"{os.path.relpath(fp, proj_dir)}: external reference -> {ref}"
                if msg not in errors:
                    errors.append(msg)

    # material transferred to Mechanical / used by the model
    mech_dir = os.path.join(dp0, "SYS", "MECH")
    matml = os.path.join(mech_dir, "MatML.xml")
    if not os.path.isfile(matml) or check_material_name not in _read_text(matml):
        errors.append(
            f"Mechanical material database (MatML.xml) does not contain '{check_material_name}'; "
            "the body may not be assigned the required material"
        )
    mechdb = os.path.join(dp0, "global", "MECH", "SYS.mechdb")
    if os.path.isfile(mechdb):
        with open(mechdb, "rb") as fh:
            raw_db = fh.read()
        if check_material_name.encode("utf-16-le") not in raw_db:
            warnings.append(f"project database does not mention '{check_material_name}'")

    # ---- geometry file / result file ----
    scdocs = []
    for root, _, names in os.walk(proj_dir):
        for name in names:
            if name.lower().endswith(".scdoc"):
                scdocs.append(os.path.relpath(os.path.join(root, name), proj_dir))
    named_geom = [s for s in scdocs if "实验3" in s and "几何结构" in s]
    if not named_geom:
        errors.append(
            "step-3 geometry file '<学号>-<姓名>-实验3-几何结构.scdoc' missing from the project folder"
        )
    if not scdocs:
        errors.append("no .scdoc geometry file found in the project")

    rst_path = os.path.join(mech_dir, "file.rst")
    if os.path.isfile(rst_path):
        lines.append(f"Result file file.rst present: {os.path.getsize(rst_path) / 1048576.0:.1f} MB")
    else:
        errors.append(
            "step-12 result file file.rst is missing in MECH; do not use filesystem replace/delete - "
            "finish the solve in Workbench first"
        )

    # ---- ds.dat checks ----
    ds_path = os.path.join(mech_dir, "ds.dat")
    if not os.path.isfile(ds_path):
        errors.append(f"ds.dat not found: {ds_path}")
    else:
        d_err, d_warn, info = _ds_checks(_read_text(ds_path), diameter_mm)
        errors.extend(d_err)
        warnings.extend(d_warn)
        if "E_MPa" in info:
            lines.append(f"ds.dat material: E={info['E_MPa']:g} MPa, nu={info.get('nu')}, "
                         f"plastic rows={info.get('plastic_points')}")
        if "bbox_mm" in info:
            lines.append(
                f"ds.dat geometry bbox (mm): X={info['bbox_mm'][0]}, Y={info['bbox_mm'][1]}, Z={info['bbox_mm'][2]}"
                + (f" -> d={info['diameter_mm']} mm (group d={diameter_mm:g} mm)" if diameter_mm is not None else f" -> d={info['diameter_mm']} mm")
            )
        if "displacement_m" in info:
            lines.append(f"ds.dat displacement BC (m): {info['displacement_m']}")
        if "substeps" in info:
            i, mn, mx = info["substeps"]
            lines.append(f"ds.dat substeps initial/min/max: {i}/{mn}/{mx}")

        # result objects
        if os.path.isfile(mechdb):
            errors.extend(_result_object_errors(mechdb))

    return _format_audit(lines, errors, warnings)


def _format_audit(lines: list[str], errors: list[str], warnings: list[str]) -> str:
    if errors:
        lines.append(f"Critical issues ({len(errors)}):")
        lines += [f" - {e}" for e in errors]
    else:
        lines.append("Critical issues: none")
    if warnings:
        lines.append(f"Warnings ({len(warnings)}):")
        lines += [f" - {w}" for w in warnings]
    lines.append("Conclusion: " + ("ISSUES FOUND - fix before delivery" if errors else "PASS"))
    return "\n".join(lines)
