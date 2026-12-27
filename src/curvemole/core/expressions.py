"""Restricted mathematical expressions for formulas and parameter links.

Expressions are interpreted from an AST. They are never passed to ``eval`` or
``exec``. Parameter links may use ``${curve.component.parameter}`` references.
"""

from __future__ import annotations

import ast
import math
import operator
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np

from curvemole.core.errors import ExpressionError
from curvemole.i18n import _

# Bounds apply to mathematical work, independently of the syntax whitelist.
MAX_EXPRESSION_CHARACTERS = 16_384
MAX_EXPRESSION_NODES = 2_048
MAX_EXPRESSION_DEPTH = 64
MAX_INTEGER_BITS = 4_096
MAX_ARRAY_ELEMENTS = 10_000_000
MAX_EVALUATION_ELEMENTS = 50_000_000

_REFERENCE = re.compile(r"\$\{([^{}]+)\}")


def formula_source(formula: str, target: str) -> str:
    """Strip an initial assignment without mistaking comparisons for '='."""
    source = str(formula).strip()
    assignment = re.match(r"^([A-Za-z][A-Za-z0-9_]*)\s*=(?!=)(.*)$", source, re.S)
    if assignment:
        if assignment[1].lower() != target.lower():
            raise ExpressionError(_("Formula assignment must target {target}.").format(target=target.upper()))
        source = assignment[2].strip()
    return source


def _erf(value):
    from scipy.special import erf
    return erf(value)


def _erfc(value):
    from scipy.special import erfc
    return erfc(value)


_FUNCTIONS = {
    "abs": np.abs,
    "sqrt": np.sqrt,
    "exp": np.exp,
    "log": np.log,
    "log10": np.log10,
    "sin": np.sin,
    "cos": np.cos,
    "tan": np.tan,
    "arcsin": np.arcsin,
    "arccos": np.arccos,
    "arctan": np.arctan,
    "sinh": np.sinh,
    "cosh": np.cosh,
    "tanh": np.tanh,
    "erf": _erf,
    "erfc": _erfc,
    "minimum": np.minimum,
    "maximum": np.maximum,
    "clip": np.clip,
    "where": np.where,
    "heaviside": np.heaviside,
}

# Accepted number of arguments. NumPy functions would take one more, ``out``, and
# overwrite it with the result: ``minimum(x, 2, y)`` used to destroy ``y``.
_ARGUMENT_COUNTS = {name: 1 for name in _FUNCTIONS} | {
    "minimum": 2, "maximum": 2, "heaviside": 2, "clip": 3, "where": 3,
}


def _argument_count_error(name: str, given: int) -> ExpressionError:
    return ExpressionError(_("{function}() takes {expected} argument(s), not {given}.").format(
        function=name, expected=_ARGUMENT_COUNTS[name], given=given))


_CONSTANTS = {"pi": math.pi, "e": math.e, "inf": math.inf}
_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
}
_UNARYOPS = {ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Not: np.logical_not}
_CMPOPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


@dataclass(frozen=True, slots=True)
class SafeExpression:
    """A validated expression and its explicit parameter references."""

    source: str
    _tree: ast.Expression
    _references: tuple[tuple[str, str], ...]

    @classmethod
    @lru_cache(maxsize=2048)
    def compile(cls, source: str) -> SafeExpression:
        if not source or not source.strip():
            raise ExpressionError(_("Expression is empty."))
        if len(source) > MAX_EXPRESSION_CHARACTERS:
            raise ExpressionError(_("Expression exceeds the source-size limit."))
        references: list[tuple[str, str]] = []

        def replace(match: re.Match[str]) -> str:
            name = f"__ref_{len(references)}"
            path = match.group(1).strip()
            if not path:
                raise ExpressionError(_("An empty ${...} parameter reference was found."))
            references.append((name, path))
            return name

        rewritten = _REFERENCE.sub(replace, source)
        try:
            tree = ast.parse(rewritten, mode="eval")
        except (RecursionError, MemoryError) as exc:
            # CPython reports a too deeply nested source as MemoryError
            # ("Parser stack overflowed").
            raise ExpressionError(_("Expression exceeds the parser complexity limit.")) from exc
        except SyntaxError as exc:
            raise ExpressionError(_("Invalid expression at column {column}: {error}").format(
                column=exc.offset, error=exc.msg)) from exc
        pending = [(tree, 0)]
        count = 0
        while pending:
            node, depth = pending.pop()
            count += 1
            if count > MAX_EXPRESSION_NODES or depth > MAX_EXPRESSION_DEPTH:
                raise ExpressionError(_("Expression exceeds the complexity limit."))
            pending.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
        _Validator().visit(tree)
        return cls(source=source, _tree=tree, _references=tuple(references))

    @property
    def references(self) -> tuple[str, ...]:
        return tuple(path for _name, path in self._references)

    @property
    def variables(self) -> tuple[str, ...]:
        names = {
            node.id
            for node in ast.walk(self._tree)
            if isinstance(node, ast.Name)
            and node.id not in _FUNCTIONS
            and node.id not in _CONSTANTS
            and not node.id.startswith("__ref_")
        }
        return tuple(sorted(names))

    def check_argument_counts(self) -> None:
        """Reject a call with too many or too few arguments.

        For new formulas only: a saved project may contain such a formula and
        must still open (see ``_Interpreter.visit_Call``).
        """
        for node in ast.walk(self._tree):
            if isinstance(node, ast.Call) and len(node.args) != _ARGUMENT_COUNTS[node.func.id]:
                raise _argument_count_error(node.func.id, len(node.args))

    def affine_reference(self) -> tuple[str, float, float] | None:
        """Recognize a * source + b exactly, without probing nonlinear expressions."""
        paths = set(self.references)
        if len(paths) != 1:
            return None

        def coefficients(node):
            if isinstance(node, ast.Constant):
                return 0., float(node.value)
            if isinstance(node, ast.Name):
                if node.id in _CONSTANTS:
                    return 0., _CONSTANTS[node.id]
                if node.id.startswith("__ref_"):
                    return 1., 0.
            if isinstance(node, ast.UnaryOp) and type(node.op) in (ast.UAdd, ast.USub):
                a, b = coefficients(node.operand)
                return (-a, -b) if isinstance(node.op, ast.USub) else (a, b)
            if isinstance(node, ast.BinOp):
                a, b = coefficients(node.left)
                c, d = coefficients(node.right)
                if isinstance(node.op, ast.Add):
                    return a + c, b + d
                if isinstance(node.op, ast.Sub):
                    return a - c, b - d
                if isinstance(node.op, ast.Mult) and (a == 0 or c == 0):
                    return a * d + b * c, b * d
                if isinstance(node.op, ast.Div) and c == 0:
                    return a / d, b / d
            raise ValueError

        try:
            slope, intercept = coefficients(self._tree.body)
        except (TypeError, ValueError, ArithmeticError):
            return None
        return (paths.pop(), slope, intercept) if all(map(math.isfinite, (slope, intercept))) else None

    def evaluate(
        self,
        variables: Mapping[str, Any] | None = None,
        references: Mapping[str, Any] | None = None,
        *,
        recorded_step: bool = False,
    ) -> Any:
        """Value of the expression.

        ``recorded_step`` is for the transformations of a curve, which must give the
        data they were recorded with: before version 1.7.2, a surplus array argument
        was overwritten with the result of the call, and later terms or columns used
        it. New formulas cannot have one (see :meth:`check_argument_counts`).
        """
        environment: dict[str, Any] = dict(_CONSTANTS)
        environment.update(variables or {})
        reference_values = references or {}
        for internal, path in self._references:
            if path not in reference_values:
                raise ExpressionError(_("Unknown parameter reference: {path}").format(path=path))
            environment[internal] = reference_values[path]
        try:
            return _Interpreter(environment, numpy_out=recorded_step).visit(self._tree.body)
        except ExpressionError:
            raise
        except Exception as exc:
            raise ExpressionError(_("Expression failed: {error}").format(error=exc)) from exc


class _Validator(ast.NodeVisitor):
    _allowed = (
        ast.Expression,
        ast.Constant,
        ast.Name,
        ast.Load,
        ast.BinOp,
        ast.UnaryOp,
        ast.Call,
        ast.IfExp,
        ast.Compare,
        ast.BoolOp,
        *tuple(_BINOPS),
        *tuple(_UNARYOPS),
        *tuple(_CMPOPS),
        ast.And,
        ast.Or,
    )

    def generic_visit(self, node: ast.AST) -> None:
        if not isinstance(node, self._allowed):
            raise ExpressionError(_("Unsupported or unsafe syntax: {syntax}").format(
                syntax=type(node).__name__))
        super().generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
            raise ExpressionError(_("Only documented mathematical functions may be called."))
        if node.keywords:
            raise ExpressionError(_("Keyword arguments are not supported in formulas."))
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if not isinstance(node.value, (int, float, bool)):
            raise ExpressionError(_("Only numeric and boolean constants are allowed."))
        if isinstance(node.value, int) and node.value.bit_length() > MAX_INTEGER_BITS:
            raise ExpressionError(_("Integer constant exceeds the arithmetic-size limit."))


class _Interpreter(ast.NodeVisitor):
    def __init__(self, environment: Mapping[str, Any], *, numpy_out: bool = False) -> None:
        self.environment = environment
        self.numpy_out = numpy_out
        self.remaining_elements = MAX_EVALUATION_ELEMENTS

    def visit(self, node):
        value = super().visit(node)
        if isinstance(value, complex):
            # Formulas are real-valued. Python's ``(-1) ** 0.5`` is complex; a
            # later float conversion would keep only the real part (6e-17), so
            # follow NumPy instead: a non-real result is NaN.
            value = float(value.real) if value.imag == 0 else math.nan
        if isinstance(value, int) and value.bit_length() > MAX_INTEGER_BITS:
            raise ExpressionError(_("Integer result exceeds the arithmetic-size limit."))
        if isinstance(value, np.ndarray):
            if value.dtype.hasobject or value.size > MAX_ARRAY_ELEMENTS:
                raise ExpressionError(_("Expression array exceeds the supported numeric-size limit."))
            self.remaining_elements -= value.size
            if self.remaining_elements < 0:
                raise ExpressionError(_("Expression exceeds the evaluation-work limit."))
        return value

    def _check_broadcast(self, values):
        try:
            shape = np.broadcast_shapes(*(np.shape(v) for v in values))
        except ValueError as exc:
            raise ExpressionError(_("Incompatible expression shapes: {error}").format(error=exc)) from exc
        if math.prod(shape) > MAX_ARRAY_ELEMENTS:
            raise ExpressionError(_("Expression broadcast exceeds the array-size limit."))

    def visit_Name(self, node: ast.Name) -> Any:
        if node.id in self.environment:
            return self.environment[node.id]
        if node.id in _FUNCTIONS:
            return _FUNCTIONS[node.id]
        raise ExpressionError(_("Unknown symbol: {symbol}").format(symbol=node.id))

    def visit_Constant(self, node: ast.Constant) -> Any:
        return node.value

    def visit_BinOp(self, node: ast.BinOp) -> Any:
        operation = _BINOPS.get(type(node.op))
        if operation is None:
            raise ExpressionError(_("Unsupported operator: {operator}").format(
                operator=type(node.op).__name__))
        left, right = self.visit(node.left), self.visit(node.right)
        self._check_broadcast([left, right])
        if (isinstance(node.op, ast.Pow) and isinstance(left, int) and isinstance(right, int)
                and right > 0 and abs(left) > 1
                and (abs(left).bit_length() - 1) * right > MAX_INTEGER_BITS):
            raise ExpressionError(_("Power exceeds the arithmetic-size limit."))
        try:
            return operation(left, right)
        except (ZeroDivisionError, OverflowError):
            # Python scalars raise where the same operation on arrays gives
            # inf/NaN (1/a with a == 0, 10.0**400): follow NumPy, so a fit can
            # treat the point as undefined instead of aborting.
            with np.errstate(all="ignore"):
                return operation(np.float64(left), np.float64(right))

    def visit_UnaryOp(self, node: ast.UnaryOp) -> Any:
        operation = _UNARYOPS.get(type(node.op))
        if operation is None:
            raise ExpressionError(_("Unsupported unary operator: {operator}").format(
                operator=type(node.op).__name__))
        return operation(self.visit(node.operand))

    def visit_Call(self, node: ast.Call) -> Any:
        function = _FUNCTIONS[node.func.id]
        values = [self.visit(argument) for argument in node.args]
        self._check_broadcast(values)
        expected = _ARGUMENT_COUNTS[node.func.id]
        if len(values) == expected + 1 and isinstance(values[-1], np.ndarray):
            if self.numpy_out:
                return function(*values[:-1], out=values[-1])
            # A saved formula whose surplus argument NumPy took for ``out``. Its
            # value never depended on that argument: keep the value, not the
            # overwriting of the caller's data.
            values.pop()
        if len(values) > expected:
            raise _argument_count_error(node.func.id, len(values))
        return function(*values)

    def visit_Compare(self, node: ast.Compare) -> Any:
        left = self.visit(node.left)
        result: Any = True
        for operation_node, comparator in zip(node.ops, node.comparators, strict=True):
            operation = _CMPOPS[type(operation_node)]
            right = self.visit(comparator)
            self._check_broadcast([result, left, right])
            result = np.logical_and(result, operation(left, right))
            left = right
        return result

    def visit_BoolOp(self, node: ast.BoolOp) -> Any:
        operation = np.logical_and if isinstance(node.op, ast.And) else np.logical_or
        values = [self.visit(value) for value in node.values]
        result = values[0]
        for value in values[1:]:
            self._check_broadcast([result, value])
            result = operation(result, value)
        return result

    def visit_IfExp(self, node: ast.IfExp) -> Any:
        condition = self.visit(node.test)
        if np.ndim(condition):
            values = [condition, self.visit(node.body), self.visit(node.orelse)]
            self._check_broadcast(values)
            return np.where(*values)
        return self.visit(node.body) if bool(condition) else self.visit(node.orelse)

    def generic_visit(self, node: ast.AST) -> Any:
        raise ExpressionError(_("Unsupported expression node: {node}").format(node=type(node).__name__))


def expression_parameters(source: str, *, independent: str = "x") -> tuple[str, ...]:
    """Return formula parameter names, excluding x, functions, and constants."""

    expression = SafeExpression.compile(source)
    return tuple(name for name in expression.variables if name != independent)
