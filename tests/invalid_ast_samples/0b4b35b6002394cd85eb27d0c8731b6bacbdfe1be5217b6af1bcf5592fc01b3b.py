import ast

tree = ast.parse('try:\n    pass\nexcept A:\n    pass')
tree.body[0].handlers = []
