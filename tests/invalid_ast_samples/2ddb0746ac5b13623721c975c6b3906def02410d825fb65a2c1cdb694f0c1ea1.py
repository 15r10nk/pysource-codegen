import ast

tree = ast.parse('f"{value}"')
tree.body[0].value.values[0].conversion = None
