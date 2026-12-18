"""Safe maths parser: turns one line of question or student text into approved SymPy objects.

Pipeline part: maths. Used by verify.py for the MathContext checks and by reference.py to read questions.
Talks to: SymPy, only through explicit constructors (Symbol, Integer, Rational, arithmetic, bounded
powers, sqrt, FiniteSet and the probability marker P). Text never reaches Python eval, SymPy sympify
or parse_expr, so nothing a student or a model writes can run as code.

How it works: normalise the notation students use (−, ×, ÷, ², a₁₀, ±, ∴), split the line into
tokens, build a small syntax tree by recursive descent, then convert the tree to SymPy while checking
the limits below. Anything outside the grammar or the limits raises UnsupportedSyntax, which the
verifier reports as UNVERIFIED: unknown syntax is never treated as a maths error.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache

from sympy import Basic, Expr, FiniteSet, Function, Integer, Rational, S, Symbol, sqrt

# Limits for one line. They bound parsing time and the size of anything SymPy is asked to build.
MAX_LENGTH = 300  # characters
MAX_TOKENS = 200
MAX_NUMBER_DIGITS = 15  # digits in one written number
MAX_DEPTH = 25  # nesting of brackets, signs, roots and powers
MAX_EXPONENT = 10  # largest numerator or denominator of a power
MAX_RESULT_DIGITS = 100  # largest number, in digits, that may appear or be produced
MAX_DEGREE = 12  # highest polynomial degree an expression may reach
MAX_SYMBOLS = 6  # distinct names in one line
MAX_CLAUSES = 8  # statements joined by "or", "and" or commas
MAX_PARTS = 8  # expressions in one equality chain
MAX_ALTERNATIVES = 8  # values listed for one expression ("x = 0 or 6" lists two)
MAX_SET_SIZE = 60  # elements of one {...} set
MAX_LETTER_RUN = 3  # "4ac" means 4·a·c; a longer run of letters is a word, not maths
# Short function names that must not be read as products of letters (sin is not s·i·n): refused.
_FUNCTION_WORDS = frozenset({"sin", "cos", "tan", "cot", "sec", "csc", "log", "ln", "exp", "abs", "mod", "max", "min"})

PROBABILITY = Function("P")  # P(E): the probability of the event named E


class UnsupportedSyntax(ValueError):
    """The text is outside the supported grammar or limits; the verifier reports it as UNVERIFIED.

    Messages name the problem without quoting the text, because the text can be student writing.
    """


@dataclass(frozen=True)
class Clause:
    """One equality chain e0 = e1 = ...; each part lists its alternative values (± gives two)."""

    parts: tuple[tuple[Basic, ...], ...]


@dataclass(frozen=True)
class Statement:
    """One parsed line: one or more clauses joined by "or", "and" or commas."""

    clauses: tuple[Clause, ...]
    disjunctive: bool  # some clauses were joined by "or"
    continued: bool  # the line starts with "=": it continues the previous line's last expression


@lru_cache(maxsize=512)
def symbol(name: str) -> Symbol:
    """The real-valued SymPy symbol for a name such as "x", "D" or "a_10"."""
    return Symbol(name, real=True)


def parse_statement(text: str) -> Statement:
    """Parse one line of maths into SymPy values, or raise UnsupportedSyntax."""
    if len(text) > MAX_LENGTH:
        raise UnsupportedSyntax("line is too long")
    tokens = _tokenize(_normalise(text))
    continued, segments = _Parser(tokens).statement()
    return _build_statement(continued, segments)


# Normalisation: one spelling for each symbol students (or a photo reader) may use.

_REPLACEMENTS = str.maketrans(
    {
        "\u2212": "-",  # minus sign
        "\u2013": "-",  # en dash
        "\u2014": "-",  # em dash
        "\u00d7": "*",  # multiplication sign
        "\u00b7": "*",  # middle dot
        "\u22c5": "*",  # dot operator
        "\u2219": "*",  # bullet operator
        "\u00f7": "/",  # division sign
        "\u2215": "/",  # division slash
        "[": "(",  # square brackets group like round ones
        "]": ")",
        "\u00a0": " ",  # no-break space
        "\t": " ",
    }
)
_LEADING_MARKERS = ("\u2234", "\u21d2", "=>", "\u2192")  # ∴ ⇒ => → ("therefore") before a statement
_SUPERSCRIPTS = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-"))
_SUBSCRIPTS = dict(zip("₀₁₂₃₄₅₆₇₈₉ₙ", "0123456789n"))
_SINGLE_TOKENS = frozenset("(){},=+-*/^±∓√")


def _normalise(text: str) -> str:
    """Map look-alike symbols to one spelling and drop a leading "therefore" marker."""
    text = text.translate(_REPLACEMENTS).strip()
    for marker in _LEADING_MARKERS:
        if text.startswith(marker):
            return text[len(marker) :].strip()
    return text


# Tokens.


@dataclass(frozen=True)
class _Token:
    """One token. kind is "num", "name", "sup", "sqrt", "or", "end", or the symbol itself, e.g. "+"."""

    kind: str
    text: str = ""
    value: Rational | None = None  # set for "num" and "sup"


def _value_of(token: _Token) -> Rational:
    """The number carried by a "num" or "sup" token."""
    if token.value is None:
        raise UnsupportedSyntax("unexpected symbol")
    return token.value


def _is_digit(char: str) -> bool:
    """ASCII digits only: str.isdigit also accepts ² and digits from other scripts."""
    return len(char) == 1 and "0" <= char <= "9"


def _is_letter(char: str) -> bool:
    """ASCII letters only."""
    return char.isascii() and char.isalpha()


def _char_at(text: str, position: int) -> str:
    """The character at a position, or "" past the end."""
    return text[position] if position < len(text) else ""


def _tokenize(text: str) -> list[_Token]:
    """Split normalised text into tokens, rejecting any character the grammar does not know."""
    tokens: list[_Token] = []
    position = 0
    while position < len(text):
        char = text[position]
        if char == " ":
            position += 1
        elif _is_digit(char) or (char == "." and _is_digit(_char_at(text, position + 1))):
            token, position = _read_number(text, position)
            tokens.append(token)
        elif _is_letter(char):
            letter_tokens, position = _read_letters(text, position)
            tokens.extend(letter_tokens)
        elif char in _SUPERSCRIPTS:
            token, position = _read_superscript(text, position)
            tokens.append(token)
        elif char == "*" and _char_at(text, position + 1) == "*":
            tokens.append(_Token("^"))  # Python-style ** is a power
            position += 2
        elif char in _SINGLE_TOKENS:
            tokens.append(_Token(char))
            position += 1
        else:
            raise UnsupportedSyntax("unsupported character")
        if len(tokens) > MAX_TOKENS:
            raise UnsupportedSyntax("too many symbols in one line")
    tokens.append(_Token("end"))
    return tokens


def _read_number(text: str, start: int) -> tuple[_Token, int]:
    """Read an integer or decimal such as 12, 6.25 or .5 as an exact Rational (never a float)."""
    end = start
    while _is_digit(_char_at(text, end)):
        end += 1
    whole, fraction = text[start:end], ""
    if _char_at(text, end) == "." and _is_digit(_char_at(text, end + 1)):
        fraction_start = end = end + 1
        while _is_digit(_char_at(text, end)):
            end += 1
        fraction = text[fraction_start:end]
    if len(whole) + len(fraction) > MAX_NUMBER_DIGITS:
        raise UnsupportedSyntax("number has too many digits")
    scale = 10 ** len(fraction)
    value = Rational(int(whole or "0") * scale + int(fraction or "0"), scale)
    return _Token("num", text[start:end], value), end


def _read_letters(text: str, start: int) -> tuple[list[_Token], int]:
    """Read a run of letters: a keyword (sqrt, or, and) or single-letter names, e.g. a and c in 4ac."""
    end = start
    while _is_letter(_char_at(text, end)):
        end += 1
    run = text[start:end]
    subscript, end = _read_subscript(text, end)
    word = run.lower()
    if not subscript and word == "sqrt":
        return [_Token("sqrt")], end
    if not subscript and word in ("or", "and"):
        return [_Token("or", word)], end
    if word in _FUNCTION_WORDS:
        raise UnsupportedSyntax("functions other than square roots are not supported")
    if len(run) > MAX_LETTER_RUN:
        raise UnsupportedSyntax("words are not supported")
    names = [_Token("name", letter) for letter in run]
    if subscript:
        names[-1] = _Token("name", f"{run[-1]}_{subscript}")  # the subscript belongs to the last letter
    return names, end


def _read_subscript(text: str, position: int) -> tuple[str, int]:
    """Read a subscript after a letter (a_10, a_n, a_{10}, a₁₀, aₙ or a10); ("", position) if none."""
    char = _char_at(text, position)
    if char == "_":
        position += 1
        if _char_at(text, position) == "{":
            close = text.find("}", position)
            if close == -1:
                raise UnsupportedSyntax("unclosed subscript")
            value, position = text[position + 1 : close], close + 1
        else:
            end = position
            while _is_digit(_char_at(text, end)):
                end += 1
            if end == position and _is_letter(_char_at(text, position)):
                end = position + 1
            value, position = text[position:end], end
    elif char in _SUBSCRIPTS:  # "" (past the end) is never a key
        end = position
        while _char_at(text, end) in _SUBSCRIPTS:
            end += 1
        value, position = "".join(_SUBSCRIPTS[c] for c in text[position:end]), end
    elif _is_digit(char):
        end = position
        while _is_digit(_char_at(text, end)):
            end += 1
        value, position = text[position:end], end
    else:
        return "", position
    is_number = value.isascii() and value.isdigit() and len(value) <= 4
    is_letter = len(value) == 1 and _is_letter(value)
    if not (is_number or is_letter):
        raise UnsupportedSyntax("unsupported subscript")
    return value, position


def _read_superscript(text: str, start: int) -> tuple[_Token, int]:
    """Read superscript digits such as ² or ⁻¹ as an integer exponent."""
    end = start
    while _char_at(text, end) in _SUPERSCRIPTS:
        end += 1
    digits = "".join(_SUPERSCRIPTS[c] for c in text[start:end])
    body = digits[1:] if digits.startswith("-") else digits
    if not body.isdigit() or len(body) > 3:
        raise UnsupportedSyntax("unreadable superscript")
    return _Token("sup", digits, Integer(int(digits))), end


# Syntax tree.


@dataclass(frozen=True)
class _Number:
    """A written number."""

    value: Rational


@dataclass(frozen=True)
class _Name:
    """A variable or named value, e.g. x, D or a_10."""

    name: str


@dataclass(frozen=True)
class _Probability:
    """P(E): the probability of the event named E."""

    event: str


@dataclass(frozen=True)
class _Unary:
    """A sign in front of an expression: +, -, ± or ∓."""

    op: str
    operand: _Node


@dataclass(frozen=True)
class _Binary:
    """Two expressions joined by +, -, ±, ∓, *, / or ^ (juxtaposition is *)."""

    op: str
    left: _Node
    right: _Node


@dataclass(frozen=True)
class _Root:
    """A square root."""

    operand: _Node


@dataclass(frozen=True)
class _Set:
    """A finite set written with braces, e.g. {1, 3, 5}."""

    elements: tuple[_Node, ...]


_Node = _Number | _Name | _Probability | _Unary | _Binary | _Root | _Set

_SIGNS = ("+", "-", "±", "∓")
_FACTOR_STARTS = ("num", "name", "sqrt", "√", "(")


class _Parser:
    """Recursive-descent parser over tokens. Grammar, loosest binding first:

    statement := ["="] chain (("," | "or" | "and") chain)*
    chain     := sum ("=" sum)*
    sum       := product (("+" | "-" | "±" | "∓") product)*
    product   := implicit (("*" | "/") implicit)*
    implicit  := signed power*      juxtaposition (2x, x(x-6), 4ac) binds tighter than * and /,
                                    so (-b ± √D)/2a divides by 2a
    signed    := ("+" | "-" | "±" | "∓") signed | power
    power     := atom [superscript | "^" exponent]
    exponent  := ("+" | "-") exponent | power      right-associative: 2^3^2 = 2^(3^2)
    atom      := number | name | P(E) | "(" sum ")" | "{" [sum ("," sum)*] "}" | "√" power | sqrt "(" sum ")"
    """

    def __init__(self, tokens: list[_Token]) -> None:
        """Start at the first token with no nesting."""
        self.tokens = tokens
        self.index = 0
        self.depth = 0

    def statement(self) -> tuple[bool, list[tuple[str, list[_Node]]]]:
        """Parse a whole line into (continued, [(joiner, chain parts), ...])."""
        continued = self._accept("=")
        segments = [("", self.chain())]
        while self._peek().kind in (",", "or"):
            joiner = self._advance()
            segments.append((joiner.text or ",", self.chain()))
        self._expect("end")
        return continued, segments

    def chain(self) -> list[_Node]:
        """Parse e0 = e1 = ... into its parts."""
        parts = [self.sum()]
        while self._accept("="):
            parts.append(self.sum())
        return parts

    def sum(self) -> _Node:
        """Parse terms joined by +, -, ± or ∓."""
        node = self.product()
        while self._peek().kind in _SIGNS:
            op = self._advance().kind
            node = _Binary(op, node, self.product())
        return node

    def product(self) -> _Node:
        """Parse factors joined by an explicit * or /."""
        node = self.implicit()
        while self._peek().kind in ("*", "/"):
            op = self._advance().kind
            node = _Binary(op, node, self.implicit())
        return node

    def implicit(self) -> _Node:
        """Parse factors written side by side, such as 2x or x(x - 6)."""
        node = self.signed()
        while self._peek().kind in _FACTOR_STARTS:
            if self._peek().kind == "num" and self.tokens[self.index - 1].kind == "num":
                raise UnsupportedSyntax("two numbers side by side")
            node = _Binary("*", node, self.power())
        return node

    def signed(self) -> _Node:
        """Parse an optional sign in front of a power."""
        if self._peek().kind in _SIGNS:
            op = self._advance().kind
            with self._nested():
                return _Unary(op, self.signed())
        return self.power()

    def power(self) -> _Node:
        """Parse an atom with an optional superscript or ^ exponent."""
        base = self.atom()
        if self._peek().kind == "sup":
            return _Binary("^", base, _Number(_value_of(self._advance())))
        if self._accept("^"):
            with self._nested():
                return _Binary("^", base, self.exponent())
        return base

    def exponent(self) -> _Node:
        """Parse the exponent after ^, allowing a sign (x^-1)."""
        if self._peek().kind in ("+", "-"):
            op = self._advance().kind
            with self._nested():
                return _Unary(op, self.exponent())
        return self.power()

    def atom(self) -> _Node:
        """Parse a number, name, P(E), bracketed sum, set or square root."""
        token = self._advance()
        if token.kind == "num":
            return _Number(_value_of(token))
        if token.kind == "name":
            if token.text == "P" and self._probability_follows():
                event = self.tokens[self.index + 1].text
                self.index += 3
                return _Probability(event)
            return _Name(token.text)
        if token.kind in ("(", "sqrt"):
            if token.kind == "sqrt":
                self._expect("(")
            with self._nested():
                node = self.sum()
            self._expect(")")
            return _Root(node) if token.kind == "sqrt" else node
        if token.kind == "√":
            with self._nested():
                return _Root(self.power())
        if token.kind == "{":
            return self._set()
        raise UnsupportedSyntax("unexpected symbol")

    def _set(self) -> _Set:
        """Parse the elements of {...} after the opening brace."""
        elements: list[_Node] = []
        with self._nested():
            if not self._accept("}"):
                elements.append(self.sum())
                while self._accept(","):
                    elements.append(self.sum())
                    if len(elements) > MAX_SET_SIZE:
                        raise UnsupportedSyntax("set is too large")
                self._expect("}")
        return _Set(tuple(elements))

    def _probability_follows(self) -> bool:
        """Whether the tokens after P are ( E ) with E one capital letter: the probability of event E."""
        ahead = self.tokens[self.index : self.index + 3]
        return (
            len(ahead) == 3
            and ahead[0].kind == "("
            and ahead[1].kind == "name"
            and len(ahead[1].text) == 1
            and ahead[1].text.isupper()
            and ahead[2].kind == ")"
        )

    @contextmanager
    def _nested(self) -> Iterator[None]:
        """Count one level of nesting, refusing to go deeper than MAX_DEPTH."""
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise UnsupportedSyntax("nested too deeply")
        try:
            yield
        finally:
            self.depth -= 1

    def _peek(self) -> _Token:
        """The next token, without consuming it."""
        return self.tokens[self.index]

    def _advance(self) -> _Token:
        """Consume and return the next token (the end token is never passed)."""
        token = self.tokens[self.index]
        if token.kind != "end":
            self.index += 1
        return token

    def _accept(self, kind: str) -> bool:
        """Consume the next token if it has this kind."""
        if self._peek().kind == kind:
            self._advance()
            return True
        return False

    def _expect(self, kind: str) -> None:
        """Consume a token of this kind or raise UnsupportedSyntax."""
        if not self._accept(kind):
            raise UnsupportedSyntax("unexpected symbol" if kind != "end" else "unexpected text at the end")


# Conversion to SymPy.


def _build_statement(continued: bool, segments: list[tuple[str, list[_Node]]]) -> Statement:
    """Convert parsed segments to clauses; a bare value after a statement adds a value: x = 0 or 6."""
    converter = _Converter()
    clauses: list[list[tuple[Basic, ...]]] = []
    for _, chain in segments:
        parts = [converter.part(node) for node in chain]
        if len(parts) == 1 and clauses:
            clauses[-1][-1] = clauses[-1][-1] + parts[0]
        else:
            clauses.append(parts)
    if len(clauses) > MAX_CLAUSES:
        raise UnsupportedSyntax("too many statements in one line")
    for parts in clauses:
        if len(parts) > MAX_PARTS or any(len(values) > MAX_ALTERNATIVES for values in parts):
            raise UnsupportedSyntax("too many expressions in one statement")
    disjunctive = any(joiner == "or" for joiner, _ in segments)
    return Statement(tuple(Clause(tuple(parts)) for parts in clauses), disjunctive, continued)


def _has_plus_minus(node: _Node) -> bool:
    """Whether a syntax tree contains ± or ∓."""
    if isinstance(node, _Unary):
        return node.op in ("±", "∓") or _has_plus_minus(node.operand)
    if isinstance(node, _Binary):
        return node.op in ("±", "∓") or _has_plus_minus(node.left) or _has_plus_minus(node.right)
    if isinstance(node, _Root):
        return _has_plus_minus(node.operand)
    if isinstance(node, _Set):
        return any(_has_plus_minus(element) for element in node.elements)
    return False


def _sign_of(op: str, sign: int) -> int:
    """The factor a sign stands for; sign is +1 or -1 and picks the branch of ± (∓ takes the other)."""
    return {"+": 1, "-": -1, "±": sign, "∓": -sign}[op]


def _digits(number: Rational) -> int:
    """Approximate decimal digits of a fraction's larger part, computed without converting to text."""
    bits = max(abs(int(number.p)).bit_length(), int(number.q).bit_length())
    return max(1, math.ceil(bits * math.log10(2)))


def _arithmetic(value: Basic) -> Expr:
    """Return the value if it can take part in arithmetic; a set cannot."""
    if not isinstance(value, Expr):
        raise UnsupportedSyntax("a set cannot be used in arithmetic")
    return value


def _check_numbers(value: Basic) -> None:
    """Refuse undefined values (such as 1/0) and numbers beyond MAX_RESULT_DIGITS."""
    if value.has(S.ComplexInfinity, S.NaN, S.Infinity, S.NegativeInfinity):
        raise UnsupportedSyntax("undefined value")
    if any(_digits(number) > MAX_RESULT_DIGITS for number in value.atoms(Rational)):
        raise UnsupportedSyntax("number is too large")


class _Converter:
    """Converts syntax trees to SymPy values, enforcing the size limits as it goes."""

    def __init__(self) -> None:
        """Start with no names used."""
        self.names: set[str] = set()

    def part(self, node: _Node) -> tuple[Basic, ...]:
        """All values of one expression: two when it contains ± or ∓, whose signs all flip together."""
        if _has_plus_minus(node):
            return (self.convert(node, 1), self.convert(node, -1))
        return (self.convert(node, 1),)

    def convert(self, node: _Node, sign: int) -> Basic:
        """Convert one expression and check its degree and numbers."""
        value, degree = self._convert(node, sign)
        if degree > MAX_DEGREE:
            raise UnsupportedSyntax("expression degree is too high")
        _check_numbers(value)
        return value

    def _convert(self, node: _Node, sign: int) -> tuple[Basic, int]:
        """Return the SymPy value of a tree and a bound on its polynomial degree."""
        if isinstance(node, _Number):
            return node.value, 0
        if isinstance(node, _Name):
            self._use(node.name)
            return symbol(node.name), 1
        if isinstance(node, _Probability):
            self._use(node.event)
            return PROBABILITY(symbol(node.event)), 1
        if isinstance(node, _Unary):
            value, degree = self._convert(node.operand, sign)
            return _sign_of(node.op, sign) * _arithmetic(value), degree
        if isinstance(node, _Root):
            return self._root(node, sign)
        if isinstance(node, _Set):
            return self._set(node), 0
        return self._binary(node, sign)

    def _binary(self, node: _Binary, sign: int) -> tuple[Basic, int]:
        """Convert +, -, ±, ∓, * and /; powers go to _power."""
        if node.op == "^":
            return self._power(node, sign)
        left, left_degree = self._convert(node.left, sign)
        right, right_degree = self._convert(node.right, sign)
        left, right = _arithmetic(left), _arithmetic(right)
        if node.op in _SIGNS:
            return left + _sign_of(node.op, sign) * right, max(left_degree, right_degree)
        if node.op == "*":
            return left * right, left_degree + right_degree
        if right == 0:
            raise UnsupportedSyntax("division by zero")
        return left / right, left_degree + right_degree

    def _power(self, node: _Binary, sign: int) -> tuple[Basic, int]:
        """Convert a power whose exponent is a small number, refusing results that would be huge."""
        base_value, base_degree = self._convert(node.left, sign)
        exponent_value, _ = self._convert(node.right, sign)
        base, exponent = _arithmetic(base_value), _arithmetic(exponent_value)
        if not exponent.is_Rational:
            raise UnsupportedSyntax("powers must be numbers")
        numerator, denominator = int(exponent.p), int(exponent.q)
        if abs(numerator) > MAX_EXPONENT or denominator > MAX_EXPONENT:
            raise UnsupportedSyntax("power is too large")
        if base.is_number and base.is_negative and denominator != 1:
            raise UnsupportedSyntax("not a real number")
        if base.is_Rational:
            if base == 0 and numerator < 0:
                raise UnsupportedSyntax("division by zero")
            # Checked before computing: 9^(9^9) must never be evaluated.
            if _digits(base) * abs(numerator) > MAX_RESULT_DIGITS * denominator:
                raise UnsupportedSyntax("number is too large")
        return base**exponent, base_degree * math.ceil(abs(numerator) / denominator)

    def _root(self, node: _Root, sign: int) -> tuple[Basic, int]:
        """Convert a square root of a real, bounded value."""
        value, degree = self._convert(node.operand, sign)
        value = _arithmetic(value)
        if value.is_number and value.is_negative:
            raise UnsupportedSyntax("square root of a negative number")
        if value.is_Rational and _digits(value) > MAX_RESULT_DIGITS:
            raise UnsupportedSyntax("number is too large")
        return sqrt(value), math.ceil(degree / 2)

    def _set(self, node: _Set) -> Basic:
        """Convert {...} to a FiniteSet; ± is not allowed inside a set."""
        values = []
        for element in node.elements:
            if _has_plus_minus(element):
                raise UnsupportedSyntax("± inside a set")
            value, _ = self._convert(element, 1)
            values.append(_arithmetic(value))
        return FiniteSet(*values)

    def _use(self, name: str) -> None:
        """Record a name, refusing more than MAX_SYMBOLS distinct names in one line."""
        self.names.add(name)
        if len(self.names) > MAX_SYMBOLS:
            raise UnsupportedSyntax("too many different names in one line")
