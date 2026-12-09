import ast

tree = ast.parse('def f(a: (lambda z: z), b=1): pass')
tree.body[0].args.args[1].arg = "a"
