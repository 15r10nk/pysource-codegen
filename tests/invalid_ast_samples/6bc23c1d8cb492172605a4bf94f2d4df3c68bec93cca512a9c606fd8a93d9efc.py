import ast

tree = ast.parse("{}")
del tree.body[0].value.values
