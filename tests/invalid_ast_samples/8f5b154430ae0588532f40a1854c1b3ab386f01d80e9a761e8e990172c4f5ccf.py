import ast

tree = ast.parse('async def f():\n    [x async for x in items]')
tree.body[0].body[0].value.generators[0].is_async = 2
