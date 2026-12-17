import ast

tree = ast.parse("a")
del tree.body[0].value.ctx
