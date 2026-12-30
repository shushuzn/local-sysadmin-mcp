#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Report generation helpers for the ANSYS experiment (Word .docx)."""

from __future__ import annotations

import os
import re
import zipfile
from copy import deepcopy
from typing import Annotated, Any

from pydantic import Field
from docx import Document
from docx.shared import Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

_SUP = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")


def _numstr(v: float) -> str:
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:g}"


def _fmt4(v: float) -> str:
    return f"{v:.4f}"


def _fmt7(v: float) -> str:
    return f"{v:.7f}"


def _fmt_sci(v: float, digits: int = 4) -> str:
    if v == 0:
        return "0"
    raw = f"{v:.{digits}e}"
    mant, exp = raw.split("e")
    return f"{mant}×10{str(int(exp)).translate(_SUP)}"


def _clean_rpr_from_run(run) -> Any:
    rpr = run._r.find(qn("w:rPr"))
    if rpr is None:
        return None
    new_rpr = deepcopy(rpr)
    for tag in ("w:highlight", "w:shd"):
        for el in new_rpr.findall(qn(tag)):
            new_rpr.remove(el)
    return new_rpr


def _clean_rpr_from_cell(cell):
    for par in cell.paragraphs:
        for run in par.runs:
            rpr = _clean_rpr_from_run(run)
            if rpr is not None:
                return rpr
    return None


def _clean_rpr_from_par(par):
    for run in par.runs:
        rpr = _clean_rpr_from_run(run)
        if rpr is not None:
            return rpr
    return None


def _remove_children(el, tag: str) -> None:
    for child in list(el.findall(qn(tag))):
        el.remove(child)


def _set_cell_text(cell, text: str, ref_rpr=None) -> None:
    for extra in cell.paragraphs[1:]:
        extra._element.getparent().remove(extra._element)
    par = cell.paragraphs[0]
    for run in list(par.runs):
        run._element.getparent().remove(run._element)
    run = par.add_run(text)
    if ref_rpr is not None:
        old = run._r.find(qn("w:rPr"))
        if old is not None:
            run._r.remove(old)
        run._r.insert(0, deepcopy(ref_rpr))


def _set_par_text(par, text: str) -> None:
    runs = par.runs
    if not runs:
        par.add_run(text)
        return
    runs[0].text = text
    for run in runs[1:]:
        run._element.getparent().remove(run._element)


def _insert_formula_after(doc, anchor_text: str, occurrence: int, insert_text: str, style_text: str) -> None:
    anchors = [p for p in doc.paragraphs if p.text.strip() == anchor_text]
    if occurrence >= len(anchors):
        raise ValueError(f"Anchor paragraph '{anchor_text}' occurrence {occurrence} not found")
    anchor = anchors[occurrence]
    styles = [p for p in doc.paragraphs if p.text.strip() == style_text]
    style_par = styles[0] if styles else anchor

    new_p = OxmlElement("w:p")
    anchor._p.addnext(new_p)
    new_par = Paragraph(new_p, anchor._parent)
    if style_par._p.pPr is not None:
        new_p.insert(0, deepcopy(style_par._p.pPr))
    run = new_par.add_run(insert_text)
    rpr = _clean_rpr_from_par(style_par)
    if rpr is not None:
        run._r.insert(0, rpr)


def _insert_image_in_paragraph(par, image_path: str, width_cm: float = 14.2) -> None:
    for run in list(par.runs):
        run._element.getparent().remove(run._element)
    run = par.add_run()
    run.add_picture(image_path, width=Cm(width_cm))
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER


def _remove_all_highlights_doc(doc) -> None:
    body = doc.element.body
    for el in list(body.iter(qn("w:highlight"))):
        el.getparent().remove(el)
    for el in list(body.iter(qn("w:shd"))):
        if el.get(qn("w:fill")) in ("auto", None):
            el.getparent().remove(el)


def report_build_exp1(
    template_path: Annotated[str, Field(description="Absolute path to 实验1实验报告模板.docx.")],
    output_path: Annotated[str, Field(description="Absolute path of the report .docx to create.")],
    student_name: Annotated[str, Field(description="Student name (姓名).")] = "",
    student_id: Annotated[str, Field(description="Student number (学号).")] = "",
    class_name: Annotated[str, Field(description="Class (班级).")] = "",
    length: Annotated[float, Field(description="Bar length L in mm.")] = 100.0,
    width: Annotated[float, Field(description="Bar width b in mm.")] = 15.0,
    height: Annotated[float, Field(description="Bar thickness h in mm.")] = 8.0,
    force: Annotated[float, Field(description="Axial tensile force F in N.")] = 800.0,
    youngs_modulus: Annotated[float, Field(description="Young's modulus E in MPa.")] = 200000.0,
    poisson: Annotated[float, Field(description="Poisson's ratio.")] = 0.3,
    results: Annotated[dict[str, float] | None, Field(description="FEA results: stress_mpa (mid-span probe), strain (mid-span probe), max_deformation_mm (directional X), optional max_total_deformation_mm.")] = None,
    images: Annotated[dict[str, str] | None, Field(description="Optional dict of absolute image paths: geom, dir, stress, strain, total. Each must match figures_manifest.json (screen captures only).")] = None,
    figure_manifest: Annotated[str | None, Field(description="Path to figures_manifest.json produced by fea_finalize_figures. Defaults to figures_manifest.json next to the images; exported view images are rejected.")] = None,
    clear_highlights: Annotated[bool, Field(description="If true, remove all yellow highlight backgrounds from the generated report.")] = False,
) -> str:
    """Fill the Experiment 1 report template with parameters, theory, FEA results, error table and screenshots.

    Computes A, sigma, epsilon, dL from the parameters, fills the parameter,
    theory and comparison tables, replaces highlighted blanks, inserts the
    calculation derivation lines, inserts the requested figures and saves a
    new .docx. Returns a summary of the generated report.
    """
    if not os.path.isfile(template_path):
        raise FileNotFoundError(f"Template not found: {template_path}")
    if not results:
        raise ValueError("results must contain stress_mpa, strain and max_deformation_mm")
    for key in ("stress_mpa", "strain", "max_deformation_mm"):
        if key not in results or results[key] is None:
            raise ValueError(f"results missing required key: {key}")
    if length <= 0 or width <= 0 or height <= 0 or force <= 0 or youngs_modulus <= 0:
        raise ValueError("length, width, height, force and youngs_modulus must be positive")
    provided_images = {k: v for k, v in (images or {}).items() if v}
    if provided_images:
        from figure_gate import require_valid_figures

        require_valid_figures(
            figure_manifest,
            required_keys=tuple(provided_images.keys()),
            expected_paths=provided_images,
            image_dir=os.path.dirname(os.path.abspath(next(iter(provided_images.values())))),
        )

    A = width * height
    sigma_th = force / A
    eps_th = sigma_th / youngs_modulus
    dL_th = force * length / (youngs_modulus * A)

    stress_sim = float(results["stress_mpa"])
    strain_sim = float(results["strain"])
    dL_sim = float(results["max_deformation_mm"])
    total_sim = float(results.get("max_total_deformation_mm", dL_sim))

    def err(sim: float, theory: float) -> float:
        return abs(sim - theory) / abs(theory) * 100.0 if theory else 0.0

    doc = Document(template_path)
    if len(doc.tables) < 3:
        raise ValueError("Unexpected template: expected at least 3 tables")

    # --- Table 0: student information
    info = doc.tables[0]
    for row_idx, value in ((0, student_name), (1, student_id), (2, class_name)):
        row = info.rows[row_idx]
        if value:
            ref = _clean_rpr_from_cell(row.cells[0])
            _set_cell_text(row.cells[1], value, ref)

    # --- Table 1: model parameters
    params = doc.tables[1]
    param_map = {
        "杆件长度": _numstr(length),
        "杆件宽度": _numstr(width),
        "杆件厚度": _numstr(height),
        "轴向拉伸载荷": _numstr(force),
        "弹性模量": _numstr(youngs_modulus),
        "泊松比": f"{poisson:.2f}",
    }
    for row in params.rows[1:]:
        label = row.cells[0].text.strip()
        for key, val in param_map.items():
            if key in label:
                ref = _clean_rpr_from_cell(row.cells[0])
                _set_cell_text(row.cells[1], val, ref)
                break

    # --- Theory blanks in section 5
    replacements = {
        "b = ______ mm": f"b = {_numstr(width)} mm",
        "h = ______ mm": f"h = {_numstr(height)} mm",
        "A = ______ mm²": f"A = {_numstr(A)} mm²",
        "σ = ______ MPa": f"σ = {_fmt4(sigma_th)} MPa",
        "ε = ____________________": f"ε = {_fmt_sci(eps_th)}",
        "ΔL = ______ mm": f"ΔL = {dL_th:.6f} mm",
    }
    for par in doc.paragraphs:
        txt = par.text.strip()
        if txt in replacements:
            _set_par_text(par, replacements[txt])

    # --- Derivation lines inserted after 计算 / 代入 anchors
    _insert_formula_after(
        doc, "计算：", 0,
        f"A = b × h = {_numstr(width)} mm × {_numstr(height)} mm = {_numstr(A)} mm²",
        "A = b × h",
    )
    _insert_formula_after(
        doc, "代入：", 0,
        f"σ = F / A = {_numstr(force)} N / {_numstr(A)} mm² = {_fmt4(sigma_th)} MPa",
        "σ = F / A",
    )
    _insert_formula_after(
        doc, "代入：", 1,
        f"ε = σ / E = {_fmt4(sigma_th)} MPa / {_numstr(youngs_modulus)} MPa = {_fmt_sci(eps_th)}",
        "ε = σ / E",
    )
    _insert_formula_after(
        doc, "代入：", 2,
        f"ΔL = F × L / (E × A) = {_numstr(force)} N × {_numstr(length)} mm / "
        f"({_numstr(youngs_modulus)} MPa × {_numstr(A)} mm²) = {dL_th:.6f} mm",
        "ΔL = F × L / (E × A)",
    )

    # --- Section 7 result blanks
    result_replacements = {
        "uₓ,max = __________ mm": f"uₓ,max = {_fmt7(dL_sim)} mm",
        "σₓ = __________ MPa": f"σₓ = {_fmt4(stress_sim)} MPa",
        "εₓ = ____________________": f"εₓ = {_fmt_sci(strain_sim)}",
        "u = __________ mm": f"u = {_fmt7(total_sim)} mm",
    }
    for par in doc.paragraphs:
        txt = par.text.strip()
        if txt in result_replacements:
            _set_par_text(par, result_replacements[txt])

    # --- Images replacing highlighted placeholders
    images = images or {}
    seq = {
        "【此处插入截图】": ["geom"],
        "【此处插入完整云图】": ["dir", "stress", "strain", "total"],
    }
    counters = {k: 0 for k in seq}
    for par in list(doc.paragraphs):
        txt = par.text.strip()
        if txt in seq:
            idx = counters[txt]
            counters[txt] += 1
            keys = seq[txt]
            if idx >= len(keys):
                continue
            img = images.get(keys[idx])
            if img:
                if not os.path.isfile(img):
                    raise FileNotFoundError(f"Image not found for '{keys[idx]}': {img}")
                _insert_image_in_paragraph(par, os.path.abspath(img))

    # --- Table 2: comparison of theory and FEA
    tbl = doc.tables[2]
    rows = [
        (_fmt4(sigma_th), _fmt4(stress_sim), f"{err(stress_sim, sigma_th):.2f}%"),
        (_fmt_sci(eps_th), _fmt_sci(strain_sim), f"{err(strain_sim, eps_th):.2f}%"),
        (_fmt7(dL_th), _fmt7(dL_sim), f"{err(dL_sim, dL_th):.2f}%"),
    ]
    if len(tbl.rows) < 4:
        raise ValueError("Unexpected template: comparison table must have 4 rows")
    for row_idx, vals in enumerate(rows, start=1):
        ref = _clean_rpr_from_cell(tbl.rows[row_idx].cells[0])
        for col_idx, val in enumerate(vals, start=1):
            _set_cell_text(tbl.rows[row_idx].cells[col_idx], val, ref)

    if clear_highlights:
        _remove_all_highlights_doc(doc)

    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    doc.save(output_path)

    # --- verify saved document
    check = Document(output_path)
    leftovers = []
    for par in check.paragraphs:
        if "___" in par.text or "此处插入" in par.text:
            leftovers.append(par.text.strip()[:60])
    for ti, t in enumerate(check.tables):
        for row in t.rows:
            for c in row.cells:
                if "___" in c.text:
                    leftovers.append(f"table{ti}: {c.text.strip()[:40]}")

    lines = [
        f"Report saved: {output_path}",
        f"Student: {student_name} / {student_id} / {class_name}",
        f"Parameters: L={_numstr(length)} mm, b={_numstr(width)} mm, h={_numstr(height)} mm, F={_numstr(force)} N, E={_numstr(youngs_modulus)} MPa, nu={poisson:.2f}",
        f"Theory: A={_numstr(A)} mm^2, sigma={_fmt4(sigma_th)} MPa, epsilon={_fmt_sci(eps_th)}, dL={_fmt7(dL_th)} mm",
        f"FEA: stress={_fmt4(stress_sim)} MPa, strain={_fmt_sci(strain_sim)}, max deformation={_fmt7(dL_sim)} mm, total={_fmt7(total_sim)} mm",
        f"Comparison: stress err={err(stress_sim, sigma_th):.2f}%, strain err={err(strain_sim, eps_th):.2f}%, deformation err={err(dL_sim, dL_th):.2f}%",
        "Images inserted: " + (", ".join(f"{k}={v}" for k, v in images.items() if v) or "none"),
        "Remaining placeholders: " + ("; ".join(leftovers) if leftovers else "none"),
    ]
    return "\n".join(lines)


_HIGHLIGHT_RE = re.compile(r"<w:highlight\b[^>]*?(?:/>|>\s*</w:highlight>)")
_SHD_RE = re.compile(r"<w:shd\b[^>]*?(?:/>|>\s*</w:shd>)")
_XML_ATTR_RE = re.compile(r'w:([A-Za-z]+)="([^"]*)"')


def _strip_yellow_tags(xml: str) -> tuple[str, int, int]:
    """Strip yellow w:highlight and yellow w:shd nodes (same rule as report_compliance)."""
    from report_compliance import _is_yellow_hex

    removed_hl = 0
    removed_shd = 0

    def repl_hl(match: re.Match) -> str:
        nonlocal removed_hl
        attrs = dict(_XML_ATTR_RE.findall(match.group(0)))
        if attrs.get("val") == "yellow":
            removed_hl += 1
            return ""
        return match.group(0)

    def repl_shd(match: re.Match) -> str:
        nonlocal removed_shd
        attrs = dict(_XML_ATTR_RE.findall(match.group(0)))
        fill = attrs.get("fill")
        color = attrs.get("color")
        if _is_yellow_hex(fill) or (attrs.get("val") == "solid" and _is_yellow_hex(color)):
            removed_shd += 1
            return ""
        return match.group(0)

    xml = _HIGHLIGHT_RE.sub(repl_hl, xml)
    xml = _SHD_RE.sub(repl_shd, xml)
    return xml, removed_hl, removed_shd


def report_remove_highlight(
    docx_path: Annotated[str, Field(description="Absolute path to the .docx file to modify.")],
    only_text: Annotated[str | None, Field(description="If given, remove yellow highlight/shading only in table cells and paragraphs whose text contains this string; otherwise remove all yellow markings in the document body.")] = None,
    output_path: Annotated[str | None, Field(description="Optional output path; if omitted the file is modified in place.")] = None,
) -> str:
    """Remove yellow highlight/shading backgrounds from a .docx body (in place by default).

    Only yellow w:highlight (val="yellow") and yellow w:shd (fill/color judged by the
    same rule as report_compliance) are removed; other colours and non-yellow
    shading are left untouched. When only_text is supplied (for example
    '示例班级'), only paragraphs/table cells containing that text are touched.
    """
    if not os.path.isfile(docx_path):
        raise FileNotFoundError(f"Document not found: {docx_path}")
    src = os.path.abspath(docx_path)
    dst = os.path.abspath(output_path) if output_path else src
    tmp = dst + ".tmp_highlight"
    removed_hl = 0
    removed_shd = 0

    with zipfile.ZipFile(src, "r") as zin:
        xml = zin.read("word/document.xml").decode("utf-8")

        def strip_chunk(chunk: str) -> str:
            nonlocal removed_hl, removed_shd
            new_chunk, h, s = _strip_yellow_tags(chunk)
            removed_hl += h
            removed_shd += s
            return new_chunk

        if only_text:
            def repl_p(match: re.Match) -> str:
                chunk = match.group(0)
                text = "".join(re.findall(r"<w:t\b[^>]*>(.*?)</w:t>", chunk, flags=re.S))
                return strip_chunk(chunk) if only_text in text else chunk

            new_doc_xml = re.sub(r"<w:p\b[^>]*>.*?</w:p>", repl_p, xml, flags=re.S)

            def repl_tc(match: re.Match) -> str:
                chunk = match.group(0)
                text = "".join(re.findall(r"<w:t\b[^>]*>(.*?)</w:t>", chunk, flags=re.S))
                return strip_chunk(chunk) if only_text in text else chunk

            new_doc_xml = re.sub(r"<w:tc\b[^>]*>.*?</w:tc>", repl_tc, new_doc_xml, flags=re.S)
        else:
            new_doc_xml, removed_hl, removed_shd = _strip_yellow_tags(xml)

        if removed_hl == 0 and removed_shd == 0:
            return f"No yellow highlight or yellow shading found for the requested target in: {src}"

        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    data = zin.read(item.filename)
                    if item.filename == "word/document.xml":
                        data = new_doc_xml.encode("utf-8")
                    zi = zipfile.ZipInfo(item.filename, date_time=item.date_time)
                    zi.compress_type = item.compress_type
                    zi.external_attr = item.external_attr
                    zi.internal_attr = item.internal_attr
                    zi.create_system = item.create_system
                    zout.writestr(zi, data)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise

    with zipfile.ZipFile(tmp, "r") as zcheck:
        bad = zcheck.testzip()
        if bad is not None:
            os.remove(tmp)
            raise RuntimeError(f"Zip integrity check failed at {bad}")
    os.replace(tmp, dst)
    target = f"paragraphs/cells containing '{only_text}'" if only_text else "whole document body"
    return (
        f"Updated: {dst}\nTarget: {target}\n"
        f"Removed yellow highlight tags: {removed_hl}, yellow shading tags: {removed_shd}\n"
        "Other highlights/shading and all text were left unchanged."
    )
