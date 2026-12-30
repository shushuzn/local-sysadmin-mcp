# -*- coding: utf-8 -*-
import zipfile

from docx import Document

from fea_exp3 import HARDENING_TABLE, wb_audit_exp3_project
from packaging import check_fea_submission, package_fea_deliverables

SID = "000000000000"
NAME = "示例姓名"
TOP = f"{SID}-{NAME}-实验3"
STEM = f"{TOP}-有限元模拟"


def _engd_text(stress_row=None, young="200000", nu="0.3", include_guid=True):
    if stress_row is None:
        stress_row = ",".join(f"{s:g}" for _, s in HARDENING_TABLE)
    strain_row = ",".join(f"{e:g}" for e, _ in HARDENING_TABLE)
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
    <Material><BulkDetails><Name>低碳钢</Name>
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


def _ds_text(disp="5.e-003", nsub="200,1000,100", force_line="", plasticity=True):
    row = "\n".join(f"TBPT,,{e:g},{s * 1e6:g}" for e, s in HARDENING_TABLE)
    tb = f"TB,PLAS,1,1,9,MISO\n{row}" if plasticity else ""
    nodes = "\n".join(
        [
            f"{1:9d}{0.0:20.13E}{0.0:20.13E}{0.0:20.13E}",
            f"{2:9d}{0.0102:20.13E}{0.0:20.13E}{0.0:20.13E}",
            f"{3:9d}{0.0:20.13E}{0.0102:20.13E}{0.0:20.13E}",
            f"{4:9d}{0.0102:20.13E}{0.0102:20.13E}{0.1:20.13E}",
        ]
    )
    return "\n".join([
        "NBLOCK,3,,4",
        "(1i9,3e20.9e3)",
        nodes,
        "MP,EX,1,200000000000,\t! Pa",
        "MP,NUXY,1,0.3,",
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
                  with_geom=True, with_rst=True, matml_name="低碳钢",
                  wbdp_text=None):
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
    (mech / "MatML.xml").write_text(f"<EngineeringData><Name>{matml_name}</Name></EngineeringData>", encoding="utf-8")
    (mech / "ds.dat").write_text(ds or _ds_text(), encoding="utf-8")
    (global_mech / "SYS.mechdb").write_bytes("等效应力 等效塑性应变 力反应 低碳钢".encode("utf-16-le"))
    if with_rst:
        (mech / "file.rst").write_bytes(b"rst")
    if with_geom:
        (folder / f"{TOP}-几何结构.scdoc").write_bytes(b"scdoc")
    if with_lock:
        (folder / f"{STEM}_files" / ".lock").write_text("lock", encoding="utf-8")
    if extra_backup:
        backup = folder / f".{STEM}_files.backup" / "dp0" / "SYS" / "MECH"
        backup.mkdir(parents=True)
        (backup / "file.rst").write_bytes(b"old")
    return folder, wbpj


def test_conforming_exp3_project_passes(tmp_path):
    _, wbpj = _make_project(tmp_path)
    rep = wb_audit_exp3_project(str(wbpj), diameter_mm=10.2)
    assert "Conclusion: PASS" in rep
    assert "Material '低碳钢': defined" in rep
    assert "plastic rows=9" in rep
    assert "d=10.2 mm" in rep


def test_external_material_source_is_critical(tmp_path):
    bad_wbdp = (
        '<ArrayEntry Index="0">低碳钢::ANSYS%:%:Disk%:%:'
        'D%:\\external\\proj_files\\dp0\\SYS\\ENGD\\EngineeringData.xml::低碳钢</ArrayEntry>'
    )
    _, wbpj = _make_project(tmp_path, wbdp_text=bad_wbdp)
    rep = wb_audit_exp3_project(str(wbpj), diameter_mm=10.2)
    assert "ISSUES FOUND" in rep
    assert "external reference" in rep
    assert "D:\\external\\proj_files" in rep


def test_wrong_material_and_missing_plasticity_fail(tmp_path):
    _, wbpj = _make_project(
        tmp_path / "a",
        engd=_engd_text(stress_row="250,252"),
        matml_name="结构钢",
        ds=_ds_text(plasticity=False),
    )
    rep = wb_audit_exp3_project(str(wbpj))
    assert "hardening stress row" in rep
    assert "does not contain '低碳钢'" in rep
    assert "TB,PLAS" in rep


def test_process_violations_fail(tmp_path):
    _, wbpj = _make_project(
        tmp_path,
        ds=_ds_text(disp="8.e-003", nsub="10,20,5", force_line="f,all,fz,800"),
        extra_backup=True,
        with_lock=True,
        with_geom=False,
        with_rst=False,
    )
    rep = wb_audit_exp3_project(str(wbpj), diameter_mm=10.0)
    assert "stale Workbench backup directory present" in rep
    assert ".lock file" in rep
    assert "step-3 geometry file" in rep
    assert "file.rst is missing" in rep
    assert "UZ displacement" in rep
    assert "substeps initial/min/max" in rep
    assert "force/pressure load applied" in rep
    assert "diameter" in rep


def test_packaging_flags_external_refs_backup_and_exp3_geometry(tmp_path):
    folder, _ = _make_project(tmp_path)
    # remove the required named geometry to trigger the exp3 rule
    (folder / f"{TOP}-几何结构.scdoc").unlink()
    # add stale backup directory
    backup = folder / f".{STEM}_files.backup"
    backup.mkdir()
    (backup / "file.rst").write_bytes(b"old")
    # external material reference in designPoint.wbdp
    wbdp = folder / f"{STEM}_files" / "dp0" / "designPoint.wbdp"
    wbdp.write_text(
        '<ArrayEntry>低碳钢::ANSYS%:%:Disk%:%:E%:\\other\\EngineeringData.xml::低碳钢</ArrayEntry>',
        encoding="utf-8",
    )
    # add minimal report docx so only the audited issues remain
    d = Document()
    d.add_paragraph("实验三 实验报告")
    d.save(str(folder / f"{TOP}实验报告.docx"))

    res = check_fea_submission(str(folder), experiment_no=3)
    assert "external file/material reference" in res
    assert "stale Workbench backup/scratch directory" in res
    assert "step-3 geometry file" in res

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
