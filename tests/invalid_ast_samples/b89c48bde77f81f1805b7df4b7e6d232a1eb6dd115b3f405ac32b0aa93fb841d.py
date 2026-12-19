import ast

tree = ast.parse('lambda **x: x')
tree.body[0].value.args.kwarg.annotation = ast.Name(id="int", ctx=ast.Load())
