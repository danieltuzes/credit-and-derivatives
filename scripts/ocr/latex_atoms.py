"""LaTeX display equation -> stream of 'atoms' (the characters a PDF would also show), and edits on the LaTeX.

An atom is a letter, digit, minus, plus, dollar sign, decimal point or thousands comma, with the span of
the LaTeX text it came from. Commands that only lay out (\\frac, \\left, \\overline, braces, spaces) give no
atom; Greek commands and function names (\\nu, \\ln) give atoms flagged as commands. The equation number
(\\tag{...}) is skipped. Everything here is plain Python, no PDF, no model.
"""
import collections
import difflib
import re
import unicodedata
from typing import NamedTuple

GREEK = {n: c for n, c in zip(
    "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi pi rho sigma tau "
    "upsilon phi chi psi omega".split(), "αβγδεζηθικλμνξπρστυφχψω")}
GREEK.update({n.capitalize(): c.upper() for n, c in list(GREEK.items())})
GREEK.update({"varepsilon": "ε", "vartheta": "θ", "varphi": "φ", "varrho": "ρ", "varsigma": "ς", "ell": "ℓ"})
LATEX_OF = {c: "\\" + n for n, c in GREEK.items() if n not in ("ell", "varepsilon", "vartheta", "varphi", "varrho",
                                                              "varsigma")}
FUNCS = {"exp", "ln", "log", "max", "min", "sin", "cos", "tan", "lim", "det", "sup", "inf", "arg",
         "Pr", "Var", "Cov", "var", "cov", "tr", "sgn", "argmax", "argmin"}
MINUS = "-−–‒‐‑"
KEEP = set("-+$.,")


class Atom(NamedTuple):
    ch: str
    start: int
    end: int
    cmd: bool           # came from a command such as \nu or \ln


def norm(c):
    """A character as the comparison sees it: compatibility form, accents stripped, every minus a '-'."""
    out = []
    for ch in unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", c)):
        if unicodedata.combining(ch):
            continue
        out.append("-" if ch in MINUS else ch)
    return "".join(out)


def _group_end(s, k):
    """Offset after the brace group starting at s[k] == '{' (or len(s))."""
    depth = 0
    for i in range(k, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(s)


def _skip_ws(s, i):
    while i < len(s) and s[i].isspace():
        i += 1
    return i


def atoms(body):
    raw = []
    i, n = 0, len(body)
    while i < n:
        c = body[i]
        if c == "\\":
            m = re.match(r"\\([A-Za-z]+)", body[i:])
            if not m:
                if body[i + 1:i + 2] == "$":
                    raw.append(Atom("$", i, i + 2, False))
                i += 2
                continue
            name, j = m.group(1), i + m.end()
            if name == "tag":
                k = _skip_ws(body, j)
                j = _group_end(body, k) if body[k:k + 1] == "{" else j
            elif name in ("begin", "end"):
                k = _skip_ws(body, j)
                if body[k:k + 1] == "{":
                    env_end = _group_end(body, k)
                    env = body[k + 1:env_end - 1].strip()
                    j = env_end
                    if name == "begin" and env == "array":      # column spec
                        k = _skip_ws(body, j)
                        j = _group_end(body, k) if body[k:k + 1] == "{" else j
            elif name in GREEK:
                raw.append(Atom(GREEK[name], i, j, True))
            elif name in FUNCS:
                raw.extend(Atom(ch, i, j, True) for ch in name)
            i = j
            continue
        if c.isalnum():
            for ch in norm(c):
                raw.append(Atom(ch, i, i + 1, False))
        elif c in MINUS:
            raw.append(Atom("-", i, i + 1, False))
        elif c in "+.,":
            raw.append(Atom(c, i, i + 1, False))
        i += 1
    return keep_numeric_punctuation(raw)


def keep_numeric_punctuation(raw, spaces=False):
    """A '.' counts when a digit follows, a ',' when digits sit on both sides; other punctuation is not compared."""
    out = []
    for k, a in enumerate(raw):
        nxt = raw[k + 1].ch if k + 1 < len(raw) else ""
        prv = raw[k - 1].ch if k else ""
        if a.ch == "." and not nxt.isdigit():
            if spaces:
                out.append(Atom(" ", 0, 0, False))
            continue
        if a.ch == "," and not (prv.isdigit() and nxt.isdigit()):
            if spaces:
                out.append(Atom(" ", 0, 0, False))
            continue
        out.append(a)
    return out


def pdf_symbols(text):
    """Characters of a PDF text run as the comparison sees them, with ' ' wherever something that is not compared
    (an operator, a bracket, a gap) interrupts: digits on both sides of such a break are not one number."""
    raw = []
    for c in text:
        if c.isspace():
            raw.append(Atom(" ", 0, 0, False))
            continue
        for ch in norm(c):
            raw.append(Atom(ch if (ch.isalnum() or ch in KEEP) else " ", 0, 0, False))
    return [a.ch for a in keep_numeric_punctuation(raw, spaces=True)]


def pdf_chars(text):
    return [c for c in pdf_symbols(text) if c != " "]


# ---------------------------------------------------------------- editing
class Edit(NamedTuple):
    start: int
    end: int
    text: str


def latex_for(ch):
    """LaTeX source for one PDF character."""
    if ch == "$":
        return "\\$"
    return LATEX_OF.get(ch, ch)


MAX_OPS, MAX_CHANGED = 4, 8


def plan_edits(a_atoms, pdf):
    """Edits that turn the LaTeX atom stream into the PDF character stream, or (None, reason).

    Accepted only when the two streams differ in a few places that are plain substitutions, a deleted minus or
    leading zero, or a restored dollar sign, and every change is needed: the number of characters changed equals
    the size of the multiset difference, so a pair of cancelling swaps (the two streams in a different order, as
    with fractions) is refused."""
    a = [x.ch for x in a_atoms]
    need = sum(((_c(a) - _c(pdf)) + (_c(pdf) - _c(a))).values())
    if need == 0:
        return [], None
    ops = [o for o in difflib.SequenceMatcher(None, a, pdf, autojunk=False).get_opcodes() if o[0] != "equal"]
    if len(ops) > MAX_OPS:
        return None, "streams differ in too many places (different order, e.g. fractions)"
    edits, changed = [], 0
    for tag, i1, i2, j1, j2 in ops:
        changed += (i2 - i1) + (j2 - j1)
        if tag == "replace":
            if i2 - i1 != j2 - j1:
                return None, "uneven replacement"
            for k in range(i2 - i1):
                at = a_atoms[i1 + k]
                if at.cmd and at.ch not in GREEK.values():
                    return None, "would change a function name"
                edits.append(Edit(at.start, at.end, latex_for(pdf[j1 + k])))
        elif tag == "delete":
            if i1 == 0 or i2 == len(a):
                return None, "extra characters at the edge of the box"
            for k in range(i1, i2):
                nxt = a[k + 1] if k + 1 < len(a) else ""
                if a[k] == "-" or (a[k] == "0" and nxt == "." and (k == 0 or not a[k - 1].isdigit())):
                    edits.append(Edit(a_atoms[k].start, a_atoms[k].end, ""))
                else:
                    return None, f"would delete {a[k]!r}"
        else:  # insert
            if pdf[j1:j2] != ["$"] or j2 - j1 != 1:
                return None, "PDF has characters the LaTeX lacks"
            after = pdf[j2] if j2 < len(pdf) else ""
            if not (after.isdigit() or after == "."):
                return None, "dollar sign not before a number"
            if i1 >= len(a) or not (a[i1].isdigit() or a[i1] == "."):
                return None, "dollar sign position unclear"
            edits.append(Edit(a_atoms[i1].start, a_atoms[i1].start, "\\$"))
    if changed != need:
        return None, "edits cancel each other (streams in a different order)"
    return edits, None


def _c(seq):
    return collections.Counter(seq)


def apply_edits(body, edits):
    for e in sorted(edits, key=lambda e: (e.start, e.end), reverse=True):
        body = body[:e.start] + e.text + body[e.end:]
    return body


# ---------------------------------------------------------------- numbers: order-independent repairs
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?|\.\d+")


def symbols(body, a):
    """Atom characters of the LaTeX with ' ' where anything but spaces lies between two atoms, and the index of
    the atom behind each character (-1 for a break)."""
    syms, idx = [], []
    for k, at in enumerate(a):
        if k and body[a[k - 1].end:at.start].strip():
            syms.append(" ")
            idx.append(-1)
        syms.append(at.ch)
        idx.append(k)
    return syms, idx


def number_runs(syms):
    return [(m.group(0), m.start()) for m in NUMBER.finditer("".join(syms))]


def numbers_equal(body, a, pdf_syms):
    """Whole numbers of the LaTeX equal the PDF's, as multisets (catches digits in the wrong order, '0.3' for '.03')."""
    return (collections.Counter(t for t, _ in number_runs(symbols(body, a)[0]))
            == collections.Counter(t for t, _ in number_runs(pdf_syms)))


def dollar_edits(body, a, pdf_syms, misread=True):
    """Edits that restore the '\\$' of amounts the source prints as '$<number>' but the LaTeX holds without one.
    The whole number is compared, wherever it sits. A bare copy of the number gets its '\\$' back when the count
    of missing signs equals the count of bare copies. With misread=True, when no bare copy exists but '5<number>'
    or '0<number>' does, that first digit was the dollar sign. Nothing is changed when more than one copy could
    be meant: never a guess."""
    lsym, idx = symbols(body, a)
    ls, ps = "".join(lsym), "".join(pdf_syms)
    lruns, pruns = number_runs(lsym), number_runs(pdf_syms)
    money = lambda t, st: st > 0 and t[st - 1] == "$"
    edits = []
    want = collections.Counter(t for t, st in pruns if money(ps, st))
    for v, k in want.items():
        have = sum(1 for t, st in lruns if t == v and money(ls, st))
        bare = [st for t, st in lruns if t == v and not money(ls, st)]
        need = k - have
        if need <= 0:
            continue
        if len(bare) == need:
            edits += [Edit(a[idx[st]].start, a[idx[st]].start, "\\$") for st in bare]
        elif misread and not bare:
            pref = [st for t, st in lruns if t in ("5" + v, "0" + v) and not money(ls, st)]
            if len(pref) == need:
                edits += [Edit(a[idx[st]].start, a[idx[st]].end, "\\$") for st in pref]
    return edits


def number_edits(body, a, pdf_syms):
    """Edits that need no alignment because a whole number is compared, wherever it sits:
      - dollar signs (see dollar_edits);
      - a number the PDF prints as '.0225' that the LaTeX holds as '0.0225' loses its leading zero;
      - a number of the LaTeX that matches no number of the PDF, but has the same characters in another order or
        differs in one character from exactly one unmatched number of the PDF, is replaced by that number.
    Nothing is changed when more than one copy could be meant: never a guess."""
    lsym, idx = symbols(body, a)
    lruns, pruns = number_runs(lsym), number_runs(pdf_syms)
    edits = dollar_edits(body, a, pdf_syms)
    have_p, have_l = collections.Counter(t for t, _ in pruns), collections.Counter(t for t, _ in lruns)
    for t in [t for t in have_p if t.startswith(".") and have_p[t] > have_l[t]]:
        cand = [st for u, st in lruns if u == "0" + t]
        if len(cand) == have_p[t] - have_l[t]:
            edits += [Edit(a[idx[st]].start, a[idx[st]].end, "") for st in cand]
    if edits:
        return edits
    lonely_l = [(t, st) for t, st in lruns if (have_l - have_p)[t] > 0 and len(t) >= 2]
    lonely_p = [t for t in (have_p - have_l).elements() if len(t) >= 2]
    for t in {t for t, _ in lonely_l}:
        partners = [p for p in lonely_p if sorted(p) == sorted(t) or
                    (len(p) == len(t) and sum(x != y for x, y in zip(p, t)) == 1)]
        spots = [st for u, st in lruns if u == t]
        if len(partners) == 1 and len(spots) == 1 and lonely_p.count(partners[0]) == 1 and \
                sum(1 for u, _ in lonely_l if u == t) == 1:
            st = spots[0]
            first, last = a[idx[st]], a[idx[st + len(t) - 1]]
            edits.append(Edit(first.start, last.end, " ".join(partners[0])))
    return edits
