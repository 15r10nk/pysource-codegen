import ast

tree = ast.parse('from package import value')
tree.body[0].names[0].name = "__debug__"
