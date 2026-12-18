"""Bounded worker: runs the approved maths operations in a separate process that can be killed.

Pipeline part: maths. Used by reference.py (solving the question) and verify.py (step checks).
Talks to: SymPy, inside a child process started with "spawn" (a fresh interpreter). Each operation has a
time limit (about 2 s, spec 7.2). On timeout the child is killed, the caller gets Undecided, which the
verifier reports as UNKNOWN (never a guess), and a fresh child starts on the next call. Only the
handwritten operations listed here ever run in the child; nothing a student or a model writes is executed.
The identity operation may disprove equality at a sample point but never proves equality that way.
How the child is used: one long-lived child serves every check in this server process (started on first use, then
reused); it is replaced only after a timeout, a failure to reply, or close(). The time limit can be raised on a slower
host with the environment variable WORKER_TIMEOUT_SECONDS (read once at start-up through config.env_seconds).
"""

from __future__ import annotations

import multiprocessing
import threading
from collections.abc import Callable, Mapping
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess

from sympy import Basic, CRootOf, Expr, FiniteSet, Poly, Rational, S, Symbol, cancel, expand, simplify, solveset, sstr
from sympy.polys.polyerrors import PolynomialError

from app.config import env_seconds

WORKER_TIMEOUT_ENV = "WORKER_TIMEOUT_SECONDS"
DEFAULT_OPERATION_TIMEOUT_SECONDS = 2.0  # per maths operation (spec 7.2: "~2 s")
# A slower host can raise the limit; unset or blank keeps the default, and an invalid value stops start-up.
OPERATION_TIMEOUT_SECONDS = env_seconds(WORKER_TIMEOUT_ENV) or DEFAULT_OPERATION_TIMEOUT_SECONDS
WORKER_START_TIMEOUT_SECONDS = 60.0  # a fresh worker imports SymPy, which can take a few seconds
SAMPLE_POINTS = (Rational(13, 7), Rational(-11, 5), Rational(17, 3), Rational(5, 11), Rational(-7, 9))
ZERO_TOLERANCE = 1e-20  # a sampled value above this (evaluated to 50 digits) shows a nonzero expression


class Undecided(Exception):
    """A maths operation timed out or failed, so its result is UNKNOWN rather than guessed."""


class BoundedWorker:
    """Runs approved maths operations in a child process, killed and restarted when one runs too long."""

    def __init__(
        self, operations: Mapping[str, Callable[..., object]], timeout_seconds: float = OPERATION_TIMEOUT_SECONDS
    ) -> None:
        """Keep the approved operations; the process starts on first use."""
        self._operations = dict(operations)
        self._timeout = timeout_seconds
        self._lock = threading.Lock()  # one request at a time on the pipe
        self._process: BaseProcess | None = None
        self._connection: Connection | None = None
        self.starts = 0  # worker processes started so far; a restart after a timeout adds one

    def run(self, name: str, *args: object) -> object:
        """Run one approved operation and return its result; raise Undecided on timeout or failure."""
        if name not in self._operations:
            raise ValueError("not an approved maths operation")
        with self._lock:
            connection = self._ensure_started()
            try:
                connection.send((name, args))
                if not connection.poll(self._timeout):
                    raise Undecided("timed out")
                status, value = connection.recv()
            except Undecided:
                self._stop()  # kill the stuck worker; the next call starts a fresh one
                raise
            except (EOFError, OSError):
                self._stop()
                raise Undecided("worker stopped") from None
        if status != "ok":
            raise Undecided("operation failed")
        return value

    def close(self) -> None:
        """Stop the worker; the next run starts a new one."""
        with self._lock:
            self._stop()

    def _ensure_started(self) -> Connection:
        """Return the pipe to a live worker, starting one (and waiting until it is ready) if needed."""
        if self._process is not None and self._connection is not None and self._process.is_alive():
            return self._connection
        self._stop()
        context = multiprocessing.get_context("spawn")  # a fresh interpreter: no inherited locks or state
        parent_end, child_end = context.Pipe()
        process = context.Process(target=_worker_loop, args=(child_end, self._operations), daemon=True)
        process.start()
        child_end.close()
        self._process, self._connection = process, parent_end
        self.starts += 1
        try:
            ready = parent_end.poll(WORKER_START_TIMEOUT_SECONDS) and parent_end.recv() == "ready"
        except (EOFError, OSError):
            ready = False
        if not ready:
            self._stop()
            raise Undecided("worker did not start")
        return parent_end

    def _stop(self) -> None:
        """Kill the worker process, if any, and close the pipe."""
        if self._process is not None:
            self._process.kill()
            self._process.join()
        if self._connection is not None:
            self._connection.close()
        self._process = None
        self._connection = None


def _worker_loop(connection: Connection, operations: Mapping[str, Callable[..., object]]) -> None:
    """Child process: run each requested operation and reply ("ok", result) or ("error", type name)."""
    connection.send("ready")
    while True:
        try:
            name, args = connection.recv()
        except EOFError:  # the parent closed the pipe
            return
        try:
            connection.send(("ok", operations[name](*args)))
        except Exception as error:  # any failure becomes UNKNOWN in the parent, never a crash
            connection.send(("error", type(error).__name__))


# Operations the worker may run. Only these handwritten functions are ever executed there.


def _op_solve(expression: Expr, variable: Symbol) -> Basic | None:
    """Exact real solutions of expression = 0: a finite set of explicit numbers, the empty set or all reals."""
    result = solveset(expression, variable, domain=S.Reals)
    if result in (S.Reals, S.EmptySet):
        return result
    if isinstance(result, FiniteSet) and all(_is_explicit_real(value) for value in result):
        return result
    return None  # intervals, condition sets or implicit roots are out of scope: UNKNOWN


def _is_explicit_real(value: Basic) -> bool:
    """Whether a value is an explicit real number (not an implicit polynomial root)."""
    return bool(value.is_number) and value.is_real is True and not value.has(CRootOf)


def _op_is_zero(expression: Expr) -> tuple[bool | None, str]:
    """Whether an expression is identically zero, and how that was decided (a verify.Provenance value)."""
    if expression == 0 or expand(expression) == 0 or cancel(expression) == 0:
        return True, "symbolic"
    if _is_rational_polynomial(expression):
        return False, "symbolic"  # canonical form: a nonzero polynomial is not identically zero
    if _has_counterexample(expression):
        return False, "numeric_counterexample"
    if simplify(expression) == 0:
        return True, "symbolic"
    return None, "none"  # numbers agreeing at sample points never count as equality


def _is_rational_polynomial(expression: Expr) -> bool:
    """Whether the expression is a polynomial with rational coefficients (so its expanded form decides it)."""
    symbols = sorted(expression.free_symbols, key=sstr)
    if not symbols:
        return expression.is_Rational is True
    try:
        polynomial = Poly(expression, *symbols)
    except PolynomialError:
        return False
    return all(coefficient.is_Rational for coefficient in polynomial.coeffs())


def _has_counterexample(expression: Expr) -> bool:
    """Whether some sample point makes the expression clearly nonzero. This can only show a difference."""
    symbols = sorted(expression.free_symbols, key=sstr)
    for shift in range(len(SAMPLE_POINTS)):
        point = {name: SAMPLE_POINTS[(shift + index) % len(SAMPLE_POINTS)] for index, name in enumerate(symbols)}
        value = expression.xreplace(point)
        if value.free_symbols or value.has(S.ComplexInfinity, S.NaN):
            continue  # the point is outside the expression's domain
        try:
            magnitude = abs(complex(value.evalf(50)))
        except (TypeError, ValueError):
            continue
        if magnitude > ZERO_TOLERANCE:
            return True
        if not symbols:
            break  # a constant has only one value to look at
    return False


def _op_quadratic_coefficients(expression: Expr, variable: Symbol) -> tuple[Expr, Expr, Expr] | None:
    """(a, b, c) when the expression is a quadratic in the variable with numeric coefficients, else None."""
    try:
        polynomial = Poly(expression, variable)
    except PolynomialError:
        return None
    coefficients = tuple(polynomial.all_coeffs())
    if polynomial.degree() != 2 or any(coefficient.free_symbols for coefficient in coefficients):
        return None
    return coefficients[0], coefficients[1], coefficients[2]


_WORKER = BoundedWorker(
    {"solve": _op_solve, "is_zero": _op_is_zero, "quadratic_coefficients": _op_quadratic_coefficients}
)


def compute(name: str, *args: object) -> object:
    """Run an approved operation in the shared bounded worker; raises Undecided on timeout."""
    return _WORKER.run(name, *args)
