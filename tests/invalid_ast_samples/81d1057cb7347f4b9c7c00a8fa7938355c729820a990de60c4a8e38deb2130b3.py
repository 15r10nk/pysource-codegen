import ast

tree = ast.parse('try:\n    pass\nexcept A:\n    pass\nexcept B:\n    pass\nexcept C:\n    pass')
tree.body[0].handlers[1].type = None
