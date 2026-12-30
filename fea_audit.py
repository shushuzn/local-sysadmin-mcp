#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generic read-only audit for an ANSYS Workbench pre/post-processing project.

Nothing in this module is bound to a particular assignment: every requirement
(material definition, geometry extents, displacement boundary condition, solver
settings, result objects, required files) is supplied by the caller as a JSON
spec. Without a spec the audit only checks project integrity/hygiene:
  - self-contained project: no external material-source / file references
    (`ANSYS%:%:Disk%:%:<drive>...`, non-empty `SourceFileReference`),
  - no stale `.files.backup` / `_ProjectScratch` / `.lock` / crash journal,
  - `EngineeringData.xml` / `MatML.xml` present, material names listed,
  - geometry `.scdoc` and result `file.rst` presence reported.

Spec format (all keys optional)::

    {
      "material": {
        "name": "示例材料",
        "youngs_modulus_mpa": 200000,
        "poisson": 0.30,
        "isotropic_hardening": [[0.0, 250.0], [0.002, 252.0]],  # [plastic_strain, stress_MPa]
        "require_unique_id": true
      },
      "geometry": {
        "expected_extents_mm": {"X": 10.0, "Y": 10.0, "Z": 100.0},
        "tolerance_mm": 0.1
      },
      "displacement": {"axis": "uz", "value_mm": 5.0, "allow_force_load": false},
      "fixed_support": true,
      "analysis_settings": {
        "large_deformation": true,
        "auto_time_stepping": true,
        "substeps": {"initial": 200, "minimum": 100, "maximum": 1000}
      },
      "result_objects": ["对象名1", "对象名2"],
      "required_globs": ["*-几何结构.scdoc"],
      "require_results_file": true
    }

This module is strictly read-only: it never edits the project, never replaces
`file.rst` and never touches Workbench processes.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
from typing import Annotated, Any

from pydantic import Field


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
# Engineering Data parsing (generic material blocks)
# ---------------------------------------------------------------------------

def _material_blocks(engd_text: str) -> dict[str, dict[str, list[str]]]:
    """Parse MatML materials: name -> {property name: [Data strings]}."""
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


def _material_block_text(engd_text: str, material_name: str) -> str:
    for bm in re.finditer(r"<Material>.*?</Material>", engd_text, flags=re.S):
        if (
            re.search(r"<Name>" + re.escape(material_name) + r"</Name>", bm.group(0))
            and "<PropertyData" in bm.group(0)
        ):
            return bm.group(0)
    return ""


def _material_errors(
    engd_text: str, mat_spec: dict[str, Any]
) -> tuple[list[str], list[str]]:
    """Compare the project's EngineeringData against a caller-supplied material spec."""
    errors: list[str] = []
    warnings: list[str] = []
    name = str(mat_spec.get("name", "")).strip()
    if not name:
        return ["material spec missing 'name'"], []
    try:
        mats = _material_blocks(engd_text)
    except Exception as exc:  # pragma: no cover - defensive
        return [f"cannot parse EngineeringData.xml: {exc}"], []
    if name not in mats:
        return [f"material '{name}' not defined in project's EngineeringData.xml"], []
    data = mats[name]
    block = _material_block_text(engd_text, name)

    want_e = mat_spec.get("youngs_modulus_mpa")
    want_nu = mat_spec.get("poisson")
    if want_e is not None or want_nu is not None:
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
            if want_e is not None and abs(nums[0] - float(want_e)) > max(0.5, abs(float(want_e)) * 1e-6):
                errors.append(f"Young's modulus = {nums[0]:g}, expected {float(want_e):g}")
            if want_nu is not None:
                nu = nums[1] if len(nums) > 1 else None
                if nu is None or abs(nu - float(want_nu)) > 0.002:
                    errors.append(f"Poisson's ratio = {nu}, expected {float(want_nu)}")

    expected_table = mat_spec.get("isotropic_hardening")
    if expected_table:
        want_pairs = [(float(p[0]), float(p[1])) for p in expected_table]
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
                exp_s = [p[1] for p in want_pairs]
                exp_e = [p[0] for p in want_pairs]
                if len(stresses) != len(exp_s) or any(abs(a - b) > max(0.5, abs(b) * 1e-6) for a, b in zip(stresses, exp_s)):
                    errors.append(f"hardening stress row = {stresses}, expected {exp_s}")
                if len(strains) != len(exp_e) or any(abs(a - b) > 1e-9 for a, b in zip(strains, exp_e)):
                    errors.append(f"hardening plastic-strain row = {strains}, expected {exp_e}")

    if mat_spec.get("require_unique_id") and (
        "Material Unique Id" not in block or 'name="guid"' not in block
    ):
        warnings.append(
            f"material '{name}' has no Material Unique Id (guid) entry; "
            "a natively created material normally carries one"
        )
    return errors, warnings


# ---------------------------------------------------------------------------
# external file / material-source references
# ---------------------------------------------------------------------------

def external_reference_issues(text: str) -> list[str]:
    """Find references in Workbench project text that point at external files/sources."""
    issues: list[str] = []

    for m in re.finditer(r'"SourceFileReference"\s*:\s*(?!None\b)(?:"([^"]*)"|([^,}\s]+))', text):
        ref = (m.group(1) or m.group(2) or "").strip()
        if ref and ref.lower() not in ("none", "null"):
            issues.append(f"SourceFileReference='{ref}'")

    for m in re.finditer(r"ANSYS%:%:Disk%:%:([^\"<>\r\n]+)", text):
        entry = m.group(1).replace("%:", ":").strip()
        if "General_Materials.xml" in entry:
            continue  # built-in Workbench material library
        if re.match(r"^([A-Za-z]:[\\/]|/|\\\\)", entry):
            issues.append(f"external material/file source '{entry}'")
    return sorted(set(issues))


def _absolute_paths_in_text(text: str) -> list[str]:
    out = set()
    for m in re.finditer(r"(?<![A-Za-z0-9])([A-Za-z]:[\\/][^\s\"<>,]+|\\\\[^\s\"<>,]+)", text):
        p = m.group(1).rstrip("\\/")
        if p:
            out.add(p)
    return sorted(out)


def _is_builtin_or_temp(path: str) -> bool:
    low = path.lower()
    return (
        "general_materials.xml" in low
        or "\\appdata\\local\\temp\\" in low
        or "/appdata/local/temp/" in low
        or "/tmp/" in low
        or "\\\\workbenchlogs\\" in low
    )


# ---------------------------------------------------------------------------
# ds.dat parsing (generic, no assignment assumptions)
# ---------------------------------------------------------------------------

def parse_ds_dat(ds_text: str) -> dict[str, Any]:
    """Extract generic model facts from ds.dat (no spec/assignment assumptions)."""
    info: dict[str, Any] = {}

    ex = re.search(r"^MP,EX,1,([-+0-9.Ee]+)", ds_text, re.M)
    nu = re.search(r"^MP,NUXY,1,([-+0-9.Ee]+)", ds_text, re.M)
    if ex:
        try:
            info["E_MPa"] = float(ex.group(1)) / 1e6
        except ValueError:
            pass
    if nu:
        try:
            info["nu"] = float(nu.group(1))
        except ValueError:
            pass

    tb = re.search(r"^TB,PLAS,(\d+),(\d+),(?:(\d+),)?([A-Za-z]+)", ds_text, re.M | re.I)
    if tb:
        model = tb.group(4).upper()
        points = [
            (float(a), float(b) / 1e6)
            for a, b in re.findall(r"^TBPT,,([-+0-9.Ee]+),([-+0-9.Ee]+)", ds_text, re.M)
        ]
        info["plasticity_model"] = model
        info["plasticity_points"] = [(e, s) for e, s in points]
    else:
        info["plasticity_model"] = None
        info["plasticity_points"] = []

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
            mn = [min(p[k] for p in nodes) for k in range(3)]
            mx = [max(p[k] for p in nodes) for k in range(3)]
            info["bbox_mm"] = {"X": mx[0] - mn[0], "Y": mx[1] - mn[1], "Z": mx[2] - mn[2]}
    except StopIteration:
        pass

    info["fixed_support"] = bool(
        re.search(r"\*+\s*Fixed Supports\s*\*+", ds_text, flags=re.I)
    ) and bool(re.search(r"^\s*d,all,all\b", ds_text, flags=re.M | re.I))

    disp: dict[str, float] = {}
    for ax, val in re.findall(r"^\s*d,all,(ux|uy|uz),([-+0-9.Ee]+)", ds_text, flags=re.M | re.I):
        disp[ax.lower()] = float(val)
    info["displacement_m"] = disp

    force_lines = []
    for l in lines:
        if not re.match(r"^\s*f,", l, flags=re.I) or l.strip().startswith("!"):
            continue
        parts = [p.strip() for p in l.split(",")]
        try:
            vals = [float(p) for p in parts[3:] if p]
        except ValueError:
            continue
        if any(abs(v) > 1e-12 for v in vals):
            force_lines.append(l.strip()[:120])
    info["force_loads"] = force_lines

    info["nlgeom"] = bool(re.search(r"^\s*nlgeom\s*,\s*on\b", ds_text, flags=re.M | re.I))
    info["autots"] = bool(re.search(r"^\s*autots\s*,\s*on\b", ds_text, flags=re.M | re.I))
    nsub = re.search(r"^\s*n(sub|subst)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", ds_text, flags=re.M | re.I)
    if nsub:
        info["substeps"] = {
            "initial": int(nsub.group(2)),
            "maximum": int(nsub.group(3)),
            "minimum": int(nsub.group(4)),
        }
    else:
        info["substeps"] = None
    info["outres_eppl"] = bool(re.search(r"^\s*outres\s*,.*eppl", ds_text, flags=re.M | re.I | re.S))
    return info


def parse_solve_health(mech_dir: str) -> dict[str, Any]:
    """Read generic solver/post-solve status from MECH logs (read-only).

    Recognizes standard ANSYS solver completion lines and error counters in
    ``solve.out`` plus ``*** ERROR ***`` / ``*** WARNING ***`` blocks in
    ``file0.err``. It also compares ``file.rst`` and ``ds.dat`` timestamps so a
    stale result file is not mistaken for the current solve.
    """
    health: dict[str, Any] = {
        "solve_out_present": False,
        "completed": False,
        "error_count": None,
        "warning_count": None,
        "file0_errors": 0,
        "file0_warnings": 0,
        "rst_present": False,
        "rst_size": 0,
        "stale_rst": False,
    }
    solve_out = os.path.join(mech_dir, "solve.out")
    if os.path.isfile(solve_out):
        health["solve_out_present"] = True
        text = _read_text(solve_out)
        health["completed"] = bool(
            re.search(r"\bANSYS RUN COMPLETED\b|\bSOLUTION IS DONE\b", text)
        )
        m = re.search(r"NUMBER OF ERROR MESSAGES ENCOUNTERED\s*=\s*([0-9]+)", text)
        if m:
            health["error_count"] = int(m.group(1))
        m = re.search(r"NUMBER OF WARNING MESSAGES ENCOUNTERED\s*=\s*([0-9]+)", text)
        if m:
            health["warning_count"] = int(m.group(1))

    err_path = os.path.join(mech_dir, "file0.err")
    if os.path.isfile(err_path):
        err_text = _read_text(err_path)
        health["file0_errors"] = len(re.findall(r"\*\*\*\s*ERROR\s*\*\*\*", err_text))
        health["file0_warnings"] = len(re.findall(r"\*\*\*\s*WARNING\s*\*\*\*", err_text))

    rst_path = os.path.join(mech_dir, "file.rst")
    if os.path.isfile(rst_path):
        health["rst_present"] = True
        health["rst_size"] = os.path.getsize(rst_path)
        ds_path = os.path.join(mech_dir, "ds.dat")
        if os.path.isfile(ds_path):
            try:
                health["stale_rst"] = (
                    os.path.getmtime(rst_path) + 2.0 < os.path.getmtime(ds_path)
                )
            except OSError:
                pass
    return health


def _apply_spec(
    spec: dict[str, Any],
    info: dict[str, Any],
) -> tuple[list[str], list[str]]:
    """Compare parsed ds.dat facts against the generic spec."""
    errors: list[str] = []
    warnings: list[str] = []

    geom = spec.get("geometry") or {}
    expected = geom.get("expected_extents_mm")
    if expected:
        bbox = info.get("bbox_mm")
        if not bbox:
            errors.append("geometry: ds.dat node block (NBLOCK) not found")
        else:
            tol = float(geom.get("tolerance_mm", 0.1))
            if isinstance(expected, dict):
                items = [(str(k).upper(), float(v)) for k, v in expected.items()]
            else:  # list [X, Y, Z]
                items = list(zip(("X", "Y", "Z"), [float(v) for v in expected]))
            for axis, want in items:
                got = bbox.get(axis)
                if got is None:
                    continue
                if abs(got - want) > max(tol, abs(want) * 0.001):
                    errors.append(f"geometry: {axis} extent = {got:.3f} mm, expected {want:g} mm (±{tol:g})")

    disp_spec = spec.get("displacement")
    if disp_spec:
        axis = str(disp_spec.get("axis", "")).lower()
        if axis not in ("ux", "uy", "uz"):
            errors.append("displacement spec: 'axis' must be ux/uy/uz")
        else:
            val = disp_spec.get("value_mm")
            if val is None:
                val = disp_spec.get("value_m", 0.0) * 1000.0
            got = info.get("displacement_m", {}).get(axis)
            if got is None:
                errors.append(f"displacement: d,all,{axis},<value> not found")
            else:
                tol_m = max(5e-5, abs(float(val)) / 1000.0 * 0.01)
                if abs(abs(got) - abs(float(val)) / 1000.0) > tol_m:
                    errors.append(f"displacement: {axis.upper()} = {got:g} m, expected ±{float(val) / 1000.0:g} m")
            if disp_spec.get("free_other_axes", True):
                for other in ("ux", "uy", "uz"):
                    if other == axis:
                        continue
                    if abs(info.get("displacement_m", {}).get(other, 0.0)) > 1e-12:
                        errors.append(f"displacement: {other.upper()} must stay free (zero constraint)")
            if not disp_spec.get("allow_force_load", False) and info.get("force_loads"):
                errors.append(f"displacement: force load applied while displacement-controlled: {info['force_loads'][0]}")

    if spec.get("fixed_support") and not info.get("fixed_support"):
        errors.append("boundary conditions: Fixed Support (d,all,all on one end) not found")

    settings = spec.get("analysis_settings") or {}
    if settings.get("large_deformation") and not info.get("nlgeom"):
        errors.append("analysis settings: Large Deflection (NLGEOM,ON) is not enabled")
    if settings.get("auto_time_stepping") and not info.get("autots"):
        errors.append("analysis settings: Auto Time Stepping (AUTOTS,ON) is not enabled")
    want_sub = settings.get("substeps")
    if want_sub:
        got_sub = info.get("substeps")
        if not got_sub:
            errors.append("analysis settings: substep command (NSUB/NSUBST) not found")
        else:
            for key in ("initial", "minimum", "maximum"):
                if key in want_sub and int(got_sub[key]) != int(want_sub[key]):
                    errors.append(
                        f"analysis settings: {key} substeps = {got_sub[key]}, expected {want_sub[key]}"
                    )
    if settings.get("plastic_strain_output") and not info.get("outres_eppl"):
        warnings.append("analysis settings: OUTRES does not explicitly request EPPL output")

    # material constants present in ds.dat (spec material values compared there)
    if spec.get("material"):
        want_e = spec["material"].get("youngs_modulus_mpa")
        want_nu = spec["material"].get("poisson")
        if want_e is not None:
            got_e = info.get("E_MPa")
            if got_e is None:
                errors.append("ds.dat: MP,EX,1 (Young's modulus) not found")
            elif abs(got_e - float(want_e)) > max(0.5, abs(float(want_e)) * 1e-6):
                errors.append(f"ds.dat: E = {got_e:g} MPa, expected {float(want_e):g} MPa")
        if want_nu is not None:
            got_nu = info.get("nu")
            if got_nu is None:
                errors.append("ds.dat: MP,NUXY,1 (Poisson's ratio) not found")
            elif abs(got_nu - float(want_nu)) > 0.002:
                errors.append(f"ds.dat: nu = {got_nu}, expected {float(want_nu)}")
        table = spec["material"].get("isotropic_hardening")
        if table:
            if info.get("plasticity_model") is None:
                errors.append("ds.dat: plasticity table TB,PLAS,...,MISO not found")
            elif info["plasticity_model"] != "MISO":
                errors.append(f"ds.dat: plasticity model = {info['plasticity_model']}, expected MISO")
            else:
                got_pts = info.get("plasticity_points", [])
                want_pts = [(float(p[0]), float(p[1])) for p in table]
                if len(got_pts) != len(want_pts):
                    errors.append(f"ds.dat: plasticity table has {len(got_pts)} rows, expected {len(want_pts)}")
                else:
                    for i, ((ge, gs), (we, ws)) in enumerate(zip(got_pts, want_pts)):
                        if abs(ge - we) > 1e-7 or abs(gs - ws) > max(0.5, abs(ws) * 1e-6):
                            errors.append(
                                f"ds.dat: plasticity row {i + 1} = ({ge:g}, {gs:g} MPa), expected ({we:g}, {ws:g} MPa)"
                            )
    return errors, warnings


def _normalize_spec(spec: Any) -> dict[str, Any]:
    if spec is None:
        return {}
    if isinstance(spec, dict):
        return spec
    if isinstance(spec, str):
        text = spec.strip()
        if os.path.isfile(text):
            text = _read_text(text)
        try:
            parsed = json.loads(text)
        except Exception as exc:
            raise ValueError(f"spec must be a dict or valid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("spec JSON must be an object")
        return parsed
    raise ValueError("spec must be a dict or JSON string")


def wb_audit_fea_project(
    project_path: Annotated[str, Field(description="Absolute path of the Workbench project (.wbpj file or its folder).")],
    spec: Annotated[dict[str, Any] | str | None, Field(description="Optional JSON requirement spec (dict or JSON string / path): material, geometry.expected_extents_mm, displacement, fixed_support, analysis_settings, result_objects, required_globs, require_results_file. Omit for generic integrity-only audit.")] = None,
) -> str:
    """Audit any Workbench project read-only against generic integrity rules + an optional spec.

    Always checks: external material/file references (`ANSYS%:%:Disk%:%:` / non-empty
    `SourceFileReference`), stale `.files.backup` / `_ProjectScratch` / `.lock` /
    crash journal, EngineeringData/MatML presence, geometry .scdoc & file.rst presence,
    solver completion/error counters in `solve.out` and `file0.err`, and whether
    `file.rst` is stale relative to `ds.dat`.
    Spec-driven checks: material definition, ds.dat geometry extents, displacement BC,
    fixed support, solver switches/substeps, result object names in project database,
    and required filename globs. No assignment-specific values are embedded.
    """
    spec_obj = _normalize_spec(spec)
    proj_dir, wbpj = _locate_project(project_path)
    files_root = _files_root(proj_dir, wbpj)
    dp0 = _find_dp0(files_root)

    errors: list[str] = []
    warnings: list[str] = []
    lines: list[str] = ["Workbench project audit: " + proj_dir, f"Project file: {os.path.basename(wbpj)}"]

    # ---- hygiene ----
    backup_dirs = sorted(
        d for d in os.listdir(proj_dir)
        if d.endswith(".backup") or d == "_ProjectScratch"
    )
    for d in backup_dirs:
        errors.append(
            f"stale Workbench {'backup' if d.endswith('.backup') else 'scratch'} directory present: {d} "
            "(move it out of the project folder while Workbench is closed; it causes invalid-directory "
            "and file.rst replacement prompts)"
        )
    if os.path.exists(os.path.join(files_root, ".lock")):
        errors.append("project is open or has a stale .lock file; close Workbench first (audit is read-only)")
    session_dir = os.path.join(files_root, "session_files")
    if os.path.isdir(session_dir):
        journals = sorted(f for f in os.listdir(session_dir) if "crashed" in f.lower() or f.lower().endswith(".wbjn"))
        if journals:
            warnings.append("stale session journal(s) present: " + ", ".join(journals[:3]))

    if not files_root or not os.path.isdir(files_root) or dp0 is None:
        errors.append("project _files/dp0 folder not found")
        return _format_audit(lines, errors, warnings)

    # ---- external references (whole project small text files) ----
    for root, dirs, names in os.walk(proj_dir):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for name in names:
            low = name.lower()
            if not (
                low.endswith((".wbpj", ".wbdp", ".engd", ".wbjn"))
                or low == "engineeringdata.xml"
            ):
                continue
            fp = os.path.join(root, name)
            if os.path.getsize(fp) > 5 * 1024 * 1024:
                continue
            rel = os.path.relpath(fp, proj_dir)
            for ref in external_reference_issues(_read_text(fp)):
                errors.append(f"{rel}: external reference -> {ref}")
    wbdp_path = os.path.join(dp0, "designPoint.wbdp")
    if os.path.isfile(wbdp_path):
        shown = 0
        for p in _absolute_paths_in_text(_read_text(wbdp_path)):
            if _is_builtin_or_temp(p) or p.lower().startswith(proj_dir.lower()):
                continue
            warnings.append(f"designPoint.wbdp records absolute path outside project: {p[:140]}")
            shown += 1
            if shown >= 3:
                break

    # ---- materials ----
    engd_path = os.path.join(dp0, "SYS", "ENGD", "EngineeringData.xml")
    materials: list[str] = []
    if os.path.isfile(engd_path):
        engd_text = _read_text(engd_path)
        materials = sorted(_material_blocks(engd_text))
        lines.append("EngineeringData materials: " + (", ".join(materials) if materials else "none"))
        mat_spec = spec_obj.get("material")
        if mat_spec:
            m_err, m_warn = _material_errors(engd_text, mat_spec)
            errors.extend(f"material: {e}" for e in m_err)
            warnings.extend(m_warn)
    else:
        errors.append(f"EngineeringData.xml not found: {engd_path}")

    mech_dir = os.path.join(dp0, "SYS", "MECH")
    matml = os.path.join(mech_dir, "MatML.xml")
    mat_spec = spec_obj.get("material") or {}
    want_mat = str(mat_spec.get("name", "")).strip()
    if os.path.isfile(matml):
        raw_matml = _read_text(matml)
        mech_mats = sorted({
            m.group(1).strip()
            for m in (
                re.search(r"<BulkDetails>.*?<Name>([^<]+)</Name>", blk, flags=re.S)
                for blk in re.findall(r"<Material>(.*?)</Material>", raw_matml, flags=re.S)
            )
            if m
        })
        lines.append("Mechanical MatML materials: " + (", ".join(mech_mats) if mech_mats else "none"))
        if want_mat and want_mat not in mech_mats:
            errors.append(f"Mechanical material database (MatML.xml) does not contain '{want_mat}' (material not assigned?)")
    else:
        warnings.append("Mechanical MatML.xml not found (maybe not solved yet)")

    # ---- geometry / required files / results file ----
    scdocs: list[str] = []
    all_rel: list[str] = []
    for root, _, names in os.walk(proj_dir):
        for name in names:
            rel = os.path.relpath(os.path.join(root, name), proj_dir).replace("\\", "/")
            all_rel.append(rel)
            if name.lower().endswith(".scdoc"):
                scdocs.append(rel)
    lines.append("Geometry .scdoc: " + (", ".join(scdocs[:4]) if scdocs else "none"))
    if not scdocs:
        warnings.append("no geometry .scdoc file found in the project folder")
    for pattern in spec_obj.get("required_globs") or []:
        if not any(fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(os.path.basename(rel), pattern) for rel in all_rel):
            errors.append(f"required file matching glob '{pattern}' is missing from the project folder")

    rst_path = os.path.join(mech_dir, "file.rst")
    require_rst = bool(spec_obj.get("require_results_file", True))
    if os.path.isfile(rst_path):
        lines.append(f"Result file file.rst present: {os.path.getsize(rst_path) / 1048576.0:.1f} MB")
    elif require_rst:
        errors.append(
            "result file file.rst is missing in MECH; do not use filesystem replace/delete - "
            "finish the solve in Workbench first"
        )
    else:
        warnings.append("result file file.rst not present yet")

    # ---- solver / post-solve log health ----
    health = parse_solve_health(mech_dir)
    if health["solve_out_present"]:
        lines.append(
            "Solve log: completed={completed}, errors={errors}, warnings={warnings}; "
            "file0.err errors={fe}, warnings={fw}".format(
                completed="yes" if health["completed"] else "no",
                errors=health["error_count"] if health["error_count"] is not None else "n/a",
                warnings=health["warning_count"] if health["warning_count"] is not None else "n/a",
                fe=health["file0_errors"], fw=health["file0_warnings"],
            )
        )
        if health["error_count"] and health["error_count"] > 0:
            errors.append(
                f"solve.out reports {health['error_count']} solver error(s); solve did not complete cleanly"
            )
        if not health["completed"]:
            errors.append(
                "solve.out has no solver-completion marker; the solve was interrupted or failed before finishing"
            )
    else:
        warnings.append("solve.out not found: cannot verify solver completion from logs")
    if health["file0_errors"]:
        errors.append(f"file0.err contains {health['file0_errors']} solver ERROR block(s)")
    if health["rst_present"] and health["stale_rst"]:
        errors.append(
            "result file file.rst is older than ds.dat (stale result, not from the current model); "
            "re-solve in Workbench instead of filesystem replacement"
        )
    if require_rst and health["rst_present"] and health["solve_out_present"] and not health["completed"]:
        errors.append("file.rst exists but logs do not show a completed solve")

    # ---- ds.dat ----
    ds_path = os.path.join(mech_dir, "ds.dat")
    if not os.path.isfile(ds_path):
        errors.append(f"ds.dat not found: {ds_path}")
        return _format_audit(lines, errors, warnings)
    info = parse_ds_dat(_read_text(ds_path))
    lines.append(
        "ds.dat material: "
        + (
            f"E={info['E_MPa']:g} MPa, nu={info.get('nu')}"
            if "E_MPa" in info else "E/nu not found"
        )
        + (
            f", plasticity={info['plasticity_model']} {len(info.get('plasticity_points', []))} rows"
            if info.get("plasticity_model") else ", plasticity=none"
        )
    )
    if "bbox_mm" in info:
        b = info["bbox_mm"]
        lines.append(f"ds.dat geometry extents (mm): X={b['X']:.3f}, Y={b['Y']:.3f}, Z={b['Z']:.3f}")
    lines.append(
        f"ds.dat BCs: fixed_support={'yes' if info['fixed_support'] else 'no'}, "
        f"displacement_m={info['displacement_m']}, force_loads={len(info['force_loads'])}"
    )
    sub = info.get("substeps")
    lines.append(
        f"ds.dat solver: nlgeom={'on' if info['nlgeom'] else 'off'}, autots={'on' if info['autots'] else 'off'}, "
        + (f"substeps initial/max/min={sub['initial']}/{sub['maximum']}/{sub['minimum']}" if sub else "substeps=n/a")
    )

    s_err, s_warn = _apply_spec(spec_obj, info)
    errors.extend(s_err)
    warnings.extend(s_warn)

    # ---- result objects (generic names from spec) ----
    result_names = spec_obj.get("result_objects") or []
    if result_names:
        mechdb = os.path.join(dp0, "global", "MECH", "SYS.mechdb")
        if not os.path.isfile(mechdb):
            errors.append(f"project database not found: {mechdb}")
        else:
            with open(mechdb, "rb") as fh:
                raw = fh.read()
            txt = raw.decode("utf-16-le", errors="ignore") + "\n" + raw.decode("utf-8", errors="ignore")
            for name in result_names:
                if str(name) not in txt:
                    errors.append(f"result object not found in project database: {name}")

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
