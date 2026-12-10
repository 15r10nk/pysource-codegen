import ast

tree = ast.parse('f"left{x}right"')
tree.body[0].value.values[1] = ast.Constant(value="middle")
