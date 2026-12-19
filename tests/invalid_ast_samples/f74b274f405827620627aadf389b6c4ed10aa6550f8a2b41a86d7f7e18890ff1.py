import ast

tree = ast.parse('def f():\n    import package')
tree.body[0].body[0].is_lazy = 1
