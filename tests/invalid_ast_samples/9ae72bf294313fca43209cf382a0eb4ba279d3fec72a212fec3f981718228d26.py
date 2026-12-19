import ast

tree = ast.parse('obj.x: int')
tree.body[0].simple = 1
