import ast

tree = ast.parse('import package as other')
tree.body[0].names[0].asname = "__debug__"
