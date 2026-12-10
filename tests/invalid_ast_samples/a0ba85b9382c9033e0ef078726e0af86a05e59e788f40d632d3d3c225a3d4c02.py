import ast

tree = ast.parse("def f():\n return [x for x in iterable]")
tree.body[0].body[0].value.generators[0].is_async = 1
