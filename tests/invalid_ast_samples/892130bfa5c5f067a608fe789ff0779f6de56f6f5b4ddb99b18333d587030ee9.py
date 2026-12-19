import ast

tree = ast.parse('from . import value')
tree.body[0].level = 0
