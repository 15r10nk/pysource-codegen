import ast

tree = ast.parse('[value for value in values]')
tree.body[0].value.generators[0].is_async = None
