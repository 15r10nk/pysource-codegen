import ast

tree = ast.parse('x = 1')
tree.body[0].targets[0].ctx = ast.Load()
