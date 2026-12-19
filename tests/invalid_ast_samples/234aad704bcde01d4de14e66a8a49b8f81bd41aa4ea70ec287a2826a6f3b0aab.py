import ast

tree = ast.parse('del x')
tree.body[0].targets[0].id = "__debug__"
