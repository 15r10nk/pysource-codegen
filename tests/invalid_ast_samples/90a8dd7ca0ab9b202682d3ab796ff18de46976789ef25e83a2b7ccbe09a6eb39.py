import ast

tree = ast.parse('[*a, b] = values')
target = tree.body[0].targets[0]
target.elts[1] = ast.Starred(value=target.elts[1], ctx=ast.Store())
