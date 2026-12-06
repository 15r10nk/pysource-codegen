import ast

tree = ast.parse('class C: pass')
tree.body[0].name = "__debug__"
