import ast

tree = ast.parse("a")
tree.body[0].value.id = "class"
