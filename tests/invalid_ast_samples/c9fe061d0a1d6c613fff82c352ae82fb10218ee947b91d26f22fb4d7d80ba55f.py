import ast

tree = ast.parse('obj.x = 1')
tree.body[0].targets[0].value.ctx = ast.Store()
