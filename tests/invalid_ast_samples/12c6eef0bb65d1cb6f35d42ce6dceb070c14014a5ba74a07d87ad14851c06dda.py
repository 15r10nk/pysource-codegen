import ast

tree = ast.parse('def f(x): pass')
tree.body[0].args.args[0].arg = "__debug__"
