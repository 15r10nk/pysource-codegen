import ast

tree = ast.parse('def f(a=1, /, b=2, *args, c, d=3, **kwargs): pass')
tree.body[0].args.kwonlyargs[0].arg = 'args'
