import ast

tree = ast.parse("{1: 2}")
tree.body[0].value.values = None
