import ast

tree = ast.parse('def function(value): pass')
tree.body[0].name = None
