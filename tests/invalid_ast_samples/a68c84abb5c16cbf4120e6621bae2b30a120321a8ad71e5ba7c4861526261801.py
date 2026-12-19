import ast
from ast import TemplateStr  # noqa: F401 - requires template AST nodes

tree = ast.parse('t"text{x}"')
tree.body[0].value.values[0].value = b"text"
