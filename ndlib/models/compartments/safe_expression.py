"""Restricted evaluator for NDQL expressions.

Expressions are parsed with :mod:`ast` and interpreted node by node: Python's
``eval`` is never called, and anything not explicitly listed here is rejected.
"""
import ast
import math
import operator

import numpy as np

MAX_LENGTH = 1000
MAX_EXPONENT = 1000
MAX_SEQUENCE = 1000000


class UnsafeExpressionError(ValueError):
    pass


def clamp(value, minimum=0.0, maximum=1.0):
    return min(max(value, minimum), maximum)


HELPERS = {f.__name__: f for f in (abs, min, max, sum, len, sorted, round, float, int, bool, any, all, clamp)}

_NP = (
    "abs sqrt exp log log2 log10 power clip minimum maximum min max sum mean median std var "
    "floor ceil round sign tanh sin cos dot array average count_nonzero isnan"
).split()
MODULES = {
    "math": {n: getattr(math, n) for n in dir(math) if not n.startswith("_") and n not in {"factorial", "comb", "perm"}},
    "np": dict({n: getattr(np, n) for n in _NP}, pi=np.pi, e=np.e, inf=np.inf, nan=np.nan),
}
MODULES["np.random"] = {n: getattr(np.random, n) for n in ("random", "random_sample", "uniform", "normal")}
_METHODS = {"get", "keys", "values", "items"}


def _pow(a, b):
    if np.any(np.abs(b) > MAX_EXPONENT):
        raise ValueError("exponent too large")
    return operator.pow(a, b)


def _mult(a, b):
    for seq, n in ((a, b), (b, a)):
        if isinstance(seq, (str, list, tuple)) and isinstance(n, int) and len(seq) * n > MAX_SEQUENCE:
            raise ValueError("sequence too large")
    return operator.mul(a, b)


def _mod(a, b):
    if isinstance(a, str):
        raise ValueError("string formatting is not allowed")
    return operator.mod(a, b)


BIN_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: _mult, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: _mod, ast.Pow: _pow,
    ast.BitAnd: operator.and_, ast.BitOr: operator.or_,
}
UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Not: operator.not_, ast.Invert: operator.invert}
CMP_OPS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Is: operator.is_, ast.IsNot: operator.is_not,
    ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b,
}
_ALLOWED = (
    ast.Expression, ast.Constant, ast.Name, ast.Load, ast.Store, ast.BinOp, ast.UnaryOp, ast.BoolOp,
    ast.And, ast.Or, ast.Compare, ast.IfExp, ast.Call, ast.keyword, ast.Attribute, ast.Subscript,
    ast.Slice, ast.List, ast.Tuple, ast.Set, ast.Dict, ast.ListComp, ast.GeneratorExp, ast.comprehension,
) + tuple(BIN_OPS) + tuple(UNARY_OPS) + tuple(CMP_OPS)


def _module_name(node):
    if isinstance(node, ast.Name) and node.id in MODULES:
        return node.id
    if isinstance(node, ast.Attribute) and node.attr == "random" and _module_name(node.value) == "np":
        return "np.random"
    return None


def parse_expression(expression):
    """Parse and statically validate. SyntaxError for non-Python text."""
    text = str(expression).strip()
    if len(text) > MAX_LENGTH:
        raise UnsafeExpressionError("expression too long")
    tree = ast.parse(text, mode="eval")
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise UnsafeExpressionError("'%s' is not allowed" % type(node).__name__)
        name = getattr(node, "id", None) or getattr(node, "attr", None)
        if name and name.startswith("_"):
            raise UnsafeExpressionError("name '%s' is not allowed" % name)
        if isinstance(node, ast.Attribute):
            module = _module_name(node.value)
            if module:
                if node.attr not in MODULES[module] and not (module == "np" and node.attr == "random"):
                    raise UnsafeExpressionError("'%s.%s' is not allowed" % (module, node.attr))
            elif not (node.attr in _METHODS and id(node) in called):
                raise UnsafeExpressionError("attribute '%s' is not allowed" % node.attr)
        if isinstance(node, ast.Call) and not (
            isinstance(node.func, ast.Attribute) or (isinstance(node.func, ast.Name) and node.func.id in HELPERS)
        ):
            raise UnsafeExpressionError("only the built-in helper functions can be called")
        if isinstance(node, ast.keyword) and node.arg in (None, "out"):
            raise UnsafeExpressionError("this keyword argument is not allowed")
        if isinstance(node, ast.comprehension) and not isinstance(node.target, ast.Name):
            raise UnsafeExpressionError("only simple loop variables are allowed")
    return tree


def _eval(node, scope):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in scope:
            return scope[node.id]
        raise NameError(node.id)
    if isinstance(node, ast.BinOp):
        return BIN_OPS[type(node.op)](_eval(node.left, scope), _eval(node.right, scope))
    if isinstance(node, ast.UnaryOp):
        return UNARY_OPS[type(node.op)](_eval(node.operand, scope))
    if isinstance(node, ast.BoolOp):
        for child in node.values:
            value = _eval(child, scope)
            if bool(value) == isinstance(node.op, ast.Or):
                break
        return value
    if isinstance(node, ast.Compare):
        left = _eval(node.left, scope)
        result = True
        for op, right_node in zip(node.ops, node.comparators):
            right = _eval(right_node, scope)
            result = CMP_OPS[type(op)](left, right)
            if not result:
                break
            left = right
        return result
    if isinstance(node, ast.IfExp):
        return _eval(node.body if _eval(node.test, scope) else node.orelse, scope)
    if isinstance(node, ast.Attribute):
        module = _module_name(node.value)
        return MODULES[module][node.attr]
    if isinstance(node, ast.Call):
        args = [_eval(a, scope) for a in node.args]
        kwargs = {k.arg: _eval(k.value, scope) for k in node.keywords}
        func = node.func
        if isinstance(func, ast.Name):
            return HELPERS[func.id](*args, **kwargs)
        if _module_name(func.value):
            return _eval(func, scope)(*args, **kwargs)
        target = _eval(func.value, scope)
        if not isinstance(target, dict):
            raise TypeError("methods are only available on dictionaries")
        return getattr(target, func.attr)(*args, **kwargs)
    if isinstance(node, ast.Subscript):
        return _eval(node.value, scope)[_eval(node.slice, scope)]
    if isinstance(node, ast.Slice):
        return slice(*(None if n is None else _eval(n, scope) for n in (node.lower, node.upper, node.step)))
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        kind = {ast.List: list, ast.Tuple: tuple, ast.Set: set}[type(node)]
        return kind(_eval(e, scope) for e in node.elts)
    if isinstance(node, ast.Dict):
        return {_eval(k, scope): _eval(v, scope) for k, v in zip(node.keys, node.values)}
    if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
        out = []
        _comprehend(node, 0, dict(scope), out)
        return out
    raise UnsafeExpressionError("'%s' is not allowed" % type(node).__name__)


def _comprehend(node, depth, scope, out):
    if depth == len(node.generators):
        out.append(_eval(node.elt, scope))
        if len(out) > MAX_SEQUENCE:
            raise ValueError("sequence too large")
        return
    generator = node.generators[depth]
    for item in _eval(generator.iter, scope):
        scope[generator.target.id] = item
        if all(_eval(cond, scope) for cond in generator.ifs):
            _comprehend(node, depth + 1, scope, out)


def evaluate(expression, context):
    return _eval(parse_expression(expression).body, context)
