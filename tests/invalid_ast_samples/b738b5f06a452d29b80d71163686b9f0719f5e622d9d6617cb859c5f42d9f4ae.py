import ast

tree = ast.parse('from package import value')
tree.body[0].is_lazy = None
