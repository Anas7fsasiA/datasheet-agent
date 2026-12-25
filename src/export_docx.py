import io
import os
import tempfile

import pypandoc
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

BR_FILTER = """function RawInline(el)
  if el.text:match("^<br") then return pandoc.LineBreak() end
end"""


def md_to_docx(md: str) -> bytes:
    """Markdown з формулами LaTeX -> документ Word із таблицями."""
    with tempfile.TemporaryDirectory() as tmp:
        flt = os.path.join(tmp, "br.lua")
        out = os.path.join(tmp, "table.docx")
        with open(flt, "w", encoding="utf-8") as f:
            f.write(BR_FILTER)
        pypandoc.convert_text(md, "docx", format="markdown", outputfile=out,
                              extra_args=[f"--lua-filter={flt}"])
        doc = Document(out)

    sec = doc.sections[0]                      # альбомний A4
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = 10692000, 7560000
    sec.left_margin = sec.right_margin = 540000
    sec.top_margin = sec.bottom_margin = 540000

    for table in doc.tables:                   # межі клітинок
        borders = OxmlElement("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            el = OxmlElement(f"w:{side}")
            el.set(qn("w:val"), "single")
            el.set(qn("w:sz"), "4")
            borders.append(el)
        table._tbl.tblPr.append(borders)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()