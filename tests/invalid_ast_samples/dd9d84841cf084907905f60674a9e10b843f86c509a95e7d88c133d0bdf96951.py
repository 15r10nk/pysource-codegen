import ast

tree = ast.parse('try:\n    pass\nexcept A:\n    pass\nexcept B:\n    pass')
tree.body[0].handlers[0].type = None
