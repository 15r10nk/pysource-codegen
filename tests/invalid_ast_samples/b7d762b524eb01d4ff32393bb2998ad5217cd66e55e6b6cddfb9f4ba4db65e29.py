import ast

tree = ast.parse('class C(x=1, y=2): pass')
tree.body[0].keywords[1].arg = "x"
