import ast

tree = ast.Module(body=[ast.Expr(value=ast.Constant(value='text', kind='invalid'))], type_ignores=[])
