import ast

tree = ast.parse('import package')
tree.body[0].names[0].name = "__debug__.child"
