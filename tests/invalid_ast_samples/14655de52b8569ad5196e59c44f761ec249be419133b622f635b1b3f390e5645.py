import ast

tree = ast.parse('f(x=1)')
tree.body[0].value.keywords[0].arg = "__debug__"
