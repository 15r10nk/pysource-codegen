import ast

tree = ast.parse('lambda a=1, /, b=2, *args, c, d=3, **kwargs: b')
tree.body[0].value.args.kwarg.arg = "args"
