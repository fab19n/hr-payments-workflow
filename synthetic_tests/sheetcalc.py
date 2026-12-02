"""A small calculator for the formulas the app's own workbooks use, so a test can work a sheet out as Excel would,
without Excel. It is not a test of its own.

It knows only SUM, MAX, ROUND, IF, ISNUMBER, + - * /, brackets, numbers, text in quotes, cells (F7) and ranges (F15:F20,
inside SUM and MAX); anything else fails, so a test also learns that a sheet uses nothing more. It follows Excel in what
matters here: an empty cell counts as 0 in a sum of two cells but is not a number to ISNUMBER; SUM and MAX pass over text
and empty cells; arithmetic with text is an error (#VALUE!); ROUND takes a half away from zero, on the 15 figures Excel
holds; IF only works out the branch it takes. A cell holding text that merely begins with = stays text."""
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

TOKEN = re.compile(r'\s*(?:(?P<num>\d+(?:\.\d+)?)|(?P<text>"(?:[^"]|"")*")|(?P<call>[A-Z][A-Z0-9.]*)\(|(?P<cell>[A-Z]{1,2}[1-9]\d*)'
                   r'|(?P<op>[-+*/(),:]))')
FUNCTIONS = ("SUM", "MAX", "ROUND", "IF", "ISNUMBER")


class ExcelError(Exception):
    """What Excel would show as an error in the cell."""


def _tokens(text):
    at, out = 0, []
    while at < len(text):
        m = TOKEN.match(text, at)
        if not m or m.end() == at:
            raise ExcelError(f"not a formula this calculator knows, at {text[at:]!r} in {text!r}")
        out.append((m.lastgroup, m[m.lastgroup]))
        at = m.end()
    return out


class _Parser:
    def __init__(self, text):
        self.left = _tokens(text)

    def peek(self):
        return self.left[0] if self.left else (None, None)

    def take(self, want=None):
        kind, word = self.peek()
        if kind is None or want is not None and word != want:
            raise ExcelError(f"expected {want or 'more'}, found {word!r}")
        self.left.pop(0)
        return kind, word

    def sum(self):
        node = self.product()
        while self.peek() in (("op", "+"), ("op", "-")):
            node = (self.take()[1], node, self.product())
        return node

    def product(self):
        node = self.one()
        while self.peek() in (("op", "*"), ("op", "/")):
            node = (self.take()[1], node, self.one())
        return node

    def one(self):
        kind, word = self.take()
        if kind == "num":
            return ("value", float(word) if "." in word else int(word))
        if kind == "text":
            return ("value", word[1:-1].replace('""', '"'))
        if kind == "cell":
            if self.peek() == ("op", ":"):
                self.take()
                end = self.take()
                if end[0] != "cell":
                    raise ExcelError("a range ends with a cell")
                return ("range", word, end[1])
            return ("cell", word)
        if kind == "call":
            if word not in FUNCTIONS:
                raise ExcelError(f"{word} is not one of {', '.join(FUNCTIONS)}")
            args = [self.sum()]
            while self.peek() == ("op", ","):
                self.take()
                args.append(self.sum())
            self.take(")")
            return ("call", word, args)
        if word == "(":
            node = self.sum()
            self.take(")")
            return node
        if word in "+-":
            return (word, ("value", 0), self.one())
        raise ExcelError(f"unexpected {word!r}")


def parse(formula):
    if not formula.startswith("="):
        raise ExcelError("a formula begins with =")
    p = _Parser(formula[1:])
    node = p.sum()
    if p.left:
        raise ExcelError(f"left over: {p.left}")
    return node


def _split(ref):
    m = re.fullmatch(r"([A-Z]+)(\d+)", ref)
    col = 0
    for ch in m[1]:
        col = col * 26 + ord(ch) - 64
    return col, int(m[2])


def _is_number(v):
    return isinstance(v, (int, float, date)) and not isinstance(v, bool)


class Sheet:
    """A worksheet (openpyxl) worked out. typed: {cell: value}, as if a person had typed it into the sheet."""

    def __init__(self, ws, typed=None):
        self.ws, self.typed, self.known, self.busy = ws, dict(typed or {}), {}, set()

    def formula(self, ref):
        """The formula a cell holds, None when it holds a value or text (even text that begins with =)."""
        if ref in self.typed:
            return None
        c = self.ws[ref]
        return c.value if c.data_type == "f" else None

    def value(self, ref):
        """What the cell shows once worked out: a number, text, a date or None (empty)."""
        if ref in self.typed:
            return self.typed[ref]
        text = self.formula(ref)
        if text is None:
            return getattr(self.ws[ref], "value", None)
        if ref not in self.known:
            if ref in self.busy:
                raise ExcelError(f"{ref} refers to itself")
            self.busy.add(ref)
            self.known[ref] = self.work(parse(text))
            self.busy.discard(ref)
        return self.known[ref]

    def cells(self, first, last):
        (c1, r1), (c2, r2) = _split(first), _split(last)
        if c2 < c1 or r2 < r1:
            raise ExcelError(f"a range the wrong way round: {first}:{last}")
        return [self.ws.cell(row=r, column=c).coordinate for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]

    def number(self, v):
        if v is None:
            return 0
        if isinstance(v, (int, float)):
            return v
        raise ExcelError(f"#VALUE!: arithmetic with {v!r}")

    def work(self, node):
        kind = node[0]
        if kind == "value":
            return node[1]
        if kind == "cell":
            return self.value(node[1])
        if kind == "range":
            raise ExcelError("a range only works inside SUM or MAX")
        if kind == "call":
            return self.call(node[1], node[2])
        a, b = self.number(self.work(node[1])), self.number(self.work(node[2]))
        if kind == "/" and b == 0:
            raise ExcelError("#DIV/0!")
        return a + b if kind == "+" else a - b if kind == "-" else a * b if kind == "*" else a / b

    def call(self, name, args):
        if name == "IF":
            if len(args) != 3:
                raise ExcelError("IF takes a test and two answers")
            test = self.work(args[0])
            return self.work(args[1] if self.number(test) else args[2])
        if name in ("SUM", "MAX"):
            found = []
            for a in args:
                if a[0] == "range":
                    found += [v for v in map(self.value, self.cells(a[1], a[2])) if isinstance(v, (int, float))]
                else:
                    found.append(self.number(self.work(a)))
            if name == "MAX":
                return max(found, default=0)
            total = 0
            for v in found:  # one after another, as Excel adds: Python's sum() makes up for what binary adding loses
                total += v
            return total
        if name == "ISNUMBER":
            return _is_number(self.work(args[0]))
        value, places = (self.number(self.work(a)) for a in args)
        return float(Decimal(f"{value:.15g}").quantize(Decimal(1).scaleb(-int(places)), rounding=ROUND_HALF_UP)) + 0.0  # no -0

    def all_formulas(self):
        """Every formula in the sheet, as {cell: formula}."""
        return {c.coordinate: c.value for row in self.ws.iter_rows() for c in row if c.data_type == "f"}
