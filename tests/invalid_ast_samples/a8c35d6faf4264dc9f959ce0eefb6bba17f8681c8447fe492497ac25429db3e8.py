import ast

tree = ast.parse('class C(x=g(x=1), y=2): pass')
tree.body[0].keywords[1].arg = "x"
