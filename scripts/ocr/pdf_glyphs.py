"""The exact characters a born-digital PDF prints inside the box of an OCR block, in reading order.

Needs PyMuPDF (`pip install pymupdf`). Everything after glyph extraction is plain Python, so the ordering and
comparison code can be tested with made-up glyphs.
"""
from typing import NamedTuple

from latex_atoms import norm, pdf_symbols

MARGIN = 6          # box margin, 0-999 units
GAP = 0.2           # a gap wider than this fraction of the font size ends a number (numerators side by side)
# fonts of big operators, brackets and wide accents: drawn shapes, not characters worth comparing
SKIP_FONTS = ("Extension", "cmex", "Cmex", "LMMathExtension")


class Glyph(NamedTuple):
    c: str
    x: float            # centre
    y: float            # centre, grows downwards
    size: float
    base: float = 0.0   # baseline, grows downwards
    x0: float = 0.0     # left and right edge of the character's box
    x1: float = 0.0


def open_pdf(path):
    try:
        import fitz
    except ImportError as e:
        raise SystemExit("PyMuPDF is needed for this step: pip install pymupdf") from e
    return fitz.open(path)


def page_glyphs(page):
    """Every printed character of a PDF page: (char, centre x, centre y, font size, baseline), in page points."""
    out = []
    for bl in page.get_text("rawdict")["blocks"]:
        for line in bl.get("lines", []):
            for sp in line["spans"]:
                if any(k.lower() in sp["font"].lower() for k in SKIP_FONTS):
                    continue
                for ch in sp["chars"]:
                    x0, y0, x1, y1 = ch["bbox"]
                    if ch["c"].strip():
                        out.append(Glyph(ch["c"], (x0 + x1) / 2, (y0 + y1) / 2, sp["size"], ch["origin"][1], x0, x1))
    return out


def in_box(glyphs, box, width, height, margin=MARGIN):
    x0, y0 = (box[0] - margin) / 1000 * width, (box[1] - margin) / 1000 * height
    x1, y1 = (box[2] + margin) / 1000 * width, (box[3] + margin) / 1000 * height
    return [g for g in glyphs if x0 <= g.x <= x1 and y0 <= g.y <= y1]


def rows(glyphs):
    """Glyphs grouped by printed line, each line left to right. Sub- and superscripts join the line they sit
    next to; at the same x the subscript comes first (the OCR writes _{..}^{..})."""
    if not glyphs:
        return []
    big = max(g.size for g in glyphs)
    main = sorted((g for g in glyphs if g.size >= 0.8 * big), key=lambda g: g.y)
    clusters = []
    for g in main:
        if clusters and g.y - sum(x.y for x in clusters[-1]) / len(clusters[-1]) < 0.55 * big:
            clusters[-1].append(g)
        else:
            clusters.append([g])
    centres = [sum(x.y for x in c) / len(c) for c in clusters]
    for g in glyphs:
        if g.size < 0.8 * big:
            k = min(range(len(clusters)), key=lambda i: abs(g.y - centres[i]))
            clusters[k].append(g)
    out = []
    for c in clusters:
        c.sort(key=lambda g: g.x)
        for i in range(len(c) - 1):
            a, b = c[i], c[i + 1]
            if a.size < 0.8 * big and b.size < 0.8 * big and abs(a.x - b.x) < 0.4 * max(a.size, b.size) and a.y < b.y:
                c[i], c[i + 1] = b, a
        out.append(c)
    return out


def stream(glyphs, tags=()):
    """The comparison stream of an equation: characters line by line, with the printed equation number
    '(tag)' of each tag removed. Returns (symbols, ok); symbols holds ' ' wherever an uncompared character,
    a change of size or baseline (scripts, fraction lines), a wide gap (numerators side by side), or the end of a line interrupts (see latex_atoms.pdf_symbols);
    ok is False when a tag was expected but not found."""
    out, removed = [], set()
    big = max((g.size for g in glyphs), default=0)
    for line in rows(glyphs):
        line = list(line)
        for t, tag in enumerate(tags):
            want = [norm(c) for c in "(" + "".join(tag.split()) + ")"]
            for i in range(len(line) - len(want) + 1):
                if [norm(g.c) for g in line[i:i + len(want)]] == want:
                    del line[i:i + len(want)]
                    removed.add(t)
                    break
        text, last = [], None
        for g in line:
            if last is not None and ((g.size < 0.8 * big) != (last.size < 0.8 * big)
                                     or abs(g.base - last.base) > 0.15 * big
                                     or g.x0 - last.x1 > GAP * big):
                text.append(" ")
            last = g
            text.append(g.c)
        out.extend(pdf_symbols("".join(text)) + [" "])
    return out, len(removed) == len(tags)

