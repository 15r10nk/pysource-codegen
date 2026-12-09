import ast

tree = ast.parse('f"text{x}"')
tree.body[0].value.values[0].value = b"text"
