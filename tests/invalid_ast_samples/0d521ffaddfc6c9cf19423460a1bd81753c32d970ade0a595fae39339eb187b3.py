import ast

tree = ast.parse('def f(*, a, b=2): pass')
tree.body[0].args.kwonlyargs[1].arg = "a"
