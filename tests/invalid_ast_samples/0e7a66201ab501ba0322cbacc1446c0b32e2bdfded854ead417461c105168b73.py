import ast

value = ast.Constant(value='\'\'\'"""')
field = ast.FormattedValue(value=value, conversion=-1, format_spec=None)
tree = ast.Module(body=[ast.Expr(value=ast.JoinedStr(values=[field]))], type_ignores=[])
