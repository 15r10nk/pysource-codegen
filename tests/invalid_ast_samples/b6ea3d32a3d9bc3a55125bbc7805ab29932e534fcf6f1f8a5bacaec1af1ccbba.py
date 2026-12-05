import ast

tree = ast.Module(body=[ast.Expr(value=ast.Attribute(value=ast.Name(id='value', ctx=ast.Load()), attr=None, ctx=ast.Load()))], type_ignores=[])
