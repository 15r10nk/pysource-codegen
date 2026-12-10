import ast

tree = ast.parse('f"{x:{width}tail}"')
tree.body[0].value.values[0].format_spec.values[-1].value = ""
