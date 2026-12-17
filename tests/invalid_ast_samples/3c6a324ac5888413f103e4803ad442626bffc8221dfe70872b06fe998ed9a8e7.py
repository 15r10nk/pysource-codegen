import ast

tree = ast.parse("a, *b = c")
tree.body[0].targets[0].elts[1].value.ctx = ast.Load()
