import ast

tree = ast.parse('def f(a, b=2): pass')
tree.body[0].args.args[1].arg = "a"
