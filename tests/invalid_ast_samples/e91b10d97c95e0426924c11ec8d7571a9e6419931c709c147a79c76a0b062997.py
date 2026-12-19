import ast

tree = ast.parse('def f(*, a): pass')
tree.body[0].args.kw_defaults.append(ast.Constant(value=1))
