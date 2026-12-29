"""PDF text that works in any script: Urdu/Arabic is shaped and laid out right-to-left, symbols get a fallback font."""
from __future__ import annotations

import functools
import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph
from reportlab.platypus.flowables import Flowable

FONT_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"
RTL = "\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc"
_RTL_RUN = re.compile(f"[{RTL}](?:[{RTL}\\s0-9]*[{RTL}])?")
_RTL_CHAR = re.compile(f"[{RTL}]")


@functools.lru_cache(maxsize=1)
def fonts() -> dict[str, frozenset]:
    """Register the bundled fonts once; returns {font name: characters it can draw}. Missing files are skipped."""
    found = {}
    for name in ("Vazirmatn-Regular", "Vazirmatn-Bold", "DejaVuSans"):
        path = FONT_DIR / f"{name}.ttf"
        if path.exists():
            font = TTFont(name, str(path))
            pdfmetrics.registerFont(font)
            found[name] = frozenset(font.face.charToGlyph)
    for name in found:
        bold = "Vazirmatn-Bold" if name.startswith("Vazir") and "Vazirmatn-Bold" in found else name
        pdfmetrics.registerFontFamily(name, normal=name, bold=bold, italic=name, boldItalic=bold)
    return found


def is_rtl(text: str) -> bool:
    """True when most letters are Urdu/Arabic, so the paragraph should run right-to-left."""
    n = len(_RTL_CHAR.findall(text))
    return n > 0 and n >= len(re.findall(r"[A-Za-z]", text))


def _in_cp1252(ch: str) -> bool:
    try:
        ch.encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


def shape(text: str) -> str:
    """Join Urdu/Arabic letters; still in reading order."""
    import arabic_reshaper
    return arabic_reshaper.reshape(text)


def visual(line: str, base: str = "R") -> str:
    from bidi.algorithm import get_display
    return get_display(line, base_dir=base)


def plain(text: str) -> tuple[str, str]:
    """(text, font) for single-font drawing of left-to-right text."""
    text = text.replace("\u2011", "-").replace("\u00a0", " ").replace("\t", "    ")
    if all(_in_cp1252(c) for c in text):
        return text, ""
    chars = fonts().get("DejaVuSans")
    if not chars:
        return "".join(c if _in_cp1252(c) else "?" for c in text), ""
    return "".join(c for c in text if ord(c) in chars), "DejaVuSans"


def safe_markup(text: str) -> str:
    """Escape text for a reportlab Paragraph and wrap characters Helvetica can't draw in a font that can."""
    text = escape(text.replace("\u2011", "-").replace("\u00a0", " ").replace("\t", "    "))
    have = fonts()

    def rtl(m):
        if "Vazirmatn-Regular" not in have:
            return "?" * len(m.group(0))
        return f'<font name="Vazirmatn-Regular">{visual(shape(m.group(0)))}</font>'

    def symbols(m):
        ok = "".join(c for c in m.group(0) if ord(c) in have.get("DejaVuSans", ()))
        return f'<font name="DejaVuSans">{ok}</font>' if ok else ""

    parts = []
    pos = 0
    odd = re.compile(r"[^\x00-\xff]+")

    def fix(seg):
        # characters above Latin-1 that cp1252 still covers (curly quotes, dashes, bullets) stay as they are
        return odd.sub(lambda m: re.sub(r"[^\u2013\u2014\u2018\u2019\u201a\u201c\u201d\u201e\u2020\u2021\u2022\u2026"
                                        r"\u2030\u2039\u203a\u20ac\u2122\u0152\u0153\u0160\u0161\u0178\u017d\u017e"
                                        r"\u0192\u02c6\u02dc]+", symbols, m.group(0)), seg)

    for m in _RTL_RUN.finditer(text):
        parts += [fix(text[pos:m.start()]), rtl(m)]
        pos = m.end()
    parts.append(fix(text[pos:]))
    return "".join(parts)


def inline(text: str) -> str:
    """Markdown bold/italic/code -> reportlab markup."""
    t = safe_markup(text)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1 (\2)", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\*\w])\*(?!\s)(.+?)(?<!\s)\*(?![\*\w])", r"<i>\1</i>", t)
    return re.sub(r"`([^`]+)`", r'<font name="Courier">\1</font>', t)


def wrap_rtl(text: str, font: str, size: float, width: float) -> list[str]:
    """Break right-to-left text into lines, each ready to draw. Wrapping happens before reordering."""
    have = fonts().get(font, frozenset())
    shaped = "".join(c for c in shape(text) if ord(c) in have or c.isspace())
    lines, cur = [], ""
    for word in shaped.split():
        trial = f"{cur} {word}".strip()
        if cur and pdfmetrics.stringWidth(trial, font, size) > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return [visual(ln) for ln in lines]


class RtlPara(Flowable):
    """A right-aligned paragraph (or list item) for Urdu/Arabic text."""

    def __init__(self, text: str, style: ParagraphStyle, bold: bool = False, bullet: str = "", _lines=None):
        super().__init__()
        self.text, self.style, self.bullet, self.bold = text, style, bullet, bold
        self.font = "Vazirmatn-Bold" if bold and "Vazirmatn-Bold" in fonts() else "Vazirmatn-Regular"
        self.leading = max(style.leading, style.fontSize * 1.65)
        self.spaceBefore, self.spaceAfter = style.spaceBefore, style.spaceAfter
        self.lines = _lines

    def _indent(self) -> float:
        return self.style.leftIndent

    def wrap(self, aw, ah):
        self.width = aw
        if self.lines is None or getattr(self, "_for", aw) != aw:
            self.lines = wrap_rtl(self.text, self.font, self.style.fontSize, aw - self._indent())
        self._for = aw
        self.height = self.leading * max(len(self.lines), 1)
        return aw, self.height

    def split(self, aw, ah):
        self.wrap(aw, ah)
        n = int(ah // self.leading)
        if n < 1 or n >= len(self.lines):
            return [] if n < 1 else [self]
        parts = []
        for i, chunk in enumerate((self.lines[:n], self.lines[n:])):
            p = RtlPara(self.text, self.style, self.bold, self.bullet if i == 0 else "", chunk)
            p._for = aw
            parts.append(p)
        return parts

    def draw(self):
        c, size = self.canv, self.style.fontSize
        c.setFillColor(self.style.textColor)
        c.setFont(self.font, size)
        y = self.height - self.leading + (self.leading - size) / 2 + size * 0.12
        if self.bullet:
            c.drawRightString(self.width - self.style.bulletIndent, y, self.bullet)
        for ln in self.lines:
            c.drawRightString(self.width - self._indent(), y, ln)
            y -= self.leading


def para(text: str, style: ParagraphStyle, bullet: str = "", markdown: bool = True):
    """The right paragraph for the text's language."""
    if is_rtl(text) and "Vazirmatn-Regular" in fonts():
        clean = re.sub(r"\*\*|`|(?<!\w)\*|\*(?!\w)", "", text) if markdown else text
        bold = "Bold" in style.fontName or (markdown and text.strip().startswith("**") and text.strip().endswith("**"))
        return RtlPara(clean, style, bold=bold, bullet=bullet)
    kw = {"bulletText": bullet} if bullet else {}
    try:
        return Paragraph(inline(text) if markdown else safe_markup(text), style, **kw)
    except Exception:  # noqa: BLE001  - malformed inline markup -> plain text
        return Paragraph(safe_markup(text), style, **kw)
