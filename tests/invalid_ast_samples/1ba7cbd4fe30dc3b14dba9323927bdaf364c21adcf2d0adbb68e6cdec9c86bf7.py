import ast

tree = ast.parse('async def f(): pass')
tree.body[0].name = "__debug__"
