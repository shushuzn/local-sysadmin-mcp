#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Strict Word report compliance checks against the official report template.

Rules enforced (derived from the course requirement "only yellow-highlighted
items may be changed; everything else must stay identical to the template"):
  * yellow-highlighted paragraphs / table cells are the only answer fields;
  * substitution lines may only be inserted right after the template anchor
    paragraph (e.g. "代入本组数据：") and explain a highlighted answer field;
  * an instruction paragraph that asks the student to answer (e.g. contains
    "并插入几何模型截图") must be replaced by the written answer, keeping its
    paragraph formatting;
  * screenshot placeholders must contain a real picture and no leftover text;
  * run-level formatting (w:rPr) of non-answer content must stay identical;
  * tracked changes / revision markup must not be introduced;
  * all other text, paragraph formatting, table structure/formatting, section
    properties and header/footer text must be byte-identical to the template.

Yellow highlighting is recognised both as w:highlight val="yellow" and as
yellow cell/run shading (w:shd fill), so templates using shading work too.
"""

from __future__ import annotations

import os
import re
import zipfile
from typing import Annotated

from docx import Document
from docx.oxml.ns import qn
from lxml import etree
from pydantic import Field

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
IMG_PLACEHOLDER = "【在此插入"


def _clean(el) -> str:
    if el is None:
        return ""
    s = etree.tostring(el, encoding="unicode")
    s = re.sub(r'\sxmlns:[a-zA-Z0-9]+="[^"]*"', "", s)
    s = re.sub(r'\s*w:rsid[A-Za-z]*="[^"]*"', "", s)
    return s


def _is_yellow_hex(value: str | None) -> bool:
    if not value or len(value) != 6:
        return False
    try:
        r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    except ValueError:
        return False
    return r >= 0xE0 and g >= 0xD0 and b <= 0xA0 and (r - b) >= 0x40


def _has_yellow(el) -> bool:
    for node in el.iter():
        if node.tag == W + "highlight" and node.get(W + "val") == "yellow":
            return True
        if node.tag == W + "shd":
            if _is_yellow_hex(node.get(W + "fill")):
                return True
            if node.get(W + "val") == "solid" and _is_yellow_hex(node.get(W + "color")):
                return True
    return False


def strip_yellow(rpr) -> None:
    """Remove yellow highlight / yellow shading from an rPr element in place."""
    if rpr is None:
        return
    for node in list(rpr.iter()):
        if node.tag == W + "highlight" and node.get(W + "val") == "yellow":
            parent = node.getparent()
            if parent is not None:
                parent.remove(node)
        elif node.tag == W + "shd" and _is_yellow_hex(node.get(W + "fill")):
            parent = node.getparent()
            if parent is not None:
                parent.remove(node)


def _runs_signature(p_el) -> tuple[str, ...]:
    """Run-level formatting signature of a paragraph or table-cell element."""
    sig: list[str] = []
    for r in p_el.iter(W + "r"):
        rpr = r.find(W + "rPr")
        sig.append(_clean(rpr))
    return tuple(sig)


_REVISION_TAGS = (
    "ins", "del", "moveFrom", "moveTo", "rPrChange", "pPrChange", "tcPrChange",
    "tblPrChange", "trPrChange", "sectPrChange", "tblGridChange", "numberingChange",
)


def _revision_counts(doc) -> dict[str, int]:
    """Count tracked-change / revision elements in body and header/footer parts.

    Reads existing header/footer *parts* only; never touches Section.header /
    Section.footer accessors, which would create missing parts and mutate the
    section properties under validation.
    """
    roots = [doc.element]
    try:
        for part in doc.part.package.iter_parts():
            ct = getattr(part, "content_type", "") or ""
            if ct.endswith(".header+xml") or ct.endswith(".footer+xml"):
                el = getattr(part, "element", None)
                if el is not None:
                    roots.append(el)
    except Exception:
        pass
    counts: dict[str, int] = {}
    for tag in _REVISION_TAGS:
        n = sum(1 for root in roots for _ in root.iter(W + tag))
        if n:
            counts[tag] = n
    return counts


def _has_img(par) -> bool:
    return bool(par._p.xpath(".//pic:pic"))


def _blank_text(text: str) -> bool:
    return bool(re.search(r"_{3,}", text))


def _squash(text: str) -> str:
    return text.strip()


def _summary_report(
    ok: bool,
    errors: list[str],
    stats: dict[str, object],
    allowed: list[str],
) -> str:
    lines = ["VALIDATION PASSED" if ok else f"VALIDATION FAILED ({len(errors)})"]
    if errors:
        lines += [f" - {e}" for e in errors]
    lines += [
        f"paragraphs: template={stats['tpl_paras']}, report={stats['rep_paras']}, "
        f"inserted={stats['inserted']}, changed={stats['changed']}, images={stats['images']}",
        f"tables: template={stats['tpl_tables']}, report={stats['rep_tables']}, "
        f"changed cells={stats['changed_cells']}",
    ]
    if allowed:
        lines.append("Allowed edits applied:")
        lines += [f" * {a}" for a in allowed]
    return "\n".join(lines)


def _validate(
    tpl_path: str,
    rep_path: str,
    prompt_keywords: list[str] | None = None,
    insert_anchor_keywords: list[str] | None = None,
    prompt_required_keywords: list[str] | None = None,
    expected_images: int | None = None,
) -> tuple[bool, list[str], dict[str, object], list[str]]:
    tpl = Document(tpl_path)
    rep = Document(rep_path)

    prompt_keywords = prompt_keywords or ["并插入几何模型截图"]
    insert_anchor_keywords = insert_anchor_keywords or ["代入本组数据"]
    prompt_required_keywords = prompt_required_keywords or []

    tp = list(tpl.paragraphs)
    rp = list(rep.paragraphs)
    tt = list(tpl.tables)
    rt = list(rep.tables)

    prompt_idx = {
        i for i, p in enumerate(tp)
        if any(k in p.text for k in prompt_keywords)
    }
    anchor_idx = {
        i for i, p in enumerate(tp)
        if any(k in p.text.strip() for k in insert_anchor_keywords)
    }
    template_texts = {p.text.strip() for p in tp}

    errors: list[str] = []
    allowed: list[str] = []
    inserted: list[str] = []
    changed_paras: list[str] = []
    image_paras: list[str] = []

    tpl_rev = _revision_counts(tpl)
    rep_rev = _revision_counts(rep)
    if rep_rev != tpl_rev:
        errors.append(
            "tracked changes / revision markup differ from the template "
            f"(report: {rep_rev or 'none'}, template: {tpl_rev or 'none'}); "
            "accept or reject all revisions before validating"
        )

    def can_insert_before(ti: int, rpar) -> bool:
        if ti - 1 not in anchor_idx:
            return False
        if not _has_yellow(tp[ti]._p):
            return False
        txt = rpar.text.strip()
        if not txt or IMG_PLACEHOLDER in txt:
            return False
        # template result paragraphs (e.g. "计算结果：...") are paired items, never inserted lines
        if txt.startswith("计算结果：") or txt in template_texts:
            return False
        if _clean(rpar._p.pPr) != _clean(tp[ti - 1]._p.pPr):
            return False
        return True

    i = j = 0
    while i < len(tp) and j < len(rp):
        a, b = tp[i], rp[j]
        ta, tb = _squash(a.text), _squash(b.text)

        if ta != tb and can_insert_before(i, b):
            inserted.append(tb[:80])
            j += 1
            continue

        # paired template/report paragraph
        tpl_hl = _has_yellow(a._p)
        is_prompt = i in prompt_idx
        is_img_tpl = IMG_PLACEHOLDER in ta

        if ta != tb:
            if is_prompt:
                if "说明试样" in tb or any(k in tb for k in prompt_keywords):
                    errors.append(f"P{i}: instruction paragraph was not replaced by a written answer")
                for kw in prompt_required_keywords:
                    if kw not in tb:
                        errors.append(f"P{i}: written answer missing required keyword '{kw}'")
                changed_paras.append(f"P{i} prompt answered: {tb[:60]}")
            elif tpl_hl:
                changed_paras.append(f"P{i}: {ta[:40]!r} -> {tb[:50]!r}")
            else:
                errors.append(f"P{i}: non-highlighted paragraph text changed: {ta!r} -> {tb!r}")

        if is_prompt and ta == tb:
            errors.append(f"P{i}: instruction paragraph left unanswered")

        if not is_img_tpl and _clean(a._p.pPr) != _clean(b._p.pPr):
            errors.append(f"P{i}: paragraph format changed")
        if not is_img_tpl and not is_prompt and not tpl_hl:
            if _runs_signature(a._p) != _runs_signature(b._p):
                errors.append(f"P{i}: run formatting changed")

        if is_img_tpl:
            if not _has_img(b):
                errors.append(f"P{i}: screenshot placeholder has no picture")
            if IMG_PLACEHOLDER in tb:
                errors.append(f"P{i}: screenshot placeholder text left in report")
            if _has_img(b):
                image_paras.append(f"P{i}")

        if tpl_hl and not is_img_tpl and _blank_text(tb):
            errors.append(f"P{i}: answer field still contains blank underscores: {tb!r}")
        if tpl_hl and is_img_tpl and not _blank_text(ta) and "【" in ta and not _has_img(b):
            errors.append(f"P{i}: answer placeholder not replaced")

        i += 1
        j += 1

    if i < len(tp):
        errors.append(
            f"report is missing template paragraphs starting at P{i}: {_squash(tp[i].text)[:60]!r}"
        )
    if j < len(rp):
        extra = [_squash(p.text)[:40] for p in rp[j:j + 3]]
        errors.append(f"report has {len(rp) - j} unexpected trailing paragraph(s): {extra}")

    # ---------------- tables ----------------
    changed_cells = 0
    if len(tt) != len(rt):
        errors.append(f"table count mismatch: template {len(tt)} vs report {len(rt)}")
    else:
        for ti, (ta_tbl, tb_tbl) in enumerate(zip(tt, rt)):
            if _clean(ta_tbl._tbl.tblPr) != _clean(tb_tbl._tbl.tblPr):
                errors.append(f"T{ti}: table properties changed")
            ga = ta_tbl._tbl.find(qn("w:tblGrid"))
            gb = tb_tbl._tbl.find(qn("w:tblGrid"))
            if _clean(ga) != _clean(gb):
                errors.append(f"T{ti}: table grid changed")
            if len(ta_tbl.rows) != len(tb_tbl.rows):
                errors.append(f"T{ti}: row count mismatch")
                continue
            for ri, (ra, rb) in enumerate(zip(ta_tbl.rows, tb_tbl.rows)):
                if _clean(ra._tr.trPr) != _clean(rb._tr.trPr):
                    errors.append(f"T{ti} R{ri}: row format changed")
                if len(ra.cells) != len(rb.cells):
                    errors.append(f"T{ti} R{ri}: cell count mismatch")
                    continue
                for ci, (ca, cb) in enumerate(zip(ra.cells, rb.cells)):
                    if _clean(ca._tc.tcPr) != _clean(cb._tc.tcPr):
                        errors.append(f"T{ti}({ri},{ci}): cell format changed")
                    ta_cell, tb_cell = ca.text.strip(), cb.text.strip()
                    hl = _has_yellow(ca._tc)
                    if not hl and _runs_signature(ca._tc) != _runs_signature(cb._tc):
                        errors.append(f"T{ti}({ri},{ci}): run formatting changed")
                    if ta_cell != tb_cell:
                        if not hl:
                            errors.append(
                                f"T{ti}({ri},{ci}): non-highlighted cell changed: "
                                f"{ta_cell!r} -> {tb_cell!r}"
                            )
                        else:
                            changed_cells += 1
                    if hl and (ta_cell == "" or _blank_text(ta_cell)) and (tb_cell == "" or _blank_text(tb_cell)):
                        errors.append(f"T{ti}({ri},{ci}): highlighted answer cell left blank")

    # ---------------- document-level properties ----------------
    for si, (sa, sb) in enumerate(zip(tpl.sections, rep.sections)):
        if _clean(sa._sectPr) != _clean(sb._sectPr):
            errors.append(f"section {si}: properties changed")
    if len(tpl.sections) != len(rep.sections):
        errors.append("section count changed")
    for si, (sa, sb) in enumerate(zip(tpl.sections, rep.sections)):
        for attr in ("header", "footer", "first_page_header", "first_page_footer", "even_page_header", "even_page_footer"):
            ha = [p.text for p in getattr(sa, attr).paragraphs]
            hb = [p.text for p in getattr(sb, attr).paragraphs]
            if ha != hb:
                errors.append(f"section {si} {attr}: text changed")

    # ---------------- leftovers / images ----------------
    body_text = "\n".join(p.text for p in rp)
    all_text = body_text + "\n" + "\n".join(
        c.text for t in rt for r in t.rows for c in r.cells
    )
    if re.search(r"_{3,}", all_text):
        errors.append("blank underscores left in report")
    if IMG_PLACEHOLDER in all_text:
        errors.append("screenshot placeholder text left in report")

    n_img = len(image_paras)
    if expected_images is not None:
        if n_img != expected_images:
            errors.append(f"expected {expected_images} pictures, found {n_img}")
        with zipfile.ZipFile(rep_path) as zf:
            media = [n for n in zf.namelist() if n.startswith("word/media/")]
        if expected_images > 0 and len(media) < expected_images:
            errors.append(f"expected at least {expected_images} media files, found {len(media)}")

    stats: dict[str, object] = {
        "tpl_paras": len(tp),
        "rep_paras": len(rp),
        "inserted": len(inserted),
        "changed": len(changed_paras),
        "images": n_img,
        "tpl_tables": len(tt),
        "rep_tables": len(rt),
        "changed_cells": changed_cells,
    }
    allowed = (
        [f"inserted substitution line: {x}" for x in inserted]
        + [f"changed answer field: {x}" for x in changed_paras]
        + [f"picture placed: {x}" for x in image_paras]
    )
    return (not errors), errors, stats, allowed


def report_list_answer_fields(
    docx_path: Annotated[str, Field(description="Absolute path of the .docx file (usually the official template).")],
) -> str:
    """List every yellow-highlighted answer field (paragraphs and table cells) in a .docx."""
    if not os.path.isfile(docx_path):
        raise FileNotFoundError(f"Document not found: {docx_path}")
    doc = Document(docx_path)
    lines = [f"Answer fields in: {os.path.abspath(docx_path)}"]
    for i, p in enumerate(doc.paragraphs):
        if _has_yellow(p._p):
            kind = "image placeholder" if IMG_PLACEHOLDER in p.text else "text"
            lines.append(f"  P{i:<3} [{kind}] {p.text.strip()[:100]!r}")
    for ti, t in enumerate(doc.tables):
        for ri, row in enumerate(t.rows):
            for ci, cell in enumerate(row.cells):
                if _has_yellow(cell._tc):
                    lines.append(
                        f"  T{ti}({ri},{ci}) {cell.text.strip()[:100]!r}"
                    )
    return "\n".join(lines)


def report_validate_template(
    template_path: Annotated[str, Field(description="Absolute path of the official report template .docx.")],
    report_path: Annotated[str, Field(description="Absolute path of the generated report .docx.")],
    prompt_keywords: Annotated[list[str] | None, Field(description="Instruction-paragraph keywords that must be answered in the report (default: ['并插入几何模型截图']).")] = None,
    insert_anchor_keywords: Annotated[list[str] | None, Field(description="Template paragraphs after which extra explanation lines may be inserted (default: ['代入本组数据']).")] = None,
    prompt_required_keywords: Annotated[list[str] | None, Field(description="Keywords that must appear in the written answer replacing an instruction paragraph.")] = None,
    expected_images: Annotated[int | None, Field(description="If given, the report must contain exactly this many inline pictures.")] = None,
) -> str:
    """Validate a generated report against the template: only highlighted items, requested
    substitution lines, answered instruction paragraphs and screenshots may differ.

    Returns PASS/FAIL plus every violation. Use it before submitting any report.
    """
    for p in (template_path, report_path):
        if not os.path.isfile(p):
            raise FileNotFoundError(f"Document not found: {p}")
    ok, errors, stats, allowed = _validate(
        template_path, report_path, prompt_keywords, insert_anchor_keywords,
        prompt_required_keywords, expected_images,
    )
    return _summary_report(ok, errors, stats, allowed)


def validate_or_raise(
    template_path: str,
    report_path: str,
    prompt_keywords: list[str] | None = None,
    insert_anchor_keywords: list[str] | None = None,
    prompt_required_keywords: list[str] | None = None,
    expected_images: int | None = None,
) -> str:
    """Programmatic variant used by report builders: raises on any violation."""
    ok, errors, stats, allowed = _validate(
        template_path, report_path, prompt_keywords, insert_anchor_keywords,
        prompt_required_keywords, expected_images,
    )
    text = _summary_report(ok, errors, stats, allowed)
    if not ok:
        raise RuntimeError("Generated report violates the template:\n" + text)
    return text
