import ast

tree = ast.parse("f(**g(**kwargs))")
for node in ast.walk(tree):
    if isinstance(node, ast.keyword):
        del node.arg
