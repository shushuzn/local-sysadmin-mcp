# -*- coding: utf-8 -*-
import json
import os
from pathlib import Path

import pytest
from PIL import Image

import docx_helpers as H
from fea_exp2_report import report_build_exp2
from figure_gate import (
    FigureGateError,
    audit_figure_manifest,
    build_capture_script,
    finalize_figures,
    require_valid_figures,
)
from packaging import check_fea_submission


def _raw(folder: Path, name: str, color=(120, 130, 140), size=(1280, 854)) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    Image.new("RGB", size, color).save(p)
    return name


def _set(tmp_path: Path, keys=("geom", "s001", "s0125")):
    raw_dir = tmp_path / "raw"
    out_dir = tmp_path / "fig"
    colors = {"geom": (100, 100, 100), "s001": (200, 60, 60), "s0125": (60, 60, 200)}
    specs = []
    for k in keys:
        specs.append({
            "key": k,
            "raw": _raw(raw_dir, f"raw_{k}.png", colors.get(k, (10, 160, 90))),
            "method": "screen_capture",
            "view": k,
        })
    mp = finalize_figures(str(raw_dir), str(out_dir), specs, crop_height=807)
    return out_dir, Path(mp)


def test_valid_set_passes_and_plot_allowed(tmp_path):
    out_dir, mp = _set(tmp_path)
    # add a data plot (force-displacement curve)
    _raw(tmp_path / "raw", "raw_curve.png", (250, 250, 250), size=(900, 600))
    specs = [{"key": "curve", "raw": "raw_curve.png", "method": "plot", "view": "load-disp"}]
    mp2 = finalize_figures(str(tmp_path / "raw"), str(out_dir), specs, manifest_name="curve.json")
    assert Path(mp2).is_file()
    data = json.loads(Path(mp2).read_text(encoding="utf-8"))
    assert data["figures"][0]["width"] == 900
    ok, errors, stats = audit_figure_manifest(str(mp), required_keys=("geom", "s001", "s0125"))
    assert ok, errors
    assert stats["screen_captures"] == 3 and stats["plots"] == 0
    assert json.loads(Path(mp).read_text(encoding="utf-8"))["figures"][0]["height"] == 807


def test_export_method_rejected(tmp_path):
    out_dir, mp = _set(tmp_path)
    data = json.loads(mp.read_text(encoding="utf-8"))
    data["figures"][0]["method"] = "ExtAPI.Graphics.ExportImage"
    mp.write_text(json.dumps(data), encoding="utf-8")
    ok, errors, _ = audit_figure_manifest(str(mp))
    assert not ok
    assert any("exported view image is prohibited" in e for e in errors)


def test_plot_for_view_key_rejected(tmp_path):
    out_dir, mp = _set(tmp_path)
    data = json.loads(mp.read_text(encoding="utf-8"))
    data["figures"][0]["method"] = "plot"
    mp.write_text(json.dumps(data), encoding="utf-8")
    ok, errors, _ = audit_figure_manifest(str(mp), plot_keys=())
    assert not ok
    assert any("must be a real screen capture" in e for e in errors)


def test_missing_geometry_rejected(tmp_path):
    out_dir, mp = _set(tmp_path, keys=("s001", "s0125"))
    ok, errors, _ = audit_figure_manifest(str(mp), required_keys=("geom", "s001", "s0125"))
    assert not ok
    assert any("required figure 'geom' missing" in e for e in errors)


def test_duplicate_screenshots_rejected(tmp_path):
    raw = tmp_path / "raw"
    _raw(raw, "raw_a.png", (90, 90, 90))
    _raw(raw, "raw_b.png", (90, 90, 90))
    specs = [
        {"key": "a", "raw": "raw_a.png", "method": "screen_capture", "view": "stress"},
        {"key": "b", "raw": "raw_b.png", "method": "screen_capture", "view": "stress"},
    ]
    mp = finalize_figures(str(raw), str(tmp_path / "fig"), specs)
    ok, errors, _ = audit_figure_manifest(mp)
    assert not ok
    assert any("identical image bytes" in e for e in errors)


def test_small_screenshot_rejected(tmp_path):
    raw = tmp_path / "raw"
    _raw(raw, "raw_geom.png", size=(640, 480))
    mp = finalize_figures(str(raw), str(tmp_path / "fig"), [{"key": "geom", "raw": "raw_geom.png", "method": "screen_capture"}])
    ok, errors, _ = audit_figure_manifest(mp, required_keys=("geom",))
    assert not ok
    assert any("smaller than 1000x400" in e for e in errors)


def test_sha_mismatch_and_stale_dims_rejected(tmp_path):
    out_dir, mp = _set(tmp_path)
    data = json.loads(mp.read_text(encoding="utf-8"))
    data["figures"][0]["sha256"] = "0" * 64
    mp.write_text(json.dumps(data), encoding="utf-8")
    ok, errors, _ = audit_figure_manifest(str(mp))
    assert not ok
    assert any("sha256 mismatch" in e for e in errors)

    mp2 = finalize_figures(
        str(tmp_path / "raw"), str(tmp_path / "fig2"),
        [{"key": "a", "raw": "raw_geom.png"}],
    )
    data = json.loads(Path(mp2).read_text(encoding="utf-8"))
    data["figures"][0]["height"] = 700
    Path(mp2).write_text(json.dumps(data), encoding="utf-8")
    ok, errors, _ = audit_figure_manifest(mp2)
    assert not ok
    assert any("stale manifest" in e for e in errors)


def test_missing_manifest_raises_gate_error(tmp_path):
    with pytest.raises(FigureGateError, match="figure manifest not found"):
        require_valid_figures(str(tmp_path / "nope.json"), required_keys=("geom",))


def test_capture_script_order_and_no_export():
    shots = [
        {"key": "geom", "kind": "geometry"},
        {"key": "stress_001", "kind": "result", "result_name": "等效应力", "time_s": 0.01},
        {"key": "stress_0125", "kind": "result", "result_name": "等效应力", "time_s": 0.125},
    ]
    script = build_capture_script(shots, r"D:/tmp/cap", settle_s=5.0)
    assert "ExportImage" not in script
    assert "ExtAPI.Graphics" not in script
    assert 'capture_geometry("raw_geom.png")' in script
    assert "\\u7b49\\u6548\\u5e94\\u529b" in script
    i_time = script.index('obj.DisplayTime = Quantity(t_s, "s")')
    i_eval = script.index("sol.EvaluateAllResults()")
    i_act = script.index("obj.Activate()")
    i_pump = script.index("pump(SETTLE)\n    snap(out_name)")
    assert i_time < i_eval < i_act < i_pump
    assert "CopyFromScreen" in script and "ImageFormat.Png" in script


def test_capture_script_validates_shots():
    with pytest.raises(ValueError, match="result_name"):
        build_capture_script([{"key": "a", "kind": "result", "time_s": 1.0}], "D:/tmp/x")
    with pytest.raises(ValueError, match="time_s"):
        build_capture_script([{"key": "a", "kind": "result", "result_name": "等效应力"}], "D:/tmp/x")
    with pytest.raises(ValueError, match="duplicate key"):
        build_capture_script([{"key": "a", "kind": "geometry"}, {"key": "a", "kind": "geometry"}], "D:/tmp/x")


def test_finalize_rejects_bad_crop_height(tmp_path):
    raw = tmp_path / "raw"
    _raw(raw, "raw_geom.png", size=(1280, 720))
    with pytest.raises(ValueError, match="crop_height"):
        finalize_figures(str(raw), str(tmp_path / "fig"), [{"key": "geom", "raw": "raw_geom.png"}], crop_height=9999)


def test_exp2_report_requires_manifest(tmp_path):
    tpl = H.make_template(tmp_path / "tpl.docx")
    imgs = H.make_images(tmp_path / "img")
    (tmp_path / "img" / "figures_manifest.json").unlink()
    images = {k: imgs[k] for k in ("geom", "total", "dir", "stress")}
    with pytest.raises(FigureGateError, match="figure manifest not found"):
        report_build_exp2(str(tpl), str(tmp_path / "r.docx"), images=images, **H.EXP2_PARAMS)


def test_exp2_report_rejects_exported_figure(tmp_path):
    tpl = H.make_template(tmp_path / "tpl.docx")
    imgs = H.make_images(tmp_path / "img")
    mp = tmp_path / "img" / "figures_manifest.json"
    data = json.loads(mp.read_text(encoding="utf-8"))
    for fig in data["figures"]:
        if fig["key"] == "geom":
            fig["method"] = "view_export"
    mp.write_text(json.dumps(data), encoding="utf-8")
    images = {k: imgs[k] for k in ("geom", "total", "dir", "stress")}
    with pytest.raises(FigureGateError, match="exported view image is prohibited"):
        report_build_exp2(str(tpl), str(tmp_path / "r.docx"), images=images, **H.EXP2_PARAMS)


def test_exp2_report_rejects_path_not_in_manifest(tmp_path):
    tpl = H.make_template(tmp_path / "tpl.docx")
    imgs = H.make_images(tmp_path / "img")
    other = tmp_path / "other.png"
    Image.new("RGB", (1280, 720), (1, 2, 3)).save(other)
    images = {k: imgs[k] for k in ("geom", "total", "dir", "stress")}
    images["geom"] = str(other)
    # place a manifest next to the substituted image dir? point explicitly to the original manifest
    with pytest.raises(FigureGateError, match="not the file recorded in the manifest|missing"):
        report_build_exp2(str(tpl), str(tmp_path / "r.docx"), images=images,
                          figure_manifest=str(tmp_path / "img" / "figures_manifest.json"),
                          **H.EXP2_PARAMS)


def test_submission_audit_fails_on_bad_manifest_and_stale_display(tmp_path):
    from docx import Document

    top = "000000000000-示例姓名-实验2"
    folder = tmp_path / top
    wbpj = folder / f"{top}-有限元模拟.wbpj"
    mech = folder / f"{top}-有限元模拟_files" / "dp0" / "SYS" / "MECH"
    mech.mkdir(parents=True)
    wbpj.write_text('{"DisplayText": "old_name.wbpj", "refs": ["$(ProjectName)_files\\\\dp0\\\\SYS\\\\MECH\\\\file.rst"]}', encoding="utf-8")
    (mech / "file.rst").write_bytes(b"rst")
    d = Document(); d.add_paragraph("报告"); d.save(str(folder / f"{top}实验报告.docx"))
    # export-labeled manifest in folder root
    raw = tmp_path / "raw"
    _raw(raw, "raw_geom.png")
    mp = Path(finalize_figures(str(raw), str(folder), [{"key": "geom", "raw": "raw_geom.png", "method": "ExtAPI.Graphics.ExportImage"}]))
    res = check_fea_submission(str(folder), experiment_no=2)
    assert "ISSUES FOUND" in res
    assert "stale internal project name" in res
    assert "exported view image is prohibited" in res
    assert "Figures:" in res


def test_crop_box_keeps_only_graphics_viewport(tmp_path):
    raw = tmp_path / "raw"
    _raw(raw, "raw_geom.png", (120, 120, 120), size=(1280, 854))
    _raw(raw, "raw_s001.png", (200, 90, 90), size=(1280, 854))
    mp = finalize_figures(
        str(raw), str(tmp_path / "fig"),
        [
            {"key": "geom", "raw": "raw_geom.png", "method": "screen_capture", "view": "geometry"},
            {"key": "s001", "raw": "raw_s001.png", "method": "screen_capture", "view": "stress", "time_s": 0.01},
        ],
        crop_box=(196, 170, 1280, 620),
    )
    data = json.loads(Path(mp).read_text(encoding="utf-8"))
    for fig in data["figures"]:
        assert fig["width"] == 1084 and fig["height"] == 450
        assert fig["crop_box"] == [196, 170, 1280, 620]
    with Image.open(tmp_path / "fig" / "geom.png") as im:
        assert im.size == (1084, 450)
    ok, errors, _ = audit_figure_manifest(mp, required_keys=("geom", "s001"))
    assert ok, errors


def test_crop_box_validation(tmp_path):
    raw = tmp_path / "raw"
    _raw(raw, "raw_geom.png", size=(1280, 854))
    with pytest.raises(ValueError, match="crop_box must be"):
        finalize_figures(str(raw), str(tmp_path / "f"), [{"key": "geom", "raw": "raw_geom.png"}], crop_box=(0, 0, 100))
    with pytest.raises(ValueError, match="invalid crop_box"):
        finalize_figures(str(raw), str(tmp_path / "f"), [{"key": "geom", "raw": "raw_geom.png"}], crop_box=(100, 0, 50, 100))
    with pytest.raises(ValueError, match="exceeds raw capture size"):
        finalize_figures(str(raw), str(tmp_path / "f"), [{"key": "geom", "raw": "raw_geom.png"}], crop_box=(0, 0, 2000, 800))
