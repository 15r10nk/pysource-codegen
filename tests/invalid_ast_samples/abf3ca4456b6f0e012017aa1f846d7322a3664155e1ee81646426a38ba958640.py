import ast

tree = ast.Module(body=[ast.Expr(value=ast.Name(id=42, ctx=ast.Load()))], type_ignores=[])
