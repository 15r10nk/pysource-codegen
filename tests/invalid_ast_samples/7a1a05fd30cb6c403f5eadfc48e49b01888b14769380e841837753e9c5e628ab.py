import ast

tree = ast.parse('f(x=1, **values, y=2)')
tree.body[0].value.keywords[2].arg = "x"
