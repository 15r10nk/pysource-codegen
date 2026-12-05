import ast

tree = ast.Module(body=[ast.Expr(value=ast.Constant(value=123, kind='u'))], type_ignores=[])
