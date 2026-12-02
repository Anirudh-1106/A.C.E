"""Exact arithmetic without eval(): a whitelisted AST interpreter with
resource limits (no attribute access, no names except constants and functions)."""

from __future__ import annotations

import ast
import math
import operator

from pydantic import BaseModel, Field

from app.tools.base import READ_ONLY, Tool, ToolResult

_BIN = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS = {
    "sqrt": math.sqrt, "cbrt": lambda x: math.copysign(abs(x) ** (1 / 3), x), "abs": abs, "round": round,
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "log": math.log, "log10": math.log10, "log2": math.log2, "exp": math.exp, "floor": math.floor, "ceil": math.ceil,
    "radians": math.radians, "degrees": math.degrees, "factorial": math.factorial, "min": min, "max": max,
}
_CONSTS = {"pi": math.pi, "e": math.e, "tau": math.tau}
MAX_ABS = 1e100
MAX_LEN = 200


class CalcError(ValueError):
    pass


def _check(v):
    if isinstance(v, (int, float)) and abs(v) > MAX_ABS:
        raise CalcError("result too large")
    return v


def _eval(node: ast.AST):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONSTS:
        return _CONSTS[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 1000 or (abs(left) > 1e6 and abs(right) > 20)):
            raise CalcError("exponent too large")
        return _check(_BIN[type(node.op)](left, right))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
        args = [_eval(a) for a in node.args]
        if node.func.id == "factorial" and (not args or args[0] > 170):
            raise CalcError("factorial argument too large")
        return _check(_FUNCS[node.func.id](*args))
    raise CalcError(f"unsupported expression element: {type(node).__name__}")


def safe_calculate(expression: str) -> float | int:
    expr = expression.strip().replace("^", "**").replace("×", "*").replace("÷", "/")
    if len(expr) > MAX_LEN:
        raise CalcError("expression too long")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise CalcError("invalid expression") from e
    try:
        return _eval(tree)
    except ZeroDivisionError as e:
        raise CalcError("division by zero") from e
    except (OverflowError, ValueError, TypeError) as e:
        raise CalcError(str(e) or type(e).__name__) from e


class CalcArgs(BaseModel):
    expression: str = Field(description="Arithmetic expression, e.g. '1234 * 5678 + 91' or 'sqrt(2) * pi'")


async def _handler(args: CalcArgs, _ctx) -> ToolResult:
    try:
        value = safe_calculate(args.expression)
    except CalcError as e:
        return ToolResult.fail(f"Could not calculate '{args.expression}': {e}")
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        value = int(value)
    shown = f"{value:.10g}" if isinstance(value, float) else str(value)
    return ToolResult(ok=True, content=f"{args.expression} = {shown}", data={"expression": args.expression, "value": shown})


calculator = Tool(
    name="calculate",
    description="Evaluate an arithmetic expression exactly. Use for any non-trivial math instead of mental arithmetic.",
    args_model=CalcArgs,
    handler=_handler,  # type: ignore[arg-type]
    risk=READ_ONLY,
    summarize=lambda a: f"Calculate {a.expression}",  # type: ignore[attr-defined]
)
