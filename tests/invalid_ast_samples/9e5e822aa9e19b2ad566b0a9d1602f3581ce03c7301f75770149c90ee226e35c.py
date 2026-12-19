import ast

tree = ast.parse('lambda x: x')
tree.body[0].value.args.defaults = [ast.Constant(value=1), ast.Constant(value=2)]
