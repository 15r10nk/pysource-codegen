import ast

value = ast.Constant(value="\n'''")
field = ast.FormattedValue(
    value=ast.Constant(value=1), conversion=-1, format_spec=ast.JoinedStr(values=[value])
)
value = ast.JoinedStr(values=[field])
for _ in range(1):
    field = ast.FormattedValue(value=value, conversion=-1, format_spec=None)
    value = ast.JoinedStr(values=[field])
tree = ast.Module(body=[ast.Expr(value=value)], type_ignores=[])
