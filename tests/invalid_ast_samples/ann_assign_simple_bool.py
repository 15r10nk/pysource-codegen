import ast

tree = ast.parse("name: int")
tree.body[0].simple = True
