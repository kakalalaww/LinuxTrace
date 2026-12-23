#!/usr/bin/env python3
"""Build a Word draft from the Markdown report (simple converter, python-docx).

This is a DRAFT layout; the official 学生实验报告格式 - 期末大作业.doc template was not
provided. Re-run:  <bundled python with python-docx> scripts/build_report_docx.py
"""
import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "report" / "LinuxTrace_实验报告_草稿.md"
OUT = ROOT / "report" / "LinuxTrace_实验报告_草稿.docx"


def set_east_asia(font, name="宋体"):
    font.name = "Times New Roman"
    rpr = font.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        from docx.oxml import OxmlElement
        rfonts = OxmlElement("w:rFonts"); rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)


def style_font(style, name="宋体", size=None, bold=None, color=None):
    style.font.name = "Times New Roman"
    style.element.rPr.rFonts.set(qn("w:eastAsia"), name)
    if size: style.font.size = Pt(size)
    if bold is not None: style.font.bold = bold
    if color is not None: style.font.color.rgb = color


def add_runs(par, text, base_bold=False, size=None, color=None):
    # handle **bold** segments, keep rest plain; escape none
    parts = re.split(r"(\*\*.+?\*\*)", text)
    for part in parts:
        if not part:
            continue
        b = base_bold
        t = part
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            b = True; t = part[2:-2]
        run = par.add_run(t)
        run.bold = b
        if size: run.font.size = Pt(size)
        if color: run.font.color.rgb = color
        run.font.name = "Times New Roman"
        run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "宋体")


def main():
    doc = Document()
    sec = doc.sections[0]
    # margins
    sec.top_margin = Inches(0.7); sec.bottom_margin = Inches(0.7); sec.left_margin = Inches(0.75); sec.right_margin = Inches(0.75)
    st = doc.styles["Normal"]; style_font(st, "宋体", 10.5)
    st.paragraph_format.line_spacing = 1.25
    st.paragraph_format.space_after = Pt(3)
    for nm, sz in (("Heading 1", 14), ("Heading 2", 12), ("Heading 3", 11)):
        s = doc.styles[nm]; style_font(s, "黑体", sz, True, RGBColor(0, 0, 0)); s.paragraph_format.space_before = Pt(8); s.paragraph_format.space_after = Pt(3)
    try:
        title_style = doc.styles["Title"]; style_font(title_style, "黑体", 18, True, RGBColor(0, 0, 0))
    except Exception:
        pass

    lines = SRC.read_text(encoding="utf-8").splitlines()
    i = 0
    in_code = False; code_buf = []
    while i < len(lines):
        line = lines[i].rstrip("\n")
        if line.startswith("~~~"):
            if not in_code:
                in_code = True; code_buf = []
            else:
                in_code = False
                if code_buf:
                    p = doc.add_paragraph()
                    p.paragraph_format.left_indent = Inches(0.2)
                    r = p.add_run("\n".join(code_buf)); r.font.name = "Consolas"; r.font.size = Pt(8.5)
                    r._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "宋体")
            i += 1; continue
        if in_code:
            code_buf.append(line); i += 1; continue
        if not line.strip():
            i += 1; continue
        # image
        m = re.match(r"!\[(.*?)\]\((.+?)\)", line.strip())
        if m:
            p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            img = (SRC.parent / m.group(2)).resolve()
            if img.exists():
                try:
                    p.add_run().add_picture(str(img), width=Inches(6.1))
                except Exception as e:
                    p.add_run("[image %s: %s]" % (m.group(1), e))
            else:
                p.add_run("[missing image: %s]" % m.group(2))
            i += 1; continue
        # heading
        if line.startswith("# "):
            p = doc.add_paragraph(style="Title"); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_runs(p, line[2:].strip(), True, 19)
            i += 1; continue
        if line.startswith("## "):
            h = doc.add_heading(level=1); add_runs(h, line[3:].strip(), True, 14)
            if line[3:].strip().startswith("参考资料"):
                doc.add_page_break()
            i += 1; continue
        if line.startswith("### "):
            h = doc.add_heading(level=2); add_runs(h, line[4:].strip(), True, 12); i += 1; continue
        # horizontal rule
        if line.strip() in ("---", "***"):
            p = doc.add_paragraph(); p.paragraph_format.space_after = Pt(2)
            r = p.add_run("─" * 50); r.font.size = Pt(6); r.font.color.rgb = RGBColor(160, 160, 160)
            i += 1; continue
        # table block
        if line.lstrip().startswith("|"):
            block = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                block.append(lines[i].strip()); i += 1
            rows = []
            for b in block:
                cells = [c.strip() for c in b.strip("|").split("|")]
                if all(re.match(r"^:?-{2,}:?$", c.replace(" ", "")) for c in cells if c):
                    continue
                rows.append(cells)
            if rows:
                ncol = max(len(r) for r in rows)
                tbl = doc.add_table(rows=len(rows), cols=ncol); tbl.style = "Table Grid"
                for ri, row in enumerate(rows):
                    for ci in range(ncol):
                        val = row[ci] if ci < len(row) else ""
                        cell = tbl.cell(ri, ci)
                        cell.text = ""
                        p = cell.paragraphs[0]; p.paragraph_format.space_after = Pt(1); p.paragraph_format.line_spacing = 1.0
                        add_runs(p, val, base_bold=(ri == 0), size=8.5)
                doc.add_paragraph().paragraph_format.space_after = Pt(1)
            continue
        # blockquote / ordinary paragraph
        if line.startswith(">"):
            p = doc.add_paragraph(); p.paragraph_format.left_indent = Inches(0.25)
            add_runs(p, line[1:].strip(), False, 9.5, RGBColor(90, 90, 90)); i += 1; continue
        # bullets
        if re.match(r"^\s*[-*]\s+", line):
            txt = re.sub(r"^\s*[-*]\s+", "", line)
            p = doc.add_paragraph(style="List Bullet"); add_runs(p, txt, False, 10.5); i += 1; continue
        if re.match(r"^\s*\d+\.\s+", line):
            p = doc.add_paragraph(); p.paragraph_format.left_indent = Inches(0.25)
            add_runs(p, line.strip(), False, 10.5); i += 1; continue
        # normal paragraph
        p = doc.add_paragraph(); add_runs(p, line, False, 10.5); i += 1
    # footer note + page number field
    from docx.oxml import OxmlElement
    footer = sec.footer.paragraphs[0]; footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = footer.add_run("LinuxTrace 实验报告（草稿，未套正式模板） · 第 "); r.font.size = Pt(8); r.font.color.rgb = RGBColor(120, 120, 120)
    fld1 = OxmlElement("w:fldSimple"); fld1.set(qn("w:instr"), "PAGE"); r._element.addnext(fld1)
    doc.core_properties.title = "LinuxTrace 实验报告（草稿）"
    doc.core_properties.author = "刘欢 121122024034"
    doc.save(str(OUT))
    print("wrote", OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main()
