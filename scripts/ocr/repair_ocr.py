"""Repair the LLM OCR of a book with no model, from an exact or independent source, and write a corrected copy.

  pdf   Born-digital PDF (Tuckman): every display equation is compared with the characters the PDF prints inside
        its box. Where the two differ in a few unambiguous places (a letter read as another, a minus read for a
        decimal point, a dollar sign read as 5, an added leading zero, a lost dollar sign) the LaTeX is edited
        until its characters equal the PDF's. Anything else is listed in unrepaired.json, untouched.
  djvu  Scanned book (Hull, Shreve): the classic OCR layer of the DjVu is the only witness. It is far too noisy
        to correct math, but it keeps dollar signs the LLM OCR dropped: where it reads '$<number>' and that
        number occurs in the LaTeX, the dollar sign is restored.

The original OCR folder is never modified. Output: <out>/raw, <out>/pages_md, <out>/search.txt,
<out>/repairs.txt (one line per repair), <out>/repairs.json and <out>/unrepaired.json (LaTeX and PDF characters
of copyrighted books: keep them local, never commit).

  python3 repair_ocr.py pdf  --ocr "Tuckman 4e OCR" --pdf book.pdf  --out "Tuckman 4e OCR repaired" --name "Tuckman 4e" --offset 16
  python3 repair_ocr.py djvu --ocr "Hull 8e OCR"    --djvu book.djvu --out "Hull 8e OCR repaired"    --name "Hull 8e"    --offset 23
"""
import argparse
import collections
import difflib
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import make_search  # noqa: E402
from latex_atoms import (apply_edits, atoms, dollar_edits, number_edits, numbers_equal, pdf_symbols,  # noqa: E402
                         plan_edits)
from ocr_pages import blocks, md_path, page_files, raw_path, read, write  # noqa: E402

MAX_DOLLARS = 6          # more restored signs in one equation: leave it to a human


def tags_of(body):
    return re.findall(r"\\tag\s*\{([^}]*)\}", body)


# ---------------------------------------------------------------- PDF
def repair_pdf_page(doc, n, raw):
    from pdf_glyphs import in_box, page_glyphs, stream
    page = doc[n - 1]
    width, height = page.rect.width, page.rect.height
    glyphs = page_glyphs(page)
    found = []
    for blk in blocks(raw):
        if blk.kind != "equation" or not blk.body:
            continue
        tags = tags_of(blk.body)
        syms, tags_ok = stream(in_box(glyphs, blk.box, width, height), tags)
        pdf = [c for c in syms if c != " "]
        a = atoms(blk.body)
        if collections.Counter(x.ch for x in a) == collections.Counter(pdf) and numbers_equal(blk.body, a, syms):
            continue                     # same characters and numbers (the order can differ: fractions)
        rec = {"page": n, "box": list(blk.box), "tag": ", ".join(t.strip() for t in tags), "latex": blk.body,
               "pdf_characters": "".join(pdf), "start": blk.start, "end": blk.end}
        if not tags_ok:
            rec.update(status="unrepaired", reason="equation number not found inside the box (box misplaced?)")
            found.append(rec)
            continue
        new = blk.body
        for _ in range(3):                   # dollar signs first, then digit order, each on the text so far
            edits = number_edits(new, atoms(new), syms)
            if not edits:
                break
            new = apply_edits(new, edits)
        a2 = atoms(new)
        reason = None
        if collections.Counter(x.ch for x in a2) != collections.Counter(pdf):
            more, reason = plan_edits(a2, pdf)
            if more is not None:
                new = apply_edits(new, more)
        a3 = atoms(new)
        ok = collections.Counter(x.ch for x in a3) == collections.Counter(pdf) and numbers_equal(new, a3, syms)
        if ok:
            rec.update(status="repaired", new=new, change=describe_change(blk.body, new))
        else:
            rec.update(status="unrepaired", reason=reason or "characters or numbers still differ from the PDF")
        found.append(rec)
    return found


def describe_change(old, new):
    """Short 'old→new' pieces of what changed between two LaTeX strings."""
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    return ", ".join(f"{old[i1:i2].strip() or '∅'}→{new[j1:j2].strip() or '∅'}"
                     for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal")


# ---------------------------------------------------------------- DjVu (classic OCR witness)
def djvu_page(djvu, n):
    out = subprocess.run(["djvused", djvu, "-e", f"select {n}; print-txt"], capture_output=True, text=True,
                         errors="replace").stdout
    m = re.search(r"\(page (\d+) (\d+) (\d+) (\d+)", out)
    if not m:
        return None, []
    words = [(int(a), int(b), int(c), int(d), s) for a, b, c, d, s in
             re.findall(r'\(word (\d+) (\d+) (\d+) (\d+) "((?:[^"\\]|\\.)*)"\)', out)]
    return (int(m.group(3)), int(m.group(4))), words


def classic_text(size, words, box, margin=6):
    """Classic OCR words whose centre lies in the box (0-999 units, y from the top; DjVu y grows upwards)."""
    W, H = size
    x0, x1 = (box[0] - margin) / 1000 * W, (box[2] + margin) / 1000 * W
    t0, t1 = (box[1] - margin) / 1000 * H, (box[3] + margin) / 1000 * H
    inside = [(xa, s) for xa, ya, xb, yb, s in words
              if x0 <= (xa + xb) / 2 <= x1 and t0 <= H - (ya + yb) / 2 <= t1]
    return " ".join(s for _, s in inside)


def classic_amounts(text):
    """Classic OCR text as the comparison stream, keeping only '$' that open an amount: '$ 25' is joined, and a '$'
    behind a letter or digit ('$E$2', a spreadsheet cell) is not money."""
    text = re.sub(r"(?<=[A-Za-z0-9])\$", " ", text)
    return pdf_symbols(re.sub(r"\$\s+(?=\d)", "$", text))


def repair_djvu_page(djvu, n, raw):
    size, words = djvu_page(djvu, n)
    if not size:
        return []
    found = []
    for blk in blocks(raw):
        if blk.kind != "equation" or not blk.body:
            continue
        text = classic_text(size, words, blk.box)
        if "$" not in text:
            continue
        a = atoms(blk.body)
        edits = dollar_edits(blk.body, a, classic_amounts(text), misread=False)
        if 0 < len(edits) <= MAX_DOLLARS:
            new = apply_edits(blk.body, edits)
            found.append({"page": n, "box": list(blk.box), "tag": ", ".join(t.strip() for t in tags_of(blk.body)),
                          "latex": blk.body, "classic_ocr": text, "start": blk.start, "end": blk.end,
                          "status": "repaired", "new": new, "change": describe_change(blk.body, new)})
    return found


# ---------------------------------------------------------------- writing the corrected copy
def splice(text, repairs):
    for r in sorted(repairs, key=lambda r: r["start"], reverse=True):
        assert text[r["start"]:r["end"]] == r["latex"], "page changed while repairing"
        text = text[:r["start"]] + r["new"] + text[r["end"]:]
    return text


def splice_md(md, repairs):
    """The Markdown page holds each equation verbatim: replace the first copy not yet replaced, in page order."""
    done = 0
    for r in sorted(repairs, key=lambda r: r["start"]):
        i = md.find(r["latex"])
        if i < 0:
            r["markdown"] = "equation not found in the Markdown page: not updated there"
            continue
        md = md[:i] + r["new"] + md[i + len(r["latex"]):]
        done += 1
    return md


def run(mode, ocr, source, out, name, offset, pages=None):
    doc = None
    if mode == "pdf":
        from pdf_glyphs import open_pdf
        doc = open_pdf(source)
    todo = [n for n in page_files(ocr) if pages is None or n in pages]
    found_on = {}
    for n in todo:
        raw = read(raw_path(ocr, n))
        found_on[n] = repair_pdf_page(doc, n, raw) if mode == "pdf" else repair_djvu_page(source, n, raw)
    all_found = [r for n in todo for r in found_on[n]]
    repaired = [r for r in all_found if r["status"] == "repaired"]
    unrepaired = [r for r in all_found if r["status"] != "repaired"]
    left = f", {len(unrepaired)} differ from the PDF and are left as they are" if mode == "pdf" else ""
    if not repaired:
        print(f"{name}: {len(todo)} pages read, nothing to repair{left}; no copy written")
        return [], unrepaired
    written = 0
    for n in todo:
        fixed = [r for r in found_on[n] if r["status"] == "repaired"]
        if fixed:
            raw = read(raw_path(ocr, n))
            write(raw_path(out, n), splice(raw, fixed))
            md_file = md_path(ocr, n)
            if os.path.exists(md_file):
                write(md_path(out, n), splice_md(read(md_file), fixed))
            written += 1
        else:
            for src, dst in ((raw_path(ocr, n), raw_path(out, n)), (md_path(ocr, n), md_path(out, n))):
                if os.path.exists(src):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copyfile(src, dst)
    for r in all_found:
        r.pop("start"), r.pop("end")
    write(os.path.join(out, "repairs.json"), json.dumps(repaired, ensure_ascii=False, indent=1))
    write(os.path.join(out, "unrepaired.json"), json.dumps(unrepaired, ensure_ascii=False, indent=1))
    write(os.path.join(out, "repairs.txt"), "".join(
        f"page {r['page']:>4} | {r['tag'] or '-':<10} | {r['change']}\n" for r in repaired))
    make_search.build(out, name, "PDF" if mode == "pdf" else "DjVu", offset)
    print(f"{name}: {len(todo)} pages read, {len(repaired)} equations repaired on {written} pages{left}\n  -> {out}")
    return repaired, unrepaired


def page_set(spec):
    if not spec:
        return None
    out = set()
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out.update(range(int(a), int(b or a) + 1))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["pdf", "djvu"])
    ap.add_argument("--ocr", required=True, help="LLM OCR folder (holds raw/ and pages_md/)")
    ap.add_argument("--pdf", help="born-digital PDF (mode pdf)")
    ap.add_argument("--djvu", help="DjVu file (mode djvu; needs djvused)")
    ap.add_argument("--out", required=True, help="folder to write; must not be the OCR folder")
    ap.add_argument("--name", required=True, help="book name for the search.txt markers, e.g. 'Tuckman 4e'")
    ap.add_argument("--offset", type=int, help="source page minus printed page (search.txt markers)")
    ap.add_argument("--pages", help="only these source pages, e.g. 1-50,120 (testing)")
    args = ap.parse_args(argv)
    source = args.pdf if args.mode == "pdf" else args.djvu
    if not source:
        ap.error(f"mode {args.mode} needs --{args.mode}")
    if os.path.abspath(args.out) == os.path.abspath(args.ocr):
        ap.error("--out must be a different folder from --ocr")
    run(args.mode, args.ocr, source, args.out, args.name, args.offset, page_set(args.pages))


if __name__ == "__main__":
    main()
