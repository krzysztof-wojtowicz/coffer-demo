"""Safe arithmetic for the advisor's calculator: exact Decimal, no names, no calls."""

import ast
import operator
import re
from collections.abc import Callable
from decimal import Decimal, DecimalException

from coffer.core.money import quantize

MAX_LENGTH = 200
MAX_EXPONENT = Decimal(1000)

_BINARY: dict[type[ast.operator], Callable[[Decimal, Decimal], Decimal]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
# "20%" means 20/100; a binary "%" (modulo) is deliberately not supported.
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def evaluate(expression: str) -> Decimal:
    """Value of `+ - * / **`, parentheses, unary minus and `n%`, rounded to 2 places.

    Raises ValueError for anything else (names, calls, too long, too large).
    """
    if len(expression) > MAX_LENGTH:
        raise ValueError("Wyrażenie jest za długie")
    text = _PERCENT.sub(r"(\1/100)", expression.strip().replace(",", ".").replace(" ", " "))
    try:
        tree = ast.parse(text, mode="eval")
        return quantize(_eval(tree.body, text))
    except (SyntaxError, DecimalException, ArithmeticError) as exc:
        raise ValueError("Nieprawidłowe wyrażenie") from exc


def _eval(node: ast.expr, source: str) -> Decimal:
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        segment = ast.get_source_segment(source, node)  # the literal text: floats lose precision
        return Decimal(segment or "")
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        value = _eval(node.operand, source)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp):
        left, right = _eval(node.left, source), _eval(node.right, source)
        if isinstance(node.op, ast.Pow):
            if abs(right) > MAX_EXPONENT:
                raise ValueError("Wykładnik jest za duży")
            return left**right
        op = _BINARY.get(type(node.op))
        if op is not None:
            return op(left, right)
    raise ValueError("Niedozwolone wyrażenie")
