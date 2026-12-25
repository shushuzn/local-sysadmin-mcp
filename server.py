#!/usr/bin/env python3
"""Local sysadmin MCP server built with the official MCP Python SDK.

Exposes environment-variable management, ANSYS/FlexNet license diagnostics,
and ANSYS APDL finite-element analysis.
Transport: stdio (newline-delimited JSON-RPC handled by the SDK).
"""

import asyncio
import glob
import os
import re
import socket
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import Field

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None

SERVER_NAME = "local-sysadmin"

SOLVER = r"D:\Program Files\ANSYS Inc\v211\ANSYS\bin\winx64\ansys211.exe"
LICENSE_FILE = (
    r"D:\Program Files\ANSYS Inc\Shared Files\Licensing\license_files\ansyslmd.lic"
)
FEA_WORKDIR = r"D:\OpenClaw\2026-12-10-22-40-10\fea-work"

server = MCPServer(
    name=SERVER_NAME,
    title="Local Sysadmin",
    description=(
        "Manage Windows environment variables, inspect ANSYS licensing, run ANSYS APDL "
        "finite-element analyses, automate ANSYS Workbench 2021 R1 axial-tension "
        "experiments, build Word reports and package deliverables."
    ),
    version="4.2.0",
)

Scope = Annotated[
    Literal["User", "Machine", "Process"],
    Field(description="Scope: User (current user), Machine (all users), or Process (server only)."),
]


def _expand(path: str) -> str:
    return os.path.abspath(os.path.expandvars(os.path.expanduser(path)))


def _broadcast_environment_change() -> None:
    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.SendMessageTimeoutW.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p,
            ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
        ]
        user32.SendMessageTimeoutW(0xFFFF, 0x001A, None, "Environment", 0x0002, 1000, None)
    except Exception:
        pass


def _open_registry_key(scope: str, write: bool):
    if winreg is None:
        raise RuntimeError("Windows registry access is unavailable on this platform.")
    if scope == "User":
        root, subkey = winreg.HKEY_CURRENT_USER, "Environment"
    elif scope == "Machine":
        root, subkey = (
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
        )
    else:
        raise ValueError("scope must be User, Machine, or Process")
    access = winreg.KEY_SET_VALUE if write else winreg.KEY_READ
    return winreg.OpenKey(root, subkey, 0, access)


# ---------------------------------------------------------------------------
# Environment variables
# ---------------------------------------------------------------------------

@server.tool(description="Set a Windows environment variable at User, Machine, or Process scope.")
def set_env_var(
    name: Annotated[str, Field(description="Variable name.")],
    value: Annotated[str, Field(description="Variable value.")],
    scope: Scope = "User",
) -> str:
    if not name or not isinstance(name, str):
        raise ValueError("name must be a non-empty string")
    if not isinstance(value, str):
        value = str(value)
    if scope == "Process":
        os.environ[name] = value
        return f"Process environment variable {name} set for this server process only."
    key = _open_registry_key(scope, True)
    try:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    finally:
        winreg.CloseKey(key)
    _broadcast_environment_change()
    return f"{scope} environment variable {name} set to: {value}"


@server.tool(description="Read an environment variable from User, Machine, or Process scope.")
def get_env_var(
    name: Annotated[str, Field(description="Variable name.")],
    scope: Scope = "User",
) -> str:
    if not name or not isinstance(name, str):
        raise ValueError("name must be a non-empty string")
    if scope == "Process":
        value = os.environ.get(name)
    else:
        key = _open_registry_key(scope, False)
        try:
            try:
                value, _ = winreg.QueryValueEx(key, name)
            except FileNotFoundError:
                value = None
        finally:
            winreg.CloseKey(key)
    if value is None:
        return f"{scope} environment variable {name} is not set."
    return f"{scope} environment variable {name} = {value}"


@server.tool(description="Test whether a TCP host:port is reachable from this machine.")
def check_tcp_port(
    host: Annotated[str, Field(description="Hostname or IP address.")],
    port: Annotated[int, Field(description="TCP port number.")],
    timeout: Annotated[float, Field(description="Timeout in seconds. Defaults to 3.")] = 3.0,
) -> str:
    if not host:
        raise ValueError("host must be a non-empty string")
    try:
        with socket.create_connection((host, int(port)), timeout=float(timeout)) as sock:
            local = sock.getsockname()
            return f"TCP {host}:{port} is reachable (local endpoint {local[0]}:{local[1]})."
    except Exception as exc:
        return f"TCP {host}:{port} is unreachable: {type(exc).__name__}: {exc}"


# ---------------------------------------------------------------------------
# License diagnostics
# ---------------------------------------------------------------------------

@server.tool(
    description="Summarize the latest ANSYS licensing client log, including license search paths and checked-out features."
)
def parse_ansys_license_log(
    log_path: Annotated[str | None, Field(description="Optional explicit log path.")] = None,
) -> str:
    if log_path:
        path = _expand(log_path)
        if not os.path.isfile(path):
            raise FileNotFoundError(f"Log file not found: {path}")
    else:
        base = os.path.join(os.environ.get("TEMP") or os.environ.get("TMP") or "", ".ansys")
        candidates = glob.glob(os.path.join(base, "ansyscl*.log"))
        if not candidates:
            raise FileNotFoundError(f"No ansyscl*.log found under {base}")
        path = max(candidates, key=os.path.getmtime)

    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        lines = handle.read().splitlines()

    fnp_paths = [
        line.strip() for line in lines
        if "ANSYSCL_FNP_PATH=" in line or "ANSYSCL_FNP_PATH_USED=" in line
    ]
    checkouts, split_checkouts = [], []
    for line in lines:
        parts = line.split()
        if len(parts) >= 4 and parts[2] == "CHECKOUT":
            checkouts.append(parts[3])
        elif len(parts) >= 4 and parts[2] == "SPLIT_CHECKOUT":
            split_checkouts.append(parts[3])
    unreachable = [
        line.strip() for line in lines if "Unable to connect to FLEXlm path" in line
    ]

    summary = [f"Log: {path}", f"Total lines: {len(lines)}", "License search paths:"]
    summary.extend(f"  {item}" for item in fnp_paths if item)
    summary.append(f"CHECKOUT features ({len(checkouts)}): {', '.join(checkouts) or 'none'}")
    summary.append(
        f"SPLIT_CHECKOUT features ({len(split_checkouts)}): "
        f"{', '.join(split_checkouts) or 'none'}"
    )
    summary.append(f"Unreachable server notices ({len(unreachable)}):")
    summary.extend(f"  {item}" for item in unreachable if item)
    return "\n".join(summary)


@server.tool(description="Check whether a FlexNet license file contains the required features.")
def verify_license_file(
    path: Annotated[str, Field(description="Path to the license file.")],
    required_features: Annotated[list[str] | None, Field(description="Feature names that must be present.")] = None,
) -> str:
    path = _expand(path)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"License file not found: {path}")
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    features = set(
        re.findall(r"^\s*(?:INCREMENT|FEATURE)\s+(\S+)", text, flags=re.MULTILINE)
    )
    lines = [f"License file: {path}", f"Distinct features found: {len(features)}"]
    if required_features:
        required = [str(item) for item in required_features]
        missing = [item for item in required if item not in features]
        lines.append(
            "Missing required features: " + ", ".join(missing) if missing
            else "All required features are present: " + ", ".join(required)
        )
    else:
        lines.append("First features (up to 20): " + ", ".join(sorted(features)[:20]))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Finite element analysis (ANSYS APDL)
# ---------------------------------------------------------------------------

def _check_jobname(jobname: str) -> str:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", jobname or ""):
        raise ValueError("jobname must start with a letter and contain only letters, digits, or underscores")
    return jobname


def _parse_ansys_output(out_path: str) -> str:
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


async def _run_solver(jobname: str, timeout: float) -> tuple[int, str, str]:
    """Run ANSYS in batch mode. Returns (returncode, output_path, stderr)."""
    jobname = _check_jobname(jobname)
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


@server.tool(description="Report the ANSYS solver, license file, and FEA working directory configuration.")
def get_fea_environment() -> str:
    return "\n".join([
        f"Solver: {SOLVER}",
        f"Solver exists: {os.path.isfile(SOLVER)}",
        f"License file: {LICENSE_FILE}",
        f"License exists: {os.path.isfile(LICENSE_FILE)}",
        f"FEA workdir: {FEA_WORKDIR}",
        f"Workdir exists: {os.path.isdir(FEA_WORKDIR)}",
    ])


@server.tool(
    description=(
        "Write an APDL script to the FEA workdir and solve it with ANSYS in batch mode. "
        "Returns the parsed output summary."
    )
)
async def fea_run_apdl(
    script: Annotated[str, Field(description="Full APDL script text to execute.")],
    jobname: Annotated[str, Field(description="Job name (letters, digits, underscores).")],
    timeout: Annotated[float, Field(description="Timeout in seconds. Defaults to 600.")] = 600.0,
) -> str:
    jobname = _check_jobname(jobname)
    os.makedirs(FEA_WORKDIR, exist_ok=True)
    inp = os.path.join(FEA_WORKDIR, f"{jobname}.inp")
    with open(inp, "w", encoding="utf-8", errors="replace") as handle:
        handle.write(script)
    returncode, out, stderr = await _run_solver(jobname, timeout)
    report = _parse_ansys_output(out)
    return "\n".join([
        f"Job: {jobname}",
        f"Input: {inp}",
        f"Process return code: {returncode}",
        report,
        f"Stderr: {stderr.strip() or '(empty)'}",
    ])


@server.tool(
    description=(
        "Run a parameterized linear static analysis of a cantilever beam (BEAM188), "
        "with an analytical solution for comparison."
    )
)
async def fea_cantilever_static(
    length: Annotated[float, Field(description="Beam length in mm.")] = 1000.0,
    section_type: Annotated[
        Literal["rect", "circle"],
        Field(description="Section type: rect (width x height) or circle (diameter)."),
    ] = "rect",
    width: Annotated[float, Field(description="Section width in mm (rect only).")] = 100.0,
    height: Annotated[float, Field(description="Section height in mm (rect only).")] = 100.0,
    diameter: Annotated[float, Field(description="Section diameter in mm (circle only).")] = 50.0,
    youngs_modulus: Annotated[float, Field(description="Young's modulus in MPa (N/mm^2).")] = 200000.0,
    force_y: Annotated[float, Field(description="Tip force in Y direction in N (negative = downward).")] = -1000.0,
    mesh_divisions: Annotated[int, Field(description="Number of beam elements along the length.")] = 10,
    jobname: Annotated[str, Field(description="Job name (letters, digits, underscores).")] = "cantilever",
    timeout: Annotated[float, Field(description="Timeout in seconds. Defaults to 600.")] = 600.0,
) -> str:
    jobname = _check_jobname(jobname)
    if length <= 0 or youngs_modulus <= 0 or mesh_divisions < 1:
        raise ValueError("length and youngs_modulus must be positive, mesh_divisions >= 1")

    import math

    if section_type == "rect":
        if width <= 0 or height <= 0:
            raise ValueError("width and height must be positive for a rectangular section")
        section_cmd = "SECTYPE,1,BEAM,RECT\nSECDATA," + f"{width},{height}"
        inertia = width * height ** 3 / 12.0
        c_max = height / 2.0
        inertia_label = "b*h^3/12"
    elif section_type == "circle":
        if diameter <= 0:
            raise ValueError("diameter must be positive for a circular section")
        radius = diameter / 2.0
        section_cmd = "SECTYPE,1,BEAM,CSOLID\nSECDATA," + f"{radius:.10g}"
        inertia = math.pi * diameter ** 4 / 64.0
        c_max = radius
        inertia_label = "pi*d^4/64"
    else:
        raise ValueError("section_type must be 'rect' or 'circle'")

    tip = mesh_divisions + 1
    script = f"""/PREP7
/TITLE,Cantilever beam static analysis - MCP
ET,1,BEAM188
{section_cmd}
MP,EX,1,{youngs_modulus}
MP,PRXY,1,0.3
*DO,i,1,{tip}
  N,i,{(1.0):.6f}*(i-1)*{length}/{mesh_divisions},0,0
*ENDDO
*DO,i,1,{mesh_divisions}
  E,i,i+1
*ENDDO
D,1,ALL,0
F,{tip},FY,{force_y}
FINISH
/SOLU
ANTYPE,STATIC
SOLVE
FINISH
/POST1
SET,LAST
*GET,UY_TIP,NODE,{tip},U,Y
*GET,ROTZ_TIP,NODE,{tip},ROT,Z
FINISH
/EXIT,NOSAVE
"""
    os.makedirs(FEA_WORKDIR, exist_ok=True)
    inp = os.path.join(FEA_WORKDIR, f"{jobname}.inp")
    with open(inp, "w", encoding="utf-8", errors="replace") as handle:
        handle.write(script)

    returncode, out, stderr = await _run_solver(jobname, timeout)
    report = _parse_ansys_output(out)

    # Analytical Euler-Bernoulli solution for a cantilever with tip load.
    delta_analytic = force_y * length ** 3 / (3.0 * youngs_modulus * inertia)
    theta_analytic = force_y * length ** 2 / (2.0 * youngs_modulus * inertia)
    stress_analytic = abs(force_y) * length * c_max / inertia

    if section_type == "rect":
        section_desc = f"rectangular {width} x {height} mm"
    else:
        section_desc = f"circular d={diameter} mm (radius {diameter / 2.0} mm)"

    return "\n".join([
        f"Job: {jobname}",
        f"Section: {section_desc}",
        f"Mesh: {mesh_divisions} BEAM188 elements",
        f"Section inertia ({inertia_label}): {inertia:.6g} mm^4",
        f"Analytical tip UY: {delta_analytic:.6g} mm, tip ROTZ: {theta_analytic:.6g} rad",
        f"Analytical max bending stress: {stress_analytic:.6g} MPa",
        f"Process return code: {returncode}",
        report,
        f"Stderr: {stderr.strip() or '(empty)'}",
    ])


@server.tool(description="Parse the output of an existing ANSYS batch job in the FEA workdir.")
def fea_read_results(
    jobname: Annotated[str, Field(description="Job name whose .out file should be parsed.")],
) -> str:
    jobname = _check_jobname(jobname)
    out = os.path.join(FEA_WORKDIR, f"{jobname}.out")
    if not os.path.isfile(out):
        raise FileNotFoundError(f"Output file not found: {out}")
    return _parse_ansys_output(out)


@server.tool(description="List ANSYS batch jobs and result files in the FEA workdir.")
def fea_list_jobs() -> str:
    os.makedirs(FEA_WORKDIR, exist_ok=True)
    entries = []
    for ext in ("inp", "out", "rst"):
        for path in sorted(glob.glob(os.path.join(FEA_WORKDIR, f"*.{ext}"))):
            stat = os.stat(path)
            entries.append(f"{os.path.basename(path):32s} {stat.st_size:>10d} bytes")
    return "\n".join([f"FEA workdir: {FEA_WORKDIR}", *entries]) if entries else "No FEA files found."


# ---------------------------------------------------------------------------
# v4.0.0 additions: axial bar, Workbench automation, report generation, packaging
# ---------------------------------------------------------------------------

from ansys_common import FEA_WORKDIR as _FEA_WORKDIR  # noqa: E402
from fea_axial import fea_axial_bar_static as _fea_axial_bar_static  # noqa: E402
from fea_workbench import (  # noqa: E402
    wb_audit_solution as _wb_audit_solution,
    wb_check_environment as _wb_check_environment,
    wb_run_axial_bar_experiment as _wb_run_axial_bar_experiment,
    wb_run_journal as _wb_run_journal,
)
from fea_exp2_report import report_build_exp2 as _report_build_exp2  # noqa: E402
from office_report import (  # noqa: E402
    report_build_exp1 as _report_build_exp1,
    report_remove_highlight as _report_remove_highlight,
)
from packaging import (  # noqa: E402
    check_fea_submission as _check_fea_submission,
    package_fea_deliverables as _package_fea_deliverables,
)
from report_compliance import (  # noqa: E402
    report_list_answer_fields as _report_list_answer_fields,
    report_validate_template as _report_validate_template,
)
from rst_reader import fea_rst_summary as _fea_rst_summary  # noqa: E402

server.tool(
    description=(
        "Run a parameterised ANSYS APDL (SOLID185) axial tension analysis of a rectangular bar "
        "with fixed left end and uniform tensile traction on the right end. Returns maximum axial "
        "displacement, mid-span stress/strain and theoretical comparison."
    )
)(_fea_axial_bar_static)

server.tool(
    description=(
        "Check the ANSYS Workbench 2021 R1 batch automation environment: RunWB2 path, license file, "
        "FEA work directory and Python dependencies (python-docx, lxml, Pillow)."
    )
)(_wb_check_environment)

server.tool(
    description=(
        "Run the ANSYS Workbench 2021 R1 axial-tension workflow in batch mode with the same "
        "model content as the manual GUI steps: SpaceClaim block geometry at a configurable "
        "sketch origin (no named selections), face-sizing mesh control on all 6 faces, fixed "
        "support and axial force scoped by geometry face selection, directional deformation, "
        "total deformation, normal stress, normal elastic strain, solve and mid-span probe "
        "values. Contour screenshots are not exported."
    )
)(_wb_run_axial_bar_experiment)

server.tool(
    description=(
        "Execute an arbitrary ANSYS Workbench journal (.wbjn) script in batch mode (-B -R), "
        "optionally opening an existing .wbpj project."
    )
)(_wb_run_journal)

server.tool(
    description=(
        "Fill the Experiment 1 report template (parameters, theory derivations, FEA results, error "
        "comparison table) and insert geometry/contour screenshots into a new Word report."
    )
)(_report_build_exp1)

server.tool(
    description=(
        "Remove yellow highlight backgrounds from a .docx report. Optionally restrict removal to "
        "paragraphs containing specific text (for example a filled class name)."
    )
)(_report_remove_highlight)

server.tool(
    description=(
        "Package Workbench source files (.wbpj, *_files, geometry, results, images) into a .zip "
        "archive; automatically skips .lock / session_files/journal2.wbjn / temp files and verifies "
        "every member byte-for-byte against the source with SHA-256."
    )
)(_package_fea_deliverables)

server.tool(
    description=(
        "List every yellow-highlighted answer field (paragraphs and table cells) in a report "
        "template or document, to know exactly which items are allowed to be filled."
    )
)(_report_list_answer_fields)

server.tool(
    description=(
        "Strictly validate a generated report against its official template: only yellow-highlighted "
        "fields, requested substitution lines, answered instruction paragraphs and screenshot "
        "placeholders may differ; returns PASS/FAIL and every violation."
    )
)(_report_validate_template)

server.tool(
    description=(
        "Build the Experiment 2 three-point bending report from the official template: fills only "
        "yellow-highlighted fields, writes the substitution lines and geometry answer, embeds 4 real "
        "screenshots, computes theory/errors, refuses total-deformation-as-deflection and runs the "
        "strict template compliance check automatically."
    )
)(_report_build_exp2)

server.tool(
    description=(
        "Audit a submission folder or .zip before delivery: naming (学号-姓名-实验2), required "
        "deliverables, stale .lock / journal2.wbjn junk, wbpj relative file references and foreign "
        "student-ID residue. Read-only."
    )
)(_check_fea_submission)

server.tool(
    description=(
        "Audit a solved Workbench project without opening the GUI: reads ds.dat / solve.out / file0.err "
        "and reports mesh, geometry bbox, material, contacts, solver errors, convergence and zero-stiffness "
        "pivot directions (warning that Total Deformation must not be used as deflection)."
    )
)(_wb_audit_solution)

server.tool(
    description=(
        "Read an ANSYS .rst with POST1 and summarise the specimen: directional displacement along the "
        "load axis (deflection), SX max/min, Z displacement min/max/mean/std over all specimen nodes and "
        "Total Deformation, with an explicit rigid-drift warning and the deflection value to report."
    )
)(_fea_rst_summary)


if __name__ == "__main__":
    server.run(transport="stdio")
