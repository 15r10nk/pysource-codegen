import ast

tree = ast.parse('def f(): pass')
tree.body[0].name = "__debug__"
