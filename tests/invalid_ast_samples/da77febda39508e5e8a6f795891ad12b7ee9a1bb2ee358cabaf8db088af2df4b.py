import ast

tree = ast.parse('[a for a, *b in values]')
target = tree.body[0].value.generators[0].target
target.elts[0] = ast.Starred(value=target.elts[0], ctx=ast.Store())
