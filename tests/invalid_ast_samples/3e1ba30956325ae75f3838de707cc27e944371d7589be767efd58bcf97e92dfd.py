import ast

tree = ast.parse("[a for a in b if (x := 1) for x in c]")
