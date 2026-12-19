import ast
from ast import TemplateStr  # noqa: F401 - requires template AST nodes

tree = ast.parse('t"left{x}right"')
tree.body[0].value.values[1] = ast.Constant(value="middle")
