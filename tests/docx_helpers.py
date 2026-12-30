# -*- coding: utf-8 -*-
"""Synthetic Word template / image builders shared by the tests."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from PIL import Image

GEOM_TEXT = "【在此插入相应截图】"
RESULT_TEXT = "【在此插入结果云图】"


def add_highlighted_run(par, text: str = "____"):
    run = par.add_run(text)
    run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    return run


def add_shaded_run(par, text: str = "____", fill: str = "FFFF00"):
    run = par.add_run(text)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    run._r.get_or_add_rPr().append(shd)
    return run


def fill_cell(cell, text: str = "____", shading: bool = False):
    par = cell.paragraphs[0]
    if par.runs:
        for r in list(par.runs):
            r._element.getparent().remove(r._element)
    if shading:
        add_shaded_run(par, text)
    else:
        add_highlighted_run(par, text)


def _table(doc, rows: int, cols: int):
    return doc.add_table(rows=rows, cols=cols)


def make_template(
    path: Path,
    anchor: str = "代入本组数据：",
    result_prefix: str = "计算结果：",
    shading: bool = False,
) -> Path:
    """Template mirroring every anchor/table the Experiment 2 builder expects."""
    doc = Document()
    doc.add_paragraph("注意事项：除黄色标注外不得修改本段。")

    t_info = _table(doc, 3, 2)
    for i, label in enumerate(["姓名", "学号", "班级"]):
        t_info.cell(i, 0).text = label
        fill_cell(t_info.cell(i, 1), "____", shading)

    t_param = _table(doc, 3, 2)
    for i, label in enumerate(["试样宽度", "支撑跨距", "中央载荷"]):
        t_param.cell(i, 0).text = label
        fill_cell(t_param.cell(i, 1), "____", shading)

    t_bhlf = _table(doc, 2, 4)
    for j, key in enumerate(["b", "h", "L", "F"]):
        t_bhlf.cell(0, j).text = key
        if key == "h":
            t_bhlf.cell(1, j).text = "10"  # fixed parameter, not an answer field
        else:
            fill_cell(t_bhlf.cell(1, j), "____", shading)

    for expr in ("RA = RB = ____", "σmax = ____ MPa", "δmax = ____ mm"):
        doc.add_paragraph(anchor)
        p = doc.add_paragraph()
        if shading:
            add_shaded_run(p, f"{result_prefix}{expr}")
        else:
            add_highlighted_run(p, f"{result_prefix}{expr}")

    doc.add_paragraph("请说明试样与压头的几何尺寸及位置关系，并插入几何模型截图。")
    for text in (GEOM_TEXT, RESULT_TEXT, RESULT_TEXT, RESULT_TEXT):
        p = doc.add_paragraph()
        if shading:
            add_shaded_run(p, text)
        else:
            add_highlighted_run(p, text)

    t_y = _table(doc, 2, 2)
    for j, label in enumerate(["跨中 Y 方向位移", "跨中挠度"]):
        t_y.cell(0, j).text = label
        fill_cell(t_y.cell(1, j), "____", shading)

    t_s = _table(doc, 2, 2)
    for j, label in enumerate(["跨中上表面正应力", "跨中下表面正应力"]):
        t_s.cell(0, j).text = label
        fill_cell(t_s.cell(1, j), "____", shading)

    t_cmp = _table(doc, 5, 4)
    for j, label in enumerate(["对比项目", "理论值", "有限元值", "相对误差"]):
        t_cmp.cell(0, j).text = label
    for i, label in enumerate(["左支撑反力", "右支撑反力", "跨中最大弯曲正应力", "跨中最大挠度"], start=1):
        t_cmp.cell(i, 0).text = label
        for j in (1, 2, 3):
            fill_cell(t_cmp.cell(i, j), "____", shading)

    doc.save(str(path))
    return path


def make_images(folder: Path, with_manifest: bool = True) -> dict[str, str]:
    """Create full-window sized synthetic captures plus figures_manifest.json.

    The report builders enforce the figure gate, so test images must be >=1000x600,
    distinct in bytes and recorded as screen captures in figures_manifest.json.
    """
    from figure_gate import finalize_figures

    folder.mkdir(parents=True, exist_ok=True)
    colors = {
        "geom": (190, 190, 190),
        "total": (220, 80, 80),
        "dir": (80, 150, 220),
        "stress": (90, 190, 120),
    }
    specs = []
    for key, color in colors.items():
        raw = folder / f"raw_{key}.png"
        Image.new("RGB", (1280, 720), color).save(raw)
        specs.append({"key": key, "raw": raw.name, "method": "screen_capture", "view": key})
    if with_manifest:
        finalize_figures(str(folder), str(folder), specs)
    return {key: str(folder / f"{key}.png") for key in colors}


EXP2_PARAMS = dict(
    student_name="测试姓名",
    student_id="000000000000",
    class_name="示例班级",
    width_b=10.0,
    height_h=10.0,
    span_l=90.0,
    force_n=350.0,
    sigma_bottom_mpa=45.834537,
    sigma_top_mpa=-59.0704,
    midspan_y_mm=-0.037091548,
    deflection_mm=0.037091548,
    reaction_left_n=175.0,
    reaction_right_n=175.0,
)
