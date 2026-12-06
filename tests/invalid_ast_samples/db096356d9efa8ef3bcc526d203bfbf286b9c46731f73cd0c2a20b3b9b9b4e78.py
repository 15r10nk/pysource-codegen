import ast

tree = ast.parse('try:\n    pass\nexcept Exception as error:\n    pass')
tree.body[0].handlers[0].name = "__debug__"
