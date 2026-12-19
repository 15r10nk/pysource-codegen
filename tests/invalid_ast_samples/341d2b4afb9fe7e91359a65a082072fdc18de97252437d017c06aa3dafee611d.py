import ast

tree = ast.parse("from m import a")
tree.body[0].names[0].name = "a.b"
