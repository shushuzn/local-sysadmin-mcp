# -*- coding: utf-8 -*-
import zipfile

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from office_report import report_remove_highlight


def _add_shd(run, fill, val="clear", color="auto"):
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), val)
    shd.set(qn("w:color"), color)
    shd.set(qn("w:fill"), fill)
    run._r.get_or_add_rPr().append(shd)


def _doc(tmp_path):
    doc = Document()
    p = doc.add_paragraph()
    r = p.add_run("答案A")
    r.font.highlight_color = WD_COLOR_INDEX.YELLOW
    r2 = p.add_run("答案B")
    r2.font.highlight_color = WD_COLOR_INDEX.BRIGHT_GREEN
    p2 = doc.add_paragraph()
    r3 = p2.add_run("答案C")
    _add_shd(r3, "FFFF00")
    r4 = p2.add_run("答案D")
    _add_shd(r4, "auto")
    p3 = doc.add_paragraph()
    r5 = p3.add_run("其他班级")
    r5.font.highlight_color = WD_COLOR_INDEX.YELLOW
    cell = doc.add_table(rows=1, cols=1).cell(0, 0)
    _add_shd(cell.paragraphs[0].add_run("示例班级"), "FFFF00")
    tcpr = cell._tc.get_or_add_tcPr()
    tc_shd = OxmlElement("w:shd")
    tc_shd.set(qn("w:val"), "clear")
    tc_shd.set(qn("w:color"), "auto")
    tc_shd.set(qn("w:fill"), "FFFF00")
    tcpr.append(tc_shd)
    path = tmp_path / "doc.docx"
    doc.save(str(path))
    return path


def _xml(path):
    with zipfile.ZipFile(path) as z:
        return z.read("word/document.xml").decode("utf-8")


def test_remove_highlight_only_removes_yellow(tmp_path):
    path = _doc(tmp_path)
    msg = report_remove_highlight(str(path))
    xml = _xml(path)
    assert "<w:highlight" in xml  # non-yellow highlight kept
    assert 'w:fill="auto"' in xml  # non-yellow shading kept
    assert 'w:fill="FFFF00"' not in xml
    assert "答案A" in xml and "答案B" in xml and "其他班级" in xml
    assert "Removed yellow highlight tags: 2, yellow shading tags: 3" in msg


def test_remove_highlight_only_text_targets_selected_paragraph(tmp_path):
    path = _doc(tmp_path)
    msg = report_remove_highlight(str(path), only_text="示例班级")
    xml = _xml(path)
    assert "示例班级" in xml
    # targeted yellow highlight/shading removed, other yellow left untouched
    assert xml.count("<w:highlight") == 3
    assert xml.count('w:fill="FFFF00"') == 1
    assert "Removed yellow highlight tags: 0, yellow shading tags: 2" in msg
    assert "paragraphs/cells containing '示例班级'" in msg


def test_remove_highlight_noop_reports_no_target(tmp_path):
    doc = Document()
    doc.add_paragraph("plain")
    path = tmp_path / "plain.docx"
    doc.save(str(path))
    before = _xml(path)
    msg = report_remove_highlight(str(path))
    assert "No yellow highlight or yellow shading found" in msg
    assert _xml(path) == before
