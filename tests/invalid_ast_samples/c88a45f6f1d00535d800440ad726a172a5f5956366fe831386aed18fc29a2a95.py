import ast

tree = ast.parse('async def f():\n    async for *a, b in values:\n        pass')
target = tree.body[0].body[0].target
target.elts[1] = ast.Starred(value=target.elts[1], ctx=ast.Store())
