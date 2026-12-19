import ast

tree = ast.parse("[a for x in b if [(x := 1) for y in z]]")
