"""Pure helpers: file readers, chunking, search, markdown -> Word/PDF, flashcard sheets, web snippets."""
from __future__ import annotations

import functools
import importlib.util
import io
import re


# ------------------------------------------------------------------ readers
def read_pdf(data: bytes) -> list[tuple[int, str]]:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            ok = reader.decrypt("")
        except Exception:  # noqa: BLE001
            ok = 0
        if not ok:
            raise ValueError("This PDF is password-protected.")
    pages = []
    for i, page in enumerate(reader.pages, 1):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001
            text = ""
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        pages.append((i, text))
    return pages


def read_pptx(data: bytes) -> list[dict]:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    def walk(shapes, out):
        for sh in shapes:
            if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
                walk(sh.shapes, out)
                continue
            if getattr(sh, "has_text_frame", False) and sh.has_text_frame:
                t = "\n".join(p.text.strip() for p in sh.text_frame.paragraphs if p.text.strip())
                if t:
                    out.append(t)
            if getattr(sh, "has_table", False) and sh.has_table:
                for row in sh.table.rows:
                    out.append(" | ".join(c.text.strip() for c in row.cells))

    prs = Presentation(io.BytesIO(data))
    slides = []
    for n, slide in enumerate(prs.slides, 1):
        parts: list[str] = []
        walk(slide.shapes, parts)
        title = ""
        try:
            if slide.shapes.title is not None:
                title = slide.shapes.title.text.strip()
        except Exception:  # noqa: BLE001
            pass
        notes = ""
        try:
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text.strip()
        except Exception:  # noqa: BLE001
            pass
        slides.append(dict(n=n, title=title or f"Slide {n}", text="\n".join(parts), notes=notes))
    return slides


def read_docx(data: bytes) -> str:
    """All text of a Word file, including text inside tables (many resume templates use them)."""
    from docx import Document
    from docx.table import Table
    out: list[str] = []

    def walk(container):
        for item in container.iter_inner_content():
            if isinstance(item, Table):
                seen = set()
                for cell in (c for row in item.rows for c in row.cells):
                    if cell._tc not in seen:  # merged cells appear more than once
                        seen.add(cell._tc)
                        walk(cell)
            elif item.text.strip():
                out.append(item.text.strip())

    walk(Document(io.BytesIO(data)))
    return "\n".join(out)


# ------------------------------------------------------------------ chunking + retrieval
def chunk_pages(pages: list[tuple[int, str]], size: int = 1100, overlap: int = 150, source: str = "") -> list[dict]:
    """Overlapping chunks that start and end on whole words."""
    chunks = []
    for page, text in pages:
        start = 0
        while start < len(text):
            end = min(start + size, len(text))
            if end < len(text):
                cut = max(text.rfind(" ", start + size // 2, end), text.rfind("\n", start + size // 2, end))
                end = cut if cut > start else end
            piece = text[start:end].strip()
            if len(piece) >= 40 or (piece and len(text) < 40):
                chunks.append(dict(page=page, text=piece, source=source))
            if end >= len(text):
                break
            nxt = end - overlap
            space = text.find(" ", nxt, end)
            start = space + 1 if space != -1 else max(nxt, start + 1)
    return chunks


class Retriever:
    """Hybrid keyword search: whole words/phrases plus word fragments, so 'photosynthetic' finds 'photosynthesis'.

    No GPU, no vector DB, no extra services. Synonyms are handled by the caller, which rewrites hard questions.
    """

    WORD, FRAG = 0.75, 0.25

    def __init__(self, chunks: list[dict]):
        from sklearn.feature_extraction.text import TfidfVectorizer
        self.chunks = chunks
        texts = [c["text"] for c in chunks]
        try:
            self.vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True, max_features=60000)
            self.mat = self.vec.fit_transform(texts)
        except ValueError:  # e.g. only stop-words
            self.vec = TfidfVectorizer(sublinear_tf=True, token_pattern=r"(?u)\S+")
            self.mat = self.vec.fit_transform(texts)
        self.fvec = TfidfVectorizer(analyzer="char_wb", ngram_range=(4, 5), sublinear_tf=True, max_features=60000)
        self.fmat = self.fvec.fit_transform(texts)

    def search(self, query: str, k: int = 5) -> list[dict]:
        from sklearn.metrics.pairwise import linear_kernel
        words = linear_kernel(self.vec.transform([query]), self.mat).ravel()
        frags = linear_kernel(self.fvec.transform([query]), self.fmat).ravel()
        sims = self.WORD * words + self.FRAG * frags
        hits = [i for i in sims.argsort()[::-1][:k] if words[i] > 0 or frags[i] > 0.12]
        return [dict(self.chunks[i], score=float(sims[i])) for i in hits]


def spread(items: list, n: int) -> list:
    """Up to n items taken evenly from the whole list (start, middle and end)."""
    if len(items) <= n:
        return list(items)
    return [items[i * len(items) // n] for i in range(n)]


def split_text(text: str, max_tokens: int, count) -> list[str]:
    """Split into pieces of at most max_tokens at paragraph, then line, then word breaks. ''.join(pieces) == text."""
    def pieces(s, seps):
        if count(s) <= max_tokens:
            return [s]
        if not seps:
            mid = len(s) // 2
            return pieces(s[:mid], ()) + pieces(s[mid:], ()) if len(s) > 1 else [s]
        parts = re.split(f"(?<={seps[0]})(?=\\S)", s)
        return [p for part in parts for p in pieces(part, seps[1:])]

    out: list[str] = []
    for p in pieces(text, (r"\n\s", r"\n", r"[.!?\u06d4]\s", r"\s")):
        if out and count(out[-1] + p) <= max_tokens:
            out[-1] += p
        else:
            out.append(p)
    return [p for p in out if p]


def pack(texts: list[str], max_tokens: int, count) -> list[str]:
    """Join consecutive texts into prompts of at most max_tokens; a single oversized text is split."""
    out: list[str] = []
    for t in (p for text in texts for p in split_text(text, max_tokens, count)):
        if out and count(out[-1] + t) + 2 <= max_tokens:
            out[-1] += "\n\n" + t
        else:
            out.append(t)
    return out


# ------------------------------------------------------------------ markdown -> docx
_INLINE = re.compile(r"(\*\*[^*]+\*\*|(?<!\w)\*[^*\s][^*]*\*(?!\w)|`[^`]+`)")


def table_cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


def is_table_rule(cells: list[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c) and any(cells)


def _runs(par, text: str) -> None:
    for part in _INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            par.add_run(part[2:-2]).bold = True
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            par.add_run(part[1:-1]).italic = True
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            par.add_run(part[1:-1]).font.name = "Consolas"
        else:
            par.add_run(part)


def docx_rtl(doc) -> None:
    """Mark Urdu/Arabic paragraphs as right-to-left so Word shows them correctly."""
    from docx.oxml import OxmlElement

    from core.pdftext import is_rtl
    pars = list(doc.paragraphs) + [p for t in doc.tables for row in t.rows for c in row.cells for p in c.paragraphs]
    for p in pars:
        if is_rtl(p.text):
            p._p.get_or_add_pPr().insert_element_before(
                OxmlElement("w:bidi"), "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing",
                "w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment",
                "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange")
            for run in p.runs:
                run.font.rtl = True


def md_to_docx(md: str, title: str = "") -> bytes:
    from docx import Document
    from docx.shared import Pt
    doc = Document()
    if title:
        doc.add_heading(title, 0)
    lines, i, in_code = md.splitlines(), 0, False
    while i < len(lines):
        s = lines[i].rstrip()
        i += 1
        if s.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(0)
            run = p.add_run(s)
            run.font.name, run.font.size = "Consolas", Pt(9.5)
            continue
        if not s.strip() or s.strip() in ("---", "***", "___"):
            continue
        if s.lstrip().startswith("|"):
            rows = [table_cells(s)]
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append(table_cells(lines[i]))
                i += 1
            rows = [r for r in rows if not is_table_rule(r)]
            if rows:
                tbl = doc.add_table(rows=len(rows), cols=max(len(r) for r in rows), style="Table Grid")
                for ri, r in enumerate(rows):
                    for ci, cell in enumerate(r):
                        par = tbl.cell(ri, ci).paragraphs[0]
                        _runs(par, cell)
                        if ri == 0:
                            for run in par.runs:
                                run.bold = True
                doc.add_paragraph()
            continue
        m = re.match(r"^(#{1,6})\s+(.*)", s)
        if m:
            doc.add_heading(re.sub(r"\*\*|`", "", m.group(2)).strip(), min(len(m.group(1)), 4))
            continue
        mb = re.match(r"^(\s*)[-*•]\s+(?:\[( |x|X)\]\s+)?(.*)", s)
        if mb:
            level = min(len(mb.group(1)) // 2, 2)
            box = "" if mb.group(2) is None else "☐ " if mb.group(2) == " " else "☑ "
            _runs(doc.add_paragraph(style=("List Bullet", "List Bullet 2", "List Bullet 3")[level]), box + mb.group(3))
            continue
        mn = re.match(r"^(\s*)(\d+)[.)]\s+(.*)", s)
        if mn:  # keep the author's own numbers: Word's list style would carry on counting across separate lists
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Pt(22 + 16 * min(len(mn.group(1)) // 2, 3))
            p.paragraph_format.first_line_indent = Pt(-18)
            _runs(p, f"{mn.group(2)}. {mn.group(3)}")
            continue
        if s.lstrip().startswith(">"):
            _runs(doc.add_paragraph(style="Intense Quote"), s.lstrip()[1:].strip())
        else:
            _runs(doc.add_paragraph(), s.strip())
    docx_rtl(doc)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ optional web search
@functools.lru_cache(maxsize=1)
def web_available() -> bool:
    return any(importlib.util.find_spec(m) for m in ("ddgs", "duckduckgo_search"))


def web_snippets(query: str, n: int = 6) -> list[tuple[str, str, str]]:
    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS
        with DDGS() as d:
            res = list(d.text(query, max_results=n))
        return [(r.get("title", ""), r.get("href") or r.get("url", ""), (r.get("body") or "")[:400]) for r in res]
    except Exception:  # noqa: BLE001
        return []


# ------------------------------------------------------------------ markdown -> PDF
def md_to_pdf(md: str, title: str = "") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from core.pdftext import para, safe_markup

    ink = colors.HexColor("#1f2937")
    acc = colors.HexColor("#4f46e5")
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=14.5, textColor=ink, spaceAfter=4)
    hs = {1: ParagraphStyle("h1", parent=body, fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=acc,
                            spaceBefore=12, spaceAfter=6),
          2: ParagraphStyle("h2", parent=body, fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=acc,
                            spaceBefore=10, spaceAfter=4),
          3: ParagraphStyle("h3", parent=body, fontName="Helvetica-Bold", fontSize=11.5, leading=15, spaceBefore=8,
                            spaceAfter=3)}
    quote = ParagraphStyle("q", parent=body, leftIndent=12, textColor=colors.HexColor("#4b5563"),
                           borderPadding=(2, 2, 2, 6), borderColor=acc, borderWidth=0, fontName="Helvetica-Oblique")
    code = ParagraphStyle("c", parent=body, fontName="Courier", fontSize=8.5, leading=11, backColor=colors.HexColor("#f3f4f6"),
                          leftIndent=6)

    story: list = []
    if title:
        story.append(para(title, ParagraphStyle("t", parent=hs[1], fontSize=24, leading=28, spaceAfter=10), markdown=False))
        story.append(HRFlowable(width="100%", thickness=1.2, color=acc, spaceAfter=8))
    lines, i, in_code = md.splitlines(), 0, False
    while i < len(lines):
        s = lines[i].rstrip()
        i += 1
        if s.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            indent = len(s) - len(s.lstrip())
            story.append(Paragraph("&nbsp;" * indent + safe_markup(s.lstrip()) or "&nbsp;", code))
            continue
        if not s.strip():
            story.append(Spacer(1, 4))
            continue
        if s.strip() in ("---", "***", "___"):
            story.append(HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#d1d5db"), spaceBefore=4, spaceAfter=6))
            continue
        m = re.match(r"^(#{1,6})\s+(.*)", s)
        if m:
            story.append(para(m.group(2).strip(), hs[min(len(m.group(1)), 3)]))
            continue
        if s.lstrip().startswith("|"):
            rows = [s]
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append(lines[i].rstrip())
                i += 1
            data = []
            for r in rows:
                cells = table_cells(r)
                if is_table_rule(cells):
                    continue
                font = "Helvetica-Bold" if not data else "Helvetica"
                data.append([para(c, ParagraphStyle("tc", parent=body, fontName=font, fontSize=9, leading=12, spaceAfter=0))
                             for c in cells])
            if data:
                width = max(len(r) for r in data)
                data = [r + [""] * (width - len(r)) for r in data]
                tbl = Table(data, hAlign="LEFT", repeatRows=1)
                tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d1d5db")),
                                         ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2ff")),
                                         ("VALIGN", (0, 0), (-1, -1), "TOP")]))
                story += [tbl, Spacer(1, 6)]
            continue
        mb = re.match(r"^(\s*)[-*•]\s+(?:\[( |x|X)\]\s+)?(.*)", s)
        if mb:
            lvl = len(mb.group(1)) // 2
            mark = "•" if mb.group(2) is None else "[ ]" if mb.group(2) == " " else "[x]"
            story.append(para(mb.group(3), ParagraphStyle("li", parent=body, leftIndent=(14 if mb.group(2) is None else 20) + 12 * lvl,
                                                          bulletIndent=2 + 12 * lvl,
                                                          spaceAfter=2), bullet=mark))
            continue
        mn = re.match(r"^(\s*)(\d+)[.)]\s+(.*)", s)
        if mn:
            lvl = len(mn.group(1)) // 2
            story.append(para(mn.group(3), ParagraphStyle("ol", parent=body, leftIndent=20 + 12 * lvl, bulletIndent=12 * lvl,
                                                          spaceAfter=2), bullet=f"{mn.group(2)}."))
            continue
        if s.lstrip().startswith(">"):
            story.append(para(s.lstrip()[1:].strip(), quote))
            continue
        story.append(para(s.strip(), body))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#9ca3af"))
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.drawString(18 * mm, 10 * mm, "Student Stack Pro")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=18 * mm, title=title or "Document")
    doc.build(story or [Spacer(1, 1)], onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def safe_pdf(md: str, title: str = "") -> bytes:
    """Never raises: returns b'' if the PDF could not be built (buttons then stay disabled)."""
    try:
        return md_to_pdf(md, title)
    except Exception:  # noqa: BLE001
        return b""


# ------------------------------------------------------------------ printable flashcards
def flashcards_pdf(cards: list[dict], title: str = "Flashcards") -> bytes:
    """Duplex-ready sheets: 8 cards/page; the back page is column-mirrored so fronts and backs line up."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas as cv

    from core.pdftext import fonts, is_rtl, plain, wrap_rtl

    W, H = A4
    M, HEAD = 12 * mm, 10 * mm
    cw, ch = (W - 2 * M) / 2, (H - 2 * M - HEAD) / 4
    buf = io.BytesIO()
    c = cv.Canvas(buf, pagesize=A4)
    c.setTitle(title)

    def draw_text(text, x, y, w, h, font="Helvetica"):
        gap, rtl = 1.25, is_rtl(text) and "Vazirmatn-Regular" in fonts()
        if rtl:
            font, gap = "Vazirmatn-Bold" if "Bold" in font else "Vazirmatn-Regular", 1.6
        else:
            text, other = plain(text)
            font = other or font
        room = h - 16 * mm
        for size in (16, 14, 12, 11, 10, 9, 8, 7):
            lines = wrap_rtl(text, font, size, w - 14 * mm) if rtl else simpleSplit(text, font, size, w - 14 * mm)
            if len(lines) * size * gap <= room:
                break
        else:
            lines = lines[:max(int(room // (size * gap)), 1)]
            lines[-1] = "..." + lines[-1][3:] if rtl else lines[-1][:-3].rstrip() + "..."
        block = len(lines) * size * gap
        ty = y + h / 2 + block / 2 - size
        c.setFont(font, size)
        for ln in lines:
            c.drawCentredString(x + w / 2, ty, ln)
            ty -= size * gap

    def page(batch, start, back):
        c.setFont("Helvetica", 8)
        c.setFillColor(colors.HexColor("#6b7280"))
        side = "ANSWERS (flip on long edge)" if back else "QUESTIONS (print this side first)"
        c.drawString(M, H - M - 2, f"Flashcards - {side}")
        for k, card in enumerate(batch):
            row, col = divmod(k, 2)
            if back:
                col = 1 - col
            x, y = M + col * cw, H - M - HEAD - (row + 1) * ch
            c.setFillColor(colors.HexColor("#ecfdf5" if back else "#eef2ff"))
            c.setStrokeColor(colors.HexColor("#9ca3af"))
            c.setDash(3, 3)
            c.roundRect(x + 2, y + 2, cw - 4, ch - 4, 8, fill=1, stroke=1)
            c.setDash()
            c.setFillColor(colors.HexColor("#6b7280"))
            c.setFont("Helvetica", 7)
            c.drawString(x + 8, y + ch - 12, f"{'A' if back else 'Q'}{start + k + 1}")
            c.setFillColor(colors.HexColor("#111827"))
            draw_text(card["a"] if back else card["q"], x, y, cw, ch, "Helvetica-Bold" if not back else "Helvetica")
        c.showPage()

    for start in range(0, len(cards), 8):
        batch = cards[start:start + 8]
        page(batch, start, False)
        page(batch, start, True)
    if not cards:
        c.showPage()
    c.save()
    return buf.getvalue()


def flashcards_csv(cards: list[dict]) -> str:
    """Two-column CSV (front,back) that Quizlet/Anki/Google Sheets import directly."""
    import csv
    buf = io.StringIO()
    w = csv.writer(buf)
    for cd in cards:
        w.writerow([cd["q"], cd["a"]])
    return buf.getvalue()
