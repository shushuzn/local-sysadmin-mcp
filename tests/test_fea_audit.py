# -*- coding: utf-8 -*-
import zipfile

from docx import Document

from fea_audit import wb_audit_fea_project
from packaging import check_fea_submission, package_fea_deliverables

SID = "000000000000"
NAME = "示例姓名"
TOP = f"{SID}-{NAME}-实验N"
STEM = f"{TOP}-有限元模拟"

MATERIAL = {
    "name": "示例材料",
    "youngs_modulus_mpa": 123456,
    "poisson": 0.25,
    "isotropic_hardening": [[0.0, 100.0], [0.01, 120.0], [0.05, 150.0]],
    "require_unique_id": True,
}
SPEC = {
    "material": MATERIAL,
    "geometry": {"expected_extents_mm": {"X": 5.0, "Y": 5.0, "Z": 40.0}, "tolerance_mm": 0.05},
    "displacement": {"axis": "uz", "value_mm": 2.0},
    "fixed_support": True,
    "analysis_settings": {
        "large_deformation": True,
        "auto_time_stepping": True,
        "substeps": {"initial": 50, "minimum": 10, "maximum": 100},
    },
    "result_objects": ["示例应力", "示例应变", "示例反力"],
    "required_globs": ["*-示例几何.scdoc"],
    "require_results_file": True,
}


def _engd_text(stress_row=None, young="123456", nu="0.25", include_guid=True, material="示例材料"):
    if stress_row is None:
        stress_row = ",".join(f"{p[1]:g}" for p in MATERIAL["isotropic_hardening"])
    strain_row = ",".join(f"{p[0]:g}" for p in MATERIAL["isotropic_hardening"])
    guid = (
        '<PropertyData property="pr15"><Data format="string">-</Data>'
        '<ParameterValue parameter="pa99" format="string"><Data>g</Data>'
        '<Qualifier name="guid">00000000-0000-0000-0000-000000000000</Qualifier>'
        "</ParameterValue></PropertyData>"
        if include_guid
        else ""
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<EngineeringData>
  <Materials><MatML_Doc>
    <Metadata>
      <PropertyDetails id="pr13"><Name>Elasticity</Name></PropertyDetails>
      <PropertyDetails id="pr15"><Name>Material Unique Id</Name></PropertyDetails>
      <PropertyDetails id="pr16"><Name>Isotropic Hardening</Name></PropertyDetails>
    </Metadata>
    <Material><BulkDetails><Name>{material}</Name>
      <PropertyData property="pr13">
        <Data format="string">-</Data>
        <ParameterValue parameter="pa1" format="float"><Data>{young}</Data></ParameterValue>
        <ParameterValue parameter="pa2" format="float"><Data>{nu}</Data></ParameterValue>
      </PropertyData>
      {guid}
      <PropertyData property="pr16">
        <Data format="string">-</Data>
        <ParameterValue parameter="pa3" format="float"><Data>{stress_row}</Data></ParameterValue>
        <ParameterValue parameter="pa4" format="float"><Data>{strain_row}</Data></ParameterValue>
      </PropertyData>
    </BulkDetails></Material>
  </MatML_Doc></Materials>
</EngineeringData>
"""


def _ds_text(disp="2.e-003", nsub="50,100,10", force_line="", plasticity=True):
    row = "\n".join(
        f"TBPT,,{e:g},{s * 1e6:g}" for e, s in MATERIAL["isotropic_hardening"]
    )
    tb = f"TB,PLAS,1,1,{len(MATERIAL['isotropic_hardening'])},MISO\n{row}" if plasticity else ""
    nodes = "\n".join(
        [
            f"{1:9d}{0.0:20.13E}{0.0:20.13E}{0.0:20.13E}",
            f"{2:9d}{0.005:20.13E}{0.0:20.13E}{0.0:20.13E}",
            f"{3:9d}{0.0:20.13E}{0.005:20.13E}{0.0:20.13E}",
            f"{4:9d}{0.005:20.13E}{0.005:20.13E}{0.04:20.13E}",
        ]
    )
    return "\n".join([
        "NBLOCK,3,,4",
        "(1i9,3e20.9e3)",
        nodes,
        "MP,EX,1,123456000000,\t! Pa",
        "MP,NUXY,1,0.25,",
        tb,
        "/com,*********** Fixed Supports ***********",
        "cmsel,s,_FIXEDSU",
        "d,all,all",
        f"d,all,uz,{disp}",
        force_line,
        "nlgeom,on",
        "autots,on",
        f"nsub,{nsub},OFF",
        "outres,eppl,all,",
    ])


def _make_project(root, engd=None, ds=None, extra_backup=False, with_lock=False,
                  with_geom=True, with_rst=True, matml_name="示例材料", wbdp_text=None):
    folder = root / TOP
    files = folder / f"{STEM}_files" / "dp0"
    engd_dir = files / "SYS" / "ENGD"
    mech = files / "SYS" / "MECH"
    global_mech = files / "global" / "MECH"
    for d in (engd_dir, mech, global_mech):
        d.mkdir(parents=True)
    wbpj = folder / f"{STEM}.wbpj"
    wbpj.write_text('{"DisplayText": "' + wbpj.name + '"}', encoding="utf-8")
    (engd_dir / "EngineeringData.xml").write_text(engd or _engd_text(), encoding="utf-8")
    (files / "designPoint.wbdp").write_text(
        wbdp_text if wbdp_text is not None else "<wbdp>SourceFileReference: None</wbdp>",
        encoding="utf-8",
    )
    (mech / "MatML.xml").write_text(
        f"<EngineeringData><Materials><MatML_Doc><Material><BulkDetails>"
        f"<Name>{matml_name}</Name></BulkDetails></Material></MatML_Doc></Materials></EngineeringData>",
        encoding="utf-8",
    )
    (mech / "ds.dat").write_text(ds or _ds_text(), encoding="utf-8")
    (global_mech / "SYS.mechdb").write_bytes(
        "示例应力 示例应变 示例反力 示例材料".encode("utf-16-le")
    )
    if with_rst:
        (mech / "file.rst").write_bytes(b"rst")
    if with_geom:
        (folder / f"{TOP}-示例几何.scdoc").write_bytes(b"scdoc")
    if with_lock:
        (folder / f"{STEM}_files" / ".lock").write_text("lock", encoding="utf-8")
    if extra_backup:
        backup = folder / f".{STEM}_files.backup" / "dp0" / "SYS" / "MECH"
        backup.mkdir(parents=True)
        (backup / "file.rst").write_bytes(b"old")
    return folder, wbpj


def test_conforming_project_passes_with_spec(tmp_path):
    _, wbpj = _make_project(tmp_path)
    rep = wb_audit_fea_project(str(wbpj), spec=SPEC)
    assert "Conclusion: PASS" in rep
    assert "EngineeringData materials: 示例材料" in rep
    assert "plasticity=MISO 3 rows" in rep
    assert "X=5.000" in rep
    assert "substeps initial/max/min=50/100/10" in rep


def test_integrity_only_audit_without_spec(tmp_path):
    _, wbpj = _make_project(tmp_path)
    rep = wb_audit_fea_project(str(wbpj))
    assert "Conclusion: PASS" in rep
    assert "EngineeringData materials: 示例材料" in rep
    assert "Geometry .scdoc:" in rep


def test_external_material_source_is_critical(tmp_path):
    bad_wbdp = (
        '<ArrayEntry Index="0">示例材料::ANSYS%:%:Disk%:%:'
        'D%:\\external\\proj_files\\dp0\\SYS\\ENGD\\EngineeringData.xml::示例材料</ArrayEntry>'
    )
    _, wbpj = _make_project(tmp_path, wbdp_text=bad_wbdp)
    rep = wb_audit_fea_project(str(wbpj), spec=SPEC)
    assert "ISSUES FOUND" in rep
    assert "external reference" in rep
    assert "D:\\external\\proj_files" in rep


def test_spec_material_and_plasticity_mismatch_fail(tmp_path):
    _, wbpj = _make_project(
        tmp_path / "a",
        engd=_engd_text(stress_row="100,120"),
        matml_name="其他材料",
        ds=_ds_text(plasticity=False),
    )
    rep = wb_audit_fea_project(str(wbpj), spec=SPEC)
    assert "hardening stress row" in rep
    assert "does not contain '示例材料'" in rep
    assert "TB,PLAS" in rep


def test_spec_process_violations_fail(tmp_path):
    _, wbpj = _make_project(
        tmp_path,
        ds=_ds_text(disp="8.e-003", nsub="10,20,5", force_line="f,all,fz,800"),
        extra_backup=True,
        with_lock=True,
        with_geom=False,
        with_rst=False,
    )
    rep = wb_audit_fea_project(str(wbpj), spec=SPEC)
    assert "stale Workbench backup directory present" in rep
    assert ".lock file" in rep
    assert "required file matching glob '*-示例几何.scdoc' is missing" in rep
    assert "file.rst is missing" in rep
    assert "displacement: UZ" in rep
    assert "initial substeps" in rep
    assert "force load applied" in rep
    assert "extent" in rep


def test_spec_accepts_json_string(tmp_path):
    import json

    _, wbpj = _make_project(tmp_path)
    rep = wb_audit_fea_project(str(wbpj), spec=json.dumps(SPEC))
    assert "Conclusion: PASS" in rep


def test_packaging_flags_external_refs_backup_and_required_geometry_pattern(tmp_path):
    folder, _ = _make_project(tmp_path)
    (folder / f"{TOP}-示例几何.scdoc").unlink()
    backup = folder / f".{STEM}_files.backup"
    backup.mkdir()
    (backup / "file.rst").write_bytes(b"old")
    wbdp = folder / f"{STEM}_files" / "dp0" / "designPoint.wbdp"
    wbdp.write_text(
        '<ArrayEntry>示例材料::ANSYS%:%:Disk%:%:E%:\\other\\EngineeringData.xml::示例材料</ArrayEntry>',
        encoding="utf-8",
    )
    d = Document()
    d.add_paragraph("报告")
    d.save(str(folder / f"{TOP}实验报告.docx"))

    res = check_fea_submission(
        str(folder), experiment_no=None, required_geometry_pattern="*-示例几何.scdoc"
    )
    assert "external file/material reference" in res
    assert "stale Workbench backup/scratch directory" in res
    assert "required geometry file matching '*-示例几何.scdoc' is missing" in res

    out = tmp_path / "pkg.zip"
    pres = package_fea_deliverables(str(folder), str(out))
    assert "Skipped backup/scratch directories" in pres
    with zipfile.ZipFile(out) as zf:
        assert all(".backup" not in n for n in zf.namelist())


def test_journal_refuses_open_project(tmp_path):
    import asyncio
    import pytest
    import fea_workbench as fw

    _, wbpj = _make_project(tmp_path)
    lock = wbpj.parent / f"{STEM}_files" / ".lock"
    lock.write_text("x", encoding="utf-8")
    with pytest.raises(RuntimeError, match="open in Workbench"):
        asyncio.run(fw.wb_run_journal("print('x')", project_path=str(wbpj)))


def _write_solve_out(mech, errors=0, completed=True):
    body = (
        " *** ANSYS SOLVER OUTPUT ***\n"
        f" NUMBER OF ERROR MESSAGES ENCOUNTERED={errors}\n"
        " NUMBER OF WARNING MESSAGES ENCOUNTERED=1\n"
    )
    if completed:
        body += " DISTRIBUTED ANSYS RUN COMPLETED\n"
    (mech / "solve.out").write_text(body, encoding="utf-8")


def test_clean_solve_log_reports_health(tmp_path):
    folder, wbpj = _make_project(tmp_path)
    mech = folder / f"{STEM}_files" / "dp0" / "SYS" / "MECH"
    _write_solve_out(mech)
    (mech / "file0.err").write_text("*** WARNING ***\nshape checking inactive\n", encoding="utf-8")
    rep = wb_audit_fea_project(str(wbpj), spec=SPEC)
    assert "Conclusion: PASS" in rep
    assert "Solve log: completed=yes, errors=0, warnings=1" in rep
    assert "file0.err errors=0, warnings=1" in rep


def test_solver_errors_and_incomplete_run_fail_audit(tmp_path):
    folder, wbpj = _make_project(tmp_path / "a")
    mech = folder / f"{STEM}_files" / "dp0" / "SYS" / "MECH"
    _write_solve_out(mech, errors=3, completed=False)
    (mech / "file0.err").write_text("*** ERROR ***\n*** ERROR ***\n", encoding="utf-8")
    rep = wb_audit_fea_project(str(wbpj), spec=SPEC)
    assert "ISSUES FOUND" in rep
    assert "solve.out reports 3 solver error(s)" in rep
    assert "no solver-completion marker" in rep
    assert "file0.err contains 2 solver ERROR block(s)" in rep


def test_stale_result_file_fails_audit(tmp_path):
    import os

    folder, wbpj = _make_project(tmp_path)
    mech = folder / f"{STEM}_files" / "dp0" / "SYS" / "MECH"
    _write_solve_out(mech)
    ds = mech / "ds.dat"
    rst = mech / "file.rst"
    old = ds.stat().st_mtime - 50
    os.utime(rst, (old, old))
    rep = wb_audit_fea_project(str(wbpj), spec=SPEC)
    assert "older than ds.dat" in rep
    assert "ISSUES FOUND" in rep


def test_axial_tool_refuses_open_or_existing_project(tmp_path):
    import asyncio
    import pytest
    import fea_workbench as fw

    proj_dir = tmp_path / "existing_case"
    files = proj_dir / "existing_case_files"
    files.mkdir(parents=True)
    (proj_dir / "existing_case.wbpj").write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match="already exists"):
        asyncio.run(fw.wb_run_axial_bar_experiment(
            workdir=str(tmp_path), project_name="existing_case"
        ))
    (files / ".lock").write_text("x", encoding="utf-8")
    with pytest.raises(RuntimeError, match="open in Workbench"):
        asyncio.run(fw.wb_run_axial_bar_experiment(
            workdir=str(tmp_path), project_name="existing_case", overwrite=True
        ))
