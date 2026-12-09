import ast

tree = ast.parse('f(x=g(x=1), y=2)')
tree.body[0].value.keywords[1].arg = "x"
