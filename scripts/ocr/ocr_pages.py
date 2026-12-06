"""Read the LLM OCR page files and the small text helpers the OCR scripts share.

An LLM OCR folder holds raw/page_N.txt (the model output, one file per source page) and pages_md/page_N.md.
A raw page is a list of blocks:  <BLOCK>kind[x0,y0,x1,y1]<FORK>content   (boxes on a 0-999 scale, from the top left).
"""
import os
import re
import unicodedata
from typing import NamedTuple

BLOCK = re.compile(r"<BLOCK>([a-z_]+)(?:<LEVEL\d>)?\[(\d+),\s*(\d+),\s*(\d+),\s*(\d+)\]<FORK>(.*?)(?=<BLOCK>|<PAGE>|\Z)",
                   re.S)


class Block(NamedTuple):
    kind: str
    box: tuple          # (x0, y0, x1, y1), 0-999
    body: str           # content, stripped
    start: int          # offset of the stripped content in the page text
    end: int


def blocks(raw):
    out = []
    for m in BLOCK.finditer(raw):
        group = m.group(6)
        body = group.strip()
        start = m.start(6) + (len(group) - len(group.lstrip()))
        out.append(Block(m.group(1), tuple(int(m.group(i)) for i in range(2, 6)), body, start, start + len(body)))
    return out


def page_files(ocr_dir):
    """Source page numbers found in <ocr_dir>/raw, sorted."""
    names = os.listdir(os.path.join(ocr_dir, "raw"))
    return sorted(int(m.group(1)) for n in names if (m := re.fullmatch(r"page_(\d+)\.txt", n)))


def read(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def raw_path(ocr_dir, n):
    return os.path.join(ocr_dir, "raw", f"page_{n}.txt")


def md_path(ocr_dir, n):
    return os.path.join(ocr_dir, "pages_md", f"page_{n}.md")


# ---------------------------------------------------------------- plain text for searching
def squeeze(s):
    """Re-join digits the model spaced out inside math: '3. 7 0 0 2 7' -> '3.70027'."""
    s = re.sub(r"\{\s*,\s*\}", ",", s)                       # LaTeX thousands separator 1{,}000
    s = re.sub(r"(?<=\d)\s*,\s*(?=\d\s*\d\s*\d(?!\s*\d))", ",", s)
    s = re.sub(r"(?<=\d)\s+(?=[\d.])", "", s)
    return re.sub(r"(?<=\d\.)\s+(?=\d)", "", s)


def is_money(s, a, b, content):
    """The model writes money as a bare '$' glued to a digit ('$25', '$1,000') and opens math as '$ ' or '$x'.
    So a '$' glued to a digit is money when the next '$' also starts an amount ('$10 million (= 10% of $1 billion'),
    or when the span up to it has no math markup; a lone number closed at once ('$25$', '$60\\%$') stays math."""
    if a + 1 >= len(s) or not s[a + 1].isdigit():
        return False
    if b < 0 or re.match(r"\s?\d", s[b + 1:b + 3]):
        return True
    if re.fullmatch(r"[\d.,\s]+(\\%)?", content):
        return False
    return not re.search(r"\\[A-Za-z]|[\^_=<>{}]", content)


def protect_money(body):
    """Replace money dollars in prose by \\x01 so that '$..$' math matching skips them."""
    out, i = [], 0
    while True:
        a = body.find("$", i)
        while a > 0 and body[a - 1] == "\\":
            a = body.find("$", a + 1)
        if a < 0:
            return "".join(out) + body[i:]
        if body[a + 1:a + 2] == "$":                 # display math: copy through to its end
            e = body.find("$$", a + 2)
            e = len(body) if e < 0 else e + 2
            out.append(body[i:e])
            i = e
            continue
        b = body.find("$", a + 1)
        while b > 0 and body[b - 1] == "\\":
            b = body.find("$", b + 1)
        if is_money(body, a, b, body[a + 1:b] if b >= 0 else ""):
            out.append(body[i:a] + "\x01")
            i = a + 1
        else:
            e = len(body) if b < 0 else b + 1
            out.append(body[i:e])
            i = e


def plain(raw):
    """One OCR page as searchable text: digits spaced out inside math are re-joined, money '$' kept."""
    out = []
    for blk in blocks(raw):
        body = protect_money(blk.body)
        body = re.sub(r"\$\$(.*?)\$\$", lambda m: " " + squeeze(m.group(1)) + " ", body, flags=re.S)
        body = re.sub(r"(?<![\\$])\$(?!\$)([^$\n]{0,200}?)\$", lambda m: " " + squeeze(m.group(1)) + " ", body)
        body = re.sub(r"<[^>]{1,60}>", " ", body)
        body = body.replace("\\$", "$").replace("\x01", "$")
        out.append(body)
    return unicodedata.normalize("NFKC", "\n".join(out))
