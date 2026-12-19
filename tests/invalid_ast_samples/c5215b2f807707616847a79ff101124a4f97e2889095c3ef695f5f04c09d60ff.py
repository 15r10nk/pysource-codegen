import ast

tree = ast.parse('x = 1')
tree.body[0].type_comment = "int"
