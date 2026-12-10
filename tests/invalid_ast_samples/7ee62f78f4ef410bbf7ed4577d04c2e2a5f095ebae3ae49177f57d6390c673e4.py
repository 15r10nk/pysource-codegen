import ast

tree = ast.parse('f"{x:{width}{precision}}"')
tree.body[0].value.values[0].format_spec.values.insert(1, ast.Constant(value=""))
