# Lambda annotations have no source syntax, even with a valid comprehension.
from ast import Constant, Expr, Lambda, Module, arg, arguments, parse

annotation = parse("[(x := 1) for y in z]", mode="eval").body
params = arguments(
    posonlyargs=[],
    args=[arg(arg="a", annotation=annotation)],
    kwonlyargs=[],
    kw_defaults=[],
    defaults=[],
)
tree = Module(body=[Expr(value=Lambda(args=params, body=Constant(value=0)))], type_ignores=[])
