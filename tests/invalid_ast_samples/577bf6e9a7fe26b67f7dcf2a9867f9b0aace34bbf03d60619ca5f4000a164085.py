import ast

tree = ast.parse('f"{x}"')
tree.body[0].value.values[0].value = ast.Constant(value=b'plain')
