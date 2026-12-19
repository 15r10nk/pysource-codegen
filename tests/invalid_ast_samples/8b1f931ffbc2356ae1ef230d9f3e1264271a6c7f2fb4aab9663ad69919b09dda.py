import ast

tree = ast.parse('del obj.x')
tree.body[0].targets[0].attr = "__debug__"
