import ast

tree = ast.parse('x = 1')
tree.body[0].targets[0].id = "__debug__"
