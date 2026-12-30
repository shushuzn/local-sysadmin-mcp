# -*- coding: utf-8 -*-
import pytest

import docx_helpers as H
from fea_exp2_report import (
    DEFAULT_TEMPLATE_SPEC,
    _geometry_description,
    _resolve_spec,
    report_build_exp2,
)

EXPECTED_GEOM = (
    "本组试样为 120 mm × 10 mm × 10 mm 的长方体（长度 × 宽度 × 厚度），长度沿 X 轴、宽度沿 Y 轴、厚度沿 Z 轴。"
    "两个下支撑辊直径均为 10 mm、轴向长度 10 mm，对称布置在试样下方：两辊中心沿 X 方向的跨距 L = 90 mm，"
    "分别位于 X = 15 mm 和 X = 105 mm 处，中心 Y = −5 mm，辊面与试样下表面相切；上压头直径 10 mm、轴向长度 10 mm，"
    "位于支撑跨距中点 X = 60 mm、中心 Y = 15 mm 处，其圆柱面与试样上表面相切。"
    "试样、上压头及两个下支撑辊共四个独立实体，材料均为结构钢。"
)


def _build(tmp_path, **overrides):
    tpl = H.make_template(tmp_path / "tpl.docx", shading=overrides.pop("shading", False))
    imgs = H.make_images(tmp_path / "img")
    params = dict(H.EXP2_PARAMS)
    params.update(overrides.pop("params", {}))
    out = tmp_path / "report.docx"
    res = report_build_exp2(
        str(tpl), str(out),
        images={"geom": imgs["geom"], "total": imgs["total"], "dir": imgs["dir"], "stress": imgs["stress"]},
        **params, **overrides,
    )
    return res, out


def test_build_passes_strict_validation(tmp_path):
    res, out = _build(tmp_path)
    assert out.is_file()
    assert "VALIDATION PASSED" in res
    assert "Deflection source: |Y-directional deformation at mid-span|" in res


def test_build_with_shading_highlighted_template(tmp_path):
    res, out = _build(tmp_path, shading=True)
    assert out.is_file()
    assert "VALIDATION PASSED" in res


def test_total_deformation_reported_but_not_used(tmp_path):
    res, _ = _build(tmp_path, total_deformation_mm=0.0588464)
    assert "NOT used as deflection" in res
    assert "WARNING: total deformation exceeds" in res


def test_deflection_must_equal_midspan_y_without_total(tmp_path):
    with pytest.raises(ValueError, match=r"must equal \|mid-span Y-directional displacement\|"):
        _build(tmp_path, params={"deflection_mm": 0.0588464})


def test_total_deformation_as_deflection_rejected(tmp_path):
    with pytest.raises(ValueError, match="never from total deformation"):
        _build(tmp_path, params={"deflection_mm": 0.0588464}, total_deformation_mm=0.0588464)


def test_deflection_sign_is_tolerated(tmp_path):
    # deflection is a magnitude: |midspan UY| and a small rounding difference are fine
    res, _ = _build(tmp_path, params={"midspan_y_mm": -0.0370915, "deflection_mm": 0.03709})
    assert "VALIDATION PASSED" in res


def test_geometry_description_default_matches_official_wording():
    assert _geometry_description(120.0, 10.0, 10.0, 90.0) == EXPECTED_GEOM


def test_geometry_description_is_parameterised():
    text = _geometry_description(
        120.0, 12.0, 8.0, 80.0,
        roller_diameter=12.0, roller_length=14.0,
        indenter_diameter=6.0, indenter_length=6.0,
    )
    assert "120 mm × 12 mm × 8 mm" in text
    assert "直径均为 12 mm、轴向长度 14 mm" in text
    assert "中心 Y = −6 mm" in text
    assert "上压头直径 6 mm、轴向长度 6 mm" in text
    assert "中心 Y = 11 mm" in text
    assert "X = 20 mm 和 X = 100 mm" in text
    assert "X = 60 mm" in text


def test_template_spec_overrides_and_unknown_keys(tmp_path):
    spec = _resolve_spec(None)
    assert spec == DEFAULT_TEMPLATE_SPEC
    with pytest.raises(ValueError, match="Unknown template_spec"):
        _resolve_spec({"no_such_key": "x"})

    tpl = H.make_template(tmp_path / "tpl.docx", anchor="代入数据：")
    imgs = H.make_images(tmp_path / "img")
    res = report_build_exp2(
        str(tpl), str(tmp_path / "report.docx"),
        images={"geom": imgs["geom"], "total": imgs["total"], "dir": imgs["dir"], "stress": imgs["stress"]},
        template_spec={"substitution_anchor": "代入数据："},
        **H.EXP2_PARAMS,
    )
    assert "VALIDATION PASSED" in res


def test_invalid_inputs_rejected(tmp_path):
    tpl = H.make_template(tmp_path / "tpl.docx")
    imgs = H.make_images(tmp_path / "img")
    images = {"geom": imgs["geom"], "total": imgs["total"], "dir": imgs["dir"], "stress": imgs["stress"]}
    with pytest.raises(ValueError, match="roller_diameter_mm must be positive"):
        report_build_exp2(str(tpl), str(tmp_path / "r.docx"), images=images,
                          roller_diameter_mm=0.0, **H.EXP2_PARAMS)
    with pytest.raises(ValueError, match="span_l must be smaller"):
        bad = dict(H.EXP2_PARAMS, span_l=200.0)
        report_build_exp2(str(tpl), str(tmp_path / "r.docx"), images=images, **bad)
