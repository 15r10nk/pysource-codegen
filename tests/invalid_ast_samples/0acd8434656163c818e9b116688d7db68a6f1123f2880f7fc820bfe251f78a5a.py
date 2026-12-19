import ast

tree = ast.parse('try:\n    pass\nfinally:\n    pass')
tree.body[0].orelse = [ast.Pass()]
