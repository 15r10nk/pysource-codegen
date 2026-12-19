import ast

tree = ast.parse('f"{f\'text\'}"')
tree.body[0].value.values[0].value.values[0].value = "\\"
