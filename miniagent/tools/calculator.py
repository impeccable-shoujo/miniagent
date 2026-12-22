"""calculator：AST 白名单安全求值，不使用 eval。"""

from __future__ import annotations

import ast
import math
import operator

from ..errors import ToolError
from . import ToolContext, ToolRegistry, ToolSpec

DESCRIPTION = "计算数学表达式，支持 + - * / // % **、括号与 sqrt/abs/round/min/max/pow/floor/ceil 等函数"
PARAMETERS = {
    "type": "object",
    "properties": {
        "expression": {"type": "string", "minLength": 1, "maxLength": 200},
    },
    "required": ["expression"],
}

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_FUNCS = {
    "sqrt": math.sqrt,
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "pow": pow,
    "floor": math.floor,
    "ceil": math.ceil,
}
_CONSTS = {"pi": math.pi, "e": math.e}


def _eval(node: ast.AST):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ToolError("只支持数字常量")
        return node.value
    if isinstance(node, ast.Name):
        if node.id in _CONSTS:
            return _CONSTS[node.id]
        raise ToolError(f"不支持的名称: {node.id}")
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.UAdd):
            return +_eval(node.operand)
        if isinstance(node.op, ast.USub):
            return -_eval(node.operand)
        raise ToolError("不支持的一元运算")
    if isinstance(node, ast.BinOp):
        left = _eval(node.left)
        right = _eval(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 100 or abs(left) > 1e6):
            raise ToolError("指数或底数过大，已拒绝计算")
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
            raise ToolError("除数不能为 0")
        if isinstance(node.op, ast.Pow) and left == 0 and right < 0:
            raise ToolError("除数不能为 0")
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise ToolError("不支持的运算符")
        try:
            return op(left, right)
        except (ZeroDivisionError, OverflowError, ValueError) as exc:
            raise ToolError(f"计算失败: {exc}") from exc
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCS:
            raise ToolError("不支持的函数调用")
        if node.keywords:
            raise ToolError("函数不支持关键字参数")
        args = [_eval(arg) for arg in node.args]
        if not args:
            raise ToolError("函数缺少参数")
        if node.func.id == "pow" and len(args) >= 2 and (abs(args[1]) > 100 or abs(args[0]) > 1e6):
            raise ToolError("指数或底数过大，已拒绝计算")
        try:
            return _FUNCS[node.func.id](*args)
        except (ValueError, TypeError, OverflowError, ZeroDivisionError) as exc:
            raise ToolError(f"函数计算失败: {exc}") from exc
    raise ToolError("表达式包含不允许的语法")


def run(args: dict, ctx: ToolContext) -> dict:
    expression = args["expression"].strip()
    if not expression:
        raise ToolError("表达式不能为空")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ToolError(f"表达式语法错误: {exc.msg}") from exc
    result = _eval(tree)
    if isinstance(result, complex) or not isinstance(result, (int, float)):
        raise ToolError("结果不是实数，无法计算")
    if isinstance(result, float):
        if not math.isfinite(result):
            raise ToolError("结果超出可表示范围")
        if result.is_integer() and abs(result) < 1e15:
            result = int(result)
    return {"expression": expression, "result": result}


def register(registry: ToolRegistry) -> None:
    registry.register(ToolSpec("calculator", DESCRIPTION, PARAMETERS, run))
