import ast

tree = ast.parse('*a, (b, *c), d = values')
target = tree.body[0].targets[0]
target.elts[2] = ast.Starred(value=target.elts[2], ctx=ast.Store())
