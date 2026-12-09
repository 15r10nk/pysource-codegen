import ast

tree = ast.parse('for *a, b in values: pass')
target = tree.body[0].target
target.elts[1] = ast.Starred(value=target.elts[1], ctx=ast.Store())
