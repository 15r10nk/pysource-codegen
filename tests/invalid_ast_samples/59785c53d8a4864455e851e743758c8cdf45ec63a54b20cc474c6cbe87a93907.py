import ast

tree = ast.parse("from x import a as b")
tree.body[0].names[0].name = "*"
