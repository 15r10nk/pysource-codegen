import ast

tree = ast.parse('raise')
tree.body[0].cause = ast.Constant(value=1)
