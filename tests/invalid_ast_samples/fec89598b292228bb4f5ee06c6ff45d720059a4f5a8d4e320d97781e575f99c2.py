import ast

tree = ast.parse('*(*a, b), c = values')
target = tree.body[0].targets[0].elts[0].value
target.elts[1] = ast.Starred(value=target.elts[1], ctx=ast.Store())
