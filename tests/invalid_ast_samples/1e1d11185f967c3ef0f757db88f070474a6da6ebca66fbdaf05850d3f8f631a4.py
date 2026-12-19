import ast

tree = ast.parse('def function(value): pass')
tree.body[0].args.args[0].arg = None
