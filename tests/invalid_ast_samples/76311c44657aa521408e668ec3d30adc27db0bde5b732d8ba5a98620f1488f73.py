import ast

tree = ast.Module(body=[ast.Expr(value=ast.Call(func=ast.Name(id='function', ctx=ast.Load()), args=[], keywords=[ast.keyword(arg=None, value=ast.Name(id='values', ctx=ast.Load()))]))], type_ignores=[])
