import ast

tree = ast.parse('lambda x, /: x')
tree.body[0].value.args.posonlyargs[0].annotation = ast.Name(id="int", ctx=ast.Load())
