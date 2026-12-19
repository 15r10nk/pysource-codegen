import ast

tree = ast.parse('f"{x}right"')
tree.body[0].value.values[0] = ast.Constant(value="middle")
