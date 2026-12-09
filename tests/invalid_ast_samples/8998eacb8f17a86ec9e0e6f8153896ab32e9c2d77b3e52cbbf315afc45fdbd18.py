import ast

tree = ast.parse('f"{x:>10}"')
tree.body[0].value.values[0].format_spec.values[0].value = '{}'
