import ast

tree = ast.parse('try:\n    pass\nexcept:\n    pass')
tree.body[0].handlers[0].name = "error"
