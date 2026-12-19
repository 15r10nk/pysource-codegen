import ast

tree = ast.parse('x')
tree.body[0].value.ctx = ast.Store()
