import ast

tree = ast.parse('x: int')
tree.body[0].simple = 2
