import ast

tree = ast.parse('lambda *, x: x')
tree.body[0].value.args.kwonlyargs[0].annotation = ast.Name(id="int", ctx=ast.Load())
