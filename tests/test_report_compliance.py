# -*- coding: utf-8 -*-
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

import docx_helpers as H
from fea_exp2_report import report_build_exp2
from report_compliance import _has_yellow, _validate, strip_yellow


def _valid_report(tmp_path):
    tpl = H.make_template(tmp_path / "tpl.docx")
    imgs = H.make_images(tmp_path / "img")
    out = tmp_path / "report.docx"
    report_build_exp2(
        str(tpl), str(out),
        images={"geom": imgs["geom"], "total": imgs["total"], "dir": imgs["dir"], "stress": imgs["stress"]},
        **H.EXP2_PARAMS,
    )
    return tpl, out


def _errors(tpl, rep):
    ok, errors, stats, allowed = _validate(str(tpl), str(rep))
    return ok, errors


def test_valid_report_passes(tmp_path):
    tpl, rep = _valid_report(tmp_path)
    ok, errors = _errors(tpl, rep)
    assert ok, errors


def test_non_highlighted_text_change_fails(tmp_path):
    tpl, rep = _valid_report(tmp_path)
    doc = Document(str(rep))
    caution = next(p for p in doc.paragraphs if p.text.startswith("注意事项"))
    caution.runs[0].text = "被改动的说明文字"
    doc.save(str(rep))
    ok, errors = _errors(tpl, rep)
    assert not ok
    assert any("non-highlighted paragraph text changed" in e for e in errors)


def test_run_formatting_change_fails(tmp_path):
    tpl, rep = _valid_report(tmp_path)
    doc = Document(str(rep))
    caution = next(p for p in doc.paragraphs if p.text.startswith("注意事项"))
    caution.runs[0].bold = True
    doc.save(str(rep))
    ok, errors = _errors(tpl, rep)
    assert not ok
    assert any("run formatting changed" in e for e in errors)


def test_cell_run_formatting_change_fails(tmp_path):
    tpl, rep = _valid_report(tmp_path)
    doc = Document(str(rep))
    cell = doc.tables[0].cell(0, 0)  # non-highlighted label cell 姓名
    cell.paragraphs[0].runs[0].italic = True
    doc.save(str(rep))
    ok, errors = _errors(tpl, rep)
    assert not ok
    assert any("run formatting changed" in e for e in errors)


def test_tracked_changes_rejected(tmp_path):
    tpl, rep = _valid_report(tmp_path)
    doc = Document(str(rep))
    caution = next(p for p in doc.paragraphs if p.text.startswith("注意事项"))
    ins = OxmlElement("w:ins")
    ins.set(qn("w:id"), "1")
    ins.set(qn("w:author"), "tester")
    run = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = "隐藏插入"
    run.append(t)
    ins.append(run)
    caution._p.append(ins)
    doc.save(str(rep))
    ok, errors = _errors(tpl, rep)
    assert not ok
    assert any("tracked changes" in e for e in errors)


def test_has_yellow_recognises_highlight_and_shading(tmp_path):
    from docx import Document as D

    doc = D()
    p1 = doc.add_paragraph()
    H.add_highlighted_run(p1, "a")
    assert _has_yellow(p1._p)

    p2 = doc.add_paragraph()
    H.add_shaded_run(p2, "b", fill="FFFF00")
    assert _has_yellow(p2._p)

    p3 = doc.add_paragraph()
    H.add_shaded_run(p3, "c", fill="D9E2F3")  # light blue, not an answer field
    assert not _has_yellow(p3._p)


def test_strip_yellow_removes_both_markups():
    doc = Document()
    p = doc.add_paragraph()
    run = H.add_highlighted_run(p, "x")
    rpr = run._r.find(qn("w:rPr"))
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), "FFFF00")
    rpr.append(shd)
    strip_yellow(rpr)
    assert not _has_yellow(rpr)
