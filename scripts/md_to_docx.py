#!/usr/bin/env python
"""report.md(마크다운 일부)를 report.docx 로 바꾼다. python-docx 가 필요하다: pip install python-docx

지원하는 문법
  # 제목        ## 절        ### 소절
  문단(빈 줄로 구분)        - 목록        1. 번호 목록
  | 파이프 | 표 |           ![그림 캡션](경로){width=12}     (width 는 cm, 생략하면 15)
  **굵게**   `코드`         <!-- pagebreak -->


출처
    수업에서 배포된 후처리 스크립트를 그대로 썼다. 폴더 구조에 의존하지 않고
    --dir 아래의 json·csv·md를 전부 훑으므로 이 프로젝트의 results/ 구성에
    수정 없이 쓸 수 있다.

사용: python md_to_docx.py report/report.md report/report.docx
이미지 경로는 report.md 가 있는 폴더를 기준으로 읽는다.
"""
import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

FONT = "맑은 고딕"
TEAL = RGBColor(0x00, 0x6D, 0x70)
NAVY = RGBColor(0x16, 0x2B, 0x48)
GRAY = RGBColor(0x47, 0x59, 0x6B)


# 반응 모식도 기본 폭(cm). 20쪽 제한에 맞추려고 15에서 줄였다. 더 줄이면 반응식의
# 글자가 작아져 가독성이 떨어지므로, 쪽수가 넘칠 때는 본문을 줄여서 맞춘다.
# 본문 폭은 17.4 cm다(21 − 좌우 1.8). 9.8 cm는 그 56%여서, 반응 모식도 하나에
# 분자가 두셋 들어가면 원자 기호가 1.35 mm(5~6 pt 글자 수준)로 떨어진다. 표를
# 9 pt로 압축해 19쪽이 되면서 생긴 여유를 그림에 돌린다. 20쪽을 넘기면 안 되므로
# 이 값을 올릴 때는 반드시 Word로 쪽수를 다시 센다 (SKILL.md 10절).
# 실측: 9.8 → 19쪽, 12.0 → 20쪽, 13.0 → 20쪽 (본문 25,887자 기준).
# 검토 반영으로 본문이 약 28,000자로 늘어 한 쪽분이 더 들므로 10.0으로 내렸다.
DEFAULT_IMG_CM = 10.0


def set_font(style_or_run, name=FONT):
    style_or_run.font.name = name
    rpr = style_or_run.element.get_or_add_rPr() if hasattr(style_or_run.element, "get_or_add_rPr") else style_or_run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rfonts.set(qn(attr), name)


def setup(doc):
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    # 2.0cm에서 1.8cm로 줄였다. 4·7장을 고쳐 다시 생성한 뒤 한 쪽이 넘쳤는데,
    # 반응식 그림을 줄이면 구조식 글자가 작아지므로 여백으로 맞췄다.
    sec.left_margin = sec.right_margin = Cm(1.8)
    sec.top_margin = sec.bottom_margin = Cm(1.6)
    normal = doc.styles["Normal"]
    normal.font.size = Pt(10)
    set_font(normal)
    # 4pt에서 3pt로 줄였다. 4·7장을 고쳐 다시 생성한 뒤 21쪽이 되었는데, 반응식
    # 그림을 더 줄이면 구조식 글자가 작아지므로 문단 여백으로 한 쪽을 줄였다.
    normal.paragraph_format.space_after = Pt(1)
    normal.paragraph_format.line_spacing = 1.05
    for name, size, color in (("Title", 20, NAVY), ("Heading 1", 14, TEAL), ("Heading 2", 11.5, NAVY)):
        st = doc.styles[name]
        st.font.size, st.font.bold = Pt(size), True
        st.font.color.rgb = color
        set_font(st)
        st.paragraph_format.space_before = Pt(9 if name != "Title" else 0)
        st.paragraph_format.space_after = Pt(6)
        st.paragraph_format.keep_with_next = True
    for name in ("List Bullet", "List Number"):
        set_font(doc.styles[name])


def add_runs(par, text, size=None, color=None, bold=None):
    for part in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            run, is_bold = par.add_run(part[2:-2]), True
        elif part.startswith("`") and part.endswith("`"):
            run, is_bold = par.add_run(part[1:-1]), False
            set_font(run, "Consolas")
            run._element.get_or_add_rPr().find(qn("w:rFonts")).set(qn("w:eastAsia"), FONT)
        else:
            run, is_bold = par.add_run(part), False
        if is_bold or bold:
            run.bold = True
        if size:
            run.font.size = Pt(size)
        if color is not None:
            run.font.color.rgb = color
    return par


def shade(cell, hex_fill):
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tcpr.append(shd)


def line_width(text):
    """9pt 기준으로 한 줄의 폭(cm)을 근사한다."""
    total = 0.0
    for ch in text:
        if ord(ch) >= 0x1100:
            total += 0.33
        elif ch in "il.,:;|'!() ":
            total += 0.11
        elif ch.isupper() or ch in "mw@":
            total += 0.21
        else:
            total += 0.17
    return total


def column_widths(rows, total_cm=16.6):
    """내용 길이에 맞춰 열 너비(cm)를 정한다. 가장 긴 낱말은 줄바꿈 없이 들어가게 한다."""
    ideal, minimum = [], []
    for j in range(len(rows[0])):
        want = need = 0.0
        for r in rows:
            for line in re.sub(r"\*\*|`", "", r[j]).split("<br>"):
                want = max(want, line_width(line))
                for token in line.split():
                    need = max(need, min(line_width(token), 3.2))
        ideal.append(want + 0.4)
        minimum.append(need + 0.4)
    if sum(ideal) <= total_cm:
        return [w * total_cm / sum(ideal) for w in ideal]
    if sum(minimum) >= total_cm:
        return [w * total_cm / sum(minimum) for w in minimum]
    extra = total_cm - sum(minimum)
    spare = [max(i - m, 0.0) for i, m in zip(ideal, minimum)]
    return [m + extra * s / sum(spare) for m, s in zip(minimum, spare)]


def add_table(doc, rows):
    header, body = rows[0], rows[1:]
    table = doc.add_table(rows=1, cols=len(header))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for i, h in enumerate(header):
        cell = table.rows[0].cells[i]
        cell.text = ""
        add_runs(cell.paragraphs[0], h, size=9, bold=True)
        shade(cell, "D9EBEB")
    for r in body:
        cells = table.add_row().cells
        for i, v in enumerate(r):
            cells[i].text = ""
            lines = v.split("<br>")
            for k, line in enumerate(lines):
                par = cells[i].paragraphs[0] if k == 0 else cells[i].add_paragraph()
                add_runs(par, line.strip(), size=9)
    widths = column_widths(rows)
    for j, w in enumerate(widths):
        table.columns[j].width = Cm(w)
    for ri, row in enumerate(table.rows):
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for j, cell in enumerate(row.cells):
            cell.width = Cm(widths[j])
            for par in cell.paragraphs:
                par.paragraph_format.space_after = Pt(0)
                par.paragraph_format.line_spacing = 1.0
                # 표 칸은 본문보다 한 호 작게 짠다. 6장에 문헌 실측 수율 표가
                # 들어가면서 표 행이 91개에서 109개로 늘어 22쪽이 됐다. 그림을
                # 줄이면 구조를 못 읽으므로, 먼저 표 쪽에서 줄인다.
                for r in par.runs:
                    r.font.size = Pt(9)
                if ri < len(table.rows) - 1:
                    par.paragraph_format.keep_with_next = True
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def keep_intro_with_next(doc):
    """표·그림 바로 앞의 문단이 다음 쪽에 혼자 남지 않도록 표·그림과 같은 쪽에 둔다."""
    for par in doc.paragraphs:
        nxt = par._p.getnext()
        if nxt is None or par.style.name.startswith(("Title", "Heading")):
            continue
        if nxt.tag == qn("w:tbl") or nxt.xpath(".//w:drawing") or (
                nxt.tag == qn("w:p") and nxt.xpath("./w:pPr/w:keepNext") and re.match(r"^(표) ?\d+[.:]", "".join(nxt.itertext()).strip())):
            par.paragraph_format.keep_with_next = True


def split_row(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


#  장이 하나도 없는 마크다운도 그대로 docx로 바꾸던 때가 있었다. 제목 한 줄짜리
#  파일이 제출용 docx가 되어도 아무도 멈추지 않았다. 변환 전에 본문이 있는지 본다.
MIN_CHAPTERS = 5


def guard(md_path, lines):
    chapters = [l for l in lines if l.startswith("## ")]
    if len(chapters) < MIN_CHAPTERS:
        raise SystemExit(
            f"변환 중단 — {md_path}에 장(`## `)이 {len(chapters)}개뿐이다 "
            f"(최소 {MIN_CHAPTERS}개). 보고서가 조립되지 않았다.\n"
            "  먼저 python scripts/generate_report.py 로 장을 생성한다.")


def convert(md_path, out_path):
    base = Path(md_path).parent
    lines = Path(md_path).read_text(encoding="utf-8").splitlines()
    guard(md_path, lines)
    doc = Document()
    setup(doc)
    i, buf = 0, []

    def flush():
        if buf:
            par = doc.add_paragraph()
            add_runs(par, " ".join(s.strip() for s in buf))
            if re.match(r"^(표|그림) ?\d+[.:]", buf[0].strip()):
                par.paragraph_format.keep_with_next = buf[0].strip().startswith("표")
                for r in par.runs:
                    r.font.size, r.bold = Pt(9.5), True
            buf.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s:
            flush(); i += 1; continue
        if s == "<!-- pagebreak -->":
            flush(); doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE); i += 1; continue
        m = re.match(r"^(#{1,3})\s+(.*)$", s)
        if m:
            flush()
            level = len(m.group(1))
            style = {1: "Title", 2: "Heading 1", 3: "Heading 2"}[level]
            par = doc.add_paragraph(style=style)
            add_runs(par, m.group(2))
            i += 1; continue
        m = re.match(r"^!\[(.*?)\]\((.*?)\)(\{width=([\d.]+)\})?$", s)
        if m:
            flush()
            width = float(m.group(4)) if m.group(4) else DEFAULT_IMG_CM
            doc.add_picture(str(base / m.group(2)), width=Cm(width))
            doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            doc.paragraphs[-1].paragraph_format.keep_with_next = True
            doc.paragraphs[-1].paragraph_format.line_spacing = 1.0   # 배수 줄간격이 그림 높이를 늘리지 않게 한다
            cap = doc.add_paragraph()
            add_runs(cap, m.group(1), size=9.5, color=GRAY)
            cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            i += 1; continue
        if s.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                if not re.match(r"^\|[\s:|-]+\|$", lines[i].strip()):
                    rows.append(split_row(lines[i]))
                i += 1
            add_table(doc, rows); continue
        m = re.match(r"^(-|\d+\.)\s+(.*)$", s)
        if m:
            flush()
            par = doc.add_paragraph(style="List Bullet" if m.group(1) == "-" else "List Number")
            add_runs(par, m.group(2))
            par.paragraph_format.space_after = Pt(2)
            i += 1; continue
        buf.append(line); i += 1
    flush()
    keep_intro_with_next(doc)
    doc.save(out_path)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("사용: python md_to_docx.py report/report.md report/report.docx")
    convert(sys.argv[1], sys.argv[2])
    print("저장:", sys.argv[2])
