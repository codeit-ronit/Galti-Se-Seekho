"""Tests for the safe maths parser: Class 10 notation becomes exact SymPy values; anything else is refused.

Pipeline part: maths tests. Talks to app.parser only (SymPy builds the expected values). No model calls.
A refusal (UnsupportedSyntax) is what the verifier reports as UNVERIFIED, never as a maths error.
"""

import time

import pytest
from sympy import Basic, FiniteSet, Rational, sqrt

from app.parser import PROBABILITY, UnsupportedSyntax, parse_statement, symbol

x, a, b, c, d, n, D = (symbol(name) for name in ("x", "a", "b", "c", "d", "n", "D"))


def parts_of(text: str) -> tuple[tuple[Basic, ...], ...]:
    """The parts of the single clause in a parsed line."""
    statement = parse_statement(text)
    assert len(statement.clauses) == 1
    return statement.clauses[0].parts


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("x² = 6x", ((x**2,), (6 * x,))),
        ("x^2 − 6x = 0", ((x**2 - 6 * x,), (0,))),
        ("2x(x − 3) − 1(x − 3) = 0", ((2 * x * (x - 3) - (x - 3),), (0,))),
        ("[x + 1]² = 4", (((x + 1) ** 2,), (4,))),
        ("x³ · x = x⁴", ((x**4,), (x**4,))),
        ("x = −1/2", ((x,), (Rational(-1, 2),))),
        ("12 ÷ 4 × 3 = 9", ((9,), (9,))),
        ("x = (5 ± 7)/2", ((x,), (6, -1))),
        ("x = ±4", ((x,), (4, -4))),
        ("x = (−b ± √D)/2a", ((x,), ((-b + sqrt(D)) / (2 * a), (-b - sqrt(D)) / (2 * a)))),
        ("D = b² − 4ac = 49 − 24 = 25", ((D,), (b**2 - 4 * a * c,), (25,), (25,))),
        ("x = sqrt(49) = √(36 + 13)", ((x,), (7,), (7,))),
        ("∴ x = 4", ((x,), (4,))),
    ],
)
def test_reads_class_10_notation(text: str, expected: tuple) -> None:
    """Brackets, powers, ×, ÷, implicit products, √, ±, "therefore" and equality chains give exact values."""
    assert parts_of(text) == expected


def test_decimals_are_exact_fractions() -> None:
    """0.1 + 0.2 is exactly 3/10 and 6.25 is exactly 25/4: no floating point anywhere."""
    (left,), (right,) = parts_of("0.1 + 0.2 = 0.3")
    assert left == right == Rational(3, 10)
    (_,), (value,) = parts_of("x = 6.25")
    assert isinstance(value, Rational) and value == Rational(25, 4)


def test_root_lists_and_separate_statements() -> None:
    """Bare values extend the last part ("x = 0 or 6", "x = 3, 1/2"); statements with their own "=" stay apart."""
    assert parts_of("x = 0 or 6") == ((x,), (0, 6))
    assert parse_statement("x = 0 or 6").disjunctive
    assert parts_of("x = 3, 1/2") == ((x,), (3, Rational(1, 2)))
    statement = parse_statement("a = 2, b = −7, c = 3")
    assert [clause.parts for clause in statement.clauses] == [((a,), (2,)), ((b,), (-7,)), ((c,), (3,))]
    assert len(parse_statement("x = 1/2 or x = 3").clauses) == 2


def test_named_terms_sets_probability_and_continuation() -> None:
    """Subscripted AP terms, finite sets, P(E) and a line that continues with "=" are read."""
    assert parts_of("a₁₀ = 3 + 9 × 4") == ((symbol("a_10"),), (39,))
    assert parts_of("a_{10} = 39")[0] == (symbol("a_10"),)
    assert parts_of("a_n = a + (n − 1)d") == ((symbol("a_n"),), (a + (n - 1) * d,))
    assert parts_of("E = {2, 3, 5}") == ((symbol("E"),), (FiniteSet(2, 3, 5),))
    assert parts_of("P(E) = 3/6") == ((PROBABILITY(symbol("E")),), (Rational(1, 2),))
    continued = parse_statement("= 43")
    assert continued.continued and continued.clauses[0].parts == ((43,),)


@pytest.mark.parametrize(
    "text",
    ["x ≥ 3", "sin 30° = 1/2", "tan(x) = 1", "Ans: x = 4", "the answer is 4", "x = ", "2 3 = 6", "x = (3", "x = 1/0"],
)
def test_unknown_syntax_is_refused(text: str) -> None:
    """Text outside the grammar raises UnsupportedSyntax (UNVERIFIED in the verifier), never a crash."""
    with pytest.raises(UnsupportedSyntax):
        parse_statement(text)


MALICIOUS = {
    "import call": "__import__('os').system('ls')",
    "attribute access": "x.__class__.__bases__",
    "subclass walk": "().__class__.__bases__[0].__subclasses__()",
    "lambda": "lambda: 0",
    "eval call": "eval('2 + 2')",
    "import statement": "import os",
    "power tower": "9**9**9",
    "caret tower": "9^9^9 = x",
    "huge exponent": "2^(10^10)",
    "nested powers": "((2^10)^10)^10",
    "symbolic exponent": "x^x = 4",
    "degree too high": "x^10 · x^10 = 1",
    "too many digits": "12345678901234567890 = x",
    "too many names": "a + b + c + d + e + f + g = 0",
    "very long string": "x" * 10_000,
    "deep brackets": "(" * 30 + "x" + ")" * 30,
    "deep signs": "-" * 30 + "x",
    "deep roots": "√" * 30 + "2",
    "huge set": "{" + "1, " * 100 + "1}",
}


@pytest.mark.parametrize("text", MALICIOUS.values(), ids=list(MALICIOUS))
def test_malicious_input_is_refused_quickly(text: str) -> None:
    """Code, attribute access, huge powers, long or deeply nested text are refused fast and never evaluated."""
    started = time.perf_counter()
    with pytest.raises(UnsupportedSyntax):
        parse_statement(text)
    assert time.perf_counter() - started < 1.0
