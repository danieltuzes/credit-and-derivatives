# OCR repair tools

Tools for the LLM OCR of the reference books (see
[`reference-library/README.md`](../../reference-library/README.md)). They work
on the raw model output (`raw/page_N.txt`, `pages_md/page_N.md`) that you
already have; the OCR itself is not in this repository.

No model is called and nothing is sent anywhere. Every edit is checked against
a source that is exact or independent of the LLM OCR, or it is not made.

## What they do

| Script           | Does                                                                                                                                    |
| ---------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| `repair_ocr.py`  | Writes a corrected copy of an OCR folder (`pdf` mode: Tuckman; `djvu` mode: Hull, Shreve).                                              |
| `make_search.py` | Writes `search.txt`: one searchable text file per book, one marker per page (`==== Tuckman 4e \| PDF page 96 \| printed page 80 ====`). |

`repair_ocr.py` runs `make_search.py` for the copy it writes.

### `pdf` mode (born-digital PDF)

For every display equation, the characters the PDF prints inside the block box
are compared with the characters of the LaTeX: letters, digits, `-`, `+`, `$`,
decimal points, thousands commas. The order is not compared (fractions read in
another order). Where the two differ in a few unambiguous places, the LaTeX is
edited until its characters and its whole numbers equal the PDF's:

- a letter read as another letter (`b` for `h`), a Latin letter for a Greek one;
- a minus read for a decimal point, an extra minus;
- a lost dollar sign, or a dollar sign read as `5` or `0`;
- a leading zero the page does not print, digits of a number in the wrong order.

Anything else is left as it is and listed in `unrepaired.json`.

### `djvu` mode (scanned book)

The classic OCR layer of a DjVu file is too noisy to correct mathematics. It is
used for one thing: a dollar sign the LLM OCR dropped. Where the classic OCR
reads `$<number>` inside the equation box and that number occurs once, without
a dollar sign, in the LaTeX, the sign is restored. Spreadsheet cell references
(`$E$2`) are not amounts and are skipped.

## Use

Needs Python 3.8 or newer. `pdf` mode also needs
[PyMuPDF](https://pymupdf.readthedocs.io) (`pip install pymupdf`, AGPL-licensed,
imported only in this mode, not a dependency of the course); `djvu` mode needs
`djvused` (DjVuLibre).

```sh
cd reference-library
python3 ../scripts/ocr/repair_ocr.py pdf  --ocr "Tuckman 4e OCR" --pdf book.pdf   --out "Tuckman 4e OCR repaired" --name "Tuckman 4e" --offset 16
python3 ../scripts/ocr/repair_ocr.py djvu --ocr "Hull 8e OCR"    --djvu book.djvu --out "Hull 8e OCR repaired"    --name "Hull 8e"    --offset 23
python3 ../scripts/ocr/make_search.py --ocr "Tuckman 4e OCR" --name "Tuckman 4e" --where PDF --offset 16
```

`--offset` is the source page minus the printed page. `--pages 1-50,120` limits
a run, for testing. Hull takes about a minute, Tuckman a few seconds. Run it
under a memory cap on a shared machine
(`systemd-run --user --scope -p MemoryMax=6G -- python3 …`).

The original folder is never modified, and the output folder must be another
one. When nothing needs repair (Shreve), no copy is written.

Output folder:

| File                | Holds                                                                                                                                     |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `raw/`, `pages_md/` | The corrected copy; pages without a repair are copied unchanged.                                                                          |
| `search.txt`        | Searchable text of the corrected copy.                                                                                                    |
| `repairs.txt`       | One line per repaired equation: page, equation number, `old→new` pieces.                                                                  |
| `repairs.json`      | The same with the LaTeX before and after, and the box.                                                                                    |
| `unrepaired.json`   | Equations that differ from the source but could not be repaired safely, with the reason and the characters the source shows (`pdf` mode). |

The folder holds text of copyrighted books. Keep it local; the `reference-library`
folder is git-ignored except its README.

## Results

Measured on 2026-12-06 with the LLM OCR described in the reference-library README.

| Book       | Source       | Pages | Equations repaired | Pages changed | Left, listed in `unrepaired.json` |
| ---------- | ------------ | ----: | -----------------: | ------------: | --------------------------------: |
| Tuckman 4e | PDF text     |   559 |                 50 |            26 |                                30 |
| Hull 8e    | DjVu classic |   870 |                 61 |            33 |                                 – |
| Shreve II  | DjVu classic |   570 |                  0 |             0 |                                 – |

Checks:

- Tuckman: the 27 repaired equations that are in the 65-equation model test set
  have the same characters as what Sonnet corrected from the PDF glyphs. Image-reading models kept
  the OCR's `b` for the half-life `h` in 6 of them.
- Hull: 10 randomly chosen repaired equations were compared with the page
  image; all 10 are right. There is no answer key for Hull, so this is a spot
  check, not an error rate.
- The tool's own tests (below) use made-up equations and a fake PDF page.

## Limits

- A repair is only as good as the source. The PDF shows which characters are
  printed, not which are superscripts or subscripts, and most punctuation and
  operators are not compared; those errors stay.
- Equations whose order differs, clipped boxes and large operators (drawn
  shapes, not characters) are not repaired. Read `unrepaired.json`: those
  entries are the ones for a later pass by a model or a person.
- Only display equations are looked at. Prose, tables and figures are untouched.
- Hull and Shreve: no repair of anything but dollar signs.
- A repaired copy is a first-level draft correction, not a reviewed text. Check
  a formula against the source before relying on it.

## Tests

```sh
python3 -m unittest discover -s scripts/ocr -v
```

Standard library only; no PDF or book text is used.

## Files

| File                 | Role                                                                     |
| -------------------- | ------------------------------------------------------------------------ |
| `ocr_pages.py`       | Reads the page files and blocks; plain text for searching.               |
| `latex_atoms.py`     | LaTeX → comparable characters; edit planning; number and dollar repairs. |
| `pdf_glyphs.py`      | The characters a PDF prints inside a box, in reading order (PyMuPDF).    |
| `repair_ocr.py`      | Command line; writes the corrected copy and the reports.                 |
| `make_search.py`     | `search.txt` writer.                                                     |
| `test_ocr_repair.py` | Unit tests.                                                              |
