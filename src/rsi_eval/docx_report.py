"""Write a report page as a Word document.

Every report is still built as an HTML string by its own renderer; this turns that string
into a .docx (headings, paragraphs, lists, tables, bold, and the good / fair / poor colours)
so the outputs are Word files. Styling that Word cannot show, such as sticky headers, is dropped.
"""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

# The report colours: (cell fill, text colour)
LEVELS = {"good": ("E9F7EF", "1E8449"), "fair": ("FEF5E7", "B9770E"), "poor": ("FDECEA", "C0392B")}
SKIP = {"style", "script", "title", "head"}
BLOCKS = {"p", "div", "section", "main", "body", "summary", "pre"}


def _shade(cell, fill: str) -> None:
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), fill)
    cell._tc.get_or_add_tcPr().append(shd)


class _Writer(HTMLParser):
    def __init__(self, doc):
        super().__init__(convert_charrefs=True)
        self.doc, self.para, self.skip, self.bold, self.italic = doc, None, 0, 0, 0
        self.lists: list[str] = []
        self.table = self.row = self.cell = None
        self.rows: list[list[tuple[str, list, str | None, bool]]] = []  # table being collected
        self.colour: str | None = None
        self.gap = False  # a bold label just ended: keep it apart from the text after it

    # --- where text goes -----------------------------------------------------------
    def _target(self):
        if self.para is None:
            if self.cell is not None:
                self.para = self.cell[1].append([]) or self.cell[1][-1]
            else:
                self.para = self.doc.add_paragraph()
        return self.para

    def _close(self):
        self.para = None

    # --- tags ----------------------------------------------------------------------
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        level = next((c for c in classes if c in LEVELS), None)
        if tag in SKIP:
            self.skip += 1
        elif tag in ("h1", "h2", "h3", "h4") and self.cell is None:
            self.para = self.doc.add_heading(level=int(tag[1]) if tag != "h1" else 0)
        elif tag in BLOCKS or tag == "br":
            self._close()
            if level and self.cell is None:
                self.colour = level
            if tag in ("summary",):
                self.bold += 1
        elif tag in ("ul", "ol"):
            self.lists.append("List Number" if tag == "ol" else "List Bullet")
        elif tag == "li":
            self._close()
            if self.cell is None:
                self.para = self.doc.add_paragraph(style=self.lists[-1] if self.lists else "List Bullet")
        elif tag == "table":
            self._close()
            self.rows = []
        elif tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self._close()
            self.cell = (tag, [], level, False)
            self.rows[-1].append(self.cell)
        elif tag in ("b", "strong"):
            self.bold += 1
        elif tag in ("i", "em") or (tag == "span" and "near" in classes):
            if tag == "span":
                self._close()
            self.italic += 1
        elif tag == "span" and level:
            self.colour = level

    def handle_endtag(self, tag):
        if tag in SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in ("h1", "h2", "h3", "h4") or tag in BLOCKS or tag == "li":
            self._close()
            self.colour = None
            if tag == "summary":
                self.bold = max(0, self.bold - 1)
        elif tag in ("ul", "ol") and self.lists:
            self.lists.pop()
        elif tag in ("td", "th"):
            self._close()
            self.cell = None
        elif tag == "table":
            self._flush_table()
        elif tag in ("b", "strong"):
            self.bold = max(0, self.bold - 1)
            self.gap = True
        elif tag in ("i", "em") or tag == "span":
            if self.italic:
                self.italic -= 1
            self.colour = None if tag == "span" and self.cell is None else self.colour

    def handle_data(self, data):
        if self.skip or not data.strip() and self.para is None:
            return
        text = " ".join(data.split())
        if data[:1].isspace():
            text = " " + text
        if data[-1:].isspace() and text.strip():
            text += " "
        if self.gap and text[:1].isalnum():
            text = " " + text
        self.gap = False
        if self.cell is not None:
            self._target().append((text, bool(self.bold or self.cell[0] == "th"), bool(self.italic)))
            return
        run = self._target().add_run(text)
        run.bold, run.italic = bool(self.bold) or None, bool(self.italic) or None
        if self.colour:
            run.font.color.rgb = RGBColor.from_string(LEVELS[self.colour][1])

    # --- tables are collected whole, then written ----------------------------------
    def _flush_table(self):
        rows = [r for r in self.rows if r]
        self.rows = []
        if not rows:
            return
        width = max(len(r) for r in rows)
        table = self.doc.add_table(rows=len(rows), cols=width)
        table.style = "Table Grid"
        for i, row in enumerate(rows):
            for j, (tag, paras, level, _) in enumerate(row):
                cell = table.cell(i, j)
                cell.paragraphs[0].text = ""
                for k, runs in enumerate(p for p in paras if any(t.strip() for t, _, _ in p)):
                    para = cell.paragraphs[0] if k == 0 else cell.add_paragraph()
                    for text, bold, italic in runs:
                        run = para.add_run(text if k or para.runs else text.lstrip())
                        run.bold, run.italic = bold or None, italic or None
                        run.font.size = Pt(9)
                        if level:
                            run.font.color.rgb = RGBColor.from_string(LEVELS[level][1])
                if level:
                    _shade(cell, LEVELS[level][0])
                elif tag == "th":
                    _shade(cell, "E8ECEF")
        self.doc.add_paragraph()


def html_to_docx(html: str, path: Path) -> Path:
    """Write ``html`` (a report page) to ``path`` as a Word document, and the page itself beside it as .html.

    Returns the Word path."""
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    writer = _Writer(doc)
    writer.feed(html)
    writer.close()
    path = Path(path).with_suffix(".docx")
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    path.with_suffix(".html").write_text(html, encoding="utf-8")
    return path
