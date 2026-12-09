import ast

tree = ast.parse('class C(x=1, **values, y=2): pass')
tree.body[0].keywords[2].arg = "x"
