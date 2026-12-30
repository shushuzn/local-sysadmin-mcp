# -*- coding: utf-8 -*-
import pytest

import fea_workbench as fw


def test_parse_log_and_first_number(tmp_path):
    p = tmp_path / "log.txt"
    p.write_text("STATUS=OK\nMESH_NODES=18291\nMESH_NODES=0\n", encoding="utf-8")
    raw = fw._parse_log(str(p))
    assert raw["STATUS"] == "OK"
    assert raw["MESH_NODES"] == "18291"  # first occurrence wins
    assert fw._first_number("1.8291E+04 nodes") == 18291.0
    assert fw._first_number(None) is None
    assert fw._fwd(r"a\b") == "a/b"


def _write_project(root):
    mech = root / "proj_files" / "dp0" / "SYS" / "MECH"
    mech.mkdir(parents=True)
    wbpj = root / "proj.wbpj"
    wbpj.write_text("", encoding="utf-8")

    node_line = lambda i, x, y, z: f"{i:9d}{x:20.13E}{y:20.13E}{z:20.13E}"  # noqa: E731
    ds = "\n".join([
        "Number of solid elements = 100",
        "Number of contact elements = 20",
        "MP,EX,1,2.000000000000E+11",
        "MP,NUXY,1,0.300000000000E+00",
        '/com,** Create Contact "无摩擦接触" - Frictionless',
        "CMBLOCK,SPEC_NODES,NODE, 8",
        "NBLOCK,3,SOLID, 3, 1",
        "(3i9,6e21.13e3)",
        node_line(1, 0.0, 0.0, 0.0),
        node_line(2, 0.12, 0.0, 0.0),
        node_line(3, 0.06, 0.01, 0.005),
        "SFE,ALL,1,PRES,,350",
        "AUTOTS,ON",
        "NLGEOM,ON",
    ])
    (mech / "ds.dat").write_text(ds, encoding="gbk")
    (mech / "solve.out").write_text(
        "small equation solver pivot term (e.g., at the UZ degree of freedom) encountered\n"
        "SUBSTEP 1 COMPLETED\n"
        "FINISHED SOLVE FOR LS 1\n",
        encoding="utf-8",
    )
    (mech / "file0.err").write_text(" *** ERROR ***  contact initially open\n", encoding="utf-8")
    return wbpj, mech


def test_locate_mech_dir(tmp_path):
    wbpj, mech = _write_project(tmp_path / "p")
    proj_dir, mech_dir = fw._locate_mech_dir(str(wbpj))
    assert proj_dir == str(wbpj.parent)
    assert mech_dir == str(mech)
    proj_dir2, mech_dir2 = fw._locate_mech_dir(str(wbpj.parent))
    assert mech_dir2 == str(mech)
    with pytest.raises(FileNotFoundError):
        fw._locate_mech_dir(str(tmp_path / "missing"))


def test_audit_solution_detects_rigid_uz(tmp_path):
    wbpj, _ = _write_project(tmp_path / "p")
    rep = fw.wb_audit_solution(str(wbpj))
    assert "nodes=3" in rep
    assert "extent 120.000 x 10.000 x 5.000 mm" in rep
    assert "E=200000 MPa, nu=0.3" in rep
    assert "无摩擦接触" in rep
    assert "DOFs=UZ" in rep
    assert "UZ IS A ZERO-STIFFNESS RIGID-BODY DIRECTION" in rep
    assert "1 solver ERROR(s)" in rep
