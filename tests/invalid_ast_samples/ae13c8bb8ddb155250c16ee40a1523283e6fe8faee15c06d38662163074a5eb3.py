import ast

tree = ast.parse('f"{x:before{width}after}"')
tree.body[0].value.values[0].format_spec.values[1] = ast.Constant(value="middle")
