#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Experiment 2 (three-point bending) report builder with template guardrails.

Writes ONLY into the official template's yellow-highlighted fields, the four
substitution lines required by "写出代入过程", the written answer to the
geometry instruction paragraph and the four screenshot placeholders. Every
write target is checked to be highlighted first; after saving, the report is
validated against the template with the strict comparator and the tool raises
if any non-highlighted text, format or structure changed.
"""

from __future__ import annotations

import os
import re
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm
from docx.text.paragraph import Paragraph
from pydantic import Field

from figure_gate import require_valid_figures
from report_compliance import _has_img, _has_yellow, strip_yellow, validate_or_raise

IMAGE_GEOM = "【在此插入相应截图】"
IMAGE_RESULT = "【在此插入结果云图】"

# Template anchors / labels used by the builder. They can be overridden per
# call through the `template_spec` argument so a different edition of the
# template (or a translated template) does not require code changes.
DEFAULT_TEMPLATE_SPEC: dict[str, object] = {
    "identity_table": "姓名",
    "name_label": "姓名",
    "id_label": "学号",
    "class_label": "班级",
    "param_table": "试样宽度",
    "width_label": "试样宽度",
    "span_label": "支撑跨距",
    "force_label": "中央载荷",
    "param_header_keys": ["b", "h", "L", "F"],
    "substitution_anchor": "代入本组数据：",
    "result_prefix": "计算结果：",
    "reaction_keyword": "RA",
    "sigma_keyword": "σmax",
    "deflection_keyword": "δmax",
    "geom_prompt_keywords": ["说明试样", "并插入几何模型截图"],
    "prompt_validation_keywords": ["并插入几何模型截图"],
    "geom_image_text": IMAGE_GEOM,
    "result_image_text": IMAGE_RESULT,
    "y_table": "跨中 Y 方向位移",
    "stress_table": "跨中上表面正应力",
    "compare_table": "对比项目",
    "compare_labels": {
        "reaction_left": "左支撑反力",
        "reaction_right": "右支撑反力",
        "sigma": "跨中最大弯曲正应力",
        "deflection": "跨中最大挠度",
    },
}


def _g(v: float) -> str:
    return f"{v:g}"


def _fmt(v: float, digits: int, signed_dash: bool = False) -> str:
    # round half up on the decimal representation (matches hand calculation: 0.03189375 -> 0.0318938)
    q = Decimal(1).scaleb(-digits)
    d = Decimal(str(round(float(v), 12))).quantize(q, rounding=ROUND_HALF_UP)
    s = f"{d:f}"
    if signed_dash:
        s = s.replace("-", "−")
    return s


def _strip_highlight(rpr) -> None:
    # removes both w:highlight val="yellow" and yellow w:shd shading
    strip_yellow(rpr)


def _require_highlight(obj, desc: str) -> None:
    if not _has_yellow(obj):
        raise ValueError(f"Template guard: '{desc}' is not a yellow-highlighted answer field; refusing to edit it.")


def _fill_cell(cell, text: str, desc: str) -> None:
    _require_highlight(cell._tc, desc)
    for extra in cell.paragraphs[1:]:
        extra._element.getparent().remove(extra._element)
    par = cell.paragraphs[0]
    rpr_src = None
    ppr = par._p.pPr
    if ppr is not None:
        rpr_src = ppr.find(qn("w:rPr"))
    if rpr_src is None:
        for r in par.runs:
            if r._r.find(qn("w:rPr")) is not None:
                rpr_src = r._r.find(qn("w:rPr"))
                break
    for r in list(par.runs):
        r._element.getparent().remove(r._element)
    run = par.add_run(text)
    if rpr_src is not None:
        new_rpr = deepcopy(rpr_src)
        _strip_highlight(new_rpr)
        old = run._r.find(qn("w:rPr"))
        if old is not None:
            run._r.remove(old)
        run._r.insert(0, new_rpr)


def _fill_result_paragraph(par, value_text: str, desc: str) -> None:
    hi_runs = [r for r in par.runs if _has_yellow(r._r)]
    if not hi_runs:
        raise ValueError(f"Template guard: '{desc}' has no yellow-highlighted blank runs; refusing to edit it.")
    hit = 0
    for r in hi_runs:
        if re.search(r"_{2,}", r.text):
            r.text = re.sub(r"_{2,}", value_text, r.text)
            hit += 1
            _strip_highlight(r._r.find(qn("w:rPr")))
    if not hit:
        raise ValueError(f"Template guard: '{desc}' highlighted runs contain no blank line to fill.")


def _answer_prompt_paragraph(par, text: str, desc: str) -> None:
    rpr = None
    if par._p.pPr is not None:
        rpr = par._p.pPr.find(qn("w:rPr"))
    if rpr is None and par.runs:
        rpr = par.runs[0]._r.find(qn("w:rPr"))
    for r in list(par.runs):
        r._element.getparent().remove(r._element)
    run = par.add_run(text)
    if rpr is not None:
        new_rpr = deepcopy(rpr)
        _strip_highlight(new_rpr)
        old = run._r.find(qn("w:rPr"))
        if old is not None:
            run._r.remove(old)
        run._r.insert(0, new_rpr)


def _insert_after(anchor: Paragraph, style_par: Paragraph, text: str) -> Paragraph:
    new_el = deepcopy(style_par._p)
    for child in list(new_el):
        if child.tag != qn("w:pPr"):
            new_el.remove(child)
    anchor._p.addnext(new_el)
    np = Paragraph(new_el, anchor._parent)
    run = np.add_run(text)
    rpr = None
    if style_par._p.pPr is not None:
        rpr = style_par._p.pPr.find(qn("w:rPr"))
    if rpr is None and style_par.runs:
        rpr = style_par.runs[0]._r.find(qn("w:rPr"))
    if rpr is not None:
        new_rpr = deepcopy(rpr)
        _strip_highlight(new_rpr)
        run._r.insert(0, new_rpr)
    return np


def _put_picture(par, image_path: str, width_cm: float = 14.2) -> None:
    if not os.path.isfile(image_path):
        raise FileNotFoundError(f"Image not found: {image_path}")
    for r in list(par.runs):
        r._element.getparent().remove(r._element)
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = par.add_run()
    run.add_picture(image_path, width=Cm(width_cm))


def _find_table(doc, keyword: str):
    for ti, t in enumerate(doc.tables):
        for row in t.rows:
            for c in row.cells:
                if keyword in c.text:
                    return t
    raise ValueError(f"Template table containing '{keyword}' not found")


def _row_by_label(table, keyword: str):
    for row in table.rows:
        if keyword in row.cells[0].text:
            return row
    raise ValueError(f"Template row labelled '{keyword}' not found")


def _geo_num(v: float) -> str:
    return f"{v:g}".replace("-", "−")


def _geometry_description(
    spec_len: float, b: float, h: float, span: float,
    roller_diameter: float = 10.0, roller_length: float = 10.0,
    support_center_y: float | None = None,
    indenter_diameter: float | None = None, indenter_length: float | None = None,
    indenter_center_y: float | None = None,
) -> str:
    x1 = (spec_len - span) / 2.0
    x2 = spec_len - x1
    xc = spec_len / 2.0
    ind_d = roller_diameter if indenter_diameter is None else indenter_diameter
    ind_len = roller_length if indenter_length is None else indenter_length
    sup_y = -roller_diameter / 2.0 if support_center_y is None else support_center_y
    head_y = h + ind_d / 2.0 if indenter_center_y is None else indenter_center_y
    return (
        f"本组试样为 {_g(spec_len)} mm × {_g(b)} mm × {_g(h)} mm 的长方体（长度 × 宽度 × 厚度），"
        "长度沿 X 轴、宽度沿 Y 轴、厚度沿 Z 轴。"
        f"两个下支撑辊直径均为 {_geo_num(roller_diameter)} mm、轴向长度 {_geo_num(roller_length)} mm，对称布置在试样下方："
        f"两辊中心沿 X 方向的跨距 L = {_g(span)} mm，分别位于 X = {_g(x1)} mm 和 X = {_g(x2)} mm 处，"
        f"中心 Y = {_geo_num(sup_y)} mm，辊面与试样下表面相切；"
        f"上压头直径 {_geo_num(ind_d)} mm、轴向长度 {_geo_num(ind_len)} mm，位于支撑跨距中点 X = {_g(xc)} mm、中心 Y = {_geo_num(head_y)} mm 处，"
        "其圆柱面与试样上表面相切。"
        "试样、上压头及两个下支撑辊共四个独立实体，材料均为结构钢。"
    )


def _resolve_spec(template_spec: dict[str, object] | None) -> dict[str, object]:
    spec = dict(DEFAULT_TEMPLATE_SPEC)
    if template_spec:
        unknown = sorted(set(template_spec) - set(DEFAULT_TEMPLATE_SPEC))
        if unknown:
            raise ValueError(f"Unknown template_spec key(s): {', '.join(unknown)}")
        spec.update(template_spec)
    return spec


def report_build_exp2(
    template_path: Annotated[str, Field(description="Absolute path of the official 实验2实验报告模板.docx.")],
    output_path: Annotated[str, Field(description="Absolute path of the report .docx to create.")],
    student_name: Annotated[str, Field(description="Student name (姓名).")],
    student_id: Annotated[str, Field(description="Student number (学号).")],
    class_name: Annotated[str, Field(description="Class (班级), e.g. 示例班级.")],
    width_b: Annotated[float, Field(description="试样宽度 b in mm (along the roller axis Z).")],
    height_h: Annotated[float, Field(description="试样厚度 h in mm (along the vertical load direction Y).")],
    span_l: Annotated[float, Field(description="Support span L in mm.")],
    force_n: Annotated[float, Field(description="Central load F in N.")],
    sigma_bottom_mpa: Annotated[float, Field(description="FEA max normal stress SX at the specimen lower surface (positive tension), MPa.")],
    sigma_top_mpa: Annotated[float, Field(description="FEA normal stress SX at the specimen upper surface (negative compression), MPa.")],
    midspan_y_mm: Annotated[float, Field(description="FEA mid-span Y-directional displacement (signed), mm.")],
    deflection_mm: Annotated[float, Field(description="FEA mid-span deflection (positive magnitude taken from |Y directional displacement|), mm.")],
    reaction_left_n: Annotated[float, Field(description="FEA left support reaction (Y component), N.")],
    reaction_right_n: Annotated[float, Field(description="FEA right support reaction (Y component), N.")],
    images: Annotated[dict[str, str], Field(description="Absolute paths of 4 real Mechanical screenshots: keys geom, total, dir, stress. Each must match figures_manifest.json (screen captures only).")],
    figure_manifest: Annotated[str | None, Field(description="Path to figures_manifest.json produced by fea_finalize_figures. Defaults to figures_manifest.json next to images['geom']; all four view figures must be recorded as real screen captures, exported view images are rejected.")] = None,
    specimen_length: Annotated[float, Field(description="Specimen length in mm (template fixed value 120).")] = 120.0,
    youngs_modulus: Annotated[float, Field(description="Young's modulus E in MPa (Structural Steel 200000).")] = 200000.0,
    poisson: Annotated[float, Field(description="Poisson's ratio (Structural Steel 0.30).")] = 0.30,
    total_deformation_mm: Annotated[float | None, Field(description="Optional FEA Total Deformation maximum in mm; never used as deflection, only cross-checked for rigid-drift contamination.")] = None,
    roller_diameter_mm: Annotated[float, Field(description="Support roller and indenter diameter in mm (template default 10).")] = 10.0,
    roller_length_mm: Annotated[float, Field(description="Support roller and indenter axial length in mm (template default 10).")] = 10.0,
    indenter_diameter_mm: Annotated[float | None, Field(description="Optional override of the indenter diameter in mm (default: same as roller).")] = None,
    indenter_length_mm: Annotated[float | None, Field(description="Optional override of the indenter axial length in mm (default: same as roller).")] = None,
    support_center_y_mm: Annotated[float | None, Field(description="Optional support roller centre Y in mm (default: -roller_diameter/2, roller tangent to specimen bottom).")] = None,
    indenter_center_y_mm: Annotated[float | None, Field(description="Optional indenter centre Y in mm (default: h + indenter_diameter/2, tangent to specimen top).")] = None,
    template_spec: Annotated[dict[str, object] | None, Field(description="Optional overrides for template anchors/labels (see DEFAULT_TEMPLATE_SPEC); unknown keys are rejected.")] = None,
) -> str:
    """Build the Experiment 2 three-point bending report from the official template.

    Theory: I = b*h^3/12, sigma_max = 3FL/(2bh^2), delta_max = FL^3/(48EI),
    reactions F/2 each. Only yellow-highlighted fields are written; four
    substitution lines and the geometry description answer are inserted at
    the template-designated places; 4 real window screen captures are embedded in the
    placeholders after figures_manifest.json passes the screen-capture gate
    (exported view images are rejected). The saved report is validated against the template.
    """
    if not os.path.isfile(template_path):
        raise FileNotFoundError(f"Template not found: {template_path}")
    spec_t = _resolve_spec(template_spec)
    for key in ("geom", "total", "dir", "stress"):
        if key not in images or not images[key]:
            raise ValueError(f"images must provide a path for '{key}' (geom/total/dir/stress)")
        if not os.path.isfile(images[key]):
            raise FileNotFoundError(f"Image for '{key}' not found: {images[key]}")
    # Figure gate: all four view figures must be real window screen captures (no export).
    require_valid_figures(
        figure_manifest,
        required_keys=("geom", "total", "dir", "stress"),
        expected_paths={k: images[k] for k in ("geom", "total", "dir", "stress")},
        plot_keys=(),
        image_dir=os.path.dirname(os.path.abspath(images["geom"])),
    )
    for name, v in (("width_b", width_b), ("height_h", height_h), ("span_l", span_l),
                    ("force_n", force_n), ("specimen_length", specimen_length),
                    ("youngs_modulus", youngs_modulus),
                    ("roller_diameter_mm", roller_diameter_mm),
                    ("roller_length_mm", roller_length_mm)):
        if v <= 0:
            raise ValueError(f"{name} must be positive")
    for name, v in (("indenter_diameter_mm", indenter_diameter_mm),
                    ("indenter_length_mm", indenter_length_mm)):
        if v is not None and v <= 0:
            raise ValueError(f"{name} must be positive")
    if abs(poisson - 0.3) > 1e-6 or abs(youngs_modulus - 200000.0) > 1e-3:
        raise ValueError("Template fixes Structural Steel: E = 200000 MPa, nu = 0.30.")
    if not (0 < span_l < specimen_length):
        raise ValueError("span_l must be smaller than specimen_length")

    # ---- anti-pitfall: never accept total deformation as deflection ----
    deflection_mm = abs(float(deflection_mm))
    midspan_y_mm = float(midspan_y_mm)
    y_abs = abs(midspan_y_mm)
    if total_deformation_mm is not None:
        if abs(deflection_mm - abs(total_deformation_mm)) <= 0.01 * max(abs(total_deformation_mm), 1e-12) \
                and abs(y_abs - abs(total_deformation_mm)) > 0.01 * max(abs(total_deformation_mm), 1e-12):
            raise ValueError(
                "deflection_mm equals the total deformation while the mid-span Y displacement differs: "
                "the report deflection must come from the Y-directional deformation, never from total deformation."
            )
    if abs(deflection_mm - y_abs) > max(0.01 * y_abs, 1e-6):
        raise ValueError(
            f"deflection_mm ({deflection_mm:g} mm) must equal |mid-span Y-directional displacement| "
            f"({y_abs:g} mm): the report deflection is the absolute value of the signed mid-span UY, "
            "never the total deformation or a stress-derived estimate."
        )

    # ---- theory ----
    inertia = width_b * height_h ** 3 / 12.0
    sigma_th = 3.0 * force_n * span_l / (2.0 * width_b * height_h ** 2)
    delta_th = force_n * span_l ** 3 / (48.0 * youngs_modulus * inertia)
    reaction_th = force_n / 2.0

    def err_pct(sim: float, th: float) -> float:
        return (sim - th) / th * 100.0 if th else 0.0

    def trim(v: float, digits: int) -> str:
        s = _fmt(v, digits).rstrip("0").rstrip(".")
        return s if s not in ("", "-0", "−0") else "0"

    doc = Document(template_path)

    # ---- identity ----
    t_info = _find_table(doc, str(spec_t["identity_table"]))
    for label_key, val in (("name_label", student_name), ("id_label", student_id), ("class_label", class_name)):
        label = str(spec_t[label_key])
        row = _row_by_label(t_info, label)
        _fill_cell(row.cells[1], val, f"identity {label}")

    # ---- parameter tables ----
    w_label = str(spec_t["width_label"])
    t_param = _find_table(doc, str(spec_t["param_table"]))
    _fill_cell(_row_by_label(t_param, w_label).cells[1], _g(width_b), f"table row {w_label} b")
    l_label = str(spec_t["span_label"])
    _fill_cell(_row_by_label(t_param, l_label).cells[1], _g(span_l), f"table row {l_label} L")
    f_label = str(spec_t["force_label"])
    _fill_cell(_row_by_label(t_param, f_label).cells[1], _g(force_n), f"table row {f_label} F")

    # second parameter table: header row has b / h / L / F / E / ν, value row below
    header_keys = [str(x) for x in spec_t["param_header_keys"]]
    t_bhlf = None
    for t in doc.tables:
        if any(c.text.strip() == "b" for c in t.rows[0].cells) and any("F" == c.text.strip() for c in t.rows[0].cells):
            t_bhlf = t
            break
    if t_bhlf is None:
        raise ValueError(f"Template parameter table ({'/'.join(header_keys)}) not found")
    header = [c.text.strip() for c in t_bhlf.rows[0].cells]
    val_row = t_bhlf.rows[1]
    for key, text in (("b", f"{_g(width_b)} mm"), ("L", f"{_g(span_l)} mm"), ("F", f"{_g(force_n)} N")):
        try:
            ci = header.index(key)
        except ValueError:
            raise ValueError(f"Template parameter table has no column '{key}' (header: {header})") from None
        _fill_cell(val_row.cells[ci], text, f"parameter table column {key}")

    # ---- theory result paragraphs + substitution lines ----
    anchor_text = str(spec_t["substitution_anchor"])
    result_prefix = str(spec_t["result_prefix"])
    anchors = [p for p in doc.paragraphs if p.text.strip() == anchor_text]
    if len(anchors) < 3:
        raise ValueError(f"Template anchor paragraph {anchor_text!r} must appear 3 times")
    result_pars = [p for p in doc.paragraphs if p.text.strip().startswith(result_prefix)]
    if len(result_pars) < 3:
        raise ValueError(f"Template result paragraphs {result_prefix!r} must appear 3 times")

    def pick_par(keyword: str):
        for p in result_pars:
            if keyword in p.text:
                return p
        raise ValueError(f"Result paragraph containing '{keyword}' not found")

    p_reaction = pick_par(str(spec_t["reaction_keyword"]))
    p_sigma = pick_par(str(spec_t["sigma_keyword"]))
    p_delta = pick_par(str(spec_t["deflection_keyword"]))

    # substitution lines (kept identical in style to the anchor paragraph)
    reaction_line = f"RA = RB = F/2 = {_g(force_n)} N / 2 = {_g(reaction_th)} N"
    sigma_line = (
        f"σmax = 3FL/(2bh²) = 3×{_g(force_n)} N×{_g(span_l)} mm / "
        f"[2×{_g(width_b)} mm×({_g(height_h)} mm)²] = {trim(sigma_th, 4)} MPa"
    )
    inertia_line = f"I = bh³/12 = {_g(width_b)} mm×({_g(height_h)} mm)³/12 = {trim(inertia, 4)} mm⁴"
    delta_line = (
        f"δmax = FL³/(48EI) = {_g(force_n)} N×({_g(span_l)} mm)³ / "
        f"(48×{_g(youngs_modulus)} MPa×{trim(inertia, 4)} mm⁴) = {trim(delta_th, 7)} mm"
    )

    _insert_after(anchors[0], anchors[0], reaction_line)
    _insert_after(anchors[1], anchors[1], sigma_line)
    p = _insert_after(anchors[2], anchors[2], inertia_line)
    _insert_after(p, anchors[2], delta_line)

    _fill_result_paragraph(p_reaction, trim(reaction_th, 4), "支撑反力结果段")
    _fill_result_paragraph(p_sigma, trim(sigma_th, 4), "最大弯曲正应力结果段")
    _fill_result_paragraph(p_delta, trim(delta_th, 7), "最大挠度结果段")

    # ---- geometry instruction paragraph -> written answer ----
    prompt_keys = [str(k) for k in spec_t["geom_prompt_keywords"]]
    prompt_par = None
    for par in doc.paragraphs:
        if all(k in par.text for k in prompt_keys):
            prompt_par = par
            break
    if prompt_par is None:
        raise ValueError(f"Template geometry instruction paragraph not found (keywords: {prompt_keys})")
    geom_desc = _geometry_description(
        specimen_length, width_b, height_h, span_l,
        roller_diameter=roller_diameter_mm, roller_length=roller_length_mm,
        support_center_y=support_center_y_mm,
        indenter_diameter=indenter_diameter_mm, indenter_length=indenter_length_mm,
        indenter_center_y=indenter_center_y_mm,
    )
    _answer_prompt_paragraph(prompt_par, geom_desc, "几何说明作答题")
    # the answer paragraph replaces the prompt; it must stay a normal paragraph

    # ---- screenshots ----
    geom_img_text = str(spec_t["geom_image_text"])
    result_img_text = str(spec_t["result_image_text"])
    geom_placed = False
    result_idx = 0
    result_order = [images["total"], images["dir"], images["stress"]]
    for par in list(doc.paragraphs):
        txt = par.text.strip()
        if txt == geom_img_text and not geom_placed:
            _put_picture(par, os.path.abspath(images["geom"]))
            geom_placed = True
        elif txt == result_img_text and result_idx < len(result_order):
            _put_picture(par, os.path.abspath(result_order[result_idx]))
            result_idx += 1
        elif txt == result_img_text and result_idx >= len(result_order):
            raise ValueError("More result screenshot placeholders than provided images (total/dir/stress)")
    if not geom_placed or result_idx != 3:
        raise ValueError("Expected 1 geometry + 3 result screenshot placeholders in template")

    # ---- result tables ----
    t_y = _find_table(doc, str(spec_t["y_table"]))
    _fill_cell(t_y.rows[1].cells[0], _fmt(midspan_y_mm, 5, signed_dash=True), "跨中 Y 向位移")
    _fill_cell(t_y.rows[1].cells[1], _fmt(deflection_mm, 5), "跨中挠度")

    t_s = _find_table(doc, str(spec_t["stress_table"]))
    _fill_cell(t_s.rows[1].cells[0], _fmt(sigma_top_mpa, 2, signed_dash=True), "跨中上表面正应力")
    _fill_cell(t_s.rows[1].cells[1], _fmt(sigma_bottom_mpa, 2), "跨中下表面正应力")

    labels = dict(spec_t["compare_labels"])  # type: ignore[arg-type]
    t_cmp = _find_table(doc, str(spec_t["compare_table"]))
    rows = [
        (labels["reaction_left"], reaction_th, reaction_left_n, 2, 2),
        (labels["reaction_right"], reaction_th, reaction_right_n, 2, 2),
        (labels["sigma"], sigma_th, sigma_bottom_mpa, 4, 4),
        (labels["deflection"], delta_th, deflection_mm, 6, 6),
    ]
    for label, th, fe, d_th, d_fe in rows:
        row = _row_by_label(t_cmp, label)
        e = err_pct(fe, th)
        _fill_cell(row.cells[1], _fmt(th, d_th), f"对比表 {label} 理论值")
        _fill_cell(row.cells[2], _fmt(fe, d_fe), f"对比表 {label} 有限元值")
        _fill_cell(row.cells[3], _fmt(e, 2, signed_dash=True), f"对比表 {label} 相对误差")

    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    doc.save(output_path)

    # ---- strict compliance check (raises on any violation) ----
    req_keywords = [_g(specimen_length), _g(width_b), _g(height_h), _g(span_l), "支撑辊", "压头", "相切"]
    seen = []
    for k in req_keywords:
        if k not in seen:
            seen.append(k)
    validation = validate_or_raise(
        template_path,
        output_path,
        prompt_keywords=[str(k) for k in spec_t["prompt_validation_keywords"]],
        insert_anchor_keywords=[anchor_text.rstrip("：:")],
        prompt_required_keywords=seen,
        expected_images=4,
    )

    lines = [
        f"Report saved: {os.path.abspath(output_path)}",
        f"Student: {student_name} / {student_id} / {class_name}",
        f"Parameters: b={_g(width_b)} mm, h={_g(height_h)} mm, L={_g(span_l)} mm, F={_g(force_n)} N, "
        f"E={_g(youngs_modulus)} MPa, nu={poisson:.2f}",
        f"Theory: I={trim(inertia, 4)} mm^4, sigma_max={trim(sigma_th, 4)} MPa, delta_max={trim(delta_th, 7)} mm, "
        f"reaction={_fmt(reaction_th, 2)} N each",
        f"FEA: sigma_bottom={_fmt(sigma_bottom_mpa, 4)} MPa, sigma_top={_fmt(sigma_top_mpa, 4, signed_dash=True)} MPa, "
        f"midspan UY={_fmt(midspan_y_mm, 6, signed_dash=True)} mm, deflection={_fmt(deflection_mm, 6)} mm, "
        f"reactions={_fmt(reaction_left_n, 2)}/{_fmt(reaction_right_n, 2)} N",
        f"Errors: sigma={_fmt(err_pct(sigma_bottom_mpa, sigma_th), 2, signed_dash=True)}%, "
        f"deflection={_fmt(err_pct(deflection_mm, delta_th), 2, signed_dash=True)}%, "
        f"left reaction={_fmt(err_pct(reaction_left_n, reaction_th), 2, signed_dash=True)}%, "
        f"right reaction={_fmt(err_pct(reaction_right_n, reaction_th), 2, signed_dash=True)}%",
        f"Substitution lines inserted: {reaction_line} | {sigma_line} | {inertia_line} | {delta_line}",
        "Deflection source: |Y-directional deformation at mid-span| (positive).",
    ]
    if total_deformation_mm is not None:
        lines.append(
            f"Total deformation (for reference only, NOT used as deflection): {total_deformation_mm:.6f} mm"
        )
        if abs(total_deformation_mm) > 1.05 * deflection_mm:
            lines.append(
                "WARNING: total deformation exceeds directional deflection by >5% (frictionless contacts leave a "
                "zero-stiffness direction; the total-deformation magnitude contains arbitrary rigid translation). "
                "Keep using the Y-directional value in the report."
            )
    lines.append("Template compliance:")
    lines += ["  " + x for x in validation.splitlines()]
    return "\n".join(lines)
