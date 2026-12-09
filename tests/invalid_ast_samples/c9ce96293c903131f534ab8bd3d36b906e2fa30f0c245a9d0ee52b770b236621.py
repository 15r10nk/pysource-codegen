import ast

tree = ast.parse('async def f(x, /, *, y): pass')
tree.body[0].args.defaults = [ast.Constant(value=1), ast.Constant(value=2)]
