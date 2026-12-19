import ast
from ast import TryStar  # noqa: F401 - requires except* AST nodes

tree = ast.parse('try:\n    pass\nexcept* A:\n    pass\nexcept* B:\n    pass')
tree.body[0].handlers[1].type = None
