"""One searchable text file per book from the LLM OCR, with no model.

Digits the model spaced out inside math ("3. 7 0 0 2 7") are re-joined, money signs are kept, HTML table tags are
dropped, and every page starts with a marker giving the source page and the printed page:

    ==== Tuckman 4e | PDF page 96 | printed page 80 ====

The printed page is the page_number block as read. Where it is missing, or is a number far from
(source page - offset), as on chapter-opening pages where the block holds the chapter number, the marker
shows an estimate with a leading '~'.

  python3 make_search.py --ocr "Tuckman 4e OCR" --name "Tuckman 4e" --where PDF --offset 16
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ocr_pages import blocks, page_files, plain, raw_path, read, write  # noqa: E402


def printed_page(raw, n, offset):
    given = next((b.body.strip() for b in blocks(raw) if b.kind == "page_number"), "")
    if offset is None:
        return given or "?"
    if given.isdigit() and abs(int(given) - (n - offset)) > 3:
        given = ""                       # a chapter number, not a page number
    return given or f"~{n - offset}"


def build(ocr_dir, name, where, offset):
    parts = []
    for n in page_files(ocr_dir):
        raw = read(raw_path(ocr_dir, n))
        parts.append(f"==== {name} | {where} page {n} | printed page {printed_page(raw, n, offset)} ====\n"
                     f"{plain(raw).strip()}\n")
    path = os.path.join(ocr_dir, "search.txt")
    write(path, "\n".join(parts))
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ocr", required=True, help="LLM OCR folder (holds raw/)")
    ap.add_argument("--name", required=True, help="book name in the markers, e.g. 'Tuckman 4e'")
    ap.add_argument("--where", choices=["PDF", "DjVu"], required=True, help="kind of source file")
    ap.add_argument("--offset", type=int, help="source page minus printed page")
    args = ap.parse_args(argv)
    print(build(args.ocr, args.name, args.where, args.offset))


if __name__ == "__main__":
    main()
