import ast

tree = ast.parse("with manager() as target: pass")
target = ast.parse("*a, b = values").body[0].targets[0]
tree.body[0].items[0].optional_vars = target
target.elts[1] = ast.Starred(value=target.elts[1], ctx=ast.Store())
