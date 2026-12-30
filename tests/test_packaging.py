# -*- coding: utf-8 -*-
import zipfile

import pytest
from docx import Document

from packaging import check_fea_submission, package_fea_deliverables

SID = "000000000000"
NAME = "示例姓名"
TOP = f"{SID}-{NAME}-实验2"


def _make_submission(root):
    """Create a conforming submission folder under root/TOP and return (folder, wbpj)."""
    folder = root / TOP
    wbpj = folder / f"{TOP}-有限元模拟.wbpj"
    files_dir = folder / f"{TOP}-有限元模拟_files" / "dp0" / "SYS" / "MECH"
    files_dir.mkdir(parents=True)
    wbpj.write_text(
        '{"DisplayText": "' + wbpj.name + '", '
        '"refs": ["$(ProjectName)_files\\dp0\\SYS\\MECH\\file.rst"]}',
        encoding="utf-8",
    )
    (files_dir / "file.rst").write_bytes(b"rst")
    geom = folder / "geometry.scdoc"
    geom.write_bytes(b"scdoc")
    report = folder / f"{TOP}实验报告.docx"
    d = Document()
    d.add_paragraph("实验二 实验报告")
    d.save(str(report))
    return folder, wbpj


def test_check_conforming_folder_passes(tmp_path):
    folder, _ = _make_submission(tmp_path)
    res = check_fea_submission(str(folder), experiment_no=2)
    assert "Conclusion: PASS" in res
    assert "Top-level name" in res and "OK" in res


def test_check_lock_file_is_critical(tmp_path):
    folder, wbpj = _make_submission(tmp_path)
    lock = wbpj.parent / f"{wbpj.stem}_files" / ".lock"
    lock.write_text("stale", encoding="utf-8")
    res = check_fea_submission(str(folder), experiment_no=2)
    assert "ISSUES FOUND" in res
    assert "stale Workbench lock file" in res


def test_experiment_number_is_configurable(tmp_path):
    folder, _ = _make_submission(tmp_path)
    res = check_fea_submission(str(folder), experiment_no=3)
    assert "ISSUES FOUND" in res
    assert "is experiment 2, expected 实验3" in res
    with pytest.raises(ValueError):
        check_fea_submission(str(folder), experiment_no=0)


def test_check_zip_submission(tmp_path):
    folder, _ = _make_submission(tmp_path)
    # add junk that packaging must skip
    (folder / ".lock").write_text("x", encoding="utf-8")
    (folder / "session_files").mkdir()
    (folder / "session_files" / "journal2.wbjn").write_text("j", encoding="utf-8")
    out_zip = tmp_path / "deliverable.zip"
    res = package_fea_deliverables(str(folder), str(out_zip))
    assert "Member SHA-256 vs source: all match" in res
    assert "Skipped junk/archives" in res
    with zipfile.ZipFile(out_zip) as zf:
        names = zf.namelist()
    assert all(not n.endswith(".lock") and "journal2.wbjn" not in n for n in names)
    # package_fea_deliverables puts files at archive root (folder content), which the
    # submission check flags as having no single top-level folder; package the parent
    # directory instead to get the required single-root archive.
    zip_root = tmp_path / "deliverable_root.zip"
    res2 = package_fea_deliverables(str(tmp_path), str(zip_root))
    assert "Member SHA-256 vs source: all match" in res2
    with zipfile.ZipFile(zip_root) as zf:
        assert any(n.startswith(TOP + "/") for n in zf.namelist())
    res3 = check_fea_submission(str(zip_root), experiment_no=2)
    assert "Archive:" in res3
    assert "Conclusion: PASS" in res3


def test_package_rejects_missing_include(tmp_path):
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        package_fea_deliverables(str(tmp_path), str(tmp_path / "out.zip"), include=["nope.txt"])


def test_package_skips_junk(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.txt").write_text("keep", encoding="utf-8")
    for junk in (".lock", "journal2.wbjn", "~$draft.docx", "old.zip", "x.tmp"):
        (src / junk).write_text("j", encoding="utf-8")
    out = tmp_path / "out.zip"
    res = package_fea_deliverables(str(src), str(out))
    with zipfile.ZipFile(out) as zf:
        assert zf.namelist() == ["keep.txt"]
    assert "Files packaged: 1" in res
