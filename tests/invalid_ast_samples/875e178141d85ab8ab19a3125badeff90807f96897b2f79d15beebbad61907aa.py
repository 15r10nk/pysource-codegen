import ast

value = ast.Constant(value="x")
for _ in range(4):
    field = ast.FormattedValue(value=value, conversion=-1, format_spec=None)
    value = ast.JoinedStr(values=[field])
tree = ast.Module(body=[ast.Expr(value=value)], type_ignores=[])
