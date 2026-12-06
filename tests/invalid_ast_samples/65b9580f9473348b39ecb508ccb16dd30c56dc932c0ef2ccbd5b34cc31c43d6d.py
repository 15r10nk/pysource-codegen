import ast

tree = ast.parse('import package')
tree.body[0].is_lazy = None
