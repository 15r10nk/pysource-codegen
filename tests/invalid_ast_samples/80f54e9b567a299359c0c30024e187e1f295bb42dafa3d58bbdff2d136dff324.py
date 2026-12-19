import ast

tree = ast.parse('def f(x): pass')
tree.body[0].args.defaults = [ast.Constant(value=1), ast.Constant(value=2)]
