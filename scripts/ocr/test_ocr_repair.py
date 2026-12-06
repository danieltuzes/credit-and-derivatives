"""Tests for the OCR repair tools. Synthetic data only: made-up equations and a fake PDF page, no book text.

  python3 -m unittest discover -s scripts/ocr -v

PyMuPDF is not needed: the PDF page is replaced by a small object with the same two members the tool uses.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import latex_atoms as L  # noqa: E402
import make_search  # noqa: E402
import ocr_pages  # noqa: E402
import pdf_glyphs as G  # noqa: E402
import repair_ocr as R  # noqa: E402


def eq(body, box=(100, 100, 900, 200)):
    """A raw OCR page with one display equation block."""
    return f"<PAGE><BLOCK>equation[{box[0]},{box[1]},{box[2]},{box[3]}]<FORK>$$\n{body}\n$$"


def fake_page(rows, size=10.0, width=1000, height=1000):
    """A page whose rawdict holds the given rows [(text, x, baseline_y)]; every character is 5 wide."""
    spans = []
    for text, x, base in rows:
        chars = []
        for i, c in enumerate(text):
            if c == " ":
                continue
            x0 = x + 5 * i
            chars.append({"c": c, "bbox": (x0, base - size, x0 + 5, base), "origin": (x0, base)})
        spans.append({"lines": [{"spans": [{"font": "CMR10", "size": size, "chars": chars}]}]})
    return SimpleNamespace(rect=SimpleNamespace(width=width, height=height),
                           get_text=lambda kind: {"blocks": spans})


class OcrPages(unittest.TestCase):
    def test_blocks_and_offsets(self):
        raw = "<PAGE><BLOCK>text[1,2,3,4]<FORK>Hello\n<BLOCK>title<LEVEL1>[5,6,7,8]<FORK>Head <BLOCK>equation[9,9,99,99]<FORK> $$x$$ "
        b = ocr_pages.blocks(raw)
        self.assertEqual([x.kind for x in b], ["text", "title", "equation"])
        self.assertEqual(b[2].box, (9, 9, 99, 99))
        self.assertEqual(raw[b[2].start:b[2].end], "$$x$$")

    def test_squeeze_and_plain_keep_money(self):
        self.assertEqual(ocr_pages.squeeze("3. 7 0 0 2"), "3.7002")
        raw = "<BLOCK>text[0,0,9,9]<FORK>It costs $25 and $1,000 today, and $x$ is a symbol."
        self.assertIn("$25 and $1,000", ocr_pages.plain(raw))


class Atoms(unittest.TestCase):
    def chars(self, body):
        return "".join(a.ch for a in L.atoms(body))

    def test_layout_commands_give_no_atoms_and_tag_is_skipped(self):
        self.assertEqual(self.chars(r"\frac {a}{b} = 1 0 \tag {7.1}"), "ab10")

    def test_greek_functions_money_and_numeric_punctuation(self):
        self.assertEqual(self.chars(r"\nu \ln (x) \$ 1, 0 0 0. 5"), "νlnx$1,000.5")
        self.assertEqual(self.chars(r"x, y. z"), "xyz")          # '.' needs a digit after it, ',' digits on both sides

    def test_minus_signs_are_one_character(self):
        self.assertEqual(self.chars("a − b – c"), "a-b-c")

    def test_pdf_symbols_break_on_uncompared_characters(self):
        self.assertEqual("".join(L.pdf_symbols("1(2)")), "1 2 ")
        self.assertEqual("".join(L.pdf_symbols("1,000.5")), "1,000.5")


class PlanEdits(unittest.TestCase):
    def plan(self, body, pdf_text):
        a = L.atoms(body)
        edits, reason = L.plan_edits(a, L.pdf_chars(pdf_text))
        return (L.apply_edits(body, edits) if edits is not None else None), reason

    def test_letter_substitution(self):
        new, _ = self.plan(r"b = \ln (2) / k", "h=ln(2)/k")
        self.assertEqual(new, r"h = \ln (2) / k")

    def test_latin_letter_becomes_greek_command(self):
        new, _ = self.plan("v = 1", "ν=1")
        self.assertEqual(new, r"\nu = 1")

    def test_minus_for_decimal_point_and_extra_minus(self):
        new, _ = self.plan("x = 3 - 5 + 1", "x=3.5+1")
        self.assertEqual(new, "x = 3 . 5 + 1")
        new, _ = self.plan("x + - y", "x+y")
        self.assertEqual(new, "x +  y")

    def test_dollar_sign_before_a_number_only(self):
        new, _ = self.plan("c = 5 0", "c=$50")
        self.assertEqual(new, r"c = \$5 0")
        _, why = self.plan("c = 5 0", "c=$x50")
        self.assertIsNotNone(why)

    def test_refuses_what_is_not_a_plain_substitution(self):
        _, why = self.plan("x = 1 2 3 4", "x=9")
        self.assertIsNotNone(why)
        _, why = self.plan(r"\ln x", "lox")
        self.assertIn("function name", why)

    def test_refuses_reordered_streams(self):
        _, why = self.plan("a b c d e f", "f e d c b z")
        self.assertIsNotNone(why)


class Numbers(unittest.TestCase):
    def edits(self, body, pdf_text):
        a = L.atoms(body)
        return L.apply_edits(body, L.number_edits(body, a, L.pdf_symbols(pdf_text)))

    def test_dollar_restored_wherever_the_amount_sits(self):
        body = r"2 \times 1 0 - 7 = 1 3"
        self.assertEqual(self.edits(body, "2*$10-7=$13"), r"2 \times \$1 0 - 7 = \$1 3")

    def chars(self, body):
        return "".join(a.ch for a in L.atoms(body))

    def test_dollar_read_as_five_or_zero(self):
        self.assertEqual(self.chars(self.edits("x = 5 2 5 0", "x=$250")), "x$250")

    def test_leading_zero_removed(self):
        self.assertEqual(self.chars(self.edits("r = 0. 0 3", "r=.03")), "r.03")

    def test_digits_in_the_wrong_order(self):
        self.assertEqual(self.chars(self.edits("p = 0. 3", "p=.03")), "p.03")

    def test_nothing_changed_when_two_copies_could_be_meant(self):
        body = "1 0 + 1 0 = 2 0"                                  # two bare 10, one '$10' wanted
        self.assertEqual(self.edits(body, "$10+10=20"), body)

    def test_numbers_equal_notices_digit_order(self):
        a = L.atoms("p = 0. 3")
        self.assertFalse(L.numbers_equal("p = 0. 3", a, L.pdf_symbols("p=.03")))
        self.assertTrue(L.numbers_equal("p = 0. 3", a, L.pdf_symbols("p=0.3")))


class PdfStream(unittest.TestCase):
    def glyphs(self, *specs):
        return [G.Glyph(c, x + 2.5, base - 5, size, base, x, x + 5) for c, x, base, size in specs]

    def test_adjacent_digits_stay_one_number_but_a_gap_breaks_it(self):
        close = self.glyphs(("1", 0, 100, 10), ("2", 5, 100, 10))
        apart = self.glyphs(("1", 0, 100, 10), ("2", 8, 100, 10))
        self.assertEqual("".join(G.stream(close)[0]).strip(), "12")
        self.assertEqual("".join(G.stream(apart)[0]).split(), ["1", "2"])

    def test_baseline_and_size_changes_break_numbers(self):
        up = self.glyphs(("1", 0, 100, 10), ("2", 5, 96, 7))      # exponent
        self.assertEqual("".join(G.stream(up)[0]).split(), ["1", "2"])

    def test_equation_number_removed_and_missing_number_reported(self):
        row = [(c, 5 * i, 100, 10) for i, c in enumerate("x=1(2.1)")]
        syms, ok = G.stream(self.glyphs(*row), ["2.1"])
        self.assertTrue(ok)
        self.assertEqual("".join(syms).split(), ["x", "1"])
        _, ok = G.stream(self.glyphs(*row), ["9.9"])
        self.assertFalse(ok)


class RepairPdfPage(unittest.TestCase):
    def repair(self, body, rows):
        return R.repair_pdf_page(_Doc(fake_page(rows)), 1, eq(body))

    def test_letter_dollar_and_digit_repairs(self):
        found = self.repair(r"b = 5 0 \tag {1.1}", [("h=$50 (1.1)", 120, 150)])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["status"], "repaired")
        self.assertEqual(found[0]["new"].split("\n")[1], r"h = \$5 0 \tag {1.1}")

    def test_equal_characters_in_another_order_are_left_alone(self):
        rows = [("a", 130, 120), ("= c (2.2)", 100, 150), ("b", 130, 180)]
        self.assertEqual(self.repair(r"\frac {a}{b} = c \tag {2.2}", rows), [])

    def test_untouched_when_the_difference_is_not_a_plain_substitution(self):
        found = self.repair(r"x = 1 2 \tag {3.3}", [("x=9 8 7 (3.3)", 120, 150)])
        self.assertEqual([f["status"] for f in found], ["unrepaired"])

    def test_missing_equation_number_means_no_edit(self):
        found = self.repair(r"x = 1 \tag {4.4}", [("y=1", 120, 150)])
        self.assertEqual([f["status"] for f in found], ["unrepaired"])
        self.assertIn("equation number", found[0]["reason"])


class _Doc:
    def __init__(self, page):
        self.page = page

    def __getitem__(self, i):
        return self.page


class Djvu(unittest.TestCase):
    def test_classic_amounts_ignore_cell_references(self):
        text = "total $ 25 and =$E$2*3"
        body = r"= E 2 \times 3 + 2 5"
        a = L.atoms(body)
        edits = L.dollar_edits(body, a, R.classic_amounts(text), misread=False)
        self.assertEqual(L.apply_edits(body, edits), r"= E 2 \times 3 + \$2 5")

    def test_dollar_not_restored_when_two_copies_are_possible(self):
        body = "2 5 + 2 5"
        a = L.atoms(body)
        self.assertEqual(L.dollar_edits(body, a, R.classic_amounts("$25"), misread=False), [])

    def test_repair_djvu_page_uses_the_words_inside_the_box(self):
        words = [(200, 800, 300, 820, "$7"), (320, 800, 400, 820, "+"), (900, 100, 950, 120, "$99")]
        orig = R.djvu_page
        R.djvu_page = lambda djvu, n: ((1000, 1000), words)
        try:
            raw = eq("y = 7 + 3", box=(150, 150, 450, 250))
            found = R.repair_djvu_page("x.djvu", 1, raw)
        finally:
            R.djvu_page = orig
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["new"].split("\n")[1], r"y = \$7 + 3")


class Writing(unittest.TestCase):
    def test_splice_and_markdown(self):
        raw = eq("a = 1")
        blk = ocr_pages.blocks(raw)[0]
        rep = [{"start": blk.start, "end": blk.end, "latex": blk.body, "new": "$$\na = \\$1\n$$"}]
        self.assertIn("\\$1", R.splice(raw, rep))
        md = "text\n\n" + blk.body + "\n\nmore"
        self.assertIn("\\$1", R.splice_md(md, rep))
        rep[0]["start"] += 1
        with self.assertRaises(AssertionError):
            R.splice(raw, rep)

    def test_describe_change(self):
        self.assertEqual(R.describe_change("a b", "a h"), "b→h")
        self.assertEqual(R.describe_change("a 5", r"a \$5"), r"∅→\$")

    def test_run_writes_a_copy_and_never_touches_the_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            ocr, out = os.path.join(tmp, "ocr"), os.path.join(tmp, "out")
            raw1 = eq(r"b = 5 0 \tag {1.1}")
            raw2 = "<PAGE><BLOCK>text[1,1,9,9]<FORK>Nothing to fix"
            for n, raw in ((1, raw1), (2, raw2)):
                ocr_pages.write(ocr_pages.raw_path(ocr, n), raw)
                ocr_pages.write(ocr_pages.md_path(ocr, n), ocr_pages.plain(raw) + "\n" + (ocr_pages.blocks(raw)[0].body))
            import pdf_glyphs
            orig = pdf_glyphs.open_pdf
            pdf_glyphs.open_pdf = lambda path: _Doc(fake_page([("h=$50 (1.1)", 120, 150)]))
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    repaired, _ = R.run("pdf", ocr, "unused.pdf", out, "Test Book", 0)
            finally:
                pdf_glyphs.open_pdf = orig
            self.assertEqual(len(repaired), 1)
            self.assertEqual(ocr_pages.read(ocr_pages.raw_path(ocr, 1)), raw1)
            self.assertIn(r"h = \$5 0", ocr_pages.read(ocr_pages.raw_path(out, 1)))
            self.assertEqual(ocr_pages.read(ocr_pages.raw_path(out, 2)), raw2)
            self.assertIn(r"\$5 0", ocr_pages.read(ocr_pages.md_path(out, 1)))
            with open(os.path.join(out, "repairs.json"), encoding="utf-8") as f:
                self.assertEqual(len(json.load(f)), 1)
            self.assertIn("==== Test Book | PDF page 1", ocr_pages.read(os.path.join(out, "search.txt")))

    def test_run_writes_nothing_when_nothing_is_repaired(self):
        with tempfile.TemporaryDirectory() as tmp:
            ocr, out = os.path.join(tmp, "ocr"), os.path.join(tmp, "out")
            ocr_pages.write(ocr_pages.raw_path(ocr, 1), eq("a = 1"))
            orig = R.djvu_page
            R.djvu_page = lambda djvu, n: ((1000, 1000), [])
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    repaired, _ = R.run("djvu", ocr, "x.djvu", out, "Test", 0)
            finally:
                R.djvu_page = orig
            self.assertEqual(repaired, [])
            self.assertFalse(os.path.exists(out))


class Search(unittest.TestCase):
    def test_printed_page_uses_the_block_unless_it_is_far_off(self):
        page = lambda n: f"<BLOCK>page_number[0,0,1,1]<FORK>{n}"
        self.assertEqual(make_search.printed_page(page(40), 56, 16), "40")
        self.assertEqual(make_search.printed_page(page(5), 150, 16), "~134")     # chapter number, not a page number
        self.assertEqual(make_search.printed_page("<BLOCK>text[0,0,1,1]<FORK>x", 56, 16), "~40")
        self.assertEqual(make_search.printed_page("<BLOCK>text[0,0,1,1]<FORK>x", 56, None), "?")


if __name__ == "__main__":
    unittest.main()
